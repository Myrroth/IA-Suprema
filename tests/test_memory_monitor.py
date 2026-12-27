import tempfile
import unittest
from pathlib import Path

from ia_suprema.memory_monitor import read_memory_peak_bytes, read_memory_stats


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
            proc.write_text("0::/user.slice/ia-suprema.scope\\n", encoding="utf-8")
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


if __name__ == "__main__":
    unittest.main()
