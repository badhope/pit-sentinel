import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore


class ApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "api.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    def test_demo_ingest_and_transition(self):
        frame = self.client.get("/api/demo/intrusion").json()
        r = self.client.post("/api/frames", json=frame)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["risk_level"], "高风险")
        self.assertEqual(body["events"][0]["rule"], "intrusion")
        alert = body["alerts"][0]
        self.assertEqual(alert["status"], "pending")
        a1 = self.client.post(f"/api/alerts/{alert['id']}/transition", json={"action": "confirm"})
        self.assertEqual(a1.status_code, 200)
        self.assertEqual(a1.json()["alert"]["status"], "confirmed")
        a2 = self.client.post(f"/api/alerts/{alert['id']}/transition", json={"action": "close"})
        self.assertEqual(a2.status_code, 409)

    def test_dashboard_demo_run_and_persisted_transition(self):
        d0 = self.client.get("/api/dashboard").json()
        self.assertTrue(d0["connected"])
        self.assertIsNone(d0["latest"])
        self.assertEqual(d0["alerts"], [])

        r = self.client.post("/api/demo/run/intrusion")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["scenario"], "intrusion")
        self.assertEqual(body["risk_level"], "高风险")

        d1 = self.client.get("/api/dashboard").json()
        self.assertIsNotNone(d1["latest"])
        self.assertEqual(d1["latest"]["scenario"], "intrusion")
        self.assertEqual(len(d1["alerts"]), 1)
        self.assertEqual(d1["stats"]["active"], 1)
        alert = d1["alerts"][0]
        self.assertEqual(alert["rule"], "intrusion")
        self.assertEqual(alert["status"], "pending")
        self.assertEqual(alert["status_label"], "待确认")

        t = self.client.post(f"/api/alerts/{alert['id']}/transition", json={"action": "confirm"})
        self.assertEqual(t.status_code, 200)
        d2 = self.client.get("/api/dashboard").json()
        self.assertEqual(d2["alerts"][0]["status_label"], "已确认")

    def test_seed_and_reset(self):
        seeded = self.client.post("/api/demo/seed")
        self.assertEqual(seeded.status_code, 200)
        body = seeded.json()
        self.assertEqual(len(body["alerts"]), 4)
        self.assertEqual(body["stats"]["total"], 4)
        self.assertEqual(body["stats"]["active"], 3)
        self.assertEqual(body["stats"]["closed"], 1)
        rules = {a["rule"] for a in body["alerts"]}
        self.assertEqual(rules, {"cross", "intrusion", "ramp", "sensor"})

        # add a manual alert then reset -> back to seeded 4
        self.client.post("/api/demo/run/cross")
        reset = self.client.post("/api/demo/reset").json()
        self.assertEqual(len(reset["alerts"]), 4)
        self.assertEqual(reset["stats"]["active"], 3)

    def test_index_serves_integrated_frontend(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        self.assertIn("pitsentinel-backend", r.text)
        self.assertIn("./vendor/three.module.js", r.text)


if __name__ == "__main__":
    unittest.main()


class SensorsOverviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "overview.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_sensors_overview_from_backend_series(self):
        r = self.client.post("/api/demo/reset")
        self.assertEqual(r.status_code, 200)
        r = self.client.get("/api/sensors/overview?hours=24")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["count"], 4)
        items = {x["sensor_id"]: x for x in data["items"]}
        self.assertIn("ZL-03", items)
        zl = items["ZL-03"]
        self.assertGreaterEqual(len(zl["series"]), 5)
        self.assertAlmostEqual(zl["value"], 3920.0, places=1)
        self.assertEqual(zl["status"], "超限")
        self.assertEqual(items["DB-04"]["status"], "关注")
        self.assertEqual(items["SW-02"]["status"], "正常")
