from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any


def build_probe_payload() -> dict[str, Any]:
    """Request a no-op tool call. The returned call is inspected, never executed."""
    return {
        "model": "local",
        "messages": [
            {
                "role": "system",
                "content": (
                    "Use exclusivamente a função probe_noop. Não responda com mensagem, "
                    "não invente resultado e não execute nenhuma ação."
                ),
            },
            {
                "role": "user",
                "content": "Chame probe_noop passando marker igual a ok.",
            },
        ],
        "tools": [{
            "type": "function",
            "function": {
                "name": "probe_noop",
                "description": "Função de teste sem implementação e sem efeitos colaterais.",
                "parameters": {
                    "type": "object",
                    "properties": {"marker": {"type": "string"}},
                    "required": ["marker"],
                    "additionalProperties": False,
                },
            },
        }],
        "tool_choice": "required",
        "parallel_tool_calls": False,
        "temperature": 0,
        "max_tokens": 128,
        "stream": False,
    }


def extract_probe_call(data: dict[str, Any]) -> tuple[bool, str]:
    try:
        message = data["choices"][0]["message"]
        calls = message.get("tool_calls", [])
    except (KeyError, IndexError, TypeError):
        return False, "resposta sem choices[0].message.tool_calls"
    if not isinstance(calls, list) or not calls:
        return False, "o servidor retornou texto, não uma chamada estruturada"
    for call in calls:
        try:
            function = call["function"]
            name = function["name"]
            arguments = function.get("arguments", {})
            if isinstance(arguments, str):
                arguments = json.loads(arguments)
        except (KeyError, TypeError, ValueError):
            continue
        if name == "probe_noop" and isinstance(arguments, dict):
            if arguments.get("marker") == "ok":
                return True, "tool_calls válido: probe_noop(marker=ok)"
            return False, "probe_noop retornada com argumentos incorretos"
    return False, "nenhuma chamada probe_noop válida foi retornada"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Testa tool calling do llama-server sem executar ferramentas."
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LUMA_MODEL_URL", "http://127.0.0.1:12345"),
    )
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    props: dict[str, Any] = {}
    try:
        request = urllib.request.Request(base_url + "/props", method="GET")
        with urllib.request.urlopen(request, timeout=min(args.timeout, 10.0)) as response:
            decoded = json.loads(response.read().decode("utf-8"))
            if isinstance(decoded, dict):
                props = decoded
    except (OSError, ValueError, urllib.error.URLError):
        print("Aviso: /props não está disponível; a prova funcional continuará.")

    for key in ("chat_template", "chat_template_tool_use", "default_generation_settings"):
        if key in props:
            value = props[key]
            rendered = json.dumps(value, ensure_ascii=False)
            print(f"/props {key}: {rendered[:1200]}")

    payload = json.dumps(build_probe_payload()).encode("utf-8")
    request = urllib.request.Request(
        base_url + "/v1/chat/completions",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        print(f"FALHOU: llama-server respondeu HTTP {exc.code}: {detail}")
        if "jinja" in detail.casefold() or "tool" in detail.casefold():
            print("Verifique se o servidor foi iniciado com --jinja e se o template suporta ferramentas.")
        return 2
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print(f"FALHOU: não foi possível consultar {base_url}: {exc}")
        return 2

    passed, detail = extract_probe_call(data)
    print(("APROVADO: " if passed else "FALHOU: ") + detail)
    print("Nenhuma função foi executada; esta prova apenas inspeciona a resposta do modelo.")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())
