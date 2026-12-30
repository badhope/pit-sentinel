"""R-30 真实 RTSP 链路代码侧探测：调用本机 ffprobe 验证流可读与编码参数。

仅做流探测，不替代摄像头现场长时间稳定性验收与 GB/T 28181 网关联调。
"""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any


def ffprobe_available() -> bool:
    return bool(shutil.which("ffprobe"))


def probe_rtsp(uri: str, timeout: float = 8.0) -> dict[str, Any]:
    if not (str(uri).startswith("rtsp://") or str(uri).startswith("rtsps://")):
        return {"ok": False, "error": "invalid_rtsp_uri", "ffprobe_available": ffprobe_available()}
    exe = shutil.which("ffprobe")
    if not exe:
        return {"ok": False, "error": "ffprobe_not_installed", "ffprobe_available": False}
    timeout = max(1.0, float(timeout))
    cmd = [
        exe, "-v", "error", "-rtsp_transport", "tcp",
        "-show_entries", "stream=index,codec_type,codec_name,width,height,avg_frame_rate",
        "-of", "json", "-timeout", str(int(timeout * 1_000_000)), str(uri),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 3.0, check=False)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "ffprobe_timeout", "ffprobe_available": True}
    except OSError as exc:
        return {"ok": False, "error": f"ffprobe_spawn_failed:{type(exc).__name__}", "ffprobe_available": True}
    if proc.returncode != 0:
        err = (proc.stderr or "").strip().splitlines()
        return {"ok": False, "error": "rtsp_probe_failed", "detail": (err[-1] if err else "")[:240], "ffprobe_available": True}
    try:
        data = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": "ffprobe_bad_json", "ffprobe_available": True}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "ok": bool(video), "ffprobe_available": True, "streams": len(streams),
        "video": video or None, "audio": audio or None,
        "error": "" if video else "no_video_stream",
    }
