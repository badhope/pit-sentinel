from __future__ import annotations

import time
from typing import Any, Iterator, Protocol

import cv2
import httpx

from .calibration import HomographyCalibration
from .engine import RiskEngine, risk_summary
from .ppe import PPEStatusSmoother, assign_ppe, violations_from_statuses
from .schemas import DetectionIn, EnvironmentState, FrameIn, SensorReading
from .temporal import EventGate
from .tracking import ByteTrackTracker
from .review import ReviewClassifier
from .zones import LineMonitor, ZoneMonitor


class Detector(Protocol):
    def infer(self, image_bgr: Any) -> list[Any]: ...


class EdgePipeline:
    """Detector -> tracker -> ground-plane calibration -> risk engine."""

    def __init__(
        self,
        detector: Detector,
        engine: RiskEngine | None = None,
        tracker: ByteTrackTracker | None = None,
        calibrator: HomographyCalibration | None = None,
        camera_id: str = "CAM-01",
        confirm_frames: int = 3,
        event_cooldown_seconds: float = 10.0,
        enable_temporal_gate: bool = True,
        enable_ppe_assignment: bool = False,
        ppe_smoothing_window: int = 15,
        zones: list[dict[str, Any]] | None = None,
        lines: list[dict[str, Any]] | None = None,
        review: bool = False,
        pose_estimator: Any = None,
        behavior_detector: Any = None,
        clock: Any = None,
    ) -> None:
        self.detector = detector
        self.engine = engine or RiskEngine()
        self.tracker = tracker or ByteTrackTracker()
        self.calibrator = calibrator
        self.camera_id = camera_id
        self.frame_index = 0
        self.event_gate = (
            EventGate(
                confirm_frames=confirm_frames,
                cooldown_seconds=event_cooldown_seconds,
                clock=clock or time.time,
            )
            if enable_temporal_gate
            else None
        )
        self.ppe_smoother = (
            PPEStatusSmoother(window=ppe_smoothing_window) if enable_ppe_assignment else None
        )
        self.zone_monitor = ZoneMonitor(zones) if zones else None
        self.line_monitor = LineMonitor(lines) if lines else None
        self.review_classifier = ReviewClassifier() if review else None
        self.pose_estimator = pose_estimator
        self.behavior_detector = behavior_detector

    @staticmethod
    def _normalize_ppe_label(label: str) -> str:
        key = str(label or "").strip().lower().replace(" ", "_").replace("-", "_")
        return {
            "worker": "person",
            "hard_hat": "hardhat",
            "safety_vest": "safety_vest",
            "vest": "safety_vest",
            "no_hardhat": "no_helmet",
            "no_helmet": "no_helmet",
            "no_safety_vest": "no_vest",
            "no_vest": "no_vest",
            "excavator": "machinery",
            "vehicle": "truck",
        }.get(key, key)

    def _apply_ppe_assignment(
        self, raw: list[dict[str, Any]], poses: list[Any] | None = None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Track raw detections, assign Hardhat/Safety Vest to persons, smooth, emit schema labels + PPE 状态汇总。"""
        normalized = [{**d, "label": self._normalize_ppe_label(d.get("label", ""))} for d in raw]
        tracked = self.tracker.update(normalized)
        persons = [d for d in tracked if d["label"] == "person"]
        hardhats = [d for d in tracked if d["label"] == "hardhat"]
        vests = [d for d in tracked if d["label"] == "safety_vest"]
        direct_ppe = [d for d in tracked if d["label"] in {"no_helmet", "no_vest"}]
        others = [d for d in tracked if d["label"] not in {"person", "hardhat", "safety_vest", "no_helmet", "no_vest"}]
        statuses = self.ppe_smoother.update(assign_ppe(persons, hardhats, vests, poses=poses)) if self.ppe_smoother else []
        ppe_status = [
            {
                "track_id": st.track_id, "has_hardhat": bool(st.has_hardhat),
                "has_vest": bool(st.has_vest), "has_pose": bool(st.pose is not None),
            }
            for st in statuses
        ]
        return others + persons + direct_ppe + violations_from_statuses(statuses), ppe_status

    def process_frame(
        self,
        image_bgr: Any,
        timestamp: float | None = None,
        environment: EnvironmentState | dict[str, Any] | None = None,
        sensors: list[SensorReading] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self.frame_index += 1
        raw = [d.to_schema_dict() for d in self.detector.infer(image_bgr)]
        poses = self.pose_estimator.infer_poses(image_bgr) if self.pose_estimator is not None else None
        behavior_hits = self.behavior_detector.infer(image_bgr) if self.behavior_detector is not None else []
        ppe_status: list[dict[str, Any]] = []
        if self.ppe_smoother is not None:
            detections, ppe_status = self._apply_ppe_assignment(raw, poses=poses)
        else:
            detections = self.tracker.update(raw)
        if self.calibrator is not None:
            for d in detections:
                # Skip detections without usable geometry; schema validator also guards.
                x1, y1, x2, y2 = d["bbox"]
                if x2 > x1 and y2 > y1:
                    d["world_xy"] = list(self.calibrator.to_world(d["bbox"]))
        env = (
            environment
            if isinstance(environment, EnvironmentState)
            else EnvironmentState.model_validate(environment or {})
        )
        reads = [
            s if isinstance(s, SensorReading) else SensorReading.model_validate(s)
            for s in (sensors or [])
        ]
        det_models = [d if isinstance(d, DetectionIn) else DetectionIn.model_validate(d) for d in detections]
        frame = FrameIn(
            camera_id=self.camera_id,
            timestamp=time.time() if timestamp is None else timestamp,
            detections=det_models,
            environment=env,
            sensors=reads,
        )
        result = self.engine.process(frame)
        if behavior_hits:
            behavior_events = []
            for hit in behavior_hits:
                rule = str(hit.get("rule") or "").strip()
                if not rule:
                    continue
                conf = float(hit.get("confidence") or 0.0)
                class_name = str(hit.get("class_name") or rule)
                behavior_events.append({
                    "rule": rule,
                    "severity": str(hit.get("severity") or "medium"),
                    "title": str(hit.get("title") or rule),
                    "detail": f"视觉模型识别到 {class_name}（置信度 {conf:.2f}），来源 {hit.get('model') or hit.get('source') or 'behavior_vision'}。",
                    "suggestion": "安全员复核现场画面并处置；若为明火/烟雾立即按消防应急流程上报。",
                    "confidence": conf,
                    "dedupe_key": f"{self.camera_id}:{rule}",
                    "evidence": {
                        "class_name": class_name, "source": hit.get("source", "behavior_vision"),
                        "model": hit.get("model", ""), "probabilities": hit.get("probabilities", []),
                    },
                    "source": hit.get("source", "behavior_vision"),
                    "domain": hit.get("domain", "ppe"),
                    "rsk_code": hit.get("rsk_code", ""),
                })
            result.setdefault("events", []).extend(behavior_events)
            result["behaviors"] = behavior_hits
        if self.event_gate is not None:
            raw_events = result.get("events", [])
            confirmed = self.event_gate.filter(raw_events, now=frame.timestamp)
            result["events"] = confirmed
            result["risk_score"], result["risk_level"] = risk_summary(confirmed)
            result["temporal_gate"] = {
                "enabled": True,
                "confirm_frames": self.event_gate.confirm_frames,
                "cooldown_seconds": self.event_gate.cooldown_seconds,
                "raw_events": len(raw_events),
                "confirmed_events": len(confirmed),
            }
        if ppe_status:
            result["ppe_status"] = ppe_status
        if poses is not None:
            result["poses"] = [p.to_dict() if hasattr(p, "to_dict") else p for p in poses]
        if self.zone_monitor is not None:
            result["zones"] = self.zone_monitor.update(detections, timestamp=frame.timestamp)
        if self.line_monitor is not None:
            result["lines"] = self.line_monitor.update(detections, timestamp=frame.timestamp)
        if self.review_classifier is not None:
            result["review"] = self.review_classifier.assess(
                detections, result.get("events", []), zones=result.get("zones"), timestamp=frame.timestamp
            )
        result["detections"] = detections
        result["environment"] = env.model_dump()
        result["sensors"] = [s.model_dump() for s in reads]
        return result

    def process_video(
        self,
        source: str | int,
        sample_every: int = 5,
        max_frames: int | None = None,
        environment: EnvironmentState | dict[str, Any] | None = None,
    ) -> Iterator[dict[str, Any]]:
        cap = cv2.VideoCapture(source)
        if not cap.isOpened():
            raise RuntimeError(f"cannot open video source: {source}")
        frame_no = 0
        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                if frame_no % max(1, sample_every) == 0:
                    yield self.process_frame(
                        frame,
                        timestamp=time.time(),
                        environment=environment,
                    )
                frame_no += 1
                if max_frames is not None and frame_no >= max_frames:
                    break
        finally:
            cap.release()

    @staticmethod
    def post_result(result: dict[str, Any], api_url: str, timeout: float = 5.0) -> dict[str, Any]:
        url = api_url.rstrip("/")
        if not url.endswith("/api/frames"):
            url += "/api/frames"
        payload = {
            "camera_id": result["camera_id"],
            "timestamp": result["timestamp"],
            "detections": result.get("detections", []),
            "environment": result.get("environment", {}),
            "sensors": result.get("sensors", []),
        }
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
