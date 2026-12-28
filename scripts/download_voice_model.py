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
STAGING_DIR = VOICE_ROOT / ".vosk-extract"
MODEL_DIR = VOICE_ROOT / "vosk-model-small-pt-0.3"
URL = "https://alphacephei.com/vosk/models/vosk-model-small-pt-0.3.zip"
SHA256 = "6e1ce909032e1afa7a88e68a3d628ecafff302bdf195befab308826c395e93b7"
MINIMUM_BYTES = 25_000_000


def is_vosk_model(path: Path) -> bool:
    """Accept both legacy Vosk layouts (final.mdl at root) and newer am/ layouts."""
    if not path.is_dir():
        return False
    acoustic_model = (path / "final.mdl").is_file() or (path / "am" / "final.mdl").is_file()
    graph_model = (path / "HCLr.fst").is_file() or (path / "graph" / "HCLr.fst").is_file()
    return acoustic_model and graph_model


def safe_extract(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError("Arquivo ZIP contém caminho inseguro.")
        bundle.extractall(destination)


def find_model_dir(extracted_root: Path) -> Path | None:
    """Find the model directory even when the ZIP adds an extra wrapper folder."""
    if is_vosk_model(extracted_root):
        return extracted_root
    for candidate in extracted_root.rglob("*"):
        if candidate.is_dir() and is_vosk_model(candidate):
            return candidate
    return None


def main() -> int:
    VOICE_ROOT.mkdir(parents=True, exist_ok=True)
    if is_vosk_model(MODEL_DIR):
        print(f"Modelo de voz já instalado e validado em {MODEL_DIR}")
        return 0
    if shutil.disk_usage(VOICE_ROOT).free < 200_000_000:
        print("São necessários pelo menos 200 MB livres para instalar o modelo de voz.", file=sys.stderr)
        return 2
    try:
        request = urllib.request.Request(URL, headers={"User-Agent": "IA-Suprema/0.2"})
        with urllib.request.urlopen(request, timeout=90) as response, ARCHIVE.open("wb") as output:
            shutil.copyfileobj(response, output)
        if ARCHIVE.stat().st_size < MINIMUM_BYTES:
            raise RuntimeError("Download menor que o esperado.")
        digest = hashlib.sha256(ARCHIVE.read_bytes()).hexdigest()
        if digest.lower() != SHA256:
            raise RuntimeError("SHA-256 do modelo de voz não corresponde ao valor esperado.")

        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        STAGING_DIR.mkdir(parents=True, exist_ok=True)
        safe_extract(ARCHIVE, STAGING_DIR)
        extracted_model = find_model_dir(STAGING_DIR)
        if extracted_model is None:
            raise RuntimeError(
                "O ZIP foi extraído, mas não contém final.mdl e HCLr.fst "
                "na estrutura esperada de um modelo Vosk."
            )

        shutil.rmtree(MODEL_DIR, ignore_errors=True)
        shutil.move(str(extracted_model), str(MODEL_DIR))
        if not is_vosk_model(MODEL_DIR):
            raise RuntimeError("A validação final do modelo Vosk falhou.")
        ARCHIVE.unlink(missing_ok=True)
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        print(f"Modelo pt-BR instalado e validado em {MODEL_DIR}")
        return 0
    except Exception as exc:
        ARCHIVE.unlink(missing_ok=True)
        shutil.rmtree(STAGING_DIR, ignore_errors=True)
        shutil.rmtree(MODEL_DIR, ignore_errors=True)
        print(f"Falha ao instalar o modelo de voz: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
