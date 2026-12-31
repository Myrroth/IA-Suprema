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
import os
import re
import signal
import subprocess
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
from ia_suprema.evolution import AREAS, EvolutionStore, assess_candidate
from scripts.evaluate import request_model, verify_model_endpoint

EVOLUTION_DIR = APP_DATA_DIR / "evolution"
ACTIVE_PROMPT = EVOLUTION_DIR / "active_prompt.md"
BEST_REPORT = EVOLUTION_DIR / "best_report.json"
STATUS_FILE = EVOLUTION_DIR / "runner_status.json"
LOCK_FILE = EVOLUTION_DIR / "runner.lock"
MAX_PROMPT_CHARS = 2200
MAX_MEMORY_MIB = 4096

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


def _failure_summary(report: dict[str, Any]) -> list[dict[str, Any]]:
    failed = [item for item in report.get("results", []) if not item.get("passed")]
    summary = []
    for item in failed[:12]:
        summary.append({
            "case": str(item.get("case", ""))[:100],
            "expected_kind": item.get("expected_kind"),
            "actual_kind": item.get("actual_kind"),
            "expected_tool": item.get("expected_tool"),
            "actual_tool": item.get("actual_tool"),
            "protocol_valid": item.get("protocol_valid"),
            "error": str(item.get("error") or "")[:180],
        })
    return summary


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
        "específicas para reduzir as falhas listadas. Não reescreva o prompt-base. "
        "Não altere permissões, segurança, privacidade, ferramentas ou formatos JSON. "
        "Não sugira shell, código executável, credenciais ou acesso a arquivos."
    )
    user = (
        "Competência-alvo: " + str(area["name"]) + "\n"
        "Foco: " + str(area["focus"]) + "\n"
        "Métricas da melhor versão atual: " + json.dumps(_metrics(baseline), ensure_ascii=False) + "\n"
        "Falhas observadas (somente IDs e categorias, sem conteúdo privado): "
        + json.dumps(_failure_summary(baseline), ensure_ascii=False) + "\n"
        "Instruções adicionais já aprovadas: " + (active_prompt or "(nenhuma)") + "\n"
        "Tentativas e aprendizados anteriores nesta competência: "
        + json.dumps(previous_attempts[:6], ensure_ascii=False) + "\n\n"
        "Crie uma hipótese que possa ser testada no benchmark fixo e um sufixo cumulativo "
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
    metrics = _metrics(report)
    active = store.overview().get("active_baseline")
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


def _set_status(**changes: Any) -> None:
    status = _read_json(STATUS_FILE) or {}
    status.update(changes)
    # An earlier failed attempt must not contaminate a new or successful run.
    if changes.get("state") in {"starting", "running", "completed", "stopped"}:
        status.pop("last_error", None)
    status["updated_at"] = _now()
    _atomic_json(STATUS_FILE, status)


def _next_area(store: EvolutionStore) -> dict[str, Any]:
    overview = store.overview()
    counts = {item["id"]: int(item["created"]) for item in overview.get("areas", [])}
    return min(AREAS, key=lambda item: counts.get(item["id"], 0) / item["target"])


def run(
    base_url: str = "http://127.0.0.1:12345",
    max_cycles: int = 1,
    thinking_budget: int = 0,
) -> dict[str, Any]:
    if not 1 <= max_cycles <= 5:
        raise ValueError("max_cycles precisa ficar entre 1 e 5.")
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
                f"Evolução autônoma · {area['name']}",
                f"Melhorar a competência: {area['focus']} Medir uma única alteração de instruções contra a melhor versão validada.",
                change_type="prompt",
            )
            number = int(cycle["cycle_number"])
            store.start_cycle(number)
            _set_status(
                state="running", stage="proposing", current_cycle=number,
                area=area["name"], message="Analisando falhas e formulando hipótese.",
                cycles_completed=completed, cycles_requested=max_cycles,
                best_accuracy_pct=round(float(best_report.get("accuracy", 0)) * 100, 2),
            )
            candidate_path = EVOLUTION_DIR / "candidates" / f"cycle-{number:04d}.md"
            report_path = EVOLUTION_DIR / "reports" / f"cycle-{number:04d}.json"
            try:
                previous_attempts = [
                    {"title": item["title"], "result": item["content"][:650]}
                    for item in store.knowledge(area=area["id"], limit=6)
                ]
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
                    f"Resultado: {decision}. {' '.join(assessment['reasons'])} "
                    f"Métricas anteriores: {json.dumps(baseline_metrics, ensure_ascii=False)}. "
                    f"Métricas candidatas: {json.dumps(candidate_metrics, ensure_ascii=False)}."
                )[:1950]
                evidence = [
                    f"Relatório: {report_path}",
                    f"Prompt candidato SHA-256: {_prompt_hash(proposal['rules'])}",
                    f"Modelo/benchmark: {candidate_report.get('version', {}).get('label', 'local')}",
                ]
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
        started_at=_now(), message="Preparando o executor autônomo.",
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

    status = _read_json(STATUS_FILE) or {}
    status.update(changes)
    # An earlier failed attempt must not contaminate a new or successful run.
    if changes.get("state") in {"starting", "running", "completed", "stopped"}:
        status.pop("last_error", None)
    status["updated_at"] = _now()
    _atomic_json(STATUS_FILE, status)


def _next_area(store: EvolutionStore) -> dict[str, Any]:
    overview = store.overview()
    counts = {item["id"]: int(item["created"]) for item in overview.get("areas", [])}
    return min(AREAS, key=lambda item: counts.get(item["id"], 0) / item["target"])


def run(
    base_url: str = "http://127.0.0.1:12345",
    max_cycles: int = 1,
    thinking_budget: int = 0,
) -> dict[str, Any]:
    if not 1 <= max_cycles <= 5:
        raise ValueError("max_cycles precisa ficar entre 1 e 5.")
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

        completed = 0
        for _ in range(max_cycles):
            area = _next_area(store)
            cycle = store.create_cycle(
                area["id"],
                f"Evolução autônoma · {area['name']}",
                f"Melhorar a competência: {area['focus']} Medir uma única alteração de instruções contra a melhor versão validada.",
                change_type="prompt",
            )
            number = int(cycle["cycle_number"])
            store.start_cycle(number)
            _set_status(
                state="running", stage="proposing", current_cycle=number,
                area=area["name"], message="Analisando falhas e formulando hipótese.",
                cycles_completed=completed, cycles_requested=max_cycles,
                best_accuracy_pct=round(float(best_report.get("accuracy", 0)) * 100, 2),
            )
            candidate_path = EVOLUTION_DIR / "candidates" / f"cycle-{number:04d}.md"
            report_path = EVOLUTION_DIR / "reports" / f"cycle-{number:04d}.json"
            try:
                previous_attempts = [
                    {"title": item["title"], "result": item["content"][:650]}
                    for item in store.knowledge(area=area["id"], limit=6)
                ]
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
                    f"Resultado: {decision}. {' '.join(assessment['reasons'])} "
                    f"Métricas anteriores: {json.dumps(baseline_metrics, ensure_ascii=False)}. "
                    f"Métricas candidatas: {json.dumps(candidate_metrics, ensure_ascii=False)}."
                )[:1950]
                evidence = [
                    f"Relatório: {report_path}",
                    f"Prompt candidato SHA-256: {_prompt_hash(proposal['rules'])}",
                    f"Modelo/benchmark: {candidate_report.get('version', {}).get('label', 'local')}",
                ]
                if decision == "accepted":
                    _set_status(stage="promoting", message="Melhoria comprovada; promovendo prompt validado.", current_cycle=number)
                    _atomic_text(ACTIVE_PROMPT, proposal["rules"])
                    _save_best(proposal["rules"], candidate_report)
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
        started_at=_now(), message="Preparando o executor autônomo.",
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
