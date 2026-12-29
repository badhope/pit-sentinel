import unittest

from pitsentinel.calibration import HomographyCalibration
from pitsentinel.detector import Detection
from pitsentinel.edge_pipeline import EdgePipeline
from pitsentinel.engine import EngineConfig, RiskEngine
from pitsentinel.tracking import ByteTrackTracker


class FakeDetector:
    def __init__(self, detections):
        self._detections = detections

    def infer(self, image):
        return list(self._detections)


class CalibrationAndTrackerTests(unittest.TestCase):
    def test_homography_maps_foot_point_to_world(self):
        cal = HomographyCalibration.from_points(
            [(0, 0), (640, 0), (640, 360), (0, 360)],
            [(0, 0), (100, 0), (100, 60), (0, 60)],
        )
        # bbox centre-bottom = (320, 360) -> world (50, 60)
        x, y = cal.to_world((300, 200, 340, 360))
        self.assertAlmostEqual(x, 50.0, places=3)
        self.assertAlmostEqual(y, 60.0, places=3)
        # round-trip
        px, py = cal.to_image((50.0, 60.0))
        self.assertAlmostEqual(px, 320.0, places=2)
        self.assertAlmostEqual(py, 360.0, places=2)

    def test_tracker_keeps_id_across_frames(self):
        t = ByteTrackTracker()
        a = t.update([{"label": "person", "confidence": 0.9, "bbox": [10, 10, 50, 100]}])
        tid = a[0]["track_id"]
        b = t.update([{"label": "person", "confidence": 0.88, "bbox": [12, 12, 52, 102]},
                      {"label": "person", "confidence": 0.7, "bbox": [300, 300, 340, 400]}])
        self.assertEqual(b[0]["track_id"], tid)
        self.assertNotEqual(b[1]["track_id"], tid)
        self.assertTrue(all(str(d["track_id"]).startswith("P-") for d in b))
        # class-aware: machinery gets its own prefix and does not reuse person IDs
        c = t.update([{"label": "machinery", "confidence": 0.9, "bbox": [250, 200, 390, 360]}])
        self.assertTrue(c[0]["track_id"].startswith("M-"))


class EdgePipelineTests(unittest.TestCase):
    def test_pipeline_assigns_tracks_world_and_engine_event(self):
        cal = HomographyCalibration.from_points(
            [(0, 0), (640, 0), (640, 360), (0, 360)],
            [(0, 0), (10, 0), (10, 5.625), (0, 5.625)],
        )
        # Scale: 64 px/m horizontally, 64 px/m vertically in this rectified scene.
        # Machine foot at (320,360) -> (5,5.625); person at (256,360) -> (4,5.625), 1m apart.
        fake = FakeDetector([
            Detection(label="machinery", raw_class="excavator", confidence=0.95, bbox=(250, 200, 390, 360)),
            Detection(label="person", raw_class="person", confidence=0.91, bbox=(236, 260, 276, 360)),
        ])
        pipe = EdgePipeline(
            detector=fake, engine=RiskEngine(EngineConfig()), calibrator=cal,
            enable_temporal_gate=False,
        )
        result = pipe.process_frame(image_bgr=None)
        self.assertEqual(len(result["detections"]), 2)
        self.assertTrue(all(d["track_id"] for d in result["detections"]))
        self.assertTrue(all(d["world_xy"] is not None for d in result["detections"]))
        self.assertTrue(any(e["rule"] == "intrusion" for e in result["events"]))
        self.assertEqual(result["risk_level"], "高风险")

    def test_pipeline_requires_consecutive_frames_before_emit(self):
        cal = HomographyCalibration.from_points(
            [(0, 0), (640, 0), (640, 360), (0, 360)],
            [(0, 0), (10, 0), (10, 5.625), (0, 5.625)],
        )
        fake = FakeDetector([
            Detection(label="machinery", raw_class="excavator", confidence=0.95, bbox=(250, 200, 390, 360)),
            Detection(label="person", raw_class="person", confidence=0.91, bbox=(236, 260, 276, 360)),
        ])
        pipe = EdgePipeline(detector=fake, engine=RiskEngine(EngineConfig()), calibrator=cal, confirm_frames=3)
        first = pipe.process_frame(image_bgr=None, timestamp=100.0)
        second = pipe.process_frame(image_bgr=None, timestamp=100.1)
        third = pipe.process_frame(image_bgr=None, timestamp=100.2)
        self.assertEqual(first["events"], [])
        self.assertEqual(second["events"], [])
        self.assertEqual(first["risk_level"], "低风险")
        intrusion = next(e for e in third["events"] if e["rule"] == "intrusion")
        self.assertEqual(intrusion["evidence"]["temporal"]["hits"], 3)
        self.assertEqual(third["risk_level"], "高风险")
        self.assertEqual(third["temporal_gate"]["raw_events"], 1)
        self.assertEqual(third["temporal_gate"]["confirmed_events"], 1)


if __name__ == "__main__":
    unittest.main()
