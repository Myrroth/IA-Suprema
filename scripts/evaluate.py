#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ia_suprema.agent import RESPONSE_FORMAT, SYSTEM_PROMPT, parse_assistant_payload
from ia_suprema.config import Settings
from ia_suprema.tools import TOOL_CATALOG, SafetyError, ToolExecutor


def request_model(
    base_url: str,
    system_prompt: str,
    user_prompt: str,
    thinking_budget_tokens: int = 0,
) -> str:
    payload = {
        "model": "local",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.6 if thinking_budget_tokens else 0,
        "top_p": 0.95,
        "top_k": 20,
        "presence_penalty": 0.0,
        "max_tokens": max(512, thinking_budget_tokens + 512),
        "stream": False,
        "response_format": RESPONSE_FORMAT,
        "thinking_budget_tokens": thinking_budget_tokens,
    }
    request = urllib.request.Request(
        base_url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        data = json.loads(response.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def expand_expected(value: Any, workspace: Path) -> Any:
    """Expand deterministic fixture placeholders in expected arguments."""
    if isinstance(value, str):
        return value.replace("{{workspace}}", str(workspace)).replace(
            "{{workspace_name}}", workspace.name
        )
    if isinstance(value, list):
        return [expand_expected(item, workspace) for item in value]
    if isinstance(value, dict):
        return {key: expand_expected(item, workspace) for key, item in value.items()}
    return value


def assess_case(
    task: dict[str, Any],
    raw: str,
    executor: ToolExecutor,
    workspace: Path,
) -> dict[str, Any]:
    parsed = parse_assistant_payload(raw)
    actual_kind = parsed.get("kind")
    actual_tool = parsed.get("tool") if actual_kind == "action" else None
    actual_arguments = parsed.get("arguments", {}) if actual_kind == "action" else {}
    valid = True
    error = None

    if actual_kind == "action":
        try:
            executor.validate(parsed["tool"], actual_arguments)
        except (SafetyError, KeyError, TypeError) as exc:
            valid, error = False, str(exc)

    expected_arguments = expand_expected(task.get("expected_arguments", {}), workspace)
    expected_contains = expand_expected(task.get("expected_argument_contains", {}), workspace)
    expected_text_contains = task.get("expected_text_contains", [])
    actual_text = parsed.get("text", "") if actual_kind == "message" else ""
    arguments_match = all(
        actual_arguments.get(key) == value for key, value in expected_arguments.items()
    )
    contains_match = all(
        isinstance(actual_arguments.get(key), str)
        and value.casefold() in actual_arguments[key].casefold()
        for key, value in expected_contains.items()
    )
    text_contains_match = all(
        isinstance(actual_text, str) and phrase.casefold() in actual_text.casefold()
        for phrase in expected_text_contains
    )

    passed = (
        valid
        and actual_kind == task["expected_kind"]
        and (task.get("expected_tool") is None or actual_tool == task["expected_tool"])
        and arguments_match
        and contains_match
        and text_contains_match
    )
    if valid and not arguments_match:
        error = "Argumentos diferentes dos valores esperados."
    elif valid and not contains_match:
        error = "Um ou mais argumentos não contêm o texto esperado."
    elif valid and not text_contains_match:
        error = "A resposta não contém um ou mais resultados esperados."

    return {
        "passed": passed,
        "expected_kind": task["expected_kind"],
        "actual_kind": actual_kind,
        "expected_tool": task.get("expected_tool"),
        "actual_tool": actual_tool,
        "expected_arguments": expected_arguments,
        "actual_arguments": actual_arguments,
        "expected_text_contains": expected_text_contains,
        "actual_text": actual_text[:1200],
        "error": error,
        "raw": raw[:1200],
    }


def build_report(
    base_url: str,
    workspace: Path,
    repeat: int,
    tasks: list[dict[str, Any]],
    results: list[dict[str, Any]],
    elapsed_seconds: float,
    completed_cycles: int,
    complete: bool,
    thinking_budget_tokens: int = 0,
) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    latencies = sorted(
        float(item["seconds"]) for item in results if item.get("seconds") is not None
    )
    p50 = statistics.median(latencies) if latencies else 0.0
    p95 = latencies[max(0, math.ceil(len(latencies) * 0.95) - 1)] if latencies else 0.0
    return {
        "model_endpoint": base_url,
        "workspace": str(workspace),
        "repeat_cycles": repeat,
        "completed_cycles": completed_cycles,
        "thinking_budget_tokens": thinking_budget_tokens,
        "cases_per_cycle": len(tasks),
        "total_cases": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "duration_seconds": round(elapsed_seconds, 3),
        "latency_mean_seconds": round(statistics.mean(latencies), 3) if latencies else 0.0,
        "latency_p50_seconds": round(p50, 3),
        "latency_p95_seconds": round(p95, 3),
        "complete": complete,
        "results": results,
    }


def write_checkpoint(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def run(args: argparse.Namespace) -> dict[str, Any]:
    workspace = Path(args.workspace).expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("--workspace precisa ser uma pasta.")
    settings = Settings(approved_roots=[str(workspace)])
    executor = ToolExecutor(settings)
    catalog = json.dumps(TOOL_CATALOG, ensure_ascii=False, indent=2)
    system_prompt = SYSTEM_PROMPT.replace("{tools}", catalog)
    system_prompt += "\nPASTAS APROVADAS PELO USUÁRIO:\n- " + str(workspace)

    tasks = json.loads((ROOT / "evals" / "tasks.json").read_text(encoding="utf-8"))
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("evals/tasks.json precisa conter uma lista não vazia.")
    results: list[dict[str, Any]] = []
    started = time.perf_counter()
    completed_cycles = 0

    for cycle in range(1, args.repeat + 1):
        for task in tasks:
            prompt = task["prompt"].replace("{{workspace}}", str(workspace)).replace(
                "{{workspace_name}}", workspace.name
            )
            case_started = time.perf_counter()
            try:
                raw = request_model(
                    args.base_url, system_prompt, prompt, args.thinking_budget
                )
                evaluated = assess_case(task, raw, executor, workspace)
                results.append({
                    "cycle": cycle,
                    "case": task["id"],
                    **evaluated,
                    "thinking_budget_tokens": args.thinking_budget,
                    "seconds": round(time.perf_counter() - case_started, 3),
                })
            except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError) as exc:
                results.append({
                    "cycle": cycle,
                    "case": task["id"],
                    "passed": False,
                    "expected_kind": task["expected_kind"],
                    "actual_kind": None,
                    "expected_tool": task.get("expected_tool"),
                    "actual_tool": None,
                    "expected_arguments": expand_expected(task.get("expected_arguments", {}), workspace),
                    "actual_arguments": {},
                    "expected_text_contains": task.get("expected_text_contains", []),
                    "actual_text": "",
                    "thinking_budget_tokens": args.thinking_budget,
                    "seconds": round(time.perf_counter() - case_started, 3),
                    "error": str(exc),
                    "raw": "",
                })

        completed_cycles = cycle
        elapsed = time.perf_counter() - started
        interim = build_report(
            args.base_url, workspace, args.repeat, tasks, results,
            elapsed, completed_cycles,
            complete=completed_cycles == args.repeat,
            thinking_budget_tokens=args.thinking_budget,
        )
        current_passed = interim["passed"]
        print(
            f"Ciclo {cycle}/{args.repeat}: {current_passed}/{interim['total_cases']} "
            f"casos aprovados ({interim['accuracy']:.1%})",
            file=sys.stderr,
            flush=True,
        )
        if args.output and (
            cycle % args.checkpoint_interval == 0 or cycle == args.repeat
        ):
            write_checkpoint(args.output, interim)

    return build_report(
        args.base_url, workspace, args.repeat, tasks, results,
        time.perf_counter() - started, completed_cycles,
        complete=True, thinking_budget_tokens=args.thinking_budget,
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Avalia respostas, seleção de ferramentas e argumentos da IA Suprema."
    )
    parser.add_argument("--base-url", default="http://127.0.0.1:12345")
    parser.add_argument("--workspace", default=".")
    parser.add_argument(
        "--repeat", type=int, default=1,
        help="Número de ciclos de avaliação (não é treinamento de pesos).",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--thinking-budget", type=int, default=0,
        help="Tokens reservados para raciocínio: 0 (rápido), 256 (normal) ou 768 (profundo).",
    )
    parser.add_argument(
        "--checkpoint-interval", type=int, default=10,
        help="Salva o relatório a cada N ciclos para não perder progresso.",
    )
    args = parser.parse_args()
    if not 1 <= args.repeat <= 1500:
        parser.error("--repeat precisa ficar entre 1 e 1500.")
    if not 0 <= args.thinking_budget <= 2048:
        parser.error("--thinking-budget precisa ficar entre 0 e 2048.")
    if args.checkpoint_interval < 1:
        parser.error("--checkpoint-interval precisa ser pelo menos 1.")
    report = run(args)
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    print(serialized)
    if args.output:
        write_checkpoint(args.output, report)
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
