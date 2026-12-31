import tempfile
import unittest
from pathlib import Path

from ia_suprema.memory_monitor import (
    read_luma_cgroup_stats,
    read_luma_memory_stats,
    read_memory_peak_bytes,
    read_memory_stats,
)


class MemoryMonitorTests(unittest.TestCase):
    def test_reads_current_usage_and_limit_from_v2_cgroup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            group = root / "user.slice" / "app.slice" / "suprema.scope"
            group.mkdir(parents=True)
            (group / "memory.current").write_text("123456", encoding="ascii")
            (group / "memory.max").write_text(str(4 * 1024**3), encoding="ascii")
            proc = root / "cgroup"
            proc.write_text("0::/user.slice/app.slice/suprema.scope\n", encoding="utf-8")
            self.assertEqual(
                read_memory_stats(proc_cgroup=proc, cgroup_root=root),
                (123456, 4 * 1024**3),
            )

    def test_reads_cgroup_peak_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            group = root / "user.slice" / "ia-suprema.scope"
            group.mkdir(parents=True)
            (group / "memory.peak").write_text("987654", encoding="ascii")
            proc = root / "cgroup"
            proc.write_text("0::/user.slice/ia-suprema.scope\n", encoding="utf-8")
            self.assertEqual(
                read_memory_peak_bytes(proc_cgroup=proc, cgroup_root=root),
                987654,
            )

    def test_rejects_unlimited_or_unavailable_cgroup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            group = root / "suprema.scope"
            group.mkdir()
            (group / "memory.current").write_text("100", encoding="ascii")
            (group / "memory.max").write_text("max", encoding="ascii")
            proc = root / "cgroup"
            proc.write_text("0::/suprema.scope\n", encoding="utf-8")
            self.assertIsNone(read_memory_stats(proc_cgroup=proc, cgroup_root=root))
            self.assertIsNone(read_memory_stats(proc_cgroup=root / "missing", cgroup_root=root))

    def test_rejects_cgroup_path_escape(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "cgroup"
            root.mkdir()
            proc = Path(folder) / "proc-cgroup"
            proc.write_text("0::/../../outside\n", encoding="utf-8")
            self.assertIsNone(read_memory_stats(proc_cgroup=proc, cgroup_root=root))


class AggregateLumaCgroupTests(unittest.TestCase):
    @staticmethod
    def _write_group(root: Path, path: str, current: int, limit: int, cpu_usec: int = 0):
        group = root / path.lstrip("/")
        group.mkdir(parents=True, exist_ok=True)
        (group / "memory.current").write_text(str(current), encoding="ascii")
        (group / "memory.max").write_text(str(limit), encoding="ascii")
        (group / "cpu.stat").write_text(
            f"usage_usec {cpu_usec}\nuser_usec {cpu_usec // 2}\nsystem_usec {cpu_usec // 2}\n",
            encoding="ascii",
        )
        return group

    @staticmethod
    def _write_process(proc_root: Path, pid: str, cgroup_path: str, command: bytes, comm: str):
        process = proc_root / pid
        process.mkdir(parents=True, exist_ok=True)
        (process / "cgroup").write_text(f"0::{cgroup_path}\n", encoding="utf-8")
        (process / "cmdline").write_bytes(command)
        (process / "comm").write_text(comm, encoding="utf-8")
        return process

    def test_current_and_model_in_same_cgroup_are_counted_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups, proc = root / "cgroupfs", root / "proc"
            cgroups.mkdir()
            proc.mkdir()
            self._write_group(cgroups, "/user.slice/luma.service", 900_000_000, 4 * 1024**3, 2_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self._write_process(
                proc, "101", "/user.slice/luma.service",
                b"/usr/bin/llama-server\x00--port\x0012345\x00", "llama-server",
            )
            result = read_luma_cgroup_stats(proc, cgroups)
            self.assertEqual(result["memory_bytes"], 900_000_000)
            self.assertEqual(result["cgroup_count"], 1)
            self.assertEqual(result["cpu_seconds"], 2.0)
            self.assertEqual(
                read_luma_memory_stats(proc, cgroups),
                (900_000_000, 4 * 1024**3),
            )

    def test_parent_and_child_cgroups_are_not_double_counted(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups, proc = root / "cgroupfs", root / "proc"
            cgroups.mkdir()
            proc.mkdir()
            self._write_group(cgroups, "/user.slice/luma.service", 1_800_000_000, 4 * 1024**3, 4_000_000)
            # The child exists, but the parent already accounts for its descendants.
            self._write_group(cgroups, "/user.slice/luma.service/model.slice", 1_200_000_000, 3 * 1024**3, 3_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self._write_process(
                proc, "102", "/user.slice/luma.service/model.slice",
                b"llama-server\x00--model\x00model.gguf\x00", "llama-server",
            )
            result = read_luma_cgroup_stats(proc, cgroups)
            self.assertEqual(result["memory_bytes"], 1_800_000_000)
            self.assertEqual(result["cgroup_count"], 1)
            self.assertEqual(result["cpu_seconds"], 4.0)

    def test_sibling_web_and_inference_cgroups_are_aggregated(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups, proc = root / "cgroupfs", root / "proc"
            cgroups.mkdir()
            proc.mkdir()
            self._write_group(cgroups, "/user.slice/luma-web.service", 500 * 1024**2, 2 * 1024**3, 1_000_000)
            self._write_group(cgroups, "/user.slice/llama.service", 1500 * 1024**2, 3 * 1024**3, 2_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma-web.service\n", encoding="utf-8"
            )
            self._write_process(
                proc, "103", "/user.slice/llama.service",
                b"/usr/bin/llama-server\x00--model\x00qwen.gguf\x00", "llama-server",
            )
            result = read_luma_cgroup_stats(proc, cgroups)
            expected_current = 2000 * 1024**2
            expected_free = 3 * 1024**3 - expected_current
            self.assertEqual(result["memory_bytes"], expected_current)
            self.assertEqual(result["memory_limit_bytes"], expected_current + expected_free)
            self.assertEqual(result["cgroup_count"], 2)
            self.assertEqual(result["cpu_seconds"], 3.0)

    def test_unknown_or_unlimited_cgroups_are_not_reported_as_measured(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups, proc = root / "cgroupfs", root / "proc"
            cgroups.mkdir()
            proc.mkdir()
            self._write_group(cgroups, "/user.slice/luma.service", 100, 4 * 1024**3)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self.assertIsNone(read_luma_cgroup_stats(proc, cgroups))
            self._write_process(
                proc, "104", "/user.slice/luma.service",
                b"llama-server\x00", "llama-server",
            )
            (cgroups / "user.slice" / "luma.service" / "memory.max").write_text(
                "max", encoding="ascii"
            )
            self.assertIsNone(read_luma_cgroup_stats(proc, cgroups))

    def test_cgroup_escape_and_invalid_application_budget_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cgroups, proc = root / "cgroupfs", root / "proc"
            cgroups.mkdir()
            proc.mkdir()
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/../../outside\n", encoding="utf-8"
            )
            self._write_process(
                proc, "105", "/../../outside",
                b"llama-server\x00", "llama-server",
            )
            self.assertIsNone(read_luma_cgroup_stats(proc, cgroups))
            with self.assertRaises(ValueError):
                read_luma_cgroup_stats(proc, cgroups, app_memory_budget_bytes=True)


class AggregateLumaCgroupTests(unittest.TestCase):
    @staticmethod
    def _group(root: Path, relative: str, current: int, limit: int, cpu_usec: int):
        group = root / relative.lstrip("/")
        group.mkdir(parents=True, exist_ok=True)
        (group / "memory.current").write_text(str(current), encoding="ascii")
        (group / "memory.max").write_text(str(limit), encoding="ascii")
        (group / "cpu.stat").write_text(f"usage_usec {cpu_usec}\n", encoding="ascii")

    @staticmethod
    def _proc_entry(root: Path, pid: str, relative: str, command: bytes):
        process = root / pid
        process.mkdir(parents=True, exist_ok=True)
        (process / "cgroup").write_text(f"0::{relative}\n", encoding="utf-8")
        (process / "cmdline").write_bytes(command)
        (process / "comm").write_text("llama-server", encoding="utf-8")

    def test_aggregates_current_evaluator_and_model_when_they_share_a_cgroup(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, cgroups = root / "proc", root / "cgroupfs"
            proc.mkdir()
            cgroups.mkdir()
            self._group(cgroups, "/user.slice/luma.service", 900_000_000, 4 * 1024**3, 2_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self._proc_entry(
                proc, "101", "/user.slice/luma.service",
                b"/usr/bin/llama-server\x00--port\x0012345\x00",
            )
            stats = read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups)
            self.assertEqual(stats["memory_bytes"], 900_000_000)
            self.assertEqual(stats["cgroup_count"], 1)
            self.assertEqual(stats["cpu_seconds"], 2.0)
            self.assertEqual(
                read_luma_memory_stats(proc_root=proc, cgroup_root=cgroups),
                (900_000_000, 4 * 1024**3),
            )

    def test_parent_cgroup_includes_child_and_is_counted_only_once(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, cgroups = root / "proc", root / "cgroupfs"
            proc.mkdir()
            cgroups.mkdir()
            self._group(cgroups, "/user.slice/luma.service", 1_800_000_000, 4 * 1024**3, 4_000_000)
            self._group(cgroups, "/user.slice/luma.service/model.slice", 1_200_000_000, 3 * 1024**3, 3_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self._proc_entry(
                proc, "102", "/user.slice/luma.service/model.slice",
                b"llama-server\x00--model\x00model.gguf\x00",
            )
            stats = read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups)
            self.assertEqual(stats["memory_bytes"], 1_800_000_000)
            self.assertEqual(stats["cgroup_count"], 1)
            self.assertEqual(stats["cpu_seconds"], 4.0)

    def test_sibling_runner_and_inference_cgroups_are_aggregated_without_double_count(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, cgroups = root / "proc", root / "cgroupfs"
            proc.mkdir()
            cgroups.mkdir()
            self._group(cgroups, "/user.slice/luma-web.service", 500 * 1024**2, 2 * 1024**3, 1_000_000)
            self._group(cgroups, "/user.slice/llama.service", 1500 * 1024**2, 3 * 1024**3, 2_000_000)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma-web.service\n", encoding="utf-8"
            )
            self._proc_entry(
                proc, "103", "/user.slice/llama.service",
                b"/usr/bin/llama-server\x00--model\x00qwen.gguf\x00",
            )
            stats = read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups)
            current = 2000 * 1024**2
            self.assertEqual(stats["memory_bytes"], current)
            self.assertEqual(stats["memory_limit_bytes"], current + 1500 * 1024**2)
            self.assertEqual(stats["cgroup_count"], 2)
            self.assertEqual(stats["cpu_seconds"], 3.0)

    def test_missing_inference_process_or_unlimited_cgroup_is_not_reported_as_measured(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, cgroups = root / "proc", root / "cgroupfs"
            proc.mkdir()
            cgroups.mkdir()
            self._group(cgroups, "/user.slice/luma.service", 100, 4 * 1024**3, 0)
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/user.slice/luma.service\n", encoding="utf-8"
            )
            self.assertIsNone(read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups))
            self._proc_entry(
                proc, "104", "/user.slice/luma.service",
                b"llama-server\x00",
            )
            (cgroups / "user.slice" / "luma.service" / "memory.max").write_text(
                "max", encoding="ascii"
            )
            self.assertIsNone(read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups))

    def test_outside_cgroup_paths_and_invalid_budget_fail_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            proc, cgroups = root / "proc", root / "cgroupfs"
            proc.mkdir()
            cgroups.mkdir()
            (proc / "self").mkdir()
            (proc / "self" / "cgroup").write_text(
                "0::/../../outside\n", encoding="utf-8"
            )
            self._proc_entry(proc, "105", "/../../outside", b"llama-server\x00")
            self.assertIsNone(read_luma_cgroup_stats(proc_root=proc, cgroup_root=cgroups))
            with self.assertRaises(ValueError):
                read_luma_cgroup_stats(
                    proc_root=proc, cgroup_root=cgroups, app_memory_budget_bytes=True
                )


if __name__ == "__main__":
    unittest.main()
