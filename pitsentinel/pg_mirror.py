"""PostgreSQL/PostGIS 可选镜像。

配置 PITSENTINEL_PG_DSN 后，主流程的告警、传感器读数、审计、配置版本、设备心跳、证据快照和
评估样本会同步写入 PostgreSQL/PostGIS（含几何列）；未配置或连接失败时静默降级，不阻塞 SQLite 主链路。
"""
from __future__ import annotations

import json
import os
import threading
import time
from typing import Any


class PgMirror:
    def __init__(self, dsn: str | None = None) -> None:
        self.dsn = (dsn if dsn is not None else os.environ.get("PITSENTINEL_PG_DSN", "")).strip()
        self.configured = bool(self.dsn)
        self.connected = False
        self.last_error = ""
        self.mirrored_ops = 0
        self.last_sync_ts = 0.0
        self._conn: Any = None
        self._lock = threading.RLock()
        if self.configured:
            self._connect()

    def _connect(self) -> None:
        try:
            import psycopg
            self._conn = psycopg.connect(self.dsn, connect_timeout=3, autocommit=True)
            self._ensure_schema()
            self.connected = True
            self.last_error = ""
        except Exception as exc:  # noqa: BLE001
            self.connected = False
            self._conn = None
            self.last_error = f"{type(exc).__name__}: {exc}"[:300]

    def _ensure_schema(self) -> None:
        with self._conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS postgis")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_alerts (
                    id TEXT PRIMARY KEY, dedupe_key TEXT, camera_id TEXT, rule TEXT, severity TEXT,
                    title TEXT, detail TEXT, suggestion TEXT, confidence DOUBLE PRECISION,
                    evidence JSONB, status TEXT, domain TEXT, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
                    geom geometry(Point, 4326)
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_sensor_readings (
                    id BIGSERIAL PRIMARY KEY, domain TEXT, site_id TEXT, camera_id TEXT, sensor_id TEXT,
                    kind TEXT, value DOUBLE PRECISION, unit TEXT, quality TEXT, ts TIMESTAMPTZ, payload JSONB
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_audit_log (
                    id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ, actor TEXT, action TEXT,
                    resource_type TEXT, resource_id TEXT, detail JSONB, trace_id TEXT
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_config_versions (
                    id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ, actor TEXT, payload JSONB
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_assets (
                    id TEXT PRIMARY KEY, name TEXT, kind TEXT, domain TEXT, location TEXT,
                    last_heartbeat TIMESTAMPTZ, meta JSONB, geom geometry(Point, 4326)
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_evidence_snapshots (
                    id BIGSERIAL PRIMARY KEY, alert_id TEXT, ts TIMESTAMPTZ, kind TEXT, payload JSONB
                )""")
            cur.execute("""
                CREATE TABLE IF NOT EXISTS ps_evaluation_cases (
                    id BIGSERIAL PRIMARY KEY, ts TIMESTAMPTZ, alert_id TEXT, domain TEXT, rule TEXT,
                    predicted BOOLEAN, ground_truth BOOLEAN, category TEXT, note TEXT
                )""")

    @staticmethod
    def _coords(data: dict[str, Any]) -> tuple[float | None, float | None]:
        lat = data.get("lat") if data.get("lat") is not None else data.get("latitude")
        lng = data.get("lng") if data.get("lng") is not None else data.get("longitude")
        try:
            if lat is None or lng is None:
                return None, None
            return float(lng), float(lat)
        except (TypeError, ValueError):
            return None, None

    def _execute(self, sql: str, params: tuple[Any, ...]) -> None:
        with self._conn.cursor() as cur:
            cur.execute(sql, params)

    def record(self, op: str, data: Any) -> bool:
        if not self.configured:
            return False
        with self._lock:
            if not self.connected or self._conn is None:
                # 限制重连尝试，避免数据库故障拖慢主链路
                if time.time() - self.last_sync_ts < 5:
                    return False
                self.last_sync_ts = time.time()
                self._connect()
                if not self.connected:
                    return False
            try:
                self._dispatch(op, data)
                self.mirrored_ops += 1
                self.last_sync_ts = time.time()
                self.last_error = ""
                return True
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{type(exc).__name__}: {exc}"[:300]
                self.last_sync_ts = time.time()
                try:
                    if self._conn is not None:
                        self._conn.close()
                except Exception:  # noqa: BLE001
                    pass
                self._conn = None
                self.connected = False
                return False

    def _dispatch(self, op: str, data: Any) -> None:
        if op == "alert":
            a = data
            lng, lat = self._coords(a.get("evidence") if isinstance(a.get("evidence"), dict) else {})
            self._execute("""
                INSERT INTO ps_alerts(id,dedupe_key,camera_id,rule,severity,title,detail,suggestion,confidence,
                    evidence,status,domain,created_at,updated_at,geom)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s),to_timestamp(%s),ST_SetSRID(ST_MakePoint(%s,%s),4326))
                ON CONFLICT (id) DO UPDATE SET severity=EXCLUDED.severity,title=EXCLUDED.title,detail=EXCLUDED.detail,
                    suggestion=EXCLUDED.suggestion,confidence=EXCLUDED.confidence,evidence=EXCLUDED.evidence,
                    status=EXCLUDED.status,domain=EXCLUDED.domain,updated_at=EXCLUDED.updated_at,geom=EXCLUDED.geom
            """, (a.get("id"), a.get("dedupe_key"), a.get("camera_id"), a.get("rule"), a.get("severity"), a.get("title"),
                  a.get("detail"), a.get("suggestion"), float(a.get("confidence") or 0),
                  json.dumps(a.get("evidence") or {}, ensure_ascii=False), a.get("status"),
                  a.get("domain") or "deep_pit", float(a.get("created_at") or time.time()), float(a.get("updated_at") or time.time()),
                  lng, lat))
        elif op == "sensor_readings":
            for row in data or []:
                self._execute("""
                    INSERT INTO ps_sensor_readings(domain,site_id,camera_id,sensor_id,kind,value,unit,quality,ts,payload)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,to_timestamp(%s),%s)
                """, (row.get("domain"), row.get("site_id"), row.get("camera_id"), row.get("sensor_id"), row.get("kind"),
                      float(row.get("value") or 0), row.get("unit"), row.get("quality"), float(row.get("timestamp") or time.time()),
                      json.dumps(row.get("payload") or {}, ensure_ascii=False, default=str)))
        elif op == "audit":
            self._execute("INSERT INTO ps_audit_log(ts,actor,action,resource_type,resource_id,detail,trace_id) VALUES (to_timestamp(%s),%s,%s,%s,%s,%s,%s)",
                          (float(data.get("ts") or time.time()), data.get("actor"), data.get("action"), data.get("resource_type"),
                           data.get("resource_id"), json.dumps(data.get("detail") or {}, ensure_ascii=False, default=str), data.get("trace_id") or ""))
        elif op == "config_version":
            self._execute("INSERT INTO ps_config_versions(ts,actor,payload) VALUES (to_timestamp(%s),%s,%s)",
                          (float(data.get("ts") or time.time()), data.get("actor"), json.dumps(data.get("payload") or {}, ensure_ascii=False, default=str)))
        elif op == "asset":
            a = data
            meta = a.get("meta") if isinstance(a.get("meta"), dict) else {}
            lng, lat = self._coords(meta)
            self._execute("""
                INSERT INTO ps_assets(id,name,kind,domain,location,last_heartbeat,meta,geom)
                VALUES (%s,%s,%s,%s,%s,to_timestamp(%s),%s,ST_SetSRID(ST_MakePoint(%s,%s),4326))
                ON CONFLICT (id) DO UPDATE SET name=EXCLUDED.name,kind=EXCLUDED.kind,domain=EXCLUDED.domain,location=EXCLUDED.location,
                    last_heartbeat=EXCLUDED.last_heartbeat,meta=EXCLUDED.meta,geom=EXCLUDED.geom
            """, (a.get("id"), a.get("name"), a.get("kind"), a.get("domain") or "deep_pit", a.get("location") or "",
                  float(a.get("last_heartbeat") or time.time()), json.dumps(meta, ensure_ascii=False, default=str), lng, lat))
        elif op == "evidence":
            self._execute("INSERT INTO ps_evidence_snapshots(alert_id,ts,kind,payload) VALUES (%s,to_timestamp(%s),%s,%s)",
                          (data.get("alert_id"), float(data.get("ts") or time.time()), data.get("kind") or "frame",
                           json.dumps(data.get("payload") or {}, ensure_ascii=False, default=str)))
        elif op == "evaluation_case":
            self._execute("INSERT INTO ps_evaluation_cases(ts,alert_id,domain,rule,predicted,ground_truth,category,note) VALUES (to_timestamp(%s),%s,%s,%s,%s,%s,%s,%s)",
                          (float(data.get("ts") or time.time()), data.get("alert_id"), data.get("domain"), data.get("rule"),
                           bool(data.get("predicted")), bool(data.get("ground_truth")), data.get("category") or "", data.get("note") or ""))
        else:
            raise ValueError(f"unknown mirror op: {op}")

    def status(self) -> dict[str, Any]:
        return {
            "configured": self.configured, "connected": self.connected,
            "mirrored_ops": self.mirrored_ops, "last_error": self.last_error,
            "last_sync_ts": self.last_sync_ts or None,
        }
