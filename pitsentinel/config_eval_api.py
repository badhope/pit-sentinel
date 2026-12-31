"""检测评估与规则阈值配置路由（v1.36.0 从 app.py 拆出）。"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from pitsentinel.api_models import ConfigRollbackPayload, DetectionEvalPayload, EvaluationCaseIn, ThresholdConfigPayload


def build_config_eval_router(
    *,
    get_store: Callable[[], Any],
    get_engine: Callable[[], Any],
    write_auth: Any,
    require_permission: Callable[[str], Any],
    ensure_default_config_version: Callable[[], None],
) -> APIRouter:
    router = APIRouter()

    def _store():
        return get_store()

    @router.get("/api/evaluation/summary")
    def evaluation_summary() -> dict[str, Any]:
        return _store().evaluation_summary()


    @router.post("/api/evaluation/detections")
    def evaluate_detections(body: DetectionEvalPayload, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """按图像批次评估检测模型：mAP@50/75/50-95 与混淆矩阵（基于 supervision.metrics）。"""
        from pitsentinel.metrics import evaluate_detection_batch

        try:
            return evaluate_detection_batch(
                body.predictions, body.targets, classes=body.classes,
                conf_threshold=body.conf_threshold, iou_threshold=body.iou_threshold,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


    @router.get("/api/evaluation/cases")
    def evaluation_cases(limit: int = 200) -> dict[str, Any]:
        return {"items": _store().list_evaluation_cases(limit), "summary": _store().evaluation_summary()}


    @router.post("/api/evaluation/cases")
    def add_evaluation_case(
        body: EvaluationCaseIn, request: Request,
        _perm: dict[str, Any] = Depends(require_permission("evaluation.write")),
    ) -> dict[str, Any]:
        alert = _store().get_alert(body.alert_id) if body.alert_id else None
        if body.alert_id and alert is None:
            raise HTTPException(status_code=404, detail="告警不存在")
        domain = body.domain or (alert or {}).get("domain") or "deep_pit"
        rule = body.rule or (alert or {}).get("rule") or ""
        case = _store().add_evaluation_case(
            alert_id=body.alert_id or "", domain=domain, rule=rule,
            predicted=body.predicted, ground_truth=body.ground_truth,
            category=body.category, note=body.note, actor=str(_perm.get("subject") or "api"),
        )
        _store().audit(str(_perm.get("subject") or "api"), "evaluation.case.add", "evaluation", str(case["id"]),
                    {"alert_id": case["alert_id"], "rule": rule, "predicted": body.predicted, "ground_truth": body.ground_truth},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"case": case, "summary": _store().evaluation_summary()}


    @router.get("/api/config/thresholds")
    def get_thresholds() -> dict[str, Any]:
        return {"config": asdict(get_engine().config), "versions": _store().list_config_versions(10)}


    @router.put("/api/config/thresholds")
    def put_thresholds(body: ThresholdConfigPayload, request: Request, _perm: dict[str, Any] = Depends(require_permission("config.edit"))) -> dict[str, Any]:
        for key, value in body.model_dump().items():
            if value <= 0:
                raise HTTPException(status_code=400, detail=f"{key} 必须大于 0")
        ensure_default_config_version()
        for key, value in body.model_dump().items():
            setattr(get_engine().config, key, float(value))
        payload = asdict(get_engine().config)
        actor = "api" if _perm.get("mode") == "open" else (_perm.get("subject") or "api")
        _store().record_config_version(actor, payload)
        _store().audit(actor, "config.thresholds.update", "config", "engine", payload,
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"config": payload, "versions": _store().list_config_versions(10)}


    @router.post("/api/config/thresholds/rollback/{version_id}")
    def rollback_thresholds(version_id: int, request: Request, body: ConfigRollbackPayload | None = None,
                            _perm: dict[str, Any] = Depends(require_permission("config.rollback"))) -> dict[str, Any]:
        version = _store().get_config_version(version_id)
        if version is None:
            raise HTTPException(status_code=404, detail="配置版本不存在")
        raw = version.get("payload") or {}
        try:
            validated = ThresholdConfigPayload(**{k: float(raw[k]) for k in ThresholdConfigPayload.model_fields if k in raw})
        except (TypeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail="历史配置版本数据不合法，无法回滚") from exc
        values = validated.model_dump()
        if any(v <= 0 for v in values.values()):
            raise HTTPException(status_code=400, detail="历史配置版本包含非正数阈值，拒绝回滚")
        for key, value in values.items():
            setattr(get_engine().config, key, float(value))
        fallback_actor = (body.actor if body else "api") or "api"
        actor = fallback_actor if _perm.get("mode") == "open" else (_perm.get("subject") or fallback_actor)
        payload = asdict(get_engine().config)
        _store().record_config_version(f"rollback:v{version_id} ({actor})", payload)
        _store().audit(actor, "config.thresholds.rollback", "config", "engine",
                    {"from_version": version_id, "payload": payload}, trace_id=getattr(request.state, "trace_id", ""))
        return {"config": payload, "versions": _store().list_config_versions(10), "rolled_back_to": version_id}



    return router
