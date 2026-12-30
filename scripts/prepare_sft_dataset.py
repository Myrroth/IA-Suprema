#!/usr/bin/env python3
"""Validate and split the curated Luma SFT conversation corpus.

This prepares data only; it does not train or modify model weights.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "training" / "data" / "luma_sft_seed.jsonl"
DEFAULT_OUTPUT = ROOT / "training" / "prepared"
REQUIRED_KEYS = {"kind", "text", "tool", "arguments", "reason"}
ALLOWED_KINDS = {"message", "action"}
ALLOWED_TOOLS = {
    "list_directory", "analyze_storage", "analyze_memory", "get_local_time",
    "inspect_desktop", "inspect_self", "list_available_agents", "read_file",
    "create_directory", "search_text", "create_file", "edit_text",
    "apply_text_changes", "remember_fact", "forget_fact", "replace_file",
    "rename_path", "move_path", "send_to_trash", "open_path",
    "open_application", "open_terminal", "open_project", "run_safe_command",
    "web_search", "web_fetch", "github_inspect_repository",
    "github_list_commits", "github_repo_status", "github_list_prs",
    "github_list_branches", "github_read_file", "github_push_branch",
    "github_create_pr", "delegate_code_task", "get_delegated_task",
    "integrate_delegated_task",
}
SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", re.I),
    re.compile(r"\b(?:api[_ -]?key|access[_ -]?token|refresh[_ -]?token|client[_ -]?secret)\s*[:=]\s*\S+", re.I),
    re.compile(r"""\b(?:senha|password|passphrase)\b.{0,32}(?:é\b|e\b|=|:)\s*['"`]?\S+""", re.I),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}", re.I),
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
]


def fail(message: str) -> None:
    raise SystemExit(f"ERRO: {message}")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        fail(f"arquivo não encontrado: {path}")
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            fail(f"JSON inválido na linha {line_no}: {exc}")
        if not isinstance(item, dict):
            fail(f"a linha {line_no} não contém um objeto JSON")
        rows.append(item)
    return rows


def validate_rows(rows: list[dict[str, Any]], min_examples: int, min_ratio: float) -> None:
    if len(rows) < min_examples:
        fail(f"dataset tem {len(rows)} exemplos; mínimo exigido: {min_examples}")
    ids: set[str] = set()
    fingerprints: set[str] = set()
    reasoning_count = 0

    for index, row in enumerate(rows, 1):
        identifier = row.get("id")
        if not isinstance(identifier, str) or not identifier.strip():
            fail(f"exemplo {index}: campo id ausente ou inválido")
        if identifier in ids:
            fail(f"id duplicado: {identifier}")
        ids.add(identifier)

        if not isinstance(row.get("reasoning_style"), bool):
            fail(f"{identifier}: reasoning_style deve ser booleano")
        reasoning_count += int(row["reasoning_style"])

        messages = row.get("messages")
        if not isinstance(messages, list) or len(messages) < 3:
            fail(f"{identifier}: messages precisa ter system, user e assistant")
        if not all(isinstance(message, dict) for message in messages):
            fail(f"{identifier}: cada mensagem precisa ser um objeto")
        roles = [message.get("role") for message in messages]
        if roles != ["system", "user", "assistant"]:
            fail(f"{identifier}: use exatamente as mensagens system, user e assistant")
        if any(not isinstance(message.get("content"), str) or not message["content"].strip()
               for message in messages):
            fail(f"{identifier}: conteúdo de mensagem vazio ou inválido")

        assistant = messages[-1]["content"]
        try:
            answer = json.loads(assistant)
        except json.JSONDecodeError:
            fail(f"{identifier}: a resposta do assistant não é JSON")
        if not isinstance(answer, dict) or set(answer) != REQUIRED_KEYS:
            fail(f"{identifier}: a resposta precisa ter exatamente {sorted(REQUIRED_KEYS)}")
        if answer["kind"] not in ALLOWED_KINDS:
            fail(f"{identifier}: kind desconhecido")
        if not isinstance(answer["text"], str) or not isinstance(answer["tool"], str):
            fail(f"{identifier}: text e tool precisam ser strings")
        if not isinstance(answer["arguments"], dict) or not isinstance(answer["reason"], str):
            fail(f"{identifier}: arguments deve ser objeto e reason deve ser string")

        if answer["kind"] == "message":
            if answer["tool"] or answer["arguments"] or answer["reason"]:
                fail(f"{identifier}: mensagem normal deve ter tool/arguments/reason vazios")
        else:
            if answer["tool"] not in ALLOWED_TOOLS or not answer["reason"].strip():
                fail(f"{identifier}: chamada de ferramenta inválida ou sem justificativa")
            if answer["text"]:
                fail(f"{identifier}: ação deve manter text vazio")

        if row.get("expected_kind") != answer["kind"]:
            fail(f"{identifier}: expected_kind não confere com a resposta")
        expected_tool = row.get("expected_tool")
        if expected_tool is not None and expected_tool != answer["tool"]:
            fail(f"{identifier}: expected_tool não confere com a resposta")

        serialized = json.dumps(messages, ensure_ascii=False, sort_keys=True)
        fingerprint = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        if fingerprint in fingerprints:
            fail(f"exemplo duplicado detectado: {identifier}")
        fingerprints.add(fingerprint)

        for message in messages:
            for pattern in SECRET_PATTERNS:
                if pattern.search(message["content"]):
                    fail(f"{identifier}: possível dado pessoal/credencial detectado; revise manualmente")

    ratio = reasoning_count / len(rows)
    if ratio + 1e-9 < min_ratio:
        fail(f"somente {ratio:.1%} dos exemplos são reasoning_style; mínimo: {min_ratio:.1%}")


def stratified_split(rows: list[dict[str, Any]], seed: int) -> dict[str, list[dict[str, Any]]]:
    rng = random.Random(seed)
    groups = {
        True: [row for row in rows if row["reasoning_style"]],
        False: [row for row in rows if not row["reasoning_style"]],
    }
    result = {"train": [], "validation": [], "test": []}
    for label, group in groups.items():
        if len(group) < 5:
            fail(f"classe reasoning_style={label} precisa de pelo menos 5 exemplos para split seguro")
        rng.shuffle(group)
        test_count = max(1, round(len(group) * 0.10))
        validation_count = max(1, round(len(group) * 0.10))
        if test_count + validation_count >= len(group):
            fail(f"poucos exemplos na classe reasoning_style={label}")
        result["test"].extend(group[:test_count])
        result["validation"].extend(group[test_count:test_count + validation_count])
        result["train"].extend(group[test_count + validation_count:])
    for subset in result.values():
        rng.shuffle(subset)
    return result


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )
    temporary.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=3407)
    parser.add_argument("--minimum-examples", type=int, default=20)
    parser.add_argument("--minimum-reasoning-ratio", type=float, default=0.75)
    args = parser.parse_args()

    if not 0.75 <= args.minimum_reasoning_ratio <= 1:
        parser.error("--minimum-reasoning-ratio deve ficar entre 0.75 e 1.0")
    rows = load_jsonl(args.input)
    validate_rows(rows, args.minimum_examples, args.minimum_reasoning_ratio)
    split = stratified_split(rows, args.seed)

    summary: dict[str, Any] = {
        "source": str(args.input),
        "seed": args.seed,
        "total_examples": len(rows),
        "reasoning_style_ratio": sum(row["reasoning_style"] for row in rows) / len(rows),
        "splits": {},
    }
    for name, subset in split.items():
        count = len(subset)
        reasoning = sum(row["reasoning_style"] for row in subset)
        if name == "train" and reasoning / count < args.minimum_reasoning_ratio:
            fail("a divisão de treino ficou abaixo da proporção mínima de raciocínio")
        write_jsonl(args.output / f"{name}.jsonl", subset)
        summary["splits"][name] = {
            "examples": count,
            "reasoning_style": reasoning,
            "reasoning_style_ratio": round(reasoning / count, 4),
        }

    summary_path = args.output / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
