import unittest

from pitsentinel.review import ReviewClassifier, StaticObjectFilter


class ReviewTests(unittest.TestCase):
    def test_static_filter_requires_iou_and_duration(self):
        f = StaticObjectFilter(static_seconds=10.0)
        det = [{"track_id": "P-001", "bbox": [10, 10, 30, 50]}]
        self.assertEqual(f.update(det, timestamp=100.0), [])
        self.assertEqual(f.update(det, timestamp=105.0), [])
        self.assertEqual(f.update(det, timestamp=111.0), ["P-001"])
        moved = [{"track_id": "P-001", "bbox": [80, 10, 100, 50]}]
        self.assertEqual(f.update(moved, timestamp=112.0), [])

    def test_review_classifier_marks_events_and_static(self):
        rc = ReviewClassifier(static_filter=StaticObjectFilter(static_seconds=5.0))
        det = [{"track_id": "P-001", "bbox": [10, 10, 30, 50]}]
        rc.assess(det, [], timestamp=100.0)
        res = rc.assess(det, [{"rule": "R1", "severity": "high", "track_id": "P-001"}], timestamp=106.0)
        self.assertTrue(res["review_required"])
        self.assertEqual(res["static_tracks"], ["P-001"])
        self.assertIn("目标长时间静止，降级为低优先级", res["events"][0]["review_reasons"])
        # 低危静止目标不要求复核
        res2 = ReviewClassifier(static_filter=StaticObjectFilter(static_seconds=5.0)).assess(
            det, [{"rule": "OTHER", "severity": "low", "track_id": "P-002"}], timestamp=1.0,
        )
        self.assertFalse(res2["review_required"])


if __name__ == "__main__":
    unittest.main()
