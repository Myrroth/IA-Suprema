import tempfile
import unittest
from pathlib import Path

from ia_suprema.web.agents import AGENTS, AgentManager, is_lan_or_local


class AgentRegistryTests(unittest.TestCase):
    def test_agent_ids_are_unique(self):
        ids = [agent.id for agent in AGENTS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("codex", ids)
        self.assertIn("ollama", ids)

    def test_catalog_exposes_capabilities_limitations_and_cost_class_without_inventing_prices(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = AgentManager(workspace=Path(temp))
            manager._find_executable = lambda _name: None
            catalog = {item["id"]: item for item in manager.catalog()}

        self.assertEqual(set(catalog), {agent.id for agent in AGENTS})
        for item in catalog.values():
            self.assertTrue(item["capabilities"])
            self.assertTrue(item["limitations"])
            self.assertIn(
                item["cost_model"],
                {"account_plan_or_usage", "provider_or_model", "local_hardware_only"},
            )
            self.assertTrue(item["cost_note"])
            self.assertNotIn("$", item["cost_note"])
            self.assertNotIn("R$", item["cost_note"])

        self.assertEqual(catalog["ollama"]["cost_model"], "local_hardware_only")
        self.assertIn("RAM", catalog["ollama"]["cost_note"])
        self.assertEqual(catalog["goose"]["cost_model"], "provider_or_model")
        self.assertIn("no ACP/Codex connector", " ".join(catalog["devin"]["limitations"]))
        self.assertIn("no ACP/Codex connector", " ".join(catalog["claude"]["limitations"]))

    def test_workspace_root_is_authorized(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            nested = root / "subproject"
            nested.mkdir()
            manager = AgentManager(workspace=root)
            self.assertEqual(manager._resolve_workspace(str(nested)), nested.resolve())

    def test_workspace_outside_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "repo"
            outside = Path(temp) / "outside"
            root.mkdir()
            outside.mkdir()
            manager = AgentManager(workspace=root)
            with self.assertRaises(ValueError):
                manager._resolve_workspace(str(outside))

    def test_only_local_or_private_clients_are_allowed(self):
        self.assertTrue(is_lan_or_local("127.0.0.1"))
        self.assertTrue(is_lan_or_local("192.168.1.25"))
        self.assertTrue(is_lan_or_local("10.0.0.5"))
        self.assertFalse(is_lan_or_local("8.8.8.8"))
        self.assertFalse(is_lan_or_local(None))


if __name__ == "__main__":
    unittest.main()
