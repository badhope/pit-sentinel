from __future__ import annotations

import asyncio
import json
import os
import secrets
import threading
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from pitsentinel.agent.config import AgentSettings
from pitsentinel.agent.mcp_server import create_mcp_app
from pitsentinel.agent.orchestrator import AgentService
from pitsentinel.agent.store import TERMINAL_STATUSES
from pitsentinel.domains import DomainRegistry
from pitsentinel.engine import RiskEngine
from pitsentinel.schemas import (
    DetectionIn,
    EnvironmentState,
    FrameIn,
    RampState,
    SensorReading,
)
from pitsentinel.store import AlertStore

# FastMCP 子应用：lifespan 需要交给父 FastAPI，否则 streamable HTTP 会话组未初始化。
# fastmcp 缺失时核心程序仍可启动，只是不挂载 /mcp 只读工具面。
try:
    _mcp_app = create_mcp_app(lambda: get_agent_service())
except Exception:  # noqa: BLE001
    _mcp_app = None
app = FastAPI(
    title="基坑哨兵 · 深基坑施工现场安全智能检测 API",
    version="0.8.0",
    description="可解释规则引擎 + 多模态感知 + Agent 任务闭环 + SQLite 告警台账 + 证据回放 + 设备资产心跳 + 4D 数字孪生前端。",
    lifespan=_mcp_app.lifespan if _mcp_app is not None else None,
)
# Prototype/demo API: allow the published static page or local demo to call it.
# Production deployment should replace this with an explicit origin allow-list and auth.
CORS_ORIGINS = [o.strip() for o in os.environ.get("PITSENTINEL_CORS_ORIGINS", "*").split(",") if o.strip()] or ["*"]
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
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Trace-Id"] = trace_id
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response

BASE_DIR = Path(__file__).resolve().parent
WEB_DIR = BASE_DIR / "web"
DB_PATH = os.environ.get("PITSENTINEL_DB", str(BASE_DIR / "pitsentinel.db"))
engine = RiskEngine()
domain_registry = DomainRegistry(deep_pit_engine=engine)
store = AlertStore(DB_PATH)
LATEST: dict[str, Any] | None = None
APP_STARTED_AT = time.time()
DEMO_SCENARIOS = ("cross", "intrusion", "ramp", "sensor")
STATE_VERSION = 0
_agent_service: AgentService | None = None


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
            latest=lambda: LATEST,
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
            "meta": {"protocol": "MQTT/HTTPS", "firmware": "edge-1.4.0", "domains": pack.name},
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


def _bump_state() -> None:
    global STATE_VERSION
    STATE_VERSION += 1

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


class ConfigRollbackPayload(BaseModel):
    actor: str = "api"


class AssetHeartbeatPayload(BaseModel):
    actor: str = "edge"
    meta: dict[str, Any] | None = None


API_KEY = os.environ.get("PITSENTINEL_API_KEY", "").strip()


def require_write_auth(
    request: Request,
    x_api_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> None:
    """可选写入鉴权：设置 PITSENTINEL_API_KEY 后，写接口需 Bearer 或 X-API-Key；未设置则保持本地演示开放。"""
    if not API_KEY:
        return
    token = (x_api_key or "").strip()
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or not secrets.compare_digest(token, API_KEY):
        raise HTTPException(status_code=401, detail="缺少或无效 API Key")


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
    return {"status": "ok" if ok else "degraded", "service": "pitsentinel", "version": app.version, "checks": checks}


@app.post("/api/frames")
def ingest_frame(frame: FrameIn, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """Accept one frame from the edge detector, run domain pack rules, persist time-series and alerts."""
    global LATEST
    try:
        result = domain_registry.process(frame)
    except KeyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    alerts = store.upsert_events(frame.camera_id, frame.timestamp, result["events"], domain=frame.domain)
    frame_snapshot = {
        "camera_id": frame.camera_id, "timestamp": frame.timestamp, "domain": frame.domain,
        "site_id": frame.site_id,
        "detections": [d.model_dump() for d in frame.detections],
        "environment": frame.environment.model_dump(),
        "sensors": [x.model_dump() for x in frame.sensors],
        "risk_score": result.get("risk_score"), "risk_level": result.get("risk_level"),
    }
    for alert in alerts:
        snap = dict(frame_snapshot)
        snap["evidence"] = alert.get("evidence", {})
        store.add_evidence(alert["id"], "frame", snap, ts=time.time())
    readings = store.record_sensor_readings(
        frame.camera_id, frame.timestamp, frame.sensors, domain=frame.domain, site_id=frame.site_id
    )
    result["sensor_readings_persisted"] = readings
    result["alerts"] = alerts
    result["stats"] = store.stats()
    LATEST = result
    _bump_state()
    if alerts:
        store.audit("edge", "frame.alerts", "frame", frame.camera_id,
                    {"domain": frame.domain, "alerts": [a["id"] for a in alerts]})
    return result


@app.get("/api/state")
def latest_state() -> dict[str, Any]:
    if LATEST is None:
        return {"message": "尚未接收到视频检测帧", "alerts": store.list_alerts(), "stats": store.stats()}
    return {**LATEST, "alerts": store.list_alerts(), "stats": store.stats()}


@app.get("/api/alerts")
def list_alerts(status: str | None = None) -> dict[str, Any]:
    return {"items": store.list_alerts(status), "stats": store.stats()}


@app.get("/api/alerts/{alert_id}/evidence")
def alert_evidence(alert_id: str) -> dict[str, Any]:
    """告警证据包：结构化证据、帧快照、生命周期时间线与关联监测时序。"""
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
        sensor_series = store.sensor_series_around(str(sensor_id), float(alert.get("created_at") or time.time()), 3600.0)
    return {
        "alert": alert, "snapshots": snapshots, "timeline": timeline,
        "sensor_id": sensor_id, "sensor_series": sensor_series,
        "evidence": ev,
    }


@app.post("/api/alerts/{alert_id}/transition")
def transition_alert(alert_id: str, body: AlertAction, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    try:
        alert = store.transition(alert_id, body.action, actor=body.actor)
    except KeyError:
        raise HTTPException(status_code=404, detail="告警不存在")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    _bump_state()
    return {"alert": alert, "stats": store.stats()}


@app.get("/api/demo/{scenario}")
def demo_frame(scenario: Literal["cross", "intrusion", "ramp", "sensor"]) -> dict[str, Any]:
    """Return a sample edge frame for each赛题06 scenario (demo data)."""
    ts = time.time()
    if scenario == "intrusion":
        return FrameIn(
            camera_id="CAM-03",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork", low_light=True),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.95, bbox=(200, 180, 560, 420), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="P-07", label="person", confidence=0.92, bbox=(120, 210, 220, 390), world_xy=(4.1, 0.0)),
            ],
        ).model_dump()
    if scenario == "cross":
        return FrameIn(
            camera_id="CAM-01",
            timestamp=ts,
            environment=EnvironmentState(stage="earthwork"),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(180, 200, 520, 430), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(590, 240, 860, 430), world_xy=(3.2, 0.0)),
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
                DetectionIn(track_id="TR-05", label="truck", confidence=0.93, bbox=(360, 150, 640, 370), world_xy=(0.0, 0.0)),
            ],
        ).model_dump()
    # sensor: sensor anomaly + site violation in the same time window
    return FrameIn(
        camera_id="CAM-01",
        timestamp=ts,
        environment=EnvironmentState(stage="earthwork"),
        detections=[
            DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(180, 200, 520, 430), world_xy=(0.0, 0.0)),
            DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(590, 240, 860, 430), world_xy=(4.2, 0.0)),
        ],
        sensors=[
            SensorReading(
                sensor_id="ZL-03", kind="axial_force", value=3920, unit="kN", rate_1h_pct=11.8, threshold=3800
            ),
        ],
    ).model_dump()

def _run_demo_scenario(scenario: str) -> dict[str, Any]:
    """直接执行一次赛题 06 演示帧：规则引擎计算 -> SQLite 写入 -> 返回结果。"""
    global LATEST
    frame = FrameIn.model_validate(demo_frame(scenario))  # type: ignore[arg-type]
    result = ingest_frame(frame)
    result["scenario"] = scenario
    if LATEST is not None:
        LATEST["scenario"] = scenario
    return result


def dashboard_payload() -> dict[str, Any]:
    latest = None
    if LATEST is not None:
        latest = {**LATEST}
        if "scenario" not in latest:
            rules = {e.get("rule") for e in latest.get("events", [])}
            for name, rule in (("sensor", "sensor"), ("intrusion", "intrusion"), ("ramp", "ramp"), ("cross", "cross")):
                if rule in rules:
                    latest["scenario"] = name
                    break
    return {
        "connected": True,
        "service": "pitsentinel",
        "version": app.version,
        "latest": latest,
        "alerts": store.list_alerts(),
        "stats": store.stats(),
        "scenarios": list(DEMO_SCENARIOS),
        "domains": [{"id": p["id"], "name": p["name"], "category": p["category"]} for p in domain_registry.list()],
    }


@app.get("/api/dashboard")
def dashboard() -> dict[str, Any]:
    """前端一体化页面使用的聚合状态：最新检测结果 + SQLite 告警 + 统计。"""
    return dashboard_payload()


@app.get("/api/events")
async def events(request: Request) -> EventSourceResponse:
    """SSE 实时推送：边缘端上报、场景触发、告警流转或重置时推送最新 dashboard。"""
    async def event_generator():
        last_version = -1
        while True:
            if await request.is_disconnected():
                break
            current = STATE_VERSION
            if current != last_version:
                last_version = current
                yield {"event": "dashboard", "data": json.dumps(dashboard_payload(), ensure_ascii=False)}
            await asyncio.sleep(0.5)

    return EventSourceResponse(event_generator(), ping=15)


@app.post("/api/demo/run/{scenario}")
def run_demo(scenario: Literal["cross", "intrusion", "ramp", "sensor"], _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """执行演示场景（POST 版本），用于前端点击场景后走真实规则引擎与数据库。"""
    return _run_demo_scenario(scenario)


def _seed_demo_data() -> None:
    global LATEST, STATE_VERSION
    store.clear()
    LATEST = None
    if _agent_service is not None and _agent_service.db_path == str(store.path):
        _agent_service.store.reset_agent_data()
    # 依次灌入四个场景，覆盖四种告警；最后一个场景作为最新画面。
    for sc in ("sensor", "cross", "intrusion", "ramp"):
        _run_demo_scenario(sc)
    # 初始化台账状态：待确认 / 已确认 / 处置中 / 已销项 各一条，贴近演示初始态势。
    by_rule: dict[str, list[dict[str, Any]]] = {}
    for item in store.list_alerts():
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
    STATE_VERSION += 1


@app.post("/api/demo/seed")
def seed_demo(_auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """重置并灌入初始演示数据（供前端首次打开或演示复位使用）。"""
    _seed_demo_data()
    return dashboard_payload()


@app.post("/api/demo/reset")
def reset_demo(_auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    """恢复初始演示态势。"""
    _seed_demo_data()
    return dashboard_payload()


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
def list_sensors() -> dict[str, Any]:
    return {"items": store.list_sensors()}


@app.get("/api/sensors/{sensor_id}/history")
def sensor_history(sensor_id: str, hours: float = 24.0) -> dict[str, Any]:
    return {"sensor_id": sensor_id, "hours": hours, "items": store.sensor_history(sensor_id, hours)}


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
                    _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    ensure_assets_seeded()
    try:
        asset = store.heartbeat(asset_id, meta=body.meta if body else None)
    except KeyError:
        raise HTTPException(status_code=404, detail="设备资产不存在")
    actor = (body.actor if body else "edge") or "edge"
    store.audit(actor, "asset.heartbeat", "asset", asset_id,
                {"kind": asset.get("kind"), "domain": asset.get("domain"), "status": asset.get("status")},
                trace_id=getattr(request.state, "trace_id", ""))
    return {"asset": asset, "summary": store.asset_stats()}


@app.get("/api/audit")
def list_audit(limit: int = 100) -> dict[str, Any]:
    return {"items": store.list_audit(limit)}


@app.get("/api/metrics")
def service_metrics() -> dict[str, Any]:
    stats = store.stats()
    svc = get_agent_service()
    return {
        "service": "pitsentinel", "version": app.version,
        "uptime_s": round(time.time() - APP_STARTED_AT, 1),
        "alerts": stats,
        "sensor_samples": store.conn.execute("SELECT COUNT(*) AS n FROM sensor_readings").fetchone()["n"],
        "sensor_channels": len(store.list_sensors()),
        "audit_records": store.conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"],
        "domains": len(domain_registry.packs),
        "assets": store.asset_stats(),
        "agent": svc.metrics(),
    }


@app.get("/api/config/thresholds")
def get_thresholds() -> dict[str, Any]:
    return {"config": asdict(engine.config), "versions": store.list_config_versions(10)}


@app.put("/api/config/thresholds")
def put_thresholds(body: ThresholdConfigPayload, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
    for key, value in body.model_dump().items():
        if value <= 0:
            raise HTTPException(status_code=400, detail=f"{key} 必须大于 0")
    _ensure_default_config_version()
    for key, value in body.model_dump().items():
        setattr(engine.config, key, float(value))
    payload = asdict(engine.config)
    store.record_config_version("api", payload)
    store.audit("api", "config.thresholds.update", "config", "engine", payload,
                trace_id=getattr(request.state, "trace_id", ""))
    return {"config": payload, "versions": store.list_config_versions(10)}


@app.post("/api/config/thresholds/rollback/{version_id}")
def rollback_thresholds(version_id: int, request: Request, body: ConfigRollbackPayload | None = None,
                        _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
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
    actor = (body.actor if body else "api") or "api"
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
def create_agent_task(body: AgentTaskCreate, request: Request, _auth: None = Depends(require_write_auth)) -> dict[str, Any]:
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
