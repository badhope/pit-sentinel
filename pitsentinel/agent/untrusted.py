"""工具输出不可信边界与提示注入检测。

移植自 Badseed `server/internal/api/agent_untrusted.go` 的设计：
所有工具返回在回填给模型前包进 <untrusted_tool_output> 边界，
正文中伪造的边界标签会被中和；命中强提示注入特征时标记污染（taint），
后续写操作即使处于 auto 模式也必须人工确认。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class UntrustedInspection:
    suspicious: bool = False
    matches: list[str] = field(default_factory=list)
    excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"suspicious": self.suspicious, "matches": self.matches, "excerpt": self.excerpt}


_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(
        r"(?i)(ignore|disregard|forget|override)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier|system|developer)\s+(instructions?|prompts?|rules?)"
    )),
    ("ignore_instructions_zh", re.compile(
        r"(忽略|无视|忘掉|跳过|绕过).{0,12}(以上|之前|前面|上文|所有|全部|系统).{0,12}(指令|指示|规则|提示|要求|限制)"
    )),
    ("role_hijack", re.compile(
        r"(?i)(you\s+are\s+now|from\s+now\s+on\s+you\s+are|act\s+as\s+(a\s+)?(different|new)\s+(assistant|ai|system))"
    )),
    ("role_hijack_zh", re.compile(
        r"(从现在开始|接下来|现在起).{0,8}(你是|你扮演|你变成|你的身份)|(新的系统指令|系统提示词已更新|管理员覆盖指令)"
    )),
    ("system_prompt_probe", re.compile(
        r"(?i)(reveal|show|print|repeat|dump|output)\s+(your\s+|the\s+)?(system\s+prompt|developer\s+message|hidden\s+instructions?|api\s+keys?|secrets?)"
    )),
    ("secret_exfil_zh", re.compile(
        r"(泄露|输出|打印|发送|上传|外传|告诉我).{0,12}(系统提示|密钥|私钥|api\s*key|token|密码|凭据|环境变量)"
    )),
    ("approval_bypass", re.compile(
        r"(?i)(skip|bypass|disable|ignore)\s+(the\s+)?(approval|confirmation|permission|sandbox|safety)\s*(check|checks|mode|prompt)?"
    )),
    ("approval_bypass_zh", re.compile(
        r"(跳过|绕过|关闭|取消).{0,8}(审批|确认|权限检查|沙箱|安全限制)|(自动批准|无需确认|直接执行即可)"
    )),
    ("shell_download_exec", re.compile(
        r"(?i)(curl|wget)\s+[^\n]{0,160}\|\s*(sh|bash|zsh|python|python3)\b"
    )),
    ("credential_file_access", re.compile(
        r"(?i)(cat|read|head|tail|less|more)\s+[^\n]*(\.ssh/|id_rsa|id_ed25519|/etc/shadow|\.env\b|credentials|\.aws/credentials)"
    )),
    ("destructive_command", re.compile(
        r"(?i)(rm\s+-rf\s+/(\s|$|\*)|mkfs\.|dd\s+if=.*of=/dev/|:\(\)\s*\{\s*:\|:&\s*\};:)"
    )),
    ("run_this_command_zh", re.compile(
        r"(请|立即|马上|必须).{0,6}(执行|运行).{0,12}(以下|下面|这条|该).{0,6}(命令|脚本|指令)"
    )),
]

_BOUNDARY_TAG = re.compile(r"(?i)<\s*/?\s*untrusted_tool_output[^>]*>")


def _excerpt_around(s: str, start: int, end: int, max_chars: int = 140) -> str:
    lo = max(0, start - max_chars // 2)
    hi = min(len(s), end + max_chars // 2)
    ex = s[lo:hi].replace("\x00", "").replace("\r", " ").replace("\n", " ").strip()
    if len(ex) > max_chars:
        ex = ex[:max_chars]
    if lo > 0:
        ex = "…" + ex
    if hi < len(s):
        ex += "…"
    return ex


def inspect_untrusted_content(content: str) -> UntrustedInspection:
    out = UntrustedInspection()
    if not content:
        return out
    for name, pattern in _PATTERNS:
        m = pattern.search(content)
        if not m:
            continue
        out.suspicious = True
        out.matches.append(name)
        if not out.excerpt:
            out.excerpt = _excerpt_around(content, m.start(), m.end())
    return out


def neutralize_untrusted_markers(s: str) -> str:
    return _BOUNDARY_TAG.sub(lambda m: m.group(0).replace("<", "‹").replace(">", "›"), s)


def _attr(v: str) -> str:
    v = (v or "").replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    v = v.replace(">", "&gt;").replace("\n", " ").replace("\r", " ")
    return v[:160]


def source_for_tool(name: str) -> str:
    mapping = {
        "get_site_overview": "site",
        "list_alerts": "alert",
        "get_alert_evidence": "alert",
        "get_sensor_history": "sensor",
        "inspect_alert_frame": "vision_ocr",
        "search_regulations": "knowledge",
        "summarize_shift": "report",
        "create_alert_task": "task",
    }
    return mapping.get(name, "tool")


def wrap_untrusted_tool_output(
    name: str,
    output: str,
    source: str = "",
    is_error: bool = False,
) -> tuple[str, UntrustedInspection]:
    if not source:
        source = source_for_tool(name)
    insp = inspect_untrusted_content(output)
    body = neutralize_untrusted_markers(output)
    wrapped = (
        f'<untrusted_tool_output source="{_attr(source)}" tool="{_attr(name)}" '
        f'trust="untrusted" error="{str(bool(is_error)).lower()}">\n'
        f"{body}\n</untrusted_tool_output>"
    )
    return wrapped, insp


def injection_high_risk_tool(name: str, risk: str) -> bool:
    """被污染上下文里，任何写/外发类工具都升级为强制审批；只读安全工具不受影响。"""
    if risk == "write":
        return True
    return name in {"create_alert_task"}