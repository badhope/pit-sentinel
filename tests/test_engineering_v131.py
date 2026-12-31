"""v1.31.0 收尾：按项目保留策略、对象存储项目前缀、提醒 Webhook、HSE 页面、RTSP 探测接口。"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.notify import ReminderNotifier
from pitsentinel.rtsp import probe_rtsp
import pitsentinel.camera_api as camera_api_module
from pitsentinel.store import AlertStore


class EngineeringV131Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v131.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p1", "name": "项目一"})
        self._old_notifier = app_module.reminder_notifier

    def tearDown(self):
        app_module.reminder_notifier = self._old_notifier
        self._tmp.cleanup()

    def test_project_retention_policy_applied_to_cleanup(self):
        self.client.post("/api/demo/run/surcharge?project_id=p1")
        self.client.post("/api/demo/run/surcharge")  # default 项目
        old = time.time() - 10 * 86400
        with app_module.store._lock:
            app_module.store.conn.execute("UPDATE alerts SET status='closed', updated_at=? WHERE project_id='p1'", (old,))
            app_module.store.conn.execute("UPDATE alerts SET status='closed', updated_at=? WHERE project_id='default'", (old,))
            app_module.store.conn.commit()
        r = self.client.put("/api/projects/p1/retention", json={"days_alerts": 2, "days_sensors": 30, "days_audit": 30, "days_evidence": 30})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertFalse(r.json()["policy"]["inherited"])
        self.assertEqual(self.client.get("/api/projects/p1/retention").json()["policy"]["days_alerts"], 2)
        initial_p1 = len(self.client.get("/api/alerts?project_id=p1").json()["items"])
        self.assertGreater(initial_p1, 0)
        dry = self.client.post("/api/admin/retention/cleanup", json={"project_id": "p1", "dry_run": True}).json()
        self.assertEqual(dry["counts"]["alerts_closed"], initial_p1)
        self.assertEqual(dry["project_id"], "p1")
        applied = self.client.post("/api/admin/retention/cleanup", json={"project_id": "p1", "dry_run": False}).json()
        self.assertTrue(applied["deleted"])
        self.assertEqual(applied["counts"]["alerts_closed"], initial_p1)
        self.assertEqual(self.client.get("/api/alerts?project_id=p1").json()["items"], [])
        # 默认项目未被项目级清理影响
        self.assertGreaterEqual(len(self.client.get("/api/alerts?project_id=default").json()["items"]), 1)
        self.assertEqual(self.client.post("/api/admin/retention/cleanup", json={"project_id": "no-such", "dry_run": True}).status_code, 404)

    def test_evidence_archive_project_prefix_and_listing(self):
        self.client.post("/api/demo/run/surcharge?project_id=p1")
        self.client.post("/api/demo/run/surcharge")
        p1_alert = self.client.get("/api/alerts?project_id=p1").json()["items"][0]
        r = self.client.post(f"/api/alerts/{p1_alert['id']}/evidence/archive", json={"note": "v131"})
        self.assertEqual(r.status_code, 200, r.text)
        key = r.json()["archive"]["key"]
        self.assertTrue(key.startswith(f"evidence/p1/{p1_alert['id']}/"), key)
        listed = self.client.get("/api/evidence/archives?project_id=p1").json()
        self.assertTrue(any(it["key"] == key for it in listed["items"]))
        self.assertTrue(all(it["key"].startswith("evidence/p1/") for it in listed["items"]))
        self.assertTrue(any("/" + p1_alert["id"] + "/" in it["key"] for it in listed["items"]))
        by_alert = self.client.get(f"/api/evidence/archives?alert_id={p1_alert['id']}").json()
        self.assertTrue(any(it["key"] == key for it in by_alert["items"]))

    def test_reminder_webhook_dispatch(self):
        p = self.client.post("/api/personnel", json={"project_id": "p1", "name": "李四"}).json()["item"]
        self.client.post(f"/api/personnel/{p['id']}/certificates", json={"cert_type": "safety_officer", "cert_no": "C-1", "expires_at": time.time() + 2 * 86400})
        seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            import json
            seen.append({"url": str(request.url), "body": json.loads(request.content.decode("utf-8"))})
            return httpx.Response(204)

        app_module.reminder_notifier = ReminderNotifier(["http://reminders.test/hook"], transport=httpx.MockTransport(handler))
        dry = self.client.post("/api/reminders/dispatch", json={"project_id": "p1", "days": 30, "dry_run": True}).json()
        self.assertEqual((dry["delivered"], dry["enabled"], dry["counts"]["certificates"]), (0, True, 1))
        self.assertEqual(seen, [])
        r = self.client.post("/api/reminders/dispatch", json={"project_id": "p1", "days": 30}).json()
        self.assertEqual((r["delivered"], r["enabled"]), (1, True))
        self.assertEqual(len(seen), 1)
        body = seen[0]["body"]
        self.assertEqual(body["event"], "reminders")
        self.assertEqual(body["project_id"], "p1")
        self.assertEqual(len(body["certificates"]), 1)
        self.assertEqual(body["counts"]["certificates"], 1)

    def test_hse_page_and_index_link_served(self):
        page = self.client.get("/hse")
        self.assertEqual(page.status_code, 200)
        self.assertIn("HSE 管理台", page.text)
        self.assertIn("人员证书", page.text)
        js = self.client.get("/hse.js")
        self.assertEqual(js.status_code, 200)
        self.assertIn("renderPersonnel", js.text)
        idx = self.client.get("/")
        self.assertIn('href="/hse"', idx.text)

    def test_rtsp_probe_module_and_endpoint(self):
        self.assertEqual(probe_rtsp("http://example.invalid/x")["error"], "invalid_rtsp_uri")
        app_module.store.save_camera("cam-rtsp", "RTSP 测试", "rtsp", "rtsp://192.0.2.10:554/stream1", project_id="p1")
        app_module.store.save_camera("cam-file", "文件", "file", "/tmp/demo.mp4", project_id="p1")
        with patch.object(camera_api_module, "probe_rtsp", return_value={"ok": True, "ffprobe_available": True, "error": "", "video": {"codec_name": "h264", "width": 1920, "height": 1080}}):
            r = self.client.post("/api/cameras/cam-rtsp/probe")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertEqual(r.json()["project_id"], "p1")
        self.assertEqual(r.json()["video"]["codec_name"], "h264")
        self.assertEqual(self.client.post("/api/cameras/cam-file/probe").status_code, 400)
        self.assertEqual(self.client.post("/api/cameras/nope/probe").status_code, 404)


if __name__ == "__main__":
    unittest.main()
