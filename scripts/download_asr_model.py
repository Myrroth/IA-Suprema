#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

VOICE_ROOT = Path.home() / ".local/share/ia-suprema/voice"
MODEL_PATH = VOICE_ROOT / "ggml-base.bin"
PART_PATH = VOICE_ROOT / "ggml-base.bin.part"
OLD_TINY_PATH = VOICE_ROOT / "ggml-tiny.bin"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin"
# SHA-1 published in the official whisper.cpp model table for ggml-base.bin.
MODEL_SHA1 = "465707469ff3a37a2b9b8d8f89f2f99de7299dac"
MINIMUM_BYTES = 130_000_000
MAXIMUM_BYTES = 160_000_000


def sha1_file(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    if not shutil.which("whisper-cli"):
        print("whisper-cli não encontrado. Instale o pacote Arch 'whisper-cpp'.", file=sys.stderr)
        return 2
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    if MODEL_PATH.is_file() and sha1_file(MODEL_PATH) == MODEL_SHA1:
        OLD_TINY_PATH.unlink(missing_ok=True)
        print(f"Whisper base multilíngue já instalado e verificado: {MODEL_PATH}")
        return 0
    if shutil.disk_usage(VOICE_ROOT).free < 300_000_000:
        print("São necessários pelo menos 300 MB livres para instalar o Whisper base.", file=sys.stderr)
        return 2
    PART_PATH.unlink(missing_ok=True)
    request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "IA-Suprema/0.3"})
    try:
        with urllib.request.urlopen(request, timeout=120) as response, PART_PATH.open("wb") as output:
            shutil.copyfileobj(response, output)
        size = PART_PATH.stat().st_size
        if not MINIMUM_BYTES <= size <= MAXIMUM_BYTES:
            raise RuntimeError(f"Tamanho inesperado do Whisper base: {size} bytes.")
        digest = sha1_file(PART_PATH)
        if digest.lower() != MODEL_SHA1:
            raise RuntimeError("SHA-1 do Whisper base não corresponde ao valor publicado pelo whisper.cpp.")
        PART_PATH.replace(MODEL_PATH)
        OLD_TINY_PATH.unlink(missing_ok=True)
        print(f"Whisper base multilíngue instalado e verificado ({size / 1_000_000:.1f} MB).")
        print("Modelo maior que tiny, com mais capacidade para reconhecer nomes e termos em português.")
        return 0
    except Exception as exc:
        PART_PATH.unlink(missing_ok=True)
        print(f"Falha ao instalar Whisper base: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
