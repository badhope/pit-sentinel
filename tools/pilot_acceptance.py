#!/usr/bin/env python3
"""R-23 现场试点数据接收与验收工具。

用法：
    python3 tools/pilot_acceptance.py --pilot-dir samples/pilot --out-dir /tmp/pilot-report

输入目录约定（pilot.json 为清单）：
    pilot.json     项目信息、IFC 文件、监测 CSV、国标通道 JSON 的相对路径
    *.ifc          IFC2X3/IFC4 STEP 文本
    *.csv          监测读数：timestamp,sensor_id,kind,value,unit,threshold,quality
    *.json         GB/T 28181 通道数组（channel_id/device_id/name/gateway_host/gateway_port/transport）

输出：FIELD_PILOT_REPORT.md + FIELD_PILOT_REPORT.json，逐项给出通过/失败与数据边界。
本工具只验证“数据可接入、可解析、可入库、可统计”，不替代有资质单位出具的正式检测/监测报告。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pitsentinel.bim import build_bim_ledger  # noqa: E402
from pitsentinel.ifc_bim import parse_ifc_text  # noqa: E402
from pitsentinel.store import AlertStore  # noqa: E402


def _parse_ts(raw: Any) -> float:
    s = str(raw or "").strip()
    if not s:
        raise ValueError("timestamp 为空")
    try:
        return float(s)
    except ValueError:
        pass
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def _load_sensors_csv(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"timestamp", "sensor_id", "kind", "value", "unit"}
        missing = required - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"监测 CSV 缺少列：{', '.join(sorted(missing))}")
        for idx, row in enumerate(reader, start=2):
            try:
                sid = str(row.get("sensor_id") or "").strip()
                if not sid:
                    raise ValueError("sensor_id 为空")
                ts = _parse_ts(row.get("timestamp"))
                value = float(str(row.get("value")).strip())
                threshold_raw = str(row.get("threshold") or "").strip()
                threshold = float(threshold_raw) if threshold_raw else None
                item = {
                    "sensor_id": sid, "kind": str(row.get("kind") or "").strip() or "unknown",
                    "value": value, "unit": str(row.get("unit") or "").strip(),
                    "threshold": threshold, "timestamp": ts, "quality": str(row.get("quality") or "good").strip() or "good",
                }
                accepted.append(item)
            except Exception as exc:  # noqa: BLE001
                rejected.append({"row": idx, "error": str(exc), "raw": row})
    return accepted, rejected


def _load_channels(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("channels") or []
    if not isinstance(data, list):
        raise ValueError("通道 JSON 须为数组或 {channels: []}")
    return [dict(x) for x in data if isinstance(x, dict)]


def run_pilot(pilot_dir: str | Path, out_dir: str | Path | None = None, db_path: str | Path | None = None) -> dict[str, Any]:
    pdir = Path(pilot_dir)
    manifest_path = pdir / "pilot.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"缺少试点清单：{manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    project = manifest.get("project") or {}
    project_id = str(project.get("id") or "pilot").strip()
    checks: list[dict[str, Any]] = []
    result: dict[str, Any] = {
        "generated_at": time.time(), "pilot_dir": str(pdir), "project_id": project_id,
        "manifest_notes": str(manifest.get("notes") or ""), "checks": checks,
        "boundary": "现场试点数据接入演练：验证可解析、可入库、可统计；不替代有资质单位出具的正式报告，也不代表真实工地安全结论。",
    }

    def add(name: str, ok: bool, detail: str) -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    tmp_db: tempfile.TemporaryDirectory[str] | None = None
    if db_path is None:
        tmp_db = tempfile.TemporaryDirectory(prefix="pitsentinel-pilot-")
        db_path = Path(tmp_db.name) / "pilot.db"
    try:
        store = AlertStore(Path(db_path))
        item = store.upsert_project(project_id, str(project.get("name") or project_id), code=str(project.get("code") or ""),
                                    location=str(project.get("location") or ""), owner=str(project.get("owner") or ""),
                                    status="active", meta={"source": "pilot_acceptance"})
        add("project", True, f"项目 {item['id']}（{item['name']}）已登记")

        ifc_rel = manifest.get("ifc_file")
        if ifc_rel:
            ifc_path = pdir / str(ifc_rel)
            try:
                parsed = parse_ifc_text(ifc_path.read_text(encoding="utf-8"))
                info = store.save_ifc_import(parsed, filename=ifc_path.name, project_id=project_id)
                add("ifc", True, f"解析 {parsed['entity_count']} 个实体，导入 {info['component_count']} 个构件，schema {parsed['schema']}")
                result["ifc"] = {"file": ifc_path.name, "schema": parsed["schema"], "entity_count": parsed["entity_count"],
                                 "component_count": info["component_count"], "project_name": parsed["project_name"]}
            except Exception as exc:  # noqa: BLE001
                add("ifc", False, f"IFC 解析失败：{exc}")
        else:
            add("ifc", False, "清单未提供 ifc_file")

        sensors_rel = manifest.get("sensors_csv")
        if sensors_rel:
            try:
                rows, rejected = _load_sensors_csv(pdir / str(sensors_rel))
                written = store.record_sensor_readings("PILOT", time.time(), rows, domain="deep_pit",
                                                       site_id=project_id, project_id=project_id) if rows else 0
                add("sensors", bool(rows) and not rejected,
                    f"接收 {written} 条，拒绝 {len(rejected)} 条" + (f"；首条错误：{rejected[0]['error']}" if rejected else ""))
                result["sensors"] = {"file": str(sensors_rel), "accepted": written, "rejected": len(rejected),
                                     "rejected_detail": rejected[:10]}
            except Exception as exc:  # noqa: BLE001
                add("sensors", False, f"监测 CSV 失败：{exc}")
        else:
            add("sensors", False, "清单未提供 sensors_csv")

        channels_rel = manifest.get("channels_file")
        if channels_rel:
            try:
                channels = _load_channels(pdir / str(channels_rel))
                ok_n = 0
                bad: list[str] = []
                for ch in channels:
                    try:
                        store.upsert_gb28181_channel(
                            str(ch.get("channel_id") or ""), str(ch.get("device_id") or ""), name=str(ch.get("name") or ""),
                            project_id=str(ch.get("project_id") or project_id), parent_id=str(ch.get("parent_id") or ""),
                            gateway_host=str(ch.get("gateway_host") or ""), gateway_port=int(ch.get("gateway_port") or 5060),
                            transport=str(ch.get("transport") or "UDP"), enabled=bool(ch.get("enabled", True)),
                        )
                        ok_n += 1
                    except Exception as exc:  # noqa: BLE001
                        bad.append(f"{ch.get('channel_id')}: {exc}")
                add("gb28181", ok_n > 0 and not bad, f"登记 {ok_n} 路，拒绝 {len(bad)} 路" + (f"；{bad[0]}" if bad else ""))
                result["gb28181"] = {"accepted": ok_n, "rejected": len(bad), "rejected_detail": bad[:10]}
            except Exception as exc:  # noqa: BLE001
                add("gb28181", False, f"通道 JSON 失败：{exc}")
        else:
            add("gb28181", False, "清单未提供 channels_file")

        overview = store.sensor_overview(hours=24 * 365 * 20, project_id=project_id)
        ledger = build_bim_ledger(store, project_id=project_id)
        summary = store.project_summary(project_id)
        add("ledger", ledger["summary"]["total"] > 0, f"BIM 台账 {ledger['summary']['total']} 个构件，来源 {ledger.get('source')}")
        add("sensors_query", len(overview) > 0, f"按项目可查询到 {len(overview)} 个测点")
        result["summary"] = summary
        result["sensor_points"] = [x.get("sensor_id") for x in overview]
        result["status"] = "passed" if all(c["ok"] for c in checks) else "failed"
    finally:
        if tmp_db is not None:
            try:
                store.conn.close()  # type: ignore[possibly-undefined]
            except Exception:  # noqa: BLE001
                pass
            tmp_db.cleanup()

    if out_dir is not None:
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        (od / "FIELD_PILOT_REPORT.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        lines = [
            "# 基坑哨兵 · 现场试点数据验收报告", "",
            f"- 生成时间：{datetime.fromtimestamp(result['generated_at']).isoformat(timespec='seconds')}",
            f"- 项目：{project_id}（{project.get('name') or project_id}）",
            f"- 输入目录：`{pdir}`",
            f"- 总体结论：**{'通过' if result['status'] == 'passed' else '未通过'}**", "",
            "> 边界：" + result["boundary"], "", "## 检查项", "",
            "| 检查项 | 结果 | 说明 |", "|---|---|---|",
        ]
        for c in checks:
            lines.append(f"| {c['name']} | {'通过' if c['ok'] else '失败'} | {c['detail']} |")
        lines += ["", "## 项目态势汇总", "", "```json", json.dumps(result.get("summary") or {}, ensure_ascii=False, indent=2), "```", ""]
        if result.get("manifest_notes"):
            lines += ["## 数据说明", "", result["manifest_notes"], ""]
        (od / "FIELD_PILOT_REPORT.md").write_text("\n".join(lines), encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="基坑哨兵现场试点数据验收")
    ap.add_argument("--pilot-dir", default=str(ROOT / "samples" / "pilot"))
    ap.add_argument("--out-dir", default=str(ROOT / "docs"))
    ap.add_argument("--db", default="")
    args = ap.parse_args()
    try:
        result = run_pilot(args.pilot_dir, out_dir=args.out_dir, db_path=args.db or None)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc}")
        return 2
    print(json.dumps({"status": result["status"], "checks": result["checks"]}, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())