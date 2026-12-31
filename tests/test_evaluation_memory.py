import unittest
from unittest.mock import patch

from scripts import evaluate


class EvaluatorMemoryBudgetTests(unittest.TestCase):
    def test_aggregate_memory_sample_is_reported_when_within_four_gib(self):
        with patch(
            "scripts.evaluate.read_luma_cgroup_stats",
            return_value={"memory_bytes": 3 * 1024**3, "cpu_seconds": 12.5},
        ):
            metrics = evaluate._read_cgroup_metrics()
        self.assertEqual(metrics["memory_bytes"], 3 * 1024**3)
        self.assertEqual(metrics["cpu_seconds"], 12.5)

    def test_evaluator_aborts_when_aggregate_memory_exceeds_four_gib(self):
        with patch(
            "scripts.evaluate.read_luma_cgroup_stats",
            return_value={"memory_bytes": 4 * 1024**3 + 1, "cpu_seconds": 12.5},
        ):
            with self.assertRaisesRegex(RuntimeError, "ultrapassou o teto de 4 GiB"):
                evaluate._read_cgroup_metrics()

    def test_missing_inference_cgroup_keeps_memory_unmeasured(self):
        with patch("scripts.evaluate.read_luma_cgroup_stats", return_value=None):
            self.assertEqual(evaluate._read_cgroup_metrics(), {})


if __name__ == "__main__":
    unittest.main()
