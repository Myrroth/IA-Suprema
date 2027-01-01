from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

from ia_suprema.agent import build_response_schema


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prova se o llama-server respeita o contrato message/action da Luma."
    )
    parser.add_argument("--base-url", default=os.environ.get("LUMA_MODEL_URL", "http://127.0.0.1:12345"))
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    payload = {
        "model": "local",
        "messages": [
            {
                "role": "system",
                "content": (
                    "Responda exclusivamente pelo protocolo JSON. O pedido não identifica "
                    "qual aplicativo deve ser aberto. Faça uma pergunta. Use kind=message, "
                    "tool vazio, arguments vazio e reason vazio. Não afirme que abriu nada."
                ),
            },
            {"role": "user", "content": "Abra o aplicativo para mim."},
        ],
        "response_format": {
            "type": "json_schema",
            "schema": build_response_schema(["open_application"]),
        },
        "temperature": 0,
        "max_tokens": 256,
        "stream": False,
    }
    request = urllib.request.Request(
        args.base_url.rstrip("/") + "/v1/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        result = json.loads(data["choices"][0]["message"]["content"])
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:1200]
        print(f"FALHOU: llama-server rejeitou o schema HTTP {exc.code}: {detail}")
        return 2
    except (OSError, ValueError, KeyError, IndexError, TypeError, urllib.error.URLError) as exc:
        print(f"FALHOU: resposta inválida ou servidor indisponível: {exc}")
        return 2
    valid = (
        result.get("kind") == "message"
        and isinstance(result.get("text"), str)
        and bool(result.get("text", "").strip())
        and result.get("tool") == ""
        and result.get("arguments") == {}
        and result.get("reason") == ""
    )
    if valid:
        print("APROVADO: mensagem válida, sem ferramenta nem argumentos.")
        print("Resposta:", result["text"])
        return 0
    print("FALHOU: a saída violou o ramo message:")
    print(json.dumps(result, ensure_ascii=False, indent=2)[:2000])
    return 2


if __name__ == "__main__":
    sys.exit(main())
