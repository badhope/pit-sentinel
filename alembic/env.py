"""Alembic 迁移入口：数据库路径复用 PITSENTINEL_DB（相对路径基于仓库根目录/当前 cwd）。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

config = context.config
target_metadata = None


def get_url() -> str:
    db = os.environ.get("PITSENTINEL_DB", "pitsentinel.db")
    if db.startswith("sqlite:///") or db.startswith("postgresql"):
        return db
    path = Path(db)
    if not path.is_absolute():
        path = (ROOT / path).resolve()
    return f"sqlite:///{path}"


def run_migrations_offline() -> None:
    context.configure(url=get_url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(get_url(), poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
