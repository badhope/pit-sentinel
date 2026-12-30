"""R-23 现场试点数据验收流水线与项目级监测读数测试。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pitsentinel.store import AlertStore
from tools.pilot_acceptance import run_pilot

ROOT = Path(__file__).resolve().parents[1]


class PilotAcceptanceTests(unittest.TestCase):
    def test_sample_pilot_package_passes_and_writes_reports(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "pilot.db"
            result = run_pilot(ROOT / "samples" / "pilot", out_dir=d, db_path=db)
            self.assertEqual(result["status"], "passed", result["checks"])
            self.assertTrue(all(c["ok"] for c in result["checks"]))
            by_name = {c["name"]: c["detail"] for c in result["checks"]}
            self.assertIn("3 个构件", by_name["ifc"])
            self.assertIn("接收 12 条", by_name["sensors"])
            self.assertIn("登记 2 路", by_name["gb28181"])
            self.assertIn("4 个测点", by_name["sensors_query"])
            md = (Path(d) / "FIELD_PILOT_REPORT.md").read_text(encoding="utf-8")
            self.assertIn("总体结论：**通过**", md)
            self.assertIn("不替代有资质单位", md)
            data = json.loads(Path(d, "FIELD_PILOT_REPORT.json").read_text(encoding="utf-8"))
            self.assertEqual(data["project_id"], "pilot-demo")
            self.assertEqual(len(data["sensor_points"]), 4)

    def test_bad_sensor_row_fails_report_without_crash(self):
        with tempfile.TemporaryDirectory() as d:
            pdir = Path(d) / "pilot"
            pdir.mkdir()
            (pdir / "pilot.json").write_text(json.dumps({"project": {"id": "p-bad", "name": "坏数据"}, "sensors_csv": "s.csv"}), encoding="utf-8")
            (pdir / "s.csv").write_text("timestamp,sensor_id,kind,value,unit\nbad-ts,ZL-03,axial_force,3800,kN\n", encoding="utf-8")
            res = run_pilot(pdir, out_dir=d)
            self.assertEqual(res["status"], "failed")
            sensors = next(c for c in res["checks"] if c["name"] == "sensors")
            self.assertFalse(sensors["ok"])
            self.assertIn("拒绝 1 条", sensors["detail"])
            self.assertTrue((Path(d) / "FIELD_PILOT_REPORT.md").exists())

    def test_sensor_readings_isolated_by_project(self):
        with tempfile.TemporaryDirectory() as d:
            st = AlertStore(Path(d) / "s.db")
            now = 1_700_000_000.0
            st.record_sensor_readings("CAM-01", now, [{"sensor_id": "S-1", "kind": "settlement", "value": 12, "unit": "mm", "timestamp": now}], project_id="p1")
            st.record_sensor_readings("CAM-02", now, [{"sensor_id": "S-1", "kind": "settlement", "value": 99, "unit": "mm", "timestamp": now}], project_id="p2")
            p1 = st.sensor_overview(hours=24 * 365 * 20, project_id="p1")
            p2 = st.sensor_overview(hours=24 * 365 * 20, project_id="p2")
            self.assertEqual(len(p1), 1)
            self.assertEqual(p1[0]["value"], 12)
            self.assertEqual(p2[0]["value"], 99)
            self.assertEqual(len(st.sensor_overview(hours=24 * 365 * 20)), 1)


if __name__ == "__main__":
    unittest.main()
