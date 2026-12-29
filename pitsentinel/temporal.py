"""跨帧事件确认与冷却门。

直接参考并改编自 MIT 许可开源项目 Construction-PPE-Detection：
https://github.com/Ansarimajid/Construction-PPE-Detection
- app/core/violation_checker.py：按 track 持久化状态、persist/cooldown 计时、TTL 清理
- app/core/ppe_assigner.py：PPEStatusSmoother 的按 track 滑动窗口与多数投票思想

Original work Copyright (c) 2025 Ansari Majid Ali, licensed under MIT.
本文件为适配基坑哨兵事件模型的重写/改编：把“未戴安全帽”专用逻辑泛化为任意
dedupe_key 的跨帧确认（confirm_frames）+ 冷却（cooldown_seconds）+ TTL 状态清理，
不复制上游任何业务数据；证据字段以深拷贝写回，避免污染规则引擎原始输出。
"""
from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class _TrackState:
    hits: int = 0
    first_seen: float = 0.0
    last_seen: float = 0.0
    last_emit: float = 0.0


class EventGate:
    """Per-dedupe-key temporal confinement filter for rule events.

    A rule event is emitted only after the same ``dedupe_key`` has been observed
    in ``confirm_frames`` consecutive frames, and not more often than every
    ``cooldown_seconds``. Tracks unseen for ``state_ttl_seconds`` are dropped.
    """

    def __init__(
        self,
        confirm_frames: int = 3,
        cooldown_seconds: float = 10.0,
        state_ttl_seconds: float = 60.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if confirm_frames < 1:
            raise ValueError("confirm_frames must be >= 1")
        if cooldown_seconds < 0:
            raise ValueError("cooldown_seconds must be >= 0")
        if state_ttl_seconds <= 0:
            raise ValueError("state_ttl_seconds must be > 0")
        self.confirm_frames = int(confirm_frames)
        self.cooldown_seconds = float(cooldown_seconds)
        self.state_ttl_seconds = float(state_ttl_seconds)
        self.clock = clock
        self._states: dict[str, _TrackState] = {}

    def filter(self, events: list[dict[str, Any]], now: float | None = None) -> list[dict[str, Any]]:
        """Return confirmed events for the current frame (input list is not mutated)."""
        ts = self.clock() if now is None else float(now)
        emitted: list[dict[str, Any]] = []
        for event in events:
            key = str(event.get("dedupe_key") or "")
            if not key:
                # Events without a stable key cannot be confirmed across frames; keep them.
                emitted.append(event)
                continue
            state = self._states.get(key)
            if state is None:
                state = self._states[key] = _TrackState(first_seen=ts, last_seen=ts)
            elif ts - state.last_seen > self.state_ttl_seconds:
                # Track disappeared long enough to be considered a new streak.
                state.hits = 0
                state.first_seen = ts
            state.last_seen = ts
            state.hits = min(self.confirm_frames, state.hits + 1)
            confirmed = state.hits >= self.confirm_frames
            cooled = state.last_emit == 0.0 or (ts - state.last_emit) >= self.cooldown_seconds
            if confirmed and cooled:
                state.last_emit = ts
                out = copy.deepcopy(event)
                evidence = out.get("evidence")
                if not isinstance(evidence, dict):
                    evidence = {}
                    out["evidence"] = evidence
                evidence["temporal"] = {
                    "confirm_frames": self.confirm_frames,
                    "hits": state.hits,
                    "confirmed_at": round(ts, 3),
                }
                emitted.append(out)

        stale = [key for key, state in self._states.items() if ts - state.last_seen > self.state_ttl_seconds]
        for key in stale:
            del self._states[key]
        return emitted

    def reset(self) -> None:
        self._states.clear()

    def stats(self) -> dict[str, int]:
        return {
            "tracked_keys": len(self._states),
            "confirm_frames": self.confirm_frames,
        }
