"""摄像头路由模块（v1.34.0 从 app.py 拆出）。

包含摄像头启动/恢复/停止/配置增删改查、实时流/快照/片段/检测结果/WS 计数与 RTSP 探测；
所有读接口按项目可读范围过滤，写接口按资源所属项目做二次校验。
"""
from __future__ import annotations

import asyncio
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, StreamingResponse

from pitsentinel import access as access_mod
from pitsentinel.api_models import CameraStartPayload, CameraUpdatePayload
from pitsentinel.rtsp import probe_rtsp


def build_camera_router(
    *,
    get_store: Callable[[], Any],
    get_camera_manager: Callable[[], Any],
    write_auth: Any,
    ensure_project_access: Callable[..., None],
    read_scope: Callable[[Request, str | None], tuple[str | None, set[str] | None]],
    auth_configured: Callable[[], bool],
    resolve_context: Callable[..., dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    def camera_view(camera_id: str) -> dict[str, Any] | None:
        cm = get_camera_manager()
        runtime = {c["camera_id"]: c for c in cm.list_cameras()}
        for item in merged_cameras(runtime):
            if item["camera_id"] == camera_id:
                return item
        return None

    def merged_cameras(runtime: dict[str, dict[str, Any]] | None = None,
                       project_id: str | None = None) -> list[dict[str, Any]]:
        store = get_store()
        cm = get_camera_manager()
        runtime = runtime if runtime is not None else {c["camera_id"]: c for c in cm.list_cameras()}
        runtime = dict(runtime)
        items: list[dict[str, Any]] = []
        for cfg in store.list_camera_configs(project_id=project_id):
            cid = cfg["camera_id"]
            r = runtime.pop(cid, None)
            items.append({
                **cfg,
                "running": bool(r and r.get("running")),
                "frames": r.get("frames", 0) if r else 0,
                "reconnects": r.get("reconnects", 0) if r else 0,
                "latest_counts": r.get("latest_counts", {}) if r else {},
                "started_at": r.get("started_at") if r else None,
                "last_error": r.get("last_error", "") if r else "",
                "registered": True,
            })
        if project_id and project_id != "default":
            runtime = {}
        for cid, r in runtime.items():
            items.append({
                "camera_id": cid, "name": cid, "source_type": r.get("source_type", ""),
                "source_uri": r.get("source_uri", ""), "is_active": bool(r.get("running")),
                "environment": {}, **r, "registered": False,
            })
        items.sort(key=lambda x: x["camera_id"])
        return items

    def camera_project(camera_id: str) -> str:
        cfg = get_store().get_camera_config(camera_id)
        return str((cfg or {}).get("project_id") or "default")

    @router.post("/api/cameras/start")
    async def start_camera(body: CameraStartPayload, request: Request,
                           _perm: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        """启动一路摄像头推理任务并登记到摄像头台账（RTSP / 文件 / 本地摄像头），按项目归属。"""
        store = get_store()
        cm = get_camera_manager()
        if body.project_id and body.project_id != "default" and not store.get_project(body.project_id):
            raise HTTPException(status_code=404, detail="项目不存在")
        ensure_project_access(request, body.project_id, need_write=True)
        try:
            ok = await cm.start_camera(
                body.camera_id, body.source_type, body.source_uri,
                environment=body.environment, sample_every=body.sample_every,
                project_id=body.project_id or "default",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=503, detail="摄像头连接失败或该 camera_id 已在运行")
        store.save_camera(
            body.camera_id, name=body.name or body.camera_id, source_type=body.source_type,
            source_uri=body.source_uri, is_active=True, environment=body.environment or {},
            project_id=body.project_id or "default",
        )
        store.audit(_perm.get("subject") or "api", "camera.start", "camera", body.camera_id,
                    {"source_type": body.source_type, "source_uri": body.source_uri, "project_id": body.project_id or "default"})
        return {"camera": camera_view(body.camera_id)}

    @router.post("/api/cameras/restore")
    async def restore_cameras(_perm: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        """按台账中 is_active=true 的配置恢复摄像头任务（重启后手动/脚本调用）。"""
        store = get_store()
        cm = get_camera_manager()
        started: list[str] = []
        failed: list[dict[str, str]] = []
        for cfg in store.list_camera_configs():
            if not cfg.get("is_active"):
                continue
            cid = cfg["camera_id"]
            entry = cm.get(cid)
            if entry and entry.task and not entry.task.done():
                started.append(cid)
                continue
            try:
                ok = await cm.start_camera(
                    cid, cfg["source_type"], cfg["source_uri"], environment=cfg.get("environment") or {},
                    project_id=cfg.get("project_id") or "default",
                )
                if ok:
                    started.append(cid)
                else:
                    failed.append({"camera_id": cid, "error": "连接失败"})
            except Exception as exc:  # noqa: BLE001
                failed.append({"camera_id": cid, "error": f"{type(exc).__name__}: {exc}"})
        return {"started": started, "failed": failed, "items": merged_cameras()}

    @router.post("/api/cameras/{camera_id}/start")
    async def start_registered_camera(
        camera_id: str, request: Request, sample_every: int = 1, _perm: dict[str, Any] = Depends(write_auth),
    ) -> dict[str, Any]:
        """按已登记配置启动摄像头。"""
        store = get_store()
        cm = get_camera_manager()
        cfg = store.get_camera_config(camera_id)
        if cfg is None:
            raise HTTPException(status_code=404, detail="摄像头配置不存在")
        ensure_project_access(request, cfg.get("project_id"), need_write=True)
        try:
            ok = await cm.start_camera(
                camera_id, cfg["source_type"], cfg["source_uri"],
                environment=cfg.get("environment") or {}, sample_every=sample_every,
                project_id=cfg.get("project_id") or "default",
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not ok:
            raise HTTPException(status_code=503, detail="摄像头连接失败或已在运行")
        store.set_camera_active(camera_id, True)
        return {"camera": camera_view(camera_id)}

    @router.put("/api/cameras/{camera_id}")
    async def update_camera_config(
        camera_id: str, body: CameraUpdatePayload, request: Request, _perm: dict[str, Any] = Depends(write_auth),
    ) -> dict[str, Any]:
        store = get_store()
        cm = get_camera_manager()
        cfg = store.get_camera_config(camera_id)
        if cfg is None:
            raise HTTPException(status_code=404, detail="摄像头配置不存在")
        ensure_project_access(request, cfg.get("project_id"), need_write=True)
        if body.project_id is not None:
            if body.project_id != "default" and not store.get_project(body.project_id):
                raise HTTPException(status_code=404, detail="项目不存在")
            ensure_project_access(request, body.project_id, need_write=True)
        entry = cm.get(camera_id)
        if entry is not None and entry.task is not None and not entry.task.done():
            raise HTTPException(status_code=409, detail="摄像头运行中，请先停止再修改配置")
        updated = store.save_camera(
            camera_id,
            name=body.name if body.name is not None else cfg.get("name", camera_id),
            source_type=body.source_type if body.source_type is not None else cfg.get("source_type", "rtsp"),
            source_uri=body.source_uri if body.source_uri is not None else cfg.get("source_uri", ""),
            is_active=bool(cfg.get("is_active")),
            environment=body.environment if body.environment is not None else cfg.get("environment") or {},
            project_id=body.project_id if body.project_id is not None else (cfg.get("project_id") or "default"),
        )
        return {"camera": updated}

    @router.delete("/api/cameras/{camera_id}")
    async def delete_camera_config(camera_id: str, request: Request,
                                   _perm: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        cm = get_camera_manager()
        cfg = store.get_camera_config(camera_id)
        ensure_project_access(request, (cfg or {}).get("project_id"), need_write=True)
        await cm.stop_camera(camera_id)
        deleted = store.delete_camera_config(camera_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="摄像头配置不存在")
        return {"camera_id": camera_id, "deleted": True}

    @router.post("/api/cameras/{camera_id}/stop")
    async def stop_camera(camera_id: str, request: Request, _perm: dict[str, Any] = Depends(write_auth)) -> dict[str, Any]:
        store = get_store()
        cm = get_camera_manager()
        cfg = store.get_camera_config(camera_id)
        ensure_project_access(request, (cfg or {}).get("project_id"), need_write=True)
        stopped = await cm.stop_camera(camera_id)
        store.set_camera_active(camera_id, False)
        return {"camera_id": camera_id, "stopped": stopped}

    @router.get("/api/cameras")
    def list_cameras(request: Request, project_id: str | None = None) -> dict[str, Any]:
        scope_pid, allowed = read_scope(request, project_id)
        items = access_mod.filter_project_rows(merged_cameras(project_id=scope_pid), allowed)
        return {"items": items, "count": len(items), "running": sum(1 for c in items if c.get("running")),
                "project_id": project_id or ""}

    @router.websocket("/api/cameras/{camera_id}/counts/ws")
    async def camera_counts_ws(websocket: WebSocket, camera_id: str) -> None:
        """WebSocket 实时推送某路摄像头计数与风险分（支持 query api_key，按项目鉴权）。"""
        if auth_configured():
            token = websocket.query_params.get("api_key") or websocket.headers.get("x-api-key")
            ctx = resolve_context(websocket.headers.get("authorization"), token, enforce=False)
            try:
                access_mod.ensure_project_access(ctx, camera_project(camera_id), configured=True, store=get_store())
            except HTTPException:
                await websocket.close(code=1008)
                return
        await websocket.accept()
        cm = get_camera_manager()
        queue = cm.subscribe(camera_id)
        try:
            latest = cm.get(camera_id)
            if latest is not None and latest.latest_counts:
                await websocket.send_json({"camera_id": camera_id, "counts": latest.latest_counts, "heartbeat": False})
            while True:
                try:
                    counts = await asyncio.wait_for(queue.get(), timeout=15.0)
                    await websocket.send_json({"camera_id": camera_id, "counts": counts, "heartbeat": False})
                except asyncio.TimeoutError:
                    await websocket.send_json({"camera_id": camera_id, "counts": {}, "heartbeat": True})
        except WebSocketDisconnect:
            pass
        finally:
            cm.unsubscribe(camera_id, queue)

    @router.get("/api/cameras/{camera_id}/clips")
    def camera_clips(camera_id: str, request: Request) -> dict[str, Any]:
        ensure_project_access(request, camera_project(camera_id))
        items = get_camera_manager().list_clips(camera_id)
        return {"camera_id": camera_id, "items": items, "count": len(items)}

    @router.get("/api/cameras/{camera_id}/clips/{name}")
    def camera_clip_file(camera_id: str, name: str, request: Request) -> FileResponse:
        ensure_project_access(request, camera_project(camera_id))
        path = get_camera_manager().resolve_clip(camera_id, name)
        if path is None:
            raise HTTPException(status_code=404, detail="证据片段不存在")
        media = "video/mp4" if path.suffix.lower() == ".mp4" else "image/jpeg"
        return FileResponse(path, media_type=media, filename=path.name)

    @router.get("/api/cameras/{camera_id}/snapshot")
    def camera_snapshot(camera_id: str, request: Request) -> Response:
        ensure_project_access(request, camera_project(camera_id))
        frame = get_camera_manager().get_latest_frame(camera_id)
        if not frame:
            raise HTTPException(status_code=404, detail="摄像头无可用画面")
        return Response(content=frame, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @router.get("/api/cameras/{camera_id}/stream")
    async def camera_stream(camera_id: str, request: Request) -> StreamingResponse:
        ensure_project_access(request, camera_project(camera_id))
        cm = get_camera_manager()
        # 摄像头刚启动时首帧推理可能尚未完成：等待最多 6 秒再决定是否 404，避免前端 MJPEG 首次请求误失败
        for _ in range(60):
            if cm.get_latest_frame(camera_id) is not None:
                break
            await asyncio.sleep(0.1)
        if cm.get_latest_frame(camera_id) is None:
            raise HTTPException(status_code=404, detail="摄像头无可用画面")

        async def mjpeg():
            boundary = b"--frame\r\n"
            while True:
                frame = cm.get_latest_frame(camera_id)
                if frame:
                    yield boundary + b"Content-Type: image/jpeg\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n" + frame + b"\r\n"
                else:
                    break
                await asyncio.sleep(0.1)

        return StreamingResponse(mjpeg(), media_type="multipart/x-mixed-replace; boundary=frame")

    @router.get("/api/cameras/{camera_id}/result")
    def camera_result(camera_id: str, request: Request) -> dict[str, Any]:
        ensure_project_access(request, camera_project(camera_id))
        result = get_camera_manager().get_latest_result(camera_id)
        if result is None:
            raise HTTPException(status_code=404, detail="摄像头尚无检测结果")
        return result

    @router.post("/api/cameras/{camera_id}/probe")
    async def probe_camera_stream(camera_id: str, request: Request,
                                  _auth: None = Depends(write_auth)) -> dict[str, Any]:
        """R-30 代码侧 RTSP 探测：用 ffprobe 验证已登记摄像头流可读与编码参数。"""
        store = get_store()
        cfg = store.get_camera_config(camera_id)
        if cfg is None:
            raise HTTPException(status_code=404, detail="摄像头配置不存在")
        ensure_project_access(request, cfg.get("project_id"), need_write=True)
        uri = str(cfg.get("source_uri") or "")
        if not uri.startswith(("rtsp://", "rtsps://")):
            raise HTTPException(status_code=400, detail="该摄像头不是 RTSP 源，无法探测")
        result = await asyncio.to_thread(probe_rtsp, uri, 8.0)
        store.audit("api", "camera.probe", "camera", camera_id,
                    {"project_id": cfg.get("project_id") or "default", "ok": result.get("ok"), "error": result.get("error", "")},
                    trace_id=getattr(request.state, "trace_id", ""))
        return {"camera_id": camera_id, "project_id": cfg.get("project_id") or "default", **result}

    return router
