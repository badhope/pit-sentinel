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


# 施工 PPE 10 类（与 Construction-PPE-Detection ppe.yaml / CLASS_COLORS 顺序一致）
PPE_CLASSES = (
    "Hardhat", "Mask", "NO-Hardhat", "NO-Mask", "NO-Safety Vest",
    "Person", "Safety Cone", "Safety Vest", "Machinery", "Vehicle",
)
PPE_SCHEMA_MAP = {
    "Hardhat": "hardhat", "NO-Hardhat": "no_helmet",
    "Safety Vest": "safety_vest", "NO-Safety Vest": "no_vest",
    "Person": "person", "Machinery": "machinery", "Vehicle": "truck",
    "Safety Cone": "cone", "Mask": "mask", "NO-Mask": "no_mask",
    # 部分开源权重（如 mancalazure/construction-ppe-safety）类别名为小写
    "hardhat": "hardhat", "no-hardhat": "no_helmet", "no_hardhat": "no_helmet",
    "safety vest": "safety_vest", "no-safety vest": "no_vest", "no_safety_vest": "no_vest",
    "person": "person", "machinery": "machinery", "vehicle": "truck",
    "safety cone": "cone", "mask": "mask", "no-mask": "no_mask",
}


class YoloV8ONNXDetector:
    """通用 YOLOv5/v8 ONNX 检测器（不依赖 ultralytics/torch，可接导出的 PPE 多类模型）。

    支持输出 (1, 4+nc, N) / (1, N, 4+nc)（YOLOv8）或 (1, N, 5+nc)（YOLOv5，含 objectness）。
    通过 class_names 与 schema_map 映射到本项目风险引擎标签；model_path 与 session 二选一（session 用于测试/复用）。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        class_names: tuple[str, ...] | list[str] = PPE_CLASSES,
        schema_map: dict[str, str] | None = None,
        conf_threshold: float = 0.35,
        nms_threshold: float = 0.45,
        input_size: tuple[int, int] = (640, 640),
        session: Any = None,
        input_name: str | None = None,
        resize_mode: str = "letterbox",
    ) -> None:
        if session is None:
            if model_path is None:
                raise ValueError("model_path 与 session 至少提供一个")
            path = Path(model_path)
            if not path.exists():
                raise FileNotFoundError(f"YOLO ONNX model not found: {path}")
            import onnxruntime as ort
            session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self.session = session
        self.input_name = input_name or self.session.get_inputs()[0].name
        self.class_names = [str(c) for c in class_names]
        self.schema_map = dict(schema_map if schema_map is not None else PPE_SCHEMA_MAP)
        self.conf_threshold = float(conf_threshold)
        self.nms_threshold = float(nms_threshold)
        self.input_size = input_size
        self.resize_mode = str(resize_mode or "letterbox").lower()
        if self.resize_mode not in {"letterbox", "stretch"}:
            raise ValueError("resize_mode 只支持 letterbox 或 stretch")

    def _preprocess(self, image_bgr: np.ndarray) -> tuple[np.ndarray, float, float, float, float]:
        h, w = self.input_size
        src_h, src_w = image_bgr.shape[:2]
        if self.resize_mode == "stretch":
            # 部分权重（如 construction-ppe-safety）训练时采用 640x640 拉伸；按同方式推理避免尺度失配
            canvas = cv2.resize(image_bgr, (w, h), interpolation=cv2.INTER_LINEAR)
            scale_x, scale_y = w / max(1, src_w), h / max(1, src_h)
            pad_x = pad_y = 0.0
        else:
            scale = min(h / max(1, src_h), w / max(1, src_w))
            new_w, new_h = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
            resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
            canvas = np.full((h, w, 3), 114, dtype=np.uint8)
            pad_x = (w - new_w) // 2
            pad_y = (h - new_h) // 2
            canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
            scale_x = scale_y = scale
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = np.transpose(rgb, (2, 0, 1))[None, ...].astype(np.float32)
        return blob, scale_x, scale_y, float(pad_x), float(pad_y)

    def _decode(
        self, outputs: np.ndarray, scale_x: float, scale_y: float, pad_x: float, pad_y: float,
        src_w: int, src_h: int,
    ) -> list[Detection]:
        arr = np.asarray(outputs, dtype=np.float32)
        if arr.ndim == 3:
            arr = arr[0]
        if arr.ndim != 2:
            raise ValueError(f"不支持的 YOLO ONNX 输出形状：{np.asarray(outputs).shape}")
        nc = len(self.class_names)
        # 统一成 (N, cols)
        if arr.shape[1] not in {4 + nc, 5 + nc} and arr.shape[0] in {4 + nc, 5 + nc}:
            arr = arr.T
        cols = arr.shape[1]
        if cols == 4 + nc:
            xywh, class_scores = arr[:, :4], arr[:, 4:]
        elif cols == 5 + nc:
            xywh, class_scores = arr[:, :4], arr[:, 5:] * arr[:, 4:5]
        else:
            raise ValueError(f"YOLO 输出列数 {cols} 与类别数 {nc} 不匹配")
        if len(arr) == 0:
            return []
        cls_ids = np.argmax(class_scores, axis=1)
        scores = class_scores[np.arange(len(arr)), cls_ids]
        keep_mask = scores >= self.conf_threshold
        if not np.any(keep_mask):
            return []
        xywh = xywh[keep_mask]
        scores = scores[keep_mask]
        cls_ids = cls_ids[keep_mask]
        # letterbox 内的 cx,cy,w,h -> 原图 xyxy
        boxes_xywh = []
        for cx, cy, bw, bh in xywh:
            x1 = (cx - bw / 2.0 - pad_x) / scale_x
            y1 = (cy - bh / 2.0 - pad_y) / scale_y
            w = bw / scale_x
            h = bh / scale_y
            boxes_xywh.append([float(x1), float(y1), float(w), float(h)])
        keep = cv2.dnn.NMSBoxes(boxes_xywh, scores.astype(float).tolist(), self.conf_threshold, self.nms_threshold)
        indices = np.array(keep).reshape(-1) if len(keep) else np.array([], dtype=int)
        results: list[Detection] = []
        for i in indices:
            x, y, w, h = boxes_xywh[int(i)]
            x1, y1 = max(0.0, x), max(0.0, y)
            x2, y2 = min(float(src_w), x + w), min(float(src_h), y + h)
            if x2 <= x1 or y2 <= y1:
                continue
            raw_name = self.class_names[int(cls_ids[int(i)])]
            label = self.schema_map.get(raw_name, raw_name)
            results.append(Detection(label=label, raw_class=raw_name, confidence=float(scores[int(i)]),
                                     bbox=(x1, y1, x2, y2)))
        results.sort(key=lambda d: d.confidence, reverse=True)
        return results

    def infer(self, image_bgr: np.ndarray) -> list[Detection]:
        src_h, src_w = image_bgr.shape[:2]
        blob, sx, sy, pad_x, pad_y = self._preprocess(image_bgr)
        outputs = self.session.run(None, {self.input_name: blob})
        return self._decode(outputs[0], sx, sy, pad_x, pad_y, src_w, src_h)


def build_ppe_detector(model_path: str | Path, conf_threshold: float = 0.35,
                       resize_mode: str = "letterbox") -> YoloV8ONNXDetector:
    """加载导出的施工 PPE 多类 ONNX 模型（Hardhat/Safety Vest/Person ...）。"""
    return YoloV8ONNXDetector(model_path, class_names=PPE_CLASSES, schema_map=PPE_SCHEMA_MAP,
                              conf_threshold=conf_threshold, resize_mode=resize_mode)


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


class RFDETRGenericONNXDetector:
    """通用 RF-DETR ONNX 检测器（支持自定义类别与 schema 映射）。

    输出约定与 rf-detr 导出一致：dets [N,4] 归一化 cxcywh、labels [N,nc] logits；
    输入 384x384（可配）RGB ImageNet 归一化。对应 Apache-2.0 RF-DETR 训练后导出的多类模型。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        class_names: tuple[str, ...] | list[str] = PPE_CLASSES,
        schema_map: dict[str, str] | None = None,
        conf_threshold: float = 0.35,
        input_size: tuple[int, int] = (384, 384),
        session: Any = None,
        input_name: str | None = None,
        background_class_id: int | None = None,
    ) -> None:
        if session is None:
            if model_path is None:
                raise ValueError("model_path 与 session 至少提供一个")
            path = Path(model_path)
            if not path.exists():
                raise FileNotFoundError(f"RF-DETR ONNX model not found: {path}")
            import onnxruntime as ort
            session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self.session = session
        self.input_name = input_name or self.session.get_inputs()[0].name
        self.class_names = [str(c) for c in class_names]
        self.schema_map = dict(schema_map if schema_map is not None else PPE_SCHEMA_MAP)
        self.conf_threshold = float(conf_threshold)
        self.input_size = input_size
        self.background_class_id = background_class_id
        self.mean = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(1, 1, 3)
        self.std = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(1, 1, 3)

    def _preprocess(self, image_bgr: np.ndarray) -> np.ndarray:
        h, w = self.input_size
        rgb = cv2.cvtColor(cv2.resize(image_bgr, (w, h)), cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        rgb = (rgb - self.mean) / self.std
        return np.transpose(rgb, (2, 0, 1))[None, ...].astype(np.float32)

    def _decode(self, dets: np.ndarray, labels: np.ndarray, src_w: int, src_h: int) -> list[Detection]:
        det_arr = np.asarray(dets, dtype=np.float32)
        logits = np.asarray(labels, dtype=np.float32)
        if det_arr.ndim == 3:
            det_arr = det_arr[0]
        if logits.ndim == 3:
            logits = logits[0]
        if det_arr.ndim != 2 or det_arr.shape[1] < 4:
            raise ValueError(f"RF-DETR dets 形状不支持：{det_arr.shape}")
        if logits.ndim != 2 or logits.shape[0] != det_arr.shape[0]:
            raise ValueError(f"RF-DETR labels 形状不支持：{logits.shape}")
        # 自定义训练的 rf-detr（COCO 1-based 类别）常带一个背景槽位（C = num_classes + 1）；
        # 默认第 0 槽为背景，去掉后再做逐类 sigmoid（RF-DETR 不是 softmax/argmax）。
        if logits.shape[1] == len(self.class_names) + 1:
            bg = 0 if self.background_class_id is None else int(self.background_class_id)
            if bg < 0:
                bg += logits.shape[1]
            if not 0 <= bg < logits.shape[1]:
                raise ValueError(f"background_class_id 越界：{self.background_class_id}")
            logits = np.delete(logits, bg, axis=1)
        elif logits.shape[1] != len(self.class_names):
            raise ValueError(
                f"RF-DETR labels 类别槽位 {logits.shape[1]} 与 class_names {len(self.class_names)} 不匹配"
            )
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))
        num_queries, num_classes = probs.shape
        if num_queries == 0 or num_classes == 0:
            return []
        # RF-DETR 导出后每类独立 sigmoid：把 (Q, C) 拉平取 top-k，而不是每行 argmax，
        # 否则一个 query 同时命中多类时其余类别会被静默丢弃。
        flat = probs.reshape(-1)
        k = min(flat.size, max(1, num_queries * min(num_classes, 4)))
        top_idx = np.argpartition(-flat, k - 1)[:k]
        top_idx = top_idx[np.argsort(-flat[top_idx])]
        results: list[Detection] = []
        seen: set[tuple[str, int, int, int, int]] = set()
        for idx in top_idx:
            score = float(flat[idx])
            if score < self.conf_threshold:
                break
            q = int(idx // num_classes)
            c = int(idx % num_classes)
            cx, cy, bw, bh = [float(v) for v in det_arr[q, :4]]
            x1 = max(0.0, (cx - bw / 2.0) * src_w)
            y1 = max(0.0, (cy - bh / 2.0) * src_h)
            x2 = min(float(src_w), (cx + bw / 2.0) * src_w)
            y2 = min(float(src_h), (cy + bh / 2.0) * src_h)
            if x2 <= x1 or y2 <= y1:
                continue
            raw_name = self.class_names[c]
            key = (raw_name, int(x1), int(y1), int(x2), int(y2))
            if key in seen:
                continue
            seen.add(key)
            label = self.schema_map.get(raw_name, raw_name)
            results.append(Detection(label=label, raw_class=raw_name, confidence=score, bbox=(x1, y1, x2, y2)))
        results.sort(key=lambda d: d.confidence, reverse=True)
        return results

    def infer(self, image_bgr: np.ndarray) -> list[Detection]:
        src_h, src_w = image_bgr.shape[:2]
        outputs = self.session.run(None, {self.input_name: self._preprocess(image_bgr)})
        if not isinstance(outputs, (list, tuple)) or len(outputs) < 2:
            raise ValueError("RF-DETR ONNX 需要输出 dets 与 labels 两个张量")
        return self._decode(outputs[0], outputs[1], src_w, src_h)


def build_rfdetr_detector(model_path: str | Path, conf_threshold: float = 0.35) -> RFDETRGenericONNXDetector:
    return RFDETRGenericONNXDetector(model_path, class_names=PPE_CLASSES, schema_map=PPE_SCHEMA_MAP,
                                     conf_threshold=conf_threshold)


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
