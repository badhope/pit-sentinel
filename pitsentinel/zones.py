"""危险区域电子围栏（基于 supervision.PolygonZone，结合 Frigate ZoneConfig 的滞回/滞留思路）。

配置项（每区域）：
  name: 区域名
  polygon: [[x,y], ...] 像素多边形（至少 3 点）
  labels: 目标类别，默认 ["person"]
  minimum_crossing_threshold: 进出判定连续帧去抖，默认 2
  max_absent_frames: 离开多少帧后清理轨迹状态，默认 15
  loitering_seconds: 滞留告警秒数（>0 时输出 loitering_track_ids），默认 0
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import numpy as np
import supervision as sv


class _TrackIdMap:
    """把 (label, track_id) 稳定映射为唯一的非负整数。

    supervision 的 PolygonZone / LineZone 以整数 tracker_id 维护状态；不同类别
    可能出现相同尾号（如 P-001 与 T-001），直接抽数字会碰撞，导致区域内人数/
    越线状态被合并。这里为每个 (label, track_id) 分配自增整数，首次分配为 1，
    兼容既有 API 输出与测试。
    """

    def __init__(self) -> None:
        self._ids: dict[tuple[str, str], int] = {}
        self._next = 1

    def __call__(self, det: dict[str, Any]) -> int:
        raw = det.get("track_id")
        if raw is None or str(raw).strip() == "":
            return -1
        key = (str(det.get("label") or ""), str(raw))
        existing = self._ids.get(key)
        if existing is None:
            existing = self._next
            self._next += 1
            self._ids[key] = existing
        return existing


@dataclass
class _ZoneState:
    name: str
    polygon: list[list[float]]
    labels: tuple[str, ...]
    loitering_seconds: float
    min_confidence: float
    zone: sv.PolygonZone
    inside_since: dict[int, float]
    tracker_ids: _TrackIdMap


class ZoneMonitor:
    def __init__(self, zones: list[dict[str, Any]] | None = None) -> None:
        self._zones: list[_ZoneState] = []
        for raw in zones or []:
            name = str(raw.get("name") or "").strip() or f"zone-{len(self._zones) + 1}"
            polygon = [[float(p[0]), float(p[1])] for p in raw.get("polygon", [])]
            if len(polygon) < 3:
                raise ValueError(f"区域 {name!r} 的 polygon 至少需要 3 个点")
            labels = tuple(str(x) for x in (raw.get("labels") or ["person"]))
            zone = sv.PolygonZone(
                polygon=np.asarray(polygon, dtype=float),
                triggering_anchors=(sv.Position.BOTTOM_CENTER,),
                minimum_crossing_threshold=max(1, int(raw.get("minimum_crossing_threshold", 2))),
                max_absent_frames=max(1, int(raw.get("max_absent_frames", 15))),
            )
            self._zones.append(_ZoneState(
                name=name, polygon=polygon, labels=labels,
                loitering_seconds=max(0.0, float(raw.get("loitering_seconds", 0.0))),
                min_confidence=max(0.0, min(1.0, float(raw.get("min_confidence", 0.0)))),
                zone=zone, inside_since={}, tracker_ids=_TrackIdMap(),
            ))

    def update(self, detections: list[dict[str, Any]], timestamp: float | None = None) -> dict[str, dict[str, Any]]:
        now = time.time() if timestamp is None else float(timestamp)
        out: dict[str, dict[str, Any]] = {}
        for state in self._zones:
            rows = [
                d for d in detections
                if str(d.get("label") or "") in state.labels and len(d.get("bbox") or []) >= 4
                and float(d.get("confidence", 1.0)) >= state.min_confidence
            ]
            if rows:
                xyxy = np.asarray([d["bbox"][:4] for d in rows], dtype=float)
                label_to_id = {label: i for i, label in enumerate(state.labels)}
                class_ids = np.asarray([label_to_id[str(d.get("label"))] for d in rows], dtype=int)
                tracker_ids = np.asarray([state.tracker_ids(d) for d in rows], dtype=int)
                dets = sv.Detections(xyxy=xyxy, class_id=class_ids, tracker_id=tracker_ids)
            else:
                dets = sv.Detections(
                    xyxy=np.empty((0, 4), dtype=float),
                    class_id=np.empty((0,), dtype=int),
                    tracker_id=np.empty((0,), dtype=int),
                )
            inside_mask = state.zone.trigger(dets)
            inside_tracks: list[int] = []
            if len(dets) > 0 and inside_mask is not None and dets.tracker_id is not None:
                for i in np.flatnonzero(inside_mask):
                    tid = int(dets.tracker_id[i])
                    if tid >= 0 and tid not in inside_tracks:
                        inside_tracks.append(tid)
            active = set(inside_tracks)
            state.inside_since = {tid: ts for tid, ts in state.inside_since.items() if tid in active}
            for tid in inside_tracks:
                state.inside_since.setdefault(tid, now)
            loitering = [
                tid for tid, ts in state.inside_since.items()
                if state.loitering_seconds > 0 and now - ts >= state.loitering_seconds
            ] if state.loitering_seconds > 0 else []
            out[state.name] = {
                "polygon": state.polygon,
                "labels": list(state.labels),
                "current_count": int(state.zone.current_count),
                "in_count": int(state.zone.in_count),
                "out_count": int(state.zone.out_count),
                "inside_track_ids": inside_tracks,
                "loitering_track_ids": sorted(loitering),
                "loitering_seconds": state.loitering_seconds,
            }
        return out

    def reset(self) -> None:
        for state in self._zones:
            state.zone.reset()
            state.inside_since.clear()


class LineMonitor:
    """越线计数（基于 supervision.LineZone，用于坡道/通道人员或车辆越线统计）。"""

    def __init__(self, lines: list[dict[str, Any]] | None = None) -> None:
        # 保存构造参数：supervision 0.34 的 LineZone 没有 reset()，重置时按原参数重建
        self._line_specs: list[tuple[str, tuple[str, ...], dict[str, Any], float]] = []
        self._lines: list[tuple[str, tuple[str, ...], sv.LineZone, float, _TrackIdMap]] = []
        for raw in lines or []:
            name = str(raw.get("name") or "").strip() or f"line-{len(self._lines) + 1}"
            start = raw.get("start") or []
            end = raw.get("end") or []
            if len(start) < 2 or len(end) < 2:
                raise ValueError(f"越线 {name!r} 需要 start/end 各 2 个坐标")
            labels = tuple(str(x) for x in (raw.get("labels") or ["person"]))
            kwargs: dict[str, Any] = {
                "start": sv.Point(float(start[0]), float(start[1])),
                "end": sv.Point(float(end[0]), float(end[1])),
                "triggering_anchors": (sv.Position.BOTTOM_CENTER,),
                "minimum_crossing_threshold": max(1, int(raw.get("minimum_crossing_threshold", 1))),
                "max_absent_frames": max(1, int(raw.get("max_absent_frames", 15))),
            }
            min_conf = max(0.0, min(1.0, float(raw.get("min_confidence", 0.0))))
            self._line_specs.append((name, labels, kwargs, min_conf))
            self._lines.append((name, labels, sv.LineZone(**kwargs), min_conf, _TrackIdMap()))

    def update(self, detections: list[dict[str, Any]], timestamp: float | None = None) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name, labels, zone, min_conf, tracker_ids in self._lines:
            rows = [
                d for d in detections
                if str(d.get("label") or "") in labels and len(d.get("bbox") or []) >= 4
                and float(d.get("confidence", 1.0)) >= min_conf
            ]
            if rows:
                label_to_id = {label: i for i, label in enumerate(labels)}
                dets = sv.Detections(
                    xyxy=np.asarray([d["bbox"][:4] for d in rows], dtype=float),
                    class_id=np.asarray([label_to_id[str(d.get("label"))] for d in rows], dtype=int),
                    tracker_id=np.asarray([tracker_ids(d) for d in rows], dtype=int),
                )
            else:
                dets = sv.Detections(
                    xyxy=np.empty((0, 4), dtype=float),
                    class_id=np.empty((0,), dtype=int),
                    tracker_id=np.empty((0,), dtype=int),
                )
            crossed_in, crossed_out = zone.trigger(dets)
            tids = dets.tracker_id.tolist() if len(dets) > 0 and dets.tracker_id is not None else []
            out[name] = {
                "in_count": int(zone.in_count),
                "out_count": int(zone.out_count),
                "crossed_in_track_ids": [int(tids[i]) for i in np.flatnonzero(crossed_in)] if len(tids) else [],
                "crossed_out_track_ids": [int(tids[i]) for i in np.flatnonzero(crossed_out)] if len(tids) else [],
            }
        return out

    def reset(self) -> None:
        for idx, (name, labels, kwargs, min_conf) in enumerate(self._line_specs):
            _, _, _, _, tracker_ids = self._lines[idx]
            self._lines[idx] = (name, labels, sv.LineZone(**kwargs), min_conf, tracker_ids)
