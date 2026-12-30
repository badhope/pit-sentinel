"""R-02 评测工具纯函数测试（不依赖 ONNX 权重）。"""
from __future__ import annotations

import unittest

from tools.eval_ppe_dataset import _counts, _transform_boxes


class PpeEvalToolTests(unittest.TestCase):
    def test_transform_boxes_identity_and_flip(self):
        boxes = [{"label": "person", "bbox": [10, 20, 30, 50]}]
        same = _transform_boxes(boxes, 100, 100, 1.0, False)
        self.assertEqual(same[0]["bbox"], [10.0, 20.0, 30.0, 50.0])
        flipped = _transform_boxes(boxes, 100, 100, 1.0, True)
        self.assertEqual(flipped[0]["bbox"], [70.0, 20.0, 90.0, 50.0])
        scaled = _transform_boxes(boxes, 100, 100, 0.5, False)
        # 50x50 画布居中到 (25,25)，框按 scale 缩放
        self.assertEqual(scaled[0]["bbox"], [30.0, 35.0, 40.0, 50.0])

    def test_counts_tp_fp_fn(self):
        preds = [[
            {"label": "person", "bbox": [0, 0, 10, 10], "confidence": 0.9},
            {"label": "person", "bbox": [50, 50, 60, 60], "confidence": 0.8},
        ]]
        targets = [[{"label": "person", "bbox": [0, 0, 10, 10]}]]
        c = _counts(preds, targets, ["person"])
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (1, 1, 0))
        self.assertAlmostEqual(c["precision"], 0.5)
        self.assertAlmostEqual(c["recall"], 1.0)

    def test_counts_miss(self):
        preds = [[]]
        targets = [[{"label": "hardhat", "bbox": [1, 1, 9, 9]}]]
        c = _counts(preds, targets, ["hardhat"])
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (0, 0, 1))


if __name__ == "__main__":
    unittest.main()
