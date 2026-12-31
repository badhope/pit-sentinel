"""v1.38.0 计划收口回归：RTMPose/明火烟雾/吸烟行为模型、RF-DETR 导出解码与行为接入。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


class _FakeDet:
    def __init__(self, boxes=None):
        self.boxes = boxes if boxes is not None else [[0.0, 0.0, 100.0, 100.0]]

    def __call__(self, image):
        return self.boxes


class _FakePoseModel:
    def __init__(self, kpts, scores):
        self.kpts, self.scores = kpts, scores

    def __call__(self, image, bboxes=None):
        return self.kpts, self.scores


class PoseV138Tests(unittest.TestCase):
    def test_rtmpose_fake_adapter_filters_and_builds_pose(self):
        from pitsentinel.pose import RTMPoseEstimator
        kpts = np.full((1, 17, 2), 50.0, dtype=np.float32)
        kpts[0, :, 0] = np.linspace(20, 80, 17)
        kpts[0, :, 1] = np.linspace(10, 90, 17)
        scores = np.full((1, 17), 0.9, dtype=np.float32)
        est = RTMPoseEstimator("", "", det_model=_FakeDet(), pose_model=_FakePoseModel(kpts, scores))
        poses = est.infer_poses(np.zeros((120, 120, 3), dtype=np.uint8))
        self.assertEqual(len(poses), 1)
        self.assertGreater(poses[0].confidence, 0.8)
        self.assertEqual(poses[0].keypoints.shape, (17, 3))
        self.assertEqual(len(poses[0].visible((0, 1, 2))), 3)
        # 检测不到人时不能退回整图默认 bbox 造姿态
        empty = RTMPoseEstimator("", "", det_model=_FakeDet([]), pose_model=_FakePoseModel(kpts, scores))
        self.assertEqual(empty.infer_poses(np.zeros((120, 120, 3), dtype=np.uint8)), [])

    @unittest.skipUnless(
        (ROOT / "models" / "rtmpose_m_body7.onnx").exists()
        and (ROOT / "models" / "yolox_m_humanart.onnx").exists(),
        "RTMPose models not downloaded",
    )
    def test_rtmpose_real_inference_on_sample(self):
        import cv2
        from pitsentinel.pose import RTMPoseEstimator
        est = RTMPoseEstimator(
            ROOT / "models" / "rtmpose_m_body7.onnx",
            ROOT / "models" / "yolox_m_humanart.onnx",
            conf_threshold=0.3,
        )
        img = cv2.imread(str(ROOT / "samples" / "ppe_eval_base.jpg"))
        poses = est.infer_poses(img)
        self.assertGreaterEqual(len(poses), 1)
        self.assertTrue(all(0.3 <= p.confidence <= 1.0 for p in poses))
        self.assertTrue(all(len(p.keypoints) == 17 for p in poses))


class _FakeFireSession:
    class _Input:
        name = "pixel_values"

    def __init__(self, logits):
        self.logits = np.asarray([logits], dtype=np.float32)

    def get_inputs(self):
        return [self._Input()]

    def run(self, _, feeds):
        assert feeds["pixel_values"].shape == (1, 3, 224, 224)
        return [self.logits]


class _FakeYoloSession:
    class _Input:
        name = "images"

    def __init__(self, output):
        self.output = output

    def get_inputs(self):
        return [self._Input()]

    def run(self, _, feeds):
        return [self.output]


class BehaviorV138Tests(unittest.TestCase):
    def test_fire_smoke_classifier_real_mapping_and_threshold(self):
        from pitsentinel.behaviors import FireSmokeClassifier
        fs = FireSmokeClassifier("unused", session=_FakeFireSession([5.0, -5.0, -5.0]))
        hits = fs.infer(np.zeros((64, 64, 3), dtype=np.uint8))
        self.assertEqual([h["rule"] for h in hits], ["open_flame"])
        self.assertEqual(hits[0]["source"], "fire_smoke_classifier")
        smoke = FireSmokeClassifier("unused", session=_FakeFireSession([-5.0, -5.0, 5.0])).infer(
            np.zeros((64, 64, 3), dtype=np.uint8)
        )
        self.assertEqual([h["rule"] for h in smoke], ["smoke"])
        normal = FireSmokeClassifier("unused", session=_FakeFireSession([-5.0, 5.0, -5.0])).infer(
            np.zeros((64, 64, 3), dtype=np.uint8)
        )
        self.assertEqual(normal, [])

    def test_smoking_yolo_adapter_maps_to_smoking_not_fire_smoke(self):
        from pitsentinel.behaviors import SmokingVisionDetector
        # YOLOv8 输出 (1, 4+1, N=1)：cx,cy,w,h,score
        output = np.array([[[320.0], [320.0], [80.0], [80.0], [0.9]]], dtype=np.float32)
        det = SmokingVisionDetector("unused", session=_FakeYoloSession(output), conf_threshold=0.5)
        hits = det.infer(np.zeros((64, 64, 3), dtype=np.uint8))
        self.assertEqual([h["rule"] for h in hits], ["smoking"])
        self.assertEqual(hits[0]["rsk_code"], "RSK-011")
        self.assertEqual(hits[0]["source"], "smoking_yolo_onnx")

    def test_model_status_and_composite(self):
        from pitsentinel import behaviors
        with tempfile.TemporaryDirectory() as td:
            fire = Path(td) / "fire.onnx"
            smoke = Path(td) / "smoke.onnx"
            fire.write_bytes(b"x")
            smoke.write_bytes(b"x")
            st = behaviors.model_status(env={
                "PITSENTINEL_FIRE_MODEL": str(fire),
                "PITSENTINEL_SMOKING_MODEL": str(smoke),
            })
            self.assertTrue(st["fire_model"]["model_ready"])
            self.assertTrue(st["smoking_model"]["model_ready"])
            self.assertEqual(st["status"], "ready")
            self.assertIn("smoking_model", behaviors.describe(env={"PITSENTINEL_FIRE_MODEL": str(fire)})["model"])

        class One:
            def infer(self, _img):
                return [{"rule": "open_flame"}]

        class Two:
            def infer(self, _img):
                return [{"rule": "smoking"}]

        comp = behaviors.CompositeBehaviorDetector([One(), Two()])
        self.assertEqual([x["rule"] for x in comp.infer(None)], ["open_flame", "smoking"])

    def test_edge_pipeline_emits_behavior_event_and_gate(self):
        from pitsentinel.edge_pipeline import EdgePipeline

        class NoDet:
            def infer(self, _img):
                return []

        class Fire:
            def infer(self, _img):
                return [{
                    "rule": "open_flame", "title": "发现明火", "severity": "high",
                    "domain": "ppe", "rsk_code": "RSK-008", "class_name": "open_flame",
                    "confidence": 0.92, "source": "fire_smoke_classifier", "model": "fake",
                    "probabilities": [0.92, 0.04, 0.04],
                }]

        pipe = EdgePipeline(detector=NoDet(), camera_id="CAM-V138", enable_temporal_gate=False,
                            behavior_detector=Fire())
        res = pipe.process_frame(np.zeros((64, 64, 3), dtype=np.uint8), timestamp=100.0)
        rules = [e["rule"] for e in res["events"]]
        self.assertIn("open_flame", rules)
        ev = next(e for e in res["events"] if e["rule"] == "open_flame")
        self.assertEqual(ev["dedupe_key"], "CAM-V138:open_flame")
        self.assertGreater(res["risk_score"], 0)
        self.assertEqual(res["behaviors"][0]["rule"], "open_flame")

        gated = EdgePipeline(detector=NoDet(), camera_id="CAM-V138G", confirm_frames=2,
                             event_cooldown_seconds=0, behavior_detector=Fire())
        r1 = gated.process_frame(np.zeros((64, 64, 3), dtype=np.uint8), timestamp=1.0)
        r2 = gated.process_frame(np.zeros((64, 64, 3), dtype=np.uint8), timestamp=2.0)
        self.assertNotIn("open_flame", [e["rule"] for e in r1["events"]])
        self.assertIn("open_flame", [e["rule"] for e in r2["events"]])


class _FakeRFDetrSession:
    class _Input:
        name = "input"

    def __init__(self, labels):
        self.labels = np.asarray(labels, dtype=np.float32)
        self.dets = np.array([[[0.5, 0.5, 0.2, 0.2]]], dtype=np.float32)

    def get_inputs(self):
        return [self._Input()]

    def run(self, _, feeds):
        return [self.dets, self.labels]


class RfDetrV138Tests(unittest.TestCase):
    def test_background_first_slot_and_independent_sigmoid_multiclass(self):
        from pitsentinel.detector import RFDETRGenericONNXDetector
        # 槽位 0 是背景，1=Person, 2=Hardhat；一查询同时命中两类
        sess = _FakeRFDetrSession([[[-8.0, 4.0, 4.0]]])
        det = RFDETRGenericONNXDetector(
            class_names=["Person", "Hardhat"], schema_map={"Person": "person", "Hardhat": "hardhat"},
            conf_threshold=0.5, session=sess,
        )
        results = det.infer(np.zeros((100, 100, 3), dtype=np.uint8))
        self.assertEqual({d.label for d in results}, {"person", "hardhat"})
        self.assertTrue(all(d.confidence > 0.9 for d in results))

    def test_background_slot_not_emitted_as_class(self):
        from pitsentinel.detector import RFDETRGenericONNXDetector
        sess = _FakeRFDetrSession([[[4.0, -8.0, -8.0]]])
        det = RFDETRGenericONNXDetector(
            class_names=["Person", "Hardhat"], schema_map={"Person": "person", "Hardhat": "hardhat"},
            conf_threshold=0.5, session=sess,
        )
        self.assertEqual(det.infer(np.zeros((100, 100, 3), dtype=np.uint8)), [])


if __name__ == "__main__":
    unittest.main()
