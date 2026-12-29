#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
curl -L --fail -o yolox_s.onnx \
  "https://github.com/opencv/opencv_zoo/raw/main/models/object_detection_yolox/object_detection_yolox_2022nov.onnx"
ls -lh yolox_s.onnx
