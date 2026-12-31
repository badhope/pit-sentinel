"""基坑哨兵现场工具：把现有 engine/store/knowledge/vision 能力注册成 Agent 工具。

安全原则：这里没有确认/关闭告警、修改阈值、控制设备的工具；唯一写工具是
create_alert_task（创建派单任务，必须经过人工审批）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .rag import KnowledgeBase
from .tools import Tool, ToolRegistry
from .vision import VisionInspector

SEVERITY_LABELS = {"high": "高风险", "medium": "中风险", "low": "低风险"}


def _severity_label(value: Any) -> Any:
    return SEVERITY_LABELS.get(value, value) if isinstance(value, str) else value


@dataclass
class SiteToolContext:
    dashboard: Callable[[], dict[str, Any]]
    list_alerts: Callable[[str | None, int], list[dict[str, Any]]]
    get_alert: Callable[[str], dict[str, Any] | None]
    latest: Callable[[], dict[str, Any] | None]
    create_dispatch: Callable[[str, str, int, str], dict[str, Any]]
    list_dispatch: Callable[[int], list[dict[str, Any]]]
    knowledge: KnowledgeBase
    vision: VisionInspector
    sensor_history: Callable[[str, float], list[dict[str, Any]]] | None = None


def build_site_tools(registry: ToolRegistry, ctx: SiteToolContext) -> None:
    def _empty() -> dict[str, Any]:
        return {"type": "object", "properties": {}}

    def get_site_overview() -> dict[str, Any]:
        d = ctx.dashboard()
        latest = d.get("latest") or {}
        return {
            "connected": d.get("connected"),
            "latest_risk_score": latest.get("risk_score"),
            "latest_risk_level": latest.get("risk_level"),
            "latest_scenario": latest.get("scenario"),
            "latest_events": [
                {"rule": e.get("rule"), "severity": e.get("severity"),
                 "severity_label": _severity_label(e.get("severity")),
                 "title": e.get("title")}
                for e in latest.get("events", [])
            ],
            "stats": d.get("stats"),
            "alerts_total": len(d.get("alerts") or []),
        }

    def list_alerts(status: str | None = None, limit: int = 20) -> dict[str, Any]:
        items = ctx.list_alerts(status, int(limit or 20))
        return {
            "items": [
                {
                    "id": a.get("id"), "domain": a.get("domain"), "rule": a.get("rule"),
                    "severity": a.get("severity"),
                    "severity_label": _severity_label(a.get("severity")),
                    "title": a.get("title"), "status": a.get("status"),
                    "status_label": a.get("status_label"), "detail": a.get("detail"),
                    "updated_at": a.get("updated_at"),
                }
                for a in items
            ],
            "count": len(items),
        }

    def get_alert_evidence(alert_id: str) -> dict[str, Any]:
        alert = ctx.get_alert(alert_id)
        if alert is None:
            return {"error": f"告警不存在：{alert_id}"}
        return {
            "alert": {
                "id": alert.get("id"), "domain": alert.get("domain"), "rule": alert.get("rule"),
                "severity": alert.get("severity"),
                "severity_label": _severity_label(alert.get("severity")),
                "title": alert.get("title"), "detail": alert.get("detail"),
                "suggestion": alert.get("suggestion"), "confidence": alert.get("confidence"),
                "status": alert.get("status"), "status_label": alert.get("status_label"),
                "camera_id": alert.get("camera_id"), "created_at": alert.get("created_at"),
                "updated_at": alert.get("updated_at"),
            },
            "evidence": alert.get("evidence") or {},
        }

    def get_sensor_history(sensor_id: str, hours: int = 24) -> dict[str, Any]:
        readings: list[dict[str, Any]] = []
        if ctx.sensor_history is not None:
            try:
                rows = ctx.sensor_history(sensor_id, float(hours or 24))
            except Exception:  # noqa: BLE001 - history store is optional
                rows = []
            if rows:
                return {
                    "sensor_id": sensor_id, "hours": int(hours or 24),
                    "readings": rows[-200:], "count": len(rows), "source": "sensor_readings",
                }
        for a in ctx.list_alerts(None, 200):
            if a.get("rule") != "sensor":
                continue
            ev = a.get("evidence") or {}
            if str(ev.get("sensor_id", "")) != str(sensor_id):
                continue
            readings.append({
                "alert_id": a.get("id"), "status": a.get("status"),
                "value": ev.get("value"), "unit": ev.get("unit"), "kind": ev.get("kind"),
                "rate_1h_pct": ev.get("rate_1h_pct"), "rate_1h_abs": ev.get("rate_1h_abs"),
                "threshold": ev.get("threshold"), "timestamp": ev.get("timestamp") or a.get("created_at"),
            })
        latest = ctx.latest() or {}
        for reading in latest.get("sensors") or []:
            if str(reading.get("sensor_id")) == str(sensor_id):
                readings.append({**reading, "source": "latest_frame"})
        return {
            "sensor_id": sensor_id,
            "hours": int(hours or 24),
            "readings": readings,
            "note": "演示数据库仅保留告警时刻读数；接入实时监测台账后可返回完整时序。" if len(readings) <= 1 else "",
        }

    async def inspect_alert_frame(alert_id: str, question: str = "") -> dict[str, Any]:
        alert = ctx.get_alert(alert_id)
        if alert is None:
            return {"error": f"告警不存在：{alert_id}"}
        return await ctx.vision.inspect_alert_frame(alert, question)

    def search_regulations(query: str, top_k: int = 4) -> dict[str, Any]:
        return ctx.knowledge.search(query, int(top_k or 4))

    def create_alert_task(alert_id: str, assignee: str, due_minutes: int = 30, note: str = "") -> dict[str, Any]:
        alert = ctx.get_alert(alert_id)
        if alert is None:
            return {"error": f"告警不存在：{alert_id}"}
        if not str(assignee or "").strip():
            return {"error": "assignee 不能为空"}
        if due_minutes < 1 or due_minutes > 1440:
            return {"error": "due_minutes 需在 1–1440 分钟之间"}
        task = ctx.create_dispatch(str(alert_id), str(assignee).strip(), int(due_minutes), str(note or ""))
        return {"created": True, "task": task, "alert_status": alert.get("status")}

    def summarize_shift(hours: int = 8) -> dict[str, Any]:
        alerts = ctx.list_alerts(None, 200)
        stats = (ctx.dashboard().get("stats") or {})
        by_rule: dict[str, int] = {}
        for a in alerts:
            by_rule[a.get("rule", "")] = by_rule.get(a.get("rule", ""), 0) + 1
        active = [a for a in alerts if a.get("status") != "closed"]
        return {
            "hours": int(hours or 8),
            "stats": stats,
            "counts_by_rule": by_rule,
            "active_alerts": [
                {"id": a.get("id"), "rule": a.get("rule"), "severity": a.get("severity"),
                 "severity_label": _severity_label(a.get("severity")),
                 "title": a.get("title"), "status": a.get("status"),
                 "status_label": a.get("status_label") or a.get("status")}
                for a in active[:10]
            ],
            "dispatch_tasks": ctx.list_dispatch(20),
        }

    registry.register(Tool(
        name="get_site_overview",
        description="读取当前基坑现场态势：最新风险分/等级、规则事件、告警统计。",
        parameters=_empty(), risk="safe", handler=get_site_overview,
        summary="查看现场态势", timeout=5.0,
    ))
    registry.register(Tool(
        name="list_alerts",
        description="列出告警台账，可按 status（pending/confirmed/in_progress/closed）筛选并限制条数。",
        parameters={
            "type": "object",
            "properties": {
                "status": {"type": "string", "description": "可选：pending/confirmed/in_progress/closed"},
                "limit": {"type": "integer", "description": "可选：最多返回条数，默认 20"},
            },
        },
        risk="safe", handler=list_alerts, summary="查询告警列表", timeout=5.0,
    ))
    registry.register(Tool(
        name="get_alert_evidence",
        description="读取指定告警 ID 的规则命中证据、置信度、处置建议、相机与时间信息。",
        parameters={
            "type": "object",
            "properties": {"alert_id": {"type": "string", "description": "告警 ID，如 A-XXXXXXXXXX"}},
            "required": ["alert_id"],
        },
        risk="safe", handler=get_alert_evidence, summary="查看告警证据", timeout=5.0,
    ))
    registry.register(Tool(
        name="get_sensor_history",
        description="读取指定监测传感器（如 ZL-03）的历史读数与越限信息；演示库仅保留告警时刻数据。",
        parameters={
            "type": "object",
            "properties": {
                "sensor_id": {"type": "string", "description": "传感器编号，如 ZL-03"},
                "hours": {"type": "integer", "description": "可选：回溯小时数，默认 24"},
            },
            "required": ["sensor_id"],
        },
        risk="safe", handler=get_sensor_history, summary="查询传感器历史", timeout=5.0,
    ))
    registry.register(Tool(
        name="inspect_alert_frame",
        description="对指定告警的关键帧做多模态复核；未配置 VLM 或没有关键帧时返回 degraded=true。",
        parameters={
            "type": "object",
            "properties": {
                "alert_id": {"type": "string", "description": "告警 ID"},
                "question": {"type": "string", "description": "可选：复核问题"},
            },
            "required": ["alert_id"],
        },
        risk="safe", handler=inspect_alert_frame, summary="多模态复核关键帧", timeout=30.0,
    ))
    registry.register(Tool(
        name="search_regulations",
        description="检索内置规范/施工方案知识库，返回片段与来源引用；没有结果时如实返回空。",
        parameters={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词或问题"},
                "top_k": {"type": "integer", "description": "可选：返回片段数，默认 4"},
            },
            "required": ["query"],
        },
        risk="safe", handler=search_regulations, summary="检索规范知识库", timeout=5.0,
    ))
    registry.register(Tool(
        name="summarize_shift",
        description="汇总班次告警统计、未闭环告警、高频规则与已创建派单任务。",
        parameters={
            "type": "object",
            "properties": {"hours": {"type": "integer", "description": "可选：班次小时数，默认 8"}},
        },
        risk="safe", handler=summarize_shift, summary="生成班次复盘数据", timeout=5.0,
    ))
    registry.register(Tool(
        name="create_alert_task",
        description="为指定告警创建人工派单任务，写入责任人、处置时限与备注；任何模式下都必须等待人工审批。",
        parameters={
            "type": "object",
            "properties": {
                "alert_id": {"type": "string", "description": "告警 ID"},
                "assignee": {"type": "string", "description": "责任人姓名/班组"},
                "due_minutes": {"type": "integer", "description": "处置时限（分钟），1–1440"},
                "note": {"type": "string", "description": "可选：处置备注"},
            },
            "required": ["alert_id", "assignee", "due_minutes"],
        },
        risk="write", handler=create_alert_task, summary="创建告警派单任务", timeout=5.0,
    ))