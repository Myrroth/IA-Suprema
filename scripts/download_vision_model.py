#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import http.client
import re
import shutil
import socket
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODEL_DIR = Path.home() / ".local/share/ia-suprema/models"
FILENAME = "mmproj-Qwen3.5-2B-f16.gguf"
URL = (
    "https://huggingface.co/SoAIHQ/Qwen3.5-2B-GGUF/resolve/main/"
    "mmproj-Qwen3.5-2B-f16.gguf"
)
SHA256 = "044a0ea136cca70711ae16e23b24d754b44eab6f2462d187aee4d7c7a9503d36"
MINIMUM_BYTES = 600_000_000
REQUIRED_FREE_BYTES = 750_000_000
CHUNK_BYTES = 1024 * 1024
MAX_RETRIES = 8


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def valid(path: Path) -> bool:
    return path.is_file() and path.stat().st_size >= MINIMUM_BYTES and sha256_file(path) == SHA256


def download(partial: Path) -> None:
    for attempt in range(MAX_RETRIES + 1):
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"User-Agent": "IA-Suprema/0.4"}
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(URL, headers=headers)

        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                status = getattr(response, "status", 200)
                if status == 206:
                    match = re.fullmatch(
                        r"bytes (\\d+)-(\\d+)/(\\d+|\\*)",
                        response.headers.get("Content-Range", ""),
                    )
                    if not match or int(match.group(1)) != offset:
                        raise RuntimeError("Intervalo de download inesperado.")
                    total = 0 if match.group(3) == "*" else int(match.group(3))
                    mode = "ab"
                elif status == 200:
                    total = int(response.headers.get("Content-Length", "0") or "0")
                    mode = "wb"
                    offset = 0
                else:
                    raise RuntimeError(f"Resposta HTTP inesperada: {status}")

                downloaded = offset
                with partial.open(mode) as output:
                    while True:
                        chunk = response.read(CHUNK_BYTES)
                        if not chunk:
                            break
                        output.write(chunk)
                        downloaded += len(chunk)
                        if total:
                            percent = min(100, int(downloaded * 100 / total))
                            print(
                                f"\\r{downloaded / 1e6:.0f} / {total / 1e6:.0f} MB ({percent}%)",
                                end="",
                                flush=True,
                            )
                print()
                if total and partial.stat().st_size < total:
                    raise ConnectionError("O download terminou antes do tamanho informado.")
                if partial.stat().st_size < MINIMUM_BYTES:
                    raise ConnectionError("O arquivo recebido está incompleto.")
                return
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError,
                http.client.HTTPException) as exc:
            if attempt >= MAX_RETRIES:
                raise RuntimeError(f"Falha após {MAX_RETRIES + 1} tentativas: {exc}") from exc
            saved = partial.stat().st_size if partial.exists() else 0
            delay = min(2 ** attempt, 30)
            print(
                f"\\nConexão interrompida: {exc}. {saved / 1e6:.0f} MB preservados; "
                f"tentarei novamente em {delay}s."
            )
            time.sleep(delay)


def main() -> int:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    target = MODEL_DIR / FILENAME
    partial = MODEL_DIR / (FILENAME + ".part")

    if target.exists():
        if valid(target):
            print(f"Projetor visual já validado: {target}")
            return 0
        target.unlink()

    available = shutil.disk_usage(MODEL_DIR).free + (
        partial.stat().st_size if partial.exists() else 0
    )
    if available < REQUIRED_FREE_BYTES:
        print("É necessário ter pelo menos 750 MB livres para baixar o projetor.", file=sys.stderr)
        return 2

    print("Baixando o projetor visual Qwen3.5-2B (aprox. 668 MB).")
    print("O download pode ser retomado executando este comando novamente.")
    try:
        download(partial)
        digest = sha256_file(partial)
        if digest != SHA256:
            partial.unlink(missing_ok=True)
            raise RuntimeError(
                f"SHA-256 incorreto. Esperado {SHA256}; recebido {digest}. "
                "O arquivo inválido foi removido."
            )
        partial.replace(target)
    except Exception as exc:
        print(f"Falha: {exc}", file=sys.stderr)
        if partial.exists():
            print(f"{partial.stat().st_size / 1e6:.0f} MB preservados para continuar.")
        return 1

    print(f"Visão local habilitada. Arquivo verificado: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
