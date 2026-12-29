import tempfile
import unittest
from pathlib import Path

from pitsentinel.store import AlertStore


class StorageHardeningTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = AlertStore(Path(self._tmp.name) / "storage.db")

    def tearDown(self):
        self.store.conn.close()
        self._tmp.cleanup()

    def test_wal_mode_enabled(self):
        mode = self.store.conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(str(mode).lower(), "wal")
        busy = self.store.conn.execute("PRAGMA busy_timeout").fetchone()[0]
        self.assertGreaterEqual(int(busy), 5000)

    def test_alerts_dedupe_and_time_indexes_exist(self):
        names = {
            row[0]
            for row in self.store.conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='alerts'"
            ).fetchall()
        }
        self.assertIn("idx_alerts_dedupe", names)
        self.assertIn("idx_alerts_status_created", names)
        self.assertIn("idx_alerts_created", names)
        self.assertIn("idx_alerts_domain", names)

    def test_latest_evidence_returns_most_recent(self):
        self.store.upsert_events("CAM-01", 1.0, [{
            "rule": "cross", "severity": "high", "title": "t", "detail": "d", "suggestion": "s",
            "confidence": 0.9, "dedupe_key": "CAM-01:cross:A:B", "evidence": {"distance_m": 3.2},
        }])
        alert = self.store.list_alerts()[0]
        self.assertIsNone(self.store.latest_evidence(alert["id"]))
        self.store.add_evidence(alert["id"], "frame", {"evidence": {"v": 1}}, ts=10.0)
        self.store.add_evidence(alert["id"], "frame", {"evidence": {"v": 2}}, ts=11.0)
        latest = self.store.latest_evidence(alert["id"])
        self.assertEqual(latest["payload"]["evidence"]["v"], 2)
        self.assertEqual(latest["ts"], 11.0)



    def test_schema_migration_ledger(self):
        import os
        import tempfile
        from pitsentinel.store import AlertStore
        with tempfile.TemporaryDirectory() as d:
            st = AlertStore(os.path.join(d, "m.db"))
            self.assertEqual(st.schema_version(), "0003_v19_parity")
            rows = st.conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
            self.assertGreaterEqual(len(rows), 3)


if __name__ == "__main__":
    unittest.main()
