"""统一身份解析与项目级授权策略（v1.33.0）。

从 app.py 抽离，负责：
- API Key / RBAC Key / JWT / OIDC 令牌解析；
- 项目角色解析（全局 admin > 具体项目 claim > 通配 claim > 项目成员表）；
- 项目内写权限与列表读取范围；
- 防止“某项目 operator 提权为全局写”的路径白名单。

本模块只做纯策略判断，不持有数据库或全局状态，便于单测与复用。
"""
from __future__ import annotations

import re
import secrets
from typing import Any

from fastapi import HTTPException

WRITE_ROLES = frozenset({"operator", "safety_manager", "admin"})

# 只有这些“资源所属项目可在处理器内二次校验”的写接口，允许仅有项目角色（无全局写权限）的身份进入。
# 每个匹配的处理器都必须调用 ensure_project_access(..., need_write=True)。
_PROJECT_WRITE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("POST", re.compile(r"^/api/cameras/start$")),
    ("POST", re.compile(r"^/api/cameras/[^/]+/(?:start|stop|probe)$")),
    ("PUT", re.compile(r"^/api/cameras/[^/]+$")),
    ("DELETE", re.compile(r"^/api/cameras/[^/]+$")),
    ("PUT", re.compile(r"^/api/bim/bindings/[^/]+$")),
    ("DELETE", re.compile(r"^/api/bim/bindings/[^/]+$")),
    ("POST", re.compile(r"^/api/bim/ifc/import$")),
    ("DELETE", re.compile(r"^/api/bim/ifc/imports$")),
    ("PUT", re.compile(r"^/api/projects/[^/]+/retention$")),
    ("POST", re.compile(r"^/api/personnel$")),
    ("PATCH", re.compile(r"^/api/personnel/[^/]+$")),
    ("POST", re.compile(r"^/api/personnel/[^/]+/(?:certificates|training)$")),
    ("DELETE", re.compile(r"^/api/certificates/[^/]+$")),
    ("POST", re.compile(r"^/api/inspections$")),
    ("POST", re.compile(r"^/api/hazards$")),
    ("PATCH", re.compile(r"^/api/hazards/[^/]+$")),
    ("POST", re.compile(r"^/api/work-permits$")),
    ("POST", re.compile(r"^/api/work-permits/[^/]+/decision$")),
    ("POST", re.compile(r"^/api/incidents$")),
    ("PATCH", re.compile(r"^/api/incidents/[^/]+$")),
    ("POST", re.compile(r"^/api/reminders/dispatch$")),
    ("POST", re.compile(r"^/api/gb28181/channels$")),
    ("POST", re.compile(r"^/api/gb28181/channels/[^/]+/heartbeat$")),
    ("DELETE", re.compile(r"^/api/gb28181/channels/[^/]+$")),
    ("POST", re.compile(r"^/api/work-orders$")),
    ("PATCH", re.compile(r"^/api/work-orders/[^/]+$")),
    ("POST", re.compile(r"^/api/work-orders/[^/]+/verify$")),
    ("POST", re.compile(r"^/api/work-orders/from-alert/[^/]+$")),
    ("POST", re.compile(r"^/api/alerts/[^/]+/(?:transition|clips/archive|evidence/archive)$")),
)


def extract_token(x_api_key: str | None, authorization: str | None) -> str:
    token = (x_api_key or "").strip()
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return token


def legacy_admin_context(role_permissions: dict[str, set[str]]) -> dict[str, Any]:
    return {
        "authenticated": True, "subject": "api-key", "role": "admin",
        "permissions": sorted(role_permissions["admin"]), "mode": "api_key", "projects": {},
    }


def resolve_auth_context(auth: Any, api_key: str, authorization: str | None = None,
                         x_api_key: str | None = None, enforce: bool = False,
                         role_permissions: dict[str, set[str]] | None = None) -> dict[str, Any]:
    """兼容 PITSENTINEL_API_KEY 与 RBAC Key / JWT / OIDC，未配置任何鉴权时为开放演示管理员。"""
    perms = role_permissions or {}
    token = extract_token(x_api_key, authorization)
    if api_key:
        if token and secrets.compare_digest(token, api_key):
            return legacy_admin_context(perms)
        if auth.configured and token:
            ctx = auth.authenticate_token(token)
            if ctx:
                return ctx
        if enforce:
            raise HTTPException(status_code=401, detail="缺少或无效 API Key")
        return auth.anonymous() if auth.configured else {
            "authenticated": False, "subject": "anonymous", "role": "viewer",
            "permissions": sorted(perms.get("viewer", set())), "mode": "api_key", "projects": {},
        }
    if auth.configured:
        ctx = auth.authenticate_token(token) if token else None
        if ctx:
            return ctx
        if enforce:
            raise HTTPException(status_code=401, detail="缺少或无效身份令牌")
        return auth.anonymous()
    return {
        "authenticated": True, "subject": "local-demo", "role": "admin",
        "permissions": sorted(perms.get("admin", set())), "mode": "open", "projects": {},
    }


def effective_project_role(ctx: dict[str, Any], pid: str, store: Any) -> str | None:
    """项目角色：全局 admin 最高；具体项目 claim 优先于通配 claim；最后查项目成员表。"""
    if ctx.get("role") == "admin":
        return "admin"
    pid = pid or "default"
    claims = ctx.get("projects")
    if isinstance(claims, dict):
        role = claims.get(pid)
        if role in WRITE_ROLES or role == "viewer":
            return str(role)
        wildcard = claims.get("*")
        if wildcard in WRITE_ROLES or wildcard == "viewer":
            return str(wildcard)
    member = store.get_project_member(pid, str(ctx.get("subject") or ""))
    return str(member.get("role")) if member else None


def has_project_write_role(ctx: dict[str, Any], store: Any) -> bool:
    claims = ctx.get("projects")
    if isinstance(claims, dict) and any(r in WRITE_ROLES for r in claims.values()):
        return True
    subject = str(ctx.get("subject") or "")
    if not subject:
        return False
    for meta in store.member_project_roles(subject).values():
        if meta in WRITE_ROLES:
            return True
    return False


def is_project_scoped_write(method: str, path: str) -> bool:
    method = method.upper()
    return any(m == method and pat.match(path) for m, pat in _PROJECT_WRITE_PATTERNS)


def require_write_or_403(ctx: dict[str, Any], request: Any, store: Any) -> None:
    """全局写权限放行；否则只允许项目角色在项目范围接口内写，且由处理器按资源项目二次校验。"""
    if "write" in (ctx.get("permissions") or []):
        return
    if not is_project_scoped_write(request.method, request.url.path):
        raise HTTPException(status_code=403, detail="当前身份没有写入权限")
    if not has_project_write_role(ctx, store):
        raise HTTPException(status_code=403, detail="当前身份没有写入权限")


def ensure_project_access(ctx: dict[str, Any], project_id: str | None, *, configured: bool,
                          store: Any, need_write: bool = False) -> None:
    """校验某项目访问。default 为共享演示项目：已认证可读，写需全局写或 default 项目写角色。"""
    if not configured:
        return
    if not ctx.get("authenticated"):
        raise HTTPException(status_code=401, detail="访问该项目需要登录令牌")
    if ctx.get("role") == "admin":
        return
    pid = project_id or "default"
    role = effective_project_role(ctx, pid, store)
    if pid == "default":
        if not need_write:
            return
        if "write" in (ctx.get("permissions") or []) or role in WRITE_ROLES:
            return
        raise HTTPException(status_code=403, detail="当前身份没有默认项目写入权限")
    if role is None:
        raise HTTPException(status_code=403, detail="不是该项目成员，无法访问")
    if need_write and role not in WRITE_ROLES:
        raise HTTPException(status_code=403, detail="项目角色为只读，无法写入")


def accessible_project_ids(ctx: dict[str, Any], store: Any) -> set[str] | None:
    """返回身份可读项目集合；None 表示不限（开放模式或 admin）。"""
    if ctx.get("role") == "admin":
        return None
    allowed = {"default"}
    subject = str(ctx.get("subject") or "")
    if subject:
        allowed |= set(store.member_project_ids(subject))
    claims = ctx.get("projects")
    if isinstance(claims, dict):
        if "*" in claims:
            allowed |= {p["id"] for p in store.list_projects()}
        else:
            allowed |= set(claims.keys())
    return allowed


def project_read_scope(ctx: dict[str, Any], *, configured: bool, store: Any,
                       requested_pid: str | None) -> tuple[str | None, set[str] | None]:
    """列表读取范围。显式 project_id 时校验权限；未传时非管理员收敛到可读项目集合。"""
    pid = requested_pid or None
    if not configured:
        return pid, None
    if not ctx.get("authenticated"):
        raise HTTPException(status_code=401, detail="访问该项目需要登录令牌")
    allowed = accessible_project_ids(ctx, store)
    if allowed is None:
        return pid, None
    if pid:
        if pid != "default" and pid not in allowed:
            raise HTTPException(status_code=403, detail="不是该项目成员，无法访问")
        return pid, None
    return None, allowed


def filter_project_rows(rows: list[dict[str, Any]], allowed: set[str] | None,
                        key: str = "project_id") -> list[dict[str, Any]]:
    if allowed is None:
        return rows
    return [r for r in rows if str(r.get(key) or "default") in allowed]


def accessible_exists(ctx: dict[str, Any], configured: bool, project_id: str | None) -> bool:
    if not configured or ctx.get("role") == "admin":
        return True
    pid = project_id or "default"
    if pid == "default":
        return True
    claims = ctx.get("projects") or {}
    if isinstance(claims, dict) and (pid in claims or "*" in claims):
        return True
    return False
