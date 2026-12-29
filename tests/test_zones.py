import unittest

from pitsentinel.zones import ZoneMonitor


def _person(bbox, track_id="P-001"):
    return {"label": "person", "confidence": 0.9, "bbox": bbox, "track_id": track_id}


class ZoneMonitorTests(unittest.TestCase):
    def setUp(self):
        self.monitor = ZoneMonitor([{
            "name": "坑边危险区",
            "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]],
            "labels": ["person"],
            "minimum_crossing_threshold": 2,
            "loitering_seconds": 5,
        }])

    def test_inside_counts_and_loitering(self):
        # 先观测到人在区域外，随后连续进入才计入 in_count（初始侧未知不算进入）
        self.monitor.update([_person([300, 300, 320, 350])], timestamp=99.0)
        out = self.monitor.update([_person([10, 10, 30, 50])], timestamp=100.0)
        z = out["坑边危险区"]
        self.assertEqual(z["current_count"], 1)
        self.assertEqual(z["inside_track_ids"], [1])
        self.assertEqual(z["loitering_track_ids"], [])
        # 连续两帧确认进入
        self.monitor.update([_person([10, 10, 30, 50])], timestamp=101.0)
        out = self.monitor.update([_person([10, 10, 30, 50])], timestamp=106.0)
        self.assertGreaterEqual(out["坑边危险区"]["in_count"], 1)
        self.assertEqual(out["坑边危险区"]["loitering_track_ids"], [1])
        # 离开区域
        out = self.monitor.update([_person([300, 300, 320, 350])], timestamp=107.0)
        self.assertEqual(out["坑边危险区"]["current_count"], 0)
        self.assertEqual(out["坑边危险区"]["inside_track_ids"], [])


    def test_min_confidence_filters_low_confidence_detection(self):
        mon = ZoneMonitor([{
            "name": "低置信过滤区", "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]],
            "labels": ["person"], "min_confidence": 0.8,
        }])
        low = [{"label": "person", "confidence": 0.4, "bbox": [10, 10, 30, 50], "track_id": "P-001"}]
        out = mon.update(low, timestamp=1.0)
        self.assertEqual(out["低置信过滤区"]["current_count"], 0)
        high = [{"label": "person", "confidence": 0.9, "bbox": [10, 10, 30, 50], "track_id": "P-001"}]
        self.assertEqual(mon.update(high, timestamp=2.0)["低置信过滤区"]["current_count"], 1)

    def test_ignores_other_labels_and_rejects_bad_polygon(self):
        out = self.monitor.update([{"label": "truck", "bbox": [10, 10, 30, 50], "track_id": "M-001"}])
        self.assertEqual(out["坑边危险区"]["current_count"], 0)
        with self.assertRaises(ValueError):
            ZoneMonitor([{"name": "bad", "polygon": [[0, 0], [1, 1]]}])

    def test_edge_pipeline_attaches_zones(self):
        import numpy as np
        from pitsentinel.edge_pipeline import EdgePipeline

        class _Det:
            bbox = [10, 10, 30, 50]
            label = "person"
            confidence = 0.95
            raw_class = "person"
            def to_schema_dict(self):
                return {"label": "person", "confidence": 0.95, "bbox": [10, 10, 30, 50]}

        class _Detector:
            def infer(self, image_bgr):
                return [_Det()]

        pipe = EdgePipeline(detector=_Detector(), enable_temporal_gate=False, zones=[{
            "name": "坑边危险区", "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]],
        }])
        result = pipe.process_frame(np.zeros((100, 100, 3), dtype=np.uint8), timestamp=1.0)
        self.assertIn("zones", result)
        self.assertEqual(result["zones"]["坑边危险区"]["current_count"], 1)


if __name__ == "__main__":
    unittest.main()


class LineMonitorTests(unittest.TestCase):
    def test_line_crossing_counts(self):
        from pitsentinel.zones import LineMonitor
        mon = LineMonitor([{"name": "坡道口", "start": [0, 40], "end": [200, 40], "labels": ["person"],
                            "minimum_crossing_threshold": 1}])
        mon.update([_person([10, 5, 30, 35])], timestamp=1.0)
        out = mon.update([_person([10, 30, 30, 70])], timestamp=2.0)
        line = out["坡道口"]
        self.assertGreaterEqual(line["in_count"] + line["out_count"], 1)
        self.assertTrue(line["crossed_in_track_ids"] or line["crossed_out_track_ids"])
