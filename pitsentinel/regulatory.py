"""R-29 浙江“智安工兵”18 类隐患编码映射（RSK-001 ~ RSK-018）。

仅做本地编码映射与导出，不伪造已上报状态；实际监管平台上报需按当地接口凭证对接。
"""
from __future__ import annotations

from typing import Any

ZHEJIANG_RSK: list[dict[str, str]] = [
    {"code": "RSK-001", "name": "场地围挡缺失"},
    {"code": "RSK-002", "name": "主要道路未硬化"},
    {"code": "RSK-003", "name": "消防设施缺失"},
    {"code": "RSK-004", "name": "加工场地未设防护棚"},
    {"code": "RSK-005", "name": "未正确佩戴安全帽"},
    {"code": "RSK-006", "name": "电焊作业不规范"},
    {"code": "RSK-007", "name": "电脚手架作业不规范"},
    {"code": "RSK-008", "name": "警示标志缺失"},
    {"code": "RSK-009", "name": "圆盘锯缺少防护罩"},
    {"code": "RSK-010", "name": "管线拖地"},
    {"code": "RSK-011", "name": "吸烟"},
    {"code": "RSK-012", "name": "堆载不符合要求"},
    {"code": "RSK-013", "name": "临边防护缺失（基础阶段）"},
    {"code": "RSK-014", "name": "上下通道缺失"},
    {"code": "RSK-015", "name": "利用挖机吊物"},
    {"code": "RSK-016", "name": "外架与作业面不同步"},
    {"code": "RSK-017", "name": "外架裸露"},
    {"code": "RSK-018", "name": "临边防护缺失（主体阶段）"},
]
_BY_CODE = {x["code"]: x["name"] for x in ZHEJIANG_RSK}

# 只映射语义明确对应的规则；cross/ramp/sensor/rain 等工程规则没有直接对应 RSK，保持未映射，避免乱报。
RULE_TO_RSK: dict[str, list[str]] = {
    "ppe": ["RSK-005"],
    "surcharge": ["RSK-012"],
    "edge": ["RSK-013", "RSK-018"],
}
_STAGE_EDGE_CODE = {"foundation": "RSK-013", "earthwork": "RSK-013", "main": "RSK-018", "structure": "RSK-018"}


def map_alert(alert: dict[str, Any]) -> list[dict[str, str]]:
    rule = str(alert.get("rule") or "")
    codes = list(RULE_TO_RSK.get(rule) or [])
    if rule == "edge":
        stage = str((alert.get("evidence") or {}).get("stage") or "").lower()
        code = _STAGE_EDGE_CODE.get(stage)
        if code:
            codes = [code]
    return [{"code": c, "name": _BY_CODE.get(c, "")} for c in codes]


def export_records(alerts: list[dict[str, Any]], project_id: str = "default") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for a in alerts:
        mapped = map_alert(a)
        if not mapped:
            continue
        records.append({
            "project_id": a.get("project_id") or project_id,
            "alert_id": a.get("id", ""), "rule": a.get("rule", ""), "title": a.get("title", ""),
            "severity": a.get("severity", ""), "status": a.get("status", ""),
            "created_at": a.get("created_at"),
            "rsk_codes": mapped, "submission_status": "not_submitted",
        })
    return records
