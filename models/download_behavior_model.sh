#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# 1) Apache-2.0 Fire-Detection-Engine ViT fire/smoke classifier (ONNX int8, ~87MB)
#    https://huggingface.co/prithivMLmods/Fire-Detection-Engine-ONNX
curl -L --fail -o fire_detection_engine.onnx \
  "https://huggingface.co/prithivMLmods/Fire-Detection-Engine-ONNX/resolve/main/onnx/model_quantized.onnx"
# 2) Apache-2.0 smoking YOLO26s weights -> ONNX export (requires optional training deps:
#    pip install torch --index-url https://download.pytorch.org/whl/cpu && pip install ultralytics onnx)
#    Weights: https://huggingface.co/basant18/Smoking-detection-YOLO26s
if python3 -c 'import ultralytics, onnx' >/dev/null 2>&1; then
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  curl -L --fail -o "$tmp/best.pt" \
    "https://huggingface.co/basant18/Smoking-detection-YOLO26s/resolve/main/weights/best.pt"
  python3 - "$tmp/best.pt" <<'PY'
import sys
from ultralytics import YOLO
YOLO(sys.argv[1]).export(format="onnx", imgsz=640, opset=12, simplify=False)
PY
  cp "$tmp/best.onnx" smoking_yolov26s.onnx
else
  echo "skip smoking ONNX export: 未安装 ultralytics/onnx（仅需导出时安装；运行时只依赖 onnxruntime）" >&2
fi
ls -lh fire_detection_engine.onnx smoking_yolov26s.onnx 2>/dev/null || true
