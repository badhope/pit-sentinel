#!/usr/bin/env python3
"""按保留策略清理 Ops 历史数据（默认 dry-run，只统计不删除）。

用法：
    python3 tools/retention_cleanup.py --db data/pitsentinel.db --days-alerts 90 --days-sensors 180 --days-audit 365 --days-evidence 90
    python3 tools/retention_cleanup.py --db data/pitsentinel.db --apply
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pitsentinel.store import AlertStore  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="基坑哨兵历史数据保留清理")
    ap.add_argument("--db", default=str(ROOT / "pitsentinel.db"))
    ap.add_argument("--days-alerts", type=int, default=90)
    ap.add_argument("--days-sensors", type=int, default=180)
    ap.add_argument("--days-audit", type=int, default=365)
    ap.add_argument("--days-evidence", type=int, default=90)
    ap.add_argument("--apply", action="store_true", help="真正执行删除；缺省仅 dry-run 统计")
    args = ap.parse_args()
    store = AlertStore(Path(args.db))
    result = store.cleanup_retention(days_alerts=args.days_alerts, days_sensors=args.days_sensors,
                                     days_audit=args.days_audit, days_evidence=args.days_evidence,
                                     dry_run=not args.apply)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
