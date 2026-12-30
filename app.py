from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import secrets
import threading
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from pitsentinel.agent.config import AgentSettings
from pitsentinel.agent.mcp_server import create_mcp_app
from pitsentinel.agent.orchestrator import AgentService
from pitsentinel.agent.store import TERMINAL_STATUSES
from pitsentinel.auth import ROLE_PERMISSIONS, AuthManager
from pitsentinel import behaviors as behavior_mod
from pitsentinel.bim import build_bim_ledger
from pitsentinel.camera_manager import CameraManager
from pitsentinel.config import CoreSettings
from pitsentinel.domains import DomainRegistry
from pitsentinel.engine import RiskEngine
from pitsentinel.edge_pipeline import EdgePipeline
from pitsentinel.forecast import build_risk_forecast
from pitsentinel.ifc_bim import parse_ifc_text
from pitsentinel.notify import EmailNotifier, ReminderNotifier, WebhookNotifier
from pitsentinel.mqtt_ingest import MQTTIngestor
from pitsentinel.schemas import (
    DetectionIn,
    EnvironmentState,
    FrameIn,
    RampState,
    SensorReading,
)
from pitsentinel.object_store import ObjectStore
from pitsentinel.observability import Observability
from pitsentinel.pg_mirror import PgMirror
from pitsentinel.regulatory import ZHEJIANG_RSK, export_records as regulatory_export
from pitsentinel.rtsp import probe_rtsp
from pitsentinel.reports import build_periodic_report, render_markdown
from pitsentinel.store import AlertStore
from pitsentinel.state_backend import make_state_backend

# FastMCP 子应用：lifespan 需要交给父 FastAPI，否则 streamable HTTP 会话组未初始化。
# fastmcp 缺失时核心程序仍可启动，只是不挂载 /mcp 只读工具面。
try:
    _mcp_app = create_mcp_app(lambda: get_agent_service())
except Exception:  # noqa: BLE001
    _mcp_app = None


def _apply_mqtt_readings(readings: list[SensorReading]) -> dict[str, Any]:
    """MQTT 传感器消息进入统一帧入口：写时序 + 规则评估 + 告警/审计。"""
    frame = FrameIn(
        camera_id=os.environ.get("PITSENTINEL_MQTT_CAMERA_ID", "MQTT"),
        timestamp=time.time(),
        sensors=readings,
        project_id=os.environ.get("PITSENTINEL_MQTT_PROJECT_ID", "default") or "default",
    )
    return ingest_frame(frame, None)


def _start_mqtt_if_configured() -> None:
    global MQTT_INGESTOR
    if MQTT_INGESTOR is not None and MQTT_INGESTOR.started:
        return
    ingestor = MQTTIngestor.from_env(on_readings=_apply_mqtt_readings)
    if ingestor is None:
        return
    try:
        ingestor.start()
        MQTT_INGESTOR = ingestor
    except Exception as exc:  # noqa: BLE001 - MQTT 不可用不阻断演示/其他接口；状态可在 /api/ready 查看
        ingestor.last_error = str(exc)
        MQTT_INGESTOR = ingestor


async def _startup_tasks() -> None:
    """启动钩子：生产安全校验 → 按台账恢复摄像头 → 启动可选 MQTT 传感器订阅。"""
    if CORE_SETTINGS.production:
        _st = auth.status()
        errors = CORE_SETTINGS.startup_security_errors(
            open_auth_active=_st.get("mode") == "open",
            auth_error=str(_st.get("error") or ""),
        )
        if errors:
            raise RuntimeError("生产模式安全配置检查未通过：\n- " + "\n- ".join(errors))
    if os.environ.get("PITSENTINEL_RESTORE_CAMERAS", "1") in {"1", "true", "True"}:
        for cfg in store.list_camera_configs():
            if not cfg.get("is_active"):
                continue
            try:
                await camera_manager.start_camera(
                    cfg["camera_id"], cfg["source_type"], cfg["source_uri"],
                    environment=cfg.get("environment") or {},
                )
            except Exception:  # noqa: BLE001 - 单路摄像头失败不阻断服务启动
                continue
    _start_mqtt_if_configured()


async def _shutdown_tasks() -> None:
    global MQTT_INGESTOR
    if MQTT_INGESTOR is not None:
        try:
            MQTT_INGESTOR.stop()
        except Exception:  # noqa: BLE001
            pass
        MQTT_INGESTOR = None
    try:
        await camera_manager.stop_all()
    except Exception:  # noqa: BLE001
        pass


@asynccontextmanager
async def _app_lifespan(app_instance):
    mcp_cm = None
    if _mcp_app is not None:
        try:
            candidate = _mcp_app.lifespan(app_instance)
            await candidate.__aenter__()
            mcp_cm = candidate
        except Exception:  # noqa: BLE001 - 多次 TestClient/头less 启动时 MCP 会话管理器不可重入，降级为不挂 MCP 生命周期
            mcp_cm = None
    try:
        await _startup_tasks()
        yield
    finally:
        await _shutdown_tasks()
        if mcp_cm is not None:
            try:
                await mcp_cm.__aexit__(None, None, None)
            except Exception:  # noqa: BLE001
                pass


app = FastAPI(
    title="基坑哨兵 · 深基坑施工现场安全智能检测 API",
    version="1.32.0",
    description="工业级工程安全智能检测平台：可解释规则引擎 + 多模态感知 + Agent 任务闭环 + 证据回放 + 设备资产心跳 + 知识图谱 + PostgreSQL/PostGIS 镜像 + 对象存储 + Prometheus/OTel + RBAC/OIDC。",
    lifespan=_app_lifespan,
)
obs = Observability()
alert_notifier = WebhookNotifier.from_env()
email_notifier = EmailNotifier.from_env()
reminder_notifier = ReminderNotifier.from_env()


def _notify_alert_channels(alerts: list[dict[str, Any]]) -> None:
    """新告警异步外发所有已配置通道（webhook / SMTP 邮件），失败不影响主流程。"""
    if not alerts:
        return
    if alert_notifier.enabled:
        alert_notifier.notify(alerts)
    if email_notifier.enabled:
        email_notifier.notify(alerts)

BASE_DIR = Path(__file__).resolve().parent
CORE_SETTINGS = CoreSettings()
# Prototype/demo API: allow the published static page or local demo to call it.
# Production deployment should replace this with an explicit origin allow-list and auth.
CORS_ORIGINS = CORE_SETTINGS.cors_origin_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def trace_and_security_headers(request: Request, call_next):
    trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex
    request.state.trace_id = trace_id
    if request.url.path.startswith("/api/") and _auth_configured():
        pid = request.query_params.get("project_id") or request.headers.get("X-Project-Id") or "default"
        if pid and pid != "default":
            query_key = request.query_params.get("api_key") if request.url.path == "/api/events" else None
            ctx = resolve_auth_context(request.headers.get("authorization"),
                                       request.headers.get("x-api-key") or query_key, enforce=False)
            if not ctx.get("authenticated"):
                return JSONResponse({"detail": "访问该项目需要登录令牌"}, status_code=401)
            if ctx.get("role") != "admin":
                role = _effective_project_role(ctx, pid)
                if role is None:
                    return JSONResponse({"detail": "不是该项目成员，无法访问"}, status_code=403)
                if request.method not in {"GET", "HEAD", "OPTIONS"} and role == "viewer":
                    return JSONResponse({"detail": "项目角色为只读，无法写入"}, status_code=403)
    started = time.perf_counter()
    with obs.span(f"{request.method} {request.url.path}"):
        response = await call_next(request)
    elapsed = time.perf_counter() - started
    response.headers["X-Trace-Id"] = trace_id
    response.headers["X-Process-Time-Ms"] = f"{elapsed * 1000:.1f}"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    route = request.scope.get("route")
    path_label = getattr(route, "path", None) or ("/unmatched" if response.status_code == 404 else request.url.path)
    obs.observe_http(request.method, str(path_label), response.status_code, elapsed)
    return response

WEB_DIR = BASE_DIR / "web"
DB_PATH = CORE_SETTINGS.resolve(CORE_SETTINGS.db, BASE_DIR)
engine = RiskEngine()
domain_registry = DomainRegistry(deep_pit_engine=engine)
store = AlertStore(DB_PATH)
DATA_DIR = Path(CORE_SETTINGS.resolve(CORE_SETTINGS.data_dir, BASE_DIR))
object_store = ObjectStore()
pg_mirror = PgMirror()
store.mirror = pg_mirror if pg_mirror.configured else None
LATEST: dict[str, Any] | None = None
LATEST_BY_PROJECT: dict[str, dict[str, Any]] = {}
APP_STARTED_AT = time.time()
DEMO_SCENARIOS = ("cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain")
EVIDENCE_MIN_INTERVAL_S = float(CORE_SETTINGS.evidence_min_interval_s)
STATE_VERSION = 0
STATE_BACKEND = make_state_backend(
    os.environ.get("PITSENTINEL_STATE_BACKEND", "memory"), str(DB_PATH), os.environ.get("PITSENTINEL_REDIS_URL", ""),
)
_agent_service: AgentService | None = None
MQTT_INGESTOR: MQTTIngestor | None = None


def get_agent_service() -> AgentService:
    """Lazy AgentService，跟随当前 AlertStore 的数据库路径（测试会替换 store）。"""
    global _agent_service
    if _agent_service is None or _agent_service.db_path != str(store.path):
        knowledge_dir = str(BASE_DIR / "knowledge")
        settings = AgentSettings.from_env(knowledge_dir=knowledge_dir)
        _agent_service = AgentService(
            str(store.path),
            dashboard=dashboard_payload,
            list_alerts=lambda status, limit: store.list_alerts(status)[: max(1, int(limit or 20))],
            get_alert=lambda alert_id: store.get_alert(alert_id),
            latest=lambda: _get_latest(),
            settings=settings,
            knowledge_dir=knowledge_dir,
            sensor_history=lambda sid, hours: store.sensor_history(sid, hours),
        )
    return _agent_service


def _default_assets() -> list[dict[str, Any]]:
    """默认设备资产台账：摄像头、深基坑监测点与各工程场景边缘网关。"""
    now = time.time()
    assets: list[dict[str, Any]] = [
        {"id": "CAM-01", "name": "CAM-01 · 南侧基坑", "kind": "camera", "domain": "deep_pit",
         "location": "南侧基坑东段 · 塔架立杆", "last_heartbeat": now - 24,
         "meta": {"protocol": "RTSP/ONVIF", "resolution": "1920×1080", "fps": 25, "role": "机械交叉作业识别"}},
        {"id": "CAM-02", "name": "CAM-02 · 东侧坡道", "kind": "camera", "domain": "deep_pit",
         "location": "东侧施工坡道口", "last_heartbeat": now - 68,
         "meta": {"protocol": "RTSP/ONVIF", "resolution": "1920×1080", "fps": 25, "role": "坡道车辆状态识别"}},
        {"id": "CAM-03", "name": "CAM-03 · 西侧作业面", "kind": "camera", "domain": "deep_pit",
         "location": "西侧作业面 · 夜间低照度", "last_heartbeat": now - 145,
         "meta": {"protocol": "RTSP/ONVIF", "resolution": "1920×1080", "fps": 25, "role": "人员进入回转半径识别"}},
        {"id": "ZL-03", "name": "ZL-03 · 支撑轴力监测点", "kind": "sensor", "domain": "deep_pit",
         "location": "支护墙 D3 段", "last_heartbeat": now - 16,
         "meta": {"sensor_kind": "axial_force", "unit": "kN", "sample_interval_s": 60, "protocol": "Modbus/4G DTU"}},
        {"id": "SW-02", "name": "SW-02 · 地下水位监测点", "kind": "sensor", "domain": "deep_pit",
         "location": "基坑外侧水位观测井", "last_heartbeat": now - 640,
         "meta": {"sensor_kind": "groundwater_level", "unit": "m", "sample_interval_s": 300, "protocol": "4G DTU"}},
        {"id": "DB-04", "name": "DB-04 · 地表沉降监测点", "kind": "sensor", "domain": "deep_pit",
         "location": "北侧周边道路", "last_heartbeat": now - 48,
         "meta": {"sensor_kind": "settlement", "unit": "mm", "sample_interval_s": 300, "protocol": "静力水准仪"}},
        {"id": "MS-01", "name": "MS-01 · 锚索拉力监测点", "kind": "sensor", "domain": "deep_pit",
         "location": "支护结构北侧锚索", "last_heartbeat": now - 112,
         "meta": {"sensor_kind": "anchor_force", "unit": "kN", "sample_interval_s": 300, "protocol": "振弦式采集仪"}},
    ]
    gateway_offsets = {
        "deep_pit": 35, "slope": 52, "high_formwork": 88, "scaffold": 190,
        "lifting": 260, "tunnel": 1200, "bridge": 96, "general_site": 64,
    }
    for pid, pack in sorted(domain_registry.packs.items()):
        assets.append({
            "id": f"GW-{pid}", "name": f"{pack.name} · 边缘网关", "kind": "gateway", "domain": pid,
            "location": "现场边缘机房" if pid != "tunnel" else "隧道口弱电箱",
            "last_heartbeat": now - gateway_offsets.get(pid, 120),
            "meta": {"protocol": "MQTT/HTTPS", "firmware": "edge-1.23.0", "domains": pack.name},
        })
    return assets


def ensure_assets_seeded() -> None:
    if store.asset_stats()["total"] == 0:
        store.ensure_assets(_default_assets())


def _ensure_default_config_version() -> None:
    """首次修改阈值前保存当前默认配置作为可回滚基线（仅当版本历史为空）。"""
    if not store.list_config_versions(1):
        store.record_config_version("system:default", asdict(engine.config))


_ensure_default_config_version()


def _get_latest(project_id: str = "default") -> dict[str, Any] | None:
    """读取指定项目最新帧状态（memory 按项目缓存；sqlite/redis 从共享后端按项目键读取）。"""
    pid = project_id or "default"
    if getattr(STATE_BACKEND, "kind", "memory") == "memory":
        if pid == "default":
            return LATEST
        cur = LATEST_BY_PROJECT.get(pid)
        return dict(cur) if cur is not None else None
    try:
        return STATE_BACKEND.get_latest(pid)
    except TypeError:
        return STATE_BACKEND.get_latest()


def _set_latest(value: dict[str, Any] | None, project_id: str = "default") -> None:
    """写入指定项目最新帧状态：同时更新进程内缓存与可选外置后端。"""
    global LATEST
    pid = project_id or "default"
    if pid == "default":
        LATEST = value
    elif value is None:
        LATEST_BY_PROJECT.pop(pid, None)
    else:
        LATEST_BY_PROJECT[pid] = dict(value)
    if getattr(STATE_BACKEND, "kind", "memory") != "memory":
        try:
            STATE_BACKEND.set_latest(value, pid)
        except TypeError:
            STATE_BACKEND.set_latest(value)


def _state_version() -> int:
    return int(STATE_BACKEND.get_version()) if getattr(STATE_BACKEND, "kind", "memory") != "memory" else STATE_VERSION


def _bump_state() -> None:
    global STATE_VERSION
    if getattr(STATE_BACKEND, "kind", "memory") == "memory":
        STATE_VERSION += 1
    else:
        STATE_VERSION = int(STATE_BACKEND.bump_version())

# 将前端页面与本地贴图 / Three.js 打包为同源静态资源，方便本地或内网直接运行。
if (WEB_DIR / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIR / "assets")), name="assets")
if (WEB_DIR / "vendor").is_dir():
    app.mount("/vendor", StaticFiles(directory=str(WEB_DIR / "vendor")), name="vendor")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    index_file = WEB_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="web/index.html 不存在，请先构建前端页面")
    return FileResponse(index_file, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/hse", include_in_schema=False)
def hse_page() -> FileResponse:
    path = WEB_DIR / "hse.html"
    if not path.exists():
        raise HTTPException(status_code=404, detail="web/hse.html 不存在")
    return FileResponse(path, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})


@app.get("/hse.js", include_in_schema=False)
def hse_script() -> FileResponse:
    path = WEB_DIR / "hse.js"
    if not path.exists():
        raise HTTPException(status_code=404, detail="web/hse.js 不存在")
    return FileResponse(path, media_type="application/javascript; charset=utf-8", headers={"Cache-Control": "no-store"})


class AlertAction(BaseModel):
    action: Literal["confirm", "start", "close"]
    actor: str = "operator"


class AgentTaskCreate(BaseModel):
    prompt: str
    session_id: str | None = None
    role: str = "safety"
    mode: Literal["plan", "confirm", "auto"] = "confirm"
    model: str | None = None


class AgentApprovalAction(BaseModel):
    decision: Literal["allow", "deny"]


class ThresholdConfigPayload(BaseModel):
    machine_distance_m: float = 5.0
    swing_radius_m: float = 6.5
    ramp_max_slope_ratio: float = 0.75
    ramp_speed_kmh: float = 15.0
    ramp_offset_m: float = 0.35
    axial_rate_1h_pct: float = 5.0
    anchor_rate_1h_pct: float = 5.0
    settlement_warn_mm: float = 20.0
    groundwater_rate_1h_m: float = 0.3
    surcharge_kpa: float = 20.0
    surcharge_min_distance_m: float = 2.0
    edge_person_distance_m: float = 3.0


class ConfigRollbackPayload(BaseModel):
    actor: str = "api"


class AssetHeartbeatPayload(BaseModel):
    actor: str = "edge"
    meta: dict[str, Any] | None = None


class EvidenceArchivePayload(BaseModel):
    note: str = ""


class DetectionEvalPayload(BaseModel):
    predictions: list[list[dict[str, Any]]]
    targets: list[list[dict[str, Any]]]
    classes: list[str] | None = None
    conf_threshold: float = 0.3
    iou_threshold: float = 0.5


class EvaluationCaseIn(BaseModel):
    alert_id: str | None = None
    predicted: bool = True
    ground_truth: bool
    category: str = ""
    note: str = ""
    domain: str | None = None
    rule: str | None = None


API_KEY = os.environ.get("PITSENTINEL_API_KEY", "").strip()
auth = AuthManager()


def _extract_token(x_api_key: str | None, authorization: str | None) -> str:
    token = (x_api_key or "").strip()
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return token


def _legacy_admin_context() -> dict[str, Any]:
    return {
        "authenticated": True, "subject": "api-key", "role": "admin",
        "permissions": sorted(ROLE_PERMISSIONS["admin"]), "mode": "api_key",
    }


def resolve_auth_context(authorization: str | None = None, x_api_key: str | None = None, enforce: bool = False) -> dict[str, Any]:
    """统一解析身份：兼容原 PITSENTINEL_API_KEY，同时支持 RBAC Key / JWT / OIDC。"""
    token = _extract_token(x_api_key, authorization)
    if API_KEY:
        if token and secrets.compare_digest(token, API_KEY):
            return _legacy_admin_context()
        if auth.configured and token:
            ctx = auth.authenticate_token(token)
            if ctx:
                return ctx
        if enforce:
            raise HTTPException(status_code=401, detail="缺少或无效 API Key")
        return auth.anonymous() if auth.configured else {
            "authenticated": False, "subject": "anonymous", "role": "viewer",
            "permissions": sorted(ROLE_PERMISSIONS["viewer"]), "mode": "api_key",
        }
    if auth.configured:
        ctx = auth.authenticate_token(token) if token else None
        if ctx:
            return ctx
        if enforce:
            raise HTTPException(status_code=401, detail="缺少或无效身份令牌")
        return auth.anonymous()
    return {
        "authenticated": True, "subject": "local-demo", "role": "admin",
        "permissions": sorted(ROLE_PERMISSIONS["admin"]), "mode": "open",
    }


def require_write_auth(
    request: Request,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    """写入鉴权：开放演示模式放行；配置 API Key 或 RBAC/OIDC 后要求有效令牌与 write 权限。"""
    ctx = resolve_auth_context(authorization, x_api_key, enforce=True)
    if "write" not in ctx["permissions"]:
        # JWT/RBAC 的 projects claim 可在具体项目内授予写角色；全局管理接口不接受项目级提权。
        proj_roles = ctx.get("projects") or {}
        elevated = any(r in {"operator", "safety_manager", "admin"} for r in proj_roles.values())
        denied_prefixes = ("/api/admin/", "/api/demo/", "/api/agent/", "/api/domains/", "/api/thresholds", "/api/frames")
        if not elevated or request.url.path.startswith(denied_prefixes):
            raise HTTPException(status_code=403, detail="当前身份没有写入权限")
    request.state.auth_context = ctx
    return ctx


def require_permission(permission: str):
    def dependency(
        request: Request,
        x_api_key: str | None = Header(default=None),
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        ctx = resolve_auth_context(authorization, x_api_key, enforce=True)
        if permission not in ctx["permissions"]:
            raise HTTPException(status_code=403, detail=f"缺少权限：{permission}")
        request.state.auth_context = ctx
        return ctx
    return dependency


def _auth_configured() -> bool:
    return bool(auth.configured or API_KEY)


def _effective_project_role(ctx: dict[str, Any], pid: str) -> str | None:
    """项目角色解析：全局 admin 最高；其次 JWT/RBAC project claims；最后项目成员表。"""
    if ctx.get("role") == "admin":
        return "admin"
    claims = ctx.get("projects")
    if isinstance(claims, dict):
        if "*" in claims:
            role = claims.get("*")
            if role in ROLE_PERMISSIONS:
                return str(role)
        role = claims.get(pid)
        if role in ROLE_PERMISSIONS:
            return str(role)
    member = store.get_project_member(pid, str(ctx.get("subject") or ""))
    return str(member.get("role")) if member else None


def _ensure_project_access(request: Request, project_id: str | None, need_write: bool = False) -> None:
    """请求体携带 project_id 时做成员权限校验（query/header 已由中间件拦截）。"""
    pid = project_id or "default"
    if pid == "default" or not _auth_configured():
        return
    ctx = getattr(request.state, "auth_context", None) or resolve_auth_context(
        request.headers.get("authorization"), request.headers.get("x-api-key"), enforce=False)
    if not ctx.get("authenticated"):
        raise HTTPException(status_code=401, detail="访问该项目需要登录令牌")
    if ctx.get("role") == "admin":
        return
    role = _effective_project_role(ctx, pid)
    if role is None:
        raise HTTPException(status_code=403, detail="不是该项目成员，无法访问")
    if need_write and role == "viewer":
        raise HTTPException(status_code=403, detail="项目角色为只读，无法写入")


@app.get("/api/behaviors")
def safety_behaviors() -> dict[str, Any]:
    """R-31 安全行为扩展：返回传感器规则、视觉类别映射与模型就绪状态（不伪造权重）。"""
    return behavior_mod.describe()


@app.get("/api/gb28181/gateway")
def gb28181_gateway_info() -> dict[str, Any]:
    """R-30 代码侧国标信令接收器能力说明；现场网关联调仍需真实设备。"""
    return {
        "implementation": "pitsentinel/gb28181_gateway.py",
        "cli": "tools/gb28181_gateway.py --host 0.0.0.0 --port 5060 --db data/pitsentinel.db",
        "supports": ["UDP REGISTER", "MESSAGE Keepalive", "DeviceID 提取", "心跳回调"],
        "not_supported": ["INVITE 媒体协商", "RTP/PS 解包", "SIP Digest 鉴权", "TCP 传输"],
        "field_validated": False,
        "boundary": "本地回环信令自测通过不等同现场国标网关联调；真实设备需现场验收。",
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok", "service": "pitsentinel", "version": app.version,
        "domains": len(domain_registry.packs), "uptime_s": round(time.time() - APP_STARTED_AT, 1),
    }


@app.get("/api/ready")
def readiness() -> dict[str, Any]:
    """工业级就绪探针：数据库可读、场景包已加载、Agent 状态可查询。"""
    checks: dict[str, Any] = {}
    ok = True
    try:
        store.stats()
        checks["database"] = {"ok": True, "path": store.path}
    except Exception as exc:  # noqa: BLE001
        ok = False
        checks["database"] = {"ok": False, "error": type(exc).__name__}
    checks["domains"] = {"ok": len(domain_registry.packs) >= 1, "count": len(domain_registry.packs)}
    ok = ok and checks["domains"]["ok"]
    try:
        svc = get_agent_service()
        checks["agent"] = {"ok": True, "model_configured": bool(getattr(svc.llm, "configured", False)),
                           "degraded_mode_available": True}
        checks["knowledge_chunks"] = svc.knowledge.conn.execute(
            "SELECT COUNT(*) AS n FROM knowledge_chunks").fetchone()["n"]
    except Exception as exc:  # noqa: BLE001
        checks["agent"] = {"ok": False, "error": type(exc).__name__}
    try:
        checks["object_store"] = {**object_store.status(), "ok": object_store.status().get("ok", False)}
    except Exception as exc:  # noqa: BLE001
        checks["object_store"] = {"ok": False, "error": type(exc).__name__}
    pg_status = pg_mirror.status()
    checks["postgres"] = {
        "ok": (not pg_status["configured"]) or pg_status["connected"],
        "configured": pg_status["configured"], "connected": pg_status["connected"],
        "error": pg_status.get("last_error") or "",
    }
    if pg_status["configured"] and not pg_status["connected"]:
        ok = False
    checks["auth"] = {"ok": True, **auth.status()}
    checks["metrics"] = {"ok": True, "prometheus": "/metrics", "otel": obs.otel}
    mqtt_status = MQTT_INGESTOR.status() if MQTT_INGESTOR is not None else {
        "enabled": False, "started": False, "connected": False, "topic": "", "url": "",
        "messages_received": 0, "readings_received": 0, "parse_errors": 0, "last_error": "",
    }
    checks["mqtt"] = {"ok": (not mqtt_status["enabled"]) or bool(mqtt_status["connected"]), **mqtt_status}
    try:
        checks["state_backend"] = {"ok": True, **STATE_BACKEND.status()}
    except Exception as exc:  # noqa: BLE001
        ok = False
        checks["state_backend"] = {"ok": False, "error": type(exc).__name__}
    return {"status": "ok" if ok else "degraded", "service": "pitsentinel", "version": app.version, "checks": checks}


@app.get("/api/auth/context")
def auth_context(
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    return resolve_auth_context(authorization, x_api_key, enforce=False)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics() -> PlainTextResponse:
    update_runtime_metrics()
    return PlainTextResponse(obs.render().decode("utf-8"), media_type=obs.content_type())


def update_runtime_metrics() -> None:
    try:
        stats = store.stats()
        svc = get_agent_service()
        obs.set_gauges(
            alert_stats=stats,
            sensor_samples=store.conn.execute("SELECT COUNT(*) AS n FROM sensor_readings").fetchone()["n"],
            asset_stats=store.asset_stats(),
            agent_metrics=svc.metrics(),
            evaluation=store.evaluation_summary(),
            pg_status=pg_mirror.status(),
            object_status=object_store.status(),
        )
    except Exception:  # noqa: BLE001
        pass


def _evidence_signature(payload: dict[str, Any]) -> str:
    return json.dumps(
        {
            "evidence": payload.get("evidence"),
            "risk_level": payload.get("risk_level"),
            "risk_score": payload.get("risk_score"),
        },
        ensure_ascii=False, sort_keys=True, default=str,
    )


def _should_store_evidence(alert: dict[str, Any], snap: dict[str, Any], now: float) -> bool:
    """参考 Frigate should_update_db 思路：证据/风险未变化时按最小间隔节流写快照。"""
    latest = store.latest_evidence(alert["id"])
    if latest is None:
        return True
    if _evidence_signature(snap) != _evidence_signature(latest.get("payload") or {}):
        return True
    return (now - float(latest.get("ts") or 0.0)) >= EVIDENCE_MIN_INTERVAL_S


def _load_json_list(env_name: str, dict_key: str) -> list[dict[str, Any]]:
    path = os.environ.get(env_name, "").strip()
    if not path:
        return []
    cfg_path = Path(path)
    if not cfg_path.exists():
        raise RuntimeError(f"{env_name} 指向的配置不存在：{cfg_path}")
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{env_name} 配置 JSON 解析失败：{exc}") from exc
    if isinstance(data, dict):
        data = data.get(dict_key, [])
    if not isinstance(data, list):
        raise RuntimeError(f"{env_name} 配置必须是 JSON 数组（或 {{\"{dict_key}\": [...]}}）")
    return data


def _load_camera_zones() -> list[dict[str, Any]]:
    return _load_json_list("PITSENTINEL_ZONES_FILE", "zones")


def _load_camera_lines() -> list[dict[str, Any]]:
    return _load_json_list("PITSENTINEL_LINES_FILE", "lines")


def _build_camera_pipeline(camera_id: str) -> EdgePipeline:
    """按环境变量构建真实摄像头推理管线（PPE 多类模型优先；缺模型时给出明确错误）。"""
    conf = float(os.environ.get("PITSENTINEL_DET_CONF", "0.35"))
    ppe_model_raw = os.environ.get("PITSENTINEL_PPE_MODEL", "").strip()
    ppe_assignment = os.environ.get("PITSENTINEL_PPE_ASSIGNMENT", "0") in {"1", "true", "True"}
    if ppe_model_raw:
        ppe_model = Path(ppe_model_raw)
        if not ppe_model.exists():
            raise RuntimeError(f"未找到 PPE 多类 ONNX 模型：{ppe_model}")
        arch = os.environ.get("PITSENTINEL_PPE_ARCH", "yolo").strip().lower()
        if arch == "rfdetr":
            from pitsentinel.detector import build_rfdetr_detector
            detector = build_rfdetr_detector(ppe_model, conf_threshold=conf)
        else:
            from pitsentinel.detector import build_ppe_detector
            detector = build_ppe_detector(
                ppe_model, conf_threshold=conf,
                resize_mode=os.environ.get("PITSENTINEL_PPE_RESIZE", "letterbox"),
            )
        ppe_assignment = True  # 多类 PPE 模型输出 Hardhat/Safety Vest，必须走归属/平滑
    else:
        person_model = Path(os.environ.get("PITSENTINEL_PERSON_MODEL", str(BASE_DIR / "models" / "yolox_s.onnx")))
        excavator_model = Path(os.environ.get("PITSENTINEL_EXCAVATOR_MODEL", str(BASE_DIR / "models" / "excavator_rfdetr_nano.onnx")))
        if not person_model.exists():
            raise RuntimeError(
                f"未找到人员检测模型 {person_model}；请运行 models/download_model.sh、设置 PITSENTINEL_PERSON_MODEL，"
                "或设置 PITSENTINEL_PPE_MODEL 使用多类 PPE ONNX 模型"
            )
        from pitsentinel.detector import build_detector

        detector = build_detector(
            person_model,
            excavator_model if excavator_model.exists() else None,
            conf_threshold=conf,
        )
    pose_estimator = None
    pose_model_raw = os.environ.get("PITSENTINEL_POSE_MODEL", "").strip()
    if pose_model_raw:
        pose_path = Path(pose_model_raw)
        if not pose_path.exists():
            raise RuntimeError(f"未找到姿态关键点 ONNX 模型：{pose_path}")
        from pitsentinel.pose import YoloV8PoseONNXDetector
        pose_estimator = YoloV8PoseONNXDetector(
            pose_path, conf_threshold=float(os.environ.get("PITSENTINEL_POSE_CONF", "0.5"))
        )
    return EdgePipeline(
        detector=detector,
        engine=engine,
        camera_id=camera_id,
        confirm_frames=int(os.environ.get("PITSENTINEL_CONFIRM_FRAMES", "3")),
        event_cooldown_seconds=float(os.environ.get("PITSENTINEL_EVENT_COOLDOWN_S", "10")),
        enable_ppe_assignment=ppe_assignment,
        ppe_smoothing_window=int(os.environ.get("PITSENTINEL_PPE_SMOOTH_WINDOW", "15")),
        zones=_load_camera_zones() or None,
        lines=_load_camera_lines() or None,
        review=os.environ.get("PITSENTINEL_REVIEW", "0") in {"1", "true", "True"},
        pose_estimator=pose_estimator,
    )


def _persist_camera_result(camera_id: str, result: dict[str, Any], frame: Any = None) -> dict[str, Any]:
    """把摄像头管线已裁决的结果写入告警/证据/传感器台账并刷新最新态势。"""
    global LATEST
    events = result.get("events", [])
    existing_keys = store.active_dedupe_keys([e.get("dedupe_key", "") for e in events])
    project_id = str((result.get("project_id") or "default"))
    alerts = store.upsert_events(camera_id, result.get("timestamp", time.time()), events, domain="deep_pit", project_id=project_id)
    new_alerts = [a for a in alerts if a.get("dedupe_key") not in existing_keys]
    if new_alerts:
        _notify_alert_channels(new_alerts)
    project_id = str(result.get("project_id") or os.environ.get("PITSENTINEL_CAMERA_PROJECT_ID", "default") or "default")
    result["project_id"] = project_id
    snapshot = {
        "camera_id": camera_id, "timestamp": result.get("timestamp"), "domain": "deep_pit", "site_id": "default",
        "project_id": project_id,
        "detections": result.get("detections", []), "environment": result.get("environment", {}),
        "sensors": result.get("sensors", []), "risk_score": result.get("risk_score"),
        "risk_level": result.get("risk_level"), "zones": result.get("zones"),
    }
    now = time.time()
    for alert in alerts:
        snap = {**snapshot, "evidence": alert.get("evidence", {})}
        if _should_store_evidence(alert, snap, now):
            store.add_evidence(alert["id"], "frame", snap, ts=now)
    reads = []
    for raw in result.get("sensors", []) or []:
        try:
            reads.append(SensorReading.model_validate(raw))
        except Exception:  # noqa: BLE001
            continue
    if reads:
        store.record_sensor_readings(camera_id, float(result.get("timestamp") or now), reads,
                                     domain="deep_pit", project_id=project_id)
    result["alerts"] = alerts
    result["stats"] = store.stats()
    _set_latest(result)
    _bump_state()
    return result


camera_manager = CameraManager(
    pipeline_factory=_build_camera_pipeline, result_handler=_persist_camera_result,
    jpeg_quality=CORE_SETTINGS.camera_jpeg_quality,
    on_stopped=lambda camera_id, _reason: store.set_camera_active(camera_id, False),
    clip_dir=DATA_DIR / "clips",
    clip_fps=CORE_SETTINGS.clip_fps,
    clip_pre_seconds=CORE_SETTINGS.clip_pre_seconds,
    clip_post_seconds=CORE_SETTINGS.clip_post_seconds,
    rtsp_reconnect_attempts=CORE_SETTINGS.rtsp_reconnect_attempts,
    rtsp_reconnect_delay_s=CORE_SETTINGS.rtsp_reconnect_delay_s,
)


class IfcImportPayload(BaseModel):
    filename: str = ""
    content: str = Field(min_length=1)
    project_id: str = "default"


class WorkOrderCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    alert_id: str = ""
    project_id: str = "default"
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    assignee: str = ""
    due_at: float | None = None
    notes: str = ""
    source_type: str = ""
    source_id: str = ""
    evidence_before: str = ""
    evidence_after: str = ""


class WorkOrderUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    project_id: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    assignee: str | None = None
    due_at: float | None = None
    status: Literal["open", "in_progress", "closed"] | None = None
    notes: str | None = None
    evidence_before: str | None = None
    evidence_after: str | None = None


class WorkOrderVerifyIn(BaseModel):
    verified_by: str = Field(min_length=1, max_length=120)
    notes: str = ""
    evidence_after: str = ""


class PersonnelIn(BaseModel):
    project_id: str = "default"
    name: str = Field(min_length=1, max_length=100)
    role_type: str = "worker"
    team: str = ""
    phone: str = ""
    id_card_last4: str = ""


class PersonnelUpdateIn(BaseModel):
    name: str | None = None
    role_type: str | None = None
    team: str | None = None
    phone: str | None = None
    id_card_last4: str | None = None
    status: Literal["active", "inactive"] | None = None


class CertificateIn(BaseModel):
    cert_type: str = "other"
    cert_no: str = ""
    issued_at: float | None = None
    expires_at: float | None = None
    note: str = ""


class TrainingIn(BaseModel):
    training_type: str = "three_level"
    title: str = ""
    trained_at: float | None = None
    trainer: str = ""
    hours: float = 0.0
    evidence_note: str = ""


class InspectionItemIn(BaseModel):
    criterion: str = Field(min_length=1, max_length=200)
    severity: Literal["minor", "major", "critical"] = "minor"
    result: Literal["pass", "fail", "na"] = "pass"
    action_taken: str = ""
    corrected_at: float | None = None
    note: str = ""


class InspectionIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    template_code: str = "general"
    inspector: str = ""
    location: str = ""
    items: list[InspectionItemIn] = Field(default_factory=list)
    signature: str = ""
    inspected_at: float | None = None


class HazardIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    category: str = ""
    likelihood: int = Field(default=3, ge=1, le=5)
    severity: int = Field(default=3, ge=1, le=5)
    controls: str = ""
    source_type: str = "manual"
    source_id: str = ""


class HazardUpdateIn(BaseModel):
    title: str | None = None
    category: str | None = None
    likelihood: int | None = Field(default=None, ge=1, le=5)
    severity: int | None = Field(default=None, ge=1, le=5)
    controls: str | None = None
    status: Literal["open", "controlled", "closed"] | None = None


class PermitIn(BaseModel):
    project_id: str = "default"
    permit_type: Literal["hot_work", "confined_space", "height", "lifting", "excavation", "electrical"]
    title: str = ""
    location: str = ""
    applicant: str = ""
    approver: str = ""
    valid_from: float | None = None
    valid_to: float | None = None
    conditions: str = ""


class PermitDecisionIn(BaseModel):
    decision: Literal["approve", "reject", "revoke"]
    approver: str = ""
    conditions: str | None = None


class IncidentIn(BaseModel):
    project_id: str = "default"
    title: str = Field(min_length=1, max_length=200)
    level: Literal["near_miss", "minor", "major", "fatal"] = "near_miss"
    location: str = ""
    occurred_at: float | None = None
    description: str = ""
    timeline: list[dict[str, Any]] = Field(default_factory=list)


class IncidentUpdateIn(BaseModel):
    title: str | None = None
    level: Literal["near_miss", "minor", "major", "fatal"] | None = None
    location: str | None = None
    description: str | None = None
    timeline: list[dict[str, Any]] | None = None
    root_cause: str | None = None
    corrective_actions: str | None = None
    status: Literal["open", "investigating", "closed"] | None = None


class BimBindingIn(BaseModel):
    sensor_ids: list[str] = Field(default_factory=list)
    camera_ids: list[str] = Field(default_factory=list)
    risk_rules: list[str] = Field(default_factory=list)


class RetentionIn(BaseModel):
    days_alerts: int = Field(default=90, ge=1, le=3650)
    days_sensors: int = Field(default=180, ge=1, le=3650)
    days_audit: int = Field(default=365, ge=1, le=3650)
    days_evidence: int = Field(default=90, ge=1, le=3650)
    dry_run: bool = True
    project_id: str | None = None


class RetentionPolicyIn(BaseModel):
    days_alerts: int = Field(default=90, ge=1, le=3650)
    days_sensors: int = Field(default=180, ge=1, le=3650)
    days_audit: int = Field(default=365, ge=1, le=3650)
    days_evidence: int = Field(default=90, ge=1, le=3650)


class ReminderDispatchIn(BaseModel):
    project_id: str | None = None
    days: int = Field(default=30, ge=1, le=365)
    dry_run: bool = False


class ProjectMemberIn(BaseModel):
    subject: str = Field(min_length=1, max_length=120)
    role: Literal["viewer", "operator", "safety_manager", "admin"] = "viewer"


class ProjectIn(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    code: str = ""
    location: str = ""
    owner: str = ""
    status: Literal["active", "paused", "archived"] = "active"
    meta: dict[str, Any] = Field(default_factory=dict)


class GB28181ChannelIn(BaseModel):
    channel_id: str = Field(min_length=20, max_length=20)
    device_id: str = Field(min_length=20, max_length=20)
    name: str = ""
    project_id: str = "default"
    parent_id: str = ""
    gateway_host: str = ""
    gateway_port: int = 5060
    transport: Literal["UDP", "TCP", "udp", "tcp"] = "UDP"
    enabled: bool = True


class CameraStartPayload(BaseModel):
    camera_id: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=128)
    source_type: Literal["rtsp", "file", "webcam"] = "rtsp"
    source_uri: str = Field(min_length=1, max_length=512)
    sample_every: int = Field(default=1, ge=1, le=30)
    environment: dict[str, Any] | None = None
    project_id: str = Field(default="default", max_length=64)


class CameraUpdatePayload(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    source_type: Literal["rtsp", "file", "webcam"] | None = None
    source_uri: str | None = Field(default=None, max_length=512)
    environment: dict[str, Any] | None = None
    project_id: str | None = Field(default=None, max_length=64)


@app.post("/api/frames")
def ingest_frame(frame: FrameIn, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """Accept one frame from the edge detector, run domain pack rules, persist time-series and alerts."""
    global LATEST
    try:
        result = domain_registry.process(frame)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    existing_keys = store.active_dedupe_keys([e.get("dedupe_key", "") for e in result["events"]])
    if frame.project_id != "default" and not store.get_project(frame.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    alerts = store.upsert_events(frame.camera_id, frame.timestamp, result["events"], domain=frame.domain,
                                 project_id=getattr(frame, "project_id", "default") or "default")
    new_alerts = [a for a in alerts if a.get("dedupe_key") not in existing_keys]
    if new_alerts:
        _notify_alert_channels(new_alerts)
    frame_snapshot = {
        "camera_id": frame.camera_id, "timestamp": frame.timestamp, "domain": frame.domain,
        "site_id": frame.site_id,
        "detections": [d.model_dump() for d in frame.detections],
        "environment": frame.environment.model_dump(),
        "sensors": [x.model_dump() for x in frame.sensors],
        "risk_score": result.get("risk_score"), "risk_level": result.get("risk_level"),
    }
    now = time.time()
    for alert in alerts:
        snap = dict(frame_snapshot)
        snap["evidence"] = alert.get("evidence", {})
        if _should_store_evidence(alert, snap, now):
            store.add_evidence(alert["id"], "frame", snap, ts=now)
    readings = store.record_sensor_readings(
        frame.camera_id, frame.timestamp, frame.sensors, domain=frame.domain, site_id=frame.site_id,
        project_id=getattr(frame, "project_id", "default") or "default",
    )
    result["sensor_readings_persisted"] = readings
    result["alerts"] = alerts
    result["project_id"] = getattr(frame, "project_id", "default") or "default"
    result["stats"] = (store.project_summary(frame.project_id)["alerts"]
                       if getattr(frame, "project_id", "default") not in ("", "default") else store.stats())
    _set_latest(result, getattr(frame, "project_id", "default") or "default")
    _bump_state()
    if alerts:
        store.audit("edge", "frame.alerts", "frame", frame.camera_id,
                    {"domain": frame.domain, "alerts": [a["id"] for a in alerts]})
    return result


def _camera_view(camera_id: str) -> dict[str, Any] | None:
    runtime = {c["camera_id"]: c for c in camera_manager.list_cameras()}
    for item in _merged_cameras(runtime):
        if item["camera_id"] == camera_id:
            return item
    return None


def _merged_cameras(runtime: dict[str, dict[str, Any]] | None = None,
                    project_id: str | None = None) -> list[dict[str, Any]]:
    runtime = runtime if runtime is not None else {c["camera_id"]: c for c in camera_manager.list_cameras()}
    runtime = dict(runtime)
    items: list[dict[str, Any]] = []
    for cfg in store.list_camera_configs(project_id=project_id):
        cid = cfg["camera_id"]
        r = runtime.pop(cid, None)
        items.append({
            **cfg,
            "running": bool(r and r.get("running")),
            "frames": r.get("frames", 0) if r else 0,
            "reconnects": r.get("reconnects", 0) if r else 0,
            "latest_counts": r.get("latest_counts", {}) if r else {},
            "started_at": r.get("started_at") if r else None,
            "last_error": r.get("last_error", "") if r else "",
            "registered": True,
        })
    if project_id and project_id != "default":
        runtime = {}
    for cid, r in runtime.items():
        items.append({
            "camera_id": cid, "name": cid, "source_type": r.get("source_type", ""),
            "source_uri": r.get("source_uri", ""), "is_active": bool(r.get("running")),
            "environment": {}, **r, "registered": False,
        })
    items.sort(key=lambda x: x["camera_id"])
    return items


@app.post("/api/cameras/start")
async def start_camera(body: CameraStartPayload, request: Request, _perm: dict[str, Any] = Depends(require_write_auth)) -> dict[str, Any]:
    """启动一路摄像头推理任务并登记到摄像头台账（RTSP / 文件 / 本地摄像头），按项目归属。"""
    if body.project_id and body.project_id != "default" and not store.get_project(body.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, body.project_id, need_write=True)
    try:
        ok = await camera_manager.start_camera(
            body.camera_id, body.source_type, body.source_uri,
            environment=body.environment, sample_every=body.sample_every,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=503, detail="摄像头连接失败或该 camera_id 已在运行")
    store.save_camera(
        body.camera_id, name=body.name or body.camera_id, source_type=body.source_type,
        source_uri=body.source_uri, is_active=True, environment=body.environment or {},
        project_id=body.project_id or "default",
    )
    store.audit(_perm.get("subject") or "api", "camera.start", "camera", body.camera_id,
                {"source_type": body.source_type, "source_uri": body.source_uri, "project_id": body.project_id or "default"})
    return {"camera": _camera_view(body.camera_id)}


@app.post("/api/cameras/restore")
async def restore_cameras(_perm: dict[str, Any] = Depends(require_write_auth)) -> dict[str, Any]:
    """按台账中 is_active=true 的配置恢复摄像头任务（重启后手动/脚本调用）。"""
    started: list[str] = []
    failed: list[dict[str, str]] = []
    for cfg in store.list_camera_configs():
        if not cfg.get("is_active"):
            continue
        cid = cfg["camera_id"]
        if camera_manager.get(cid) and camera_manager.get(cid).task and not camera_manager.get(cid).task.done():
            started.append(cid)
            continue
        try:
            ok = await camera_manager.start_camera(
                cid, cfg["source_type"], cfg["source_uri"], environment=cfg.get("environment") or {},
            )
            if ok:
                started.append(cid)
            else:
                failed.append({"camera_id": cid, "error": "连接失败"})
        except Exception as exc:  # noqa: BLE001
            failed.append({"camera_id": cid, "error": f"{type(exc).__name__}: {exc}"})
    return {"started": started, "failed": failed, "items": _merged_cameras()}


@app.post("/api/cameras/{camera_id}/start")
async def start_registered_camera(
    camera_id: str, request: Request, sample_every: int = 1, _perm: dict[str, Any] = Depends(require_write_auth),
) -> dict[str, Any]:
    """按已登记配置启动摄像头。"""
    cfg = store.get_camera_config(camera_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="摄像头配置不存在")
    _ensure_project_access(request, cfg.get("project_id"), need_write=True)
    try:
        ok = await camera_manager.start_camera(
            camera_id, cfg["source_type"], cfg["source_uri"],
            environment=cfg.get("environment") or {}, sample_every=sample_every,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=503, detail="摄像头连接失败或已在运行")
    store.set_camera_active(camera_id, True)
    return {"camera": _camera_view(camera_id)}


@app.put("/api/cameras/{camera_id}")
async def update_camera_config(
    camera_id: str, body: CameraUpdatePayload, request: Request, _perm: dict[str, Any] = Depends(require_write_auth),
) -> dict[str, Any]:
    cfg = store.get_camera_config(camera_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="摄像头配置不存在")
    _ensure_project_access(request, cfg.get("project_id"), need_write=True)
    if body.project_id is not None:
        if body.project_id != "default" and not store.get_project(body.project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        _ensure_project_access(request, body.project_id, need_write=True)
    entry = camera_manager.get(camera_id)
    if entry is not None and entry.task is not None and not entry.task.done():
        raise HTTPException(status_code=409, detail="摄像头运行中，请先停止再修改配置")
    updated = store.save_camera(
        camera_id,
        name=body.name if body.name is not None else cfg.get("name", camera_id),
        source_type=body.source_type if body.source_type is not None else cfg.get("source_type", "rtsp"),
        source_uri=body.source_uri if body.source_uri is not None else cfg.get("source_uri", ""),
        is_active=bool(cfg.get("is_active")),
        environment=body.environment if body.environment is not None else cfg.get("environment") or {},
        project_id=body.project_id if body.project_id is not None else (cfg.get("project_id") or "default"),
    )
    return {"camera": updated}


@app.delete("/api/cameras/{camera_id}")
async def delete_camera_config(camera_id: str, request: Request, _perm: dict[str, Any] = Depends(require_write_auth)) -> dict[str, Any]:
    cfg = store.get_camera_config(camera_id)
    _ensure_project_access(request, (cfg or {}).get("project_id"), need_write=True)
    await camera_manager.stop_camera(camera_id)
    deleted = store.delete_camera_config(camera_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="摄像头配置不存在")
    return {"camera_id": camera_id, "deleted": True}


@app.post("/api/cameras/{camera_id}/stop")
async def stop_camera(camera_id: str, request: Request, _perm: dict[str, Any] = Depends(require_write_auth)) -> dict[str, Any]:
    cfg = store.get_camera_config(camera_id)
    _ensure_project_access(request, (cfg or {}).get("project_id"), need_write=True)
    stopped = await camera_manager.stop_camera(camera_id)
    store.set_camera_active(camera_id, False)
    return {"camera_id": camera_id, "stopped": stopped}


@app.get("/api/cameras")
def list_cameras(project_id: str | None = None) -> dict[str, Any]:
    items = _merged_cameras(project_id=project_id)
    return {"items": items, "count": len(items), "running": sum(1 for c in items if c.get("running")),
            "project_id": project_id or ""}


@app.websocket("/api/cameras/{camera_id}/counts/ws")
async def camera_counts_ws(websocket: WebSocket, camera_id: str) -> None:
    """WebSocket 实时推送某路摄像头计数与风险分（对应 Construction-PPE 的 WS 广播）。"""
    await websocket.accept()
    queue = camera_manager.subscribe(camera_id)
    try:
        latest = camera_manager.get(camera_id)
        if latest is not None and latest.latest_counts:
            await websocket.send_json({"camera_id": camera_id, "counts": latest.latest_counts, "heartbeat": False})
        while True:
            try:
                counts = await asyncio.wait_for(queue.get(), timeout=15.0)
                await websocket.send_json({"camera_id": camera_id, "counts": counts, "heartbeat": False})
            except asyncio.TimeoutError:
                await websocket.send_json({"camera_id": camera_id, "counts": {}, "heartbeat": True})
    except WebSocketDisconnect:
        pass
    finally:
        camera_manager.unsubscribe(camera_id, queue)


@app.get("/api/cameras/{camera_id}/clips")
def camera_clips(camera_id: str) -> dict[str, Any]:
    items = camera_manager.list_clips(camera_id)
    return {"camera_id": camera_id, "items": items, "count": len(items)}


@app.get("/api/cameras/{camera_id}/clips/{name}")
def camera_clip_file(camera_id: str, name: str) -> FileResponse:
    path = camera_manager.resolve_clip(camera_id, name)
    if path is None:
        raise HTTPException(status_code=404, detail="证据片段不存在")
    media = "video/mp4" if path.suffix.lower() == ".mp4" else "image/jpeg"
    return FileResponse(path, media_type=media, filename=path.name)


@app.get("/api/cameras/{camera_id}/snapshot")
def camera_snapshot(camera_id: str) -> Response:
    frame = camera_manager.get_latest_frame(camera_id)
    if not frame:
        raise HTTPException(status_code=404, detail="摄像头无可用画面")
    return Response(content=frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/cameras/{camera_id}/stream")
async def camera_stream(camera_id: str) -> StreamingResponse:
    # 摄像头刚启动时首帧推理可能尚未完成：等待最多 6 秒再决定是否 404，避免前端 MJPEG 首次请求误失败
    for _ in range(60):
        if camera_manager.get_latest_frame(camera_id) is not None:
            break
        await asyncio.sleep(0.1)
    if camera_manager.get_latest_frame(camera_id) is None:
        raise HTTPException(status_code=404, detail="摄像头无可用画面")

    async def mjpeg():
        boundary = b"--frame\r\n"
        while True:
            frame = camera_manager.get_latest_frame(camera_id)
            if frame:
                yield boundary + b"Content-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n"
            else:
                break
            await asyncio.sleep(0.1)

    return StreamingResponse(mjpeg(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.get("/api/cameras/{camera_id}/result")
def camera_result(camera_id: str) -> dict[str, Any]:
    result = camera_manager.get_latest_result(camera_id)
    if result is None:
        raise HTTPException(status_code=404, detail="摄像头尚无检测结果")
    return result


@app.get("/api/state")
def latest_state() -> dict[str, Any]:
    latest = _get_latest()
    if latest is None:
        return {"message": "尚未接收到视频检测帧", "alerts": store.list_alerts(), "stats": store.stats()}
    return {**latest, "alerts": store.list_alerts(), "stats": store.stats()}


@app.get("/api/risk/forecast")
def risk_forecast(horizon_hours: float = 1.0, project_id: str = "default") -> dict[str, Any]:
    """R-15 可解释风险预测：未来 1h/4h 高风险升级概率与驱动因素（可按项目过滤）。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    return _risk_forecast(max(1.0, min(4.0, float(horizon_hours or 1.0))), project_id=project_id)


@app.get("/api/reports/periodic")
def periodic_report(days: int = 7, format: str = "json", project_id: str = "default"):
    """R-16 周期监测报告：周报/月报 JSON 或 Markdown 下载（可按项目过滤）。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    payload = build_periodic_report(store, days=days, latest=_latest_for_project(project_id), project_id=project_id or "default")
    if str(format or "").lower() in {"md", "markdown"}:
        filename = f"pitsentinel_periodic_{int(payload['period']['days'])}d.md"
        return PlainTextResponse(
            render_markdown(payload), media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return payload


@app.get("/api/diagnostics")
def diagnostics(project_id: str = "default") -> dict[str, Any]:
    """R-17 设备/通信/存储健康诊断中心（可按项目过滤监测点）。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    ready = readiness()
    checks = ready.get("checks", {})
    cams = camera_manager.list_cameras()
    running_cams = sum(1 for c in cams if c.get("running"))
    err_cams = [c.get("camera_id") for c in cams if c.get("last_error")]
    try:
        sensors = store.sensor_overview(hours=24, project_id=project_id or "default")
    except Exception:  # noqa: BLE001
        sensors = []
    danger = sum(1 for s in sensors if s.get("tone") == "danger")
    warn = sum(1 for s in sensors if s.get("tone") == "warn")
    assets = store.asset_stats()
    items: list[dict[str, Any]] = []
    def add(key: str, name: str, status: str, detail: str, action: str = ""):
        items.append({"key": key, "name": name, "status": status, "detail": detail, "action": action})
    db_ok = bool(checks.get("database", {}).get("ok"))
    add("database", "SQLite 主库", "ok" if db_ok else "error", f"路径 {checks.get('database', {}).get('path', '-')}", "" if db_ok else "检查数据库文件权限/磁盘")
    add("agent", "Agent 服务", "ok" if checks.get("agent", {}).get("ok") else "warn", f"模型配置 {'是' if checks.get('agent', {}).get('model_configured') else '否（规则降级可用）'}", "")
    add("object_store", "证据对象存储", "ok" if checks.get("object_store", {}).get("ok") else "error", str(checks.get("object_store", {}).get("error") or "可用"), "" if checks.get("object_store", {}).get("ok") else "检查 S3/本地对象目录")
    add("cameras", "摄像头接入", "warn" if err_cams else ("ok" if running_cams else "idle"), f"运行中 {running_cams}/{len(cams)} 路" + (f"；错误：{', '.join(str(x) for x in err_cams[:3])}" if err_cams else ""), "检查摄像头台账与 RTSP 连通性" if err_cams else "")
    add("sensors", "监测点状态", "error" if danger else ("warn" if warn else "ok"), f"超限 {danger} 个 · 关注 {warn} 个 · 共 {len(sensors)} 个", "复核超限测点并加密巡检" if danger else "")
    add("assets", "设备心跳台账", "warn" if assets.get("offline") or assets.get("stale") else "ok", f"在线 {assets.get('online', 0)} · 延迟 {assets.get('stale', 0)} · 离线 {assets.get('offline', 0)}", "排查离线/延迟设备心跳" if assets.get("offline") or assets.get("stale") else "")
    mqtt_status = checks.get("mqtt", {})
    add("mqtt", "MQTT 传感器通道", "ok" if mqtt_status.get("ok") else "warn", f"{'已连接' if mqtt_status.get('connected') else ('已配置未连接' if mqtt_status.get('enabled') else '未启用')} · 消息 {mqtt_status.get('messages_received', 0)}", "检查 broker 可达性与账号" if (mqtt_status.get("enabled") and not mqtt_status.get("connected")) else "")
    sb = checks.get("state_backend", {})
    add("state_backend", "多 worker 状态后端", "ok" if sb.get("ok") else "error", f"{sb.get('kind', 'memory')} · {'可用' if sb.get('ok') else '异常'}", "" if sb.get("ok") else "检查 PITSENTINEL_STATE_BACKEND 配置")
    try:
        disk = shutil.disk_usage(str(Path(store.path).resolve().parent))
        used_pct = round((disk.used / max(1, disk.total)) * 100, 1)
        add("disk", "磁盘空间", "warn" if used_pct >= 85 else "ok", f"已用 {used_pct}% · 剩余 {round(disk.free / 1024 / 1024 / 1024, 1)} GB", "清理临时文件/归档大文件" if used_pct >= 85 else "")
    except Exception:  # noqa: BLE001
        pass
    if any(i["status"] == "error" for i in items):
        overall = "error"
    elif any(i["status"] == "warn" for i in items):
        overall = "warn"
    else:
        overall = "ok"
    return {"status": overall, "version": app.version, "generated_at": time.time(), "items": items,
            "project_id": project_id or "default",
            "summary": {"ok": sum(1 for i in items if i["status"] == "ok"), "warn": sum(1 for i in items if i["status"] == "warn"),
                        "error": sum(1 for i in items if i["status"] == "error"), "idle": sum(1 for i in items if i["status"] == "idle")}}


@app.get("/api/bim/components")
def bim_components(project_id: str = "default") -> dict[str, Any]:
    """R-18 BIM 构件—监测点—摄像头—告警映射台账（优先使用已导入的 IFC 构件，可按项目过滤）。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    return build_bim_ledger(store, camera_list=camera_manager.list_cameras(), project_id=project_id or "default")


@app.get("/api/bim/bindings")
def list_bim_bindings(project_id: str | None = None) -> dict[str, Any]:
    return {"items": store.list_bim_bindings(project_id=project_id), "project_id": project_id or "", "ts": time.time()}


@app.put("/api/bim/bindings/{component_id}")
def put_bim_binding(component_id: str, payload: BimBindingIn, request: Request, project_id: str = "default",
                    _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """绑定 IFC/配置构件到监测点、摄像头与风险规则（按项目隔离）；写入后 BIM 台账生效。"""
    pid = project_id or "default"
    if pid != "default" and not store.get_project(pid):
        raise HTTPException(status_code=404, detail="项目不存在")
    current = build_bim_ledger(store, camera_list=[], project_id=pid)
    ids = {str(i.get("component_id")) for i in current.get("items", [])}
    if component_id not in ids:
        raise HTTPException(status_code=404, detail="构件不存在于当前 BIM 台账")
    if payload.risk_rules:
        allowed_rules = {"cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain"}
        bad = [r for r in payload.risk_rules if r not in allowed_rules]
        if bad:
            raise HTTPException(status_code=400, detail=f"未知风险规则：{', '.join(bad)}")
    binding = store.set_bim_binding(component_id, payload.sensor_ids, payload.camera_ids, payload.risk_rules,
                                    project_id=pid)
    store.audit("api", "bim.binding.upsert", "bim_binding", component_id,
                {"project_id": pid, "sensor_ids": payload.sensor_ids, "camera_ids": payload.camera_ids,
                 "risk_rules": payload.risk_rules}, trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": binding}


@app.delete("/api/bim/bindings/{component_id}")
def delete_bim_binding(component_id: str, project_id: str = "default",
                       _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    pid = project_id or "default"
    if not store.delete_bim_binding(component_id, project_id=pid):
        raise HTTPException(status_code=404, detail="绑定不存在")
    store.audit("api", "bim.binding.delete", "bim_binding", component_id, {"project_id": pid})
    return {"ok": True}


@app.get("/api/projects/{project_id}/retention")
def get_project_retention(project_id: str, request: Request) -> dict[str, Any]:
    if project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, project_id)
    return {"project_id": project_id, "policy": store.get_project_retention(project_id)}


@app.put("/api/projects/{project_id}/retention")
def put_project_retention(project_id: str, payload: RetentionPolicyIn, request: Request,
                          _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, project_id, need_write=True)
    try:
        policy = store.set_project_retention(project_id, payload.days_alerts, payload.days_sensors,
                                             payload.days_audit, payload.days_evidence)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "retention.policy.update", "project", project_id,
                {"project_id": project_id, "policy": payload.model_dump()}, trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "policy": policy}


@app.post("/api/admin/retention/cleanup")
def retention_cleanup(payload: RetentionIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """按保留策略清理历史数据；dry_run 默认 true。传 project_id 时未显式指定的天数沿用该项目已保存策略。"""
    pid = payload.project_id
    days = payload.model_dump()
    if pid:
        if pid != "default" and not store.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        _ensure_project_access(request, pid, need_write=True)
        saved = store.get_project_retention(pid)
        for k in ("days_alerts", "days_sensors", "days_audit", "days_evidence"):
            if k not in payload.model_fields_set:
                days[k] = int(saved.get(k) or days[k])
    result = store.cleanup_retention(days_alerts=days["days_alerts"], days_sensors=days["days_sensors"],
                                     days_audit=days["days_audit"], days_evidence=days["days_evidence"],
                                     dry_run=payload.dry_run, project_id=pid)
    if not payload.dry_run:
        store.audit("api", "retention.cleanup", "retention", pid or "", {"counts": result.get("counts", {}),
                    "days": {k: days[k] for k in ("days_alerts", "days_sensors", "days_audit", "days_evidence")},
                    "project_id": pid or ""}, trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, **result}


@app.post("/api/bim/ifc/import")
def bim_ifc_import(payload: IfcImportPayload, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """R-19 导入并解析真实 IFC STEP 文本，按项目替换当前 IFC 构件台账。"""
    if payload.project_id and payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        result = parse_ifc_text(payload.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    info = store.save_ifc_import(result, filename=payload.filename or "upload.ifc",
                                 project_id=payload.project_id or "default")
    store.audit("api", "ifc.import", "ifc_import", str(info["import_id"]),
                {"filename": info["filename"], "components": info["component_count"], "schema": result.get("schema")},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, **info, "schema": result.get("schema"), "project_name": result.get("project_name"),
            "storeys": result.get("storeys") or [], "counts": result.get("counts") or {},
            "preview": (result.get("components") or [])[:20]}


@app.get("/api/bim/ifc/imports")
def bim_ifc_imports(limit: int = 20, project_id: str = "default") -> dict[str, Any]:
    pid = project_id or "default"
    return {"project_id": pid,
            "imports": store.list_ifc_imports(limit=max(1, min(limit, 100)), project_id=pid),
            "component_count": len(store.list_ifc_components(project_id=pid))}


@app.delete("/api/bim/ifc/imports")
def bim_ifc_clear(project_id: str = "default", _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    pid = project_id or "default"
    store.clear_ifc_imports(pid)
    store.audit("api", "ifc.clear", "ifc_import", pid, {"project_id": pid})
    return {"ok": True, "project_id": pid}


@app.get("/api/personnel")
def list_personnel(project_id: str | None = None, status: str | None = None) -> dict[str, Any]:
    items = store.list_personnel(project_id=project_id, status=status)
    return {"items": items, "summary": store.personnel_summary(project_id=project_id), "ts": time.time()}


@app.post("/api/personnel")
def create_personnel(payload: PersonnelIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.create_personnel(payload.project_id, payload.name, role_type=payload.role_type, team=payload.team,
                                      phone=payload.phone, id_card_last4=payload.id_card_last4)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "personnel.create", "personnel", str(item["id"]), {"project_id": item["project_id"]})
    return {"ok": True, "item": item}


@app.patch("/api/personnel/{pid}")
def update_personnel(pid: int, payload: PersonnelUpdateIn, request: Request,
                     _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store._hse_row("personnel", pid)  # noqa: SLF001
    if existing is None:
        raise HTTPException(status_code=404, detail="人员不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        item = store._hse_update("personnel", pid, payload.model_dump(exclude_unset=True), store.PERSONNEL_COLS - {"project_id"})  # noqa: SLF001
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "item": item}


@app.post("/api/personnel/{pid}/certificates")
def add_certificate(pid: int, payload: CertificateIn, request: Request,
                    _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    person = store._hse_row("personnel", pid)  # noqa: SLF001
    if person is None:
        raise HTTPException(status_code=404, detail="人员不存在")
    _ensure_project_access(request, person.get("project_id"), need_write=True)
    try:
        item = store.add_certificate(pid, payload.cert_type, payload.cert_no, payload.issued_at, payload.expires_at, payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "certificate.create", "certificate", str(item["id"]), {"project_id": item["project_id"], "personnel_id": pid})
    return {"ok": True, "item": item}


@app.get("/api/personnel/{pid}/certificates")
def list_person_certificates(pid: int, days: int = 30) -> dict[str, Any]:
    return {"items": store.list_certificates(personnel_id=pid, days=days)}


@app.delete("/api/certificates/{cid}")
def delete_certificate(cid: int, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    cert = store.get_certificate(cid)
    if cert is None:
        raise HTTPException(status_code=404, detail="证书记录不存在")
    _ensure_project_access(request, cert.get("project_id"), need_write=True)
    store.delete_certificate(cid)
    return {"ok": True}


@app.get("/api/certificates/expiring")
def expiring_certificates(days: int = 30, project_id: str | None = None) -> dict[str, Any]:
    return {"items": store.expiring_certificates(days=days, project_id=project_id), "days": days}


@app.post("/api/personnel/{pid}/training")
def add_training(pid: int, payload: TrainingIn, request: Request,
                 _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    person = store._hse_row("personnel", pid)  # noqa: SLF001
    if person is None:
        raise HTTPException(status_code=404, detail="人员不存在")
    _ensure_project_access(request, person.get("project_id"), need_write=True)
    item = store.add_training(pid, payload.training_type, payload.title, payload.trained_at, payload.trainer,
                              payload.hours, payload.evidence_note)
    return {"ok": True, "item": item}


@app.get("/api/personnel/{pid}/training")
def list_person_training(pid: int) -> dict[str, Any]:
    return {"items": store.list_training(personnel_id=pid)}


@app.get("/api/inspections")
def list_inspections(project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
    return {"items": store.list_inspections(project_id=project_id, limit=limit)}


@app.post("/api/inspections")
def create_inspection(payload: InspectionIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.create_inspection(payload.project_id, payload.title, payload.template_code, payload.inspector,
                                       payload.location, [i.model_dump() for i in payload.items], payload.signature, payload.inspected_at)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "inspection.create", "inspection", str(item["id"]),
                {"project_id": item["project_id"], "findings": item["findings_count"]})
    return {"ok": True, "item": item}


@app.get("/api/inspections/{iid}")
def get_inspection(iid: int) -> dict[str, Any]:
    item = store.get_inspection(iid)
    if item is None:
        raise HTTPException(status_code=404, detail="巡检记录不存在")
    return {"item": item}


@app.get("/api/hazards")
def list_hazards(project_id: str | None = None, status: str | None = None, limit: int = 200) -> dict[str, Any]:
    return {"items": store.list_hazards(project_id=project_id, status=status, limit=limit)}


@app.post("/api/hazards")
def create_hazard(payload: HazardIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.create_hazard(payload.project_id, payload.title, payload.category, payload.likelihood, payload.severity,
                                   payload.controls, payload.source_type, payload.source_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "hazard.create", "hazard", str(item["id"]), {"project_id": item["project_id"], "risk_level": item["risk_level"]})
    return {"ok": True, "item": item}


@app.patch("/api/hazards/{hid}")
def update_hazard(hid: int, payload: HazardUpdateIn, request: Request,
                  _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store._hse_row("hazards", hid)  # noqa: SLF001
    if existing is None:
        raise HTTPException(status_code=404, detail="危险源不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        item = store.update_hazard(hid, payload.model_dump(exclude_unset=True))
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "item": item}


@app.get("/api/work-permits")
def list_work_permits(project_id: str | None = None, status: str | None = None, limit: int = 200) -> dict[str, Any]:
    return {"items": store.list_permits(project_id=project_id, status=status, limit=limit)}


@app.post("/api/work-permits")
def create_work_permit(payload: PermitIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.create_permit(payload.project_id, payload.permit_type, payload.title, payload.location,
                                   payload.applicant, payload.approver, payload.valid_from, payload.valid_to, payload.conditions)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "permit.create", "work_permit", str(item["id"]), {"project_id": item["project_id"], "type": item["permit_type"]})
    return {"ok": True, "item": item}


@app.post("/api/work-permits/{pid}/decision")
def decide_work_permit(pid: int, payload: PermitDecisionIn, request: Request,
                       _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store._hse_row("work_permits", pid)  # noqa: SLF001
    if existing is None:
        raise HTTPException(status_code=404, detail="作业票不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        item = store.decide_permit(pid, payload.decision, payload.approver, payload.conditions)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit(payload.approver or "api", f"permit.{payload.decision}", "work_permit", str(pid),
                {"project_id": item.get("project_id"), "status": item.get("status")})
    return {"ok": True, "item": item}


@app.get("/api/incidents")
def list_hse_incidents(project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
    return {"items": store.list_incidents(project_id=project_id, limit=limit)}


@app.post("/api/incidents")
def create_hse_incident(payload: IncidentIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.create_incident(payload.project_id, payload.title, payload.level, payload.location,
                                     payload.occurred_at, payload.description, payload.timeline)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "incident.create", "incident", str(item["id"]), {"project_id": item["project_id"], "level": item["level"]})
    return {"ok": True, "item": item}


@app.patch("/api/incidents/{iid}")
def update_hse_incident(iid: int, payload: IncidentUpdateIn, request: Request,
                        _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store._hse_row("incidents", iid)  # noqa: SLF001
    if existing is None:
        raise HTTPException(status_code=404, detail="事故记录不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        item = store.update_incident(iid, payload.model_dump(exclude_unset=True))
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "item": item}


def _build_reminders(project_id: str | None, days: int) -> dict[str, Any]:
    now = time.time()
    certs = store.expiring_certificates(days=days, project_id=project_id)
    overdue = [w for w in store.list_work_orders(project_id=project_id, limit=500)
               if w.get("status") != "closed" and w.get("due_at") is not None and float(w["due_at"]) < now]
    permits = [p for p in store.list_permits(project_id=project_id, limit=500)
               if p.get("status") == "approved" and p.get("valid_to") and float(p["valid_to"]) <= now + days * 86400]
    return {"generated_at": now, "project_id": project_id or "", "days": days,
            "certificates": certs, "overdue_work_orders": overdue, "expiring_permits": permits,
            "counts": {"certificates": len(certs), "overdue_work_orders": len(overdue), "expiring_permits": len(permits)},
            "total": len(certs) + len(overdue) + len(permits)}


@app.post("/api/cameras/{camera_id}/probe")
async def probe_camera_stream(camera_id: str, request: Request,
                              _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """R-30 代码侧 RTSP 探测：用 ffprobe 验证已登记摄像头流可读与编码参数。"""
    cfg = store.get_camera_config(camera_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail="摄像头配置不存在")
    _ensure_project_access(request, cfg.get("project_id"), need_write=True)
    uri = str(cfg.get("source_uri") or "")
    if not (uri.startswith("rtsp://") or uri.startswith("rtsps://")):
        raise HTTPException(status_code=400, detail="该摄像头不是 RTSP 源，无法探测")
    result = await asyncio.to_thread(probe_rtsp, uri, 8.0)
    store.audit("api", "camera.probe", "camera", camera_id,
                {"project_id": cfg.get("project_id") or "default", "ok": result.get("ok"), "error": result.get("error", "")},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"camera_id": camera_id, "project_id": cfg.get("project_id") or "default", **result}


@app.get("/api/reminders")
def reminders(project_id: str | None = None, days: int = 30) -> dict[str, Any]:
    """到期/逾期提醒聚合：证书到期、工单逾期、作业票即将到期。"""
    return _build_reminders(project_id, days)


@app.post("/api/reminders/dispatch")
def dispatch_reminders(payload: ReminderDispatchIn, request: Request,
                       _perm: dict[str, Any] = Depends(require_permission("alert.transition"))) -> dict[str, Any]:
    """把提醒聚合结果通过 Webhook 外发；未配置提醒/告警 Webhook 时 delivered=0。"""
    if payload.project_id and payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    if payload.project_id:
        _ensure_project_access(request, payload.project_id, need_write=True)
    data = _build_reminders(payload.project_id, payload.days)
    delivered = 0
    if not payload.dry_run:
        delivered = reminder_notifier.notify_sync(payload.project_id or "default", payload.days, data)
        store.audit(str(_perm.get("subject") or "api"), "reminders.dispatch", "reminders", payload.project_id or "default",
                    {"project_id": payload.project_id or "default", "counts": data["counts"], "delivered": delivered},
                    trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "dry_run": payload.dry_run, "enabled": bool(reminder_notifier.enabled),
            "delivered": 0 if payload.dry_run else delivered, "counts": data["counts"], "total": data["total"],
            "project_id": payload.project_id or "default", "days": payload.days}


@app.get("/api/regulatory/codes")
def regulatory_codes() -> dict[str, Any]:
    return {"region": "浙江省“智安工兵”", "codes": ZHEJIANG_RSK, "count": len(ZHEJIANG_RSK),
            "rule_mapping": {"ppe": ["RSK-005"], "surcharge": ["RSK-012"], "edge": ["RSK-013", "RSK-018"]},
            "note": "仅本地编码映射，submission_status 恒为 not_submitted；不代表已上报监管平台。"}


@app.get("/api/regulatory/export")
def regulatory_export_api(project_id: str = "default", format: str = "json") -> Any:
    alerts = store.list_alerts(project_id=project_id)
    records = regulatory_export(alerts, project_id=project_id)
    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["project_id", "alert_id", "rule", "title", "severity", "status", "rsk_codes", "rsk_names", "submission_status"])
        for r in records:
            writer.writerow([r["project_id"], r["alert_id"], r["rule"], r["title"], r["severity"], r["status"],
                             ";".join(x["code"] for x in r["rsk_codes"]), ";".join(x["name"] for x in r["rsk_codes"]),
                             r["submission_status"]])
        return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": "attachment; filename=regulatory_export.csv"})
    return {"project_id": project_id, "records": records, "count": len(records),
            "submission_status": "not_submitted", "note": "本地映射导出，未向监管平台上报。"}


@app.get("/api/projects")
def list_projects(request: Request) -> dict[str, Any]:
    items = store.list_projects()
    if _auth_configured():
        ctx = resolve_auth_context(request.headers.get("authorization"), request.headers.get("x-api-key"), enforce=False)
        if ctx.get("role") != "admin" or not ctx.get("authenticated"):
            allowed = {"default"}
            if ctx.get("authenticated"):
                allowed |= store.member_project_ids(str(ctx.get("subject") or ""))
                claims = ctx.get("projects") or {}
                if isinstance(claims, dict):
                    if "*" in claims:
                        allowed |= {p["id"] for p in items}
                    else:
                        allowed |= set(claims.keys())
            items = [p for p in items if p["id"] in allowed]
    summaries = {}
    for p in items:
        summaries[p["id"]] = store.project_summary(p["id"])
    return {"items": items, "summaries": summaries, "ts": time.time()}


@app.post("/api/projects")
def create_project(payload: ProjectIn, request: Request, _perm: dict[str, Any] = Depends(require_permission("admin"))) -> dict[str, Any]:
    try:
        item = store.upsert_project(payload.id, payload.name, code=payload.code, location=payload.location,
                                    owner=payload.owner, status=payload.status, meta=payload.meta)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "project.upsert", "project", payload.id, {"name": item["name"]},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": item, "summary": store.project_summary(payload.id)}


@app.get("/api/projects/{project_id}/members")
def list_project_members(project_id: str, _perm: dict[str, Any] = Depends(require_permission("admin"))) -> dict[str, Any]:
    if project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    return {"project_id": project_id, "items": store.list_project_members(project_id)}


@app.post("/api/projects/{project_id}/members")
def upsert_project_member(project_id: str, payload: ProjectMemberIn, request: Request,
                          _perm: dict[str, Any] = Depends(require_permission("admin"))) -> dict[str, Any]:
    if project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    try:
        item = store.upsert_project_member(project_id, payload.subject, payload.role)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit(str(_perm.get("subject") or "api"), "project.member.upsert", "project", project_id,
                {"member": item["subject"], "role": item["role"]}, trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": item, "items": store.list_project_members(project_id)}


@app.delete("/api/projects/{project_id}/members/{subject}")
def delete_project_member(project_id: str, subject: str, _perm: dict[str, Any] = Depends(require_permission("admin"))) -> dict[str, Any]:
    if not store.delete_project_member(project_id, subject):
        raise HTTPException(status_code=404, detail="成员不存在")
    store.audit(str(_perm.get("subject") or "api"), "project.member.delete", "project", project_id, {"member": subject})
    return {"ok": True, "items": store.list_project_members(project_id)}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, _perm: dict[str, Any] = Depends(require_permission("admin"))) -> dict[str, Any]:
    try:
        ok = store.delete_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="项目不存在")
    store.audit("api", "project.delete", "project", project_id, {})
    return {"ok": True}


@app.get("/api/gb28181/channels")
def list_gb28181_channels(project_id: str | None = None) -> dict[str, Any]:
    items = store.list_gb28181_channels(project_id=project_id)
    return {"items": items, "total": len(items), "protocol": "GB/T 28181", "signaling": "registry_only",
            "note": "本接口仅维护国标通道台账与心跳状态，不实现 SIP 信令/媒体流网关；接入实际网关时由网关回写心跳与流地址。"}


@app.post("/api/gb28181/channels")
def upsert_gb28181_channel(payload: GB28181ChannelIn, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    try:
        item = store.upsert_gb28181_channel(payload.channel_id, payload.device_id, name=payload.name,
                                            project_id=payload.project_id, parent_id=payload.parent_id,
                                            gateway_host=payload.gateway_host, gateway_port=payload.gateway_port,
                                            transport=payload.transport, enabled=payload.enabled)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "gb28181.upsert", "gb28181_channel", payload.channel_id,
                {"device_id": payload.device_id, "project_id": payload.project_id},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": item}


@app.post("/api/gb28181/channels/{channel_id}/heartbeat")
def heartbeat_gb28181_channel(channel_id: str, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store.get_gb28181_channel(channel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="通道不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    item = store.heartbeat_gb28181_channel(channel_id)
    return {"ok": True, "item": item}


@app.delete("/api/gb28181/channels/{channel_id}")
def delete_gb28181_channel(channel_id: str, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    existing = store.get_gb28181_channel(channel_id)
    if not existing:
        raise HTTPException(status_code=404, detail="通道不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    store.delete_gb28181_channel(channel_id)
    store.audit("api", "gb28181.delete", "gb28181_channel", channel_id, {"project_id": existing.get("project_id")})
    return {"ok": True}


@app.get("/api/work-orders")
def list_work_orders(status: str | None = None, alert_id: str | None = None,
                     project_id: str = "default", limit: int = 200) -> dict[str, Any]:
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    rows = store.list_work_orders(status=status, alert_id=alert_id, project_id=project_id or "default",
                                  limit=max(1, min(limit, 500)))
    return {"items": rows, "stats": store.work_order_stats(project_id=project_id or "default"), "ts": time.time()}


@app.post("/api/work-orders")
def create_work_order(payload: WorkOrderCreate, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    if payload.alert_id and not store.get_alert(payload.alert_id):
        raise HTTPException(status_code=404, detail="关联告警不存在")
    if payload.project_id and payload.project_id != "default" and not store.get_project(payload.project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    _ensure_project_access(request, payload.project_id, need_write=True)
    order = store.create_work_order(payload.title, alert_id=payload.alert_id, project_id=payload.project_id,
                                    priority=payload.priority, assignee=payload.assignee,
                                    due_at=payload.due_at, notes=payload.notes,
                                    source_type=payload.source_type, source_id=payload.source_id,
                                    evidence_before=payload.evidence_before, evidence_after=payload.evidence_after)
    store.audit("api", "work_order.create", "work_order", str(order["id"]),
                {"title": order["title"], "alert_id": order["alert_id"], "project_id": order.get("project_id") or "default"},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": order, "stats": store.work_order_stats(project_id=order.get("project_id") or "default")}


@app.post("/api/work-orders/{order_id}/verify")
def verify_work_order(order_id: int, payload: WorkOrderVerifyIn, request: Request,
                      _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """CAPA 整改复核：复核人确认后关闭工单；可补充整改后照片/证据地址。"""
    existing = store.get_work_order(order_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        order = store.verify_work_order(order_id, payload.verified_by, notes=payload.notes, evidence_after=payload.evidence_after)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit(payload.verified_by, "work_order.verify", "work_order", str(order_id),
                {"project_id": order.get("project_id"), "notes": payload.notes}, trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": order, "stats": store.work_order_stats(project_id=order.get("project_id") or "default")}


@app.post("/api/work-orders/from-alert/{alert_id}")
def create_work_order_from_alert(alert_id: str, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    alert = store.get_alert(alert_id)
    if not alert:
        raise HTTPException(status_code=404, detail="告警不存在")
    _ensure_project_access(request, alert.get("project_id"), need_write=True)
    existing = [w for w in store.list_work_orders(alert_id=alert_id) if w.get("status") != "closed"]
    if existing:
        return {"ok": True, "item": existing[0], "existing": True,
                "stats": store.work_order_stats(project_id=existing[0].get("project_id") or "default")}
    title = f"处置告警：{alert.get('title') or alert_id}"
    order = store.create_work_order(title, alert_id=alert_id, project_id=str(alert.get("project_id") or "default"),
                                    priority="high" if alert.get("severity") == "high" else "medium")
    store.audit("api", "work_order.from_alert", "work_order", str(order["id"]), {"alert_id": alert_id})
    return {"ok": True, "item": order, "existing": False,
            "stats": store.work_order_stats(project_id=order.get("project_id") or "default")}


@app.patch("/api/work-orders/{order_id}")
def update_work_order(order_id: int, payload: WorkOrderUpdate, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    changes = payload.model_dump(exclude_unset=True)
    existing = store.get_work_order(order_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="工单不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    if changes.get("project_id"):
        _ensure_project_access(request, changes.get("project_id"), need_write=True)
    try:
        order = store.update_work_order(order_id, changes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="工单不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.audit("api", "work_order.update", "work_order", str(order_id), changes,
                trace_id=getattr(request.state, "trace_id", ""))
    return {"ok": True, "item": order, "stats": store.work_order_stats()}


@app.get("/api/alerts")
def list_alerts(
    status: str | None = None, domain: str | None = None, camera_id: str | None = None,
    severity: str | None = None, since: float | None = None, until: float | None = None,
    limit: int | None = None, offset: int = 0, project_id: str | None = None,
) -> dict[str, Any]:
    rows = store.list_alerts(status, project_id=project_id)
    if domain:
        rows = [a for a in rows if a.get("domain") == domain]
    if camera_id:
        rows = [a for a in rows if a.get("camera_id") == camera_id]
    if severity:
        rows = [a for a in rows if a.get("severity") == severity]
    if since is not None:
        rows = [a for a in rows if float(a.get("created_at") or 0) >= float(since)]
    if until is not None:
        rows = [a for a in rows if float(a.get("created_at") or 0) <= float(until)]
    total = len(rows)
    start = max(0, int(offset or 0))
    if limit is not None:
        take = max(1, min(2000, int(limit)))
        rows = rows[start:start + take]
    elif start:
        rows = rows[start:]
    stats = store.project_summary(project_id)["alerts"] if project_id else store.stats()
    return {"items": rows, "stats": stats, "total": total, "limit": limit, "offset": start}


@app.get("/api/alerts/export.csv")
def export_alerts_csv(
    status: str | None = None, domain: str | None = None,
    camera_id: str | None = None, severity: str | None = None,
    since: float | None = None, until: float | None = None, project_id: str | None = None,
) -> StreamingResponse:
    """服务端导出告警台账 CSV（UTF-8 BOM，Excel 可直接打开；对应参考项目 violations/export）。"""
    rows = store.list_alerts(status, project_id=project_id)
    if domain:
        rows = [a for a in rows if a.get("domain") == domain]
    if camera_id:
        rows = [a for a in rows if a.get("camera_id") == camera_id]
    if severity:
        rows = [a for a in rows if a.get("severity") == severity]
    if since is not None:
        rows = [a for a in rows if float(a.get("created_at") or 0) >= float(since)]
    if until is not None:
        rows = [a for a in rows if float(a.get("created_at") or 0) <= float(until)]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "id", "dedupe_key", "camera_id", "domain", "rule", "severity", "title",
        "status", "status_label", "confidence", "created_at", "updated_at", "detail", "suggestion",
    ])
    for a in rows:
        writer.writerow([
            a.get("id", ""), a.get("dedupe_key", ""), a.get("camera_id", ""), a.get("domain", ""),
            a.get("rule", ""), a.get("severity", ""), a.get("title", ""), a.get("status", ""),
            a.get("status_label", ""), a.get("confidence", ""), a.get("created_at", ""), a.get("updated_at", ""),
            a.get("detail", ""), a.get("suggestion", ""),
        ])
    headers = {"Content-Disposition": 'attachment; filename="pitsentinel_alerts.csv"'}
    return StreamingResponse(iter(["\ufeff" + buf.getvalue()]), media_type="text/csv; charset=utf-8", headers=headers)


@app.get("/api/alerts/{alert_id}")
def get_alert(alert_id: str, request: Request) -> dict[str, Any]:
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    _ensure_project_access(request, alert.get("project_id"))
    return {"alert": alert}


@app.get("/api/alerts/{alert_id}/clips")
def alert_clips(alert_id: str) -> dict[str, Any]:
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    items = camera_manager.find_clips(str(alert.get("dedupe_key") or ""))
    return {"alert_id": alert_id, "dedupe_key": alert.get("dedupe_key"), "items": items, "count": len(items)}


@app.post("/api/alerts/{alert_id}/clips/archive")
def archive_alert_clips(
    alert_id: str, request: Request, _perm: dict[str, Any] = Depends(require_permission("evidence.archive")),
) -> dict[str, Any]:
    """把告警关联的本地 MP4 片段与触发帧 JPEG 归档到对象存储（S3 / 本地 data/objects）。"""
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    clips = camera_manager.find_clips(str(alert.get("dedupe_key") or ""))
    archived: list[dict[str, Any]] = []
    for clip in clips:
        camera_id = clip.get("camera_id", "")
        for field, media_type in (("clip", "video/mp4"), ("snapshot", "image/jpeg")):
            name = clip.get(field)
            if not name:
                continue
            path = camera_manager.resolve_clip(camera_id, name)
            if path is None:
                continue
            key = f"evidence/clips/{alert.get('project_id') or 'default'}/{alert_id}/{clip.get('clip_id', 'clip')}/{name}"
            try:
                data = path.read_bytes()
                meta = object_store.put(key, data, media_type)
            except Exception as exc:  # noqa: BLE001
                archived.append({"clip_id": clip.get("clip_id"), "kind": field, "ok": False, "error": type(exc).__name__})
                continue
            archived.append({"clip_id": clip.get("clip_id"), "kind": field, "ok": True, **meta})
    store.audit(str(_perm.get("subject") or "api"), "evidence.clips.archive", "alert", alert_id,
                {"clips": len(clips), "archived": len([a for a in archived if a.get("ok")])},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"alert_id": alert_id, "clips": len(clips), "archived": archived}


@app.get("/api/alerts/{alert_id}/evidence")
def alert_evidence(alert_id: str, request: Request) -> dict[str, Any]:
    """告警证据包：结构化证据、帧快照、生命周期时间线与关联监测时序。"""
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    _ensure_project_access(request, alert.get("project_id"))
    return _build_alert_evidence(alert_id)


def _build_alert_evidence(alert_id: str) -> dict[str, Any]:
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    snapshots = store.list_evidence(alert_id, 20)
    audits = store.resource_audit(alert_id, 100)
    timeline: list[dict[str, Any]] = [{
        "ts": alert.get("created_at"), "seq": 0, "kind": "created", "action": "alert.created",
        "actor": "edge", "detail": {
            "title": alert.get("title"), "severity": alert.get("severity"),
            "rule": alert.get("rule"), "confidence": alert.get("confidence"),
        },
    }]
    for i, item in enumerate(audits, start=1):
        timeline.append({
            "ts": item.get("ts"), "seq": i, "kind": "audit", "action": item.get("action"),
            "actor": item.get("actor"), "detail": item.get("detail") or {},
        })
    try:
        tasks = get_agent_service().store.list_dispatch_tasks(200)
    except Exception:  # noqa: BLE001
        tasks = []
    for t in tasks:
        if t.get("alert_id") == alert_id:
            timeline.append({
                "ts": t.get("created_at"), "seq": 500 + len(timeline), "kind": "task", "action": "agent.dispatch",
                "actor": t.get("assignee") or "agent", "detail": {
                    "task_id": t.get("id"), "status": t.get("status"),
                    "due_minutes": t.get("due_minutes"), "note": t.get("note", ""),
                },
            })
    timeline.sort(key=lambda x: (float(x.get("ts") or 0), int(x.get("seq") or 0)))
    ev = alert.get("evidence") or {}
    sensor_id = ev.get("sensor_id")
    if not sensor_id:
        for snap in snapshots:
            sev = ((snap.get("payload") or {}).get("evidence") or {})
            if sev.get("sensor_id"):
                sensor_id = sev["sensor_id"]
                break
    sensor_series: list[dict[str, Any]] = []
    if sensor_id:
        sensor_series = store.sensor_series_around(str(sensor_id), float(alert.get("created_at") or time.time()), 21600.0)
    clips = camera_manager.find_clips(str(alert.get("dedupe_key") or ""))
    return {
        "alert": alert, "snapshots": snapshots, "timeline": timeline,
        "sensor_id": sensor_id, "sensor_series": sensor_series,
        "evidence": ev, "clips": clips,
    }


@app.post("/api/alerts/{alert_id}/evidence/archive")
def archive_alert_evidence(
    alert_id: str, request: Request, body: EvidenceArchivePayload | None = None,
    _perm: dict[str, Any] = Depends(require_permission("evidence.archive")),
) -> dict[str, Any]:
    """把告警证据包归档为 JSON 对象（S3 兼容对象存储或本地 data/objects）。"""
    alert = store.get_alert(alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    bundle = _build_alert_evidence(alert_id)
    now = time.time()
    payload = {
        "archived_at": now, "archived_by": _perm.get("subject") or "api",
        "note": (body.note if body else "") or "", "alert_id": alert_id, "bundle": bundle,
    }
    data = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
    pid = str(alert.get("project_id") or "default")
    key = f"evidence/{pid}/{alert_id}/{int(now * 1000)}-{uuid.uuid4().hex[:8]}.json"
    try:
        meta = object_store.put(key, data, "application/json")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"对象存储不可用：{type(exc).__name__}")
    store.audit(str(_perm.get("subject") or "api"), "evidence.archive", "alert", alert_id,
                {"key": key, "size": meta.get("size"), "backend": meta.get("backend")},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"archive": {**meta, "alert_id": alert_id, "created_at": now, "subject": _perm.get("subject") or "api"}}


@app.get("/api/evidence/archives")
def list_alert_evidence_archives(alert_id: str | None = None, project_id: str | None = None, limit: int = 50) -> dict[str, Any]:
    prefix = f"evidence/{project_id}/" if project_id else "evidence/"
    try:
        all_items = object_store.list(prefix)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"对象存储不可用：{type(exc).__name__}")
    if alert_id:
        needle = f"/{alert_id}/"
        all_items = [it for it in all_items
                     if needle in str(it.get("key") or "") or str(it.get("key") or "").startswith(f"evidence/{alert_id}/")]
    items = all_items[: max(1, min(200, int(limit or 50)))]
    return {"items": items, "total": len(all_items), "backend": object_store.status().get("backend")}


@app.post("/api/alerts/{alert_id}/transition")
def transition_alert(alert_id: str, body: AlertAction, request: Request,
                     _perm: dict[str, Any] = Depends(require_permission("alert.transition"))) -> dict[str, Any]:
    existing = store.get_alert(alert_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    _ensure_project_access(request, existing.get("project_id"), need_write=True)
    try:
        actor = body.actor if _perm.get("mode") == "open" else (_perm.get("subject") or body.actor)
        alert = store.transition(alert_id, body.action, actor=actor)
    except KeyError:
        raise HTTPException(status_code=404, detail="告警不存在")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _bump_state()
    return {"alert": alert, "stats": store.stats()}


@app.get("/api/demo/{scenario}")
def demo_frame(scenario: Literal["cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain"]) -> dict[str, Any]:
    """Return a sample edge frame for each赛题06 scenario (demo data)."""
    ts = time.time()
    if scenario == "intrusion":
        return FrameIn(
            camera_id="CAM-03",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork", low_light=True),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.95, bbox=(142, 222, 442, 457), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="P-07", label="person", confidence=0.92, bbox=(455, 305, 560, 490), world_xy=(4.1, 0.0)),
            ],
        ).model_dump()
    if scenario == "cross":
        return FrameIn(
            camera_id="CAM-01",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork"),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(398, 190, 653, 385), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(186, 312, 366, 478), world_xy=(3.2, 0.0)),
            ],
        ).model_dump()
    if scenario == "ramp":
        return FrameIn(
            camera_id="CAM-02",
            timestamp=ts,
            environment=EnvironmentState(
                stage="earthwork",
                ramp=RampState(slope_ratio=0.8, speed_kmh=18.0, lateral_offset_m=0.42, tilt_deg=2.0),
            ),
            detections=[
                DetectionIn(track_id="TR-05", label="truck", confidence=0.93, bbox=(408, 198, 632, 390), world_xy=(0.0, 0.0)),
            ],
        ).model_dump()
    if scenario == "edge":
        return FrameIn(
            camera_id="CAM-01",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork"),
            detections=[
                DetectionIn(track_id="EDGE-01", label="guardrail_missing", confidence=0.93, bbox=(300, 250, 640, 330), world_xy=(4.0, 2.0)),
                DetectionIn(track_id="P-11", label="person", confidence=0.91, bbox=(690, 330, 760, 470), world_xy=(5.4, 2.0)),
            ],
        ).model_dump()
    if scenario == "ppe":
        return FrameIn(
            camera_id="CAM-03",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork", low_light=True),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.95, bbox=(142, 222, 442, 457), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="P-12", label="no_helmet", confidence=0.94, bbox=(455, 305, 560, 490), world_xy=(4.2, 0.0)),
                DetectionIn(track_id="P-12", label="no_vest", confidence=0.93, bbox=(455, 305, 560, 490), world_xy=(4.2, 0.0)),
            ],
        ).model_dump()
    if scenario == "surcharge":
        return FrameIn(
            camera_id="CAM-01",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork", surcharge_kpa=28.0, surcharge_distance_m=1.2),
            detections=[
                DetectionIn(track_id="TR-06", label="truck", confidence=0.92, bbox=(186, 312, 366, 478), world_xy=(3.0, 0.0)),
            ],
            sensors=[
                SensorReading(sensor_id="DB-04", kind="settlement", value=24.0, unit="mm", threshold=20.0, rate_1h_abs=2.6),
            ],
        ).model_dump()
    if scenario == "rain":
        return FrameIn(
            camera_id="CAM-01",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork", rain_fog=True),
            sensors=[
                SensorReading(sensor_id="SW-02", kind="groundwater", value=-4.82, unit="m", threshold=-4.5, rate_1h_abs=0.62),
                SensorReading(sensor_id="DB-04", kind="settlement", value=21.5, unit="mm", threshold=20.0, rate_1h_abs=2.2),
            ],
        ).model_dump()
    # sensor: sensor anomaly + site violation in the same time window
    return FrameIn(
        camera_id="CAM-01",
        timestamp=ts,
        environment=EnvironmentState(stage="earthwork"),
        detections=[
            DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(398, 190, 653, 385), world_xy=(0.0, 0.0)),
            DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(186, 312, 366, 478), world_xy=(4.2, 0.0)),
        ],
        sensors=[
            SensorReading(
                sensor_id="ZL-03", kind="axial_force", value=3920, unit="kN", rate_1h_pct=11.8, threshold=3800
            ),
        ],
    ).model_dump()

def _run_demo_scenario(scenario: str, project_id: str = "default") -> dict[str, Any]:
    """直接执行一次赛题 06 演示帧：规则引擎计算 -> SQLite 写入 -> 返回结果。"""
    payload = demo_frame(scenario)
    payload["project_id"] = project_id or "default"
    frame = FrameIn.model_validate(payload)  # type: ignore[arg-type]
    result = ingest_frame(frame)
    result["scenario"] = scenario
    pid = project_id or "default"
    cur = _get_latest(pid)
    if cur is not None:
        cur["scenario"] = scenario
        cur["project_id"] = pid
        _set_latest(cur, pid)
    return result


def _latest_for_project(project_id: str | None) -> dict[str, Any] | None:
    pid = project_id or "default"
    raw = _get_latest(pid)
    if not raw:
        return None
    return {**raw}


def _risk_forecast(horizon_hours: float = 1.0, project_id: str | None = None) -> dict[str, Any]:
    pid = project_id or "default"
    try:
        sensors = store.sensor_overview(hours=24, project_id=pid)
    except Exception:  # noqa: BLE001
        sensors = []
    alerts = store.list_alerts(project_id=pid)
    latest = _latest_for_project(pid)
    if latest is None:
        # 多项目共用一套 worker 最新帧缓存：当前项目最新帧不可用时，用本项目未闭环告警级别回退估算，
        # 避免界面出现“风险 76 但预测当前风险 0/100”的割裂。
        active = [a for a in alerts if str(a.get("status")) not in {"closed", "已销项"}]
        if active:
            rank = {"high": 85, "medium": 65, "low": 45}
            latest = {"risk_score": max(rank.get(str(a.get("severity") or ""), 45) for a in active), "project_id": pid}
    return build_risk_forecast(latest, alerts, sensors, horizon_hours)


def dashboard_payload(project_id: str = "default") -> dict[str, Any]:
    latest = None
    raw_latest = _latest_for_project(project_id)
    if raw_latest is not None:
        latest = {**raw_latest}
        if "scenario" not in latest:
            rules = {e.get("rule") for e in latest.get("events", [])}
            for name, rule in (("edge", "edge"), ("ppe", "ppe"), ("surcharge", "surcharge"), ("rain", "rain"), ("sensor", "sensor"), ("intrusion", "intrusion"), ("ramp", "ramp"), ("cross", "cross")):
                if rule in rules:
                    latest["scenario"] = name
                    break
    return {
        "connected": True,
        "service": "pitsentinel",
        "version": app.version,
        "latest": latest,
        "alerts": store.list_alerts(project_id=project_id),
        "stats": store.project_summary(project_id)["alerts"],
        "scenarios": list(DEMO_SCENARIOS),
        "domains": [{"id": p["id"], "name": p["name"], "category": p["category"]} for p in domain_registry.list()],
        "forecast": _risk_forecast(1.0, project_id=project_id),
        "work_orders": store.work_order_stats(project_id=project_id),
        "projects": store.list_projects(),
        "active_project": project_id,
        "project_summary": store.project_summary(project_id),
    }


@app.get("/api/dashboard")
def dashboard(project_id: str = "default") -> dict[str, Any]:
    """前端一体化页面使用的聚合状态：最新检测结果 + SQLite 告警 + 统计（支持按项目过滤）。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    return dashboard_payload(project_id or "default")


@app.get("/api/events")
async def events(request: Request, project_id: str = "default", api_key: str | None = None) -> EventSourceResponse:
    """SSE 实时推送：按项目推送最新 dashboard（默认 default）；EventSource 通过 query 传 api_key。"""
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    if _auth_configured():
        ctx = resolve_auth_context(request.headers.get("authorization"), request.headers.get("x-api-key") or api_key, enforce=False)
        if not ctx.get("authenticated"):
            raise HTTPException(status_code=401, detail="访问实时事件需要登录令牌")
        if project_id and project_id != "default":
            role = _effective_project_role(ctx, project_id)
            if role is None:
                raise HTTPException(status_code=403, detail="不是该项目成员，无法访问")
    async def event_generator():
        last_version = -1
        while True:
            if await request.is_disconnected():
                break
            current = _state_version()
            if current != last_version:
                last_version = current
                yield {"event": "dashboard", "data": json.dumps(dashboard_payload(project_id or "default"), ensure_ascii=False)}
            await asyncio.sleep(0.5)

    return EventSourceResponse(event_generator(), ping=15)


@app.post("/api/demo/run/{scenario}")
def run_demo(scenario: Literal["cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain"],
             project_id: str = "default", _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """执行演示场景（POST 版本），用于前端点击场景后走真实规则引擎与数据库。"""
    return _run_demo_scenario(scenario, project_id=project_id)


def _seed_demo_sensor_series(project_id: str = "default") -> None:
    """给演示态势补齐四个深基坑测点的历史小时序，统一写入 SQLite，由前端通过 API 读取。"""
    now = time.time()
    specs = [
        ("ZL-03", "axial_force", "kN", 3800.0, [3420.0, 3465.0, 3510.0, 3650.0, 3740.0], None, 11.8),
        ("SW-02", "groundwater_level", "m", -4.5, [-5.54, -5.56, -5.53, -5.49, -5.45, -5.42], 0.12, None),
        ("DB-04", "settlement", "mm", 30.0, [17.2, 17.5, 17.8, 18.0, 18.3, 18.6], 0.3, None),
        ("MS-01", "anchor_force", "kN", 600.0, [501.0, 504.0, 506.0, 508.0, 510.0, 512.0], None, 0.4),
    ]
    for sensor_id, kind, unit, threshold, values, rate_abs, rate_pct in specs:
        readings = []
        end_ts = now - (3600.0 if sensor_id == "ZL-03" else 0.0)
        for idx, value in enumerate(values):
            ts = end_ts - (len(values) - 1 - idx) * 3600.0
            readings.append({
                "sensor_id": sensor_id, "kind": kind, "value": value, "unit": unit,
                "threshold": threshold, "rate_1h_pct": rate_pct,
                "rate_1h_abs": rate_abs, "timestamp": ts, "quality": "good",
            })
        store.record_sensor_readings("CAM-01", now, readings, domain="deep_pit", project_id=project_id)


def _seed_demo_data(project_id: str = "default") -> None:
    pid = project_id or "default"
    store.clear(project_id=pid)
    _set_latest(None, pid)
    # 先补齐四测点历史小时序，再灌入四个场景；最后一个场景作为最新画面（仅作用于指定项目）。
    _seed_demo_sensor_series(project_id=pid)
    for sc in ("sensor", "cross", "intrusion", "ramp"):
        _run_demo_scenario(sc, project_id=pid)
    # 初始化台账状态：待确认 / 已确认 / 处置中 / 已销项 各一条，贴近演示初始态势。
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for item in store.list_alerts(project_id=pid):
        by_rule.setdefault(item["rule"], []).append(item)
    def _one(rule: str) -> dict[str, Any] | None:
        return by_rule.get(rule, [None])[0]
    cross = _one("cross")
    if cross:
        store.transition(cross["id"], "confirm")
    sensor = _one("sensor")
    if sensor:
        store.transition(sensor["id"], "confirm")
        store.transition(sensor["id"], "start")
        store.transition(sensor["id"], "close")
    ramp = _one("ramp")
    if ramp:
        store.transition(ramp["id"], "confirm")
        store.transition(ramp["id"], "start")
    _bump_state()


@app.post("/api/demo/seed")
def seed_demo(project_id: str = "default", _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """重置并灌入初始演示数据（按项目隔离，仅影响指定项目）。"""
    pid = project_id or "default"
    if pid != "default" and not store.get_project(pid):
        raise HTTPException(status_code=404, detail="项目不存在")
    _seed_demo_data(project_id=pid)
    return dashboard_payload(pid)


@app.post("/api/demo/reset")
def reset_demo(project_id: str = "default", _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """恢复指定项目的初始演示态势；不会清空其他项目的告警/监测/工单数据。"""
    pid = project_id or "default"
    if pid != "default" and not store.get_project(pid):
        raise HTTPException(status_code=404, detail="项目不存在")
    _seed_demo_data(project_id=pid)
    return dashboard_payload(pid)


# ---------- 多工程场景域 / 传感器时序 / 审计 / 工业级可观测接口 ----------

@app.get("/api/domains")
def list_domains() -> dict[str, Any]:
    return {"items": domain_registry.list()}


@app.post("/api/domains/{domain_id}/demo")
def run_domain_demo(domain_id: str, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    try:
        raw = domain_registry.demo_frame(domain_id)
        if raw.get("timestamp", 0) == 0:
            raw["timestamp"] = time.time()
        frame = FrameIn.model_validate(raw)
    except KeyError:
        raise HTTPException(status_code=404, detail="工程场景域不存在")
    result = ingest_frame(frame)
    store.audit("demo", "domain.demo", "domain", domain_id, {"risk_level": result.get("risk_level")})
    return result


@app.get("/api/sensors")
def list_sensors(project_id: str = "default") -> dict[str, Any]:
    return {"items": store.list_sensors(project_id=project_id or "default"), "project_id": project_id or "default"}


@app.get("/api/sensors/overview")
def sensors_overview(hours: float = 24.0, domain: str | None = None, project_id: str = "default") -> dict[str, Any]:
    if project_id and project_id != "default" and not store.get_project(project_id):
        raise HTTPException(status_code=404, detail="项目不存在")
    items = store.sensor_overview(hours=hours, domain=domain, project_id=project_id or "default")
    return {"hours": hours, "domain": domain or "", "project_id": project_id or "default", "items": items, "count": len(items)}


@app.get("/api/sensors/{sensor_id}/history")
def sensor_history(sensor_id: str, hours: float = 24.0, project_id: str = "default") -> dict[str, Any]:
    return {"sensor_id": sensor_id, "hours": hours, "project_id": project_id or "default",
            "items": store.sensor_history(sensor_id, hours, project_id=project_id or "default")}


@app.get("/api/graph")
def knowledge_graph(domain: str | None = None) -> dict[str, Any]:
    from pitsentinel.graph import build_graph
    tasks = get_agent_service().store.list_dispatch_tasks(100)
    return build_graph(domain_registry, store, domain, dispatch_tasks=tasks)


@app.get("/api/assets")
def list_assets(kind: str | None = None, domain: str | None = None, status: str | None = None) -> dict[str, Any]:
    ensure_assets_seeded()
    items = store.list_assets(kind=kind, domain=domain, status=status)
    return {"items": items, "summary": store.asset_stats()}


@app.post("/api/assets/{asset_id}/heartbeat")
def heartbeat_asset(asset_id: str, request: Request, body: AssetHeartbeatPayload | None = None,
                    _perm: dict[str, Any] = Depends(require_permission("asset.heartbeat"))) -> dict[str, Any]:
    ensure_assets_seeded()
    try:
        asset = store.heartbeat(asset_id, meta=body.meta if body else None)
    except KeyError:
        raise HTTPException(status_code=404, detail="设备资产不存在")
    fallback_actor = (body.actor if body else "edge") or "edge"
    actor = fallback_actor if _perm.get("mode") == "open" else (_perm.get("subject") or fallback_actor)
    store.audit(actor, "asset.heartbeat", "asset", asset_id,
                {"kind": asset.get("kind"), "domain": asset.get("domain"), "status": asset.get("status")},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"asset": asset, "summary": store.asset_stats()}


@app.get("/api/audit")
def list_audit(limit: int = 100, project_id: str | None = None) -> dict[str, Any]:
    return {"items": store.list_audit(limit, project_id=project_id), "project_id": project_id or ""}


@app.get("/api/metrics")
def service_metrics() -> dict[str, Any]:
    stats = store.stats()
    svc = get_agent_service()
    payload = {
        "service": "pitsentinel", "version": app.version,
        "uptime_s": round(time.time() - APP_STARTED_AT, 1),
        "alerts": stats,
        "sensor_samples": store.conn.execute("SELECT COUNT(*) AS n FROM sensor_readings").fetchone()["n"],
        "sensor_channels": len(store.list_sensors()),
        "audit_records": store.conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"],
        "domains": len(domain_registry.packs),
        "schema_version": store.schema_version(),
        "assets": store.asset_stats(),
        "evaluation": store.evaluation_summary(),
        "postgres": pg_mirror.status(),
        "object_store": object_store.status(),
        "auth": auth.status(),
        "observability": {"prometheus": "/metrics", "otel": obs.otel},
        "runtime": {
            "production": CORE_SETTINGS.production,
            "cors_origins": CORS_ORIGINS,
            "evidence_min_interval_s": EVIDENCE_MIN_INTERVAL_S,
            "warnings": CORE_SETTINGS.security_warnings(open_auth_active=auth.status().get("mode") == "open"),
        },
        "agent": svc.metrics(),
    }
    obs.set_gauges(
        alert_stats=stats,
        sensor_samples=payload["sensor_samples"],
        asset_stats=payload["assets"],
        agent_metrics=payload["agent"],
        evaluation=payload["evaluation"],
        pg_status=payload["postgres"],
        object_status=payload["object_store"],
    )
    return payload


@app.get("/api/evaluation/summary")
def evaluation_summary() -> dict[str, Any]:
    return store.evaluation_summary()


@app.post("/api/evaluation/detections")
def evaluate_detections(body: DetectionEvalPayload) -> dict[str, Any]:
    """按图像批次评估检测模型：mAP@50/75/50-95 与混淆矩阵（基于 supervision.metrics）。"""
    from pitsentinel.metrics import evaluate_detection_batch

    try:
        return evaluate_detection_batch(
            body.predictions, body.targets, classes=body.classes,
            conf_threshold=body.conf_threshold, iou_threshold=body.iou_threshold,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/evaluation/cases")
def evaluation_cases(limit: int = 200) -> dict[str, Any]:
    return {"items": store.list_evaluation_cases(limit), "summary": store.evaluation_summary()}


@app.post("/api/evaluation/cases")
def add_evaluation_case(
    body: EvaluationCaseIn, request: Request,
    _perm: dict[str, Any] = Depends(require_permission("evaluation.write")),
) -> dict[str, Any]:
    alert = store.get_alert(body.alert_id) if body.alert_id else None
    if body.alert_id and alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")
    domain = body.domain or (alert or {}).get("domain") or "deep_pit"
    rule = body.rule or (alert or {}).get("rule") or ""
    case = store.add_evaluation_case(
        alert_id=body.alert_id or "", domain=domain, rule=rule,
        predicted=body.predicted, ground_truth=body.ground_truth,
        category=body.category, note=body.note, actor=str(_perm.get("subject") or "api"),
    )
    store.audit(str(_perm.get("subject") or "api"), "evaluation.case.add", "evaluation", str(case["id"]),
                {"alert_id": case["alert_id"], "rule": rule, "predicted": body.predicted, "ground_truth": body.ground_truth},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"case": case, "summary": store.evaluation_summary()}


@app.get("/api/config/thresholds")
def get_thresholds() -> dict[str, Any]:
    return {"config": asdict(engine.config), "versions": store.list_config_versions(10)}


@app.put("/api/config/thresholds")
def put_thresholds(body: ThresholdConfigPayload, request: Request, _perm: dict[str, Any] = Depends(require_permission("config.edit"))) -> dict[str, Any]:
    for key, value in body.model_dump().items():
        if value <= 0:
            raise HTTPException(status_code=400, detail=f"{key} 必须大于 0")
    _ensure_default_config_version()
    for key, value in body.model_dump().items():
        setattr(engine.config, key, float(value))
    payload = asdict(engine.config)
    actor = "api" if _perm.get("mode") == "open" else (_perm.get("subject") or "api")
    store.record_config_version(actor, payload)
    store.audit(actor, "config.thresholds.update", "config", "engine", payload,
                trace_id=getattr(request.state, "trace_id", ""))
    return {"config": payload, "versions": store.list_config_versions(10)}


@app.post("/api/config/thresholds/rollback/{version_id}")
def rollback_thresholds(version_id: int, request: Request, body: ConfigRollbackPayload | None = None,
                        _perm: dict[str, Any] = Depends(require_permission("config.rollback"))) -> dict[str, Any]:
    version = store.get_config_version(version_id)
    if version is None:
        raise HTTPException(status_code=404, detail="配置版本不存在")
    raw = version.get("payload") or {}
    try:
        validated = ThresholdConfigPayload(**{k: float(raw[k]) for k in ThresholdConfigPayload.model_fields if k in raw})
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="历史配置版本数据不合法，无法回滚")
    values = validated.model_dump()
    if any(v <= 0 for v in values.values()):
        raise HTTPException(status_code=400, detail="历史配置版本包含非正数阈值，拒绝回滚")
    for key, value in values.items():
        setattr(engine.config, key, float(value))
    fallback_actor = (body.actor if body else "api") or "api"
    actor = fallback_actor if _perm.get("mode") == "open" else (_perm.get("subject") or fallback_actor)
    payload = asdict(engine.config)
    store.record_config_version(f"rollback:v{version_id} ({actor})", payload)
    store.audit(actor, "config.thresholds.rollback", "config", "engine",
                {"from_version": version_id, "payload": payload}, trace_id=getattr(request.state, "trace_id", ""))
    return {"config": payload, "versions": store.list_config_versions(10), "rolled_back_to": version_id}


# ---------- Agent 任务接口（Badseed 蓝本：任务 / 事件 / 审批 / SSE 快照 / 本地降级） ----------

def _start_agent_task_thread(service: AgentService, task_id: str) -> None:
    thread = threading.Thread(
        target=service.run_task_sync, args=(task_id,), daemon=True, name=f"pitsentinel-agent-{task_id}"
    )
    thread.start()


@app.get("/api/agent/status")
def agent_status() -> dict[str, Any]:
    return get_agent_service().status()


@app.post("/api/agent/tasks")
def create_agent_task(body: AgentTaskCreate, request: Request, _perm: dict[str, Any] = Depends(require_permission("agent.task"))) -> dict[str, Any]:
    service = get_agent_service()
    try:
        task = service.create_task(
            body.prompt, session_id=body.session_id or "", role=body.role,
            mode=body.mode, model=body.model or "",
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    store.audit("api", "agent.task.create", "agent_task", task["id"],
                {"mode": body.mode, "role": body.role}, trace_id=getattr(request.state, "trace_id", ""))
    _start_agent_task_thread(service, task["id"])
    return {"task": task}


@app.get("/api/agent/tasks")
def list_agent_tasks(limit: int = 20) -> dict[str, Any]:
    return {"tasks": get_agent_service().list_tasks(limit)}


@app.get("/api/agent/tasks/{task_id}")
def get_agent_task(task_id: str) -> dict[str, Any]:
    task = get_agent_service().get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    return {"task": task}


@app.get("/api/agent/tasks/{task_id}/stream")
async def stream_agent_task(task_id: str, request: Request) -> EventSourceResponse:
    service = get_agent_service()
    if service.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")

    async def event_generator():
        last = ""
        while True:
            if await request.is_disconnected():
                break
            task = service.get_task(task_id)
            if task is None:
                break
            payload = json.dumps({"task": task}, ensure_ascii=False)
            if payload != last:
                last = payload
                yield {"event": "task", "data": payload}
            if task["status"] in TERMINAL_STATUSES:
                break
            await asyncio.sleep(0.2)

    return EventSourceResponse(
        event_generator(), ping=15, headers={"X-Pitsentinel-SSE-Schema": "pitsentinel.agent.v1"}
    )


@app.post("/api/agent/tasks/{task_id}/cancel")
def cancel_agent_task(task_id: str, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    try:
        task = get_agent_service().cancel_task(task_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="Agent 任务不存在")
    return {"task": task}


@app.post("/api/agent/tasks/{task_id}/events/{event_id}/approval")
def approve_agent_event(task_id: str, event_id: int, body: AgentApprovalAction, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    try:
        event = get_agent_service().decide_approval(task_id, event_id, body.decision)
        store.audit("api", f"agent.approval.{body.decision}", "agent_event", str(event_id),
                    {"task_id": task_id}, trace_id=getattr(request.state, "trace_id", ""))
    except KeyError:
        raise HTTPException(status_code=404, detail="审批事件不存在")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"event": event, "task": get_agent_service().get_task(task_id)}


@app.get("/api/agent/dispatch-tasks")
def list_agent_dispatch_tasks(limit: int = 50) -> dict[str, Any]:
    return {"items": get_agent_service().store.list_dispatch_tasks(limit)}


@app.get("/api/agent/metrics")
def agent_metrics() -> dict[str, Any]:
    return get_agent_service().metrics()


# ---------- MCP 只读工具面（官方 FastMCP，外部 Agent 可连接；写工具不经 MCP 暴露） ----------
if _mcp_app is not None:
    app.mount("/mcp", _mcp_app, name="mcp")
