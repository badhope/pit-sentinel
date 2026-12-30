"""RBAC 与 OIDC / JWT 身份认证。

支持三种方式，按优先级：
1. PITSENTINEL_RBAC_KEYS：JSON 映射 token -> {"subject": "...", "role": "..."}（或 token -> role）；
2. PITSENTINEL_JWT_SECRET：HS256 JWT，claims 里带 role / roles；
3. PITSENTINEL_OIDC_ISSUER + PITSENTINEL_OIDC_AUDIENCE（或 JWKS_URL）：标准 OIDC RS256 JWT。
全部未配置时为本地开放演示模式（匿名管理员），不破坏原有演示体验。
"""
from __future__ import annotations

import hmac
import json
import os
from typing import Any

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "viewer": {"view"},
    "operator": {
        "view", "write", "alert.transition", "asset.heartbeat", "agent.task", "evidence.archive",
    },
    "safety_manager": {
        "view", "write", "alert.transition", "asset.heartbeat", "agent.task", "evidence.archive",
        "config.edit", "config.rollback", "evaluation.write",
    },
    "admin": {
        "view", "write", "alert.transition", "asset.heartbeat", "agent.task", "evidence.archive",
        "config.edit", "config.rollback", "evaluation.write", "admin",
    },
}
ROLE_ORDER = ["viewer", "operator", "safety_manager", "admin"]


def _project_roles(raw: Any) -> dict[str, str]:
    """归一化 token/claim 中的项目角色映射；只保留合法角色。"""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for pid, role in raw.items():
        pid_s = str(pid or "").strip()
        role_s = str(role or "").strip()
        if pid_s and role_s in ROLE_PERMISSIONS:
            out[pid_s] = role_s
    return out


def _context(subject: str, role: str, mode: str, authenticated: bool = True,
             project_roles: dict[str, Any] | None = None) -> dict[str, Any]:
    role = role if role in ROLE_PERMISSIONS else "viewer"
    return {
        "authenticated": authenticated, "subject": subject or "unknown", "role": role,
        "permissions": sorted(ROLE_PERMISSIONS[role]), "mode": mode,
        "projects": _project_roles(project_roles or {}),
    }


class AuthManager:
    def __init__(
        self,
        rbac_keys: dict[str, Any] | None = None,
        jwt_secret: str | None = None,
        jwt_issuer: str | None = None,
        jwt_audience: str | None = None,
        oidc_issuer: str | None = None,
        oidc_audience: str | None = None,
        oidc_jwks_url: str | None = None,
    ) -> None:
        self.config_error = ""
        if rbac_keys is None:
            raw = os.environ.get("PITSENTINEL_RBAC_KEYS", "").strip()
            if raw:
                try:
                    parsed = json.loads(raw)
                    rbac_keys = parsed if isinstance(parsed, dict) else {}
                    if not isinstance(parsed, dict):
                        self.config_error = "PITSENTINEL_RBAC_KEYS 必须是 JSON 对象"
                except json.JSONDecodeError:
                    rbac_keys = {}
                    self.config_error = "PITSENTINEL_RBAC_KEYS JSON 解析失败"
        self.rbac_keys: dict[str, dict[str, str]] = {}
        for token, val in (rbac_keys or {}).items():
            if isinstance(val, str):
                self.rbac_keys[str(token)] = {"subject": "rbac-user", "role": val}
            elif isinstance(val, dict):
                self.rbac_keys[str(token)] = {
                    "subject": str(val.get("subject") or "rbac-user"),
                    "role": str(val.get("role") or "viewer"),
                    "projects": val.get("projects") or val.get("project_roles") or {},
                }
        self.jwt_secret = (jwt_secret if jwt_secret is not None else os.environ.get("PITSENTINEL_JWT_SECRET", "")).strip()
        self.jwt_issuer = (jwt_issuer if jwt_issuer is not None else os.environ.get("PITSENTINEL_JWT_ISSUER", "")).strip()
        self.jwt_audience = (jwt_audience if jwt_audience is not None else os.environ.get("PITSENTINEL_JWT_AUDIENCE", "")).strip()
        self.oidc_issuer = (oidc_issuer if oidc_issuer is not None else os.environ.get("PITSENTINEL_OIDC_ISSUER", "")).strip().rstrip("/")
        self.oidc_audience = (oidc_audience if oidc_audience is not None else os.environ.get("PITSENTINEL_OIDC_AUDIENCE", "")).strip()
        self.oidc_jwks_url = (oidc_jwks_url if oidc_jwks_url is not None else os.environ.get("PITSENTINEL_OIDC_JWKS_URL", "")).strip()
        self._jwks_client = None

    @property
    def mode(self) -> str:
        if self.rbac_keys:
            return "rbac_key"
        if self.jwt_secret:
            return "jwt"
        if self.oidc_issuer or self.oidc_jwks_url:
            return "oidc"
        return "open"

    @property
    def configured(self) -> bool:
        return self.mode != "open"

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.mode, "configured": self.configured,
            "rbac_key_count": len(self.rbac_keys),
            "jwt_enabled": bool(self.jwt_secret),
            "oidc_issuer": self.oidc_issuer,
            "oidc_audience": self.oidc_audience,
            "oidc_jwks_configured": bool(self.oidc_jwks_url or self.oidc_issuer),
            "roles": {role: sorted(perms) for role, perms in ROLE_PERMISSIONS.items()},
            "error": self.config_error,
        }

    @staticmethod
    def _pick_role(claims: dict[str, Any]) -> str:
        candidates: list[str] = []
        role = claims.get("role")
        if isinstance(role, str):
            candidates.append(role)
        roles = claims.get("roles")
        if isinstance(roles, list):
            candidates.extend(str(r) for r in roles if isinstance(r, str))
        realm = claims.get("realm_access")
        if isinstance(realm, dict) and isinstance(realm.get("roles"), list):
            candidates.extend(str(r) for r in realm["roles"] if isinstance(r, str))
        groups = claims.get("groups")
        if isinstance(groups, list):
            candidates.extend(str(g) for g in groups if isinstance(g, str))
        known = [r.lower() for r in candidates if r.lower() in ROLE_PERMISSIONS]
        if not known:
            return "viewer"
        return max(known, key=lambda r: ROLE_ORDER.index(r))

    def _verify_jwt(self, token: str) -> dict[str, Any] | None:
        try:
            import jwt
        except Exception:  # noqa: BLE001
            self.config_error = "PyJWT 未安装"
            return None
        try:
            if self.jwt_secret:
                kwargs: dict[str, Any] = {"algorithms": ["HS256"]}
                if self.jwt_audience:
                    kwargs["audience"] = self.jwt_audience
                if self.jwt_issuer:
                    kwargs["issuer"] = self.jwt_issuer
                return jwt.decode(token, self.jwt_secret, **kwargs)
            if self.oidc_jwks_url or self.oidc_issuer:
                if self._jwks_client is None:
                    jwks_url = self.oidc_jwks_url
                    if not jwks_url and self.oidc_issuer:
                        import urllib.request
                        with urllib.request.urlopen(self.oidc_issuer + "/.well-known/openid-configuration", timeout=5) as resp:
                            jwks_url = json.loads(resp.read().decode()).get("jwks_uri")
                    if not jwks_url:
                        return None
                    self._jwks_client = jwt.PyJWKClient(jwks_url, cache_keys=True, timeout=5)
                signing_key = self._jwks_client.get_signing_key_from_jwt(token)
                kwargs = {"algorithms": ["RS256", "ES256", "RS384", "RS512"]}
                if self.oidc_audience:
                    kwargs["audience"] = self.oidc_audience
                if self.oidc_issuer:
                    kwargs["issuer"] = self.oidc_issuer
                return jwt.decode(token, signing_key.key, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self.config_error = f"JWT 校验失败：{type(exc).__name__}"
            return None
        return None

    def authenticate_token(self, token: str | None) -> dict[str, Any] | None:
        token = (token or "").strip()
        if not token:
            return None
        for configured, meta in self.rbac_keys.items():
            if hmac.compare_digest(token, configured):
                return _context(meta.get("subject", "rbac-user"), meta.get("role", "viewer"), "rbac_key",
                                project_roles=meta.get("projects"))
        if self.jwt_secret or self.oidc_jwks_url or self.oidc_issuer:
            claims = self._verify_jwt(token)
            if claims:
                subject = str(claims.get("sub") or claims.get("preferred_username") or claims.get("email") or "oidc-user")
                mode = "jwt" if self.jwt_secret else "oidc"
                proj = claims.get("projects") or claims.get("project_roles") or claims.get("project_memberships")
                return _context(subject, self._pick_role(claims), mode, project_roles=proj)
        return None

    def anonymous(self) -> dict[str, Any]:
        if not self.configured:
            return _context("local-demo", "admin", "open")
        return _context("anonymous", "viewer", self.mode, authenticated=False)
