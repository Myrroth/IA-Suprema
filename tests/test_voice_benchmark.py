import tempfile
import unittest
import wave
from pathlib import Path

from scripts.voice_benchmark import (
    COMMAND_CASES, NEGATIVE_WAKE_CASES, RECORDING_CASES, TTS_TEXT,
    WAKE_CASES, edit_distance, evaluate_asr, normalize_for_score,
    recording_inventory, require_complete_recordings, score_transcript,
)


class VoiceBenchmarkCompletenessTests(unittest.TestCase):
    def _write_valid_wav(self, path: Path) -> None:
        with wave.open(str(path), "wb") as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(bytes(320))

    def test_reference_manifest_contains_exactly_31_recordings(self):
        self.assertEqual(len(COMMAND_CASES), 19)
        self.assertEqual(len(WAKE_CASES), 6)
        self.assertEqual(len(NEGATIVE_WAKE_CASES), 6)
        self.assertEqual(len(RECORDING_CASES), 31)

    def test_inventory_reports_29_of_31_and_names_the_two_missing_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for case_id, _ in RECORDING_CASES[:-2]:
                self._write_valid_wav(directory / f"{case_id}.wav")

            inventory = recording_inventory(directory)

        self.assertEqual(inventory["required"], 31)
        self.assertEqual(inventory["valid"], 29)
        self.assertEqual(
            inventory["missing"],
            [f"{case_id}.wav" for case_id, _ in RECORDING_CASES[-2:]],
        )
        self.assertEqual(inventory["invalid"], [])

    def test_invalid_existing_reference_is_not_counted_as_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for case_id, _ in RECORDING_CASES:
                (directory / f"{case_id}.wav").write_bytes(b"not a wav")
            inventory = recording_inventory(directory)

        self.assertEqual(inventory["valid"], 0)
        self.assertEqual(len(inventory["invalid"]), 31)
        self.assertEqual(inventory["missing"], [])

    def test_evaluation_fails_closed_and_lists_missing_recordings(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for case_id, _ in RECORDING_CASES[:-2]:
                self._write_valid_wav(directory / f"{case_id}.wav")

            with self.assertRaisesRegex(RuntimeError, "29/31"):
                require_complete_recordings(directory)

    def test_asr_evaluation_refuses_an_incomplete_set_before_running_models(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for case_id, _ in RECORDING_CASES[:-2]:
                self._write_valid_wav(directory / f"{case_id}.wav")

            with self.assertRaisesRegex(RuntimeError, "29/31"):
                evaluate_asr(directory, production_only=True)

    def test_complete_valid_reference_set_passes_preflight(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for case_id, _ in RECORDING_CASES:
                self._write_valid_wav(directory / f"{case_id}.wav")

            inventory = require_complete_recordings(directory)

        self.assertEqual(inventory["valid"], 31)
        self.assertEqual(inventory["missing"], [])
        self.assertEqual(inventory["invalid"], [])


class VoiceBenchmarkMetricTests(unittest.TestCase):
    def test_benchmark_uses_only_luma_as_a_positive_wake_word(self):
        phrases = [phrase.casefold() for _, phrase in WAKE_CASES]
        self.assertIn("luma", phrases)
        self.assertIn("ei luma", phrases)
        self.assertFalse(any("suprema" in phrase for phrase in phrases))
        negatives = [phrase.casefold() for _, phrase in NEGATIVE_WAKE_CASES]
        self.assertTrue(any("suprema" in phrase for phrase in negatives))
        self.assertIn("luma", TTS_TEXT.casefold())

    def test_benchmark_includes_luma_false_positive_controls(self):
        phrases = [phrase.casefold() for _, phrase in NEGATIVE_WAKE_CASES]
        self.assertTrue(any("a lua" in phrase for phrase in phrases))
        self.assertTrue(any("uma pergunta" in phrase for phrase in phrases))
        self.assertTrue(any("suprema" in phrase for phrase in phrases))

    def test_edit_distance(self):
        self.assertEqual(edit_distance(["abra", "o", "godot"], ["abra", "godot"]), 1)
        self.assertEqual(edit_distance("casa", "caso"), 1)

    def test_normalization_ignores_accents_and_punctuation(self):
        self.assertEqual(
            normalize_for_score("AÇÃO, memória RAM!"),
            "acao memoria ram",
        )

    def test_exact_transcription_has_zero_error(self):
        result = score_transcript("Abra o Godot.", "abra o Godot")
        self.assertEqual(result["wer"], 0.0)
        self.assertEqual(result["cer"], 0.0)
        self.assertTrue(result["exact_match"])

    def test_word_and_character_errors_are_measured(self):
        result = score_transcript("abra o navegador", "abra navegador")
        self.assertGreater(result["wer"], 0.0)
        self.assertGreater(result["cer"], 0.0)
        self.assertFalse(result["exact_match"])


if __name__ == "__main__":
    unittest.main()
