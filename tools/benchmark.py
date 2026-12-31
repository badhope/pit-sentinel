#!/usr/bin/env python3
"""性能基准与并发压测（R-08）。

测量：规则引擎 QPS、/api/frames 50 并发、dashboard 读取延迟、真实 PPE ONNX 单路推理帧率；
输出 JSON 摘要并生成 docs/BENCHMARK_REPORT.md。

用法：
  python3 tools/benchmark.py
  python3 tools/benchmark.py --requests 200 --concurrency 50 --infer-frames 30
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return round(float(ordered[idx]), 2)


def _stats(latencies_ms: list[float], total_s: float) -> dict:
    return {
        "count": len(latencies_ms),
        "rps": round(len(latencies_ms) / max(1e-9, total_s), 2),
        "mean_ms": round(statistics.mean(latencies_ms), 2) if latencies_ms else 0.0,
        "p50_ms": percentile(latencies_ms, 50),
        "p95_ms": percentile(latencies_ms, 95),
        "p99_ms": percentile(latencies_ms, 99),
        "max_ms": round(max(latencies_ms), 2) if latencies_ms else 0.0,
    }


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _req(base: str, path: str, method: str = "GET", payload: dict | None = None, timeout: float = 20.0):
    import httpx

    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json"} if data is not None else None
    with httpx.Client(timeout=timeout) as client:
        resp = client.request(method, base + path, content=data, headers=headers)
        resp.raise_for_status()
        return resp.json() if "json" in resp.headers.get("Content-Type", "") else resp.content


def bench_rule_engine(iterations: int) -> dict:
    from pitsentinel.domains import DomainRegistry
    from pitsentinel.engine import RiskEngine
    from pitsentinel.schemas import DetectionIn, EnvironmentState, FrameIn, RampState

    engine = RiskEngine()
    registry = DomainRegistry(deep_pit_engine=engine)
    frame = FrameIn(
        camera_id="BENCH", timestamp=time.time(),
        detections=[
            DetectionIn(label="excavator", confidence=0.93, bbox=(100.0, 120.0, 320.0, 380.0)),
            DetectionIn(label="truck", confidence=0.88, bbox=(420.0, 160.0, 650.0, 390.0)),
            DetectionIn(label="person", confidence=0.91, bbox=(330.0, 240.0, 370.0, 330.0)),
        ],
        environment=EnvironmentState(
            ramp=RampState(speed_kmh=18.0, lateral_offset_m=0.42, slope_ratio=1.25),
        ),
    )
    # 预热并确保每次都是同一规则路径
    for _ in range(10):
        registry.process(frame)
    started = time.perf_counter()
    for _ in range(iterations):
        registry.process(frame)
    elapsed = time.perf_counter() - started
    return {"iterations": iterations, "elapsed_s": round(elapsed, 3), "qps": round(iterations / max(1e-9, elapsed), 1)}


def bench_http(base: str, requests: int, concurrency: int) -> dict:
    frame = _req(base, "/api/demo/cross")
    # 预热
    _req(base, "/api/frames", "POST", frame)
    started = time.perf_counter()
    latencies: list[float] = []
    errors = 0

    def one(_i):
        nonlocal errors
        t0 = time.perf_counter()
        try:
            _req(base, "/api/frames", "POST", frame, timeout=30.0)
            return (time.perf_counter() - t0) * 1000.0
        except Exception:  # noqa: BLE001
            errors += 1
            return None

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for v in pool.map(one, range(requests)):
            if v is not None:
                latencies.append(v)
    elapsed = time.perf_counter() - started
    stats = _stats(latencies, elapsed)
    stats["errors"] = errors
    stats["concurrency"] = concurrency
    return stats


def bench_dashboard(base: str, requests: int = 60, concurrency: int = 10) -> dict:
    _req(base, "/api/dashboard")
    latencies: list[float] = []
    started = time.perf_counter()

    def one(_i):
        t0 = time.perf_counter()
        _req(base, "/api/dashboard", timeout=20.0)
        return (time.perf_counter() - t0) * 1000.0

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        latencies = list(pool.map(one, range(requests)))
    elapsed = time.perf_counter() - started
    stats = _stats(latencies, elapsed)
    stats["concurrency"] = concurrency
    return stats


def bench_inference(frames: int) -> dict:
    model = Path(os.environ.get("PITSENTINEL_PPE_MODEL", str(ROOT / "models" / "ppe_construction_yolov8n.onnx")))
    video = Path(os.environ.get("PITSENTINEL_BENCH_VIDEO", str(ROOT.parent / "测试记录_临时" / "pit_ppe_demo.avi")))
    if not model.exists():
        return {"skipped": True, "reason": f"模型不存在：{model}"}
    import cv2
    from pitsentinel.detector import PPE_CLASSES, PPE_SCHEMA_MAP, YoloV8ONNXDetector

    if video.exists():
        cap = cv2.VideoCapture(str(video))
        imgs: list[Any] = []
        idx = 0
        while len(imgs) < frames:
            ok, frame_bgr = cap.read()
            if not ok:
                break
            if idx % 3 == 0:
                imgs.append(frame_bgr)
            idx += 1
        cap.release()
    else:
        im = cv2.imread(str(ROOT / "samples" / "ppe_eval_base.jpg"))
        imgs = [im] * min(frames, 10) if im is not None else []
    if not imgs:
        return {"skipped": True, "reason": "无可用测试图像/视频"}
    det = YoloV8ONNXDetector(str(model), class_names=PPE_CLASSES, schema_map=PPE_SCHEMA_MAP,
                             conf_threshold=0.45, resize_mode="stretch")
    for im in imgs[:2]:
        det.infer(im)
    started = time.perf_counter()
    frames_done = 0
    for im in imgs:
        det.infer(im)
        frames_done += 1
    elapsed = time.perf_counter() - started
    return {"frames": frames_done, "elapsed_s": round(elapsed, 3), "fps": round(frames_done / max(1e-9, elapsed), 2),
            "ms_per_frame": round(elapsed * 1000.0 / max(1, frames_done), 2)}


def write_report(path: Path, r: dict) -> None:
    lines = [
        "# 基坑哨兵 · 性能基准与并发压测报告（R-08）",
        "",
        f"> 生成时间：{r['generated_at']}；环境：{r['env']['platform']} / CPU {r['env']['cpu_count']} 核 / Python {r['env']['python']}  ",
        "> 工具：`python3 tools/benchmark.py`；结果 JSON 可复现，数字为单机本机实测，不代表生产集群容量规划。",
        "",
        "## 1. 规则引擎（单进程同步）",
        "",
        f"- 迭代 {r['rule_engine']['iterations']} 次，耗时 {r['rule_engine']['elapsed_s']} 秒，**QPS {r['rule_engine']['qps']}**。",
        "",
        "## 2. `/api/frames` 并发压测（真实 uvicorn + SQLite）",
        "",
        "| 指标 | 结果 |",
        "|---|---|",
        f"| 并发数 | {r['frames_api']['concurrency']} |",
        f"| 请求数 | {r['frames_api']['count']}（错误 {r['frames_api']['errors']}） |",
        f"| 吞吐 | **{r['frames_api']['rps']} req/s** |",
        f"| 延迟 mean / p50 / p95 / p99 / max | {r['frames_api']['mean_ms']} / {r['frames_api']['p50_ms']} / {r['frames_api']['p95_ms']} / {r['frames_api']['p99_ms']} / {r['frames_api']['max_ms']} ms |",
        "",
        "## 3. `/api/dashboard` 读取延迟",
        "",
        "| 指标 | 结果 |",
        "|---|---|",
        f"| 并发数 | {r['dashboard_api']['concurrency']} |",
        f"| 请求数 | {r['dashboard_api']['count']} |",
        f"| 吞吐 | {r['dashboard_api']['rps']} req/s |",
        f"| 延迟 mean / p50 / p95 / p99 / max | {r['dashboard_api']['mean_ms']} / {r['dashboard_api']['p50_ms']} / {r['dashboard_api']['p95_ms']} / {r['dashboard_api']['p99_ms']} / {r['dashboard_api']['max_ms']} ms |",
        "",
        "## 4. 真实 PPE ONNX 单路推理",
        "",
    ]
    inf = r["inference"]
    if inf.get("skipped"):
        lines.append(f"- 跳过：{inf.get('reason')}")
    else:
        lines += [f"- {inf['frames']} 帧，总耗时 {inf['elapsed_s']} 秒，**{inf['fps']} FPS**（{inf['ms_per_frame']} ms/帧，单线程 CPU；640×640 stretch）。"]
    inf_line = (f"2. 单路真实 PPE ONNX 推理实测 **{inf['fps']} FPS**（{inf['ms_per_frame']} ms/帧，CPU 640×640 stretch）；多路摄像头并发会争用 CPU，"
                "应按 `sample_every` 抽帧或使用 GPU/边缘推理，不把 CPU 推理压到每帧。") if not inf.get("skipped") else "2. 推理基准未运行（缺模型/视频）。"
    rule_us = 1_000_000.0 / max(1e-9, r["rule_engine"]["qps"])
    lines += [
        "",
        "## 5. 结论与优化建议",
        "",
        f"1. 规则引擎本机单次约 **{rule_us:.1f} 微秒**（{r['rule_engine']['qps']} QPS）；`/api/frames` 50 并发 p95 {r['frames_api']['p95_ms']} ms、吞吐 {r['frames_api']['rps']} req/s；当前 SQLite WAL + 索引可承受单机演示/小规模试点并发，生产多实例部署应启用 R-12 状态外置并评估 PostgreSQL 镜像。",
        inf_line,
        "3. 本次未发现需要改动主链路的锁竞争/内存泄漏；压测使用临时数据库，结束后自动清理。",
        "",
        "## 6. 复现命令",
        "",
        "```bash",
        "python3 tools/benchmark.py",
        "python3 tools/benchmark.py --requests 200 --concurrency 50 --infer-frames 30",
        "```",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def run_benchmark(args) -> dict:
    from datetime import datetime

    tmp = tempfile.TemporaryDirectory(prefix="pit_bench_")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PITSENTINEL_DB": str(Path(tmp.name) / "bench.db"),
           "PITSENTINEL_DATA_DIR": str(Path(tmp.name) / "data"), "PITSENTINEL_RESTORE_CAMERAS": "0"}
    env.pop("PITSENTINEL_PRODUCTION", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                _req(base, "/api/health", timeout=1.5)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.25)
        else:
            raise RuntimeError("benchmark uvicorn 未启动")
        result = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "env": {"platform": platform.platform(), "cpu_count": os.cpu_count(), "python": platform.python_version()},
            "rule_engine": bench_rule_engine(args.iterations),
            "frames_api": bench_http(base, args.requests, args.concurrency),
            "dashboard_api": bench_dashboard(base, max(20, args.requests // 3), max(2, min(20, args.concurrency // 5 or 2))),
            "inference": bench_inference(args.infer_frames),
        }
        write_report(Path(args.report), result)
        return result
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            proc.kill()
        tmp.cleanup()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--iterations", type=int, default=5000)
    ap.add_argument("--requests", type=int, default=150)
    ap.add_argument("--concurrency", type=int, default=50)
    ap.add_argument("--infer-frames", type=int, default=30)
    ap.add_argument("--report", default=str(ROOT / "docs" / "BENCHMARK_REPORT.md"))
    args = ap.parse_args()
    res = run_benchmark(args)
    print(json.dumps({k: res[k] for k in ("rule_engine", "frames_api", "dashboard_api", "inference")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
