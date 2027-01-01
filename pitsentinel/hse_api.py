"""HSE 管理接口路由（v1.33.0 从 app.py 拆出的独立模块）。

覆盖人员/证书/培训、巡检、危险源、作业票、事故、到期提醒与浙江 RSK 监管编码导出；
所有列表与按 ID 读取均遵守项目访问范围，写接口按资源所属项目二次校验。
"""
from __future__ import annotations

import csv
import io
import os
import time
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from pitsentinel import access as access_mod
from pitsentinel.api_models import (
    CertificateIn, HazardIn, HazardUpdateIn, IncidentIn, IncidentUpdateIn, InspectionIn,
    PermitDecisionIn, PermitIn, PersonnelIn, PersonnelUpdateIn, RegulatorySubmitIn,
    ReminderDispatchIn, TrainingIn,
)
from pitsentinel.regulatory import (
    TOKEN_ENV, ZHEJIANG_RSK, build_submission_payload, export_records as regulatory_export,
    regulatory_config_from_env, submit_payload,
)


def build_hse_router(
    *,
    get_store: Callable[[], Any],
    write_auth: Any,
    ensure_project_access: Callable[..., None],
    read_scope: Callable[[Request, str | None], tuple[str | None, set[str] | None]],
    get_reminder_notifier: Callable[[], Any],
) -> APIRouter:
    router = APIRouter()

    def _exists(store: Any, pid: str) -> None:
        if pid != "default" and not store.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")

    def _require_row(store: Any, table: str, row_id: int, label: str) -> dict[str, Any]:
        row = store._hse_row(table, row_id)  # noqa: SLF001
        if row is None:
            raise HTTPException(status_code=404, detail=f"{label}不存在")
        return row

    def _personnel_summary_scoped(store: Any, pid: str | None, allowed: set[str] | None) -> dict[str, Any]:
        if allowed is None:
            return store.personnel_summary(project_id=pid)
        people = access_mod.filter_project_rows(store.list_personnel(project_id=pid), allowed)
        certs = access_mod.filter_project_rows(store.list_certificates(project_id=pid), allowed)
        return {
            "total": len(people), "active": sum(1 for p in people if p.get("status") == "active"),
            "certificates": {
                "total": len(certs),
                "expired": sum(1 for c in certs if c.get("state") == "expired"),
                "expiring": sum(1 for c in certs if c.get("state") == "expiring"),
            },
            "expiring_soon": [c for c in certs if c.get("state") in {"expired", "expiring"}][:20],
        }

    def _build_reminders(store: Any, project_id: str | None, days: int,
                         allowed: set[str] | None = None) -> dict[str, Any]:
        now = time.time()
        certs = access_mod.filter_project_rows(store.expiring_certificates(days=days, project_id=project_id), allowed)
        overdue = [
            w for w in access_mod.filter_project_rows(
                store.list_work_orders(project_id=project_id, limit=500), allowed)
            if w.get("status") != "closed" and w.get("due_at") is not None and float(w["due_at"]) < now
        ]
        permits = [
            p for p in access_mod.filter_project_rows(store.list_permits(project_id=project_id, limit=500), allowed)
            if p.get("status") == "approved" and p.get("valid_to") and float(p["valid_to"]) <= now + days * 86400
        ]
        return {"generated_at": now, "project_id": project_id or "", "days": days,
                "certificates": certs, "overdue_work_orders": overdue, "expiring_permits": permits,
                "counts": {"certificates": len(certs), "overdue_work_orders": len(overdue), "expiring_permits": len(permits)},
                "total": len(certs) + len(overdue) + len(permits)}

    # ---------------- 人员 / 证书 / 培训（R-27） ----------------

    @router.get("/api/personnel")
    def list_personnel(request: Request, project_id: str | None = None, status: str | None = None) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.list_personnel(project_id=scope_pid, status=status), allowed)
        return {"items": items, "summary": _personnel_summary_scoped(store, scope_pid, allowed), "ts": time.time()}

    @router.post("/api/personnel")
    def create_personnel(payload: PersonnelIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        _exists(store, payload.project_id)
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = store.create_personnel(payload.project_id, payload.name, role_type=payload.role_type, team=payload.team,
                                          phone=payload.phone, id_card_last4=payload.id_card_last4)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "personnel.create", "personnel", str(item["id"]), {"project_id": item["project_id"]})
        return {"ok": True, "item": item}

    @router.patch("/api/personnel/{pid}")
    def update_personnel(pid: int, payload: PersonnelUpdateIn, request: Request,
                         _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        existing = _require_row(store, "personnel", pid, "人员")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            item = store._hse_update("personnel", pid, payload.model_dump(exclude_unset=True), store.PERSONNEL_COLS - {"project_id"})  # noqa: SLF001
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "item": item}

    @router.post("/api/personnel/{pid}/certificates")
    def add_certificate(pid: int, payload: CertificateIn, request: Request,
                        _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        person = _require_row(store, "personnel", pid, "人员")
        ensure_project_access(request, person.get("project_id"), need_write=True)
        try:
            item = store.add_certificate(pid, payload.cert_type, payload.cert_no, payload.issued_at, payload.expires_at, payload.note)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "certificate.create", "certificate", str(item["id"]), {"project_id": item["project_id"], "personnel_id": pid})
        return {"ok": True, "item": item}

    @router.get("/api/personnel/{pid}/certificates")
    def list_person_certificates(pid: int, request: Request, days: int = 30) -> dict[str, Any]:
        store = get_store()
        person = _require_row(store, "personnel", pid, "人员")
        ensure_project_access(request, person.get("project_id"))
        return {"items": store.list_certificates(personnel_id=pid, days=days)}

    @router.delete("/api/certificates/{cid}")
    def delete_certificate(cid: int, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        cert = store.get_certificate(cid)
        if cert is None:
            raise HTTPException(status_code=404, detail="证书记录不存在")
        ensure_project_access(request, cert.get("project_id"), need_write=True)
        store.delete_certificate(cid)
        return {"ok": True}

    @router.get("/api/certificates/expiring")
    def expiring_certificates(request: Request, days: int = 30, project_id: str | None = None) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.expiring_certificates(days=days, project_id=scope_pid), allowed)
        return {"items": items, "days": days}

    @router.post("/api/personnel/{pid}/training")
    def add_training(pid: int, payload: TrainingIn, request: Request,
                     _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        person = _require_row(store, "personnel", pid, "人员")
        ensure_project_access(request, person.get("project_id"), need_write=True)
        item = store.add_training(pid, payload.training_type, payload.title, payload.trained_at, payload.trainer,
                                  payload.hours, payload.evidence_note)
        return {"ok": True, "item": item}

    @router.get("/api/personnel/{pid}/training")
    def list_person_training(pid: int, request: Request) -> dict[str, Any]:
        store = get_store()
        person = _require_row(store, "personnel", pid, "人员")
        ensure_project_access(request, person.get("project_id"))
        return {"items": store.list_training(personnel_id=pid)}

    # ---------------- 巡检 / 危险源 / 作业票 / 事故（R-28） ----------------

    @router.get("/api/inspections")
    def list_inspections(request: Request, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.list_inspections(project_id=scope_pid, limit=limit), allowed)
        return {"items": items}

    @router.post("/api/inspections")
    def create_inspection(payload: InspectionIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        _exists(store, payload.project_id)
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = store.create_inspection(payload.project_id, payload.title, payload.template_code, payload.inspector,
                                           payload.location, [i.model_dump() for i in payload.items], payload.signature, payload.inspected_at)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "inspection.create", "inspection", str(item["id"]),
                    {"project_id": item["project_id"], "findings": item["findings_count"]})
        return {"ok": True, "item": item}

    @router.get("/api/inspections/{iid}")
    def get_inspection(iid: int, request: Request) -> dict[str, Any]:
        store = get_store()
        item = store.get_inspection(iid)
        if item is None:
            raise HTTPException(status_code=404, detail="巡检记录不存在")
        ensure_project_access(request, item.get("project_id"))
        return {"item": item}

    @router.get("/api/hazards")
    def list_hazards(request: Request, project_id: str | None = None, status: str | None = None,
                     limit: int = 200) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.list_hazards(project_id=scope_pid, status=status, limit=limit), allowed)
        return {"items": items}

    @router.post("/api/hazards")
    def create_hazard(payload: HazardIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        _exists(store, payload.project_id)
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = store.create_hazard(payload.project_id, payload.title, payload.category, payload.likelihood, payload.severity,
                                       payload.controls, payload.source_type, payload.source_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "hazard.create", "hazard", str(item["id"]), {"project_id": item["project_id"], "risk_level": item["risk_level"]})
        return {"ok": True, "item": item}

    @router.patch("/api/hazards/{hid}")
    def update_hazard(hid: int, payload: HazardUpdateIn, request: Request,
                      _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        existing = _require_row(store, "hazards", hid, "危险源")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            item = store.update_hazard(hid, payload.model_dump(exclude_unset=True))
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "item": item}

    @router.get("/api/work-permits")
    def list_work_permits(request: Request, project_id: str | None = None, status: str | None = None,
                          limit: int = 200) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.list_permits(project_id=scope_pid, status=status, limit=limit), allowed)
        return {"items": items}

    @router.post("/api/work-permits")
    def create_work_permit(payload: PermitIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        _exists(store, payload.project_id)
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = store.create_permit(payload.project_id, payload.permit_type, payload.title, payload.location,
                                       payload.applicant, payload.approver, payload.valid_from, payload.valid_to, payload.conditions)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "permit.create", "work_permit", str(item["id"]), {"project_id": item["project_id"], "type": item["permit_type"]})
        return {"ok": True, "item": item}

    @router.post("/api/work-permits/{pid}/decision")
    def decide_work_permit(pid: int, payload: PermitDecisionIn, request: Request,
                           _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        existing = _require_row(store, "work_permits", pid, "作业票")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            item = store.decide_permit(pid, payload.decision, payload.approver, payload.conditions)
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit(payload.approver or "api", f"permit.{payload.decision}", "work_permit", str(pid),
                    {"project_id": item.get("project_id"), "status": item.get("status")})
        return {"ok": True, "item": item}

    @router.get("/api/incidents")
    def list_hse_incidents(request: Request, project_id: str | None = None, limit: int = 100) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(store.list_incidents(project_id=scope_pid, limit=limit), allowed)
        return {"items": items}

    @router.post("/api/incidents")
    def create_hse_incident(payload: IncidentIn, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        _exists(store, payload.project_id)
        ensure_project_access(request, payload.project_id, need_write=True)
        try:
            item = store.create_incident(payload.project_id, payload.title, payload.level, payload.location,
                                         payload.occurred_at, payload.description, payload.timeline)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        store.audit("api", "incident.create", "incident", str(item["id"]), {"project_id": item["project_id"], "level": item["level"]})
        return {"ok": True, "item": item}

    @router.patch("/api/incidents/{iid}")
    def update_hse_incident(iid: int, payload: IncidentUpdateIn, request: Request,
                            _auth: None = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        existing = _require_row(store, "incidents", iid, "事故记录")
        ensure_project_access(request, existing.get("project_id"), need_write=True)
        try:
            item = store.update_incident(iid, payload.model_dump(exclude_unset=True))
        except (ValueError, KeyError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "item": item}

    # ---------------- 到期提醒 / 监管编码导出（R-29 / R-32） ----------------

    @router.get("/api/reminders")
    def reminders(request: Request, project_id: str | None = None, days: int = 30) -> dict[str, Any]:
        """到期/逾期提醒聚合：证书到期、工单逾期、作业票即将到期。"""
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        return _build_reminders(store, scope_pid, days, allowed)

    @router.post("/api/reminders/dispatch")
    def dispatch_reminders(payload: ReminderDispatchIn, request: Request,
                           _auth: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        """把提醒聚合结果通过 Webhook 外发；未配置提醒/告警 Webhook 时 delivered=0。"""
        store = get_store()
        _exists(store, payload.project_id or "default")
        ensure_project_access(request, payload.project_id, need_write=True)
        data = _build_reminders(store, payload.project_id, payload.days)
        notifier = get_reminder_notifier()
        delivered = 0
        if not payload.dry_run:
            delivered = notifier.notify_sync(payload.project_id or "default", payload.days, data)
            store.audit(str(_auth.get("subject") or "api"), "reminders.dispatch", "reminders", payload.project_id or "default",
                        {"project_id": payload.project_id or "default", "counts": data["counts"], "delivered": delivered},
                        trace_id=getattr(request.state, "trace_id", ""))
        return {"ok": True, "dry_run": payload.dry_run, "enabled": bool(notifier.enabled),
                "delivered": 0 if payload.dry_run else delivered, "counts": data["counts"], "total": data["total"],
                "project_id": payload.project_id or "default", "days": payload.days}

    @router.get("/api/regulatory/codes")
    def regulatory_codes() -> dict[str, Any]:
        return {"region": "浙江省“智安工兵”", "codes": ZHEJIANG_RSK, "count": len(ZHEJIANG_RSK),
                "rule_mapping": {"ppe": ["RSK-005"], "surcharge": ["RSK-012"], "edge": ["RSK-013", "RSK-018"]},
                "note": "本地编码映射与可配置上报适配；未配置端点或未收到平台 2xx 时 submission_status 保持 not_submitted，不代表已上报。"}

    @router.get("/api/regulatory/export")
    def regulatory_export_api(request: Request, project_id: str = "default", format: str = "json") -> Any:
        store = get_store()
        scope_pid, _allowed = read_scope(request, project_id)
        alerts = store.list_alerts(project_id=scope_pid or "default")
        records = regulatory_export(alerts, project_id=scope_pid or "default")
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
        return {"project_id": scope_pid or "default", "records": records, "count": len(records),
                "submission_status": "not_submitted", "note": "本地映射导出，未向监管平台上报。配置 PITSENTINEL_REGULATORY_ENDPOINT 后可通过 /api/regulatory/submit 上报。"}

    @router.get("/api/regulatory/status")
    def regulatory_status(request: Request, project_id: str | None = None) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        pid = scope_pid or "default"
        alerts = store.list_alerts(project_id=scope_pid) if scope_pid is None else access_mod.filter_project_rows(
            store.list_alerts(project_id=scope_pid), allowed)
        records = regulatory_export(alerts, project_id=pid)
        cfg = regulatory_config_from_env(os.environ)
        history = store.list_regulatory_submissions(project_id=pid, limit=10)
        return {
            "project_id": pid, "config": cfg, "mapped_records": len(records),
            "latest_submission": history[0] if history else None,
            "submitted_count": sum(1 for h in history if h.get("submitted")),
            "note": "配置端点与令牌仅来自服务端环境变量；前端/接口不回显令牌。",
        }

    @router.get("/api/regulatory/submissions")
    def regulatory_submissions(request: Request, project_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        store = get_store()
        scope_pid, allowed = read_scope(request, project_id)
        rows = store.list_regulatory_submissions(project_id=scope_pid, limit=limit)
        if allowed is not None:
            rows = access_mod.filter_project_rows(rows, allowed)
        return {"project_id": scope_pid or "", "items": rows, "count": len(rows)}

    @router.post("/api/regulatory/submit")
    def regulatory_submit(payload: RegulatorySubmitIn, request: Request,
                          _auth: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        pid = payload.project_id or "default"
        _exists(store, pid)
        ensure_project_access(request, pid, need_write=True)
        alerts = store.list_alerts(project_id=pid)
        records = regulatory_export(alerts, project_id=pid)
        cfg = regulatory_config_from_env(os.environ)
        public_cfg = {k: v for k, v in cfg.items() if k != "token_configured"} | {"token_configured": cfg["token_configured"]}
        if payload.dry_run:
            preview = build_submission_payload(records, pid)
            return {"ok": True, "dry_run": True, "submitted": False, "status": "preview",
                    "record_count": len(records), "payload": preview, "config": public_cfg,
                    "detail": "预览载荷，未发送任何网络请求。"}
        if cfg["endpoint_present"] and not cfg["endpoint_valid"]:
            raise HTTPException(status_code=400, detail="PITSENTINEL_REGULATORY_ENDPOINT 必须是 http(s) URL")
        if not records:
            return {"ok": True, "dry_run": False, "submitted": False, "status": "empty",
                    "record_count": 0, "config": public_cfg, "detail": "当前项目没有可映射的 RSK 告警，未发送请求。"}
        if not cfg["configured"]:
            return {"ok": True, "dry_run": False, "submitted": False, "status": "not_configured",
                    "record_count": len(records), "config": public_cfg,
                    "detail": "未配置 PITSENTINEL_REGULATORY_ENDPOINT：仅支持本地导出/预览，未向监管平台上报。"}
        submit_obj = build_submission_payload(records, pid)
        result = submit_payload(
            submit_obj, cfg["endpoint"], token=str(os.environ.get(TOKEN_ENV) or "").strip(),
            timeout=float(cfg["timeout_s"]),
        )
        actor = str(_auth.get("subject") or "api") if isinstance(_auth, dict) else "api"
        row = store.record_regulatory_submission(
            submission_id=submit_obj["submission_id"], project_id=pid, endpoint=cfg["endpoint"],
            status=result["status"], submitted=bool(result["submitted"]), http_status=result.get("http_status"),
            record_count=len(records), receipt=str(result.get("receipt") or ""), detail=str(result.get("detail") or ""),
            created_by=actor,
        )
        store.audit(actor, "regulatory.submit", "regulatory", submit_obj["submission_id"],
                    {"project_id": pid, "status": result["status"], "submitted": result["submitted"],
                     "record_count": len(records), "http_status": result.get("http_status")},
                    trace_id=getattr(request.state, "trace_id", ""), project_id=pid)
        return {"ok": True, "dry_run": False, "submission_id": submit_obj["submission_id"],
                "submission_row_id": row.get("id"), "record_count": len(records), "project_id": pid,
                "config": public_cfg, **result}

    return router
