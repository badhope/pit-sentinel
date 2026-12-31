#!/usr/bin/env python3
"""RF-DETR PPE/施工多类模型训练与 ONNX 导出辅助脚本（Apache-2.0 路线，规避 YOLOv8 AGPL 权重）。

运行环境需要额外安装 GPU 训练依赖（不在 requirements.txt 内）：
  pip install "rfdetr[train]"
用法：
  python3 tools/rfdetr_ppe_pipeline.py check
  python3 tools/rfdetr_ppe_pipeline.py train --dataset-dir data/ppe_coco --output-dir outputs/ppe_rfdetr \\
      --model nano --epochs 30 --batch-size 8 --device cuda --export
  # 无 GPU 冒烟：--device cpu --epochs 1 --batch-size 1 --num-workers 0 --resolution 384
训练数据集采用 COCO 格式（YOLO 数据集可用五十岚/roboflow 脚本转换），类别顺序与
pitsentinel.detector.PPE_CLASSES 一致时，导出的 ONNX 可直接被 RFDETRGenericONNXDetector 加载。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path


def check_environment() -> dict:
    gpu_available = False
    torch_version = ""
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch
            torch_version = str(torch.__version__)
            gpu_available = bool(torch.cuda.is_available())
        except Exception:  # noqa: BLE001
            pass
    info = {
        "rfdetr_installed": importlib.util.find_spec("rfdetr") is not None,
        "torch_installed": importlib.util.find_spec("torch") is not None,
        "torch_version": torch_version,
        "gpu_available": gpu_available,
        "onnxruntime_installed": importlib.util.find_spec("onnxruntime") is not None,
        "hint": 'pip install "rfdetr[train]"  # 需要 PyTorch/GPU 环境；运行时推理只依赖 onnxruntime',
    }
    return info


def cmd_check(_args: argparse.Namespace) -> int:
    print(json.dumps(check_environment(), ensure_ascii=False, indent=2))
    return 0


def cmd_train(args: argparse.Namespace) -> int:
    if not Path(args.dataset_dir).is_dir():
        print(f"rfdetr 训练数据集目录不存在：{args.dataset_dir}", file=sys.stderr)
        return 2
    try:
        import rfdetr
    except ImportError as exc:
        print(f"缺少 rfdetr 训练依赖：{exc}\n请先执行：pip install \"rfdetr[train]\"", file=sys.stderr)
        return 2
    model_cls = getattr(rfdetr, args.model_class, None)
    if model_cls is None:
        print(f"当前 rfdetr 版本没有 {args.model_class}；可选 RFDETRNano/Small/Medium/Large", file=sys.stderr)
        return 2
    class_names = [c.strip() for c in str(args.class_names).split(",") if c.strip()]
    if args.num_classes is not None and int(args.num_classes) != len(class_names):
        print("--num-classes 必须与 --class-names 数量一致", file=sys.stderr)
        return 2
    num_classes = len(class_names)
    model = model_cls(num_classes=num_classes)
    kwargs = {
        "dataset_dir": args.dataset_dir,
        "output_dir": args.output_dir,
        "epochs": int(args.epochs),
        "batch_size": int(args.batch_size),
        "grad_accum_steps": int(args.grad_accum_steps),
        "device": args.device,
        "class_names": class_names,
    }
    if args.resolution:
        kwargs["resolution"] = int(args.resolution)
    if args.num_workers is not None:
        kwargs["num_workers"] = int(args.num_workers)
    model.train(**kwargs)
    if args.export:
        model.export(output_dir=args.output_dir, format="onnx")
        print(f"ONNX 已导出到 {args.output_dir}；设置 PITSENTINEL_PPE_MODEL 指向导出的 .onnx 即可接入摄像头管线")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=" RF-DETR 施工 PPE 多类模型训练/导出辅助")
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="检查本机 rfdetr/torch/onnxruntime 环境")
    p_check.set_defaults(func=cmd_check)
    p_train = sub.add_parser("train", help="训练 RF-DETR 并可选导出 ONNX")
    p_train.add_argument("--dataset-dir", required=True, help="COCO 格式数据集目录")
    p_train.add_argument("--output-dir", default="outputs/ppe_rfdetr", help="模型与 ONNX 输出目录")
    p_train.add_argument("--model", dest="model_class", default="RFDETRNano",
                         choices=["RFDETRNano", "RFDETRSmall", "RFDETRMedium", "RFDETRLarge"])
    p_train.add_argument("--epochs", type=int, default=30)
    p_train.add_argument("--batch-size", type=int, default=8)
    p_train.add_argument("--grad-accum-steps", type=int, default=1, help="梯度累积步数（CPU 小样本可用 1）")
    p_train.add_argument("--resolution", type=int, default=None, help="输入分辨率（默认按模型变体）")
    p_train.add_argument("--class-names", default="Hardhat,Mask,NO-Hardhat,NO-Mask,NO-Safety Vest,Person,Safety Cone,Safety Vest,Machinery,Vehicle",
                         help="逗号分隔的类别顺序，默认与 PPE_CLASSES 一致")
    p_train.add_argument("--num-classes", type=int, default=None, help="类别数，默认等于 class-names 数量")
    p_train.add_argument("--device", default="cuda")
    p_train.add_argument("--num-workers", type=int, default=None)
    p_train.add_argument("--export", action="store_true", help="训练结束后导出 ONNX")
    p_train.set_defaults(func=cmd_train)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
