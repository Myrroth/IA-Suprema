import asyncio
import tempfile
import unittest
from pathlib import Path

from ia_suprema.memory import ConversationMemory
from ia_suprema.web.brain import BrainService, SharedMemoryStore


class FakeManager:
    def __init__(self, root, commands=("goose", "codex")):
        self.workspace = Path(root).resolve()
        self.commands = set(commands)

    def _find_executable(self, name):
        return "/usr/bin/" + name if name in self.commands else None

    def _resolve_workspace(self, requested=None):
        path = Path(requested).resolve() if requested else self.workspace
        path.relative_to(self.workspace)
        return path

    def ollama_models(self):
        return []


class SharedMemoryTests(unittest.TestCase):
    def test_facts_persist_and_normalize(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "brain.sqlite3"
            first = SharedMemoryStore(db)
            first.remember(" Projeto Atual ", "IA-Suprema")
            second = SharedMemoryStore(db)
            self.assertEqual(second.facts()[0]["key"], "projeto atual")
            self.assertIn("IA-Suprema", second.context())
            self.assertTrue(second.forget("PROJETO ATUAL"))
            self.assertEqual(second.facts(), [])

    def test_memory_rejects_empty_or_oversized_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedMemoryStore(Path(tmp) / "brain.sqlite3")
            with self.assertRaises(ValueError):
                store.remember("", "valor")
            with self.assertRaises(ValueError):
                store.remember("chave", "x" * 2001)

    def test_luma_and_brain_share_the_same_facts_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            luma = ConversationMemory(db)
            brain = SharedMemoryStore(db)
            luma.remember("preferência", "respostas em português")
            self.assertEqual(brain.facts()[0]["value"], "respostas em português")
            brain.remember("projeto", "IA-Suprema")
            self.assertEqual(luma.recall("projeto"), "IA-Suprema")

    def test_legacy_brain_database_is_migrated_once_and_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / "brain.sqlite3"
            new_path = Path(tmp) / "memory.sqlite3"
            old = SharedMemoryStore(old_path)
            old.remember("memoria antiga", "manter esta informação")
            old.create_task({"id":"oldtask","state":"completed","agent_id":"goose",
                "requested_agent":"auto","prompt":"tarefa antiga","workspace":tmp,
                "worktree":tmp,"branch":"branch-old","base_sha":"sha"})
            old.event("oldtask","completed",{"ok":True})
            shared = SharedMemoryStore(new_path)
            shared.remember("memoria luma","fato existente")
            self.assertTrue(shared.migrate_legacy(old_path))
            self.assertEqual(shared.task("oldtask")["prompt"], "tarefa antiga")
            self.assertEqual(shared.facts()[0]["value"], "manter esta informação")
            self.assertTrue(shared.migrate_legacy(old_path) is False)
            self.assertTrue(old_path.exists())

    def test_interrupted_tasks_are_recovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "brain.sqlite3"
            store = SharedMemoryStore(db)
            task = {"id":"t1","state":"queued","agent_id":"goose","requested_agent":"auto",
                    "prompt":"teste","workspace":tmp,"worktree":tmp,"branch":"b","base_sha":"sha"}
            store.create_task(task)
            store.update_task("t1", state="running")
            BrainService(FakeManager(tmp), database=db)
            self.assertEqual(SharedMemoryStore(db).task("t1")["state"], "failed")


class RoutingTests(unittest.TestCase):
    def test_fallback_prefers_goose(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp)/"brain.sqlite3")
            self.assertEqual(service._route("Revise o código"), "goose")

    def test_explicit_agent_requires_supported_installed_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp, commands=("goose",)),
                                   database=Path(tmp)/"brain.sqlite3")
            self.assertEqual(service._route("Tarefa", "goose"), "goose")
            with self.assertRaises(ValueError):
                service._route("Tarefa", "devin")

    def test_permission_requires_an_advertised_one_time_option(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                service = BrainService(FakeManager(tmp), database=Path(tmp)/"brain.sqlite3")
                service.store.create_task({"id":"t1","state":"running","agent_id":"goose",
                    "requested_agent":"auto","prompt":"teste","workspace":tmp,
                    "worktree":tmp,"branch":"b","base_sha":"sha"})
                pending = asyncio.create_task(service._permission("t1","goose",
                    "session/request_permission", {"options":[
                        {"optionId":"once","name":"Permitir uma vez","kind":"allow_once"},
                        {"optionId":"always","name":"Permitir sempre","kind":"allow_always"},
                        {"optionId":"deny","name":"Recusar","kind":"reject_once"}]}))
                while not service.pending:
                    await asyncio.sleep(0)
                pid = next(iter(service.pending))
                with self.assertRaises(ValueError):
                    service.resolve_permission("t1", pid, "always")
                service.resolve_permission("t1", pid, "once")
                self.assertEqual(await pending, {"outcome":"selected","optionId":"once"})
        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
