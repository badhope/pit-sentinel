"""上下文预算：确定性摘要压缩 + 硬裁剪。

参考 Badseed `agent_compact.go`：
- 保留第一条 system 与原始用户目标；
- 从旧到新按块丢弃（assistant(tool_calls)+tool 响应不可拆）；
- 压缩时插入一条说明较早记录的摘要；
- 最后再调用 PocketMind `fit_context` 做硬预算闸。
"""
from __future__ import annotations

import json
from typing import Any

from .harness import estimate_tokens, fit_context


def _blocks(messages: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    blocks: list[list[dict[str, Any]]] = []
    i = 0
    while i < len(messages):
        m = messages[i]
        block = [m]
        i += 1
        if m.get("role") == "assistant" and m.get("tool_calls"):
            while i < len(messages) and messages[i].get("role") == "tool":
                block.append(messages[i])
                i += 1
        blocks.append(block)
    return blocks


def _one_line(value: Any, limit: int = 220) -> str:
    text = str(value or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def transcript_brief(messages: list[dict[str, Any]], cut: int, max_chars: int = 1200) -> str:
    lines: list[str] = []
    for m in messages[1:cut]:
        role = m.get("role")
        content = m.get("content") or ""
        if role == "user":
            lines.append("用户：" + _one_line(content, 240))
        elif role == "assistant":
            line = "助手：" + _one_line(content, 180) if str(content).strip() else ""
            calls = m.get("tool_calls") or []
            if calls:
                parts = []
                for c in calls:
                    fn = c.get("function") or {}
                    parts.append(f"{fn.get('name', '?')}({_one_line(fn.get('arguments', ''), 80)})")
                line = (line + " " if line else "") + "调用工具：" + "，".join(parts)
            if line:
                lines.append(line)
        elif role == "tool":
            lines.append("工具结果：" + _one_line(content, 240))
    joined = "\n".join(lines)
    if len(joined) <= max_chars:
        return joined
    head = max_chars * 2 // 5
    tail = max_chars - head
    return joined[:head] + "\n…（中间较早记录省略）…\n" + joined[-tail:]


def compact_messages(
    messages: list[dict[str, Any]],
    budget_tokens: int,
    keep_tail: int = 6,
) -> tuple[list[dict[str, Any]], bool]:
    """若超预算，把较早执行块替换成确定性摘要；不拆散 tool 消息对。"""
    if budget_tokens <= 0 or estimate_tokens(messages) <= budget_tokens:
        return messages, False
    if not messages:
        return messages, False

    first_system = messages[0] if messages[0].get("role") == "system" else None
    body = messages[1:] if first_system else messages
    if not body:
        return messages, False
    first_user_idx = next((i for i, m in enumerate(body) if m.get("role") == "user"), -1)
    if first_user_idx < 0:
        first_user_idx = 0
    original_user = body[first_user_idx]
    rest = body[first_user_idx + 1:]

    blocks = _blocks(rest)
    # 至少保留最近 keep_tail 条消息对应的块；按整块保留
    tail_blocks: list[list[dict[str, Any]]] = []
    count = 0
    for block in reversed(blocks):
        if count >= keep_tail:
            break
        tail_blocks.insert(0, block)
        count += len(block)
    keep_blocks = tail_blocks
    while True:
        kept_flat = [m for b in keep_blocks for m in b]
        cut = len(rest) - len(kept_flat)
        summary = transcript_brief(body, first_user_idx + 1 + cut)
        head: list[dict[str, Any]] = []
        if first_system:
            head.append(first_system)
        head.append(original_user)
        if cut > 0:
            head.append({
                "role": "assistant",
                "content": f"（较早的 {cut} 条执行记录已压缩为摘要；需要细节时可重新调用工具）\n{summary}",
            })
        candidate = head + kept_flat
        if estimate_tokens(candidate) <= budget_tokens or not keep_blocks:
            return candidate, True
        keep_blocks = keep_blocks[1:]
        if not keep_blocks:
            return candidate, True


def prepare_context(
    messages: list[dict[str, Any]],
    budget_tokens: int,
) -> tuple[list[dict[str, Any]] | None, int, bool]:
    """先确定性压缩，再走 fit_context 硬闸；返回 (messages|None, estimated, compacted)。"""
    compacted, changed = compact_messages(messages, budget_tokens)
    fitted, estimated = fit_context(compacted, budget_tokens)
    return fitted, estimated, changed


def message_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return repr(value)