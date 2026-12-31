from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from .schemas import DetectionIn, FrameIn, SensorReading

SEVERITY_WEIGHT = {"low": 10, "medium": 25, "high": 55}


def risk_summary(events: list[dict[str, Any]]) -> tuple[int, str]:
    """Compute the aggregate risk score/level for already-confirmed rule events."""
    if not events:
        return 18, "低风险"
    total = RiskEngine._risk_score(events)  # type: ignore[arg-type]
    if any(e.get("severity") == "high" for e in events):
        return total, "高风险"
    if any(e.get("severity") == "medium" for e in events):
        return total, "中风险"
    return total, "低风险"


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
    surcharge_kpa: float = 20.0
    surcharge_min_distance_m: float = 2.0
    edge_person_distance_m: float = 3.0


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
                            f"按安全间距规则判定，置信度 {min(machine.confidence, vehicle.confidence):.2f}。"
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
            linked_video = any(e.rule in {"cross", "intrusion", "ramp", "edge", "ppe"} for e in events)
            if linked_video:
                sensor_event.severity = "high"
                sensor_event.detail += " 同时现场存在视频违章事件，按融合规则升级为高风险。"
            events.append(sensor_event)

        # R5: 临边防护缺失 / 人员临边作业。
        edge_dets = [d for d in frame.detections if d.label in {"guardrail_missing", "edge_open"}]
        for ei, edge in enumerate(edge_dets):
            nearest_person = None
            nearest_d: float | None = None
            if edge.world_xy is not None:
                for person in people:
                    if person.world_xy is None:
                        continue
                    d = _distance(edge.world_xy, person.world_xy)
                    if nearest_d is None or d < nearest_d:
                        nearest_d = d
                        nearest_person = person
            near_edge = nearest_d is not None and nearest_d <= cfg.edge_person_distance_m
            severity = "high" if near_edge else "medium"
            track = edge.track_id or f"edge{ei}"
            if near_edge and nearest_person is not None:
                title = "人员临边作业风险"
                detail = (
                    f"检测到基坑临边防护缺失（{edge.label}），人员距临边危险点 "
                    f"{nearest_d:.1f} m，小于 {cfg.edge_person_distance_m:.1f} m 安全距离，"
                    f"存在高处坠落风险；置信度 {min(edge.confidence, nearest_person.confidence):.2f}。"
                )
            else:
                title = "基坑临边防护缺失"
                detail = (
                    f"检测到基坑临边防护缺失/洞口临边敞开（{edge.label}），"
                    f"置信度 {edge.confidence:.2f}；未见人员靠近，需立即封闭并复核临边防护。"
                )
            events.append(Event(
                rule="edge",
                severity=severity,
                title=title,
                detail=detail,
                suggestion=(
                    "立即设置临时硬隔离、警戒线或标准化防护栏杆，覆盖临边缺口；"
                    "人员撤离至安全区域，安全员复核护栏/安全网固定情况后再恢复临边作业。"
                ),
                confidence=min(edge.confidence, nearest_person.confidence) if near_edge and nearest_person else edge.confidence,
                dedupe_key=f"{frame.camera_id}:edge:{track}" + (f":{nearest_person.track_id}" if near_edge and nearest_person else ""),
                evidence={
                    "edge_label": edge.label,
                    "distance_m": round(nearest_d, 2) if nearest_d is not None else None,
                    "limit_m": cfg.edge_person_distance_m,
                    "near_person": near_edge,
                    "person_track_id": nearest_person.track_id if near_edge and nearest_person else None,
                    "edge_xy": edge.world_xy,
                },
            ))

        # R6: 个人防护违章（未佩戴安全帽 / 未穿反光背心），机械作业区或低照度升级。
        ppe_labels = {"no_helmet": "未佩戴安全帽", "no_vest": "未穿反光背心"}
        for pi, det in enumerate([d for d in frame.detections if d.label in ppe_labels]):
            nearest_machine_d: float | None = None
            if det.world_xy is not None:
                for machine in machines:
                    if machine.world_xy is None:
                        continue
                    d = _distance(det.world_xy, machine.world_xy)
                    if nearest_machine_d is None or d < nearest_machine_d:
                        nearest_machine_d = d
            near_machine = nearest_machine_d is not None and nearest_machine_d <= cfg.swing_radius_m
            low_light_vest = frame.environment.low_light and det.label == "no_vest"
            severity = "high" if (near_machine or low_light_vest) else "medium"
            violation = ppe_labels[det.label]
            track = det.track_id or f"ppe{pi}"
            reason_parts = [f"检测到人员{violation}，置信度 {det.confidence:.2f}"]
            if near_machine:
                reason_parts.append(
                    f"距机械回转中心 {nearest_machine_d:.1f} m，进入 {cfg.swing_radius_m:.1f} m 回转半径，机械伤害风险叠加"
                )
            if low_light_vest:
                reason_parts.append("夜间/低照度工况下反光背心缺失会显著降低可见性")
            title = f"{violation}（机械作业区）" if near_machine else violation
            events.append(Event(
                rule="ppe",
                severity=severity,
                title=title,
                detail="；".join(reason_parts) + "。",
                suggestion=(
                    "立即制止作业并现场纠正：补戴安全帽/穿反光背心后方可进入作业面；"
                    "机械作业半径内先停机、待人员撤至安全区；夜间低照度作业增加照明与监护。"
                ),
                confidence=det.confidence,
                dedupe_key=f"{frame.camera_id}:ppe:{det.label}:{track}",
                evidence={
                    "violation": violation,
                    "label": det.label,
                    "nearest_machine_distance_m": round(nearest_machine_d, 2) if nearest_machine_d is not None else None,
                    "swing_radius_m": cfg.swing_radius_m,
                    "low_light": frame.environment.low_light,
                    "person_xy": det.world_xy,
                },
            ))

        # R7: 坑边堆载超限 + 地表沉降融合。
        env = frame.environment
        if env.surcharge_kpa is not None or env.surcharge_distance_m is not None:
            surcharge_reasons: list[str] = []
            over = False
            if env.surcharge_kpa is not None and env.surcharge_kpa > cfg.surcharge_kpa:
                surcharge_reasons.append(f"坑边堆载 {env.surcharge_kpa:.1f} kPa，超过限值 {cfg.surcharge_kpa:.1f} kPa")
                over = True
            if env.surcharge_distance_m is not None and env.surcharge_distance_m < cfg.surcharge_min_distance_m:
                surcharge_reasons.append(
                    f"堆载距坑边 {env.surcharge_distance_m:.2f} m，小于安全距离 {cfg.surcharge_min_distance_m:.1f} m"
                )
                over = True
            if over:
                settlement_readings = [r for r in frame.sensors if r.kind == "settlement"]

                def _settlement_abnormal(reading: Any) -> bool:
                    return bool(
                        reading.value >= (reading.threshold or cfg.settlement_warn_mm)
                        or (reading.rate_1h_abs is not None and abs(reading.rate_1h_abs) >= 2.0)
                    )

                abnormal_readings = [r for r in settlement_readings if _settlement_abnormal(r)]
                settlement_abnormal = bool(abnormal_readings)
                severity = "high" if settlement_abnormal else "medium"
                detail = "；".join(surcharge_reasons) + "。"
                if settlement_abnormal:
                    # 多个沉降测点时报告真正触发异常的测点，而不是列表里第一条（可能正常）
                    sr = abnormal_readings[0]
                    detail += (f" 同时地表沉降监测点 {sr.sensor_id} 达 {sr.value:.1f} mm、"
                               f"速率 {sr.rate_1h_abs or 0:.1f} mm/h 异常，触发堆载—沉降融合高风险预警。")
                else:
                    detail += " 暂未叠加沉降异常，按堆载超限规则处置并加密监测。"
                events.append(Event(
                    rule="surcharge",
                    severity=severity,
                    title="坑边堆载超限 + 地表沉降异常" if settlement_abnormal else "坑边堆载超限",
                    detail=detail,
                    suggestion=(
                        "立即停止坑边堆载并组织材料转运至安全区域（距坑边不小于 2 m、堆载不超过 20 kPa）；"
                        "加密地表沉降、支护位移与轴力监测，复核支护结构安全，必要时启动卸载或支护加固。"
                    ),
                    confidence=0.92 if settlement_abnormal else 0.87,
                    dedupe_key=f"{frame.camera_id}:surcharge",
                    evidence={
                        "surcharge_kpa": env.surcharge_kpa,
                        "limit_kpa": cfg.surcharge_kpa,
                        "distance_m": env.surcharge_distance_m,
                        "limit_distance_m": cfg.surcharge_min_distance_m,
                        "settlement_abnormal": settlement_abnormal,
                        "settlement_values": [
                            {"sensor_id": r.sensor_id, "value": r.value, "unit": r.unit, "rate_1h_abs": r.rate_1h_abs}
                            for r in settlement_readings
                        ],
                    },
                ))

        # R8: 暴雨工况地下水位骤升。
        if env.rain_fog:
            gw_readings = [r for r in frame.sensors if r.kind in {"groundwater", "groundwater_level"}]
            worst = max(gw_readings, key=lambda r: abs(r.rate_1h_abs or 0.0)) if gw_readings else None
            rain_rate_limit = cfg.groundwater_rate_1h_m * 1.5
            if worst is not None and worst.rate_1h_abs is not None and abs(worst.rate_1h_abs) >= rain_rate_limit:
                events.append(Event(
                    rule="rain",
                    severity="high",
                    title="暴雨工况地下水位骤升",
                    detail=(
                        f"暴雨/雨雾工况下，测点 {worst.sensor_id} 地下水位 1 小时变化 "
                        f"{worst.rate_1h_abs:+.2f} m，达到 {rain_rate_limit:.2f} m/h 防汛预警线；"
                        f"易诱发支护渗漏、坑底积水与流砂风险。"
                    ),
                    suggestion=(
                        "启动基坑防汛应急预案：停止坑底作业并撤离人员，检查排水沟、集水井与备用水泵；"
                        "对支护墙渗漏点、坑边截水措施和临边防护加密巡查，持续跟踪水位、沉降与轴力变化，必要时回填反压。"
                    ),
                    confidence=0.9,
                    dedupe_key=f"{frame.camera_id}:rain:{worst.sensor_id}",
                    evidence={
                        "rain_fog": True,
                        "stage": env.stage,
                        "sensor_id": worst.sensor_id,
                        "groundwater_rate_m_1h": worst.rate_1h_abs,
                        "threshold_rate_m_1h": round(rain_rate_limit, 2),
                        "value": worst.value,
                        "unit": worst.unit,
                        "kind": worst.kind,
                    },
                ))

        serialized = [e.to_dict() for e in events]
        score, level = risk_summary(serialized)

        return {
            "camera_id": frame.camera_id,
            "timestamp": frame.timestamp,
            "risk_score": score,
            "risk_level": level,
            "events": serialized,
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
        elif r.kind in {"groundwater", "groundwater_level"}:
            if r.rate_1h_abs is not None and abs(r.rate_1h_abs) >= cfg.groundwater_rate_1h_m:
                reason = f"地下水位 1 小时变化 {r.rate_1h_abs:+.2f} m，超过预警速率"

        if reason is None:
            return None
        title = {
            "axial_force": "支撑轴力变化速率异常",
            "anchor_force": "锚索拉力变化速率异常",
            "settlement": "地表沉降异常",
            "groundwater": "地下水位变化异常",
            "groundwater_level": "地下水位变化异常",
        }.get(r.kind, "监测读数异常")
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
    def _risk_score(events: list[Any]) -> int:
        if not events:
            return 18
        # Keep the maximum weight per rule to avoid score inflation from many boxes.
        by_rule: dict[str, int] = {}
        for e in events:
            if isinstance(e, dict):
                rule = str(e.get("rule") or "")
                severity = str(e.get("severity") or "low")
            else:
                rule = e.rule
                severity = e.severity
            w = SEVERITY_WEIGHT.get(severity, SEVERITY_WEIGHT["low"])
            by_rule[rule] = max(by_rule.get(rule, 0), w)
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