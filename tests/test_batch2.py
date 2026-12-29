import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.engine import EngineConfig
from pitsentinel.store import AlertStore


class Batch2ApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "batch2.db")
        app_module.LATEST = None
        app_module._agent_service = None
        app_module.engine.config = EngineConfig()
        self._old_key = app_module.API_KEY
        app_module.API_KEY = ""
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module.API_KEY = self._old_key
        app_module.engine.config = EngineConfig()
        self._tmp.cleanup()

    def test_alert_evidence_bundle(self):
        self.assertEqual(self.client.post("/api/demo/seed").status_code, 200)
        alerts = self.client.get("/api/alerts").json()["items"]
        sensor_alerts = [a for a in alerts if a["rule"] == "sensor"]
        self.assertTrue(sensor_alerts)
        alert = sensor_alerts[0]
        r = self.client.get(f"/api/alerts/{alert['id']}/evidence")
        self.assertEqual(r.status_code, 200, r.text)
        bundle = r.json()
        self.assertEqual(bundle["alert"]["id"], alert["id"])
        self.assertGreaterEqual(len(bundle["snapshots"]), 1)
        snap = bundle["snapshots"][0]["payload"]
        self.assertIn("detections", snap)
        self.assertIn("risk_score", snap)
        self.assertIn("evidence", snap)
        self.assertEqual(bundle["sensor_id"], "ZL-03")
        self.assertGreaterEqual(len(bundle["sensor_series"]), 1)
        actions = [t["action"] for t in bundle["timeline"]]
        self.assertIn("alert.created", actions)
        self.assertIn("alert.confirm", actions)
        self.assertIn("alert.close", actions)
        self.assertEqual(self.client.get("/api/alerts/A-NOT-FOUND/evidence").status_code, 404)

    def test_threshold_rollback(self):
        r = self.client.get("/api/config/thresholds")
        self.assertEqual(r.status_code, 200)
        base = r.json()["config"]
        p1 = dict(base, swing_radius_m=6.0)
        self.assertEqual(self.client.put("/api/config/thresholds", json=p1).status_code, 200)
        p2 = dict(base, swing_radius_m=7.0)
        self.assertEqual(self.client.put("/api/config/thresholds", json=p2).status_code, 200)
        versions = self.client.get("/api/config/thresholds").json()["versions"]
        self.assertGreaterEqual(len(versions), 2)
        v6 = next(v for v in versions if v["payload"]["swing_radius_m"] == 6.0)
        r = self.client.post(f"/api/config/thresholds/rollback/{v6['id']}", json={"actor": "安全总监"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["config"]["swing_radius_m"], 6.0)
        self.assertEqual(app_module.engine.config.swing_radius_m, 6.0)
        self.assertEqual(body["rolled_back_to"], v6["id"])
        self.assertTrue(body["versions"][0]["actor"].startswith(f"rollback:v{v6['id']}"))
        audit = self.client.get("/api/audit").json()["items"]
        rb = next(a for a in audit if a["action"] == "config.thresholds.rollback")
        self.assertEqual(rb["actor"], "安全总监")
        self.assertEqual(self.client.post("/api/config/thresholds/rollback/99999", json={}).status_code, 404)

    def test_assets_ledger_and_heartbeat(self):
        r = self.client.get("/api/assets")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertGreaterEqual(body["summary"]["total"], 15)
        self.assertGreaterEqual(body["summary"]["by_kind"].get("camera", 0), 3)
        self.assertGreaterEqual(body["summary"]["by_kind"].get("sensor", 0), 4)
        self.assertGreaterEqual(body["summary"]["by_kind"].get("gateway", 0), 8)
        tunnel = next(a for a in body["items"] if a["id"] == "GW-tunnel")
        self.assertEqual(tunnel["status"], "offline")
        before_offline = body["summary"]["offline"]
        hb = self.client.post("/api/assets/GW-tunnel/heartbeat", json={"actor": "运维值班", "meta": {"firmware": "edge-1.4.1"}})
        self.assertEqual(hb.status_code, 200, hb.text)
        asset = hb.json()["asset"]
        self.assertEqual(asset["status"], "online")
        self.assertEqual(asset["meta"]["firmware"], "edge-1.4.1")
        self.assertEqual(hb.json()["summary"]["offline"], before_offline - 1)
        self.assertEqual(self.client.get("/api/assets?kind=camera").json()["summary"]["total"], 15)
        self.assertEqual(len(self.client.get("/api/assets?kind=camera").json()["items"]), 3)
        audit = self.client.get("/api/audit").json()["items"]
        self.assertTrue(any(a["action"] == "asset.heartbeat" and a["resource_id"] == "GW-tunnel" for a in audit))
        self.assertEqual(self.client.post("/api/assets/NOPE/heartbeat", json={}).status_code, 404)
        metrics = self.client.get("/api/metrics").json()
        self.assertIn("assets", metrics)
        self.assertGreaterEqual(metrics["assets"]["total"], 15)


if __name__ == "__main__":
    unittest.main()
