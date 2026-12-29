"""复核分级与静止目标过滤（参考 Frigate review/severity.py 的静态目标过滤/区域标签思路）。"""
from __future__ import annotations

import time
from typing import Any


def _iou(a: list[float], b: list[float]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    denom = area_a + area_b - inter
    return inter / denom if denom > 0 else 0.0


class StaticObjectFilter:
    """连续多帧框几乎不变且持续超过 static_seconds 的目标判为静止（抑制静止误报）。"""

    def __init__(self, static_seconds: float = 30.0, iou_threshold: float = 0.98) -> None:
        self.static_seconds = max(0.0, float(static_seconds))
        self.iou_threshold = float(iou_threshold)
        self._state: dict[str, dict[str, Any]] = {}

    def update(self, detections: list[dict[str, Any]], timestamp: float | None = None) -> list[str]:
        now = time.time() if timestamp is None else float(timestamp)
        seen: set[str] = set()
        static_ids: list[str] = []
        for det in detections:
            tid = det.get("track_id")
            if not tid:
                continue
            key = str(tid)
            seen.add(key)
            bbox = [float(v) for v in det.get("bbox", [])[:4]]
            if len(bbox) < 4:
                continue
            item = self._state.get(key)
            if item is None:
                self._state[key] = {"bbox": bbox, "since": now}
                continue
            if _iou(item["bbox"], bbox) >= self.iou_threshold:
                if now - item["since"] >= self.static_seconds > 0:
                    static_ids.append(key)
            else:
                self._state[key] = {"bbox": bbox, "since": now}
        # 清理长时间未出现的轨迹
        for key in list(self._state.keys()):
            if key not in seen:
                self._state.pop(key, None)
        return sorted(set(static_ids))

    def reset(self) -> None:
        self._state.clear()


class ReviewClassifier:
    """给事件补充复核等级：高危/规则 R1–R8 必复核，静止目标标记为低优先级。"""

    def __init__(
        self,
        static_filter: StaticObjectFilter | None = None,
        review_rules: tuple[str, ...] = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"),
        high_severities: tuple[str, ...] = ("high", "medium"),
    ) -> None:
        self.static_filter = static_filter or StaticObjectFilter()
        self.review_rules = set(review_rules)
        self.high_severities = set(high_severities)

    def assess(
        self,
        detections: list[dict[str, Any]],
        events: list[dict[str, Any]],
        zones: dict[str, Any] | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        static_tracks = self.static_filter.update(detections, timestamp)
        static_set = set(static_tracks)
        reviewed: list[dict[str, Any]] = []
        for ev in events or []:
            rule = str(ev.get("rule") or "")
            severity = str(ev.get("severity") or "low")
            reasons: list[str] = []
            if rule in self.review_rules:
                reasons.append(f"规则 {rule} 纳入复核")
            if severity in self.high_severities:
                reasons.append(f"{severity} 级风险")
            track_id = str(ev.get("track_id") or "")
            if track_id and track_id in static_set:
                reasons.append("目标长时间静止，降级为低优先级")
            review = bool(reasons) and not (track_id and track_id in static_set and severity == "low")
            reviewed.append({
                **ev,
                "review": review,
                "review_severity": "low" if track_id and track_id in static_set and severity == "low" else severity,
                "review_reasons": reasons,
            })
        return {
            "review_required": any(e["review"] for e in reviewed),
            "static_tracks": static_tracks,
            "zones_active": sorted((zones or {}).keys()),
            "events": reviewed,
        }
