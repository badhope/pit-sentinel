import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.engine import EngineConfig
from pitsentinel.store import AlertStore


class IndustrialApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "industrial.db")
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

    def test_domain_packs_list_and_generic_domain_demo(self):
        domains = self.client.get("/api/domains").json()["items"]
        ids = {d["id"] for d in domains}
        self.assertEqual(ids, {"deep_pit", "slope", "high_formwork", "scaffold", "lifting", "tunnel", "bridge", "general_site"})
        self.assertEqual(domains[0]["id"], "deep_pit")
        # 边坡场景包演示：触发通用传感器规则
        r = self.client.post("/api/domains/slope/demo")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["domain"], "slope")
        self.assertEqual(body["risk_level"], "高风险")
        self.assertTrue(body["events"])
        self.assertTrue(body["events"][0]["rule"].startswith("slope:"))
        self.assertTrue(body["alerts"][0]["id"].startswith("A-"))
        self.assertEqual(body["alerts"][0]["domain"], "slope")
        self.assertGreaterEqual(body.get("sensor_readings_persisted", 0), 1)
        dash = self.client.get("/api/dashboard").json()
        self.assertIn("slope", dash["stats"]["domains"])
        self.assertEqual(len(dash["domains"]), 8)

    def test_generic_video_rule_and_unknown_domain(self):
        frame = {
            "camera_id": "CAM-W1", "timestamp": 1700000000.0, "domain": "general_site", "site_id": "site-a",
            "detections": [{"track_id": "OBJ-1", "label": "no_helmet", "confidence": 0.91, "bbox": [1, 1, 50, 90]}],
            "sensors": [{"sensor_id": "DUST-01", "kind": "dust_pm10", "value": 160, "unit": "μg/m³"}],
        }
        r = self.client.post("/api/frames", json=frame)
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        rules = {e["rule"] for e in body["events"]}
        self.assertIn("general_site:site_unhelmet", rules)
        self.assertIn("general_site:dust_pm10", rules)
        self.assertEqual(body["risk_level"], "高风险")
        bad = dict(frame, domain="no_such_domain")
        self.assertEqual(self.client.post("/api/frames", json=bad).status_code, 400)

    def test_sensor_history_audit_ready_metrics(self):
        self.client.post("/api/domains/high_formwork/demo")
        sensors = self.client.get("/api/sensors").json()["items"]
        self.assertTrue(sensors)
        sid = sensors[0]["sensor_id"]
        hist = self.client.get(f"/api/sensors/{sid}/history?hours=24").json()
        self.assertEqual(hist["sensor_id"], sid)
        self.assertGreaterEqual(len(hist["items"]), 1)
        self.assertEqual(hist["items"][0]["domain"], "high_formwork")
        # 告警流转写审计
        alerts = self.client.get("/api/dashboard").json()["alerts"]
        aid = alerts[0]["id"]
        tr = self.client.post(f"/api/alerts/{aid}/transition", json={"action": "confirm", "actor": "安全员张三"})
        self.assertEqual(tr.status_code, 200)
        audit = self.client.get("/api/audit?limit=50").json()["items"]
        actions = [a["action"] for a in audit]
        self.assertIn("domain.demo", actions)
        self.assertIn("alert.confirm", actions)
        confirm = next(a for a in audit if a["action"] == "alert.confirm")
        self.assertEqual(confirm["actor"], "安全员张三")
        ready = self.client.get("/api/ready").json()
        self.assertEqual(ready["status"], "ok")
        self.assertTrue(ready["checks"]["database"]["ok"])
        self.assertTrue(ready["checks"]["agent"]["ok"])
        metrics = self.client.get("/api/metrics").json()
        self.assertGreaterEqual(metrics["domains"], 8)
        self.assertGreaterEqual(metrics["sensor_samples"], 1)
        self.assertIn("agent", metrics)

    def test_threshold_config_update_and_versions(self):
        before = self.client.get("/api/config/thresholds").json()["config"]
        self.assertEqual(before["swing_radius_m"], 6.5)
        payload = dict(before)
        payload["swing_radius_m"] = 6.0
        r = self.client.put("/api/config/thresholds", json=payload)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["config"]["swing_radius_m"], 6.0)
        self.assertEqual(app_module.engine.config.swing_radius_m, 6.0)
        versions = self.client.get("/api/config/thresholds").json()["versions"]
        self.assertEqual(versions[0]["payload"]["swing_radius_m"], 6.0)
        audit = self.client.get("/api/audit").json()["items"]
        self.assertTrue(any(a["action"] == "config.thresholds.update" for a in audit))
        bad = dict(payload, swing_radius_m=0)
        self.assertEqual(self.client.put("/api/config/thresholds", json=bad).status_code, 400)


    def test_knowledge_graph_api(self):
        self.client.post("/api/demo/seed")
        r = self.client.get("/api/graph")
        self.assertEqual(r.status_code, 200, r.text)
        g = r.json()
        self.assertGreaterEqual(g["summary"]["nodes"], 60)
        self.assertGreaterEqual(g["summary"]["edges"], 50)
        kinds = {n["kind"] for n in g["nodes"]}
        self.assertTrue({"domain", "rule", "alert"}.issubset(kinds))
        self.assertIn("top_nodes", g["summary"])
        self.assertTrue(g["summary"]["top_nodes"])
        alert_nodes = [n for n in g["nodes"] if n["kind"] == "alert"]
        self.assertTrue(alert_nodes and all("alert_id" in n for n in alert_nodes))
        # 工程域过滤只返回该域节点
        r2 = self.client.get("/api/graph?domain=high_formwork")
        self.assertEqual(r2.status_code, 200)
        g2 = r2.json()
        domain_nodes = [n for n in g2["nodes"] if n["kind"] == "domain"]
        self.assertEqual(len(domain_nodes), 1)
        self.assertEqual(domain_nodes[0]["id"], "domain:high_formwork")
        self.assertLess(g2["summary"]["nodes"], g["summary"]["nodes"])

    def test_optional_api_key_auth_and_security_headers(self):
        app_module.API_KEY = "test-secret"
        # 写接口无 key 401
        r = self.client.post("/api/demo/seed")
        self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/demo/seed", headers={"X-API-Key": "test-secret"})
        self.assertEqual(r.status_code, 200)
        r = self.client.post("/api/demo/reset", headers={"Authorization": "Bearer test-secret"})
        self.assertEqual(r.status_code, 200)
        # 读接口仍可访问
        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        self.assertIn("x-trace-id", h.headers)
        self.assertEqual(h.headers.get("x-content-type-options"), "nosniff")
        self.assertIn("x-process-time-ms", h.headers)


if __name__ == "__main__":
    unittest.main()
