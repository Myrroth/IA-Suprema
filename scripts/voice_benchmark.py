#!/usr/bin/env python3
"""Local, reproducible microphone and voice-output calibration for Luma.

Run: python scripts/voice_benchmark.py all
All recordings and reports stay under ~/.local/share/ia-suprema/voice-benchmark.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow direct execution as: python scripts/voice_benchmark.py
_DEFAULT_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_EVALUATION_ROOT = os.environ.get("LUMA_EVALUATION_PROJECT_ROOT", "").strip()
PROJECT_ROOT = (
    Path(_EVALUATION_ROOT).expanduser().resolve()
    if _EVALUATION_ROOT else _DEFAULT_PROJECT_ROOT
)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ia_suprema.config import Settings
from ia_suprema.voice import (
    configure_vosk_recognizer,
    ASR_MODEL_PATH,
    VOICE_MODEL_DIR,
    build_whisper_command,
    is_wake_trigger,
    LIVE_WHISPER_PROFILE,
    TTS_VOICE,
    TTS_SPEED,
    TTS_SEMITONES,
    TTS_PITCH_RANGE,
)

SAMPLE_RATE = 16000
FRAMES_PER_BUFFER = 1600
SAMPLES_DIR = Path.home() / ".local/share/ia-suprema/voice-benchmark"
COMMAND_CASES = [
    ("command_01", "Abra o navegador."),
    ("command_02", "Abra o Godot e carregue meu projeto."),
    ("command_03", "Faça uma lista imaginária de compras básicas."),
    ("command_04", "Explique a diferença entre memória RAM e armazenamento."),
    ("command_05", "Crie uma pasta chamada estudos dentro da minha pasta Documentos."),
    ("command_06", "Meu sistema é CachyOS com KDE Plasma e Wayland."),
    ("command_07", "Amanhã quero estudar Python durante uma hora."),
    ("command_08", "Pare de falar e escute meu próximo comando."),
    ("command_09", "Verifique o que está ocupando mais espaço no SSD."),
    ("command_10", "Pesquise informações sobre cursos técnicos de informática."),
    ("command_11", "Abra o terminal e mostre a versão do Python."),
    ("command_12", "Quero conversar um pouco, sem fazer nenhuma tarefa."),
    ("command_13", "Verifique o que está ocupando espaço no SSD."),
    ("command_14", "Quero conversar sem fazer nenhuma tarefa."),
    ("command_15", "Abra o terminal e mostre a versão do Python."),
    ("command_16", "Faça uma lista de compras básicas."),
    ("command_17", "Pare de falar e escute meu próximo comando."),
    ("command_18", "Crie uma pasta chamada Estudos em Documentos."),
    ("command_19", "Que horas são?"),
]
WAKE_CASES = [
    ("wake_luma_01", "Luma"),
    ("wake_luma_02", "Ei Luma"),
    ("wake_luma_03", "Luma, pode me ouvir?"),
    ("wake_luma_04", "Luma, abra o Brave."),
    ("wake_luma_05", "Ei Luma, procure informações sobre Python."),
    ("wake_luma_06", "Luma, crie uma pasta chamada estudos."),
]
NEGATIVE_WAKE_CASES = [
    ("negative_wake_01", "Minha prima está chegando."),
    ("negative_wake_02", "Quero comprar um presente para minha prima."),
    ("negative_wake_03", "Abra o navegador e procure a previsão do tempo."),
    ("negative_wake_04", "A lua está bonita esta noite."),
    ("negative_wake_05", "Uma pergunta rápida sobre o computador."),
    ("negative_wake_06", "Suprema, que horas são?"),
]
TTS_TEXT = (
    "Oi! Eu sou a Luma. Posso conversar com você, abrir programas e ajudar "
    "com suas tarefas. Quando eu estiver falando, basta dizer Luma para me "
    "interromper. Também vou pronunciar nomes como CachyOS, KDE Plasma, Godot "
    "e Brave."
)
TTS_PRESETS = [
    ("producao", TTS_SPEED, TTS_SEMITONES, TTS_PITCH_RANGE),
    ("referencia", 1.00, 0.00, 0.96),
    ("clara", 0.95, 0.00, 1.00),
    ("expressiva", 0.98, 0.00, 1.04),
]

RECORDING_CASES = COMMAND_CASES + WAKE_CASES + NEGATIVE_WAKE_CASES


def recording_validation_error(path: Path) -> str:
    """Return a reason when a reference WAV is missing, empty or incompatible."""
    try:
        with wave.open(str(path), "rb") as source:
            if source.getnchannels() != 1:
                return "áudio precisa ser mono"
            if source.getsampwidth() != 2:
                return "áudio precisa usar PCM de 16 bits"
            if source.getframerate() != SAMPLE_RATE:
                return f"áudio precisa estar em {SAMPLE_RATE} Hz"
            if source.getnframes() <= 0:
                return "gravação vazia"
    except (OSError, EOFError, wave.Error):
        return "arquivo WAV ausente ou inválido"
    return ""


def recording_inventory(directory: Path) -> dict[str, Any]:
    """Count valid reference recordings and identify missing or invalid case IDs."""
    missing: list[str] = []
    invalid: list[dict[str, str]] = []
    valid = 0
    for case_id, _reference in RECORDING_CASES:
        path = directory / f"{case_id}.wav"
        if not path.is_file():
            missing.append(path.name)
            continue
        problem = recording_validation_error(path)
        if problem:
            invalid.append({"file": path.name, "reason": problem})
        else:
            valid += 1
    return {
        "required": len(RECORDING_CASES),
        "valid": valid,
        "missing": missing,
        "invalid": invalid,
    }


def require_complete_recordings(directory: Path) -> dict[str, Any]:
    """Fail closed unless all 31 valid reference WAVs are present."""
    inventory = recording_inventory(directory)
    if inventory["valid"] != inventory["required"]:
        details = []
        if inventory["missing"]:
            details.append("faltantes: " + ", ".join(inventory["missing"]))
        if inventory["invalid"]:
            details.append(
                "inválidas: " + ", ".join(
                    f"{item['file']} ({item['reason']})"
                    for item in inventory["invalid"]
                )
            )
        raise RuntimeError(
            f"Benchmark de voz incompleto: {inventory['valid']}/"
            f"{inventory['required']} gravações válidas; "
            + "; ".join(details)
            + ". Use 'python scripts/voice_benchmark.py record-missing' "
            "para gravar somente as referências ausentes/inválidas."
        )
    return inventory


def normalize_for_score(text: str) -> str:
    value = unicodedata.normalize("NFKD", text.casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in value)
    return " ".join(value.split())


def edit_distance(left: list[str] | str, right: list[str] | str) -> int:
    """Levenshtein distance using memory proportional to the shorter side."""
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, left_item in enumerate(left, 1):
        current = [i]
        for j, right_item in enumerate(right, 1):
            cost = 0 if left_item == right_item else 1
            current.append(min(
                current[-1] + 1,
                previous[j] + 1,
                previous[j - 1] + cost,
            ))
        previous = current
    return previous[-1]


def score_transcript(reference: str, hypothesis: str) -> dict[str, Any]:
    reference_norm = normalize_for_score(reference)
    hypothesis_norm = normalize_for_score(hypothesis)
    ref_words = reference_norm.split()
    hyp_words = hypothesis_norm.split()
    wer = edit_distance(ref_words, hyp_words) / max(1, len(ref_words))
    ref_chars = reference_norm.replace(" ", "")
    hyp_chars = hypothesis_norm.replace(" ", "")
    cer = edit_distance(ref_chars, hyp_chars) / max(1, len(ref_chars))
    return {
        "wer": wer,
        "cer": cer,
        "exact_match": reference_norm == hypothesis_norm,
        "reference_normalized": reference_norm,
        "hypothesis_normalized": hypothesis_norm,
    }


def record_audio(path: Path, seconds: float, instruction: str, stream) -> None:
    import pyaudio

    print()
    print(f"Fale naturalmente: {instruction}")
    input("Pressione Enter e fale logo em seguida...")
    frames: list[bytes] = []
    frame_count = round(SAMPLE_RATE * seconds / FRAMES_PER_BUFFER)
    for _ in range(frame_count):
        frames.append(stream.read(FRAMES_PER_BUFFER, exception_on_overflow=False))
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)  # signed 16-bit PCM
        output.setframerate(SAMPLE_RATE)
        output.writeframes(b"".join(frames))
    print(f"Gravação salva: {path.name}")


def record_samples(directory: Path, *, overwrite: bool) -> None:
    try:
        import pyaudio
    except ImportError as exc:
        raise RuntimeError("PyAudio não está instalado. Execute bash scripts/install_arch.sh.") from exc

    directory.mkdir(parents=True, exist_ok=True)
    before = recording_inventory(directory)
    print(
        f"Referências válidas antes da gravação: "
        f"{before['valid']}/{before['required']}."
    )
    settings = Settings.load()
    pa = pyaudio.PyAudio()
    stream = None
    try:
        device_index = settings.voice_input_device_index
        if device_index is None:
            info = pa.get_default_input_device_info()
        else:
            info = pa.get_device_info_by_index(device_index)
        print(
            f"Microfone selecionado: {info.get('name', 'dispositivo padrão')} "
            f"(índice {info.get('index', 'padrão')})"
        )
        print("Use o microfone do seu fone de ouvido e fale na distância normal.")
        stream_options = {
            "format": pyaudio.paInt16,
            "channels": 1,
            "rate": SAMPLE_RATE,
            "input": True,
            "frames_per_buffer": FRAMES_PER_BUFFER,
        }
        if device_index is not None:
            stream_options["input_device_index"] = device_index
        stream = pa.open(**stream_options)

        for case_id, reference in COMMAND_CASES:
            target = directory / f"{case_id}.wav"
            if target.exists() and not overwrite:
                problem = recording_validation_error(target)
                if not problem:
                    print(f"Já existe, mantendo: {target.name}")
                    continue
                print(f"Referência inválida, regravando {target.name}: {problem}")
            record_audio(target, 7.0, reference, stream)

        for case_id, reference in WAKE_CASES:
            target = directory / f"{case_id}.wav"
            if target.exists() and not overwrite:
                problem = recording_validation_error(target)
                if not problem:
                    print(f"Já existe, mantendo: {target.name}")
                    continue
                print(f"Referência inválida, regravando {target.name}: {problem}")
            record_audio(target, 3.5, reference, stream)

        for case_id, reference in NEGATIVE_WAKE_CASES:
            target = directory / f"{case_id}.wav"
            if target.exists() and not overwrite:
                problem = recording_validation_error(target)
                if not problem:
                    print(f"Já existe, mantendo: {target.name}")
                    continue
                print(f"Referência inválida, regravando {target.name}: {problem}")
            record_audio(target, 4.5, reference, stream)
    finally:
        if stream is not None:
            stream.stop_stream()
            stream.close()
        pa.terminate()
    after = recording_inventory(directory)
    print(
        f"Referências válidas após a gravação: "
        f"{after['valid']}/{after['required']}."
    )
    if after["missing"] or after["invalid"]:
        print("Ainda faltam referências: " + ", ".join(
            after["missing"] + [item["file"] for item in after["invalid"]]
        ))


def transcribe(path: Path, profile: str, whisper_cli: str) -> tuple[str, float]:
    command = build_whisper_command(
        whisper_cli, ASR_MODEL_PATH, path, profile=profile
    )
    started = time.perf_counter()
    completed = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=180,
        check=False,
    )
    elapsed = time.perf_counter() - started
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Whisper falhou em {path.name} (código {completed.returncode}): {detail[-800:]}"
        )
    return completed.stdout.decode("utf-8", errors="replace").strip(), elapsed


def evaluate_wake_word(directory: Path) -> dict[str, Any]:
    if not VOICE_MODEL_DIR.is_dir():
        return {"status": "skipped", "reason": "Modelo Vosk pt-BR não encontrado."}
    try:
        from vosk import KaldiRecognizer, Model, SetLogLevel
    except ImportError:
        return {"status": "skipped", "reason": "Pacote vosk não está instalado."}

    SetLogLevel(-1)
    model = Model(str(VOICE_MODEL_DIR))
    results = []
    cases = [(case_id, phrase, True) for case_id, phrase in WAKE_CASES]
    cases += [(case_id, phrase, False) for case_id, phrase in NEGATIVE_WAKE_CASES]

    for case_id, expected, should_detect in cases:
        path = directory / f"{case_id}.wav"
        if not path.is_file():
            results.append({"case": case_id, "status": "missing"})
            continue
        with wave.open(str(path), "rb") as source:
            if (
                source.getnchannels() != 1
                or source.getsampwidth() != 2
                or source.getframerate() != SAMPLE_RATE
            ):
                results.append({"case": case_id, "status": "invalid_audio_format"})
                continue
            recognizer = KaldiRecognizer(model, SAMPLE_RATE)
            configure_vosk_recognizer(recognizer)
            detected_at = None
            elapsed = 0.0
            final_text = ""
            while True:
                frame = source.readframes(FRAMES_PER_BUFFER)
                if not frame:
                    break
                elapsed += len(frame) / 2 / SAMPLE_RATE
                if recognizer.AcceptWaveform(frame):
                    phrase = json.loads(recognizer.Result()).get("text", "")
                else:
                    phrase = json.loads(recognizer.PartialResult()).get("partial", "")
                if detected_at is None and is_wake_trigger(phrase):
                    detected_at = elapsed
            final_text = json.loads(recognizer.FinalResult()).get("text", "")
            if detected_at is None and is_wake_trigger(final_text):
                detected_at = elapsed

        detected = detected_at is not None
        results.append({
            "case": case_id,
            "expected": expected,
            "should_detect": should_detect,
            "detected": detected,
            "correct": detected == should_detect,
            "first_detection_seconds": (
                round(detected_at, 3) if detected_at is not None else None
            ),
            "vosk_text": final_text,
        })

    completed = [item for item in results if "detected" in item]
    positive = [item for item in completed if item["should_detect"]]
    negative = [item for item in completed if not item["should_detect"]]
    hits = sum(bool(item["detected"]) for item in positive)
    false_positives = sum(bool(item["detected"]) for item in negative)
    correct = sum(bool(item["correct"]) for item in completed)
    detected_times = [
        item["first_detection_seconds"] for item in positive
        if item["first_detection_seconds"] is not None
    ]
    return {
        "status": "ok" if completed else "no_recordings",
        "hits": hits,
        "positive_total": len(positive),
        "hit_rate": hits / len(positive) if positive else None,
        "false_positives": false_positives,
        "negative_total": len(negative),
        "false_positive_rate": (
            false_positives / len(negative) if negative else None
        ),
        "correct": correct,
        "total": len(completed),
        "accuracy": correct / len(completed) if completed else None,
        "mean_detection_seconds": (
            sum(detected_times) / len(detected_times) if detected_times else None
        ),
        "samples": results,
    }


def evaluate_asr(directory: Path, *, production_only: bool = False) -> dict[str, Any]:
    require_complete_recordings(directory)
    whisper_cli = shutil.which("whisper-cli")
    if not whisper_cli:
        raise RuntimeError("whisper-cli não encontrado. Instale o pacote whisper-cpp.")
    if not ASR_MODEL_PATH.is_file():
        raise RuntimeError(f"Modelo Whisper base não encontrado: {ASR_MODEL_PATH}")

    profiles = (LIVE_WHISPER_PROFILE,) if production_only else ("fast", "quality")
    samples: dict[str, list[dict[str, Any]]] = {profile: [] for profile in profiles}
    for case_id, reference in COMMAND_CASES:
        path = directory / f"{case_id}.wav"
        if not path.is_file():
            continue
        with wave.open(str(path), "rb") as source:
            if source.getnchannels() != 1 or source.getframerate() != SAMPLE_RATE:
                raise RuntimeError(
                    f"{path.name} precisa ser WAV mono em {SAMPLE_RATE} Hz."
                )
        print(f"\nAvaliando {case_id}...")
        for profile in profiles:
            hypothesis, elapsed = transcribe(path, profile, whisper_cli)
            metrics = score_transcript(reference, hypothesis)
            row = {
                "case": case_id,
                "reference": reference,
                "hypothesis": hypothesis,
                "seconds": round(elapsed, 3),
                **metrics,
            }
            samples[profile].append(row)
            print(
                f"  {profile:8s} WER {metrics['wer']:.1%} | "
                f"CER {metrics['cer']:.1%} | {elapsed:.1f}s"
            )
            print(f"    Ouviu: {hypothesis or '(vazio)'}")

    summaries: dict[str, Any] = {}
    for profile in profiles:
        rows = samples[profile]
        summaries[profile] = {
            "samples": len(rows),
            "exact_matches": sum(bool(row["exact_match"]) for row in rows),
            "mean_wer": (
                sum(row["wer"] for row in rows) / len(rows) if rows else None
            ),
            "mean_cer": (
                sum(row["cer"] for row in rows) / len(rows) if rows else None
            ),
            "mean_seconds": (
                sum(row["seconds"] for row in rows) / len(rows) if rows else None
            ),
        }

    report = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": str(ASR_MODEL_PATH),
        "profiles": summaries,
        "production_profile": LIVE_WHISPER_PROFILE,
        "production_summary": summaries.get(LIVE_WHISPER_PROFILE),
        "samples": samples,
        "wake_word": evaluate_wake_word(directory),
    }
    return report


def write_tts_samples(directory: Path, *, production_only: bool = False) -> dict[str, Any]:
    model_path = Path.home() / ".local/share/ia-suprema/voice/tiny-voca-ptbr.onnx"
    if not model_path.is_file():
        raise RuntimeError(
            f"Modelo neural pt-BR não encontrado: {model_path}. "
            "Execute python scripts/download_tts_model.py."
        )
    try:
        import numpy as np
        from ia_suprema.tiny_voca_ptbr import Voice
    except ImportError as exc:
        raise RuntimeError(f"Dependência da voz neural ausente: {exc.name}.") from exc

    directory.mkdir(parents=True, exist_ok=True)
    voice = Voice(model_path, threads=1)
    samples = []
    presets = TTS_PRESETS[:1] if production_only else TTS_PRESETS
    for name, speed, semitones, pitch_range in presets:
        started = time.perf_counter()
        waveform, _ = voice.speak(
            TTS_TEXT,
            voice=TTS_VOICE,
            speed=speed,
            semitones=semitones,
            pitch_range=pitch_range,
        )
        elapsed = time.perf_counter() - started
        waveform = np.asarray(waveform, dtype=np.float32)
        peak = float(np.max(np.abs(waveform))) if waveform.size else 0.0
        rms = float(np.sqrt(np.mean(np.square(waveform)))) if waveform.size else 0.0
        target = directory / f"tts_{name}.wav"
        pcm = (np.clip(waveform, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        with wave.open(str(target), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(voice.sample_rate)
            output.writeframes(pcm)
        row = {
            "preset": name,
            "speed": speed,
            "semitones": semitones,
            "pitch_range": pitch_range,
            "duration_seconds": round(len(waveform) / voice.sample_rate, 3),
            "generation_seconds": round(elapsed, 3),
            "peak": round(peak, 4),
            "rms": round(rms, 4),
            "file": str(target),
        }
        whisper_cli = shutil.which("whisper-cli")
        if whisper_cli and ASR_MODEL_PATH.is_file():
            hypothesis, asr_seconds = transcribe(target, "quality", whisper_cli)
            metrics = score_transcript(TTS_TEXT, hypothesis)
            row.update({
                "asr_hypothesis": hypothesis,
                "asr_wer_proxy": metrics["wer"],
                "asr_cer_proxy": metrics["cer"],
                "asr_seconds": round(asr_seconds, 3),
            })
            print(
                f"  inteligibilidade estimada pelo Whisper: "
                f"WER {metrics['wer']:.1%}, CER {metrics['cer']:.1%}"
            )
        samples.append(row)
        print(
            f"{name}: {row['duration_seconds']:.1f}s de áudio, "
            f"gerado em {elapsed:.1f}s -> {target}"
        )
    return {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "text": TTS_TEXT,
        "sample_rate": voice.sample_rate,
        "samples": samples,
        "note": "Naturalidade deve ser avaliada ouvindo os WAVs; RMS e duração não medem qualidade subjetiva.",
    }


def save_report(directory: Path, name: str, report: dict[str, Any]) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    target.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def print_summary(report: dict[str, Any]) -> None:
    print("\n=== RESULTADO DO RECONHECIMENTO ===")
    for profile, summary in report["profiles"].items():
        if not summary["samples"]:
            print(f"{profile}: nenhuma gravação de comando encontrada.")
            continue
        print(
            f"{profile}: {summary['exact_matches']}/{summary['samples']} exatas; "
            f"WER médio {summary['mean_wer']:.1%}; "
            f"CER médio {summary['mean_cer']:.1%}; "
            f"{summary['mean_seconds']:.1f}s por áudio."
        )
    wake = report["wake_word"]
    if wake.get("status") == "ok":
        print(
            f"Ativação Vosk: {wake['hits']}/{wake['positive_total']} "
            f"({wake['hit_rate']:.1%}); falsos alarmes "
            f"{wake['false_positives']}/{wake['negative_total']}."
        )
        if wake.get("mean_detection_seconds") is not None:
            print(
                f"Tempo médio até detectar a palavra: "
                f"{wake['mean_detection_seconds']:.2f}s."
            )
    else:
        print(f"Palavra de ativação: {wake.get('reason', 'sem amostras')}.")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Calibra reconhecimento e voz de saída da Luma localmente."
    )
    parser.add_argument(
        "mode", nargs="?", choices=("all", "record", "record-missing", "evaluate", "tts"),
        default="all",
    )
    parser.add_argument(
        "--directory", type=Path, default=SAMPLES_DIR,
        help="Pasta com WAVs e relatórios.",
    )
    parser.add_argument(
        "--production-only", action="store_true",
        help="Avalia apenas o perfil ASR e os parâmetros TTS usados em produção.",
    )
    args = parser.parse_args()
    directory = args.directory.expanduser()

    try:
        if args.mode in {"record", "record-missing", "all"}:
            record_samples(directory, overwrite=args.mode == "record")
        if args.mode in {"evaluate", "all"}:
            report = evaluate_asr(directory, production_only=args.production_only)
            print_summary(report)
            path = save_report(directory, "asr-report.json", report)
            print(f"\nRelatório salvo em: {path}")
        if args.mode in {"tts", "all"}:
            report = write_tts_samples(directory, production_only=args.production_only)
            path = save_report(directory, "tts-report.json", report)
            print(f"Relatório da voz salvo em: {path}")
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        print(f"Falha no teste: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
