"""周期监测报告（R-16）：从真实 SQLite 台账生成周报/月报 Markdown 或 JSON。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from .forecast import build_risk_forecast


def build_periodic_report(store: Any, days: int = 7, *, latest: dict[str, Any] | None = None,
                          now: float | None = None, project_id: str | None = None) -> dict[str, Any]:
    now = time.time() if now is None else float(now)
    days = max(1, int(days or 7))
    since = now - days * 86400.0
    alerts = store.list_alerts(project_id=project_id)
    period_alerts = [a for a in alerts if float(a.get("created_at") or 0) >= since]
    by_rule: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    by_status: dict[str, int] = {}
    for a in period_alerts:
        rule = str(a.get("rule") or "unknown")
        by_rule[rule] = by_rule.get(rule, 0) + 1
        sev = str(a.get("severity") or "unknown")
        by_severity[sev] = by_severity.get(sev, 0) + 1
        st = str(a.get("status") or "pending")
        by_status[st] = by_status.get(st, 0) + 1
    closed = by_status.get("closed", 0)
    closure_rate = round(closed / len(period_alerts), 4) if period_alerts else 0.0
    sensors = []
    try:
        sensors = store.sensor_overview(hours=max(24.0, days * 24.0), project_id=project_id)
    except Exception:  # noqa: BLE001
        sensors = []
    abnormal = [s for s in sensors if s.get("tone") in {"danger", "warn"}]
    assets = {}
    try:
        assets = store.asset_stats()
    except Exception:  # noqa: BLE001
        assets = {}
    forecast = build_risk_forecast(latest, alerts, sensors, horizon_hours=4)
    return {
        "title": "基坑哨兵 · 深基坑施工安全周期监测报告",
        "project": "赛题 06 / 深基坑施工现场安全智能检测",
        "project_id": project_id or "default",
        "generated_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "period": {"days": days, "since": since, "until": now},
        "summary": {
            "alerts_total": len(alerts), "alerts_period": len(period_alerts),
            "active_alerts": sum(1 for a in alerts if a.get("status") != "closed"),
            "closed_period": closed, "closure_rate": closure_rate,
            "by_rule": by_rule, "by_severity": by_severity, "by_status": by_status,
            "sensors_total": len(sensors), "sensors_abnormal": len(abnormal),
            "assets": assets,
        },
        "abnormal_sensors": [
            {"sensor_id": s.get("sensor_id"), "value": s.get("value"), "unit": s.get("unit"),
             "status": s.get("status"), "threshold": s.get("threshold"), "rate_1h_pct": s.get("rate_1h_pct"),
             "rate_1h_abs": s.get("rate_1h_abs")}
            for s in abnormal
        ],
        "alerts": [
            {"id": a.get("id"), "rule": a.get("rule"), "severity": a.get("severity"), "title": a.get("title"),
             "status": a.get("status"), "camera_id": a.get("camera_id"), "created_at": a.get("created_at")}
            for a in period_alerts[:100]
        ],
        "forecast": forecast,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    pf = report["forecast"]
    lines = [
        f"# {report['title']}",
        "",
        f"> 生成时间：{report['generated_at']}；周期：最近 {report['period']['days']} 天；项目：{report['project']}；项目ID：{report.get('project_id', 'default')}",
        "",
        "## 1. 周期概要",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 告警总数（周期内 / 全部） | {s['alerts_period']} / {s['alerts_total']} |",
        f"| 未闭环告警 | {s['active_alerts']} |",
        f"| 周期内已销项 / 闭环率 | {s['closed_period']} / {s['closure_rate'] * 100:.1f}% |",
        f"| 高风险 / 中风险 / 低风险 | {s['by_severity'].get('high', 0)} / {s['by_severity'].get('medium', 0)} / {s['by_severity'].get('low', 0)} |",
        f"| 监测点总数 / 超限或关注 | {s['sensors_total']} / {s['sensors_abnormal']} |",
        f"| 设备台账 在线 / 延迟 / 离线 | {s['assets'].get('online', 0)} / {s['assets'].get('stale', 0)} / {s['assets'].get('offline', 0)} |",
        "",
        "## 2. 告警按规则分布",
        "",
        "| 规则 | 数量 |",
        "|---|---|",
    ]
    for rule, n in sorted(s["by_rule"].items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"| {rule} | {n} |")
    lines += ["", "## 3. 监测点异常（超限 / 关注）", ""]
    if report["abnormal_sensors"]:
        lines += ["| 测点 | 当前值 | 阈值 | 1h 速率 | 状态 |", "|---|---|---|---|---|"]
        for x in report["abnormal_sensors"]:
            rate = x.get("rate_1h_pct") if x.get("rate_1h_pct") is not None else x.get("rate_1h_abs")
            lines.append(f"| {x['sensor_id']} | {x['value']} {x['unit']} | {x['threshold']} | {rate} | {x['status']} |")
    else:
        lines.append("本周期无超限或关注测点。")
    lines += [
        "", "## 4. 未来 4 小时风险预测（可解释 logistic）", "",
        f"- 高风险升级概率：**{pf['probability'] * 100:.0f}%**（{pf['level']}）；1h {pf['probability_1h'] * 100:.0f}% / 4h {pf['probability_4h'] * 100:.0f}%",
        f"- 驱动因素：{'；'.join(pf['drivers'])}",
        f"- 建议：{pf['action']}",
        f"- 方法边界：{pf['method']}",
        "", "## 5. 说明", "",
        "本报告由 `GET /api/reports/periodic` 从当前 SQLite 台账真实汇总生成；用于试点复盘与周期性汇报，不替代现场监测规范要求的签字报告。",
        "",
    ]
    return "\n".join(lines)
