"""OpenAI-compatible 模型客户端：流式 tool_calls 拼接 + 多模型端点回退。

算法思路对应 Badseed `tools.go` 的 `parseToolStream` / `completeToolHTTP`：
- 只有 tools 非空才发送 tools 字段（部分中转站对空数组直接 503）；
- SSE 流里的 tool_calls 是分片到达的，按 index 累积 id/name/arguments；
- 主模型失败/超时/空返回时按顺序切换备用模型；
- 全部失败抛出 LLMError，由 orchestrator 降级到本地规则回复。
"""
from __future__ import annotations

import inspect
import json
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import httpx

from .config import AgentSettings, ModelEndpoint
from .harness import estimate_tokens


class LLMError(Exception):
    def __init__(self, message: str, *, attempts: int = 0) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass
class LLMResult:
    content: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    endpoint: str = ""
    attempts: int = 1
    model: str = ""


def _as_arguments(value: Any) -> str:
    if value is None:
        return "{}"
    if isinstance(value, str):
        return value or "{}"
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return "{}"


def _parse_tool_calls(message: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, call in enumerate(message.get("tool_calls") or []):
        fn = call.get("function") or {}
        out.append({
            "id": str(call.get("id") or f"call_{i}"),
            "name": str(fn.get("name") or ""),
            "arguments": _as_arguments(fn.get("arguments")),
        })
    return out


class LLMClient:
    def __init__(self, settings: AgentSettings) -> None:
        self.settings = settings

    @property
    def configured(self) -> bool:
        return self.settings.model_configured

    async def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        on_delta: Callable[[str], Any | Awaitable[Any]] | None = None,
        model_override: str | None = None,
    ) -> LLMResult:
        override = (model_override or "").strip()
        if override and override != self.settings.model and self.settings.model_configured:
            endpoints = [ModelEndpoint(self.settings.base_url.rstrip("/"), self.settings.api_key, override, "primary")]
        else:
            endpoints = self.settings.endpoints()
        if not endpoints:
            raise LLMError("未配置模型：PITSENTINEL_LLM_BASE_URL / API_KEY / MODEL")
        errors: list[str] = []
        for idx, ep in enumerate(endpoints):
            try:
                result = await self._call_endpoint(ep, messages, tools or [], on_delta)
                if result.content or result.tool_calls:
                    result.attempts = idx + 1
                    return result
                errors.append(f"{ep.label or ep.model}: empty response")
            except Exception as exc:  # noqa: BLE001 - try next endpoint
                msg = str(exc)
                if ep.api_key:
                    msg = msg.replace(ep.api_key, "***")
                errors.append(f"{ep.label or ep.model}: {msg[:200]}")
        raise LLMError("所有模型端点均失败：" + " | ".join(errors), attempts=len(endpoints))

    async def _call_endpoint(
        self,
        ep: ModelEndpoint,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        on_delta: Callable[[str], Any | Awaitable[Any]] | None,
    ) -> LLMResult:
        payload: dict[str, Any] = {
            "model": ep.model,
            "messages": messages,
            "stream": True,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        url = ep.base_url + "/chat/completions"
        headers = {"Authorization": f"Bearer {ep.api_key}", "Content-Type": "application/json"}
        timeout = httpx.Timeout(40.0, connect=5.0, write=15.0, pool=5.0)
        content_parts: list[str] = []
        tool_acc: dict[int, dict[str, str]] = {}
        usage: dict[str, int] = {}
        finish_reason = ""

        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, json=payload, headers=headers) as resp:
                if resp.status_code >= 400:
                    body = (await resp.aread()).decode("utf-8", "replace")[:400]
                    raise LLMError(f"HTTP {resp.status_code}: {body}")
                ctype = resp.headers.get("content-type", "")
                if "text/event-stream" not in ctype and "application/json" in ctype:
                    data = json.loads((await resp.aread()).decode("utf-8"))
                    return self._result_from_json(data, ep, messages)
                async for raw_line in resp.aiter_lines():
                    line = raw_line.strip()
                    if not line:
                        continue
                    if line.startswith("data:"):
                        line = line[5:].strip()
                    if line == "[DONE]":
                        break
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if chunk.get("usage"):
                        u = chunk["usage"]
                        usage = {
                            "prompt_tokens": int(u.get("prompt_tokens") or 0),
                            "completion_tokens": int(u.get("completion_tokens") or 0),
                            "total_tokens": int(u.get("total_tokens") or 0),
                        }
                    for choice in chunk.get("choices") or []:
                        if choice.get("finish_reason"):
                            finish_reason = str(choice["finish_reason"])
                        delta = choice.get("delta") or choice.get("message") or {}
                        text = delta.get("content")
                        if text:
                            content_parts.append(str(text))
                            if on_delta is not None:
                                maybe = on_delta(str(text))
                                if inspect.isawaitable(maybe):
                                    await maybe
                        for tc in delta.get("tool_calls") or []:
                            idx = int(tc.get("index") or 0)
                            slot = tool_acc.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                            if tc.get("id"):
                                slot["id"] = str(tc["id"])
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += str(fn["name"])
                            if fn.get("arguments") is not None:
                                slot["arguments"] += _as_arguments(fn["arguments"]) if isinstance(fn["arguments"], dict) else str(fn["arguments"])
                        # 某些兼容通道在流式响应里直接给完整 message.tool_calls
                        if choice.get("message", {}).get("tool_calls") and not delta.get("tool_calls"):
                            for i, tc in enumerate(choice["message"]["tool_calls"]):
                                tool_acc[i] = {"id": str(tc.get("id") or f"call_{i}"),
                                               "name": str((tc.get("function") or {}).get("name") or ""),
                                               "arguments": _as_arguments((tc.get("function") or {}).get("arguments"))}
        content = "".join(content_parts)
        tool_calls = [
            {"id": slot["id"] or f"call_{i}", "name": slot["name"], "arguments": slot["arguments"] or "{}"}
            for i, slot in sorted(tool_acc.items()) if slot["name"]
        ]
        if not content and not tool_calls:
            raise LLMError(f"empty response (finish_reason={finish_reason or 'unknown'})")
        if not usage or not usage.get("total_tokens"):
            prompt_t = estimate_tokens(messages)
            completion_t = max(1, len(content) // 4)
            usage = {"prompt_tokens": prompt_t, "completion_tokens": completion_t, "total_tokens": prompt_t + completion_t}
        return LLMResult(content=content, tool_calls=tool_calls, usage=usage, endpoint=ep.label or ep.model, model=ep.model)

    @staticmethod
    def _result_from_json(data: dict[str, Any], ep: ModelEndpoint, messages: list[dict[str, Any]] | None = None) -> LLMResult:
        choices = data.get("choices") or []
        if not choices:
            raise LLMError("empty choices")
        message = choices[0].get("message") or {}
        content = str(message.get("content") or "")
        tool_calls = _parse_tool_calls(message)
        usage_raw = data.get("usage") or {}
        usage = {
            "prompt_tokens": int(usage_raw.get("prompt_tokens") or 0),
            "completion_tokens": int(usage_raw.get("completion_tokens") or 0),
            "total_tokens": int(usage_raw.get("total_tokens") or 0),
        }
        if not content and not tool_calls:
            raise LLMError("empty response")
        if not usage.get("total_tokens"):
            prompt_t = estimate_tokens(messages or [])
            completion_t = max(1, len(content) // 4)
            usage = {"prompt_tokens": prompt_t, "completion_tokens": completion_t,
                     "total_tokens": prompt_t + completion_t}
        return LLMResult(content=content, tool_calls=tool_calls, usage=usage, endpoint=ep.label or ep.model, model=ep.model)