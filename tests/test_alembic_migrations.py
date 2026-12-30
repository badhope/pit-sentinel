import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AlembicMigrationTests(unittest.TestCase):
    def test_alembic_upgrade_head_creates_schema(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "alembic_test.db")
            env = {**os.environ, "PITSENTINEL_DB": db}
            r = subprocess.run(
                [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), "upgrade", "head"],
                cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(r.returncode, 0, r.stderr[-1000:])
            conn = sqlite3.connect(db)
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for name in ("alerts", "cameras", "sensor_readings", "evaluation_cases", "alembic_version"):
                self.assertIn(name, tables)
            ver = conn.execute("SELECT version_num FROM alembic_version").fetchone()[0]
            self.assertEqual(ver, "0001_initial")
            conn.close()
            # Alembic 迁移后的数据库可被 AlertStore 正常打开并继续记录迁移台账
            from pitsentinel.store import AlertStore
            st = AlertStore(db)
            self.assertEqual(st.schema_version(), "0009_v129_project_members_camera_project")
            st.save_camera("CAM-ALEMBIC", name="迁移测试", source_type="file", source_uri="x.mp4")
            self.assertIsNotNone(st.get_camera_config("CAM-ALEMBIC"))


if __name__ == "__main__":
    unittest.main()
