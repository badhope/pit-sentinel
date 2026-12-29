from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any
import math

import cv2
import numpy as np


COCO_CLASSES = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus",
    "train", "truck", "boat", "traffic light", "fire hydrant",
    "stop sign", "parking meter", "bench", "bird", "cat", "dog",
    "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe",
    "backpack", "umbrella", "handbag", "tie", "suitcase", "frisbee",
    "skis", "snowboard", "sports ball", "kite", "baseball bat",
    "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl",
    "banana", "apple", "sandwich", "orange", "broccoli", "carrot",
    "hot dog", "pizza", "donut", "cake", "chair", "couch",
    "potted plant", "bed", "dining table", "toilet", "tv", "laptop",
    "mouse", "remote", "keyboard", "cell phone", "microwave",
    "oven", "toaster", "sink", "refrigerator", "book", "clock",
    "vase", "scissors", "teddy bear", "hair drier", "toothbrush",
)

# COCO does not include construction-specific classes such as excavator.
# This baseline maps people and road vehicles into the schema consumed by the
# rule engine; a construction-specific head can replace this mapping later.
COCO_TO_SCHEMA = {
    "person": "person",
    "car": "vehicle",
    "truck": "vehicle",
    "bus": "vehicle",
}


@dataclass
class Detection:
    label: str
    raw_class: str
    confidence: float
    bbox: tuple[float, float, float, float]

    def to_schema_dict(self) -> dict[str, Any]:
        return {
            "track_id": None,
            "label": self.label,
            "confidence": round(float(self.confidence), 4),
            "bbox": [round(float(v), 1) for v in self.bbox],
            "world_xy": None,
        }


class YoloXDetector:
    """OpenCV DNN YOLOX-S ONNX baseline (Apache-2.0 OpenCV Zoo model).

    The model detects COCO classes. It is useful as a baseline / smoke test for
    the edge ingestion path; production should use a construction-specific
    model that also emits `excavator` and `machinery` classes.
    """

    def __init__(
        self,
        model_path: str | Path,
        conf_threshold: float = 0.35,
        nms_threshold: float = 0.5,
        obj_threshold: float = 0.5,
        input_size: tuple[int, int] = (640, 640),
    ) -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"YOLOX ONNX model not found: {path}")
        self.net = cv2.dnn.readNet(str(path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.input_size = input_size
        self.conf_threshold = conf_threshold
        self.nms_threshold = nms_threshold
        self.obj_threshold = obj_threshold
        self.strides = [8, 16, 32]
        self.grids, self.expanded_strides = self._generate_anchors()
        self.output_names = self.net.getUnconnectedOutLayersNames()

    def _generate_anchors(self) -> tuple[np.ndarray, np.ndarray]:
        grids: list[np.ndarray] = []
        strides_out: list[np.ndarray] = []
        h, w = self.input_size
        for stride in self.strides:
            hs, ws = h // stride, w // stride
            xv, yv = np.meshgrid(np.arange(hs), np.arange(ws))
            grid = np.stack((xv, yv), 2).reshape(1, -1, 2)
            grids.append(grid)
            strides_out.append(np.full((*grid.shape[:2], 1), stride))
        return np.concatenate(grids, 1), np.concatenate(strides_out, 1)

    def _letterbox(self, image_bgr: np.ndarray) -> tuple[np.ndarray, float]:
        h, w = self.input_size
        padded = np.ones((h, w, 3), dtype=np.float32) * 114.0
        ratio = min(h / image_bgr.shape[0], w / image_bgr.shape[1])
        resized = cv2.resize(
            image_bgr,
            (int(image_bgr.shape[1] * ratio), int(image_bgr.shape[0] * ratio)),
            interpolation=cv2.INTER_LINEAR,
        ).astype(np.float32)
        padded[: resized.shape[0], : resized.shape[1]] = resized
        return padded, ratio

    def infer(self, image_bgr: np.ndarray) -> list[Detection]:
        input_rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        padded, scale = self._letterbox(input_rgb)
        padded /= 255.0
        padded = (padded - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array(
            [0.229, 0.224, 0.225], dtype=np.float32
        )
        blob = np.transpose(padded, (2, 0, 1))[np.newaxis, ...].astype(np.float32)
        self.net.setInput(blob)
        outputs = self.net.forward(self.output_names)
        dets = self._postprocess(outputs[0])
        results: list[Detection] = []
        for x, y, w, h, score, cls_id in dets:
            raw_name = COCO_CLASSES[int(cls_id)]
            schema_label = COCO_TO_SCHEMA.get(raw_name)
            if schema_label is None:
                continue
            bbox = (max(0.0, x / scale), max(0.0, y / scale), (x + w) / scale, (y + h) / scale)
            results.append(
                Detection(
                    label=schema_label,
                    raw_class=raw_name,
                    confidence=float(score),
                    bbox=tuple(float(v) for v in bbox),  # type: ignore[arg-type]
                )
            )
        results.sort(key=lambda d: d.confidence, reverse=True)
        return results

    def _postprocess(self, outputs: np.ndarray) -> np.ndarray:
        dets = outputs[0].copy()
        dets[:, :2] = (dets[:, :2] + self.grids) * self.expanded_strides
        dets[:, 2:4] = np.exp(dets[:, 2:4]) * self.expanded_strides
        boxes = dets[:, :4]
        boxes_xywh = np.ones_like(boxes)
        boxes_xywh[:, 0] = boxes[:, 0] - boxes[:, 2] / 2.0
        boxes_xywh[:, 1] = boxes[:, 1] - boxes[:, 3] / 2.0
        boxes_xywh[:, 2] = boxes[:, 2]
        boxes_xywh[:, 3] = boxes[:, 3]
        scores = dets[:, 4:5] * dets[:, 5:]
        max_scores = np.amax(scores, axis=1)
        max_scores_idx = np.argmax(scores, axis=1)
        keep = cv2.dnn.NMSBoxesBatched(
            boxes_xywh.tolist(),
            max_scores.tolist(),
            max_scores_idx.tolist(),
            self.conf_threshold,
            self.nms_threshold,
        )
        candidates = np.concatenate(
            [boxes_xywh, max_scores[:, None], max_scores_idx[:, None]], axis=1
        )
        if len(keep) == 0:
            return np.empty((0, 6), dtype=np.float32)
        return candidates[np.array(keep).reshape(-1)]


def read_image(path: str | Path) -> np.ndarray:
    img = cv2.imread(str(path))
    if img is None:
        raise ValueError(f"cannot read image: {path}")
    return img

EXCAVATOR_CLASSES = ("bucket", "arm", "boom", "truck", "unknown")


class ExcavatorRFDetector:
    """RF-DETR nano model fine-tuned for excavator parts and trucks.

    Model: Kvs2026/strata-excavator-detector (Apache-2.0), ONNX 384x384 input.
    Output classes: bucket, arm, boom, truck, unknown. Excavator parts are
    merged into one `machinery` box for the risk engine.
    """

    def __init__(
        self,
        model_path: str | Path,
        conf_threshold: float = 0.35,
        input_size: tuple[int, int] = (384, 384),
        merge_distance: float = 0.55,
    ) -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"excavator ONNX model not found: {path}")
        import onnxruntime as ort

        self.session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        self.conf_threshold = conf_threshold
        self.input_size = input_size
        self.merge_distance = merge_distance
        self.mean = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
        self.std = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)

    def _preprocess(self, image_bgr: np.ndarray) -> np.ndarray:
        h, w = self.input_size
        rgb = cv2.cvtColor(cv2.resize(image_bgr, (w, h)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        rgb = (rgb - self.mean) / self.std
        return np.transpose(rgb, (2, 0, 1))[None, ...].astype(np.float32)

    def infer(self, image_bgr: np.ndarray) -> list[Detection]:
        h, w = image_bgr.shape[:2]
        dets, labels = self.session.run(None, {self.input_name: self._preprocess(image_bgr)})
        probs = 1.0 / (1.0 + np.exp(-labels[0]))
        parts: list[tuple[tuple[float, float, float, float], float, str]] = []
        results: list[Detection] = []
        for i in range(probs.shape[0]):
            cls = int(np.argmax(probs[i]))
            prob = float(probs[i, cls])
            if prob < self.conf_threshold:
                continue
            cx, cy, bw, bh = [float(v) for v in dets[0, i]]
            box = (
                max(0.0, (cx - bw / 2) * w),
                max(0.0, (cy - bh / 2) * h),
                min(float(w), (cx + bw / 2) * w),
                min(float(h), (cy + bh / 2) * h),
            )
            name = EXCAVATOR_CLASSES[cls] if cls < len(EXCAVATOR_CLASSES) else "unknown"
            if name in {"bucket", "arm", "boom"}:
                parts.append((box, prob, name))
            elif name == "truck":
                results.append(Detection("truck", "truck", prob, box))

        # Greedy clustering of excavator parts (arm/boom/bucket) into one machine box.
        groups: list[list[tuple[tuple[float, float, float, float], float, str]]] = []
        for part in parts:
            cx = (part[0][0] + part[0][2]) / 2.0 / max(1.0, w)
            cy = (part[0][1] + part[0][3]) / 2.0 / max(1.0, h)
            placed = False
            for g in groups:
                gx = np.mean([((p[0][0] + p[0][2]) / 2.0 / max(1.0, w)) for p in g])
                gy = np.mean([((p[0][1] + p[0][3]) / 2.0 / max(1.0, h)) for p in g])
                if math.hypot(cx - gx, cy - gy) <= self.merge_distance:
                    g.append(part)
                    placed = True
                    break
            if not placed:
                groups.append([part])
        for g in groups:
            x1 = min(p[0][0] for p in g)
            y1 = min(p[0][1] for p in g)
            x2 = max(p[0][2] for p in g)
            y2 = max(p[0][3] for p in g)
            conf = max(p[1] for p in g)
            results.append(Detection("machinery", "excavator", conf, (x1, y1, x2, y2)))
        results.sort(key=lambda d: d.confidence, reverse=True)
        return results


class ConstructionDetector:
    """Two-model baseline: YOLOX for persons + RF-DETR for excavator parts/trucks."""

    def __init__(
        self,
        person_model_path: str | Path,
        excavator_model_path: str | Path,
        conf_threshold: float = 0.35,
    ) -> None:
        self.person_detector = YoloXDetector(person_model_path, conf_threshold=conf_threshold)
        self.excavator_detector = ExcavatorRFDetector(excavator_model_path, conf_threshold=conf_threshold)

    def infer(self, image_bgr: np.ndarray) -> list[Detection]:
        # YOLOX supplies person boxes; vehicle boxes are left to the construction model
        # to avoid duplicate vehicle detections.
        persons = [d for d in self.person_detector.infer(image_bgr) if d.raw_class == "person"]
        return persons + self.excavator_detector.infer(image_bgr)


def build_detector(
    person_model_path: str | Path,
    excavator_model_path: str | Path | None = None,
    conf_threshold: float = 0.35,
    obj_threshold: float = 0.45,
):
    """CLI 共用：挖机模型存在时用双模型，否则退回人员 YOLOX 单模型。"""
    if excavator_model_path and Path(excavator_model_path).exists():
        return ConstructionDetector(person_model_path, excavator_model_path, conf_threshold=conf_threshold)
    return YoloXDetector(person_model_path, conf_threshold=conf_threshold, obj_threshold=obj_threshold)
