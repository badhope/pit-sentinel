"""多摄像头管理（参考 Construction-PPE-Detection app/camera 的设计，按本项目架构重写）。

- CameraSource 抽象：RTSP / 文件 / 摄像头统一 connect/read_frame/release 协议
- CameraManager：每个摄像头独立 EdgePipeline（跟踪/标定/规则/时序门控）与异步任务，
  保存最新帧（JPEG 快照/MJPEG 流）、最新检测结果与计数，可挂结果回调持久化告警/传感器。
"""
from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

import cv2
import numpy as np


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

    async def connect(self) -> bool:
        loop = asyncio.get_running_loop()
        self._cap = await loop.run_in_executor(None, self._open)
        return bool(self._cap is not None and self._cap.isOpened())

    def _open(self) -> cv2.VideoCapture:
        return cv2.VideoCapture(self.source)

    async def read_frame(self) -> np.ndarray | None:
        if self._cap is None or not self._cap.isOpened():
            return None
        loop = asyncio.get_running_loop()
        ok, frame = await loop.run_in_executor(None, self._cap.read)
        return frame if ok else None

    async def release(self) -> None:
        cap = self._cap
        self._cap = None
        if cap is not None:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, cap.release)

    @property
    def is_open(self) -> bool:
        return self._cap is not None and self._cap.isOpened()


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


@dataclass
class CameraEntry:
    camera_id: str
    source_type: str
    source_uri: str
    source: CameraSource
    pipeline: Any
    started_at: float = field(default_factory=time.time)
    task: asyncio.Task[Any] | None = None
    latest_frame: bytes | None = None
    latest_result: dict[str, Any] | None = None
    latest_counts: dict[str, int] = field(default_factory=dict)
    frames: int = 0
    last_error: str = ""


class CameraManager:
    def __init__(
        self,
        pipeline_factory: Callable[[str], Any] | None = None,
        source_factory: Callable[[str, str], CameraSource] | None = None,
        result_handler: Callable[[str, dict[str, Any], np.ndarray], Any] | None = None,
        jpeg_quality: int = 72,
    ) -> None:
        self._entries: dict[str, CameraEntry] = {}
        self._pipeline_factory = pipeline_factory or self._default_pipeline_factory
        self._source_factory = source_factory or self._default_source_factory
        self._result_handler = result_handler
        self.jpeg_quality = max(10, min(95, int(jpeg_quality)))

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
    ) -> bool:
        camera_id = str(camera_id).strip()
        if not camera_id:
            raise ValueError("camera_id 不能为空")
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
            source=source, pipeline=pipeline,
        )
        self._entries[camera_id] = entry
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
        self._entries.pop(str(camera_id), None)
        return True

    async def stop_all(self) -> None:
        for camera_id in list(self._entries.keys()):
            await self.stop_camera(camera_id)

    @staticmethod
    def _annotate(frame: np.ndarray, detections: list[dict[str, Any]], event_count: int) -> np.ndarray:
        canvas = frame.copy()
        h, w = canvas.shape[:2]
        colors = {
            "person": (52, 211, 153), "worker": (52, 211, 153),
            "no_helmet": (59, 130, 246), "no_vest": (59, 130, 246),
        }
        for det in detections:
            try:
                x1, y1, x2, y2 = [int(float(v)) for v in det.get("bbox", [])[:4]]
            except (TypeError, ValueError):
                continue
            label = str(det.get("label") or "")
            color = (68, 68, 255) if label.startswith("no_") else colors.get(label, (245, 158, 11))
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
            cv2.putText(canvas, label, (x1, max(16, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
        if event_count:
            cv2.putText(canvas, f"ALERT {event_count}", (12, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (42, 42, 220), 2, cv2.LINE_AA)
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
        try:
            while True:
                frame = await entry.source.read_frame()
                if frame is None:
                    if not entry.source.is_open:
                        break
                    await asyncio.sleep(0.05)
                    continue
                current_no = frame_no
                frame_no += 1
                if max_frames is not None and frame_no > max_frames:
                    break
                if current_no % sample_every != 0:
                    continue
                result = await loop.run_in_executor(
                    None,
                    lambda f=frame: entry.pipeline.process_frame(
                        f, timestamp=time.time(), environment=environment or None, sensors=sensors or None
                    ),
                )
                entry.frames += 1
                entry.latest_result = result
                detections = result.get("detections", []) or []
                events = result.get("events", []) or []
                entry.latest_counts = {
                    "detections": len(detections),
                    "persons": sum(1 for d in detections if d.get("label") in {"person", "worker"}),
                    "machinery": sum(1 for d in detections if d.get("label") in {"machinery", "excavator", "crane"}),
                    "vehicles": sum(1 for d in detections if d.get("label") in {"truck", "vehicle"}),
                    "events": len(events),
                    "risk_score": int(result.get("risk_score") or 0),
                }
                annotated = self._annotate(frame, detections, len(events))
                ok, jpeg = cv2.imencode(".jpg", annotated, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality])
                if ok:
                    entry.latest_frame = jpeg.tobytes()
                if self._result_handler is not None:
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

    def get_latest_frame(self, camera_id: str) -> bytes | None:
        entry = self._entries.get(str(camera_id))
        return entry.latest_frame if entry else None

    def get_latest_result(self, camera_id: str) -> dict[str, Any] | None:
        entry = self._entries.get(str(camera_id))
        return entry.latest_result if entry else None
