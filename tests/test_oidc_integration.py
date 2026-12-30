"""R-11 真实 OIDC RS256 全链路：本地 OIDC discovery + JWKS HTTP + AuthManager + FastAPI 权限映射。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from pitsentinel.auth import AuthManager
from tools.oidc_local_idp import LocalOidcProvider


class OidcIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.idp = LocalOidcProvider(audience="pitsentinel").start()

    @classmethod
    def tearDownClass(cls):
        cls.idp.stop()

    def _auth(self):
        return AuthManager(
            rbac_keys={}, jwt_secret="",
            oidc_issuer=self.idp.issuer, oidc_audience="pitsentinel",
        )

    def test_discovery_and_jwks_verify_rs256_roles(self):
        auth = self._auth()
        token = self.idp.issue_token("alice", "admin")
        ctx = auth.authenticate_token(token)
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx["mode"], "oidc")
        self.assertEqual(ctx["subject"], "alice")
        self.assertEqual(ctx["role"], "admin")
        self.assertIn("config.edit", ctx["permissions"])
        viewer = self.idp.issue_token("bob", "viewer")
        vctx = auth.authenticate_token(viewer)
        self.assertEqual(vctx["role"], "viewer")
        self.assertNotIn("write", vctx["permissions"])

    def test_invalid_audience_issuer_and_tamper_rejected(self):
        auth = self._auth()
        self.assertIsNone(auth.authenticate_token(self.idp.issue_token("a", "admin", audience="other")))
        self.assertIsNone(auth.authenticate_token(self.idp.issue_token("a", "admin", issuer="http://evil.invalid")))
        good = self.idp.issue_token("a", "admin")
        bad = good[:-3] + ("abc" if not good.endswith("abc") else "xyz")
        self.assertIsNone(auth.authenticate_token(bad))

    def test_fastapi_write_requires_oidc_role(self):
        import app as app_module
        from pitsentinel.store import AlertStore

        tmp = tempfile.TemporaryDirectory()
        old_store, old_auth = app_module.store, app_module.auth
        try:
            app_module.store = AlertStore(Path(tmp.name) / "oidc.db")
            app_module.auth = self._auth()
            client = TestClient(app_module.app)
            r_anon = client.post("/api/demo/run/cross")
            self.assertEqual(r_anon.status_code, 401)
            viewer = self.idp.issue_token("viewer1", "viewer")
            r_viewer = client.post("/api/demo/run/cross", headers={"Authorization": f"Bearer {viewer}"})
            self.assertEqual(r_viewer.status_code, 403)
            admin = self.idp.issue_token("admin1", "admin")
            r_admin = client.post("/api/demo/run/cross", headers={"Authorization": f"Bearer {admin}"})
            self.assertEqual(r_admin.status_code, 200)
            # 只读接口匿名仍可访问（viewer 权限）
            self.assertEqual(client.get("/api/health").status_code, 200)
        finally:
            app_module.store, app_module.auth = old_store, old_auth
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
