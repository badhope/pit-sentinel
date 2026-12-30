"""v1.25.0 现实工程化 III：多项目隔离与 GB/T 28181 通道台账测试。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.store import AlertStore


class EngineeringV125Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v125.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def test_projects_crud_and_alert_isolation(self):
        projects = self.client.get("/api/projects").json()["items"]
        self.assertEqual([p["id"] for p in projects], ["default"])
        r = self.client.post("/api/projects", json={"id": "p-sh-01", "name": "上海项目", "code": "SH01", "location": "上海", "owner": "张工"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["item"]["name"], "上海项目")
        self.assertEqual(self.client.post("/api/projects", json={"id": "bad id!", "name": "x"}).status_code, 400)
        self.assertEqual(self.client.delete("/api/projects/default").status_code, 400)

        self.client.post("/api/demo/run/intrusion")
        self.client.post("/api/demo/run/surcharge?project_id=p-sh-01")
        d_all = self.client.get("/api/alerts").json()["items"]
        d_p1 = self.client.get("/api/alerts?project_id=p-sh-01").json()["items"]
        d_def = self.client.get("/api/alerts?project_id=default").json()["items"]
        self.assertTrue(d_p1)
        self.assertTrue(all(a["project_id"] == "p-sh-01" for a in d_p1))
        self.assertTrue(all(a["project_id"] == "default" for a in d_def))
        self.assertEqual(len(d_all), len(d_p1) + len(d_def))
        self.assertEqual(self.client.post("/api/demo/run/surcharge?project_id=nope").status_code, 404)

        dash = self.client.get("/api/dashboard?project_id=p-sh-01").json()
        self.assertEqual(dash["active_project"], "p-sh-01")
        self.assertGreaterEqual(dash["stats"]["total"], len(d_p1))
        self.assertIn("project_summary", dash)
        self.assertEqual(self.client.get("/api/dashboard?project_id=nope").status_code, 404)

        wo = self.client.post("/api/work-orders", json={"title": "项目一隐患", "project_id": "p-sh-01"}).json()["item"]
        self.assertEqual(wo["project_id"], "p-sh-01")
        self.assertEqual(self.client.post("/api/work-orders", json={"title": "x", "project_id": "nope"}).status_code, 404)
        summaries = self.client.get("/api/projects").json()["summaries"]
        self.assertEqual(summaries["p-sh-01"]["work_orders"]["open"], 1)
        # 有历史数据（告警/工单/监测/通道）的项目禁止直接删除，避免孤儿数据
        blocked = self.client.delete("/api/projects/p-sh-01")
        self.assertEqual(blocked.status_code, 400)
        self.assertIn("关联数据", blocked.json()["detail"])
        self.assertEqual(self.client.post("/api/projects", json={"id": "p-empty", "name": "空项目"}).status_code, 200)
        self.assertEqual(self.client.delete("/api/projects/p-empty").status_code, 200)
        self.assertEqual(self.client.delete("/api/projects/p-empty").status_code, 404)

    def test_gb28181_channel_registry_and_validation(self):
        self.assertEqual(self.client.get("/api/gb28181/channels").json()["signaling"], "registry_only")
        r = self.client.post("/api/projects", json={"id": "p-bj", "name": "北京项目"})
        self.assertEqual(r.status_code, 200)
        ch = {"channel_id": "34020000001320000001", "device_id": "34020000002000000001",
              "name": "南门球机", "project_id": "p-bj", "gateway_host": "192.0.2.10", "gateway_port": 5060, "transport": "UDP"}
        r = self.client.post("/api/gb28181/channels", json=ch)
        self.assertEqual(r.status_code, 200)
        item = r.json()["item"]
        self.assertEqual(item["channel_id"], ch["channel_id"])
        self.assertEqual(item["enabled"], 1)
        # 非 20 位数字在 schema 层 422，父设备号为非 20 位在业务层 400
        bad = dict(ch, channel_id="123")
        self.assertEqual(self.client.post("/api/gb28181/channels", json=bad).status_code, 422)
        bad_parent = dict(ch, parent_id="123")
        self.assertEqual(self.client.post("/api/gb28181/channels", json=bad_parent).status_code, 400)
        bad_transport = dict(ch, transport="SCTP")
        self.assertEqual(self.client.post("/api/gb28181/channels", json=bad_transport).status_code, 422)
        self.assertEqual(self.client.post("/api/gb28181/channels", json=dict(ch, project_id="nope")).status_code, 404)
        hb = self.client.post(f"/api/gb28181/channels/{ch['channel_id']}/heartbeat")
        self.assertEqual(hb.status_code, 200)
        self.assertIsNotNone(hb.json()["item"]["last_heartbeat"])
        lst = self.client.get("/api/gb28181/channels?project_id=p-bj").json()
        self.assertEqual(lst["total"], 1)
        self.assertEqual(self.client.post("/api/gb28181/channels/00000000000000000000/heartbeat").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/gb28181/channels/{ch['channel_id']}").status_code, 200)
        self.assertEqual(self.client.get("/api/gb28181/channels?project_id=p-bj").json()["total"], 0)


if __name__ == "__main__":
    unittest.main()
