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
        self.mirror: Any | None = None
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15.0)
        self.conn.row_factory = sqlite3.Row
        # 参考 Frigate / 生产 SQLite 实践：WAL 允许读写并行，busy_timeout 避免并发写立刻报 locked。
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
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
            CREATE TABLE IF NOT EXISTS regulatory_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                submission_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT 'default',
                endpoint TEXT NOT NULL,
                status TEXT NOT NULL,
                submitted INTEGER NOT NULL DEFAULT 0,
                http_status INTEGER,
                record_count INTEGER NOT NULL DEFAULT 0,
                receipt TEXT NOT NULL DEFAULT '',
                detail TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reg_sub_project ON regulatory_submissions(project_id, id DESC);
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
                payload TEXT NOT NULL DEFAULT '{}',
                project_id TEXT NOT NULL DEFAULT 'default'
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
            CREATE TABLE IF NOT EXISTS alert_evidence (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                alert_id TEXT NOT NULL,
                ts REAL NOT NULL,
                kind TEXT NOT NULL DEFAULT 'frame',
                payload TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS idx_evidence_alert ON alert_evidence(alert_id, id);
            CREATE INDEX IF NOT EXISTS idx_alerts_dedupe ON alerts(dedupe_key, status);
            CREATE INDEX IF NOT EXISTS idx_alerts_status_created ON alerts(status, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_alerts_domain ON alerts(domain);
            CREATE TABLE IF NOT EXISTS assets (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                domain TEXT NOT NULL DEFAULT 'deep_pit',
                location TEXT NOT NULL DEFAULT '',
                last_heartbeat REAL NOT NULL,
                meta TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS evaluation_cases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts REAL NOT NULL,
                actor TEXT NOT NULL DEFAULT 'api',
                alert_id TEXT NOT NULL DEFAULT '',
                domain TEXT NOT NULL DEFAULT 'deep_pit',
                rule TEXT NOT NULL DEFAULT '',
                predicted INTEGER NOT NULL DEFAULT 1,
                ground_truth INTEGER NOT NULL DEFAULT 1,
                category TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS cameras (
                camera_id TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'rtsp',
                source_uri TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 0,
                environment TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ifc_imports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                filename TEXT NOT NULL DEFAULT '',
                schema_name TEXT NOT NULL DEFAULT '',
                project_name TEXT NOT NULL DEFAULT '',
                entity_count INTEGER NOT NULL DEFAULT 0,
                component_count INTEGER NOT NULL DEFAULT 0,
                meta TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS ifc_components (
                component_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT 'default',
                import_id INTEGER NOT NULL,
                global_id TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL DEFAULT '',
                ifc_class TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '',
                storey TEXT NOT NULL DEFAULT '',
                data TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY (component_id, project_id)
            );
            CREATE TABLE IF NOT EXISTS work_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                alert_id TEXT NOT NULL DEFAULT '',
                project_id TEXT NOT NULL DEFAULT 'default',
                priority TEXT NOT NULL DEFAULT 'medium',
                assignee TEXT NOT NULL DEFAULT '',
                due_at REAL,
                status TEXT NOT NULL DEFAULT 'open',
                notes TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                closed_at REAL
            );
            CREATE INDEX IF NOT EXISTS idx_work_orders_status ON work_orders(status, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_work_orders_alert ON work_orders(alert_id);
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                code TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                owner TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                meta TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS bim_bindings (
                component_id TEXT NOT NULL,
                project_id TEXT NOT NULL DEFAULT 'default',
                sensor_ids TEXT NOT NULL DEFAULT '[]',
                camera_ids TEXT NOT NULL DEFAULT '[]',
                risk_rules TEXT NOT NULL DEFAULT '[]',
                updated_at REAL NOT NULL,
                actor TEXT NOT NULL DEFAULT 'api',
                PRIMARY KEY (component_id, project_id)
            );
            CREATE TABLE IF NOT EXISTS personnel (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL,
                role_type TEXT NOT NULL DEFAULT 'worker',
                team TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                id_card_last4 TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS certificates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                personnel_id INTEGER NOT NULL,
                cert_type TEXT NOT NULL DEFAULT 'other',
                cert_no TEXT NOT NULL DEFAULT '',
                issued_at REAL,
                expires_at REAL,
                status TEXT NOT NULL DEFAULT 'valid',
                note TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS training_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                personnel_id INTEGER NOT NULL,
                training_type TEXT NOT NULL DEFAULT 'three_level',
                title TEXT NOT NULL,
                trained_at REAL NOT NULL,
                trainer TEXT NOT NULL DEFAULT '',
                hours REAL NOT NULL DEFAULT 0,
                evidence_note TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inspections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                template_code TEXT NOT NULL DEFAULT 'general',
                title TEXT NOT NULL,
                inspector TEXT NOT NULL DEFAULT '',
                location TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'submitted',
                signature TEXT NOT NULL DEFAULT '',
                findings_count INTEGER NOT NULL DEFAULT 0,
                inspected_at REAL NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS inspection_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                inspection_id INTEGER NOT NULL,
                criterion TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'minor',
                result TEXT NOT NULL DEFAULT 'pass',
                action_taken TEXT NOT NULL DEFAULT '',
                corrected_at REAL,
                note TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS hazards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT '',
                likelihood INTEGER NOT NULL DEFAULT 3,
                severity INTEGER NOT NULL DEFAULT 3,
                risk_score INTEGER NOT NULL DEFAULT 9,
                risk_level TEXT NOT NULL DEFAULT 'medium',
                controls TEXT NOT NULL DEFAULT '',
                residual_likelihood INTEGER,
                residual_severity INTEGER,
                residual_score INTEGER,
                residual_level TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                source_type TEXT NOT NULL DEFAULT 'manual',
                source_id TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS work_permits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                permit_type TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT NOT NULL DEFAULT '',
                applicant TEXT NOT NULL DEFAULT '',
                approver TEXT NOT NULL DEFAULT '',
                valid_from REAL NOT NULL,
                valid_to REAL NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                conditions TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'near_miss',
                location TEXT NOT NULL DEFAULT '',
                occurred_at REAL NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                timeline TEXT NOT NULL DEFAULT '[]',
                root_cause TEXT NOT NULL DEFAULT '',
                corrective_actions TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'open',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_retention (
                project_id TEXT PRIMARY KEY,
                days_alerts INTEGER NOT NULL DEFAULT 90,
                days_sensors INTEGER NOT NULL DEFAULT 180,
                days_audit INTEGER NOT NULL DEFAULT 365,
                days_evidence INTEGER NOT NULL DEFAULT 90,
                updated_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS project_members (
                project_id TEXT NOT NULL,
                subject TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'viewer',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                PRIMARY KEY (project_id, subject)
            );
            CREATE TABLE IF NOT EXISTS gb28181_channels (
                channel_id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                name TEXT NOT NULL DEFAULT '',
                device_id TEXT NOT NULL,
                parent_id TEXT NOT NULL DEFAULT '',
                gateway_host TEXT NOT NULL DEFAULT '',
                gateway_port INTEGER NOT NULL DEFAULT 5060,
                transport TEXT NOT NULL DEFAULT 'UDP',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_heartbeat REAL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )
        # v1.24.0 起 alerts 增加 project_id；老库用 ALTER 原地迁移，不丢历史告警。
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(alerts)").fetchall()}
        if "project_id" not in cols:
            self.conn.execute("ALTER TABLE alerts ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_project ON alerts(project_id, status, created_at DESC)")
        # v1.26.1: IFC 导入按项目隔离；旧表自动补 project_id 并把 ifc_components 主键改为 (component_id, project_id)
        ifc_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(ifc_imports)").fetchall()}
        if ifc_cols and "project_id" not in ifc_cols:
            self.conn.execute("ALTER TABLE ifc_imports ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")
        comp_info = self.conn.execute("PRAGMA table_info(ifc_components)").fetchall()
        comp_cols = {r[1] for r in comp_info}
        comp_pk = [r[1] for r in sorted(comp_info, key=lambda r: r[5]) if r[5]] if comp_info else []
        if comp_cols and ("project_id" not in comp_cols or comp_pk != ["component_id", "project_id"]):
            self.conn.executescript("""
                CREATE TABLE IF NOT EXISTS ifc_components_v2 (
                    component_id TEXT NOT NULL,
                    project_id TEXT NOT NULL DEFAULT 'default',
                    import_id INTEGER NOT NULL,
                    global_id TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    ifc_class TEXT NOT NULL DEFAULT '',
                    category TEXT NOT NULL DEFAULT '',
                    storey TEXT NOT NULL DEFAULT '',
                    data TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY (component_id, project_id)
                );
            """)
            pcol = "project_id" if "project_id" in comp_cols else "'default'"
            self.conn.execute(
                "INSERT OR REPLACE INTO ifc_components_v2(component_id, project_id, import_id, global_id, name, ifc_class, category, storey, data) "  # nosec B608 - pcol 为固定字面量二选一
                f"SELECT component_id, {pcol}, import_id, global_id, name, ifc_class, category, storey, data FROM ifc_components"
            )
            self.conn.execute("DROP TABLE ifc_components")
            self.conn.execute("ALTER TABLE ifc_components_v2 RENAME TO ifc_components")
            self.conn.commit()
        if comp_cols:
            self.conn.execute("CREATE INDEX IF NOT EXISTS idx_ifc_components_project ON ifc_components(project_id, import_id)")
        sr_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(sensor_readings)").fetchall()}
        if "project_id" not in sr_cols:
            self.conn.execute("ALTER TABLE sensor_readings ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_sensor_project ON sensor_readings(project_id, sensor_id, timestamp)")
        cam_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(cameras)").fetchall()}
        if "project_id" not in cam_cols:
            self.conn.execute("ALTER TABLE cameras ADD COLUMN project_id TEXT NOT NULL DEFAULT 'default'")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_cameras_project ON cameras(project_id, camera_id)")
        # v1.30.0：工单 CAPA 复核字段 + 审计按项目分区
        wo_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(work_orders)").fetchall()}
        for col, ddl in (("source_type", "TEXT NOT NULL DEFAULT ''"), ("source_id", "TEXT NOT NULL DEFAULT ''"),
                         ("evidence_before", "TEXT NOT NULL DEFAULT ''"), ("evidence_after", "TEXT NOT NULL DEFAULT ''"),
                         ("verified_by", "TEXT NOT NULL DEFAULT ''"), ("verified_at", "REAL")):
            if col not in wo_cols:
                self.conn.execute(f"ALTER TABLE work_orders ADD COLUMN {col} {ddl}")
        audit_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(audit_log)").fetchall()}
        if "project_id" not in audit_cols:
            self.conn.execute("ALTER TABLE audit_log ADD COLUMN project_id TEXT NOT NULL DEFAULT ''")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_project ON audit_log(project_id, ts DESC)")
        bb_cols = {r[1] for r in self.conn.execute("PRAGMA table_info(bim_bindings)").fetchall()}
        if "project_id" not in bb_cols:
            self.conn.execute("ALTER TABLE bim_bindings RENAME TO bim_bindings_old")
            self.conn.execute(
                "CREATE TABLE bim_bindings (component_id TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT 'default', "
                "sensor_ids TEXT NOT NULL DEFAULT '[]', camera_ids TEXT NOT NULL DEFAULT '[]', risk_rules TEXT NOT NULL DEFAULT '[]', "
                "updated_at REAL NOT NULL, actor TEXT NOT NULL DEFAULT 'api', PRIMARY KEY (component_id, project_id))"
            )
            self.conn.execute(
                "INSERT OR IGNORE INTO bim_bindings(component_id, project_id, sensor_ids, camera_ids, risk_rules, updated_at, actor) "
                "SELECT component_id, 'default', sensor_ids, camera_ids, risk_rules, updated_at, actor FROM bim_bindings_old"
            )
            self.conn.execute("DROP TABLE bim_bindings_old")
        now_seed = time.time()
        self.conn.execute(
            "INSERT OR IGNORE INTO projects(id, name, code, location, owner, status, meta, created_at, updated_at) "
            "VALUES('default', '默认工程项目', 'DEFAULT', '未设置', '', 'active', '{}', ?, ?)", (now_seed, now_seed)
        )
        # 轻量迁移台账：记录已应用的 schema 版本，避免升级时无从追踪手工 ALTER。
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at REAL NOT NULL, description TEXT NOT NULL DEFAULT '')"
        )
        migrations = [
            ("0001_initial", "alerts/sensors/audit/config/evidence/assets/evaluation schema"),
            ("0002_v18_hardening", "WAL/索引/证据节流与 PPE 扩展字段"),
            ("0003_v19_parity", "迁移台账与多摄像头/检测评估配套"),
            ("0004_v20_cameras", "摄像头注册表 CRUD 与激活状态持久化"),
            ("0005_v124_ifc_work_orders", "IFC 解析导入台账与隐患工单闭环"),
            ("0006_v125_projects_gb28181", "项目台账/多项目过滤与 GB/T 28181 通道登记"),
            ("0007_v127_bim_bindings_retention", "IFC 构件绑定台账与数据保留清理"),
            ("0008_v128_project_bindings", "IFC 构件绑定按项目隔离"),
            ("0009_v129_project_members_camera_project", "项目成员权限与摄像头项目归属"),
            ("0010_v130_hse_personnel", "人员证书培训/HSE 巡检危险源作业票事故/CAPA 复核/审计项目分区"),
            ("0011_v131_retention_notify_hse_ui", "按项目保留策略、提醒外发与 HSE 前端"),
        ]
        now_mig = time.time()
        for version, description in migrations:
            self.conn.execute(
                "INSERT OR IGNORE INTO schema_migrations(version, applied_at, description) VALUES (?,?,?)",
                (version, now_mig, description),
            )
        self.conn.commit()

    def schema_version(self) -> str:
        row = self.conn.execute("SELECT version FROM schema_migrations ORDER BY version DESC LIMIT 1").fetchone()
        return str(row["version"]) if row else ""

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["evidence"] = json.loads(d["evidence"] or "{}")
        d["status_label"] = STATUS_LABELS.get(d["status"], d["status"])
        return d

    def _mirror(self, op: str, data: Any) -> None:
        mirror = getattr(self, "mirror", None)
        if mirror is None:
            return
        try:
            mirror.record(op, data)
        except Exception:  # noqa: BLE001
            pass

    def upsert_events(
        self, camera_id: str, timestamp: float, events: list[dict[str, Any]], domain: str = "deep_pit",
        project_id: str = "default",
    ) -> list[dict[str, Any]]:
        with self._lock:
            return self._upsert_events(camera_id, timestamp, events, domain, project_id=project_id)

    def _upsert_events(
        self, camera_id: str, timestamp: float, events: list[dict[str, Any]], domain: str = "deep_pit",
        project_id: str = "default",
    ) -> list[dict[str, Any]]:
        now = time.time()
        results: list[dict[str, Any]] = []
        for e in events:
            dedupe = e["dedupe_key"]
            ev_domain = str(e.get("domain") or (e.get("evidence") or {}).get("domain") or domain or "deep_pit")
            existing = self.conn.execute(
                "SELECT * FROM alerts WHERE dedupe_key=? AND status!='closed' AND project_id=? ORDER BY created_at DESC LIMIT 1",
                (dedupe, project_id or "default"),
            ).fetchone()
            if existing:
                new_evidence = json.dumps(e.get("evidence", {}), ensure_ascii=False)
                new_confidence = float(e["confidence"])
                # 参考 Frigate maintainer.should_update_db：字段完全一致时不做无意义 UPDATE（保留 updated_at）
                changed = (
                    str(existing["severity"]) != str(e["severity"])
                    or str(existing["title"]) != str(e["title"])
                    or str(existing["detail"]) != str(e["detail"])
                    or str(existing["suggestion"]) != str(e["suggestion"])
                    or abs(float(existing["confidence"]) - new_confidence) > 1e-9
                    or str(existing["evidence"]) != new_evidence
                    or str(existing["domain"]) != ev_domain
                )
                if changed:
                    self.conn.execute(
                        "UPDATE alerts SET severity=?, title=?, detail=?, suggestion=?, confidence=?, evidence=?, domain=?, updated_at=? WHERE id=?",
                        (
                            e["severity"], e["title"], e["detail"], e["suggestion"],
                            new_confidence, new_evidence, ev_domain, now, existing["id"],
                        ),
                    )
                row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (existing["id"],)).fetchone()
            else:
                aid = "A-" + uuid.uuid4().hex[:10].upper()
                self.conn.execute(
                    """
                    INSERT INTO alerts
                    (id, dedupe_key, camera_id, rule, severity, title, detail, suggestion,
                     confidence, evidence, status, domain, project_id, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)
                    """,
                    (
                        aid, dedupe, camera_id, e["rule"], e["severity"], e["title"],
                        e["detail"], e["suggestion"], float(e["confidence"]),
                        json.dumps(e.get("evidence", {}), ensure_ascii=False),
                        ev_domain, project_id or "default", float(timestamp), now,
                    ),
                )
                row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (aid,)).fetchone()
            results.append(self._row_to_dict(row))
        self.conn.commit()
        for alert in results:
            self._mirror("alert", alert)
        return results

    @staticmethod
    def _camera_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["is_active"] = bool(d.get("is_active"))
        try:
            d["environment"] = json.loads(d.get("environment") or "{}")
        except Exception:  # noqa: BLE001
            d["environment"] = {}
        return d

    def save_camera(
        self, camera_id: str, name: str = "", source_type: str = "rtsp", source_uri: str = "",
        is_active: bool = False, environment: dict[str, Any] | None = None, project_id: str = "default",
    ) -> dict[str, Any]:
        """新增/更新摄像头注册配置（对应电视监控摄像头台账），按项目归属。"""
        now = time.time()
        pid = str(project_id or "default")
        with self._lock:
            existing = self.conn.execute("SELECT created_at FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
            env_json = json.dumps(environment or {}, ensure_ascii=False)
            if existing:
                self.conn.execute(
                    "UPDATE cameras SET name=?, source_type=?, source_uri=?, is_active=?, environment=?, project_id=?, updated_at=? WHERE camera_id=?",
                    (name or camera_id, source_type, source_uri, int(bool(is_active)), env_json, pid, now, camera_id),
                )
            else:
                self.conn.execute(
                    "INSERT INTO cameras(camera_id, name, source_type, source_uri, is_active, environment, project_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (camera_id, name or camera_id, source_type, source_uri, int(bool(is_active)), env_json, pid, now, now),
                )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
        return self._camera_row_to_dict(row)

    def list_camera_configs(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute("SELECT * FROM cameras WHERE project_id=? ORDER BY camera_id", (project_id,)).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM cameras ORDER BY camera_id").fetchall()
        return [self._camera_row_to_dict(r) for r in rows]

    def get_camera_config(self, camera_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
        return None if row is None else self._camera_row_to_dict(row)

    def set_camera_active(self, camera_id: str, active: bool) -> dict[str, Any] | None:
        with self._lock:
            cur = self.conn.execute(
                "UPDATE cameras SET is_active=?, updated_at=? WHERE camera_id=?",
                (int(bool(active)), time.time(), camera_id),
            )
            self.conn.commit()
            if cur.rowcount == 0:
                return None
            row = self.conn.execute("SELECT * FROM cameras WHERE camera_id=?", (camera_id,)).fetchone()
        return self._camera_row_to_dict(row)

    def delete_camera_config(self, camera_id: str) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM cameras WHERE camera_id=?", (camera_id,))
            self.conn.commit()
            return cur.rowcount > 0

    def active_dedupe_keys(self, dedupe_keys: list[str], project_id: str | None = None) -> set[str]:
        """返回给定 dedupe_key 中当前仍活跃（未关闭）的集合，用于识别新建告警。"""
        keys = [str(k) for k in dedupe_keys if k]
        if not keys:
            return set()
        placeholders = ",".join("?" for _ in keys)
        sql = f"SELECT DISTINCT dedupe_key FROM alerts WHERE status!='closed' AND dedupe_key IN ({placeholders})"  # nosec B608 - 占位符仅由固定 ? 拼接
        args: list[Any] = list(keys)
        if project_id:
            sql += " AND project_id=?"
            args.append(str(project_id))
        with self._lock:
            rows = self.conn.execute(sql, args).fetchall()
            return {r["dedupe_key"] for r in rows}

    def list_alerts(self, status: str | None = None, project_id: str | None = None) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if status:
            where.append("status=?")
            args.append(status)
        if project_id:
            where.append("project_id=?")
            args.append(project_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            rows = self.conn.execute(f"SELECT * FROM alerts{clause} ORDER BY created_at DESC", tuple(args)).fetchall()  # nosec B608 - clause 仅静态 where 片段
            return [self._row_to_dict(r) for r in rows]

    def get_alert(self, alert_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
        return None if row is None else self._row_to_dict(row)

    def transition(self, alert_id: str, action: str, actor: str = "system", trace_id: str = "") -> dict[str, Any]:
        with self._lock:
            row = self.conn.execute("SELECT status FROM alerts WHERE id=?", (alert_id,)).fetchone()
            old_status = row["status"] if row is not None else ""
            result = self._transition(alert_id, action)
            self._mirror("alert", result)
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
        domain: str = "deep_pit", site_id: str = "default", project_id: str = "default",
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
                ts, now, json.dumps(data, ensure_ascii=False), project_id or "default",
            ))
        if not rows:
            return 0
        with self._lock:
            self.conn.executemany(
                """INSERT INTO sensor_readings
                (domain, site_id, camera_id, sensor_id, kind, value, unit, quality, timestamp, received_at, payload, project_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            self.conn.commit()
        for row in rows:
            self._mirror("sensor_readings", [{
                "domain": row[0], "site_id": row[1], "camera_id": row[2], "sensor_id": row[3],
                "kind": row[4], "value": row[5], "unit": row[6], "quality": row[7],
                "timestamp": row[8], "payload": {},
            }])
        return len(rows)

    def sensor_history(self, sensor_id: str, hours: float = 24.0, limit: int = 2000,
                       project_id: str | None = None) -> list[dict[str, Any]]:
        since = time.time() - max(0.1, float(hours or 24)) * 3600
        sql = "SELECT * FROM sensor_readings WHERE sensor_id=? AND timestamp>=?"
        args: list[Any] = [sensor_id, since]
        if project_id:
            sql += " AND project_id=?"
            args.append(project_id)
        sql += " ORDER BY timestamp ASC LIMIT ?"
        args.append(max(1, min(5000, int(limit or 2000))))
        with self._lock:
            rows = self.conn.execute(sql, tuple(args)).fetchall()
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
                "project_id": r["project_id"],
            })
            out.append(payload)
        return out

    def list_sensors(self, project_id: str | None = None) -> list[dict[str, Any]]:
        sql = """SELECT sensor_id, kind, unit, domain, project_id, MIN(timestamp) AS first_ts,
                          MAX(timestamp) AS last_ts, COUNT(*) AS samples
                   FROM sensor_readings"""
        args: list[Any] = []
        if project_id:
            sql += " WHERE project_id=?"
            args.append(project_id)
        sql += " GROUP BY sensor_id, kind, unit, domain, project_id ORDER BY sensor_id"
        with self._lock:
            rows = self.conn.execute(sql, tuple(args)).fetchall()
            return [dict(r) for r in rows]

    def sensor_overview(self, hours: float = 24.0, limit_per: int = 240,
                        domain: str | None = None, project_id: str | None = None) -> list[dict[str, Any]]:
        """按测点聚合最新读数、变化率、阈值与小时序曲线，供监测数据页和证据回放共用。"""
        since = time.time() - max(0.1, float(hours or 24)) * 3600
        sql = "SELECT * FROM sensor_readings WHERE timestamp>=?"
        args: list[Any] = [since]
        if domain:
            sql += " AND domain=?"
            args.append(domain)
        if project_id:
            sql += " AND project_id=?"
            args.append(project_id)
        sql += " ORDER BY timestamp ASC"
        with self._lock:
            rows = self.conn.execute(sql, args).fetchall()
        grouped: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            grouped.setdefault(str(row["sensor_id"]), []).append(row)
        out: list[dict[str, Any]] = []
        for sensor_id in sorted(grouped):
            readings = grouped[sensor_id]
            readings = readings[-max(1, min(2000, int(limit_per or 240))):]
            parsed: list[dict[str, Any]] = []
            for r in readings:
                try:
                    payload = json.loads(r["payload"] or "{}")
                except (TypeError, ValueError):
                    payload = {}
                payload.update({
                    "sensor_id": r["sensor_id"], "kind": r["kind"], "value": r["value"],
                    "unit": r["unit"], "quality": r["quality"], "timestamp": r["timestamp"],
                    "domain": r["domain"], "camera_id": r["camera_id"],
                    "project_id": r["project_id"],
                })
                parsed.append(payload)
            latest = parsed[-1]
            prev = parsed[-2] if len(parsed) > 1 else None
            value = float(latest.get("value") or 0.0)
            threshold = latest.get("threshold")
            threshold = float(threshold) if threshold is not None else None
            rate_pct = latest.get("rate_1h_pct")
            rate_abs = latest.get("rate_1h_abs")
            if rate_pct is None and prev is not None and abs(float(prev.get("value") or 0.0)) > 1e-9:
                rate_pct = round((value - float(prev["value"])) / abs(float(prev["value"])) * 100.0, 2)
            if rate_abs is None and prev is not None:
                rate_abs = round(value - float(prev["value"]), 3)
            status, tone = "正常", "ok"
            kind = str(latest.get("kind") or "")
            if threshold is not None and value >= threshold:
                status, tone = "超限", "danger"
            elif threshold is not None and threshold > 0 and value >= threshold * 0.9:
                status, tone = "关注", "warn"
            elif "force" in kind and abs(float(rate_pct or 0.0)) >= 5.0:
                status, tone = "关注", "warn"
            elif ("settlement" in kind or "groundwater" in kind or "displacement" in kind or "crack" in kind) and abs(float(rate_abs or 0.0)) >= 0.25:
                status, tone = "关注", "warn"
            out.append({
                "sensor_id": sensor_id,
                "kind": latest.get("kind") or "",
                "unit": latest.get("unit") or "",
                "domain": latest.get("domain") or "deep_pit",
                "project_id": latest.get("project_id") or "default",
                "samples": len(parsed),
                "first_ts": parsed[0]["timestamp"],
                "last_ts": latest["timestamp"],
                "value": value,
                "threshold": threshold,
                "rate_1h_pct": rate_pct,
                "rate_1h_abs": rate_abs,
                "quality": latest.get("quality") or "good",
                "status": status,
                "tone": tone,
                "series": [{
                    "ts": float(x["timestamp"]), "value": float(x["value"]),
                    "quality": x.get("quality") or "good",
                } for x in parsed],
            })
        return out

    # ---------------- v1.24.0 IFC 导入台账 ----------------

    def save_ifc_import(self, result: dict[str, Any], filename: str = "", project_id: str = "default") -> dict[str, Any]:
        now = time.time()
        components = result.get("components") or []
        project_id = str(project_id or "default")
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO ifc_imports(project_id, filename, schema_name, project_name, entity_count, component_count, meta, created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (project_id, filename[:255], str(result.get("schema") or ""), str(result.get("project_name") or ""),
                 int(result.get("entity_count") or 0), len(components),
                 json.dumps({"storeys": result.get("storeys") or [], "counts": result.get("counts") or {},
                             "building_name": result.get("building_name") or ""}, ensure_ascii=False), now),
            )
            import_id = int(cur.lastrowid or 0)
            self.conn.execute("DELETE FROM ifc_components WHERE project_id=?", (project_id,))
            # 重新导入后清理不再存在的构件绑定，避免旧台账绑定到新模型同名构件
            self.conn.execute(
                "DELETE FROM bim_bindings WHERE project_id=? AND component_id NOT IN "
                "(SELECT component_id FROM ifc_components WHERE project_id=?)",
                (project_id, project_id),
            )
            for c in components:
                self.conn.execute(
                    "INSERT OR REPLACE INTO ifc_components(component_id, project_id, import_id, global_id, name, ifc_class, category, storey, data) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (str(c.get("component_id")), project_id, import_id, str(c.get("global_id") or ""), str(c.get("name") or ""),
                     str(c.get("ifc_class") or ""), str(c.get("category") or ""), str(c.get("storey") or ""),
                     json.dumps(c, ensure_ascii=False)),
                )
            self.conn.commit()
        return {"import_id": import_id, "filename": filename, "component_count": len(components),
                "created_at": now, "project_id": project_id}

    def list_ifc_imports(self, limit: int = 20, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute("SELECT * FROM ifc_imports WHERE project_id=? ORDER BY id DESC LIMIT ?",
                                         (project_id, int(limit))).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM ifc_imports ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["meta"] = json.loads(d.get("meta") or "{}")
                except Exception:  # noqa: BLE001
                    d["meta"] = {}
                out.append(d)
            return out

    def list_ifc_components(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute("SELECT * FROM ifc_components WHERE project_id=? ORDER BY category, name",
                                         (project_id,)).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM ifc_components ORDER BY category, name").fetchall()
            out = []
            for r in rows:
                try:
                    data = json.loads(r["data"] or "{}")
                except Exception:  # noqa: BLE001
                    data = {}
                data.setdefault("component_id", r["component_id"])
                data.setdefault("global_id", r["global_id"])
                data.setdefault("name", r["name"])
                data.setdefault("ifc_class", r["ifc_class"])
                data.setdefault("category", r["category"])
                data.setdefault("storey", r["storey"])
                data.setdefault("project_id", r["project_id"])
                out.append(data)
            return out

    def clear_ifc_imports(self, project_id: str | None = None) -> None:
        with self._lock:
            if project_id:
                self.conn.execute("DELETE FROM ifc_components WHERE project_id=?", (project_id,))
                self.conn.execute("DELETE FROM ifc_imports WHERE project_id=?", (project_id,))
                self.conn.execute("DELETE FROM bim_bindings WHERE project_id=?", (project_id,))
            else:
                self.conn.execute("DELETE FROM ifc_components")
                self.conn.execute("DELETE FROM ifc_imports")
                self.conn.execute("DELETE FROM bim_bindings")
            self.conn.commit()

    # ---------------- v1.24.0 隐患工单闭环 ----------------

    def create_work_order(self, title: str, alert_id: str = "", project_id: str = "default", priority: str = "medium",
                          assignee: str = "", due_at: float | None = None, notes: str = "",
                          source_type: str = "", source_id: str = "", evidence_before: str = "",
                          evidence_after: str = "") -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO work_orders(title, alert_id, project_id, priority, assignee, due_at, status, notes, "
                "source_type, source_id, evidence_before, evidence_after, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (title.strip() or "未命名隐患工单", alert_id, project_id or "default", priority, assignee, due_at,
                 "open", notes, source_type or "", source_id or "", evidence_before or "", evidence_after or "", now, now),
            )
            self.conn.commit()
            return self.get_work_order(int(cur.lastrowid or 0))  # type: ignore[return-value]

    def get_work_order(self, order_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM work_orders WHERE id=?", (int(order_id),)).fetchone()
            return dict(row) if row is not None else None

    def list_work_orders(self, status: str | None = None, alert_id: str | None = None,
                         project_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if status:
            where.append("status=?")
            args.append(status)
        if alert_id:
            where.append("alert_id=?")
            args.append(alert_id)
        if project_id:
            where.append("project_id=?")
            args.append(project_id)
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        args.append(int(limit))
        with self._lock:
            rows = self.conn.execute(f"SELECT * FROM work_orders{clause} ORDER BY id DESC LIMIT ?", tuple(args)).fetchall()  # nosec B608 - clause 仅静态 where 片段
            return [dict(r) for r in rows]

    def update_work_order(self, order_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        allowed = {"title", "project_id", "priority", "assignee", "due_at", "status", "notes",
                   "evidence_before", "evidence_after"}
        sets, args = [], []
        status = changes.get("status")
        if status is not None and status not in {"open", "in_progress", "closed"}:
            raise ValueError("invalid work order status")
        for k, v in changes.items():
            if k in allowed and (v is not None or k == "due_at"):
                sets.append(f"{k}=?")
                args.append(v)
        if not sets:
            raise ValueError("no updatable fields")
        now = time.time()
        sets.append("updated_at=?")
        args.append(now)
        if status == "closed":
            sets.append("closed_at=?")
            args.append(now)
        elif status is not None:
            sets.append("closed_at=NULL")
        args.append(int(order_id))
        with self._lock:
            cur = self.conn.execute(f"UPDATE work_orders SET {', '.join(sets)} WHERE id=?", tuple(args))  # nosec B608 - 列名来自 allowed 白名单
            if cur.rowcount == 0:
                raise KeyError(f"work order not found: {order_id}")
            self.conn.commit()
        return self.get_work_order(order_id)  # type: ignore[return-value]

    def verify_work_order(self, order_id: int, verified_by: str, notes: str = "",
                          evidence_after: str = "") -> dict[str, Any]:
        """CAPA 整改复核：填写复核人与复核说明后才置为 closed。"""
        order = self.get_work_order(order_id)
        if order is None:
            raise KeyError("工单不存在")
        if not str(verified_by or "").strip():
            raise ValueError("复核人不能为空")
        now = time.time()
        with self._lock:
            self.conn.execute(
                "UPDATE work_orders SET status='closed', verified_by=?, verified_at=?, notes=CASE WHEN ?!='' THEN ? ELSE notes END, "
                "evidence_after=CASE WHEN ?!='' THEN ? ELSE evidence_after END, closed_at=?, updated_at=? WHERE id=?",
                (verified_by.strip(), now, notes or "", notes or "", evidence_after or "", evidence_after or "", now, now, int(order_id)))
            self.conn.commit()
        return self.get_work_order(order_id)  # type: ignore[return-value]

    def work_order_stats(self, project_id: str | None = None) -> dict[str, Any]:
        where, args = "", []
        if project_id:
            where = " WHERE project_id=?"
            args = [project_id]
        with self._lock:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM work_orders" + where + " GROUP BY status", tuple(args)  # nosec B608 - where 仅固定静态片段
            ).fetchall()
            counts = {r["status"]: r["n"] for r in rows}
            overdue_sql = "SELECT COUNT(*) AS n FROM work_orders WHERE status!='closed' AND due_at IS NOT NULL AND due_at<?"
            oargs: list[Any] = [time.time()]
            if project_id:
                overdue_sql += " AND project_id=?"
                oargs.append(project_id)
            overdue = self.conn.execute(overdue_sql, tuple(oargs)).fetchone()["n"]
        return {"open": counts.get("open", 0), "in_progress": counts.get("in_progress", 0),
                "closed": counts.get("closed", 0), "active": counts.get("open", 0) + counts.get("in_progress", 0),
                "total": sum(counts.values()), "overdue": int(overdue)}

    # ---------------- v1.25.0 项目台账 / 多项目隔离 ----------------

    def _project_row(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["meta"] = json.loads(d.get("meta") or "{}")
        except Exception:  # noqa: BLE001
            d["meta"] = {}
        return d

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM projects ORDER BY (id='default') DESC, id").fetchall()
            return [self._project_row(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
            return self._project_row(row) if row is not None else None

    def upsert_project(self, project_id: str, name: str, code: str = "", location: str = "", owner: str = "",
                       status: str = "active", meta: dict[str, Any] | None = None) -> dict[str, Any]:
        if not project_id or not all(c.isalnum() or c in "-_" for c in project_id):
            raise ValueError("project id 只能包含字母/数字/中划线/下划线")
        if status not in {"active", "paused", "archived"}:
            raise ValueError("invalid project status")
        now = time.time()
        with self._lock:
            self.conn.execute(
                "INSERT INTO projects(id, name, code, location, owner, status, meta, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name, code=excluded.code, "
                "location=excluded.location, owner=excluded.owner, status=excluded.status, meta=excluded.meta, updated_at=excluded.updated_at",
                (project_id, name.strip() or project_id, code, location, owner, status,
                 json.dumps(meta or {}, ensure_ascii=False), now, now),
            )
            self.conn.commit()
            return self.get_project(project_id)  # type: ignore[return-value]

    # ---------------- v1.29.0 项目成员 ----------------

    def list_project_members(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM project_members WHERE project_id=? ORDER BY subject", (project_id,)).fetchall()
            return [dict(r) for r in rows]

    def get_project_member(self, project_id: str, subject: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM project_members WHERE project_id=? AND subject=?",
                                    (project_id, subject)).fetchone()
            return dict(row) if row is not None else None

    def upsert_project_member(self, project_id: str, subject: str, role: str = "viewer") -> dict[str, Any]:
        if role not in {"viewer", "operator", "safety_manager", "admin"}:
            raise ValueError("无效的项目角色")
        if not subject.strip():
            raise ValueError("subject 不能为空")
        now = time.time()
        with self._lock:
            self.conn.execute(
                "INSERT INTO project_members(project_id, subject, role, created_at, updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(project_id, subject) DO UPDATE SET role=excluded.role, updated_at=excluded.updated_at",
                (project_id, subject.strip(), role, now, now),
            )
            self.conn.commit()
            return self.get_project_member(project_id, subject.strip())  # type: ignore[return-value]

    def delete_project_member(self, project_id: str, subject: str) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM project_members WHERE project_id=? AND subject=?", (project_id, subject))
            self.conn.commit()
            return cur.rowcount > 0

    def member_project_ids(self, subject: str) -> set[str]:
        with self._lock:
            rows = self.conn.execute("SELECT project_id FROM project_members WHERE subject=?", (subject,)).fetchall()
            return {str(r["project_id"]) for r in rows}

    def member_project_roles(self, subject: str) -> dict[str, str]:
        """身份在项目成员表中的 {project_id: role} 映射（用于项目级写权限判断）。"""
        with self._lock:
            rows = self.conn.execute("SELECT project_id, role FROM project_members WHERE subject=?", (subject,)).fetchall()
            return {str(r["project_id"]): str(r["role"]) for r in rows}

    def delete_project(self, project_id: str) -> bool:
        if project_id == "default":
            raise ValueError("不能删除默认项目")
        with self._lock:
            refs = {}
            for table in ("alerts", "work_orders", "sensor_readings", "gb28181_channels", "ifc_components", "cameras", "project_members"):
                try:
                    refs[table] = int(self.conn.execute(
                        f"SELECT COUNT(*) AS n FROM {table} WHERE project_id=?", (project_id,)).fetchone()["n"])  # nosec B608 - table 为固定元组元素
                except Exception:  # noqa: BLE001
                    refs[table] = 0
            if any(refs.values()):
                detail = "、".join(f"{k} {v} 条" for k, v in refs.items() if v)
                raise ValueError(f"项目仍有关联数据（{detail}），请先归档/清理后再删除")
            cur = self.conn.execute("DELETE FROM projects WHERE id=?", (project_id,))
            self.conn.commit()
            return cur.rowcount > 0

    def project_summary(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            a = {r["status"]: r["n"] for r in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM alerts WHERE project_id=? GROUP BY status", (project_id,)).fetchall()}
            w = {r["status"]: r["n"] for r in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM work_orders WHERE project_id=? GROUP BY status", (project_id,)).fetchall()}
            domains = {r["domain"]: r["n"] for r in self.conn.execute(
                "SELECT domain, COUNT(*) AS n FROM alerts WHERE project_id=? GROUP BY domain", (project_id,)).fetchall()}
        return {"project_id": project_id, "alerts": {"pending": a.get("pending", 0), "confirmed": a.get("confirmed", 0),
                "in_progress": a.get("in_progress", 0), "closed": a.get("closed", 0), "active": sum(v for k, v in a.items() if k != "closed"),
                "total": sum(a.values()), "domains": domains},
                "work_orders": {"open": w.get("open", 0), "in_progress": w.get("in_progress", 0), "closed": w.get("closed", 0),
                "active": w.get("open", 0) + w.get("in_progress", 0), "total": sum(w.values())}}

    # ---------------- v1.25.0 GB/T 28181 通道台账 ----------------

    def list_gb28181_channels(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute("SELECT * FROM gb28181_channels WHERE project_id=? ORDER BY channel_id", (project_id,)).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM gb28181_channels ORDER BY project_id, channel_id").fetchall()
            return [dict(r) for r in rows]

    def get_gb28181_channel(self, channel_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM gb28181_channels WHERE channel_id=?", (channel_id,)).fetchone()
            return dict(row) if row is not None else None

    def upsert_gb28181_channel(self, channel_id: str, device_id: str, name: str = "", project_id: str = "default",
                               parent_id: str = "", gateway_host: str = "", gateway_port: int = 5060,
                               transport: str = "UDP", enabled: bool = True) -> dict[str, Any]:
        if not (len(channel_id) == 20 and channel_id.isdigit()):
            raise ValueError("GB/T 28181 通道编号须为 20 位数字")
        if not (len(device_id) == 20 and device_id.isdigit()):
            raise ValueError("GB/T 28181 设备编号须为 20 位数字")
        if parent_id and not (len(parent_id) == 20 and parent_id.isdigit()):
            raise ValueError("GB/T 28181 父设备编号须为 20 位数字")
        if transport.upper() not in {"UDP", "TCP"}:
            raise ValueError("transport 仅支持 UDP/TCP")
        if not (1 <= int(gateway_port) <= 65535):
            raise ValueError("gateway_port 超出范围")
        now = time.time()
        with self._lock:
            self.conn.execute(
                "INSERT INTO gb28181_channels(channel_id, project_id, name, device_id, parent_id, gateway_host, gateway_port, transport, enabled, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(channel_id) DO UPDATE SET project_id=excluded.project_id, name=excluded.name, "
                "device_id=excluded.device_id, parent_id=excluded.parent_id, gateway_host=excluded.gateway_host, "
                "gateway_port=excluded.gateway_port, transport=excluded.transport, enabled=excluded.enabled, updated_at=excluded.updated_at",
                (channel_id, project_id or "default", name or channel_id, device_id, parent_id, gateway_host,
                 int(gateway_port), transport.upper(), 1 if enabled else 0, now, now),
            )
            self.conn.commit()
            return self.get_gb28181_channel(channel_id)  # type: ignore[return-value]

    def heartbeat_gb28181_channel(self, channel_id: str, ts: float | None = None) -> dict[str, Any] | None:
        now = float(ts if ts is not None else time.time())
        with self._lock:
            cur = self.conn.execute("UPDATE gb28181_channels SET last_heartbeat=?, updated_at=? WHERE channel_id=?", (now, now, channel_id))
            if cur.rowcount == 0:
                return None
            self.conn.commit()
            return self.get_gb28181_channel(channel_id)

    def delete_gb28181_channel(self, channel_id: str) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM gb28181_channels WHERE channel_id=?", (channel_id,))
            self.conn.commit()
            return cur.rowcount > 0

    # ---------------- v1.27.0 IFC 构件绑定 ----------------

    @staticmethod
    def _json_list(raw: Any) -> list[str]:
        try:
            v = json.loads(raw or "[]")
            return [str(x) for x in v] if isinstance(v, list) else []
        except Exception:  # noqa: BLE001
            return []

    def list_bim_bindings(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute("SELECT * FROM bim_bindings WHERE project_id=? ORDER BY component_id", (project_id,)).fetchall()
            else:
                rows = self.conn.execute("SELECT * FROM bim_bindings ORDER BY project_id, component_id").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["sensor_ids"] = self._json_list(d.get("sensor_ids"))
                d["camera_ids"] = self._json_list(d.get("camera_ids"))
                d["risk_rules"] = self._json_list(d.get("risk_rules"))
                out.append(d)
            return out

    def get_bim_binding(self, component_id: str, project_id: str = "default") -> dict[str, Any] | None:
        for b in self.list_bim_bindings(project_id=project_id or "default"):
            if b["component_id"] == component_id:
                return b
        return None

    def set_bim_binding(self, component_id: str, sensor_ids: list[str] | None = None,
                        camera_ids: list[str] | None = None, risk_rules: list[str] | None = None,
                        actor: str = "api", project_id: str = "default") -> dict[str, Any]:
        if not component_id or len(component_id) > 200:
            raise ValueError("component_id 非法")
        project_id = str(project_id or "default")
        def clean(xs: list[str] | None) -> list[str]:
            out: list[str] = []
            for x in xs or []:
                sx = str(x).strip()
                if sx and sx not in out:
                    out.append(sx[:120])
            if len(out) > 100:
                raise ValueError("绑定项数量超过 100")
            return out
        now = time.time()
        vals = (json.dumps(clean(sensor_ids), ensure_ascii=False), json.dumps(clean(camera_ids), ensure_ascii=False),
                json.dumps(clean(risk_rules), ensure_ascii=False), now, actor)
        with self._lock:
            self.conn.execute(
                "INSERT INTO bim_bindings(component_id, project_id, sensor_ids, camera_ids, risk_rules, updated_at, actor) "
                "VALUES(?,?,?,?,?,?,?) ON CONFLICT(component_id, project_id) DO UPDATE SET sensor_ids=excluded.sensor_ids, "
                "camera_ids=excluded.camera_ids, risk_rules=excluded.risk_rules, updated_at=excluded.updated_at, actor=excluded.actor",
                (component_id, project_id, *vals),
            )
            self.conn.commit()
        return self.get_bim_binding(component_id, project_id=project_id)  # type: ignore[return-value]

    def delete_bim_binding(self, component_id: str, project_id: str = "default") -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM bim_bindings WHERE component_id=? AND project_id=?",
                                    (component_id, project_id or "default"))
            self.conn.commit()
            return cur.rowcount > 0

    # ---------------- v1.27.0 数据保留清理 ----------------

    def get_project_retention(self, project_id: str) -> dict[str, Any]:
        pid = project_id or "default"
        with self._lock:
            row = self.conn.execute("SELECT * FROM project_retention WHERE project_id=?", (pid,)).fetchone()
        if row is not None:
            return dict(row)
        return {"project_id": pid, "days_alerts": 90, "days_sensors": 180, "days_audit": 365, "days_evidence": 90,
                "updated_at": None, "inherited": True}

    def set_project_retention(self, project_id: str, days_alerts: int = 90, days_sensors: int = 180,
                              days_audit: int = 365, days_evidence: int = 90) -> dict[str, Any]:
        pid = project_id or "default"
        vals = [int(days_alerts), int(days_sensors), int(days_audit), int(days_evidence)]
        if any(v < 1 or v > 3650 for v in vals):
            raise ValueError("保留天数须在 1-3650")
        now = time.time()
        with self._lock:
            self.conn.execute(
                "INSERT INTO project_retention(project_id, days_alerts, days_sensors, days_audit, days_evidence, updated_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(project_id) DO UPDATE SET days_alerts=excluded.days_alerts, "
                "days_sensors=excluded.days_sensors, days_audit=excluded.days_audit, days_evidence=excluded.days_evidence, updated_at=excluded.updated_at",
                (pid, vals[0], vals[1], vals[2], vals[3], now))
            self.conn.commit()
        out = self.get_project_retention(pid)
        out["inherited"] = False
        return out

    def record_regulatory_submission(self, *, submission_id: str, project_id: str, endpoint: str,
                                     status: str, submitted: bool, http_status: int | None,
                                     record_count: int, receipt: str = "", detail: str = "",
                                     created_by: str = "") -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                """INSERT INTO regulatory_submissions(
                       submission_id, project_id, endpoint, status, submitted, http_status,
                       record_count, receipt, detail, created_by, created_at
                   ) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (str(submission_id), str(project_id or "default"), str(endpoint), str(status),
                 1 if submitted else 0, http_status, int(record_count), str(receipt or "")[:4000],
                 str(detail or "")[:1000], str(created_by or ""), now),
            )
            self.conn.commit()
            row_id = int(cur.lastrowid or 0)
        return self.get_regulatory_submission(row_id) or {}

    def get_regulatory_submission(self, row_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM regulatory_submissions WHERE id=?", (int(row_id),)).fetchone()
        return self._regulatory_row(row) if row is not None else None

    @staticmethod
    def _regulatory_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["submitted"] = bool(d.get("submitted"))
        return d

    def list_regulatory_submissions(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        lim = max(1, min(200, int(limit or 50)))
        with self._lock:
            if project_id:
                rows = self.conn.execute(
                    "SELECT * FROM regulatory_submissions WHERE project_id=? ORDER BY id DESC LIMIT ?",
                    (project_id, lim),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM regulatory_submissions ORDER BY id DESC LIMIT ?", (lim,),
                ).fetchall()
        return [self._regulatory_row(r) for r in rows]

    def cleanup_retention(self, days_alerts: int = 90, days_sensors: int = 180, days_audit: int = 365,
                          days_evidence: int = 90, dry_run: bool = True,
                          project_id: str | None = None) -> dict[str, Any]:
        """按保留天数清理历史数据；默认 dry-run 只统计不删除。传 project_id 时只清理该项目可归属的数据。"""
        now = time.time()
        cut_alerts = max(0, now - max(1, int(days_alerts)) * 86400)
        cut_sensors = max(0, now - max(1, int(days_sensors)) * 86400)
        cut_audit = max(0, now - max(1, int(days_audit)) * 86400)
        cut_evidence = max(0, now - max(1, int(days_evidence)) * 86400)
        pid = project_id or None
        out: dict[str, Any] = {"dry_run": bool(dry_run), "project_id": pid or "",
                               "cutoffs": {"alerts_closed": cut_alerts, "sensor_readings": cut_sensors,
                                           "audit_log": cut_audit, "alert_evidence": cut_evidence},
                               "counts": {}, "deleted": False}
        plan: list[tuple[str, str, str, tuple[Any, ...]]] = []
        with self._lock:
            if pid:
                alert_count_sql = "SELECT COUNT(*) AS n FROM alerts WHERE status='closed' AND updated_at<? AND project_id=?"
                alert_del_sql = "DELETE FROM alerts WHERE status='closed' AND updated_at<? AND project_id=?"
                ev_count_sql = ("SELECT COUNT(*) AS n FROM alert_evidence WHERE ts<? AND alert_id IN "
                                "(SELECT id FROM alerts WHERE project_id=?)")
                ev_del_sql = ("DELETE FROM alert_evidence WHERE ts<? AND alert_id IN "
                              "(SELECT id FROM alerts WHERE project_id=?)")
                audit_count_sql = "SELECT COUNT(*) AS n FROM audit_log WHERE ts<? AND project_id=?"
                audit_del_sql = "DELETE FROM audit_log WHERE ts<? AND project_id=?"
                sensor_count_sql = "SELECT COUNT(*) AS n FROM sensor_readings WHERE timestamp<? AND project_id=?"
                sensor_del_sql = "DELETE FROM sensor_readings WHERE timestamp<? AND project_id=?"
                plan = [
                    ("alerts_closed", alert_count_sql, alert_del_sql, (cut_alerts, pid)),
                    ("sensor_readings", sensor_count_sql, sensor_del_sql, (cut_sensors, pid)),
                    ("audit_log", audit_count_sql, audit_del_sql, (cut_audit, pid)),
                    ("alert_evidence", ev_count_sql, ev_del_sql, (cut_evidence, pid)),
                ]
                out["note"] = "按项目清理：仅处理该项目归属的告警/监测/审计/证据。"
            else:
                plan = [
                    ("alerts_closed", "SELECT COUNT(*) AS n FROM alerts WHERE status='closed' AND updated_at<?",
                     "DELETE FROM alerts WHERE status='closed' AND updated_at<?", (cut_alerts,)),
                    ("sensor_readings", "SELECT COUNT(*) AS n FROM sensor_readings WHERE timestamp<?",
                     "DELETE FROM sensor_readings WHERE timestamp<?", (cut_sensors,)),
                    ("audit_log", "SELECT COUNT(*) AS n FROM audit_log WHERE ts<?",
                     "DELETE FROM audit_log WHERE ts<?", (cut_audit,)),
                    ("alert_evidence", "SELECT COUNT(*) AS n FROM alert_evidence WHERE ts<?",
                     "DELETE FROM alert_evidence WHERE ts<?", (cut_evidence,)),
                ]
            for key, count_sql, del_sql, params in plan:
                cnt = int(self.conn.execute(count_sql, params).fetchone()["n"])
                out["counts"][key] = cnt
                if not dry_run and cnt:
                    self.conn.execute(del_sql, params)
            if not dry_run:
                self.conn.execute("DELETE FROM alert_evidence WHERE alert_id NOT IN (SELECT id FROM alerts)")
                self.conn.commit()
                out["deleted"] = True
            else:
                existing_orphans = int(self.conn.execute(
                    "SELECT COUNT(*) AS n FROM alert_evidence WHERE alert_id NOT IN (SELECT id FROM alerts)").fetchone()["n"])
                doomed_evidence = int(self.conn.execute(
                    "SELECT COUNT(*) AS n FROM alert_evidence WHERE alert_id IN "
                    "(SELECT id FROM alerts WHERE status='closed' AND updated_at<?)", (cut_alerts,)).fetchone()["n"])
                out["counts"]["orphan_evidence"] = existing_orphans + doomed_evidence
        return out

    def _table_exists(self, name: str) -> bool:
        row = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        return row is not None

    # ---------------- v1.30.0 人员/证书/培训（R-27） ----------------

    PERSONNEL_COLS = {"project_id", "name", "role_type", "team", "phone", "id_card_last4", "status"}
    CERT_COLS = {"project_id", "personnel_id", "cert_type", "cert_no", "issued_at", "expires_at", "status", "note"}
    TRAINING_COLS = {"project_id", "personnel_id", "training_type", "title", "trained_at", "trainer", "hours", "evidence_note"}
    INSPECTION_COLS = {"project_id", "template_code", "title", "inspector", "location", "status", "signature", "findings_count", "inspected_at"}
    INSPECTION_ITEM_COLS = {"inspection_id", "criterion", "severity", "result", "action_taken", "corrected_at", "note"}
    HAZARD_COLS = {"project_id", "title", "category", "likelihood", "severity", "risk_score", "risk_level", "controls",
                   "residual_likelihood", "residual_severity", "residual_score", "residual_level", "status", "source_type", "source_id"}
    PERMIT_COLS = {"project_id", "permit_type", "title", "location", "applicant", "approver", "valid_from", "valid_to", "status", "conditions"}
    INCIDENT_COLS = {"project_id", "title", "level", "location", "occurred_at", "description", "timeline", "root_cause",
                     "corrective_actions", "status"}

    _HSE_TABLES = {"personnel", "certificates", "training_records", "inspections", "hazards",
                   "work_permits", "incidents"}

    def _safe_hse_table(self, table: str) -> str:
        if table not in self._HSE_TABLES:
            raise ValueError(f"unsupported HSE table: {table}")
        return table

    def _hse_row(self, table: str, row_id: int) -> dict[str, Any] | None:
        table = self._safe_hse_table(table)
        with self._lock:
            row = self.conn.execute(f"SELECT * FROM {table} WHERE id=?", (int(row_id),)).fetchone()  # nosec B608 - table 已过白名单
        if row is None:
            return None
        d = dict(row)
        for k in ("timeline",):
            if k in d and isinstance(d[k], str):
                try:
                    d[k] = json.loads(d[k] or "[]")
                except Exception:  # noqa: BLE001
                    d[k] = []
        if table == "certificates":
            d["state"] = self._cert_state(d.get("expires_at"))
            d["cert_state"] = d["state"]
        return d

    def _hse_insert(self, table: str, data: dict[str, Any], cols: set[str]) -> int:
        table = self._safe_hse_table(table)
        clean = {k: v for k, v in data.items() if k in cols and v is not None}
        now = time.time()
        clean.setdefault("created_at", now)
        if table != "training_records":
            clean.setdefault("updated_at", now)
        keys = list(clean)
        with self._lock:
            cur = self.conn.execute(
                f"INSERT INTO {table}({', '.join(keys)}) VALUES({', '.join('?' for _ in keys)})",  # nosec B608 - table/列名均已白名单
                tuple(clean[k] for k in keys))
            self.conn.commit()
            return int(cur.lastrowid or 0)

    def _hse_update(self, table: str, row_id: int, changes: dict[str, Any], cols: set[str]) -> dict[str, Any]:
        table = self._safe_hse_table(table)
        clean = {k: v for k, v in changes.items() if k in cols and v is not None}
        if not clean:
            raise ValueError("no updatable fields")
        clean["updated_at"] = time.time()
        keys = list(clean)
        with self._lock:
            cur = self.conn.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in keys)} WHERE id=?",  # nosec B608 - table/列名均已白名单
                                    tuple(clean[k] for k in keys) + (int(row_id),))
            if cur.rowcount == 0:
                raise KeyError("记录不存在")
            self.conn.commit()
        return self._hse_row(table, row_id)  # type: ignore[return-value]

    @staticmethod
    def _cert_state(expires_at: Any, now: float | None = None, days: int = 30) -> str:
        if expires_at in (None, ""):
            return "valid"
        ts = float(expires_at)
        now = time.time() if now is None else now
        if ts < now:
            return "expired"
        if ts <= now + max(1, int(days)) * 86400:
            return "expiring"
        return "valid"

    def create_personnel(self, project_id: str, name: str, role_type: str = "worker", team: str = "", phone: str = "",
                         id_card_last4: str = "") -> dict[str, Any]:
        if not str(name or "").strip():
            raise ValueError("姓名不能为空")
        rid = self._hse_insert("personnel", {"project_id": project_id or "default", "name": name.strip(),
                                "role_type": role_type or "worker", "team": team or "", "phone": phone or "",
                                "id_card_last4": str(id_card_last4 or "")[-4:], "status": "active"}, self.PERSONNEL_COLS)
        return self._hse_row("personnel", rid)  # type: ignore[return-value]

    def list_personnel(self, project_id: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)  # noqa: E702
        if status:
            where.append("status=?"); args.append(status)  # noqa: E702
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            rows = [dict(r) for r in self.conn.execute(f"SELECT * FROM personnel{clause} ORDER BY id DESC", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段
            certs = [dict(r) for r in self.conn.execute("SELECT * FROM certificates ORDER BY expires_at").fetchall()]
        by_person: dict[int, list[dict[str, Any]]] = {}
        for c in certs:
            c["state"] = self._cert_state(c.get("expires_at"))
            by_person.setdefault(int(c["personnel_id"]), []).append(c)
        for p in rows:
            p["certificates"] = by_person.get(int(p["id"]), [])
            p["cert_worst"] = next((c["state"] for c in p["certificates"] if c["state"] in {"expired", "expiring"}), "valid")
        return rows

    def add_certificate(self, personnel_id: int, cert_type: str = "other", cert_no: str = "", issued_at: float | None = None,
                        expires_at: float | None = None, note: str = "") -> dict[str, Any]:
        person = self._hse_row("personnel", personnel_id)
        if person is None:
            raise KeyError("人员不存在")
        rid = self._hse_insert("certificates", {"project_id": person["project_id"], "personnel_id": int(personnel_id),
                                "cert_type": cert_type or "other", "cert_no": cert_no or "", "issued_at": issued_at,
                                "expires_at": expires_at, "status": "valid", "note": note or ""}, self.CERT_COLS)
        return self._hse_row("certificates", rid)  # type: ignore[return-value]

    def list_certificates(self, project_id: str | None = None, personnel_id: int | None = None, days: int = 30) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)  # noqa: E702
        if personnel_id:
            where.append("personnel_id=?"); args.append(int(personnel_id))  # noqa: E702
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            rows = [dict(r) for r in self.conn.execute(f"SELECT * FROM certificates{clause} ORDER BY expires_at", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段
            people = {int(r["id"]): r["name"] for r in self.conn.execute("SELECT id, name FROM personnel").fetchall()}
        for r in rows:
            r["state"] = self._cert_state(r.get("expires_at"), days=days)
            r["person_name"] = people.get(int(r["personnel_id"]), "")
        return rows

    def get_certificate(self, cert_id: int) -> dict[str, Any] | None:
        d = self._hse_row("certificates", cert_id)
        if d is not None:
            d["state"] = self._cert_state(d.get("expires_at"))
        return d

    def delete_certificate(self, cert_id: int) -> bool:
        with self._lock:
            cur = self.conn.execute("DELETE FROM certificates WHERE id=?", (int(cert_id),))
            self.conn.commit()
            return cur.rowcount > 0

    def add_training(self, personnel_id: int, training_type: str = "three_level", title: str = "",
                     trained_at: float | None = None, trainer: str = "", hours: float = 0.0,
                     evidence_note: str = "") -> dict[str, Any]:
        person = self._hse_row("personnel", personnel_id)
        if person is None:
            raise KeyError("人员不存在")
        rid = self._hse_insert("training_records", {"project_id": person["project_id"], "personnel_id": int(personnel_id),
                                "training_type": training_type or "three_level", "title": title or training_type,
                                "trained_at": float(trained_at or time.time()), "trainer": trainer or "",
                                "hours": float(hours or 0), "evidence_note": evidence_note or ""}, self.TRAINING_COLS)
        return self._hse_row("training_records", rid)  # type: ignore[return-value]

    def list_training(self, project_id: str | None = None, personnel_id: int | None = None) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)  # noqa: E702
        if personnel_id:
            where.append("personnel_id=?"); args.append(int(personnel_id))  # noqa: E702
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        with self._lock:
            return [dict(r) for r in self.conn.execute(f"SELECT * FROM training_records{clause} ORDER BY trained_at DESC", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段

    def personnel_summary(self, project_id: str | None = None, days: int = 30) -> dict[str, Any]:
        people = self.list_personnel(project_id=project_id)
        certs = self.list_certificates(project_id=project_id, days=days)
        return {"total": len(people), "active": sum(1 for p in people if p.get("status") == "active"),
                "certificates": {"total": len(certs), "expired": sum(1 for c in certs if c["state"] == "expired"),
                                 "expiring": sum(1 for c in certs if c["state"] == "expiring")},
                "expiring_soon": [c for c in certs if c["state"] in {"expired", "expiring"}][:20]}

    # ---------------- v1.30.0 HSE：巡检/危险源/作业票/事故（R-28） ----------------

    @staticmethod
    def risk_level_of(score: int) -> str:
        score = int(score)
        return "high" if score >= 15 else ("medium" if score >= 8 else "low")

    def create_inspection(self, project_id: str, title: str, template_code: str = "general", inspector: str = "",
                          location: str = "", items: list[dict[str, Any]] | None = None, signature: str = "",
                          inspected_at: float | None = None) -> dict[str, Any]:
        if not str(title or "").strip():
            raise ValueError("巡检标题不能为空")
        clean = [i for i in (items or []) if isinstance(i, dict) and str(i.get("criterion") or "").strip()]
        fails = sum(1 for i in clean if str(i.get("result") or "pass") != "pass")
        iid = self._hse_insert("inspections", {"project_id": project_id or "default", "template_code": template_code or "general",
                                "title": title.strip(), "inspector": inspector or "", "location": location or "", "status": "submitted",
                                "signature": signature or "", "findings_count": fails, "inspected_at": float(inspected_at or time.time())},
                                self.INSPECTION_COLS)
        with self._lock:
            for it in clean:
                self.conn.execute(
                    "INSERT INTO inspection_items(inspection_id, criterion, severity, result, action_taken, corrected_at, note) VALUES(?,?,?,?,?,?,?)",
                    (iid, str(it.get("criterion")).strip(), str(it.get("severity") or "minor"), str(it.get("result") or "pass"),
                     str(it.get("action_taken") or ""), it.get("corrected_at"), str(it.get("note") or "")))
            self.conn.commit()
        return self.get_inspection(iid)  # type: ignore[return-value]

    def get_inspection(self, inspection_id: int) -> dict[str, Any] | None:
        d = self._hse_row("inspections", inspection_id)
        if d is None:
            return None
        with self._lock:
            items = [dict(r) for r in self.conn.execute("SELECT * FROM inspection_items WHERE inspection_id=? ORDER BY id", (int(inspection_id),)).fetchall()]
        d["items"] = items
        return d

    def list_inspections(self, project_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        args: list[Any] = []
        clause = ""
        if project_id:
            clause = " WHERE project_id=?"; args.append(project_id)  # noqa: E702
        args.append(int(limit))
        with self._lock:
            rows = [dict(r) for r in self.conn.execute(f"SELECT * FROM inspections{clause} ORDER BY inspected_at DESC, id DESC LIMIT ?", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段
        return rows

    def create_hazard(self, project_id: str, title: str, category: str = "", likelihood: int = 3, severity: int = 3,
                      controls: str = "", source_type: str = "manual", source_id: str = "") -> dict[str, Any]:
        if not str(title or "").strip():
            raise ValueError("危险源标题不能为空")
        lk, sv = int(likelihood), int(severity)
        if not (1 <= lk <= 5 and 1 <= sv <= 5):
            raise ValueError("likelihood/severity 须在 1-5")
        score = lk * sv
        hid = self._hse_insert("hazards", {"project_id": project_id or "default", "title": title.strip(), "category": category or "",
                                "likelihood": lk, "severity": sv, "risk_score": score, "risk_level": self.risk_level_of(score),
                                "controls": controls or "", "status": "open", "source_type": source_type or "manual", "source_id": source_id or ""},
                                self.HAZARD_COLS)
        return self._hse_row("hazards", hid)  # type: ignore[return-value]

    def list_hazards(self, project_id: str | None = None, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)  # noqa: E702
        if status:
            where.append("status=?"); args.append(status)  # noqa: E702
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self.conn.execute(f"SELECT * FROM hazards{clause} ORDER BY risk_score DESC, id DESC LIMIT ?", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段

    def update_hazard(self, hid: int, changes: dict[str, Any]) -> dict[str, Any]:
        cur = self._hse_row("hazards", hid)
        if cur is None:
            raise KeyError("危险源不存在")
        lk = int(changes.get("likelihood", cur["likelihood"])); sv = int(changes.get("severity", cur["severity"]))  # noqa: E702
        if not (1 <= lk <= 5 and 1 <= sv <= 5):
            raise ValueError("likelihood/severity 须在 1-5")
        if "status" in changes and changes["status"] not in {None, "open", "controlled", "closed"}:
            raise ValueError("status 须为 open/controlled/closed")
        changes = {**changes, "likelihood": lk, "severity": sv, "risk_score": lk * sv, "risk_level": self.risk_level_of(lk * sv)}
        return self._hse_update("hazards", hid, changes, self.HAZARD_COLS - {"project_id"})

    def create_permit(self, project_id: str, permit_type: str, title: str, location: str = "", applicant: str = "",
                      approver: str = "", valid_from: float | None = None, valid_to: float | None = None,
                      conditions: str = "") -> dict[str, Any]:
        if permit_type not in {"hot_work", "confined_space", "height", "lifting", "excavation", "electrical"}:
            raise ValueError("无效的作业票类型")
        vf = float(valid_from or time.time()); vt = float(valid_to or (vf + 8 * 3600))  # noqa: E702
        if vt <= vf:
            raise ValueError("valid_to 必须晚于 valid_from")
        pid = self._hse_insert("work_permits", {"project_id": project_id or "default", "permit_type": permit_type, "title": title or permit_type,
                                "location": location or "", "applicant": applicant or "", "approver": approver or "",
                                "valid_from": vf, "valid_to": vt, "status": "pending", "conditions": conditions or ""}, self.PERMIT_COLS)
        return self._hse_row("work_permits", pid)  # type: ignore[return-value]

    def list_permits(self, project_id: str | None = None, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if project_id:
            where.append("project_id=?"); args.append(project_id)  # noqa: E702
        if status:
            where.append("status=?"); args.append(status)  # noqa: E702
        clause = (" WHERE " + " AND ".join(where)) if where else ""
        args.append(int(limit))
        with self._lock:
            return [dict(r) for r in self.conn.execute(f"SELECT * FROM work_permits{clause} ORDER BY id DESC LIMIT ?", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段

    def decide_permit(self, pid: int, decision: str, approver: str = "", conditions: str | None = None) -> dict[str, Any]:
        if decision not in {"approve", "reject", "revoke"}:
            raise ValueError("decision 须为 approve/reject/revoke")
        cur = self._hse_row("work_permits", pid)
        if cur is None:
            raise KeyError("作业票不存在")
        status = {"approve": "approved", "reject": "rejected", "revoke": "revoked"}[decision]
        return self._hse_update("work_permits", pid, {"status": status, "approver": approver or cur.get("approver") or "",
                                                      "conditions": conditions if conditions is not None else cur.get("conditions") or ""},
                                self.PERMIT_COLS - {"project_id"})

    def create_incident(self, project_id: str, title: str, level: str = "near_miss", location: str = "",
                        occurred_at: float | None = None, description: str = "",
                        timeline: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        if level not in {"near_miss", "minor", "major", "fatal"}:
            raise ValueError("无效的事故等级")
        if not str(title or "").strip():
            raise ValueError("事故标题不能为空")
        iid = self._hse_insert("incidents", {"project_id": project_id or "default", "title": title.strip(), "level": level,
                                "location": location or "", "occurred_at": float(occurred_at or time.time()), "description": description or "",
                                "timeline": json.dumps(timeline or [], ensure_ascii=False), "status": "open"}, self.INCIDENT_COLS)
        return self._hse_row("incidents", iid)  # type: ignore[return-value]

    def list_incidents(self, project_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        args: list[Any] = []
        clause = ""
        if project_id:
            clause = " WHERE project_id=?"; args.append(project_id)  # noqa: E702
        args.append(int(limit))
        with self._lock:
            rows = [dict(r) for r in self.conn.execute(f"SELECT * FROM incidents{clause} ORDER BY occurred_at DESC, id DESC LIMIT ?", tuple(args)).fetchall()]  # nosec B608 - clause 仅静态 where 片段
        for d in rows:
            try:
                d["timeline"] = json.loads(d.get("timeline") or "[]")
            except Exception:  # noqa: BLE001
                d["timeline"] = []
        return rows

    def update_incident(self, iid: int, changes: dict[str, Any]) -> dict[str, Any]:
        if self._hse_row("incidents", iid) is None:
            raise KeyError("事故记录不存在")
        if "status" in changes and changes["status"] not in {None, "open", "investigating", "closed"}:
            raise ValueError("status 须为 open/investigating/closed")
        if "level" in changes and changes["level"] not in {None, "near_miss", "minor", "major", "fatal"}:
            raise ValueError("无效的事故等级")
        if "timeline" in changes and changes["timeline"] is not None and not isinstance(changes["timeline"], list):
            raise ValueError("timeline 须为数组")
        if isinstance(changes.get("timeline"), list):
            changes = {**changes, "timeline": json.dumps(changes["timeline"], ensure_ascii=False)}
        return self._hse_update("incidents", iid, changes, self.INCIDENT_COLS - {"project_id"})

    def expiring_certificates(self, days: int = 30, project_id: str | None = None) -> list[dict[str, Any]]:
        return [c for c in self.list_certificates(project_id=project_id, days=days) if c["state"] in {"expired", "expiring"}]

    def audit(self, actor: str, action: str, resource_type: str = "", resource_id: str = "",
              detail: Any = None, trace_id: str = "", project_id: str = "") -> int:
        detail_text = detail if isinstance(detail, str) else json.dumps(detail or {}, ensure_ascii=False, default=str)
        now = time.time()
        if not project_id and isinstance(detail, dict):
            project_id = str(detail.get("project_id") or "")
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO audit_log(ts, actor, action, resource_type, resource_id, detail, trace_id, project_id) VALUES (?,?,?,?,?,?,?,?)",
                (now, str(actor or "system"), str(action), str(resource_type), str(resource_id), detail_text,
                 str(trace_id or ""), str(project_id or "")),
            )
            self.conn.commit()
            row_id = int(cur.lastrowid or 0)
        self._mirror("audit", {"ts": now, "actor": actor, "action": action, "resource_type": resource_type,
                               "resource_id": resource_id, "detail": detail, "trace_id": trace_id})
        return row_id

    def record_config_version(self, actor: str, payload: Any) -> int:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO config_versions(ts, actor, payload) VALUES (?,?,?)",
                (now, str(actor or "admin"), json.dumps(payload, ensure_ascii=False, default=str)),
            )
            self.conn.commit()
            row_id = int(cur.lastrowid or 0)
        self._mirror("config_version", {"ts": now, "actor": actor, "payload": payload})
        return row_id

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

    def list_audit(self, limit: int = 100, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if project_id:
                rows = self.conn.execute(
                    "SELECT * FROM audit_log WHERE project_id=? ORDER BY id DESC LIMIT ?",
                    (project_id, max(1, min(1000, int(limit or 100)))),
                ).fetchall()
            else:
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

    # ---------- 告警证据快照 / 生命周期证据链 ----------
    def add_evidence(self, alert_id: str, kind: str, payload: Any, ts: float | None = None, keep: int = 12) -> int:
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO alert_evidence(alert_id, ts, kind, payload) VALUES (?,?,?,?)",
                (str(alert_id), float(ts if ts is not None else time.time()), str(kind or "frame"),
                 json.dumps(payload or {}, ensure_ascii=False, default=str)),
            )
            self.conn.execute(
                """DELETE FROM alert_evidence WHERE alert_id=? AND id NOT IN (
                       SELECT id FROM alert_evidence WHERE alert_id=? ORDER BY id DESC LIMIT ?
                   )""",
                (str(alert_id), str(alert_id), max(1, int(keep))),
            )
            self.conn.commit()
            row_id = int(cur.lastrowid or 0)
        self._mirror("evidence", {"alert_id": alert_id, "ts": ts if ts is not None else time.time(),
                                   "kind": kind, "payload": payload})
        return row_id

    def list_evidence(self, alert_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM alert_evidence WHERE alert_id=? ORDER BY id ASC", (str(alert_id),)
            ).fetchall()
        rows = rows[-max(1, min(100, int(limit or 20))):]
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            try:
                d["payload"] = json.loads(d.get("payload") or "{}")
            except (TypeError, ValueError):
                pass
            out.append(d)
        return out

    def latest_evidence(self, alert_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM alert_evidence WHERE alert_id=? ORDER BY id DESC LIMIT 1",
                (str(alert_id),),
            ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["payload"] = json.loads(d.get("payload") or "{}")
        except (TypeError, ValueError):
            d["payload"] = {}
        return d

    def resource_audit(self, resource_id: str, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM audit_log WHERE resource_id=? ORDER BY id ASC LIMIT ?",
                (str(resource_id), max(1, min(500, int(limit or 100)))),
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

    def sensor_series_around(self, sensor_id: str, center_ts: float, window_s: float = 3600.0, limit: int = 1000,
                             project_id: str | None = None) -> list[dict[str, Any]]:
        lo, hi = float(center_ts) - float(window_s), float(center_ts) + float(window_s)
        sql = """SELECT * FROM sensor_readings WHERE sensor_id=? AND timestamp BETWEEN ? AND ?"""
        args: list[Any] = [str(sensor_id), lo, hi]
        if project_id:
            sql += " AND project_id=?"
            args.append(str(project_id))
        sql += " ORDER BY timestamp ASC LIMIT ?"
        args.append(max(1, min(5000, int(limit or 1000))))
        with self._lock:
            rows = self.conn.execute(sql, args).fetchall()
        out = []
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
                "project_id": r["project_id"],
            })
            out.append(payload)
        return out

    # ---------- 设备 / 摄像头 / 网关资产台账与心跳 ----------
    def ensure_assets(self, defaults: list[dict[str, Any]]) -> int:
        inserted = 0
        now = time.time()
        with self._lock:
            for a in defaults or []:
                cur = self.conn.execute(
                    """INSERT OR IGNORE INTO assets(id, name, kind, domain, location, last_heartbeat, meta, created_at)
                       VALUES (?,?,?,?,?,?,?,?)""",
                    (str(a["id"]), str(a.get("name") or a["id"]), str(a.get("kind") or "sensor"),
                     str(a.get("domain") or "deep_pit"), str(a.get("location") or ""),
                     float(a.get("last_heartbeat", now)), json.dumps(a.get("meta") or {}, ensure_ascii=False, default=str), now),
                )
                inserted += cur.rowcount
            self.conn.commit()
        return inserted

    @staticmethod
    def _asset_row(row: sqlite3.Row, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        d = dict(row)
        try:
            d["meta"] = json.loads(d.get("meta") or "{}")
        except (TypeError, ValueError):
            d["meta"] = {}
        age = max(0.0, now - float(d.get("last_heartbeat") or 0))
        d["heartbeat_age_s"] = round(age, 1)
        if age <= 300:
            d["status"], d["status_label"] = "online", "在线"
        elif age <= 900:
            d["status"], d["status_label"] = "stale", "心跳延迟"
        else:
            d["status"], d["status_label"] = "offline", "离线"
        return d

    def list_assets(self, kind: str | None = None, domain: str | None = None, status: str | None = None) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock:
            rows = self.conn.execute("SELECT * FROM assets ORDER BY kind, domain, id").fetchall()
        items = [self._asset_row(r, now) for r in rows]
        if kind:
            items = [a for a in items if a["kind"] == kind]
        if domain:
            items = [a for a in items if a["domain"] == domain]
        if status:
            items = [a for a in items if a["status"] == status]
        return items

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM assets WHERE id=?", (str(asset_id),)).fetchone()
        return None if row is None else self._asset_row(row)

    def heartbeat(self, asset_id: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            row = self.conn.execute("SELECT * FROM assets WHERE id=?", (str(asset_id),)).fetchone()
            if row is None:
                raise KeyError(f"asset not found: {asset_id}")
            if meta:
                old = {}
                try:
                    old = json.loads(row["meta"] or "{}")
                except (TypeError, ValueError):
                    old = {}
                old.update(meta)
                self.conn.execute(
                    "UPDATE assets SET last_heartbeat=?, meta=? WHERE id=?",
                    (now, json.dumps(old, ensure_ascii=False, default=str), str(asset_id)),
                )
            else:
                self.conn.execute("UPDATE assets SET last_heartbeat=? WHERE id=?", (now, str(asset_id)))
            self.conn.commit()
        asset = self.get_asset(asset_id)
        if asset:
            self._mirror("asset", asset)
        return asset  # type: ignore[return-value]

    def asset_stats(self) -> dict[str, Any]:
        items = self.list_assets()
        by_kind: dict[str, int] = {}
        for a in items:
            by_kind[a["kind"]] = by_kind.get(a["kind"], 0) + 1
        return {
            "total": len(items), "online": sum(1 for a in items if a["status"] == "online"),
            "stale": sum(1 for a in items if a["status"] == "stale"),
            "offline": sum(1 for a in items if a["status"] == "offline"),
            "by_kind": by_kind,
        }

    # ---------- 误报漏报评估样本 ----------
    def add_evaluation_case(self, alert_id: str = "", domain: str = "deep_pit", rule: str = "",
                            predicted: bool = True, ground_truth: bool = True,
                            category: str = "", note: str = "", actor: str = "api") -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cur = self.conn.execute(
                """INSERT INTO evaluation_cases(ts, actor, alert_id, domain, rule, predicted, ground_truth, category, note)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (now, str(actor or "api"), str(alert_id or ""), str(domain or "deep_pit"), str(rule or ""),
                 int(bool(predicted)), int(bool(ground_truth)), str(category or ""), str(note or "")),
            )
            self.conn.commit()
            row_id = int(cur.lastrowid or 0)
        case = {
            "id": row_id, "ts": now, "actor": actor, "alert_id": alert_id or "", "domain": domain or "deep_pit",
            "rule": rule or "", "predicted": bool(predicted), "ground_truth": bool(ground_truth),
            "category": category or "", "note": note or "",
        }
        self._mirror("evaluation_case", case)
        return case

    def list_evaluation_cases(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM evaluation_cases ORDER BY id DESC LIMIT ?",
                (max(1, min(1000, int(limit or 200))),),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["predicted"] = bool(d.get("predicted"))
            d["ground_truth"] = bool(d.get("ground_truth"))
            out.append(d)
        return out

    def evaluation_summary(self) -> dict[str, Any]:
        from .evaluation import summarize_evaluation
        return summarize_evaluation(self.list_evaluation_cases(1000))

    def get_config_version(self, version_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM config_versions WHERE id=?", (int(version_id),)).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["payload"] = json.loads(d.get("payload") or "{}")
        except (TypeError, ValueError):
            pass
        return d

    def clear(self, project_id: str | None = None) -> None:
        """清空运行态数据；指定 project_id 时只清该项目的告警/监测/证据/工单，不影响其他项目。"""
        with self._lock:
            if project_id:
                pid = str(project_id)
                self.conn.execute("DELETE FROM alert_evidence WHERE alert_id IN (SELECT id FROM alerts WHERE project_id=?)", (pid,))
                self.conn.execute("DELETE FROM alerts WHERE project_id=?", (pid,))
                self.conn.execute("DELETE FROM sensor_readings WHERE project_id=?", (pid,))
                self.conn.execute("DELETE FROM work_orders WHERE project_id=?", (pid,))
            else:
                self.conn.execute("DELETE FROM alerts")
                self.conn.execute("DELETE FROM sensor_readings")
                self.conn.execute("DELETE FROM alert_evidence")
            self.conn.commit()
