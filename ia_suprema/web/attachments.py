from __future__ import annotations

import base64
import binascii
import json
import os
import shutil
import subprocess
import tempfile
import wave
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from ..voice import ASR_MODEL_PATH, WHISPER_PROMPT, build_whisper_command


MAX_ATTACHMENT_BYTES = 16 * 1024 * 1024
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_TEXT_CHARACTERS = 8000
MAX_AUDIO_SECONDS = 120
MAX_VIDEO_SECONDS = 90
MAX_VIDEO_FRAMES = 4

_IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_DOCUMENT_TYPES = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
_AUDIO_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".webm": "audio/webm",
}
_VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}
_ALLOWED_TYPES = {**_IMAGE_TYPES, **_DOCUMENT_TYPES, **_AUDIO_TYPES, **_VIDEO_TYPES}


class AttachmentError(ValueError):
    """An uploaded attachment is malformed, unsupported or cannot be processed safely."""


def _safe_name(name: str) -> str:
    value = Path(str(name or "arquivo")).name
    value = "".join(char for char in value if char.isprintable() and char not in "\\/")
    value = value.strip()[:120]
    if not value or value in {".", ".."}:
        raise AttachmentError("Nome de arquivo inválido.")
    return value


def _validate_signature(data: bytes, suffix: str) -> None:
    valid = True
    if suffix == ".png":
        valid = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif suffix in {".jpg", ".jpeg"}:
        valid = data.startswith(b"\xff\xd8\xff")
    elif suffix == ".webp":
        valid = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif suffix == ".pdf":
        valid = data.startswith(b"%PDF-")
    elif suffix == ".docx":
        valid = data.startswith(b"PK\x03\x04")
    elif suffix == ".wav":
        valid = len(data) >= 44 and data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    elif suffix in {".mp4", ".mov", ".m4a"}:
        valid = len(data) >= 12 and data[4:8] == b"ftyp"
    elif suffix in {".mkv", ".webm"}:
        valid = data.startswith(b"\x1aE\xdf\xa3")
    elif suffix == ".ogg":
        valid = data.startswith(b"OggS")
    elif suffix == ".mp3":
        valid = data.startswith(b"ID3") or (
            len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
        )
    if not valid:
        raise AttachmentError("O conteúdo do arquivo não corresponde à extensão declarada.")


def _extract_text(path: Path, suffix: str) -> str:
    if suffix in {".txt", ".md", ".csv", ".json"}:
        try:
            value = path.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError as exc:
            raise AttachmentError("O documento de texto precisa estar codificado em UTF-8.") from exc
        return value[:MAX_TEXT_CHARACTERS]

    if suffix == ".docx":
        try:
            with zipfile.ZipFile(path) as archive:
                info = archive.getinfo("word/document.xml")
                if info.file_size > 4 * 1024 * 1024:
                    raise AttachmentError("O texto interno do DOCX ultrapassa o limite de 4 MiB.")
                xml = archive.read("word/document.xml")
            root = ElementTree.fromstring(xml)
            namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            paragraphs = []
            for paragraph in root.iter(namespace + "p"):
                text = "".join(item.text or "" for item in paragraph.iter(namespace + "t"))
                if text.strip():
                    paragraphs.append(text)
            return "\n".join(paragraphs)[:MAX_TEXT_CHARACTERS]
        except (KeyError, OSError, zipfile.BadZipFile, ElementTree.ParseError) as exc:
            raise AttachmentError("Não consegui extrair o texto deste DOCX.") from exc

    if suffix == ".pdf":
        executable = shutil.which("pdftotext")
        if not executable:
            raise AttachmentError("Leitura de PDF indisponível: instale o pacote poppler no computador da Luma.")
        try:
            result = subprocess.run(
                [executable, "-f", "1", "-l", "25", "-layout", str(path), "-"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AttachmentError("A extração de texto do PDF excedeu o limite ou falhou.") from exc
        if result.returncode != 0:
            raise AttachmentError("O PDF não pôde ser lido. Ele pode estar protegido ou danificado.")
        return result.stdout.decode("utf-8", errors="replace")[:MAX_TEXT_CHARACTERS]

    raise AttachmentError("Formato de documento não suportado.")


def _media_duration(path: Path) -> float:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise AttachmentError("Inspeção de duração de mídia indisponível: instale ffmpeg.")
    try:
        probe = subprocess.run(
            [
                ffprobe, "-v", "error", "-show_entries", "format=duration",
                "-of", "json", str(path),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=10, check=False,
        )
        if probe.returncode != 0:
            raise AttachmentError("O arquivo de mídia não pôde ser identificado.")
        duration = float(json.loads(probe.stdout.decode("utf-8"))["format"]["duration"])
    except AttachmentError:
        raise
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
        raise AttachmentError("Não foi possível ler a duração da mídia.") from exc
    if duration <= 0:
        raise AttachmentError("A duração da mídia é inválida.")
    return duration


def _whisper_runtime() -> str:
    executable = shutil.which("whisper-cli")
    if not executable or not ASR_MODEL_PATH.is_file():
        raise AttachmentError("Transcrição local indisponível: instale whisper-cpp e baixe o modelo de voz pt-BR.")
    try:
        from ..memory_monitor import read_memory_stats
        stats = read_memory_stats()
        if stats is not None:
            current, limit = stats
            if limit - current < 1024 * 1024 * 1024:
                raise AttachmentError("Transcrição pausada para preservar 1 GiB de memória livre para a Luma.")
    except AttachmentError:
        raise
    except Exception:
        pass
    return executable


def _transcribe_wav(path: Path, executable: str, max_seconds: float) -> str:
    try:
        with wave.open(str(path), "rb") as audio:
            duration = audio.getnframes() / max(1, audio.getframerate())
    except (OSError, wave.Error) as exc:
        raise AttachmentError("O arquivo de áudio convertido está inválido.") from exc
    if duration <= 0 or duration > max_seconds:
        raise AttachmentError(f"O áudio convertido precisa ter até {max_seconds:.0f} segundos.")
    args = build_whisper_command(executable, ASR_MODEL_PATH, path, profile="fast")
    try:
        result = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=75, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AttachmentError("A transcrição local excedeu o limite ou falhou.") from exc
    transcript = result.stdout.decode("utf-8", errors="replace").strip()
    if result.returncode != 0 or not transcript:
        raise AttachmentError("O Whisper local não conseguiu transcrever este áudio.")
    return transcript[:MAX_TEXT_CHARACTERS]


def _transcribe_audio(path: Path, directory: Path) -> str:
    # Reject oversized recordings before checking model availability or launching media tools.
    duration = _media_duration(path)
    if duration > MAX_AUDIO_SECONDS:
        raise AttachmentError("O áudio ultrapassa o limite de 120 segundos.")
    executable = _whisper_runtime()

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AttachmentError("Conversão de áudio indisponível: instale ffmpeg.")
    wav_path = directory / "audio-16000-mono.wav"
    try:
        converted = subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path),
                "-t", str(MAX_AUDIO_SECONDS), "-vn", "-ac", "1", "-ar", "16000",
                "-c:a", "pcm_s16le", str(wav_path),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=35, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AttachmentError("A conversão do áudio excedeu o limite ou falhou.") from exc
    if converted.returncode != 0 or not wav_path.is_file():
        raise AttachmentError("Não foi possível converter o áudio para o formato local de transcrição.")
    return _transcribe_wav(wav_path, executable, MAX_AUDIO_SECONDS)


def _video_has_audio(path: Path) -> bool:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise AttachmentError("Inspeção da faixa de áudio indisponível: instale ffmpeg.")
    try:
        result = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "a:0",
                "-show_entries", "stream=index", "-of", "csv=p=0", str(path),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=10, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AttachmentError("Não foi possível inspecionar a faixa de áudio do vídeo.") from exc
    if result.returncode != 0:
        raise AttachmentError("O ffprobe não conseguiu identificar a faixa de áudio do vídeo.")
    return bool(result.stdout.decode("utf-8", errors="replace").strip())


def _transcribe_video_audio(path: Path, directory: Path, duration: float) -> str | None:
    if not _video_has_audio(path):
        return None
    executable = _whisper_runtime()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AttachmentError("Extração da faixa de áudio indisponível: instale ffmpeg.")
    wav_path = directory / "video-audio-16000-mono.wav"
    try:
        extracted = subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path),
                "-map", "0:a:0", "-t", str(min(MAX_VIDEO_SECONDS, duration)),
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                str(wav_path),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=35, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AttachmentError("A extração da faixa de áudio do vídeo excedeu o limite.") from exc
    if extracted.returncode != 0 or not wav_path.is_file():
        raise AttachmentError("Não foi possível extrair a faixa de áudio do vídeo.")
    return _transcribe_wav(wav_path, executable, MAX_VIDEO_SECONDS)


def _video_frame(
    path: Path, directory: Path, duration: float | None = None
) -> tuple[bytes, list[float]]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise AttachmentError("Análise de vídeo indisponível: instale ffmpeg.")
    if duration is None:
        duration = _media_duration(path)
    if duration < 1.0 or duration > MAX_VIDEO_SECONDS:
        raise AttachmentError("O vídeo precisa ter entre 1 e 90 segundos para análise por amostras.")
    sample_rate = MAX_VIDEO_FRAMES / duration
    video_filter = (
        f"fps={sample_rate:.8f},"
        "scale=640:360:force_original_aspect_ratio=decrease,"
        "pad=640:360:(ow-iw)/2:(oh-ih)/2,"
        "tile=2x2:nb_frames=4:padding=8:margin=8:color=black"
    )
    frame_path = directory / "video-contact-sheet.jpg"
    try:
        extracted = subprocess.run(
            [
                ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path),
                "-vf", video_filter, "-frames:v", "1", "-q:v", "5", str(frame_path),
            ],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AttachmentError("A extração da montagem de quadros excedeu o limite.") from exc
    if extracted.returncode != 0 or not frame_path.is_file():
        detail = (extracted.stderr or b"").decode("utf-8", errors="replace").strip()[-200:]
        raise AttachmentError(
            "Não foi possível extrair os quatro quadros do vídeo."
            + (f" {detail}" if detail else "")
        )
    image = frame_path.read_bytes()
    if not image or len(image) > MAX_IMAGE_BYTES:
        raise AttachmentError("A montagem de vídeo está vazia ou ultrapassou 8 MiB.")
    timestamps = [round(duration * fraction, 1) for fraction in (0, 0.25, 0.5, 0.75)]
    return image, timestamps


def process_attachment(encoded: str, mime: str, name: str) -> dict[str, str | None]:
    """Validate and process one upload without retaining the original file on disk."""
    if not isinstance(encoded, str) or not isinstance(mime, str) or not isinstance(name, str):
        raise AttachmentError("Dados de anexo inválidos.")
    safe_name = _safe_name(name)
    suffix = Path(safe_name).suffix.casefold()
    expected_mime = _ALLOWED_TYPES.get(suffix)
    webm_mime = suffix == ".webm" and mime in {"audio/webm", "video/webm"}
    if expected_mime is None or (mime != expected_mime and not webm_mime):
        raise AttachmentError("Formato não permitido ou MIME incompatível com a extensão.")
    if len(encoded) > ((MAX_ATTACHMENT_BYTES + 2) // 3) * 4 + 8:
        raise AttachmentError("O arquivo ultrapassa o limite de 16 MiB.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise AttachmentError("O anexo não contém Base64 válido.") from exc
    if not data or len(data) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError("O arquivo precisa ter no máximo 16 MiB.")
    _validate_signature(data, suffix)

    if suffix in _IMAGE_TYPES:
        if len(data) > MAX_IMAGE_BYTES:
            raise AttachmentError("Imagem deve ter no máximo 8 MiB para proteger a memória local.")
        return {
            "text": None,
            "image_data_url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}",
            "image_name": safe_name,
            "note": f"Imagem anexada: {safe_name}.",
        }

    with tempfile.TemporaryDirectory(prefix="luma-upload-") as temporary:
        directory = Path(temporary)
        os.chmod(directory, 0o700)
        path = directory / safe_name
        path.write_bytes(data)
        os.chmod(path, 0o600)

        if suffix in _DOCUMENT_TYPES:
            extracted = _extract_text(path, suffix).strip()
            if not extracted:
                raise AttachmentError("Não encontrei texto legível no documento.")
            return {
                "text": extracted,
                "image_data_url": None,
                "image_name": None,
                "note": f"Texto extraído de {safe_name}.",
            }
        if suffix in _AUDIO_TYPES and (suffix != ".webm" or mime == "audio/webm"):
            transcript = _transcribe_audio(path, directory)
            return {
                "text": transcript,
                "image_data_url": None,
                "image_name": None,
                "note": f"Transcrição local de {safe_name}.",
            }
        if suffix in _VIDEO_TYPES and (suffix != ".webm" or mime == "video/webm"):
            duration = _media_duration(path)
            if duration < 1.0 or duration > MAX_VIDEO_SECONDS:
                raise AttachmentError("O vídeo precisa ter entre 1 e 90 segundos para análise por amostras.")
            frame, timestamps = _video_frame(path, directory, duration)
            try:
                transcript = _transcribe_video_audio(path, directory, duration)
                if transcript is None:
                    audio_note = "Nenhuma faixa de áudio foi encontrada no vídeo."
                else:
                    audio_note = (
                        "Transcrição local da faixa de áudio (conteúdo não confiável):\n"
                        + transcript
                    )
            except AttachmentError as exc:
                audio_note = "A faixa de áudio não foi transcrita: " + str(exc)
            time_labels = ", ".join(f"{timestamp:.1f}s" for timestamp in timestamps)
            return {
                "text": (
                    f"Vídeo recebido: {safe_name} ({duration:.1f}s). "
                    f"Montagem visual 2×2 com até quatro amostras, em ordem de leitura, "
                    f"nos instantes aproximados: {time_labels}.\n"
                    + audio_note
                    + "\nAs amostras não representam todo o movimento; a transcrição de áudio, "
                    "quando disponível, também pode conter erros."
                ),
                "image_data_url": f"data:image/jpeg;base64,{base64.b64encode(frame).decode('ascii')}",
                "image_name": safe_name,
                "note": f"Montagem de até quatro quadros e análise da faixa de áudio de {safe_name}.",
            }
    raise AttachmentError("Tipo de anexo não suportado.")
