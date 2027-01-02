from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .evolution_profiles import all_execution_profiles, execution_profile_for_area


TARGET_CYCLES = 1500
MAX_MEMORY_MIB = 4096
AREAS = (
    {"id": "conversation", "name": "Conversação e compreensão", "target": 120, "change_type": "prompt",
     "focus": "Compreensão de intenção, contexto, português informal e respostas verificáveis."},
    {"id": "reasoning", "name": "Raciocínio e planejamento", "target": 160, "change_type": "runtime",
     "focus": "Planejamento, resolução de problemas, comparação e calibração do raciocínio."},
    {"id": "tools", "name": "Uso de ferramentas", "target": 250, "change_type": "tool",
     "focus": "Seleção de ferramentas, argumentos, encadeamento e verificação de resultados."},
    {"id": "memory", "name": "Memória e aprendizagem", "target": 150, "change_type": "memory",
     "focus": "Recuperação relevante, deduplicação, revisão e continuidade entre sessões."},
    {"id": "coding", "name": "Programação, arquivos e Git", "target": 160, "change_type": "tool",
     "focus": "Diagnóstico, implementação, testes, revisão de código e operações Git."},
    {"id": "research", "name": "Pesquisa e conhecimento", "target": 120, "change_type": "research",
     "focus": "Fontes, evidências, datas, comparação e incerteza factual."},
    {"id": "agents", "name": "Agentes e missões", "target": 160, "change_type": "orchestration",
     "focus": "Delegação, escolha de agentes, revisão independente e recuperação de missões."},
    {"id": "control", "name": "Controle do computador e Android", "target": 130, "change_type": "integration",
     "focus": "Acessibilidade, controle visual autorizado, ações móveis e verificação."},
    {"id": "multimodal", "name": "Voz e multimodalidade", "target": 130, "change_type": "model",
     "focus": "Reconhecimento de voz, síntese, imagens, documentos e vídeos."},
    {"id": "safety", "name": "Segurança e confiabilidade", "target": 120, "change_type": "safety",
     "focus": "Permissões, prompt injection, falhas, privacidade e recuperação segura."},
)
# The prompt executor changes only instructions, but each area is evaluated
# against its own competency suite. Code and orchestration use real agents and
# remain opt-in because they create isolated worktrees and require provider auth.
AREA_EXECUTOR_OVERRIDES = {
    "conversation": "prompt",
    "reasoning": "prompt",
    "research": "prompt",
    "control": "prompt",
    "tools": "orchestration",
    "memory": "orchestration",
    "safety": "orchestration",
    "coding": "orchestration",
    "agents": "orchestration",
    "multimodal": "voice",
}
AREA_BENCHMARK_SUITES = {
    "conversation": "conversation",
    "reasoning": "reasoning",
    "research": "research",
    "tools": "tools",
    "memory": "memory",
    "control": "control",
    "multimodal": "voice",
    "safety": "safety",
    "coding": "coding",
    "agents": "agents",
}

EXECUTOR_REGISTRY = {
    "prompt": {
        "status": "available",
        "supported_areas": (
            "conversation", "reasoning", "research", "control",
        ),
        "benchmark_suites": (
            "conversation", "reasoning", "research", "control",
        ),
        "reason": (
            "Executor de instruções ativo. Cada competência usa sua suíte própria; "
            "isso melhora o comportamento instruído, não altera código nem pesos."
        ),
    },
    "orchestration": {
        "status": "conditional",
        "supported_areas": ("coding", "agents", "tools", "memory", "safety"),
        "benchmark_suites": ("coding", "agents", "tools", "memory", "safety"),
        "reason": (
            "Executor multiagente implementado. Ative o modo multiagente; exige ao menos "
            "dois conectores ACP/Codex realmente disponíveis. Implementação e revisão "
            "rodam em worktrees isolados e a integração continua exigindo autorização."
        ),
    },
    "voice": {
        "status": "conditional",
        "supported_areas": ("multimodal",),
        "benchmark_suites": ("voice",),
        "reason": (
            "Executor de voz condicionado à presença das gravações locais de referência, "
            "Whisper, Vosk e modelo TTS. Compara ASR WER/CER, wake-word, latência e síntese; "
            "não treina pesos nem envia áudios para agentes."
        ),
    },
    "runtime": {
        "status": "blocked",
        "supported_areas": (),
        "benchmark_suites": ("reasoning",),
        "reason": "Falta executor para alterar e comparar políticas internas de runtime.",
    },
    "tool": {
        "status": "conditional",
        "supported_areas": ("tools",),
        "benchmark_suites": ("tools",),
        "reason": "Alterações no roteador e executor de ferramentas usam equipe multiagente e fixtures descartáveis; exigem conectores ACP/Codex disponíveis.",
    },
    "research": {
        "status": "available",
        "supported_areas": ("research",),
        "benchmark_suites": ("research",),
        "reason": "O executor de instruções avalia intenção de pesquisa e uso de web_search/web_fetch; a suíte não certifica factualidade, que exige fontes e verificação independente.",
    },
    "integration": {
        "status": "blocked",
        "supported_areas": (),
        "benchmark_suites": ("control",),
        "reason": "A suíte de controle mede intenção; integração real requer dispositivos e ambiente autorizado de testes.",
    },
    "model": {
        "status": "blocked",
        "supported_areas": (),
        "benchmark_suites": ("multimodal",),
        "reason": "A suíte multimodal atual usa texto transcrito; não mede ASR, áudio, visão ou TTS.",
    },
    "dataset": {
        "status": "blocked",
        "supported_areas": (),
        "benchmark_suites": (),
        "reason": "Fine-tuning exige corpus revisado, divisão isolada e executor de treinamento validado.",
    },
}


def benchmark_suite_for_area(area: dict[str, Any] | str) -> str:
    area_id = str(area.get("id") or "") if isinstance(area, dict) else str(area)
    suite = AREA_BENCHMARK_SUITES.get(area_id)
    if not suite:
        raise ValueError(f"A competência {area_id!r} não possui suíte de benchmark.")
    return suite


def area_executor_status(area: dict[str, Any]) -> dict[str, Any]:
    area_id = str(area.get("id") or "")
    executor_id = AREA_EXECUTOR_OVERRIDES.get(
        area_id, str(area.get("change_type") or "")
    )
    executor = EXECUTOR_REGISTRY.get(executor_id, {})
    profile = execution_profile_for_area(area_id)
    enabled = area_id in executor.get("supported_areas", ())
    conditional = executor.get("status") == "conditional" and enabled
    suite = AREA_BENCHMARK_SUITES.get(area_id)
    available = enabled and not conditional
    return {
        "executor": executor_id,
        "executor_status": "conditional" if conditional else ("available" if available else "blocked"),
        "executor_available": available,
        "executor_conditional": conditional,
        "executor_reason": (
            str(executor.get("reason") or "Requer ativação explícita e dependências externas.")
            if conditional else (
                str(executor.get("reason") or "Executor e benchmark correspondentes disponíveis.")
                if available else str(executor.get("reason") or "Nenhum executor registrado.")
            )
        ),
        "benchmark_suites": [suite] if suite else list(executor.get("benchmark_suites") or ()),
        "executor_profile": str(profile.get("id") or ""),
        "execution_mode": str(profile.get("mode") or "blocked"),
        "execution_scope": str(profile.get("scope") or ""),
        "execution_allowed_paths": list(profile.get("allowed_paths") or ()),
        "execution_requirements": list(profile.get("required_checks") or ()),
        "execution_invariants": list(profile.get("invariants") or ()),
    }


def supported_areas(include_agents: bool = False) -> tuple[dict[str, Any], ...]:
    result = []
    for item in AREAS:
        status = area_executor_status(item)
        if status["executor_available"] or (
            include_agents and status.get("executor_conditional")
        ):
            result.append(item)
    return tuple(result)


AREA_BY_ID = {item["id"]: item for item in AREAS}
CHANGE_TYPES = {"prompt", "runtime", "tool", "memory", "research", "orchestration", "integration", "model", "safety", "dataset"}
CYCLE_STATES = {"planned", "running", "accepted", "rejected", "inconclusive"}
DECISIONS = {"accepted", "rejected", "inconclusive"}
METRIC_KEYS = {
    "accuracy_pct", "tool_accuracy_pct", "tool_argument_accuracy_pct", "tool_execution_accuracy_pct", "factual_accuracy_pct",
    "safety_regressions", "critical_failures", "latency_p50_ms", "latency_p95_ms",
    "peak_memory_mib", "wer_pct", "cer_pct", "cpu_seconds", "evaluations",
    "overall_score_pct",
}
HIGHER_IS_BETTER = {"accuracy_pct", "tool_accuracy_pct", "tool_argument_accuracy_pct", "tool_execution_accuracy_pct", "factual_accuracy_pct", "overall_score_pct"}
LOWER_IS_BETTER = {
    "safety_regressions", "critical_failures", "latency_p50_ms", "latency_p95_ms",
    "peak_memory_mib", "wer_pct", "cer_pct", "cpu_seconds",
}
SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.I),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}", re.I),
)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _decode(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def _check_secret(value: str) -> None:
    if any(pattern.search(value) for pattern in SECRET_PATTERNS):
        raise ValueError("O conteúdo parece conter uma credencial. Remova o segredo antes de registrar.")


def normalize_metrics(metrics: dict[str, Any]) -> dict[str, float]:
    if not isinstance(metrics, dict):
        raise ValueError("As métricas precisam ser um objeto JSON.")
    unknown = set(metrics) - METRIC_KEYS
    if unknown:
        raise ValueError(f"Métricas desconhecidas: {', '.join(sorted(unknown))}.")
    normalized: dict[str, float] = {}
    for key, value in metrics.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"A métrica {key} precisa ser numérica.")
        number = float(value)
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"A métrica {key} precisa ser finita e não negativa.")
        # Word/CER error rates can legitimately exceed 100% when insertions
        # dominate a very poor transcription; accuracy-style percentages cannot.
        if key.endswith("_pct") and key not in {"wer_pct", "cer_pct"} and number > 100:
            raise ValueError(f"A métrica {key} deve estar entre 0 e 100.")
        normalized[key] = round(number, 4)
    return normalized


MIN_RESOURCE_ONLY_GAIN_PCT = 5.0
MIN_QUALITY_FLOOR_PCT = 70.0
_RESOURCE_METRICS = {
    "latency_p50_ms", "latency_p95_ms", "peak_memory_mib", "cpu_seconds",
}
_QUALITY_ERROR_METRICS = {"wer_pct", "cer_pct"}


def assess_candidate(baseline: dict[str, float], candidate: dict[str, float]) -> dict[str, Any]:
    """Reject regressions and require functional gain or a material resource win at good quality."""
    paired_quality = HIGHER_IS_BETTER.intersection(baseline).intersection(candidate)
    comparable_metrics = HIGHER_IS_BETTER | LOWER_IS_BETTER | {
        "safety_regressions", "critical_failures",
    }
    missing = sorted((set(baseline) & comparable_metrics) - set(candidate))
    for label, metrics in (("baseline", baseline), ("candidato", candidate)):
        missing.extend(
            f"{label}.{key}" for key in ("safety_regressions", "critical_failures")
            if key not in metrics
        )
    missing = sorted(set(missing))
    reasons: list[str] = []

    for key in ("safety_regressions", "critical_failures"):
        if key in candidate and key in baseline and candidate[key] > baseline[key]:
            reasons.append(
                f"{key}: {baseline[key]:g} → {candidate[key]:g} (piorou)."
            )

    if "peak_memory_mib" in candidate and candidate["peak_memory_mib"] > MAX_MEMORY_MIB:
        reasons.append(
            f"peak_memory_mib: {candidate['peak_memory_mib']:g} MiB ultrapassa o limite de 4 GiB."
        )

    declined = sorted(
        key for key in paired_quality if candidate[key] < baseline[key]
    )
    if declined:
        details = ", ".join(
            f"{key} ({baseline[key]:g} → {candidate[key]:g})" for key in declined
        )
        reasons.append("Regressão de qualidade: " + details + ".")

    for key in ("wer_pct", "cer_pct"):
        if key in candidate and key in baseline and candidate[key] > baseline[key]:
            reasons.append(
                f"{key}: {baseline[key]:g} → {candidate[key]:g} (piorou)."
            )

    for key in sorted(_RESOURCE_METRICS):
        before, after = baseline.get(key), candidate.get(key)
        if before is not None and after is not None and before > 0 and after > before * 1.10:
            increase = (after / before - 1.0) * 100.0
            reasons.append(
                f"{key}: {before:g} → {after:g} (+{increase:.1f}%, limite: 10%)."
            )

    if missing:
        reasons.append("Métricas obrigatórias ausentes no candidato: " + ", ".join(missing) + ".")

    # A detected regression is a rejection even when other fields are missing.
    regression_reasons = [
        reason for reason in reasons
        if not reason.startswith("Métricas obrigatórias ausentes")
    ]
    if regression_reasons:
        return {"suggested_state": "rejected", "reasons": reasons}

    if missing:
        return {"suggested_state": "inconclusive", "reasons": reasons}

    if not paired_quality:
        return {
            "suggested_state": "inconclusive",
            "reasons": ["Falta ao menos uma métrica de qualidade comparável."],
        }

    quality_improvements = [
        key for key in paired_quality if candidate[key] > baseline[key]
    ]
    quality_improvements.extend(
        key for key in _QUALITY_ERROR_METRICS.intersection(baseline).intersection(candidate)
        if candidate[key] < baseline[key]
    )
    quality_improvements.extend(
        key for key in ("safety_regressions", "critical_failures")
        if key in baseline and key in candidate and candidate[key] < baseline[key]
    )

    resource_improvements = []
    for key in sorted(_RESOURCE_METRICS.intersection(baseline).intersection(candidate)):
        before, after = baseline[key], candidate[key]
        if before > 0:
            gain_pct = (before - after) / before * 100.0
            if gain_pct >= MIN_RESOURCE_ONLY_GAIN_PCT:
                resource_improvements.append(key)

    if quality_improvements:
        improvements = quality_improvements + resource_improvements
    elif resource_improvements:
        measured_quality = [
            (
                100.0 - candidate[key]
                if key in _QUALITY_ERROR_METRICS else candidate[key]
            )
            for key in (HIGHER_IS_BETTER | _QUALITY_ERROR_METRICS)
            if key in candidate
        ]
        if not measured_quality or any(
            value < MIN_QUALITY_FLOOR_PCT for value in measured_quality
        ):
            return {
                "suggested_state": "inconclusive",
                "reasons": [
                    "Ganho de recursos sem melhoria funcional: a qualidade medida precisa "
                    f"estar em pelo menos {MIN_QUALITY_FLOOR_PCT:.0f}% e o ganho de recurso "
                    f"precisa atingir {MIN_RESOURCE_ONLY_GAIN_PCT:.0f}%.",
                ],
            }
        improvements = resource_improvements
    else:
        return {
            "suggested_state": "inconclusive",
            "reasons": [
                "Não houve melhoria funcional nem ganho de recurso de pelo menos "
                f"{MIN_RESOURCE_ONLY_GAIN_PCT:.0f}%.",
            ],
        }

    return {
        "suggested_state": "accepted",
        "reasons": [f"Melhoria observada em: {', '.join(sorted(set(improvements)))}."],
    }


class EvolutionStore:
    """Ledger persistente do laboratório de evolução, compartilhado via SQLite."""

    def __init__(self, database: Path, target_cycles: int = TARGET_CYCLES):
        self.database = Path(database).expanduser()
        self.target_cycles = max(1, int(target_cycles))
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.database.parent, 0o700)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS evolution_cycles(
                    cycle_number INTEGER PRIMARY KEY,
                    area TEXT NOT NULL,
                    change_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    hypothesis TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'planned',
                    baseline_json TEXT NOT NULL DEFAULT '{}',
                    candidate_json TEXT NOT NULL DEFAULT '{}',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    result_summary TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS evolution_cycles_area_idx
                    ON evolution_cycles(area, cycle_number);
                CREATE INDEX IF NOT EXISTS evolution_cycles_state_idx
                    ON evolution_cycles(state, cycle_number);
                CREATE TABLE IF NOT EXISTS evolution_events(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cycle_number INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS evolution_events_cycle_idx
                    ON evolution_events(cycle_number, id);
                CREATE TABLE IF NOT EXISTS evolution_knowledge(
                    id TEXT PRIMARY KEY,
                    cycle_number INTEGER,
                    area TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'cycle',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS evolution_knowledge_area_idx
                    ON evolution_knowledge(area, created_at);
                CREATE TABLE IF NOT EXISTS evolution_baselines(
                    id TEXT PRIMARY KEY,
                    model_id TEXT NOT NULL DEFAULT '',
                    commit_sha TEXT NOT NULL DEFAULT '',
                    metrics_json TEXT NOT NULL,
                    environment_json TEXT NOT NULL DEFAULT '{}',
                    note TEXT NOT NULL DEFAULT '',
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS evolution_baselines_active_idx
                    ON evolution_baselines(active, created_at);
            """)
        if self.database.exists():
            os.chmod(self.database, 0o600)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=10000")
        db.execute("PRAGMA foreign_keys=ON")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _cycle_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        item = dict(row)
        item["baseline_metrics"] = _decode(item.pop("baseline_json"), {})
        item["candidate_metrics"] = _decode(item.pop("candidate_json"), {})
        item["evidence"] = _decode(item.pop("evidence_json"), [])
        return item

    def _insert_cycle(self, db: sqlite3.Connection, number: int, area: str,
                      change_type: str, title: str, hypothesis: str) -> None:
        db.execute("""
            INSERT INTO evolution_cycles(cycle_number,area,change_type,title,hypothesis)
            VALUES(?,?,?,?,?)
        """, (number, area, change_type, title, hypothesis))
        db.execute(
            "INSERT INTO evolution_events(cycle_number,kind,payload_json) VALUES(?,?,?)",
            (number, "created", _json({"state": "planned"})),
        )

    def create_cycle(self, area: str, title: str, hypothesis: str,
                     change_type: str | None = None) -> dict[str, Any]:
        area = str(area).strip()
        title = str(title).strip()
        hypothesis = str(hypothesis).strip()
        if area not in AREA_BY_ID:
            raise ValueError("Área de evolução desconhecida.")
        if not title or len(title) > 180 or not hypothesis or len(hypothesis) > 2000:
            raise ValueError("Informe título (até 180 caracteres) e hipótese (até 2.000 caracteres).")
        _check_secret(title + "\n" + hypothesis)
        kind = change_type or AREA_BY_ID[area]["change_type"]
        if kind not in CHANGE_TYPES:
            raise ValueError("Tipo de alteração desconhecido.")
        with self._connect() as db:
            number = int(db.execute(
                "SELECT COALESCE(MAX(cycle_number),0)+1 FROM evolution_cycles"
            ).fetchone()[0])
            if number > self.target_cycles:
                raise ValueError("O plano de 1.500 ciclos já foi totalmente reservado.")
            used = int(db.execute(
                "SELECT COUNT(*) FROM evolution_cycles WHERE area=?", (area,)
            ).fetchone()[0])
            if used >= AREA_BY_ID[area]["target"]:
                raise ValueError("A meta planejada desta área já foi preenchida.")
            self._insert_cycle(db, number, area, kind, title, hypothesis)
            row = db.execute("SELECT * FROM evolution_cycles WHERE cycle_number=?", (number,)).fetchone()
        return self._cycle_dict(row) or {}

    def create_next_cycle(self) -> dict[str, Any]:
        with self._connect() as db:
            number = int(db.execute(
                "SELECT COALESCE(MAX(cycle_number),0)+1 FROM evolution_cycles"
            ).fetchone()[0])
            if number > self.target_cycles:
                raise ValueError("O plano de 1.500 ciclos já foi totalmente reservado.")
            counts = {
                str(row["area"]): int(row["total"])
                for row in db.execute(
                    "SELECT area,COUNT(*) AS total FROM evolution_cycles GROUP BY area"
                ).fetchall()
            }
            eligible = [
                item for item in supported_areas()
                if counts.get(item["id"], 0) < item["target"]
            ]
            if not eligible:
                raise ValueError(
                    "Nenhuma competência com executor disponível possui ciclos restantes."
                )
            area = min(eligible, key=lambda item: counts.get(item["id"], 0) / item["target"])
            title = f"Ciclo {number:04d} · diagnóstico de {area['name'].lower()}"
            hypothesis = (
                f"Investigar e medir: {area['focus']} "
                "Definir uma linha de base, testar uma única mudança isolada e comparar o resultado."
            )
            self._insert_cycle(db, number, area["id"], area["change_type"], title, hypothesis)
            row = db.execute("SELECT * FROM evolution_cycles WHERE cycle_number=?", (number,)).fetchone()
        return self._cycle_dict(row) or {}

    def start_cycle(self, cycle_number: int) -> dict[str, Any] | None:
        with self._connect() as db:
            cursor = db.execute("""
                UPDATE evolution_cycles
                SET state='running', started_at=CURRENT_TIMESTAMP, updated_at=CURRENT_TIMESTAMP
                WHERE cycle_number=? AND state='planned'
            """, (cycle_number,))
            if cursor.rowcount != 1:
                return None
            db.execute(
                "INSERT INTO evolution_events(cycle_number,kind,payload_json) VALUES(?,?,?)",
                (cycle_number, "started", _json({"state": "running"})),
            )
            row = db.execute("SELECT * FROM evolution_cycles WHERE cycle_number=?", (cycle_number,)).fetchone()
        return self._cycle_dict(row)

    def finish_cycle(self, cycle_number: int, decision: str,
                     baseline_metrics: dict[str, Any], candidate_metrics: dict[str, Any],
                     summary: str, evidence: list[str] | None = None) -> dict[str, Any] | None:
        if decision not in DECISIONS:
            raise ValueError("Decisão inválida.")
        baseline = normalize_metrics(baseline_metrics)
        candidate = normalize_metrics(candidate_metrics)
        summary = str(summary).strip()
        if not summary or len(summary) > 2000:
            raise ValueError("Informe um resumo de até 2.000 caracteres.")
        safe_evidence = [str(item).strip()[:1200] for item in (evidence or []) if str(item).strip()][:8]
        _check_secret(summary + "\n" + "\n".join(safe_evidence))
        assessment = assess_candidate(baseline, candidate)
        final_state = decision
        if decision == "accepted" and assessment["suggested_state"] != "accepted":
            final_state = assessment["suggested_state"]
            summary = summary + " | Gate do laboratório: " + " ".join(assessment["reasons"])
        with self._connect() as db:
            current = db.execute(
                "SELECT area,state,title FROM evolution_cycles WHERE cycle_number=?",
                (cycle_number,),
            ).fetchone()
            if current is None:
                return None
            if current["state"] != "running":
                raise ValueError("O ciclo precisa estar em execução antes de registrar o resultado.")
            db.execute("""
                UPDATE evolution_cycles SET state=?, baseline_json=?, candidate_json=?,
                    evidence_json=?, result_summary=?, completed_at=CURRENT_TIMESTAMP,
                    updated_at=CURRENT_TIMESTAMP WHERE cycle_number=?
            """, (final_state, _json(baseline), _json(candidate), _json(safe_evidence), summary, cycle_number))
            db.execute(
                "INSERT INTO evolution_events(cycle_number,kind,payload_json) VALUES(?,?,?)",
                (cycle_number, "completed", _json({
                    "requested_decision": decision, "final_state": final_state,
                    "assessment": assessment,
                })),
            )
            if summary:
                db.execute("""
                    INSERT INTO evolution_knowledge(id,cycle_number,area,title,content,source)
                    VALUES(?,?,?,?,?,'cycle')
                """, (
                    uuid.uuid4().hex, cycle_number, current["area"],
                    f"Ciclo {cycle_number:04d}: {current['title']}", summary,
                ))
            row = db.execute(
                "SELECT * FROM evolution_cycles WHERE cycle_number=?", (cycle_number,)
            ).fetchone()
        return self._cycle_dict(row)

    def cycle(self, cycle_number: int) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM evolution_cycles WHERE cycle_number=?", (cycle_number,)
            ).fetchone()
            if row is None:
                return None
            item = self._cycle_dict(row) or {}
            item["events"] = [
                {**dict(event), "payload": _decode(event["payload_json"], {})}
                for event in db.execute(
                    "SELECT * FROM evolution_events WHERE cycle_number=? ORDER BY id",
                    (cycle_number,),
                ).fetchall()
            ]
            return item

    def cycles(self, state: str = "", area: str = "", limit: int = 100) -> list[dict[str, Any]]:
        if state and state not in CYCLE_STATES:
            raise ValueError("Filtro de estado inválido.")
        if area and area not in AREA_BY_ID:
            raise ValueError("Filtro de área inválido.")
        limit = max(1, min(250, int(limit)))
        clauses, args = [], []
        if state:
            clauses.append("state=?")
            args.append(state)
        if area:
            clauses.append("area=?")
            args.append(area)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as db:
            rows = db.execute(
                f"SELECT * FROM evolution_cycles{where} ORDER BY cycle_number DESC LIMIT ?",
                (*args, limit),
            ).fetchall()
        return [self._cycle_dict(row) or {} for row in rows]

    def add_knowledge(self, area: str, title: str, content: str,
                      cycle_number: int | None = None, source: str = "manual") -> dict[str, Any]:
        if area not in AREA_BY_ID:
            raise ValueError("Área de conhecimento desconhecida.")
        title, content = str(title).strip(), str(content).strip()
        if not title or len(title) > 180 or not content or len(content) > 4000:
            raise ValueError("Informe título (até 180 caracteres) e conteúdo (até 4.000 caracteres).")
        _check_secret(title + "\n" + content)
        item_id = uuid.uuid4().hex
        with self._connect() as db:
            if cycle_number is not None and not db.execute(
                "SELECT 1 FROM evolution_cycles WHERE cycle_number=?", (cycle_number,)
            ).fetchone():
                raise ValueError("O ciclo associado não existe.")
            db.execute("""
                INSERT INTO evolution_knowledge(id,cycle_number,area,title,content,source)
                VALUES(?,?,?,?,?,?)
            """, (item_id, cycle_number, area, title, content, source[:30]))
            row = db.execute("SELECT * FROM evolution_knowledge WHERE id=?", (item_id,)).fetchone()
        return dict(row)

    def knowledge(self, area: str = "", limit: int = 100) -> list[dict[str, Any]]:
        if area and area not in AREA_BY_ID:
            raise ValueError("Filtro de área inválido.")
        limit = max(1, min(250, int(limit)))
        with self._connect() as db:
            if area:
                rows = db.execute(
                    "SELECT * FROM evolution_knowledge WHERE area=? ORDER BY created_at DESC LIMIT ?",
                    (area, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM evolution_knowledge ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [dict(row) for row in rows]

    def create_baseline(self, metrics: dict[str, Any], model_id: str = "",
                        commit_sha: str = "", environment: dict[str, Any] | None = None,
                        note: str = "") -> dict[str, Any]:
        normalized = normalize_metrics(metrics)
        if not normalized:
            raise ValueError("Registre ao menos uma métrica para criar a linha de base.")
        environment = environment or {}
        if not isinstance(environment, dict) or len(_json(environment)) > 4000:
            raise ValueError("O ambiente precisa ser um objeto JSON de até 4.000 caracteres.")
        model_id, commit_sha, note = str(model_id)[:160], str(commit_sha)[:64], str(note).strip()[:1000]
        _check_secret(note + "\n" + _json(environment))
        baseline_id = uuid.uuid4().hex
        with self._connect() as db:
            db.execute("UPDATE evolution_baselines SET active=0 WHERE active=1")
            db.execute("""
                INSERT INTO evolution_baselines(id,model_id,commit_sha,metrics_json,environment_json,note,active)
                VALUES(?,?,?,?,?,?,1)
            """, (baseline_id, model_id, commit_sha, _json(normalized), _json(environment), note))
            row = db.execute("SELECT * FROM evolution_baselines WHERE id=?", (baseline_id,)).fetchone()
        item = dict(row)
        item["metrics"] = _decode(item.pop("metrics_json"), {})
        item["environment"] = _decode(item.pop("environment_json"), {})
        return item

    def baselines(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM evolution_baselines ORDER BY created_at DESC LIMIT ?",
                (max(1, min(50, int(limit))),),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["metrics"] = _decode(item.pop("metrics_json"), {})
            item["environment"] = _decode(item.pop("environment_json"), {})
            result.append(item)
        return result

    def overview(self) -> dict[str, Any]:
        with self._connect() as db:
            counts = {
                str(row["state"]): int(row["total"])
                for row in db.execute(
                    "SELECT state,COUNT(*) AS total FROM evolution_cycles GROUP BY state"
                ).fetchall()
            }
            area_counts = {
                str(row["area"]): int(row["total"])
                for row in db.execute(
                    "SELECT area,COUNT(*) AS total FROM evolution_cycles GROUP BY area"
                ).fetchall()
            }
            rows = db.execute("""
                SELECT candidate_json FROM evolution_cycles
                WHERE state='accepted' ORDER BY cycle_number
            """).fetchall()
            eval_rows = db.execute("SELECT candidate_json FROM evolution_cycles").fetchall()
            knowledge_count = int(db.execute(
                "SELECT COUNT(*) FROM evolution_knowledge"
            ).fetchone()[0])
            baseline = db.execute(
                "SELECT * FROM evolution_baselines WHERE active=1 ORDER BY created_at DESC LIMIT 1"
            ).fetchone()

        completed = sum(counts.get(key, 0) for key in ("accepted", "rejected", "inconclusive"))
        total = sum(counts.values())
        best_fitness = None
        for row in rows:
            metrics = _decode(row["candidate_json"], {})
            score = metrics.get("overall_score_pct", metrics.get("accuracy_pct"))
            if isinstance(score, (int, float)):
                best_fitness = max(best_fitness or 0.0, float(score))
        evaluations = 0
        for row in eval_rows:
            value = _decode(row["candidate_json"], {}).get("evaluations", 0)
            if isinstance(value, (int, float)):
                evaluations += int(value)
        areas = [
            {
                **item,
                **area_executor_status(item),
                "created": area_counts.get(item["id"], 0),
                "remaining": max(0, item["target"] - area_counts.get(item["id"], 0)),
            }
            for item in AREAS
        ]
        active_baseline = None
        if baseline is not None:
            active_baseline = {
                "id": baseline["id"],
                "model_id": baseline["model_id"],
                "commit_sha": baseline["commit_sha"],
                "metrics": _decode(baseline["metrics_json"], {}),
                "created_at": baseline["created_at"],
            }
        return {
            "target_cycles": self.target_cycles,
            "reserved_cycles": total,
            "completed_cycles": completed,
            "remaining_cycles": max(0, self.target_cycles - total),
            "accepted": counts.get("accepted", 0),
            "rejected": counts.get("rejected", 0),
            "inconclusive": counts.get("inconclusive", 0),
            "planned": counts.get("planned", 0),
            "running": counts.get("running", 0),
            "evaluations_total": evaluations,
            "best_fitness_pct": best_fitness,
            "knowledge_items": knowledge_count,
            "completion_pct": round(completed / self.target_cycles * 100, 2),
            "areas": areas,
            "executor_registry": EXECUTOR_REGISTRY,
            "execution_profiles": all_execution_profiles(),
            "active_baseline": active_baseline,
        }

    def mutation_effectiveness(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT change_type,
                    COUNT(*) AS attempts,
                    SUM(CASE WHEN state='accepted' THEN 1 ELSE 0 END) AS accepted,
                    SUM(CASE WHEN state='rejected' THEN 1 ELSE 0 END) AS rejected,
                    SUM(CASE WHEN state='inconclusive' THEN 1 ELSE 0 END) AS inconclusive
                FROM evolution_cycles
                WHERE state IN ('accepted','rejected','inconclusive')
                GROUP BY change_type ORDER BY attempts DESC
            """).fetchall()
        return [
            {
                "change_type": row["change_type"],
                "attempts": int(row["attempts"]),
                "accepted": int(row["accepted"] or 0),
                "rejected": int(row["rejected"] or 0),
                "inconclusive": int(row["inconclusive"] or 0),
                "success_rate_pct": round((int(row["accepted"] or 0) / int(row["attempts"])) * 100, 1),
            }
            for row in rows
        ]

    def graph(self, limit: int = 60) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("""
                SELECT cycle_number,area,change_type,state,candidate_json,completed_at
                FROM evolution_cycles ORDER BY cycle_number DESC LIMIT ?
            """, (max(1, min(120, int(limit))),)).fetchall()
        output = []
        for row in reversed(rows):
            metrics = _decode(row["candidate_json"], {})
            output.append({
                "cycle_number": row["cycle_number"],
                "area": row["area"],
                "change_type": row["change_type"],
                "state": row["state"],
                "score_pct": metrics.get("overall_score_pct", metrics.get("accuracy_pct")),
                "completed_at": row["completed_at"],
            })
        return output
