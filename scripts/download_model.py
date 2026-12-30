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
FILENAME = "Qwen3.5-2B-Q4_K_M.gguf"
URL = (
    "https://huggingface.co/SoAIHQ/Qwen3.5-2B-GGUF/resolve/main/"
    "Qwen3.5-2B-Q4_K_M.gguf"
)
SHA256 = "a8b50de00b780c0f3c16f07cb041a1ecd678b6e22fd8cde91e57fe4b5031523b"
MINIMUM_BYTES = 1_200_000_000
REQUIRED_FREE_BYTES = 2_000_000_000
CHUNK_BYTES = 1024 * 1024
READ_TIMEOUT_SECONDS = 120
MAX_RETRIES = 8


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


def download_resumable(partial: Path) -> None:
    """Baixa o modelo e retoma do último byte gravado após falhas de rede."""
    for attempt in range(MAX_RETRIES + 1):
        offset = partial.stat().st_size if partial.exists() else 0
        headers = {"User-Agent": "IA-Suprema/0.3"}
        if offset:
            headers["Range"] = f"bytes={offset}-"

        request = urllib.request.Request(URL, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=READ_TIMEOUT_SECONDS) as response:
                status = getattr(response, "status", 200)
                content_range = response.headers.get("Content-Range", "")
                total = 0

                if status == 206:
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)", content_range)
                    if not match or int(match.group(1)) != offset:
                        raise RuntimeError(
                            "O servidor respondeu com um intervalo de bytes inesperado."
                        )
                    total = 0 if match.group(3) == "*" else int(match.group(3))
                    mode = "ab"
                elif status == 200:
                    # Alguns servidores ignoram Range; nesse caso, reinicia o arquivo
                    # com a resposta completa para não misturar bytes duplicados.
                    if offset:
                        print("\nO servidor não aceitou retomar; reiniciando o arquivo.")
                    offset = 0
                    mode = "wb"
                    total = int(response.headers.get("Content-Length", "0") or "0")
                else:
                    raise RuntimeError(f"Resposta HTTP inesperada: {status}")

                if total and total < MINIMUM_BYTES:
                    raise RuntimeError(
                        "O servidor informou um arquivo menor que o modelo esperado."
                    )

                downloaded = offset
                with partial.open(mode) as output:
                    while True:
                        chunk = response.read(CHUNK_BYTES)
                        if not chunk:
                            break
                        output.write(chunk)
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
            actual_size = partial.stat().st_size
            if total and actual_size < total:
                raise ConnectionError(
                    f"Conexão terminou antes do fim ({actual_size} de {total} bytes)."
                )
            if actual_size < MINIMUM_BYTES:
                raise ConnectionError(
                    f"Download incompleto ({actual_size} bytes recebidos)."
                )
            return

        except (urllib.error.URLError, TimeoutError, socket.timeout,
                OSError, http.client.HTTPException) as exc:
            if attempt >= MAX_RETRIES:
                raise RuntimeError(
                    f"Falha após {MAX_RETRIES + 1} tentativas: {exc}"
                ) from exc

            saved = partial.stat().st_size if partial.exists() else 0
            delay = min(2 ** attempt, 30)
            print(
                f"\nConexão interrompida: {exc}. "
                f"{saved / 1e9:.2f} GB preservados; "
                f"nova tentativa em {delay}s ({attempt + 1}/{MAX_RETRIES})."
            )
            time.sleep(delay)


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

    if partial.exists() and partial.stat().st_size >= MINIMUM_BYTES:
        if is_valid_model(partial):
            partial.replace(target)
            print(f"Modelo recuperado e validado: {target}")
            return 0
        print("Arquivo parcial completo, mas inválido; será baixado novamente.")
        partial.unlink()

    partial_size = partial.stat().st_size if partial.exists() else 0
    available = shutil.disk_usage(MODEL_DIR).free + partial_size
    if available < REQUIRED_FREE_BYTES:
        print(
            "São necessários pelo menos 2 GB disponíveis no total "
            "(espaço livre + download parcial).",
            file=sys.stderr,
        )
        return 2

    print("Baixando Qwen3.5 2B Q4_K_M por HTTPS (aprox. 1,31 GB).")
    if partial_size:
        print(f"Continuando do ponto salvo: {partial_size / 1e9:.2f} GB já recebidos.")

    try:
        download_resumable(partial)
        actual_sha256 = sha256_file(partial)
        if actual_sha256.lower() != SHA256:
            partial.unlink(missing_ok=True)
            raise RuntimeError(
                "SHA-256 não corresponde ao modelo publicado. "
                f"Esperado: {SHA256}; recebido: {actual_sha256}. "
                "O arquivo parcial inválido foi removido."
            )
        partial.replace(target)
    except Exception as exc:
        print(f"Falha no download: {exc}", file=sys.stderr)
        if partial.exists():
            print(
                f"Os {partial.stat().st_size / 1e9:.2f} GB recebidos foram preservados. "
                "Execute o mesmo comando novamente para continuar."
            )
        return 1

    print(f"Modelo pronto e verificado: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
