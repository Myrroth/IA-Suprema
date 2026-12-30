import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.config import Settings
from ia_suprema.web.luma import LumaWebService


class FakeManager:
    def __init__(self, workspace):
        self.workspace = Path(workspace)


class FakeBrain:
    def public_task(self, task_id):
        return {"id": task_id, "state": "completed"}


class LumaWebServiceTests(unittest.TestCase):
    def test_web_surface_uses_the_same_suprema_agent_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            with patch("ia_suprema.web.luma.DEFAULT_DB", db), \
                 patch("ia_suprema.web.luma.LocalModelRuntime") as runtime_cls, \
                 patch("ia_suprema.web.luma.SupremaAgent") as agent_cls:
                runtime = runtime_cls.return_value
                agent_cls.return_value.respond.return_value = {
                    "kind": "message", "text": "Sou a Luma."
                }
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                result = service.respond("Olá")
            runtime.start.assert_called_once()
            agent_cls.assert_called_once()
            self.assertEqual(result, {"kind": "message", "text": "Sou a Luma."})

    def test_luma_web_exposes_shared_history_and_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            with patch("ia_suprema.web.luma.DEFAULT_DB", db), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"):
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                service.memory.record_chat_message("user", "mensagem do desktop")
                other = type(service.memory)(db)
                other.record_chat_message("assistant", "resposta em outra interface")
                service.memory.add("user", "[RESULTADO DA FERRAMENTA: privado]")
                self.assertEqual(
                    [item["content"] for item in service.history()],
                    ["mensagem do desktop", "resposta em outra interface"],
                )
                service.memory.remember("projeto", "IA-Suprema")
                self.assertEqual(other.recall("projeto"), "IA-Suprema")

    def test_luma_exposes_delegated_task_reader(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("ia_suprema.web.luma.DEFAULT_DB", Path(tmp) / "memory.sqlite3"), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"):
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                task = service.tools.task_reader("0123456789ab")
                self.assertEqual(task["state"], "completed")



    def test_web_chat_persists_only_user_and_final_luma_messages(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            with patch("ia_suprema.web.luma.DEFAULT_DB", db), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"), \
                 patch("ia_suprema.web.luma.SupremaAgent") as agent_cls:
                agent_cls.return_value.respond.return_value = {
                    "kind": "message", "text": "Resposta final da Luma."
                }
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                service.respond("Pergunta do usuário.")
                self.assertEqual(service.history(), [
                    {"role": "user", "content": "Pergunta do usuário."},
                    {"role": "assistant", "content": "Resposta final da Luma."},
                ])


    def test_companion_refreshes_persistent_permissions_from_shared_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            initial = Settings(desktop_access_enabled=False)
            updated = Settings(
                desktop_access_enabled=True,
                desktop_control_autonomous=True,
                agent_delegation_autonomous=True,
            )
            with patch("ia_suprema.web.luma.DEFAULT_DB", Path(tmp) / "memory.sqlite3"), \
                 patch("ia_suprema.web.luma.Settings.load", side_effect=[initial, updated]), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"):
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                service.agent = type("AgentStub", (), {})()
                service.agent.tools = type("ToolsStub", (), {})()
                service._refresh_settings()

            self.assertTrue(service.settings.desktop_access_enabled)
            self.assertTrue(service.settings.desktop_control_autonomous)
            self.assertTrue(service.settings.agent_delegation_autonomous)
            self.assertIs(service.tools.settings, updated)
            self.assertIs(service.agent.tools.settings, updated)

if __name__ == "__main__":
    unittest.main()
