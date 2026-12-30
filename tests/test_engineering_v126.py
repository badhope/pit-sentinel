"""v1.26.0 多项目深化：监测时序 project_id 隔离、项目过滤预测/报告/诊断/BIM 与最新态势归属。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore


class EngineeringV126Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v126.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p-sh", "name": "上海项目"})
        self.client.post("/api/projects", json={"id": "p-gz", "name": "广州项目"})

    def tearDown(self):
        self._tmp.cleanup()

    def test_store_sensor_series_isolation(self):
        self.client.post("/api/demo/run/surcharge?project_id=p-sh")
        self.client.post("/api/demo/run/rain?project_id=p-gz")
        sh = self.client.get("/api/sensors/overview?project_id=p-sh").json()
        gz = self.client.get("/api/sensors/overview?project_id=p-gz").json()
        dft = self.client.get("/api/sensors/overview").json()
        self.assertGreaterEqual(sh["count"], 1)
        self.assertGreaterEqual(gz["count"], 1)
        self.assertTrue(all(i["project_id"] == "p-sh" for i in sh["items"]))
        self.assertTrue(all(i["project_id"] == "p-gz" for i in gz["items"]))
        self.assertEqual(dft["count"], 0)
        sid = sh["items"][0]["sensor_id"]
        hist_sh = self.client.get(f"/api/sensors/{sid}/history?project_id=p-sh").json()["items"]
        hist_gz = self.client.get(f"/api/sensors/{sid}/history?project_id=p-gz").json()["items"]
        self.assertTrue(all(x["project_id"] == "p-sh" for x in hist_sh))
        self.assertTrue(all(x["project_id"] == "p-gz" for x in hist_gz))
        listed = self.client.get("/api/sensors?project_id=p-sh").json()["items"]
        self.assertTrue(all(x["project_id"] == "p-sh" for x in listed))
        self.assertEqual(self.client.get("/api/sensors/overview?project_id=nope").status_code, 404)

        cols = {r[1] for r in app_module.store.conn.execute("PRAGMA table_info(sensor_readings)").fetchall()}
        self.assertIn("project_id", cols)

    def test_dashboard_latest_and_scoped_analytics(self):
        self.client.post("/api/demo/run/surcharge?project_id=p-sh")
        dash_sh = self.client.get("/api/dashboard?project_id=p-sh").json()
        self.assertIsNotNone(dash_sh["latest"])
        self.assertEqual(dash_sh["latest"].get("project_id"), "p-sh")
        self.assertEqual(dash_sh["active_project"], "p-sh")
        self.assertIn("forecast", dash_sh)
        dash_default = self.client.get("/api/dashboard").json()
        self.assertIsNone(dash_default["latest"])

        fc = self.client.get("/api/risk/forecast?project_id=p-sh")
        self.assertEqual(fc.status_code, 200)
        self.assertIn("probability_1h", fc.json())
        self.assertEqual(self.client.get("/api/risk/forecast?project_id=nope").status_code, 404)

        rep = self.client.get("/api/reports/periodic?project_id=p-sh").json()
        self.assertEqual(rep["project_id"], "p-sh")
        self.assertGreaterEqual(rep["summary"]["alerts_period"], 1)
        md = self.client.get("/api/reports/periodic?project_id=p-sh&format=markdown")
        self.assertIn("项目ID：p-sh", md.text)
        self.assertEqual(self.client.get("/api/reports/periodic?project_id=nope").status_code, 404)

        diag = self.client.get("/api/diagnostics?project_id=p-sh").json()
        self.assertEqual(diag["project_id"], "p-sh")
        self.assertEqual(self.client.get("/api/diagnostics?project_id=nope").status_code, 404)

        bim = self.client.get("/api/bim/components?project_id=p-sh").json()
        self.assertEqual(bim["project_id"], "p-sh")
        self.assertGreaterEqual(bim["summary"]["total"], 6)
        self.assertEqual(self.client.get("/api/bim/components?project_id=nope").status_code, 404)

    def test_mqtt_readings_respect_project_env(self):
        import os
        old = os.environ.get("PITSENTINEL_MQTT_PROJECT_ID")
        os.environ["PITSENTINEL_MQTT_PROJECT_ID"] = "p-gz"
        try:
            from pitsentinel.schemas import SensorReading
            app_module._apply_mqtt_readings([SensorReading(sensor_id="ZL-03", kind="axial_force", value=3600, unit="kN")])
        finally:
            if old is None:
                os.environ.pop("PITSENTINEL_MQTT_PROJECT_ID", None)
            else:
                os.environ["PITSENTINEL_MQTT_PROJECT_ID"] = old
        gz = self.client.get("/api/sensors/overview?project_id=p-gz").json()
        self.assertGreaterEqual(gz["count"], 1)
        self.assertTrue(all(i["project_id"] == "p-gz" for i in gz["items"]))
        self.assertEqual(self.client.get("/api/sensors/overview").json()["count"], 0)


if __name__ == "__main__":
    unittest.main()
