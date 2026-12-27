from __future__ import annotations
import sqlite3
from pathlib import Path

class ConversationMemory:
    """Histórico local. Cada operação abre sua própria conexão SQLite."""
    def __init__(self, database: Path):
        self.database = database
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database, timeout=10)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def add(self, role: str, content: str) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("Papel de conversa inválido.")
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO messages(role, content) VALUES (?, ?)",
                (role, content[:12000]),
            )

    def recent(self, limit: int = 10) -> list[dict[str, str]]:
        limit = min(20, max(1, int(limit)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    def clear(self) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM messages")
