from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

ALLOWED_ACTIONS = {
    ("pending", "confirm"): "confirmed",
    ("confirmed", "start"): "in_progress",
    ("in_progress", "close"): "closed",
}
STATUS_LABELS = {
    "pending": "待确认",
    "confirmed": "已确认",
    "in_progress": "处置中",
    "closed": "已销项",
}


class AlertStore:
    """SQLite persistence for alert lifecycle and closure records."""

    def __init__(self, db_path: str | Path = "pitsentinel.db") -> None:
        self.path = str(db_path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS alerts (
                id TEXT PRIMARY KEY,
                dedupe_key TEXT NOT NULL,
                camera_id TEXT NOT NULL,
                rule TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                detail TEXT NOT NULL,
                suggestion TEXT NOT NULL,
                confidence REAL NOT NULL,
                evidence TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                domain TEXT NOT NULL DEFAULT 'deep_pit',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        # 兼容旧数据库：为既有 alerts 表补 domain 列
        cols = {row[1] for row in self.conn.execute("PRAGMA table_info(alerts)").fetchall()}
        if "domain" not in cols:
            self.conn.execute("ALTER TABLE alerts ADD COLUMN domain TEXT NOT NULL DEFAULT 'deep_pit'")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sensor_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                domain TEXT NOT NULL DEFAULT 'deep_pit',
                site_id TEXT NOT NULL DEFAULT 'default',
                camera_id TEXT NOT NULL DEFAULT '',
                sensor_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                value REAL NOT NULL,
                unit TEXT NOT NULL DEFAULT '',
                quality TEXT NOT NULL DEFAULT 'good',
                timestamp REAL NOT NULL,
                received_at REAL NOT NULL,
                payload TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_sensor_history ON sensor_readings(sensor_id, timestamp DESC);
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                actor TEXT NOT NULL DEFAULT 'system',
                action TEXT NOT NULL,
                resource_type TEXT NOT NULL DEFAULT '',
                resource_id TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                trace_id TEXT NOT NULL DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);
            CREATE TABLE IF NOT EXISTS config_versions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                actor TEXT NOT NULL DEFAULT 'admin',
                payload TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        self.conn.commit()

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["evidence"] = json.loads(d["evidence"] or "{}")
        d["status_label"] = STATUS_LABELS.get(d["status"], d["status"])
        return d

    def upsert_events(
        self, camera_id: str, timestamp: float, events: list[dict[str, Any]], domain: str = "deep_pit"
    ) -> list[dict[str, Any]]:
        with self._lock:
            return self._upsert_events(camera_id, timestamp, events, domain)

    def _upsert_events(
        self, camera_id: str, timestamp: float, events: list[dict[str, Any]], domain: str = "deep_pit"
    ) -> list[dict[str, Any]]:
        now = time.time()
        results: list[dict[str, Any]] = []
        for e in events:
            dedupe = e["dedupe_key"]
            ev_domain = str(e.get("domain") or (e.get("evidence") or {}).get("domain") or domain or "deep_pit")
            existing = self.conn.execute(
                "SELECT * FROM alerts WHERE dedupe_key=? AND status!='closed' ORDER BY created_at DESC LIMIT 1",
                (dedupe,),
            ).fetchone()
            if existing:
                self.conn.execute(
                    "UPDATE alerts SET severity=?, title=?, detail=?, suggestion=?, confidence=?, evidence=?, domain=?, updated_at=? WHERE id=?",
                    (
                        e["severity"], e["title"], e["detail"], e["suggestion"],
                        float(e["confidence"]), json.dumps(e.get("evidence", {}), ensure_ascii=False),
                        ev_domain, now, existing["id"],
                    ),
                )
                row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (existing["id"],)).fetchone()
            else:
                aid = "A-" + uuid.uuid4().hex[:10].upper()
                self.conn.execute(
                    """
                    INSERT INTO alerts
                    (id, dedupe_key, camera_id, rule, severity, title, detail, suggestion,
                     confidence, evidence, status, domain, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)
                    """,
                    (
                        aid, dedupe, camera_id, e["rule"], e["severity"], e["title"],
                        e["detail"], e["suggestion"], float(e["confidence"]),
                        json.dumps(e.get("evidence", {}), ensure_ascii=False),
                        ev_domain, float(timestamp), now,
                    ),
                )
                row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (aid,)).fetchone()
            results.append(self._row_to_dict(row))
        self.conn.commit()
        return results

    def list_alerts(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if status:
                rows = self.conn.execute("SELECT * FROM alerts WHERE status=? ORDER BY created_at DESC", (status,)).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM alerts ORDER BY created_at DESC").fetchall()
            return [self._row_to_dict(r) for r in rows]

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        return None if row is None else self._row_to_dict(row)

    def transition(self, alert_id: str, action: str, actor: str = "system", trace_id: str = "") -> dict[str, Any]:
        with self._lock:
            row = self.conn.execute("SELECT status FROM alerts WHERE id=?", (alert_id,)).fetchone()
            old_status = row["status"] if row is not None else ""
            result = self._transition(alert_id, action)
            self.audit(actor, f"alert.{action}", "alert", alert_id,
                       {"from_status": old_status, "to_status": result.get("status")}, trace_id=trace_id)
            return result

    def _transition(self, alert_id: str, action: str) -> dict[str, Any]:
        row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        if row is None:
            raise KeyError(f"alert not found: {alert_id}")
        current = row["status"]
        nxt = ALLOWED_ACTIONS.get((current, action))
        if nxt is None:
            raise ValueError(f"action {action!r} not allowed from status {current!r}")
        now = time.time()
        self.conn.execute("UPDATE alerts SET status=?, updated_at=? WHERE id=?", (nxt, now, alert_id))
        self.conn.commit()
        return self.get_alert(alert_id)  # type: ignore[return-value]

    def stats(self) -> dict[str, int]:
        with self._lock:
            rows = self.conn.execute("SELECT status, COUNT(*) AS n FROM alerts GROUP BY status").fetchall()
            counts = {r["status"]: r["n"] for r in rows}
            return {
                "pending": counts.get("pending", 0),
                "confirmed": counts.get("confirmed", 0),
                "in_progress": counts.get("in_progress", 0),
                "closed": counts.get("closed", 0),
                "active": sum(v for k, v in counts.items() if k != "closed"),
                "total": sum(counts.values()),
                "domains": {r["domain"]: r["n"] for r in self.conn.execute(
                    "SELECT domain, COUNT(*) AS n FROM alerts GROUP BY domain").fetchall()},
            }
    def record_sensor_readings(
        self, camera_id: str, timestamp: float, sensors: list[Any],
        domain: str = "deep_pit", site_id: str = "default",
    ) -> int:
        """持久化每次帧上报的传感器读数，供趋势查询、复盘与后续预测模型使用。"""
        now = time.time()
        rows: list[tuple[Any, ...]] = []
        for s in sensors or []:
            data = s.model_dump() if hasattr(s, "model_dump") else dict(s)
            ts = float(data.get("timestamp") or timestamp or now)
            rows.append((
                domain, site_id, camera_id, str(data.get("sensor_id") or ""),
                str(data.get("kind") or ""), float(data.get("value") or 0.0),
                str(data.get("unit") or ""), str(data.get("quality") or "good"),
                ts, now, json.dumps(data, ensure_ascii=False),
            ))
        if not rows:
            return 0
        with self._lock:
            self.conn.executemany(
                """INSERT INTO sensor_readings
                (domain, site_id, camera_id, sensor_id, kind, value, unit, quality, timestamp, received_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            self.conn.commit()
        return len(rows)

    def sensor_history(self, sensor_id: str, hours: float = 24.0, limit: int = 2000) -> list[dict[str, Any]]:
        since = time.time() - max(0.1, float(hours or 24)) * 3600
        with self._lock:
            rows = self.conn.execute(
                """SELECT * FROM sensor_readings WHERE sensor_id=? AND timestamp>=?
                   ORDER BY timestamp ASC LIMIT ?""",
                (sensor_id, since, max(1, min(5000, int(limit or 2000)))),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                payload = json.loads(r["payload"] or "{}")
            except (TypeError, ValueError):
                payload = {}
            payload.update({
                "id": r["id"], "domain": r["domain"], "site_id": r["site_id"],
                "camera_id": r["camera_id"], "sensor_id": r["sensor_id"],
                "kind": r["kind"], "value": r["value"], "unit": r["unit"],
                "quality": r["quality"], "timestamp": r["timestamp"],
            })
            out.append(payload)
        return out

    def list_sensors(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                """SELECT sensor_id, kind, unit, domain, MIN(timestamp) AS first_ts,
                          MAX(timestamp) AS last_ts, COUNT(*) AS samples
                   FROM sensor_readings GROUP BY sensor_id, kind, unit, domain
                   ORDER BY sensor_id"""
            ).fetchall()
            return [dict(r) for r in rows]

    def audit(self, actor: str, action: str, resource_type: str = "", resource_id: str = "",
              detail: Any = None, trace_id: str = "") -> int:
        detail_text = detail if isinstance(detail, str) else json.dumps(detail or {}, ensure_ascii=False, default=str)
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO audit_log(ts, actor, action, resource_type, resource_id, detail, trace_id) VALUES (?,?,?,?,?,?,?)",
                (time.time(), str(actor or "system"), str(action), str(resource_type), str(resource_id), detail_text, str(trace_id or "")),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def record_config_version(self, actor: str, payload: Any) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO config_versions(ts, actor, payload) VALUES (?,?,?)",
                (time.time(), str(actor or "admin"), json.dumps(payload, ensure_ascii=False, default=str)),
            )
            self.conn.commit()
            return int(cur.lastrowid)

    def list_config_versions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM config_versions ORDER BY id DESC LIMIT ?",
                (max(1, min(200, int(limit or 20))),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["payload"] = json.loads(d.get("payload") or "{}")
                except (TypeError, ValueError):
                    pass
                out.append(d)
            return out

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                (max(1, min(1000, int(limit or 100))),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["detail"] = json.loads(d.get("detail") or "{}")
                except (TypeError, ValueError):
                    pass
                out.append(d)
            return out

    def clear(self) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM alerts")
            self.conn.execute("DELETE FROM sensor_readings")
            self.conn.commit()
