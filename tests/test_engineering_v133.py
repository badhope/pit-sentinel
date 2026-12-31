"""v1.33.0 鉴权与模块化回归：项目角色不提权、跨项目资源隔离、模块拆分。"""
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

SECRET = "v133-test-secret-0123456789abcdef"


class EngineeringV133Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        self._old_key = app_module.API_KEY
        app_module.API_KEY = ""
        app_module.store = AlertStore(Path(self._tmp.name) / "v133.db")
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

    def _admin(self) -> dict[str, str]:
        return self._h({}, role="admin", sub="root")

    def _alert(self, pid: str, key: str) -> str:
        [alert] = app_module.store.upsert_events("CAM-1", time.time(), [{
            "rule": "sensor", "severity": "high", "title": key, "detail": "d", "suggestion": "s",
            "confidence": 0.9, "dedupe_key": key, "evidence": {},
        }], project_id=pid)
        return alert["id"]

    def test_project_role_cannot_escalate_to_global_or_default_writes(self):
        H = self._h({"p-sh": "operator"})
        # 全局对象与未开放接口拒绝项目角色提权
        self.assertEqual(self.client.post("/api/projects", json={"id": "p-x", "name": "x"}, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/cameras/restore", headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/frames", json={"camera_id": "C1", "timestamp": time.time()}, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/evaluation/detections", json={"predictions": [], "targets": []}, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/evaluation/detections", json={"predictions": [], "targets": []}).status_code, 401)
        # 默认共享项目可读但不可被“仅项目角色”写
        self.assertEqual(self.client.post("/api/personnel", json={"name": "默认人员"}, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/work-orders", json={"title": "默认工单"}, headers=H).status_code, 403)
        # 授权项目内可写，未授权项目拒绝
        r = self.client.post("/api/personnel", json={"name": "上海人员", "project_id": "p-sh"}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.client.post("/api/personnel", json={"name": "广州人员", "project_id": "p-gz"}, headers=H).status_code, 403)
        r = self.client.post("/api/work-orders", json={"title": "上海工单", "project_id": "p-sh"}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        # admin 仍可做全局写入
        self.assertEqual(self.client.post("/api/evaluation/detections", json={"predictions": [], "targets": []}, headers=self._admin()).status_code, 200)

    def test_wildcard_claim_does_not_override_specific_operator(self):
        H = self._h({"*": "viewer", "p-sh": "operator"})
        r = self.client.post("/api/work-orders", json={"title": "显式项目角色优先", "project_id": "p-sh"}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        # 未显式授权项目继承通配 viewer，只读
        self.assertEqual(self.client.post("/api/work-orders", json={"title": "只读", "project_id": "p-gz"}, headers=H).status_code, 403)

    def test_cross_project_alert_camera_and_archive_isolation(self):
        a_sh = self._alert("p-sh", "v133:sh")
        a_gz = self._alert("p-gz", "v133:gz")
        app_module.store.save_camera("cam-sh", name="上海", project_id="p-sh")
        app_module.store.save_camera("cam-gz", name="广州", project_id="p-gz")
        H = self._h({"p-sh": "operator"})
        # 告警列表不因省略 project_id 而泄漏其他项目
        ids = {a["id"] for a in self.client.get("/api/alerts", headers=H).json()["items"]}
        self.assertIn(a_sh, ids)
        self.assertNotIn(a_gz, ids)
        self.assertEqual(self.client.get("/api/alerts?project_id=p-gz", headers=H).status_code, 403)
        self.assertEqual(self.client.get(f"/api/alerts/{a_gz}/clips", headers=H).status_code, 403)
        self.assertEqual(self.client.post(f"/api/alerts/{a_gz}/evidence/archive", json={}, headers=H).status_code, 403)
        self.assertEqual(self.client.post(f"/api/alerts/{a_gz}/clips/archive", json={}, headers=H).status_code, 403)
        # 摄像头列表与流接口按项目隔离
        cams = {c["camera_id"] for c in self.client.get("/api/cameras", headers=H).json()["items"]}
        self.assertIn("cam-sh", cams)
        self.assertNotIn("cam-gz", cams)
        self.assertEqual(self.client.get("/api/cameras/cam-gz/clips", headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/cameras/cam-gz/snapshot", headers=H).status_code, 403)
        # 审计/证据归档未传 project_id 时过滤
        app_module.store.audit("gz-actor", "v133.gz", "x", "1", {"project_id": "p-gz"})
        audits = self.client.get("/api/audit", headers=H).json()["items"]
        self.assertFalse(any(a.get("resource_id") == "1" for a in audits))

    def test_cross_project_hse_reads_and_bim_writes_blocked(self):
        p_sh = app_module.store.create_personnel("p-sh", "上海张三")
        p_gz = app_module.store.create_personnel("p-gz", "广州李四")
        app_module.store.add_certificate(p_gz["id"], "special", "T-1", expires_at=time.time() + 86400)
        i_sh = app_module.store.create_inspection("p-sh", "上海巡检", items=[{"criterion": "临边防护", "result": "pass"}])
        i_gz = app_module.store.create_inspection("p-gz", "广州巡检", items=[{"criterion": "临边防护", "result": "fail"}])
        app_module.store.set_bim_binding("comp-gz", project_id="p-gz")
        H = self._h({"p-sh": "operator"})
        people = {p["id"] for p in self.client.get("/api/personnel", headers=H).json()["items"]}
        self.assertIn(p_sh["id"], people)
        self.assertNotIn(p_gz["id"], people)
        self.assertEqual(self.client.get(f"/api/personnel/{p_gz['id']}/certificates", headers=H).status_code, 403)
        self.assertEqual(self.client.get(f"/api/personnel/{p_gz['id']}/training", headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/inspections", headers=H).json()["items"][0]["id"], i_sh["id"])
        self.assertEqual(self.client.get(f"/api/inspections/{i_gz['id']}", headers=H).status_code, 403)
        self.assertEqual(self.client.get(f"/api/inspections/{i_sh['id']}", headers=H).status_code, 200)
        self.assertEqual(self.client.get("/api/certificates/expiring?days=30", headers=H).json()["items"], [])
        self.assertEqual(self.client.get("/api/reminders?project_id=p-gz", headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/reminders/dispatch", json={"project_id": "p-gz"}, headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/reminders/dispatch", json={"project_id": "p-sh", "dry_run": True}, headers=H).status_code, 200)
        # BIM 绑定写：广州拒绝，上海通过鉴权（构件不存在返回 404 而非 403）
        self.assertEqual(self.client.put("/api/bim/bindings/comp-gz?project_id=p-gz", json={}, headers=H).status_code, 403)
        self.assertEqual(self.client.delete("/api/bim/bindings/comp-gz?project_id=p-gz", headers=H).status_code, 403)
        self.assertEqual(self.client.put("/api/bim/bindings/comp-x?project_id=p-sh", json={}, headers=H).status_code, 404)

    def test_modularization_boundaries(self):
        self.assertTrue(Path("pitsentinel/access.py").is_file())
        self.assertTrue(Path("pitsentinel/hse_api.py").is_file())
        self.assertTrue(Path("pitsentinel/api_models.py").is_file())
        app_src = Path("app.py").read_text(encoding="utf-8")
        self.assertLess(len(app_src.splitlines()), 2500, "app.py 应保持装配层体量")
        self.assertIn("build_hse_router", app_src)


if __name__ == "__main__":
    unittest.main()
