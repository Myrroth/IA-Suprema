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

    def test_new_app_session_shares_conversation_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.add("user", "conversa antiga")
            second = ConversationMemory(database)
            self.assertEqual(second.recent(), [{"role": "user", "content": "conversa antiga"}])
            second.add("user", "conversa nova")
            expected = [
                {"role": "user", "content": "conversa antiga"},
                {"role": "user", "content": "conversa nova"},
            ]
            self.assertEqual(second.recent(), expected)
            self.assertEqual(first.recent(), expected)

    def test_clear_removes_shared_history_for_all_surfaces(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.add("user", "histórico anterior")
            second = ConversationMemory(database)
            second.add("user", "histórico atual")
            second.clear()
            self.assertEqual(second.recent(), [])
            self.assertEqual(first.recent(), [])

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


    def test_visible_chat_is_shared_and_clear_archives_it(self):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "memory.sqlite3"
            first = ConversationMemory(database)
            first.record_chat_message("user", "Quero estudar Python")
            first.record_chat_message("assistant", "Vamos começar pelo básico.")
            second = ConversationMemory(database)
            self.assertEqual(len(second.chat_history()), 2)
            archived = second.clear_active()
            self.assertEqual(len(second.chat_history()), 0)
            self.assertEqual(first.chat_history(), [])
            self.assertIsNotNone(archived)
            self.assertEqual(len(second.archived_chat_history(archived["id"])), 2)
            self.assertEqual(second.conversations()[0]["id"], archived["id"])

    def test_compact_keeps_summary_for_future_context_and_preserves_facts(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Meu projeto usa Python.")
            memory.record_chat_message("assistant", "O projeto usa Python 3.11.")
            memory.add("user", "contexto técnico interno")
            memory.remember("projeto", "Luma")
            archived = memory.compact("O projeto Luma usa Python 3.11 e roda localmente.")
            self.assertEqual(memory.chat_history(), [])
            self.assertIn("Luma", memory.context_summary())
            self.assertIn("Luma", memory.context_messages()[0]["content"])
            self.assertEqual(memory.recall("projeto"), "Luma")
            self.assertEqual(len(memory.archived_chat_history(archived["id"])), 2)
            self.assertEqual(memory.recent(), [])

    def test_resume_restores_archived_transcript_without_deleting_archive(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Como funciona o Git?")
            memory.record_chat_message("assistant", "Git controla versões.")
            archived = memory.clear_active()
            restored = memory.resume_conversation(archived["id"])
            self.assertEqual(restored["id"], archived["id"])
            self.assertEqual(len(memory.chat_history()), 2)
            self.assertEqual(len(memory.archived_chat_history(archived["id"])), 2)

    def test_tool_metrics_report_success_rate_and_latency(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_tool_metric("inspect_self", 10, True)
            memory.record_tool_metric("inspect_self", 30, False)
            summary = memory.tool_metrics_summary()
            self.assertEqual(summary[0]["calls"], 2)
            self.assertEqual(summary[0]["failures"], 1)
            self.assertEqual(summary[0]["success_rate_percent"], 50.0)
            self.assertEqual(summary[0]["average_ms"], 20.0)
            self.assertEqual(summary[0]["p95_ms"], 30.0)

    def test_invalid_role_is_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            with self.assertRaises(ValueError):
                memory.add("system", "não permitido")



    def test_opaque_archive_titles_are_rebuilt_from_the_first_user_message(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Como configurar o terminal do Linux?")
            archived = memory.clear_active()
            with memory._connect() as connection:
                connection.execute(
                    "UPDATE archived_conversations SET title=? WHERE id=?",
                    (archived["id"], archived["id"]),
                )
            listed = memory.conversations()
            self.assertEqual(listed[0]["title"], "Como configurar o terminal do Linux?")
            self.assertNotEqual(listed[0]["title"], listed[0]["id"])

    def test_delete_conversation_removes_only_the_selected_archive_and_keeps_facts(self):
        with tempfile.TemporaryDirectory() as temporary:
            memory = ConversationMemory(Path(temporary) / "memory.sqlite3")
            memory.record_chat_message("user", "Conversa que será removida.")
            archived = memory.clear_active()
            memory.remember("preferência", "manter fatos duradouros")
            self.assertTrue(memory.delete_conversation(archived["id"]))
            self.assertFalse(memory.delete_conversation(archived["id"]))
            self.assertEqual(memory.conversations(), [])
            self.assertEqual(memory.archived_chat_history(archived["id"]), [])
            self.assertEqual(memory.recall("preferência"), "manter fatos duradouros")
            with self.assertRaises(ValueError):
                memory.delete_conversation("")

if __name__ == "__main__":
    unittest.main()
