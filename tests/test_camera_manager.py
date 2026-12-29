import asyncio
import time
import unittest

import cv2
import numpy as np
from fastapi.testclient import TestClient

from pitsentinel.camera_manager import CameraManager


class FakeSource:
    def __init__(self, frames, keep_open=False):
        self._frames = list(frames)
        self._open = False
        self.released = False
        self._keep_open = keep_open

    async def connect(self):
        self._open = True
        return True

    async def read_frame(self):
        if self._frames:
            return self._frames.pop(0)
        if self._keep_open:
            await asyncio.sleep(0.01)
            return np.zeros((64, 96, 3), dtype=np.uint8)
        self._open = False
        return None

    async def release(self):
        self._open = False
        self.released = True

    @property
    def is_open(self):
        return self._open


class FakePipeline:
    def process_frame(self, frame, timestamp=None, environment=None, sensors=None):
        return {
            "camera_id": "cam-test",
            "timestamp": timestamp or time.time(),
            "detections": [{"label": "person", "confidence": 0.9, "bbox": [10, 10, 30, 50], "track_id": "P-001"}],
            "events": [{"rule": "R1", "severity": "medium", "dedupe_key": "d1"}],
            "environment": environment or {},
            "sensors": sensors or [],
            "risk_score": 25,
            "risk_level": "medium",
        }


def _frames(n=3):
    return [np.zeros((80, 120, 3), dtype=np.uint8) for _ in range(n)]


class CameraManagerTests(unittest.IsolatedAsyncioTestCase):
    async def test_camera_processes_frames_encodes_jpeg_and_calls_handler(self):
        received = []

        async def handler(camera_id, result, frame):
            received.append((camera_id, result["risk_score"]))

        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FakeSource(_frames(3)),
            result_handler=handler,
        )
        ok = await manager.start_camera("cam-test", "file", "fake.mp4", max_frames=3)
        self.assertTrue(ok)
        for _ in range(100):
            entry = manager.get("cam-test")
            if entry is not None and entry.task is not None and entry.task.done():
                break
            await asyncio.sleep(0.02)
        entry = manager.get("cam-test")
        self.assertIsNotNone(entry)
        self.assertEqual(entry.frames, 3)
        self.assertEqual(len(received), 3)
        self.assertEqual(entry.latest_counts["persons"], 1)
        self.assertEqual(entry.latest_counts["events"], 1)
        self.assertEqual(entry.latest_counts["risk_score"], 25)
        self.assertEqual(entry.last_error, "")
        self.assertTrue(entry.latest_frame.startswith(b"\xff\xd8"))
        decoded = cv2.imdecode(np.frombuffer(entry.latest_frame, np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(decoded.shape[:2], (80, 120))
        snap = manager.get_latest_frame("cam-test")
        self.assertIsNotNone(snap)
        self.assertEqual(manager.get_latest_result("cam-test")["risk_level"], "medium")
        self.assertTrue(entry.source.released)
        self.assertFalse(manager.list_cameras()[0]["running"])
        self.assertTrue(await manager.stop_camera("cam-test"))

    async def test_duplicate_start_rejected_until_stopped(self):
        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FakeSource([], keep_open=True),
        )
        self.assertTrue(await manager.start_camera("cam-live", "rtsp", "rtsp://fake/stream"))
        await asyncio.sleep(0.05)
        self.assertFalse(await manager.start_camera("cam-live", "rtsp", "rtsp://fake/stream"))
        self.assertTrue(manager.list_cameras()[0]["running"])
        self.assertTrue(await manager.stop_camera("cam-live"))
        self.assertEqual(manager.list_cameras(), [])
        self.assertFalse(await manager.stop_camera("cam-live"))

    async def test_invalid_source_type_raises(self):
        manager = CameraManager(pipeline_factory=lambda cid: FakePipeline())
        with self.assertRaises(ValueError):
            await manager.start_camera("c1", "usb", "0")


class CameraApiTests(unittest.TestCase):
    def setUp(self):
        import app as app_module
        self.client = TestClient(app_module.app)

    def test_list_cameras_and_missing_file_start(self):
        r = self.client.get("/api/cameras")
        self.assertEqual(r.status_code, 200)
        self.assertIn("items", r.json())
        r = self.client.post("/api/cameras/start", json={
            "camera_id": "missing-cam", "source_type": "file", "source_uri": "/tmp/definitely-not-exists.mp4",
        })
        self.assertEqual(r.status_code, 503)
        self.assertEqual(self.client.get("/api/cameras/missing-cam/snapshot").status_code, 404)


if __name__ == "__main__":
    unittest.main()
