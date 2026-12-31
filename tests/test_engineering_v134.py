"""v1.34.0 模块化回归：摄像头与项目/BIM/国标路由抽离后保持鉴权与项目隔离。"""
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

SECRET = "v134-test-secret-0123456789abcdef"


class EngineeringV134Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        self._old_key = app_module.API_KEY
        app_module.API_KEY = ""
        app_module.store = AlertStore(Path(self._tmp.name) / "v134.db")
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

    def test_modularization_v134_boundaries(self):
        app_src = Path("app.py").read_text(encoding="utf-8")
        self.assertLess(len(app_src.splitlines()), 1900, "app.py 应继续收敛为装配层")
        self.assertIn("build_camera_router", app_src)
        self.assertIn("build_asset_project_router", app_src)
        self.assertNotIn('@app.get("/api/bim/components")', app_src)
        self.assertNotIn('@app.get("/api/projects")', app_src)
        self.assertNotIn('@app.post("/api/cameras/start")', app_src)
        self.assertTrue(Path("pitsentinel/camera_api.py").is_file())
        self.assertTrue(Path("pitsentinel/asset_project_api.py").is_file())
        self.assertNotIn("accessible_exists", Path("pitsentinel/access.py").read_text(encoding="utf-8"))

    def test_extracted_camera_routes_keep_isolation(self):
        app_module.store.save_camera("cam-sh", name="上海", project_id="p-sh")
        app_module.store.save_camera("cam-gz", name="广州", project_id="p-gz")
        H = self._h({"p-sh": "operator"})
        cams = {c["camera_id"] for c in self.client.get("/api/cameras", headers=H).json()["items"]}
        self.assertIn("cam-sh", cams)
        self.assertNotIn("cam-gz", cams)
        self.assertEqual(self.client.post("/api/cameras/cam-gz/stop", headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/cameras/cam-gz/probe", headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/cameras/cam-gz/start", headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/cameras/cam-gz/clips", headers=H).status_code, 403)

    def test_extracted_project_bim_gb_routes_keep_isolation(self):
        app_module.store.upsert_gb28181_channel("34020000001320000001", "34020000001320000001", name="广州国标", project_id="p-gz")
        H = self._h({"p-sh": "operator"})
        ids = {p["id"] for p in self.client.get("/api/projects", headers=H).json()["items"]}
        self.assertIn("p-sh", ids)
        self.assertNotIn("p-gz", ids)
        self.assertEqual(self.client.post("/api/projects", json={"id": "p-x", "name": "x"}, headers=H).status_code, 403)
        self.assertEqual(self.client.put("/api/projects/p-gz/retention", json={}, headers=H).status_code, 403)
        self.assertEqual(self.client.put("/api/projects/p-sh/retention", json={}, headers=H).status_code, 200)
        self.assertEqual(self.client.delete("/api/gb28181/channels/34020000001320000001", headers=H).status_code, 403)
        self.assertEqual(self.client.post("/api/bim/ifc/import", json={"project_id": "p-gz", "content": "ISO-10303-21;"}, headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/bim/ifc/imports?project_id=p-gz", headers=H).status_code, 403)
        self.assertEqual(self.client.get("/api/bim/ifc/imports?project_id=p-sh", headers=H).status_code, 200)


if __name__ == "__main__":
    unittest.main()
