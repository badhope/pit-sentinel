"""v1.24.0 现实工程化 II：真实 IFC 解析导入 + 隐患工单闭环测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.ifc_bim import parse_ifc_text
from pitsentinel.store import AlertStore

SAMPLE_IFC = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');
FILE_NAME('demo.ifc','2026-12-30T00:00:00',(''),(''),'','','');
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('PROJ0001',$,'深基坑工程',$,$,$,$,$,$);
#2=IFCSITE('SITE0001',$,'南场地',$,$,$,$,$,$,$);
#3=IFCBUILDING('BLDG0001',$,'1号塔楼',$,$,$,$,$,$);
#4=IFCBUILDINGSTOREY('STRY0001',$,'地下一层',$,$,$,$,$,$,0.);
#5=IFCWALL('WALL0001',$,'南侧支护桩墙',$,$,$,$,$);
#6=IFCBEAM('BEAM0001',$,'ZL-03 内支撑',$,$,$,$,$);
#7=IFCPILE('PILE0001',$,'工程桩 P-01',$,$,$,$,$);
#20=IFCRELAGGREGATES('REL0001',$,$,$,#1,(#2));
#21=IFCRELAGGREGATES('REL0002',$,$,$,#2,(#3));
#22=IFCRELAGGREGATES('REL0003',$,$,$,#3,(#4));
#23=IFCRELCONTAINEDINSPATIALSTRUCTURE('REL0004',$,$,$,(#5,#6,#7),#4);
ENDSEC;
END-ISO-10303-21;
"""


class EngineeringV124Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v124.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_ifc_parser_extracts_spatial_and_components(self):
        result = parse_ifc_text(SAMPLE_IFC)
        self.assertEqual(result["schema"], "IFC4")
        self.assertEqual(result["project_name"], "深基坑工程")
        self.assertEqual(result["building_name"], "1号塔楼")
        self.assertIn("地下一层", result["storeys"])
        self.assertEqual(result["component_count"], 3)
        cats = {c["component_id"]: c["category"] for c in result["components"]}
        self.assertEqual(cats["WALL0001"], "支护结构")
        self.assertEqual(cats["BEAM0001"], "梁")
        self.assertEqual(cats["PILE0001"], "桩基")
        self.assertTrue(all(c["storey"] == "地下一层" for c in result["components"]))
        with self.assertRaises(ValueError):
            parse_ifc_text("not an ifc")
        with self.assertRaises(ValueError):
            parse_ifc_text("")

    def test_ifc_import_api_switches_bim_ledger_and_can_clear(self):
        bad = self.client.post("/api/bim/ifc/import", json={"filename": "bad.ifc", "content": "hello"})
        self.assertEqual(bad.status_code, 400)
        r = self.client.post("/api/bim/ifc/import", json={"filename": "demo.ifc", "content": SAMPLE_IFC})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["component_count"], 3)
        self.assertEqual(body["project_name"], "深基坑工程")
        ledger = self.client.get("/api/bim/components").json()
        self.assertEqual(ledger["source"], "ifc")
        self.assertEqual(ledger["summary"]["total"], 3)
        self.assertEqual(len(ledger["imports"]), 1)
        imports = self.client.get("/api/bim/ifc/imports").json()
        self.assertEqual(imports["component_count"], 3)
        self.assertEqual(self.client.delete("/api/bim/ifc/imports").status_code, 200)
        ledger2 = self.client.get("/api/bim/components").json()
        self.assertEqual(ledger2["source"], "config")
        self.assertGreater(ledger2["summary"]["total"], 3)

    def test_work_order_closed_loop_from_alert(self):
        self.client.post("/api/demo/run/surcharge")
        alerts = self.client.get("/api/alerts").json()["items"]
        self.assertTrue(alerts)
        alert_id = alerts[0]["id"]
        r = self.client.post(f"/api/work-orders/from-alert/{alert_id}")
        self.assertEqual(r.status_code, 200)
        order = r.json()["item"]
        self.assertEqual(order["alert_id"], alert_id)
        self.assertEqual(order["status"], "open")
        self.assertFalse(r.json()["existing"])
        again = self.client.post(f"/api/work-orders/from-alert/{alert_id}").json()
        self.assertTrue(again["existing"])
        self.assertEqual(again["item"]["id"], order["id"])
        upd = self.client.patch(f"/api/work-orders/{order['id']}",
                                json={"status": "in_progress", "assignee": "张工", "notes": "已到现场复核"})
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["item"]["assignee"], "张工")
        self.assertEqual(upd.json()["stats"]["in_progress"], 1)
        closed = self.client.patch(f"/api/work-orders/{order['id']}", json={"status": "closed"}).json()
        self.assertIsNotNone(closed["item"]["closed_at"])
        self.assertEqual(closed["stats"]["closed"], 1)
        self.assertEqual(closed["stats"]["active"], 0)
        bad = self.client.patch(f"/api/work-orders/{order['id']}", json={"status": "bogus"})
        self.assertEqual(bad.status_code, 422)
        missing = self.client.post("/api/work-orders", json={"title": "x", "alert_id": "no-such"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(self.client.patch("/api/work-orders/99999", json={"status": "closed"}).status_code, 404)
        dash = self.client.get("/api/dashboard").json()
        self.assertIn("work_orders", dash)
        self.assertEqual(dash["work_orders"]["closed"], 1)


if __name__ == "__main__":
    unittest.main()