"""检测模型级评估（基于 supervision.metrics）：mAP@50/75/50-95 与混淆矩阵。

输入统一为本项目字典检测格式：[{"bbox":[x1,y1,x2,y2], "label":"person", "confidence":0.9}, ...]
"""
from __future__ import annotations

from typing import Any

import numpy as np
import supervision as sv
from supervision.metrics import F1Score, MeanAveragePrecision, MeanAverageRecall, Precision, Recall
from supervision.metrics.detection import ConfusionMatrix

DEFAULT_CLASSES = [
    "person", "machinery", "truck", "no_helmet", "no_vest",
    "guardrail_missing", "edge_open",
]


def _to_sv(items: list[dict[str, Any]], class_to_id: dict[str, int], *, with_confidence: bool) -> sv.Detections:
    if not items:
        det = sv.Detections(
            xyxy=np.empty((0, 4), dtype=float),
            class_id=np.empty((0,), dtype=int),
        )
        if with_confidence:
            det.confidence = np.empty((0,), dtype=float)
        return det
    xyxy = np.asarray([d["bbox"][:4] for d in items], dtype=float)
    if xyxy.ndim != 2 or xyxy.shape[1] != 4:
        raise ValueError("每个检测的 bbox 必须是 4 个数字 [x1,y1,x2,y2]")
    class_ids = []
    for d in items:
        label = str(d.get("label") or "")
        if label not in class_to_id:
            raise ValueError(f"未知检测类别：{label!r}")
        class_ids.append(class_to_id[label])
    det = sv.Detections(xyxy=xyxy, class_id=np.asarray(class_ids, dtype=int))
    if with_confidence:
        det.confidence = np.asarray([float(d.get("confidence", 1.0)) for d in items], dtype=float)
    return det


def evaluate_detection_batch(
    predictions: list[list[dict[str, Any]]],
    targets: list[list[dict[str, Any]]],
    classes: list[str] | None = None,
    conf_threshold: float = 0.3,
    iou_threshold: float = 0.5,
) -> dict[str, Any]:
    """按图像批次计算 mAP 与目标检测混淆矩阵（逐图一一对应）。"""
    if len(predictions) != len(targets):
        raise ValueError(f"predictions 与 targets 图像数量不一致：{len(predictions)} != {len(targets)}")
    explicit_classes = classes is not None
    class_names = list(classes) if classes is not None else list(DEFAULT_CLASSES)
    for bucket in list(predictions) + list(targets):
        for d in bucket:
            label = str(d.get("label") or "")
            if not label:
                raise ValueError("检测项缺少 label")
            if label not in class_names:
                if explicit_classes:
                    raise ValueError(f"未知检测类别：{label!r}（不在 classes 列表中）")
                # 未显式传 classes 时自动并入额外类别，避免静默丢类
                class_names.append(label)
    class_to_id = {name: i for i, name in enumerate(class_names)}
    pred_dets = [_to_sv(rows, class_to_id, with_confidence=True) for rows in predictions]
    target_dets = [_to_sv(rows, class_to_id, with_confidence=False) for rows in targets]
    metric = MeanAveragePrecision()
    if pred_dets:
        metric.update(pred_dets, target_dets)
        res = metric.compute()
        map50 = float(res.map50)
        map75 = float(res.map75)
        map50_95 = float(res.map50_95)
        per_class: dict[str, dict[str, float | None]] = {}
        try:
            precision = Precision().update(pred_dets, target_dets).compute()
            recall = Recall().update(pred_dets, target_dets).compute()
            f1 = F1Score().update(pred_dets, target_dets).compute()
            mar = MeanAverageRecall().update(pred_dets, target_dets).compute()
            mar100 = float(mar.mAR_at_100)
            prf = {
                "precision_50": round(float(precision.precision_at_50), 4),
                "precision_75": round(float(precision.precision_at_75), 4),
                "recall_50": round(float(recall.recall_at_50), 4),
                "recall_75": round(float(recall.recall_at_75), 4),
                "f1_50": round(float(f1.f1_50), 4),
                "f1_75": round(float(f1.f1_75), 4),
                "mar_100": round(mar100, 4) if mar100 >= 0 else None,
            }
            # 逐类别指标（仅列出批次中真实出现的类）
            def _name(cid: int) -> str:
                return class_names[int(cid)] if 0 <= int(cid) < len(class_names) else str(int(cid))
            for row_i, cid in enumerate(getattr(res, "matched_classes", [])):
                name = _name(cid)
                per_class.setdefault(name, {})
                ap_row = np.asarray(res.ap_per_class[row_i], dtype=float)
                per_class[name]["ap50"] = round(float(ap_row[0]), 4) if len(ap_row) else None
                per_class[name]["map50_95"] = round(float(ap_row.mean()), 4) if len(ap_row) else None
            for row_i, cid in enumerate(getattr(precision, "matched_classes", [])):
                name = _name(cid)
                per_class.setdefault(name, {})
                per_class[name]["precision_50"] = round(float(precision.precision_per_class[row_i][0]), 4)
                per_class[name]["precision_75"] = round(float(precision.precision_per_class[row_i][5]), 4)
            for row_i, cid in enumerate(getattr(recall, "matched_classes", [])):
                name = _name(cid)
                per_class.setdefault(name, {})
                per_class[name]["recall_50"] = round(float(recall.recall_per_class[row_i][0]), 4)
                per_class[name]["recall_75"] = round(float(recall.recall_per_class[row_i][5]), 4)
            for row_i, cid in enumerate(getattr(f1, "matched_classes", [])):
                name = _name(cid)
                per_class.setdefault(name, {})
                per_class[name]["f1_50"] = round(float(f1.f1_per_class[row_i][0]), 4)
                per_class[name]["f1_75"] = round(float(f1.f1_per_class[row_i][5]), 4)
        except Exception:  # noqa: BLE001 - 某些边界批次（全空目标）指标库会自处理，失败时留空
            prf = {}
            per_class = {}
    else:
        map50 = map75 = map50_95 = -1.0
        prf = {}
        per_class = {}
    cm = ConfusionMatrix.from_detections(
        pred_dets, target_dets, classes=class_names,
        conf_threshold=max(0.0, min(1.0, float(conf_threshold))),
        iou_threshold=max(0.0, min(1.0, float(iou_threshold))),
    )
    return {
        "images": len(predictions),
        "classes": class_names,
        "metrics": {
            "map50": round(map50, 4) if map50 >= 0 else None,
            "map75": round(map75, 4) if map75 >= 0 else None,
            "map50_95": round(map50_95, 4) if map50_95 >= 0 else None,
            **prf,
        },
        "confusion_matrix": {
            "labels": class_names + ["background"],
            "matrix": np.asarray(cm.matrix, dtype=int).tolist(),
        },
        "per_class": per_class,
        "thresholds": {"conf": float(conf_threshold), "iou": float(iou_threshold)},
    }
