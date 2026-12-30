from __future__ import annotations
import os
import sqlite3
import uuid
from pathlib import Path

class ConversationMemory:
    """Histórico local. Cada operação abre sua própria conexão SQLite."""
    def __init__(self, database: Path):
        self.database = Path(database).expanduser()
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.database.parent, 0o700)
        with self._connect() as connection:
            connection.execute(
                """CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    session_id TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS facts (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )"""
            )
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(messages)")
            }
            if "session_id" not in columns:
                connection.execute(
                    "ALTER TABLE messages ADD COLUMN session_id TEXT NOT NULL DEFAULT 'legacy'"
                )
        if self.database.is_file():
            os.chmod(self.database, 0o600)
        self.session_id = uuid.uuid4().hex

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
                "INSERT INTO messages(role, content, session_id) VALUES (?, ?, ?)",
                (role, content[:12000], self.session_id),
            )

    def recent(self, limit: int = 10) -> list[dict[str, str]]:
        """Return shared conversation history across every Luma surface/device."""
        limit = min(20, max(1, int(limit)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]


    def recent_shared(self, limit: int = 16) -> list[dict[str, str]]:
        """Return the most recent Luma turns across desktop and web surfaces."""
        limit = min(30, max(1, int(limit)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT role, content FROM messages ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in reversed(rows)]

    @staticmethod
    def _normalize_fact_key(key: str) -> str:
        if not isinstance(key, str):
            raise ValueError("A chave da memória precisa ser texto.")
        normalized = " ".join(key.strip().split()).casefold()
        if not normalized or len(normalized) > 80:
            raise ValueError("A chave precisa ter entre 1 e 80 caracteres.")
        if any(ord(char) < 32 for char in normalized):
            raise ValueError("A chave contém caracteres de controle.")
        return normalized

    def remember(self, key: str, value: str) -> None:
        normalized_key = self._normalize_fact_key(key)
        if not isinstance(value, str):
            raise ValueError("O valor da memória precisa ser texto.")
        clean_value = value.strip()
        if not clean_value or len(clean_value) > 600:
            raise ValueError("O valor precisa ter entre 1 e 600 caracteres.")
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO facts(key, value, updated_at)
                   VALUES (?, ?, CURRENT_TIMESTAMP)
                   ON CONFLICT(key) DO UPDATE SET
                     value=excluded.value, updated_at=CURRENT_TIMESTAMP""",
                (normalized_key, clean_value),
            )

    def recall(self, key: str) -> str | None:
        normalized_key = self._normalize_fact_key(key)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM facts WHERE key = ?", (normalized_key,)
            ).fetchone()
        return row[0] if row else None

    def forget(self, key: str) -> bool:
        normalized_key = self._normalize_fact_key(key)
        with self._connect() as connection:
            cursor = connection.execute("DELETE FROM facts WHERE key = ?", (normalized_key,))
        return cursor.rowcount > 0

    def facts(self, limit: int = 50, max_characters: int | None = None) -> list[dict[str, str]]:
        limit = min(100, max(1, int(limit)))
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT key, value FROM facts ORDER BY updated_at DESC, key LIMIT ?",
                (limit,),
            ).fetchall()
        result: list[dict[str, str]] = []
        used = 0
        for key, value in rows:
            cost = len(key) + len(value)
            if max_characters is not None and used + cost > max_characters:
                remaining = max_characters - used - len(key)
                if remaining <= 0:
                    break
                value = value[:remaining]
                cost = len(key) + len(value)
            result.append({"key": key, "value": value})
            used += cost
            if max_characters is not None and used >= max_characters:
                break
        return result

    def clear(self) -> None:
        """Clear the shared conversation for all Luma surfaces, preserving durable facts."""
        with self._connect() as connection:
            connection.execute("DELETE FROM messages")
