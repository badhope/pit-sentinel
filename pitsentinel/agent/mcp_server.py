"""MCP 工具面：用官方 FastMCP（mcp SDK）把只读现场工具暴露给外部 Agent。

安全边界：MCP 只暴露只读工具；写工具 create_alert_task 不通过 MCP 暴露，
必须由基坑哨兵网页端的审批流触发，避免外部 Agent 绕过人工审批。
"""
from __future__ import annotations

from typing import Any, Callable


def create_mcp_app(service_getter: Callable[[], Any]):
    from fastmcp import FastMCP

    mcp = FastMCP(
        "pitsentinel-safety-agent",
        instructions=(
            "基坑哨兵只读工具面：查询深基坑现场态势、告警证据、传感器历史、"
            "VLM 关键帧复核、知识库与班次复盘。所有工具只读；创建派单任务必须回到"
            "基坑哨兵网页端经人工审批，不能通过 MCP 写入告警或修改阈值。"
        ),
        mask_error_details=True,
    )

    async def _call(name: str, args: dict[str, Any]) -> dict[str, Any]:
        svc = service_getter()
        result = await svc.registry.call_tool(name, args, retries=0)
        return result if isinstance(result, dict) else {"result": result}

    @mcp.tool(name="get_site_overview", description="读取当前基坑现场态势：最新风险分/等级、规则事件、告警统计。")
    async def get_site_overview() -> dict[str, Any]:
        return await _call("get_site_overview", {})

    @mcp.tool(name="list_alerts", description="列出告警台账，可按 status（pending/confirmed/in_progress/closed）筛选。")
    async def list_alerts(status: str | None = None, limit: int = 20) -> dict[str, Any]:
        args: dict[str, Any] = {"limit": limit}
        if status:
            args["status"] = status
        return await _call("list_alerts", args)

    @mcp.tool(name="get_alert_evidence", description="读取指定告警 ID 的规则命中证据、置信度、处置建议与时间信息。")
    async def get_alert_evidence(alert_id: str) -> dict[str, Any]:
        return await _call("get_alert_evidence", {"alert_id": alert_id})

    @mcp.tool(name="get_sensor_history", description="读取指定监测传感器的历史读数与越限信息。")
    async def get_sensor_history(sensor_id: str, hours: int = 24) -> dict[str, Any]:
        return await _call("get_sensor_history", {"sensor_id": sensor_id, "hours": hours})

    @mcp.tool(name="inspect_alert_frame", description="对指定告警的关键帧做多模态复核；未配置 VLM 时返回 degraded=true。")
    async def inspect_alert_frame(alert_id: str, question: str = "") -> dict[str, Any]:
        return await _call("inspect_alert_frame", {"alert_id": alert_id, "question": question})

    @mcp.tool(name="search_regulations", description="检索内置规范/施工方案知识库，返回片段与来源引用。")
    async def search_regulations(query: str, top_k: int = 4) -> dict[str, Any]:
        return await _call("search_regulations", {"query": query, "top_k": top_k})

    @mcp.tool(name="summarize_shift", description="汇总班次告警统计、未闭环告警、高频规则与已创建派单任务。")
    async def summarize_shift(hours: int = 8) -> dict[str, Any]:
        return await _call("summarize_shift", {"hours": hours})

    return mcp.http_app(path="/", stateless_http=True)