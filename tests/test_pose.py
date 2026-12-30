import unittest

import numpy as np

from pitsentinel.ppe import assign_ppe, head_region, torso_region
from pitsentinel.pose import Pose, match_poses


def make_pose(cx=50.0, cy=100.0):
    kpts = np.zeros((17, 3), dtype=float)
    # 面部 5 点集中在头部
    for i, (dx, dy) in enumerate([(0, 0), (-4, -2), (4, -2), (-6, 0), (6, 0)]):
        kpts[i] = [cx + dx, cy - 30 + dy, 0.95]
    # 肩 / 髋
    kpts[5] = [cx - 18, cy, 0.9]
    kpts[6] = [cx + 18, cy, 0.9]
    kpts[11] = [cx - 14, cy + 50, 0.9]
    kpts[12] = [cx + 14, cy + 50, 0.9]
    return Pose(bbox=(cx - 35, cy - 45, cx + 35, cy + 100), confidence=0.95, keypoints=kpts)


class PoseModuleTests(unittest.TestCase):
    def test_pose_regions_use_keypoints(self):
        person = {"label": "person", "bbox": [0, 50, 100, 250], "confidence": 0.9, "track_id": 1}
        p = make_pose(cx=50.0, cy=100.0)
        head = head_region(person, p)
        self.assertLess(head[0], 50.0)
        self.assertGreater(head[2], 50.0)
        self.assertLess(head[1], 70.0)  # 帽子在眼睛上方
        torso = torso_region(person, p)
        self.assertLess(torso[0], 32.0)
        self.assertGreater(torso[2], 68.0)
        self.assertGreaterEqual(torso[3], 150.0)

    def test_pose_is_matched_and_assigns_hardhat(self):
        person = {"label": "person", "bbox": [15, 55, 85, 200], "confidence": 0.9, "track_id": 1}
        pose = make_pose(50.0, 100.0)
        self.assertIs(match_poses([person], [pose])[0], pose)
        # 安全帽落在面部关键点算出的头部区域（不在纯 bbox 顶部区域）
        hardhat = {"label": "hardhat", "bbox": [40, 58, 60, 74], "confidence": 0.9, "track_id": 2}
        [status] = assign_ppe([person], [hardhat], [], poses=[pose])
        self.assertTrue(status.has_hardhat)
        self.assertIs(status.pose, pose)



    def test_pose_to_dict_serializable(self):
        d = make_pose().to_dict()
        self.assertEqual(len(d["keypoints"]), 17)
        self.assertEqual(len(d["bbox"]), 4)
        self.assertGreater(d["confidence"], 0)


class _FakePoseSession:
    class _Input:
        name = "images"
    def __init__(self, output):
        self._output = output
    def get_inputs(self):
        return [self._Input()]
    def run(self, _, feeds):
        assert feeds["images"].shape == (1, 3, 64, 64)
        return [self._output]


class YoloPoseOnnxTests(unittest.TestCase):
    def test_decode_pose_output(self):
        from pitsentinel.pose import YoloV8PoseONNXDetector
        row = [0.0] * 56
        row[:5] = [32.0, 32.0, 20.0, 20.0, 0.9]
        for i in range(17):
            row[5 + i * 3: 5 + (i + 1) * 3] = [32.0, 28.0, 0.8]
        output = np.array([[row]], dtype=np.float32)  # (1, 1, 56)
        det = YoloV8PoseONNXDetector(conf_threshold=0.5, session=_FakePoseSession(output), input_size=(64, 64))
        poses = det.infer_poses(np.zeros((64, 64, 3), dtype=np.uint8))
        self.assertEqual(len(poses), 1)
        p = poses[0]
        self.assertAlmostEqual((p.bbox[0] + p.bbox[2]) / 2, 32.0, delta=0.5)
        self.assertAlmostEqual(p.keypoints[0, 0], 32.0, delta=0.5)
        self.assertEqual(p.keypoints.shape, (17, 3))


if __name__ == "__main__":
    unittest.main()
