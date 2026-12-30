#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# CC-BY-4.0 Construction Site PPE Detector (YOLOv8n, 10 classes), mancalazure/construction-ppe-safety
curl -L --fail -o ppe_construction_yolov8n.onnx \
  "https://huggingface.co/mancalazure/construction-ppe-safety/resolve/main/best.onnx"
ls -lh ppe_construction_yolov8n.onnx
