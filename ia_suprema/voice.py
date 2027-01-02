from __future__ import annotations

import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import wave
from contextlib import contextmanager
from pathlib import Path
from collections.abc import Callable, Iterator

from .formatting import speech_text

VOICE_MODEL_DIR = Path.home() / ".local/share/ia-suprema/voice/vosk-model-small-pt-0.3"
TTS_MODEL_PATH = Path.home() / ".local/share/ia-suprema/voice/tiny-voca-ptbr.onnx"
ASR_MODEL_PATH = Path.home() / ".local/share/ia-suprema/voice/ggml-base.bin"
SAMPLE_RATE = 16000
TTS_SAMPLE_RATE = 24000
WAKE_PHRASES = ("ei luma", "hey luma", "luma", "ei luna", "hey luna", "luna", "ei lu ma", "hey lu ma", "lu ma")
CONFIRM_PHRASES = {"confirmar acao", "confirmar e executar", "confirmo a acao"}
CANCEL_PHRASES = {"cancelar acao", "cancela acao", "cancelar", "cancela"}
FOLLOWUP_END_PHRASES = {"encerrar conversa", "finalizar conversa", "fim da conversa", "voltar ao modo de ativacao", "voltar para o modo de ativacao"}
FOLLOWUP_WINDOW_SECONDS = 25.0
MAX_UTTERANCE_FRAMES = 600  # 60 seconds at 100 ms per frame.
VOSK_ENDPOINT_START_MAX = 5.0
VOSK_ENDPOINT_SILENCE = 0.75
VOSK_ENDPOINT_MAX = 25.0

# Whisper decoding profiles. "quality" favors fewer omissions on short commands;
# the benchmark script also runs "fast" so the trade-off is measurable locally.
# Prefer terms that the microphone benchmark showed Whisper confusing.
WHISPER_PROMPT = (
    "CachyOS, Cachy OS, Cachy Linux, Arch Linux, Linux, KDE Plasma, Wayland, "
    "Acer Aspire, Godot, ComfyUI, Ollama, Qwen, Python, Luma, "
    "Brave, Brave Browser, navegador Brave, SSD, armazenamento, ocupando, "
    "compras, Documentos, horas, que horas são, que hora é agora, horário atual, relógio, "
    "pare de falar, sem fazer, mostre, português brasileiro."
)
LIVE_WHISPER_PROFILE = "quality"
WHISPER_PROFILES = {
    "fast": {"best_of": 1, "beam_size": 1, "threads": 4, "no_fallback": True},
    "quality": {"best_of": 5, "beam_size": 5, "threads": 4, "no_fallback": False},
}
TTS_VOICE = "F"
TTS_SPEED = 0.95
TTS_SEMITONES = 0.0
TTS_PITCH_RANGE = 1.0

_STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local/state")))
AUDIO_DIAGNOSTICS_PATH = _STATE_HOME / "ia-suprema" / "audio-backend.log"
_AUDIO_DIAGNOSTICS_MAX_BYTES = 256 * 1024
_NATIVE_AUDIO_STDERR_LOCK = threading.RLock()


@contextmanager
def _capture_native_audio_stderr() -> Iterator[None]:
    """Keep native ALSA/JACK/PortAudio diagnostics out of the live terminal UI.

    Native libraries write directly to file descriptor 2, bypassing
    contextlib.redirect_stderr(). Their output is retained in a small state
    log so genuine backend problems remain diagnosable.
    """
    with _NATIVE_AUDIO_STDERR_LOCK:
        log_handle = None
        saved_stderr_fd = None
        redirected = False
        try:
            AUDIO_DIAGNOSTICS_PATH.parent.mkdir(parents=True, exist_ok=True)
            if (
                AUDIO_DIAGNOSTICS_PATH.exists()
                and AUDIO_DIAGNOSTICS_PATH.stat().st_size > _AUDIO_DIAGNOSTICS_MAX_BYTES
            ):
                AUDIO_DIAGNOSTICS_PATH.write_bytes(b"")
            log_handle = AUDIO_DIAGNOSTICS_PATH.open("ab", buffering=0)
        except OSError:
            # Audio must continue to work even when the state directory is
            # unavailable. In that case, discard only native backend chatter.
            try:
                log_handle = open(os.devnull, "wb", buffering=0)
            except OSError:
                log_handle = None

        try:
            try:
                sys.stderr.flush()
                if log_handle is not None:
                    saved_stderr_fd = os.dup(2)
                    os.dup2(log_handle.fileno(), 2)
                    redirected = True
            except OSError:
                if saved_stderr_fd is not None:
                    os.close(saved_stderr_fd)
                    saved_stderr_fd = None

            yield
        finally:
            try:
                sys.stderr.flush()
            except Exception:
                pass
            if redirected and saved_stderr_fd is not None:
                try:
                    os.dup2(saved_stderr_fd, 2)
                finally:
                    os.close(saved_stderr_fd)
            if log_handle is not None:
                log_handle.close()


def _quiet_native_audio_call(function, *args, **kwargs):
    """Call one PortAudio operation without letting native stderr corrupt the TUI."""
    with _capture_native_audio_stderr():
        return function(*args, **kwargs)



def build_whisper_command(
    executable: str | Path,
    model_path: str | Path,
    audio_path: str | Path,
    *,
    profile: str = "quality",
) -> list[str]:
    """Build a reproducible whisper.cpp CLI command for a named decode profile."""
    if profile not in WHISPER_PROFILES:
        raise ValueError(f"Unknown Whisper profile: {profile}")
    settings = WHISPER_PROFILES[profile]
    args = [
        str(executable), "-m", str(model_path), "-f", str(audio_path),
        "-l", "pt", "--prompt", WHISPER_PROMPT, "--carry-initial-prompt",
        "-np", "-nt", "-ng", "-sns",
        "-t", str(settings["threads"]),
        "-bo", str(settings["best_of"]),
        "-bs", str(settings["beam_size"]),
        "-ml", "256",
    ]
    if settings["no_fallback"]:
        args.append("-nf")
    return args




def normalize_phrase(text: str) -> str:
    value = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold().strip())
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = "".join(char for char in value if char.isalnum() or char.isspace())
    return " ".join(value.split())



def normalize_known_software_terms(text: str) -> str:
    """Restore the Brave brand when Portuguese ASR writes its phonetic form."""
    normalized = normalize_phrase(text)
    launch_intent = re.search(
        r"\b(?:abra|abre|abrir|inicie|inicia|iniciar|execute|executa|executar|rode|rodar)\b",
        normalized,
    )
    browser_context = "navegador" in normalized or "browser" in normalized
    if launch_intent or browser_context:
        return re.sub(r"\bbrev[eê]\b", "Brave", text, flags=re.IGNORECASE)
    return text


def normalize_common_asr_mishearing(text: str) -> str:
    """Correct high-confidence time-question errors without rewriting prayer references."""
    if re.search(r"\bque\s+ora[cç][aã]o\s+s[aã]o\b", text, flags=re.IGNORECASE):
        return re.sub(r"\bora[cç][aã]o\b", "horas", text, count=1, flags=re.IGNORECASE)
    if re.search(r"\bque\s+ora[cç][aã]o\s+(?:é|e)\s+agora\b", text, flags=re.IGNORECASE):
        return re.sub(r"\bora[cç][aã]o\b", "hora", text, count=1, flags=re.IGNORECASE)
    return text

def strip_asr_wake_prefix(text: str) -> str:
    """Remove only Luma's phonetic wake prefix from Whisper's transcript.

    Call this only after Vosk has independently detected the Luma wake phrase.
    """
    raw = text.strip()
    normalized = normalize_phrase(raw)
    prefixes = (
        "ei luma", "hey luma", "luma", "ei luna", "hey luna", "luna",
        "ei lu ma", "hey lu ma", "lu ma",
    )
    for prefix in prefixes:
        if normalized == prefix:
            return ""
        if normalized.startswith(prefix + " "):
            words = raw.split()
            remainder = " ".join(words[len(prefix.split()):])
            return remainder.lstrip(" \t,.;:!?-—–")
    return raw


def is_wake_trigger(text: str) -> bool:
    """Detect Luma's activation phrase in partial Vosk results."""
    phrase = normalize_phrase(text)
    variants = (
        "ei luma", "hey luma", "luma", "ei luna", "hey luna", "luna",
        "ei lu ma", "hey lu ma", "lu ma",
    )
    return any(phrase == item or phrase.startswith(item + " ") for item in variants)


def configure_vosk_recognizer(recognizer) -> bool:
    """Use a longer, pause-tolerant endpoint when the installed Vosk supports it.

    Older distro builds may not expose SetEndpointerDelays, so those builds
    retain Vosk's built-in defaults rather than failing voice startup.
    """
    setter = getattr(recognizer, "SetEndpointerDelays", None)
    if not callable(setter):
        return False
    try:
        setter(
            VOSK_ENDPOINT_START_MAX,
            VOSK_ENDPOINT_SILENCE,
            VOSK_ENDPOINT_MAX,
        )
    except (AttributeError, TypeError, RuntimeError):
        return False
    return True


def parse_voice_utterance(text: str, *, waiting_for_command: bool = False,
                          confirmation_pending: bool = False) -> tuple[str, str]:
    phrase = normalize_phrase(text)
    if not phrase:
        return "ignore", ""

    # The wake word always has priority, including while the assistant is
    # speaking or waiting for an action confirmation.
    for wake in WAKE_PHRASES:
        if phrase == wake:
            return "wake", ""
        if phrase.startswith(wake + " "):
            original_words = text.strip().split()
            wake_word_count = len(wake.split())
            remainder = " ".join(original_words[wake_word_count:]).strip()
            if confirmation_pending:
                return parse_voice_utterance(remainder, confirmation_pending=True)
            if normalize_phrase(remainder) in FOLLOWUP_END_PHRASES:
                return "end_followup", ""
            return ("command", remainder) if remainder else ("wake", "")

    if confirmation_pending:
        if phrase in CONFIRM_PHRASES:
            return "confirm", ""
        if phrase in CANCEL_PHRASES:
            return "cancel", ""
        return "ignore", ""
    if waiting_for_command:
        if phrase in FOLLOWUP_END_PHRASES:
            return "end_followup", ""
        return "command", text.strip()
    return "ignore", ""


class VoiceController:
    """Local voice I/O. Audio is never sent to a network service."""

    def __init__(
        self, model_path: Path = VOICE_MODEL_DIR,
        input_device_index: int | None = None,
    ):
        self.model_path = Path(model_path)
        self.input_device_index = (
            max(0, int(input_device_index))
            if input_device_index is not None else None
        )
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self._stop = threading.Event()
        self._running = threading.Event()
        self._confirmation_pending = False
        self._followup_lock = threading.Lock()
        self._followup_deadline = 0.0
        self._thread: threading.Thread | None = None
        self._speech_process: subprocess.Popen[bytes] | None = None
        self._asr_process: subprocess.Popen[bytes] | None = None
        self._speech_lock = threading.Lock()
        self._tts_lock = threading.Lock()
        self._speech_stop = threading.Event()
        self._speaking = threading.Event()
        self._last_speech_end = 0.0
        self._speech_stream = None
        self._tts_audio = None
        self._tts_voice = None

    @property
    def running(self) -> bool:
        return self._running.is_set()

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_confirmation_pending(self, pending: bool) -> None:
        self._confirmation_pending = bool(pending)
        if pending:
            self.close_followup_window()

    def open_followup_window(self, seconds: float = FOLLOWUP_WINDOW_SECONDS) -> bool:
        """Allow one natural follow-up without repeating the wake word."""
        if self._confirmation_pending or not self.running:
            return False
        try:
            duration = min(FOLLOWUP_WINDOW_SECONDS, max(1.0, float(seconds)))
        except (TypeError, ValueError):
            duration = FOLLOWUP_WINDOW_SECONDS
        with self._followup_lock:
            self._followup_deadline = time.monotonic() + duration
        self._emit("followup_open", str(int(duration)))
        return True

    def close_followup_window(self) -> None:
        with self._followup_lock:
            self._followup_deadline = 0.0

    def _followup_remaining(self, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        with self._followup_lock:
            return max(0.0, self._followup_deadline - now)

    def set_input_device(self, device_index: int | None) -> None:
        """Choose a PyAudio input device; restart the listener to apply it."""
        self.input_device_index = (
            max(0, int(device_index)) if device_index is not None else None
        )

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, name="luma-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.close_followup_window()
        self._speech_stop.set()
        with self._speech_lock:
            if self._speech_process and self._speech_process.poll() is None:
                self._speech_process.terminate()
            self._speech_process = None
            if self._asr_process and self._asr_process.poll() is None:
                self._asr_process.terminate()
            self._asr_process = None
            if self._speech_stream is not None:
                try:
                    _quiet_native_audio_call(self._speech_stream.stop_stream)
                    _quiet_native_audio_call(self._speech_stream.close)
                except Exception:
                    pass
                self._speech_stream = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._running.clear()
        self._speaking.clear()

    def stop_speaking(self) -> None:
        """Stop current speech playback without closing the microphone."""
        self._speech_stop.set()
        with self._speech_lock:
            process = self._speech_process
            if process is not None:
                if process.poll() is None:
                    try:
                        process.terminate()
                    except OSError:
                        pass
                self._speech_process = None

            stream = self._speech_stream
            if stream is not None:
                try:
                    _quiet_native_audio_call(stream.stop_stream)
                    _quiet_native_audio_call(stream.close)
                except Exception:
                    pass
                self._speech_stream = None
        self._speaking.clear()

    def speak(
        self,
        text: str,
        on_progress: Callable[[float], None] | None = None,
        *,
        open_followup: bool = False,
    ) -> bool:
        """Speak Markdown as plain text and optionally report playback progress."""
        if not self.running:
            return False
        message = " ".join(speech_text(text).split())[:700]
        if not message:
            return False
        self.close_followup_window()
        if TTS_MODEL_PATH.is_file():
            self._start_neural_speech(message, on_progress, open_followup)
            return True
        return self._speak_espeak(message, on_progress, open_followup)

    def _start_neural_speech(
        self,
        message: str,
        on_progress: Callable[[float], None] | None = None,
        open_followup: bool = False,
    ) -> None:
        with self._speech_lock:
            self._speech_stop.set()
            if self._speech_process and self._speech_process.poll() is None:
                self._speech_process.terminate()
            if self._speech_stream is not None:
                try:
                    _quiet_native_audio_call(self._speech_stream.stop_stream)
                    _quiet_native_audio_call(self._speech_stream.close)
                except Exception:
                    pass
                self._speech_stream = None
            self._speech_stop = threading.Event()
            stop_event = self._speech_stop
            self._speaking.set()
            threading.Thread(
                target=self._play_neural_speech,
                args=(message, stop_event, on_progress, open_followup),
                name="luma-neural-speech",
                daemon=True,
            ).start()

    def _play_neural_speech(
        self,
        message: str,
        stop_event: threading.Event,
        on_progress: Callable[[float], None] | None = None,
        open_followup: bool = False,
    ) -> None:
        audio = None
        stream = None
        fallback_needed = False
        try:
            import numpy as np
            import pyaudio
            from .tiny_voca_ptbr import Voice

            with self._tts_lock:
                if self._tts_voice is None:
                    self._tts_voice = Voice(TTS_MODEL_PATH, threads=1)
                voice = self._tts_voice

            waveform, _ = voice.speak(
                message, voice=TTS_VOICE, speed=TTS_SPEED,
                semitones=TTS_SEMITONES, pitch_range=TTS_PITCH_RANGE,
            )
            if stop_event.is_set() or self._stop.is_set():
                return
            pcm = (np.clip(waveform, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            audio = _quiet_native_audio_call(pyaudio.PyAudio)
            stream = _quiet_native_audio_call(audio.open,
                format=pyaudio.paInt16,
                channels=1,
                rate=TTS_SAMPLE_RATE,
                output=True,
                frames_per_buffer=2048,
            )
            with self._speech_lock:
                if stop_event.is_set() or self._stop.is_set():
                    _quiet_native_audio_call(stream.close)
                    stream = None
                    return
                self._speech_stream = stream
                self._tts_audio = audio

            chunk_bytes = 8192
            for offset in range(0, len(pcm), chunk_bytes):
                if stop_event.is_set() or self._stop.is_set():
                    break
                chunk = pcm[offset:offset + chunk_bytes]
                stream.write(chunk)
                if on_progress is not None:
                    on_progress(min(1.0, (offset + len(chunk)) / max(1, len(pcm))))
            if not stop_event.is_set() and not self._stop.is_set() and on_progress is not None:
                on_progress(1.0)
        except Exception as exc:
            self._emit("speech_fallback", str(exc))
            fallback_needed = not stop_event.is_set() and not self._stop.is_set()
        finally:
            if stream is not None:
                try:
                    _quiet_native_audio_call(stream.stop_stream)
                    _quiet_native_audio_call(stream.close)
                except Exception:
                    pass
            if audio is not None:
                try:
                    _quiet_native_audio_call(audio.terminate)
                except Exception:
                    pass
            completed = False
            with self._speech_lock:
                if self._speech_stream is stream:
                    self._speech_stream = None
                if self._tts_audio is audio:
                    self._tts_audio = None
                if self._speech_stop is stop_event and not fallback_needed:
                    completed = not stop_event.is_set() and not self._stop.is_set()
                    self._speaking.clear()

        # Start the fallback only after neural playback has released its
        # stream; it opens the follow-up window when that playback really ends.
        if fallback_needed and not self._stop.is_set() and not stop_event.is_set():
            started = self._speak_espeak(message, on_progress, open_followup)
            if not started and on_progress is not None:
                on_progress(1.0)
        elif completed and open_followup:
            self.open_followup_window()

    def _speak_espeak(
        self,
        message: str,
        on_progress: Callable[[float], None] | None = None,
        open_followup: bool = False,
    ) -> bool:
        executable = shutil.which("espeak-ng")
        if not executable or not self.running or self._stop.is_set():
            return False
        with self._speech_lock:
            if self._speech_process and self._speech_process.poll() is None:
                self._speech_process.terminate()
            try:
                process = subprocess.Popen(
                    [executable, "-v", "pt-br", "-s", "145", "--stdin"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                return False
            self._speech_process = process
            self._speaking.set()
        threading.Thread(
            target=self._feed_speech,
            args=(process, message, on_progress, open_followup),
            name="luma-speech",
            daemon=True,
        ).start()
        return True

    def _feed_speech(
        self,
        process: subprocess.Popen[bytes],
        message: str,
        on_progress: Callable[[float], None] | None = None,
        open_followup: bool = False,
    ) -> None:
        started = time.monotonic()
        estimated_seconds = max(1.0, len(message.split()) * 60.0 / 145.0)
        try:
            if process.stdin is not None:
                process.stdin.write(message.encode("utf-8"))
                process.stdin.close()

            while process.poll() is None:
                if self._stop.is_set():
                    process.terminate()
                    break
                if on_progress is not None:
                    fraction = (time.monotonic() - started) / estimated_seconds
                    on_progress(min(0.98, fraction * 0.98))
                time.sleep(0.05)

            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            if process.returncode == 0 and not self._stop.is_set() and on_progress is not None:
                on_progress(1.0)
        except (OSError, subprocess.SubprocessError):
            try:
                process.kill()
            except OSError:
                pass
        finally:
            completed = False
            with self._speech_lock:
                if self._speech_process is process:
                    self._speech_process = None
                if self._speech_process is None and self._speech_stream is None:
                    self._speaking.clear()
                    if process.returncode == 0 and not self._stop.is_set():
                        self._last_speech_end = time.monotonic()
                        completed = True
            if completed and open_followup:
                self.open_followup_window()

    def _transcribe_with_whisper(self, frames: list[bytes]) -> str:
        executable = shutil.which("whisper-cli")
        if not executable or not ASR_MODEL_PATH.is_file() or not frames:
            return ""

        # Do not compete with the language model when the 4 GiB cgroup is
        # already close to its hard limit. Vosk remains the safe fallback.
        try:
            from .memory_monitor import read_memory_stats
            stats = read_memory_stats()
            if stats is not None:
                current, limit = stats
                if limit - current < 1024 * 1024 * 1024:
                    return ""
        except Exception:
            pass

        shared_memory = Path("/dev/shm")
        if not shared_memory.is_dir() or not shared_memory.exists():
            return ""
        temp_path: Path | None = None
        process: subprocess.Popen[bytes] | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="ia-suprema-", suffix=".wav", dir=shared_memory, delete=False
            ) as temporary:
                temp_path = Path(temporary.name)
            with wave.open(str(temp_path), "wb") as audio_file:
                audio_file.setnchannels(1)
                audio_file.setsampwidth(2)
                audio_file.setframerate(SAMPLE_RATE)
                audio_file.writeframes(b"".join(frames))

            args = build_whisper_command(
                executable, ASR_MODEL_PATH, temp_path,
                profile=LIVE_WHISPER_PROFILE,
            )
            process = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, close_fds=True,
            )
            with self._speech_lock:
                self._asr_process = process
            try:
                output, _ = process.communicate(timeout=25)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    output, _ = process.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    output, _ = process.communicate(timeout=2)
                return ""
            if self._stop.is_set() or process.returncode != 0:
                return ""
            return output.decode("utf-8", errors="replace").strip()[:3000]
        except (OSError, ValueError, wave.Error, subprocess.SubprocessError):
            return ""
        finally:
            if process is not None:
                with self._speech_lock:
                    if self._asr_process is process:
                        self._asr_process = None
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _emit(self, event: str, payload: str = "") -> None:
        self.events.put((event, payload))

    def _handle_speech_echo(self, phrase: str) -> bool:
        """Ignore speaker echo during playback and its short acoustic tail."""
        speaking = self._speaking.is_set()
        last_speech_end = getattr(self, "_last_speech_end", 0.0)
        echo_tail = last_speech_end > 0.0 and time.monotonic() - last_speech_end < 0.8
        if not speaking and not echo_tail:
            return False
        if is_wake_trigger(phrase):
            if speaking:
                self.stop_speaking()
                self._emit("interrupted")
            self._emit("wake")
        return True

    def _handle_phrase(self, phrase: str, *, waiting: bool) -> tuple[bool, float]:
        action, payload = parse_voice_utterance(
            phrase, waiting_for_command=waiting,
            confirmation_pending=self._confirmation_pending,
        )
        if action == "wake":
            self._emit("wake")
            return True, time.monotonic() + 20
        if action == "command":
            self._emit("command", payload)
            return False, 0.0
        if action == "confirm":
            self._emit("confirm")
        elif action == "cancel":
            self._emit("cancel")
        return waiting, time.monotonic() + 20 if waiting else 0.0

    def _listen(self) -> None:
        if not self.model_path.is_dir():
            self._emit("error", f"Modelo de voz não encontrado em {self.model_path}. Execute scripts/download_voice_model.py.")
            return
        try:
            import pyaudio
            from vosk import KaldiRecognizer, Model, SetLogLevel
        except ImportError as exc:
            if exc.name == "pyaudio":
                detail = (
                    "PyAudio não está visível no ambiente virtual da Luma. No CachyOS/Arch, "
                    "execute 'sudo pacman -S --needed python-pyaudio portaudio' e depois "
                    "'bash scripts/install_arch.sh' para habilitar os módulos nativos do sistema no venv."
                )
            else:
                detail = (
                    f"Módulo Python '{exc.name}' ausente. Execute 'bash scripts/install_arch.sh' "
                    "para instalar o extra de voz do projeto."
                )
            self._emit("error", f"Dependência de áudio ausente: {exc.name}. {detail}")
            return
        try:
            SetLogLevel(-1)
            model = Model(str(self.model_path))
            recognizer = KaldiRecognizer(model, SAMPLE_RATE)
            configure_vosk_recognizer(recognizer)

            waiting = False
            waiting_until = 0.0
            utterance_frames: list[bytes] = []
            audio = _quiet_native_audio_call(pyaudio.PyAudio)
            stream = None
            try:
                stream_options = {
                    "format": pyaudio.paInt16,
                    "channels": 1,
                    "rate": SAMPLE_RATE,
                    "input": True,
                    "frames_per_buffer": 1600,
                }
                if self.input_device_index is not None:
                    stream_options["input_device_index"] = self.input_device_index
                try:
                    stream = _quiet_native_audio_call(audio.open, **stream_options)
                except (OSError, ValueError) as exc:
                    if self.input_device_index is None:
                        raise
                    stream_options.pop("input_device_index", None)
                    stream = _quiet_native_audio_call(audio.open, **stream_options)
                    self._emit(
                        "microphone_fallback",
                        f"O microfone escolhido não abriu ({exc}). "
                        "A Luma voltou ao microfone padrão do sistema.",
                    )
                self._running.set()
                self._emit("listening")
                while not self._stop.is_set():
                    if not waiting and not self._confirmation_pending:
                        followup_remaining = self._followup_remaining()
                        if followup_remaining > 0:
                            waiting = True
                            waiting_until = time.monotonic() + followup_remaining
                    try:
                        frame = stream.read(1600, exception_on_overflow=False)
                    except OSError as exc:
                        self._emit("error", f"Falha ao capturar áudio: {exc}")
                        break

                    utterance_frames.append(frame)
                    if len(utterance_frames) > MAX_UTTERANCE_FRAMES:
                        del utterance_frames[: len(utterance_frames) - MAX_UTTERANCE_FRAMES]

                    waveform_complete = recognizer.AcceptWaveform(frame)
                    if waveform_complete:
                        result = json.loads(recognizer.Result())
                        phrase = result.get("text", "").strip()
                    else:
                        phrase = ""
                        # Check partial hypotheses during ordinary listening too,
                        # not only while TTS is playing. This catches wake-name
                        # variants before Vosk waits for its silence endpoint.
                        should_check_wake = (
                            self._speaking.is_set()
                            or (not waiting and not self._confirmation_pending)
                        )
                        if should_check_wake:
                            try:
                                partial = json.loads(
                                    recognizer.PartialResult()
                                ).get("partial", "")
                            except (ValueError, TypeError):
                                partial = ""
                            if is_wake_trigger(partial):
                                if self._speaking.is_set():
                                    # Stop TTS immediately and discard its buffered
                                    # audio so it cannot contaminate the command.
                                    self.stop_speaking()
                                    waiting = True
                                    waiting_until = time.monotonic() + 30
                                    recognizer.Reset()
                                    utterance_frames.clear()
                                    self._emit("interrupted")
                                    self._emit("wake")
                                    continue
                                if not waiting:
                                    # Keep the recognizer and audio buffer running:
                                    # if the user said "Luma, ..." in one breath,
                                    # Whisper can transcribe the full phrase at the
                                    # normal endpoint and strip the wake prefix.
                                    waiting = True
                                    waiting_until = time.monotonic() + 30
                                    self._emit("wake")

                    if waveform_complete:
                        if phrase and self._handle_speech_echo(phrase):
                            wake_triggered = is_wake_trigger(phrase)
                            if wake_triggered:
                                waiting = True
                                waiting_until = time.monotonic() + 30
                            # Never accept confirmation phrases captured from Luma's own
                            # speakers. Only a fresh wake word can interrupt active TTS.
                            recognizer.Reset()
                            utterance_frames.clear()
                            continue

                        if self._confirmation_pending:
                            if phrase:
                                waiting, waiting_until = self._handle_phrase(phrase, waiting=waiting)
                        elif waiting:
                            # A short follow-up window accepts natural replies without
                            # repeating the wake word. An explicit end phrase returns
                            # immediately to wake-word-only listening.
                            action, _ = parse_voice_utterance(phrase, waiting_for_command=True)
                            if action == "end_followup":
                                self.close_followup_window()
                                waiting, waiting_until = False, 0.0
                                self._emit("followup_ended")
                            else:
                                transcript = self._transcribe_with_whisper(utterance_frames) or phrase
                                cleaned = normalize_common_asr_mishearing(normalize_known_software_terms(strip_asr_wake_prefix(transcript)))
                                if cleaned:
                                    self._emit("command", cleaned)
                                    self.close_followup_window()
                                    waiting, waiting_until = False, 0.0
                                    self._emit("listening")
                                else:
                                    waiting, waiting_until = True, time.monotonic() + 10
                        elif phrase:
                            action, payload = parse_voice_utterance(phrase)
                            if action == "wake":
                                self._emit("wake")
                                waiting, waiting_until = True, time.monotonic() + 30
                            elif action == "end_followup":
                                self.close_followup_window()
                                waiting, waiting_until = False, 0.0
                                self._emit("followup_ended")
                            elif action == "command":
                                transcript = self._transcribe_with_whisper(utterance_frames) or phrase
                                cleaned = normalize_common_asr_mishearing(normalize_known_software_terms(strip_asr_wake_prefix(transcript)))
                                if cleaned:
                                    self._emit("command", cleaned)
                                    self.close_followup_window()
                                else:
                                    self._emit("wake")
                                    waiting, waiting_until = True, time.monotonic() + 30
                            elif is_wake_trigger(phrase):
                                # Vosk may write "luna" instead of "Luma".
                                # Preserve the command if it followed the wake name.
                                cleaned = strip_asr_wake_prefix(phrase)
                                if cleaned:
                                    self._emit("command", cleaned)
                                else:
                                    self._emit("wake")
                                    waiting, waiting_until = True, time.monotonic() + 30
                        recognizer.Reset()
                        utterance_frames.clear()

                    if waiting and time.monotonic() > waiting_until:
                        waiting = False
                        self.close_followup_window()
                        utterance_frames.clear()
                        recognizer.Reset()
                        self._emit("listening")
            finally:
                if stream is not None:
                    try:
                        _quiet_native_audio_call(stream.stop_stream)
                        _quiet_native_audio_call(stream.close)
                    except OSError:
                        pass
                _quiet_native_audio_call(audio.terminate)
        except Exception as exc:
            self._emit("error", str(exc))
        finally:
            self._running.clear()
