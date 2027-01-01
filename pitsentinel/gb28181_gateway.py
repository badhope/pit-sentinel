"""GB/T 28181 轻量本地 SIP 信令接收器（UDP）。

代码侧可本地验证的最小信令闭环：
- 处理 REGISTER / MESSAGE（Keepalive）请求并返回 SIP 200 OK；
- 从 REGISTER From / MESSAGE XML DeviceID 提取设备/通道编号；
- 触发心跳回调，由调用方写入 gb28181_channels.last_heartbeat；
- 可选 SIP Digest 鉴权（401 WWW-Authenticate + 校验 Authorization，RFC 2617 MD5，设备侧需支持），
  用于对接要求平台先挑战 401 再携凭据重发的国标设备/网关。

边界：不实现 INVITE 媒体协商、RTP/PS 解包与 TCP 传输；
真实国标摄像头/网关现场联调仍需设备、网络与平台凭证，不能以本地回环替代现场验收。
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

DEVICE_ID_RE = re.compile(r"<DeviceID>\s*(\d{20})\s*</DeviceID>", re.I)
SIP_FROM_RE = re.compile(r"From:\s*<sip:(\d{20})@", re.I | re.M)
SIP_LINE_RE = re.compile(r"^([A-Z]+)\s+(\S+)\s+SIP/2\.0$", re.I)


@dataclass
class SipRequest:
    method: str
    uri: str
    headers: dict[str, str]
    body: str
    raw: bytes
    device_id: str = ""


@dataclass
class GatewayStats:
    received: int = 0
    register: int = 0
    keepalive: int = 0
    rejected: int = 0
    auth_challenges: int = 0
    auth_failures: int = 0
    heartbeats: list[dict[str, Any]] = field(default_factory=list)


DIGEST_PARAM_RE = re.compile(r'(\w+)\s*=\s*(?:"([^"]*)"|([^,\s]+))')


def _md5_hex(text: str) -> str:
    """SIP Digest (RFC 2617) 协议要求 MD5；仅用于协议兼容，不用于存储密码/通用哈希。"""
    return hashlib.md5(text.encode("utf-8"), usedforsecurity=False).hexdigest()


def parse_digest_header(header: str) -> dict[str, str]:
    if not header or "digest " not in header.lower():
        return {}
    payload = header.split(None, 1)[1] if " " in header else ""
    out: dict[str, str] = {}
    for m in DIGEST_PARAM_RE.finditer(payload):
        out[m.group(1).lower()] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def digest_authorization(username: str, password: str, realm: str, nonce: str, uri: str,
                         method: str = "REGISTER", qop: str = "auth", nc: str = "00000001",
                         cnonce: str | None = None) -> str:
    """生成 SIP Authorization: Digest 头，供联调/测试客户端使用。"""
    cnonce = cnonce or secrets.token_hex(8)
    ha1 = _md5_hex(f"{username}:{realm}:{password}")
    ha2 = _md5_hex(f"{method.upper()}:{uri}")
    if qop:
        response = _md5_hex(f"{ha1}:{nonce}:{nc}:{cnonce}:{qop}:{ha2}")
    else:
        response = _md5_hex(f"{ha1}:{nonce}:{ha2}")
    parts = [
        f'username="{username}"', f'realm="{realm}"', f'nonce="{nonce}"', f'uri="{uri}"',
        f'response="{response}"', "algorithm=MD5",
    ]
    if qop:
        parts += [f"qop={qop}", f"nc={nc}", f'cnonce="{cnonce}"']
    return "Digest " + ", ".join(parts)


def parse_sip_request(data: bytes) -> SipRequest:
    text = data.decode("utf-8", errors="replace")
    head, _, body = text.partition("\r\n\r\n")
    if not body and "\n\n" in text:
        head, _, body = text.partition("\n\n")
    lines = [ln.strip() for ln in head.splitlines() if ln.strip()]
    if not lines:
        raise ValueError("空 SIP 报文")
    m = SIP_LINE_RE.match(lines[0])
    if not m:
        raise ValueError("不是 SIP/2.0 请求行")
    method, uri = m.group(1).upper(), m.group(2)
    headers: dict[str, str] = {}
    for ln in lines[1:]:
        if ":" in ln:
            k, v = ln.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    device_id = ""
    xml = DEVICE_ID_RE.search(body or "")
    if xml:
        device_id = xml.group(1)
    if not device_id:
        fm = SIP_FROM_RE.search(head)
        device_id = fm.group(1) if fm else ""
    return SipRequest(method, uri, headers, body, data, device_id)


def build_response(req: SipRequest, code: int = 200, reason: str = "OK", extra_headers: dict[str, str] | None = None) -> bytes:
    lines = [f"SIP/2.0 {code} {reason}"]
    for key in ("Via", "From", "To", "Call-ID", "CSeq"):
        if key.lower() in req.headers:
            lines.append(f"{key}: {req.headers[key.lower()]}")
    lines.append("Content-Length: 0")
    for k, v in (extra_headers or {}).items():
        lines.append(f"{k}: {v}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")


class GB28181Registrar:
    """UDP SIP 信令接收器；可独立线程运行或单步 handle_datagram 测试。

    ``auth_users`` 非空时启用 SIP Digest 鉴权：无 Authorization 返回 401 + WWW-Authenticate，
    凭据/口令/nonce 错误返回 401 并计入 auth_failures，校验通过才处理 REGISTER/MESSAGE。
    """

    def __init__(self, host: str = "127.0.0.1", port: int = 0,
                 on_heartbeat: Callable[[str, str], None] | None = None,
                 known_devices: set[str] | None = None,
                 auth_users: dict[str, str] | None = None,
                 realm: str = "PitSentinel", nonce_ttl: float = 300.0):
        self.host = host
        self.port = int(port)
        self.on_heartbeat = on_heartbeat
        self.known_devices = known_devices
        self.auth_users = {str(k): str(v) for k, v in (auth_users or {}).items()}
        self.realm = realm
        self.nonce_ttl = float(nonce_ttl)
        self._nonces: dict[str, float] = {}
        self._nonce_lock = threading.Lock()
        self.stats = GatewayStats()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def _issue_nonce(self) -> str:
        nonce = secrets.token_hex(16)
        now = time.time()
        with self._nonce_lock:
            self._nonces = {n: ts for n, ts in self._nonces.items() if now - ts <= self.nonce_ttl}
            self._nonces[nonce] = now
        return nonce

    def _challenge(self, req: SipRequest, stale: bool = False) -> bytes:
        nonce = self._issue_nonce()
        header = f'Digest realm="{self.realm}", nonce="{nonce}", algorithm=MD5, qop="auth"'
        if stale:
            header += ", stale=true"
        return build_response(req, 401, "Unauthorized", {"WWW-Authenticate": header})

    def _verify_digest(self, req: SipRequest) -> tuple[bool, bool]:
        """返回 (是否通过, nonce 是否过期/未知)。"""
        auth = req.headers.get("authorization", "")
        params = parse_digest_header(auth)
        if not params:
            return False, False
        username = params.get("username", "")
        password = self.auth_users.get(username)
        if password is None:
            return False, False
        if params.get("realm", self.realm) != self.realm:
            return False, False
        nonce = params.get("nonce", "")
        now = time.time()
        with self._nonce_lock:
            issued = self._nonces.get(nonce)
            if issued is None or now - issued > self.nonce_ttl:
                return False, True
            # 保留 nonce 至过期，允许设备在 TTL 内重发 REGISTER 刷新
        uri = params.get("uri", "")
        if uri != req.uri:
            return False, False
        qop = params.get("qop", "")
        if qop and qop not in {"auth"}:
            return False, False
        ha1 = _md5_hex(f"{username}:{self.realm}:{password}")
        ha2 = _md5_hex(f"{req.method.upper()}:{req.uri}")
        if qop:
            expected = _md5_hex(
                f"{ha1}:{nonce}:{params.get('nc', '')}:{params.get('cnonce', '')}:{qop}:{ha2}"
            )
        else:
            expected = _md5_hex(f"{ha1}:{nonce}:{ha2}")
        return hmac.compare_digest(expected, params.get("response", "").lower()), False

    def handle_datagram(self, data: bytes) -> bytes:
        """处理单个 UDP 报文并返回响应字节；非法报文返回 400。"""
        self.stats.received += 1
        try:
            req = parse_sip_request(data)
        except ValueError:
            self.stats.rejected += 1
            return b"SIP/2.0 400 Bad Request\r\nContent-Length: 0\r\n\r\n"
        if self.known_devices is not None and req.device_id not in self.known_devices:
            self.stats.rejected += 1
            return build_response(req, 404, "Not Found")
        if self.auth_users and req.method in {"REGISTER", "MESSAGE"}:
            if "authorization" not in req.headers:
                self.stats.auth_challenges += 1
                return self._challenge(req)
            ok, stale = self._verify_digest(req)
            if not ok:
                self.stats.auth_failures += 1
                self.stats.rejected += 1
                return self._challenge(req, stale=stale)
        method = req.method
        if method == "REGISTER":
            self.stats.register += 1
            if req.device_id:
                self._heartbeat(req.device_id, "register")
            return build_response(req, 200, "OK", {"Expires": req.headers.get("expires", "3600")})
        if method == "MESSAGE":
            self.stats.keepalive += 1
            if req.device_id:
                self._heartbeat(req.device_id, "keepalive")
            return build_response(req, 200, "OK")
        if method in {"OPTIONS", "NOTIFY"}:
            return build_response(req, 200, "OK")
        self.stats.rejected += 1
        return build_response(req, 405, "Method Not Allowed")

    def _heartbeat(self, device_id: str, kind: str) -> None:
        ts = time.time()
        self.stats.heartbeats.append({"device_id": device_id, "kind": kind, "ts": ts})
        if len(self.stats.heartbeats) > 500:
            self.stats.heartbeats = self.stats.heartbeats[-200:]
        if self.on_heartbeat:
            self.on_heartbeat(device_id, kind)

    def start(self) -> "GB28181Registrar":
        if self._sock is not None:
            return self
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((self.host, self.port))
        self._sock.settimeout(0.3)
        self.port = int(self._sock.getsockname()[1])
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="gb28181-sip", daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                data, addr = self._sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._sock.sendto(self.handle_datagram(data), addr)
            except OSError:
                continue

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def status(self) -> dict[str, Any]:
        return {
            "running": self._sock is not None,
            "host": self.host, "port": self.port,
            "mode": "local_udp_sip_registrar", "registry_only": False,
            "media_negotiation": False, "field_validated": False,
            "digest_auth": bool(self.auth_users), "auth_mode": "digest" if self.auth_users else "none",
            "realm": self.realm if self.auth_users else "",
            "received": self.stats.received, "register": self.stats.register,
            "keepalive": self.stats.keepalive, "rejected": self.stats.rejected,
            "auth_challenges": self.stats.auth_challenges, "auth_failures": self.stats.auth_failures,
            "known_devices": sorted(self.known_devices) if self.known_devices is not None else None,
        }


def make_register(device_id: str, call_id: str = "reg-1", authorization: str | None = None) -> bytes:
    auth_line = f"Authorization: {authorization}\r\n" if authorization else ""
    return (f"REGISTER sip:34020000002000000001@3402000000 SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:5060;branch=z9hG4bK-{call_id}\r\n"
            f"From: <sip:{device_id}@3402000000>;tag=1\r\n"
            f"To: <sip:{device_id}@3402000000>\r\n"
            f"{auth_line}"
            f"Call-ID: {call_id}\r\nCSeq: 1 REGISTER\r\nExpires: 3600\r\nContent-Length: 0\r\n\r\n").encode()


def make_keepalive(device_id: str, call_id: str = "ka-1") -> bytes:
    body = (f"<?xml version=\"1.0\"?><Notify><CmdType>Keepalive</CmdType>"
            f"<SN>1</SN><DeviceID>{device_id}</DeviceID><Status>OK</Status></Notify>")
    return (f"MESSAGE sip:34020000002000000001@3402000000 SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:5060;branch=z9hG4bK-{call_id}\r\n"
            f"From: <sip:{device_id}@3402000000>;tag=2\r\n"
            f"To: <sip:34020000002000000001@3402000000>\r\n"
            f"Call-ID: {call_id}\r\nCSeq: 2 MESSAGE\r\nContent-Type: Application/MANSCDP+xml\r\n"
            f"Content-Length: {len(body.encode())}\r\n\r\n{body}").encode()
