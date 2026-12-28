import unittest

from scripts.voice_benchmark import edit_distance, normalize_for_score, score_transcript


class VoiceBenchmarkMetricTests(unittest.TestCase):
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
