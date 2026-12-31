"""多工程域、传感器、设备台账、审计与系统指标/配置评估路由（v1.36.0 从 app.py 拆出）。"""
from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from pitsentinel import access as access_mod
from pitsentinel.api_models import (
    AssetHeartbeatPayload,
)
from pitsentinel.schemas import FrameIn


def build_ops_router(
    *,
    get_store: Callable[[], Any],
    get_domain_registry: Callable[[], Any],
    get_agent_service: Callable[[], Any],
    ensure_assets_seeded: Callable[[], None],
    ingest_frame: Callable[..., dict[str, Any]],
    write_auth: Any,
    require_permission: Callable[[str], Any],
    read_scope: Callable[..., Any],
    get_engine: Callable[[], Any],
    get_app_version: Callable[[], str],
    app_started_at: float,
    get_pg_mirror: Callable[[], Any],
    get_object_store: Callable[[], Any],
    get_auth: Callable[[], Any],
    get_obs: Callable[[], Any],
    core_settings: Any,
    cors_origins: list[str],
    evidence_min_interval_s: float,
    ensure_default_config_version: Callable[[], None],
) -> APIRouter:
    router = APIRouter()

    def _store():
        return get_store()

    @router.get("/api/domains")
    def list_domains() -> dict[str, Any]:
        return {"items": get_domain_registry().list()}


    @router.post("/api/domains/{domain_id}/demo")
    def run_domain_demo(domain_id: str, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        try:
            raw = get_domain_registry().demo_frame(domain_id)
            if raw.get("timestamp", 0) == 0:
                raw["timestamp"] = time.time()
            frame = FrameIn.model_validate(raw)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="工程场景域不存在") from exc
        result = ingest_frame(frame)
        _store().audit("demo", "domain.demo", "domain", domain_id, {"risk_level": result.get("risk_level")})
        return result


    @router.get("/api/sensors")
    def list_sensors(project_id: str = "default") -> dict[str, Any]:
        return {"items": _store().list_sensors(project_id=project_id or "default"), "project_id": project_id or "default"}


    @router.get("/api/sensors/overview")
    def sensors_overview(hours: float = 24.0, domain: str | None = None, project_id: str = "default") -> dict[str, Any]:
        if project_id and project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        items = _store().sensor_overview(hours=hours, domain=domain, project_id=project_id or "default")
        return {"hours": hours, "domain": domain or "", "project_id": project_id or "default", "items": items, "count": len(items)}


    @router.get("/api/sensors/{sensor_id}/history")
    def sensor_history(sensor_id: str, hours: float = 24.0, project_id: str = "default") -> dict[str, Any]:
        return {"sensor_id": sensor_id, "hours": hours, "project_id": project_id or "default",
                "items": _store().sensor_history(sensor_id, hours, project_id=project_id or "default")}


    @router.get("/api/graph")
    def knowledge_graph(request: Request, domain: str | None = None, project_id: str | None = None) -> dict[str, Any]:
        """工程安全知识图谱；按项目与 RBAC 可读范围过滤告警和派单任务，避免跨项目泄露。"""
        from pitsentinel.graph import build_graph
        if project_id and project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        scope_pid, allowed = read_scope(request, project_id)
        alerts = access_mod.filter_project_rows(_store().list_alerts(project_id=scope_pid), allowed)
        visible_ids = {str(a.get("id")) for a in alerts}
        tasks = [t for t in get_agent_service().store.list_dispatch_tasks(500) if str(t.get("alert_id") or "") in visible_ids][:120]
        return build_graph(get_domain_registry(), _store(), domain, dispatch_tasks=tasks, alerts=alerts)


    @router.get("/api/assets")
    def list_assets(kind: str | None = None, domain: str | None = None, status: str | None = None) -> dict[str, Any]:
        ensure_assets_seeded()
        items = _store().list_assets(kind=kind, domain=domain, status=status)
        return {"items": items, "summary": _store().asset_stats()}


    @router.post("/api/assets/{asset_id}/heartbeat")
    def heartbeat_asset(asset_id: str, request: Request, body: AssetHeartbeatPayload | None = None,
                        _perm: dict[str, Any] = Depends(require_permission("asset.heartbeat"))) -> dict[str, Any]:
        ensure_assets_seeded()
        try:
            asset = _store().heartbeat(asset_id, meta=body.meta if body else None)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="设备资产不存在") from exc
        fallback_actor = (body.actor if body else "edge") or "edge"
        actor = fallback_actor if _perm.get("mode") == "open" else (_perm.get("subject") or fallback_actor)
        _store().audit(actor, "asset.heartbeat", "asset", asset_id,
                    {"kind": asset.get("kind"), "domain": asset.get("domain"), "status": asset.get("status")},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"asset": asset, "summary": _store().asset_stats()}


    @router.get("/api/audit")
    def list_audit(request: Request, limit: int = 100, project_id: str | None = None) -> dict[str, Any]:
        scope_pid, allowed = read_scope(request, project_id)
        rows = _store().list_audit(1000 if allowed is not None and scope_pid is None else limit, project_id=scope_pid)
        rows = access_mod.filter_project_rows(rows, allowed)[: max(1, min(1000, int(limit or 100)))]
        return {"items": rows, "project_id": project_id or ""}


    @router.get("/api/metrics")
    def service_metrics() -> dict[str, Any]:
        stats = _store().stats()
        svc = get_agent_service()
        payload = {
            "service": "pitsentinel", "version": get_app_version(),
            "uptime_s": round(time.time() - app_started_at, 1),
            "alerts": stats,
            "sensor_samples": _store().conn.execute("SELECT COUNT(*) AS n FROM sensor_readings").fetchone()["n"],
            "sensor_channels": len(_store().list_sensors()),
            "audit_records": _store().conn.execute("SELECT COUNT(*) AS n FROM audit_log").fetchone()["n"],
            "domains": len(get_domain_registry().packs),
            "schema_version": _store().schema_version(),
            "assets": _store().asset_stats(),
            "evaluation": _store().evaluation_summary(),
            "postgres": get_pg_mirror().status(),
            "object_store": get_object_store().status(),
            "auth": get_auth().status(),
            "observability": {"prometheus": "/metrics", "otel": get_obs().otel},
            "runtime": {
                "production": core_settings.production,
                "cors_origins": cors_origins,
                "evidence_min_interval_s": evidence_min_interval_s,
                "warnings": core_settings.security_warnings(open_auth_active=get_auth().status().get("mode") == "open"),
            },
            "agent": svc.metrics(),
        }
        get_obs().set_gauges(
            alert_stats=stats,
            sensor_samples=payload["sensor_samples"],
            asset_stats=payload["assets"],
            agent_metrics=payload["agent"],
            evaluation=payload["evaluation"],
            pg_status=payload["postgres"],
            object_status=payload["object_store"],
        )
        return payload



    return router
