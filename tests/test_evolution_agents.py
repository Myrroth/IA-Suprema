import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from ia_suprema.evolution_agents import (
    BrainBridgeClient, EvolutionAgentTeam, EvolutionBridgeError,
    MAX_RESEARCH_PROMPT_CHARS, RETRY_RESEARCH_PROMPT_CHARS,
)
from ia_suprema.evolution_profiles import execution_profile_for_area


class FakeBridge:
    def __init__(
        self, agents=None, review="VEREDITO: APROVADO, sem ressalvas.",
        fail_research=False, implementation_diff=None,
        research_context_error_once=False,
    ):
        self.available = agents or ["goose", "codex", "copilot"]
        self.review = review
        self.fail_research = fail_research
        self.research_context_error_once = research_context_error_once
        self.research_attempts = 0
        self.implementation_diff = implementation_diff or (
            "diff --git a/agent.py b/agent.py\n+fix"
        )
        self.submissions = {}
        self.counter = 0

    def inventory(self):
        return {
            "delegatable_agents": list(self.available),
            "performance_rankings": {},
        }

    def submit(self, prompt, agent_id):
        self.counter += 1
        task_id = f"{self.counter:012x}"
        self.submissions[task_id] = (prompt, agent_id)
        return {"id": task_id}

    def wait(self, task_id, on_update=None, timeout_seconds=3600):
        prompt, agent_id = self.submissions[task_id]
        if prompt.startswith("[EQUIPE DE PESQUISA"):
            self.research_attempts += 1
            if self.research_context_error_once and self.research_attempts == 1:
                return {
                    "id": task_id, "agent_id": agent_id, "state": "failed",
                    "diff_check": "", "diff": "",
                    "error": "Request failed: Bad request (400): request (4946 tokens) exceeds the available context size (4096 tokens).",
                }
            if self.fail_research:
                return {
                    "id": task_id, "agent_id": agent_id, "state": "completed",
                    "diff_check": "failed", "diff": "unexpected changes",
                    "result": "research failed",
                }
            return {
                "id": task_id, "agent_id": agent_id, "state": "completed",
                "diff_check": "research-only", "diff": "",
                "result": "Causa provável confirmada em agent.py; adicionar teste de regressão.",
            }
        if prompt.startswith("[AUTOAPERFEIÇOAMENTO"):
            return {
                "id": task_id, "agent_id": agent_id, "state": "completed",
                "diff_check": "passed", "diff": self.implementation_diff,
                "branch": "ia-suprema/task-0001", "worktree": "/tmp/project/.suprema-worktrees/0001",
                "result": "Código atualizado e testes executados.",
            }
        return {
            "id": task_id, "agent_id": agent_id, "state": "completed",
            "diff_check": "review-only", "diff": "", "result": self.review,
        }


class BrainBridgeClientTests(unittest.TestCase):
    def test_internal_bridge_rejects_plain_http_even_on_loopback(self):
        with tempfile.TemporaryDirectory() as directory:
            token = Path(directory) / "token"
            token.write_text("T" * 48, encoding="utf-8")
            token.chmod(0o600)
            with self.assertRaisesRegex(EvolutionBridgeError, "HTTPS"):
                BrainBridgeClient(
                    base_url="http://127.0.0.1:8443",
                    token_file=token,
                )

    def test_inventory_uses_handshake_confirmed_agent_health_endpoint(self):
        client = object.__new__(BrainBridgeClient)
        client._request = Mock(return_value={
            "delegatable_agents": ["GOOSE", "codex", "unknown"],
            "performance_rankings": {"coding": [{"agent_id": "codex", "score": 0.9}]},
            "agents": [
                {"id": "goose", "installed": True, "ready": True},
                {"id": "codex", "installed": True, "ready": True},
            ],
        })
        inventory = client.inventory()
        client._request.assert_called_once_with(
            "GET", "/api/internal/luma/agents/health"
        )
        self.assertEqual(inventory["delegatable_agents"], ["goose", "codex"])
        self.assertEqual(inventory["performance_rankings"]["coding"][0]["agent_id"], "codex")
        self.assertEqual(len(inventory["agent_statuses"]), 2)

    def test_cancel_uses_only_the_selected_internal_task_route(self):
        client = object.__new__(BrainBridgeClient)
        client._request = Mock(return_value={"task": {"id": "0123456789ab", "state": "cancelled"}})
        result = client.cancel("0123456789ab")
        self.assertEqual(result["state"], "cancelled")
        client._request.assert_called_once_with(
            "POST", "/api/internal/luma/tasks/0123456789ab/cancel"
        )

    def test_wait_cancels_the_agent_when_the_evolution_cycle_is_interrupted(self):
        client = object.__new__(BrainBridgeClient)
        client.poll_interval = 0.25
        client.task = Mock(side_effect=KeyboardInterrupt())
        client.cancel = Mock(return_value={"state": "cancelled"})
        with self.assertRaises(KeyboardInterrupt):
            client.wait("0123456789ab")
        client.cancel.assert_called_once_with("0123456789ab")


class EvolutionAgentTeamTests(unittest.TestCase):
    def setUp(self):
        self.bridge = FakeBridge()
        self.team = EvolutionAgentTeam(self.bridge)

    def run_team(self):
        return self.team.run(
            "Corrigir a escolha de ferramentas.",
            "O benchmark falhou em casos de seleção de ferramenta.",
            "Adicionar teste regressivo e manter todos os testes existentes aprovados.",
        )

    def test_runs_research_implementation_and_distinct_review_roles(self):
        result = self.run_team()
        self.assertEqual(result["decision"], "review-ready")
        self.assertEqual(result["agents"]["researcher"], "goose")
        self.assertEqual(result["agents"]["implementer"], "codex")
        self.assertEqual(result["agents"]["reviewer"], "copilot")
        self.assertEqual(len(self.bridge.submissions), 3)
        prompts = [item[0] for item in self.bridge.submissions.values()]
        self.assertTrue(prompts[0].startswith("[EQUIPE DE PESQUISA"))
        self.assertTrue(prompts[1].startswith("[AUTOAPERFEIÇOAMENTO"))
        self.assertTrue(prompts[2].startswith("[REVISÃO DE CÓDIGO"))
        self.assertIn("Nenhum merge é automático", result["merge_policy"])

    def test_two_agents_are_reused_for_separate_research_and_review_roles(self):
        bridge = FakeBridge(agents=["goose", "codex"])
        team = EvolutionAgentTeam(bridge)
        result = team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(result["decision"], "review-ready")
        self.assertEqual(result["agents"]["researcher"], "goose")
        self.assertEqual(result["agents"]["implementer"], "codex")
        self.assertEqual(result["agents"]["reviewer"], "goose")
        self.assertNotEqual(result["agents"]["reviewer"], result["agents"]["implementer"])

    def test_rankings_select_agents_by_real_category_performance(self):
        rankings = {
            "research": [{"agent_id": "copilot", "score": 0.95}],
            "coding": [{"agent_id": "goose", "score": 0.91}],
            "testing": [{"agent_id": "codex", "score": 0.93}],
        }
        selected = EvolutionAgentTeam._choose_agents(
            ["goose", "codex", "copilot"], rankings
        )
        self.assertEqual(selected, ("copilot", "goose", "codex"))

    def test_requires_two_real_distinct_connectors(self):
        bridge = FakeBridge(agents=["goose"])
        team = EvolutionAgentTeam(bridge)
        with self.assertRaisesRegex(EvolutionBridgeError, "pelo menos dois"):
            team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(bridge.submissions, {})

    def test_research_retries_once_with_compact_prompt_after_context_overflow(self):
        bridge = FakeBridge(
            research_context_error_once=True,
            implementation_diff=(
                "diff --git a/ia_suprema/memory.py b/ia_suprema/memory.py\\n"
                "--- a/ia_suprema/memory.py\\n+++ b/ia_suprema/memory.py\\n"
            ),
        )
        team = EvolutionAgentTeam(bridge)
        result = team.run(
            "Investigar recuperação de intenção de esquecer fatos.",
            "Contexto detalhado " * 500,
            "Entregar causa provável e testes.",
            execution_profile=execution_profile_for_area("memory"),
        )
        self.assertEqual(result["decision"], "review-ready")
        self.assertEqual(bridge.research_attempts, 2)
        research_prompts = [
            prompt for prompt, _agent in bridge.submissions.values()
            if prompt.startswith("[EQUIPE DE PESQUISA")
        ]
        self.assertEqual(len(research_prompts), 2)
        self.assertLess(len(research_prompts[1]), len(research_prompts[0]))
        self.assertLessEqual(len(research_prompts[1]), RETRY_RESEARCH_PROMPT_CHARS)
        self.assertIn("OBJETIVO:", research_prompts[1])
        self.assertIn("CRITÉRIOS DE SUCESSO:", research_prompts[1])
        self.assertEqual(result["research"]["retry_history"][0]["state"], "failed")
        self.assertIn("4946 tokens", result["research"]["retry_history"][0]["error"])

    def test_research_prompt_has_a_conservative_initial_character_budget(self):
        bridge = FakeBridge()
        team = EvolutionAgentTeam(bridge)
        team.run(
            "Analisar a persistência e recuperação da memória.",
            "Evidências sintéticas " * 500,
            "Identificar causa e recomendar testes.",
            execution_profile=execution_profile_for_area("memory"),
        )
        research_prompt = next(
            prompt for prompt, _agent in bridge.submissions.values()
            if prompt.startswith("[EQUIPE DE PESQUISA")
        )
        self.assertLessEqual(len(research_prompt), MAX_RESEARCH_PROMPT_CHARS)

    def test_research_failure_blocks_implementation_and_review(self):
        bridge = FakeBridge(fail_research=True)
        team = EvolutionAgentTeam(bridge)
        result = team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(result["decision"], "blocked")
        self.assertIn("diff_check=failed", result["message"])
        self.assertIn("diff inesperado", result["message"])
        self.assertIn("bytes", result["message"])
        self.assertIsNone(result["implementation"])
        self.assertIsNone(result["review"])
        self.assertEqual(len(bridge.submissions), 1)

    def test_failed_independent_verdict_keeps_candidate_unapproved(self):
        bridge = FakeBridge(review="VEREDITO: APROVADO COM RESSALVAS. Há falhas graves.")
        team = EvolutionAgentTeam(bridge)
        result = team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(result["decision"], "review-incomplete")

    def test_specialized_profile_guides_each_role_and_accepts_only_its_allowlist(self):
        diff = (
            "diff --git a/ia_suprema/tools.py b/ia_suprema/tools.py\n"
            "--- a/ia_suprema/tools.py\n+++ b/ia_suprema/tools.py\n"
        )
        bridge = FakeBridge(implementation_diff=diff)
        team = EvolutionAgentTeam(bridge)
        profile = execution_profile_for_area("tools")
        result = team.run(
            "Corrigir roteamento", "Falha nos argumentos da ferramenta",
            "Adicionar teste de regressão", execution_profile=profile,
        )
        self.assertEqual(result["decision"], "review-ready")
        self.assertEqual(result["execution_profile"], "tool-routing")
        self.assertTrue(result["scope_check"]["passed"])
        prompts = [item[0] for item in bridge.submissions.values()]
        self.assertIn("tool-routing", prompts[0])
        self.assertIn("ARQUIVOS PERMITIDOS", prompts[1])
        self.assertIn("roteamento", prompts[1].casefold())
        self.assertIn("FOCO DA REVISÃO", prompts[2])

    def test_out_of_scope_diff_blocks_review_and_benchmark(self):
        diff = (
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n+++ b/README.md\n"
        )
        bridge = FakeBridge(implementation_diff=diff)
        team = EvolutionAgentTeam(bridge)
        result = team.run(
            "Corrigir roteamento", "Contexto", "Critério verificável",
            execution_profile=execution_profile_for_area("tools"),
        )
        self.assertEqual(result["decision"], "blocked")
        self.assertFalse(result["scope_check"]["passed"])
        self.assertEqual(result["scope_check"]["violations"], ["README.md"])
        self.assertIsNone(result["review"])
        self.assertEqual(len(bridge.submissions), 2)

    def test_prompt_only_profile_is_not_accepted_by_agent_team(self):
        bridge = FakeBridge()
        team = EvolutionAgentTeam(bridge)
        with self.assertRaisesRegex(EvolutionBridgeError, "Perfil de execução"):
            team.run(
                "Objetivo", "Contexto", "Critério",
                execution_profile=execution_profile_for_area("conversation"),
            )
        self.assertEqual(bridge.submissions, {})


if __name__ == "__main__":
    unittest.main()
