"""多摄像头管理（参考 Construction-PPE-Detection app/camera 的设计，按本项目架构重写）。

- CameraSource 抽象：RTSP / 文件 / 摄像头统一 connect/read_frame/release 协议
- CameraManager：每个摄像头独立 EdgePipeline（跟踪/标定/规则/时序门控）与异步任务，
  保存最新帧（JPEG 快照/MJPEG 流）、最新检测结果与计数，可挂结果回调持久化告警/传感器。
"""
from __future__ import annotations

import asyncio
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import cv2
import numpy as np

from .clips import ClipRecorder
from .pose import KEYPOINT_CONFIDENCE, SKELETON


class CameraSource(ABC):
    @abstractmethod
    async def connect(self) -> bool: ...

    @abstractmethod
    async def read_frame(self) -> np.ndarray | None: ...

    @abstractmethod
    async def release(self) -> None: ...

    @property
    @abstractmethod
    def is_open(self) -> bool: ...


class OpenCVCameraSource(CameraSource):
    """OpenCV VideoCapture 源，同时支持 RTSP URL、视频文件与本地摄像头索引。"""

    def __init__(self, source: str | int) -> None:
        self.source = source
        self._cap: cv2.VideoCapture | None = None
        self._eof = False

    async def connect(self) -> bool:
        loop = asyncio.get_running_loop()
        self._cap = await loop.run_in_executor(None, self._open)
        self._eof = False
        return bool(self._cap is not None and self._cap.isOpened())

    def _open(self) -> cv2.VideoCapture:
        return cv2.VideoCapture(self.source)

    async def read_frame(self) -> np.ndarray | None:
        if self._cap is None or not self._cap.isOpened():
            return None
        loop = asyncio.get_running_loop()
        ok, frame = await loop.run_in_executor(None, self._cap.read)
        if not ok:
            # 文件/断流：标记 EOF，避免 CameraManager 在 isOpen() 仍为 True 时无限空转
            self._eof = True
            return None
        return frame

    async def release(self) -> None:
        cap = self._cap
        self._cap = None
        if cap is not None:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, cap.release)

    @property
    def is_open(self) -> bool:
        return self._cap is not None and self._cap.isOpened() and not self._eof


class RTSPSource(OpenCVCameraSource):
    def __init__(self, url: str) -> None:
        super().__init__(str(url))


class FileSource(OpenCVCameraSource):
    def __init__(self, path: str) -> None:
        super().__init__(str(path))


class WebcamSource(OpenCVCameraSource):
    def __init__(self, index: int | str = 0) -> None:
        try:
            idx: str | int = int(index)
        except (TypeError, ValueError):
            idx = str(index)
        super().__init__(idx)


CAMERA_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def validate_camera_id(camera_id: str) -> str:
    """校验摄像头 ID，拒绝路径穿越与非法文件名字符（会用于片段目录/文件名）。"""
    cid = str(camera_id or "").strip()
    if not cid:
        raise ValueError("camera_id 不能为空")
    if ".." in cid or not CAMERA_ID_RE.fullmatch(cid):
        raise ValueError("camera_id 只能包含字母、数字、下划线、短横线和点，且必须以字母或数字开头")
    return cid


@dataclass
class CameraEntry:
    camera_id: str
    source_type: str
    source_uri: str
    source: CameraSource
    pipeline: Any
    project_id: str = "default"
    started_at: float = field(default_factory=time.time)
    task: asyncio.Task[Any] | None = None
    latest_frame: bytes | None = None
    latest_result: dict[str, Any] | None = None
    latest_counts: dict[str, int] = field(default_factory=dict)
    frames: int = 0
    reconnects: int = 0
    last_error: str = ""


class CameraManager:
    def __init__(
        self,
        pipeline_factory: Callable[[str], Any] | None = None,
        source_factory: Callable[[str, str], CameraSource] | None = None,
        result_handler: Callable[[str, dict[str, Any], np.ndarray], Any] | None = None,
        jpeg_quality: int = 72,
        on_stopped: Callable[[str, str], Any] | None = None,
        clip_dir: str | Path | None = None,
        clip_fps: float = 10.0,
        clip_pre_seconds: float = 3.0,
        clip_post_seconds: float = 5.0,
        rtsp_reconnect_attempts: int = 3,
        rtsp_reconnect_delay_s: float = 2.0,
    ) -> None:
        self._entries: dict[str, CameraEntry] = {}
        self._pipeline_factory = pipeline_factory or self._default_pipeline_factory
        self._source_factory = source_factory or self._default_source_factory
        self._result_handler = result_handler
        self._on_stopped = on_stopped
        self.jpeg_quality = max(10, min(95, int(jpeg_quality)))
        self.clip_dir = Path(clip_dir) if clip_dir else None
        self.clip_fps = clip_fps
        self.clip_pre_seconds = clip_pre_seconds
        self.clip_post_seconds = clip_post_seconds
        self.rtsp_reconnect_attempts = max(0, int(rtsp_reconnect_attempts))
        self.rtsp_reconnect_delay_s = max(0.0, float(rtsp_reconnect_delay_s))
        self._clip_recorders: dict[str, ClipRecorder] = {}
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    @staticmethod
    def _default_pipeline_factory(camera_id: str) -> Any:
        raise RuntimeError(
            "未配置摄像头推理管线：请设置 PITSENTINEL_PERSON_MODEL 指向 YOLOX ONNX 模型，"
            "并通过 pipeline_factory 注入检测器"
        )

    @staticmethod
    def _default_source_factory(source_type: str, source_uri: str) -> CameraSource:
        kind = str(source_type or "").strip().lower()
        if kind == "rtsp":
            return RTSPSource(source_uri)
        if kind == "file":
            return FileSource(source_uri)
        if kind == "webcam":
            return WebcamSource(source_uri)
        raise ValueError(f"不支持的摄像头源类型：{source_type!r}（可选 rtsp/file/webcam）")

    def subscribe(self, camera_id: str, maxsize: int = 16) -> asyncio.Queue[dict[str, Any]]:
        """订阅某路摄像头最新计数（供 WebSocket 推送）。"""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        self._subscribers.setdefault(str(camera_id), set()).add(q)
        return q

    def unsubscribe(self, camera_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(str(camera_id))
        if not subs:
            return
        subs.discard(queue)
        if not subs:
            self._subscribers.pop(str(camera_id), None)

    def _broadcast(self, camera_id: str, counts: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(str(camera_id), set())):
            try:
                q.put_nowait(dict(counts))
            except asyncio.QueueFull:
                pass

    def get(self, camera_id: str) -> CameraEntry | None:
        return self._entries.get(camera_id)

    def list_cameras(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for camera_id, entry in self._entries.items():
            running = bool(entry.task is not None and not entry.task.done())
            out.append({
                "camera_id": camera_id,
                "source_type": entry.source_type,
                "source_uri": entry.source_uri,
                "running": running,
                "frames": entry.frames,
                "reconnects": entry.reconnects,
                "started_at": entry.started_at,
                "latest_counts": dict(entry.latest_counts),
                "last_error": entry.last_error,
            })
        return sorted(out, key=lambda x: x["camera_id"])

    async def start_camera(
        self,
        camera_id: str,
        source_type: str,
        source_uri: str,
        environment: dict[str, Any] | None = None,
        sensors: list[dict[str, Any]] | None = None,
        sample_every: int = 1,
        max_frames: int | None = None,
        project_id: str = "default",
    ) -> bool:
        camera_id = validate_camera_id(camera_id)
        existing = self._entries.get(camera_id)
        if existing and existing.task is not None and not existing.task.done():
            return False
        if existing is not None:
            # 旧任务已结束，清理后重启
            await self.stop_camera(camera_id)
        source = self._source_factory(source_type, source_uri)
        connected = await source.connect()
        if not connected:
            await source.release()
            return False
        try:
            pipeline = self._pipeline_factory(camera_id)
        except Exception:
            await source.release()
            raise
        entry = CameraEntry(
            camera_id=camera_id, source_type=source_type, source_uri=source_uri,
            source=source, pipeline=pipeline, project_id=str(project_id or "default"),
        )
        self._entries[camera_id] = entry
        if self.clip_dir is not None:
            self._clip_recorders[camera_id] = ClipRecorder(
                camera_id, self.clip_dir, fps=self.clip_fps,
                pre_seconds=self.clip_pre_seconds, post_seconds=self.clip_post_seconds,
            )
        entry.task = asyncio.create_task(
            self._process_loop(
                entry, environment or {}, sensors or [], max(1, int(sample_every)), max_frames
            ),
            name=f"pitsentinel-camera-{camera_id}",
        )
        return True

    async def stop_camera(self, camera_id: str) -> bool:
        entry = self._entries.get(str(camera_id))
        if entry is None:
            return False
        task = entry.task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await entry.source.release()
        recorder = self._clip_recorders.get(str(camera_id))
        if recorder is not None:
            try:
                recorder.flush()
            except Exception:  # noqa: BLE001
                pass
        self._entries.pop(str(camera_id), None)
        return True

    async def stop_all(self) -> None:
        for camera_id in list(self._entries.keys()):
            await self.stop_camera(camera_id)

    @staticmethod
    def _annotate(frame: np.ndarray, detections: list[dict[str, Any]], event_count: int,
                  counts: dict[str, Any] | None = None, poses: list[dict[str, Any]] | None = None) -> np.ndarray:
        canvas = frame.copy()
        h, w = canvas.shape[:2]

        def _box(det: dict[str, Any]) -> tuple[int, int, int, int] | None:
            try:
                x1, y1, x2, y2 = [int(float(v)) for v in det.get("bbox", [])[:4]]
                return (x1, y1, x2, y2)
            except (TypeError, ValueError):
                return None

        def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
            ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
            ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
            inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
            area = max(0, a[2] - a[0]) * max(0, a[3] - a[1]) + max(0, b[2] - b[0]) * max(0, b[3] - b[1]) - inter
            return inter / area if area > 0 else 0.0

        # 姿态骨架（Construction-PPE frame_annotator 风格）：关键点置信度达标才连线
        for pose in poses or []:
            kpts = pose.get("keypoints") if isinstance(pose, dict) else None
            if not kpts:
                continue
            for a, b in SKELETON:
                if a >= len(kpts) or b >= len(kpts):
                    continue
                ka, kb = kpts[a], kpts[b]
                if float(ka[2]) >= KEYPOINT_CONFIDENCE and float(kb[2]) >= KEYPOINT_CONFIDENCE:
                    cv2.line(canvas, (int(ka[0]), int(ka[1])), (int(kb[0]), int(kb[1])), (255, 255, 255), 1, cv2.LINE_AA)
            for kpt in kpts:
                if float(kpt[2]) >= KEYPOINT_CONFIDENCE:
                    cv2.circle(canvas, (int(kpt[0]), int(kpt[1])), 3, (0, 255, 255), -1, cv2.LINE_AA)

        # 人员 PPE 状态聚合：把 no_helmet/no_vest 关联到对应人员框，避免重复画两层框
        violations = [d for d in detections if str(d.get("label") or "") in {"no_helmet", "no_vest"}]
        no_helmet_ids = {str(d.get("track_id")) for d in violations if d.get("label") == "no_helmet" and d.get("track_id")}
        no_vest_ids = {str(d.get("track_id")) for d in violations if d.get("label") == "no_vest" and d.get("track_id")}
        # 用对象身份记录已归属到人员框的违章框；此前用 violations 下标去比对 detections 下标会错位
        skipped_ids: set[int] = set()
        for det in detections:
            label = str(det.get("label") or "")
            if label not in {"person", "worker"}:
                continue
            bbox = _box(det)
            if bbox is None:
                continue
            tid = str(det.get("track_id") or "")
            flags = []
            if tid in no_helmet_ids:
                flags.append("No Helmet")
            if tid in no_vest_ids:
                flags.append("No Vest")
            for v in violations:
                if id(v) in skipped_ids:
                    continue
                vbox = _box(v)
                if vbox is None or _iou(bbox, vbox) < 0.6:
                    continue
                if v.get("label") == "no_helmet" and "No Helmet" not in flags:
                    flags.append("No Helmet")
                if v.get("label") == "no_vest" and "No Vest" not in flags:
                    flags.append("No Vest")
                skipped_ids.add(id(v))
            color = (68, 68, 255) if "No Helmet" in flags else ((0, 165, 255) if "No Vest" in flags else (52, 211, 153))
            cv2.rectangle(canvas, bbox[:2], bbox[2:], color, 2)
            text = (f"ID {tid}" if tid else "Person") + ((" | " + " | ".join(flags)) if flags else "")
            cv2.putText(canvas, text, (bbox[0], max(16, bbox[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, color, 1, cv2.LINE_AA)

        for det in detections:
            if id(det) in skipped_ids:
                continue
            label = str(det.get("label") or "")
            if label in {"person", "worker", "no_helmet", "no_vest"}:
                continue
            bbox = _box(det)
            if bbox is None:
                continue
            color = (245, 158, 11)
            cv2.rectangle(canvas, bbox[:2], bbox[2:], color, 2)
            cv2.putText(canvas, label, (bbox[0], max(16, bbox[1] - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
        if event_count:
            cv2.putText(canvas, f"ALERT {event_count}", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (42, 42, 220), 2, cv2.LINE_AA)
        if counts:
            lines = [
                f"Persons: {counts.get('persons', 0)}  Machinery: {counts.get('machinery', 0)}  Vehicles: {counts.get('vehicles', 0)}",
                f"Helmets: {counts.get('hardhats', 0)}  Vests: {counts.get('vests', 0)}  NoHelmet: {counts.get('no_helmet', 0)}  NoVest: {counts.get('no_vest', 0)}",
                f"Events: {counts.get('events', 0)}  Risk: {counts.get('risk_score', 0)}",
            ]
            for i, text in enumerate(lines):
                y = h - 14 - (len(lines) - 1 - i) * 20
                (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
                cv2.rectangle(canvas, (8, y - th - 5), (12 + tw, y + 4), (15, 23, 30), -1)
                cv2.putText(canvas, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (240, 244, 248), 1, cv2.LINE_AA)
        return canvas

    async def _process_loop(
        self,
        entry: CameraEntry,
        environment: dict[str, Any],
        sensors: list[dict[str, Any]],
        sample_every: int,
        max_frames: int | None,
    ) -> None:
        loop = asyncio.get_running_loop()
        frame_no = 0
        reconnects = 0
        try:
            while True:
                frame = await entry.source.read_frame()
                if frame is None:
                    if not entry.source.is_open:
                        # RTSP 断流重连：参考监控值守场景，按配置连续重试（单次 connect 失败继续下一轮）
                        if isinstance(entry.source, RTSPSource) and reconnects < self.rtsp_reconnect_attempts:
                            recovered = False
                            while reconnects < self.rtsp_reconnect_attempts:
                                reconnects += 1
                                entry.reconnects += 1
                                await entry.source.release()
                                await asyncio.sleep(self.rtsp_reconnect_delay_s)
                                if await entry.source.connect():
                                    recovered = True
                                    break
                            if recovered:
                                continue
                        break
                    await asyncio.sleep(0.05)
                    continue
                reconnects = 0
                current_no = frame_no
                frame_no += 1
                if max_frames is not None and frame_no > max_frames:
                    break
                if current_no % sample_every != 0:
                    continue
                def _process(entry: CameraEntry = entry, f: Any = frame,
                             env: dict[str, Any] | None = environment, sns: list[dict[str, Any]] | None = sensors) -> Any:
                    return entry.pipeline.process_frame(
                        f, timestamp=time.time(), environment=env or None, sensors=sns or None
                    )

                result = await loop.run_in_executor(None, _process)
                entry.frames += 1
                entry.latest_result = result
                detections = result.get("detections", []) or []
                events = result.get("events", []) or []
                ppe_status = result.get("ppe_status") or []
                if ppe_status:
                    # PPE 归属后 hardhat/safety_vest 原始框被归属到人员，计数改从 ppe_status 汇总
                    hardhats_count = sum(1 for p in ppe_status if p.get("has_hardhat"))
                    vests_count = sum(1 for p in ppe_status if p.get("has_vest"))
                    no_helmet_count = sum(1 for p in ppe_status if not p.get("has_hardhat"))
                    no_vest_count = sum(1 for p in ppe_status if not p.get("has_vest"))
                else:
                    hardhats_count = sum(1 for d in detections if d.get("label") == "hardhat")
                    vests_count = sum(1 for d in detections if d.get("label") == "safety_vest")
                    no_helmet_count = sum(1 for d in detections if d.get("label") == "no_helmet")
                    no_vest_count = sum(1 for d in detections if d.get("label") == "no_vest")
                entry.latest_counts = {
                    "detections": len(detections),
                    "persons": sum(1 for d in detections if d.get("label") in {"person", "worker"}),
                    "machinery": sum(1 for d in detections if d.get("label") in {"machinery", "excavator", "crane"}),
                    "vehicles": sum(1 for d in detections if d.get("label") in {"truck", "vehicle"}),
                    "hardhats": hardhats_count,
                    "vests": vests_count,
                    "no_helmet": no_helmet_count,
                    "no_vest": no_vest_count,
                    "events": len(events),
                    "risk_score": int(result.get("risk_score") or 0),
                }
                recorder = self._clip_recorders.get(entry.camera_id)
                if recorder is not None:
                    frame_ts = float(result.get("timestamp") or time.time())
                    recorder.add_frame(frame, frame_ts)
                    seen_keys: set[str] = set()
                    for ev in events:
                        key = str(ev.get("dedupe_key") or ev.get("rule") or "event")
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)
                        recorder.trigger(key, frame_ts, frame=frame, events=[ev])
                annotated = self._annotate(frame, detections, len(events), counts=entry.latest_counts,
                                           poses=result.get("poses"))
                ok, jpeg = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality])
                if ok:
                    entry.latest_frame = jpeg.tobytes()
                self._broadcast(entry.camera_id, entry.latest_counts)
                if self._result_handler is not None:
                    if isinstance(result, dict):
                        result.setdefault("project_id", entry.project_id)
                    maybe = self._result_handler(entry.camera_id, result, frame)
                    if isinstance(maybe, Awaitable):
                        await maybe
                await asyncio.sleep(0)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - surface camera failure in status
            entry.last_error = f"{type(exc).__name__}: {exc}"
        finally:
            await entry.source.release()
            recorder = self._clip_recorders.get(entry.camera_id)
            if recorder is not None:
                try:
                    recorder.flush()
                except Exception:  # noqa: BLE001
                    pass
            if self._on_stopped is not None:
                try:
                    self._on_stopped(entry.camera_id, entry.last_error or "stopped")
                except Exception:  # noqa: BLE001
                    pass

    def _recorder_for(self, camera_id: str) -> ClipRecorder | None:
        cid = str(camera_id)
        recorder = self._clip_recorders.get(cid)
        if recorder is not None or self.clip_dir is None:
            return recorder
        # 重启后按磁盘目录懒加载 index.json，避免未启动摄像头时看不到历史片段
        from pitsentinel.clips import _safe_key
        if (self.clip_dir / _safe_key(cid)).is_dir():
            recorder = ClipRecorder(
                cid, self.clip_dir, fps=self.clip_fps,
                pre_seconds=self.clip_pre_seconds, post_seconds=self.clip_post_seconds,
            )
            self._clip_recorders[cid] = recorder
        return recorder

    def list_clips(self, camera_id: str) -> list[dict[str, Any]]:
        recorder = self._recorder_for(camera_id)
        return recorder.list_clips() if recorder is not None else []

    def find_clips(self, event_key: str, limit: int = 20) -> list[dict[str, Any]]:
        """按事件 dedupe_key 搜索各摄像头最近片段（供告警证据包关联）。"""
        key = str(event_key or "")
        if not key:
            return []
        if self.clip_dir is not None and self.clip_dir.is_dir():
            for child in self.clip_dir.iterdir():
                if child.is_dir() and child.name not in self._clip_recorders:
                    self._recorder_for(child.name)
        out: list[dict[str, Any]] = []
        for camera_id, recorder in self._clip_recorders.items():
            for clip in recorder.list_clips():
                if str(clip.get("event_key") or "") != key:
                    continue
                item = dict(clip)
                item["clip_url"] = f"/api/cameras/{camera_id}/clips/{clip.get('clip', '')}"
                if clip.get("snapshot"):
                    item["snapshot_url"] = f"/api/cameras/{camera_id}/clips/{clip['snapshot']}"
                out.append(item)
        out.sort(key=lambda x: float(x.get("started_at") or 0), reverse=True)
        return out[: max(1, int(limit))]

    def resolve_clip(self, camera_id: str, name: str) -> Path | None:
        recorder = self._recorder_for(camera_id)
        return recorder.resolve_clip(name) if recorder is not None else None

    def get_latest_frame(self, camera_id: str) -> bytes | None:
        entry = self._entries.get(str(camera_id))
        return entry.latest_frame if entry else None

    def get_latest_result(self, camera_id: str) -> dict[str, Any] | None:
        entry = self._entries.get(str(camera_id))
        return entry.latest_result if entry else None
