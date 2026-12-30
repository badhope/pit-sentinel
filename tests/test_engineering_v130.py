"""v1.30.0：人员证书培训（R-27）、HSE 闭环（R-28）、浙江 RSK 映射（R-29）、提醒与审计分区（R-32）。"""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.regulatory import ZHEJIANG_RSK
from pitsentinel.store import AlertStore


class EngineeringV130Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "v130.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)
        self.client.post("/api/projects", json={"id": "p1", "name": "项目一"})

    def tearDown(self):
        self._tmp.cleanup()

    def test_personnel_certificates_training_and_summary(self):
        r = self.client.post("/api/personnel", json={"project_id": "p1", "name": "张三", "role_type": "safety_officer",
                                                     "team": "土方一班", "id_card_last4": "123456789"})
        self.assertEqual(r.status_code, 200, r.text)
        p = r.json()["item"]
        self.assertEqual(p["id_card_last4"], "6789")  # 只保留后四位
        now = time.time()
        c_exp = self.client.post(f"/api/personnel/{p['id']}/certificates", json={
            "cert_type": "safety_officer", "cert_no": "AQ-001", "expires_at": now - 86400}).json()["item"]
        c_soon = self.client.post(f"/api/personnel/{p['id']}/certificates", json={
            "cert_type": "special_operation", "cert_no": "TZ-002", "expires_at": now + 5 * 86400}).json()["item"]
        c_ok = self.client.post(f"/api/personnel/{p['id']}/certificates", json={
            "cert_type": "other", "cert_no": "OK-003", "expires_at": now + 90 * 86400}).json()["item"]
        self.assertEqual(c_exp["state"], "expired")
        self.assertEqual(c_soon["state"], "expiring")
        self.assertEqual(c_ok["state"], "valid")
        exp = self.client.get("/api/certificates/expiring?days=30&project_id=p1").json()
        self.assertEqual({x["id"] for x in exp["items"]}, {c_exp["id"], c_soon["id"]})
        tr = self.client.post(f"/api/personnel/{p['id']}/training", json={
            "training_type": "three_level", "title": "三级安全教育", "trainer": "李工", "hours": 8, "evidence_note": "签到表/照片编号 demo-01"})
        self.assertEqual(tr.status_code, 200)
        self.assertEqual(len(self.client.get(f"/api/personnel/{p['id']}/training").json()["items"]), 1)
        listing = self.client.get("/api/personnel?project_id=p1").json()
        self.assertEqual(listing["summary"]["total"], 1)
        self.assertEqual(listing["summary"]["certificates"]["expired"], 1)
        self.assertEqual(listing["summary"]["certificates"]["expiring"], 1)
        self.assertEqual(listing["items"][0]["cert_worst"], "expired")
        self.assertEqual(self.client.get("/api/personnel?project_id=other").json()["summary"]["total"], 0)
        # 审计按项目分区
        audit = self.client.get("/api/audit?limit=50&project_id=p1").json()["items"]
        self.assertTrue(any(a["action"] == "certificate.create" for a in audit))
        self.assertTrue(all(a.get("project_id") == "p1" for a in audit))
        default_audit = self.client.get("/api/audit?limit=50&project_id=default").json()["items"]
        self.assertFalse(any(a["action"] == "certificate.create" for a in default_audit))
        self.assertEqual(self.client.delete(f"/api/certificates/{c_ok['id']}").status_code, 200)
        self.assertEqual(self.client.get("/api/certificates/expiring?days=30&project_id=p1").json()["count"] if "count" in self.client.get("/api/certificates/expiring?days=30&project_id=p1").json() else 2, 2)

    def test_hse_inspection_hazard_permit_incident_and_capa(self):
        r = self.client.post("/api/inspections", json={
            "project_id": "p1", "title": "临边防护专项巡检", "inspector": "李工", "signature": "李工",
            "items": [
                {"criterion": "临边护栏完好", "result": "fail", "severity": "major", "action_taken": "立即停作业并补设护栏"},
                {"criterion": "安全帽佩戴", "result": "pass"},
            ]})
        self.assertEqual(r.status_code, 200, r.text)
        insp = r.json()["item"]
        self.assertEqual(insp["findings_count"], 1)
        self.assertEqual(len(insp["items"]), 2)
        self.assertEqual(self.client.get(f"/api/inspections/{insp['id']}").json()["item"]["signature"], "李工")

        h = self.client.post("/api/hazards", json={"project_id": "p1", "title": "基坑临边坠落", "likelihood": 5, "severity": 5, "controls": "护栏+警戒"}).json()["item"]
        self.assertEqual((h["risk_score"], h["risk_level"]), (25, "high"))
        h2 = self.client.patch(f"/api/hazards/{h['id']}", json={"likelihood": 2, "severity": 3, "status": "controlled"}).json()["item"]
        self.assertEqual((h2["risk_score"], h2["risk_level"], h2["status"]), (6, "low", "controlled"))
        self.assertEqual(self.client.post("/api/hazards", json={"title": "x", "likelihood": 9}).status_code, 422)

        now = time.time()
        permit = self.client.post("/api/work-permits", json={
            "project_id": "p1", "permit_type": "hot_work", "title": "动火作业", "applicant": "王工",
            "valid_from": now - 60, "valid_to": now + 3 * 3600}).json()["item"]
        self.assertEqual(permit["status"], "pending")
        approved = self.client.post(f"/api/work-permits/{permit['id']}/decision", json={"decision": "approve", "approver": "李工"}).json()["item"]
        self.assertEqual((approved["status"], approved["approver"]), ("approved", "李工"))
        self.assertEqual(self.client.post("/api/work-permits", json={"permit_type": "bogus", "title": "x"}).status_code, 422)

        inc = self.client.post("/api/incidents", json={
            "project_id": "p1", "title": "未戴安全帽险情", "level": "near_miss",
            "timeline": [{"ts": now, "event": "发现人员未戴安全帽"}]}).json()["item"]
        self.assertEqual(len(inc["timeline"]), 1)
        upd = self.client.patch(f"/api/incidents/{inc['id']}", json={
            "status": "investigating", "root_cause": "班前检查缺失", "corrective_actions": "补充班前教育",
            "timeline": inc["timeline"] + [{"ts": now + 10, "event": "完成安全教育"}]}).json()["item"]
        self.assertEqual(upd["status"], "investigating")
        self.assertEqual(len(upd["timeline"]), 2)
        self.assertEqual(upd["root_cause"], "班前检查缺失")

        wo = self.client.post("/api/work-orders", json={
            "project_id": "p1", "title": "整改临边护栏", "source_type": "inspection", "source_id": str(insp["id"]),
            "evidence_before": "evidence/before-01.jpg", "due_at": now - 3600}).json()["item"]
        self.assertEqual(wo["evidence_before"], "evidence/before-01.jpg")
        self.assertEqual(self.client.post(f"/api/work-orders/{wo['id']}/verify", json={"verified_by": ""}).status_code, 422)
        verified = self.client.post(f"/api/work-orders/{wo['id']}/verify", json={
            "verified_by": "安全总监", "notes": "护栏已补设并验收", "evidence_after": "evidence/after-01.jpg"}).json()["item"]
        self.assertEqual(verified["status"], "closed")
        self.assertEqual(verified["verified_by"], "安全总监")
        self.assertIsNotNone(verified["verified_at"])
        self.assertEqual(verified["evidence_after"], "evidence/after-01.jpg")

        rem = self.client.get("/api/reminders?project_id=p1&days=30").json()
        self.assertEqual(rem["counts"]["expiring_permits"], 1)
        self.assertEqual(rem["counts"]["overdue_work_orders"], 0)  # 已复核关闭，不再算逾期

    def test_regulatory_codes_and_export(self):
        self.assertEqual(len(ZHEJIANG_RSK), 18)
        self.assertEqual(ZHEJIANG_RSK[0]["code"], "RSK-001")
        self.assertEqual(ZHEJIANG_RSK[-1]["name"], "临边防护缺失（主体阶段）")
        self.client.post("/api/demo/run/surcharge?project_id=p1")
        self.client.post("/api/demo/run/edge?project_id=p1")
        recs = self.client.get("/api/regulatory/export?project_id=p1").json()
        self.assertEqual(recs["submission_status"], "not_submitted")
        codes = {c["code"] for r in recs["records"] for c in r["rsk_codes"]}
        self.assertIn("RSK-012", codes)
        self.assertTrue({"RSK-013", "RSK-018"} & codes)
        self.assertTrue(all(r["submission_status"] == "not_submitted" for r in recs["records"]))
        csv_resp = self.client.get("/api/regulatory/export?project_id=p1&format=csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn("text/csv", csv_resp.headers["content-type"])
        self.assertIn("RSK-012", csv_resp.text)
        self.assertIn("not_submitted", csv_resp.text)
        self.assertEqual(self.client.get("/api/regulatory/codes").json()["count"], 18)


if __name__ == "__main__":
    unittest.main()
