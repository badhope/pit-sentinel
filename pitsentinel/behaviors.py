"""R-31 安全行为扩展：传感器规则 + 通用视觉检测映射 + 模型就绪状态。

设计原则：不伪造模型精度。没有合规 ONNX 权重时只提供规则/映射能力并明确 model_ready=false；
调用方可在 PITSENTINEL_BEHAVIOR_MODEL 指向自备合规 ONNX 后接入真实推理。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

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
    return {
        "configured_env": env_key, "model_path": model_path, "model_ready": ready,
        "classes": sorted((vision.get("classes") or {}).keys()),
        "status": "ready" if ready else "rule_ready_model_missing",
        "boundary": "无合规权重时不执行视觉推理；仅提供传感器规则与类别映射。",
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
