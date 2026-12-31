"""告警证据片段录制：环形帧缓冲 + 触发前/后 N 秒 MP4 片段 + 触发帧 JPEG 快照。

参考 Frigate 的 event clip 思路与 Construction-PPE 保存违规帧的做法，按本项目轻量架构重写：
- 摄像头推理循环每处理一帧调用 add_frame；
- 有事件时调用 trigger(dedupe_key, timestamp)；等待 post_seconds 后自动落盘 MP4 与 JPEG；
- 片段列表可供 API/前端下载，文件名做安全校验避免路径穿越。
"""
from __future__ import annotations

import json
import re
import time
from collections import deque
from pathlib import Path
from typing import Any

import cv2
import numpy as np


def _safe_key(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(value or "event"))[:48].strip("._")
    return cleaned or "event"


class ClipRecorder:
    def __init__(
        self,
        camera_id: str,
        output_dir: str | Path,
        fps: float = 10.0,
        pre_seconds: float = 3.0,
        post_seconds: float = 5.0,
        max_history: int = 20,
    ) -> None:
        self.camera_id = str(camera_id)
        # 目录/文件名统一用安全键，阻断通过 camera_id 进行路径穿越
        self.storage_key = _safe_key(camera_id) or "camera"
        self.output_dir = Path(output_dir) / self.storage_key
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.fps = max(1.0, float(fps))
        self.pre_seconds = max(0.0, float(pre_seconds))
        self.post_seconds = max(0.0, float(post_seconds))
        self.max_history = max(1, int(max_history))
        self._buffer: deque[tuple[float, np.ndarray]] = deque()
        self._pending: list[dict[str, Any]] = []
        self._history: list[dict[str, Any]] = []
        self._index_path = self.output_dir / "index.json"
        self._load_index()

    def _load_index(self) -> None:
        try:
            if not self._index_path.exists():
                return
            data = json.loads(self._index_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                # 只恢复文件仍存在的记录（外部清理后不返回幽灵片段）
                self._history = [
                    item for item in data
                    if isinstance(item, dict) and item.get("clip")
                    and (self.output_dir / str(item["clip"])).exists()
                ][-self.max_history:]
        except Exception:  # noqa: BLE001
            self._history = []

    def _save_index(self) -> None:
        try:
            self._index_path.write_text(json.dumps(self._history, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def add_frame(self, frame: np.ndarray, timestamp: float | None = None) -> list[dict[str, Any]]:
        now = time.time() if timestamp is None else float(timestamp)
        if frame is None or not hasattr(frame, "shape") or len(frame.shape) < 2:
            return []
        self._buffer.append((now, frame.copy()))
        cutoff = now - self.pre_seconds
        while self._buffer and self._buffer[0][0] < cutoff:
            self._buffer.popleft()
        finished: list[dict[str, Any]] = []
        for pending in list(self._pending):
            pending["frames"].append(frame.copy())
            pending["last_ts"] = now
            if now >= pending["until"]:
                clip = self._finalize(pending)
                if clip:
                    finished.append(clip)
                self._pending.remove(pending)
        return finished

    def trigger(
        self, event_key: str, timestamp: float | None = None,
        frame: np.ndarray | None = None, events: list[dict[str, Any]] | None = None,
        force: bool = False,
    ) -> list[dict[str, Any]]:
        now = time.time() if timestamp is None else float(timestamp)
        key = str(event_key or "event")
        if not force and any(p["event_key"] == key and now - p["started_at"] < max(1.0, self.post_seconds) for p in self._pending):
            return []
        snapshot_frame = frame if frame is not None else (self._buffer[-1][1] if self._buffer else None)
        snapshot_path = None
        if snapshot_frame is not None:
            snap_name = f"{self.storage_key}_{int(now * 1000)}_{_safe_key(key)}.jpg"
            snap_file = self.output_dir / snap_name
            try:
                cv2.imwrite(str(snap_file), snapshot_frame)
                snapshot_path = snap_file.name
            except Exception:  # noqa: BLE001
                snapshot_path = None
        pending = {
            "event_key": key, "started_at": now, "until": now + self.post_seconds,
            "frames": [f for _, f in self._buffer], "last_ts": now,
            "snapshot": snapshot_path, "events": events or [],
        }
        if self.post_seconds <= 0:
            clip = self._finalize(pending)
            return [clip] if clip else []
        self._pending.append(pending)
        return []

    def _finalize(self, pending: dict[str, Any]) -> dict[str, Any] | None:
        frames = pending.get("frames") or []
        if not frames:
            return None
        h, w = frames[0].shape[:2]
        clip_id = f"{self.storage_key}_{int(pending['started_at'] * 1000)}_{_safe_key(pending['event_key'])}"
        mp4_name = f"{clip_id}.mp4"
        mp4_path = self.output_dir / mp4_name
        writer = cv2.VideoWriter(str(mp4_path), cv2.VideoWriter.fourcc(*"mp4v"), self.fps, (w, h))
        if not writer.isOpened():
            writer.release()
            return None
        try:
            for frame in frames:
                if frame.shape[:2] != (h, w):
                    frame = cv2.resize(frame, (w, h))
                writer.write(frame)
        finally:
            writer.release()
        info = {
            "clip_id": clip_id, "camera_id": self.camera_id,
            "clip": mp4_name, "snapshot": pending.get("snapshot"),
            "event_key": pending.get("event_key"),
            "started_at": pending.get("started_at"), "ended_at": pending.get("last_ts"),
            "frames": len(frames), "fps": self.fps,
            "size_bytes": mp4_path.stat().st_size if mp4_path.exists() else 0,
            "events": pending.get("events") or [],
        }
        self._history.append(info)
        if len(self._history) > self.max_history:
            for old in self._history[:-self.max_history]:
                for key in ("clip", "snapshot"):
                    old_name = old.get(key)
                    if old_name:
                        try:
                            (self.output_dir / old_name).unlink(missing_ok=True)
                        except OSError:
                            pass
            self._history = self._history[-self.max_history:]
        self._save_index()
        return info

    def flush(self) -> list[dict[str, Any]]:
        """立即结束所有待写片段（停止摄像头或关闭服务时调用，避免丢证据）。"""
        finished: list[dict[str, Any]] = []
        for pending in list(self._pending):
            clip = self._finalize(pending)
            if clip:
                finished.append(clip)
        self._pending.clear()
        return finished

    def list_clips(self) -> list[dict[str, Any]]:
        return list(reversed(self._history))

    def resolve_clip(self, name: str) -> Path | None:
        safe = Path(str(name)).name
        if not safe or safe != str(name):
            return None
        path = (self.output_dir / safe).resolve()
        if path.parent != self.output_dir.resolve():
            return None
        if not path.exists():
            return None
        return path
