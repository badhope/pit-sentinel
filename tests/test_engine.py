import unittest
import tempfile
from pathlib import Path

from pitsentinel.engine import EngineConfig, RiskEngine
from pitsentinel.schemas import (
    DetectionIn,
    EnvironmentState,
    FrameIn,
    RampState,
    SensorReading,
)
from pitsentinel.store import AlertStore


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = RiskEngine(EngineConfig())

    def test_intrusion_triggers_high_alert(self):
        frame = FrameIn(
            camera_id="CAM-03",
            timestamp=1.0,
            environment=EnvironmentState(stage="earthwork", low_light=True),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.95, bbox=(200, 180, 560, 420), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="P-07", label="person", confidence=0.92, bbox=(120, 210, 220, 390), world_xy=(4.1, 0.0)),
            ],
        )
        out = self.engine.process(frame)
        self.assertTrue(any(e["rule"] == "intrusion" and e["severity"] == "high" for e in out["events"]))
        self.assertEqual(out["risk_level"], "高风险")
        self.assertGreaterEqual(out["risk_score"], 70)

    def test_cross_distance(self):
        frame = FrameIn(
            camera_id="CAM-01",
            timestamp=1.0,
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(180, 200, 520, 430), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(590, 240, 860, 430), world_xy=(3.2, 0.0)),
            ],
        )
        out = self.engine.process(frame)
        ev = next(e for e in out["events"] if e["rule"] == "cross")
        self.assertEqual(ev["severity"], "high")
        self.assertAlmostEqual(ev["evidence"]["distance_m"], 3.2, places=1)

    def test_ramp_rule(self):
        frame = FrameIn(
            camera_id="CAM-02",
            timestamp=1.0,
            environment=EnvironmentState(
                stage="earthwork",
                ramp=RampState(slope_ratio=0.8, speed_kmh=18.0, lateral_offset_m=0.42, tilt_deg=2.0),
            ),
            detections=[
                DetectionIn(track_id="TR-05", label="truck", confidence=0.93, bbox=(360, 150, 640, 370), world_xy=(0.0, 0.0)),
            ],
        )
        out = self.engine.process(frame)
        ev = next(e for e in out["events"] if e["rule"] == "ramp")
        self.assertEqual(ev["severity"], "high")

    def test_sensor_plus_video_upgrades(self):
        frame = FrameIn(
            camera_id="CAM-01",
            timestamp=1.0,
            environment=EnvironmentState(stage="earthwork"),
            detections=[
                DetectionIn(track_id="EX-01", label="excavator", confidence=0.96, bbox=(180, 200, 520, 430), world_xy=(0.0, 0.0)),
                DetectionIn(track_id="TR-03", label="truck", confidence=0.94, bbox=(590, 240, 860, 430), world_xy=(4.2, 0.0)),
            ],
            sensors=[
                SensorReading(sensor_id="ZL-03", kind="axial_force", value=3920, unit="kN", rate_1h_pct=11.8, threshold=3800)
            ],
        )
        out = self.engine.process(frame)
        sensor = next(e for e in out["events"] if e["rule"] == "sensor")
        self.assertEqual(sensor["severity"], "high")
        self.assertIn("融合规则升级", sensor["detail"])

    def test_clear_scene_is_low_risk(self):
        out = self.engine.process(FrameIn(camera_id="CAM-01", timestamp=1.0))
        self.assertEqual(out["events"], [])
        self.assertEqual(out["risk_level"], "低风险")
        self.assertEqual(out["risk_score"], 18)


class StoreTests(unittest.TestCase):
    def test_alert_transition_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = AlertStore(Path(tmp) / "test.db")
            events = [{
                "rule": "intrusion", "severity": "high", "title": "人员进入机械旋转半径",
                "detail": "d=4.1", "suggestion": "撤至警戒线外", "confidence": 0.92,
                "dedupe_key": "CAM-03:intrusion:EX-01:P-07", "evidence": {"distance_m": 4.1},
            }]
            alerts = store.upsert_events("CAM-03", 1.0, events)
            aid = alerts[0]["id"]
            self.assertEqual(alerts[0]["status"], "pending")
            self.assertEqual(store.transition(aid, "confirm")["status"], "confirmed")
            self.assertEqual(store.transition(aid, "start")["status"], "in_progress")
            closed = store.transition(aid, "close")
            self.assertEqual(closed["status"], "closed")
            self.assertEqual(closed["status_label"], "已销项")
            self.assertEqual(store.stats()["active"], 0)
            with self.assertRaises(ValueError):
                store.transition(aid, "confirm")


if __name__ == "__main__":
    unittest.main()