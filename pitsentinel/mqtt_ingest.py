"""MQTT 传感器接入（R-07，可选依赖 paho-mqtt，延迟导入）。

环境变量：
  PITSENTINEL_MQTT_URL     mqtt://host:1883 或 mqtts://host:8883（未设置则不启用）
  PITSENTINEL_MQTT_TOPIC   订阅主题，默认 pitsentinel/sensors/+
  PITSENTINEL_MQTT_CLIENT_ID / USERNAME / PASSWORD 可选
消息格式：单条 SensorReading JSON、SensorReading 数组，或 {"readings": [...]} / {"sensors": [...]}。
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable
from urllib.parse import urlparse

from pydantic import ValidationError

from .schemas import SensorReading


def parse_sensor_payload(payload: bytes | str | dict | list) -> list[SensorReading]:
    """把 MQTT 消息解析并校验为 SensorReading 列表；缺 timestamp 自动补当前时间。"""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8")
    if isinstance(payload, str):
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MQTT 消息不是合法 JSON：{exc}") from exc
    else:
        obj = payload
    if isinstance(obj, dict):
        raw = obj.get("readings") if "readings" in obj else obj.get("sensors") if "sensors" in obj else [obj]
    elif isinstance(obj, list):
        raw = obj
    else:
        raise ValueError("MQTT 消息必须是 JSON 对象或数组")
    if not isinstance(raw, list) or not raw:
        raise ValueError("MQTT 消息缺少 reads/sensors 数组或为空")
    readings: list[SensorReading] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"第 {idx} 条传感器消息不是 JSON 对象")
        item = dict(item)
        if item.get("timestamp") is None:
            item["timestamp"] = time.time()
        try:
            readings.append(SensorReading.model_validate(item))
        except ValidationError as exc:
            raise ValueError(f"第 {idx} 条传感器消息校验失败：{exc.errors()[0].get('msg', exc)}") from exc
    return readings


def mask_url(url: str) -> str:
    """脱敏 URL 中的账号密码，避免把凭据写入状态/日志。"""
    try:
        p = urlparse(url)
        if p.username or p.password:
            host = p.hostname or ""
            port = f":{p.port}" if p.port else ""
            return f"{p.scheme}://***@{host}{port}{p.path or ''}"
    except Exception:  # noqa: BLE001
        pass
    return url


class MQTTIngestor:
    """paho-mqtt 订阅器：解析 → 回调写库/规则评估；未配置 URL 时不启用。"""

    def __init__(
        self,
        url: str = "",
        topic: str = "pitsentinel/sensors/+",
        client_id: str = "pitsentinel-edge",
        username: str = "",
        password: str = "",
        on_readings: Callable[[list[SensorReading]], Any] | None = None,
        client_factory: Callable[..., Any] | None = None,
        keepalive: int = 30,
    ) -> None:
        self.url = str(url or "").strip()
        self.topic = str(topic or "pitsentinel/sensors/+").strip()
        self.client_id = str(client_id or "pitsentinel-edge")
        self.username = str(username or "")
        self.password = str(password or "")
        self.on_readings = on_readings
        self.client_factory = client_factory
        self.keepalive = max(5, int(keepalive))
        self._client: Any = None
        self._started = False
        self._connected = False
        self.messages_received = 0
        self.readings_received = 0
        self.parse_errors = 0
        self.last_error = ""
        self._subscribed = False

    @classmethod
    def from_env(cls, on_readings: Callable[[list[SensorReading]], Any] | None = None) -> "MQTTIngestor | None":
        url = os.environ.get("PITSENTINEL_MQTT_URL", "").strip()
        if not url:
            return None
        inst = cls(
            url=url,
            topic=os.environ.get("PITSENTINEL_MQTT_TOPIC", "pitsentinel/sensors/+").strip() or "pitsentinel/sensors/+",
            client_id=os.environ.get("PITSENTINEL_MQTT_CLIENT_ID", "pitsentinel-edge").strip() or "pitsentinel-edge",
            username=os.environ.get("PITSENTINEL_MQTT_USERNAME", ""),
            password=os.environ.get("PITSENTINEL_MQTT_PASSWORD", ""),
            on_readings=on_readings,
        )
        return inst

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    @property
    def started(self) -> bool:
        return self._started

    @property
    def connected(self) -> bool:
        return self._connected

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled, "started": self._started, "connected": self._connected,
            "url": mask_url(self.url) if self.url else "", "topic": self.topic,
            "messages_received": self.messages_received, "readings_received": self.readings_received,
            "parse_errors": self.parse_errors, "last_error": self.last_error,
        }

    def _make_client(self) -> Any:
        if self.client_factory is not None:
            return self.client_factory()
        try:
            import paho.mqtt.client as mqtt  # 延迟导入：未安装 paho-mqtt 不影响服务启动
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("未安装 paho-mqtt：请执行 pip install paho-mqtt 或安装 requirements-mqtt.txt") from exc
        # paho-mqtt 2.x 必须显式传递 CallbackAPIVersion；回调沿用 4 参数旧签名，故用 VERSION1
        if hasattr(mqtt, "CallbackAPIVersion"):
            return mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=self.client_id)
        return mqtt.Client(client_id=self.client_id)

    def start(self) -> bool:
        """连接 broker 并订阅主题；失败抛出 RuntimeError 由调用方决定是否阻断启动。"""
        if not self.enabled:
            self.last_error = "未配置 PITSENTINEL_MQTT_URL"
            return False
        if self._started:
            return True
        parsed = urlparse(self.url)
        if parsed.scheme not in {"mqtt", "mqtts", "tcp", "ssl"} or not parsed.hostname:
            raise RuntimeError("PITSENTINEL_MQTT_URL 必须形如 mqtt://host:1883 或 mqtts://host:8883")
        client = self._make_client()
        if hasattr(client, "username_pw_set") and self.username:
            client.username_pw_set(self.username, self.password or None)
        client.on_connect = self._on_connect
        client.on_message = self._on_message
        client.on_disconnect = self._on_disconnect
        port = parsed.port or (8883 if parsed.scheme in {"mqtts", "ssl"} else 1883)
        if parsed.scheme in {"mqtts", "ssl"} and hasattr(client, "tls_set"):
            try:
                client.tls_set()
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"TLS 配置失败：{exc}"
                raise RuntimeError(self.last_error) from exc
        try:
            client.connect(parsed.hostname, port, keepalive=self.keepalive)
            client.loop_start()
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"MQTT 连接失败：{exc}"
            raise RuntimeError(self.last_error) from exc
        self._client = client
        self._started = True
        self.last_error = ""
        return True

    def stop(self) -> None:
        client, self._client = self._client, None
        self._started = False
        self._connected = False
        self._subscribed = False
        if client is None:
            return
        try:
            client.loop_stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            client.disconnect()
        except Exception:  # noqa: BLE001
            pass

    def _on_connect(self, client: Any, userdata: Any, flags: Any, rc: int, properties: Any = None) -> None:
        if rc == 0:
            self._connected = True
            self.last_error = ""
            try:
                client.subscribe(self.topic)
                self._subscribed = True
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"订阅失败：{exc}"
        else:
            self._connected = False
            self.last_error = f"MQTT 连接被拒绝：rc={rc}"

    def _on_disconnect(self, client: Any, userdata: Any, rc: int, properties: Any = None) -> None:
        self._connected = False
        if rc:
            self.last_error = f"MQTT 连接断开：rc={rc}"

    def _on_message(self, client: Any, userdata: Any, message: Any) -> None:
        self.handle_message(getattr(message, "topic", ""), getattr(message, "payload", b""))

    def handle_message(self, topic: str, payload: bytes | str | dict | list) -> list[SensorReading]:
        """解析单条消息并回调；异常只记录 parse_errors/last_error，不让 broker 线程崩溃。"""
        self.messages_received += 1
        try:
            readings = parse_sensor_payload(payload)
        except Exception as exc:  # noqa: BLE001
            self.parse_errors += 1
            self.last_error = str(exc)
            return []
        self.readings_received += len(readings)
        if self.on_readings is not None:
            try:
                self.on_readings(readings)
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"回调处理失败：{exc}"
        return readings
