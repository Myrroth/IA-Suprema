import tempfile
import unittest
from pathlib import Path
from ia_suprema.config import Settings
from ia_suprema.tools import SafetyError, ToolExecutor

class ToolSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.tools = ToolExecutor(Settings(approved_roots=[str(self.root)]))

    def tearDown(self):
        self.temp.cleanup()

    def test_path_inside_root(self):
        self.assertEqual(self.tools.resolve_path("note.txt"), self.root / "note.txt")

    def test_outside_path_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.resolve_path("/etc/passwd")

    def test_missing_file_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.resolve_path("missing.txt", must_exist=True)

    def test_create_never_overwrites(self):
        target = self.root / "note.txt"
        target.write_text("original", encoding="utf-8")
        with self.assertRaises(SafetyError):
            self.tools.execute("create_file", {"path": str(target), "content": "new"})
        self.assertEqual(target.read_text(encoding="utf-8"), "original")

    def test_unlisted_tool_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.execute("run_shell", {"command": "echo nope"})

    def test_safe_command_allowlist(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("run_safe_command", {"command": "rm", "path": str(self.root)})

    def test_extra_arguments_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("open_terminal", {"path": str(self.root), "shell": "bash"})

    def test_relative_path_requires_single_root(self):
        other = tempfile.TemporaryDirectory()
        try:
            tools = ToolExecutor(Settings(approved_roots=[str(self.root), str(Path(other.name))]))
            with self.assertRaises(SafetyError):
                tools.resolve_path("note.txt")
        finally:
            other.cleanup()

if __name__ == "__main__":
    unittest.main()
