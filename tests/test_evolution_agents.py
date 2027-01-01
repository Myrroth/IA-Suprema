import unittest

from ia_suprema.evolution_agents import EvolutionAgentTeam, EvolutionBridgeError


class FakeBridge:
    def __init__(self, agents=None, review="VEREDITO: APROVADO, sem ressalvas.", fail_research=False):
        self.available = agents or ["goose", "codex", "copilot"]
        self.review = review
        self.fail_research = fail_research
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
                "diff_check": "passed", "diff": "diff --git a/agent.py b/agent.py\n+fix",
                "branch": "ia-suprema/task-0001", "worktree": "/tmp/project/.suprema-worktrees/0001",
                "result": "Código atualizado e testes executados.",
            }
        return {
            "id": task_id, "agent_id": agent_id, "state": "completed",
            "diff_check": "review-only", "diff": "", "result": self.review,
        }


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

    def test_research_failure_blocks_implementation_and_review(self):
        bridge = FakeBridge(fail_research=True)
        team = EvolutionAgentTeam(bridge)
        result = team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(result["decision"], "blocked")
        self.assertIsNone(result["implementation"])
        self.assertIsNone(result["review"])
        self.assertEqual(len(bridge.submissions), 1)

    def test_failed_independent_verdict_keeps_candidate_unapproved(self):
        bridge = FakeBridge(review="VEREDITO: APROVADO COM RESSALVAS. Há falhas graves.")
        team = EvolutionAgentTeam(bridge)
        result = team.run("Corrigir", "Contexto", "Critério verificável")
        self.assertEqual(result["decision"], "review-incomplete")


if __name__ == "__main__":
    unittest.main()
