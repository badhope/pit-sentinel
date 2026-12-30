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


    async def test_counts_subscription_receives_broadcast(self):
        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FakeSource(_frames(2)),
        )
        q = manager.subscribe("cam-sub")
        self.assertTrue(await manager.start_camera("cam-sub", "file", "fake.mp4", max_frames=2))
        data = await asyncio.wait_for(q.get(), timeout=1.0)
        self.assertEqual(data["persons"], 1)
        self.assertEqual(data["events"], 1)
        manager.unsubscribe("cam-sub", q)
        self.assertNotIn("cam-sub", manager._subscribers)


    async def test_on_stopped_callback_fires(self):
        stopped = []
        manager = CameraManager(
            pipeline_factory=lambda cid: FakePipeline(),
            source_factory=lambda kind, uri: FakeSource(_frames(1)),
            on_stopped=lambda cid, reason: stopped.append((cid, reason)),
        )
        self.assertTrue(await manager.start_camera("cam-stop", "file", "fake.mp4", max_frames=1))
        for _ in range(60):
            if stopped:
                break
            await asyncio.sleep(0.02)
        self.assertEqual(stopped[0][0], "cam-stop")

    async def test_invalid_source_type_raises(self):
        manager = CameraManager(pipeline_factory=lambda cid: FakePipeline())
        with self.assertRaises(ValueError):
            await manager.start_camera("c1", "usb", "0")


class CameraApiTests(unittest.TestCase):
    def setUp(self):
        import app as app_module
        self.client = TestClient(app_module.app)


    def test_lifespan_and_alerts_filters(self):
        import app as app_module
        with TestClient(app_module.app) as c:
            self.assertEqual(c.get("/api/health").status_code, 200)
        r = self.client.get("/api/alerts", params={"limit": 1, "offset": 0, "severity": "high"})
        if r.status_code == 200:
            d = r.json()
            self.assertIn("items", d)
            self.assertIn("total", d)
            self.assertTrue(len(d["items"]) <= 1)
            for item in d["items"]:
                self.assertEqual(item["severity"], "high")
        # 时间过滤：since 设为未来时间应返回 0 条；until 设为 0 也应返回 0 条
        self.assertEqual(self.client.get("/api/alerts", params={"since": 9999999999}).json()["total"], 0)
        self.assertEqual(self.client.get("/api/alerts", params={"until": 0}).json()["total"], 0)
        self.assertEqual(self.client.get("/api/alerts/definitely-missing").status_code, 404)


    def test_annotate_person_ppe_and_pose_skeleton(self):
        from pitsentinel.camera_manager import CameraManager
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        detections = [
            {"label": "person", "confidence": 0.9, "bbox": [20, 30, 80, 110], "track_id": "P-001"},
            {"label": "no_helmet", "confidence": 0.9, "bbox": [20, 30, 80, 110], "track_id": "P-001"},
            {"label": "machinery", "confidence": 0.9, "bbox": [90, 50, 150, 100], "track_id": "M-001"},
        ]
        kpts = [[40 + (i % 3) * 5, 40 + (i // 3) * 5, 0.9] for i in range(17)]
        poses = [{"bbox": [20, 30, 80, 110], "confidence": 0.9, "keypoints": kpts}]
        out = CameraManager._annotate(frame, detections, 1, counts={"persons": 1, "no_helmet": 1, "events": 1}, poses=poses)
        self.assertEqual(out.shape, frame.shape)
        self.assertTrue(np.any(out != frame))  # 绘制了框/骨架/HUD

    def test_camera_registry_crud_and_csv_export(self):
        import app as app_module
        cid = "CAM-API-CRUD"
        app_module.store.delete_camera_config(cid)
        app_module.store.save_camera(cid, name="测试摄像头", source_type="file", source_uri="/tmp/none.mp4", is_active=False)
        try:
            r = self.client.get("/api/cameras")
            self.assertEqual(r.status_code, 200)
            row = next(x for x in r.json()["items"] if x["camera_id"] == cid)
            self.assertFalse(row["running"])
            r = self.client.put(f"/api/cameras/{cid}", json={"name": "改名摄像头"})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["camera"]["name"], "改名摄像头")
            self.assertEqual(self.client.post(f"/api/cameras/{cid}/start").status_code, 503)
        finally:
            app_module.store.delete_camera_config(cid)
        r = self.client.get("/api/alerts/export.csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/csv", r.headers.get("content-type", ""))
        self.assertIn("dedupe_key", r.text.splitlines()[0])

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


class OpenCVCameraSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_file_source_reaches_eof(self):
        import os
        import tempfile
        from pitsentinel.camera_manager import FileSource
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "clip.avi")
            writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
            self.assertTrue(writer.isOpened())
            for _ in range(3):
                writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
            writer.release()
            src = FileSource(path)
            self.assertTrue(await src.connect())
            frames = 0
            for _ in range(6):
                f = await src.read_frame()
                if f is None:
                    break
                frames += 1
            self.assertEqual(frames, 3)
            self.assertFalse(src.is_open)
            await src.release()
