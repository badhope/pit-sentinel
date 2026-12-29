import json
import unittest

import httpx

from pitsentinel.notify import WebhookNotifier


class NotifyTests(unittest.TestCase):
    def test_webhook_payload_and_cooldown(self):
        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen.append(json.loads(request.content.decode()))
            return httpx.Response(200, json={"ok": True})

        notifier = WebhookNotifier(urls=["https://hook.example/a"], cooldown_s=60,
                                  transport=httpx.MockTransport(handler))
        alert = {"id": "A-1", "dedupe_key": "k1", "rule": "R1", "severity": "high", "title": "t", "evidence": {"x": 1}}
        self.assertEqual(notifier.notify_sync([alert]), 1)
        self.assertEqual(notifier.notify_sync([alert]), 0)  # 冷却期内不重复发
        self.assertEqual(seen[0]["event"], "alert")
        self.assertEqual(seen[0]["source"], "pitsentinel")
        self.assertEqual(seen[0]["alert"]["id"], "A-1")
        self.assertEqual(seen[0]["alert"]["evidence"], {"x": 1})

    def test_failed_notify_does_not_raise_and_disabled_is_noop(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        notifier = WebhookNotifier(urls=["https://hook.example/a"], transport=httpx.MockTransport(handler))
        self.assertEqual(notifier.notify_sync([{"id": "A-2", "dedupe_key": "k2"}]), 0)
        self.assertFalse(WebhookNotifier(urls=[]).enabled)
        self.assertEqual(WebhookNotifier(urls=[]).notify_sync([{"id": "A-3", "dedupe_key": "k3"}]), 0)


if __name__ == "__main__":
    unittest.main()
