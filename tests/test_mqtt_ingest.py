"""R-07 MQTT 接入：消息校验、fake client 订阅与统一帧入口测试（不依赖真实 broker）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from pitsentinel.mqtt_ingest import MQTTIngestor, mask_url, parse_sensor_payload
from pitsentinel.schemas import SensorReading


class FakeMessage:
    def __init__(self, topic, payload):
        self.topic = topic
        self.payload = payload


class FakeClient:
    def __init__(self, subscribe_rc=0):
        self.subscribe_rc = subscribe_rc
        self.on_connect = None
        self.on_message = None
        self.on_disconnect = None
        self.connected_to = None
        self.subscribed = None
        self.loop_started = False
        self.loop_stopped = False
        self.disconnected = False
        self.auth = None

    def username_pw_set(self, username, password=None):
        self.auth = (username, password)

    def connect(self, host, port, keepalive=30):
        self.connected_to = (host, port, keepalive)

    def loop_start(self):
        self.loop_started = True
        if self.on_connect:
            self.on_connect(self, None, None, 0)

    def loop_stop(self):
        self.loop_stopped = True

    def disconnect(self):
        self.disconnected = True

    def subscribe(self, topic):
        self.subscribed = topic
        return (0, 0) if self.subscribe_rc == 0 else self.subscribe_rc


class MqttIngestTests(unittest.TestCase):
    def test_parse_single_list_and_wrapper(self):
        single = parse_sensor_payload('{"sensor_id":"ZL-01","kind":"axial_force","value":3800,"unit":"kN"}')
        self.assertEqual(len(single), 1)
        self.assertEqual(single[0].sensor_id, "ZL-01")
        self.assertIsNotNone(single[0].timestamp)
        many = parse_sensor_payload({"readings": [
            {"sensor_id": "S1", "kind": "groundwater_level", "value": -4.8},
            {"sensor_id": "S2", "kind": "settlement", "value": 18.2, "timestamp": 1700000000},
        ]})
        self.assertEqual([r.sensor_id for r in many], ["S1", "S2"])
        self.assertEqual(many[1].timestamp, 1700000000)

    def test_parse_rejects_invalid_messages(self):
        with self.assertRaises(ValueError):
            parse_sensor_payload("not-json")
        with self.assertRaises(ValueError):
            parse_sensor_payload({"readings": []})
        with self.assertRaises(ValueError):
            parse_sensor_payload({"kind": "axial_force", "value": 1})

    def test_mask_url_hides_credentials(self):
        self.assertEqual(mask_url("mqtt://user:pass@broker.example:1883/topic"), "mqtt://***@broker.example:1883/topic")
        self.assertEqual(mask_url("mqtt://broker.example:1883"), "mqtt://broker.example:1883")

    def test_fake_client_connects_subscribes_and_dispatches(self):
        received = []
        fake = FakeClient()
        ing = MQTTIngestor(
            url="mqtt://broker.local:1883", topic="pitsentinel/sensors/+",
            client_id="unit-test", on_readings=received.extend,
            client_factory=lambda: fake,
        )
        self.assertTrue(ing.start())
        self.assertEqual(fake.connected_to, ("broker.local", 1883, 30))
        self.assertEqual(fake.subscribed, "pitsentinel/sensors/+")
        self.assertTrue(ing.status()["connected"])
        self.assertTrue(ing.status()["started"])
        payload = json.dumps([{"sensor_id": "SW-02", "kind": "groundwater_level", "value": -4.2}])
        ing._on_message(fake, None, FakeMessage("pitsentinel/sensors/SW-02", payload.encode()))
        self.assertEqual(len(received), 1)
        self.assertIsInstance(received[0], SensorReading)
        self.assertEqual(received[0].value, -4.2)
        self.assertEqual(ing.messages_received, 1)
        self.assertEqual(ing.readings_received, 1)
        # 非法消息只计数，不中断回调/连接
        ing._on_message(fake, None, FakeMessage("pitsentinel/sensors/x", b"{bad"))
        self.assertEqual(ing.parse_errors, 1)
        self.assertEqual(len(received), 1)
        ing.stop()
        self.assertFalse(ing.status()["started"])
        self.assertTrue(fake.loop_stopped)
        self.assertTrue(fake.disconnected)

    def test_mqtt_readings_enter_unified_frame_pipeline(self):
        import app as app_module
        from pitsentinel.store import AlertStore

        tmp = tempfile.TemporaryDirectory()
        try:
            old_store, old_latest = app_module.store, app_module.LATEST
            app_module.store = AlertStore(Path(tmp.name) / "mqtt.db")
            app_module.LATEST = None
            readings = [SensorReading(
                sensor_id="ZL-03", kind="axial_force", value=3950.0, unit="kN",
                threshold=3800.0, rate_1h_pct=8.2, timestamp=1700000000.0,
            )]
            result = app_module._apply_mqtt_readings(readings)
            self.assertEqual(result.get("camera_id"), "MQTT")
            self.assertTrue(any(e.get("rule") == "sensor" for e in result.get("events", [])))
            self.assertIsNotNone(app_module.LATEST)
            self.assertEqual(app_module.LATEST.get("camera_id"), "MQTT")
            app_module.store, app_module.LATEST = old_store, old_latest
        finally:
            tmp.cleanup()

    def test_from_env_disabled_without_url(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PITSENTINEL_MQTT_URL", None)
            self.assertIsNone(MQTTIngestor.from_env())


if __name__ == "__main__":
    unittest.main()
