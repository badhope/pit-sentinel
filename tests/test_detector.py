import unittest
from pathlib import Path

import numpy as np

from pitsentinel.detector import ExcavatorRFDetector, read_image

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "excavator_cc0.jpg"
EXC_MODEL = ROOT / "models" / "excavator_rfdetr_nano.onnx"


@unittest.skipUnless(EXC_MODEL.exists() and SAMPLE.exists(), "excavator model/sample not downloaded")
class ExcavatorDetectorTests(unittest.TestCase):
    def test_excavator_parts_merge_to_machinery(self):
        det = ExcavatorRFDetector(EXC_MODEL, conf_threshold=0.35)
        results = det.infer(read_image(SAMPLE))
        machinery = [d for d in results if d.label == "machinery"]
        self.assertGreaterEqual(len(machinery), 1)
        self.assertEqual(machinery[0].raw_class, "excavator")
        self.assertGreater(machinery[0].confidence, 0.8)
        x1, y1, x2, y2 = machinery[0].bbox
        self.assertTrue(x2 > x1 and y2 > y1)


if __name__ == "__main__":
    unittest.main()

class _FakeSession:
    class _Input:
        name = "images"
    def __init__(self, output):
        self._output = output
    def get_inputs(self):
        return [self._Input()]
    def run(self, _, feeds):
        shape = feeds["images"].shape
        assert shape == (1, 3, 64, 64)
        return [self._output]


class YoloV8OnnxDetectorTests(unittest.TestCase):
    def test_decode_yolov8_output_and_schema_mapping(self):
        from pitsentinel.detector import YoloV8ONNXDetector
        # (1, 4+2, 2): 第一行是 hardhat（cx,cy,w,h, person_score, hardhat_score）
        output = np.array([[
            [32.0, 12.0], [32.0, 12.0], [20.0, 8.0], [20.0, 8.0],
            [0.1, 0.8], [0.9, 0.1],
        ]], dtype=np.float32)
        det = YoloV8ONNXDetector(
            class_names=["Person", "Hardhat"], schema_map={"Person": "person", "Hardhat": "hardhat"},
            conf_threshold=0.5, session=_FakeSession(output), input_size=(64, 64),
        )
        img = np.zeros((64, 64, 3), dtype=np.uint8)
        results = det.infer(img)
        by_label = {d.label: d for d in results}
        self.assertEqual(set(by_label), {"hardhat", "person"})
        self.assertEqual(by_label["hardhat"].raw_class, "Hardhat")
        self.assertAlmostEqual(by_label["hardhat"].confidence, 0.9, places=5)
        x1, y1, x2, y2 = by_label["hardhat"].bbox
        self.assertAlmostEqual((x1 + x2) / 2, 32.0, delta=0.5)
        self.assertAlmostEqual((y1 + y2) / 2, 32.0, delta=0.5)

    def test_decode_yolov5_objectness_and_nms(self):
        from pitsentinel.detector import YoloV8ONNXDetector
        # (1, 2, 5+1): 两个同位置 person 框，objectness * class_score 后 NMS 只留一个
        output = np.array([[
            [32.0, 32.0, 20.0, 20.0, 0.9, 0.8],
            [32.0, 32.0, 20.0, 20.0, 0.8, 0.9],
        ]], dtype=np.float32)
        det = YoloV8ONNXDetector(
            class_names=["Person"], schema_map={"Person": "person"}, conf_threshold=0.5,
            session=_FakeSession(output), input_size=(64, 64),
        )
        results = det.infer(np.zeros((64, 64, 3), dtype=np.uint8))
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0].confidence, 0.72, places=4)


class _FakeRFDetrSession:
    class _Input:
        name = "input"
    def __init__(self, dets, labels):
        self._dets, self._labels = dets, labels
    def get_inputs(self):
        return [self._Input()]
    def run(self, _, feeds):
        assert feeds["input"].shape == (1, 3, 384, 384)
        return [self._dets, self._labels]


class RfDetrGenericDetectorTests(unittest.TestCase):
    def test_generic_rfdetr_decode_and_schema_mapping(self):
        import numpy as np
        from pitsentinel.detector import RFDETRGenericONNXDetector
        dets = np.array([[[0.5, 0.5, 0.2, 0.2], [0.25, 0.25, 0.1, 0.1], [0.9, 0.9, 0.05, 0.05]]], dtype=np.float32)
        labels = np.array([[[ -5.0, 4.0 ], [4.0, -5.0], [-6.0, -6.0]]], dtype=np.float32)
        det = RFDETRGenericONNXDetector(
            class_names=["Person", "Hardhat"], schema_map={"Person": "person", "Hardhat": "hardhat"},
            conf_threshold=0.5, session=_FakeRFDetrSession(dets, labels),
        )
        results = det.infer(np.zeros((480, 640, 3), dtype=np.uint8))
        by_label = {d.label: d for d in results}
        self.assertEqual(set(by_label), {"person", "hardhat"})
        x1, y1, x2, y2 = by_label["hardhat"].bbox
        self.assertAlmostEqual((x1 + x2) / 2, 320.0, delta=1.0)
        self.assertAlmostEqual((y1 + y2) / 2, 240.0, delta=1.0)
        self.assertGreater(by_label["hardhat"].confidence, 0.9)


class StretchResizeTests(unittest.TestCase):
    def test_stretch_maps_box_back_to_original_aspect(self):
        import numpy as np
        from pitsentinel.detector import YoloV8ONNXDetector
        # 原图 128x64（2:1），stretch 到 64x64 后中心 (32,32) 宽 20 高 20 的框应还原为 x 尺度 2 倍
        # 构造 (1, N=1, 4+nc=5) 的输出：cx,cy,w,h,score（nc=1）
        output = np.array([[[32.0, 32.0, 20.0, 20.0, 0.9]]], dtype=np.float32)
        class _Sess:
            class _I:
                name = "images"
            def get_inputs(self): return [self._I()]
            def run(self, _, feeds):
                assert feeds["images"].shape == (1, 3, 64, 64)
                return [output]
        det = YoloV8ONNXDetector(
            class_names=["Person"], schema_map={"Person": "person"}, conf_threshold=0.5,
            session=_Sess(), input_size=(64, 64), resize_mode="stretch",
        )
        res = det.infer(np.zeros((64, 128, 3), dtype=np.uint8))
        self.assertEqual(len(res), 1)
        x1, y1, x2, y2 = res[0].bbox
        self.assertAlmostEqual((x1 + x2) / 2, 64.0, delta=1.0)  # 32 * 2
        self.assertAlmostEqual((y1 + y2) / 2, 32.0, delta=1.0)
        self.assertAlmostEqual((x2 - x1) / (y2 - y1), 2.0, delta=0.05)

    def test_lowercase_ppe_class_mapping(self):
        from pitsentinel.detector import PPE_SCHEMA_MAP
        self.assertEqual(PPE_SCHEMA_MAP["hardhat"], "hardhat")
        self.assertEqual(PPE_SCHEMA_MAP["machinery"], "machinery")
        self.assertEqual(PPE_SCHEMA_MAP["vehicle"], "truck")
        self.assertEqual(PPE_SCHEMA_MAP["no-safety vest"], "no_vest")


PPE_MODEL = ROOT / "models" / "ppe_construction_yolov8n.onnx"


@unittest.skipUnless(PPE_MODEL.exists(), "multi-class PPE ONNX model not downloaded")
class PpeModelSmokeTests(unittest.TestCase):
    def test_downloaded_ppe_model_loads_and_runs(self):
        import numpy as np
        from pitsentinel.detector import build_ppe_detector
        det = build_ppe_detector(PPE_MODEL, conf_threshold=0.5, resize_mode="stretch")
        res = det.infer(np.zeros((480, 640, 3), dtype=np.uint8))
        self.assertIsInstance(res, list)
