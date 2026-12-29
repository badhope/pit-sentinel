"""initial Pit Sentinel application schema (mirrors AlertStore DDL)

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-30
"""
from __future__ import annotations

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

DDL = [
    """CREATE TABLE IF NOT EXISTS alerts (
        id TEXT PRIMARY KEY, dedupe_key TEXT NOT NULL, camera_id TEXT NOT NULL, rule TEXT NOT NULL,
        severity TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL, suggestion TEXT NOT NULL,
        confidence REAL NOT NULL, evidence TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        domain TEXT NOT NULL DEFAULT 'deep_pit', created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_alerts_dedupe ON alerts(dedupe_key, status)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_status_created ON alerts(status, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_created ON alerts(created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_alerts_domain ON alerts(domain)",
    """CREATE TABLE IF NOT EXISTS sensor_readings (
        id INTEGER PRIMARY KEY AUTOINCREMENT, domain TEXT NOT NULL DEFAULT 'deep_pit',
        site_id TEXT NOT NULL DEFAULT 'default', camera_id TEXT NOT NULL DEFAULT '', sensor_id TEXT NOT NULL,
        kind TEXT NOT NULL, value REAL NOT NULL, unit TEXT NOT NULL DEFAULT '',
        quality TEXT NOT NULL DEFAULT 'good', timestamp REAL NOT NULL, received_at REAL NOT NULL,
        payload TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_sensor_history ON sensor_readings(sensor_id, timestamp DESC)",
    """CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL DEFAULT 'system',
        action TEXT NOT NULL, resource_type TEXT NOT NULL DEFAULT '', resource_id TEXT NOT NULL DEFAULT '',
        detail TEXT NOT NULL DEFAULT '', trace_id TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC)",
    """CREATE TABLE IF NOT EXISTS config_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL DEFAULT 'admin',
        payload TEXT NOT NULL DEFAULT '{}'
    )""",
    """CREATE TABLE IF NOT EXISTS alert_evidence (
        id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id TEXT NOT NULL, ts REAL NOT NULL,
        kind TEXT NOT NULL DEFAULT 'frame', payload TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS idx_evidence_alert ON alert_evidence(alert_id, id)",
    """CREATE TABLE IF NOT EXISTS assets (
        id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, domain TEXT NOT NULL DEFAULT 'deep_pit',
        location TEXT NOT NULL DEFAULT '', last_heartbeat REAL NOT NULL,
        meta TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS evaluation_cases (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL DEFAULT 'api',
        alert_id TEXT NOT NULL DEFAULT '', domain TEXT NOT NULL DEFAULT 'deep_pit',
        rule TEXT NOT NULL DEFAULT '', predicted INTEGER NOT NULL DEFAULT 1,
        ground_truth INTEGER NOT NULL DEFAULT 1, category TEXT NOT NULL DEFAULT '',
        note TEXT NOT NULL DEFAULT ''
    )""",
    """CREATE TABLE IF NOT EXISTS cameras (
        camera_id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', source_type TEXT NOT NULL DEFAULT 'rtsp',
        source_uri TEXT NOT NULL DEFAULT '', is_active INTEGER NOT NULL DEFAULT 0,
        environment TEXT NOT NULL DEFAULT '{}', created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS schema_migrations (
        version TEXT PRIMARY KEY, applied_at REAL NOT NULL, description TEXT NOT NULL DEFAULT ''
    )""",
]


def upgrade() -> None:
    for stmt in DDL:
        op.execute(stmt)


def downgrade() -> None:
    for table in ["schema_migrations", "cameras", "evaluation_cases", "assets", "alert_evidence",
                  "config_versions", "audit_log", "sensor_readings", "alerts"]:
        op.execute(f"DROP TABLE IF EXISTS {table}")
