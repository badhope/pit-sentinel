"""v1.23.0 现实工程化：风险预测、周期报告、健康诊断与 BIM 映射台账测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.forecast import build_risk_forecast
from pitsentinel.store import AlertStore


class EngineeringV123Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v123.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_forecast_function_explains_sensor_drivers(self):
        f = build_risk_forecast(
            {"risk_score": 78, "environment": {"rain_fog": True}},
            [{"severity": "high", "status": "pending"}],
            [{"sensor_id": "ZL-03", "status": "超限", "tone": "danger", "value": 3900, "unit": "kN", "threshold": 3600, "rate_1h_pct": 11.8}],
            horizon_hours=4,
        )
        self.assertGreater(f["probability"], 0.7)
        self.assertEqual(f["horizon_hours"], 4)
        self.assertTrue(any("ZL-03" in d for d in f["drivers"]))
        self.assertIn("logistic", f["method"])

    def test_dashboard_and_forecast_endpoint(self):
        r = self.client.post("/api/demo/run/surcharge")
        self.assertEqual(r.status_code, 200)
        dash = self.client.get("/api/dashboard").json()
        self.assertIn("forecast", dash)
        self.assertIn("probability_1h", dash["forecast"])
        fc = self.client.get("/api/risk/forecast?horizon_hours=4")
        self.assertEqual(fc.status_code, 200)
        self.assertEqual(fc.json()["horizon_hours"], 4)

    def test_periodic_report_json_and_markdown(self):
        self.client.post("/api/demo/run/intrusion")
        r = self.client.get("/api/reports/periodic?days=7")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreaterEqual(body["summary"]["alerts_period"], 1)
        self.assertIn("forecast", body)
        self.assertIn("abnormal_sensors", body)
        md = self.client.get("/api/reports/periodic?days=7&format=markdown")
        self.assertEqual(md.status_code, 200)
        self.assertIn("text/markdown", md.headers["content-type"])
        self.assertIn("# 基坑哨兵", md.text)
        self.assertIn("周期概要", md.text)

    def test_diagnostics_endpoint(self):
        r = self.client.get("/api/diagnostics")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        keys = {i["key"] for i in body["items"]}
        self.assertTrue({"database", "sensors", "cameras", "assets", "object_store", "state_backend"} <= keys)
        self.assertIn(body["status"], {"ok", "warn", "error"})
        self.assertIn("summary", body)

    def test_bim_components_ledger(self):
        self.client.post("/api/demo/run/rain")
        r = self.client.get("/api/bim/components")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertGreaterEqual(body["summary"]["total"], 6)
        sw = next(i for i in body["items"] if i["component_id"] == "BIM-WAT-01")
        self.assertTrue(sw["sensors"])
        self.assertEqual(sw["sensors"][0]["sensor_id"], "SW-02")
        self.assertGreaterEqual(sw["alert_count"], 1)


if __name__ == "__main__":
    unittest.main()
