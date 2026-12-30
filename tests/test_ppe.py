"""PPE 归属/平滑测试：用例逐条对照 Construction-PPE-Detection tests/unit/test_ppe_assigner.py 思路。"""
import unittest

from pitsentinel.detector import Detection
from pitsentinel.edge_pipeline import EdgePipeline
from pitsentinel.engine import EngineConfig, RiskEngine
from pitsentinel.ppe import (
    PPEStatusSmoother,
    PersonPPEStatus,
    assign_ppe,
    head_region,
    torso_region,
    violations_from_statuses,
)


def _det(label, bbox, conf=0.9):
    return {"label": label, "bbox": list(bbox), "confidence": conf, "track_id": 1}


class PPEAssignmentTests(unittest.TestCase):
    def test_hardhat_assigned_to_correct_person(self):
        alice = {"label": "person", "bbox": [0, 0, 100, 300], "confidence": 0.9, "track_id": 1}
        bob = {"label": "person", "bbox": [200, 0, 300, 300], "confidence": 0.9, "track_id": 2}
        hardhat = {"label": "hardhat", "bbox": [220, -10, 280, 40], "confidence": 0.9, "track_id": 9}
        statuses = assign_ppe([alice, bob], [hardhat], [])
        self.assertEqual([(s.track_id, s.has_hardhat) for s in statuses], [(1, False), (2, True)])

    def test_hardhat_held_at_waist_does_not_count(self):
        worker = {"label": "person", "bbox": [0, 0, 100, 300], "confidence": 0.9, "track_id": 1}
        held = {"label": "hardhat", "bbox": [60, 150, 110, 190], "confidence": 0.9, "track_id": 9}
        [status] = assign_ppe([worker], [held], [])
        self.assertFalse(status.has_hardhat)

    def test_vest_assigned_via_torso(self):
        worker = {"label": "person", "bbox": [0, 0, 100, 300], "confidence": 0.9, "track_id": 1}
        vest = {"label": "safety_vest", "bbox": [10, 80, 90, 180], "confidence": 0.9, "track_id": 8}
        [status] = assign_ppe([worker], [], [vest])
        self.assertTrue(status.has_vest)
        self.assertFalse(status.has_hardhat)
        self.assertTrue(torso_region(worker)[1] < vest["bbox"][1] < torso_region(worker)[3])

    def test_head_region_extends_above_and_into_top_of_person(self):
        region = head_region({"bbox": [0, 100, 100, 400]})
        self.assertAlmostEqual(region[1], 70.0)
        self.assertAlmostEqual(region[3], 190.0)

    def test_violations_emit_schema_labels(self):
        worker = {"label": "person", "bbox": [10, 20, 110, 320], "confidence": 0.88, "track_id": "P-001"}
        statuses = [PersonPPEStatus(person=worker, has_hardhat=False, has_vest=True)]
        out = violations_from_statuses(statuses)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["label"], "no_helmet")
        self.assertEqual(out[0]["track_id"], "P-001")
        self.assertEqual(out[0]["bbox"], [10, 20, 110, 320])


class PPESmootherTests(unittest.TestCase):
    def _status(self, tid, hardhat, vest=True):
        return PersonPPEStatus(
            person={"label": "person", "bbox": [0, 0, 100, 300], "confidence": 0.9, "track_id": tid},
            has_hardhat=hardhat, has_vest=vest,
        )

    def test_ignores_single_missed_frame(self):
        s = PPEStatusSmoother(window=5)
        for _ in range(4):
            s.update([self._status(1, True)])
        [out] = s.update([self._status(1, False)])
        self.assertTrue(out.has_hardhat)

    def test_follows_sustained_change(self):
        s = PPEStatusSmoother(window=5)
        for _ in range(5):
            s.update([self._status(1, True)])
        for _ in range(3):
            [out] = s.update([self._status(1, False)])
        self.assertFalse(out.has_hardhat)

    def test_keeps_workers_separate(self):
        s = PPEStatusSmoother(window=5)
        for _ in range(4):
            s.update([self._status(1, True), self._status(2, False)])
        a, b = s.update([self._status(1, False), self._status(2, True)])
        self.assertEqual((a.has_hardhat, b.has_hardhat), (True, False))

    def test_passthrough_untracked_and_disabled(self):
        self.assertFalse(PPEStatusSmoother(window=5).update([self._status(None, False)])[0].has_hardhat)
        disabled = PPEStatusSmoother(window=1)
        disabled.update([self._status(1, True)])
        self.assertFalse(disabled.update([self._status(1, False)])[0].has_hardhat)

    def test_forgets_idle_workers(self):
        s = PPEStatusSmoother(window=5, max_idle_frames=2)
        s.update([self._status(1, True)])
        for _ in range(3):
            s.update([])
        self.assertEqual(s._history, {})


class FakePPEDetector:
    def __init__(self, dets):
        self._dets = dets

    def infer(self, image):
        return list(self._dets)


class EdgePipelinePPETests(unittest.TestCase):
    def test_pipeline_emits_no_helmet_when_hardhat_missing(self):
        fake = FakePPEDetector([
            Detection(label="person", raw_class="Person", confidence=0.92, bbox=(0, 0, 100, 300)),
        ])
        pipe = EdgePipeline(
            detector=fake, engine=RiskEngine(EngineConfig()), enable_temporal_gate=False,
            enable_ppe_assignment=True, ppe_smoothing_window=1,
        )
        result = pipe.process_frame(image_bgr=None, timestamp=100.0)
        labels = {d["label"] for d in result["detections"]}
        self.assertIn("person", labels)
        self.assertIn("no_helmet", labels)
        self.assertIn("no_vest", labels)
        ppe_events = [e for e in result["events"] if e["rule"] == "ppe"]
        self.assertEqual(len(ppe_events), 2)

    def test_pipeline_suppresses_violation_when_ppe_present(self):
        fake = FakePPEDetector([
            Detection(label="person", raw_class="Person", confidence=0.92, bbox=(0, 0, 100, 300)),
            Detection(label="hardhat", raw_class="Hardhat", confidence=0.9, bbox=(20, -10, 80, 50)),
            Detection(label="safety_vest", raw_class="Safety Vest", confidence=0.9, bbox=(10, 80, 90, 180)),
        ])
        pipe = EdgePipeline(
            detector=fake, engine=RiskEngine(EngineConfig()), enable_temporal_gate=False,
            enable_ppe_assignment=True, ppe_smoothing_window=1,
        )
        result = pipe.process_frame(image_bgr=None, timestamp=100.0)
        labels = [d["label"] for d in result["detections"]]
        self.assertNotIn("hardhat", labels)
        self.assertNotIn("safety_vest", labels)
        self.assertFalse([e for e in result["events"] if e["rule"] == "ppe"])


if __name__ == "__main__":
    unittest.main()


class PPEPipelineStatusTests(unittest.TestCase):
    def test_pipeline_emits_ppe_status_and_no_violation_when_compliant(self):
        import numpy as np
        from pitsentinel.detector import Detection
        from pitsentinel.edge_pipeline import EdgePipeline

        class _Det:
            def infer(self, _img):
                return [
                    Detection("person", "Person", 0.9, (20, 30, 120, 230)),
                    Detection("hardhat", "Hardhat", 0.9, (45, 20, 95, 60)),
                    Detection("safety_vest", "Safety Vest", 0.9, (30, 90, 110, 180)),
                ]
        pipe = EdgePipeline(detector=_Det(), enable_temporal_gate=False,
                            enable_ppe_assignment=True, ppe_smoothing_window=1)
        result = pipe.process_frame(np.zeros((240, 160, 3), dtype=np.uint8), timestamp=1.0)
        self.assertEqual(len(result.get("ppe_status", [])), 1)
        self.assertTrue(result["ppe_status"][0]["has_hardhat"])
        self.assertTrue(result["ppe_status"][0]["has_vest"])
        self.assertFalse(any(d["label"] in {"no_helmet", "no_vest"} for d in result["detections"]))
