from __future__ import annotations

import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit

from .config import DEFAULT_DB


MAX_EVIDENCE_RECORDS = 500
_SOURCE_ID = re.compile(r"^[a-f0-9]{12}$")


class ResearchEvidenceStore:
    """Private, bounded SQLite audit log for trusted-source discovery and fetches."""

    def __init__(self, database: Path | str = DEFAULT_DB):
        self.database = Path(database).expanduser()
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.database.parent, 0o700)
        except OSError:
            pass
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS research_evidence (
                    id TEXT PRIMARY KEY,
                    query TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL DEFAULT '',
                    modified_at TEXT NOT NULL DEFAULT '',
                    search_snippet TEXT NOT NULL DEFAULT '',
                    excerpt TEXT NOT NULL DEFAULT '',
                    content_sha256 TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'discovered'
                        CHECK(state IN ('discovered', 'fetched')),
                    discovered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    fetched_at TEXT NOT NULL DEFAULT '',
                    UNIQUE(query, url)
                );
                CREATE INDEX IF NOT EXISTS research_evidence_recent_idx
                    ON research_evidence(discovered_at DESC, id);
                CREATE INDEX IF NOT EXISTS research_evidence_domain_idx
                    ON research_evidence(domain, discovered_at DESC);
                """
            )
        try:
            if self.database.exists():
                os.chmod(self.database, 0o600)
        except OSError:
            pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _clean(value: Any, limit: int) -> str:
        return " ".join(str(value or "").split())[:limit]

    @staticmethod
    def _validate_url(url: str) -> str:
        value = str(url or "").strip()
        try:
            parsed = urlsplit(value)
            hostname = parsed.hostname or ""
        except ValueError as exc:
            raise ValueError("A evidência exige uma URL HTTP(S) válida.") from exc
        if (
            len(value) > 2048
            or parsed.scheme not in {"https", "http"}
            or not hostname
            or parsed.username
            or parsed.password
            or any(ord(character) < 32 for character in value)
        ):
            raise ValueError("A evidência exige uma URL HTTP(S) pública sem credenciais.")
        return value

    def record_discovery(
        self, query: str, *, url: str, domain: str, title: str, snippet: str = ""
    ) -> str:
        query = self._clean(query, 400)
        url = self._validate_url(url)
        domain = self._clean(domain, 253).casefold()
        title = self._clean(title, 240)
        snippet = self._clean(snippet, 900)
        actual_host = (urlsplit(url).hostname or "").rstrip(".").casefold()
        if not domain or domain != actual_host:
            raise ValueError("O domínio da evidência não corresponde ao host da URL.")
        with self._connect() as db:
            row = db.execute(
                "SELECT id FROM research_evidence WHERE query=? AND url=?",
                (query, url),
            ).fetchone()
            if row:
                source_id = str(row["id"])
                db.execute(
                    """
                    UPDATE research_evidence
                    SET domain=?, title=?, search_snippet=?,
                        state=CASE WHEN state='fetched' THEN state ELSE 'discovered' END
                    WHERE id=?
                    """,
                    (domain, title, snippet, source_id),
                )
            else:
                source_id = uuid.uuid4().hex[:12]
                db.execute(
                    """
                    INSERT INTO research_evidence
                        (id, query, url, domain, title, search_snippet)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (source_id, query, url, domain, title, snippet),
                )
            db.execute(
                """
                DELETE FROM research_evidence
                WHERE id IN (
                    SELECT id FROM research_evidence
                    ORDER BY discovered_at DESC, id DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (MAX_EVIDENCE_RECORDS,),
            )
        return source_id

    def record_fetch(
        self,
        *,
        url: str,
        domain: str,
        title: str = "",
        author: str = "",
        published_at: str = "",
        modified_at: str = "",
        excerpt: str = "",
        content_sha256: str = "",
    ) -> str:
        url = self._validate_url(url)
        domain = self._clean(domain, 253).casefold()
        actual_host = (urlsplit(url).hostname or "").rstrip(".").casefold()
        if not domain or domain != actual_host:
            raise ValueError("O domínio da evidência não corresponde ao host da URL.")
        content_sha256 = self._clean(content_sha256, 64).casefold()
        if content_sha256 and not re.fullmatch(r"[a-f0-9]{64}", content_sha256):
            raise ValueError("SHA-256 da fonte inválido.")
        fields = (
            self._clean(title, 240),
            self._clean(author, 240),
            self._clean(published_at, 120),
            self._clean(modified_at, 120),
            self._clean(excerpt, 1600),
            content_sha256,
        )
        with self._connect() as db:
            row = db.execute(
                """
                SELECT id FROM research_evidence
                WHERE url=?
                ORDER BY CASE WHEN state='fetched' THEN 0 ELSE 1 END,
                         discovered_at DESC
                LIMIT 1
                """,
                (url,),
            ).fetchone()
            if row:
                source_id = str(row["id"])
                db.execute(
                    """
                    UPDATE research_evidence
                    SET domain=?, title=?, author=?, published_at=?, modified_at=?,
                        excerpt=?, content_sha256=?, state='fetched',
                        fetched_at=CURRENT_TIMESTAMP
                    WHERE id=?
                    """,
                    (domain, *fields, source_id),
                )
            else:
                source_id = uuid.uuid4().hex[:12]
                db.execute(
                    """
                    INSERT INTO research_evidence
                        (id, query, url, domain, title, author, published_at,
                         modified_at, excerpt, content_sha256, state, fetched_at)
                    VALUES (?, '', ?, ?, ?, ?, ?, ?, ?, ?, 'fetched', CURRENT_TIMESTAMP)
                    """,
                    (source_id, url, domain, *fields),
                )
            db.execute(
                """
                DELETE FROM research_evidence
                WHERE id IN (
                    SELECT id FROM research_evidence
                    ORDER BY discovered_at DESC, id DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (MAX_EVIDENCE_RECORDS,),
            )
        return source_id

    def list_sources(self, query: str = "", limit: int = 10) -> list[dict[str, Any]]:
        query = self._clean(query, 120)
        try:
            count = max(1, min(30, int(limit)))
        except (TypeError, ValueError):
            count = 10
        with self._connect() as db:
            if query:
                pattern = "%" + query.replace("%", "\\%").replace("_", "\\_") + "%"
                rows = db.execute(
                    """
                    SELECT id, query, url, domain, title, author, published_at,
                           modified_at, search_snippet, excerpt, content_sha256,
                           state, discovered_at, fetched_at
                    FROM research_evidence
                    WHERE query LIKE ? ESCAPE '\\'
                       OR title LIKE ? ESCAPE '\\'
                       OR domain LIKE ? ESCAPE '\\'
                    ORDER BY discovered_at DESC, id DESC LIMIT ?
                    """,
                    (pattern, pattern, pattern, count),
                ).fetchall()
            else:
                rows = db.execute(
                    """
                    SELECT id, query, url, domain, title, author, published_at,
                           modified_at, search_snippet, excerpt, content_sha256,
                           state, discovered_at, fetched_at
                    FROM research_evidence
                    ORDER BY discovered_at DESC, id DESC LIMIT ?
                    """,
                    (count,),
                ).fetchall()
        return [dict(row) for row in rows]

    def get_source(self, source_id: str) -> dict[str, Any] | None:
        if not isinstance(source_id, str) or not _SOURCE_ID.fullmatch(source_id):
            raise ValueError("ID de fonte inválido.")
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM research_evidence WHERE id=?", (source_id,)
            ).fetchone()
        return dict(row) if row else None
