#!/usr/bin/env python3
"""PPE 检测器在公开真实施工现场数据集上的评估（R-02/R-23 模型侧证据）。

数据：Roboflow ``constructionsite/ppe-fruwx`` v5（HF 数据集 ``vikasaarna/roboflow-construction-ppe-fruwx``，
MIT），8 类 YOLO 标注：boots / helmet / helmet on / no boots / no helmet / no vest / person / vest。
映射到本项目 PPE 检测器的 5 个公共类别（boots / no boots 因模型无对应类被排除）：
  helmet, helmet on -> hardhat; no helmet -> no_helmet; person -> person;
  vest -> safety_vest; no vest -> no_vest。

说明：该数据集类别体系与本项目 10 类 PPE 模型不完全一致（例如 helmet 与 helmet on 区分、无 mask/
cone/machinery/vehicle），并且是公开网络工地照片；结果用于模型真实数据泛化评估和阈值参考，
不能替代自有真实工地试点或现场验收。

用法：
  python3 tools/eval_public_ppe.py --data-dir /tmp/construction_ppe/data --split test \
    --model models/ppe_construction_yolov8n.onnx --out-json docs/construction_ppe_public_eval.json \
    --report docs/CONSTRUCTION_PPE_PUBLIC_EVAL.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from pitsentinel.detector import PPE_CLASSES, PPE_SCHEMA_MAP, YoloV8ONNXDetector  # noqa: E402
from pitsentinel.metrics import evaluate_detection_batch  # noqa: E402

THRESHOLDS = [0.25, 0.30, 0.35, 0.45, 0.50, 0.60]

# 数据集 8 类 -> 本项目 schema 标签；None 表示不参与评估（模型无 boots 类）
DATASET_TO_SCHEMA: dict[str, str | None] = {
    "boots": None,
    "no boots": None,
    "helmet": "hardhat",
    "helmet on": "hardhat",
    "no helmet": "no_helmet",
    "person": "person",
    "vest": "safety_vest",
    "no vest": "no_vest",
}
EVAL_CLASSES = ["hardhat", "no_helmet", "no_vest", "person", "safety_vest"]


def parse_names(text: str) -> list[str]:
    m = re.search(r"names\s*:\s*\[([^\]]+)\]", text)
    if not m:
        raise ValueError("data.yaml 缺少单行 names: [...] 列表")
    return [item.strip().strip("'\"") for item in m.group(1).split(",") if item.strip()]


def load_split(split_dir: Path, names: list[str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    images_dir = split_dir / "images"
    labels_dir = split_dir / "labels"
    if not images_dir.is_dir():
        raise FileNotFoundError(f"缺少 images 目录：{images_dir}")
    items: list[dict[str, Any]] = []
    raw_counts: dict[str, int] = {n: 0 for n in names}
    mapped_counts: dict[str, int] = {c: 0 for c in EVAL_CLASSES}
    for img_path in sorted(images_dir.iterdir()):
        if img_path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}:
            continue
        img = cv2.imread(str(img_path))
        if img is None:
            continue
        h, w = img.shape[:2]
        label_path = labels_dir / f"{img_path.stem}.txt"
        boxes: list[dict[str, Any]] = []
        if label_path.exists():
            for line in label_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                parts = line.split()
                if len(parts) < 5:
                    continue
                try:
                    cid = int(float(parts[0]))
                except ValueError:
                    continue
                if not 0 <= cid < len(names):
                    continue
                raw_name = names[cid]
                raw_counts[raw_name] += 1
                schema = DATASET_TO_SCHEMA.get(raw_name)
                if schema is None:
                    continue
                cx, cy, bw, bh = (float(x) for x in parts[1:5])
                x1 = max(0.0, (cx - bw / 2) * w)
                y1 = max(0.0, (cy - bh / 2) * h)
                x2 = min(float(w), (cx + bw / 2) * w)
                y2 = min(float(h), (cy + bh / 2) * h)
                if x2 <= x1 or y2 <= y1:
                    continue
                boxes.append({"label": schema, "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)]})
                mapped_counts[schema] += 1
        items.append({"image": img_path.name, "image_path": str(img_path), "shape": [h, w], "boxes": boxes})
    return items, {"raw_boxes": raw_counts, "mapped_boxes": mapped_counts}


def count_matches(preds: list[list[dict[str, Any]]], targets: list[list[dict[str, Any]]],
                  classes: list[str], iou_thr: float = 0.5) -> dict[str, Any]:
    tp = fp = fn = 0
    per_class = {c: {"tp": 0, "fp": 0, "fn": 0} for c in classes}
    for p_rows, t_rows in zip(preds, targets, strict=True):
        for cls in classes:
            ps = sorted((p for p in p_rows if p["label"] == cls), key=lambda x: -float(x.get("confidence", 0.0)))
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
                    per_class[cls]["tp"] += 1
                else:
                    fp += 1
                    per_class[cls]["fp"] += 1
            miss = len(ts) - len(used)
            fn += miss
            per_class[cls]["fn"] += miss
    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = 2 * precision * recall / max(1e-9, precision + recall)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(precision, 4),
            "recall": round(recall, 4), "f1": round(f1, 4), "per_class": per_class}


def evaluate(data_dir: Path, split: str, model_path: Path, limit: int = 0, progress_every: int = 50) -> dict[str, Any]:
    yaml_path = data_dir / "data.yaml"
    names = parse_names(yaml_path.read_text(encoding="utf-8"))
    items, box_counts = load_split(data_dir / split, names)
    if limit:
        items = items[:limit]
    if not items:
        raise ValueError(f"{data_dir / split} 没有图片")
    detector = YoloV8ONNXDetector(
        model_path, class_names=PPE_CLASSES, schema_map=PPE_SCHEMA_MAP,
        conf_threshold=0.05, resize_mode="stretch",
    )
    all_preds: list[list[dict[str, Any]]] = []
    targets: list[list[dict[str, Any]]] = []
    started = time.time()
    for idx, item in enumerate(items, start=1):
        img = cv2.imread(item["image_path"])
        if img is None:
            all_preds.append([])
            targets.append(item["boxes"])
            continue
        raw = detector.infer(img)
        all_preds.append([
            {"bbox": [round(float(v), 1) for v in d.bbox], "label": d.label, "confidence": round(float(d.confidence), 4)}
            for d in raw if d.label in EVAL_CLASSES
        ])
        targets.append(item["boxes"])
        if progress_every and idx % progress_every == 0:
            print(f"[{idx}/{len(items)}] {time.time() - started:.1f}s", flush=True)
    results: list[dict[str, Any]] = []
    for thr in THRESHOLDS:
        preds = [[p for p in rows if p["confidence"] >= thr] for rows in all_preds]
        counts = count_matches(preds, targets, EVAL_CLASSES)
        ev = evaluate_detection_batch(preds, targets, classes=EVAL_CLASSES, conf_threshold=thr, iou_threshold=0.5)
        results.append({
            "conf": thr, "counts": counts, "metrics": ev["metrics"], "per_class": ev["per_class"],
        })
    # 按 F1 选推荐阈值；如并列取更高阈值以减少误报
    best = max(results, key=lambda r: (r["counts"]["f1"], r["conf"]))
    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": {
            "name": "Roboflow constructionsite/ppe-fruwx v5",
            "source": "https://huggingface.co/datasets/vikasaarna/roboflow-construction-ppe-fruwx",
            "license": "MIT",
            "split": split, "images": len(items), "classes": names,
            "mapping": DATASET_TO_SCHEMA, "evaluated_classes": EVAL_CLASSES,
            "box_counts": box_counts,
            "note": "公开真实工地照片数据集；类别体系与本项目 10 类模型不完全一致，boots/no boots 未映射，"
                    "helmet 与 helmet on 合并映射到 hardhat；不能替代自有工地试点。",
        },
        "model": {
            "path": str(model_path), "name": "mancalazure/construction-ppe-safety",
            "license": "CC-BY-4.0", "input": [640, 640], "resize_mode": "stretch",
            "conf_candidate": 0.05, "nms_threshold": 0.45, "thresholds": THRESHOLDS,
        },
        "elapsed_seconds": round(time.time() - started, 1),
        "results": results,
        "recommended_conf": best["conf"],
    }
    return result


def render_report(result: dict[str, Any]) -> str:
    rec = next(r for r in result["results"] if r["conf"] == result["recommended_conf"])
    ds = result["dataset"]
    lines = [
        "# PPE 检测器公开工地数据集评估",
        "",
        f"> 生成时间：{result['generated_at']}；`{ds['name']}` {ds['split']} 划分 {ds['images']} 张图，"
        f"模型候选框阈值 0.05 一次推理、扫描 6 档置信度阈值；耗时 {result['elapsed_seconds']} 秒。",
        "> 公开真实工地照片，但类别体系与本项目 10 类模型不完全一致；**只作真实数据泛化参考，不等于自有工地试点验收**。",
        "",
        "## 1. 数据映射与边界",
        "",
        "- 数据来源：Roboflow `constructionsite/ppe-fruwx` v5，经 HF `vikasaarna/roboflow-construction-ppe-fruwx` 下载；许可 **MIT**。图片与标注不入库。",
        f"- 原始类别与框数（{ds['split']}）：" + "、".join(f"{k} {v}" for k, v in ds["box_counts"]["raw_boxes"].items()) + "。",
        "- 映射规则：" + "；".join(
            f"{k}→{v}" for k, v in ds["mapping"].items() if v is not None
        ) + "；`boots` / `no boots` 因本项目模型无对应类不参与评估（不把未覆盖类别算作误检或漏检）。",
        "- 参与评估框数：" + "、".join(f"{k} {v}" for k, v in ds["box_counts"]["mapped_boxes"].items()) + "。",
        "- 已知偏差：数据集把 `helmet`（装备框）与 `helmet on`（佩戴状态框）拆开，本评估都映射到模型 `hardhat`；"
        "`no helmet` / `no vest` 是独立框而非由归属规则推导，与本项目 `assign_ppe` 的告警口径不同；结果用于检测器泛化评估，不直接等同 R6 告警误报率。",
        "",
        "## 2. 阈值扫描（IoU=0.5，全部 5 类合并统计）",
        "",
        "| 置信度阈值 | TP | FP | FN | Precision | Recall | F1 | mAP@50 | mAP@50-95 | mAR@100 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in result["results"]:
        c, m = r["counts"], r["metrics"]
        lines.append(
            f"| {r['conf']:.2f} | {c['tp']} | {c['fp']} | {c['fn']} | {c['precision']:.4f} | {c['recall']:.4f} | {c['f1']:.4f} | "
            f"{m.get('map50')} | {m.get('map50_95')} | {m.get('mar_100')} |"
        )
    lines += ["", f"- 按合并 F1 选择的参考阈值：**{result['recommended_conf']:.2f}**（仅本公开集参考；不自动改生产默认值，生产默认仍以项目配置为准）。", ""]
    lines += [
        "## 3. 推荐阈值下逐类别结果",
        "",
        "| 类别 | TP | FP | FN | Precision | Recall | F1 | AP@50 | mAP@50-95 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for cls in EVAL_CLASSES:
        pc = rec["counts"]["per_class"][cls]
        pm = rec["per_class"].get(cls, {})
        p = pc["tp"] / max(1, pc["tp"] + pc["fp"])
        r = pc["tp"] / max(1, pc["tp"] + pc["fn"])
        f1 = 2 * p * r / max(1e-9, p + r)
        lines.append(
            f"| {cls} | {pc['tp']} | {pc['fp']} | {pc['fn']} | {p:.4f} | {r:.4f} | {f1:.4f} | "
            f"{pm.get('ap50', '—')} | {pm.get('map50_95', '—')} |"
        )
    lines += [
        "",
        "## 4. 结论与边界",
        "",
        f"- 在 {ds['images']} 张公开真实施工现场照片（{ds['split']} 划分）上，5 个可映射类别合并 F1={rec['counts']['f1']:.4f}、"
        f"Precision={rec['counts']['precision']:.4f}、Recall={rec['counts']['recall']:.4f}、mAP@50={rec['metrics'].get('map50')}；"
        "与合成扩增评测（v1.19，F1≈0.99）相比明显下降，说明合成素材指标不能代表真实工地。",
        "- 该数据集类别体系、拍摄地域/来源与本项目现场不同，且未覆盖 boots、mask 等类；**真实工地试点（R-23）仍需自有项目 IFC/监测 CSV/摄像头资料**，本报告只作为模型侧公开真实数据证据。",
        "- 复现命令见 `docs/V1.40-EVAL-REGULATORY-PLAN.md`；逐阈值 JSON 见 `docs/construction_ppe_public_eval.json`。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="PPE 检测器公开工地数据集评估")
    ap.add_argument("--data-dir", required=True, help="含 data.yaml 的 Roboflow YOLO 导出目录")
    ap.add_argument("--split", default="test", choices=["train", "valid", "test"])
    ap.add_argument("--model", default=str(ROOT / "models" / "ppe_construction_yolov8n.onnx"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    result = evaluate(Path(args.data_dir), args.split, Path(args.model), limit=args.limit)
    if args.out_json:
        out = Path(args.out_json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_report(result)
    if args.report:
        out = Path(args.report)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
