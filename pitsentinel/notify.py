"""告警外发通知（参考 Construction-PPE-Detection AlertDispatcher 的 webhook 通道）。

环境变量：
- PITSENTINEL_ALERT_WEBHOOK_URL：一个或多个 webhook 地址，逗号分隔；为空则关闭
- PITSENTINEL_ALERT_WEBHOOK_TIMEOUT：单次请求超时秒数，默认 3
- PITSENTINEL_ALERT_WEBHOOK_COOLDOWN_S：同一 dedupe_key 最小重发间隔秒数，默认 30
"""
from __future__ import annotations

import os
import threading
from email.message import EmailMessage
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
        """只筛选可发送告警，不提前写入冷却表；发送成功后再 _mark_sent。"""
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
                out.append(alert)
        return out

    def _mark_sent(self, alert: dict[str, Any], now: float | None = None) -> None:
        now = time.time() if now is None else now
        key = str(alert.get("dedupe_key") or alert.get("id") or "")
        if key:
            with self._lock:
                self._last_sent[key] = now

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
                alert_delivered = False
                for url in self.urls:
                    try:
                        resp = client.post(url, json=payload)
                        if 200 <= resp.status_code < 300:
                            delivered += 1
                            alert_delivered = True
                    except httpx.HTTPError:
                        continue
                # 失败不占用冷却时间，给临时故障留出重试机会
                if alert_delivered:
                    self._mark_sent(alert)
        return delivered

    def notify(self, alerts: list[dict[str, Any]]) -> bool:
        """非阻塞后台线程发送，避免阻塞帧上报/摄像头推理线程。"""
        if not self.enabled or not alerts:
            return False
        threading.Thread(target=self.notify_sync, args=(list(alerts),), daemon=True, name="pitsentinel-webhook").start()
        return True


# ===== Email 通道（参考 Construction-PPE-Detection EmailHandler，使用标准库 SMTP） =====


def _header_safe(value: Any) -> str:
    """清除邮件头中的 CR/LF，避免标题/配置带换行导致 EmailMessage 抛错或头注入。"""
    return " ".join(str(value if value is not None else "").replace("\r", " ").replace("\n", " ").split())


def build_alert_email(alert: dict[str, Any], sender: str, recipients: list[str]) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = _header_safe(
        f"[基坑哨兵] [{alert.get('severity', 'unknown')}] {alert.get('rule', '')} · {alert.get('title', '')}"
    )
    msg["From"] = _header_safe(sender)
    msg["To"] = ", ".join(_header_safe(x) for x in recipients)
    created = alert.get("created_at")
    if created is None:
        created_text = str(created)
    else:
        try:
            created_text = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(created)))
        except (TypeError, ValueError, OverflowError, OSError):
            created_text = str(created)
    body = "\n".join([
        "基坑哨兵 · 深基坑施工现场安全智能检测 告警通知",
        f"告警编号：{alert.get('id', '')}",
        f"规则：{alert.get('rule', '')}    风险等级：{alert.get('severity', '')}",
        f"摄像头：{alert.get('camera_id', '')}    工程域：{alert.get('domain', '')}",
        f"时间：{created_text}    置信度：{alert.get('confidence', '')}",
        f"标题：{alert.get('title', '')}",
        f"详情：{alert.get('detail', '')}",
        f"处置建议：{alert.get('suggestion', '')}",
        "请登录系统查看证据快照并完成确认/处置闭环。",
    ])
    msg.set_content(body)
    return msg


class EmailNotifier:
    """SMTP 邮件通知：环境变量 PITSENTINEL_SMTP_HOST/PORT/USER/PASSWORD/FROM/TO 配置后启用。"""

    def __init__(
        self,
        host: str = "",
        port: int = 587,
        username: str = "",
        password: str = "",
        sender: str = "",
        recipients: list[str] | None = None,
        use_tls: bool = True,
        smtp_factory: Any = None,
        cooldown_s: float = 30.0,
    ) -> None:
        self.host = host.strip()
        self.port = int(port)
        self.username = username
        self.password = password
        self.sender = sender or username
        self.recipients = [r.strip() for r in (recipients or []) if r.strip()]
        self.use_tls = use_tls
        self._smtp_factory = smtp_factory
        self.cooldown_s = max(0.0, float(cooldown_s))
        self._last_sent: dict[str, float] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "EmailNotifier":
        def _float(name: str, default: float) -> float:
            try:
                return float(os.environ.get(name, str(default)))
            except ValueError:
                return default

        recipients = [x.strip() for x in os.environ.get("PITSENTINEL_ALERT_EMAIL_TO", "").split(",") if x.strip()]
        try:
            port = int(os.environ.get("PITSENTINEL_SMTP_PORT", "587"))
        except ValueError:
            port = 587
        return cls(
            host=os.environ.get("PITSENTINEL_SMTP_HOST", ""),
            port=port,
            username=os.environ.get("PITSENTINEL_SMTP_USER", ""),
            password=os.environ.get("PITSENTINEL_SMTP_PASSWORD", ""),
            sender=os.environ.get("PITSENTINEL_ALERT_EMAIL_FROM", ""),
            recipients=recipients,
            use_tls=os.environ.get("PITSENTINEL_SMTP_TLS", "1") not in {"0", "false", "False"},
            cooldown_s=_float("PITSENTINEL_ALERT_EMAIL_COOLDOWN_S", 30.0),
        )

    @property
    def enabled(self) -> bool:
        return bool(self.host and self.recipients and (self.sender or self.username))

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
                out.append(alert)
        return out

    def _mark_sent(self, alert: dict[str, Any], now: float | None = None) -> None:
        now = time.time() if now is None else now
        key = str(alert.get("dedupe_key") or alert.get("id") or "")
        if key:
            with self._lock:
                self._last_sent[key] = now

    def notify_sync(self, alerts: list[dict[str, Any]]) -> int:
        if not self.enabled or not alerts:
            return 0
        pending = self._filter_cooldown(alerts)
        if not pending:
            return 0
        delivered = 0
        smtp_cls = self._smtp_factory
        for alert in pending:
            try:
                # 邮件头/正文构造也放进 try，避免单条坏数据中断整批外发
                msg = build_alert_email(alert, self.sender or self.username, self.recipients)
                if smtp_cls is None:
                    import smtplib
                    if self.port == 465:
                        smtp_cls = smtplib.SMTP_SSL
                    else:
                        smtp_cls = smtplib.SMTP
                with smtp_cls(self.host, self.port, timeout=5) as client:
                    if self.use_tls and hasattr(client, "starttls") and self.port != 465:
                        client.starttls()
                    if self.username and self.password and hasattr(client, "login"):
                        client.login(self.username, self.password)
                    client.send_message(msg)
                delivered += 1
                self._mark_sent(alert)
            except Exception:  # noqa: BLE001
                continue
        return delivered

    def notify(self, alerts: list[dict[str, Any]]) -> bool:
        if not self.enabled or not alerts:
            return False
        threading.Thread(target=self.notify_sync, args=(list(alerts),), daemon=True, name="pitsentinel-email").start()
        return True


class ReminderNotifier:
    """到期/逾期提醒 Webhook 外发（事件 event=reminders，独立于告警通道，无告警冷却）。"""

    def __init__(self, urls: list[str] | None = None, timeout: float = 3.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.urls = [u.strip() for u in (urls or []) if u.strip()]
        self.timeout = float(timeout)
        self._transport = transport

    @classmethod
    def from_env(cls) -> "ReminderNotifier":
        raw = os.environ.get("PITSENTINEL_REMINDER_WEBHOOK_URL") or os.environ.get("PITSENTINEL_ALERT_WEBHOOK_URL", "")
        urls = [u.strip() for u in raw.split(",") if u.strip()]
        try:
            timeout = float(os.environ.get("PITSENTINEL_ALERT_WEBHOOK_TIMEOUT", "3"))
        except ValueError:
            timeout = 3.0
        return cls(urls=urls, timeout=timeout)

    @property
    def enabled(self) -> bool:
        return bool(self.urls)

    @staticmethod
    def build_payload(project_id: str, days: int, reminders: dict[str, Any]) -> dict[str, Any]:
        return {
            "source": "pitsentinel", "event": "reminders", "project_id": project_id or "default",
            "days": int(days), "generated_at": reminders.get("generated_at"), "counts": reminders.get("counts", {}),
            "certificates": reminders.get("certificates", []),
            "overdue_work_orders": reminders.get("overdue_work_orders", []),
            "expiring_permits": reminders.get("expiring_permits", []),
        }

    def notify_sync(self, project_id: str, days: int, reminders: dict[str, Any]) -> int:
        if not self.enabled:
            return 0
        payload = self.build_payload(project_id, days, reminders)
        delivered = 0
        client_kwargs: dict[str, Any] = {"timeout": self.timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        with httpx.Client(**client_kwargs) as client:
            for url in self.urls:
                try:
                    resp = client.post(url, json=payload)
                    if 200 <= resp.status_code < 300:
                        delivered += 1
                except httpx.HTTPError:
                    continue
        return delivered
