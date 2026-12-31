from __future__ import annotations

from typing import Any

import numpy as np
import supervision as sv
from trackers import ByteTrackTracker as _ByteTrack

def _iou(a: np.ndarray, b: np.ndarray) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    return float(inter / max(1e-9, area_a + area_b - inter))


class ByteTrackTracker:
    """Class-aware ByteTrack wrapper backed by the `trackers` ecosystem.

    Why a thin wrapper:
    - `trackers.ByteTrackTracker` is a mature Kalman + Hungarian two-stage
      tracker; we do not re-implement motion prediction or IoU matching.
    - The open-source tracker is class-agnostic per instance, while our
      construction scene tracks people / machinery / trucks separately, so we
      keep one ByteTrack instance per label.
    - ByteTrack returns `tracker_id=-1` on the first frame of a new track;
      this wrapper bridges those provisional IDs to the stable `P-001` style
      IDs expected by the rest of the program.
    """

    def __init__(
        self,
        lost_track_buffer: int = 30,
        frame_rate: float = 25.0,
        track_activation_threshold: float = 0.35,
        minimum_consecutive_frames: int = 1,
        minimum_iou_threshold: float = 0.1,
        high_conf_det_threshold: float = 0.35,
        max_provisional_age: int = 15,
        smooth_boxes: bool = True,
        smooth_length: int = 5,
    ) -> None:
        self._kwargs: dict[str, Any] = dict(
            lost_track_buffer=lost_track_buffer,
            frame_rate=frame_rate,
            track_activation_threshold=track_activation_threshold,
            minimum_consecutive_frames=minimum_consecutive_frames,
            minimum_iou_threshold=minimum_iou_threshold,
            high_conf_det_threshold=high_conf_det_threshold,
        )
        self.max_provisional_age = max_provisional_age
        self.smooth_boxes = smooth_boxes
        self.smooth_length = max(1, int(smooth_length))
        self.frame_index = 0
        self._trackers: dict[str, _ByteTrack] = {}
        self._smoothers: dict[str, sv.DetectionsSmoother] = {}
        self._internal_to_external: dict[tuple[str, int], str] = {}
        self._provisional: list[dict[str, Any]] = []
        self._next: dict[str, int] = {}

    def _new_id(self, label: str) -> str:
        n = self._next.get(label, 0) + 1
        self._next[label] = n
        prefix = "".join(part[0].upper() for part in label.split("_"))[:2] or "OB"
        return f"{prefix}-{n:03d}"

    def _tracker(self, label: str) -> _ByteTrack:
        tracker = self._trackers.get(label)
        if tracker is None:
            tracker = _ByteTrack(**self._kwargs)
            self._trackers[label] = tracker
        return tracker

    def _smoother(self, label: str) -> sv.DetectionsSmoother:
        smoother = self._smoothers.get(label)
        if smoother is None:
            smoother = sv.DetectionsSmoother(length=self.smooth_length)
            self._smoothers[label] = smoother
        return smoother

    def _take_provisional(self, label: str, bbox: np.ndarray) -> str | None:
        best: dict[str, Any] | None = None
        best_iou = 0.25
        for item in self._provisional:
            if item["label"] != label:
                continue
            score = _iou(bbox, item["bbox"])
            if score > best_iou:
                best, best_iou = item, score
        if best is None:
            return None
        self._provisional.remove(best)
        return str(best["track_id"])

    def _new_provisional(self, label: str, bbox: np.ndarray) -> str:
        track_id = self._new_id(label)
        self._provisional.append(
            {"label": label, "track_id": track_id, "bbox": np.asarray(bbox, dtype=float), "last_seen": self.frame_index}
        )
        self._provisional = [
            p for p in self._provisional if self.frame_index - p["last_seen"] <= self.max_provisional_age
        ]
        return track_id

    def update(self, detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.frame_index += 1
        if not detections:
            self._provisional = [
                p for p in self._provisional if self.frame_index - p["last_seen"] <= self.max_provisional_age
            ]
            return []

        results: list[dict[str, Any] | None] = [None] * len(detections)
        by_label: dict[str, list[int]] = {}
        for idx, det in enumerate(detections):
            by_label.setdefault(str(det["label"]), []).append(idx)

        for label, indices in by_label.items():
            boxes = np.asarray([detections[i]["bbox"] for i in indices], dtype=float)
            scores = np.asarray([detections[i].get("confidence", 1.0) for i in indices], dtype=float)
            sv_det = sv.Detections(
                xyxy=boxes,
                confidence=scores,
                class_id=np.zeros(len(indices), dtype=np.int64),
                data={"orig_index": np.asarray(indices, dtype=np.int64)},
            )
            tracked = self._tracker(label).update(sv_det)
            if self.smooth_boxes and len(tracked) > 0:
                # supervision DetectionsSmoother：按 tracker_id 对框/置信度做滑动平均，抑制抖动。
                tracked = self._smoother(label).update_with_detections(tracked)
            if tracked.data and "orig_index" in tracked.data:
                orig_indices = np.asarray(tracked.data["orig_index"]).tolist()
            else:
                orig_indices = indices[: len(tracked)]
            tracker_ids = (
                tracked.tracker_id.tolist() if tracked.tracker_id is not None else [-1] * len(orig_indices)
            )
            if len(tracker_ids) < len(orig_indices):
                tracker_ids = list(tracker_ids) + [-1] * (len(orig_indices) - len(tracker_ids))
            local_by_orig = {int(orig): local for local, orig in enumerate(indices)}
            for local_j, raw_orig_idx in enumerate(orig_indices):
                orig_idx = int(raw_orig_idx)
                local_idx = local_by_orig.get(orig_idx, local_j)
                if not (0 <= local_idx < len(boxes)) or local_j >= len(boxes):
                    continue
                bbox = boxes[local_idx]
                tid = int(tracker_ids[local_j]) if local_j < len(tracker_ids) else -1
                if tid >= 0:
                    key = (label, tid)
                    ext = self._internal_to_external.get(key)
                    if ext is None:
                        ext = self._take_provisional(label, bbox) or self._new_id(label)
                        self._internal_to_external[key] = ext
                else:
                    ext = self._take_provisional(label, bbox) or self._new_provisional(label, bbox)
                target_idx = orig_idx if 0 <= orig_idx < len(detections) else indices[local_idx]
                out = dict(detections[target_idx])
                if local_j < len(tracked.xyxy):
                    out["bbox"] = [float(v) for v in tracked.xyxy[local_j]]
                if tracked.confidence is not None and local_j < len(tracked.confidence):
                    out["confidence"] = float(tracked.confidence[local_j])
                out["track_id"] = ext
                results[target_idx] = out

        return [r for r in results if r is not None]


# Backward-compatible alias for older imports.
IoUTracker = ByteTrackTracker