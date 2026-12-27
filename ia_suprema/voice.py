from __future__ import annotations
import json
import queue
import shutil
import subprocess
import threading
import time
import unicodedata
from pathlib import Path

VOICE_MODEL_DIR = Path.home() / ".local/share/ia-suprema/voice/vosk-model-small-pt-0.3"
SAMPLE_RATE = 16000
WAKE_PHRASES = ("ei suprema", "hey suprema", "suprema")
CONFIRM_PHRASES = {"confirmar ação", "confirmar e executar", "confirmo a ação"}
CANCEL_PHRASES = {"cancelar ação", "cancela ação", "cancelar", "cancela"}


def normalize_phrase(text: str) -> str:
    value = unicodedata.normalize("NFKC", text).casefold().strip()
    value = "".join(char for char in value if char.isalnum() or char.isspace())
    return " ".join(value.split())


def parse_voice_utterance(text: str, *, waiting_for_command: bool = False,
                          confirmation_pending: bool = False) -> tuple[str, str]:
    phrase = normalize_phrase(text)
    if not phrase:
        return "ignore", ""
    if confirmation_pending:
        if phrase in CONFIRM_PHRASES:
            return "confirm", ""
        if phrase in CANCEL_PHRASES:
            return "cancel", ""
        return "ignore", ""
    if waiting_for_command:
        return "command", text.strip()
    for wake in WAKE_PHRASES:
        if phrase == wake:
            return "wake", ""
        if phrase.startswith(wake + " "):
            remainder = phrase[len(wake):].strip()
            return ("command", remainder) if remainder else ("wake", "")
    return "ignore", ""


class VoiceController:
    """Escuta local opcional. O áudio nunca é salvo em arquivo."""

    def __init__(self, model_path: Path = VOICE_MODEL_DIR):
        self.model_path = Path(model_path)
        self.events: queue.Queue[tuple[str, str]] = queue.Queue()
        self._stop = threading.Event()
        self._running = threading.Event()
        self._confirmation_pending = False
        self._frames: queue.Queue[bytes] = queue.Queue(maxsize=32)
        self._thread: threading.Thread | None = None
        self._speech_process: subprocess.Popen[bytes] | None = None
        self._speech_lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._running.is_set()

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def set_confirmation_pending(self, pending: bool) -> None:
        self._confirmation_pending = bool(pending)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen, name="suprema-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        with self._speech_lock:
            if self._speech_process and self._speech_process.poll() is None:
                self._speech_process.terminate()
            self._speech_process = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._running.clear()

    def speak(self, text: str) -> None:
        executable = shutil.which("espeak-ng")
        if not executable or not self.running:
            return
        message = " ".join(text.split())[:700]
        if not message:
            return
        with self._speech_lock:
            if self._speech_process and self._speech_process.poll() is None:
                self._speech_process.terminate()
            try:
                process = subprocess.Popen(
                    [executable, "-v", "pt-br", "-s", "165", "--stdin"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                return
            self._speech_process = process
        threading.Thread(target=self._feed_speech, args=(process, message),
                         name="suprema-speech", daemon=True).start()

    def _feed_speech(self, process: subprocess.Popen[bytes], message: str) -> None:
        try:
            process.communicate(message.encode("utf-8"), timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass
        finally:
            with self._speech_lock:
                if self._speech_process is process:
                    self._speech_process = None

    def _emit(self, event: str, payload: str = "") -> None:
        self.events.put((event, payload))

    def _clear_frames(self) -> None:
        while True:
            try:
                self._frames.get_nowait()
            except queue.Empty:
                return

    def _handle_phrase(self, phrase: str, *, waiting: bool) -> tuple[bool, float]:
        action, payload = parse_voice_utterance(
            phrase, waiting_for_command=waiting,
            confirmation_pending=self._confirmation_pending,
        )
        if action == "wake":
            self._emit("wake")
            return True, time.monotonic() + 10
        if action == "command":
            self._emit("command", payload)
            return False, 0.0
        if action == "confirm":
            self._emit("confirm")
        elif action == "cancel":
            self._emit("cancel")
        return waiting, time.monotonic() + 10 if waiting else 0.0

    def _listen(self) -> None:
        if not self.model_path.is_dir():
            self._emit("error", f"Modelo de voz não encontrado em {self.model_path}. Execute scripts/download_voice_model.py.")
            return
        try:
            import sounddevice as sd
            from vosk import KaldiRecognizer, Model, SetLogLevel
        except ImportError as exc:
            self._emit("error", f"Dependência de áudio ausente: {exc.name}. Reinstale as dependências opcionais de voz.")
            return
        try:
            SetLogLevel(-1)
            model = Model(str(self.model_path))
            recognizer = KaldiRecognizer(model, SAMPLE_RATE)

            def audio_callback(indata, _frames, _time_info, status):
                if status:
                    self._emit("audio_status", str(status))
                try:
                    self._frames.put_nowait(bytes(indata))
                except queue.Full:
                    try:
                        self._frames.get_nowait()
                        self._frames.put_nowait(bytes(indata))
                    except queue.Empty:
                        pass

            waiting = False
            waiting_until = 0.0
            self._running.set()
            self._emit("listening")
            with sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=8000,
                                   dtype="int16", channels=1, callback=audio_callback):
                while not self._stop.is_set():
                    try:
                        frame = self._frames.get(timeout=0.2)
                    except queue.Empty:
                        if waiting and time.monotonic() > waiting_until:
                            waiting = False
                            self._emit("listening")
                        continue
                    with self._speech_lock:
                        speech_active = self._speech_process is not None and self._speech_process.poll() is None
                    if speech_active:
                        continue
                    if recognizer.AcceptWaveform(frame):
                        result = json.loads(recognizer.Result())
                        phrase = result.get("text", "")
                        if phrase:
                            waiting, waiting_until = self._handle_phrase(phrase, waiting=waiting)
                            if not waiting:
                                recognizer.Reset()
                    if waiting and time.monotonic() > waiting_until:
                        waiting = False
                        self._emit("listening")
        except Exception as exc:
            self._emit("error", str(exc))
        finally:
            self._running.clear()
            self._clear_frames()
