"""告警外发通知（参考 Construction-PPE-Detection AlertDispatcher 的 webhook 通道）。

环境变量：
- PITSENTINEL_ALERT_WEBHOOK_URL：一个或多个 webhook 地址，逗号分隔；为空则关闭
- PITSENTINEL_ALERT_WEBHOOK_TIMEOUT：单次请求超时秒数，默认 3
- PITSENTINEL_ALERT_WEBHOOK_COOLDOWN_S：同一 dedupe_key 最小重发间隔秒数，默认 30
"""
from __future__ import annotations

import os
import threading
import time
from typing import Any

import httpx


class WebhookNotifier:
    def __init__(
        self,
        urls: list[str] | None = None,
        timeout: float = 3.0,
        cooldown_s: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.urls = [u.strip() for u in (urls or []) if u.strip()]
        self.timeout = float(timeout)
        self.cooldown_s = max(0.0, float(cooldown_s))
        self._transport = transport
        self._last_sent: dict[str, float] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "WebhookNotifier":
        raw = os.environ.get("PITSENTINEL_ALERT_WEBHOOK_URL", "")
        urls = [u.strip() for u in raw.split(",") if u.strip()]
        try:
            timeout = float(os.environ.get("PITSENTINEL_ALERT_WEBHOOK_TIMEOUT", "3"))
        except ValueError:
            timeout = 3.0
        try:
            cooldown = float(os.environ.get("PITSENTINEL_ALERT_WEBHOOK_COOLDOWN_S", "30"))
        except ValueError:
            cooldown = 30.0
        return cls(urls=urls, timeout=timeout, cooldown_s=cooldown)

    @property
    def enabled(self) -> bool:
        return bool(self.urls)

    @staticmethod
    def build_payload(alert: dict[str, Any]) -> dict[str, Any]:
        return {
            "source": "pitsentinel",
            "event": "alert",
            "alert": {
                "id": alert.get("id"), "dedupe_key": alert.get("dedupe_key"),
                "camera_id": alert.get("camera_id"), "domain": alert.get("domain"),
                "rule": alert.get("rule"), "severity": alert.get("severity"),
                "title": alert.get("title"), "detail": alert.get("detail"),
                "suggestion": alert.get("suggestion"), "confidence": alert.get("confidence"),
                "status": alert.get("status"), "created_at": alert.get("created_at"),
                "updated_at": alert.get("updated_at"), "evidence": alert.get("evidence", {}),
            },
        }

    def _filter_cooldown(self, alerts: list[dict[str, Any]], now: float | None = None) -> list[dict[str, Any]]:
        now = time.time() if now is None else now
        out: list[dict[str, Any]] = []
        with self._lock:
            for alert in alerts:
                key = str(alert.get("dedupe_key") or alert.get("id") or "")
                if not key:
                    continue
                last = self._last_sent.get(key)
                if last is not None and self.cooldown_s > 0 and now - last < self.cooldown_s:
                    continue
                self._last_sent[key] = now
                out.append(alert)
        return out

    def notify_sync(self, alerts: list[dict[str, Any]]) -> int:
        """同步发送，返回成功接收的 webhook 请求次数（无 URL 或失败返回 0）。"""
        if not self.enabled or not alerts:
            return 0
        pending = self._filter_cooldown(alerts)
        if not pending:
            return 0
        delivered = 0
        client_kwargs: dict[str, Any] = {"timeout": self.timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        with httpx.Client(**client_kwargs) as client:
            for alert in pending:
                payload = self.build_payload(alert)
                for url in self.urls:
                    try:
                        resp = client.post(url, json=payload)
                        if 200 <= resp.status_code < 300:
                            delivered += 1
                    except httpx.HTTPError:
                        continue
        return delivered

    def notify(self, alerts: list[dict[str, Any]]) -> bool:
        """非阻塞后台线程发送，避免阻塞帧上报/摄像头推理线程。"""
        if not self.enabled or not alerts:
            return False
        threading.Thread(target=self.notify_sync, args=(list(alerts),), daemon=True, name="pitsentinel-webhook").start()
        return True
