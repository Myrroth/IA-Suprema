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
            brain = SimpleNamespace(shutdown=AsyncMock())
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
                    self.assertIn('api("/api/login"', script.text)
                    self.assertIn('addEventListener("submit",login)', script.text)
                    self.assertIn("area.executor_profile", script.text)
                    self.assertIn("area.execution_mode", script.text)
                    self.assertIn("area.execution_scope", script.text)

                    unauthorized = await client.get("/api/evolution/overview")
                    self.assertEqual(unauthorized.status_code, 401)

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

            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
