import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from ia_suprema.cde import (
    CDEResearchRouter, CDEStore, GeminiResearchProvider,
    OllamaResearchProvider, ProviderResult, ProviderUnavailable,
    create_checkpoint,
)


class CDEStoreTests(unittest.TestCase):
    def test_checkpoint_round_trip_and_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CDEStore(Path(tmp) / "cde.sqlite3")
            mid = store.save_checkpoint("objetivo", {"step": "1"},
                                        mission_id="012345abcdef", state="waiting_for_quota")
            self.assertEqual(store.load_checkpoint(mid)["checkpoint"]["step"], "1")
            store.save_checkpoint("objetivo", {"step": "2"}, mission_id=mid)
            self.assertEqual(store.load_checkpoint(mid)["checkpoint"]["step"], "2")

    def test_checkpoint_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CDEStore(Path(tmp) / "cde.sqlite3")
            with self.assertRaises(ValueError):
                store.save_checkpoint("", {})
            with self.assertRaises(ValueError):
                store.save_checkpoint("goal", {}, mission_id="../unsafe")
            with self.assertRaises(ValueError):
                store.save_checkpoint("goal", {"large": "x" * 100_000})

    def test_usage_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CDEStore(Path(tmp) / "cde.sqlite3")
            store.record_usage("ollama", "local", 100, 10, 5)
            store.record_usage("ollama", "local", 300, 20, 10)
            row = store.usage_summary("ollama")[0]
            self.assertEqual(row["attempts"], 2)
            self.assertEqual(row["successes"], 2)
            self.assertEqual(row["average_ms"], 200)


class ProviderTests(unittest.TestCase):
    def test_gemini_requires_key(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": ""}, clear=False):
            provider = GeminiResearchProvider(api_key="test-key")
            self.assertFalse(provider.available())
            with self.assertRaises(ProviderUnavailable):
                provider.generate("pesquise")
        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key",
                                       "LUMA_GEMINI_FREE_TIER_CONFIRMED": "true"}, clear=False):
            self.assertTrue(GeminiResearchProvider().available())

    def test_ollama_only_allows_loopback(self):
        with self.assertRaisesRegex(ValueError, "loopback"):
            OllamaResearchProvider(base_url="http://example.com:11434")

    def test_free_first_falls_back_from_local_to_gemini(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Mock()
            local.available.return_value = True
            local.generate.side_effect = ProviderUnavailable("offline")
            local.model = "local"
            cloud = Mock()
            cloud.available.return_value = True
            cloud.generate.return_value = ProviderResult(
                "gemini", "gemini-2.5-flash", "resultado", 100, 10, 20)
            router = CDEResearchRouter(CDEStore(Path(tmp) / "db.sqlite3"), local, cloud)
            self.assertEqual(router.research("pesquise").provider, "gemini")
            local.generate.assert_called_once()
            cloud.generate.assert_called_once()

    def test_free_first_uses_local_when_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = Mock()
            local.available.return_value = True
            local.generate.return_value = ProviderResult("ollama", "local", "ok", 80, 4, 3)
            cloud = Mock()
            cloud.available.return_value = True
            router = CDEResearchRouter(CDEStore(Path(tmp) / "db.sqlite3"), local, cloud)
            self.assertEqual(router.research("pesquise").provider, "ollama")
            cloud.generate.assert_not_called()

    def test_no_provider_is_reported_as_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            local, cloud = Mock(), Mock()
            local.available.return_value = cloud.available.return_value = False
            router = CDEResearchRouter(CDEStore(Path(tmp) / "db.sqlite3"), local, cloud)
            with self.assertRaises(ProviderUnavailable):
                router.research("pesquise")


class CheckpointTests(unittest.TestCase):
    def test_checkpoint_builder_is_portable(self):
        value = create_checkpoint("goal", "step-2", "interrupted", agent="codex",
                                  completed_steps=["step-1"], pending_steps=["step-2"])
        self.assertEqual(value["agent"], "codex")
        self.assertIn("saved_at", value)
        self.assertNotIn("api_key", value)


if __name__ == "__main__":
    unittest.main()
