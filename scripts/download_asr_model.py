#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

VOICE_ROOT = Path.home() / ".local/share/ia-suprema/voice"
MODEL_PATH = VOICE_ROOT / "ggml-tiny.bin"
PART_PATH = VOICE_ROOT / "ggml-tiny.bin.part"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.bin"
# SHA-1 published in the whisper.cpp model table for ggml-tiny.bin.
MODEL_SHA1 = "bd577a113a864445d4c299885e0cb97d4ba92b5f"
MINIMUM_BYTES = 70_000_000
MAXIMUM_BYTES = 90_000_000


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
        print(f"Modelo Whisper tiny já instalado: {MODEL_PATH}")
        return 0
    if shutil.disk_usage(VOICE_ROOT).free < 100_000_000:
        print("São necessários pelo menos 100 MB livres para instalar o Whisper tiny.", file=sys.stderr)
        return 2
    MODEL_PATH.unlink(missing_ok=True)
    request = urllib.request.Request(MODEL_URL, headers={"User-Agent": "IA-Suprema/0.2"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response, PART_PATH.open("wb") as output:
            shutil.copyfileobj(response, output)
        size = PART_PATH.stat().st_size
        if not MINIMUM_BYTES <= size <= MAXIMUM_BYTES:
            raise RuntimeError(f"Tamanho inesperado do Whisper tiny: {size} bytes.")
        digest = sha1_file(PART_PATH)
        if digest.lower() != MODEL_SHA1:
            raise RuntimeError("SHA-1 do Whisper tiny não corresponde ao valor publicado pelo whisper.cpp.")
        PART_PATH.replace(MODEL_PATH)
        print(f"Whisper tiny multilíngue instalado e verificado ({size / 1_000_000:.1f} MB).")
        print("A Suprema usará esse modelo para transcrever comandos em português após a palavra de ativação.")
        return 0
    except Exception as exc:
        PART_PATH.unlink(missing_ok=True)
        MODEL_PATH.unlink(missing_ok=True)
        print(f"Falha ao instalar Whisper tiny: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
