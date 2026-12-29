"""请求追踪上下文（借鉴 Badseed / Harbor 的 trace_id 贯穿方式）。"""
from __future__ import annotations

import contextvars
import uuid

_TRACE_ID: contextvars.ContextVar[str] = contextvars.ContextVar("pitsentinel_trace_id", default="")


def new_trace_id() -> str:
    return uuid.uuid4().hex


def set_trace_id(value: str) -> contextvars.Token[str]:
    return _TRACE_ID.set(value)


def get_trace_id() -> str:
    return _TRACE_ID.get() or ""


def reset_trace_id(token: contextvars.Token[str]) -> None:
    _TRACE_ID.reset(token)