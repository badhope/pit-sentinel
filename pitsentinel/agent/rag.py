"""规范/施工方案知识库：SQLite FTS5(trigram) + LIKE 回退检索。

我们不编造规范条文；knowledge/ 下的文档由人工提供。
没有文档时返回 results=[] 且 degraded=true。
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any


def _chunk_markdown(text: str, max_chars: int = 640) -> list[dict[str, str]]:
    title = ""
    section = ""
    chunks: list[dict[str, str]] = []
    buf: list[str] = []

    def flush() -> None:
        nonlocal buf
        content = "\n".join(buf).strip()
        buf = []
        if content:
            chunks.append({"title": title, "section": section, "content": content})

    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("#"):
            flush()
            heading = line.lstrip("#").strip()
            if line.startswith("# ") or not section:
                title = title or heading
                section = heading
            else:
                section = heading
            continue
        buf.append(line)
        if sum(len(x) + 1 for x in buf) >= max_chars:
            # 尽量按空行切块，避免截断句子
            joined = "\n".join(buf)
            cut = joined.rfind("\n\n")
            if cut > max_chars // 3:
                content = joined[:cut]
                rest = joined[cut:].strip()
                chunks.append({"title": title, "section": section, "content": content.strip()})
                buf = [rest] if rest else []
            else:
                flush()
    flush()
    return chunks


class KnowledgeBase:
    def __init__(self, db_path: str | Path, knowledge_dir: str | Path = "") -> None:
        self.path = str(db_path)
        self.knowledge_dir = Path(knowledge_dir) if knowledge_dir else None
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA busy_timeout=5000")
        self._fts = False
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS knowledge_chunks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    section TEXT NOT NULL DEFAULT '',
                    content TEXT NOT NULL
                );
                """
            )
            try:
                self.conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5("
                    "content, title, section, content='knowledge_chunks', content_rowid='id', tokenize='trigram')"
                )
                self._fts = True
            except sqlite3.OperationalError:
                self._fts = False
            self.conn.commit()

    def index_dir(self) -> dict[str, Any]:
        """重新索引 knowledge_dir 下的 .md/.txt 文件（内容变更才重建对应来源）。"""
        if not self.knowledge_dir or not self.knowledge_dir.is_dir():
            return {"indexed_chunks": 0, "sources": []}
        files = sorted(
            p for p in self.knowledge_dir.rglob("*") if p.is_file() and p.suffix.lower() in {".md", ".txt"}
        )
        sources: list[str] = []
        indexed = 0
        seen_sources: set[str] = set()
        with self._lock:
            for path in files:
                rel = str(path.relative_to(self.knowledge_dir))
                text = path.read_text(encoding="utf-8", errors="ignore")
                chunks = _chunk_markdown(text)
                self.conn.execute("DELETE FROM knowledge_chunks WHERE source=?", (rel,))
                if not chunks:
                    continue
                for ch in chunks:
                    self.conn.execute(
                        "INSERT INTO knowledge_chunks(source, title, section, content) VALUES (?, ?, ?, ?)",
                        (rel, ch["title"], ch["section"], ch["content"]),
                    )
                indexed += len(chunks)
                sources.append(rel)
                seen_sources.add(rel)
            # 清理磁盘上已删除（或已清空）文档的旧分块，避免检索命中幽灵来源
            if seen_sources:
                placeholders = ",".join("?" for _ in seen_sources)
                self.conn.execute(
                    f"DELETE FROM knowledge_chunks WHERE source NOT IN ({placeholders})",  # nosec B608 - 占位符仅由固定 ? 拼接
                    tuple(sorted(seen_sources)),
                )
            else:
                self.conn.execute("DELETE FROM knowledge_chunks")
            if self._fts:
                self.conn.execute("INSERT INTO knowledge_fts(knowledge_fts) VALUES('rebuild')")
            self.conn.commit()
        return {"indexed_chunks": indexed, "sources": sources}

    def search(self, query: str, top_k: int = 4) -> dict[str, Any]:
        q = (query or "").strip()
        k = max(1, min(10, int(top_k or 4)))
        with self._lock:
            total = self.conn.execute("SELECT COUNT(*) AS n FROM knowledge_chunks").fetchone()["n"]
            if total == 0:
                return {"results": [], "degraded": True, "reason": "knowledge base empty"}
            rows: list[sqlite3.Row] = []
            if q and self._fts and len(q) >= 3:
                safe_q = q.replace('"', " ")
                try:
                    rows = self.conn.execute(
                        """SELECT c.id, c.source, c.title, c.section, c.content,
                                  snippet(knowledge_fts, 0, '[', ']', '…', 18) AS snippet
                           FROM knowledge_fts f JOIN knowledge_chunks c ON c.id=f.rowid
                           WHERE knowledge_fts MATCH ? ORDER BY bm25(knowledge_fts) LIMIT ?""",
                        (f'"{safe_q}"', k),
                    ).fetchall()
                except sqlite3.OperationalError:
                    rows = []
            if not rows and q:
                like = f"%{q}%"
                rows = self.conn.execute(
                    """SELECT id, source, title, section, content, substr(content, 1, 180) AS snippet
                       FROM knowledge_chunks
                       WHERE content LIKE ? OR title LIKE ? OR section LIKE ?
                       ORDER BY id LIMIT ?""",
                    (like, like, like, k),
                ).fetchall()
            results = [
                {
                    "chunk_id": row["id"],
                    "source": row["source"],
                    "title": row["title"],
                    "section": row["section"],
                    "content": row["content"],
                    "snippet": row["snippet"],
                }
                for row in rows
            ]
            return {"results": results, "degraded": False, "query": q, "total_chunks": total}