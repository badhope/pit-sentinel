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
            self.assertEqual(st.schema_version(), "0009_v129_project_members_camera_project")
            rows = st.conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
            self.assertGreaterEqual(len(rows), 3)



    def test_camera_registry_crud(self):
        import os
        import tempfile
        from pitsentinel.store import AlertStore
        with tempfile.TemporaryDirectory() as d:
            st = AlertStore(os.path.join(d, "m.db"))
            c = st.save_camera("CAM-09", name="东侧通道", source_type="rtsp", source_uri="rtsp://x", is_active=True,
                               environment={"stage": "earthwork"})
            self.assertTrue(c["is_active"])
            self.assertEqual(c["environment"]["stage"], "earthwork")
            self.assertEqual(st.get_camera_config("CAM-09")["name"], "东侧通道")
            self.assertEqual(len(st.list_camera_configs()), 1)
            self.assertFalse(st.set_camera_active("CAM-09", False)["is_active"])
            self.assertTrue(st.delete_camera_config("CAM-09"))
            self.assertIsNone(st.get_camera_config("CAM-09"))




class AlertDiffUpdateTests(unittest.TestCase):
    def test_identical_upsert_keeps_updated_at_and_change_updates(self):
        import os
        import tempfile
        import time as _time
        from pitsentinel.store import AlertStore
        with tempfile.TemporaryDirectory() as d:
            st = AlertStore(os.path.join(d, "m.db"))
            ev = {"dedupe_key": "dk1", "rule": "R1", "severity": "high", "title": "t", "detail": "d",
                  "suggestion": "s", "confidence": 0.9, "evidence": {"x": 1}}
            [a1] = st.upsert_events("CAM-01", 1.0, [ev])
            _time.sleep(0.01)
            [a2] = st.upsert_events("CAM-01", 2.0, [ev])
            self.assertEqual(a1["updated_at"], a2["updated_at"])
            _time.sleep(0.01)
            ev2 = {**ev, "severity": "medium"}
            [a3] = st.upsert_events("CAM-01", 3.0, [ev2])
            self.assertGreater(a3["updated_at"], a1["updated_at"])
            self.assertEqual(a3["severity"], "medium")


if __name__ == "__main__":
    unittest.main()
