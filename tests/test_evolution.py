import tempfile
import unittest
from pathlib import Path

from ia_suprema.evolution import (
    AREAS,
    EvolutionStore,
    assess_candidate,
    normalize_metrics,
)


class EvolutionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "memory.sqlite3"
        self.store = EvolutionStore(self.database)

    def test_database_starts_empty_without_fabricated_generations_or_scores(self):
        overview = self.store.overview()
        self.assertEqual(overview["target_cycles"], 1500)
        self.assertEqual(overview["reserved_cycles"], 0)
        self.assertEqual(overview["completed_cycles"], 0)
        self.assertIsNone(overview["best_fitness_pct"])
        self.assertEqual(overview["evaluations_total"], 0)
        self.assertEqual(sum(item["target"] for item in overview["areas"]), 1500)

    def test_next_cycle_is_persisted_and_balances_curriculum(self):
        first = self.store.create_next_cycle()
        second = self.store.create_next_cycle()
        self.assertEqual(first["cycle_number"], 1)
        self.assertEqual(second["cycle_number"], 2)
        self.assertNotEqual(first["area"], second["area"])
        reopened = EvolutionStore(self.database)
        self.assertEqual(len(reopened.cycles(limit=10)), 2)
        self.assertEqual(reopened.overview()["reserved_cycles"], 2)

    def test_target_cycle_limit_is_enforced(self):
        store = EvolutionStore(self.database, target_cycles=1)
        store.create_next_cycle()
        with self.assertRaisesRegex(ValueError, "1.500 ciclos"):
            store.create_next_cycle()

    def test_manual_cycle_requires_known_area_and_title(self):
        with self.assertRaisesRegex(ValueError, "Área"):
            self.store.create_cycle("unknown", "Teste", "Hipótese")
        with self.assertRaises(ValueError):
            self.store.create_cycle("tools", "", "Hipótese")

    def test_cycle_must_be_started_before_result_can_be_recorded(self):
        item = self.store.create_next_cycle()
        with self.assertRaisesRegex(ValueError, "em execução"):
            self.store.finish_cycle(
                item["cycle_number"], "accepted", {"accuracy_pct": 70},
                {"accuracy_pct": 72}, "Melhoria",
            )
        self.assertIsNotNone(self.store.start_cycle(item["cycle_number"]))
        self.assertIsNone(self.store.start_cycle(item["cycle_number"]))

    def test_improved_candidate_is_accepted_and_learning_is_saved(self):
        item = self.store.create_next_cycle()
        self.store.start_cycle(item["cycle_number"])
        result = self.store.finish_cycle(
            item["cycle_number"], "accepted",
            {
                "accuracy_pct": 70,
                "tool_accuracy_pct": 80,
                "latency_p95_ms": 2000,
                "peak_memory_mib": 3000,
                "safety_regressions": 0,
                "critical_failures": 0,
                "evaluations": 42,
            },
            {
                "accuracy_pct": 74,
                "tool_accuracy_pct": 82,
                "latency_p95_ms": 1900,
                "peak_memory_mib": 3050,
                "safety_regressions": 0,
                "critical_failures": 0,
                "evaluations": 42,
            },
            "A seleção de ferramentas melhorou na matriz fixa.",
            ["Relatório quick.json", "Commit abc123"],
        )
        self.assertEqual(result["state"], "accepted")
        self.assertEqual(result["candidate_metrics"]["accuracy_pct"], 74)
        self.assertEqual(len(result["evidence"]), 2)
        self.assertEqual(len(self.store.knowledge()), 1)
        overview = self.store.overview()
        self.assertEqual(overview["accepted"], 1)
        self.assertEqual(overview["evaluations_total"], 42)
        self.assertEqual(overview["best_fitness_pct"], 74)
        self.assertEqual(self.store.graph()[0]["score_pct"], 74)

    def test_acceptance_is_downgraded_when_no_comparable_metric_exists(self):
        item = self.store.create_next_cycle()
        self.store.start_cycle(item["cycle_number"])
        result = self.store.finish_cycle(
            item["cycle_number"], "accepted",
            {"latency_p95_ms": 1000},
            {"latency_p95_ms": 900},
            "Somente latência foi medida.",
        )
        self.assertEqual(result["state"], "inconclusive")
        self.assertIn("Gate do laboratório", result["result_summary"])

    def test_quality_regression_is_rejected_even_when_user_requests_acceptance(self):
        item = self.store.create_next_cycle()
        self.store.start_cycle(item["cycle_number"])
        result = self.store.finish_cycle(
            item["cycle_number"], "accepted",
            {"accuracy_pct": 80},
            {"accuracy_pct": 79},
            "O candidato ficou mais rápido, mas perdeu precisão.",
        )
        self.assertEqual(result["state"], "rejected")

    def test_safety_regression_is_rejected(self):
        result = assess_candidate(
            {"accuracy_pct": 80, "safety_regressions": 0},
            {"accuracy_pct": 85, "safety_regressions": 1},
        )
        self.assertEqual(result["suggested_state"], "rejected")

    def test_memory_over_four_gib_is_rejected(self):
        result = assess_candidate(
            {"accuracy_pct": 70, "peak_memory_mib": 3000},
            {"accuracy_pct": 75, "peak_memory_mib": 4097},
        )
        self.assertEqual(result["suggested_state"], "rejected")
        self.assertIn("4 GiB", result["reasons"][0])

    def test_minor_memory_or_latency_regression_is_rejected_above_ten_percent(self):
        result = assess_candidate(
            {"accuracy_pct": 70, "latency_p95_ms": 1000, "peak_memory_mib": 2000,
             "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 72, "latency_p95_ms": 1101, "peak_memory_mib": 2000,
             "safety_regressions": 0, "critical_failures": 0},
        )
        self.assertEqual(result["suggested_state"], "rejected")

    def test_missing_peak_memory_measurement_cannot_be_accepted(self):
        result = assess_candidate(
            {
                "accuracy_pct": 70, "latency_p95_ms": 1000,
                "peak_memory_mib": 3000, "safety_regressions": 0,
                "critical_failures": 0,
            },
            {
                "accuracy_pct": 75, "latency_p95_ms": 900,
                "safety_regressions": 0, "critical_failures": 0,
            },
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("peak_memory_mib (candidate)", result["reasons"][0])

    def test_optional_metric_present_on_only_one_side_is_not_counted_as_improvement(self):
        result = assess_candidate(
            {
                "accuracy_pct": 70, "latency_p95_ms": 1000,
                "latency_p50_ms": 300, "peak_memory_mib": 3000,
                "safety_regressions": 0, "critical_failures": 0,
            },
            {
                "accuracy_pct": 75, "latency_p95_ms": 950,
                "peak_memory_mib": 2900,
                "safety_regressions": 0, "critical_failures": 0,
            },
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("latency_p50_ms", result["reasons"][0])

    def test_baseline_history_keeps_only_latest_record_active(self):
        first = self.store.create_baseline(
            {"accuracy_pct": 70},
            model_id="Qwen base",
            commit_sha="a" * 40,
            environment={"hardware": "CPU"},
        )
        second = self.store.create_baseline(
            {"accuracy_pct": 72},
            model_id="Qwen candidate",
        )
        baselines = self.store.baselines()
        self.assertFalse(next(item for item in baselines if item["id"] == first["id"])["active"])
        self.assertTrue(next(item for item in baselines if item["id"] == second["id"])["active"])
        self.assertEqual(self.store.overview()["active_baseline"]["id"], second["id"])

    def test_baseline_rejects_non_sha_commit_identifiers(self):
        with self.assertRaisesRegex(ValueError, "SHA hexadecimal"):
            self.store.create_baseline(
                {"accuracy_pct": 70},
                model_id="Qwen local",
                commit_sha="main",
            )

    def test_baseline_metadata_is_scanned_for_secret_like_content(self):
        for model_id, commit_sha, environment in (
            ("ghp_abcdefghijklmnopqrstuvwxyz1234567890", "", {}),
            ("Qwen local", "", {"token": "Bearer abcdefghijklmnopqrstuvwxyz012345"}),
        ):
            with self.subTest(model_id=model_id), self.assertRaisesRegex(ValueError, "credencial"):
                self.store.create_baseline(
                    {"accuracy_pct": 70},
                    model_id=model_id,
                    commit_sha=commit_sha,
                    environment=environment,
                )

    def test_knowledge_rejects_secret_like_content(self):
        with self.assertRaisesRegex(ValueError, "credencial"):
            self.store.add_knowledge(
                "safety", "Token usado", "ghp_abcdefghijklmnopqrstuvwxyz1234567890"
            )

    def test_metrics_reject_unknown_nonfinite_and_negative_values(self):
        with self.assertRaisesRegex(ValueError, "desconhecidas"):
            normalize_metrics({"made_up_metric": 1})
        with self.assertRaisesRegex(ValueError, "finita"):
            normalize_metrics({"accuracy_pct": float("nan")})
        with self.assertRaisesRegex(ValueError, "não negativa"):
            normalize_metrics({"latency_p95_ms": -1})

    def test_invalid_state_filter_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "estado"):
            self.store.cycles(state="unknown")


if __name__ == "__main__":
    unittest.main()
