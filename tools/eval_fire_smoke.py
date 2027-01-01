#!/usr/bin/env python3
"""R-31 明火/烟雾分类器公开数据集评估（整帧 vs 2×2 分块）。

数据：Roboflow Fire dataset for YOLOv8（HF `rupesh002/Fire_detection_dataset`，valid 800 图：
330 张仅 class 0 火焰框、415 张仅 class 1 烟雾框、55 张无框 normal；数据卡 MIT，Roboflow data.yaml
标注 CC BY 4.0，本报告按更严格的 CC BY 4.0 归属）。该数据集是室内/住宅火灾视频抽帧，不是工地场景，
结果只用于模型适配与阈值对比，不代表现场精度。

用法：
  python3 tools/eval_fire_smoke.py --split-dir "/tmp/fire_ds/Fire dataset YOLOV8/valid" \
    --model models/fire_detection_engine.onnx --tile-grid 2 \
    --out-json docs/fire_smoke_public_eval.json --report docs/FIRE_SMOKE_PUBLIC_EVAL.md
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from pitsentinel.behaviors import FireSmokeClassifier  # noqa: E402

THRESHOLDS = [0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60]
VARIANTS = ["whole", "tiles", "combined"]
CLASS_NAMES = ["open_flame", "normal", "smoke"]


def _label_group(label_path: Path) -> str:
    """读取 YOLO 标签：空 = normal；含 class 0 = flame；含 class 1 = smoke。"""
    if not label_path.exists():
        return "normal"
    classes: set[int] = set()
    for line in label_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if parts:
            try:
                classes.add(int(float(parts[0])))
            except ValueError:
                continue
    if not classes:
        return "normal"
    if 0 in classes and 1 in classes:
        return "flame+smoke"
    if 0 in classes:
        return "flame"
    if 1 in classes:
        return "smoke"
    return "normal"


def _round_probs(probs: np.ndarray) -> list[float]:
    return [round(float(x), 6) for x in probs]


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    """对每个变体/阈值汇总二分类与分组指标；records 仅含 group 与三种概率。"""
    groups = {"flame": 0, "smoke": 0, "normal": 0, "flame+smoke": 0}
    for r in records:
        groups[r["group"]] = groups.get(r["group"], 0) + 1
    positives = [r for r in records if r["group"] != "normal"]
    normals = [r for r in records if r["group"] == "normal"]
    flames = [r for r in records if r["group"] in {"flame", "flame+smoke"}]
    smokes = [r for r in records if r["group"] in {"smoke", "flame+smoke"}]
    out: dict[str, Any] = {"counts": groups, "variants": {}}
    for variant in VARIANTS:
        variant_rows: dict[str, Any] = {"thresholds": {}}

        def anomaly(r: dict[str, Any]) -> float:
            p = r[variant]
            return max(float(p[0]), float(p[2]))

        def fire_score(r: dict[str, Any]) -> float:
            return float(r[variant][0])

        def smoke_score(r: dict[str, Any]) -> float:
            return float(r[variant][2])

        for thr in THRESHOLDS:
            def rate(rows: list[dict[str, Any]], fn) -> int:
                return sum(1 for r in rows if fn(r) >= thr)

            tp = rate(positives, anomaly)
            fp = rate(normals, anomaly)
            fn = len(positives) - tp
            tn = len(normals) - fp
            fire_tp = rate(flames, fire_score)
            smoke_tp = rate(smokes, smoke_score)
            fire_fp = rate(normals, fire_score)
            smoke_fp = rate(normals, smoke_score)
            precision = tp / (tp + fp) if tp + fp else 0.0
            recall = tp / len(positives) if positives else 0.0
            f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
            variant_rows["thresholds"][f"{thr:.2f}"] = {
                "binary": {
                    "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                    "precision": round(precision, 4), "recall": round(recall, 4),
                    "f1": round(f1, 4), "fpr": round(fp / len(normals), 4) if normals else 0.0,
                },
                "flame": {
                    "recall": round(fire_tp / len(flames), 4) if flames else 0.0,
                    "tp": fire_tp, "n": len(flames), "fpr": round(fire_fp / len(normals), 4) if normals else 0.0,
                    "fp": fire_fp,
                },
                "smoke": {
                    "recall": round(smoke_tp / len(smokes), 4) if smokes else 0.0,
                    "tp": smoke_tp, "n": len(smokes), "fpr": round(smoke_fp / len(normals), 4) if normals else 0.0,
                    "fp": smoke_fp,
                },
            }

        def argmax_label(probs: list[float]) -> str:
            return CLASS_NAMES[int(np.argmax(probs))]

        def argmax_rates(rows: list[dict[str, Any]], expected: str) -> float:
            if not rows:
                return 0.0
            return round(sum(1 for r in rows if argmax_label(r[variant]) == expected) / len(rows), 4)

        variant_rows["argmax"] = {
            "flame_group_pred_open_flame": argmax_rates(flames, "open_flame"),
            "smoke_group_pred_smoke": argmax_rates(smokes, "smoke"),
            "normal_group_pred_normal": argmax_rates(normals, "normal"),
        }
        out["variants"][variant] = variant_rows
    return out


def evaluate(split_dir: Path, model_path: Path, tile_grid: int = 2, limit: int = 0,
             progress_every: int = 50) -> dict[str, Any]:
    images_dir = split_dir / "images"
    labels_dir = split_dir / "labels"
    if not images_dir.is_dir():
        raise FileNotFoundError(f"缺少 images 目录：{images_dir}")
    image_paths = sorted(p for p in images_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"})
    if limit:
        image_paths = image_paths[:limit]
    if not image_paths:
        raise ValueError(f"{images_dir} 下没有图片")
    clf = FireSmokeClassifier(model_path)
    records: list[dict[str, Any]] = []
    started = time.time()
    skipped = 0
    for idx, img_path in enumerate(image_paths, start=1):
        img = cv2.imread(str(img_path))
        if img is None:
            skipped += 1
            continue
        group = _label_group(labels_dir / f"{img_path.stem}.txt")
        whole = clf.predict_probabilities(img, tile_grid=1)
        tiles = clf.predict_probabilities(img, tile_grid=tile_grid, include_whole=False)
        combined = np.maximum(whole, tiles)
        records.append({
            "image": img_path.name, "group": group,
            "whole": _round_probs(whole), "tiles": _round_probs(tiles), "combined": _round_probs(combined),
        })
        if progress_every and idx % progress_every == 0:
            elapsed = time.time() - started
            print(f"[{idx}/{len(image_paths)}] {elapsed:.1f}s", flush=True)
    if not records:
        raise ValueError("没有成功读取任何图片")
    result = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "dataset": {
            "name": "Fire_dataset_YOLOV8 (Roboflow fire-dataset-for-yolov8-mkuwn v1)",
            "source": "https://huggingface.co/datasets/rupesh002/Fire_detection_dataset",
            "split_dir": str(split_dir),
            "license": "Roboflow data.yaml: CC BY 4.0；HF 数据卡写 MIT（按 CC BY 4.0 归属）",
            "note": "室内/住宅火灾视频抽帧，非工地场景；valid 划分用于留出评估，未使用 train 重新训练",
            "images": len(records), "skipped_unreadable": skipped,
        },
        "model": {
            "path": str(model_path), "name": "prithivMLmods/Fire-Detection-Engine-ONNX",
            "format": "int8 量化 ONNX", "license": "Apache-2.0", "input": [224, 224],
            "tile_grid": tile_grid, "thresholds": THRESHOLDS,
            "class_names": CLASS_NAMES,
        },
        "method": {
            "whole": "整帧缩放到 224×224 单次推理",
            "tiles": f"{tile_grid}×{tile_grid} 非重叠分块逐块推理，对 3 类概率逐元素取最大",
            "combined": "whole 与 tiles 概率逐元素取最大",
            "binary": "异常分数 = max(P(open_flame), P(smoke)) ≥ 阈值；正样本=有火焰/烟雾框",
            "flame": "flame 组（330 张）P(open_flame) ≥ 阈值，误报率在 55 张 normal 上统计",
            "smoke": "smoke 组（415 张）P(smoke) ≥ 阈值，误报率在 55 张 normal 上统计",
        },
        "elapsed_seconds": round(time.time() - started, 1),
    }
    result["metrics"] = summarize(records)
    return result


def render_report(result: dict[str, Any]) -> str:
    m = result["metrics"]
    counts = m["counts"]
    thresholds = result["model"]["thresholds"]
    lines = [
        "# 明火/烟雾模型公开数据集评估（整帧 vs 分块）",
        "",
        f"> 生成时间：{result['generated_at']}；评估图片 {result['dataset']['images']} 张"
        f"（火焰 {counts.get('flame', 0)} / 烟雾 {counts.get('smoke', 0)} / 正常 {counts.get('normal', 0)}），"
        f"耗时 {result['elapsed_seconds']} 秒。",
        "> 数据是室内/住宅火灾视频抽帧，**不是工地现场数据**；以下数字只说明模型在该公开集上的表现与分块策略收益，",
        "> 不能替代现场标注评估，也不代表现场可用精度。",
        "",
        "## 1. 数据与模型",
        "",
        "- 数据集：Roboflow `fire-dataset-for-yolov8-mkuwn` v1（HF `rupesh002/Fire_detection_dataset` 分发），valid 划分 800 图。",
        "  - 330 张仅 class 0 火焰框（示例图可见室内地面/家具火焰）；415 张仅 class 1 烟雾框（示例图为浓烟房间）；55 张无标注框。",
        "  - 数据卡写 MIT，但 Roboflow `data.yaml` 写 **CC BY 4.0**，本报告按更严格的 CC BY 4.0 署名，不把数据或图片放入仓库。",
        "- 模型：`models/fire_detection_engine.onnx`（`prithivMLmods/Fire-Detection-Engine-ONNX`，Apache-2.0，int8 量化约 87MB；224×224 RGB，mean/std 0.5）。",
        "- 阈值：0.30 / 0.35 / 0.40 / 0.45 / 0.50 / 0.55 / 0.60；二分类异常分数 = `max(P(open_flame), P(smoke))`。",
        "",
        "## 2. 二分类汇总（正样本 = 火焰或烟雾，共 "
        f"{counts.get('flame', 0) + counts.get('smoke', 0)}；正常 {counts.get('normal', 0)}）",
        "",
    ]
    for variant, title in [("whole", "整帧单次推理"), ("tiles", "2×2 分块取最大"), ("combined", "整帧 + 2×2 分块取最大")]:
        if variant not in m["variants"]:
            continue
        lines += [f"### {title}（`{variant}`）", "",
                  "| 阈值 | TP | FP | FN | Precision | Recall | F1 | 正常图误报率 |",
                  "|---|---|---|---|---|---|---|---|"]
        for thr in thresholds:
            row = m["variants"][variant]["thresholds"][f"{thr:.2f}"]["binary"]
            lines.append(
                f"| {thr:.2f} | {row['tp']} | {row['fp']} | {row['fn']} | {row['precision']:.4f} | "
                f"{row['recall']:.4f} | {row['f1']:.4f} | {row['fpr']:.4f} |"
            )
        lines.append("")
    lines += [
        "### 分组召回（阈值 0.45）",
        "",
        "| 变体 | 火焰组 P(open_flame)≥0.45 | 火焰组误报/55 | 烟雾组 P(smoke)≥0.45 | 烟雾组误报/55 | argmax 火焰命中 | argmax 烟雾命中 | argmax 正常命中 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for variant, title in [("whole", "整帧"), ("tiles", "2×2 分块"), ("combined", "整帧+分块")]:
        if variant not in m["variants"]:
            continue
        v = m["variants"][variant]
        r45 = v["thresholds"]["0.45"]
        a = v["argmax"]
        lines.append(
            f"| {title} | {r45['flame']['tp']}/{r45['flame']['n']} ({r45['flame']['recall']:.3f}) | "
            f"{r45['flame']['fp']} | {r45['smoke']['tp']}/{r45['smoke']['n']} ({r45['smoke']['recall']:.3f}) | "
            f"{r45['smoke']['fp']} | {a['flame_group_pred_open_flame']:.3f} | {a['smoke_group_pred_smoke']:.3f} | "
            f"{a['normal_group_pred_normal']:.3f} |"
        )
    lines.append("")
    # 自动结论
    if all(k in m["variants"] for k in ("whole", "tiles", "combined")):
        w45 = m["variants"]["whole"]["thresholds"]["0.45"]["binary"]
        t45 = m["variants"]["tiles"]["thresholds"]["0.45"]["binary"]
        c45 = m["variants"]["combined"]["thresholds"]["0.45"]["binary"]
        best_variant = max(("whole", "tiles", "combined"),
                           key=lambda v: m["variants"][v]["thresholds"]["0.45"]["binary"]["f1"])
        lines += [
            "## 3. 结论与边界",
            "",
            f"- 阈值 0.45 时二分类 Recall：整帧 {w45['recall']:.3f}（FP {w45['fp']}/{counts.get('normal', 0)}）→ "
            f"2×2 分块 {t45['recall']:.3f}（FP {t45['fp']}）→ 整帧+分块 {c45['recall']:.3f}（FP {c45['fp']}）；"
            f"按 F1 该阈值下最优变体为 `{best_variant}`。",
            "- 分块解决的是小面积火焰在整帧缩放后被背景稀释的问题；代价是每帧推理次数变为 1 + 分块数（2×2 共 5 次），生产接入需按算力评估帧率。",
            "- 该数据集没有工地背景、动火作业、电焊火花、反光/夕阳等工地混淆源；**不能据此宣称工地现场精度**，仍需工地标注样本复核阈值与误报。",
        ]
        smoke45 = m["variants"]["combined"]["thresholds"]["0.45"]["smoke"]
        if smoke45["n"] and smoke45["recall"] < 0.1:
            lines += [
                f"- **烟雾能力不足**：阈值 0.45 时整帧+分块对烟雾组 `P(smoke)≥0.45` 仅 {smoke45['tp']}/{smoke45['n']}（{smoke45['recall']:.3f}），"
                "即使降到 0.30 也只有约两成召回且正常图误报大幅升高；当前模型不能当作烟雾探测器使用，烟雾告警需另训/另选模型并用工地样本验收。",
            ]
        lines += [
            "- 复现命令见 `docs/V1.40-EVAL-REGULATORY-PLAN.md`；完整逐阈值 JSON 见 `docs/fire_smoke_public_eval.json`。",
            "",
        ]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="明火/烟雾模型公开数据集评估")
    ap.add_argument("--split-dir", default=None, help="YOLO 数据集划分目录（含 images/ 与 labels/）")
    ap.add_argument("--model", default=str(ROOT / "models" / "fire_detection_engine.onnx"))
    ap.add_argument("--tile-grid", type=int, default=2)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out-json", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--from-json", default="", help="不重新推理，从已有 JSON 结果重新渲染报告")
    args = ap.parse_args()
    if args.from_json:
        result = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
    else:
        if not args.split_dir:
            ap.error("--split-dir 必填（或使用 --from-json 重渲染）")
        result = evaluate(Path(args.split_dir), Path(args.model), tile_grid=max(1, args.tile_grid), limit=args.limit)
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
