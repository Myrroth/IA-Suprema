import tempfile
import unittest
from pathlib import Path

from ia_suprema.memory import ConversationMemory


class ConversationMemoryTests(unittest.TestCase):
    def test_add_and_read_recent_messages(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.add("user", "oi")
            memory.add("assistant", "olá")
            self.assertEqual(
                memory.recent(2),
                [{"role": "user", "content": "oi"}, {"role": "assistant", "content": "olá"}],
            )

    def test_clear_removes_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.add("user", "apagar")
            memory.clear()
            self.assertEqual(memory.recent(), [])

    def test_invalid_role_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            with self.assertRaises(ValueError):
                memory.add("system", "não permitido")


if __name__ == "__main__":
    unittest.main()
