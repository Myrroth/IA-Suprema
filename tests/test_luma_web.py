import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ia_suprema.config import Settings
from ia_suprema.tools import SafetyError
from ia_suprema.web.luma import LumaWebService
from ia_suprema.web.server import (
    LumaChatPayload, MissionArtifactCreatePayload, MissionStartRequestCreatePayload,
    KnowledgeMemoryPayload, _decode_luma_image, create_app,
)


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


    def test_mobile_action_is_visible_to_terminal_with_a_unique_action_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            action = {
                "kind": "action",
                "tool": "open_application",
                "arguments": {"app": "brave"},
                "reason": "Abrir navegador",
            }
            with patch("ia_suprema.web.luma.DEFAULT_DB", Path(tmp) / "memory.sqlite3"), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"), \
                 patch("ia_suprema.web.luma.SupremaAgent") as agent_cls:
                agent_cls.return_value.respond.return_value = action
                agent_cls.return_value._pending_action = action
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                result = service.respond("Abra o navegador.")
                pending = service.pending_action()

            self.assertEqual(result["kind"], "action")
            self.assertEqual(pending["tool"], "open_application")
            self.assertNotIn("arguments", result)
            self.assertNotIn("action_id", result)
            self.assertEqual(len(pending["action_id"]), 32)

    def test_terminal_must_approve_the_exact_pending_action_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("ia_suprema.web.luma.DEFAULT_DB", Path(tmp) / "memory.sqlite3"), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"):
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                pending = {
                    "kind": "action", "tool": "open_application",
                    "arguments": {"app": "brave"},
                }
                agent = SimpleNamespace(
                    _pending_action=pending,
                    tools=SimpleNamespace(settings=None),
                    is_autonomous_action=Mock(return_value=False),
                    cancel_chain=Mock(),
                )
                def execute_pending(action):
                    agent._pending_action = None
                    return {"next": {"kind": "message", "text": "Navegador aberto."}}
                agent.execute_approved = Mock(side_effect=execute_pending)
                service.agent = agent
                service._pending_action_id = "c" * 32

                with self.assertRaisesRegex(SafetyError, "ação pendente mudou"):
                    service.resolve_pending_action(True, "d" * 32)
                agent.execute_approved.assert_not_called()

                result = service.resolve_pending_action(True, "c" * 32)
                self.assertEqual(result["kind"], "message")
                agent.execute_approved.assert_called_once_with(pending)
                self.assertIsNone(service.pending_action())

    def test_terminal_can_reject_mobile_action_without_phone_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch("ia_suprema.web.luma.DEFAULT_DB", Path(tmp) / "memory.sqlite3"), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"):
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                agent = SimpleNamespace(
                    _pending_action={"kind": "action", "tool": "open_application", "arguments": {}},
                    tools=SimpleNamespace(settings=None),
                )
                agent.cancel_chain = Mock(side_effect=lambda: setattr(agent, "_pending_action", None))
                service.agent = agent
                service._pending_action_id = "e" * 32
                result = service.resolve_pending_action(False, "e" * 32)
                self.assertEqual(result["kind"], "message")
                self.assertIn("recusada", result["text"].casefold())
                agent.cancel_chain.assert_called_once()
                self.assertIsNone(service.pending_action())


    def test_phone_image_is_passed_to_multimodal_agent_without_persisting_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            image = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQ=="
            with patch("ia_suprema.web.luma.DEFAULT_DB", db), \
                 patch("ia_suprema.web.luma.LocalModelRuntime"), \
                 patch("ia_suprema.web.luma.SupremaAgent") as agent_cls:
                agent_cls.return_value.respond.return_value = {
                    "kind": "message", "text": "Imagem recebida."
                }
                service = LumaWebService(FakeManager(tmp), FakeBrain())
                service.respond(
                    "",
                    image_data_url=image,
                    image_name="foto-do-celular.jpg",
                )
                agent_cls.return_value.respond.assert_called_once_with(
                    "",
                    image_data_url=image,
                    image_name="foto-do-celular.jpg",
                )
                history = service.history()
                self.assertIn("foto-do-celular.jpg", history[0]["content"])
                self.assertNotIn("base64", history[0]["content"])
                self.assertEqual(history[1]["content"], "Imagem recebida.")

    def test_mobile_image_decoder_accepts_validated_raster_images_and_sanitizes_name(self):
        import base64
        raw = b"\xff\xd8\xff" + b"image-bytes"
        payload = LumaChatPayload(
            message="O que aparece?",
            image_base64=base64.b64encode(raw).decode("ascii"),
            image_mime="image/jpeg",
            image_name="../../foto.jpg",
        )
        data_url, name = _decode_luma_image(payload)
        self.assertEqual(name, "foto.jpg")
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))

    def test_mobile_image_decoder_rejects_mismatched_or_untrusted_formats(self):
        import base64
        payload = LumaChatPayload(
            message="Veja",
            image_base64=base64.b64encode(b"not-an-image").decode("ascii"),
            image_mime="image/png",
            image_name="arquivo.png",
        )
        with self.assertRaises(Exception):
            _decode_luma_image(payload)
        payload.image_mime = "image/svg+xml"
        with self.assertRaises(Exception):
            _decode_luma_image(payload)



    def test_mobile_mission_start_payload_is_bounded(self):
        payload = MissionStartRequestCreatePayload(goal="Criar um organizador de estudos")
        self.assertEqual(payload.goal, "Criar um organizador de estudos")
        # Whitespace-only text passes the structural schema but is rejected
        # by the persistent store after normalization.
        whitespace = MissionStartRequestCreatePayload(goal=" ")
        self.assertEqual(whitespace.goal, " ")
        with self.assertRaises(Exception):
            MissionStartRequestCreatePayload(goal="x" * 4001)

    def test_mobile_mission_start_and_internal_status_routes_are_registered_separately(self):
        from unittest.mock import MagicMock
        with patch("ia_suprema.web.server.ensure_internal_token", return_value="internal-token"), \
             patch("ia_suprema.web.server.BrainService", return_value=MagicMock()), \
             patch("ia_suprema.web.luma.LumaWebService", return_value=MagicMock()):
            app = create_app(manager=FakeManager("."), mobile_store=MagicMock())

        routes = {
            (route.path, frozenset(getattr(route, "methods", set()) or set()))
            for route in app.routes
        }
        self.assertIn(
            ("/api/brain/memory", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/brain/memory", frozenset({"POST"})), routes
        )
        self.assertIn(
            ("/api/brain/memory", frozenset({"DELETE"})), routes
        )
        self.assertIn(
            ("/api/brain/memory/{key}", frozenset({"DELETE"})), routes
        )
        self.assertIn(
            ("/api/luma/knowledge", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/luma/knowledge", frozenset({"POST"})), routes
        )
        self.assertIn(
            ("/api/luma/knowledge", frozenset({"DELETE"})), routes
        )
        self.assertIn(
            ("/api/luma/knowledge/{record_id}/revisions", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/brain/mission-start-requests", frozenset({"POST"})), routes
        )
        self.assertIn(
            ("/api/brain/mission-start-requests", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/internal/luma/mission-start-requests/pending", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/internal/luma/mission-start-requests/by-id/{request_id}", frozenset({"GET"})),
            routes,
        )
        self.assertIn(
            ("/api/internal/luma/mission-start-requests/{request_id}", frozenset({"PATCH"})),
            routes,
        )


    def test_mobile_task_report_omits_private_worktree_paths_and_bounds_evidence(self):
        from ia_suprema.web.server import _safe_public_task_report
        task = {
            "id": "a" * 12,
            "agent_id": "codex",
            "requested_agent": "auto",
            "state": "completed",
            "diff_check": "passed",
            "result": "resultado verificável",
            "error": "",
            "workspace": "/home/private/IA-Suprema",
            "worktree": "/home/private/IA-Suprema/.suprema-worktrees/secret",
            "diff": "diff --git a/app.py b/app.py",
            "events": [
                {
                    "kind": "completed",
                    "payload": {"verification_passed": True, "authorization": "secret-token"},
                    "created_at": "now",
                },
            ],
        }
        report = _safe_public_task_report(task)
        self.assertEqual(report["task_id"], "a" * 12)
        self.assertEqual(report["diff_check"], "passed")
        self.assertTrue(report["has_patch"])
        self.assertNotIn("workspace", report)
        self.assertNotIn("worktree", report)
        self.assertNotIn("/home/private", json.dumps(report))
        self.assertNotIn("secret-token", json.dumps(report))

    def test_task_evidence_and_patch_download_routes_are_registered(self):
        from unittest.mock import MagicMock
        with patch("ia_suprema.web.server.ensure_internal_token", return_value="internal-token"), \
             patch("ia_suprema.web.server.BrainService", return_value=MagicMock()), \
             patch("ia_suprema.web.luma.LumaWebService", return_value=MagicMock()):
            app = create_app(manager=FakeManager("."), mobile_store=MagicMock())
        routes = {
            (route.path, frozenset(getattr(route, "methods", set()) or set()))
            for route in app.routes
        }
        self.assertIn(
            ("/api/brain/tasks/{task_id}/report", frozenset({"GET"})), routes
        )
        self.assertIn(
            ("/api/brain/tasks/{task_id}/patch", frozenset({"GET"})), routes
        )


    def test_mission_artifact_payload_enforces_bounded_text_fields(self):
        payload = MissionArtifactCreatePayload(
            step_id="a" * 12 + "-01",
            name="verification.json",
            media_type="application/json",
            content='{"ok":true}',
        )
        self.assertEqual(payload.name, "verification.json")
        with self.assertRaises(Exception):
            MissionArtifactCreatePayload(
                step_id="a" * 12 + "-01",
                name="too-large.json",
                media_type="application/json",
                content="x" * 8193,
            )

    def test_internal_mission_artifact_routes_are_registered(self):
        from unittest.mock import MagicMock
        with patch("ia_suprema.web.server.ensure_internal_token", return_value="internal-token"), \
             patch("ia_suprema.web.server.BrainService", return_value=MagicMock()), \
             patch("ia_suprema.web.luma.LumaWebService", return_value=MagicMock()):
            app = create_app(manager=FakeManager("."), mobile_store=MagicMock())
        routes = {
            (route.path, frozenset(getattr(route, "methods", set()) or set()))
            for route in app.routes
        }
        self.assertIn(
            ("/api/internal/luma/missions/{mission_id}/artifacts", frozenset({"POST"})),
            routes,
        )
        self.assertIn(
            ("/api/internal/luma/missions/{mission_id}/artifacts", frozenset({"GET"})),
            routes,
        )



    def test_knowledge_memory_payload_enforces_field_limits(self):
        payload = KnowledgeMemoryPayload(
            kind="decision", title="Memória compartilhada",
            content="A Luma usa o mesmo SQLite.", project="IA-Suprema",
        )
        self.assertEqual(payload.kind, "decision")
        self.assertEqual(payload.project, "IA-Suprema")
        with self.assertRaises(Exception):
            KnowledgeMemoryPayload(
                kind="decision", title="x" * 121, content="conteúdo",
            )
        with self.assertRaises(Exception):
            KnowledgeMemoryPayload(
                kind="decision", title="válido", content="x" * 4001,
            )

class MobileMemoryUiTests(unittest.TestCase):
    def test_mobile_memory_panel_uses_shared_memory_api_and_safe_dom_text(self):
        path = Path(__file__).resolve().parents[1] / "ia_suprema" / "web" / "static" / "mobile.html"
        source = path.read_text(encoding="utf-8")
        self.assertIn('id="memoryPanel"', source)
        self.assertIn('id="memoryForm"', source)
        self.assertIn('"/api/brain/memory"', source)
        self.assertIn('method:"DELETE"', source)
        self.assertIn('"/api/brain/memory?key="+encodeURIComponent(String(item.key))', source)
        self.assertIn("window.confirm(", source)
        self.assertIn("sharedMemories=Array.isArray(data.memories)", source)
        self.assertIn("value.textContent=item.value", source)
        self.assertNotIn(".innerHTML", source)


    def test_mobile_structured_memory_uses_authenticated_revision_api_and_safe_text(self):
        path = Path(__file__).resolve().parents[1] / "ia_suprema" / "web" / "static" / "mobile.html"
        source = path.read_text(encoding="utf-8")
        self.assertIn('id="knowledgePanel"', source)
        self.assertIn('id="refreshKnowledge"', source)
        self.assertIn('id="knowledgeForm"', source)
        self.assertIn('api("/api/luma/knowledge?limit=50")', source)
        self.assertIn('api("/api/luma/knowledge",{method:"POST"', source)
        self.assertIn('"/revisions"', source)
        self.assertIn('data.truncated?"Mostrando as 50 revisões mais recentes.', source)
        self.assertIn("const unchanged=wasEditing&&previous", source)
        self.assertIn('api("/api/luma/knowledge?"+query.toString(),{method:"DELETE"})', source)
        self.assertIn("window.confirm(", source)
        self.assertIn("historyBox.textContent=", source)
        self.assertNotIn(".innerHTML", source)


    def test_evolution_benchmark_routes_are_registered_and_authenticated(self):
        from unittest.mock import MagicMock
        from ia_suprema.web.server import EvolutionBenchmarkRunner
        with (
            patch("ia_suprema.web.server.ensure_internal_token", return_value="internal-token"),
            patch("ia_suprema.web.server.BrainService", return_value=MagicMock()),
            patch("ia_suprema.web.server.EvolutionStore", return_value=MagicMock()),
            patch("ia_suprema.web.server.EvolutionBenchmarkRunner", return_value=MagicMock(spec=EvolutionBenchmarkRunner)),
            patch("ia_suprema.web.luma.LumaWebService", return_value=MagicMock()),
        ):
            app = create_app(manager=FakeManager("."), mobile_store=MagicMock())
        routes = {
            (route.path, frozenset(getattr(route, "methods", set()) or set()))
            for route in app.routes
        }
        self.assertIn(
            ("/api/evolution/cycles/{cycle_number}/run", frozenset({"POST"})),
            routes,
        )
        self.assertIn(
            ("/api/evolution/runs", frozenset({"GET"})),
            routes,
        )
        self.assertIn(
            ("/api/evolution/runs/{run_id}", frozenset({"GET"})),
            routes,
        )
        self.assertIn(
            ("/api/evolution/runs/{run_id}/report", frozenset({"GET"})),
            routes,
        )
        self.assertIn(
            ("/api/evolution/runs/{run_id}/baseline", frozenset({"POST"})),
            routes,
        )


if __name__ == "__main__":
    unittest.main()
