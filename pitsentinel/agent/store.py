"""Agent 任务、事件、审批与派单任务的 SQLite 存储。

表结构参考 Badseed `server/internal/store/agent.go` 的 AgentTask / AgentEvent 模型，
按基坑哨兵场景精简：任务状态 + 事件时间线 + 审批字段 + 人工派单任务。
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

TERMINAL_STATUSES = {"done", "error", "cancelled"}
_TASK_FIELDS = {
    "status", "result", "error", "rounds", "tainted", "degraded", "degraded_reason",
    "live_text", "model", "finished_at",
}
_EVENT_FIELDS = {"type", "name", "summary", "input", "output", "status", "approval", "done_at"}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return repr(value)


class AgentStore:
    def __init__(self, db_path: str | Path) -> None:
        self.path = str(db_path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agent_tasks (
                    id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL DEFAULT '',
                    prompt TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'safety',
                    mode TEXT NOT NULL DEFAULT 'confirm',
                    model TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'queued',
                    result TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    rounds INTEGER NOT NULL DEFAULT 0,
                    tainted INTEGER NOT NULL DEFAULT 0,
                    degraded INTEGER NOT NULL DEFAULT 0,
                    degraded_reason TEXT NOT NULL DEFAULT '',
                    live_text TEXT NOT NULL DEFAULT '',
                    trace_id TEXT NOT NULL DEFAULT '',
                    budget_tokens INTEGER NOT NULL DEFAULT 12000,
                    budget_seconds REAL NOT NULL DEFAULT 45,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    finished_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_agent_tasks_created ON agent_tasks(created_at DESC);
                CREATE TABLE IF NOT EXISTS agent_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id TEXT NOT NULL,
                    type TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    input TEXT NOT NULL DEFAULT '',
                    output TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'done',
                    approval TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    done_at REAL NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_agent_events_task ON agent_events(task_id, id);
                CREATE TABLE IF NOT EXISTS agent_dispatch_tasks (
                    id TEXT PRIMARY KEY,
                    alert_id TEXT NOT NULL,
                    assignee TEXT NOT NULL,
                    due_minutes INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'open',
                    created_at REAL NOT NULL
                );
                """
            )
            self.conn.commit()

    @staticmethod
    def _task_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["tainted"] = bool(d.get("tainted"))
        d["degraded"] = bool(d.get("degraded"))
        return d

    @staticmethod
    def _event_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        for key in ("input", "output"):
            raw = d.get(key) or ""
            if raw:
                try:
                    d[key] = json.loads(raw)
                except (TypeError, ValueError):
                    pass
        return d

    # ---------- tasks ----------

    def create_task(
        self,
        prompt: str,
        *,
        session_id: str = "",
        role: str = "safety",
        mode: str = "confirm",
        model: str = "",
        trace_id: str = "",
        budget_tokens: int = 12000,
        budget_seconds: float = 45.0,
    ) -> dict[str, Any]:
        now = time.time()
        task_id = "AT-" + uuid.uuid4().hex[:10].upper()
        trace_id = trace_id or uuid.uuid4().hex
        with self._lock:
            self.conn.execute(
                """INSERT INTO agent_tasks
                (id, session_id, prompt, role, mode, model, status, trace_id,
                 budget_tokens, budget_seconds, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)""",
                (task_id, session_id, prompt, role, mode, model, trace_id,
                 int(budget_tokens), float(budget_seconds), now, now),
            )
            self.conn.commit()
        return self.get_task(task_id)  # type: ignore[return-value]

    def get_task(self, task_id: str, with_events: bool = True) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM agent_tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                return None
            task = self._task_row(row)
            if with_events:
                events = self.conn.execute(
                    "SELECT * FROM agent_events WHERE task_id=? ORDER BY id", (task_id,)
                ).fetchall()
                task["events"] = [self._event_row(e) for e in events]
            return task

    def list_tasks(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM agent_tasks ORDER BY created_at DESC LIMIT ?", (max(1, min(100, limit)),)
            ).fetchall()
            return [self._task_row(r) for r in rows]

    def update_task(self, task_id: str, **fields: Any) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in _TASK_FIELDS:
                continue
            if key in ("tainted", "degraded"):
                value = 1 if value else 0
            clean[key] = value
        clean["updated_at"] = time.time()
        with self._lock:
            sets = ", ".join(f"{k}=?" for k in clean)
            vals = list(clean.values()) + [task_id]
            self.conn.execute(f"UPDATE agent_tasks SET {sets} WHERE id=?", vals)  # nosec B608 - 列名来自 _TASK_FIELDS 白名单
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM agent_tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(f"task not found: {task_id}")
            return self._task_row(row)

    # ---------- events ----------

    def add_event(
        self,
        task_id: str,
        type: str,
        *,
        name: str = "",
        summary: str = "",
        input: Any = None,
        output: Any = "",
        status: str = "done",
        approval: str = "",
    ) -> int:
        now = time.time()
        done_at = now if status in {"done", "error", "denied", "cancelled"} else 0.0
        with self._lock:
            cur = self.conn.execute(
                """INSERT INTO agent_events
                (task_id, type, name, summary, input, output, status, approval, created_at, done_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (task_id, type, name, summary, _text(input), _text(output), status, approval, now, done_at),
            )
            self.conn.commit()
            return int(cur.lastrowid or 0)

    def get_event(self, event_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM agent_events WHERE id=?", (event_id,)).fetchone()
            return None if row is None else self._event_row(row)

    def update_event(self, event_id: int, **fields: Any) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in fields.items():
            if key not in _EVENT_FIELDS:
                continue
            if key in ("input", "output"):
                value = _text(value)
            clean[key] = value
        if clean.get("status") in {"done", "error", "denied", "cancelled"} and "done_at" not in clean:
            clean["done_at"] = time.time()
        with self._lock:
            if clean:
                sets = ", ".join(f"{k}=?" for k in clean)
                self.conn.execute(f"UPDATE agent_events SET {sets} WHERE id=?", [*clean.values(), event_id])  # nosec B608 - 列名来自 _EVENT_FIELDS 白名单
                self.conn.commit()
            row = self.conn.execute("SELECT * FROM agent_events WHERE id=?", (event_id,)).fetchone()
            if row is None:
                raise KeyError(f"event not found: {event_id}")
            return self._event_row(row)

    def set_event_approval(self, task_id: str, event_id: int, decision: str) -> dict[str, Any]:
        if decision not in {"allow", "deny"}:
            raise ValueError("decision must be allow or deny")
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM agent_events WHERE id=? AND task_id=?", (event_id, task_id)
            ).fetchone()
            if row is None:
                raise KeyError("event not found")
            if row["type"] != "approval":
                raise ValueError("event is not an approval request")
            if row["status"] not in {"waiting", "approved", "denied"}:
                raise ValueError(f"approval event already finalized: {row['status']}")
            if row["status"] in {"approved", "denied"}:
                return self._event_row(row)
            status = "approved" if decision == "allow" else "denied"
            now = time.time()
            self.conn.execute(
                "UPDATE agent_events SET approval=?, status=?, done_at=? WHERE id=?",
                (decision, status, now, event_id),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM agent_events WHERE id=?", (event_id,)).fetchone()
            return self._event_row(row)

    # ---------- dispatch tasks ----------

    def create_dispatch_task(
        self,
        alert_id: str,
        assignee: str,
        due_minutes: int,
        note: str = "",
    ) -> dict[str, Any]:
        task_id = "DT-" + uuid.uuid4().hex[:8].upper()
        now = time.time()
        with self._lock:
            self.conn.execute(
                """INSERT INTO agent_dispatch_tasks
                (id, alert_id, assignee, due_minutes, note, status, created_at)
                VALUES (?, ?, ?, ?, ?, 'open', ?)""",
                (task_id, alert_id, assignee, int(due_minutes), note, now),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM agent_dispatch_tasks WHERE id=?", (task_id,)).fetchone()
            return dict(row)

    def list_dispatch_tasks(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM agent_dispatch_tasks ORDER BY created_at DESC LIMIT ?",
                (max(1, min(200, limit)),),
            ).fetchall()
            return [dict(r) for r in rows]

    # ---------- metrics ----------

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            task_rows = self.conn.execute(
                "SELECT status, COUNT(*) AS n, AVG(finished_at-created_at) AS avg_duration FROM agent_tasks GROUP BY status"
            ).fetchall()
            by_status = {r["status"]: r["n"] for r in task_rows}
            avg_duration = {
                r["status"]: round(r["avg_duration"], 3) for r in task_rows if r["avg_duration"] is not None
            }
            tool_rows = self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM agent_events WHERE type='tool_call' GROUP BY status"
            ).fetchall()
            tools = {r["status"]: r["n"] for r in tool_rows}
            degraded = self.conn.execute(
                "SELECT COUNT(*) AS n FROM agent_tasks WHERE degraded=1"
            ).fetchone()["n"]
            tainted = self.conn.execute(
                "SELECT COUNT(*) AS n FROM agent_tasks WHERE tainted=1"
            ).fetchone()["n"]
            total = sum(by_status.values())
            done = by_status.get("done", 0)
            return {
                "tasks_total": total,
                "tasks_by_status": by_status,
                "done_rate": round(done / total, 4) if total else 0.0,
                "avg_duration_by_status": avg_duration,
                "tool_calls": tools.get("done", 0) + tools.get("error", 0),
                "tool_success": tools.get("done", 0),
                "tool_errors": tools.get("error", 0),
                "degraded_tasks": degraded,
                "tainted_tasks": tainted,
                "dispatch_tasks": self.conn.execute("SELECT COUNT(*) AS n FROM agent_dispatch_tasks").fetchone()["n"],
            }

    def reset_agent_data(self) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM agent_events")
            self.conn.execute("DELETE FROM agent_tasks")
            self.conn.execute("DELETE FROM agent_dispatch_tasks")
            self.conn.commit()