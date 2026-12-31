#!/usr/bin/env python3
"""Run the edge pipeline on a video source and optionally POST frames to the API."""
from __future__ import annotations

import argparse
import json
import sys
from contextlib import nullcontext
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pitsentinel.calibration import HomographyCalibration
from pitsentinel.detector import build_detector
from pitsentinel.edge_pipeline import EdgePipeline


def load_calibration(path: str | None) -> HomographyCalibration | None:
    if not path:
        return None
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return HomographyCalibration.from_points(data["image_points"], data["world_points"])


def main() -> None:
    p = argparse.ArgumentParser(description="基坑哨兵 edge pipeline runner")
    p.add_argument("source", help="Video path or RTSP URL (or 0 for local webcam)")
    p.add_argument("--model", default="models/yolox_s.onnx")
    p.add_argument("--excavator-model", default="models/excavator_rfdetr_nano.onnx")
    p.add_argument("--calibration", help="JSON with image_points and world_points")
    p.add_argument("--camera-id", default="CAM-01")
    p.add_argument("--sample-every", type=int, default=5)
    p.add_argument("--max-frames", type=int, default=None)
    p.add_argument("--conf", type=float, default=0.35)
    p.add_argument("--obj", type=float, default=0.45)
    p.add_argument("--api-url", default=None, help="Base URL, e.g. http://127.0.0.1:8000")
    p.add_argument("--out", default=None, help="Optional JSONL output path")
    args = p.parse_args()

    if args.source.isdigit():
        source: str | int = int(args.source)
    else:
        source = args.source
    detector = build_detector(args.model, args.excavator_model, conf_threshold=args.conf, obj_threshold=args.obj)
    pipe = EdgePipeline(
        detector=detector,
        calibrator=load_calibration(args.calibration),
        camera_id=args.camera_id,
    )
    processed = 0
    out_ctx = open(args.out, "w", encoding="utf-8") if args.out else nullcontext()
    with out_ctx as out_f:
        for result in pipe.process_video(source, args.sample_every, args.max_frames):
            processed += 1
            if out_f:
                out_f.write(json.dumps(result, ensure_ascii=False) + "\n")
            if args.api_url:
                pipe.post_result(result, args.api_url)
            print(
                f"[{processed}] risk={result['risk_score']} {result['risk_level']} "
                f"events={[e['rule'] for e in result['events']]} "
                f"detections={len(result['detections'])}"
            )
    print(f"processed frames: {processed}")


if __name__ == "__main__":
    main()
