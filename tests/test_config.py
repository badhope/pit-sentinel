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

    def test_resolve_relative_path(self):
        s = CoreSettings()
        p = s.resolve("data/x.db", Path("/tmp/base"))
        self.assertEqual(p, "/tmp/base/data/x.db")
        self.assertEqual(s.resolve("/abs/x.db", Path("/tmp/base")), "/abs/x.db")


if __name__ == "__main__":
    unittest.main()
