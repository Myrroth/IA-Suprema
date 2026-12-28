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

    def test_new_app_session_does_not_reuse_old_conversation(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.add("user", "conversa antiga")
            second = ConversationMemory(database)
            self.assertEqual(second.recent(), [])
            second.add("user", "conversa nova")
            self.assertEqual(
                second.recent(),
                [{"role": "user", "content": "conversa nova"}],
            )
            self.assertEqual(
                first.recent(),
                [{"role": "user", "content": "conversa antiga"}],
            )

    def test_clear_only_removes_the_current_session(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.add("user", "histórico anterior")
            second = ConversationMemory(database)
            second.add("user", "histórico atual")
            second.clear()
            self.assertEqual(second.recent(), [])
            self.assertEqual(
                first.recent(),
                [{"role": "user", "content": "histórico anterior"}],
            )

    def test_clear_removes_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.add("user", "apagar")
            memory.clear()
            self.assertEqual(memory.recent(), [])

    def test_saved_facts_persist_across_instances(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.remember("Projeto principal", "Prodes-life fica em ~/Prodes-life")
            second = ConversationMemory(database)
            self.assertEqual(
                second.recall("PROJETO PRINCIPAL"),
                "Prodes-life fica em ~/Prodes-life",
            )

    def test_remember_updates_existing_key_case_insensitively(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.remember("Idioma", "Português")
            memory.remember("IDIOMA", "Português brasileiro")
            self.assertEqual(len(memory.facts()), 1)
            self.assertEqual(memory.recall("idioma"), "Português brasileiro")

    def test_forget_removes_only_the_selected_fact(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.remember("Projeto", "Jogo Godot")
            memory.remember("Voz", "Português")
            self.assertTrue(memory.forget("projeto"))
            self.assertFalse(memory.forget("projeto"))
            self.assertIsNone(memory.recall("projeto"))
            self.assertEqual(memory.recall("voz"), "Português")

    def test_clear_conversation_does_not_delete_durable_facts(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.add("user", "Olá")
            memory.remember("Preferência", "Respostas diretas")
            memory.clear()
            self.assertEqual(memory.recent(), [])
            self.assertEqual(memory.recall("preferência"), "Respostas diretas")

    def test_fact_key_and_value_limits_are_enforced(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            with self.assertRaises(ValueError):
                memory.remember(" ", "conteúdo")
            with self.assertRaises(ValueError):
                memory.remember("chave", "x" * 601)
            with self.assertRaises(ValueError):
                memory.remember("k" * 81, "conteúdo")

    def test_fact_context_respects_character_budget(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.remember("one", "a" * 20)
            memory.remember("two", "b" * 20)
            facts = memory.facts(limit=10, max_characters=25)
            self.assertLessEqual(sum(len(x["key"]) + len(x["value"]) for x in facts), 25)

    def test_invalid_role_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            with self.assertRaises(ValueError):
                memory.add("system", "não permitido")


if __name__ == "__main__":
    unittest.main()
