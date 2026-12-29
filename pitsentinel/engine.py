from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from .schemas import DetectionIn, FrameIn, SensorReading

SEVERITY_WEIGHT = {"low": 10, "medium": 25, "high": 55}


@dataclass
class EngineConfig:
    machine_distance_m: float = 5.0
    swing_radius_m: float = 6.5
    ramp_max_slope_ratio: float = 0.75
    ramp_speed_kmh: float = 15.0
    ramp_offset_m: float = 0.35
    axial_rate_1h_pct: float = 5.0
    anchor_rate_1h_pct: float = 5.0
    settlement_warn_mm: float = 20.0
    groundwater_rate_1h_m: float = 0.3


@dataclass
class Event:
    rule: str
    severity: str
    title: str
    detail: str
    suggestion: str
    confidence: float
    dedupe_key: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


class RiskEngine:
    """Deterministic rule engine for deep-pit construction safety.

    The engine is intentionally pure: it accepts one frame of detections,
    environment state and sensor readings, and returns explainable events and
    a risk score. Video model inference and persistence live outside it.
    """

    def __init__(self, config: EngineConfig | None = None) -> None:
        self.config = config or EngineConfig()

    def process(self, frame: FrameIn) -> dict[str, Any]:
        cfg = self.config
        events: list[Event] = []

        machines = [d for d in frame.detections if d.label in {"excavator", "machinery"}]
        vehicles = [d for d in frame.detections if d.label in {"truck", "vehicle"}]
        people = [d for d in frame.detections if d.label in {"person", "worker"}]

        # R1: person enters dynamic swing radius of machinery.
        for mi, machine in enumerate(machines):
            if machine.world_xy is None:
                continue
            for pi, person in enumerate(people):
                if person.world_xy is None:
                    continue
                d = _distance(machine.world_xy, person.world_xy)
                if d <= cfg.swing_radius_m:
                    mid = machine.track_id or f"m{mi}"
                    pid = person.track_id or f"p{pi}"
                    events.append(Event(
                        rule="intrusion",
                        severity="high",
                        title="人员进入机械旋转半径",
                        detail=(
                            f"人员距机械回转中心 {d:.1f} m，进入 "
                            f"{cfg.swing_radius_m:.1f} m 动态警戒半径；"
                            f"检测置信度 {min(machine.confidence, person.confidence):.2f}。"
                        ),
                        suggestion=(
                            "立即通过对讲机提醒机械司机停止回转，安全员到现场复核并"
                            "引导人员撤至警戒线外；保留 10 秒证据片段。"
                        ),
                        confidence=min(machine.confidence, person.confidence),
                        dedupe_key=f"{frame.camera_id}:intrusion:{mid}:{pid}",
                        evidence={
                            "distance_m": round(d, 2),
                            "swing_radius_m": cfg.swing_radius_m,
                            "machine_xy": machine.world_xy,
                            "person_xy": person.world_xy,
                        },
                    ))

        # R2: machinery and vehicle cross-operation distance below threshold.
        for mi, machine in enumerate(machines):
            if machine.world_xy is None:
                continue
            for vi, vehicle in enumerate(vehicles):
                if vehicle.world_xy is None:
                    continue
                d = _distance(machine.world_xy, vehicle.world_xy)
                if d <= cfg.machine_distance_m:
                    severe = d <= cfg.machine_distance_m * 0.7
                    mid = machine.track_id or f"m{mi}"
                    vid = vehicle.track_id or f"v{vi}"
                    events.append(Event(
                        rule="cross",
                        severity="high" if severe else "medium",
                        title="机械交叉作业间距不足",
                        detail=(
                            f"机械与车辆最近距离 {d:.1f} m，低于 "
                            f"{cfg.machine_distance_m:.1f} m 安全间距；"
                            f"视频连续 3 帧确认，置信度 {min(machine.confidence, vehicle.confidence):.2f}。"
                        ),
                        suggestion=(
                            "暂停车辆倒车或前进，机械收臂并调整作业方向，"
                            "待安全员确认后恢复作业。"
                        ),
                        confidence=min(machine.confidence, vehicle.confidence),
                        dedupe_key=f"{frame.camera_id}:cross:{mid}:{vid}",
                        evidence={
                            "distance_m": round(d, 2),
                            "threshold_m": cfg.machine_distance_m,
                            "machine_xy": machine.world_xy,
                            "vehicle_xy": vehicle.world_xy,
                        },
                    ))

        # R3: ramp slope + speed / lateral offset / tilt.
        ramp = frame.environment.ramp
        if ramp is not None:
            over_speed = ramp.speed_kmh > cfg.ramp_speed_kmh
            over_offset = ramp.lateral_offset_m > cfg.ramp_offset_m
            steep = ramp.slope_ratio >= cfg.ramp_max_slope_ratio
            tilted = ramp.tilt_deg > 8.0
            if steep and (over_speed or over_offset or tilted):
                severe = (over_speed and over_offset) or ramp.speed_kmh > 20.0 or ramp.lateral_offset_m > 0.5 or tilted
                reasons: list[str] = []
                if over_speed:
                    reasons.append(f"速度 {ramp.speed_kmh:.1f} km/h 超过 {cfg.ramp_speed_kmh:.1f}")
                if over_offset:
                    reasons.append(f"横向偏移 {ramp.lateral_offset_m:.2f} m 超过 {cfg.ramp_offset_m:.2f}")
                if tilted:
                    reasons.append(f"车身倾角 {ramp.tilt_deg:.1f}° 偏大")
                events.append(Event(
                    rule="ramp",
                    severity="high" if severe else "medium",
                    title="坡道行驶状态异常",
                    detail=(
                        f"坡比 1:{1 / ramp.slope_ratio:.2f}，"
                        + "；".join(reasons)
                        + "，触发坡道倾覆风险规则。"
                    ),
                    suggestion=(
                        "通知坡道口安全员进行交通管制，车辆降速并保持直线行驶；"
                        "复核坡道防滑、排水与护栏状态。"
                    ),
                    confidence=0.93,
                    dedupe_key=f"{frame.camera_id}:ramp",
                    evidence={
                        "slope_ratio": ramp.slope_ratio,
                        "speed_kmh": ramp.speed_kmh,
                        "lateral_offset_m": ramp.lateral_offset_m,
                        "tilt_deg": ramp.tilt_deg,
                    },
                ))

        # R4: sensor anomaly; upgrade if co-occurring with a site violation event.
        for reading in frame.sensors:
            sensor_event = self._sensor_event(reading, frame.camera_id)
            if sensor_event is None:
                continue
            linked_video = any(e.rule in {"cross", "intrusion", "ramp"} for e in events)
            if linked_video:
                sensor_event.severity = "high"
                sensor_event.detail += " 同时现场存在视频违章事件，按融合规则升级为高风险。"
            events.append(sensor_event)

        score = self._risk_score(events)
        level = (
            "高风险" if any(e.severity == "high" for e in events)
            else "中风险" if any(e.severity == "medium" for e in events)
            else "低风险"
        )

        return {
            "camera_id": frame.camera_id,
            "timestamp": frame.timestamp,
            "risk_score": score,
            "risk_level": level,
            "events": [e.to_dict() for e in events],
            "metrics": self._metrics(machines, vehicles, people, frame),
        }

    def _sensor_event(self, r: SensorReading, camera_id: str) -> Event | None:
        cfg = self.config
        reason: str | None = None
        confidence = 0.86
        if r.kind == "axial_force":
            if r.rate_1h_pct is not None and abs(r.rate_1h_pct) >= cfg.axial_rate_1h_pct:
                reason = f"支撑轴力 1 小时变化 {r.rate_1h_pct:+.1f}%，超过预警速率 {cfg.axial_rate_1h_pct:.1f}%"
            elif r.threshold is not None and r.value >= r.threshold:
                reason = f"支撑轴力 {r.value:.0f} kN 达到/超过阈值 {r.threshold:.0f} kN"
        elif r.kind == "anchor_force":
            if r.rate_1h_pct is not None and abs(r.rate_1h_pct) >= cfg.anchor_rate_1h_pct:
                reason = f"锚索拉力 1 小时变化 {r.rate_1h_pct:+.1f}%，超过预警速率"
            elif r.threshold is not None and r.value >= r.threshold:
                reason = f"锚索拉力 {r.value:.0f} kN 达到/超过阈值 {r.threshold:.0f} kN"
        elif r.kind == "settlement":
            if r.value >= (r.threshold or cfg.settlement_warn_mm) or (
                r.rate_1h_abs is not None and abs(r.rate_1h_abs) >= 2.0
            ):
                reason = f"地表沉降 {r.value:.1f} mm / 速率 {r.rate_1h_abs or 0:.1f} mm/h 达到关注阈值"
        elif r.kind == "groundwater":
            if r.rate_1h_abs is not None and abs(r.rate_1h_abs) >= cfg.groundwater_rate_1h_m:
                reason = f"地下水位 1 小时变化 {r.rate_1h_abs:+.2f} m，超过预警速率"

        if reason is None:
            return None
        title = {
            "axial_force": "支撑轴力变化速率异常",
            "anchor_force": "锚索拉力变化速率异常",
            "settlement": "地表沉降异常",
            "groundwater": "地下水位变化异常",
        }[r.kind]
        return Event(
            rule="sensor",
            severity="medium",
            title=title,
            detail=reason + "；需结合施工阶段与现场视频事件复核。",
            suggestion="核查监测仪器与施工台账，通知监测组复测；若伴随视频违章事件，升级预警并限制现场作业。",
            confidence=confidence,
            dedupe_key=f"{camera_id}:sensor:{r.sensor_id}",
            evidence=r.model_dump(),
        )

    @staticmethod
    def _risk_score(events: list[Event]) -> int:
        if not events:
            return 18
        # Keep the maximum weight per rule to avoid score inflation from many boxes.
        by_rule: dict[str, int] = {}
        for e in events:
            w = SEVERITY_WEIGHT[e.severity]
            by_rule[e.rule] = max(by_rule.get(e.rule, 0), w)
        return min(100, 18 + sum(by_rule.values()))

    def _metrics(
        self,
        machines: list[DetectionIn],
        vehicles: list[DetectionIn],
        people: list[DetectionIn],
        frame: FrameIn,
    ) -> dict[str, Any]:
        min_machine_vehicle_m: float | None = None
        min_person_machine_m: float | None = None
        for m in machines:
            if m.world_xy is None:
                continue
            for v in vehicles:
                if v.world_xy is not None:
                    d = _distance(m.world_xy, v.world_xy)
                    min_machine_vehicle_m = d if min_machine_vehicle_m is None else min(min_machine_vehicle_m, d)
            for p in people:
                if p.world_xy is not None:
                    d = _distance(m.world_xy, p.world_xy)
                    min_person_machine_m = d if min_person_machine_m is None else min(min_person_machine_m, d)
        return {
            "detections": len(frame.detections),
            "machines": len(machines),
            "vehicles": len(vehicles),
            "people": len(people),
            "min_machine_vehicle_m": None if min_machine_vehicle_m is None else round(min_machine_vehicle_m, 2),
            "min_person_machine_m": None if min_person_machine_m is None else round(min_person_machine_m, 2),
            "low_light": frame.environment.low_light,
            "rain_fog": frame.environment.rain_fog,
        }