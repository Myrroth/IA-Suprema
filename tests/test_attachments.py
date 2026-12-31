import base64
import io
import json
import subprocess
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

from ia_suprema.web import attachments


class AttachmentProcessingTests(unittest.TestCase):
    @staticmethod
    def encode(data: bytes) -> str:
        return base64.b64encode(data).decode("ascii")

    def test_text_document_is_decoded_and_bounded(self):
        result = attachments.process_attachment(
            self.encode(b"Resumo do projeto em UTF-8."),
            "text/plain",
            "resumo.txt",
        )
        self.assertEqual(result["text"], "Resumo do projeto em UTF-8.")
        self.assertIsNone(result["image_data_url"])
        self.assertIn("resumo.txt", result["note"])

    def test_docx_extracts_paragraph_text_without_persisting_file(self):
        buffer = io.BytesIO()
        xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            b'<w:body><w:p><w:r><w:t>Documento Luma</w:t></w:r></w:p></w:body></w:document>'
        )
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", xml)
        result = attachments.process_attachment(
            self.encode(buffer.getvalue()),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "relatorio.docx",
        )
        self.assertEqual(result["text"], "Documento Luma")
        self.assertIsNone(result["image_data_url"])

    def test_image_is_returned_as_transient_data_url(self):
        png = b"\x89PNG\r\n\x1a\n" + b"test-image-content"
        result = attachments.process_attachment(self.encode(png), "image/png", "foto.png")
        self.assertTrue(str(result["image_data_url"]).startswith("data:image/png;base64,"))
        self.assertEqual(result["image_name"], "foto.png")
        self.assertIsNone(result["text"])

    def test_mime_mismatch_and_invalid_signature_are_rejected(self):
        with self.assertRaises(attachments.AttachmentError):
            attachments.process_attachment(self.encode(b"plain text"), "application/pdf", "doc.pdf")
        with self.assertRaises(attachments.AttachmentError):
            attachments.process_attachment(self.encode(b"plain text"), "image/png", "foto.png")

    def test_unknown_extension_and_oversize_upload_are_rejected(self):
        with self.assertRaises(attachments.AttachmentError):
            attachments.process_attachment(self.encode(b"data"), "application/octet-stream", "arquivo.bin")
        oversized = b"x" * (attachments.MAX_ATTACHMENT_BYTES + 1)
        with self.assertRaises(attachments.AttachmentError):
            attachments.process_attachment(self.encode(oversized), "text/plain", "grande.txt")

    def test_audio_is_transcribed_only_through_local_whisper(self):
        fake_wav = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + (b"\x00" * 36)
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary) / "ggml-base.bin"
            model.write_bytes(b"model")
            calls = []

            def fake_run(args, **kwargs):
                calls.append(args)
                if args[0] == "/usr/bin/ffprobe":
                    return subprocess.CompletedProcess(
                        args, 0, json.dumps({"format": {"duration": "1.0"}}).encode(), b""
                    )
                if args[0] == "/usr/bin/ffmpeg":
                    output = Path(args[-1])
                    with wave.open(str(output), "wb") as wav:
                        wav.setnchannels(1)
                        wav.setsampwidth(2)
                        wav.setframerate(16000)
                        wav.writeframes(b"\x00\x00" * 160)
                    return subprocess.CompletedProcess(args, 0, b"", b"")
                return subprocess.CompletedProcess(args, 0, b"texto transcrito", b"")

            with patch.object(attachments, "ASR_MODEL_PATH", model), \
                 patch.object(attachments.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
                 patch("ia_suprema.memory_monitor.read_memory_stats", return_value=None), \
                 patch.object(attachments.subprocess, "run", side_effect=fake_run):
                result = attachments.process_attachment(
                    self.encode(fake_wav), "audio/wav", "comando.wav"
                )
        self.assertEqual(result["text"], "texto transcrito")
        self.assertEqual([call[0] for call in calls], ["/usr/bin/ffprobe", "/usr/bin/ffmpeg", "/usr/bin/whisper-cli"])

    def test_audio_over_120_seconds_is_rejected_before_transcription(self):
        fake_wav = b"RIFF" + (36).to_bytes(4, "little") + b"WAVE" + (b"\x00" * 36)
        def probe(args, **kwargs):
            return subprocess.CompletedProcess(
                args, 0, json.dumps({"format": {"duration": "121.0"}}).encode(), b""
            )
        with patch.object(attachments.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
             patch.object(attachments.subprocess, "run", side_effect=probe) as run:
            with self.assertRaisesRegex(attachments.AttachmentError, "120 segundos"):
                attachments.process_attachment(self.encode(fake_wav), "audio/wav", "longo.wav")
        run.assert_called_once()

    def test_video_uses_four_frame_contact_sheet_and_reports_missing_audio(self):
        video = b"\x1aE\xdf\xa3" + (b"video" * 10)
        calls = []

        def fake_run(args, **kwargs):
            calls.append(args)
            if args[0] == "/usr/bin/ffprobe" and "-select_streams" in args:
                return subprocess.CompletedProcess(args, 0, b"", b"")
            if args[0] == "/usr/bin/ffprobe":
                return subprocess.CompletedProcess(
                    args, 0, json.dumps({"format": {"duration": "4.0"}}).encode(), b""
                )
            Path(args[-1]).write_bytes(b"\xff\xd8\xffcontact-sheet")
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with patch.object(attachments.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
             patch.object(attachments.subprocess, "run", side_effect=fake_run):
            result = attachments.process_attachment(self.encode(video), "video/webm", "clipe.webm")
        self.assertIn("Montagem visual 2×2", str(result["text"]))
        self.assertIn("0.0s, 1.0s, 2.0s, 3.0s", str(result["text"]))
        self.assertIn("Nenhuma faixa de áudio", str(result["text"]))
        self.assertNotIn("somente um quadro", str(result["text"]))
        self.assertTrue(str(result["image_data_url"]).startswith("data:image/jpeg;base64,"))
        frame_call = next(call for call in calls if call[0] == "/usr/bin/ffmpeg")
        self.assertTrue(any("tile=2x2" in argument for argument in frame_call))
        self.assertTrue(any("fps=1.00000000" in argument for argument in frame_call))

    def test_video_audio_track_is_transcribed_locally_and_attached_as_untrusted_text(self):
        video = b"\x1aE\xdf\xa3" + (b"video" * 10)
        calls = []
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary) / "ggml-base.bin"
            model.write_bytes(b"model")

            def fake_run(args, **kwargs):
                calls.append(args)
                if args[0] == "/usr/bin/ffprobe" and "-select_streams" in args:
                    return subprocess.CompletedProcess(args, 0, b"1\n", b"")
                if args[0] == "/usr/bin/ffprobe":
                    return subprocess.CompletedProcess(
                        args, 0, json.dumps({"format": {"duration": "8.0"}}).encode(), b""
                    )
                if args[0] == "/usr/bin/ffmpeg" and "-map" in args:
                    output = Path(args[-1])
                    with wave.open(str(output), "wb") as wav:
                        wav.setnchannels(1)
                        wav.setsampwidth(2)
                        wav.setframerate(16000)
                        wav.writeframes(b"\x00\x00" * 1600)
                    return subprocess.CompletedProcess(args, 0, b"", b"")
                if args[0] == "/usr/bin/ffmpeg":
                    Path(args[-1]).write_bytes(b"\xff\xd8\xffcontact-sheet")
                    return subprocess.CompletedProcess(args, 0, b"", b"")
                return subprocess.CompletedProcess(args, 0, "fala identificada no vídeo".encode("utf-8"), b"")

            with patch.object(attachments, "ASR_MODEL_PATH", model), \
                 patch.object(attachments.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
                 patch("ia_suprema.memory_monitor.read_memory_stats", return_value=None), \
                 patch.object(attachments.subprocess, "run", side_effect=fake_run):
                result = attachments.process_attachment(self.encode(video), "video/webm", "com-audio.webm")
        self.assertIn("Transcrição local da faixa de áudio", str(result["text"]))
        self.assertIn("fala identificada no vídeo", str(result["text"]))
        self.assertIn("Montagem de até quatro quadros", str(result["note"]))
        self.assertEqual([call[0] for call in calls], [
            "/usr/bin/ffprobe", "/usr/bin/ffmpeg", "/usr/bin/ffprobe",
            "/usr/bin/ffmpeg", "/usr/bin/whisper-cli",
        ])
        self.assertTrue(any("-map" in call and "0:a:0" in call for call in calls))

    def test_video_still_returns_visual_samples_when_audio_transcription_is_memory_blocked(self):
        video = b"\x1aE\xdf\xa3" + (b"video" * 10)
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary) / "ggml-base.bin"
            model.write_bytes(b"model")
            def fake_run(args, **kwargs):
                if args[0] == "/usr/bin/ffprobe" and "-select_streams" in args:
                    return subprocess.CompletedProcess(args, 0, b"1\n", b"")
                if args[0] == "/usr/bin/ffprobe":
                    return subprocess.CompletedProcess(
                        args, 0, json.dumps({"format": {"duration": "8.0"}}).encode(), b""
                    )
                Path(args[-1]).write_bytes(b"\xff\xd8\xffcontact-sheet")
                return subprocess.CompletedProcess(args, 0, b"", b"")
            with patch.object(attachments, "ASR_MODEL_PATH", model), \
                 patch.object(attachments.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
                 patch("ia_suprema.memory_monitor.read_memory_stats", return_value=(int(3.5 * 1024**3), 4 * 1024**3)), \
                 patch.object(attachments.subprocess, "run", side_effect=fake_run) as run:
                result = attachments.process_attachment(self.encode(video), "video/webm", "video.webm")
        self.assertIn("faixa de áudio não foi transcrita", str(result["text"]))
        self.assertIn("1 GiB de memória livre", str(result["text"]))
        self.assertTrue(str(result["image_data_url"]).startswith("data:image/jpeg;base64,"))
        self.assertEqual(len([call for call in run.call_args_list if call.args[0][0] == "/usr/bin/ffmpeg"]), 1)

    def test_pdf_requires_local_poppler_extractor(self):
        pdf = b"%PDF-1.7\nvalid-enough-for-signature"
        with patch.object(attachments.shutil, "which", return_value=None):
            with self.assertRaisesRegex(attachments.AttachmentError, "poppler"):
                attachments.process_attachment(self.encode(pdf), "application/pdf", "arquivo.pdf")


if __name__ == "__main__":
    unittest.main()
