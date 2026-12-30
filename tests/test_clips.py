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

    def test_lazy_load_history_after_restart_without_camera_start(self):
        with tempfile.TemporaryDirectory() as d:
            rec = ClipRecorder("CAM-LAZY", d, post_seconds=0.0)
            rec.add_frame(_frame(1), timestamp=10.0)
            info = rec.trigger("evt-lazy", timestamp=10.0, frame=_frame(1))[0]
            manager = CameraManager(clip_dir=d)
            self.assertEqual(len(manager.list_clips("CAM-LAZY")), 1)
            self.assertEqual(manager.resolve_clip("CAM-LAZY", info["clip"]).name, info["clip"])
            found = manager.find_clips("evt-lazy")
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["camera_id"], "CAM-LAZY")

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


    def test_index_persists_across_recorder_restart_and_prunes_history(self):
        with tempfile.TemporaryDirectory() as d:
            rec = ClipRecorder("CAM-03", d, post_seconds=0.0, max_history=1)
            rec.add_frame(_frame(1), timestamp=1.0)
            c1 = rec.trigger("evt1", timestamp=1.0, frame=_frame(1))[0]
            rec.add_frame(_frame(2), timestamp=2.0)
            c2 = rec.trigger("evt2", timestamp=2.0, frame=_frame(2))[0]
            self.assertEqual(len(rec.list_clips()), 1)
            self.assertFalse((Path(d) / "CAM-03" / c1["clip"]).exists())  # 超出 max_history 的旧片段被清理
            rec2 = ClipRecorder("CAM-03", d, post_seconds=0.0, max_history=1)
            listed = rec2.list_clips()
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["clip"], c2["clip"])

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

    async def test_natural_eof_flushes_pending_clip_and_find_clips(self):
        from tests.test_camera_manager import FakePipeline, FakeSource, _frames

        with tempfile.TemporaryDirectory() as d:
            manager = CameraManager(
                pipeline_factory=lambda cid: FakePipeline(),
                source_factory=lambda kind, uri: FakeSource(_frames(2)),
                clip_dir=d, clip_fps=5, clip_post_seconds=30.0,
            )
            self.assertTrue(await manager.start_camera("cam-eof-clip", "file", "fake.mp4", max_frames=2))
            for _ in range(80):
                entry = manager.get("cam-eof-clip")
                if entry and entry.task and entry.task.done() and manager.list_clips("cam-eof-clip"):
                    break
                await __import__("asyncio").sleep(0.02)
            clips = manager.list_clips("cam-eof-clip")
            self.assertEqual(len(clips), 1)  # 自然 EOF 时 finally 中 flush 待写片段
            key = clips[0]["event_key"]
            found = manager.find_clips(key)
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0]["clip_url"].startswith("/api/cameras/cam-eof-clip/clips/"))
            self.assertTrue(found[0]["snapshot_url"].endswith(".jpg"))

    async def test_rtsp_source_reconnects_after_eof(self):
        from pitsentinel.camera_manager import RTSPSource
        from tests.test_camera_manager import FakePipeline, _frames

        class FakeRTSP(RTSPSource):
            def __init__(self):
                super().__init__("rtsp://fake/stream")
                self.connects = 0
                self.frames = []
                self.open = False
            async def connect(self):
                self.connects += 1
                self.open = True
                if self.connects >= 2:
                    self.frames = _frames(2)
                return True
            async def read_frame(self):
                if self.frames:
                    return self.frames.pop(0)
                self.open = False
                return None
            async def release(self):
                self.open = False
            @property
            def is_open(self):
                return self.open

        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FakeRTSP(),
            rtsp_reconnect_attempts=2, rtsp_reconnect_delay_s=0.01,
        )
        self.assertTrue(await manager.start_camera("cam-rtsp", "rtsp", "rtsp://fake/stream"))
        for _ in range(100):
            entry = manager.get("cam-rtsp")
            if entry and entry.frames >= 2:
                break
            await __import__("asyncio").sleep(0.02)
        entry = manager.get("cam-rtsp")
        self.assertGreaterEqual(entry.frames, 2)
        self.assertGreaterEqual(entry.source.connects, 2)
        self.assertGreaterEqual(entry.reconnects, 1)
        self.assertGreaterEqual(manager.list_cameras()[0]["reconnects"], 1)
        await manager.stop_camera("cam-rtsp")


    async def test_rtsp_reconnect_retries_after_failed_connect(self):
        """首次重连 connect 失败时不能直接 break，应继续下一轮重连并恢复。"""
        from pitsentinel.camera_manager import RTSPSource
        from tests.test_camera_manager import FakePipeline, _frames
        import asyncio

        class FlakyRTSP(RTSPSource):
            def __init__(self):
                super().__init__("rtsp://fake/stream")
                self.connects = 0
                self.frames = []
                self.open = False
            async def connect(self):
                self.connects += 1
                if self.connects == 2:
                    self.open = False
                    return False  # 模拟断流后第一次重连仍不可达
                self.open = True
                if self.connects >= 3:
                    self.frames = _frames(2)
                return True
            async def read_frame(self):
                if self.frames:
                    return self.frames.pop(0)
                self.open = False
                return None
            async def release(self):
                self.open = False
            @property
            def is_open(self):
                return self.open

        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FlakyRTSP(),
            rtsp_reconnect_attempts=3, rtsp_reconnect_delay_s=0.01,
        )
        self.assertTrue(await manager.start_camera("cam-flaky", "rtsp", "rtsp://fake/stream"))
        for _ in range(100):
            entry = manager.get("cam-flaky")
            if entry and entry.frames >= 2:
                break
            await asyncio.sleep(0.02)
        entry = manager.get("cam-flaky")
        self.assertGreaterEqual(entry.frames, 2)
        self.assertGreaterEqual(entry.source.connects, 3)
        self.assertGreaterEqual(entry.reconnects, 2)
        await manager.stop_camera("cam-flaky")

if __name__ == "__main__":
    unittest.main()
