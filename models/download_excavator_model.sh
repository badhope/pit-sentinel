#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
curl -L --fail -o excavator_rfdetr_nano.onnx \
  "https://huggingface.co/Kvs2026/strata-excavator-detector/resolve/main/model.onnx"
ls -lh excavator_rfdetr_nano.onnx
