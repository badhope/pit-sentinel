import unittest

from pitsentinel.temporal import EventGate


def _event(key="CAM-01:cross:EX-01:TR-03"):
    return {
        "rule": "cross",
        "severity": "high",
        "title": "机械交叉",
        "dedupe_key": key,
        "evidence": {"distance_m": 3.2},
    }


class EventGateTests(unittest.TestCase):
    def test_requires_consecutive_frames_before_emit(self):
        gate = EventGate(confirm_frames=3, cooldown_seconds=10.0)
        self.assertEqual(gate.filter([_event()], now=1000.0), [])
        self.assertEqual(gate.filter([_event()], now=1000.1), [])
        out = gate.filter([_event()], now=1000.2)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["evidence"]["temporal"]["hits"], 3)
        self.assertEqual(out[0]["evidence"]["temporal"]["confirm_frames"], 3)
        # input event must not be mutated
        self.assertNotIn("temporal", _event()["evidence"])

    def test_cooldown_blocks_duplicate_emit_then_allows_again(self):
        gate = EventGate(confirm_frames=2, cooldown_seconds=10.0)
        self.assertEqual(gate.filter([_event()], now=100.0), [])
        self.assertEqual(len(gate.filter([_event()], now=100.1)), 1)
        self.assertEqual(gate.filter([_event()], now=105.0), [])
        self.assertEqual(gate.filter([_event()], now=109.9), [])
        self.assertEqual(len(gate.filter([_event()], now=110.2)), 1)

    def test_missing_beyond_ttl_resets_streak_and_prunes_state(self):
        gate = EventGate(confirm_frames=3, cooldown_seconds=0.0, state_ttl_seconds=60.0)
        gate.filter([_event()], now=0.0)
        gate.filter([_event()], now=1.0)
        self.assertEqual(gate.stats()["tracked_keys"], 1)
        self.assertEqual(gate.filter([], now=100.0), [])
        self.assertEqual(gate.stats()["tracked_keys"], 0)
        # streak restarts from zero after TTL expiry
        self.assertEqual(gate.filter([_event()], now=101.0), [])
        self.assertEqual(gate.filter([_event()], now=102.0), [])
        self.assertEqual(len(gate.filter([_event()], now=103.0)), 1)

    def test_multiple_keys_are_independent(self):
        gate = EventGate(confirm_frames=2, cooldown_seconds=5.0)
        a, b = _event("k1"), _event("k2")
        gate.filter([a], now=1.0)
        out = gate.filter([a, b], now=2.0)
        self.assertEqual([e["dedupe_key"] for e in out], ["k1"])

    def test_event_without_dedupe_key_passes_through(self):
        gate = EventGate(confirm_frames=3)
        ev = _event("")
        self.assertEqual(len(gate.filter([ev], now=1.0)), 1)

    def test_invalid_config_rejected(self):
        with self.assertRaises(ValueError):
            EventGate(confirm_frames=0)
        with self.assertRaises(ValueError):
            EventGate(cooldown_seconds=-1)


if __name__ == "__main__":
    unittest.main()
