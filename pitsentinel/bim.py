"""BIM 构件—监测点—摄像头—告警映射台账（R-18）。

当前用 JSON 构件台账模拟 IFC 构件映射（component_id 可替换为真实 IFC GlobalId），
实时拼接监测点状态、摄像头运行状态与未闭环告警，输出可查询的构件风险清单。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "configs" / "bim_components.json"


def load_components(path: str | Path | None = None) -> list[dict[str, Any]]:
    p = Path(path) if path else DEFAULT_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("components") if isinstance(data, dict) else data
    return [dict(x) for x in (items or []) if isinstance(x, dict)]


def build_bim_ledger(
    store: Any, camera_list: list[dict[str, Any]] | None = None, path: str | Path | None = None,
    project_id: str | None = None,
) -> dict[str, Any]:
    source = "config"
    comps: list[dict[str, Any]] = []
    if path is None and hasattr(store, "list_ifc_components"):
        try:
            comps = store.list_ifc_components(project_id=project_id or "default")
            if comps:
                source = "ifc"
        except Exception:  # noqa: BLE001
            comps = []
    if not comps:
        comps = load_components(path)
    for comp in comps:
        comp.setdefault("component_id", comp.get("id") or comp.get("global_id") or comp.get("name"))
        comp.setdefault("category", comp.get("type") or "构件")
        comp.setdefault("sensor_ids", [])
        comp.setdefault("camera_ids", [])
        comp.setdefault("risk_rules", [])
    bindings: dict[str, dict[str, Any]] = {}
    if hasattr(store, "list_bim_bindings"):
        try:
            bindings = {str(b["component_id"]): b for b in store.list_bim_bindings(project_id=project_id or "default")}
        except Exception:  # noqa: BLE001
            bindings = {}
    for comp in comps:
        b = bindings.get(str(comp.get("component_id")))
        if b:
            comp["sensor_ids"] = list(b.get("sensor_ids") or [])
            comp["camera_ids"] = list(b.get("camera_ids") or [])
            comp["risk_rules"] = list(b.get("risk_rules") or [])
            comp["binding_updated_at"] = b.get("updated_at")
    sensors = {str(s.get("sensor_id")): s for s in store.sensor_overview(hours=24, project_id=project_id)}
    alerts = [a for a in store.list_alerts(project_id=project_id) if str(a.get("status")) not in {"closed"}]
    cams = {str(c.get("camera_id")): c for c in (camera_list or [])}
    items: list[dict[str, Any]] = []
    for comp in comps:
        bound_sensors = []
        risk_tone = "ok"
        reasons: list[str] = []
        for sid in comp.get("sensor_ids") or []:
            s = sensors.get(str(sid))
            if not s:
                bound_sensors.append({"sensor_id": sid, "status": "未接入", "tone": "muted"})
                continue
            bound_sensors.append({
                "sensor_id": sid, "value": s.get("value"), "unit": s.get("unit"),
                "status": s.get("status"), "tone": s.get("tone"),
            })
            if s.get("tone") == "danger":
                risk_tone = "danger"
                reasons.append(f"{sid} 超限")
            elif s.get("tone") == "warn" and risk_tone != "danger":
                risk_tone = "warn"
                reasons.append(f"{sid} 关注")
        camera_ids = [str(x) for x in (comp.get("camera_ids") or [])]
        bound_cams = []
        for cam_id in camera_ids:
            c = cams.get(cam_id)
            bound_cams.append({"camera_id": cam_id, "running": bool(c and c.get("running")) if c else None})
        matched_alerts = [
            a for a in alerts
            if a.get("rule") in (comp.get("risk_rules") or [])
            and (not camera_ids or str(a.get("camera_id") or "") in camera_ids)
        ]
        if matched_alerts:
            sev = {a.get("severity") for a in matched_alerts}
            if "high" in sev:
                risk_tone = "danger"
            elif risk_tone != "danger":
                risk_tone = "warn"
            reasons.append(f"关联未闭环告警 {len(matched_alerts)} 条")
        risk_level = {"danger": "高风险", "warn": "关注", "ok": "正常"}.get(risk_tone, "正常")
        items.append({
            **comp,
            "risk_level": risk_level, "risk_tone": risk_tone,
            "reasons": reasons[:4],
            "sensors": bound_sensors, "cameras": bound_cams,
            "alert_count": len(matched_alerts),
            "latest_alert_id": matched_alerts[0].get("id") if matched_alerts else "",
        })
    counts = {"total": len(items), "high": sum(1 for i in items if i["risk_tone"] == "danger"),
              "warn": sum(1 for i in items if i["risk_tone"] == "warn"), "ok": sum(1 for i in items if i["risk_tone"] == "ok")}
    return {
        "items": items, "summary": counts, "source": source, "project_id": project_id or "default",
        "imports": store.list_ifc_imports(5, project_id=project_id or "default") if hasattr(store, "list_ifc_imports") else [],
        "note": "当前台账来自真实 IFC 解析导入" if source == "ifc" else "BIM 构件映射台账（配置台账；可导入真实 IFC 文件替换）",
    }
