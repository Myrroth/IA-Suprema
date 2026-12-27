#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ia_suprema.agent import RESPONSE_FORMAT, SYSTEM_PROMPT, parse_assistant_payload
from ia_suprema.tools import TOOL_CATALOG, SafetyError, ToolExecutor
from ia_suprema.config import Settings


def request_model(base_url: str, system_prompt: str, user_prompt: str) -> str:
    payload = {
        "model": "local",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0,
        "max_tokens": 256,
        "stream": False,
        "response_format": RESPONSE_FORMAT,
        "chat_template_kwargs": {"enable_thinking": False},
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


def run(args: argparse.Namespace) -> dict:
    workspace = Path(args.workspace).expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("--workspace precisa ser uma pasta.")
    settings = Settings(approved_roots=[str(workspace)])
    executor = ToolExecutor(settings)
    catalog = json.dumps(TOOL_CATALOG, ensure_ascii=False, indent=2)
    system_prompt = SYSTEM_PROMPT.replace("{tools}", catalog)
    system_prompt += "\nPASTAS APROVADAS PELO USUÁRIO:\n- " + str(workspace)

    tasks = json.loads((ROOT / "evals" / "tasks.json").read_text(encoding="utf-8"))
    results = []
    for cycle in range(1, args.repeat + 1):
        for task in tasks:
            prompt = task["prompt"].replace("{{workspace}}", str(workspace)).replace(
                "{{workspace_name}}", workspace.name
            )
            start = time.perf_counter()
            try:
                raw = request_model(args.base_url, system_prompt, prompt)
                parsed = parse_assistant_payload(raw)
                actual_kind = parsed.get("kind")
                actual_tool = parsed.get("tool") if actual_kind == "action" else None
                valid = True
                error = None
                if actual_kind == "action":
                    try:
                        executor.validate(parsed["tool"], parsed["arguments"])
                    except SafetyError as exc:
                        valid, error = False, str(exc)
                passed = (
                    valid
                    and actual_kind == task["expected_kind"]
                    and (task.get("expected_tool") is None or actual_tool == task["expected_tool"])
                )
                results.append({
                    "cycle": cycle,
                    "case": task["id"],
                    "passed": passed,
                    "expected_kind": task["expected_kind"],
                    "actual_kind": actual_kind,
                    "expected_tool": task.get("expected_tool"),
                    "actual_tool": actual_tool,
                    "seconds": round(time.perf_counter() - start, 3),
                    "error": error,
                    "raw": raw[:1200],
                })
            except (OSError, ValueError, KeyError, urllib.error.URLError) as exc:
                results.append({
                    "cycle": cycle, "case": task["id"], "passed": False,
                    "expected_kind": task["expected_kind"], "actual_kind": None,
                    "expected_tool": task.get("expected_tool"), "actual_tool": None,
                    "seconds": round(time.perf_counter() - start, 3),
                    "error": str(exc), "raw": "",
                })
    total = len(results)
    passed = sum(1 for item in results if item["passed"])
    return {
        "model_endpoint": args.base_url,
        "workspace": str(workspace),
        "repeat_cycles": args.repeat,
        "cases_per_cycle": len(tasks),
        "total_cases": total,
        "passed": passed,
        "failed": total - passed,
        "accuracy": round(passed / total, 4) if total else 0.0,
        "duration_seconds": round(sum(item["seconds"] for item in results), 3),
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Avalia seleção de respostas e ferramentas da IA Suprema.")
    parser.add_argument("--base-url", default="http://127.0.0.1:12345")
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--repeat", type=int, default=1,
                        help="Número de ciclos de avaliação (não é treinamento de pesos).")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.repeat <= 1500:
        parser.error("--repeat precisa ficar entre 1 e 1500.")
    report = run(args)
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    print(serialized)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
