#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Apache-2.0 OpenMMLab RTMPose Body7 COCO-17 + YOLOX human detector (Tau-J/RTMPose mirror)
# 模型权重不提交进仓库，仅下载到 models/ 供 PITSENTINEL_POSE_BACKEND=rtmpose 使用。
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
curl -L --fail -o "$tmp/pose.zip" \
  "https://huggingface.co/Tau-J/RTMPose/resolve/main/rtmposev1/onnx_sdk/rtmpose-m_simcc-body7_pt-body7_420e-256x192-e48f03d0_20230504.zip"
curl -L --fail -o "$tmp/det.zip" \
  "https://huggingface.co/Tau-J/RTMPose/resolve/main/rtmposev1/onnx_sdk/yolox_m_8xb8-300e_humanart-c2c7a14a.zip"
unzip -p "$tmp/pose.zip" '*/end2end.onnx' > rtmpose_m_body7.onnx
unzip -p "$tmp/det.zip" '*/end2end.onnx' > yolox_m_humanart.onnx
ls -lh rtmpose_m_body7.onnx yolox_m_humanart.onnx
