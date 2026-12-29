from __future__ import annotations

import time
from typing import Any, Iterator, Protocol

import cv2
import httpx

from .calibration import HomographyCalibration
from .engine import RiskEngine, risk_summary
from .schemas import EnvironmentState, FrameIn, SensorReading
from .temporal import EventGate
from .tracking import ByteTrackTracker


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

    def process_frame(
        self,
        image_bgr: Any,
        timestamp: float | None = None,
        environment: EnvironmentState | dict[str, Any] | None = None,
        sensors: list[SensorReading] | list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        self.frame_index += 1
        raw = [d.to_schema_dict() for d in self.detector.infer(image_bgr)]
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
        frame = FrameIn(
            camera_id=self.camera_id,
            timestamp=time.time() if timestamp is None else timestamp,
            detections=detections,
            environment=env,
            sensors=reads,
        )
        result = self.engine.process(frame)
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
