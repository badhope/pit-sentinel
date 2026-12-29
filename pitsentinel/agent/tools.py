"""工具注册表：JSON Schema、Pydantic 参数强转、超时与只读重试。

注册表结构参考 PocketMind `agentd/tools/__init__.py`，工具定义风格参考 Badseed `agent.go`。
"""
from __future__ import annotations

import asyncio
import copy
import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

Handler = Callable[..., Any] | Callable[..., Awaitable[Any]]

_TYPE_MAP: dict[str, Any] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    risk: str = "safe"  # safe | write
    handler: Handler = field(default=None)  # type: ignore[assignment]
    summary: str = ""
    timeout: float = 10.0
    source: str = ""
    group: str = "site"


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._models: dict[str, Any] = {}

    def register(self, tool: Tool) -> None:
        if not callable(tool.handler):
            raise ValueError(f"tool {tool.name} has no callable handler")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools)

    def schemas(self, only: set[str] | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for tool in self._tools.values():
            if only is not None and tool.name not in only:
                continue
            params = copy.deepcopy(tool.parameters or {})
            params["additionalProperties"] = False
            for prop in (params.get("properties") or {}).values():
                if isinstance(prop, dict) and prop.get("type") == "object":
                    prop["additionalProperties"] = False
            out.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": params,
                },
            })
        return out

    def _build_model(self, tool: Tool):
        if tool.name in self._models:
            return self._models[tool.name]
        from pydantic import ConfigDict, Field, create_model

        params = tool.parameters or {}
        props = params.get("properties", {}) or {}
        required = set(params.get("required", []) or [])
        fields: dict[str, Any] = {}
        for key, spec in props.items():
            py_type = _TYPE_MAP.get(str(spec.get("type", "string")), str)
            desc = str(spec.get("description", ""))
            if key in required:
                fields[key] = (py_type, Field(..., description=desc))
            else:
                fields[key] = (py_type | None, Field(default=None, description=desc))
        model = create_model(
            f"ToolArgs_{tool.name}",
            __config__=ConfigDict(extra="forbid"),
            **fields,
        )
        self._models[tool.name] = model
        return model

    def coerce_args(self, tool: Tool, args: Any) -> tuple[dict[str, Any], str]:
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return {}, "参数必须是 JSON 对象"
        try:
            model = self._build_model(tool)
            parsed = model.model_validate(args)
            return {k: v for k, v in parsed.model_dump().items() if v is not None or k in (tool.parameters or {}).get("required", [])}, ""
        except Exception as exc:  # pydantic.ValidationError or schema issues
            return {}, f"参数不合法：{exc}"

    async def call_tool(self, name: str, args: Any, retries: int = 0) -> dict[str, Any]:
        tool = self.get(name)
        if tool is None:
            return {"error": f"未知工具：{name}"}
        coerced, err = self.coerce_args(tool, args)
        if err:
            return {"error": err}
        attempts = 1 + max(0, int(retries)) if tool.risk == "safe" else 1
        last: dict[str, Any] | None = None
        for _ in range(attempts):
            try:
                if inspect.iscoroutinefunction(tool.handler):
                    result = await asyncio.wait_for(tool.handler(**coerced), timeout=tool.timeout)
                else:
                    res = tool.handler(**coerced)
                    if inspect.isawaitable(res):
                        res = await asyncio.wait_for(res, timeout=tool.timeout)
                    result = res
                if isinstance(result, dict) and result.get("error"):
                    return result
                return result if isinstance(result, dict) else {"result": result}
            except asyncio.TimeoutError:
                last = {"error": f"工具 {name} 执行超时（>{tool.timeout}s）"}
            except Exception as exc:  # noqa: BLE001 - tool failures must return to model
                last = {"error": f"{type(exc).__name__}: {exc}"}
        return last or {"error": f"工具 {name} 执行失败"}