"""v1.36.0 模块化回归：运维/传感/资产/审计/指标与配置评估路由抽离后保持鉴权与隔离。"""
from __future__ import annotations

import tempfile
import time
import unittest
from dataclasses import asdict
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.auth import AuthManager
from pitsentinel.store import AlertStore

SECRET = "v136-test-secret-0123456789abcdef"


class EngineeringV136Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        self._old_key = app_module.API_KEY
        self._old_config = asdict(app_module.engine.config)
        app_module.API_KEY = ""
        app_module.store = AlertStore(Path(self._tmp.name) / "v136.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p-sh", "name": "上海项目"})
        self.client.post("/api/projects", json={"id": "p-gz", "name": "广州项目"})
        app_module.auth = AuthManager(jwt_secret=SECRET, jwt_audience="pitsentinel")

    def tearDown(self):
        for key, value in self._old_config.items():
            setattr(app_module.engine.config, key, value)
        app_module.auth = self._old_auth
        app_module.API_KEY = self._old_key
        self._tmp.cleanup()

    def _h(self, projects: dict[str, str], role: str = "viewer", sub: str = "alice") -> dict[str, str]:
        payload = {"sub": sub, "aud": "pitsentinel", "exp": int(time.time()) + 600,
                   "role": role, "projects": projects}
        return {"Authorization": f"Bearer {jwt.encode(payload, SECRET, algorithm='HS256')}"}

    def test_modularization_v136_boundaries(self):
        app_src = Path("app.py").read_text(encoding="utf-8")
        self.assertLess(len(app_src.splitlines()), 1300, "app.py 应继续收敛为装配层")
        for name in ("build_ops_router", "build_config_eval_router"):
            self.assertIn(name, app_src)
        for decorator in ('@app.get("/api/sensors")', '@app.get("/api/audit")',
                          '@app.get("/api/metrics")', '@app.put("/api/config/thresholds")',
                          '@app.post("/api/evaluation/detections")'):
            self.assertNotIn(decorator, app_src)
        self.assertTrue(Path("pitsentinel/ops_api.py").is_file())
        self.assertTrue(Path("pitsentinel/config_eval_api.py").is_file())
        self.assertIn("def build_ops_router", Path("pitsentinel/ops_api.py").read_text(encoding="utf-8"))
        self.assertIn("def build_config_eval_router", Path("pitsentinel/config_eval_api.py").read_text(encoding="utf-8"))

    def test_extracted_ops_routes_keep_project_isolation(self):
        app_module.store.record_sensor_readings("CAM-1", time.time(), [{
            "sensor_id": "SW-02", "kind": "groundwater_level", "value": -3.1, "unit": "m", "threshold": -4.5,
        }], domain="deep_pit", project_id="p-sh")
        app_module.store.record_sensor_readings("CAM-2", time.time(), [{
            "sensor_id": "SW-09", "kind": "groundwater_level", "value": -3.0, "unit": "m", "threshold": -4.5,
        }], domain="deep_pit", project_id="p-gz")
        app_module.store.audit("api", "test.sh", "x", "1", {"project_id": "p-sh"}, project_id="p-sh")
        app_module.store.audit("api", "test.gz", "x", "2", {"project_id": "p-gz"}, project_id="p-gz")
        H = self._h({"p-sh": "viewer"})
        self.assertEqual(self.client.get("/api/sensors/overview?project_id=p-gz", headers=H).status_code, 403)
        r = self.client.get("/api/sensors/overview?project_id=p-sh", headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["project_id"], "p-sh")
        self.assertEqual(self.client.get("/api/sensors?project_id=p-sh", headers=H).status_code, 200)
        audit = self.client.get("/api/audit", headers=H).json()["items"]
        actions = {a["action"] for a in audit}
        self.assertIn("test.sh", actions)
        self.assertNotIn("test.gz", actions)
        metrics = self.client.get("/api/metrics")
        self.assertEqual(metrics.status_code, 200, metrics.text)
        self.assertEqual(metrics.json()["version"], "1.36.0")

    def test_extracted_config_and_eval_routes_keep_permissions(self):
        viewer = self._h({"p-sh": "operator"}, role="viewer")
        admin = self._h({}, role="admin", sub="root")
        cfg = self.client.get("/api/config/thresholds").json()["config"]
        self.assertEqual(self.client.put("/api/config/thresholds", json=cfg, headers=viewer).status_code, 403)
        changed = dict(cfg, swing_radius_m=6.0)
        r = self.client.put("/api/config/thresholds", json=changed, headers=admin)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["config"]["swing_radius_m"], 6.0)
        self.assertEqual(self.client.get("/api/evaluation/summary").status_code, 200)
        self.assertEqual(self.client.get("/api/evaluation/cases").status_code, 200)
        self.assertEqual(self.client.post("/api/evaluation/detections", json={"predictions": [], "targets": []}, headers=viewer).status_code, 403)
        self.assertEqual(self.client.post("/api/evaluation/detections", json={"predictions": [], "targets": []}, headers=admin).status_code, 200)


if __name__ == "__main__":
    unittest.main()
