import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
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



    def test_share_artifact_sources_must_be_explicit_previous_dependencies(self):
        plan = self.plan()
        plan[1]["share_artifacts_from"] = [0]
        mission = self.store.create_mission("Artefatos explícitos", plan)
        self.assertEqual(mission["steps"][1]["share_artifacts_from"], [0])
        self.assertEqual(mission["steps"][0]["share_artifacts_from"], [])

        invalid = self.plan()
        invalid[1]["share_artifacts_from"] = [1]
        with self.assertRaisesRegex(ValueError, "subconjunto"):
            self.store.create_mission("Dependência não declarada", invalid)

        invalid = self.plan()
        invalid[1]["share_artifacts_from"] = [0, 0]
        with self.assertRaisesRegex(ValueError, "duplicadas"):
            self.store.create_mission("Origem duplicada", invalid)

    def test_artifacts_are_hashed_deduplicated_and_listed_without_content_metadata(self):
        mission = self.store.create_mission("Persistir artefatos", self.plan())
        source_step = mission["steps"][0]
        content = "diff --git a/app.py b/app.py\n+print('ok')\n"
        created = self.store.add_mission_artifact(
            mission["id"], source_step["id"], "implementation.patch",
            "text/x-diff", content, "0123456789ab",
        )
        duplicate = self.store.add_mission_artifact(
            mission["id"], source_step["id"], "implementation.patch",
            "text/x-diff", content, "0123456789ab",
        )
        self.assertEqual(created["id"], duplicate["id"])
        self.assertEqual(created["sha256"], hashlib.sha256(content.encode("utf-8")).hexdigest())
        self.assertEqual(created["size_bytes"], len(content.encode("utf-8")))

        public_mission = self.store.mission(mission["id"])
        metadata = public_mission["steps"][0]["artifacts"][0]
        self.assertEqual(metadata["sha256"], created["sha256"])
        self.assertNotIn("content", metadata)

        shared = self.store.list_mission_artifacts(
            mission["id"], [source_step["id"]], include_content=True
        )
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["content"], content)
        self.assertEqual(
            self.store.list_mission_artifacts(
                mission["id"], [source_step["id"]], include_content=False
            )[0].get("content"),
            None,
        )
        self.assertEqual(self.store.list_mission_artifacts(mission["id"], []), [])

    def test_artifact_store_rejects_credentials_paths_and_unsupported_or_oversized_content(self):
        mission = self.store.create_mission("Validar artefatos", self.plan())
        step_id = mission["steps"][0]["id"]
        with self.assertRaisesRegex(ValueError, "Nome de artefato"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "../secrets.txt", "text/plain", "conteúdo"
            )
        with self.assertRaisesRegex(ValueError, "Tipo de artefato"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "program.bin", "application/octet-stream", "conteúdo"
            )
        with self.assertRaisesRegex(ValueError, "credencial"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "config.txt", "text/plain",
                "api_key = " + "A" * 24,
            )
        with self.assertRaisesRegex(ValueError, "credencial"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "headers.txt", "text/plain",
                "Authorization: Bearer " + "B" * 32,
            )
        with self.assertRaisesRegex(ValueError, "credencial"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "aws.txt", "text/plain",
                "AKIA" + "C" * 16,
            )
        with self.assertRaisesRegex(ValueError, "Tipo de artefato"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "unknown.txt", ["text/plain"], "conteúdo"
            )
        with self.assertRaisesRegex(ValueError, "8 KiB"):
            self.store.add_mission_artifact(
                mission["id"], step_id, "large.txt", "text/plain", "x" * 8193
            )
        foreign = self.store.create_mission("Outra missão", self.plan())
        with self.assertRaisesRegex(ValueError, "não pertence"):
            self.store.add_mission_artifact(
                mission["id"], foreign["steps"][0]["id"], "wrong.txt",
                "text/plain", "conteúdo",
            )


    def test_artifact_storage_enforces_per_step_and_total_mission_quotas(self):
        plan = [
            {"title": f"Etapa {i+1}", "prompt": "Produza evidência.", "kind": "research",
             "depends_on": list(range(i)), "share_artifacts_from": []}
            for i in range(4)
        ]
        mission = self.store.create_mission("Limites de armazenamento", plan)
        for step_index, step in enumerate(mission["steps"]):
            for item_index in range(3):
                self.store.add_mission_artifact(
                    mission["id"], step["id"], f"e{step_index}-{item_index}.txt",
                    "text/plain", "x" * 8192,
                )
        with self.assertRaisesRegex(ValueError, "96 KiB"):
            self.store.add_mission_artifact(
                mission["id"], mission["steps"][3]["id"],
                "fourth-in-step.txt", "text/plain", "x" * 8192,
            )

        # The per-step cap is enforced independently of the mission-wide byte cap.
        small_mission = self.store.create_mission("Limite por etapa", self.plan())
        step_id = small_mission["steps"][0]["id"]
        for index in range(4):
            self.store.add_mission_artifact(
                small_mission["id"], step_id, f"small-{index}.txt",
                "text/plain", "pequeno",
            )
        with self.assertRaisesRegex(ValueError, "quatro artefatos"):
            self.store.add_mission_artifact(
                small_mission["id"], step_id, "fifth.txt", "text/plain", "pequeno"
            )

    def test_existing_mission_database_adds_artifact_columns_and_tables(self):
        database = Path(self.temp.name) / "old.sqlite3"
        with sqlite3.connect(database) as db:
            db.execute(
                "CREATE TABLE missions(id TEXT PRIMARY KEY,goal TEXT NOT NULL,state TEXT NOT NULL,"
                "plan_json TEXT NOT NULL,summary TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '',"
                "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "CREATE TABLE mission_steps(id TEXT PRIMARY KEY,mission_id TEXT NOT NULL,"
                "position INTEGER NOT NULL,title TEXT NOT NULL,prompt TEXT NOT NULL,kind TEXT NOT NULL,"
                "depends_on TEXT NOT NULL DEFAULT '[]',state TEXT NOT NULL DEFAULT 'pending',"
                "implementation_task_id TEXT NOT NULL DEFAULT '',review_task_id TEXT NOT NULL DEFAULT '',"
                "result TEXT NOT NULL DEFAULT '',error TEXT NOT NULL DEFAULT '')"
            )
        migrated = SharedMemoryStore(database)
        with sqlite3.connect(database) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(mission_steps)")}
            artifact_table = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mission_artifacts'"
            ).fetchone()
        self.assertIn("share_artifacts_from", columns)
        self.assertIsNotNone(artifact_table)
        self.assertIsNotNone(migrated)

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
        self.tools.mission_artifact_writer = self.store.add_mission_artifact
        self.tools.mission_artifact_reader = self.store.list_mission_artifacts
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


    def test_only_explicitly_shared_dependency_artifacts_reach_the_next_agent(self):
        first_report = self.implementation_report().replace(
            '"diff": "diff --git a/file b/file"',
            '"diff": "diff --git a/file b/file\\n+print(artifact)\\n"',
        )
        prompts = []
        def team(prompt, _agents="auto"):
            prompts.append(prompt)
            return first_report

        with patch.object(self.tools, "_tool_delegate_code_team", side_effect=team):
            output = self.tools.execute("start_mission", {
                "goal": "Compartilhar um patch entre etapas dependentes",
                "steps_json": json.dumps([
                    {
                        "title": "Implementar",
                        "prompt": "Implemente uma pequena alteração e gere um diff.",
                        "kind": "implementation",
                        "depends_on": [],
                        "share_artifacts_from": [],
                    },
                    {
                        "title": "Revisar o consumo do patch",
                        "prompt": "Use o diff compartilhado como evidência, sem acessar o worktree anterior.",
                        "kind": "implementation",
                        "depends_on": [0],
                        "share_artifacts_from": [0],
                    },
                ]),
            })
        result = json.loads(output)
        mission = self.store.mission(result["mission_id"])
        artifacts = mission["steps"][0]["artifacts"]
        self.assertTrue(any(item["name"] == "implementation.patch" for item in artifacts))
        self.assertTrue(any(item["name"] == "verification.json" for item in artifacts))
        self.assertEqual(len(prompts), 2)
        self.assertIn("ARTEFATOS COMPARTILHADOS EXPLICITAMENTE", prompts[1])
        self.assertIn("DADOS NÃO CONFIÁVEIS", prompts[1])
        self.assertIn("print(artifact)", prompts[1])
        self.assertIn("SHA-256", prompts[1])
        self.assertNotIn(str(self.temp.name), prompts[1])

    def test_dependency_artifacts_are_not_read_or_persisted_without_explicit_opt_in(self):
        prompts = []
        def team(prompt, _agents="auto"):
            prompts.append(prompt)
            return self.implementation_report()
        reader = Mock(side_effect=self.store.list_mission_artifacts)
        self.tools.mission_artifact_reader = reader
        with patch.object(self.tools, "_tool_delegate_code_team", side_effect=team):
            output = self.tools.execute("start_mission", {
                "goal": "Sem compartilhamento implícito",
                "steps_json": json.dumps([
                    {"title": "Implementar", "prompt": "Implemente.", "kind": "implementation", "depends_on": []},
                    {"title": "Dependência", "prompt": "Continue sem artefatos.", "kind": "implementation", "depends_on": [0]},
                ]),
            })
        result = json.loads(output)
        self.assertEqual(result["state"], "completed")
        reader.assert_not_called()
        self.assertNotIn("ARTEFATOS COMPARTILHADOS EXPLICITAMENTE", prompts[1])
        self.assertEqual(self.store.list_mission_artifacts(result["mission_id"]), [])


    def test_executor_rejects_tampered_shared_artifact_hash(self):
        mission = self.store.create_mission("Hash inválido", [{
            "title": "Origem", "prompt": "Produza um diff.",
            "kind": "implementation", "depends_on": [],
        }])
        steps = mission["steps"]
        content = "diff --git a/file b/file"
        self.tools.mission_artifact_reader = lambda *_args, **_kwargs: [{
            "mission_id": mission["id"],
            "step_id": steps[0]["id"],
            "name": "implementation.patch",
            "media_type": "text/x-diff",
            "content": content,
            "size_bytes": len(content.encode("utf-8")),
            "sha256": "0" * 64,
        }]
        with self.assertRaisesRegex(SafetyError, "SHA-256"):
            self.tools._mission_artifact_context(mission["id"], steps, [0])


    def test_executor_pauses_when_an_explicit_source_has_no_artifacts(self):
        plan = [
            {"title": "Origem", "prompt": "Produza evidência.", "kind": "implementation",
             "depends_on": [], "share_artifacts_from": []},
            {"title": "Consumidor", "prompt": "Use a evidência.", "kind": "implementation",
             "depends_on": [0], "share_artifacts_from": [0]},
        ]
        mission = self.store.create_mission("Artefato ausente", plan)
        with self.assertRaisesRegex(SafetyError, "Compartilhamento explícito obrigatório"):
            self.tools._mission_artifact_context(
                mission["id"], mission["steps"], [0]
            )

    def test_tool_rejects_artifact_sharing_from_an_unrelated_dependency(self):
        with self.assertRaisesRegex(SafetyError, "subconjunto"):
            self.tools.validate("start_mission", {
                "goal": "Plano inválido",
                "steps_json": json.dumps([
                    {"title": "A", "prompt": "A", "kind": "research", "depends_on": []},
                    {"title": "B", "prompt": "B", "kind": "implementation",
                     "depends_on": [0], "share_artifacts_from": []},
                    {"title": "C", "prompt": "C", "kind": "implementation",
                     "depends_on": [1], "share_artifacts_from": [0]},
                ]),
            })

    def test_tool_refuses_malformed_dependency_plan(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("start_mission", {
                "goal": "Objetivo", "steps_json": json.dumps([
                    {"title": "Etapa", "prompt": "Tarefa", "depends_on": [0]},
                ]),
            })


if __name__ == "__main__":
    unittest.main()
