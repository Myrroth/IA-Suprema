#!/usr/bin/env python3
from __future__ import annotations
import hashlib
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

VOICE_ROOT = Path.home() / ".local/share/ia-suprema/voice"
ARCHIVE = VOICE_ROOT / "vosk-model-small-pt-0.3.zip"
MODEL_DIR = VOICE_ROOT / "vosk-model-small-pt-0.3"
URL = "https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip"
SHA256 = "6e1ce909032e1afa7a88e68a3d628ecafff302bdf195befab308826c395e93b7"
MINIMUM_BYTES = 25_000_000


def safe_extract(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError("Arquivo ZIP contém caminho inseguro.")
        bundle.extractall(destination)


def main() -> int:
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    if (MODEL_DIR / "am").is_dir():
        print(f"Modelo de voz já instalado em {MODEL_DIR}")
        return 0
    if shutil.disk_usage(VOICE_ROOT).free < 200_000_000:
        print("São necessários pelo menos 200 MB livres para instalar o modelo de voz.", file=sys.stderr)
        return 2
    try:
        request = urllib.request.Request(URL, headers={"User-Agent": "IA-Suprema/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response, ARCHIVE.open("wb") as output:
            shutil.copyfileobj(response, output)
        if ARCHIVE.stat().st_size < MINIMUM_BYTES:
            raise RuntimeError("Download menor que o esperado.")
        digest = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
        if digest != SHA256:
            raise RuntimeError("SHA-256 do modelo de voz não corresponde ao valor esperado.")
        safe_extract(ARCHIVE, VOICE_ROOT)
        if not (MODEL_DIR / "am").is_dir():
            raise RuntimeError("Estrutura interna do modelo de voz inesperada.")
        ARCHIVE.unlink(missing_ok=True)
        print(f"Modelo pt-BR instalado em {MODEL_DIR}")
        return 0
    except Exception as exc:
        ARCHIVE.unlink(missing_ok=True)
        shutil.rmtree(MODEL_DIR, ignore_errors=True)
        print(f"Falha ao instalar o modelo de voz: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
