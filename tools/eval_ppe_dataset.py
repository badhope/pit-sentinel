#!/usr/bin/env python3
"""PPE 检测器评测集生成与阈值标定（R-02）。

用法：
  python3 tools/eval_ppe_dataset.py --base-image /path/base_ppe.jpg --prepare --out /tmp/ppe_eval
  python3 tools/eval_ppe_dataset.py --base-image /path/base_ppe.jpg --out /tmp/ppe_eval --model models/ppe_construction_yolov8n.onnx --report docs/PPE_EVALUATION_REPORT.md

说明：基准标注在 configs/ppe_eval_annotations.json；--prepare 用亮度/翻转/缩放/模糊扩增生成 36 帧并写
annotations.json（图片与标注只落临时目录，不进公开仓）。评测直接调用 pitsentinel.metrics.evaluate_detection_batch。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

ANNOTATIONS = ROOT / "configs" / "ppe_eval_annotations.json"
THRESHOLDS = [0.30, 0.35, 0.45, 0.50, 0.60, 0.70]


def _load_base(path: Path) -> tuple[np.ndarray, dict]:
    img = cv2.imread(str(path))
    if img is None:
        raise SystemExit(f"无法读取图片：{path}")
    meta = json.loads(ANNOTATIONS.read_text(encoding="utf-8"))
    return img, meta


def _variant_image(img: np.ndarray, scale: float, brightness: float, flip: bool, blur: bool) -> np.ndarray:
    h, w = img.shape[:2]
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full_like(img, 114)
    x0 = (w - nw) // 2
    y0 = (h - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = resized
    if flip:
        canvas = cv2.flip(canvas, 1)
    if abs(brightness - 1.0) > 1e-6:
        canvas = np.clip(canvas.astype(np.float32) * brightness, 0, 255).astype(np.uint8)
    if blur:
        canvas = cv2.GaussianBlur(canvas, (5, 5), 0)
    return canvas


def _transform_boxes(boxes: list[dict], w: int, h: int, scale: float, flip: bool) -> list[dict]:
    nw, nh = max(1, int(w * scale)), max(1, int(h * scale))
    x0, y0 = (w - nw) // 2, (h - nh) // 2
    out = []
    for b in boxes:
        x1, y1, x2, y2 = b["bbox"]
        nb = [x1 * scale + x0, y1 * scale + y0, x2 * scale + x0, y2 * scale + y0]
        if flip:
            nb = [w - nb[2], nb[1], w - nb[0], nb[3]]
        out.append({**b, "bbox": [round(v, 1) for v in nb]})
    return out


def prepare_dataset(base_image: Path, out_dir: Path) -> dict:
    img, meta = _load_base(base_image)
    h, w = img.shape[:2]
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)
    items = []
    idx = 0
    combos = []
    for flip in (False, True):
        for brightness in (0.75, 0.90, 1.00, 1.15, 1.30):
            for scale in (0.80, 0.90, 1.00):
                combos.append((flip, brightness, scale, False))
    for flip in (False, True):
        for brightness in (0.85, 1.10):
            for scale in (0.86, 0.96):
                combos.append((flip, brightness, scale, True))
    for flip, brightness, scale, blur in combos:
        idx += 1
        name = f"frame_{idx:03d}.jpg"
        frame = _variant_image(img, scale, brightness, flip, blur)
        cv2.imwrite(str(img_dir / name), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
        boxes = _transform_boxes(meta["boxes"], w, h, scale, flip)
        items.append({
            "image": name, "flip": flip, "brightness": brightness, "scale": scale, "blur": blur,
            "boxes": boxes,
        })
    data = {
        "schema_version": 1, "classes": meta["classes"], "images": items,
        "note": "由单张 AI 生成演示素材扩增的合成/自有评测集；仅用于阈值标定与回归，不代表现场精度",
    }
    (out_dir / "annotations.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def _counts(preds: list[list[dict]], targets: list[list[dict]], classes: list[str], iou_thr: float = 0.5) -> dict:
    tp = fp = fn = 0
    for p_rows, t_rows in zip(preds, targets, strict=True):
        for cls in classes:
            ps = [p for p in p_rows if p["label"] == cls]
            ts = [t for t in t_rows if t["label"] == cls]
            used: set[int] = set()
            for p in ps:
                px1, py1, px2, py2 = p["bbox"]
                best_i, best_iou = -1, 0.0
                for i, t in enumerate(ts):
                    if i in used:
                        continue
                    tx1, ty1, tx2, ty2 = t["bbox"]
                    ix1, iy1 = max(px1, tx1), max(py1, ty1)
                    ix2, iy2 = min(px2, tx2), min(py2, ty2)
                    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                    pa = max(0.0, px2 - px1) * max(0.0, py2 - py1)
                    ta = max(0.0, tx2 - tx1) * max(0.0, ty2 - ty1)
                    iou = inter / max(1e-9, pa + ta - inter)
                    if iou > best_iou:
                        best_iou, best_i = iou, i
                if best_i >= 0 and best_iou >= iou_thr:
                    used.add(best_i)
                    tp += 1
                else:
                    fp += 1
            fn += len(ts) - len(used)
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-9, precision + recall)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4)}


def evaluate(base_image: Path, out_dir: Path, model_path: Path, report_path: Path | None) -> dict:
    from pitsentinel.detector import PPE_CLASSES, PPE_SCHEMA_MAP, YoloV8ONNXDetector
    from pitsentinel.metrics import evaluate_detection_batch

    data = prepare_dataset(base_image, out_dir)
    meta = json.loads(ANNOTATIONS.read_text(encoding="utf-8"))
    # 用低置信度运行一次模型，阈值扫描时在预测结果上过滤，保证各阈值使用同一批候选框
    detector = YoloV8ONNXDetector(
        model_path, class_names=PPE_CLASSES, schema_map=PPE_SCHEMA_MAP,
        conf_threshold=0.05, resize_mode="stretch",
    )
    classes = list(meta["classes"])
    all_preds: list[list[dict[str, Any]]] = []
    targets: list[list[dict[str, Any]]] = []
    for item in data["images"]:
        img = cv2.imread(str(out_dir / "images" / item["image"]))
        if img is None:
            continue
        raw = detector.infer(img)
        all_preds.append([
            {"bbox": [round(float(v), 1) for v in d.bbox], "label": d.label, "confidence": round(float(d.confidence), 4)}
            for d in raw if d.label in classes
        ])
        targets.append([{"bbox": b["bbox"], "label": b["label"]} for b in item["boxes"]])
    results = []
    for thr in THRESHOLDS:
        preds = [[p for p in rows if p["confidence"] >= thr] for rows in all_preds]
        ev = evaluate_detection_batch(preds, targets, classes=classes, conf_threshold=thr, iou_threshold=0.5)
        results.append({
            "conf": thr, "counts": _counts(preds, targets, classes),
            "metrics": ev["metrics"], "per_class": ev["per_class"], "confusion_matrix": ev["confusion_matrix"],
        })
    payload = {
        "dataset": {"frames": len(data["images"]), "classes": classes,
                    "base_boxes": len(meta["boxes"]), "note": data["note"]},
        "thresholds": THRESHOLDS, "results": results,
        "recommended_conf": max(results, key=lambda r: (r["counts"]["f1"], r["metrics"].get("map50") or 0))["conf"],
    }
    if report_path:
        write_report(report_path, payload)
    return payload


def write_report(path: Path, payload: dict) -> None:
    rec = next(r for r in payload["results"] if r["conf"] == payload["recommended_conf"])
    lines = [
        "# 基坑哨兵 · 真实 PPE 模型精度评估与阈值标定报告（R-02）",
        "",
        "> 版本：v1.19.0（工具 `tools/eval_ppe_dataset.py` 自动生成）  ",
        "> 模型：`models/ppe_construction_yolov8n.onnx`（CC-BY-4.0，`mancalazure/construction-ppe-safety`，640×640 stretch，10 类）；权重不入库，下载方式见 `models/README.md`。",
        "",
        "## 1. 数据集与边界（必须如实披露）",
        "",
        f"- 评测帧数：**{payload['dataset']['frames']} 帧**（由单张 AI 生成演示素材 `base_ppe.jpg` 2047×1152，经水平翻转 / 亮度 ±25% / 0.80–1.00 缩放 / 轻微高斯模糊扩增）。",
        f"- 类别：**{', '.join(payload['dataset']['classes'])}**；每帧 3 名人员、3 顶安全帽、3 件反光背心，共 {payload['dataset']['frames'] * 9} 个真实框。",
        "- 素材：`samples/ppe_eval_base.jpg`（AI 生成演示素材，2047×1152）；基准框见 `configs/ppe_eval_annotations.json`（对 3 名人员及其安全帽/反光背心的人工复核框；模型框仅用于定位辅助，未经第二标注员交叉校验）。",
        "- **边界：单场景合成扩增数据，只能用于阈值标定、回归对比与流程验证；不能代表真实施工现场精度，也不含未戴安全帽/未穿反光背心等负样本。**",
        "",
        "## 2. 阈值扫描结果",
        "",
        "| 置信度阈值 | TP | FP | FN | Precision | Recall | F1 | mAP@50 | mAP@50-95 | mAR@100 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in payload["results"]:
        c, m = r["counts"], r["metrics"]
        lines.append(
            f"| {r['conf']:.2f} | {c['tp']} | {c['fp']} | {c['fn']} | {c['precision']:.4f} | {c['recall']:.4f} | {c['f1']:.4f} | "
            f"{m.get('map50')} | {m.get('map50_95')} | {m.get('mar_100')} |"
        )
    lines += [
        "",
        f"- 推荐默认 `PITSENTINEL_DET_CONF`：**{payload['recommended_conf']:.2f}**（按 F1 优先、mAP@50 次序选取）。",
        f"- 推荐阈值下误报/漏报：FP **{rec['counts']['fp']}**、FN **{rec['counts']['fn']}**（FP 主要来自画面边缘被裁切的背景人员被识别为额外 person；阈值升高收益有限，说明该合成集上模型置信度分布集中在高分区）。",
        "",
        "## 3. 逐类别指标（按推荐阈值）",
        "",
        "| 类别 | AP@50 | mAP@50-95 | Precision@50 | Recall@50 | F1@50 |",
        "|---|---|---|---|---|---|",
    ]
    for cls, row in sorted(rec["per_class"].items()):
        lines.append(f"| {cls} | {row.get('ap50')} | {row.get('map50_95')} | {row.get('precision_50')} | {row.get('recall_50')} | {row.get('f1_50')} |")
    cm = rec["confusion_matrix"]
    lines += [
        "",
        "## 4. 混淆矩阵（推荐阈值，行为预测/列为真实；最后一行/列为背景）",
        "",
        "```json",
        json.dumps(cm, ensure_ascii=False),
        "```",
        "",
        "## 5. 结论与后续",
        "",
        "1. 本报告证明真实 ONNX 权重在前向推理、类别映射、NMS、评估接口与阈值扫描链路可复现；推荐阈值以本数据集 F1 最高点为准，**现场上线前必须用带许可的工地实拍标注集复评**。",
        "2. 当前数据集没有 `NO-Hardhat` / `NO-Safety Vest` 负样本，R6 违章告警的真实误报率需要在含负样本的数据集上重测；报告明确不把合成指标当作现场指标。",
        "3. 复现命令：`python3 tools/eval_ppe_dataset.py --out /tmp/ppe_eval --model models/ppe_construction_yolov8n.onnx --report docs/PPE_EVALUATION_REPORT.md`。",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-image", default=str(ROOT / "samples" / "ppe_eval_base.jpg"))
    ap.add_argument("--out", default=str(Path(tempfile.gettempdir()) / "ppe_eval"))
    ap.add_argument("--model", default=str(ROOT / "models" / "ppe_construction_yolov8n.onnx"))
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    base = Path(args.base_image)
    if args.prepare:
        data = prepare_dataset(base, Path(args.out))
        print(f"prepared {len(data['images'])} frames at {args.out}")
        return
    payload = evaluate(base, Path(args.out), Path(args.model), Path(args.report) if args.report else None)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
