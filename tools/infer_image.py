#!/usr/bin/env python3
"""Run the baseline YOLOX detector on one image and optionally draw boxes."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2
import numpy as np
import supervision as sv

from pitsentinel.detector import build_detector, read_image


def main() -> None:
    parser = argparse.ArgumentParser(description="YOLOX baseline inference for 基坑哨兵 edge module")
    parser.add_argument("image", help="Input image path")
    parser.add_argument("--model", default="models/yolox_s.onnx")
    parser.add_argument("--excavator-model", default="models/excavator_rfdetr_nano.onnx")
    parser.add_argument("--conf", type=float, default=0.35)
    parser.add_argument("--obj", type=float, default=0.45)
    parser.add_argument("--out", help="Optional annotated output image path")
    args = parser.parse_args()

    image = read_image(args.image)
    detector = build_detector(args.model, args.excavator_model, conf_threshold=args.conf, obj_threshold=args.obj)
    detections = detector.infer(image)
    payload = [d.to_schema_dict() for d in detections]
    print(json.dumps({"image": args.image, "detections": payload}, ensure_ascii=False, indent=2))

    if args.out:
        canvas = image.copy()
        if detections:
            class_names = sorted({d.label for d in detections})
            class_to_id = {name: i for i, name in enumerate(class_names)}
            sv_det = sv.Detections(
                xyxy=np.asarray([d.bbox for d in detections], dtype=float),
                confidence=np.asarray([d.confidence for d in detections], dtype=float),
                class_id=np.asarray([class_to_id[d.label] for d in detections], dtype=np.int64),
            )
            labels = [f"{d.label} {d.confidence:.2f}" for d in detections]
            annotator = sv.BoxAnnotator()
            labeler = sv.LabelAnnotator()
            canvas = annotator.annotate(scene=canvas, detections=sv_det)
            canvas = labeler.annotate(scene=canvas, detections=sv_det, labels=labels)
        cv2.imwrite(args.out, canvas)
        print(f"annotated image saved: {args.out}")


if __name__ == "__main__":
    main()
