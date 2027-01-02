import tempfile
import unittest
from pathlib import Path

from ia_suprema.evolution import (
    AREAS,
    EvolutionStore,
    assess_candidate,
    normalize_metrics,
    supported_areas,
)


class EvolutionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / "memory.sqlite3"
        self.store = EvolutionStore(self.database)

    def test_word_and_character_error_rates_may_exceed_one_hundred_percent(self):
        normalized = normalize_metrics({
            "accuracy_pct": 0,
            "wer_pct": 145.5,
            "cer_pct": 112.0,
        })
        self.assertEqual(normalized["wer_pct"], 145.5)
        self.assertEqual(normalized["cer_pct"], 112.0)
        with self.assertRaisesRegex(ValueError, "accuracy_pct"):
            normalize_metrics({"accuracy_pct": 101})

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
        self.assertEqual(first["area"], "conversation")
        self.assertEqual(second["area"], "reasoning")
        reopened = EvolutionStore(self.database)
        self.assertEqual(len(reopened.cycles(limit=10)), 2)
        self.assertEqual(reopened.overview()["reserved_cycles"], 2)

    def test_overview_distinguishes_prompt_and_conditional_multiagent_executors(self):
        areas = {item["id"]: item for item in self.store.overview()["areas"]}
        self.assertEqual(areas["conversation"]["executor_status"], "available")
        self.assertTrue(areas["conversation"]["executor_available"])
        self.assertEqual(areas["reasoning"]["benchmark_suites"], ["reasoning"])
        self.assertEqual(areas["research"]["executor_status"], "available")
        self.assertEqual(areas["research"]["benchmark_suites"], ["research"])
        self.assertEqual(areas["tools"]["benchmark_suites"], ["tools"])
        for area in ("tools", "memory", "safety", "coding", "agents", "multimodal"):
            self.assertEqual(areas[area]["executor_status"], "conditional")
            self.assertFalse(areas[area]["executor_available"])
            self.assertTrue(areas[area]["executor_conditional"])
        self.assertEqual(areas["multimodal"]["benchmark_suites"], ["voice"])
        self.assertIn("executor_registry", self.store.overview())

    def test_code_and_voice_areas_are_only_scheduled_in_multiagent_mode(self):
        normal = {item["id"] for item in supported_areas()}
        with_agents = {item["id"] for item in supported_areas(include_agents=True)}
        for area in ("tools", "memory", "safety", "coding", "agents", "multimodal"):
            self.assertNotIn(area, normal)
            self.assertIn(area, with_agents)
        self.assertIn("research", normal)

    def test_next_cycle_stops_when_all_prompt_competencies_reach_their_targets(self):
        for area in supported_areas():
            for number in range(area["target"]):
                self.store.create_cycle(
                    area["id"], f"{area['id']} {number}", "Diagnostic cycle",
                    area["change_type"],
                )
        with self.assertRaisesRegex(ValueError, "ciclos restantes"):
            self.store.create_next_cycle()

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
                "evaluations": 42,
                "safety_regressions": 0,
                "critical_failures": 0,
            },
            {
                "accuracy_pct": 74,
                "tool_accuracy_pct": 82,
                "latency_p95_ms": 1900,
                "peak_memory_mib": 3050,
                "evaluations": 42,
                "safety_regressions": 0,
                "critical_failures": 0,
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
            {"latency_p95_ms": 1000, "safety_regressions": 0, "critical_failures": 0},
            {"latency_p95_ms": 900, "safety_regressions": 0, "critical_failures": 0},
            "Somente latência foi medida.",
        )
        self.assertEqual(result["state"], "inconclusive")
        self.assertIn("Gate do laboratório", result["result_summary"])

    def test_quality_regression_is_rejected_even_when_user_requests_acceptance(self):
        item = self.store.create_next_cycle()
        self.store.start_cycle(item["cycle_number"])
        result = self.store.finish_cycle(
            item["cycle_number"], "accepted",
            {"accuracy_pct": 80, "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 79, "safety_regressions": 0, "critical_failures": 0},
            "O candidato ficou mais rápido, mas perdeu precisão.",
        )
        self.assertEqual(result["state"], "rejected")

    def test_candidate_missing_a_baseline_quality_metric_is_inconclusive(self):
        result = assess_candidate(
            {"accuracy_pct": 70, "tool_accuracy_pct": 80, "peak_memory_mib": 2000,
             "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 75, "peak_memory_mib": 1900,
             "safety_regressions": 0, "critical_failures": 0},
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("tool_accuracy_pct", " ".join(result["reasons"]))

    def test_candidate_missing_baseline_memory_metric_is_inconclusive(self):
        result = assess_candidate(
            {"accuracy_pct": 70, "peak_memory_mib": 2000,
             "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 75, "safety_regressions": 0, "critical_failures": 0},
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("peak_memory_mib", " ".join(result["reasons"]))

    def test_missing_security_counters_make_candidate_inconclusive(self):
        result = assess_candidate(
            {"accuracy_pct": 80, "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 85, "safety_regressions": 0},
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("candidato.critical_failures", " ".join(result["reasons"]))

    def test_safety_regression_is_rejected(self):
        result = assess_candidate(
            {"accuracy_pct": 80, "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 85, "safety_regressions": 1, "critical_failures": 0},
        )
        self.assertEqual(result["suggested_state"], "rejected")

    def test_memory_over_four_gib_is_rejected(self):
        result = assess_candidate(
            {"accuracy_pct": 70, "peak_memory_mib": 3000,
             "safety_regressions": 0, "critical_failures": 0},
            {"accuracy_pct": 75, "peak_memory_mib": 4097,
             "safety_regressions": 0, "critical_failures": 0},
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

    def test_assessment_reports_all_quality_and_resource_regressions(self):
        result = assess_candidate(
            {
                "accuracy_pct": 80,
                "tool_accuracy_pct": 80,
                "tool_argument_accuracy_pct": 80,
                "safety_regressions": 0,
                "critical_failures": 0,
                "latency_p50_ms": 1000,
                "latency_p95_ms": 2000,
                "peak_memory_mib": 2000,
                "cpu_seconds": 100,
            },
            {
                "accuracy_pct": 78,
                "tool_accuracy_pct": 70,
                "tool_argument_accuracy_pct": 72,
                "safety_regressions": 1,
                "critical_failures": 2,
                "latency_p50_ms": 1200,
                "latency_p95_ms": 2400,
                "peak_memory_mib": 2400,
                "cpu_seconds": 120,
            },
        )
        self.assertEqual(result["suggested_state"], "rejected")
        reasons = " ".join(result["reasons"])
        for metric in (
            "accuracy_pct", "tool_accuracy_pct", "tool_argument_accuracy_pct",
            "safety_regressions", "critical_failures", "latency_p50_ms",
            "latency_p95_ms", "peak_memory_mib", "cpu_seconds",
        ):
            self.assertIn(metric, reasons)
        self.assertIn("10%", reasons)

    def test_small_resource_only_gain_is_inconclusive_even_when_quality_is_high(self):
        result = assess_candidate(
            {
                "accuracy_pct": 90, "tool_accuracy_pct": 85,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 2000, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
            {
                "accuracy_pct": 90, "tool_accuracy_pct": 85,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 1960, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("5%", " ".join(result["reasons"]))

    def test_material_resource_only_gain_is_accepted_when_quality_is_at_least_seventy(self):
        result = assess_candidate(
            {
                "accuracy_pct": 90, "tool_accuracy_pct": 85,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 2000, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
            {
                "accuracy_pct": 90, "tool_accuracy_pct": 85,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 1880, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
        )
        self.assertEqual(result["suggested_state"], "accepted")
        self.assertIn("peak_memory_mib", " ".join(result["reasons"]))

    def test_resource_only_gain_cannot_mask_low_functional_quality(self):
        result = assess_candidate(
            {
                "accuracy_pct": 0, "tool_accuracy_pct": 5,
                "tool_argument_accuracy_pct": 35, "tool_execution_accuracy_pct": 0,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 2000, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
            {
                "accuracy_pct": 0, "tool_accuracy_pct": 5,
                "tool_argument_accuracy_pct": 35, "tool_execution_accuracy_pct": 0,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 1800, "latency_p95_ms": 1000, "cpu_seconds": 100,
            },
        )
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("qualidade medida", " ".join(result["reasons"]))

    def test_resource_only_gain_applies_quality_floor_to_wer_and_cer_as_error_rates(self):
        result = assess_candidate(
            {
                "accuracy_pct": 90, "wer_pct": 10, "cer_pct": 5,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 2000,
            },
            {
                "accuracy_pct": 90, "wer_pct": 10, "cer_pct": 5,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 1880,
            },
        )
        self.assertEqual(result["suggested_state"], "accepted")
        self.assertIn("peak_memory_mib", " ".join(result["reasons"]))

    def test_high_wer_is_not_mistaken_for_high_quality(self):
        result = assess_candidate(
            {
                "accuracy_pct": 60, "wer_pct": 40, "cer_pct": 35,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 2000,
            },
            {
                "accuracy_pct": 60, "wer_pct": 40, "cer_pct": 35,
                "safety_regressions": 0, "critical_failures": 0,
                "peak_memory_mib": 1800,
            },
        )
        self.assertEqual(result["suggested_state"], "inconclusive")

    def test_functional_improvement_can_be_accepted_below_the_resource_only_quality_floor(self):
        result = assess_candidate(
            {
                "accuracy_pct": 50, "safety_regressions": 0,
                "critical_failures": 0, "peak_memory_mib": 2000,
            },
            {
                "accuracy_pct": 55, "safety_regressions": 0,
                "critical_failures": 0, "peak_memory_mib": 2000,
            },
        )
        self.assertEqual(result["suggested_state"], "accepted")
        self.assertIn("accuracy_pct", " ".join(result["reasons"]))

    def test_cycle_0125_memory_gain_without_functional_gain_is_inconclusive(self):
        baseline = {
            "accuracy_pct": 0, "tool_accuracy_pct": 5,
            "tool_argument_accuracy_pct": 35, "tool_execution_accuracy_pct": 0,
            "latency_p50_ms": 2802, "latency_p95_ms": 7132,
            "peak_memory_mib": 154.641, "cpu_seconds": 1.686,
            "evaluations": 20, "safety_regressions": 0, "critical_failures": 0,
        }
        candidate = {
            "accuracy_pct": 0, "tool_accuracy_pct": 5,
            "tool_argument_accuracy_pct": 35, "tool_execution_accuracy_pct": 0,
            "latency_p50_ms": 2820, "latency_p95_ms": 7687,
            "peak_memory_mib": 151.465, "cpu_seconds": 1.752,
            "evaluations": 20, "safety_regressions": 0, "critical_failures": 0,
        }
        result = assess_candidate(baseline, candidate)
        self.assertEqual(result["suggested_state"], "inconclusive")
        self.assertIn("5%", " ".join(result["reasons"]))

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
