"""v1.40.0 回归：明火分块推理、公开数据集评估工具、监管上报适配与 SIP Digest 鉴权。"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.auth import AuthManager
from pitsentinel.store import AlertStore

ROOT = Path(__file__).resolve().parents[1]


class _FakeTileSession:
    """整帧均值为暗 → normal；只有左上 1/4 高亮 → 分块才能看出 open_flame。"""
    class _Input:
        name = "pixel_values"

    def __init__(self):
        self.calls = 0

    def get_inputs(self):
        return [self._Input()]

    def run(self, _, feeds):
        tensor = feeds["pixel_values"]
        assert tensor.shape == (1, 3, 224, 224)
        self.calls += 1
        mean = float(tensor.mean())
        if mean > 0.5:
            return [np.asarray([[4.0, 0.0, 0.0]], dtype=np.float32)]
        return [np.asarray([[0.0, 4.0, 0.0]], dtype=np.float32)]


class FireTilingV140Tests(unittest.TestCase):
    def _config(self, tile_grid: int, include_whole: bool = True) -> dict:
        from pitsentinel.behaviors import load_config
        cfg = copy.deepcopy(load_config())
        cfg["vision"]["fire_classifier"]["tile_grid"] = tile_grid
        cfg["vision"]["fire_classifier"]["include_whole_frame"] = include_whole
        return cfg

    def test_tiled_inference_recovers_small_quadrant_flame(self):
        from pitsentinel.behaviors import FireSmokeClassifier
        img = np.zeros((224, 224, 3), dtype=np.uint8)
        img[:112, :112] = 255  # 左上角 1/4 高亮：整帧 mean≈0.25，左上分块 mean≈1.0
        # 整帧：mean 0.25 → fake 输出 normal（1 类），不误报火焰
        sess_whole = _FakeTileSession()
        clf_whole = FireSmokeClassifier("unused.onnx", config=self._config(1), session=sess_whole)
        res_whole = clf_whole.classify(img)
        self.assertEqual(res_whole["label"], "normal")
        self.assertEqual(sess_whole.calls, 1)
        # 2×2 分块 + 整帧合并：左上分块 open_flame 概率接近 1
        sess_tiled = _FakeTileSession()
        clf_tiled = FireSmokeClassifier("unused.onnx", config=self._config(2, True), session=sess_tiled)
        res_tiled = clf_tiled.classify(img)
        self.assertEqual(res_tiled["label"], "open_flame")
        self.assertGreater(res_tiled["confidence"], 0.9)
        self.assertEqual(res_tiled["tile_grid"], 2)
        self.assertEqual(res_tiled["tile_count"], 4)
        self.assertEqual(sess_tiled.calls, 5)  # 1 整帧 + 4 分块
        # 只要分块不叠加整帧也能检出；全黑图应保持 normal
        sess_only = _FakeTileSession()
        clf_only = FireSmokeClassifier("unused.onnx", config=self._config(2, False), session=sess_only)
        self.assertEqual(clf_only.classify(img)["label"], "open_flame")
        blank = np.zeros((224, 224, 3), dtype=np.uint8)
        sess_blank = _FakeTileSession()
        clf_blank = FireSmokeClassifier("unused.onnx", config=self._config(2, True), session=sess_blank)
        self.assertEqual(clf_blank.classify(blank)["label"], "normal")
        self.assertEqual(clf_blank.classify(None)["confidence"], 0.0)
        # predict_probabilities 显式参数覆盖配置
        probs = clf_whole.predict_probabilities(img, tile_grid=2, include_whole=False)
        self.assertEqual(len(probs), 3)
        self.assertEqual(int(np.argmax(probs)), 0)

    def test_fire_eval_summary_math(self):
        from tools.eval_fire_smoke import summarize
        records = [
            {"group": "flame", "whole": [0.9, 0.05, 0.05], "tiles": [0.8, 0.1, 0.1], "combined": [0.9, 0.05, 0.05]},
            {"group": "smoke", "whole": [0.1, 0.3, 0.6], "tiles": [0.05, 0.25, 0.7], "combined": [0.1, 0.3, 0.6]},
            {"group": "normal", "whole": [0.1, 0.8, 0.1], "tiles": [0.2, 0.7, 0.1], "combined": [0.2, 0.7, 0.1]},
        ]
        m = summarize(records)
        self.assertEqual(m["counts"]["flame"], 1)
        self.assertEqual(m["counts"]["smoke"], 1)
        self.assertEqual(m["counts"]["normal"], 1)
        row = m["variants"]["whole"]["thresholds"]["0.45"]["binary"]
        self.assertEqual((row["tp"], row["fp"], row["fn"], row["tn"]), (2, 0, 0, 1))
        self.assertEqual(row["f1"], 1.0)
        self.assertEqual(m["variants"]["whole"]["thresholds"]["0.45"]["flame"]["fp"], 0)
        self.assertEqual(m["variants"]["whole"]["argmax"]["normal_group_pred_normal"], 1.0)


class PublicPpeEvalV140Tests(unittest.TestCase):
    def test_class_mapping_and_counts(self):
        from tools.eval_public_ppe import DATASET_TO_SCHEMA, EVAL_CLASSES, count_matches, parse_names
        self.assertEqual(DATASET_TO_SCHEMA["helmet"], "hardhat")
        self.assertEqual(DATASET_TO_SCHEMA["helmet on"], "hardhat")
        self.assertEqual(DATASET_TO_SCHEMA["no helmet"], "no_helmet")
        self.assertIsNone(DATASET_TO_SCHEMA["boots"])
        self.assertEqual(parse_names("names: ['boots', 'helmet on', 'person']\n"), ["boots", "helmet on", "person"])
        preds = [[
            {"bbox": [10, 10, 50, 50], "label": "person", "confidence": 0.9},
            {"bbox": [100, 100, 140, 140], "label": "hardhat", "confidence": 0.8},
            {"bbox": [200, 200, 240, 240], "label": "no_vest", "confidence": 0.7},
        ]]
        targets = [[
            {"bbox": [12, 10, 52, 52], "label": "person"},
            {"bbox": [100, 100, 140, 140], "label": "hardhat"},
            {"bbox": [300, 300, 340, 340], "label": "no_vest"},
        ]]
        c = count_matches(preds, targets, EVAL_CLASSES)
        self.assertEqual((c["tp"], c["fp"], c["fn"]), (2, 1, 1))
        self.assertEqual(c["per_class"]["person"]["tp"], 1)
        self.assertEqual(c["per_class"]["no_vest"]["fp"], 1)
        self.assertEqual(c["per_class"]["no_vest"]["fn"], 1)


class _RegHandler(BaseHTTPRequestHandler):
    calls: list[dict] = []
    fail_next: list[bool] = []

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        type(self).calls.append({
            "path": self.path, "authorization": self.headers.get("Authorization", ""),
            "body": json.loads(raw.decode("utf-8")) if raw else {},
            "submission_id": self.headers.get("X-Pit-Sentinel-Submission-Id", ""),
        })
        fail = bool(type(self).fail_next and type(self).fail_next.pop(0))
        if fail:
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"message":"platform busy"}')
        else:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"receipt":"ZJ-RSK-2027-0001","status":"accepted"}')

    def log_message(self, *args):  # noqa: D401
        return


class RegulatoryV140Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_auth = app_module.auth
        app_module.auth = AuthManager(rbac_keys={}, jwt_secret="")
        app_module.store = AlertStore(Path(self._tmp.name) / "reg.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        for key in ("PITSENTINEL_REGULATORY_ENDPOINT", "PITSENTINEL_REGULATORY_TOKEN"):
            os.environ.pop(key, None)
        self._server: ThreadingHTTPServer | None = None

    def tearDown(self):
        self._env.stop()
        app_module.auth = self._old_auth
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        self._tmp.cleanup()

    def _start_server(self, fail_next: list[bool] | None = None) -> str:
        _RegHandler.calls = []
        _RegHandler.fail_next = list(fail_next or [])
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _RegHandler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/api/rsk/submit"

    def _seed_alert(self) -> None:
        self.client.post("/api/projects", json={"id": "p-reg", "name": "监管测试项目"})
        r = self.client.post("/api/demo/run/ppe?project_id=p-reg")
        self.assertEqual(r.status_code, 200, r.text)

    def test_not_configured_preview_and_no_fake_submission(self):
        self._seed_alert()
        st = self.client.get("/api/regulatory/status?project_id=p-reg").json()
        self.assertFalse(st["config"]["configured"])
        self.assertGreaterEqual(st["mapped_records"], 1)
        self.assertIsNone(st["latest_submission"])
        # 预览不写历史、不改状态
        prev = self.client.post("/api/regulatory/submit", json={"project_id": "p-reg", "dry_run": True}).json()
        self.assertEqual(prev["status"], "preview")
        self.assertFalse(prev["submitted"])
        self.assertEqual(prev["payload"]["submission_id"], prev["payload"]["submission_id"])
        self.assertEqual(prev["payload"]["record_count"], prev["record_count"])
        self.assertGreaterEqual(prev["record_count"], 1)
        self.assertTrue(all(r["submission_status"] == "not_submitted" for r in prev["payload"]["records"]))
        # 未配置端点：返回 not_configured，不伪造已上报，不写历史
        r = self.client.post("/api/regulatory/submit", json={"project_id": "p-reg"}).json()
        self.assertEqual(r["status"], "not_configured")
        self.assertFalse(r["submitted"])
        self.assertEqual(self.client.get("/api/regulatory/submissions?project_id=p-reg").json()["count"], 0)
        self.assertEqual(self.client.get("/api/regulatory/status?project_id=p-reg").json()["submitted_count"], 0)
        # 非法端点格式明确报 400，不静默当作未配置
        os.environ["PITSENTINEL_REGULATORY_ENDPOINT"] = "ftp://invalid"
        self.assertEqual(self.client.post("/api/regulatory/submit", json={"project_id": "p-reg"}).status_code, 400)

    def test_real_http_submit_success_failure_and_audit(self):
        self._seed_alert()
        url = self._start_server(fail_next=[False, True])
        os.environ["PITSENTINEL_REGULATORY_ENDPOINT"] = url
        os.environ["PITSENTINEL_REGULATORY_TOKEN"] = "test-secret-token"
        # dry_run 即使配置了端点也不发请求
        prev = self.client.post("/api/regulatory/submit", json={"project_id": "p-reg", "dry_run": True}).json()
        self.assertEqual(prev["config"]["token_configured"], True)
        self.assertEqual(len(_RegHandler.calls), 0)
        # 真实提交成功
        r = self.client.post("/api/regulatory/submit", json={"project_id": "p-reg"})
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertEqual(data["status"], "submitted")
        self.assertTrue(data["submitted"])
        self.assertEqual(data["http_status"], 200)
        self.assertIn("ZJ-RSK-2027-0001", data["receipt"])
        self.assertEqual(len(_RegHandler.calls), 1)
        call = _RegHandler.calls[0]
        self.assertEqual(call["authorization"], "Bearer test-secret-token")
        self.assertEqual(call["body"]["record_count"], data["record_count"])
        self.assertEqual(call["body"]["project_id"], "p-reg")
        self.assertEqual(call["submission_id"], data["submission_id"])
        self.assertEqual(call["body"]["submission_id"], data["submission_id"])
        # 历史与状态统计
        subs = self.client.get("/api/regulatory/submissions?project_id=p-reg").json()
        self.assertEqual(subs["count"], 1)
        self.assertEqual(subs["items"][0]["status"], "submitted")
        self.assertTrue(subs["items"][0]["submitted"])
        self.assertEqual(subs["items"][0]["http_status"], 200)
        self.assertNotIn("test-secret-token", json.dumps(subs))
        st = self.client.get("/api/regulatory/status?project_id=p-reg").json()
        self.assertEqual(st["submitted_count"], 1)
        self.assertTrue(st["config"]["configured"])
        self.assertTrue(st["config"]["token_configured"])
        self.assertNotIn("test-secret-token", json.dumps(st))
        # 第二次平台返回 503：记录 failed，不标记 submitted，不覆盖上一次成功历史
        r2 = self.client.post("/api/regulatory/submit", json={"project_id": "p-reg"}).json()
        self.assertEqual(r2["status"], "failed")
        self.assertFalse(r2["submitted"])
        self.assertEqual(r2["http_status"], 503)
        subs2 = self.client.get("/api/regulatory/submissions?project_id=p-reg").json()
        self.assertEqual(subs2["count"], 2)
        self.assertEqual([x["status"] for x in subs2["items"]], ["failed", "submitted"])
        self.assertEqual(self.client.get("/api/regulatory/status?project_id=p-reg").json()["submitted_count"], 1)
        audit = app_module.store.list_audit(limit=20, project_id="p-reg")
        self.assertTrue(any(a["action"] == "regulatory.submit" for a in audit))
        # 未授权写请求被拒绝：viewer 403，无 key 401，admin 可写
        app_module.auth = AuthManager(rbac_keys={
            "admin-key": {"role": "admin", "subject": "admin"},
            "viewer-key": {"role": "viewer", "subject": "viewer"},
        })
        c = TestClient(app_module.app)
        self.assertEqual(c.post("/api/regulatory/submit", json={"project_id": "p-reg"}).status_code, 401)
        self.assertEqual(c.post("/api/regulatory/submit", json={"project_id": "p-reg"},
                                headers={"X-API-Key": "viewer-key"}).status_code, 403)
        ok = c.post("/api/regulatory/submit", json={"project_id": "p-reg"}, headers={"X-API-Key": "admin-key"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(ok.json()["status"], "submitted")

    def test_named_project_access_isolation(self):
        self._seed_alert()
        app_module.auth = AuthManager(rbac_keys={"viewer-key": {"role": "viewer", "subject": "viewer"}})
        c = TestClient(app_module.app)
        r = c.post("/api/regulatory/submit", json={"project_id": "p-reg"}, headers={"X-API-Key": "viewer-key"})
        self.assertEqual(r.status_code, 403)


class Gb28181DigestV140Tests(unittest.TestCase):
    def setUp(self):
        self.dev = "34020000001320000001"
        self.realm = "PitSentinel"

    def _auth(self, password: str, nonce: str, method: str = "REGISTER", nc: str = "00000001",
              cnonce: str = "abc123") -> str:
        from pitsentinel.gb28181_gateway import digest_authorization
        return digest_authorization(self.dev, password, self.realm, nonce,
                                    "sip:34020000002000000001@3402000000", method, "auth", nc, cnonce)

    def _challenge(self, resp: bytes) -> dict:
        from pitsentinel.gb28181_gateway import parse_digest_header
        text = resp.decode("utf-8")
        self.assertIn("SIP/2.0 401 Unauthorized", text)
        line = next(ln for ln in text.split("\r\n") if ln.lower().startswith("www-authenticate:"))
        params = parse_digest_header(line.split(":", 1)[1].strip())
        self.assertEqual(params["realm"], self.realm)
        return params

    def test_digest_challenge_wrong_password_and_success(self):
        from pitsentinel.gb28181_gateway import GB28181Registrar, make_keepalive, make_register
        seen: list[tuple[str, str]] = []
        reg = GB28181Registrar("127.0.0.1", 0, on_heartbeat=lambda d, k: seen.append((d, k)),
                               auth_users={self.dev: "secret"}, realm=self.realm)
        # 1) 无 Authorization → 401 + challenge
        r1 = reg.handle_datagram(make_register(self.dev, "c1"))
        params = self._challenge(r1)
        self.assertEqual(reg.stats.auth_challenges, 1)
        self.assertEqual(reg.stats.register, 0)
        self.assertEqual(seen, [])
        # 2) 错误口令 → 401，不触发心跳，auth_failures 计数
        bad = self._auth("wrong", params["nonce"])
        r2 = reg.handle_datagram(make_register(self.dev, "c1", authorization=bad))
        self.assertIn("SIP/2.0 401 Unauthorized", r2.decode())
        self.assertEqual(reg.stats.auth_failures, 1)
        self.assertEqual(seen, [])
        # 3) 正确摘要 → 200，REGISTER 计入心跳
        good = self._auth("secret", params["nonce"])
        r3 = reg.handle_datagram(make_register(self.dev, "c1", authorization=good))
        self.assertIn("SIP/2.0 200 OK", r3.decode())
        self.assertEqual(reg.stats.register, 1)
        self.assertEqual(seen, [(self.dev, "register")])
        # 4) MESSAGE 同样需要鉴权；用 MESSAGE 方法重算摘要后通过
        r4 = reg.handle_datagram(make_keepalive(self.dev, "k1"))
        kp = self._challenge(r4)
        good_msg = self._auth("secret", kp["nonce"], method="MESSAGE", nc="00000002", cnonce="def456")
        # 把 Authorization 插入 MESSAGE 报文
        raw = make_keepalive(self.dev, "k1").decode()
        raw = raw.replace("CSeq: 2 MESSAGE\r\n", f"CSeq: 2 MESSAGE\r\nAuthorization: {good_msg}\r\n")
        r5 = reg.handle_datagram(raw.encode())
        self.assertIn("SIP/2.0 200 OK", r5.decode())
        self.assertEqual(reg.stats.keepalive, 1)
        self.assertEqual(seen[-1], (self.dev, "keepalive"))
        # 5) 未知 nonce → stale=true 的 401
        stale_auth = self._auth("secret", "deadbeef")
        r6 = reg.handle_datagram(make_register(self.dev, "c2", authorization=stale_auth))
        self.assertIn("stale=true", r6.decode())
        st = reg.status()
        self.assertTrue(st["digest_auth"])
        self.assertEqual(st["auth_mode"], "digest")
        self.assertFalse(st["media_negotiation"])
        self.assertFalse(st["field_validated"])
        self.assertEqual(st["auth_failures"], 2)

    def test_unknown_device_and_disabled_auth_compatibility(self):
        from pitsentinel.gb28181_gateway import GB28181Registrar, make_register
        reg_known = GB28181Registrar("127.0.0.1", 0, known_devices={"34020000001320000002"})
        self.assertIn("404 Not Found", reg_known.handle_datagram(make_register(self.dev, "x1")).decode())
        # 默认不启用 digest auth，既有本地回环调用保持 200 兼容
        reg_open = GB28181Registrar("127.0.0.1", 0)
        self.assertIn("200 OK", reg_open.handle_datagram(make_register(self.dev, "x2")).decode())
        self.assertFalse(reg_open.status()["digest_auth"])
        # 本机 UDP 真实回环：401 → 带摘要重发 → 200
        import socket
        from pitsentinel.gb28181_gateway import parse_digest_header
        reg_udp = GB28181Registrar("127.0.0.1", 0, auth_users={self.dev: "secret"}).start()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.settimeout(2.0)
                s.sendto(make_register(self.dev, "u1"), ("127.0.0.1", reg_udp.port))
                first, _ = s.recvfrom(65535)
                self.assertIn("SIP/2.0 401 Unauthorized", first.decode())
                line = next(ln for ln in first.decode().split("\r\n")
                            if ln.lower().startswith("www-authenticate:"))
                p = parse_digest_header(line.split(":", 1)[1].strip())
                good = self._auth("secret", p["nonce"])
                s.sendto(make_register(self.dev, "u1", authorization=good), ("127.0.0.1", reg_udp.port))
                second, _ = s.recvfrom(65535)
                self.assertIn("SIP/2.0 200 OK", second.decode())
        finally:
            reg_udp.stop()
        self.assertEqual(reg_udp.stats.register, 1)

    def test_gateway_info_endpoint_reflects_digest_support(self):
        self.client = TestClient(app_module.app)
        info = self.client.get("/api/gb28181/gateway").json()
        self.assertIn("可选 SIP Digest 鉴权（401 challenge + MD5 校验）", info["supports"])
        self.assertIn("TCP 传输", info["not_supported"])
        self.assertFalse(info["field_validated"])


if __name__ == "__main__":
    unittest.main()
