"""本地 OIDC 测试提供商（R-11）：真实 RS256 签名 + OIDC discovery + JWKS HTTP 服务。

用于在没有 Keycloak/Authentik 的环境下验证 PITSENTINEL_OIDC_* 全链路：
  issuer -> /.well-known/openid-configuration -> jwks_uri -> RS256 验签 -> role 映射。
"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm


class LocalOidcProvider:
    def __init__(self, audience: str = "pitsentinel", kid: str = "local-test-key") -> None:
        self.audience = audience
        self.kid = kid
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.private_key_pem = key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
        jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
        jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
        self.jwks = {"keys": [jwk]}
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port = 0

    @property
    def issuer(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def jwks_url(self) -> str:
        return f"{self.issuer}/jwks"

    def issue_token(self, subject: str = "alice", role: str = "admin", *, audience: str | None = None,
                    issuer: str | None = None, expires_in: int = 3600, extra: dict[str, Any] | None = None) -> str:
        now = int(time.time())
        payload: dict[str, Any] = {
            "iss": issuer or self.issuer, "aud": audience or self.audience, "sub": subject,
            "role": role, "iat": now, "exp": now + int(expires_in),
        }
        if extra:
            payload.update(extra)
        return jwt.encode(payload, self.private_key_pem, algorithm="RS256", headers={"kid": self.kid})

    def start(self) -> "LocalOidcProvider":
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):  # noqa: A003 - 静默测试日志
                pass

            def _json(self, obj: dict) -> None:
                raw = json.dumps(obj).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):  # noqa: N802
                if self.path == "/.well-known/openid-configuration":
                    self._json({
                        "issuer": provider.issuer, "jwks_uri": provider.jwks_url,
                        "response_types_supported": ["code"], "subject_types_supported": ["public"],
                        "id_token_signing_alg_values_supported": ["RS256"],
                    })
                elif self.path == "/jwks":
                    self._json(provider.jwks)
                else:
                    self.send_response(404)
                    self.end_headers()

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = int(self._server.server_address[1])
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.stop()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


if __name__ == "__main__":
    with LocalOidcProvider() as p:
        print(json.dumps({"issuer": p.issuer, "jwks_uri": p.jwks_url,
                          "token_sample": p.issue_token("alice", "admin")[:40] + "..."}, ensure_ascii=False, indent=2))
