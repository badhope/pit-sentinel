"""R-31 安全行为扩展：传感器规则 + 通用视觉检测映射 + 模型就绪状态。

设计原则：不伪造模型精度。没有合规 ONNX 权重时只提供规则/映射能力并明确 model_ready=false；
调用方可在 PITSENTINEL_BEHAVIOR_MODEL 指向自备合规 ONNX 后接入真实推理。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import cv2
import numpy as np

CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "safety_behaviors.json"


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else CONFIG_PATH
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "vision" not in data or "sensor_rules" not in data:
        raise ValueError("安全行为配置缺少 vision 或 sensor_rules")
    return data


def _compare(value: float, op: str, threshold: float) -> bool:
    if op == ">":
        return value > threshold
    if op == ">=":
        return value >= threshold
    if op == "<":
        return value < threshold
    if op == "<=":
        return value <= threshold
    raise ValueError(f"不支持的比较运算符：{op}")


def sensor_violation(sensor_kind: str, value: float, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    cfg = config or load_config()
    for rule in cfg.get("sensor_rules", []):
        if rule.get("sensor_kind") != sensor_kind:
            continue
        if _compare(float(value), str(rule.get("operator") or ">"), float(rule.get("threshold"))):
            return {
                "rule": rule["rule"], "title": rule["title"], "severity": rule.get("severity", "medium"),
                "sensor_kind": sensor_kind, "value": float(value), "threshold": rule.get("threshold"),
                "unit": rule.get("unit", ""), "source": "sensor_rule",
            }
    return None


def map_vision_detections(detections: list[dict[str, Any]], config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """把通用检测器输出按类别映射为行为告警草案；不执行模型推理。"""
    cfg = config or load_config()
    vision = cfg.get("vision", {})
    classes = vision.get("classes", {})
    aliases = vision.get("aliases") or {}
    conf_min = float(vision.get("confidence_min", 0.45))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for det in detections or []:
        raw_name = str(det.get("class_name") or det.get("label") or "").strip()
        name = str(aliases.get(raw_name) or raw_name)
        meta = classes.get(name)
        conf = float(det.get("confidence", 1.0))
        if not meta or conf < conf_min:
            continue
        rule = str(meta["rule"])
        if rule in seen:
            continue
        seen.add(rule)
        out.append({
            "rule": rule, "title": meta.get("title") or rule, "severity": meta.get("severity", "medium"),
            "domain": meta.get("domain", "ppe"), "rsk_code": meta.get("rsk_code", ""),
            "class_name": name, "confidence": round(conf, 4), "source": "vision_mapping",
        })
    return out


def model_status(config: dict[str, Any] | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    vision = cfg.get("vision", {})
    env_map = env if env is not None else os.environ
    env_key = str(vision.get("model_env") or "PITSENTINEL_BEHAVIOR_MODEL")
    model_path = str(env_map.get(env_key) or "").strip()
    ready = bool(model_path and Path(model_path).is_file())
    fire_cfg = vision.get("fire_classifier") or {}
    fire_env = str(fire_cfg.get("model_env") or "PITSENTINEL_FIRE_MODEL")
    fire_path = str(env_map.get(fire_env) or "").strip()
    fire_ready = bool(fire_path and Path(fire_path).is_file())
    smoke_cfg = vision.get("smoking_classifier") or {}
    smoke_env = str(smoke_cfg.get("model_env") or "PITSENTINEL_SMOKING_MODEL")
    smoke_path = str(env_map.get(smoke_env) or "").strip()
    smoke_ready = bool(smoke_path and Path(smoke_path).is_file())
    return {
        "configured_env": env_key, "model_path": model_path, "model_ready": ready,
        "classes": sorted((vision.get("classes") or {}).keys()),
        "status": "ready" if ready or fire_ready or smoke_ready else "rule_ready_model_missing",
        "fire_model": {
            "configured_env": fire_env, "model_path": fire_path, "model_ready": fire_ready,
            "license": fire_cfg.get("license", ""), "source": fire_cfg.get("source", ""),
            "status": "ready" if fire_ready else "model_missing",
            "labels": fire_cfg.get("labels", {}),
            "tile_grid": int(fire_cfg.get("tile_grid") or 1),
            "include_whole_frame": bool(fire_cfg.get("include_whole_frame", True)),
            "calibration": fire_cfg.get("calibration") or {},
        },
        "smoking_model": {
            "configured_env": smoke_env, "model_path": smoke_path, "model_ready": smoke_ready,
            "license": smoke_cfg.get("license", ""), "source": smoke_cfg.get("source", ""),
            "status": "ready" if smoke_ready else "model_missing",
            "class_names": smoke_cfg.get("class_names", []),
        },
        "boundary": "未配置合规权重时不执行视觉推理；仅提供传感器规则、类别映射与模型就绪状态。",
    }


def describe(config: dict[str, Any] | None = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    cfg = config or load_config()
    return {"version": cfg.get("version", 1), "boundary": cfg.get("boundary", ""),
            "sensor_rules": cfg.get("sensor_rules", []), "vision": cfg.get("vision", {}),
            "model": model_status(cfg, env)}


class BehaviorVisionDetector:
    """R-31 视觉行为适配器：在提供合规 ONNX 权重时接入既有 YOLOv8 ONNX 推理并映射为行为告警草案。

    无权重不会加载模型；调用方须提供 PITSENTINEL_BEHAVIOR_MODEL 指向的合规权重。
    """

    def __init__(self, model_path: str | Path, config: dict[str, Any] | None = None,
                 conf_threshold: float | None = None, session: Any = None) -> None:
        self.config = config or load_config()
        vision = self.config.get("vision", {})
        self.class_names = list((vision.get("classes") or {}).keys())
        if not self.class_names:
            raise ValueError("安全行为配置未定义 vision.classes")
        from pitsentinel.detector import YoloV8ONNXDetector
        conf = float(vision.get("confidence_min", 0.45) if conf_threshold is None else conf_threshold)
        self._detector = YoloV8ONNXDetector(
            model_path=model_path, class_names=self.class_names, schema_map={n: n for n in self.class_names},
            conf_threshold=conf, session=session,
        )

    def infer(self, image_bgr: Any) -> list[dict[str, Any]]:
        dets = self._detector.infer(image_bgr)
        rows = [{"class_name": getattr(d, "raw_class", ""), "confidence": d.confidence, "bbox": d.bbox} for d in dets]
        return map_vision_detections(rows, self.config)


def build_behavior_detector(env: dict[str, str] | None = None, config: dict[str, Any] | None = None,
                            model_path: str | Path | None = None) -> BehaviorVisionDetector | None:
    """按 PITSENTINEL_BEHAVIOR_MODEL 构建视觉适配器；未配置/文件不存在返回 None，不伪造模型。"""
    cfg = config or load_config()
    env_map = env if env is not None else os.environ
    env_key = str(cfg.get("vision", {}).get("model_env") or "PITSENTINEL_BEHAVIOR_MODEL")
    path = str(model_path or env_map.get(env_key) or "").strip()
    if not path or not Path(path).is_file():
        return None
    return BehaviorVisionDetector(path, config=cfg)


class FireSmokeClassifier:
    """Apache-2.0 Fire-Detection-Engine ViT 分类器：输出 open_flame / smoke 行为草案。

    模型：prithivMLmods/Fire-Detection-Engine-ONNX（Apache-2.0，ONNX 量化版约 87MB）。
    输入 224×224 RGB，归一化到 [-1,1]，输出 3 类 logits：
    0=Fire Needed Action -> open_flame，1=Normal Conditions -> 忽略，2=Smoky Environment -> smoke。
    支持整帧与 ``tile_grid``×``tile_grid`` 分块推理（对小块逐类取最大概率，可再与整帧概率取最大），
    缓解小面积火焰在整帧缩放到 224×224 后被背景稀释的问题；没有真实工地验证前不声称现场精度。
    """

    def __init__(
        self,
        model_path: str | Path,
        config: dict[str, Any] | None = None,
        conf_threshold: float | None = None,
        session: Any = None,
    ) -> None:
        self.config = config or load_config()
        self.fire_cfg = (self.config.get("vision", {}).get("fire_classifier") or {})
        self.labels = dict(self.fire_cfg.get("labels") or {})
        self.classes_cfg = self.config.get("vision", {}).get("classes") or {}
        self.conf_threshold = float(
            self.fire_cfg.get("confidence_min", 0.45) if conf_threshold is None else conf_threshold
        )
        size = self.fire_cfg.get("input_size") or [224, 224]
        self.input_size = (int(size[0]), int(size[1]))
        self.mean = np.asarray(self.fire_cfg.get("mean") or [0.5, 0.5, 0.5], dtype=np.float32)
        self.std = np.asarray(self.fire_cfg.get("std") or [0.5, 0.5, 0.5], dtype=np.float32)
        self.tile_grid = max(1, int(self.fire_cfg.get("tile_grid") or 1))
        self.include_whole_frame = bool(self.fire_cfg.get("include_whole_frame", True))
        if session is not None:
            self._session = session
        else:
            path = Path(model_path)
            if not path.is_file():
                raise FileNotFoundError(f"Fire/Smoke ONNX 模型不存在：{path}")
            import onnxruntime as ort
            self._session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self._input_name = self._session.get_inputs()[0].name

    def _predict_probs(self, image_bgr: Any) -> np.ndarray:
        rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, self.input_size, interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
        norm = (resized - self.mean) / self.std
        tensor = norm.transpose(2, 0, 1)[None, ...].astype(np.float32)
        logits = np.asarray(self._session.run(None, {self._input_name: tensor})[0])[0].astype(np.float64)
        exp = np.exp(logits - float(logits.max()))
        return exp / exp.sum()

    def predict_probabilities(
        self, image_bgr: Any, *, tile_grid: int | None = None, include_whole: bool | None = None
    ) -> np.ndarray:
        """返回 3 类概率；tile_grid>1 时对非重叠分块逐类取最大，可选叠加整帧概率。"""
        grid = self.tile_grid if tile_grid is None else max(1, int(tile_grid))
        use_whole = self.include_whole_frame if include_whole is None else bool(include_whole)
        whole = self._predict_probs(image_bgr)
        if grid <= 1:
            return whole
        h, w = image_bgr.shape[:2]
        ys = [int(round(i * h / grid)) for i in range(grid + 1)]
        xs = [int(round(i * w / grid)) for i in range(grid + 1)]
        merged = np.zeros_like(whole)
        for yi in range(grid):
            for xi in range(grid):
                tile = image_bgr[ys[yi]:ys[yi + 1], xs[xi]:xs[xi + 1]]
                if getattr(tile, "size", 0) == 0:
                    continue
                merged = np.maximum(merged, self._predict_probs(tile))
        if use_whole:
            merged = np.maximum(merged, whole)
        return merged

    def classify(self, image_bgr: Any) -> dict[str, Any]:
        if image_bgr is None or getattr(image_bgr, "size", 0) == 0:
            return {"label": "normal", "class_name": "", "confidence": 0.0, "probabilities": [0.0, 0.0, 0.0],
                    "tile_grid": self.tile_grid}
        probs = self.predict_probabilities(image_bgr)
        idx = int(np.argmax(probs))
        raw_label = str(self.labels.get(str(idx), "normal"))
        return {
            "label": raw_label, "idx": idx,
            "confidence": float(probs[idx]),
            "probabilities": [float(p) for p in probs],
            "class_name": "" if raw_label == "normal" else raw_label,
            "tile_grid": self.tile_grid if self.tile_grid > 1 else 1,
            "tile_count": self.tile_grid ** 2 if self.tile_grid > 1 else 1,
        }

    def infer(self, image_bgr: Any) -> list[dict[str, Any]]:
        pred = self.classify(image_bgr)
        name = str(pred.get("class_name") or "")
        conf = float(pred.get("confidence") or 0.0)
        if not name or conf < self.conf_threshold:
            return []
        mapped = map_vision_detections(
            [{"class_name": name, "confidence": conf}], self.config
        )
        for item in mapped:
            item["source"] = "fire_smoke_classifier"
            item["model"] = "Fire-Detection-Engine-ONNX"
            item["probabilities"] = pred.get("probabilities", [])
        return mapped


def build_fire_smoke_classifier(
    env: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    model_path: str | Path | None = None,
) -> FireSmokeClassifier | None:
    """按 PITSENTINEL_FIRE_MODEL 构建明火/烟雾分类器；未配置或文件不存在返回 None。"""
    cfg = config or load_config()
    env_map = env if env is not None else os.environ
    fire_cfg = cfg.get("vision", {}).get("fire_classifier") or {}
    env_key = str(fire_cfg.get("model_env") or "PITSENTINEL_FIRE_MODEL")
    path = str(model_path or env_map.get(env_key) or "").strip()
    if not path or not Path(path).is_file():
        return None
    return FireSmokeClassifier(path, config=cfg)


class SmokingVisionDetector:
    """Apache-2.0 权重吸烟/香烟烟雾 YOLO ONNX 行为检测器。

    模型：basant18/Smoking-detection-YOLO26s 导出 ONNX（weights 标注 Apache-2.0；
    推理仅依赖 onnxruntime，不依赖 ultralytics/torch）。输出类别 ``smoke`` 映射为
    项目行为规则 ``smoking``。没有真实工地评估前不声称现场精度。
    """

    def __init__(self, model_path: str | Path, config: dict[str, Any] | None = None,
                 conf_threshold: float | None = None, session: Any = None) -> None:
        self.config = config or load_config()
        cfg = self.config.get("vision", {}).get("smoking_classifier") or {}
        class_names = list(cfg.get("class_names") or ["smoke"])
        schema_map = dict(cfg.get("schema_map") or {"smoke": "smoking"})
        conf = float(cfg.get("confidence_min", 0.45) if conf_threshold is None else conf_threshold)
        size = cfg.get("input_size") or [640, 640]
        from pitsentinel.detector import YoloV8ONNXDetector
        self._detector = YoloV8ONNXDetector(
            model_path=None if session is not None else model_path,
            class_names=class_names, schema_map=schema_map,
            conf_threshold=conf, input_size=(int(size[0]), int(size[1])),
            session=session, resize_mode=str(cfg.get("resize_mode") or "letterbox"),
        )

    def infer(self, image_bgr: Any) -> list[dict[str, Any]]:
        dets = self._detector.infer(image_bgr)
        # 使用 schema_map 后的 label（smoke -> smoking），避免与明火烟雾类别 smoke 混淆
        rows = [{"class_name": getattr(d, "label", "") or getattr(d, "raw_class", ""), "confidence": d.confidence, "bbox": d.bbox} for d in dets]
        out = map_vision_detections(rows, self.config)
        for item in out:
            item["source"] = "smoking_yolo_onnx"
            item["model"] = "Smoking-detection-YOLO26s-ONNX"
        return out


def build_smoking_detector(
    env: dict[str, str] | None = None,
    config: dict[str, Any] | None = None,
    model_path: str | Path | None = None,
) -> SmokingVisionDetector | None:
    cfg = config or load_config()
    env_map = env if env is not None else os.environ
    cfg_v = cfg.get("vision", {}).get("smoking_classifier") or {}
    env_key = str(cfg_v.get("model_env") or "PITSENTINEL_SMOKING_MODEL")
    path = str(model_path or env_map.get(env_key) or "").strip()
    if not path or not Path(path).is_file():
        return None
    return SmokingVisionDetector(path, config=cfg)


class CompositeBehaviorDetector:
    """组合多个行为检测器（明火/烟雾分类 + 吸烟 YOLO + 通用行为 YOLO），逐帧合并结果。"""

    def __init__(self, detectors: list[Any]) -> None:
        self.detectors = list(detectors)

    def infer(self, image_bgr: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for det in self.detectors:
            out.extend(det.infer(image_bgr))
        return out
