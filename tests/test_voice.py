import os
import tempfile
import time
import unittest
import zipfile
from unittest.mock import patch
from pathlib import Path
from scripts.download_voice_model import find_model_dir, is_vosk_model, safe_extract
from ia_suprema.voice import (parse_voice_utterance, normalize_phrase, strip_asr_wake_prefix, is_wake_trigger, normalize_known_software_terms, normalize_common_asr_mishearing, configure_vosk_recognizer, VoiceController, VOSK_ENDPOINT_START_MAX, VOSK_ENDPOINT_SILENCE, VOSK_ENDPOINT_MAX, LIVE_WHISPER_PROFILE, WHISPER_PROMPT, _capture_native_audio_stderr, _quiet_native_audio_call)

class VoiceParsingTests(unittest.TestCase):
    def test_luma_wake_word_alone(self):
        self.assertEqual(parse_voice_utterance("Luma"), ("wake", ""))

    def test_luma_wake_word_with_command(self):
        self.assertEqual(parse_voice_utterance("Luma, abra o Brave"), ("command", "abra o Brave"))

    def test_suprema_is_no_longer_a_wake_word(self):
        self.assertEqual(parse_voice_utterance("Suprema"), ("ignore", ""))
        self.assertEqual(parse_voice_utterance("Suprema, abra o navegador"), ("ignore", ""))
        self.assertEqual(parse_voice_utterance("Ei Suprema, crie uma pasta"), ("ignore", ""))
        for phrase in ("suprema", "ei suprema", "sua prima", "supe uma", "su pre ma"):
            self.assertFalse(is_wake_trigger(phrase), phrase)


    def test_partial_wake_word_triggers_immediate_interrupt(self):
        self.assertTrue(is_wake_trigger("luma"))
        self.assertTrue(is_wake_trigger("Luma, abre o Brave"))
        self.assertTrue(is_wake_trigger("luna"))
        self.assertTrue(is_wake_trigger("lu ma"))
        self.assertFalse(is_wake_trigger("suprema"))
        self.assertFalse(is_wake_trigger("Suprema, abre o navegador"))
        self.assertFalse(is_wake_trigger("sua prima, abre o navegador"))
        self.assertFalse(is_wake_trigger("minha prima está chegando"))
        self.assertFalse(is_wake_trigger("a lua está bonita"))
        self.assertFalse(is_wake_trigger("abre o navegador"))

    def test_vosk_endpointer_uses_pause_tolerant_delays_when_supported(self):
        class FakeRecognizer:
            delays = None

            def SetEndpointerDelays(self, start_max, end_delay, max_length):
                self.delays = (start_max, end_delay, max_length)

        recognizer = FakeRecognizer()
        self.assertTrue(configure_vosk_recognizer(recognizer))
        self.assertEqual(
            recognizer.delays,
            (
                VOSK_ENDPOINT_START_MAX,
                VOSK_ENDPOINT_SILENCE,
                VOSK_ENDPOINT_MAX,
            ),
        )

    def test_vosk_endpointer_supports_older_bindings(self):
        class LegacyRecognizer:
            pass

        self.assertFalse(configure_vosk_recognizer(LegacyRecognizer()))

    def test_whisper_quality_profile_uses_beam_search_and_fallback(self):
        from ia_suprema.voice import build_whisper_command
        args = build_whisper_command(
            "whisper-cli", "/models/base.bin", "/tmp/voice.wav", profile="quality"
        )
        self.assertIn("-bo", args)
        self.assertEqual(args[args.index("-bo") + 1], "5")
        self.assertEqual(args[args.index("-bs") + 1], "5")
        self.assertNotIn("-nf", args)

    def test_whisper_fast_profile_preserves_original_low_latency_settings(self):
        from ia_suprema.voice import build_whisper_command
        args = build_whisper_command(
            "whisper-cli", "/models/base.bin", "/tmp/voice.wav", profile="fast"
        )
        self.assertEqual(args[args.index("-bo") + 1], "1")
        self.assertEqual(args[args.index("-bs") + 1], "1")
        self.assertIn("-nf", args)

    def test_live_whisper_profile_uses_the_better_measured_setting(self):
        self.assertEqual(LIVE_WHISPER_PROFILE, "quality")
        self.assertIn("SSD", WHISPER_PROMPT)
        self.assertIn("ocupando", WHISPER_PROMPT)
        self.assertIn("compras", WHISPER_PROMPT)
        self.assertIn("Brave Browser", WHISPER_PROMPT)
        self.assertIn("Luma", WHISPER_PROMPT)
        self.assertIn("que horas são", WHISPER_PROMPT)
        self.assertNotIn("IA Suprema", WHISPER_PROMPT)

    def test_breve_asr_mishearing_is_corrected_only_in_browser_context(self):
        self.assertEqual(normalize_known_software_terms("Abra o Brevê"), "Abra o Brave")
        self.assertEqual(normalize_known_software_terms("Abra o navegador Breve"), "Abra o navegador Brave")
        self.assertEqual(normalize_known_software_terms("Escreva uma breve descrição"), "Escreva uma breve descrição")

    def test_oracao_asr_error_is_corrected_only_in_time_questions(self):
        self.assertEqual(
            normalize_common_asr_mishearing("Que oração são agora?"),
            "Que horas são agora?",
        )
        self.assertEqual(
            normalize_common_asr_mishearing("Que oracao sao?"),
            "Que horas sao?",
        )
        self.assertEqual(
            normalize_common_asr_mishearing("Que oração é agora?"),
            "Que hora é agora?",
        )
        self.assertEqual(
            normalize_common_asr_mishearing("Vou fazer uma oração."),
            "Vou fazer uma oração.",
        )
        self.assertEqual(
            normalize_common_asr_mishearing("A oração é importante."),
            "A oração é importante.",
        )

    def test_whisper_profile_rejects_unknown_name(self):
        from ia_suprema.voice import build_whisper_command
        with self.assertRaises(ValueError):
            build_whisper_command("whisper-cli", "model", "sample.wav", profile="unknown")

    def test_waiting_command(self):
        self.assertEqual(parse_voice_utterance("Abra o Godot", waiting_for_command=True),
                         ("command", "Abra o Godot"))

    def test_confirmation_requires_explicit_phrase(self):
        self.assertEqual(parse_voice_utterance("confirmar ação", confirmation_pending=True),
                         ("confirm", ""))
        self.assertEqual(parse_voice_utterance("sim", confirmation_pending=True), ("ignore", ""))

    def test_cancel_phrase(self):
        self.assertEqual(parse_voice_utterance("cancelar ação", confirmation_pending=True),
                         ("cancel", ""))

    def test_pending_action_ignores_new_commands(self):
        self.assertEqual(parse_voice_utterance("abra o terminal", confirmation_pending=True),
                         ("ignore", ""))

    def test_accentless_confirmation_is_accepted(self):
        self.assertEqual(parse_voice_utterance("confirmar acao", confirmation_pending=True), ("confirm", ""))

    def test_accentless_cancel_is_accepted(self):
        self.assertEqual(
            parse_voice_utterance("cancelar acao", confirmation_pending=True),
            ("cancel", ""),
        )

    def test_confirmation_is_case_and_punctuation_insensitive(self):
        self.assertEqual(
            parse_voice_utterance("CONFIRMAR AÇÃO!!!", confirmation_pending=True),
            ("confirm", ""),
        )

    def test_punctuation_and_case(self):
        self.assertEqual(normalize_phrase(" SUPREMA!!! "), "suprema")



    def test_strip_whisper_luna_wake_mishearing(self):
        self.assertEqual(strip_asr_wake_prefix("Luna, tudo bem?"), "tudo bem?")

    def test_strip_whisper_spaced_luma_wake_mishearing(self):
        self.assertEqual(strip_asr_wake_prefix("Lu ma, abra o Godot"), "abra o Godot")

    def test_old_suprema_transcript_is_not_stripped_as_a_wake_word(self):
        self.assertEqual(strip_asr_wake_prefix("Suprema, tudo bem?"), "Suprema, tudo bem?")

    def test_wake_only_transcript_returns_empty(self):
        self.assertEqual(strip_asr_wake_prefix("Luma"), "")

    def test_unrelated_command_is_not_modified(self):
        self.assertEqual(strip_asr_wake_prefix("Faça uma lista de compras"), "Faça uma lista de compras")

    def test_legacy_vosk_layout_with_root_final_mdl(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "vosk-model-small-pt-0.3"
            root.mkdir()
            (root / "final.mdl").write_bytes(b"model")
            (root / "HCLr.fst").write_bytes(b"graph")
            (root / "Gr.fst").write_bytes(b"graph")
            self.assertTrue(is_vosk_model(root))

    def test_modern_vosk_layout_with_am_and_graph(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "model"
            (root / "am").mkdir(parents=True)
            (root / "graph").mkdir()
            (root / "am" / "final.mdl").write_bytes(b"model")
            (root / "graph" / "HCLr.fst").write_bytes(b"graph")
            self.assertTrue(is_vosk_model(root))

    def test_find_model_inside_archive_wrapper_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / ".extract"
            model = root / "wrapper" / "vosk-model-small-pt-0.3"
            model.mkdir(parents=True)
            (model / "final.mdl").write_bytes(b"model")
            (model / "HCLr.fst").write_bytes(b"graph")
            self.assertEqual(find_model_dir(root), model)

    def test_incomplete_vosk_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "model"
            root.mkdir()
            (root / "final.mdl").write_bytes(b"model")
            self.assertFalse(is_vosk_model(root))

    def test_zip_extraction_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "model"
            root.mkdir()
            archive = Path(temporary) / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("../outside.txt", "não extrair")
            with self.assertRaises(RuntimeError):
                safe_extract(archive, root)
            self.assertFalse((Path(temporary) / "outside.txt").exists())


class NativeAudioDiagnosticsTests(unittest.TestCase):
    def test_native_stderr_is_logged_and_terminal_stderr_is_restored_on_error(self):
        with tempfile.TemporaryDirectory() as temporary:
            log_path = Path(temporary) / "audio-backend.log"
            with patch("ia_suprema.voice.AUDIO_DIAGNOSTICS_PATH", log_path):
                before = os.fstat(2)
                with self.assertRaisesRegex(RuntimeError, "stream setup failed"):
                    with _capture_native_audio_stderr():
                        os.write(2, b"ALSA diagnostic from PortAudio\\n")
                        raise RuntimeError("stream setup failed")
                after = os.fstat(2)

            self.assertEqual((before.st_dev, before.st_ino), (after.st_dev, after.st_ino))
            self.assertIn("ALSA diagnostic from PortAudio", log_path.read_text())

    def test_native_audio_call_preserves_return_values_and_real_exceptions(self):
        self.assertEqual(_quiet_native_audio_call(lambda: "opened"), "opened")

        def fail():
            raise OSError("microphone unavailable")

        with self.assertRaisesRegex(OSError, "microphone unavailable"):
            _quiet_native_audio_call(fail)


class VoiceEchoSafetyTests(unittest.TestCase):
    def test_tts_echo_cannot_confirm_or_cancel_a_pending_action(self):
        controller = VoiceController()
        controller._speaking.set()
        with patch.object(controller, "stop_speaking") as stop:
            self.assertTrue(controller._handle_speech_echo("confirmar ação"))
            self.assertTrue(controller._handle_speech_echo("cancelar ação"))
            stop.assert_not_called()
            self.assertTrue(controller._speaking.is_set())

    def test_only_a_wake_word_interrupts_tts_and_emits_wake(self):
        controller = VoiceController()
        controller._speaking.set()
        with patch.object(controller, "stop_speaking") as stop:
            self.assertTrue(controller._handle_speech_echo("Luma"))
            stop.assert_called_once()
        self.assertEqual(controller.events.get_nowait(), ("interrupted", ""))
        self.assertEqual(controller.events.get_nowait(), ("wake", ""))


    def test_recent_tts_echo_cannot_confirm_after_playback_ends(self):
        controller = VoiceController()
        controller._last_speech_end = time.monotonic()
        self.assertTrue(controller._handle_speech_echo("confirmar ação"))
        self.assertTrue(controller.events.empty())
        self.assertTrue(controller._handle_speech_echo("Luma"))
        self.assertEqual(controller.events.get_nowait(), ("wake", ""))


    def test_echo_cooldown_is_inactive_before_first_tts_playback(self):
        controller = VoiceController()
        self.assertFalse(controller._handle_speech_echo("confirmar ação"))


class VoiceFollowupWindowTests(unittest.TestCase):
    def test_followup_window_is_bounded_and_expires(self):
        controller = VoiceController()
        controller._running.set()
        with patch("ia_suprema.voice.time.monotonic", return_value=100.0):
            self.assertTrue(controller.open_followup_window(12))
            self.assertEqual(controller._followup_remaining(), 12.0)
        with patch("ia_suprema.voice.time.monotonic", return_value=111.0):
            self.assertEqual(controller._followup_remaining(), 1.0)
        with patch("ia_suprema.voice.time.monotonic", return_value=113.0):
            self.assertEqual(controller._followup_remaining(), 0.0)

    def test_confirmation_pending_closes_followup(self):
        controller = VoiceController()
        controller._running.set()
        with patch("ia_suprema.voice.time.monotonic", return_value=100.0):
            controller.open_followup_window(20)
            controller.set_confirmation_pending(True)
            self.assertEqual(controller._followup_remaining(), 0.0)

    def test_followup_end_phrase_returns_to_wake_word_mode(self):
        self.assertEqual(
            parse_voice_utterance("encerrar conversa", waiting_for_command=True),
            ("end_followup", ""),
        )
        self.assertEqual(parse_voice_utterance("Luma, encerrar conversa"), ("end_followup", ""))
        self.assertEqual(
            parse_voice_utterance("continuar o que estávamos fazendo", waiting_for_command=True),
            ("command", "continuar o que estávamos fazendo"),
        )



    def test_followup_opens_only_after_completed_espeak_playback(self):
        class FakeStdin:
            def write(self, _data):
                pass
            def close(self):
                pass

        class FakeProcess:
            def __init__(self, returncode):
                self.stdin = FakeStdin()
                self.returncode = returncode
            def poll(self):
                return self.returncode
            def wait(self, timeout=None):
                return self.returncode

        controller = VoiceController()
        controller._running.set()
        successful = FakeProcess(0)
        controller._speech_process = successful
        with patch("ia_suprema.voice.time.monotonic", return_value=100.0):
            controller._feed_speech(successful, "Tudo certo.", open_followup=True)
        self.assertGreater(controller._followup_remaining(now=100.0), 0.0)

        controller.close_followup_window()
        failed = FakeProcess(1)
        controller._speech_process = failed
        with patch("ia_suprema.voice.time.monotonic", return_value=200.0):
            controller._feed_speech(failed, "Falha.", open_followup=True)
        self.assertEqual(controller._followup_remaining(now=200.0), 0.0)

if __name__ == "__main__":
    unittest.main()
