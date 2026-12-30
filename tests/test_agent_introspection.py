import unittest
from unittest.mock import Mock, patch

from ia_suprema.agent import AUTONOMOUS_TOOL_NAMES, SupremaAgent


class LumaSelfAwarenessIntentTests(unittest.TestCase):
    def test_self_update_question_is_detected_in_portuguese(self):
        self.assertTrue(SupremaAgent._is_self_update_request("Me fale sobre a sua nova atualização"))

    def test_self_knowledge_questions_are_detected(self):
        self.assertTrue(SupremaAgent._is_self_knowledge_request("Como você funciona?"))
        self.assertTrue(SupremaAgent._is_self_knowledge_request("Quais são suas capacidades?"))

    def test_agent_inventory_questions_are_detected(self):
        self.assertTrue(SupremaAgent._is_agent_inventory_request(
            "Quais agentes estão disponíveis para delegar tarefas?"
        ))

    def test_update_lookup_uses_the_actual_local_branch_and_repository(self):
        agent = SupremaAgent.__new__(SupremaAgent)
        agent.tools = Mock()
        agent.tools.project_context.return_value = (
            "repositório GitHub padrão: Myrroth/IA-Suprema; "
            "branch Git local atual: feat/web-control-prototype; "
            "commit Git local atual: abcdef123456"
        )
        with patch.object(agent, "_request_github_inspection", return_value={"kind": "action"}) as inspect:
            result = agent._request_self_update()
        self.assertEqual(result["kind"], "action")
        inspect.assert_called_once_with({
            "repo": "myrroth/ia-suprema",
            "branch": "feat/web-control-prototype",
            "pr_number": "",
            "limit": "8",
        })

    def test_only_read_only_introspection_is_autonomous(self):
        self.assertIn("inspect_self", AUTONOMOUS_TOOL_NAMES)
        self.assertIn("list_available_agents", AUTONOMOUS_TOOL_NAMES)
        self.assertNotIn("integrate_delegated_task", AUTONOMOUS_TOOL_NAMES)


if __name__ == "__main__":
    unittest.main()
