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


class _FakeSMTP:
    sent = []
    def __init__(self, host, port, timeout=5):
        self.host, self.port = host, port
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def starttls(self):
        self.tls = True
    def login(self, user, pwd):
        self.user = user
    def send_message(self, msg):
        type(self).sent.append((self.host, self.port, msg["Subject"], msg.get_content()))


class EmailNotifyTests(unittest.TestCase):
    def test_email_payload_and_send_with_fake_smtp(self):
        from pitsentinel.notify import EmailNotifier, build_alert_email
        _FakeSMTP.sent.clear()
        alert = {"id": "A-9", "dedupe_key": "ek1", "rule": "R6", "severity": "high", "title": "未戴安全帽",
                 "camera_id": "CAM-03", "domain": "deep_pit", "detail": "人员未戴安全帽", "suggestion": "立即整改",
                 "confidence": 0.91, "created_at": 1700000000.0}
        msg = build_alert_email(alert, "from@example.com", ["to@example.com"])
        self.assertIn("R6", msg["Subject"])
        self.assertIn("未戴安全帽", msg.get_content())
        notifier = EmailNotifier(host="smtp.example.com", port=587, username="u@example.com", password="p",
                                 recipients=["to@example.com"], smtp_factory=_FakeSMTP, cooldown_s=60)
        self.assertTrue(notifier.enabled)
        self.assertEqual(notifier.notify_sync([alert]), 1)
        self.assertEqual(notifier.notify_sync([alert]), 0)
        self.assertEqual(_FakeSMTP.sent[0][0], "smtp.example.com")
        self.assertIn("R6", _FakeSMTP.sent[0][2])
        self.assertFalse(EmailNotifier().enabled)
