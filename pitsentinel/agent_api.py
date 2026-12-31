"""Agent 任务 / 审批 / SSE 路由（v1.35.0 从 app.py 拆出）。"""
from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from sse_starlette.sse import EventSourceResponse

from pitsentinel.agent.orchestrator import AgentService
from pitsentinel.agent.store import TERMINAL_STATUSES
from pitsentinel.api_models import AgentApprovalAction, AgentTaskCreate


def build_agent_router(
    *,
    get_store: Callable[[], Any],
    get_agent_service: Callable[[], Any],
    write_auth: Any,
    require_permission: Callable[[str], Any],
) -> APIRouter:
    router = APIRouter()

    def _store():
        return get_store()

    def _agent_service():
        return get_agent_service()

    # ---------- Agent 任务接口（Badseed 蓝本：任务 / 事件 / 审批 / SSE 快照 / 本地降级） ----------

    def _start_agent_task_thread(service: AgentService, task_id: str) -> None:
        thread = threading.Thread(
            target=service.run_task_sync, args=(task_id,), daemon=True, name=f"pitsentinel-agent-{task_id}"
        )
        thread.start()


    @router.get("/api/agent/status")
    def agent_status() -> dict[str, Any]:
        return _agent_service().status()


    @router.post("/api/agent/tasks")
    def create_agent_task(body: AgentTaskCreate, request: Request, _perm: dict[str, Any] = Depends(require_permission("agent.task"))) -> dict[str, Any]:
        service = _agent_service()
        try:
            task = service.create_task(
                body.prompt, session_id=body.session_id or "", role=body.role,
                mode=body.mode, model=body.model or "",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _store().audit("api", "agent.task.create", "agent_task", task["id"],
                    {"mode": body.mode, "role": body.role}, trace_id=getattr(request.state, "trace_id", ""))
        _start_agent_task_thread(service, task["id"])
        return {"task": task}


    @router.get("/api/agent/tasks")
    def list_agent_tasks(limit: int = 20) -> dict[str, Any]:
        return {"tasks": _agent_service().list_tasks(limit)}


    @router.get("/api/agent/tasks/{task_id}")
    def get_agent_task(task_id: str) -> dict[str, Any]:
        task = _agent_service().get_task(task_id)
        if task is None:
            raise HTTPException(status_code=404, detail="Agent 任务不存在")
        return {"task": task}


    @router.get("/api/agent/tasks/{task_id}/stream")
    async def stream_agent_task(task_id: str, request: Request) -> EventSourceResponse:
        service = _agent_service()
        if service.get_task(task_id) is None:
            raise HTTPException(status_code=404, detail="Agent 任务不存在")

        async def event_generator():
            last = ""
            while True:
                if await request.is_disconnected():
                    break
                task = service.get_task(task_id)
                if task is None:
                    break
                payload = json.dumps({"task": task}, ensure_ascii=False)
                if payload != last:
                    last = payload
                    yield {"event": "task", "data": payload}
                if task["status"] in TERMINAL_STATUSES:
                    break
                await asyncio.sleep(0.2)

        return EventSourceResponse(
            event_generator(), ping=15, headers={"X-Pitsentinel-SSE-Schema": "pitsentinel.agent.v1"}
        )


    @router.post("/api/agent/tasks/{task_id}/cancel")
    def cancel_agent_task(task_id: str, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        try:
            task = _agent_service().cancel_task(task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Agent 任务不存在") from exc
        return {"task": task}


    @router.post("/api/agent/tasks/{task_id}/events/{event_id}/approval")
    def approve_agent_event(task_id: str, event_id: int, body: AgentApprovalAction, request: Request, _auth: None = Depends(write_auth)) -> dict[str, Any]:
        try:
            event = _agent_service().decide_approval(task_id, event_id, body.decision)
            _store().audit("api", f"agent.approval.{body.decision}", "agent_event", str(event_id),
                        {"task_id": task_id}, trace_id=getattr(request.state, "trace_id", ""))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="审批事件不存在") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"event": event, "task": _agent_service().get_task(task_id)}


    @router.get("/api/agent/dispatch-tasks")
    def list_agent_dispatch_tasks(limit: int = 50) -> dict[str, Any]:
        return {"items": _agent_service().store.list_dispatch_tasks(limit)}


    @router.get("/api/agent/metrics")
    def agent_metrics() -> dict[str, Any]:
        return _agent_service().metrics()

    return router
