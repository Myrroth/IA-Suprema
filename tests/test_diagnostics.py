import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.diagnose import read_total_memory_bytes, check_python_module


class DiagnosticsTests(unittest.TestCase):
    def test_reads_memtotal_in_kibibytes(self):
        with tempfile.TemporaryDirectory() as folder:
            meminfo = Path(folder) / "meminfo"
            meminfo.write_text(
                "MemTotal:       8388608 kB\nMemFree:        1024 kB\n",
                encoding="ascii",
            )
            self.assertEqual(read_total_memory_bytes(meminfo), 8 * 1024**3)

    def test_memtotal_missing_returns_none(self):
        with tempfile.TemporaryDirectory() as folder:
            meminfo = Path(folder) / "meminfo"
            meminfo.write_text("MemFree: 1024 kB\n", encoding="ascii")
            self.assertIsNone(read_total_memory_bytes(meminfo))

    def test_module_availability_is_reported_without_importing_audio(self):
        with patch("scripts.diagnose.importlib.util.find_spec", return_value=None):
            available, detail = check_python_module("pyaudio")
        self.assertFalse(available)
        self.assertIn("pyaudio", detail)

    def test_check_model_rejects_missing_path(self):
        from scripts.diagnose import check_model
        with tempfile.TemporaryDirectory() as folder:
            status, detail = check_model(Path(folder) / "missing.gguf")
        self.assertEqual(status, "missing")
        self.assertIn("download_model.py", detail)


if __name__ == "__main__":
    unittest.main()
