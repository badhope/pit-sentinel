"""PPE 归属与轨迹级状态平滑（逐行学习并改编自 Construction-PPE-Detection）。

Reference (MIT):
https://github.com/Ansarimajid/Construction-PPE-Detection
- app/core/ppe_assigner.py: head_region / torso_region / _overlap_fraction / _assign /
  analyze_persons / PPEStatusSmoother
Copyright (c) 2025 Ansari Majid Ali (see NOTICE).

Adaptation for Pit Sentinel:
- Detection inputs are schema-like dicts: {"label", "bbox": [x1,y1,x2,y2], "confidence", "track_id"}
  instead of the upstream dataclass; no pose keypoints yet (bbox fallback regions are identical
  to the upstream fallback).
- Outputs PersonPPEStatus + schema-compatible no_helmet/no_vest detection dicts so the existing
  RiskEngine R6 rule consumes them without a second mapping layer.
"""
from __future__ import annotations

import dataclasses
from collections import deque
from dataclasses import dataclass
from typing import Any

import numpy as np

MIN_ITEM_OVERLAP = 0.3  # fraction of a PPE box that must fall inside the body region


def _box(obj: dict[str, Any]) -> np.ndarray:
    return np.array(obj["bbox"], dtype=float)


def head_region(person: dict[str, Any]) -> np.ndarray:
    """Region where a worn hardhat should appear (bbox fallback without pose)."""
    x1, y1, x2, y2 = _box(person)
    h = y2 - y1
    return np.array([x1, y1 - 0.1 * h, x2, y1 + 0.3 * h], dtype=float)


def torso_region(person: dict[str, Any]) -> np.ndarray:
    """Region where a worn safety vest should appear (bbox fallback without pose)."""
    x1, y1, x2, y2 = _box(person)
    h = y2 - y1
    return np.array([x1, y1 + 0.2 * h, x2, y1 + 0.7 * h], dtype=float)


def overlap_fraction(items: np.ndarray, regions: np.ndarray) -> np.ndarray:
    """(N, M) fraction of each item box's area lying inside each region box."""
    if len(items) == 0 or len(regions) == 0:
        return np.zeros((len(items), len(regions)))
    x1 = np.maximum(items[:, None, 0], regions[None, :, 0])
    y1 = np.maximum(items[:, None, 1], regions[None, :, 1])
    x2 = np.minimum(items[:, None, 2], regions[None, :, 2])
    y2 = np.minimum(items[:, None, 3], regions[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area = (items[:, 2] - items[:, 0]) * (items[:, 3] - items[:, 1])
    return inter / np.maximum(area[:, None], 1e-9)


def _assign(items: list[dict[str, Any]], regions: np.ndarray) -> set[int]:
    """Assign each PPE item to at most one person region; return indices of people that got one."""
    if not items or len(regions) == 0:
        return set()
    overlap = overlap_fraction(np.array([_box(d) for d in items]), regions)
    owners: set[int] = set()
    for row in overlap:
        best = int(np.argmax(row))
        if row[best] >= MIN_ITEM_OVERLAP:
            owners.add(best)
    return owners


@dataclass
class PersonPPEStatus:
    person: dict[str, Any]
    has_hardhat: bool
    has_vest: bool

    @property
    def track_id(self) -> Any:
        return self.person.get("track_id")


def assign_ppe(
    persons: list[dict[str, Any]],
    hardhats: list[dict[str, Any]],
    vests: list[dict[str, Any]],
) -> list[PersonPPEStatus]:
    """Work out which tracked person is wearing which PPE item via region overlap."""
    if not persons:
        return []
    heads = np.array([head_region(p) for p in persons]).reshape(-1, 4)
    torsos = np.array([torso_region(p) for p in persons]).reshape(-1, 4)
    with_hardhat = _assign(hardhats, heads)
    with_vest = _assign(vests, torsos)
    return [
        PersonPPEStatus(person=p, has_hardhat=i in with_hardhat, has_vest=i in with_vest)
        for i, p in enumerate(persons)
    ]


class PPEStatusSmoother:
    """Majority vote of each tracked worker's PPE status over their last ``window`` frames."""

    def __init__(self, window: int = 15, max_idle_frames: int = 90) -> None:
        self.window = window
        self.max_idle_frames = max_idle_frames
        self._history: dict[Any, deque[tuple[bool, bool]]] = {}
        self._last_seen: dict[Any, int] = {}
        self._frame = 0

    def update(self, persons: list[PersonPPEStatus]) -> list[PersonPPEStatus]:
        self._frame += 1
        smoothed: list[PersonPPEStatus] = []
        for status in persons:
            if status.track_id is None or self.window <= 1:
                smoothed.append(status)
                continue
            history = self._history.setdefault(status.track_id, deque(maxlen=self.window))
            history.append((status.has_hardhat, status.has_vest))
            self._last_seen[status.track_id] = self._frame
            n = len(history)
            smoothed.append(dataclasses.replace(
                status,
                has_hardhat=2 * sum(h for h, _ in history) >= n,
                has_vest=2 * sum(v for _, v in history) >= n,
            ))
        for track_id in [t for t, f in self._last_seen.items() if self._frame - f > self.max_idle_frames]:
            del self._history[track_id]
            del self._last_seen[track_id]
        return smoothed

    def reset(self) -> None:
        self._history.clear()
        self._last_seen.clear()
        self._frame = 0


def violations_from_statuses(statuses: list[PersonPPEStatus]) -> list[dict[str, Any]]:
    """Convert smoothed PPE statuses into RiskEngine schema detections (no_helmet/no_vest)."""
    out: list[dict[str, Any]] = []
    for status in statuses:
        person = status.person
        conf = float(person.get("confidence", 0.9) or 0.9)
        base = {
            "bbox": list(person["bbox"]),
            "confidence": round(conf, 4),
            "track_id": status.track_id,
            "world_xy": person.get("world_xy"),
        }
        if not status.has_hardhat:
            out.append({**base, "label": "no_helmet"})
        if not status.has_vest:
            out.append({**base, "label": "no_vest"})
    return out
