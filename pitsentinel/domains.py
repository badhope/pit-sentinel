"""多工程场景包与通用工程安全规则引擎。

设计目标：不是把赛道限定死在深基坑，而是把“传感器阈值/速率 + 视频事件 + 施工阶段”
抽象为可配置的场景包（configs/domains/*.json），新增工程类型只需增加配置，不改核心代码。
深基坑继续使用专用 R1–R8 引擎以保证赛题 06 的可解释性。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .engine import RiskEngine
from .schemas import FrameIn

WEIGHTS = {"high": 55, "medium": 25, "low": 10}


@dataclass
class DomainPack:
    id: str
    name: str
    category: str
    engine: str = "generic"
    description: str = ""
    sensors: list[dict[str, Any]] = field(default_factory=list)
    video_rules: list[dict[str, Any]] = field(default_factory=list)
    video_labels: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "category": self.category,
            "engine": self.engine, "description": self.description,
            "sensor_count": len(self.sensors), "video_rule_count": len(self.video_rules),
            "sensors": self.sensors, "video_rules": [
                {"id": r.get("id"), "title": r.get("title"), "severity": r.get("severity")}
                for r in self.video_rules
            ],
        }


class DomainRegistry:
    def __init__(self, config_dir: str | Path | None = None, deep_pit_engine: RiskEngine | None = None) -> None:
        self.config_dir = Path(config_dir) if config_dir else Path(__file__).resolve().parent.parent / "configs" / "domains"
        self.packs: dict[str, DomainPack] = {}
        self.deep_pit = deep_pit_engine or RiskEngine()
        self.reload()

    def reload(self) -> None:
        self.packs = {}
        if self.config_dir.is_dir():
            for path in sorted(self.config_dir.glob("*.json")):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                pack = DomainPack(
                    id=str(raw.get("id") or path.stem),
                    name=str(raw.get("name") or path.stem),
                    category=str(raw.get("category") or ""),
                    engine=str(raw.get("engine") or "generic"),
                    description=str(raw.get("description") or ""),
                    sensors=list(raw.get("sensors") or []),
                    video_rules=list(raw.get("video_rules") or []),
                    video_labels=list(raw.get("video_labels") or []),
                )
                self.packs[pack.id] = pack
        if "deep_pit" not in self.packs:
            self.packs["deep_pit"] = DomainPack(
                id="deep_pit", name="深基坑工程", category="基坑 / 地下工程", engine="deep_pit",
                description="深基坑 R1–R8 专用规则引擎",
            )

    def list(self) -> list[dict[str, Any]]:
        return [self.packs[k].summary() for k in sorted(self.packs, key=lambda x: (x != "deep_pit", x))]

    def get(self, domain_id: str) -> DomainPack | None:
        return self.packs.get(domain_id)

    def process(self, frame: FrameIn) -> dict[str, Any]:
        pack = self.get(frame.domain)
        if pack is None:
            raise KeyError(f"未知工程场景域：{frame.domain}")
        if pack.engine == "deep_pit":
            result = self.deep_pit.process(frame)
            result["domain"] = pack.id
            result["domain_name"] = pack.name
            result["site_id"] = frame.site_id
            return result
        return self._process_generic(frame, pack)

    def demo_frame(self, domain_id: str) -> dict[str, Any]:
        pack = self.get(domain_id)
        if pack is None:
            raise KeyError(domain_id)
        if pack.engine == "deep_pit":
            return {
                "camera_id": "CAM-03", "timestamp": 0, "domain": "deep_pit", "site_id": "demo-site",
                "environment": {"stage": "earthwork", "low_light": True},
                "detections": [
                    {"track_id": "EX-01", "label": "excavator", "confidence": 0.95,
                     "bbox": [200, 180, 560, 420], "world_xy": [0.0, 0.0]},
                    {"track_id": "P-07", "label": "person", "confidence": 0.92,
                     "bbox": [120, 210, 220, 390], "world_xy": [4.1, 0.0]},
                ],
            }
        import time
        sensors = []
        if pack.sensors:
            spec = pack.sensors[0]
            alarm = spec.get("alarm")
            warn = spec.get("warn")
            value = float(alarm) * 1.05 if isinstance(alarm, (int, float)) else float(warn or 1) * 1.3
            sensor = {
                "sensor_id": f"{pack.id.upper()[:4]}-01",
                "kind": spec["kind"], "value": value, "unit": spec.get("unit", ""),
                "threshold": alarm if isinstance(alarm, (int, float)) else None,
                "quality": "good",
            }
            if isinstance(spec.get("rate_warn_abs"), (int, float)):
                sensor["rate_1h_abs"] = float(spec["rate_warn_abs"]) * 1.4
            sensors.append(sensor)
        detections = []
        if pack.video_rules:
            rule = pack.video_rules[0]
            label = (rule.get("detect_labels") or ["no_helmet"])[0]
            detections.append({
                "track_id": "OBJ-01", "label": label, "confidence": 0.93,
                "bbox": [180, 160, 420, 390],
            })
        return {
            "camera_id": f"CAM-{pack.id.upper()[:6]}",
            "timestamp": time.time(),
            "domain": pack.id,
            "site_id": "demo-site",
            "detections": detections,
            "sensors": sensors,
            "environment": {"stage": "other"},
        }

    def _process_generic(self, frame: FrameIn, pack: DomainPack) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        spec_by_kind = {str(s.get("kind")): s for s in pack.sensors}
        for reading in frame.sensors:
            spec = spec_by_kind.get(reading.kind)
            if spec is None:
                continue
            if reading.quality == "bad":
                continue
            value = float(reading.value)
            warn = spec.get("warn")
            alarm = spec.get("alarm")
            threshold = reading.threshold if reading.threshold is not None else alarm
            severity: str | None = None
            reasons: list[str] = []
            if threshold is not None and value >= float(threshold):
                severity = "high"
                reasons.append(f"数值 {value:g} {reading.unit or spec.get('unit','')} 达到/超过报警值 {threshold:g}")
            elif warn is not None and value >= float(warn):
                severity = "medium"
                reasons.append(f"数值 {value:g} {reading.unit or spec.get('unit','')} 超过预警值 {warn:g}")
            rate_abs = reading.rate_1h_abs
            rate_pct = reading.rate_1h_pct
            if rate_pct is not None and spec.get("rate_warn_pct") is not None:
                limit = float(spec["rate_warn_pct"])
                if abs(rate_pct) >= limit:
                    severity = "high" if abs(rate_pct) >= limit * 1.5 else (severity or "medium")
                    reasons.append(f"1 小时变化 {rate_pct:+.1f}% 超过速率预警 {limit:g}%")
            if rate_abs is not None and spec.get("rate_warn_abs") is not None:
                limit = float(spec["rate_warn_abs"])
                if abs(rate_abs) >= limit:
                    severity = "high" if abs(rate_abs) >= limit * 1.5 else (severity or "medium")
                    reasons.append(f"1 小时变化 {rate_abs:+.2f} {reading.unit or spec.get('unit','')} 超过速率预警 {limit:g}")
            if severity is None:
                continue
            events.append({
                "rule": f"{pack.id}:{reading.kind}",
                "severity": severity,
                "title": f"{spec.get('label', reading.kind)}异常",
                "detail": "；".join(reasons) + f"（{pack.name}场景包）。",
                "suggestion": (
                    f"核查 {spec.get('label', reading.kind)} 监测点与仪器状态，通知监测/安全负责人复测；"
                    "达到报警值时应停止相关作业并启动专项处置。"
                ),
                "confidence": 0.9,
                "dedupe_key": f"{frame.camera_id}:{pack.id}:{reading.kind}:{reading.sensor_id}",
                "evidence": {
                    "domain": pack.id, "sensor_id": reading.sensor_id, "kind": reading.kind,
                    "value": reading.value, "unit": reading.unit, "quality": reading.quality,
                    "warn": warn, "alarm": alarm, "rate_1h_abs": rate_abs, "rate_1h_pct": rate_pct,
                    "timestamp": reading.timestamp,
                },
            })

        for vr in pack.video_rules:
            labels = [str(x) for x in (vr.get("detect_labels") or [])]
            matched = [d for d in frame.detections if d.label in labels]
            if len(matched) < int(vr.get("min_count") or 1):
                continue
            events.append({
                "rule": f"{pack.id}:{vr.get('id')}",
                "severity": vr.get("severity") or "medium",
                "title": str(vr.get("title") or "视频违规事件"),
                "detail": f"检测到 {len(matched)} 个目标命中 {','.join(labels)}（{pack.name}场景包）。",
                "suggestion": str(vr.get("suggestion") or "通知现场安全员复核并处置。"),
                "confidence": max(float(d.confidence) for d in matched),
                "dedupe_key": f"{frame.camera_id}:{pack.id}:{vr.get('id')}",
                "evidence": {
                    "domain": pack.id, "video_rule": vr.get("id"), "matched_labels": labels,
                    "count": len(matched), "detection_ids": [d.track_id for d in matched if d.track_id],
                    "bboxes": [list(d.bbox) for d in matched[:5]],
                },
            })

        by_rule: dict[str, int] = {}
        for e in events:
            by_rule[e["rule"]] = max(by_rule.get(e["rule"], 0), WEIGHTS[e["severity"]])
        score = 18 if not events else min(100, 18 + sum(by_rule.values()))
        level = ("高风险" if any(e["severity"] == "high" for e in events)
                 else "中风险" if any(e["severity"] == "medium" for e in events) else "低风险")
        return {
            "domain": pack.id,
            "domain_name": pack.name,
            "site_id": frame.site_id,
            "camera_id": frame.camera_id,
            "timestamp": frame.timestamp,
            "risk_score": score,
            "risk_level": level,
            "events": events,
            "metrics": {
                "detections": len(frame.detections), "sensors": len(frame.sensors),
                "machines": 0, "vehicles": 0, "people": 0,
            },
        }