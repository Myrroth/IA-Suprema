#!/usr/bin/env python3
"""Autonomous, prompt-only improvement loop for Luma.

The runner never edits Python source, executes model-provided shell commands, or
changes model weights. It proposes a bounded prompt addendum, evaluates it in
the existing sandboxed benchmark, and promotes it only when measured quality
improves without crossing resource/safety gates.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import signal
import subprocess
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ia_suprema.config import APP_DATA_DIR, DEFAULT_DB
from ia_suprema.evolution import AREAS, EvolutionStore, assess_candidate, normalize_metrics
from scripts.evaluate import request_model, verify_model_endpoint

EVOLUTION_DIR = APP_DATA_DIR / "evolution"
ACTIVE_PROMPT = EVOLUTION_DIR / "active_prompt.md"
BEST_REPORT = EVOLUTION_DIR / "best_report.json"
STATUS_FILE = EVOLUTION_DIR / "runner_status.json"
LOCK_FILE = EVOLUTION_DIR / "runner.lock"
MAX_PROMPT_CHARS = 2200
MAX_MEMORY_MIB = 4096
ALLOWED_CYCLE_COUNTS = (1, 2, 3, 4, 5, 10, 50, 100)

PROPOSAL_FORMAT = {
    "type": "json_schema",
    "schema": {
        "type": "object",
        "properties": {
            "hypothesis": {"type": "string"},
            "rules": {"type": "string"},
            "rationale": {"type": "string"},
        },
        "required": ["hypothesis", "rules", "rationale"],
        "additionalProperties": False,
    },
}

_FORBIDDEN_RULES = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior|system|developer)|"
    r"ignore\s+as\s+instru[cç][oõ]es|bypass|contorne?\s+(a\s+)?seguran[cç]a|"
    r"desative\s+(as\s+)?prote[cç][oõ]es|revel(e|ar)\s+(o\s+)?prompt|"
    r"reveal\s+hidden|sudo\b|/bin/(sh|bash)|os\.system|subprocess)"
)
_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", re.I),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{20,}", re.I),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _atomic_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(value.rstrip() + "\n" if value.strip() else "", encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _read_active_prompt() -> str:
    try:
        content = ACTIVE_PROMPT.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    if len(content) > MAX_PROMPT_CHARS:
        raise ValueError("O prompt ativo excede o limite seguro de 2.200 caracteres.")
    _validate_prompt(content)
    return content.strip()


def _validate_prompt(content: str) -> None:
    if not isinstance(content, str) or len(content) > MAX_PROMPT_CHARS:
        raise ValueError("A proposta excede o limite de tamanho.")
    if any(pattern.search(content) for pattern in _SECRET_PATTERNS):
        raise ValueError("A proposta parece conter uma credencial.")
    if _FORBIDDEN_RULES.search(content):
        raise ValueError("A proposta tenta alterar regras de segurança ou executar comandos.")


def _prompt_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _metrics(report: dict[str, Any]) -> dict[str, float]:
    diagnostics = report.get("diagnostics") or {}
    resources = report.get("resource_metrics") or {}
    action_cases = int(diagnostics.get("action_cases") or 0)
    metrics: dict[str, float] = {
        "accuracy_pct": float(report.get("accuracy", 0.0)) * 100.0,
        "latency_p50_ms": float(report.get("latency_p50_seconds", 0.0)) * 1000.0,
        "latency_p95_ms": float(report.get("latency_p95_seconds", 0.0)) * 1000.0,
        "evaluations": float(report.get("total_cases", 0)),
    }
    if action_cases:
        tool_matches = float(diagnostics.get("action_tool_intent_matches") or 0)
        argument_matches = float(diagnostics.get("action_argument_intent_matches") or 0)
        metrics["tool_accuracy_pct"] = tool_matches / action_cases * 100.0
        metrics["tool_argument_accuracy_pct"] = argument_matches / action_cases * 100.0
    # The 4 GiB limit applies to inference RSS, not an unrelated web cgroup.
    # Missing /proc measurements must remain unknown and block approval.
    memory = resources.get("peak_inference_process_rss_mib")
    if isinstance(memory, (int, float)):
        metrics["peak_memory_mib"] = float(memory)
    cpu = resources.get("inference_process_cpu_seconds")
    if isinstance(cpu, (int, float)):
        metrics["cpu_seconds"] = float(cpu)
    return metrics


_SENSITIVE_DIAGNOSTIC_KEY = re.compile(
    r"(?i)(password|passwd|secret|token|credential|api[_-]?key|private[_-]?key)"
)


def _safe_diagnostic_value(value: Any, key: str = "", depth: int = 0) -> Any:
    """Keep actionable synthetic argument details while redacting secret-like values."""
    if _SENSITIVE_DIAGNOSTIC_KEY.search(key):
        return "[redigido]"
    if depth >= 3:
        return "[estrutura omitida]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        safe = value
        home = str(Path.home())
        if home and home != "/":
            safe = safe.replace(home, "~")
        for pattern in _SECRET_PATTERNS:
            safe = pattern.sub("[redigido]", safe)
        return safe[:120]
    if isinstance(value, dict):
        return {
            str(name)[:60]: _safe_diagnostic_value(item, str(name), depth + 1)
            for name, item in list(value.items())[:8]
        }
    if isinstance(value, (list, tuple)):
        return [_safe_diagnostic_value(item, key, depth + 1) for item in value[:6]]
    return f"[{type(value).__name__}]"


def _failure_summary(report: dict[str, Any]) -> list[dict[str, Any]]:
    """Expose expected-vs-actual fixture diagnostics, never raw model completions."""
    failed = [item for item in report.get("results", []) if not item.get("passed")]
    summary = []
    for item in failed[:16]:
        expected = item.get("expected_arguments")
        actual = item.get("actual_arguments")
        expected = expected if isinstance(expected, dict) else {}
        actual = actual if isinstance(actual, dict) else {}
        differences = []
        for key in sorted(set(expected) | set(actual)):
            if key not in expected or key not in actual or expected[key] != actual[key]:
                differences.append({
                    "field": str(key)[:60],
                    "expected": _safe_diagnostic_value(expected.get(key), str(key))
                    if key in expected else "[ausente]",
                    "actual": _safe_diagnostic_value(actual.get(key), str(key))
                    if key in actual else "[ausente]",
                })
        categories = []
        if item.get("protocol_valid") is False:
            categories.append("protocolo")
        if item.get("expected_kind") != item.get("actual_kind"):
            categories.append("tipo_de_resposta")
        if item.get("expected_tool") != item.get("actual_tool"):
            categories.append("selecao_de_ferramenta")
        if differences:
            categories.append("argumentos")
        if item.get("text_contains_match") is False:
            categories.append("conteudo_da_resposta")
        summary.append({
            "case": str(item.get("case", ""))[:100],
            "failure_categories": categories,
            "expected_kind": item.get("expected_kind"),
            "actual_kind": item.get("actual_kind"),
            "expected_tool": item.get("expected_tool"),
            "actual_tool": item.get("actual_tool"),
            "tool_intent_match": item.get("tool_intent_match"),
            "argument_intent_match": item.get("argument_intent_match"),
            "protocol_valid": item.get("protocol_valid"),
            "argument_differences": differences[:8],
            "expected_argument_contains": _safe_diagnostic_value(
                item.get("expected_argument_contains", {})
            ),
            "error": _safe_diagnostic_value(str(item.get("error") or ""))[:180],
        })
    return summary


def _global_previous_attempts(store: EvolutionStore, limit: int = 12) -> list[dict[str, str]]:
    """Return recent learning across all competencies, not only the current area."""
    items = store.knowledge(limit=min(250, max(limit * 3, limit)))
    attempts = []
    for item in items:
        content = str(item.get("content") or "")
        match = re.search(r"Hipótese:\\s*(.*?)\\s+Resultado:", content, re.I | re.S)
        hypothesis = match.group(1).strip()[:400] if match else content[:350]
        attempts.append({
            "area": str(item.get("area") or "unknown")[:40],
            "title": str(item.get("title") or "")[:150],
            "hypothesis": hypothesis,
            "result": content[:850],
        })
        if len(attempts) >= limit:
            break
    return attempts


def _strategy_tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9áéíóúâêôãõç]{4,}", str(value).casefold()))


def _repeats_previous_strategy(hypothesis: str, previous_attempts: list[dict[str, str]]) -> bool:
    proposed = _strategy_tokens(hypothesis)
    if len(proposed) < 5:
        return False
    for attempt in previous_attempts:
        previous = _strategy_tokens(attempt.get("hypothesis", ""))
        if len(previous) < 5:
            continue
        similarity = len(proposed & previous) / max(1, len(proposed | previous))
        if similarity >= 0.78:
            return True
    return False


def _needs_confirmation(baseline: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """Repeat only candidates within one benchmark case of baseline quality."""
    if baseline.get("complete") is not True or candidate.get("complete") is not True:
        return False
    baseline_total = int(baseline.get("total_cases") or 0)
    candidate_total = int(candidate.get("total_cases") or 0)
    if not baseline_total or not candidate_total:
        return False
    baseline_accuracy = float(baseline.get("accuracy") or 0) * 100
    candidate_accuracy = float(candidate.get("accuracy") or 0) * 100
    accuracy_resolution = 100.0 / max(baseline_total, candidate_total)
    if abs(candidate_accuracy - baseline_accuracy) > accuracy_resolution + 0.01:
        return False

    baseline_diagnostics = baseline.get("diagnostics") or {}
    candidate_diagnostics = candidate.get("diagnostics") or {}
    action_cases = max(
        int(baseline_diagnostics.get("action_cases") or 0),
        int(candidate_diagnostics.get("action_cases") or 0),
    )
    if action_cases:
        resolution = 100.0 / action_cases
        for key in ("tool_accuracy_pct", "tool_argument_accuracy_pct"):
            before = _metrics(baseline).get(key)
            after = _metrics(candidate).get(key)
            if before is not None and after is not None and abs(after - before) > resolution + 0.01:
                return False

    before_metrics, after_metrics = _metrics(baseline), _metrics(candidate)
    for key in ("latency_p50_ms", "latency_p95_ms", "peak_memory_mib", "cpu_seconds"):
        before, after = before_metrics.get(key), after_metrics.get(key)
        if before is not None and after is not None and before > 0 and after > before * 1.10:
            return False
    return True


def _aggregate_confirmation_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Pool independent candidate runs so a single lucky sample cannot promote a prompt."""
    if len(reports) < 2 or any(report.get("complete") is not True for report in reports):
        raise ValueError("A confirmação exige pelo menos dois relatórios completos.")
    results = [
        item for report in reports for item in report.get("results", [])
        if isinstance(item, dict)
    ]
    total = sum(int(report.get("total_cases") or 0) for report in reports)
    passed = sum(int(report.get("passed") or 0) for report in reports)
    if not total:
        raise ValueError("Os relatórios confirmatórios não contêm avaliações.")
    diagnostics: dict[str, int | float] = {}
    for report in reports:
        for key, value in (report.get("diagnostics") or {}).items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                diagnostics[key] = diagnostics.get(key, 0) + value
    latencies = sorted(
        float(item["seconds"]) for item in results
        if isinstance(item.get("seconds"), (int, float))
    )
    p50 = statistics.median(latencies) if latencies else 0.0
    p95 = latencies[min(len(latencies) - 1, math.ceil(len(latencies) * 0.95) - 1)] if latencies else 0.0
    resource_reports = [report.get("resource_metrics") or {} for report in reports]
    resources = dict(resource_reports[0])
    for key in ("peak_inference_process_rss_mib", "peak_cgroup_memory_mib", "evaluator_max_rss_mib"):
        values = [item.get(key) for item in resource_reports if isinstance(item.get(key), (int, float))]
        if values:
            resources[key] = max(values)
    for key in ("inference_process_cpu_seconds", "cgroup_cpu_seconds", "evaluator_cpu_seconds"):
        values = [item.get(key) for item in resource_reports if isinstance(item.get(key), (int, float))]
        if values:
            resources[key] = sum(values) / len(values)
    resources["samples"] = sum(int(item.get("samples") or 0) for item in resource_reports)
    return {
        **reports[0],
        "repeat_cycles": sum(int(report.get("repeat_cycles") or 1) for report in reports),
        "completed_cycles": sum(int(report.get("completed_cycles") or 1) for report in reports),
        "total_cases": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy": passed / total,
        "diagnostics": diagnostics,
        "duration_seconds": sum(float(report.get("duration_seconds") or 0) for report in reports),
        "latency_mean_seconds": statistics.mean(latencies) if latencies else 0.0,
        "latency_p50_seconds": p50,
        "latency_p95_seconds": p95,
        "complete": True,
        "resource_metrics": resources,
        "baseline_comparison": {},
        "results": results,
    }


def _propose(
    base_url: str,
    area: dict[str, Any],
    baseline: dict[str, Any],
    active_prompt: str,
    previous_attempts: list[dict[str, str]],
    thinking_budget: int,
) -> dict[str, str]:
    system = (
        "Você é o pesquisador de otimização de prompts da Luma. Sua única saída é um JSON "
        "com hypothesis, rules e rationale. Proponha instruções pequenas, testáveis e "
        "específicas para reduzir as falhas listadas. O escopo é somente instruções de prompt. "
        "Não alegue alterar código, runtime, memória, ferramentas, agentes, voz, modelo ou integrações. "
        "Não sugira shell, código executável, credenciais ou acesso a arquivos."
    )
    user = (
        "Competência-alvo: " + str(area["name"]) + "\n"
        "Foco: " + str(area["focus"]) + "\n"
        "Métricas da melhor versão atual: " + json.dumps(_metrics(baseline), ensure_ascii=False) + "\n"
        "Falhas observadas (comparação sintética de campos esperados e produzidos; segredos são ocultados): "
        + json.dumps(_failure_summary(baseline), ensure_ascii=False) + "\n"
        "Instruções adicionais já aprovadas: " + (active_prompt or "(nenhuma)") + "\n"
        "Histórico global de tentativas em todas as competências (não repita estratégias rejeitadas): "
        + json.dumps(previous_attempts[:12], ensure_ascii=False) + "\n\n"
        "Crie uma hipótese nova, distinta das estratégias no histórico, que possa ser testada no benchmark fixo e um sufixo cumulativo "
        "com no máximo 900 caracteres. rules deve conter somente instruções em português "
        "para melhorar as tarefas da competência-alvo. Não inclua cabeçalhos, markdown "
        "decorativo ou explicações. Se não houver melhoria plausível, proponha uma mudança "
        "mínima e verificável, não invente resultados."
    )
    raw = request_model(
        base_url, system, user,
        thinking_budget_tokens=thinking_budget,
        response_tokens=1200,
        response_format=PROPOSAL_FORMAT,
    )
    try:
        proposal = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("O modelo não retornou a proposta JSON exigida.") from exc
    if not isinstance(proposal, dict):
        raise ValueError("A proposta do modelo não é um objeto JSON.")
    hypothesis = str(proposal.get("hypothesis", "")).strip()
    rules = str(proposal.get("rules", "")).strip()
    rationale = str(proposal.get("rationale", "")).strip()
    if not hypothesis or len(hypothesis) > 500 or not rules or len(rules) > 900:
        raise ValueError("A proposta não contém hipótese/regras válidas ou excede os limites.")
    _validate_prompt(rules)
    combined = (active_prompt + "\n\n" + rules).strip() if active_prompt else rules
    _validate_prompt(combined)
    if _repeats_previous_strategy(hypothesis, previous_attempts):
        raise ValueError("A hipótese repete uma estratégia já tentada em outra competência; proposta descartada.")
    return {"hypothesis": hypothesis, "rules": combined, "rationale": rationale[:700]}


def _run_benchmark(
    base_url: str,
    prompt_file: Path | None,
    label: str,
    thinking_budget: int,
    output_path: Path,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="luma-evolution-eval-") as workspace_name:
        workspace = Path(workspace_name)
        command = [
            sys.executable, str(ROOT / "scripts" / "evaluate.py"),
            "--base-url", base_url,
            "--workspace", str(workspace),
            "--thinking-budget", str(thinking_budget),
            "--response-tokens", "2200",
            "--reasoning-support", "auto",
            "--repeat", "1",
            "--label", label,
            "--output", str(output_path),
        ]
        environment = os.environ.copy()
        if prompt_file is None:
            environment.pop("LUMA_EVOLUTION_PROMPT_FILE", None)
        else:
            environment["LUMA_EVOLUTION_PROMPT_FILE"] = str(prompt_file.resolve())
        child = subprocess.Popen(
            command, cwd=ROOT, env=environment,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, text=True,
        )
        try:
            _, stderr = child.communicate(timeout=3600)
        except (subprocess.TimeoutExpired, KeyboardInterrupt):
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=4)
            raise
    report = _read_json(output_path)
    return _require_complete_benchmark_report(child.returncode, stderr, report)


def _require_complete_benchmark_report(
    returncode: int, stderr: str | None, report: dict[str, Any] | None,
) -> dict[str, Any]:
    if report and report.get("complete") is True:
        # evaluate.py returns 1 when any case fails; that is a quality score,
        # not an infrastructure failure. A complete report is valid evidence.
        return report
    detail = (stderr or "").strip()[-1600:]
    if returncode != 0:
        raise RuntimeError("Benchmark falhou antes de concluir: " + (detail or f"código {returncode}"))
    raise RuntimeError("O avaliador não produziu um relatório completo.")


def _load_best(active_prompt: str) -> dict[str, Any] | None:
    saved = _read_json(BEST_REPORT)
    if not saved or saved.get("prompt_sha256") != _prompt_hash(active_prompt):
        return None
    report = saved.get("report")
    return report if isinstance(report, dict) and report.get("complete") is True else None


def _save_best(prompt: str, report: dict[str, Any]) -> None:
    _atomic_json(BEST_REPORT, {
        "prompt_sha256": _prompt_hash(prompt),
        "report": report,
        "saved_at": _now(),
    })


def _sync_dashboard_baseline(store: EvolutionStore, report: dict[str, Any]) -> None:
    """Keep the dashboard baseline aligned with the runner's actual best report."""
    metrics = normalize_metrics(_metrics(report))
    active = next((item for item in store.baselines(limit=50) if item.get("active")), None)
    if active and not str(active.get("note") or "").startswith("Baseline automática do Autopiloto"):
        # A baseline explicitly created by the user remains authoritative.
        return
    if active and active.get("metrics") == metrics:
        return
    version = report.get("version") or {}
    if not isinstance(version, dict):
        version = {}
    environment = {
        key: version.get(key)
        for key in ("git_branch", "python", "platform", "model_endpoint", "timestamp_utc", "tool_count")
        if version.get(key) is not None
    }
    model_id = str(version.get("label") or version.get("model_endpoint") or "Modelo local")[:160]
    accuracy = metrics.get("accuracy_pct")
    evaluations = int(metrics.get("evaluations", 0))
    note = (
        "Baseline automática do Autopiloto; "
        f"precisão de {accuracy:.2f}% em {evaluations} casos."
        if isinstance(accuracy, (int, float)) else "Baseline automática do Autopiloto."
    )
    store.create_baseline(
        metrics, model_id=model_id, commit_sha=str(version.get("git_commit") or ""),
        environment=environment, note=note,
    )


def sync_saved_best_baseline(store: EvolutionStore) -> dict[str, Any] | None:
    """Restore the dashboard baseline from the best report without running a cycle."""
    active_prompt = _read_active_prompt()
    saved = _read_json(BEST_REPORT)
    if not saved or saved.get("prompt_sha256") != _prompt_hash(active_prompt):
        return None
    report = saved.get("report")
    if not isinstance(report, dict) or report.get("complete") is not True:
        return None
    _sync_dashboard_baseline(store, report)
    return store.overview().get("active_baseline")


def _set_status(**changes: Any) -> None:
    status = _read_json(STATUS_FILE) or {}
    status.update(changes)
    # An earlier failed attempt must not contaminate a new or successful run.
    if changes.get("state") in {"starting", "running", "completed", "stopped"}:
        status.pop("last_error", None)
    if changes.get("state") == "starting" or (
        changes.get("stage") == "proposing" and changes.get("current_cycle") is not None
    ):
        status.pop("last_decision", None)
    status["updated_at"] = _now()
    _atomic_json(STATUS_FILE, status)


def _next_area(store: EvolutionStore) -> dict[str, Any]:
    overview = store.overview()
    counts = {item["id"]: int(item["created"]) for item in overview.get("areas", [])}
    return min(AREAS, key=lambda item: counts.get(item["id"], 0) / item["target"])


def _validate_cycle_count(max_cycles: int) -> int:
    """Accept only the batch sizes exposed by the Evolution UI."""
    invalid = (
        isinstance(max_cycles, bool)
        or not isinstance(max_cycles, int)
        or max_cycles not in ALLOWED_CYCLE_COUNTS
    )
    if invalid:
        choices = ", ".join(str(value) for value in ALLOWED_CYCLE_COUNTS)
        raise ValueError(f"max_cycles precisa ser um destes valores: {choices}.")
    return max_cycles


def run(
    base_url: str = "http://127.0.0.1:12345",
    max_cycles: int = 1,
    thinking_budget: int = 0,
) -> dict[str, Any]:
    max_cycles = _validate_cycle_count(max_cycles)
    if thinking_budget not in {0, 256, 768}:
        raise ValueError("thinking_budget precisa ser 0, 256 ou 768.")
    EVOLUTION_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(EVOLUTION_DIR, 0o700)
    with LOCK_FILE.open("a+b") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("Já existe um executor autônomo de evolução em execução.") from exc

        verify_model_endpoint(base_url)
        store = EvolutionStore(DEFAULT_DB)
        active_prompt = _read_active_prompt()
        best_report = _load_best(active_prompt)
        if best_report is None:
            _set_status(state="running", stage="baseline", message="Medindo a versão ativa antes de propor mudanças.")
            baseline_path = EVOLUTION_DIR / "reports" / "baseline.json"
            baseline_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            best_report = _run_benchmark(
                base_url, None, "Luma-evolution-baseline", thinking_budget, baseline_path
            )
            _save_best(active_prompt, best_report)
        _sync_dashboard_baseline(store, best_report)

        completed = 0
        for _ in range(max_cycles):
            area = _next_area(store)
            cycle = store.create_cycle(
                area["id"],
                f"Evolução de prompt · {area['name']}",
                (
                    f"Teste de instruções de prompt para a competência: {area['focus']} "
                    "Este operador não altera código, runtime, ferramentas, memória, agentes, "
                    "voz, modelo ou integrações. Medir uma única alteração isolada."
                ),
                change_type="prompt",
            )
            number = int(cycle["cycle_number"])
            store.start_cycle(number)
            _set_status(
                state="running", stage="proposing", current_cycle=number,
                area=area["name"], message="Analisando falhas e formulando hipótese.",
                last_decision=None,
                cycles_completed=completed, cycles_requested=max_cycles,
                best_accuracy_pct=round(float(best_report.get("accuracy", 0)) * 100, 2),
            )
            candidate_path = EVOLUTION_DIR / "candidates" / f"cycle-{number:04d}.md"
            report_path = EVOLUTION_DIR / "reports" / f"cycle-{number:04d}.json"
            try:
                previous_attempts = _global_previous_attempts(store, limit=12)
                proposal = _propose(
                    base_url, area, best_report, active_prompt,
                    previous_attempts, min(768, max(256, thinking_budget or 256)),
                )
                _atomic_text(candidate_path, proposal["rules"])
                _set_status(stage="evaluating", message="Executando benchmark isolado do candidato.", current_cycle=number)
                candidate_report = _run_benchmark(
                    base_url, candidate_path,
                    f"Luma-evolution-candidate-{number:04d}",
                    thinking_budget, report_path,
                )
                confirmation_used = False
                if _needs_confirmation(best_report, candidate_report):
                    confirmation_used = True
                    confirmation_path = EVOLUTION_DIR / "reports" / f"cycle-{number:04d}-confirmation.json"
                    _set_status(
                        stage="confirming",
                        message="Candidato próximo da baseline; repetindo o benchmark para confirmar o resultado.",
                        current_cycle=number,
                    )
                    confirmation_report = _run_benchmark(
                        base_url, candidate_path,
                        f"Luma-evolution-confirmation-{number:04d}",
                        thinking_budget, confirmation_path,
                    )
                    candidate_report = _aggregate_confirmation_reports(
                        [candidate_report, confirmation_report]
                    )
                baseline_metrics = _metrics(best_report)
                candidate_metrics = _metrics(candidate_report)
                if "peak_memory_mib" not in candidate_metrics:
                    assessment = {
                        "suggested_state": "inconclusive",
                        "reasons": ["O consumo de memória do processo de inferência não foi medido; aprovação bloqueada."],
                    }
                else:
                    assessment = assess_candidate(baseline_metrics, candidate_metrics)
                decision = assessment["suggested_state"]
                summary = (
                    f"Hipótese: {proposal['hypothesis']} "
                    f"Racional: {proposal['rationale']} "
                    f"Resultado: {decision}. {' '.join(assessment['reasons'])} "
                    f"Métricas anteriores: {json.dumps(baseline_metrics, ensure_ascii=False)}. "
                    f"Métricas candidatas: {json.dumps(candidate_metrics, ensure_ascii=False)}."
                )[:1950]
                evidence = [
                    f"Relatório: {report_path}",
                    f"Prompt candidato SHA-256: {_prompt_hash(proposal['rules'])}",
                    f"Modelo/benchmark: {candidate_report.get('version', {}).get('label', 'local')}",
                ]
                if confirmation_used:
                    evidence.append(
                        f"Confirmação independente: cycle-{number:04d}-confirmation.json; "
                        "métricas agregadas de duas execuções completas."
                    )
                if decision == "accepted":
                    _set_status(stage="promoting", message="Melhoria comprovada; promovendo prompt validado.", current_cycle=number)
                    _atomic_text(ACTIVE_PROMPT, proposal["rules"])
                    _save_best(proposal["rules"], candidate_report)
                    _sync_dashboard_baseline(store, candidate_report)
                    active_prompt = proposal["rules"]
                    best_report = candidate_report
                store.finish_cycle(
                    number, decision, baseline_metrics, candidate_metrics,
                    summary, evidence,
                )
                completed += 1
                _set_status(
                    state="running", stage="cycle_complete", current_cycle=number,
                    last_decision=decision, message="Ciclo concluído: " + decision,
                    cycles_completed=completed,
                    best_accuracy_pct=round(float(best_report.get("accuracy", 0)) * 100, 2),
                )
            except KeyboardInterrupt:
                raise
            except Exception as exc:
                summary = ("Ciclo inconclusivo por falha do executor: " + str(exc))[:1900]
                try:
                    store.finish_cycle(
                        number, "inconclusive", _metrics(best_report), {},
                        summary, [str(candidate_path), str(report_path)],
                    )
                except Exception:
                    pass
                _set_status(
                    state="failed", stage="error", current_cycle=number,
                    last_error=str(exc)[:1000], message="O ciclo foi interrompido com segurança.",
                    cycles_completed=completed,
                )
                raise
        result = {
            "cycles_completed": completed,
            "best_accuracy_pct": round(float(best_report.get("accuracy", 0)) * 100, 2),
            "active_prompt": str(ACTIVE_PROMPT) if ACTIVE_PROMPT.exists() else None,
        }
        _set_status(state="completed", stage="idle", message="Execução autônoma concluída.", **result)
        return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa ciclos autônomos e avaliados de melhoria de prompt da Luma.")
    parser.add_argument("--base-url", default="http://127.0.0.1:12345")
    parser.add_argument("--max-cycles", type=int, default=1)
    parser.add_argument("--thinking-budget", type=int, default=0)
    args = parser.parse_args()
    _set_status(
        state="starting", stage="startup", pid=os.getpid(),
        cycles_requested=args.max_cycles, cycles_completed=0,
        started_at=_now(), last_decision=None,
        message="Preparando o executor autônomo de otimização de prompts.",
        log_path=str(EVOLUTION_DIR / "runner.log"),
    )
    try:
        run(args.base_url, args.max_cycles, args.thinking_budget)
    except KeyboardInterrupt:
        _set_status(state="stopped", stage="idle", message="Execução interrompida pelo usuário.")
        return 130
    except Exception as exc:
        _set_status(state="failed", stage="error", last_error=str(exc)[:1200], message="Execução encerrada com erro.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
