#!/usr/bin/env python3
"""命令行探测 RTSP/RTSP 流：python3 tools/rtsp_probe.py rtsp://user:pass@host/stream [timeout]"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pitsentinel.rtsp import probe_rtsp  # noqa: E402


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法: tools/rtsp_probe.py <rtsp://...> [timeout_sec]")
    timeout = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    result = probe_rtsp(sys.argv[1], timeout=timeout)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result.get("ok") else 1)


if __name__ == "__main__":
    main()
