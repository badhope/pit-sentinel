"""告警、证据归档与隐患工单路由（v1.35.0 从 app.py 拆出）。"""
from __future__ import annotations

import csv
import io
import json
import time
import uuid
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from pitsentinel import access as access_mod
from pitsentinel.api_models import (
    AlertAction, EvidenceArchivePayload, WorkOrderCreate, WorkOrderUpdate, WorkOrderVerifyIn,
)

def build_alert_router(
    *,
    get_store: Callable[[], Any],
    get_camera_manager: Callable[[], Any],
    get_object_store: Callable[[], Any],
    get_agent_service: Callable[[], Any],
    write_auth: Any,
    ensure_project_access: Callable[..., None],
    read_scope: Callable[..., Any],
    alert_stats: Callable[..., dict[str, Any]],
    bump_state: Callable[[], None],
) -> APIRouter:
    router = APIRouter()

    def _store():
        return get_store()

    @router.get("/api/work-orders")
    def list_work_orders(status: str | None = None, alert_id: str | None = None,
                         project_id: str = "default", limit: int = 200) -> dict[str, Any]:
        if project_id and project_id != "default" and not _store().get_project(project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        rows = _store().list_work_orders(status=status, alert_id=alert_id, project_id=project_id or "default",
                                      limit=max(1, min(limit, 500)))
        return {"items": rows, "stats": _store().work_order_stats(project_id=project_id or "default"), "ts": time.time()}

    @router.post("/api/work-orders")
    def create_work_order(payload: WorkOrderCreate, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        if payload.alert_id:
            linked = _store().get_alert(payload.alert_id)
            if linked is None:
                raise HTTPException(status_code=404, detail="关联告警不存在")
            alert_pid = str(linked.get("project_id") or "default")
            if payload.project_id != alert_pid:
                raise HTTPException(status_code=400, detail="关联告警不属于该工单项目")
        if payload.project_id and payload.project_id != "default" and not _store().get_project(payload.project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, payload.project_id, need_write=True)
        order = _store().create_work_order(payload.title, alert_id=payload.alert_id, project_id=payload.project_id,
                                        priority=payload.priority, assignee=payload.assignee,
                                        due_at=payload.due_at, notes=payload.notes,
                                        source_type=payload.source_type, source_id=payload.source_id,
                                        evidence_before=payload.evidence_before, evidence_after=payload.evidence_after)
        _store().audit("api", "work_order.create", "work_order", str(order["id"]),
                    {"title": order["title"], "alert_id": order["alert_id"], "project_id": order.get("project_id") or "default"},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": order, "stats": _store().work_order_stats(project_id=order.get("project_id") or "default")}

    @router.post("/api/work-orders/{order_id}/verify")
    def verify_work_order(order_id: int, payload: WorkOrderVerifyIn, request: Request,
                          _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """CAPA 整改复核：复核人确认后关闭工单；可补充整改后照片/证据地址。"""
        existing = _store().get_work_order(order_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="工单不存在")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            order = _store().verify_work_order(order_id, payload.verified_by, notes=payload.notes, evidence_after=payload.evidence_after)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit(payload.verified_by, "work_order.verify", "work_order", str(order_id),
                    {"project_id": order.get("project_id"), "notes": payload.notes}, trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": order, "stats": _store().work_order_stats(project_id=order.get("project_id") or "default")}

    @router.post("/api/work-orders/from-alert/{alert_id}")
    def create_work_order_from_alert(alert_id: str, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        alert = _store().get_alert(alert_id)
        if not alert:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"), need_write=True)
        existing = [w for w in _store().list_work_orders(alert_id=alert_id) if w.get("status") != "closed"]
        if existing:
            return {"ok": True, "item": existing[0], "existing": True,
                    "stats": _store().work_order_stats(project_id=existing[0].get("project_id") or "default")}
        title = f"处置告警：{alert.get('title') or alert_id}"
        order = _store().create_work_order(title, alert_id=alert_id, project_id=str(alert.get("project_id") or "default"),
                                        priority="high" if alert.get("severity") == "high" else "medium")
        _store().audit("api", "work_order.from_alert", "work_order", str(order["id"]), {"alert_id": alert_id})
        return {"ok": True, "item": order, "existing": False,
                "stats": _store().work_order_stats(project_id=order.get("project_id") or "default")}

    @router.patch("/api/work-orders/{order_id}")
    def update_work_order(order_id: int, payload: WorkOrderUpdate, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        changes = payload.model_dump(exclude_unset=True)
        existing = _store().get_work_order(order_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="工单不存在")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        if changes.get("project_id"):
            ensure_project_access(request, changes.get("project_id"), need_write=True)
            new_pid = str(changes.get("project_id") or "default")
            if new_pid != "default" and not _store().get_project(new_pid):
                raise HTTPException(status_code=404, detail="项目不存在")
            if existing.get("alert_id"):
                linked = _store().get_alert(str(existing["alert_id"]))
                if linked is not None and str(linked.get("project_id") or "default") != new_pid:
                    raise HTTPException(status_code=400, detail="关联告警不属于目标项目")
        try:
            order = _store().update_work_order(order_id, changes)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="工单不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit("api", "work_order.update", "work_order", str(order_id), changes,
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "item": order, "stats": _store().work_order_stats(project_id=order.get("project_id") or "default")}

    def _alert_rows(request: Request, project_id: str | None, status: str | None,
                    domain: str | None, camera_id: str | None, severity: str | None,
                    since: float | None, until: float | None) -> tuple[list[dict[str, Any]], str | None, set[str] | None]:
        scope_pid, allowed = read_scope(request, project_id)
        rows = access_mod.filter_project_rows(
            _store().list_alerts(status, project_id=scope_pid), allowed)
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
        return rows, scope_pid, allowed

    @router.get("/api/alerts")
    def list_alerts(
        request: Request, status: str | None = None, domain: str | None = None, camera_id: str | None = None,
        severity: str | None = None, since: float | None = None, until: float | None = None,
        limit: int | None = None, offset: int = 0, project_id: str | None = None,
    ) -> dict[str, Any]:
        rows, scope_pid, allowed = _alert_rows(request, project_id, status, domain, camera_id, severity, since, until)
        total = len(rows)
        start = max(0, int(offset or 0))
        if limit is not None:
            take = max(1, min(2000, int(limit)))
            rows = rows[start:start + take]
        elif start:
            rows = rows[start:]
        stats = alert_stats(scope_pid, allowed)
        return {"items": rows, "stats": stats, "total": total, "limit": limit, "offset": start}

    @router.get("/api/alerts/export.csv")
    def export_alerts_csv(
        request: Request, status: str | None = None, domain: str | None = None,
        camera_id: str | None = None, severity: str | None = None,
        since: float | None = None, until: float | None = None, project_id: str | None = None,
    ) -> StreamingResponse:
        """服务端导出告警台账 CSV（UTF-8 BOM，Excel 可直接打开；对应参考项目 violations/export）。"""
        rows, _scope_pid, _allowed = _alert_rows(request, project_id, status, domain, camera_id, severity, since, until)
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

    @router.get("/api/alerts/{alert_id}")
    def get_alert(alert_id: str, request: Request) -> dict[str, Any]:
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"))
        return {"alert": alert}

    @router.get("/api/alerts/{alert_id}/clips")
    def alert_clips(alert_id: str, request: Request) -> dict[str, Any]:
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"))
        items = get_camera_manager().find_clips(str(alert.get("dedupe_key") or ""))
        return {"alert_id": alert_id, "dedupe_key": alert.get("dedupe_key"), "items": items, "count": len(items)}

    @router.post("/api/alerts/{alert_id}/clips/archive")
    def archive_alert_clips(
        alert_id: str, request: Request, _auth: dict[str, Any] = Depends(write_auth),
    ) -> dict[str, Any]:
        """把告警关联的本地 MP4 片段与触发帧 JPEG 归档到对象存储（S3 / 本地 data/objects）。"""
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"), need_write=True)
        _perm = _auth
        clips = get_camera_manager().find_clips(str(alert.get("dedupe_key") or ""))
        archived: list[dict[str, Any]] = []
        for clip in clips:
            camera_id = clip.get("camera_id", "")
            for field, media_type in (("clip", "video/mp4"), ("snapshot", "image/jpeg")):
                name = clip.get(field)
                if not name:
                    continue
                path = get_camera_manager().resolve_clip(camera_id, name)
                if path is None:
                    continue
                pid = str(alert.get("project_id") or "default")
                key = f"evidence/{pid}/clips/{alert_id}/{clip.get('clip_id', 'clip')}/{name}"
                try:
                    data = path.read_bytes()
                    meta = get_object_store().put(key, data, media_type)
                except Exception as exc:  # noqa: BLE001
                    archived.append({"clip_id": clip.get("clip_id"), "kind": field, "ok": False, "error": type(exc).__name__})
                    continue
                archived.append({"clip_id": clip.get("clip_id"), "kind": field, "ok": True, **meta})
        _store().audit(str(_perm.get("subject") or "api"), "evidence.clips.archive", "alert", alert_id,
                    {"clips": len(clips), "archived": len([a for a in archived if a.get("ok")])},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"alert_id": alert_id, "clips": len(clips), "archived": archived}

    @router.get("/api/alerts/{alert_id}/evidence")
    def alert_evidence(alert_id: str, request: Request) -> dict[str, Any]:
        """告警证据包：结构化证据、帧快照、生命周期时间线与关联监测时序。"""
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"))
        return _build_alert_evidence(alert_id)

    def _build_alert_evidence(alert_id: str) -> dict[str, Any]:
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        snapshots = _store().list_evidence(alert_id, 20)
        audits = _store().resource_audit(alert_id, 100)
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
            sensor_series = _store().sensor_series_around(
                str(sensor_id), float(alert.get("created_at") or time.time()), 21600.0,
                project_id=str(alert.get("project_id") or "default"),
            )
        clips = get_camera_manager().find_clips(str(alert.get("dedupe_key") or ""))
        return {
            "alert": alert, "snapshots": snapshots, "timeline": timeline,
            "sensor_id": sensor_id, "sensor_series": sensor_series,
            "evidence": ev, "clips": clips,
        }

    @router.post("/api/alerts/{alert_id}/evidence/archive")
    def archive_alert_evidence(
        alert_id: str, request: Request, body: EvidenceArchivePayload | None = None,
        _auth: dict[str, Any] = Depends(write_auth),
    ) -> dict[str, Any]:
        """把告警证据包归档为 JSON 对象（S3 兼容对象存储或本地 data/objects）。"""
        alert = _store().get_alert(alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, alert.get("project_id"), need_write=True)
        _perm = _auth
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
            meta = get_object_store().put(key, data, "application/json")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=503, detail=f"对象存储不可用：{type(exc).__name__}") from exc
        _store().audit(str(_perm.get("subject") or "api"), "evidence.archive", "alert", alert_id,
                    {"key": key, "size": meta.get("size"), "backend": meta.get("backend")},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"archive": {**meta, "alert_id": alert_id, "created_at": now, "subject": _perm.get("subject") or "api"}}

    @router.get("/api/evidence/archives")
    def list_alert_evidence_archives(request: Request, alert_id: str | None = None,
                                     project_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        scope_pid, allowed = read_scope(request, project_id)
        prefixes = ([f"evidence/{scope_pid}/", f"evidence/clips/{scope_pid}/"] if scope_pid else ["evidence/"])
        all_items: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        try:
            for prefix in prefixes:
                for it in get_object_store().list(prefix):
                    key = str(it.get("key") or "")
                    if key and key in seen_keys:
                        continue
                    seen_keys.add(key)
                    all_items.append(it)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=503, detail=f"对象存储不可用：{type(exc).__name__}") from exc
        if allowed is not None and scope_pid is None:
            known = {p["id"] for p in _store().list_projects()}

            def _archive_project(key: str) -> str:
                parts = key.split("/")
                pid = parts[2] if len(parts) >= 3 and parts[1] == "clips" else (parts[1] if len(parts) >= 2 else "default")
                return pid if pid in known or pid == "default" else "default"

            all_items = [it for it in all_items if _archive_project(str(it.get("key") or "")) in allowed]
        if alert_id:
            needle = f"/{alert_id}/"
            all_items = [it for it in all_items
                         if needle in str(it.get("key") or "") or str(it.get("key") or "").startswith(f"evidence/{alert_id}/")]
        items = all_items[: max(1, min(200, int(limit or 50)))]
        return {"items": items, "total": len(all_items), "backend": get_object_store().status().get("backend")}

    @router.post("/api/alerts/{alert_id}/transition")
    def transition_alert(alert_id: str, body: AlertAction, request: Request,
                         _auth: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        _perm = _auth
        existing = _store().get_alert(alert_id)
        if existing is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            actor = body.actor if _perm.get("mode") == "open" else (_perm.get("subject") or body.actor)
            alert = _store().transition(alert_id, body.action, actor=actor)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="告警不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        bump_state()
        pid = str(alert.get("project_id") or existing.get("project_id") or "default")
        stats = _store().project_summary(pid)["alerts"] if pid != "default" else _store().stats()
        return {"alert": alert, "stats": stats}

    return router
