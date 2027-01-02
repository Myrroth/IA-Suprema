import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from pydantic import ValidationError

from ia_suprema.web.server import EvolutionRunnerPayload, create_app


class EvolutionStaticDeliveryTests(unittest.TestCase):
    def test_runner_api_accepts_only_supported_batch_sizes(self):
        for count in (1, 2, 3, 4, 5, 10, 50, 100):
            with self.subTest(count=count):
                self.assertEqual(EvolutionRunnerPayload(max_cycles=count).max_cycles, count)
        for count in (6, 9, 11, 49, 51, 99, 101):
            with self.subTest(count=count):
                with self.assertRaises(ValidationError):
                    EvolutionRunnerPayload(max_cycles=count)

    @patch("ia_suprema.web.server.verify_password", return_value=True)
    def test_evolution_page_loads_css_javascript_and_authenticates(self, verify_password):
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "shared.sqlite3"
            manager = SimpleNamespace(workspace=Path(temporary), stop_all=AsyncMock())
            brain = SimpleNamespace(
                shutdown=AsyncMock(),
                probe_agents=AsyncMock(return_value=[]),
            )
            luma = SimpleNamespace(runtime=SimpleNamespace(stop=Mock()))

            with patch("ia_suprema.web.server.DEFAULT_DB", database), \
                 patch("ia_suprema.web.server.ensure_internal_token", return_value="test-internal-token"), \
                 patch("ia_suprema.web.server.BrainService", return_value=brain), \
                 patch("ia_suprema.web.luma.LumaWebService", return_value=luma):
                app = create_app(manager=manager, mobile_store=object())

            async def exercise():
                transport = httpx.ASGITransport(
                    app=app,
                    client=("127.0.0.1", 43127),
                )
                async with httpx.AsyncClient(
                    transport=transport,
                    base_url="https://127.0.0.1",
                ) as client:
                    page = await client.get("/evolution")
                    self.assertEqual(page.status_code, 200)
                    self.assertIn("/static/evolution.css?v=", page.text)
                    self.assertIn("/static/evolution.js?v=", page.text)
                    for count in (10, 50, 100):
                        self.assertIn('<option value="' + str(count) + '">' + str(count) + ' ciclos</option>', page.text)
                    self.assertIn("em sequência", page.text)

                    stylesheet = await client.get("/static/evolution.css")
                    script = await client.get("/static/evolution.js")
                    self.assertEqual(stylesheet.status_code, 200)
                    self.assertEqual(script.status_code, 200)
                    self.assertIn("grid-template-columns", stylesheet.text)
                    self.assertIn('.runner-agent-toggle input[type="checkbox"]', stylesheet.text)
                    self.assertIn("flex: 0 0 15px", stylesheet.text)
                    self.assertIn("width: 15px", stylesheet.text)
                    self.assertIn("min-height: 15px", stylesheet.text)
                    self.assertIn('api("/api/login"', script.text)
                    self.assertIn('addEventListener("submit",login)', script.text)
                    self.assertIn("area.executor_profile", script.text)
                    self.assertIn("area.execution_mode", script.text)
                    self.assertIn("area.execution_scope", script.text)
                    self.assertIn("diagnosticsControl", script.text)
                    self.assertIn("android.accessibility_actions_ready", script.text)
                    self.assertIn("fresh_kde_consent_required", script.text)
                    self.assertIn("diagnosticsControl", page.text)

                    unauthorized = await client.get("/api/evolution/overview")
                    self.assertEqual(unauthorized.status_code, 401)
                    unauthorized_diagnostics = await client.get("/api/evolution/diagnostics")
                    self.assertEqual(unauthorized_diagnostics.status_code, 401)

                    login = await client.post("/api/login", json={"password": "test-password"})
                    self.assertEqual(login.status_code, 200)
                    self.assertIn("ia_suprema_session", login.headers.get("set-cookie", ""))

                    overview = await client.get("/api/evolution/overview")
                    self.assertEqual(overview.status_code, 200)
                    self.assertEqual(overview.json()["target_cycles"], 1500)
                    areas = {item["id"]: item for item in overview.json()["areas"]}
                    self.assertEqual(areas["tools"]["executor_profile"], "tool-routing")
                    self.assertEqual(areas["tools"]["execution_mode"], "agent_team")
                    self.assertTrue(areas["tools"]["execution_allowed_paths"])
                    self.assertEqual(areas["conversation"]["execution_mode"], "prompt")
                    self.assertEqual(areas["conversation"]["execution_allowed_paths"], [])
                    self.assertIn("safety-hardening", overview.json()["execution_profiles"]["safety"]["id"])

                    control_payload = {
                        "mode": "read_only_preflight",
                        "physical_actions_executed": False,
                        "desktop": {
                            "accessibility": {
                                "opt_in_enabled": False,
                                "ready_for_opt_in_inspection": False,
                                "live_accessibility_tree_tested": False,
                                "reason": "Opt-in necessário.",
                            },
                            "visual_portal": {
                                "prerequisites_ready": True,
                                "live_session_authorized": False,
                                "fresh_kde_consent_required": True,
                                "components": {"portal_service": True},
                                "blockers": [],
                                "reason": "Pré-requisitos presentes; consentimento ainda necessário.",
                            },
                        },
                        "android": {
                            "paired_device_count": 1,
                            "connected_device_count": 0,
                            "command_bridge_ready": False,
                            "accessibility_actions_ready": False,
                            "notification_actions_ready": False,
                            "devices": [],
                            "physical_command_tested": False,
                            "reason": "Heartbeat ausente.",
                        },
                        "interpretation": "Nenhuma ação física foi executada.",
                    }
                    with patch(
                        "ia_suprema.control_diagnostics.collect_control_readiness",
                        return_value=control_payload,
                    ), patch(
                        "ia_suprema.evolution_runner._shared_memory_budget",
                        return_value={"enforced": False, "reason": "sem cgroup"},
                    ), patch(
                        "ia_suprema.evolution_runner._voice_benchmark_readiness",
                        return_value={"ready": False, "reason": "sem corpus"},
                    ):
                        diagnostics = await client.get("/api/evolution/diagnostics")
                    self.assertEqual(diagnostics.status_code, 200)
                    self.assertEqual(diagnostics.json()["control"], control_payload)
                    self.assertFalse(diagnostics.json()["control"]["physical_actions_executed"])
                    self.assertTrue(diagnostics.json()["control"]["desktop"]["visual_portal"]["fresh_kde_consent_required"])

                    # Agent handshakes and memory limits are not sufficient when the
                    # model endpoint cannot run. A stopped but launchable model is OK:
                    # the runner will start it automatically before creating a cycle.
                    brain.probe_agents.return_value = [
                        {"id": "codex", "ready": True, "status": "ready"},
                        {"id": "goose", "ready": True, "status": "ready"},
                    ]
                    memory_ready = {"enforced": True, "limit_mib": 4096, "swap_limit_mib": 0}
                    voice_ready = {"ready": True, "available_samples": 31, "required_samples": 31}
                    with patch(
                        "ia_suprema.control_diagnostics.collect_control_readiness",
                        return_value=control_payload,
                    ), patch(
                        "ia_suprema.evolution_runner._shared_memory_budget",
                        return_value=memory_ready,
                    ), patch(
                        "ia_suprema.evolution_runner._voice_benchmark_readiness",
                        return_value=voice_ready,
                    ), patch(
                        "ia_suprema.web.server.Settings.load",
                        return_value=__import__("ia_suprema.config", fromlist=["Settings"]).Settings(),
                    ), patch(
                        "ia_suprema.web.server.LocalModelRuntime.readiness",
                        return_value={
                            "state": "unavailable", "endpoint": "http://127.0.0.1:12345",
                            "online": False, "can_start": False, "available": False,
                            "will_start_on_demand": False,
                            "reason": "llama-server não encontrado e modelo GGUF ausente.",
                        },
                    ):
                        blocked = await client.get("/api/evolution/diagnostics")
                    self.assertFalse(blocked.json()["multiagent_ready"])
                    self.assertIn("llama-server", " ".join(blocked.json()["blockers"]))
                    self.assertFalse(blocked.json()["model"]["available"])

                    with patch(
                        "ia_suprema.control_diagnostics.collect_control_readiness",
                        return_value=control_payload,
                    ), patch(
                        "ia_suprema.evolution_runner._shared_memory_budget",
                        return_value=memory_ready,
                    ), patch(
                        "ia_suprema.evolution_runner._voice_benchmark_readiness",
                        return_value=voice_ready,
                    ), patch(
                        "ia_suprema.web.server.Settings.load",
                        return_value=__import__("ia_suprema.config", fromlist=["Settings"]).Settings(),
                    ), patch(
                        "ia_suprema.web.server.LocalModelRuntime.readiness",
                        return_value={
                            "state": "stopped_startable", "endpoint": "http://127.0.0.1:12345",
                            "online": False, "can_start": True, "available": True,
                            "will_start_on_demand": True,
                            "reason": "O modelo será iniciado automaticamente.",
                        },
                    ):
                        startable = await client.get("/api/evolution/diagnostics")
                    self.assertTrue(startable.json()["multiagent_ready"])
                    self.assertTrue(startable.json()["model"]["will_start_on_demand"])

            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
