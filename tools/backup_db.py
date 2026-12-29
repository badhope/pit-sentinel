#!/usr/bin/env python3
"""SQLite 在线热备份：使用 sqlite3 backup API，可在服务运行时执行。"""
from __future__ import annotations

import argparse
import sqlite3
import time
from pathlib import Path


def backup(db_path: str, out_dir: str) -> Path:
    src = Path(db_path)
    if not src.exists():
        raise FileNotFoundError(f"数据库不存在：{src}")
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    dst = target_dir / f"pitsentinel-{time.strftime('%Y%m%d-%H%M%S')}.db"
    source = sqlite3.connect(str(src))
    target = sqlite3.connect(str(dst))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return dst


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="基坑哨兵 SQLite 在线备份")
    parser.add_argument("--db", default="pitsentinel.db", help="源数据库路径")
    parser.add_argument("--out-dir", default="backups", help="备份输出目录")
    args = parser.parse_args()
    path = backup(args.db, args.out_dir)
    print(f"backup ok: {path} ({path.stat().st_size} bytes)")
