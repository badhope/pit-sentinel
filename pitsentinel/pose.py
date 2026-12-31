"""人体姿态关键点（改编自 Construction-PPE-Detection app/core/pose.py 的 COCO-17 思路）。

上游使用 ultralytics YOLO 姿态模型；本项目改为通用 YOLOv8-pose ONNX 解码 +
姿态框与人体检测框的 IoU 匹配，不引入 AGPL 权重或 torch 运行时依赖。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

# COCO-17 keypoint indices
NOSE, LEFT_EYE, RIGHT_EYE, LEFT_EAR, RIGHT_EAR = 0, 1, 2, 3, 4
LEFT_SHOULDER, RIGHT_SHOULDER = 5, 6
LEFT_HIP, RIGHT_HIP = 11, 12
HEAD_KEYPOINTS = (NOSE, LEFT_EYE, RIGHT_EYE, LEFT_EAR, RIGHT_EAR)
TORSO_KEYPOINTS = (LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP)
KEYPOINT_CONFIDENCE = 0.5
POSE_MATCH_IOU = 0.3
KPT_DIM = 17 * 3
# 肢体连线（与 Construction-PPE-Detection app/core/pose.py 的 SKELETON 一致）
SKELETON: list[tuple[int, int]] = [
    (15, 13), (13, 11), (16, 14), (14, 12), (11, 12),
    (5, 11), (6, 12), (5, 6),
    (5, 7), (7, 9), (6, 8), (8, 10),
    (1, 2), (0, 1), (0, 2), (1, 3), (2, 4), (3, 5), (4, 6),
]


@dataclass
class Pose:
    bbox: tuple[float, float, float, float]
    confidence: float
    # (17, 3): x, y, confidence in original image pixels
    keypoints: np.ndarray

    def visible(self, indices: tuple[int, ...]) -> np.ndarray:
        kpts = self.keypoints[list(indices)]
        return kpts[kpts[:, 2] >= KEYPOINT_CONFIDENCE, :2]

    def to_dict(self) -> dict[str, Any]:
        return {
            "bbox": [float(v) for v in self.bbox],
            "confidence": float(self.confidence),
            "keypoints": [[round(float(x), 1), round(float(y), 1), round(float(c), 3)]
                          for x, y, c in self.keypoints],
        }


def _iou_matrix(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    if len(a) == 0 or len(b) == 0:
        return np.zeros((len(a), len(b)))
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = np.clip(a[:, 2] - a[:, 0], 0, None) * np.clip(a[:, 3] - a[:, 1], 0, None)
    area_b = np.clip(b[:, 2] - b[:, 0], 0, None) * np.clip(b[:, 3] - b[:, 1], 0, None)
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-9)


def match_poses(persons: list[dict[str, Any]], poses: list[Pose], iou_threshold: float = POSE_MATCH_IOU) -> list[Pose | None]:
    """Greedy IoU matching：每个人员框至多匹配一个姿态骨架（参考上游 match_poses）。"""
    matched: list[Pose | None] = [None] * len(persons)
    if not persons or not poses:
        return matched
    person_boxes = np.asarray([p["bbox"][:4] for p in persons], dtype=float)
    pose_boxes = np.asarray([p.bbox[:4] for p in poses], dtype=float)
    iou = _iou_matrix(person_boxes, pose_boxes)
    used_p: set[int] = set()
    used_k: set[int] = set()
    pairs = sorted(
        [(float(iou[i, j]), i, j) for i in range(len(persons)) for j in range(len(poses))],
        reverse=True,
    )
    for score, i, j in pairs:
        if score < iou_threshold:
            break
        if i in used_p or j in used_k:
            continue
        used_p.add(i)
        used_k.add(j)
        matched[i] = poses[j]
    return matched


class YoloV8PoseONNXDetector:
    """通用 YOLOv8-pose ONNX 解码器（不依赖 ultralytics/torch）。

    输出约定：YOLOv8-pose 常见输出 `(1, 56, N)` 或 `(1, N, 56)`，每列/行 = cx,cy,w,h,score, 17*(x,y,conf)。
    input_size 默认 (640, 640)，与检测器一致的 letterbox 预处理。
    """

    def __init__(
        self,
        model_path: str | Path | None = None,
        conf_threshold: float = 0.5,
        nms_threshold: float = 0.45,
        input_size: tuple[int, int] = (640, 640),
        session: Any = None,
        input_name: str | None = None,
    ) -> None:
        if session is None:
            if model_path is None:
                raise ValueError("model_path 与 session 至少提供一个")
            path = Path(model_path)
            if not path.exists():
                raise FileNotFoundError(f"YOLO-pose ONNX model not found: {path}")
            import onnxruntime as ort
            session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self.session = session
        self.input_name = input_name or self.session.get_inputs()[0].name
        self.conf_threshold = float(conf_threshold)
        self.nms_threshold = float(nms_threshold)
        self.input_size = input_size

    def _preprocess(self, image_bgr: np.ndarray) -> tuple[np.ndarray, float, float, float]:
        h, w = self.input_size
        src_h, src_w = image_bgr.shape[:2]
        scale = min(h / max(1, src_h), w / max(1, src_w))
        new_w, new_h = max(1, int(round(src_w * scale))), max(1, int(round(src_h * scale)))
        resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        canvas = np.full((h, w, 3), 114, dtype=np.uint8)
        pad_x = (w - new_w) // 2
        pad_y = (h - new_h) // 2
        canvas[pad_y:pad_y + new_h, pad_x:pad_x + new_w] = resized
        rgb = cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = np.transpose(rgb, (2, 0, 1))[None, ...].astype(np.float32)
        return blob, scale, float(pad_x), float(pad_y)

    def _decode(self, outputs: np.ndarray, scale: float, pad_x: float, pad_y: float,
                src_w: int, src_h: int) -> list[Pose]:
        arr = np.asarray(outputs, dtype=np.float32)
        if arr.ndim == 3:
            arr = arr[0]
        if arr.ndim != 2:
            raise ValueError(f"不支持的 YOLO-pose 输出形状：{np.asarray(outputs).shape}")
        cols = 5 + KPT_DIM
        if arr.shape[1] != cols and arr.shape[0] == cols:
            arr = arr.T
        if arr.shape[1] != cols:
            raise ValueError(f"YOLO-pose 输出列数 {arr.shape[1]} 与期望 {cols} 不匹配")
        if len(arr) == 0:
            return []
        scores = arr[:, 4]
        keep = scores >= self.conf_threshold
        if not np.any(keep):
            return []
        arr = arr[keep]
        scores = scores[keep]
        xywh = arr[:, :4]
        boxes_xywh = []
        for cx, cy, bw, bh in xywh:
            boxes_xywh.append([
                float((cx - bw / 2.0 - pad_x) / scale),
                float((cy - bh / 2.0 - pad_y) / scale),
                float(bw / scale), float(bh / scale),
            ])
        keep_idx = cv2.dnn.NMSBoxes(boxes_xywh, scores.tolist(), self.conf_threshold, self.nms_threshold)
        indices = np.array(keep_idx).reshape(-1) if len(keep_idx) else np.array([], dtype=int)
        poses: list[Pose] = []
        for i in indices:
            row = arr[int(i)]
            x, y, w, h = boxes_xywh[int(i)]
            x1, y1 = max(0.0, x), max(0.0, y)
            x2, y2 = min(float(src_w), x + w), min(float(src_h), y + h)
            if x2 <= x1 or y2 <= y1:
                continue
            kpts = row[5:].reshape(17, 3).copy()
            kpts[:, 0] = (kpts[:, 0] - pad_x) / scale
            kpts[:, 1] = (kpts[:, 1] - pad_y) / scale
            kpts[:, 0] = np.clip(kpts[:, 0], 0, src_w)
            kpts[:, 1] = np.clip(kpts[:, 1], 0, src_h)
            poses.append(Pose(bbox=(x1, y1, x2, y2), confidence=float(scores[int(i)]), keypoints=kpts))
        poses.sort(key=lambda p: p.confidence, reverse=True)
        return poses

    def infer_poses(self, image_bgr: np.ndarray) -> list[Pose]:
        src_h, src_w = image_bgr.shape[:2]
        blob, scale, pad_x, pad_y = self._preprocess(image_bgr)
        outputs = self.session.run(None, {self.input_name: blob})
        return self._decode(outputs[0], scale, pad_x, pad_y, src_w, src_h)


class RTMPoseEstimator:
    """RTMPose 自顶向下姿态估计（Apache-2.0）。

    使用开源 ``rtmlib`` 库（Apache-2.0）加载 YOLOX 人体检测 + RTMPose SimCC ONNX，
    不再手写 SimCC 解码；输出仍转换为项目统一的 COCO-17 ``Pose`` 列表，可直接接入
    ``EdgePipeline(pose_estimator=...)``、PPE 头部/躯干区域与骨架标注。

    - 依赖：``pip install rtmlib``（或至少 ``--no-deps`` 且已安装 opencv/onnxruntime）
    - 权重：OpenMMLab RTMPose Body7 COCO-17（Apache-2.0），脚本
      ``models/download_pose_model.sh`` 下载并解压到 models/。
    """

    def __init__(
        self,
        model_path: str | Path,
        det_model_path: str | Path,
        conf_threshold: float = 0.5,
        input_size: tuple[int, int] = (192, 256),
        det_input_size: tuple[int, int] = (640, 640),
        device: str = "cpu",
        backend: str = "onnxruntime",
        det_model: Any = None,
        pose_model: Any = None,
    ) -> None:
        self.conf_threshold = float(conf_threshold)
        self.input_size = input_size
        self.det_input_size = det_input_size
        if det_model is not None and pose_model is not None:
            self._det = det_model
            self._pose = pose_model
            return
        pose_path = Path(model_path)
        det_path = Path(det_model_path)
        if not pose_path.exists():
            raise FileNotFoundError(f"RTMPose ONNX model not found: {pose_path}")
        if not det_path.exists():
            raise FileNotFoundError(f"RTMPose person detector ONNX not found: {det_path}")
        try:
            from rtmlib import RTMPose, YOLOX
        except ImportError as exc:
            raise RuntimeError(
                "RTMPose 后端需要 rtmlib（Apache-2.0）：pip install rtmlib"
            ) from exc
        self._det = YOLOX(
            str(det_path), model_input_size=det_input_size, det_mode="human",
            backend=backend, device=device,
        )
        self._pose = RTMPose(
            str(pose_path), model_input_size=input_size,
            backend=backend, device=device,
        )

    @staticmethod
    def _pose_from_keypoints(keypoints: np.ndarray, scores: np.ndarray, src_w: int, src_h: int) -> Pose | None:
        kpts = np.asarray(keypoints, dtype=float).reshape(17, 2)
        sc = np.asarray(scores, dtype=float).reshape(17)
        visible = sc >= 0.3
        if not np.any(visible):
            return None
        pts = kpts[visible]
        x1, y1 = float(pts[:, 0].min()), float(pts[:, 1].min())
        x2, y2 = float(pts[:, 0].max()), float(pts[:, 1].max())
        pad = 0.08 * max(x2 - x1, y2 - y1, 1.0)
        x1, y1 = max(0.0, x1 - pad), max(0.0, y1 - pad)
        x2, y2 = min(float(src_w), x2 + pad), min(float(src_h), y2 + pad)
        if x2 <= x1 or y2 <= y1:
            return None
        arr = np.concatenate([kpts, sc[:, None]], axis=1)
        arr[:, 0] = np.clip(arr[:, 0], 0, src_w)
        arr[:, 1] = np.clip(arr[:, 1], 0, src_h)
        # 置信度用可见关键点均值，避免全身平均分偏低导致匹配阈值不稳定
        confident = sc[sc >= 0.3]
        return Pose(bbox=(x1, y1, x2, y2), confidence=float(confident.mean()), keypoints=arr)

    def infer_poses(self, image_bgr: np.ndarray) -> list[Pose]:
        if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
            return []
        src_h, src_w = image_bgr.shape[:2]
        bboxes = self._det(image_bgr)
        if bboxes is None or len(bboxes) == 0:
            return []
        keypoints, scores = self._pose(image_bgr, bboxes=bboxes)
        kps = np.asarray(keypoints)
        scs = np.asarray(scores)
        if kps.ndim == 2:  # 单个姿态 (17,2)
            kps, scs = kps[None, ...], scs[None, ...]
        poses: list[Pose] = []
        for kp, sc in zip(kps, scs, strict=True):
            pose = self._pose_from_keypoints(kp, sc, src_w, src_h)
            if pose is not None and pose.confidence >= self.conf_threshold:
                poses.append(pose)
        poses.sort(key=lambda p: p.confidence, reverse=True)
        return poses
