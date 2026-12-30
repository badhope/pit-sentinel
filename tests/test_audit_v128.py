"""v1.28.0 细看审计修复：绑定按项目隔离、项目删除保护、工单期限清空与 CSV 项目过滤。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore

IFC = """ISO-10303-21;
HEADER;
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('P128',$,'审计项目',$,$,$,$,$,$);
#4=IFCBUILDINGSTOREY('S128',$,'地下一层',$,$,$,$,$,$,0.);
#5=IFCWALL('WALL128',$,'南侧支护桩墙',$,$,$,$,$);
#23=IFCRELCONTAINEDINSPATIALSTRUCTURE('R128',$,$,$,(#5),#4);
ENDSEC;
END-ISO-10303-21;
"""


class AuditV128Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v128.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "pa", "name": "项目A"})
        self.client.post("/api/projects", json={"id": "pb", "name": "项目B"})

    def tearDown(self):
        self._tmp.cleanup()

    def test_bindings_are_project_scoped(self):
        for pid in ("pa", "pb"):
            r = self.client.post("/api/bim/ifc/import", json={"filename": "a.ifc", "content": IFC, "project_id": pid})
            self.assertEqual(r.status_code, 200, r.text)
        r = self.client.put("/api/bim/bindings/WALL128?project_id=pa", json={"sensor_ids": ["DB-04"], "risk_rules": ["surcharge"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["item"]["project_id"], "pa")
        a = next(i for i in self.client.get("/api/bim/components?project_id=pa").json()["items"] if i["component_id"] == "WALL128")
        b = next(i for i in self.client.get("/api/bim/components?project_id=pb").json()["items"] if i["component_id"] == "WALL128")
        self.assertEqual(a["sensor_ids"], ["DB-04"])
        self.assertEqual(b["sensor_ids"], [])
        self.assertEqual(len(self.client.get("/api/bim/bindings?project_id=pa").json()["items"]), 1)
        self.assertEqual(len(self.client.get("/api/bim/bindings?project_id=pb").json()["items"]), 0)
        self.assertEqual(self.client.put("/api/bim/bindings/WALL128?project_id=nope", json={"risk_rules": []}).status_code, 404)
        self.assertEqual(self.client.delete("/api/bim/bindings/WALL128?project_id=pb").status_code, 404)
        self.assertEqual(self.client.delete("/api/bim/bindings/WALL128?project_id=pa").status_code, 200)

    def test_work_order_due_date_can_be_cleared(self):
        r = self.client.post("/api/work-orders", json={"title": "期限测试", "due_at": 1893456000.0})
        self.assertEqual(r.status_code, 200, r.text)
        oid = r.json()["item"]["id"]
        self.assertEqual(r.json()["item"]["due_at"], 1893456000.0)
        r = self.client.patch(f"/api/work-orders/{oid}", json={"due_at": None})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["item"]["due_at"])

    def test_export_csv_respects_project_filter(self):
        self.client.post("/api/demo/run/intrusion")
        self.client.post("/api/demo/run/surcharge?project_id=pa")
        all_csv = self.client.get("/api/alerts/export.csv").text
        a_csv = self.client.get("/api/alerts/export.csv?project_id=pa").text
        self.assertGreater(len(all_csv.splitlines()), len(a_csv.splitlines()))
        self.assertIn("surcharge", a_csv)
        self.assertNotIn("intrusion", a_csv)
        self.assertEqual(self.client.get("/api/alerts/export.csv?project_id=pa&status=closed").text.count("\n"), 1)

    def test_latest_and_demo_reset_are_project_scoped(self):
        self.client.post("/api/demo/run/intrusion")
        self.client.post("/api/demo/run/surcharge?project_id=pa")
        da = self.client.get("/api/dashboard").json()
        db = self.client.get("/api/dashboard?project_id=pa").json()
        self.assertIsNotNone(da["latest"])
        self.assertIsNotNone(db["latest"])
        self.assertEqual(da["latest"].get("project_id", "default"), "default")
        self.assertEqual(db["latest"].get("project_id"), "pa")
        self.assertIn("intrusion", [a["rule"] for a in da["alerts"]])
        self.assertIn("surcharge", [a["rule"] for a in db["alerts"]])
        # 重置 pa：默认项目的告警与最新态势不能被清掉
        default_count = len(da["alerts"])
        r = self.client.post("/api/demo/reset?project_id=pa")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["active_project"], "pa")
        da2 = self.client.get("/api/dashboard").json()
        self.assertEqual(len(da2["alerts"]), default_count)
        self.assertIsNotNone(da2["latest"])
        self.assertIn("intrusion", [a["rule"] for a in da2["alerts"]])
        # 重置 default 也不影响 pa 的工单/项目
        pa_wo = self.client.post("/api/work-orders", json={"title": "pa 工单", "project_id": "pa"}).json()["item"]
        self.assertEqual(self.client.post("/api/demo/reset").status_code, 200)
        # 重置 default 不应清空 pa 的工单与项目
        self.assertEqual(len(self.client.get("/api/work-orders?project_id=pa").json()["items"]), 1)
        self.assertEqual(self.client.get("/api/projects").json()["items"][0]["id"], "default")
        self.assertEqual(self.client.post("/api/demo/reset?project_id=nope").status_code, 404)
        self.assertEqual(pa_wo["project_id"], "pa")


if __name__ == "__main__":
    unittest.main()
