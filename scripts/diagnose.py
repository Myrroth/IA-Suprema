#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ia_suprema.config import DEFAULT_MODEL
from ia_suprema.memory_monitor import read_memory_peak_bytes, read_memory_stats
from scripts.download_model import MINIMUM_BYTES, SHA256 as MODEL_SHA256
from scripts.download_voice_model import MODEL_DIR as VOICE_MODEL_DIR, is_vosk_model
from ia_suprema.voice import ASR_MODEL_PATH, TTS_MODEL_PATH


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_total_memory_bytes(meminfo: Path = Path("/proc/meminfo")) -> int | None:
    try:
        for line in meminfo.read_text(encoding="ascii").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                return int(parts[1]) * 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def user_systemd_available() -> tuple[bool, str]:
    systemd_run = shutil.which("systemd-run")
    systemctl = shutil.which("systemctl")
    if not systemd_run or not systemctl:
        return False, "systemd-run ou systemctl não encontrado."
    try:
        result = subprocess.run(
            [systemctl, "--user", "show-environment"],
            capture_output=True, text=True, timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if result.returncode != 0:
        return False, (result.stderr.strip() or "systemd do usuário indisponível.")[:300]
    return True, "systemd do usuário respondeu corretamente."


def check_model(path: Path = DEFAULT_MODEL) -> tuple[str, str]:
    if not path.is_file():
        return "missing", "Modelo GGUF não encontrado. Execute scripts/download_model.py."
    try:
        size = path.stat().st_size
        if size < MINIMUM_BYTES:
            return "missing", "O arquivo do modelo está menor que o mínimo esperado."
        digest = sha256_file(path)
    except OSError as exc:
        return "missing", f"Não foi possível ler o modelo: {exc}"
    if digest.lower() != MODEL_SHA256.lower():
        return "missing", "SHA-256 diferente do modelo publicado. Baixe novamente."
    return "ok", f"Modelo Q4 validado por SHA-256 ({size / 1e9:.2f} GB)."


def check_python_module(module: str) -> tuple[bool, str]:
    try:
        available = importlib.util.find_spec(module) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        available = False
    return available, "Módulo disponível." if available else f"Módulo {module} não encontrado."


def build_report() -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(name: str, status: str, detail: str, required: bool = False) -> None:
        checks.append({
            "name": name,
            "status": status,
            "required": required,
            "detail": detail,
        })

    py_ok = sys.version_info >= (3, 11)
    add(
        "Python",
        "ok" if py_ok else "missing",
        platform.python_version(),
        required=True,
    )

    try:
        import tkinter  # noqa: F401
        tk_ok = True
    except ImportError:
        tk_ok = False
    add(
        "Tkinter",
        "ok" if tk_ok else "missing",
        "Interface gráfica Python disponível." if tk_ok else "Instale o pacote Arch 'tk'.",
        required=True,
    )

    llama = shutil.which("llama-server")
    add(
        "llama-server",
        "ok" if llama else "missing",
        "Motor de inferência encontrado." if llama else "Instale o pacote Arch 'llama-cpp'.",
        required=True,
    )

    cgroup_v2 = Path("/sys/fs/cgroup/cgroup.controllers").is_file()
    add(
        "cgroup v2",
        "ok" if cgroup_v2 else "missing",
        "Controlador unificado de memória encontrado." if cgroup_v2 else "A IA não iniciará sem cgroup v2.",
        required=True,
    )

    systemd_ok, systemd_detail = user_systemd_available()
    add("systemd do usuário", "ok" if systemd_ok else "missing", systemd_detail, required=True)

    model_status, model_detail = check_model()
    add("Modelo Qwen3.5 2B Q4_K_M", model_status, model_detail, required=True)

    memory = read_total_memory_bytes()
    add(
        "RAM física",
        "ok" if memory else "warning",
        f"{memory / (1024 ** 3):.2f} GiB detectados." if memory else "Não foi possível ler /proc/meminfo.",
    )

    cgroup_stats = read_memory_stats()
    cgroup_peak = read_memory_peak_bytes()
    if cgroup_stats:
        current, limit = cgroup_stats
        peak_text = f", pico {cgroup_peak / (1024 ** 3):.2f} GiB" if cgroup_peak is not None else ""
        add(
            "Limite de RAM do processo atual",
            "ok" if limit <= 4 * 1024**3 else "warning",
            f"{current / (1024 ** 3):.2f} / {limit / (1024 ** 3):.2f} GiB{peak_text}.",
        )
    else:
        add(
            "Limite de RAM do processo atual",
            "info",
            "Diagnóstico fora do scope da IA; abra pelo menu para conferir o limite aplicado.",
        )

    for executable, label, required in (
        ("gio", "Integração do desktop", True),
        ("xdg-open", "Abrir arquivos e pastas", True),
        ("konsole", "Konsole", False),
        ("godot", "Godot", False),
        ("git", "Git", False),
        ("espeak-ng", "Voz de saída eSpeak NG", False),
    ):
        available = shutil.which(executable) is not None
        add(
            label,
            "ok" if available else ("missing" if required else "warning"),
            f"{executable} encontrado." if available else f"{executable} não encontrado.",
            required=required,
        )

    for module, label in (
        ("pyaudio", "Captura de áudio"),
        ("vosk", "Detecção da palavra de ativação"),
        ("numpy", "NumPy para voz neural"),
        ("onnxruntime", "ONNX Runtime CPU para fala neural"),
    ):
        available, detail = check_python_module(module)
        add(label, "ok" if available else "warning", detail)

    whisper_binary = shutil.which("whisper-cli")
    add(
        "Whisper.cpp",
        "ok" if whisper_binary else "warning",
        "whisper-cli encontrado." if whisper_binary else "Instale o pacote Arch 'whisper-cpp'.",
    )
    add(
        "Modelo Whisper base",
        "ok" if ASR_MODEL_PATH.is_file() else "warning",
        "Modelo multilíngue base instalado." if ASR_MODEL_PATH.is_file()
        else "Execute scripts/download_asr_model.py.",
    )
    add(
        "Modelo neural pt-BR",
        "ok" if TTS_MODEL_PATH.is_file() else "warning",
        "Modelo ONNX instalado." if TTS_MODEL_PATH.is_file()
        else "Execute scripts/download_tts_model.py; eSpeak NG continua como alternativa.",
    )

    voice_model = is_vosk_model(VOICE_MODEL_DIR)
    add(
        "Modelo de voz pt-BR",
        "ok" if voice_model else "warning",
        "Modelo Vosk instalado." if voice_model else "Execute scripts/download_voice_model.py para habilitar voz.",
    )

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.3)
            occupied = probe.connect_ex(("127.0.0.1", 12345)) == 0
        add(
            "Porta local 12345",
            "warning" if occupied else "ok",
            "A porta já está ocupada; encerre outra instância do servidor." if occupied
            else "Porta livre para o servidor local.",
        )
    except OSError as exc:
        add("Porta local 12345", "warning", str(exc))

    required_failed = any(item["required"] and item["status"] != "ok" for item in checks)
    return {
        "application": "IA Suprema",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(),
        "architecture": platform.machine(),
        "cpu_threads": os.cpu_count(),
        "total_ram_bytes": memory,
        "required_checks_passed": not required_failed,
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnóstico local da IA Suprema; não envia dados pela rede.")
    parser.add_argument("--json", action="store_true", help="Imprime relatório JSON.")
    parser.add_argument("--output", type=Path, help="Salva relatório JSON neste caminho.")
    args = parser.parse_args()

    report = build_report()
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    if args.json:
        print(serialized)
    else:
        print("DIAGNÓSTICO IA SUPREMA")
        print(f"Plataforma: {report['platform']}")
        print(f"CPU threads: {report['cpu_threads']}")
        for item in report["checks"]:
            marker = {"ok": "[OK]", "warning": "[!]", "missing": "[FALTA]", "info": "[INFO]"}[item["status"]]
            print(f"{marker:<8} {item['name']}: {item['detail']}")
        print()
        print("PRONTO PARA INICIAR" if report["required_checks_passed"] else "CORRIJA OS ITENS OBRIGATÓRIOS")

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
    return 0 if report["required_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
