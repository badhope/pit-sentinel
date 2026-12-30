"""v1.29.0：项目成员权限（R-26）与摄像头项目归属（R-30）测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.auth import AuthManager
from pitsentinel.store import AlertStore

ADMIN = {"X-API-Key": "tok-admin"}
OP = {"X-API-Key": "tok-op"}
VIEW = {"X-API-Key": "tok-view"}


class EngineeringV129Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v129.db")
        app_module.LATEST = None
        self._old_auth = app_module.auth
        app_module.auth = AuthManager(rbac_keys={
            "tok-admin": {"subject": "admin1", "role": "admin"},
            "tok-op": {"subject": "op1", "role": "operator"},
            "tok-view": {"subject": "view1", "role": "viewer"},
        })
        self.client = TestClient(app_module.app)
        r = self.client.post("/api/projects", json={"id": "psec", "name": "保密项目"}, headers=ADMIN)
        self.assertEqual(r.status_code, 200, r.text)

    def tearDown(self):
        app_module.auth = self._old_auth
        self._tmp.cleanup()

    def test_project_membership_enforced_for_reads_and_writes(self):
        # 未登录仅可看到默认项目；非成员读该项目 403
        self.assertEqual([p["id"] for p in self.client.get("/api/projects").json()["items"]], ["default"])
        self.assertEqual([p["id"] for p in self.client.get("/api/projects", headers=OP).json()["items"]], ["default"])
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec").status_code, 401)
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec", headers=OP).status_code, 403)
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec", headers=ADMIN).status_code, 200)
        self.assertEqual(self.client.post("/api/demo/run/surcharge?project_id=psec", headers=ADMIN).status_code, 200)
        sec_alert = self.client.get("/api/alerts?project_id=psec", headers=ADMIN).json()["items"][0]
        self.assertEqual(self.client.get(f"/api/alerts/{sec_alert['id']}", headers=OP).status_code, 403)
        self.assertEqual(self.client.get(f"/api/alerts/{sec_alert['id']}/evidence", headers=OP).status_code, 403)
        self.assertEqual(self.client.post(f"/api/alerts/{sec_alert['id']}/transition", json={"action": "confirm"}, headers=OP).status_code, 403)
        # 非管理员不能建项目 / 不能加成员
        self.assertEqual(self.client.post("/api/projects", json={"id": "x1", "name": "x"}, headers=OP).status_code, 403)
        self.assertEqual(self.client.post("/api/projects/psec/members", json={"subject": "op1", "role": "operator"}, headers=OP).status_code, 403)
        # 管理员加成员（operator / viewer）
        r = self.client.post("/api/projects/psec/members", json={"subject": "op1", "role": "operator"}, headers=ADMIN)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.post("/api/projects/psec/members", json={"subject": "view1", "role": "viewer"}, headers=ADMIN).status_code, 200)
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec", headers=OP).status_code, 200)
        self.assertIn("psec", [p["id"] for p in self.client.get("/api/projects", headers=OP).json()["items"]])
        # 成员可读，但 viewer 项目角色不能写；operator 可写
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec", headers=VIEW).status_code, 200)
        self.assertEqual(self.client.post("/api/demo/run/surcharge?project_id=psec", headers=VIEW).status_code, 403)
        self.assertEqual(self.client.post("/api/work-orders", json={"title": "x", "project_id": "psec"}, headers=VIEW).status_code, 403)
        self.assertEqual(self.client.post("/api/work-orders", json={"title": "x", "project_id": "psec"}, headers=OP).status_code, 200)
        self.assertEqual(self.client.get("/api/work-orders?project_id=psec", headers=OP).json()["stats"]["open"], 1)
        # 移除成员后立即失去访问
        r = self.client.delete("/api/projects/psec/members/op1", headers=ADMIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/dashboard?project_id=psec", headers=OP).status_code, 403)
        self.assertEqual(self.client.get("/api/projects/psec/members", headers=OP).status_code, 403)

    def test_camera_project_assignment_and_filter(self):
        app_module.store.save_camera("cam-p", "项目A摄像头", "file", "/tmp/a.mp4", project_id="psec")
        app_module.store.save_camera("cam-d", "默认摄像头", "file", "/tmp/d.mp4", project_id="default")
        self.assertEqual(self.client.get("/api/cameras?project_id=psec").status_code, 401)
        self.assertEqual(self.client.get("/api/cameras?project_id=psec", headers=OP).status_code, 403)
        a = self.client.get("/api/cameras?project_id=psec", headers=ADMIN).json()
        self.assertEqual([c["camera_id"] for c in a["items"]], ["cam-p"])
        self.assertEqual(a["items"][0]["project_id"], "psec")
        d = self.client.get("/api/cameras", headers=ADMIN).json()
        self.assertEqual({c["camera_id"] for c in d["items"]}, {"cam-p", "cam-d"})
        self.assertEqual({c["camera_id"] for c in self.client.get("/api/cameras?project_id=default", headers=ADMIN).json()["items"]}, {"cam-d"})
        # 非成员不能把默认摄像头挪进 psec
        self.assertEqual(self.client.put("/api/cameras/cam-d", json={"project_id": "psec"}, headers=OP).status_code, 403)
        r = self.client.put("/api/cameras/cam-d", json={"project_id": "psec"}, headers=ADMIN)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["camera"]["project_id"], "psec")


if __name__ == "__main__":
    unittest.main()
