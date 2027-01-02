"""CDE: free-first research providers, telemetry and durable checkpoints."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import APP_DATA_DIR

DEFAULT_CDE_DB = APP_DATA_DIR / "cde.sqlite3"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
MAX_PROMPT_CHARS = 48_000
MAX_RESPONSE_BYTES = 2_000_000


class CDEError(RuntimeError):
    pass


class ProviderUnavailable(CDEError):
    pass


class ProviderRateLimited(CDEError):
    pass


@dataclass(frozen=True)
class ProviderResult:
    provider: str
    model: str
    text: str
    elapsed_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


def _optional_int(value: Any) -> int | None:
    try:
        return max(0, int(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _read_json(response: Any) -> dict[str, Any]:
    raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise CDEError("Resposta do provedor excedeu 2 MB.")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CDEError("O provedor retornou JSON inválido.") from exc
    if not isinstance(result, dict):
        raise CDEError("Formato inesperado retornado pelo provedor.")
    return result


def _post_json(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    request = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=max(2, min(120, timeout))) as response:
            return _read_json(response)
    except urllib.error.HTTPError as exc:
        if exc.code == 429:
            raise ProviderRateLimited("Provedor informou limite de uso (HTTP 429).") from exc
        if exc.code in {401, 403}:
            raise ProviderUnavailable("Autenticação recusada pelo provedor.") from exc
        raise ProviderUnavailable(f"Provedor respondeu HTTP {exc.code}.") from exc
    except (OSError, TimeoutError) as exc:
        raise ProviderUnavailable("Não foi possível conectar ao provedor.") from exc


class GeminiResearchProvider:
    """Gemini generateContent; GEMINI_API_KEY is read from env and never persisted."""

    provider_id = "gemini"

    def __init__(self, api_key: str | None = None, model: str | None = None,
                 timeout: float = 45):
        self.api_key = (api_key if api_key is not None else os.environ.get("GEMINI_API_KEY", "")).strip()
        self.model = model or os.environ.get("LUMA_GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        # No reliable per-request free-only billing switch exists in this API.
        # Require an explicit operator attestation before sending requests.
        self.free_tier_confirmed = os.environ.get("LUMA_GEMINI_FREE_TIER_CONFIRMED", "").casefold() == "true"
        self.timeout = timeout

    def available(self) -> bool:
        return bool(self.api_key and self.free_tier_confirmed)

    def generate(self, prompt: str) -> ProviderResult:
        if not self.available():
            raise ProviderUnavailable("GEMINI_API_KEY não configurada.")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError("Prompt vazio ou acima do limite.")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", self.model):
            raise ValueError("Identificador de modelo Gemini inválido.")
        key = urllib.parse.quote(self.api_key, safe="")
        model = urllib.parse.quote(self.model, safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        started = time.monotonic()
        data = _post_json(url, {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2},
        }, self.timeout)
        candidates = data.get("candidates") or []
        content = candidates[0].get("content", {}) if candidates else {}
        parts = content.get("parts", []) if isinstance(content, dict) else []
        answer = "\n".join(
            str(part.get("text", "")) for part in parts if isinstance(part, dict)
        ).strip()
        if not answer:
            raise CDEError("Gemini não retornou conteúdo textual.")
        usage = data.get("usageMetadata") or {}
        return ProviderResult(
            "gemini", self.model, answer, int((time.monotonic() - started) * 1000),
            _optional_int(usage.get("promptTokenCount")),
            _optional_int(usage.get("candidatesTokenCount")),
        )


class OllamaResearchProvider:
    """Ollama adapter restricted to local loopback; never contacts remote hosts."""

    provider_id = "ollama"

    def __init__(self, base_url: str | None = None, model: str | None = None,
                 timeout: float = 90):
        self.base_url = (base_url or os.environ.get("OLLAMA_HOST") or DEFAULT_OLLAMA_URL).rstrip("/")
        self.model = model or os.environ.get("LUMA_OLLAMA_MODEL", "").strip()
        self.timeout = timeout
        parsed = urllib.parse.urlsplit(self.base_url)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("O CDE aceita somente Ollama local em loopback.")

    def _models(self) -> list[str]:
        try:
            request = urllib.request.Request(self.base_url + "/api/tags", method="GET")
            with urllib.request.urlopen(request, timeout=3) as response:
                data = _read_json(response)
        except (OSError, TimeoutError, urllib.error.HTTPError):
            return []
        return [
            str(item.get("name", "")).strip()
            for item in data.get("models", [])
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        ]

    def available(self) -> bool:
        models = self._models()
        return bool(models and (not self.model or self.model in models))

    def generate(self, prompt: str) -> ProviderResult:
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > MAX_PROMPT_CHARS:
            raise ValueError("Prompt vazio ou acima do limite.")
        models = self._models()
        model = self.model or (models[0] if models else "")
        if not model or model not in models:
            raise ProviderUnavailable("Nenhum modelo Ollama local compatível está disponível.")
        started = time.monotonic()
        data = _post_json(self.base_url + "/api/chat", {
            "model": model, "messages": [{"role": "user", "content": prompt}],
            "stream": False, "options": {"temperature": 0.2},
        }, self.timeout)
        message = data.get("message") or {}
        answer = str(message.get("content", "")).strip()
        if not answer:
            raise CDEError("Ollama não retornou conteúdo textual.")
        return ProviderResult(
            "ollama", model, answer, int((time.monotonic() - started) * 1000),
            _optional_int(data.get("prompt_eval_count")),
            _optional_int(data.get("eval_count")),
        )


class CDEStore:
    """SQLite telemetry and resumable checkpoints; no secrets are accepted."""

    def __init__(self, database: Path | str = DEFAULT_CDE_DB):
        self.database = Path(database).expanduser()
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS provider_usage(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, provider TEXT NOT NULL,
                    model TEXT NOT NULL, elapsed_ms INTEGER NOT NULL,
                    input_tokens INTEGER, output_tokens INTEGER, outcome TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS mission_checkpoints(
                    mission_id TEXT PRIMARY KEY, goal TEXT NOT NULL, state TEXT NOT NULL,
                    checkpoint_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
        try:
            self.database.chmod(0o600)
        except OSError:
            pass

    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def record_usage(self, provider: str, model: str, elapsed_ms: int,
                     input_tokens: int | None, output_tokens: int | None,
                     outcome: str = "success") -> None:
        with self._connect() as db:
            db.execute(
                "INSERT INTO provider_usage(provider,model,elapsed_ms,input_tokens,output_tokens,outcome) "
                "VALUES(?,?,?,?,?,?)",
                (provider, model, max(0, int(elapsed_ms)), input_tokens, output_tokens, outcome),
            )

    def usage_summary(self, provider: str | None = None) -> list[dict[str, Any]]:
        query = ("SELECT provider,COUNT(*) attempts,"
                 "SUM(CASE WHEN outcome='success' THEN 1 ELSE 0 END) successes,"
                 "AVG(elapsed_ms) average_ms,SUM(input_tokens) input_tokens,"
                 "SUM(output_tokens) output_tokens FROM provider_usage")
        args: tuple[Any, ...] = ()
        if provider:
            query += " WHERE provider=?"
            args = (provider,)
        query += " GROUP BY provider ORDER BY provider"
        with self._connect() as db:
            return [dict(row) for row in db.execute(query, args)]

    def save_checkpoint(self, goal: str, checkpoint: dict[str, Any],
                        mission_id: str | None = None, state: str = "checkpointed") -> str:
        if not isinstance(goal, str) or not goal.strip() or len(goal) > 8000:
            raise ValueError("Objetivo vazio ou acima de 8.000 caracteres.")
        if not isinstance(checkpoint, dict):
            raise ValueError("Checkpoint precisa ser um objeto.")
        if len(json.dumps(checkpoint, ensure_ascii=False)) > 96_000:
            raise ValueError("Checkpoint excede 96 KB.")
        identifier = mission_id or uuid.uuid4().hex[:12]
        if not re.fullmatch(r"[a-f0-9]{12}", identifier):
            raise ValueError("Identificador de missão inválido.")
        with self._connect() as db:
            db.execute(
                "INSERT INTO mission_checkpoints(mission_id,goal,state,checkpoint_json) "
                "VALUES(?,?,?,?) ON CONFLICT(mission_id) DO UPDATE SET "
                "goal=excluded.goal,state=excluded.state,checkpoint_json=excluded.checkpoint_json,"
                "updated_at=CURRENT_TIMESTAMP",
                (identifier, goal.strip(), state, json.dumps(checkpoint, ensure_ascii=False)),
            )
        return identifier

    def load_checkpoint(self, mission_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT mission_id,goal,state,checkpoint_json,updated_at "
                "FROM mission_checkpoints WHERE mission_id=?", (mission_id,)
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["checkpoint"] = json.loads(result.pop("checkpoint_json"))
        return result


class CDEResearchRouter:
    """free_first policy: local Ollama first, Gemini API as fallback."""

    def __init__(self, store: CDEStore | None = None,
                 ollama: OllamaResearchProvider | None = None,
                 gemini: GeminiResearchProvider | None = None):
        self.store = store or CDEStore()
        self.ollama = ollama or OllamaResearchProvider()
        self.gemini = gemini or GeminiResearchProvider()

    def provider_order(self) -> list[str]:
        order = []
        if self.ollama.available():
            order.append("ollama")
        if self.gemini.available():
            order.append("gemini")
        return order

    def research(self, prompt: str) -> ProviderResult:
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("A pesquisa precisa de um objetivo.")
        providers = {"ollama": self.ollama, "gemini": self.gemini}
        failures = []
        for name in self.provider_order():
            provider = providers[name]
            try:
                result = provider.generate(prompt)
                self.store.record_usage(result.provider, result.model, result.elapsed_ms,
                                        result.input_tokens, result.output_tokens)
                return result
            except (ProviderUnavailable, ProviderRateLimited, CDEError) as exc:
                failures.append(f"{name}: {exc}")
                outcome = "limited" if isinstance(exc, ProviderRateLimited) else "failed"
                self.store.record_usage(name, getattr(provider, "model", "unknown"),
                                        0, None, None, outcome)
        raise ProviderUnavailable(
            "Nenhum provedor de pesquisa concluiu a tarefa. " + "; ".join(failures)
        )


def create_checkpoint(goal: str, step_id: str, status: str, *,
                      agent: str = "", branch: str = "", worktree: str = "",
                      completed_steps: list[str] | None = None,
                      pending_steps: list[str] | None = None,
                      validation: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create portable progress metadata; credentials/process handles are excluded."""
    return {
        "step_id": str(step_id), "status": str(status), "agent": str(agent),
        "branch": str(branch), "worktree": str(worktree),
        "completed_steps": list(completed_steps or []),
        "pending_steps": list(pending_steps or []),
        "validation": dict(validation or {}), "saved_at": int(time.time()),
    }
