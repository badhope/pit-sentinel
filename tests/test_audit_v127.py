"""v1.27.0 审计回归：多项目统计隔离、写接口鉴权与工作订单统计。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.auth import AuthManager
from pitsentinel.store import AlertStore


class AuditV127Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        app_module.store = AlertStore(Path(self._tmp.name) / "audit.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        app_module.auth = self._old_auth
        self._tmp.cleanup()

    def test_mutation_endpoints_require_auth_when_configured(self):
        app_module.auth = AuthManager(rbac_keys={
            "admin-key": {"role": "admin", "subject": "admin"},
            "viewer-key": {"role": "viewer", "subject": "viewer"},
        })
        c = TestClient(app_module.app)
        body = {"id": "p-a", "name": "鉴权项目"}
        self.assertEqual(c.post("/api/projects", json=body).status_code, 401)
        self.assertEqual(c.post("/api/projects", json=body, headers={"X-API-Key": "viewer-key"}).status_code, 403)
        self.assertEqual(c.post("/api/projects", json=body, headers={"X-API-Key": "admin-key"}).status_code, 200)
        # 绑定、IFC 导入、国标心跳、工单、保留清理均要求写权限
        self.assertEqual(c.put("/api/bim/bindings/X", json={}).status_code, 401)
        self.assertEqual(c.post("/api/bim/ifc/import", json={"filename": "x.ifc", "content": "x"}).status_code, 401)
        hb = "/api/gb28181/channels/34020000001320000001/heartbeat"
        self.assertEqual(c.post(hb).status_code, 401)
        self.assertEqual(c.post("/api/admin/retention/cleanup", json={"dry_run": True}).status_code, 401)
        self.assertEqual(c.post("/api/admin/retention/cleanup", json={"dry_run": True},
                                headers={"X-API-Key": "viewer-key"}).status_code, 403)
        self.assertEqual(c.post("/api/admin/retention/cleanup", json={"dry_run": True},
                                headers={"X-API-Key": "admin-key"}).status_code, 200)

    def test_project_stats_and_work_order_stats_isolated(self):
        self.client.post("/api/projects", json={"id": "p-sh", "name": "上海项目"})
        self.client.post("/api/demo/run/intrusion")
        self.client.post("/api/demo/run/surcharge?project_id=p-sh")
        self.client.post("/api/work-orders", json={"title": "默认工单"})
        self.client.post("/api/work-orders", json={"title": "项目工单", "project_id": "p-sh"})
        d = self.client.get("/api/dashboard").json()
        self.assertEqual(d["stats"]["total"], len(d["alerts"]))
        self.assertEqual(d["work_orders"]["total"], 1)
        self.assertEqual(d["work_orders"]["open"], 1)
        sh = self.client.get("/api/dashboard?project_id=p-sh").json()
        self.assertEqual(sh["stats"]["total"], len(sh["alerts"]))
        self.assertEqual(sh["work_orders"]["total"], 1)
        wo = self.client.get("/api/work-orders?project_id=p-sh").json()
        self.assertEqual(len(wo["items"]), 1)
        self.assertEqual(wo["stats"]["total"], 1)
        wo_def = self.client.get("/api/work-orders").json()
        self.assertEqual(len(wo_def["items"]), 1)
        self.assertEqual(wo_def["stats"]["total"], 1)
        self.assertEqual(self.client.get("/api/work-orders?project_id=nope").status_code, 404)


if __name__ == "__main__":
    unittest.main()
