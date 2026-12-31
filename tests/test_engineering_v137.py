"""v1.37.0 全仓扫描修复回归：越线重置、项目归属、规则取数、通知重试与数据隔离。"""
from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

from pitsentinel.engine import RiskEngine
from pitsentinel.notify import WebhookNotifier
from pitsentinel.schemas import EnvironmentState, FrameIn, SensorReading
from pitsentinel.store import AlertStore
from pitsentinel.zones import LineMonitor, ZoneMonitor


class _FakeSource:
    def __init__(self, frames):
        self._frames = list(frames)
        self._open = False

    async def connect(self):
        self._open = True
        return True

    async def read_frame(self):
        if self._frames:
            return self._frames.pop(0)
        self._open = False
        return None

    async def release(self):
        self._open = False

    @property
    def is_open(self):
        return self._open


class _FakePipeline:
    def process_frame(self, frame, timestamp=None, environment=None, sensors=None):
        return {
            "camera_id": "cam-p", "timestamp": timestamp or time.time(), "detections": [], "events": [],
            "environment": environment or {}, "sensors": sensors or [], "risk_score": 0, "risk_level": "low",
        }


class V137ScanFixTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AlertStore(Path(self._tmp.name) / "v137.db")

    async def asyncTearDown(self):
        self._tmp.cleanup()

    async def test_line_monitor_reset_rebuilds_zone_and_tracks_crossing(self):
        lines = [{"name": "edge", "start": [0, 40], "end": [200, 40], "labels": ["person"],
                  "minimum_crossing_threshold": 1}]
        monitor = LineMonitor(lines)
        monitor.update([{"label": "person", "confidence": 0.9, "bbox": [10, 0, 30, 20], "track_id": "P-001"}], timestamp=1.0)
        first = monitor.update([{"label": "person", "confidence": 0.9, "bbox": [10, 50, 30, 70], "track_id": "P-001"}], timestamp=2.0)
        self.assertEqual(first["edge"]["out_count"], 1)
        # 旧实现对没有 reset() 的 supervision.LineZone 直接调用 zone.reset() 会 AttributeError
        monitor.reset()
        self.assertEqual(monitor.update([{"label": "person", "confidence": 0.9, "bbox": [10, 0, 30, 20], "track_id": "P-001"}], timestamp=3.0)["edge"]["out_count"], 0)
        after = monitor.update([{"label": "person", "confidence": 0.9, "bbox": [10, 50, 30, 70], "track_id": "P-001"}], timestamp=4.0)
        self.assertEqual(after["edge"]["out_count"], 1)

    async def test_zone_tracker_ids_do_not_collide_between_labels(self):
        monitor = ZoneMonitor([{"name": "z", "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]],
                                "labels": ["person", "truck"]}])
        out = monitor.update([
            {"label": "person", "confidence": 0.9, "bbox": [10, 10, 30, 50], "track_id": "P-001"},
            {"label": "truck", "confidence": 0.9, "bbox": [40, 10, 80, 50], "track_id": "T-001"},
        ], timestamp=1.0)["z"]
        self.assertEqual(out["current_count"], 2)
        self.assertEqual(len(out["inside_track_ids"]), 2)
        self.assertNotEqual(out["inside_track_ids"][0], out["inside_track_ids"][1])

    async def test_surcharge_reports_actual_abnormal_settlement_sensor(self):
        frame = FrameIn(
            camera_id="CAM-R7", timestamp=time.time(),
            environment=EnvironmentState(surcharge_kpa=45.0, surcharge_distance_m=3.0),
            sensors=[
                SensorReading(sensor_id="SET-OK", kind="settlement", value=5.0, unit="mm", threshold=30.0, rate_1h_abs=0.1),
                SensorReading(sensor_id="SET-BAD", kind="settlement", value=34.5, unit="mm", threshold=30.0, rate_1h_abs=1.8),
            ],
        )
        out = RiskEngine().process(frame)
        event = next(e for e in out["events"] if e["rule"] == "surcharge")
        self.assertEqual(event["severity"], "high")
        self.assertIn("SET-BAD", event["detail"])
        self.assertIn("34.5", event["detail"])

    async def test_camera_manager_propagates_project_id(self):
        received = []

        async def handler(camera_id, result, frame):
            received.append(result.get("project_id"))

        from pitsentinel.camera_manager import CameraManager
        mgr = CameraManager(
            pipeline_factory=lambda cid: _FakePipeline(),
            source_factory=lambda kind, uri: _FakeSource([np.zeros((32, 48, 3), dtype=np.uint8)]),
            result_handler=handler,
        )
        self.assertTrue(await mgr.start_camera("cam-p", "file", "fake.mp4", max_frames=1, project_id="proj-cam"))
        for _ in range(100):
            entry = mgr.get("cam-p")
            if entry is not None and entry.task is not None and entry.task.done():
                break
            await asyncio.sleep(0.02)
        self.assertEqual(received, ["proj-cam"])

    async def test_persist_camera_result_uses_project_scope(self):
        import app as app_module

        old_store, old_latest, old_by_project = app_module.store, app_module.LATEST, dict(app_module.LATEST_BY_PROJECT)
        old_notify = app_module._notify_alert_channels
        try:
            app_module.store = self.store
            app_module.LATEST = None
            app_module.LATEST_BY_PROJECT.clear()
            app_module._notify_alert_channels = lambda alerts: None
            self.store.upsert_project("proj-cam", "摄像头项目")
            event = {"rule": "ppe", "severity": "high", "title": "未戴安全帽", "detail": "d",
                     "suggestion": "s", "confidence": 0.9, "dedupe_key": "cam:p:1", "evidence": {"x": 1}}
            result = {"project_id": "proj-cam", "timestamp": time.time(), "events": [event], "detections": [],
                      "environment": {}, "sensors": [], "risk_score": 40, "risk_level": "medium"}
            app_module._persist_camera_result("cam-p", result)
            alerts = self.store.list_alerts(project_id="proj-cam")
            self.assertEqual(len(alerts), 1)
            self.assertEqual(alerts[0]["project_id"], "proj-cam")
            self.assertEqual(self.store.list_alerts(project_id="default"), [])
            self.assertIsNotNone(app_module.LATEST_BY_PROJECT.get("proj-cam"))
            self.assertIsNone(app_module.LATEST)
        finally:
            app_module.store, app_module.LATEST = old_store, old_latest
            app_module.LATEST_BY_PROJECT.clear()
            app_module.LATEST_BY_PROJECT.update(old_by_project)
            app_module._notify_alert_channels = old_notify

    async def test_notify_failure_does_not_consume_cooldown_and_sanitizes_headers(self):
        calls = {"n": 0}

        def handler(request):
            calls["n"] += 1
            return httpx_response(500 if calls["n"] == 1 else 200)

        import httpx
        notifier = WebhookNotifier(urls=["https://hook.example/a"], cooldown_s=60,
                                   transport=httpx.MockTransport(handler))
        alert = {"id": "A-F", "dedupe_key": "kf", "rule": "R1", "severity": "high", "title": "t", "evidence": {}}
        self.assertEqual(notifier.notify_sync([alert]), 0)
        self.assertEqual(notifier.notify_sync([alert]), 1)  # 第一次失败不进入冷却，可重试
        self.assertEqual(notifier.notify_sync([alert]), 0)  # 成功后进入冷却
        from pitsentinel.notify import build_alert_email
        msg = build_alert_email({**alert, "title": "标题\r\nBcc: evil@example.com", "created_at": 1700000000}, "a@b.c", ["x@y.z"])
        self.assertNotIn("\n", msg["Subject"])
        self.assertNotIn("\r", msg["Subject"])

    async def test_store_project_isolation_for_sensors_dedupe_and_ifc_bindings(self):
        now = time.time()
        for pid, val in (("p1", -3.0), ("p2", -5.0)):
            self.store.record_sensor_readings("CAM-X", now, [{
                "sensor_id": "SW-SAME", "kind": "groundwater_level", "value": val, "unit": "m", "threshold": -4.5,
            }], domain="deep_pit", project_id=pid)
        p1_rows = self.store.sensor_overview(project_id="p1")
        p2_rows = self.store.sensor_overview(project_id="p2")
        self.assertEqual(p1_rows[0]["value"], -3.0)
        self.assertEqual(p2_rows[0]["value"], -5.0)
        series = self.store.sensor_series_around("SW-SAME", now, 3600, project_id="p1")
        self.assertTrue(series)
        self.assertTrue(all(r["project_id"] == "p1" for r in series))
        self.store.upsert_events("CAM-X", now, [{
            "rule": "R1", "severity": "medium", "title": "t", "detail": "d", "suggestion": "s",
            "confidence": 0.8, "dedupe_key": "DUP-1", "evidence": {},
        }], project_id="p1")
        self.assertEqual(self.store.active_dedupe_keys(["DUP-1"], project_id="p1"), {"DUP-1"})
        self.assertEqual(self.store.active_dedupe_keys(["DUP-1"], project_id="p2"), set())
        # IFC 清理时同步清理旧构件绑定，避免孤儿绑定残留在 BIM 台账
        self.store.save_ifc_import({"components": [{"component_id": "W1", "name": "墙"}]}, "a.ifc", project_id="p1")
        self.store.set_bim_binding("W1", sensor_ids=["SW-SAME"], project_id="p1")
        self.assertEqual(len(self.store.list_bim_bindings(project_id="p1")), 1)
        self.store.clear_ifc_imports("p1")
        self.assertEqual(self.store.list_bim_bindings(project_id="p1"), [])

    async def test_oidc_rejects_non_http_issuer_without_fetch(self):
        from pitsentinel.auth import AuthManager
        auth = AuthManager(rbac_keys={}, jwt_secret="", oidc_issuer="file:///etc/passwd", oidc_audience="x")
        self.assertIsNone(auth.authenticate_token("a.b.c"))
        self.assertIn("http(s)", auth.config_error)


def httpx_response(status: int):
    import httpx
    return httpx.Response(status, json={"ok": status == 200})


if __name__ == "__main__":
    unittest.main()
