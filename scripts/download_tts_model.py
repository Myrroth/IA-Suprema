#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import shutil
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VOICE_ROOT = Path.home() / ".local/share/ia-suprema/voice"
MODEL_PATH = VOICE_ROOT / "tiny-voca-ptbr.onnx"
MODEL_PART = MODEL_PATH.with_suffix(".onnx.part")
METADATA_SOURCE = ROOT / "ia_suprema/tiny_voca_ptbr/model/tiny-voca-ptbr.json"
METADATA_PATH = MODEL_PATH.with_suffix(".json")
MODEL_URL = "https://huggingface.co/Haple/tiny-voca-ptbr-kokoro/resolve/main/model/tiny-voca-ptbr.onnx"
MODEL_SHA256 = "f6819ce8cd6eebf5cee2f5a9911c017fe348373fcb1dd42fe56ef885561eecde"
MINIMUM_BYTES = 20_000_000
MAXIMUM_BYTES = 30_000_000


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_model() -> None:
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    if MODEL_PATH.is_file() and sha256_file(MODEL_PATH) == MODEL_SHA256:
        print(f"Modelo neural pt-BR já instalado: {MODEL_PATH}")
    else:
        if MODEL_PATH.exists():
            MODEL_PATH.unlink()
        request = urllib.request.Request(
            MODEL_URL,
            headers={"User-Agent": "IA-Suprema/0.2"},
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response, MODEL_PART.open("wb") as output:
                shutil.copyfileobj(response, output)
            size = MODEL_PART.stat().st_size
            if not MINIMUM_BYTES <= size <= MAXIMUM_BYTES:
                raise RuntimeError(f"Tamanho inesperado do modelo: {size} bytes.")
            digest = sha256_file(MODEL_PART)
            if digest.lower() != MODEL_SHA256:
                raise RuntimeError("SHA-256 do modelo neural não corresponde ao valor publicado.")
            MODEL_PART.replace(MODEL_PATH)
            print(f"Modelo neural baixado e verificado ({size / 1_000_000:.1f} MB).")
        except Exception:
            MODEL_PART.unlink(missing_ok=True)
            raise

    if not METADATA_SOURCE.is_file():
        raise RuntimeError(f"Metadados do modelo não encontrados: {METADATA_SOURCE}")
    METADATA_PATH.write_bytes(METADATA_SOURCE.read_bytes())
    print(f"Voz neural feminina e masculina prontas em {VOICE_ROOT}.")


def main() -> int:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        import pyaudio  # noqa: F401
        import vosk  # noqa: F401
    except ImportError as exc:
        print(
            f"Dependência ausente: {exc.name}. Execute bash scripts/install_arch.sh.",
            file=sys.stderr,
        )
        return 2
    try:
        download_model()
    except Exception as exc:
        print(f"Falha ao instalar voz neural: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
