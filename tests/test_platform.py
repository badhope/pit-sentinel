import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.agent.config import AgentSettings  # noqa: F401
from pitsentinel.auth import AuthManager
from pitsentinel.engine import EngineConfig
from pitsentinel.object_store import ObjectStore
from pitsentinel.pg_mirror import PgMirror
from pitsentinel.store import AlertStore


class PlatformTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "platform.db")
        app_module.object_store = ObjectStore(Path(self._tmp.name) / "objects")
        app_module.pg_mirror = PgMirror(dsn="")
        app_module.LATEST = None
        app_module._agent_service = None
        app_module.engine.config = EngineConfig()
        self._old_key = app_module.API_KEY
        self._old_auth = app_module.auth
        app_module.API_KEY = ""
        app_module.auth = AuthManager(rbac_keys={}, jwt_secret="", oidc_issuer="", oidc_jwks_url="")
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module.API_KEY = self._old_key
        app_module.auth = self._old_auth
        app_module.engine.config = EngineConfig()
        self._tmp.cleanup()

    def _seed(self, headers=None):
        r = self.client.post("/api/demo/seed", headers=headers or {})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_open_auth_context_metrics_and_readiness(self):
        ctx = self.client.get("/api/auth/context").json()
        self.assertEqual(ctx["mode"], "open")
        self.assertEqual(ctx["role"], "admin")
        self.assertTrue(ctx["authenticated"])
        self._seed()
        r = self.client.get("/metrics")
        self.assertEqual(r.status_code, 200)
        text = r.text
        self.assertIn("pitsentinel_http_requests_total", text)
        self.assertIn("pitsentinel_alerts_active", text)
        self.assertIn("pitsentinel_assets_online", text)
        ready = self.client.get("/api/ready").json()
        self.assertEqual(ready["status"], "ok")
        self.assertTrue(ready["checks"]["object_store"]["ok"])
        self.assertFalse(ready["checks"]["postgres"]["configured"])
        self.assertEqual(ready["checks"]["auth"]["mode"], "open")
        self.assertEqual(ready["checks"]["metrics"]["prometheus"], "/metrics")
        metrics = self.client.get("/api/metrics").json()
        for key in ("evaluation", "postgres", "object_store", "auth", "observability"):
            self.assertIn(key, metrics)

    def test_evidence_archive_local_object_store(self):
        data = self._seed()
        alert = next(a for a in data["alerts"] if a["rule"] == "sensor")
        r = self.client.post(f"/api/alerts/{alert['id']}/evidence/archive", json={"note": "旁路试点归档"})
        self.assertEqual(r.status_code, 200, r.text)
        archive = r.json()["archive"]
        self.assertEqual(archive["backend"], "local")
        self.assertTrue(archive["key"].startswith(f"evidence/{alert.get('project_id') or 'default'}/{alert['id']}/"))
        self.assertGreater(archive["size"], 100)
        stored = Path(app_module.object_store.base_dir) / archive["key"]
        self.assertTrue(stored.exists())
        listed = self.client.get(f"/api/evidence/archives?alert_id={alert['id']}").json()
        self.assertEqual(listed["backend"], "local")
        self.assertGreaterEqual(len(listed["items"]), 1)
        self.assertEqual(listed["items"][0]["key"], archive["key"])
        audit = self.client.get("/api/audit").json()["items"]
        self.assertTrue(any(a["action"] == "evidence.archive" and a["resource_id"] == alert["id"] for a in audit))
        self.assertEqual(self.client.post("/api/alerts/A-NOPE/evidence/archive", json={}).status_code, 404)

    def test_evaluation_api_and_summary(self):
        data = self._seed()
        alert = next(a for a in data["alerts"] if a["rule"] == "cross")
        cases = [
            {"alert_id": alert["id"], "predicted": True, "ground_truth": True, "category": "现场旁路", "note": "TP"},
            {"predicted": True, "ground_truth": False, "domain": "deep_pit", "rule": "ramp", "category": "误报"},
            {"predicted": False, "ground_truth": True, "domain": "deep_pit", "rule": "intrusion", "category": "漏报"},
            {"predicted": False, "ground_truth": False, "domain": "deep_pit", "rule": "ramp", "category": "TN"},
        ]
        for body in cases:
            r = self.client.post("/api/evaluation/cases", json=body)
            self.assertEqual(r.status_code, 200, r.text)
        summary = self.client.get("/api/evaluation/summary").json()
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["confusion"], {"tp": 1, "fp": 1, "fn": 1, "tn": 1})
        self.assertEqual(summary["metrics"]["precision"], 0.5)
        self.assertEqual(summary["metrics"]["recall"], 0.5)
        self.assertEqual(summary["metrics"]["f1"], 0.5)
        self.assertEqual(summary["metrics"]["false_alarm_rate"], 0.5)
        self.assertEqual(summary["metrics"]["miss_rate"], 0.5)
        self.assertEqual(summary["metrics"]["accuracy"], 0.5)
        self.assertIn("cross", summary["by_rule"])
        listed = self.client.get("/api/evaluation/cases").json()
        self.assertEqual(len(listed["items"]), 4)
        self.assertEqual(self.client.post("/api/evaluation/cases", json={"alert_id": "A-NOPE", "ground_truth": True}).status_code, 404)

    def test_rbac_permissions(self):
        app_module.auth = AuthManager(rbac_keys={
            "admin-token": {"subject": "管理员", "role": "admin"},
            "ops-token": {"subject": "值班员", "role": "operator"},
            "safety-token": {"subject": "安全总监", "role": "safety_manager"},
            "viewer-token": {"subject": "访客", "role": "viewer"},
        })
        def H(t):
            return {"X-API-Key": t}
        ctx0 = self.client.get("/api/auth/context").json()
        self.assertFalse(ctx0["authenticated"])
        self.assertEqual(ctx0["role"], "viewer")
        ctx = self.client.get("/api/auth/context", headers=H("admin-token")).json()
        self.assertEqual(ctx["subject"], "管理员")
        self.assertEqual(ctx["role"], "admin")
        # seed needs write permission
        self.assertEqual(self.client.post("/api/demo/seed").status_code, 401)
        self.assertEqual(self.client.post("/api/demo/seed", headers=H("viewer-token")).status_code, 403)
        data = self._seed(H("admin-token"))
        self.assertTrue(data["connected"])
        pending = next(a for a in data["alerts"] if a["status"] == "pending")
        aid = pending["id"]
        self.assertEqual(self.client.post(f"/api/alerts/{aid}/transition", json={"action": "confirm"}, headers=H("viewer-token")).status_code, 403)
        ok = self.client.post(f"/api/alerts/{aid}/transition", json={"action": "confirm"}, headers=H("ops-token"))
        self.assertEqual(ok.status_code, 200, ok.text)
        audit = self.client.get("/api/audit", headers=H("admin-token")).json()["items"]
        confirm = next(a for a in audit if a["action"] == "alert.confirm")
        self.assertEqual(confirm["actor"], "值班员")
        # config needs safety_manager/admin
        cfg = self.client.get("/api/config/thresholds").json()["config"]
        cfg["swing_radius_m"] = 6.1
        self.assertEqual(self.client.put("/api/config/thresholds", json=cfg, headers=H("ops-token")).status_code, 403)
        self.assertEqual(self.client.put("/api/config/thresholds", json=cfg, headers=H("safety-token")).status_code, 200)
        versions = self.client.get("/api/config/thresholds").json()["versions"]
        self.assertEqual(self.client.post(f"/api/config/thresholds/rollback/{versions[-1]['id']}", json={}, headers=H("ops-token")).status_code, 403)
        self.assertEqual(self.client.post(f"/api/config/thresholds/rollback/{versions[-1]['id']}", json={}, headers=H("safety-token")).status_code, 200)
        # heartbeat & archive operator allowed
        self.assertEqual(self.client.post("/api/assets/GW-tunnel/heartbeat", json={}, headers=H("viewer-token")).status_code, 403)
        self.assertEqual(self.client.post("/api/assets/GW-tunnel/heartbeat", json={}, headers=H("ops-token")).status_code, 200)
        self.assertEqual(self.client.post(f"/api/alerts/{aid}/evidence/archive", json={}, headers=H("ops-token")).status_code, 200)
        # evaluation only safety_manager/admin
        self.assertEqual(self.client.post("/api/evaluation/cases", json={"predicted": True, "ground_truth": True}, headers=H("ops-token")).status_code, 403)
        self.assertEqual(self.client.post("/api/evaluation/cases", json={"predicted": True, "ground_truth": True}, headers=H("safety-token")).status_code, 200)

    def test_jwt_hs256_auth(self):
        import jwt
        app_module.auth = AuthManager(rbac_keys={}, jwt_secret="unit-test-secret-0123456789abcdef", jwt_issuer="pitsentinel-test", jwt_audience="pitsentinel")
        token = jwt.encode(
            {"sub": "alice", "role": "operator", "aud": "pitsentinel", "iss": "pitsentinel-test", "exp": int(time.time()) + 300},
            "unit-test-secret-0123456789abcdef", algorithm="HS256",
        )
        H = {"Authorization": f"Bearer {token}"}
        ctx = self.client.get("/api/auth/context", headers=H).json()
        self.assertEqual(ctx["subject"], "alice")
        self.assertEqual(ctx["role"], "operator")
        self.assertEqual(ctx["mode"], "jwt")
        self.assertEqual(self.client.post("/api/demo/seed", headers=H).status_code, 200)
        cfg = self.client.get("/api/config/thresholds").json()["config"]
        self.assertEqual(self.client.put("/api/config/thresholds", json=cfg, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/demo/seed", headers={"Authorization": "Bearer bad"}).status_code, 401)

    def test_pg_mirror_disabled_coords_and_hooks(self):
        m = PgMirror(dsn="")
        self.assertFalse(m.configured)
        self.assertFalse(m.status()["connected"])
        self.assertEqual(m._coords({"lat": 23.1, "lng": 113.2}), (113.2, 23.1))
        self.assertEqual(m._coords({}), (None, None))

        class FakeMirror:
            def __init__(self):
                self.ops = []
            def record(self, op, data):
                self.ops.append(op)
                return True
        fake = FakeMirror()
        app_module.store.mirror = fake
        self._seed()
        cfg = self.client.get("/api/config/thresholds").json()["config"]
        self.client.put("/api/config/thresholds", json=cfg)
        self.client.post("/api/assets/GW-tunnel/heartbeat", json={})
        self.client.post("/api/evaluation/cases", json={"predicted": True, "ground_truth": True})
        self.assertIn("alert", fake.ops)
        self.assertIn("sensor_readings", fake.ops)
        self.assertIn("audit", fake.ops)
        self.assertIn("evidence", fake.ops)
        self.assertIn("config_version", fake.ops)
        self.assertIn("asset", fake.ops)
        self.assertIn("evaluation_case", fake.ops)


if __name__ == "__main__":
    unittest.main()
