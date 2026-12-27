#!/usr/bin/env python3
from __future__ import annotations

import shutil
import sys
import urllib.request
from pathlib import Path

MODEL_DIR = Path.home() / ".local/share/ia-suprema/models"
FILENAME = "Qwen3.5-2B-Q4_K_M.gguf"
URL = "https://huggingface.co/vultr/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf"
MINIMUM_BYTES = 1_150_000_000


def main() -> int:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    target = MODEL_DIR / FILENAME
    partial = MODEL_DIR / (FILENAME + ".part")
    if target.exists() and target.stat().st_size >= MINIMUM_BYTES:
        print(f"Modelo já existe: {target}")
        return 0
    if shutil.disk_usage(MODEL_DIR).free < 2_000_000_000:
        print("São necessários pelo menos 2 GB livres para baixar e validar o modelo.", file=sys.stderr)
        return 2
    request = urllib.request.Request(URL, headers={"User-Agent": "IA-Suprema/0.1"})
    print("Baixando Qwen3.5 2B Q4_K_M por HTTPS (aprox. 1,38 GB).")
    try:
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
            total = int(response.headers.get("Content-Length", "0") or "0")
            downloaded = 0
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                downloaded += len(chunk)
                if total:
                    percentage = min(100, int(downloaded * 100 / total))
                    print(f"\r{downloaded / 1e9:.2f} / {total / 1e9:.2f} GB ({percentage}%)", end="", flush=True)
        print()
        if partial.stat().st_size < MINIMUM_BYTES:
            raise RuntimeError("Download terminou com tamanho inesperado.")
        partial.replace(target)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        print(f"Falha no download: {exc}", file=sys.stderr)
        return 1
    print(f"Modelo pronto: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
