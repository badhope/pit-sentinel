"""R-12 多 worker 状态外置后端测试（SQLite 共享 / Memory 默认）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pitsentinel.state_backend import MemoryStateBackend, SqliteStateBackend, make_state_backend


class StateBackendTests(unittest.TestCase):
    def test_memory_backend_basics(self):
        b = MemoryStateBackend()
        self.assertIsNone(b.get_latest())
        b.set_latest({"scenario": "rain", "risk_score": 98})
        self.assertEqual(b.get_latest()["scenario"], "rain")
        self.assertEqual(b.bump_version(), 1)
        self.assertEqual(b.bump_version(), 2)
        self.assertEqual(b.get_version(), 2)
        b.set_latest(None)
        self.assertIsNone(b.get_latest())

    def test_sqlite_backend_shared_between_instances(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            db = Path(tmp.name) / "shared.db"
            a = SqliteStateBackend(db)
            b = SqliteStateBackend(db)
            self.assertIsNone(a.get_latest())
            a.set_latest({"scenario": "cross", "camera": "CAM-01", "risk": 73, "note": "中文"})
            self.assertEqual(b.get_latest()["scenario"], "cross")
            self.assertEqual(b.get_latest()["note"], "中文")
            self.assertEqual(b.bump_version(), 1)
            self.assertEqual(a.bump_version(), 2)
            self.assertEqual(a.get_version(), 2)
            self.assertEqual(b.get_version(), 2)
            b.set_latest(None)
            self.assertIsNone(a.get_latest())
        finally:
            tmp.cleanup()

    def test_make_state_backend_selection_and_invalid(self):
        self.assertEqual(make_state_backend("memory").kind, "memory")
        tmp = tempfile.TemporaryDirectory()
        try:
            b = make_state_backend("sqlite", Path(tmp.name) / "x.db")
            self.assertEqual(b.kind, "sqlite")
            self.assertEqual(b.status()["kind"], "sqlite")
        finally:
            tmp.cleanup()
        with self.assertRaises(ValueError):
            make_state_backend("unknown")


if __name__ == "__main__":
    unittest.main()
