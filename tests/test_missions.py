import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.config import Settings
from ia_suprema.tools import SafetyError, ToolExecutor
from ia_suprema.web.brain import SharedMemoryStore


class MissionStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SharedMemoryStore(Path(self.temp.name) / "memory.sqlite3")

    def plan(self):
        return [
            {"title": "Pesquisa", "prompt": "Investigue as opções.", "kind": "research", "depends_on": []},
            {"title": "Implementação", "prompt": "Implemente a opção escolhida.", "kind": "implementation", "depends_on": [0]},
        ]

    def test_mission_and_dependency_graph_persist(self):
        mission = self.store.create_mission("Concluir um sistema", self.plan())
        loaded = self.store.mission(mission["id"])
        self.assertEqual(loaded["goal"], "Concluir um sistema")
        self.assertEqual([step["state"] for step in loaded["steps"]], ["pending", "pending"])
        self.assertEqual(loaded["steps"][1]["depends_on"], [0])
        self.assertEqual(len(loaded["events"]), 1)
        self.assertEqual(len(self.store.missions()), 1)

    def test_future_or_cyclic_dependency_is_rejected(self):
        with self.assertRaises(ValueError):
            self.store.create_mission(
                "Plano inválido",
                [{"title": "Primeira", "prompt": "Tarefa", "depends_on": [1]}],
            )

    def test_resume_preserves_completed_steps_and_requeues_interrupted_steps(self):
        mission = self.store.create_mission("Retomar com segurança", self.plan())
        first, second = mission["steps"]
        self.store.update_mission(
            mission["id"], state="running", step_id=first["id"],
            step_state="completed", result="Pesquisa concluída.",
        )
        self.store.update_mission(
            mission["id"], step_id=second["id"], step_state="running",
            implementation_task_id="0123456789ab",
        )
        self.store.recover()
        paused = self.store.mission(mission["id"])
        self.assertEqual(paused["state"], "paused")
        self.assertEqual(paused["steps"][0]["state"], "completed")
        self.assertEqual(paused["steps"][1]["state"], "pending")
        self.assertEqual(paused["steps"][1]["implementation_task_id"], "")
        resumed = self.store.resume_mission(mission["id"])
        self.assertEqual(resumed["state"], "queued")
        self.assertEqual(resumed["steps"][0]["state"], "completed")
        self.assertEqual(resumed["steps"][1]["state"], "pending")

    def test_invalid_state_and_unknown_step_are_rejected(self):
        mission = self.store.create_mission("Estado", self.plan())
        with self.assertRaisesRegex(ValueError, "Estado de missão"):
            self.store.update_mission(mission["id"], state="done")
        with self.assertRaisesRegex(ValueError, "não encontrada"):
            self.store.update_mission(
                mission["id"], step_id="missing", step_state="completed"
            )


class MissionToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SharedMemoryStore(Path(self.temp.name) / "memory.sqlite3")
        self.tools = ToolExecutor(Settings())
        self.tools.mission_creator = self.store.create_mission
        self.tools.mission_updater = lambda mission_id, payload: self.store.update_mission(
            mission_id, **payload
        )
        self.tools.mission_reader = self.store.mission
        self.tools.mission_lister = self.store.missions
        self.tools.mission_resumer = self.store.resume_mission
        self.tools.task_submitter = lambda prompt, agent: {"task": {"id": "0123456789ab"}}
        self.tools.task_waiter = lambda task_id, permission_handler=None: {"state": "completed"}
        self.tools.task_permission_handler = lambda permission: True

    def implementation_report(self, verdict="VEREDITO: APROVADO, sem ressalvas."):
        return json.dumps({
            "decision": "review-ready",
            "implementation": {
                "task_id": "0123456789ab", "state": "completed",
                "diff_check": "passed", "diff": "diff --git a/file b/file",
            },
            "review": {
                "task_id": "abcdef012345", "state": "completed",
                "diff_check": "review-only", "read_only_verified": True,
                "unexpected_changes": False, "result": verdict,
            },
        })

    def test_mission_runs_dependency_order_and_requires_clean_review(self):
        research = json.dumps({
            "partial": False, "agents": [
                {"agent_id": "goose", "state": "completed", "unexpected_changes": False},
                {"agent_id": "codex", "state": "completed", "unexpected_changes": False},
            ],
        })
        implementation = self.implementation_report()
        with patch.object(self.tools, "_tool_delegate_research_team", return_value=research), \
             patch.object(self.tools, "_tool_delegate_code_team", return_value=implementation):
            output = self.tools.execute("start_mission", {
                "goal": "Entregar um sistema testado",
                "steps_json": json.dumps([
                    {"title": "Pesquisa", "prompt": "Investigue.", "kind": "research", "depends_on": []},
                    {"title": "Implementação", "prompt": "Implemente.", "kind": "implementation", "depends_on": [0]},
                ]),
            })
        result = json.loads(output)
        mission = self.store.mission(result["mission_id"])
        self.assertEqual(result["state"], "completed")
        self.assertEqual([step["state"] for step in mission["steps"]], ["completed", "completed"])
        self.assertEqual(mission["steps"][1]["implementation_task_id"], "0123456789ab")
        self.assertIn("Nenhuma alteração foi integrada automaticamente", result["merge_policy"])

    def test_review_remarks_pause_the_mission(self):
        with patch.object(self.tools, "_tool_delegate_code_team",
                          return_value=self.implementation_report("APROVADO COM RESSALVAS: falta um teste.")):
            output = self.tools.execute("start_mission", {
                "goal": "Implementação com revisão",
                "steps_json": json.dumps([
                    {"title": "Implementação", "prompt": "Implemente.", "kind": "implementation"},
                ]),
            })
        result = json.loads(output)
        mission = self.store.mission(result["mission_id"])
        self.assertEqual(result["state"], "paused")
        self.assertEqual(mission["steps"][0]["state"], "review_needed")


    def test_mobile_start_request_is_linked_atomically_when_mission_is_created(self):
        goal = "Construir um organizador de estudos"
        request = self.store.create_mission_start_request(goal)
        self.store.update_mission_start_request(request["id"], "running")
        self.tools.mission_start_request_id = request["id"]
        steps = [
            {"title": "Pesquisa", "prompt": "Investigue requisitos.", "kind": "research", "depends_on": []},
            {"title": "Implementação", "prompt": "Implemente e teste.", "kind": "implementation", "depends_on": [0]},
        ]

        with patch.object(self.tools, "_execute_mission", return_value="missão executada") as execute:
            output = self.tools.execute("start_mission", {
                "goal": goal,
                "steps_json": json.dumps(steps),
            })

        linked = self.store.mission_start_request(request["id"])
        self.assertEqual(output, "missão executada")
        self.assertEqual(linked["state"], "created")
        self.assertEqual(linked["mission_id"], self.store.missions()[0]["id"])
        execute.assert_called_once()
        self.assertEqual(execute.call_args.args[0]["id"], linked["mission_id"])
        self.tools.mission_start_request_id = None

    def test_tool_refuses_malformed_dependency_plan(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("start_mission", {
                "goal": "Objetivo", "steps_json": json.dumps([
                    {"title": "Etapa", "prompt": "Tarefa", "depends_on": [0]},
                ]),
            })


if __name__ == "__main__":
    unittest.main()
