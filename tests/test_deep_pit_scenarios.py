import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import app as app_module
from pitsentinel.engine import EngineConfig, RiskEngine
from pitsentinel.schemas import DetectionIn, EnvironmentState, FrameIn
from pitsentinel.store import AlertStore


class DeepPitScenarioApiTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app_module.store = AlertStore(Path(self._tmp.name) / "scenarios.db")
        app_module.LATEST = None
        self.client = TestClient(app_module.app)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, scenario):
        r = self.client.post(f"/api/demo/run/{scenario}")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_edge_scenario_creates_high_edge_alert(self):
        body = self._run("edge")
        events = [e for e in body["events"] if e["rule"] == "edge"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["severity"], "high")
        self.assertEqual(events[0]["title"], "人员临边作业风险")
        self.assertAlmostEqual(events[0]["evidence"]["distance_m"], 1.4, places=1)
        self.assertIn("A-", body["alerts"][0]["id"])

    def test_ppe_scenario_creates_helmet_and_vest_alerts(self):
        body = self._run("ppe")
        events = [e for e in body["events"] if e["rule"] == "ppe"]
        self.assertEqual(len(events), 2)
        titles = {e["title"] for e in events}
        self.assertTrue(any("未佩戴安全帽" in t for t in titles))
        self.assertTrue(any("未穿反光背心" in t for t in titles))
        self.assertTrue(all(e["severity"] == "high" for e in events))
        self.assertTrue(all(e["evidence"]["nearest_machine_distance_m"] == 4.2 for e in events))

    def test_surcharge_scenario_fuses_settlement(self):
        body = self._run("surcharge")
        surcharge = [e for e in body["events"] if e["rule"] == "surcharge"]
        self.assertEqual(len(surcharge), 1)
        self.assertEqual(surcharge[0]["severity"], "high")
        self.assertIn("地表沉降", surcharge[0]["title"])
        self.assertTrue(surcharge[0]["evidence"]["settlement_abnormal"])
        self.assertAlmostEqual(surcharge[0]["evidence"]["surcharge_kpa"], 28.0)
        self.assertIn("sensor", {e["rule"] for e in body["events"]})

    def test_rain_scenario_creates_rainstorm_and_groundwater_events(self):
        body = self._run("rain")
        rules = {e["rule"] for e in body["events"]}
        self.assertIn("rain", rules)
        self.assertIn("sensor", rules)
        rain = next(e for e in body["events"] if e["rule"] == "rain")
        self.assertEqual(rain["severity"], "high")
        self.assertAlmostEqual(rain["evidence"]["groundwater_rate_m_1h"], 0.62)
        self.assertIn("防汛", rain["suggestion"])

    def test_surcharge_persists_sensor_overview(self):
        self._run("surcharge")
        overview = self.client.get("/api/sensors/overview").json()
        db04 = next(it for it in overview["items"] if it["sensor_id"] == "DB-04")
        self.assertAlmostEqual(db04["value"], 24.0, places=1)
        self.assertAlmostEqual(db04["threshold"], 20.0, places=1)
        self.assertEqual(db04["status"], "超限")

    def test_graph_exposes_r5_to_r8_rules(self):
        graph = self.client.get("/api/graph?domain=deep_pit").json()
        rule_ids = {n["id"] for n in graph["nodes"] if n.get("kind") == "rule"}
        for rule in ("edge", "ppe", "surcharge", "rain"):
            self.assertIn(f"rule:deep_pit:{rule}", rule_ids)

    def test_thresholds_api_roundtrip_and_rollback(self):
        before = self.client.get("/api/config/thresholds").json()["config"]
        payload = {
            "machine_distance_m": before["machine_distance_m"],
            "swing_radius_m": before["swing_radius_m"],
            "ramp_max_slope_ratio": before["ramp_max_slope_ratio"],
            "ramp_speed_kmh": before["ramp_speed_kmh"],
            "ramp_offset_m": before["ramp_offset_m"],
            "axial_rate_1h_pct": before["axial_rate_1h_pct"],
            "anchor_rate_1h_pct": before["anchor_rate_1h_pct"],
            "settlement_warn_mm": before["settlement_warn_mm"],
            "groundwater_rate_1h_m": before["groundwater_rate_1h_m"],
            "surcharge_kpa": 26.5,
            "surcharge_min_distance_m": 2.5,
            "edge_person_distance_m": 3.5,
        }
        try:
            saved = self.client.put("/api/config/thresholds", json=payload)
            self.assertEqual(saved.status_code, 200, saved.text)
            saved_cfg = saved.json()["config"]
            self.assertEqual(saved_cfg["surcharge_kpa"], 26.5)
            self.assertEqual(saved_cfg["surcharge_min_distance_m"], 2.5)
            self.assertEqual(saved_cfg["edge_person_distance_m"], 3.5)
            current_payload = self.client.get("/api/config/thresholds").json()
            current = current_payload["config"]
            self.assertEqual(current["surcharge_kpa"], 26.5)
            # PUT 会先写入默认基线版本，再写入本次修改版本；回滚到最早的基线
            baseline_id = min(v["id"] for v in current_payload["versions"])
            rolled = self.client.post(f"/api/config/thresholds/rollback/{baseline_id}", json={})
            self.assertEqual(rolled.status_code, 200, rolled.text)
            restored = rolled.json()["config"]
            self.assertEqual(restored["surcharge_kpa"], before["surcharge_kpa"])
            self.assertEqual(restored["edge_person_distance_m"], before["edge_person_distance_m"])
        finally:
            for key in ("surcharge_kpa", "surcharge_min_distance_m", "edge_person_distance_m"):
                setattr(app_module.engine.config, key, float(before[key]))

    def test_identical_frames_do_not_duplicate_evidence_snapshot(self):
        frame = self.client.get("/api/demo/cross").json()
        first = self.client.post("/api/frames", json=frame)
        self.assertEqual(first.status_code, 200, first.text)
        alert_id = first.json()["alerts"][0]["id"]
        second = self.client.post("/api/frames", json={**frame, "timestamp": frame["timestamp"] + 0.1})
        self.assertEqual(second.status_code, 200, second.text)
        bundle = self.client.get(f"/api/alerts/{alert_id}/evidence").json()
        self.assertEqual(len(bundle["snapshots"]), 1)
        # 阈值间隔设为 0 后，相同证据也按时间间隔写入新快照
        old_interval = app_module.EVIDENCE_MIN_INTERVAL_S
        app_module.EVIDENCE_MIN_INTERVAL_S = 0.0
        try:
            third = self.client.post("/api/frames", json={**frame, "timestamp": frame["timestamp"] + 0.2})
            self.assertEqual(third.status_code, 200, third.text)
            bundle2 = self.client.get(f"/api/alerts/{alert_id}/evidence").json()
            self.assertEqual(len(bundle2["snapshots"]), 2)
        finally:
            app_module.EVIDENCE_MIN_INTERVAL_S = old_interval

    def test_existing_scenarios_keep_working(self):
        for scenario, expected in [("cross", "cross"), ("intrusion", "intrusion"), ("ramp", "ramp"), ("sensor", "sensor")]:
            body = self._run(scenario)
            self.assertIn(expected, {e["rule"] for e in body["events"]})


class DeepPitRuleUnitTests(unittest.TestCase):
    def test_edge_without_person_is_medium(self):
        frame = FrameIn(
            camera_id="CAM-01", timestamp=1.0, environment=EnvironmentState(stage="earthwork"),
            detections=[DetectionIn(track_id="EDGE-01", label="guardrail_missing", confidence=0.9, bbox=(10, 10, 100, 100), world_xy=(4.0, 2.0))],
        )
        result = RiskEngine().process(frame)
        edge = next(e for e in result["events"] if e["rule"] == "edge")
        self.assertEqual(edge["severity"], "medium")
        self.assertFalse(edge["evidence"]["near_person"])

    def test_low_light_missing_vest_upgrades_without_machine(self):
        frame = FrameIn(
            camera_id="CAM-03", timestamp=1.0, environment=EnvironmentState(stage="earthwork", low_light=True),
            detections=[DetectionIn(track_id="P-20", label="no_vest", confidence=0.92, bbox=(10, 10, 80, 160), world_xy=(20.0, 0.0))],
        )
        result = RiskEngine().process(frame)
        event = next(e for e in result["events"] if e["rule"] == "ppe")
        self.assertEqual(event["severity"], "high")
        self.assertTrue(event["evidence"]["low_light"])
        self.assertIsNone(event["evidence"]["nearest_machine_distance_m"])

    def test_surcharge_threshold_is_configurable(self):
        frame = FrameIn(
            camera_id="CAM-01", timestamp=1.0,
            environment=EnvironmentState(stage="earthwork", surcharge_kpa=28.0, surcharge_distance_m=3.0),
        )
        self.assertTrue(self._surcharge_events(RiskEngine(), frame))
        self.assertFalse(self._surcharge_events(RiskEngine(EngineConfig(surcharge_kpa=30.0)), frame))

    @staticmethod
    def _surcharge_events(engine, frame):
        return [e for e in engine.process(frame)["events"] if e["rule"] == "surcharge"]

    def test_surcharge_without_settlement_is_medium(self):
        frame = FrameIn(
            camera_id="CAM-01", timestamp=1.0,
            environment=EnvironmentState(stage="earthwork", surcharge_kpa=25.0, surcharge_distance_m=1.2),
        )
        result = RiskEngine().process(frame)
        surcharge = next(e for e in result["events"] if e["rule"] == "surcharge")
        self.assertEqual(surcharge["severity"], "medium")
        self.assertFalse(surcharge["evidence"]["settlement_abnormal"])
