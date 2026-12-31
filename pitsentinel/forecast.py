"""可解释风险预测（R-15）：在确定性规则之上输出未来 1h/4h 高风险升级概率与驱动因素。

注意：这是可解释加权 logistic 预测（规则兜底），不是训练好的 ML 模型；概率只用于提前关注，
告警裁决仍由规则引擎负责。
"""
from __future__ import annotations

import math
from typing import Any


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def sensor_pressure(sensors: list[dict[str, Any]]) -> tuple[float, list[str]]:
    """由监测点状态/速率计算 0-1 压力与文字驱动因素。"""
    if not sensors:
        return 0.0, []
    danger = [s for s in sensors if s.get("tone") == "danger" or s.get("status") == "超限"]
    warn = [s for s in sensors if s.get("tone") == "warn" or s.get("status") == "关注"]
    rate_max = 0.0
    rate_driver = ""
    for s in sensors:
        rate = abs(float(s.get("rate_1h_pct") or 0.0)) / 10.0
        if rate > rate_max:
            rate_max = rate
            rate_driver = f"{s.get('sensor_id')} 1h 变化 {s.get('rate_1h_pct')}%"
        rate_abs = abs(float(s.get("rate_1h_abs") or 0.0))
        if rate_abs > 0:
            rel = rate_abs / 1.0  # 1.0 单位/h 视为满额压力（水位 m/h、沉降 mm/h 等按配置缩放）
            # 百分比速率与绝对速率按归一化压力比较，取更严重者，不能被先写入的百分比驱动挡住
            if rel > rate_max:
                rate_max = rel
                rate_driver = f"{s.get('sensor_id')} 1h 变化 {rate_abs} {s.get('unit', '')}".strip()
    pressure = _clamp(0.18 * len(danger) + 0.07 * len(warn) + 0.12 * min(1.0, rate_max))
    drivers: list[str] = []
    if danger:
        drivers.append("监测超限：" + "、".join(str(s.get("sensor_id")) for s in danger[:3]))
    elif warn:
        drivers.append("监测关注：" + "、".join(str(s.get("sensor_id")) for s in warn[:3]))
    if rate_driver:
        drivers.append(rate_driver)
    return pressure, drivers


def build_risk_forecast(
    latest: dict[str, Any] | None, alerts: list[dict[str, Any]], sensors: list[dict[str, Any]],
    horizon_hours: float = 1.0,
) -> dict[str, Any]:
    """返回 1h/4h 高风险升级概率、等级、驱动因素与建议。"""
    latest = latest or {}
    current_score = float(latest.get("risk_score") or 0.0)
    current = _clamp(current_score / 100.0)
    abnormal, sensor_drivers = sensor_pressure(sensors)
    active = [a for a in alerts if str(a.get("status") or "") not in {"closed", "已销项"}]
    high = [a for a in active if a.get("severity") == "high"]
    medium = [a for a in active if a.get("severity") == "medium"]
    alert_pressure = _clamp(0.22 * len(high) + 0.08 * len(medium))
    env = latest.get("environment") or {}
    weather = _clamp((0.25 if env.get("rain_fog") else 0.0) + (0.08 if env.get("low_light") else 0.0) + (0.05 if env.get("storm") else 0.0))
    raw = _clamp(0.50 * current + 0.30 * abnormal + 0.25 * alert_pressure + 0.15 * weather)
    p1 = _sigmoid((raw - 0.47) * 6.0)
    p4 = _sigmoid((raw - 0.42) * 6.0)
    prob = p4 if float(horizon_hours) >= 4 else p1
    level = "高" if prob >= 0.7 else ("中" if prob >= 0.45 else "低")
    drivers: list[str] = [f"当前综合风险 {current_score:.0f}/100"]
    if high:
        drivers.append(f"未闭环高风险告警 {len(high)} 条")
    elif medium:
        drivers.append(f"未闭环中风险告警 {len(medium)} 条")
    drivers.extend(sensor_drivers)
    if env.get("rain_fog"):
        drivers.append("雨雾工况")
    if env.get("low_light"):
        drivers.append("低照度夜间工况")
    action = (
        "建议立即复核高风险告警并确认现场处置闭环" if level == "高"
        else ("建议加密监测频率并关注超限测点趋势" if level == "中" else "保持自动巡检，按计划复核阈值")
    )
    return {
        "horizon_hours": 4 if float(horizon_hours) >= 4 else 1,
        "probability_1h": round(p1, 4),
        "probability_4h": round(p4, 4),
        "probability": round(prob, 4),
        "level": level,
        "current_risk": round(current_score, 1),
        "drivers": drivers[:6],
        "action": action,
        "method": "可解释加权 logistic（规则兜底，非训练模型）",
    }
