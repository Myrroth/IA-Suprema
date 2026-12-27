#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

MODEL_DIR = Path.home() / ".local/share/ia-suprema/models"
FILENAME = "Qwen3.5-2B-Q4_K_M.gguf"
URL = (
    "https://huggingface.co/SoAIHQ/Qwen3.5-2B-GGUF/resolve/main/"
    "Qwen3.5-2B-Q4_K_M.gguf"
)
SHA256 = "a8b50de00b780c0f3c16f07cb041a1ecd678b6e22fd8cde91e57fe4b5031523b"
MINIMUM_BYTES = 1_200_000_000
REQUIRED_FREE_BYTES = 2_000_000_000
CHUNK_BYTES = 1024 * 1024


def sha256_file(path: Path) -> str:
    """Calcula SHA-256 em blocos, sem carregar o modelo inteiro na RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid_model(path: Path) -> bool:
    if not path.is_file() or path.stat().st_size < MINIMUM_BYTES:
        return False
    return sha256_file(path).lower() == SHA256


def main() -> int:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    target = MODEL_DIR / FILENAME
    partial = MODEL_DIR / (FILENAME + ".part")

    if target.exists():
        if is_valid_model(target):
            print(f"Modelo validado (SHA-256 correto): {target}")
            return 0
        print("Modelo existente incompleto ou com checksum diferente; será substituído.")
        target.unlink()

    partial.unlink(missing_ok=True)
    if shutil.disk_usage(MODEL_DIR).free < REQUIRED_FREE_BYTES:
        print("São necessários pelo menos 2 GB livres para baixar e validar o modelo.", file=sys.stderr)
        return 2

    request = urllib.request.Request(URL, headers={"User-Agent": "IA-Suprema/0.2"})
    print("Baixando Qwen3.5 2B Q4_K_M por HTTPS (aprox. 1,31 GB).")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            total = int(response.headers.get("Content-Length", "0") or "0")
            if total and total < MINIMUM_BYTES:
                raise RuntimeError("O servidor informou um arquivo menor que o modelo esperado.")
            downloaded = 0
            with partial.open("wb") as output:
                while True:
                    chunk = response.read(CHUNK_BYTES)
                    if not chunk:
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    downloaded += len(chunk)
                    if total:
                        percentage = min(100, int(downloaded * 100 / total))
                        print(
                            f"\r{downloaded / 1e9:.2f} / {total / 1e9:.2f} GB "
                            f"({percentage}%)",
                            end="",
                            flush=True,
                        )
        print()
        if downloaded < MINIMUM_BYTES:
            raise RuntimeError("Download terminou com tamanho inesperado.")
        actual_sha256 = digest.hexdigest()
        if actual_sha256.lower() != SHA256:
            raise RuntimeError(
                "SHA-256 não corresponde ao modelo publicado. "
                f"Esperado: {SHA256}; recebido: {actual_sha256}"
            )
        partial.replace(target)
    except Exception as exc:
        partial.unlink(missing_ok=True)
        print(f"Falha no download: {exc}", file=sys.stderr)
        return 1

    print(f"Modelo pronto e verificado: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
