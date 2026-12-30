import os
import unittest
from pathlib import Path
from unittest import mock

from pitsentinel.config import CoreSettings


class CoreSettingsTests(unittest.TestCase):
    def test_env_override_and_origin_parsing(self):
        with mock.patch.dict(os.environ, {
            "PITSENTINEL_CORS_ORIGINS": "https://a.example, https://b.example",
            "PITSENTINEL_EVIDENCE_MIN_INTERVAL_S": "5",
            "PITSENTINEL_PRODUCTION": "true",
            "PITSENTINEL_ALLOW_OPEN_AUTH": "false",
        }, clear=False):
            s = CoreSettings()
            self.assertEqual(s.cors_origin_list, ["https://a.example", "https://b.example"])
            self.assertEqual(s.evidence_min_interval_s, 5.0)
            self.assertTrue(s.production)
            self.assertFalse(s.allow_open_auth)
            warnings = s.security_warnings(open_auth_active=True)
            self.assertEqual(len(warnings), 1)

    def test_production_startup_security_errors(self):
        with mock.patch.dict(os.environ, {
            "PITSENTINEL_PRODUCTION": "true",
            "PITSENTINEL_CORS_ORIGINS": "*",
            "PITSENTINEL_JWT_SECRET": "short",
        }, clear=False):
            s = CoreSettings()
            errors = s.startup_security_errors(open_auth_active=True)
            self.assertTrue(any("匿名管理员" in e for e in errors))
            self.assertTrue(any("CORS" in e for e in errors))
            self.assertTrue(any("JWT_SECRET" in e for e in errors))

    def test_production_startup_allows_hardened_config(self):
        with mock.patch.dict(os.environ, {
            "PITSENTINEL_PRODUCTION": "true",
            "PITSENTINEL_CORS_ORIGINS": "https://pit.example",
            "PITSENTINEL_JWT_SECRET": "k" * 40,
            "PITSENTINEL_ALLOW_OPEN_AUTH": "false",
        }, clear=False):
            s = CoreSettings()
            self.assertEqual(s.startup_security_errors(open_auth_active=False), [])

    def test_development_startup_never_blocks(self):
        with mock.patch.dict(os.environ, {"PITSENTINEL_PRODUCTION": "false"}, clear=False):
            s = CoreSettings()
            self.assertEqual(s.startup_security_errors(open_auth_active=True, auth_error="x"), [])

    def test_app_startup_blocks_insecure_production(self):
        import asyncio

        import app as app_module

        with mock.patch.object(app_module.CORE_SETTINGS, "production", True), \
                mock.patch.object(app_module.auth, "status", return_value={"mode": "open", "error": ""}):
            with self.assertRaises(RuntimeError) as cm:
                asyncio.run(app_module._startup_tasks())
        self.assertIn("生产模式安全配置检查未通过", str(cm.exception))
        self.assertIn("匿名管理员", str(cm.exception))

    def test_resolve_relative_path(self):
        s = CoreSettings()
        p = s.resolve("data/x.db", Path("/tmp/base"))
        self.assertEqual(p, "/tmp/base/data/x.db")
        self.assertEqual(s.resolve("/abs/x.db", Path("/tmp/base")), "/abs/x.db")


if __name__ == "__main__":
    unittest.main()
