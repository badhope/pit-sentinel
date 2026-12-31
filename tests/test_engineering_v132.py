"""v1.32.0 全量收口：项目级传感器保留清理、JWT 项目 claim、前端令牌、国标信令、行为规则。"""
from __future__ import annotations

import socket
import tempfile
import time
import unittest
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

import app as app_module
from pitsentinel import behaviors
from pitsentinel.auth import AuthManager
from pitsentinel.gb28181_gateway import GB28181Registrar, make_keepalive, make_register
from pitsentinel.store import AlertStore

SECRET = "v132-test-secret-0123456789abcdef"


class EngineeringV132Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        self._old_key = app_module.API_KEY
        app_module.API_KEY = ""
        app_module.store = AlertStore(Path(self._tmp.name) / "v132.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p-sh", "name": "上海项目"})
        self.client.post("/api/projects", json={"id": "p-gz", "name": "广州项目"})

    def tearDown(self):
        app_module.auth = self._old_auth
        app_module.API_KEY = self._old_key
        self._tmp.cleanup()

    def test_project_sensor_retention_cleanup_isolated(self):
        old_ts = time.time() - 400 * 86400
        row = [{"sensor_id": "S1", "kind": "displacement", "value": 1.0, "unit": "mm"}]
        app_module.store.record_sensor_readings("C1", old_ts, row, project_id="p-sh")
        app_module.store.record_sensor_readings("C1", old_ts, row, project_id="p-gz")
        dry = self.client.post("/api/admin/retention/cleanup", json={
            "project_id": "p-sh", "days_sensors": 30, "dry_run": True,
            "days_alerts": 3650, "days_audit": 3650, "days_evidence": 3650}).json()
        self.assertEqual(dry["counts"].get("sensor_readings"), 1)
        self.assertNotIn("跳过", dry.get("note", ""))
        self.assertClientSensorCount("p-sh", 1)
        done = self.client.post("/api/admin/retention/cleanup", json={
            "project_id": "p-sh", "days_sensors": 30, "dry_run": False,
            "days_alerts": 3650, "days_audit": 3650, "days_evidence": 3650}).json()
        self.assertTrue(done["deleted"])
        self.assertClientSensorCount("p-sh", 0)
        self.assertClientSensorCount("p-gz", 1)

    def assertClientSensorCount(self, pid: str, expected: int):
        r = self.client.get(f"/api/sensors/list?project_id={pid}").json()
        # sensors/list 只列有读数的测点；可直接查库更精确
        with app_module.store._lock:  # noqa: SLF001
            n = app_module.store.conn.execute(
                "SELECT COUNT(*) AS n FROM sensor_readings WHERE project_id=?", (pid,)).fetchone()["n"]
        self.assertEqual(n, expected, f"{pid} sensor rows, api={r}")

    def _token(self, claims_extra: dict):
        payload = {"sub": "alice", "aud": "pitsentinel", "exp": int(time.time()) + 600, **claims_extra}
        return jwt.encode(payload, SECRET, algorithm="HS256")

    def test_jwt_project_claims_grant_and_limit_access(self):
        app_module.auth = AuthManager(jwt_secret=SECRET, jwt_audience="pitsentinel")
        # 无数据库成员记录，仅凭 JWT 的 projects claim 获得 p-sh operator
        tok = self._token({"role": "viewer", "projects": {"p-sh": "operator", "p-gz": "viewer"}})
        H = {"Authorization": f"Bearer {tok}"}
        self.assertEqual(self.client.get("/api/dashboard?project_id=p-sh", headers=H).status_code, 200)
        self.assertEqual(self.client.get("/api/dashboard?project_id=p-gz", headers=H).status_code, 200)
        # 未授权项目 403
        self.assertEqual(self.client.get("/api/dashboard?project_id=p-nope", headers=H).status_code, 403)
        # p-sh operator 可写，p-gz viewer 只读
        r = self.client.post("/api/work-orders", json={"title": "claim 工单", "project_id": "p-sh"}, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        r = self.client.post("/api/work-orders", json={"title": "只读工单", "project_id": "p-gz"}, headers=H)
        self.assertEqual(r.status_code, 403)
        # 项目列表按 claim 过滤
        items = self.client.get("/api/projects", headers=H).json()["items"]
        ids = {p["id"] for p in items}
        self.assertIn("p-sh", ids)
        self.assertIn("p-gz", ids)
        # SSE query token 也能通过鉴权
        with self.client.stream("GET", f"/api/events?project_id=p-sh&api_key={tok}") as resp:
            self.assertEqual(resp.status_code, 200)

    def test_frontend_token_ui_and_headers_present(self):
        html = Path("prototype/index.html").read_text(encoding="utf-8")
        app_js = Path("prototype/app.js").read_text(encoding="utf-8")
        web = Path("web/index.html").read_text(encoding="utf-8")
        for name, text in (("prototype shell", html), ("built web", web)):
            self.assertIn("apiTokenInput", text, name)
        for name, text in (("prototype app.js", app_js), ("built web", web)):
            self.assertIn("ps_api_token", text, name)
            self.assertIn("X-API-Key", text, name)
        hse = Path("web/hse.js").read_text(encoding="utf-8")
        self.assertIn("ps_api_token", hse)
        self.assertIn("X-API-Key", hse)

    def test_gb28181_local_udp_registrar(self):
        seen: list[tuple[str, str]] = []
        reg = GB28181Registrar("127.0.0.1", 0, on_heartbeat=lambda d, k: seen.append((d, k)),
                               known_devices={"34020000001320000001"})
        reg.start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2.0)
                s.sendto(make_register("34020000001320000001", "r1"), ("127.0.0.1", reg.port))
                resp, _ = s.recvfrom(4096)
                self.assertTrue(resp.startswith(b"SIP/2.0 200 OK"))
                s.sendto(make_keepalive("34020000001320000001", "k1"), ("127.0.0.1", reg.port))
                resp, _ = s.recvfrom(4096)
                self.assertTrue(resp.startswith(b"SIP/2.0 200 OK"))
                s.sendto(make_register("34020000001320000009", "r2"), ("127.0.0.1", reg.port))
                resp, _ = s.recvfrom(4096)
                self.assertTrue(resp.startswith(b"SIP/2.0 404 Not Found"))
        finally:
            reg.stop()
        self.assertEqual(seen, [("34020000001320000001", "register"), ("34020000001320000001", "keepalive")])
        st = reg.status()
        self.assertEqual(st["register"], 1)
        self.assertEqual(st["keepalive"], 1)
        self.assertEqual(st["rejected"], 1)
        self.assertFalse(st["field_validated"])

    def test_gb28181_heartbeat_updates_store(self):
        self.client.post("/api/gb28181/channels", json={
            "channel_id": "34020000001320000001", "device_id": "34020000001320000001", "project_id": "p-sh"})
        def hb(device_id, kind):
            self.client.post(f"/api/gb28181/channels/{device_id}/heartbeat")
        reg = GB28181Registrar("127.0.0.1", 0, on_heartbeat=hb)
        resp = reg.handle_datagram(make_register("34020000001320000001"))
        self.assertTrue(resp.startswith(b"SIP/2.0 200 OK"))
        ch = [c for c in self.client.get("/api/gb28181/channels?project_id=p-sh").json()["items"]
              if c["channel_id"] == "34020000001320000001"][0]
        self.assertIsNotNone(ch["last_heartbeat"])

    def test_safety_behavior_rules_and_model_boundary(self):
        cfg = behaviors.load_config()
        codes = {c["code"] for c in self.client.get("/api/regulatory/codes").json()["codes"]}
        for meta in cfg["vision"]["classes"].values():
            self.assertIn(meta["rsk_code"], codes)
        hit = behaviors.sensor_violation("leakage_current_ma", 35.0, cfg)
        self.assertEqual(hit["rule"], "temp_electric_leakage")
        self.assertIsNone(behaviors.sensor_violation("leakage_current_ma", 10.0, cfg))
        mapped = behaviors.map_vision_detections([
            {"class_name": "smoking", "confidence": 0.91},
            {"class_name": "smoking", "confidence": 0.88},
            {"class_name": "open_flame", "confidence": 0.20},
            {"class_name": "unknown", "confidence": 0.99},
        ], cfg)
        self.assertEqual(len(mapped), 1)
        self.assertEqual(mapped[0]["rule"], "smoking")
        self.assertEqual(mapped[0]["rsk_code"], "RSK-011")
        alias = behaviors.map_vision_detections([
            {"class_name": "fire", "confidence": 0.80},
            {"class_name": "cigarette", "confidence": 0.70},
        ], cfg)
        self.assertEqual({x["rule"] for x in alias}, {"open_flame", "smoking"})
        self.assertIsNone(behaviors.build_behavior_detector(env={}, config=cfg))
        st = behaviors.model_status(cfg, env={})
        self.assertFalse(st["model_ready"])
        self.assertEqual(st["status"], "rule_ready_model_missing")
        api = self.client.get("/api/behaviors").json()
        self.assertIn("sensor_rules", api)
        self.assertEqual(api["model"]["status"], "rule_ready_model_missing")
        gw = self.client.get("/api/gb28181/gateway").json()
        self.assertFalse(gw["field_validated"])
        self.assertIn("UDP REGISTER", gw["supports"])


if __name__ == "__main__":
    unittest.main()
