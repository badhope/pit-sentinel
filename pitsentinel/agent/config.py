"""Agent 配置：环境变量优先，默认无模型时仍可本地规则运行。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@dataclass
class ModelEndpoint:
    base_url: str
    api_key: str
    model: str
    label: str = ""


@dataclass
class AgentSettings:
    enabled: bool = True
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    fallback_models: list[str] = field(default_factory=list)
    vlm_base_url: str = ""
    vlm_api_key: str = ""
    vlm_model: str = ""
    max_steps: int = 6
    subagent_max_steps: int = 4
    max_turn_seconds: float = 45.0
    repeat_tool_limit: int = 2
    budget_tokens: int = 12000
    approval_timeout: float = 120.0
    tool_retries: int = 1
    tool_result_limit: int = 6000
    knowledge_dir: str = ""

    @classmethod
    def from_env(cls, knowledge_dir: str = "") -> "AgentSettings":
        return cls(
            enabled=os.environ.get("PITSENTINEL_AGENT_ENABLED", "1") not in {"0", "false", "False", "no"},
            base_url=os.environ.get("PITSENTINEL_LLM_BASE_URL", "").strip(),
            api_key=os.environ.get("PITSENTINEL_LLM_API_KEY", "").strip(),
            model=os.environ.get("PITSENTINEL_LLM_MODEL", "").strip(),
            fallback_models=[
                m.strip() for m in os.environ.get("PITSENTINEL_LLM_FALLBACK_MODELS", "").split(",") if m.strip()
            ],
            vlm_base_url=os.environ.get("PITSENTINEL_VLM_BASE_URL", "").strip(),
            vlm_api_key=os.environ.get("PITSENTINEL_VLM_API_KEY", "").strip(),
            vlm_model=os.environ.get("PITSENTINEL_VLM_MODEL", "").strip(),
            max_steps=_int_env("PITSENTINEL_AGENT_MAX_STEPS", 6),
            subagent_max_steps=_int_env("PITSENTINEL_AGENT_SUBAGENT_MAX_STEPS", 4),
            max_turn_seconds=_float_env("PITSENTINEL_AGENT_TURN_SECONDS", 45.0),
            repeat_tool_limit=_int_env("PITSENTINEL_AGENT_REPEAT_TOOL_LIMIT", 2),
            budget_tokens=_int_env("PITSENTINEL_AGENT_BUDGET_TOKENS", 12000),
            approval_timeout=_float_env("PITSENTINEL_AGENT_APPROVAL_TIMEOUT", 120.0),
            tool_retries=_int_env("PITSENTINEL_AGENT_TOOL_RETRIES", 1),
            knowledge_dir=knowledge_dir or os.environ.get("PITSENTINEL_KNOWLEDGE_DIR", ""),
        )

    @property
    def model_configured(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    @property
    def vlm_configured(self) -> bool:
        return bool(self.vlm_base_url and self.vlm_api_key and self.vlm_model)

    def endpoints(self) -> list[ModelEndpoint]:
        if not self.model_configured:
            return []
        out = [ModelEndpoint(self.base_url.rstrip("/"), self.api_key, self.model, "primary")]
        for i, name in enumerate(self.fallback_models[:3]):
            out.append(ModelEndpoint(self.base_url.rstrip("/"), self.api_key, name, f"fallback-{i + 1}"))
        return out