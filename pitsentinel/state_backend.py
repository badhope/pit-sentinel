"""多 worker 实时状态外置（R-12）。

默认 `memory`：保持原进程内行为（LATEST/STATE_VERSION）。
可选 `sqlite`：最小运维依赖，多个 uvicorn worker 共享同一 SQLite 文件中的 runtime_state 表；
可选 `redis`：多机/多进程生产部署（延迟导入 redis，未安装不影响默认启动）。

环境变量：
  PITSENTINEL_STATE_BACKEND = memory | sqlite | redis（默认 memory）
  PITSENTINEL_REDIS_URL     redis://host:6379/0（仅 redis 后端需要）
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any


class StateBackend:
    kind = "memory"

    def get_latest(self, project_id: str = "default") -> dict[str, Any] | None:  # pragma: no cover - interface
        raise NotImplementedError

    def set_latest(self, latest: dict[str, Any] | None, project_id: str = "default") -> None:  # pragma: no cover
        raise NotImplementedError

    def get_version(self) -> int:  # pragma: no cover
        raise NotImplementedError

    def bump_version(self) -> int:  # pragma: no cover
        raise NotImplementedError

    def status(self) -> dict[str, Any]:
        return {"kind": self.kind}


class MemoryStateBackend:
    kind = "memory"

    def __init__(self) -> None:
        self._latest: dict[str, Any] | None = None
        self._latest_by_project: dict[str, dict[str, Any]] = {}
        self._version = 0

    def get_latest(self, project_id: str = "default") -> dict[str, Any] | None:
        pid = project_id or "default"
        if pid == "default":
            return dict(self._latest) if self._latest is not None else None
        cur = self._latest_by_project.get(pid)
        return dict(cur) if cur is not None else None

    def set_latest(self, latest: dict[str, Any] | None, project_id: str = "default") -> None:
        pid = project_id or "default"
        if pid == "default":
            self._latest = dict(latest) if latest is not None else None
        elif latest is None:
            self._latest_by_project.pop(pid, None)
        else:
            self._latest_by_project[pid] = dict(latest)

    def get_version(self) -> int:
        return self._version

    def bump_version(self) -> int:
        self._version += 1
        return self._version

    def status(self) -> dict[str, Any]:
        return {"kind": self.kind}


class SqliteStateBackend:
    """在现有 SQLite 数据库里建 runtime_state 表，多 worker 共享 LATEST 与版本号。"""

    kind = "sqlite"

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._ensure()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _ensure(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS runtime_state ("
                "key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)"
            )
            conn.execute("INSERT OR IGNORE INTO runtime_state(key,value,updated_at) VALUES('version','0',?)", (time.time(),))
            conn.commit()
        finally:
            conn.close()

    def _read(self, key: str) -> str | None:
        conn = self._connect()
        try:
            row = conn.execute("SELECT value FROM runtime_state WHERE key=?", (key,)).fetchone()
            return None if row is None else str(row[0])
        finally:
            conn.close()

    def _write(self, key: str, value: str) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO runtime_state(key,value,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, value, time.time()),
            )
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _latest_key(project_id: str = "default") -> str:
        pid = project_id or "default"
        return "latest" if pid == "default" else f"latest:{pid}"

    def get_latest(self, project_id: str = "default") -> dict[str, Any] | None:
        raw = self._read(self._latest_key(project_id))
        if not raw:
            return None
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None
        except Exception:  # noqa: BLE001
            return None

    def set_latest(self, latest: dict[str, Any] | None, project_id: str = "default") -> None:
        self._write(self._latest_key(project_id),
                    json.dumps(latest, ensure_ascii=False, default=str) if latest is not None else "")

    def get_version(self) -> int:
        try:
            return int(self._read("version") or 0)
        except Exception:  # noqa: BLE001
            return 0

    def bump_version(self) -> int:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM runtime_state WHERE key='version'").fetchone()
            version = int(row[0]) + 1 if row else 1
            conn.execute(
                "INSERT INTO runtime_state(key,value,updated_at) VALUES('version',?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (str(version), time.time()),
            )
            conn.commit()
            return version
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def status(self) -> dict[str, Any]:
        return {"kind": self.kind, "db_path": self.db_path, "version": self.get_version()}


class RedisStateBackend:
    kind = "redis"

    def __init__(self, url: str = "redis://127.0.0.1:6379/0", prefix: str = "pitsentinel:state:") -> None:
        try:
            import redis  # 延迟导入，未安装时不影响 memory/sqlite
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError("PITSENTINEL_STATE_BACKEND=redis 需要安装 redis：pip install redis") from exc
        self.url = url
        self.prefix = prefix
        self.client: Any = redis.Redis.from_url(url, decode_responses=True, socket_timeout=3.0)
        self.client.ping()

    @staticmethod
    def _latest_key(project_id: str = "default") -> str:
        pid = project_id or "default"
        return "latest" if pid == "default" else f"latest:{pid}"

    def get_latest(self, project_id: str = "default") -> dict[str, Any] | None:
        raw = self.client.get(self.prefix + self._latest_key(project_id))
        if not raw:
            return None
        try:
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None
        except Exception:  # noqa: BLE001
            return None

    def set_latest(self, latest: dict[str, Any] | None, project_id: str = "default") -> None:
        key = self.prefix + self._latest_key(project_id)
        if latest is None:
            self.client.delete(key)
        else:
            self.client.set(key, json.dumps(latest, ensure_ascii=False, default=str))

    def get_version(self) -> int:
        raw = self.client.get(self.prefix + "version")
        try:
            return int(raw or 0)
        except Exception:  # noqa: BLE001
            return 0

    def bump_version(self) -> int:
        return int(self.client.incr(self.prefix + "version"))

    def status(self) -> dict[str, Any]:
        return {"kind": self.kind, "version": self.get_version()}


def make_state_backend(kind: str | None = None, db_path: str | Path | None = None,
                       redis_url: str = "") -> MemoryStateBackend | SqliteStateBackend | RedisStateBackend:
    kind = (kind or os.environ.get("PITSENTINEL_STATE_BACKEND", "memory") or "memory").strip().lower()
    if kind in {"", "memory"}:
        return MemoryStateBackend()
    if kind == "sqlite":
        if not db_path:
            raise ValueError("sqlite 状态后端需要 db_path")
        return SqliteStateBackend(db_path)
    if kind == "redis":
        return RedisStateBackend(redis_url or os.environ.get("PITSENTINEL_REDIS_URL", "redis://127.0.0.1:6379/0"))
    raise ValueError(f"不支持的 PITSENTINEL_STATE_BACKEND：{kind!r}（可选 memory/sqlite/redis）")
