import tempfile
import unittest
from pathlib import Path

from ia_suprema.memory_diagnostics import analyze_memory_usage, format_bytes


class MemoryDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.proc = Path(self.temp.name)
        (self.proc / "meminfo").write_text(
            "MemTotal:       8192000 kB\n"
            "MemFree:        1024000 kB\n"
            "MemAvailable:   4096000 kB\n"
            "Cached:         2048000 kB\n"
            "SReclaimable:    512000 kB\n"
            "Shmem:            128000 kB\n"
            "SwapTotal:            0 kB\n"
            "SwapFree:             0 kB\n",
            encoding="ascii",
        )
        self._process(
            "101",
            "Name:\tpython\nVmRSS:\t1048576 kB\nVmSwap:\t1024 kB\n",
            b"/usr/bin/python\0/home/me/secret-script.py\0--token=not-displayed\0",
        )
        self._process(
            "202",
            "Name:\tfirefox\nVmRSS:\t512000 kB\nVmSwap:\t0 kB\n",
            b"/usr/lib/firefox/firefox\0",
        )
        self._process(
            "303",
            "Name:\tshort-lived\nVmRSS:\t0 kB\nVmSwap:\t0 kB\n",
            b"/usr/bin/short-lived\0",
        )

    def tearDown(self):
        self.temp.cleanup()

    def _process(self, pid, status, cmdline):
        folder = self.proc / pid
        folder.mkdir()
        (folder / "status").write_text(status, encoding="ascii")
        (folder / "cmdline").write_bytes(cmdline)

    def test_report_separates_ram_cache_swap_and_top_processes(self):
        report = analyze_memory_usage(self.proc, top_n=10)
        self.assertIn("RAM física total: 7.8 GiB", report)
        self.assertIn("Em uso estimado: 3.9 GiB", report)
        self.assertIn("Disponível para novos programas: 3.9 GiB", report)
        self.assertIn("Cache recuperável:", report)
        self.assertIn("Swap: 0.0 B usados", report)
        self.assertIn("python (secret-script.py)", report)
        self.assertIn("firefox", report)
        self.assertNotIn("not-displayed", report)
        self.assertNotIn("short-lived", report)

    def test_report_limits_number_of_processes(self):
        report = analyze_memory_usage(self.proc, top_n=1)
        self.assertIn("python (secret-script.py)", report)
        self.assertNotIn("firefox", report)

    def test_format_bytes_uses_binary_units(self):
        self.assertEqual(format_bytes(1024**2), "1.0 MiB")


if __name__ == "__main__":
    unittest.main()
