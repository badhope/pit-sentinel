"""v1.27.0 现实工程化：IFC 构件绑定台账与数据保留清理测试。"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore

SAMPLE_IFC = """ISO-10303-21;
HEADER;
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('PROJ127',$,'绑定测试项目',$,$,$,$,$,$);
#4=IFCBUILDINGSTOREY('STRY127',$,'地下一层',$,$,$,$,$,$,0.);
#5=IFCWALL('WALL127',$,'南侧支护桩墙',$,$,$,$,$);
#23=IFCRELCONTAINEDINSPATIALSTRUCTURE('REL127',$,$,$,(#5),#4);
ENDSEC;
END-ISO-10303-21;
"""


class EngineeringV127Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v127.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_ifc_binding_updates_ledger_and_validates(self):
        self.assertEqual(self.client.post("/api/bim/ifc/import", json={"filename": "b.ifc", "content": SAMPLE_IFC}).status_code, 200)
        r = self.client.put("/api/bim/bindings/WALL127", json={
            "sensor_ids": ["DB-04"], "camera_ids": ["CAM-01"], "risk_rules": ["rain", "surcharge"],
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["item"]["sensor_ids"], ["DB-04"])
        ledger = self.client.get("/api/bim/components").json()
        item = next(i for i in ledger["items"] if i["component_id"] == "WALL127")
        self.assertEqual(item["sensor_ids"], ["DB-04"])
        self.assertEqual(item["camera_ids"], ["CAM-01"])
        self.assertEqual(item["risk_rules"], ["rain", "surcharge"])
        self.assertEqual(len(item["sensors"]), 1)
        self.assertEqual(len(item["cameras"]), 1)
        self.assertIn("binding_updated_at", item)
        bindings = self.client.get("/api/bim/bindings").json()["items"]
        self.assertEqual(len(bindings), 1)
        # 再绑定覆盖原值
        r = self.client.put("/api/bim/bindings/WALL127", json={"sensor_ids": ["DB-04", "ZL-03"], "camera_ids": [], "risk_rules": ["sensor"]})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["item"]["sensor_ids"], ["DB-04", "ZL-03"])
        # 非法规则 / 不存在构件 / 不存在绑定
        self.assertEqual(self.client.put("/api/bim/bindings/WALL127", json={"risk_rules": ["bogus"]}).status_code, 400)
        self.assertEqual(self.client.put("/api/bim/bindings/NOPE", json={"risk_rules": []}).status_code, 404)
        self.assertEqual(self.client.delete("/api/bim/bindings/WALL127").status_code, 200)
        self.assertEqual(self.client.delete("/api/bim/bindings/WALL127").status_code, 404)
        item2 = next(i for i in self.client.get("/api/bim/components").json()["items"] if i["component_id"] == "WALL127")
        self.assertEqual(item2["sensor_ids"], [])

    def test_retention_cleanup_dry_run_and_apply(self):
        st = app_module.store
        now = time.time()
        self.client.post("/api/demo/run/surcharge")
        self.client.post("/api/demo/run/rain")
        alerts = {a["rule"]: a for a in st.list_alerts()}
        initial_alert_count = len(st.list_alerts())
        closed = next(iter(alerts.values()))
        kept = [a for a in alerts.values() if a["id"] != closed["id"]][0]
        st.transition(closed["id"], "confirm")
        st.transition(closed["id"], "start")
        st.transition(closed["id"], "close")
        old = now - 400 * 86400
        with st._lock:  # noqa: SLF001 - 测试直接回拨历史时间
            st.conn.execute("UPDATE alerts SET updated_at=? WHERE id=?", (old, closed["id"]))
            st.conn.execute("UPDATE alerts SET created_at=?, updated_at=? WHERE id=?", (old, old, kept["id"]))
            st.conn.execute("INSERT INTO audit_log(ts, actor, action, resource_type, resource_id, detail) VALUES(?,?,?,?,?,?)",
                            (old, "test", "old.action", "test", "1", "{}"))
            st.conn.execute("INSERT INTO alert_evidence(alert_id, ts, kind, payload) VALUES(?,?,?,?)",
                            (kept["id"], old, "frame", "{}"))
            st.conn.commit()
        st.record_sensor_readings("CAM-01", old, [{"sensor_id": "OLD-1", "kind": "settlement", "value": 1, "unit": "mm", "timestamp": old}])
        before = st.cleanup_retention(days_alerts=90, days_sensors=180, days_audit=365, days_evidence=90, dry_run=True)
        self.assertTrue(before["dry_run"])
        self.assertEqual(before["counts"]["alerts_closed"], 1)
        self.assertEqual(before["counts"]["sensor_readings"], 1)
        self.assertEqual(before["counts"]["audit_log"], 1)
        self.assertEqual(before["counts"]["alert_evidence"], 1)
        self.assertEqual(len(st.list_alerts()), initial_alert_count)
        after = st.cleanup_retention(days_alerts=90, days_sensors=180, days_audit=365, days_evidence=90, dry_run=False)
        self.assertTrue(after["deleted"])
        self.assertEqual(after["counts"]["alerts_closed"], 1)
        remaining = st.list_alerts()
        self.assertEqual(len(remaining), initial_alert_count - 1)
        self.assertNotIn(closed["id"], [a["id"] for a in remaining])
        self.assertIn(kept["id"], [a["id"] for a in remaining])
        self.assertNotIn("OLD-1", [x["sensor_id"] for x in st.sensor_overview(hours=24 * 365 * 20)])
        with st._lock:  # noqa: SLF001
            self.assertEqual(st.conn.execute("SELECT COUNT(*) AS n FROM audit_log WHERE action='old.action'").fetchone()["n"], 0)
            self.assertEqual(st.conn.execute("SELECT COUNT(*) AS n FROM alert_evidence WHERE alert_id=? AND ts<1000000000", (kept["id"],)).fetchone()["n"], 0)
        api = self.client.post("/api/admin/retention/cleanup", json={"dry_run": True})
        self.assertEqual(api.status_code, 200)
        self.assertTrue(api.json()["dry_run"])


if __name__ == "__main__":
    unittest.main()