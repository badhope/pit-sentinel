"""权限与审批策略：借鉴 Badseed 的 plan / confirm / auto 模式与 always-approval 规则。"""
from __future__ import annotations

from typing import Literal

PermissionMode = Literal["plan", "confirm", "auto"]
Risk = Literal["safe", "write"]

# 任何模式、任何“记住允许”都不能绕过的写操作：
# 在现场安全场景，Agent 只能创建派单任务，不能改告警状态或阈值。
ALWAYS_APPROVAL_TOOLS = {"create_alert_task"}

# 永不注册的敏感能力名称（代码审计与测试用）
FORBIDDEN_TOOLS = {
    "transition_alert",
    "confirm_alert",
    "start_alert",
    "close_alert",
    "resolve_alert",
    "update_threshold",
    "set_config",
    "control_machine",
}


def tool_requires_approval(mode: str, name: str, risk: str, tainted: bool = False) -> bool:
    if name in ALWAYS_APPROVAL_TOOLS:
        return True
    if mode == "plan":
        return risk != "safe"
    if risk == "write":
        return True
    # 被不可信内容污染后，高风险写操作强制审批（只读工具不受影响）
    if tainted and risk == "write":
        return True
    return False


def tool_allowed_in_mode(mode: str, name: str, risk: str) -> bool:
    if name in FORBIDDEN_TOOLS:
        return False
    if mode == "plan":
        return risk == "safe"
    return True