"""v1.35.0 模块化回归：告警/工单/证据与 Agent 路由抽离后保持鉴权与项目隔离。"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.auth import AuthManager
from pitsentinel.store import AlertStore

SECRET = "v135-test-secret-0123456789abcdef"


class EngineeringV135Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        self._old_key = app_module.API_KEY
        app_module.API_KEY = ""
        app_module.store = AlertStore(Path(self._tmp.name) / "v135.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p-sh", "name": "上海项目"})
        self.client.post("/api/projects", json={"id": "p-gz", "name": "广州项目"})
        app_module.auth = AuthManager(jwt_secret=SECRET, jwt_audience="pitsentinel")

    def tearDown(self):
        app_module.auth = self._old_auth
        app_module.API_KEY = self._old_key
        self._tmp.cleanup()

    def _h(self, projects: dict[str, str], role: str = "viewer", sub: str = "alice") -> dict[str, str]:
        payload = {"sub": sub, "aud": "pitsentinel", "exp": int(time.time()) + 600,
                   "role": role, "projects": projects}
        return {"Authorization": f"Bearer {jwt.encode(payload, SECRET, algorithm='HS256')}"}

    def _alert(self, pid: str, key: str) -> str:
        [alert] = app_module.store.upsert_events("CAM-1", time.time(), [{
            "rule": "sensor", "severity": "high", "title": key, "detail": "d", "suggestion": "s",
            "confidence": 0.9, "dedupe_key": key, "evidence": {},
        }], project_id=pid)
        return alert["id"]

    def test_modularization_v135_boundaries(self):
        app_src = Path("app.py").read_text(encoding="utf-8")
        self.assertLess(len(app_src.splitlines()), 1450, "app.py 应继续收敛为装配层")
        for name in ("build_alert_router", "build_agent_router"):
            self.assertIn(name, app_src)
        for decorator in ('@app.get("/api/alerts")', '@app.post("/api/work-orders")',
                          '@app.get("/api/work-orders")', '@app.get("/api/agent/status")'):
            self.assertNotIn(decorator, app_src)
        self.assertTrue(Path("pitsentinel/alert_api.py").is_file())
        self.assertTrue(Path("pitsentinel/agent_api.py").is_file())
        alert_src = Path("pitsentinel/alert_api.py").read_text(encoding="utf-8")
        self.assertIn("def build_alert_router", alert_src)
        self.assertIn("def _alert_rows", alert_src, "告警列表与 CSV 导出应复用统一过滤逻辑")

    def test_extracted_alert_and_workorder_routes_keep_isolation(self):
        a_sh = self._alert("p-sh", "sh-alert")
        a_gz = self._alert("p-gz", "gz-alert")
        H = self._h({"p-sh": "operator"})
        # 列表与详情：只能看到 p-sh
        ids = {a["id"] for a in self.client.get("/api/alerts", headers=H).json()["items"]}
        self.assertIn(a_sh, ids)
        self.assertNotIn(a_gz, ids)
        self.assertEqual(self.client.get(f"/api/alerts/{a_gz}", headers=H).status_code, 403)
        self.assertEqual(self.client.get(f"/api/alerts/{a_gz}/evidence", headers=H).status_code, 403)
        self.assertEqual(self.client.get(f"/api/alerts/{a_gz}/clips", headers=H).status_code, 403)
        self.assertEqual(self.client.post(f"/api/alerts/{a_gz}/transition", json={"action": "confirm"}, headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/alerts?project_id=p-gz", headers=H).status_code, 403)
        # 跨项目工单写入被拒；本项目告警转工单成功，重复调用幂等
        self.assertEqual(self.client.post(f"/api/work-orders/from-alert/{a_gz}", headers=H).status_code, 403)
        r1 = self.client.post(f"/api/work-orders/from-alert/{a_sh}", headers=H)
        self.assertEqual(r1.status_code, 200, r1.text)
        order_id = r1.json()["item"]["id"]
        self.assertFalse(r1.json()["existing"])
        r2 = self.client.post(f"/api/work-orders/from-alert/{a_sh}", headers=H)
        self.assertTrue(r2.json()["existing"])
        self.assertEqual(r2.json()["item"]["id"], order_id)
        # 本项目流转与工单更新/复核成功；跨项目修改被拒
        self.assertEqual(self.client.post(f"/api/alerts/{a_sh}/transition", json={"action": "confirm"}, headers=H).status_code, 200)
        self.assertEqual(self.client.patch(f"/api/work-orders/{order_id}", json={"status": "in_progress"}, headers=H).status_code, 200)
        self.assertEqual(self.client.post(f"/api/work-orders/{order_id}/verify", json={"verified_by": "李工", "notes": "已整改"}, headers=H).status_code, 200)
        self.assertEqual(self.client.patch(f"/api/work-orders/{order_id}", json={"project_id": "p-gz"}, headers=H).status_code, 403)

    def test_extracted_agent_routes_respond(self):
        r = self.client.get("/api/agent/status")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("enabled", r.json() or {})
        r = self.client.get("/api/agent/tasks?limit=5")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("tasks", r.json())
        r = self.client.post("/api/agent/tasks", json={"prompt": "检查基坑风险", "mode": "plan"},
                             headers=self._h({"p-sh": "operator"}))
        self.assertIn(r.status_code, (200, 403))
        if r.status_code == 200:
            self.assertIn("task", r.json())


if __name__ == "__main__":
    unittest.main()
