from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

from .config import APP_DATA_DIR


DEFAULT_STORE_PATH = APP_DATA_DIR / "mobile_companion.sqlite3"
_ACTIVE_WINDOW_SECONDS = 90
_COMMAND_TTL_SECONDS = 20
_COMMAND_RESULT_GRACE_SECONDS = 120
_COMMAND_RESULT_RETENTION_SECONDS = 30 * 24 * 60 * 60
_MAX_RETAINED_COMMAND_RESULTS = 500

_COMMAND_SCHEMAS: dict[str, set[str]] = {
    "launch_app": {"package_name"},
    "global_action": {"action"},
    "click_text": {"text"},
    "type_text": {"text"},
    "read_screen": set(),
    "read_notifications": set(),
}


def validate_mobile_command(action: str, arguments: dict[str, Any]) -> dict[str, str]:
    """Validate a small, explicit Android command vocabulary; never accepts shell input."""
    if action not in _COMMAND_SCHEMAS or not isinstance(arguments, dict):
        raise ValueError("Comando Android não permitido.")
    if set(arguments) != _COMMAND_SCHEMAS[action]:
        raise ValueError("Argumentos do comando Android ausentes ou não permitidos.")
    cleaned: dict[str, str] = {}
    for key, value in arguments.items():
        if not isinstance(value, str):
            raise ValueError("Os argumentos do comando Android devem ser textos.")
        value = value.strip()
        if not value or len(value) > 2000:
            raise ValueError("Argumento Android vazio ou grande demais.")
        cleaned[key] = value
    if action == "launch_app" and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*){1,8}", cleaned["package_name"]):
        raise ValueError("Nome de pacote Android inválido.")
    if action == "global_action" and cleaned["action"] not in {
        "BACK", "HOME", "RECENTS", "NOTIFICATIONS", "QUICK_SETTINGS"
    }:
        raise ValueError("Ação global Android não permitida.")
    if action == "click_text" and len(cleaned["text"]) > 100:
        raise ValueError("O texto de destino deve ter até 100 caracteres.")
    if action == "type_text" and len(cleaned["text"]) > 1000:
        raise ValueError("O texto para digitação deve ter até 1.000 caracteres.")
    return cleaned


class MobileCompanionStore:
    """Persist paired Android devices and a device-scoped command/result queue."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path or DEFAULT_STORE_PATH).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS devices (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    created_at REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    revoked_at REAL,
                    capabilities TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS commands (
                    id TEXT PRIMARY KEY,
                    device_id TEXT NOT NULL REFERENCES devices(id),
                    action TEXT NOT NULL,
                    arguments TEXT NOT NULL,
                    state TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    result TEXT NOT NULL DEFAULT '{}'
                );
                CREATE INDEX IF NOT EXISTS idx_mobile_commands_queue
                    ON commands(device_id, state, created_at);
                """
            )
            self._prune_terminal_commands(db, time.time())
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def register_device(self, name: str) -> dict[str, str]:
        if not isinstance(name, str):
            raise ValueError("Nome do dispositivo inválido.")
        name = name.strip()
        if not 1 <= len(name) <= 80:
            raise ValueError("O nome do dispositivo deve ter de 1 a 80 caracteres.")
        device_id = uuid.uuid4().hex
        token = secrets.token_urlsafe(40)
        now = time.time()
        with self._connect() as db:
            # Pairing alone is not proof that the app service is running.
            db.execute(
                "INSERT INTO devices(id, name, token_hash, created_at, last_seen) VALUES (?, ?, ?, ?, 0)",
                (device_id, name, self._token_hash(token), now),
            )
        return {"device_id": device_id, "device_token": token}

    def authenticate(self, token: str) -> str | None:
        if not isinstance(token, str) or not 40 <= len(token) <= 256:
            return None
        digest = self._token_hash(token)
        now = time.time()
        with self._connect() as db:
            row = db.execute(
                "SELECT id FROM devices WHERE token_hash = ? AND revoked_at IS NULL",
                (digest,),
            ).fetchone()
            if row is None:
                return None
            db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (now, row["id"]))
            return str(row["id"])

    def list_devices(self) -> list[dict[str, Any]]:
        now = time.time()
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, name, created_at, last_seen, revoked_at, capabilities "
                "FROM devices ORDER BY created_at DESC"
            ).fetchall()
        result = []
        for row in rows:
            try:
                capabilities = json.loads(row["capabilities"])
            except (TypeError, ValueError):
                capabilities = {}
            last_seen = float(row["last_seen"])
            result.append({
                "id": str(row["id"]),
                "name": str(row["name"]),
                "created_at": float(row["created_at"]),
                "last_seen": last_seen,
                "connected": (
                    row["revoked_at"] is None
                    and now - last_seen <= _ACTIVE_WINDOW_SECONDS
                    and isinstance(capabilities, dict)
                    and capabilities.get("foreground_service_active") is True
                ),
                "revoked": row["revoked_at"] is not None,
                "capabilities": capabilities if isinstance(capabilities, dict) else {},
            })
        return result

    def update_heartbeat(self, device_id: str, capabilities: dict[str, Any]) -> bool:
        if not isinstance(capabilities, dict):
            raise ValueError("Estado do dispositivo inválido.")
        allowed = {
            "accessibility_enabled",
            "notification_listener_enabled",
            "foreground_service_active",
            "app_version",
            "model",
        }
        clean: dict[str, bool | str] = {}
        for key, value in capabilities.items():
            if key not in allowed:
                continue
            if key == "app_version" or key == "model":
                if isinstance(value, str):
                    clean[key] = value[:80]
            elif isinstance(value, bool):
                clean[key] = value
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE devices SET last_seen = ?, capabilities = ? "
                "WHERE id = ? AND revoked_at IS NULL",
                (time.time(), json.dumps(clean, ensure_ascii=False), device_id),
            )
            return cursor.rowcount == 1

    def revoke_device(self, device_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE devices SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (time.time(), device_id),
            )
            if cursor.rowcount:
                db.execute(
                    "UPDATE commands SET state='failed', updated_at=?, result=? "
                    "WHERE device_id=? AND state IN ('pending', 'delivered')",
                    (time.time(), json.dumps({"ok": False, "error": "Dispositivo revogado."}), device_id),
                )
            return cursor.rowcount == 1

    def enqueue_for_active(
        self, action: str, arguments: dict[str, Any], *, max_age_seconds: int = _ACTIVE_WINDOW_SECONDS
    ) -> dict[str, str] | None:
        cleaned = validate_mobile_command(action, arguments)
        cutoff = time.time() - max_age_seconds
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, capabilities FROM devices "
                "WHERE revoked_at IS NULL AND last_seen >= ? ORDER BY last_seen DESC",
                (cutoff,),
            ).fetchall()
            for row in rows:
                try:
                    capabilities = json.loads(row["capabilities"])
                except (TypeError, ValueError):
                    capabilities = {}
                if isinstance(capabilities, dict) and capabilities.get("foreground_service_active") is True:
                    return self._enqueue(db, str(row["id"]), action, cleaned)
            return None

    @staticmethod
    def _prune_terminal_commands(db: sqlite3.Connection, now: float) -> None:
        """Keep command results bounded without deleting results still being awaited."""
        terminal_states = "('completed', 'failed')"
        db.execute(
            "DELETE FROM commands WHERE state IN " + terminal_states + " AND updated_at < ?",
            (now - _COMMAND_RESULT_RETENTION_SECONDS,),
        )
        db.execute(
            """
            DELETE FROM commands
            WHERE id IN (
                SELECT id FROM commands
                WHERE state IN ('completed', 'failed') AND updated_at < ?
                ORDER BY updated_at DESC, created_at DESC, id DESC
                LIMIT -1 OFFSET ?
            )
            """,
            (now - _COMMAND_RESULT_GRACE_SECONDS, _MAX_RETAINED_COMMAND_RESULTS),
        )

    def _enqueue(
        self, db: sqlite3.Connection, device_id: str, action: str, arguments: dict[str, str]
    ) -> dict[str, str]:
        command_id = uuid.uuid4().hex
        now = time.time()
        self._prune_terminal_commands(db, now)
        db.execute(
            "INSERT INTO commands(id, device_id, action, arguments, state, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'pending', ?, ?)",
            (command_id, device_id, action, json.dumps(arguments, ensure_ascii=False), now, now),
        )
        return {"command_id": command_id, "device_id": device_id}

    def next_command(self, device_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self._connect() as db:
            device = db.execute(
                "SELECT id FROM devices WHERE id=? AND revoked_at IS NULL", (device_id,)
            ).fetchone()
            if device is None:
                return None
            # Commands are never replayed automatically: taps and typing are not idempotent.
            db.execute(
                "UPDATE commands SET state='failed', updated_at=?, result=? "
                "WHERE device_id=? AND state IN ('pending', 'delivered') AND created_at < ?",
                (now, json.dumps({"ok": False, "error": "Comando expirou; não será executado atrasado."}),
                 device_id, now - _COMMAND_TTL_SECONDS),
            )
            row = db.execute(
                "SELECT id, action, arguments FROM commands WHERE device_id=? AND state='pending' "
                "ORDER BY created_at LIMIT 1",
                (device_id,),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE commands SET state='delivered', updated_at=?, attempts=attempts+1 WHERE id=?",
                (now, row["id"]),
            )
            return {
                "id": str(row["id"]),
                "action": str(row["action"]),
                "arguments": json.loads(row["arguments"]),
            }

    def complete_command(
        self, device_id: str, command_id: str, ok: bool, result: dict[str, Any]
    ) -> bool:
        if not isinstance(result, dict):
            raise ValueError("Resultado de comando inválido.")
        serialized = json.dumps(result, ensure_ascii=False)
        if len(serialized) > 30000:
            raise ValueError("Resultado de comando Android grande demais.")
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE commands SET state=?, updated_at=?, result=? "
                "WHERE id=? AND device_id=? AND state='delivered' "
                "AND EXISTS (SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL)",
                ("completed" if ok else "failed", time.time(), serialized, command_id, device_id, device_id),
            )
            if cursor.rowcount == 1:
                self._prune_terminal_commands(db, time.time())
                return True
            return False

    def wait_for_result(
        self, device_id: str, command_id: str, *, timeout: float = 30.0
    ) -> dict[str, Any]:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            with self._connect() as db:
                row = db.execute(
                    "SELECT state, result FROM commands WHERE id=? AND device_id=?",
                    (command_id, device_id),
                ).fetchone()
            if row is None:
                return {"state": "missing", "ok": False, "error": "Comando não encontrado."}
            state = str(row["state"])
            if state in {"completed", "failed"}:
                try:
                    payload = json.loads(row["result"])
                except (TypeError, ValueError):
                    payload = {"ok": False, "error": "Resultado inválido."}
                # The database transition is authoritative. A device-supplied result
                # must never be able to forge the terminal state or success flag.
                if not isinstance(payload, dict):
                    payload = {"error": "Resultado inválido."}
                payload.pop("state", None)
                payload.pop("ok", None)
                return {"state": state, "ok": state == "completed", **payload}
            if time.monotonic() >= deadline:
                return {
                    "state": "timeout",
                    "ok": False,
                    "error": "O celular ainda não confirmou o resultado. Verifique se o companion está conectado e autorizado.",
                }
            time.sleep(0.25)

    def device_status(self) -> dict[str, Any]:
        devices = self.list_devices()
        return {
            "devices": devices,
            "connected_count": sum(1 for item in devices if item["connected"]),
        }
