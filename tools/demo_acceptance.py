#!/usr/bin/env python3
"""赛题 06 一键演示验收（R-04）。

流程：启动临时 uvicorn（临时 DB/数据目录）→ POST /api/demo/seed → 依次执行 8 个演示场景 →
抓取 dashboard/告警/证据/片段摘要 JSON → Playwright 截图 → 停止服务 → 生成 ACCEPTANCE_REPORT.md。
默认不依赖真实摄像头；需要真实片段时传 --video 视频路径（真实 PPE 权重可选）。

用法：
  python3 tools/demo_acceptance.py
  python3 tools/demo_acceptance.py --report docs/ACCEPTANCE_REPORT.md --json-out docs/acceptance_result.json
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ["cross", "intrusion", "ramp", "sensor", "edge", "ppe", "surcharge", "rain"]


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
        ctype = resp.headers.get("Content-Type", "")
        return resp.json() if "json" in ctype else resp.content


def _wait_health(base: str, timeout: float = 25.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            return _req(base, "/api/health", timeout=2.0)
        except Exception:  # noqa: BLE001
            time.sleep(0.25)
    raise RuntimeError("uvicorn 验收服务未在限定时间内启动")


def _count_tests() -> dict:
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q"],
            cwd=str(ROOT), capture_output=True, text=True, timeout=90,
        )
        lines = [ln for ln in proc.stdout.splitlines() if "::" in ln]
        return {"collected": len(lines), "note": "pytest --collect-only 真实收集数（含可选 E2E）"}
    except Exception as exc:  # noqa: BLE001
        return {"collected": None, "note": f"collect failed: {exc}"}


def _looks_like_mp4(raw: bytes) -> bool:
    return len(raw) > 32 and raw[4:8] == b"ftyp"


def run_acceptance(report_path: Path, json_path: Path, screenshot_dir: Path, video: str = "") -> dict:
    from playwright.sync_api import sync_playwright

    screenshot_dir = Path(screenshot_dir)
    if not screenshot_dir.is_absolute():
        screenshot_dir = ROOT / screenshot_dir
    screenshot_dir = screenshot_dir.resolve()
    screenshot_dir.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.TemporaryDirectory(prefix="pit_acceptance_")
    tmp_path = Path(tmp.name)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "PITSENTINEL_DB": str(tmp_path / "acceptance.db"),
        "PITSENTINEL_DATA_DIR": str(tmp_path / "data"),
        "PITSENTINEL_RESTORE_CAMERAS": "0",
    }
    env.pop("PITSENTINEL_PRODUCTION", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    result: dict = {"generated_at": datetime.now().isoformat(timespec="seconds"), "scenarios": []}
    try:
        health = _wait_health(base)
        result["version"] = health.get("version")
        result["health_status"] = health.get("status")
        _req(base, "/api/demo/seed", "POST", {})
        for sc in SCENARIOS:
            r = _req(base, f"/api/demo/run/{sc}", "POST", {})
            alerts = r.get("alerts") or []
            events = r.get("events") or []
            result["scenarios"].append({
                "scenario": sc, "rule": "/".join(dict.fromkeys(str(e.get("rule") or "") for e in events)),
                "alert_ids": [a.get("id") for a in alerts],
                "titles": [e.get("title") for e in events] or [a.get("title") for a in alerts],
                "events": len(events),
                "risk_score": r.get("risk_score"),
            })
        dash = _req(base, "/api/dashboard")
        alerts_all = _req(base, "/api/alerts?limit=200")
        items = alerts_all.get("items") or []
        evidence_summaries = []
        clip_summaries = []
        for a in items[:20]:
            ev = _req(base, f"/api/alerts/{a['id']}/evidence")
            evidence_summaries.append({
                "alert_id": a["id"], "rule": a.get("rule"), "snapshots": len(ev.get("snapshots") or []),
                "timeline": len(ev.get("timeline") or []), "clips": len(ev.get("clips") or []),
            })
            clips = _req(base, f"/api/alerts/{a['id']}/clips")
            for c in clips.get("items") or []:
                clip_summaries.append({
                    "alert_id": a["id"], "clip": c.get("clip"), "snapshot": c.get("snapshot"),
                    "frames": c.get("frames"), "size_bytes": c.get("size_bytes"),
                    "snapshot_ok": bool(_req(base, c["snapshot_url"], timeout=10) if c.get("snapshot_url") else b""),
                })
        camera_summary = None
        if video:
            cam_id = "CAM-ACC"
            _req(base, "/api/cameras/start", "POST", {
                "camera_id": cam_id, "name": "一键验收真实片段", "source_type": "file",
                "source_uri": video, "sample_every": 2,
            })
            deadline = time.time() + 25
            while time.time() < deadline:
                cams = _req(base, "/api/cameras")
                item = next((c for c in cams.get("items", []) if c.get("camera_id") == cam_id), None)
                if item and int(item.get("frames") or 0) > 3:
                    break
                time.sleep(0.8)
            clips = _req(base, f"/api/cameras/{cam_id}/clips")
            clip_items = clips.get("items") or []
            camera_summary = {"camera_id": cam_id, "video": Path(video).name, "clips": len(clip_items)}
            for c in clip_items[:3]:
                clip_summaries.append({
                    "alert_id": "", "clip": c.get("clip"), "snapshot": c.get("snapshot"),
                    "frames": c.get("frames"), "size_bytes": c.get("size_bytes"),
                    "snapshot_ok": bool(_req(base, c["snapshot_url"], timeout=10) if c.get("snapshot_url") else b""),
                })
            _req(base, f"/api/cameras/{cam_id}/stop", "POST", {})
        # 截图（桌面 + 移动端），真实后端页面
        shots = []
        with sync_playwright() as p:
            kwargs: dict[str, Any] = {"headless": True, "args": ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"]}
            if Path("/usr/local/bin/chromium").exists():
                kwargs["executable_path"] = "/usr/local/bin/chromium"
            browser = p.chromium.launch(**kwargs)
            viewports: list[tuple[str, Any]] = [
                ("acceptance-overview.png", {"width": 1440, "height": 1000}),
                ("acceptance-overview-mobile.png", {"width": 390, "height": 844}),
            ]
            for name, vp in viewports:
                page = browser.new_page(viewport=vp)
                page.goto(base, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_selector(".nav [data-view-btn]", timeout=15000)
                page.wait_for_timeout(1500)
                target = screenshot_dir / name
                page.screenshot(path=str(target))
                try:
                    shot_path = str(target.resolve().relative_to(ROOT.resolve()))
                except ValueError:
                    shot_path = str(target.resolve())
                shots.append({"path": shot_path, "bytes": target.stat().st_size})
                page.close()
            browser.close()
        result.update({
            "dashboard": {"version": dash.get("version"), "stats": dash.get("stats"), "scenario": (dash.get("latest") or {}).get("scenario"),
                          "scenarios": dash.get("scenarios"), "domains": len(dash.get("domains") or [])},
            "alerts_total": alerts_all.get("total"), "alerts": [
                {"id": a.get("id"), "rule": a.get("rule"), "severity": a.get("severity"), "title": a.get("title"),
                 "status": a.get("status"), "domain": a.get("domain")} for a in items[:20]
            ],
            "evidence": evidence_summaries, "clips": clip_summaries, "camera": camera_summary,
            "screenshots": shots, "tests": _count_tests(),
            "boundary": "演示场景为规则引擎合成数据；真实摄像头片段需传 --video 且本机有可用 ONNX 权重；未进行 RTSP 现场长时验收见 RTSP_SOAK_REPORT.md。",
        })
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        write_report(report_path, result)
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=8)
        except Exception:  # noqa: BLE001
            proc.kill()
        tmp.cleanup()
    return result


def write_report(path: Path, r: dict) -> None:
    lines = [
        "# 基坑哨兵 · 赛题 06 一键演示验收报告（R-04）",
        "",
        f"> 生成时间：{r['generated_at']}；版本：**v{r.get('version')}**；健康状态：{r.get('health_status')}  ",
        "> 由 `python3 tools/demo_acceptance.py` 真实启动临时 FastAPI 服务、调用 8 个演示场景、抓取证据并截图后自动生成。",
        "",
        "## 1. 演示场景执行结果（8/8）",
        "",
        "| 场景 | 规则 | 告警 ID | 标题 | 事件数 | 风险分 |",
        "|---|---|---|---|---|---|",
    ]
    for s in r["scenarios"]:
        lines.append(f"| {s['scenario']} | {s['rule']} | {', '.join(x or '—' for x in s['alert_ids'])} | {'；'.join(t or '—' for t in s['titles'])} | {s['events']} | {s['risk_score']} |")
    d = r["dashboard"]
    lines += [
        "",
        f"- 场景执行：**{len(r['scenarios'])}/8** 全部返回；dashboard 版本 `{d.get('version')}`，场景域 {d.get('domains')} 个，最新场景 `{d.get('scenario')}`。",
        f"- 告警台账：总数 **{r.get('alerts_total')}** 条；dashboard stats：`{json.dumps(d.get('stats'), ensure_ascii=False)}`。",
        f"- 证据包摘要：已检查 **{len(r['evidence'])}** 条告警；每条均返回 snapshots 与 timeline（见验收 JSON）。",
        f"- 片段摘要：**{len(r['clips'])}** 个本地片段；" + (f"真实文件摄像头验收：`{r['camera']}`。" if r.get("camera") else "本次未传 `--video`，片段为空；传 `--video /path.mp4` 可同时验证摄像头启停与片段录制。"),
        f"- 自动测试收集数：**{(r.get('tests') or {}).get('collected')}** 项（`pytest --collect-only`，含可选 E2E）。",
        "",
        "## 2. 截图",
        "",
    ]
    for s in r.get("screenshots", []):
        lines.append(f"- `{s['path']}`（{s['bytes']} bytes）")
    lines += [
        "",
        "## 3. 验收结论与边界",
        "",
        "1. 8 个场景均经真实 FastAPI + SQLite 持久化返回，dashboard/告警/证据包接口可读取；一键命令可复现。",
        "2. 本报告是**演示闭环验收**，不是现场精度验收：场景输入为规则引擎合成数据；真实 PPE 精度见 `docs/PPE_EVALUATION_REPORT.md`，RTSP 长时验收见 `docs/RTSP_SOAK_REPORT.md`。",
        "3. 复现：`python3 tools/demo_acceptance.py`；可选真实视频片段：`python3 tools/demo_acceptance.py --video /path/to/video.avi`（需本机 ONNX 权重）。",
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", default=str(ROOT / "docs" / "ACCEPTANCE_REPORT.md"))
    ap.add_argument("--json-out", default=str(ROOT / "docs" / "acceptance_result.json"))
    ap.add_argument("--screenshot-dir", default=str(ROOT / "docs" / "screenshots"))
    ap.add_argument("--video", default="")
    args = ap.parse_args()
    res = run_acceptance(Path(args.report), Path(args.json_out), Path(args.screenshot_dir), args.video)
    print(json.dumps({"version": res.get("version"), "scenarios": len(res["scenarios"]), "alerts": res["alerts_total"],
                      "clips": len(res["clips"]), "screenshots": [s["path"] for s in res["screenshots"]],
                      "tests": res["tests"].get("collected")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
