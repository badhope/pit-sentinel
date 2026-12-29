import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from pitsentinel.clips import ClipRecorder
from pitsentinel.camera_manager import CameraManager


def _frame(val=0):
    return np.full((48, 64, 3), val, dtype=np.uint8)


class ClipRecorderTests(unittest.TestCase):
    def test_trigger_writes_pre_post_mp4_and_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            rec = ClipRecorder("CAM-01", d, fps=5, pre_seconds=2.0, post_seconds=1.0)
            for i in range(4):
                rec.add_frame(_frame(i * 10), timestamp=100.0 + i * 0.2)
            self.assertEqual(rec.trigger("R1:dk1", timestamp=100.6, frame=_frame(99), events=[{"rule": "R1"}]), [])
            self.assertEqual(rec.list_clips(), [])
            rec.add_frame(_frame(120), timestamp=101.0)
            finished = rec.add_frame(_frame(130), timestamp=101.7)
            self.assertEqual(len(finished), 1)
            info = finished[0]
            clip_path = Path(d) / "CAM-01" / info["clip"]
            snap_path = Path(d) / "CAM-01" / info["snapshot"]
            self.assertTrue(clip_path.exists() and clip_path.stat().st_size > 0)
            self.assertTrue(snap_path.exists() and snap_path.stat().st_size > 0)
            cap = cv2.VideoCapture(str(clip_path))
            self.assertTrue(cap.isOpened())
            self.assertGreaterEqual(int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), 4)
            cap.release()
            self.assertEqual(len(rec.list_clips()), 1)
            self.assertEqual(rec.resolve_clip(info["clip"]), clip_path.resolve())
            self.assertIsNone(rec.resolve_clip("../secret.txt"))
            self.assertIsNone(rec.resolve_clip("nope.mp4"))

    def test_flush_finalizes_pending_and_dedupes_trigger(self):
        with tempfile.TemporaryDirectory() as d:
            rec = ClipRecorder("CAM-02", d, post_seconds=10.0)
            rec.add_frame(_frame(1), timestamp=1.0)
            rec.trigger("evt", timestamp=1.0, frame=_frame(1))
            rec.trigger("evt", timestamp=1.2, frame=_frame(2))  # 同一事件冷却内不重复触发
            self.assertEqual(len(rec._pending), 1)
            finished = rec.flush()
            self.assertEqual(len(finished), 1)
            self.assertTrue((Path(d) / "CAM-02" / finished[0]["clip"]).exists())


class CameraClipIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_camera_manager_records_clip_on_event(self):
        from tests.test_camera_manager import FakePipeline, FakeSource, _frames

        with tempfile.TemporaryDirectory() as d:
            manager = CameraManager(
                pipeline_factory=lambda cid: FakePipeline(),
                source_factory=lambda kind, uri: FakeSource(_frames(3)),
                clip_dir=d, clip_fps=5, clip_post_seconds=0.0,
            )
            self.assertTrue(await manager.start_camera("cam-clip", "file", "fake.mp4", max_frames=3))
            for _ in range(80):
                if manager.list_clips("cam-clip"):
                    break
                await __import__("asyncio").sleep(0.02)
            clips = manager.list_clips("cam-clip")
            self.assertGreaterEqual(len(clips), 1)
            path = manager.resolve_clip("cam-clip", clips[0]["clip"])
            self.assertIsNotNone(path)
            self.assertTrue(path.exists())
            await manager.stop_camera("cam-clip")


if __name__ == "__main__":
    unittest.main()
