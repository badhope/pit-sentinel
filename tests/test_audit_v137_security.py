"""全仓 bug 扫描回归（安全/隔离/外部库替换）：IFC、预测、/api/state、工单、图谱、摄像头 ID、MQTT、RBAC、RAG。"""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.agent.rag import KnowledgeBase
from pitsentinel.auth import AuthManager, _project_roles
from pitsentinel.camera_manager import validate_camera_id
from pitsentinel.clips import ClipRecorder
from pitsentinel.forecast import sensor_pressure
from pitsentinel.ifc_bim import parse_ifc_text
from pitsentinel.mqtt_ingest import MQTTIngestor
from pitsentinel.store import AlertStore

ADMIN = {"X-API-Key": "tok-admin"}
OP = {"X-API-Key": "tok-op"}

SIMPLE_IFC = """ISO-10303-21;
HEADER;
FILE_SCHEMA(('IFC4'));
ENDSEC;
DATA;
#1=IFCPROJECT('P1',$,'A',$,$,$,$,$,$);
#4=IFCBUILDINGSTOREY('S1',$,'L1',$,$,$,$,$,$,0.);
#5=IFCWALL('WPROJ',$,'项目墙',$,$,$,$,$);
#23=IFCRELCONTAINEDINSPATIALSTRUCTURE('R',$,$,$,(#5),#4);
ENDSEC;
END-ISO-10303-21;"""


def _alert_event(key: str, title: str) -> dict:
    return {"rule": "ppe", "severity": "high", "title": title, "detail": "d", "suggestion": "s",
            "confidence": 0.9, "dedupe_key": key, "evidence": {}}


class AuditV137SecurityTests(unittest.TestCase):
    def test_ifcopenshell_parser_handles_minimal_and_rejects_malformed(self):
        out = parse_ifc_text(SIMPLE_IFC)
        self.assertEqual(out["schema"], "IFC4")
        self.assertEqual(out["component_count"], 1)
        self.assertEqual(out["components"][0]["component_id"], "WPROJ")
        self.assertEqual(out["components"][0]["storey"], "L1")
        for bad in ("", "hello", "ISO-10303-21; FILE_SCHEMA(('IFC4')); DATA; #1=IFCWALL('a'); ENDSEC;"):
            with self.assertRaises(ValueError):
                parse_ifc_text(bad)

    def test_forecast_abs_rate_is_not_blocked_by_small_pct(self):
        pressure, drivers = sensor_pressure([
            {"sensor_id": "S1", "tone": "ok", "rate_1h_pct": 1.0, "rate_1h_abs": 5.0, "unit": "m/h"},
        ])
        self.assertGreaterEqual(pressure, 0.11)
        self.assertTrue(any("5.0" in d and "m/h" in d for d in drivers), drivers)

    def test_project_roles_accepts_oidc_membership_list(self):
        self.assertEqual(_project_roles([{"project_id": "p1", "role": "operator"}, {"project": "p2", "role": "bogus"}]),
                         {"p1": "operator"})
        auth = AuthManager(rbac_keys={"tok": {"subject": "u1", "role": "viewer",
                                              "projects": [{"project_id": "p9", "role": "safety_manager"}]}})
        ctx = auth.authenticate_token("tok")
        self.assertEqual(ctx["projects"], {"p9": "safety_manager"})

    def test_camera_id_rejects_path_traversal(self):
        for bad in ("../evil", "a/b", "..", "", "x" * 65, ".hidden"):
            with self.assertRaises(ValueError):
                validate_camera_id(bad)
        self.assertEqual(validate_camera_id(" CAM-01 "), "CAM-01")
        with tempfile.TemporaryDirectory() as tmp:
            rec = ClipRecorder("../evil", tmp)
            self.assertEqual(Path(rec.output_dir).parent, Path(tmp))
            self.assertTrue(Path(rec.output_dir).is_dir())

    def test_mqtt_client_uses_paho_v2_callback_api_version(self):
        calls = []

        class FakeClient:
            def __init__(self, *args, **kwargs):
                calls.append((args, kwargs))

        class CallbackAPIVersion:
            VERSION1 = "v1"
            VERSION2 = "v2"

        fake = types.ModuleType("paho.mqtt.client")
        fake.Client = FakeClient
        fake.CallbackAPIVersion = CallbackAPIVersion
        old_paho = sys.modules.get("paho")
        old_client = sys.modules.get("paho.mqtt.client")
        old_mqtt = sys.modules.get("paho.mqtt")
        try:
            sys.modules["paho"] = types.ModuleType("paho")
            sys.modules["paho.mqtt"] = types.ModuleType("paho.mqtt")
            sys.modules["paho.mqtt.client"] = fake
            MQTTIngestor(url="mqtt://127.0.0.1:1883")._make_client()
            self.assertEqual(calls[-1], (("v1",), {"client_id": "pitsentinel-edge"}))
            delattr(fake, "CallbackAPIVersion")
            MQTTIngestor(url="mqtt://127.0.0.1:1883")._make_client()
            self.assertEqual(calls[-1], ((), {"client_id": "pitsentinel-edge"}))
        finally:
            for name, val in (("paho", old_paho), ("paho.mqtt", old_mqtt), ("paho.mqtt.client", old_client)):
                if val is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = val

    def test_rag_index_removes_deleted_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            kdir = Path(tmp) / "knowledge"
            kdir.mkdir()
            doc = kdir / "a.md"
            doc.write_text("# 规范\n\n基坑临边防护栏杆高度不应低于 1.2 米。\n", encoding="utf-8")
            kb = KnowledgeBase(Path(tmp) / "kb.db", kdir)
            self.assertEqual(kb.index_dir()["indexed_chunks"], 1)
            doc.unlink()
            self.assertEqual(kb.index_dir()["indexed_chunks"], 0)
            self.assertEqual(kb.conn.execute("SELECT COUNT(*) AS n FROM knowledge_chunks").fetchone()["n"], 0)
            kb.conn.close()


class AuditV137ApiIsolationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_store = app_module.store
        self._old_auth = app_module.auth
        self._old_latest = app_module.LATEST
        self._old_by_project = dict(app_module.LATEST_BY_PROJECT)
        app_module.store = AlertStore(Path(self._tmp.name) / "v137sec.db")
        app_module.LATEST = None
        app_module.LATEST_BY_PROJECT.clear()
        app_module.auth = AuthManager(rbac_keys={
            "tok-admin": {"subject": "admin1", "role": "admin"},
            "tok-op": {"subject": "op1", "role": "operator"},
        })
        self.client = TestClient(app_module.app)
        for pid in ("pa", "pb"):
            self.assertEqual(self.client.post("/api/projects", json={"id": pid, "name": pid}, headers=ADMIN).status_code, 200)
        self.assertEqual(self.client.post("/api/projects/pa/members",
                                         json={"subject": "op1", "role": "operator"}, headers=ADMIN).status_code, 200)
        now = 1_800_000_000.0
        app_module.store.upsert_events("cam-a", now, [_alert_event("PA-1", "ALPHA_SECRET")], project_id="pa")
        app_module.store.upsert_events("cam-b", now, [_alert_event("PB-1", "BETA_SECRET")], project_id="pb")

    def tearDown(self):
        app_module.store = self._old_store
        app_module.auth = self._old_auth
        app_module.LATEST = self._old_latest
        app_module.LATEST_BY_PROJECT.clear()
        app_module.LATEST_BY_PROJECT.update(self._old_by_project)
        self._tmp.cleanup()

    def test_state_endpoint_respects_project_and_rbac(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)
        self.assertEqual(self.client.get("/api/state?project_id=pb", headers=OP).status_code, 403)
        pa = self.client.get("/api/state?project_id=pa", headers=OP)
        self.assertEqual(pa.status_code, 200, pa.text)
        self.assertEqual([a["title"] for a in pa.json()["alerts"]], ["ALPHA_SECRET"])
        self.assertEqual(pa.json()["stats"]["pending"], 1)
        self.assertEqual(self.client.get("/api/state?project_id=nope", headers=ADMIN).status_code, 404)

    def test_work_order_cannot_link_alert_from_other_project(self):
        alert_id = app_module.store.list_alerts(project_id="pa")[0]["id"]
        bad = self.client.post("/api/work-orders", json={"title": "x", "alert_id": alert_id, "project_id": "pb"}, headers=ADMIN)
        self.assertEqual(bad.status_code, 400)
        ok = self.client.post("/api/work-orders", json={"title": "x", "alert_id": alert_id, "project_id": "pa"}, headers=ADMIN)
        self.assertEqual(ok.status_code, 200, ok.text)
        order_id = ok.json()["item"]["id"]
        patched = self.client.patch(f"/api/work-orders/{order_id}", json={"project_id": "pb"}, headers=ADMIN)
        self.assertEqual(patched.status_code, 400)

    def test_graph_only_exposes_scoped_project_alerts(self):
        self.assertEqual(self.client.get("/api/graph").status_code, 401)
        self.assertEqual(self.client.get("/api/graph?project_id=pb", headers=OP).status_code, 403)
        r = self.client.get("/api/graph?project_id=pa", headers=OP)
        self.assertEqual(r.status_code, 200, r.text)
        names = " ".join(str(n.get("name") or "") for n in r.json()["nodes"])
        self.assertIn("ALPHA_SECRET", names)
        self.assertNotIn("BETA_SECRET", names)


if __name__ == "__main__":
    unittest.main()
