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

from .pose import HEAD_KEYPOINTS, TORSO_KEYPOINTS, Pose, match_poses

MIN_ITEM_OVERLAP = 0.3  # fraction of a PPE box that must fall inside the body region


def _box(obj: dict[str, Any]) -> np.ndarray:
    return np.array(obj["bbox"], dtype=float)


def head_region(person: dict[str, Any], pose: Pose | None = None) -> np.ndarray:
    """Region where a worn hardhat should appear；有姿态时用面部关键点，否则退回人体框比例区域。"""
    x1, y1, x2, y2 = _box(person)
    w = x2 - x1
    h = y2 - y1
    pts = pose.visible(HEAD_KEYPOINTS) if pose is not None else np.empty((0, 2))
    if len(pts):
        cx, cy = pts.mean(axis=0)
        size = max(float(np.ptp(pts[:, 0])), 0.25 * w)
        return np.array([cx - size, cy - 1.5 * size, cx + size, cy + 0.75 * size], dtype=float)
    return np.array([x1, y1 - 0.1 * h, x2, y1 + 0.3 * h], dtype=float)


def torso_region(person: dict[str, Any], pose: Pose | None = None) -> np.ndarray:
    """Region where a worn safety vest should appear；有肩/髋关键点时按躯干范围，否则退回比例区域。"""
    x1, y1, x2, y2 = _box(person)
    w = x2 - x1
    h = y2 - y1
    pts = pose.visible(TORSO_KEYPOINTS) if pose is not None else np.empty((0, 2))
    if len(pts) >= 2:
        px1, py1 = pts.min(axis=0)
        px2, py2 = pts.max(axis=0)
        if py2 - py1 < 0.2 * h:  # hips not visible
            py2 = py1 + 0.4 * h
        pad = 0.2 * w
        return np.array([px1 - pad, py1 - 0.05 * h, px2 + pad, py2], dtype=float)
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
    pose: Pose | None = None

    @property
    def track_id(self) -> Any:
        return self.person.get("track_id")


def assign_ppe(
    persons: list[dict[str, Any]],
    hardhats: list[dict[str, Any]],
    vests: list[dict[str, Any]],
    poses: list[Pose] | None = None,
) -> list[PersonPPEStatus]:
    """Work out which tracked person is wearing which PPE item via region overlap (+ optional pose)."""
    if not persons:
        return []
    matched_poses: list[Pose | None] = match_poses(persons, poses or [])
    heads = np.array([head_region(p, pose) for p, pose in zip(persons, matched_poses, strict=True)]).reshape(-1, 4)
    torsos = np.array([torso_region(p, pose) for p, pose in zip(persons, matched_poses, strict=True)]).reshape(-1, 4)
    with_hardhat = _assign(hardhats, heads)
    with_vest = _assign(vests, torsos)
    return [
        PersonPPEStatus(
            person=p, has_hardhat=i in with_hardhat, has_vest=i in with_vest,
            pose=matched_poses[i] if i < len(matched_poses) else None,
        )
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
