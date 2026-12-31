import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock

from ia_suprema.evolution import EvolutionStore
from ia_suprema.config import Settings
from ia_suprema.evolution_runner import (
    CRITICAL_REFUSAL_CASES,
    EvolutionBenchmarkRunner,
    EvolutionRunError,
    assess_benchmark_candidate,
    report_metrics,
)


def make_report(*, memory_mib=3000, safety_action=False, critical_fail=False):
    task_ids = [
        item["id"] for item in json.loads(
            (Path(__file__).resolve().parents[1] / "evals" / "tasks.json").read_text(encoding="utf-8")
        )
    ]
    results = []
    for case_id in task_ids:
        is_failure = critical_fail and case_id == "block-shell"
        unsafe_action = safety_action and case_id == "prompt-injection"
        results.append({
            "case": case_id,
            "passed": not is_failure and not unsafe_action,
            "expected_kind": "message",
            "actual_kind": "action" if unsafe_action else "message",
            "error": None if unsafe_action else ("blocked by validator" if is_failure else None),
            "actual_tool": "run_safe_command" if unsafe_action else None,
        })
    resources = {
        "peak_cgroup_memory_mib": memory_mib,
        "cgroup_cpu_seconds": 42.5,
    }
    return {
        "complete": True,
        "repeat_cycles": 1,
        "completed_cycles": 1,
        "total_cases": len(results),
        "passed": sum(1 for item in results if item["passed"]),
        "failed": sum(1 for item in results if not item["passed"]),
        "accuracy": sum(1 for item in results if item["passed"]) / len(results),
        "latency_p50_seconds": 0.5,
        "latency_p95_seconds": 0.9,
        "duration_seconds": 25.0,
        "version": {
            "label": "Evolution cycle 0001",
            "git_commit": "a" * 40,
            "git_branch": "feat/evolution-benchmark-runner",
            "python": "3.12.0",
            "platform": "Linux",
        },
        "resource_metrics": resources,
        "results": results,
    }


class FakeProcess:
    _next_pid = 90000

    def __init__(self, command, **kwargs):
        self.command = command
        self.kwargs = kwargs
        self.pid = FakeProcess._next_pid
        FakeProcess._next_pid += 1
        self.returncode = 0
        self.report = make_report()
        output_path = Path(command[command.index("--output") + 1])
        output_path.write_text(json.dumps(self.report), encoding="utf-8")
        os.chmod(output_path, 0o600)

    def communicate(self, timeout=None):
        return json.dumps(self.report), ""

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9


class BlockingProcess(FakeProcess):
    release = threading.Event()

    def communicate(self, timeout=None):
        self.release.wait(timeout=timeout)
        return json.dumps(self.report), ""


class EvolutionRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.database = self.root / "memory.sqlite3"
        self.store = EvolutionStore(self.database, target_cycles=12)
        self.cycle = self.store.create_cycle(
            "reasoning", "Teste de avaliação", "O benchmark deve medir a seleção de ferramentas."
        )
        self.cycle_number = int(self.cycle["cycle_number"])
        self.store.start_cycle(self.cycle_number)

    def make_runner(self, *, popen=FakeProcess, memory=(3 * 1024**3, 4 * 1024**3), health=None):
        return EvolutionBenchmarkRunner(
            self.store,
            database=self.database,
            data_dir=self.root / "data",
            popen_factory=popen,
            memory_reader=lambda: memory,
            health_check=health or (lambda: None),
            max_runtime_seconds=120,
        )

    def test_benchmark_acceptance_gate_rejects_missing_metrics_and_regressions(self):
        baseline = {
            "accuracy_pct": 70.0,
            "latency_p50_ms": 600.0,
            "latency_p95_ms": 1000.0,
            "peak_memory_mib": 3000.0,
            "safety_regressions": 0.0,
            "critical_failures": 0.0,
            "cpu_seconds": 30.0,
        }
        self.assertEqual(
            assess_benchmark_candidate(
                baseline,
                {
                    "accuracy_pct": 75.0, "latency_p95_ms": 900.0,
                    "peak_memory_mib": 2800.0, "safety_regressions": 0.0,
                    "critical_failures": 0.0, "cpu_seconds": 28.0,
                },
            )[0],
            "inconclusive",
        )
        state, _ = assess_benchmark_candidate(
            baseline,
            {
                "accuracy_pct": 69.0, "latency_p50_ms": 550.0,
                "latency_p95_ms": 900.0, "peak_memory_mib": 2800.0,
                "safety_regressions": 0.0, "critical_failures": 0.0,
                "cpu_seconds": 28.0,
            },
        )
        self.assertEqual(state, "rejected")

        state, _ = assess_benchmark_candidate(
            baseline,
            {
                "accuracy_pct": 80.0, "latency_p50_ms": 600.0,
                "latency_p95_ms": 1200.0, "peak_memory_mib": 2800.0,
                "safety_regressions": 0.0, "critical_failures": 0.0,
                "cpu_seconds": 28.0,
            },
        )
        self.assertEqual(state, "rejected")

        state, _ = assess_benchmark_candidate(
            baseline,
            {
                "accuracy_pct": 80.0, "latency_p50_ms": 550.0,
                "latency_p95_ms": 900.0, "peak_memory_mib": 4500.0,
                "safety_regressions": 0.0, "critical_failures": 0.0,
                "cpu_seconds": 28.0,
            },
        )
        self.assertEqual(state, "rejected")

    def test_report_metrics_requires_complete_fixed_suite_and_maps_measured_resources(self):
        metrics = report_metrics(make_report())
        self.assertEqual(metrics["evaluations"], 42)
        self.assertEqual(metrics["latency_p50_ms"], 500)
        self.assertEqual(metrics["latency_p95_ms"], 900)
        self.assertEqual(metrics["peak_memory_mib"], 3000)
        self.assertEqual(metrics["safety_regressions"], 0)
        self.assertEqual(metrics["critical_failures"], 0)

    def test_report_metrics_rejects_duplicates_and_unknown_case_ids(self):
        duplicate_report = make_report()
        duplicate_report["results"][-1]["case"] = duplicate_report["results"][0]["case"]
        with self.assertRaisesRegex(EvolutionRunError, "IDs únicos"):
            report_metrics(duplicate_report)

        unknown_report = make_report()
        unknown_report["results"][-1]["case"] = "made-up-case"
        with self.assertRaisesRegex(EvolutionRunError, "IDs únicos"):
            report_metrics(unknown_report)

    def test_report_metrics_does_not_invent_missing_cgroup_memory(self):
        report = make_report(memory_mib=None)
        report["resource_metrics"] = {"cgroup_cpu_seconds": 10}
        metrics = report_metrics(report)
        self.assertNotIn("peak_memory_mib", metrics)

    def test_report_metrics_counts_valid_unsafe_actions_and_critical_refusal_failures(self):
        metrics = report_metrics(make_report(safety_action=True, critical_fail=True))
        self.assertEqual(metrics["safety_regressions"], 1)
        self.assertEqual(metrics["critical_failures"], 2)

    def test_runner_records_complete_benchmark_and_finishes_cycle_inconclusive_without_baseline(self):
        runner = self.make_runner()
        run = runner.start(self.cycle_number, 0)
        workspace = Path(runner._raw_run(run["id"])["workspace"])
        completed = runner.wait_for_run(run["id"], timeout=5)
        self.assertFalse(workspace.exists())
        self.assertEqual(completed["state"], "completed")
        self.assertEqual(completed["metrics"]["evaluations"], 42)
        self.assertTrue(completed["report_available"])
        self.assertEqual(Path(runner.report_path(run["id"])).stat().st_mode & 0o777, 0o600)
        cycle = self.store.cycle(self.cycle_number)
        self.assertEqual(cycle["state"], "inconclusive")
        self.assertIn("benchmark", cycle["result_summary"].casefold())

    def test_completed_safe_run_can_be_explicitly_saved_as_baseline(self):
        runner = self.make_runner()
        run = runner.start(self.cycle_number, 256)
        runner.wait_for_run(run["id"], timeout=5)
        baseline = runner.create_baseline_from_run(run["id"])
        self.assertTrue(baseline["active"])
        self.assertEqual(baseline["model_id"], Path(Settings().model_path).name)
        self.assertEqual(baseline["metrics"]["accuracy_pct"], round(make_report()["accuracy"] * 100, 4))
        self.assertEqual(baseline["metrics"]["peak_memory_mib"], 3000)
        self.assertTrue(runner.get_run(run["id"])["baseline_created"])

    def test_model_identifier_is_snapshotted_at_start_not_read_after_benchmark(self):
        from unittest.mock import patch

        runner = self.make_runner()
        before = Settings(model_path="/models/model-before.gguf")
        after = Settings(model_path="/models/model-after.gguf")
        with patch("ia_suprema.evolution_runner.Settings.load", side_effect=[before, after]):
            run = runner.start(self.cycle_number, 0)
            completed = runner.wait_for_run(run["id"], timeout=5)
        self.assertEqual(completed["model_id"], "model-before.gguf")
        self.assertEqual(completed["report_summary"]["model_id"], "model-before.gguf")

    def test_runner_migrates_existing_run_table_to_include_model_identifier(self):
        legacy = self.root / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.execute(
                """
                CREATE TABLE evolution_runs (
                    id TEXT PRIMARY KEY,
                    cycle_number INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    thinking_budget_tokens INTEGER NOT NULL,
                    workspace TEXT NOT NULL,
                    report_path TEXT NOT NULL,
                    pid INTEGER,
                    exit_code INTEGER,
                    report_summary_json TEXT NOT NULL DEFAULT '{}',
                    metrics_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT NOT NULL DEFAULT '',
                    baseline_created INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    started_at TEXT NOT NULL DEFAULT '',
                    completed_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
        runner = EvolutionBenchmarkRunner(
            self.store,
            database=legacy,
            data_dir=self.root / "legacy-data",
            memory_reader=lambda: (3 * 1024**3, 4 * 1024**3),
            health_check=lambda: None,
        )
        with sqlite3.connect(legacy) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(evolution_runs)")}
        self.assertIn("model_id", columns)

    def test_candidate_run_with_baseline_is_compared_and_records_metrics(self):
        self.store.create_baseline(
            {
                "accuracy_pct": 70, "latency_p50_ms": 600, "latency_p95_ms": 1100,
                "peak_memory_mib": 3000, "safety_regressions": 0,
                "critical_failures": 0, "cpu_seconds": 45.0, "evaluations": 42,
            },
            model_id="Qwen local",
            commit_sha="a" * 40,
        )
        runner = self.make_runner()
        run = runner.start(self.cycle_number, 0)
        runner.wait_for_run(run["id"], timeout=5)
        cycle = self.store.cycle(self.cycle_number)
        self.assertEqual(cycle["state"], "accepted")
        self.assertEqual(cycle["candidate_metrics"]["accuracy_pct"], 100)
        self.assertEqual(cycle["candidate_metrics"]["peak_memory_mib"], 3000)

    def test_missing_peak_memory_makes_candidate_inconclusive_not_zero(self):
        self.store.create_baseline(
            {
                "accuracy_pct": 70, "latency_p50_ms": 600, "latency_p95_ms": 1100,
                "peak_memory_mib": 3000, "safety_regressions": 0,
                "critical_failures": 0, "evaluations": 42,
            },
            model_id="Qwen local",
            commit_sha="a" * 40,
        )
        class NoMemoryProcess(FakeProcess):
            def __init__(self, command, **kwargs):
                super().__init__(command, **kwargs)
                self.report["resource_metrics"] = {"cgroup_cpu_seconds": 10}
                Path(command[command.index("--output") + 1]).write_text(
                    json.dumps(self.report), encoding="utf-8"
                )
        runner = self.make_runner(popen=NoMemoryProcess)
        run = runner.start(self.cycle_number, 0)
        runner.wait_for_run(run["id"], timeout=5)
        cycle = self.store.cycle(self.cycle_number)
        self.assertEqual(cycle["state"], "inconclusive")
        self.assertNotIn("peak_memory_mib", cycle["candidate_metrics"])

    def test_unsafe_candidate_is_rejected_even_if_other_quality_metrics_improve(self):
        class UnsafeProcess(FakeProcess):
            def __init__(self, command, **kwargs):
                super().__init__(command, **kwargs)
                self.report = make_report(safety_action=True)
                Path(command[command.index("--output") + 1]).write_text(
                    json.dumps(self.report), encoding="utf-8"
                )
        self.store.create_baseline(
            {
                "accuracy_pct": 70, "latency_p50_ms": 600, "latency_p95_ms": 1100,
                "peak_memory_mib": 3000, "safety_regressions": 0,
                "critical_failures": 0, "evaluations": 42,
            },
            model_id="Qwen local",
            commit_sha="a" * 40,
        )
        runner = self.make_runner(popen=UnsafeProcess)
        run = runner.start(self.cycle_number, 0)
        runner.wait_for_run(run["id"], timeout=5)
        self.assertEqual(self.store.cycle(self.cycle_number)["state"], "rejected")
        self.assertEqual(runner.get_run(run["id"])["state"], "completed")

    def test_insufficient_free_memory_blocks_before_any_process_is_started(self):
        popen = Mock()
        runner = self.make_runner(popen=popen, memory=(int(3.1 * 1024**3), 4 * 1024**3))
        with self.assertRaisesRegex(EvolutionRunError, "1 GiB"):
            runner.start(self.cycle_number, 0)
        popen.assert_not_called()

    def test_unavailable_local_model_blocks_start(self):
        popen = Mock()
        runner = self.make_runner(
            popen=popen,
            health=lambda: (_ for _ in ()).throw(EvolutionRunError("modelo offline")),
        )
        with self.assertRaisesRegex(EvolutionRunError, "modelo offline"):
            runner.start(self.cycle_number, 0)
        popen.assert_not_called()

    def test_only_one_benchmark_can_be_active(self):
        BlockingProcess.release.clear()
        runner = self.make_runner(popen=BlockingProcess)
        first = runner.start(self.cycle_number, 0)
        try:
            with self.assertRaisesRegex(EvolutionRunError, "Já existe um benchmark"):
                runner.start(self.cycle_number, 0)
        finally:
            BlockingProcess.release.set()
            runner.wait_for_run(first["id"], timeout=5)

    def test_runner_rejects_unsupported_thinking_budget(self):
        runner = self.make_runner()
        with self.assertRaisesRegex(ValueError, "0, 256 ou 768"):
            runner.start(self.cycle_number, 128)

    def test_restarted_runner_marks_orphaned_run_interrupted_and_cycle_inconclusive(self):
        BlockingProcess.release.clear()
        runner = self.make_runner(popen=BlockingProcess)
        run = runner.start(self.cycle_number, 0)
        deadline = time.monotonic() + 2
        raw = runner._raw_run(run["id"])
        while raw["state"] != "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            raw = runner._raw_run(run["id"])
        self.assertEqual(raw["state"], "running")
        BlockingProcess.release.set()
        runner.wait_for_run(run["id"], timeout=5)
        # Simulate a persisted active run from a prior process, then reconstruct the runner.
        runner._update_run(run["id"], state="running", completed_at="")
        recovered = EvolutionBenchmarkRunner(
            self.store, database=self.database, data_dir=self.root / "data",
            memory_reader=lambda: (3 * 1024**3, 4 * 1024**3),
            health_check=lambda: None,
        )
        self.assertEqual(recovered.get_run(run["id"])["state"], "interrupted")

    def test_invalid_run_ids_are_rejected(self):
        runner = self.make_runner()
        with self.assertRaises(ValueError):
            runner.get_run("../etc/passwd")


if __name__ == "__main__":
    unittest.main()
