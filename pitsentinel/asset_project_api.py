"""项目、BIM/IFC 台账、保留策略与 GB/T 28181 通道路由（v1.34.0 从 app.py 拆出）。"""
from __future__ import annotations

import time
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from pitsentinel import access as access_mod
from pitsentinel.api_models import (
    BimBindingIn, GB28181ChannelIn, IfcImportPayload, ProjectIn, ProjectMemberIn,
    RetentionIn, RetentionPolicyIn,
)
from pitsentinel.bim import build_bim_ledger
from pitsentinel.ifc_bim import parse_ifc_text


def build_asset_project_router(
    *,
    get_store: Callable[[], Any],
    write_auth: Any,
    admin_auth: Any,
    ensure_project_access: Callable[..., None],
    read_scope: Callable[..., Any],
    auth_configured: Callable[[], bool],
    resolve_auth: Callable[..., dict[str, Any]],
    list_cameras: Callable[[], list[dict[str, Any]]],
) -> APIRouter:
    router = APIRouter()

    def _store():
        return get_store()

    @router.get("/api/bim/components")
    def bim_components(project_id: str = "default") -> dict[str, Any]:
        """R-18 BIM 构件—监测点—摄像头—告警映射台账（优先使用已导入的 IFC 构件，可按项目过滤）。"""
        if project_id and project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        return build_bim_ledger(_store(), camera_list=list_cameras(), project_id=project_id or "default")

    @router.get("/api/bim/bindings")
    def list_bim_bindings(request: Request, project_id: str | None = None) -> dict[str, Any]:
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(_store().list_bim_bindings(project_id=scope_pid), allowed)
        return {"items": items, "project_id": project_id or "", "ts": time.time()}

    @router.put("/api/bim/bindings/{component_id}")
    def put_bim_binding(component_id: str, payload: BimBindingIn, request: Request, project_id: str = "default",
                        _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """绑定 IFC/配置构件到监测点、摄像头与风险规则（按项目隔离）；写入后 BIM 台账生效。"""
        pid = project_id or "default"
        if pid != "default" and not _store().get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, pid, need_write=True)
        current = build_bim_ledger(_store(), camera_list=[], project_id=pid)
        ids = {str(i.get("component_id")) for i in current.get("items", [])}
        if component_id not in ids:
            raise HTTPException(status_code=404, detail="构件不存在于当前 BIM 台账")
        if payload.risk_rules:
            allowed_rules = {"cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain"}
            bad = [r for r in payload.risk_rules if r not in allowed_rules]
            if bad:
                raise HTTPException(status_code=400, detail=f"未知风险规则：{', '.join(bad)}")
        binding = _store().set_bim_binding(component_id, payload.sensor_ids, payload.camera_ids, payload.risk_rules,
                                           project_id=pid)
        _store().audit("api", "bim.binding.upsert", "bim_binding", component_id,
                       {"project_id": pid, "sensor_ids": payload.sensor_ids, "camera_ids": payload.camera_ids,
                        "risk_rules": payload.risk_rules}, trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": binding}

    @router.delete("/api/bim/bindings/{component_id}")
    def delete_bim_binding(component_id: str, request: Request, project_id: str = "default",
                           _auth: None = Depends(write_auth)) -> dict[str, Any]:
        pid = project_id or "default"
        ensure_project_access(request, pid, need_write=True)
        if not _store().delete_bim_binding(component_id, project_id=pid):
            raise HTTPException(status_code=404, detail="绑定不存在")
        _store().audit("api", "bim.binding.delete", "bim_binding", component_id, {"project_id": pid})
        return {"ok": True}

    @router.get("/api/projects/{project_id}/retention")
    def get_project_retention(project_id: str, request: Request) -> dict[str, Any]:
        if project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, project_id)
        return {"project_id": project_id, "policy": _store().get_project_retention(project_id)}

    @router.put("/api/projects/{project_id}/retention")
    def put_project_retention(project_id: str, payload: RetentionPolicyIn, request: Request,
                              _auth: None = Depends(write_auth)) -> dict[str, Any]:
        if project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, project_id, need_write=True)
        try:
            policy = _store().set_project_retention(project_id, payload.days_alerts, payload.days_sensors,
                                                    payload.days_audit, payload.days_evidence)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit("api", "retention.policy.update", "project", project_id,
                       {"project_id": project_id, "policy": payload.model_dump()}, trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "policy": policy}

    @router.post("/api/admin/retention/cleanup")
    def retention_cleanup(payload: RetentionIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """按保留策略清理历史数据；dry_run 默认 true。传 project_id 时未显式指定的天数沿用该项目已保存策略。"""
        pid = payload.project_id
        days = payload.model_dump()
        if pid:
            if pid != "default" and not _store().get_project(pid):
                raise HTTPException(status_code=404, detail="项目不存在")
            ensure_project_access(request, pid, need_write=True)
            saved = _store().get_project_retention(pid)
            for k in ("days_alerts", "days_sensors", "days_audit", "days_evidence"):
                if k not in payload.model_fields_set:
                    days[k] = int(saved.get(k) or days[k])
        result = _store().cleanup_retention(days_alerts=days["days_alerts"], days_sensors=days["days_sensors"],
                                            days_audit=days["days_audit"], days_evidence=days["days_evidence"],
                                            dry_run=payload.dry_run, project_id=pid)
        if not payload.dry_run:
            _store().audit("api", "retention.cleanup", "retention", pid or "", {"counts": result.get("counts", {}),
                           "days": {k: days[k] for k in ("days_alerts", "days_sensors", "days_audit", "days_evidence")},
                           "project_id": pid or ""}, trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, **result}

    @router.post("/api/bim/ifc/import")
    def bim_ifc_import(payload: IfcImportPayload, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """R-19 导入并解析真实 IFC STEP 文本，按项目替换当前 IFC 构件台账。"""
        if payload.project_id and payload.project_id != "default" and not _store().get_project(payload.project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            result = parse_ifc_text(payload.content)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        info = _store().save_ifc_import(result, filename=payload.filename or "upload.ifc",
                                        project_id=payload.project_id or "default")
        _store().audit("api", "ifc.import", "ifc_import", str(info["import_id"]),
                       {"filename": info["filename"], "components": info["component_count"], "schema": result.get("schema")},
                       trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, **info, "schema": result.get("schema"), "project_name": result.get("project_name"),
                "storeys": result.get("storeys") or [], "counts": result.get("counts") or {},
                "preview": (result.get("components") or [])[:20]}

    @router.get("/api/bim/ifc/imports")
    def bim_ifc_imports(limit: int = 20, project_id: str = "default") -> dict[str, Any]:
        pid = project_id or "default"
        return {"project_id": pid,
                "imports": _store().list_ifc_imports(limit=max(1, min(limit, 100)), project_id=pid),
                "component_count": len(_store().list_ifc_components(project_id=pid))}

    @router.delete("/api/bim/ifc/imports")
    def bim_ifc_clear(request: Request, project_id: str = "default",
                      _auth: None = Depends(write_auth)) -> dict[str, Any]:
        pid = project_id or "default"
        ensure_project_access(request, pid, need_write=True)
        _store().clear_ifc_imports(pid)
        _store().audit("api", "ifc.clear", "ifc_import", pid, {"project_id": pid})
        return {"ok": True, "project_id": pid}

    @router.get("/api/projects")
    def list_projects(request: Request) -> dict[str, Any]:
        items = _store().list_projects()
        if auth_configured():
            ctx = resolve_auth(request.headers.get("authorization"), request.headers.get("x-api-key"), enforce=False)
            allowed = access_mod.accessible_project_ids(ctx, _store())
            if allowed is not None:
                items = [p for p in items if p["id"] in allowed]
        summaries = {p["id"]: _store().project_summary(p["id"]) for p in items}
        return {"items": items, "summaries": summaries, "ts": time.time()}

    @router.post("/api/projects")
    def create_project(payload: ProjectIn, request: Request, _perm: dict[str, Any] = Depends(admin_auth)) -> dict[str, Any]:
        try:
            item = _store().upsert_project(payload.id, payload.name, code=payload.code, location=payload.location,
                                           owner=payload.owner, status=payload.status, meta=payload.meta)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit("api", "project.upsert", "project", payload.id, {"name": item["name"]},
                       trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": item, "summary": _store().project_summary(payload.id)}

    @router.get("/api/projects/{project_id}/members")
    def list_project_members(project_id: str, _perm: dict[str, Any] = Depends(admin_auth)) -> dict[str, Any]:
        if project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"project_id": project_id, "items": _store().list_project_members(project_id)}

    @router.post("/api/projects/{project_id}/members")
    def upsert_project_member(project_id: str, payload: ProjectMemberIn, request: Request,
                              _perm: dict[str, Any] = Depends(admin_auth)) -> dict[str, Any]:
        if project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        try:
            item = _store().upsert_project_member(project_id, payload.subject, payload.role)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit(str(_perm.get("subject") or "api"), "project.member.upsert", "project", project_id,
                       {"member": item["subject"], "role": item["role"]}, trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": item, "items": _store().list_project_members(project_id)}

    @router.delete("/api/projects/{project_id}/members/{subject}")
    def delete_project_member(project_id: str, subject: str, _perm: dict[str, Any] = Depends(admin_auth)) -> dict[str, Any]:
        if not _store().delete_project_member(project_id, subject):
            raise HTTPException(status_code=404, detail="成员不存在")
        _store().audit(str(_perm.get("subject") or "api"), "project.member.delete", "project", project_id, {"member": subject})
        return {"ok": True, "items": _store().list_project_members(project_id)}

    @router.delete("/api/projects/{project_id}")
    def delete_project(project_id: str, _perm: dict[str, Any] = Depends(admin_auth)) -> dict[str, Any]:
        try:
            ok = _store().delete_project(project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=404, detail="项目不存在")
        _store().audit("api", "project.delete", "project", project_id, {})
        return {"ok": True}

    @router.get("/api/gb28181/channels")
    def list_gb28181_channels(request: Request, project_id: str | None = None) -> dict[str, Any]:
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(_store().list_gb28181_channels(project_id=scope_pid), allowed)
        return {"items": items, "total": len(items), "protocol": "GB/T 28181", "signaling": "registry_only",
                "note": "本接口仅维护国标通道台账与心跳状态，不实现 SIP 信令/媒体流网关；接入实际网关时由网关回写心跳与流地址。"}

    @router.post("/api/gb28181/channels")
    def upsert_gb28181_channel(payload: GB28181ChannelIn, request: Request,
                               _auth: None = Depends(write_auth)) -> dict[str, Any]:
        if payload.project_id != "default" and not _store().get_project(payload.project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = _store().upsert_gb28181_channel(payload.channel_id, payload.device_id, name=payload.name,
                                                   project_id=payload.project_id, parent_id=payload.parent_id,
                                                   gateway_host=payload.gateway_host, gateway_port=payload.gateway_port,
                                                   transport=payload.transport, enabled=payload.enabled)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit("api", "gb28181.upsert", "gb28181_channel", payload.channel_id,
                       {"device_id": payload.device_id, "project_id": payload.project_id},
                       trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": item}

    @router.post("/api/gb28181/channels/{channel_id}/heartbeat")
    def heartbeat_gb28181_channel(channel_id: str, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        existing = _store().get_gb28181_channel(channel_id)
        if not existing:
            raise HTTPException(status_code=404, detail="通道不存在")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        item = _store().heartbeat_gb28181_channel(channel_id)
        return {"ok": True, "item": item}

    @router.delete("/api/gb28181/channels/{channel_id}")
    def delete_gb28181_channel(channel_id: str, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        existing = _store().get_gb28181_channel(channel_id)
        if not existing:
            raise HTTPException(status_code=404, detail="通道不存在")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        _store().delete_gb28181_channel(channel_id)
        _store().audit("api", "gb28181.delete", "gb28181_channel", channel_id, {"project_id": existing.get("project_id")})
        return {"ok": True}

    return router
