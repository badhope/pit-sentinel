"""R-29 浙江“智安工兵”18 类隐患编码映射（RSK-001 ~ RSK-018）。

仅做本地编码映射与导出，不伪造已上报状态；实际监管平台上报需按当地接口凭证对接。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ZHEJIANG_RSK: list[dict[str, str]] = [
    {"code": "RSK-001", "name": "场地围挡缺失"},
    {"code": "RSK-002", "name": "主要道路未硬化"},
    {"code": "RSK-003", "name": "消防设施缺失"},
    {"code": "RSK-004", "name": "加工场地未设防护棚"},
    {"code": "RSK-005", "name": "未正确佩戴安全帽"},
    {"code": "RSK-006", "name": "电焊作业不规范"},
    {"code": "RSK-007", "name": "电脚手架作业不规范"},
    {"code": "RSK-008", "name": "警示标志缺失"},
    {"code": "RSK-009", "name": "圆盘锯缺少防护罩"},
    {"code": "RSK-010", "name": "管线拖地"},
    {"code": "RSK-011", "name": "吸烟"},
    {"code": "RSK-012", "name": "堆载不符合要求"},
    {"code": "RSK-013", "name": "临边防护缺失（基础阶段）"},
    {"code": "RSK-014", "name": "上下通道缺失"},
    {"code": "RSK-015", "name": "利用挖机吊物"},
    {"code": "RSK-016", "name": "外架与作业面不同步"},
    {"code": "RSK-017", "name": "外架裸露"},
    {"code": "RSK-018", "name": "临边防护缺失（主体阶段）"},
]
_BY_CODE = {x["code"]: x["name"] for x in ZHEJIANG_RSK}

# 只映射语义明确对应的规则；cross/ramp/sensor/rain 等工程规则没有直接对应 RSK，保持未映射，避免乱报。
RULE_TO_RSK: dict[str, list[str]] = {
    "ppe": ["RSK-005"],
    "surcharge": ["RSK-012"],
    "edge": ["RSK-013", "RSK-018"],
}
_STAGE_EDGE_CODE = {"foundation": "RSK-013", "earthwork": "RSK-013", "main": "RSK-018", "structure": "RSK-018"}


def map_alert(alert: dict[str, Any]) -> list[dict[str, str]]:
    rule = str(alert.get("rule") or "")
    codes = list(RULE_TO_RSK.get(rule) or [])
    if rule == "edge":
        stage = str((alert.get("evidence") or {}).get("stage") or "").lower()
        code = _STAGE_EDGE_CODE.get(stage)
        if code:
            codes = [code]
    return [{"code": c, "name": _BY_CODE.get(c, "")} for c in codes]


def export_records(alerts: list[dict[str, Any]], project_id: str = "default") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for a in alerts:
        mapped = map_alert(a)
        if not mapped:
            continue
        records.append({
            "project_id": a.get("project_id") or project_id,
            "alert_id": a.get("id", ""), "rule": a.get("rule", ""), "title": a.get("title", ""),
            "severity": a.get("severity", ""), "status": a.get("status", ""),
            "created_at": a.get("created_at"),
            "rsk_codes": mapped, "submission_status": "not_submitted",
        })
    return records


# ---------------- 监管上报通道适配（代码侧；未配置或未收到 2xx 绝不标记为已上报） ----------------

ENDPOINT_ENV = "PITSENTINEL_REGULATORY_ENDPOINT"
TOKEN_ENV = "PITSENTINEL_REGULATORY_TOKEN"
TIMEOUT_ENV = "PITSENTINEL_REGULATORY_TIMEOUT"


def _valid_http_url(url: str) -> bool:
    from urllib.parse import urlparse

    try:
        u = urlparse(url)
    except ValueError:
        return False
    return u.scheme in {"http", "https"} and bool(u.netloc)


def regulatory_config_from_env(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """读取监管上报配置；只返回是否配置与端点，不回显 token。"""
    import os

    env_map = env if env is not None else os.environ
    endpoint = str(env_map.get(ENDPOINT_ENV) or "").strip()
    token = str(env_map.get(TOKEN_ENV) or "").strip()
    try:
        timeout = max(1.0, min(120.0, float(env_map.get(TIMEOUT_ENV) or 15.0)))
    except ValueError:
        timeout = 15.0
    endpoint_valid = _valid_http_url(endpoint) if endpoint else False
    return {
        "configured": bool(endpoint and endpoint_valid),
        "endpoint": endpoint,
        "endpoint_present": bool(endpoint),
        "endpoint_valid": endpoint_valid,
        "token_configured": bool(token),
        "timeout_s": timeout,
        "note": "仅当配置了 http(s) 端点并收到平台 2xx 响应才记录为 submitted；否则保持本地导出/预览，不伪造已上报。",
    }


def build_submission_payload(records: list[dict[str, Any]], project_id: str = "default") -> dict[str, Any]:
    import uuid
    from datetime import datetime, timezone

    return {
        "schema_version": "pit-sentinel-regulatory-v1",
        "submission_id": uuid.uuid4().hex,
        "region": "浙江省“智安工兵”",
        "project_id": project_id or "default",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "record_count": len(records),
        "records": records,
    }


def _response_snippet(resp: Any) -> str:
    try:
        text = resp.text
    except Exception:  # noqa: BLE001
        return ""
    return text[:2000]


def submit_payload(
    payload: dict[str, Any], endpoint: str, *, token: str = "", timeout: float = 15.0,
    transport: Any = None,
) -> dict[str, Any]:
    """向配置的监管端点 POST JSON 载荷；网络/HTTP 错误如实返回 failed，不抛异常、不伪造回执。"""
    import httpx

    if not endpoint or not _valid_http_url(endpoint):
        raise ValueError("监管上报端点必须是非空 http(s) URL")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain;q=0.9, */*;q=0.5",
        "X-Pit-Sentinel-Submission-Id": str(payload.get("submission_id") or ""),
        "X-Pit-Sentinel-Project": str(payload.get("project_id") or ""),
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        with httpx.Client(timeout=timeout, transport=transport, follow_redirects=False) as client:
            resp = client.post(endpoint, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        return {
            "status": "failed", "submitted": False, "http_status": None, "receipt": "",
            "detail": f"请求失败：{type(exc).__name__}: {str(exc)[:300]}",
        }
    snippet = _response_snippet(resp)
    ok = 200 <= resp.status_code < 300
    return {
        "status": "submitted" if ok else "failed",
        "submitted": bool(ok),
        "http_status": int(resp.status_code),
        "receipt": snippet,
        "detail": "监管平台已返回 2xx 受理响应" if ok else f"监管平台返回非 2xx（HTTP {resp.status_code}），未标记为已上报",
    }
