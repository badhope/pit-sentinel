import unittest

from pitsentinel.metrics import evaluate_detection_batch


class MetricsTests(unittest.TestCase):
    def test_perfect_match_map_and_confusion(self):
        preds = [[{"bbox": [0, 0, 10, 10], "label": "person", "confidence": 0.9}]]
        targets = [[{"bbox": [0, 0, 10, 10], "label": "person"}]]
        res = evaluate_detection_batch(preds, targets, classes=["person"])
        self.assertEqual(res["images"], 1)
        self.assertEqual(res["metrics"]["map50"], 1.0)
        self.assertEqual(res["metrics"]["map50_95"], 1.0)
        self.assertEqual(res["metrics"]["precision_50"], 1.0)
        self.assertEqual(res["metrics"]["recall_50"], 1.0)
        self.assertEqual(res["metrics"]["f1_50"], 1.0)
        self.assertEqual(res["per_class"]["person"]["ap50"], 1.0)
        self.assertEqual(res["per_class"]["person"]["precision_50"], 1.0)
        self.assertEqual(res["per_class"]["person"]["recall_50"], 1.0)
        self.assertEqual(res["per_class"]["person"]["f1_50"], 1.0)
        self.assertEqual(res["metrics"]["mar_100"], 1.0)
        m = res["confusion_matrix"]["matrix"]
        self.assertEqual(m[0][0], 1)  # TP
        self.assertEqual(res["confusion_matrix"]["labels"], ["person", "background"])

    def test_false_positive_and_miss(self):
        preds = [[{"bbox": [50, 50, 60, 60], "label": "person", "confidence": 0.9}]]
        targets = [[{"bbox": [0, 0, 10, 10], "label": "person"}]]
        res = evaluate_detection_batch(preds, targets, classes=["person"])
        m = res["confusion_matrix"]["matrix"]
        # 预测错位记 FP（background 行 -> person 列），漏检记 FN（person 行 -> background 列）
        self.assertEqual(m[1][0], 1)
        self.assertEqual(m[0][1], 1)

    def test_length_mismatch_and_unknown_class_rejected(self):
        with self.assertRaises(ValueError):
            evaluate_detection_batch([[]], [])
        with self.assertRaises(ValueError):
            evaluate_detection_batch([[{"bbox": [0, 0, 1, 1], "label": "person"}]],
                                     [[{"bbox": [0, 0, 1, 1], "label": "person"}]], classes=["truck"])


if __name__ == "__main__":
    unittest.main()
