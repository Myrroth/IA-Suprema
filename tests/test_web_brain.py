import asyncio
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from pathlib import Path

from ia_suprema.memory import ConversationMemory
from ia_suprema.web.brain import AgentProtocol, BrainService, SharedMemoryStore


class FakeManager:
    def __init__(self, root, commands=("goose", "codex")):
        self.workspace = Path(root).resolve()
        self.commands = set(commands)

    def _find_executable(self, name):
        return "/usr/bin/" + name if name in self.commands else None

    def _resolve_workspace(self, requested=None):
        path = Path(requested).resolve() if requested else self.workspace
        path.relative_to(self.workspace)
        return path

    def ollama_models(self):
        return []


class SharedMemoryTests(unittest.TestCase):
    def test_facts_persist_and_normalize(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "brain.sqlite3"
            first = SharedMemoryStore(db)
            first.remember(" Projeto Atual ", "IA-Suprema")
            second = SharedMemoryStore(db)
            self.assertEqual(second.facts()[0]["key"], "projeto atual")
            self.assertIn("IA-Suprema", second.context())
            self.assertTrue(second.forget("PROJETO ATUAL"))
            self.assertEqual(second.facts(), [])

    def test_research_task_prompt_omits_shared_memory_but_code_tasks_keep_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = BrainService(
                FakeManager(root), database=root / "brain.sqlite3"
            )
            service.store.remember("historico antigo", "CONTEUDO DE MEMORIA QUE NAO DEVE IR PARA PESQUISA")
            research_task = {
                "worktree": str(root),
                "prompt": (
                    "[EQUIPE DE PESQUISA — SOMENTE LEITURA]\n"
                    "PAPEL: pesquisador principal\n"
                    "INVESTIGAÇÃO ORIGINAL:\nInvestigue os Illuminati da Baviera."
                ),
            }

            research_prompt = service._task_prompt(research_task)
            self.assertIn("Investigue os Illuminati da Baviera", research_prompt)
            self.assertIn("URLs completas", research_prompt)
            self.assertNotIn("MEMÓRIA COMPARTILHADA", research_prompt)
            self.assertNotIn("CONTEUDO DE MEMORIA", research_prompt)
            self.assertLess(len(research_prompt), 3000)

            oversized_research = service._task_prompt({
                "worktree": str(root),
                "prompt": (
                    "[EQUIPE DE PESQUISA — SOMENTE LEITURA]\n"
                    "PAPEL: pesquisador técnico\n"
                    "OBJETIVO:\n" + ("objetivo relevante " * 500)
                    + "\n\nCONTEXTO:\n" + ("contexto extenso " * 1200)
                    + "\n\nCRITÉRIOS DE SUCESSO:\nPreservar estes critérios de teste.\n"
                    "ENTREGA: listar arquivos e riscos."
                ),
            })
            self.assertLess(len(oversized_research), 5000)
            self.assertIn("OBJETIVO:", oversized_research)
            self.assertIn("CRITÉRIOS DE SUCESSO:", oversized_research)
            self.assertIn("ENTREGA:", oversized_research)
            self.assertIn("CONTEXTO INTERMEDIÁRIO OMITIDO", oversized_research)

            code_prompt = service._task_prompt({
                "worktree": str(root), "prompt": "Implemente uma correção."
            })
            self.assertIn("MEMÓRIA COMPARTILHADA", code_prompt)
            self.assertIn("CONTEUDO DE MEMORIA", code_prompt)

    def test_code_review_task_prompt_is_read_only_and_omits_shared_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = BrainService(FakeManager(root), database=root / "brain.sqlite3")
            service.store.remember("historico antigo", "SEGREDO DE CONTEXTO QUE NÃO DEVE IR PARA O REVISOR")
            review_prompt = service._task_prompt({
                "worktree": str(root),
                "prompt": (
                    "[REVISÃO DE CÓDIGO — SOMENTE LEITURA]\n"
                    "DIFF: +value = 42\n"
                    "TESTES: passaram."
                ),
            })
            self.assertIn("DIFF: +value = 42", review_prompt)
            self.assertIn("SOMENTE LEITURA", review_prompt)
            self.assertIn("não crie, edite", review_prompt.casefold())
            self.assertNotIn("MEMÓRIA COMPARTILHADA", review_prompt)
            self.assertNotIn("SEGREDO DE CONTEXTO", review_prompt)

    def test_memory_rejects_empty_or_oversized_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedMemoryStore(Path(tmp) / "brain.sqlite3")
            with self.assertRaises(ValueError):
                store.remember("", "valor")
            with self.assertRaises(ValueError):
                store.remember("chave", "x" * 601)

    def test_luma_and_brain_share_the_same_facts_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "memory.sqlite3"
            luma = ConversationMemory(db)
            brain = SharedMemoryStore(db)
            luma.remember("preferência", "respostas em português")
            self.assertEqual(brain.facts()[0]["value"], "respostas em português")
            brain.remember("projeto", "IA-Suprema")
            self.assertEqual(luma.recall("projeto"), "IA-Suprema")

    def test_legacy_brain_database_is_migrated_once_and_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / "brain.sqlite3"
            new_path = Path(tmp) / "memory.sqlite3"
            old = SharedMemoryStore(old_path)
            old.remember("memoria antiga", "manter esta informação")
            old.create_task({"id":"oldtask","state":"completed","agent_id":"goose",
                "requested_agent":"auto","prompt":"tarefa antiga","workspace":tmp,
                "worktree":tmp,"branch":"branch-old","base_sha":"sha"})
            old.event("oldtask","completed",{"ok":True})
            shared = SharedMemoryStore(new_path)
            shared.remember("memoria luma","fato existente")
            self.assertTrue(shared.migrate_legacy(old_path))
            self.assertEqual(shared.task("oldtask")["prompt"], "tarefa antiga")
            self.assertEqual(shared.facts()[0]["value"], "manter esta informação")
            self.assertTrue(shared.migrate_legacy(old_path) is False)
            self.assertTrue(old_path.exists())

    def test_interrupted_tasks_are_recovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "brain.sqlite3"
            store = SharedMemoryStore(db)
            task = {"id":"t1","state":"queued","agent_id":"goose","requested_agent":"auto",
                    "prompt":"teste","workspace":tmp,"worktree":tmp,"branch":"b","base_sha":"sha"}
            store.create_task(task)
            store.update_task("t1", state="running")
            BrainService(FakeManager(tmp), database=db)
            self.assertEqual(SharedMemoryStore(db).task("t1")["state"], "failed")


    def test_cancel_task_stops_worker_and_declines_pending_provider_permission(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "brain.sqlite3"
            service = BrainService(FakeManager(tmp), database=db)
            task_id = "0123456789ab"
            service.store.create_task({
                "id": task_id, "state": "running", "agent_id": "goose",
                "requested_agent": "auto", "prompt": "tarefa", "workspace": tmp,
                "worktree": tmp, "branch": "ia-suprema/task-" + task_id,
                "base_sha": "base",
            })

            async def exercise():
                worker = asyncio.create_task(asyncio.sleep(30))
                service.running[task_id] = worker
                permission = asyncio.get_running_loop().create_future()
                service.pending["permission-1"] = (
                    task_id, permission, {"method": "session/request_permission"}
                )
                result = await service.cancel_task(task_id)
                return result, worker.cancelled(), permission.result()

            result, worker_cancelled, permission_result = asyncio.run(exercise())
            self.assertEqual(result["state"], "cancelled")
            self.assertTrue(worker_cancelled)
            self.assertEqual(permission_result, {"outcome": "cancelled"})
            self.assertEqual(service.store.task(task_id)["state"], "cancelled")



class AgentRoutingMetricsTests(unittest.TestCase):
    def test_agent_outcomes_are_persisted_by_category_and_globally(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedMemoryStore(Path(tmp) / "brain.sqlite3")
            store.record_agent_outcome(
                "codex", "coding", 1200, completed=True, verified=True
            )
            store.record_agent_outcome(
                "codex", "coding", 800, completed=True, verified=False
            )
            scoped = store.agent_metrics("coding")[0]
            global_metric = store.agent_metrics("all")[0]
            self.assertEqual(scoped["attempts"], 2)
            self.assertEqual(scoped["completed"], 2)
            self.assertEqual(scoped["verified"], 1)
            self.assertEqual(scoped["failed"], 0)
            self.assertEqual(scoped["average_ms"], 1000)
            self.assertEqual(scoped["verified_rate"], 0.5)
            self.assertEqual(global_metric["attempts"], 2)

    def test_agent_routing_uses_verified_history_when_comparable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = BrainService(
                FakeManager(root, commands=("goose", "codex")),
                database=root / "brain.sqlite3",
            )
            for _ in range(5):
                service.store.record_agent_outcome(
                    "codex", "coding", 3000, completed=True, verified=True
                )
                service.store.record_agent_outcome(
                    "goose", "coding", 3000, completed=True, verified=False
                )
            self.assertEqual(service._route("Implemente a correção do código"), "codex")
            preview = service.route_preview("Implemente a correção do código")
            self.assertEqual(preview["category"], "coding")
            self.assertEqual(preview["performance_ranking"][0]["agent_id"], "codex")

    def test_agent_routing_keeps_deterministic_fallback_without_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = BrainService(
                FakeManager(root, commands=("goose", "codex")),
                database=root / "brain.sqlite3",
            )
            self.assertEqual(service._route("Faça uma tarefa"), "goose")
            self.assertEqual(service.route_preview("Faça uma tarefa")["performance_ranking"], [])

    def test_explicit_agent_selection_is_not_overridden_by_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = BrainService(
                FakeManager(root, commands=("goose", "codex")),
                database=root / "brain.sqlite3",
            )
            for _ in range(4):
                service.store.record_agent_outcome(
                    "goose", "coding", 1000, completed=True, verified=True
                )
            self.assertEqual(service._route("Implemente código", requested="codex"), "codex")

    def test_task_category_normalizes_portuguese_accents(self):
        self.assertEqual(BrainService._task_category("Pesquise fontes primárias"), "research")
        self.assertEqual(BrainService._task_category("Execute os testes de regressão"), "testing")
        self.assertEqual(BrainService._task_category("Escreva a documentação"), "documentation")
        self.assertEqual(BrainService._task_category("Implemente esta função"), "coding")


class TaskPublicationMergeTests(unittest.TestCase):
    def test_manual_merge_accepts_task_branch_already_committed_for_github(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repository"
            root.mkdir()
            subprocess.run(["git", "-C", str(root), "init"], capture_output=True, check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(root), "config", "user.email", "test@example.invalid"], check=True)
            (root / ".gitignore").write_text(".suprema-worktrees/\n", encoding="utf-8")
            (root / "README.md").write_text("base\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
            subprocess.run(["git", "-C", str(root), "commit", "-m", "base"], capture_output=True, check=True)
            base = subprocess.run(
                ["git", "-C", str(root), "rev-parse", "HEAD"],
                capture_output=True, text=True, check=True,
            ).stdout.strip()

            task_id = "0123456789ab"
            branch = "ia-suprema/task-" + task_id
            worktree = root / ".suprema-worktrees" / task_id
            worktree.parent.mkdir(parents=True)
            subprocess.run([
                "git", "-C", str(root), "worktree", "add", "-b",
                branch, str(worktree), base,
            ], capture_output=True, check=True)
            (worktree / "feature.txt").write_text("reviewed feature\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(worktree), "add", "-A"], check=True)
            subprocess.run([
                "git", "-C", str(worktree), "-c", "user.name=IA-Suprema",
                "-c", "user.email=ia-suprema@localhost", "commit",
                "-m", "IA-Suprema task " + task_id,
            ], capture_output=True, check=True)

            service = BrainService(FakeManager(root), database=Path(tmp) / "brain.sqlite3")
            service.store.create_task({
                "id": task_id, "state": "completed", "agent_id": "codex",
                "requested_agent": "auto", "prompt": "Adicionar feature",
                "workspace": str(root), "worktree": str(worktree),
                "branch": branch, "base_sha": base,
            })
            service.store.update_task(task_id, diff_check="passed", diff="diff")

            result = service.merge_task(task_id)
            self.assertEqual(result["state"], "merged")
            self.assertEqual((root / "feature.txt").read_text(encoding="utf-8"), "reviewed feature\n")


class TaskVerificationTests(unittest.TestCase):
    def _git_review_task(self, temporary, task_id="aaaaaaaaaaaa"):
        root = Path(temporary) / "repository"
        root.mkdir()
        subprocess.run(["git", "-C", str(root), "init"], capture_output=True, check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.name", "Luma tests"], check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.email", "luma-tests@localhost"], check=True)
        (root / "README.md").write_text("base\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(root), "commit", "-m", "base"], capture_output=True, check=True)
        base = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        worktree = root / ".suprema-worktrees" / task_id
        worktree.parent.mkdir(parents=True)
        branch = "ia-suprema/task-" + task_id
        subprocess.run([
            "git", "-C", str(root), "worktree", "add", "-b", branch, str(worktree), base,
        ], capture_output=True, check=True)
        return root, worktree, base, branch

    def _review_task(self, temporary, *, reviewer_changes=False, reviewer_commits=False):
        root, worktree, base, branch = self._git_review_task(temporary)
        service = BrainService(FakeManager(root), database=Path(temporary) / "brain.sqlite3")
        task = {
            "id": "aaaaaaaaaaaa", "state": "queued", "agent_id": "goose",
            "requested_agent": "goose",
            "prompt": "[REVISÃO DE CÓDIGO — SOMENTE LEITURA]\nRevise somente o diff.",
            "workspace": str(root), "worktree": str(worktree),
            "branch": branch, "base_sha": base,
        }
        service.store.create_task(task)

        class Reviewer:
            async def run(self, prompt):
                self_prompt = prompt
                if reviewer_changes or reviewer_commits:
                    (worktree / "reviewer-change.txt").write_text(
                        "revisor modificou o código\n", encoding="utf-8"
                    )
                if reviewer_commits:
                    subprocess.run(["git", "-C", str(worktree), "add", "-A"], check=True)
                    subprocess.run([
                        "git", "-C", str(worktree), "commit", "-m", "unauthorized review change"
                    ], capture_output=True, check=True)
                return "APROVADO: revisão concluída."

        service._commands = lambda: {"goose": ("fake-goose",)}
        with patch("ia_suprema.web.brain.AgentProtocol", return_value=Reviewer()):
            asyncio.run(service._run_task(task["id"]))
        return service, task["id"]

    def test_committed_implementation_diff_is_compared_with_original_base(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, worktree, base, branch = self._git_review_task(tmp, task_id="bbbbbbbbbbbb")
            service = BrainService(FakeManager(root), database=Path(tmp) / "brain.sqlite3")
            task = {
                "id": "bbbbbbbbbbbb", "state": "queued", "agent_id": "goose",
                "requested_agent": "goose", "prompt": "Implement a committed change.",
                "workspace": str(root), "worktree": str(worktree),
                "branch": branch, "base_sha": base,
            }
            service.store.create_task(task)

            class Implementer:
                async def run(self, prompt):
                    (worktree / "implemented.txt").write_text(
                        "implementation committed\n", encoding="utf-8"
                    )
                    subprocess.run(["git", "-C", str(worktree), "add", "-A"], check=True)
                    subprocess.run([
                        "git", "-C", str(worktree), "commit", "-m", "implementation commit"
                    ], capture_output=True, check=True)
                    return "Implemented and committed."

            service._commands = lambda: {"goose": ("fake-goose",)}
            with patch("ia_suprema.web.brain.AgentProtocol", return_value=Implementer()):
                asyncio.run(service._run_task(task["id"]))

            completed = service.store.task(task["id"])
            self.assertEqual(completed["state"], "completed")
            self.assertEqual(completed["diff_check"], "passed")
            self.assertIn("implemented.txt", completed["diff"])
            self.assertIn("implementation committed", completed["diff"])

    def test_read_only_review_task_is_marked_review_only_and_cannot_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, task_id = self._review_task(tmp)
            task = service.store.task(task_id)
            self.assertEqual(task["state"], "completed")
            self.assertEqual(task["diff_check"], "review-only")
            self.assertEqual(task["diff"], "")
            with self.assertRaisesRegex(ValueError, "verificação automática falhou"):
                service.merge_task(task_id)

    def test_review_task_that_modifies_files_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, task_id = self._review_task(tmp, reviewer_changes=True)
            task = service.store.task(task_id)
            self.assertEqual(task["state"], "completed")
            self.assertIn("revisor modificou arquivos", task["diff_check"])
            self.assertIn("reviewer-change.txt", task["diff"])
            with self.assertRaisesRegex(ValueError, "verificação automática falhou"):
                service.merge_task(task_id)

    def test_review_task_that_commits_files_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            service, task_id = self._review_task(tmp, reviewer_commits=True)
            task = service.store.task(task_id)
            self.assertEqual(task["state"], "completed")
            self.assertIn("criou commits", task["diff_check"])
            self.assertIn("reviewer-change.txt", task["diff"])
            with self.assertRaisesRegex(ValueError, "verificação automática falhou"):
                service.merge_task(task_id)

    def _worktree(self, root):
        worktree = Path(root) / "worktree"
        (worktree / "ia_suprema").mkdir(parents=True)
        (worktree / "ia_suprema" / "agent.py").write_text("# Luma\\n", encoding="utf-8")
        (worktree / "tests").mkdir()
        (worktree / ".github" / "workflows").mkdir(parents=True)
        (worktree / ".github" / "workflows" / "tests.yml").write_text("name: tests\\n", encoding="utf-8")
        (worktree / "scripts").mkdir()
        (worktree / "scripts" / "check.sh").write_text("#!/bin/bash\\n", encoding="utf-8")
        return worktree

    def test_ia_suprema_task_runs_compile_shell_and_unit_checks(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            worktree = self._worktree(tmp)
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            with patch("ia_suprema.research._ensure_no_publish_secrets"), \
                 patch("ia_suprema.web.brain.shutil.which", side_effect=lambda name: {
                     "bwrap": "/usr/bin/bwrap", "bash": "/usr/bin/bash",
                 }.get(name)), \
                 patch("ia_suprema.web.brain.subprocess.run", return_value=SimpleNamespace(
                     returncode=0, stdout="Ran 4 tests\\nOK", stderr="",
                 )) as run:
                passed, summary = service._run_ia_suprema_checks(worktree)
            self.assertTrue(passed)
            self.assertIn("Compilação Python: PASSOU", summary)
            self.assertIn("Sintaxe shell: check.sh: PASSOU", summary)
            self.assertIn("Testes unitários: PASSOU", summary)
            sandbox_calls = [call for call in run.call_args_list
                             if call.args and call.args[0][0] == "/usr/bin/bwrap"]
            self.assertEqual(len(sandbox_calls), 3)
            self.assertTrue(all("--unshare-all" in call.args[0] for call in sandbox_calls))
            self.assertTrue(all("--clearenv" in call.args[0] for call in sandbox_calls))

    def test_ia_suprema_task_verification_blocks_failed_tests(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            worktree = self._worktree(tmp)
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            outcomes = [
                *[SimpleNamespace(returncode=0, stdout="", stderr="") for _ in range(7)],
                SimpleNamespace(returncode=1, stdout="FAILED (failures=1)", stderr=""),
            ]
            with patch("ia_suprema.research._ensure_no_publish_secrets"), \
                 patch("ia_suprema.web.brain.shutil.which", side_effect=lambda name: {
                     "bwrap": "/usr/bin/bwrap", "bash": "/usr/bin/bash",
                 }.get(name)), \
                 patch("ia_suprema.web.brain.subprocess.run", side_effect=outcomes):
                passed, summary = service._run_ia_suprema_checks(worktree)
            self.assertFalse(passed)
            self.assertIn("Testes unitários: FALHOU", summary)

    def test_ia_suprema_verification_fails_closed_without_bubblewrap(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            worktree = self._worktree(tmp)
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            with patch("ia_suprema.web.brain.shutil.which", return_value=None), \
                 patch("ia_suprema.web.brain.subprocess.run") as run:
                passed, summary = service._run_ia_suprema_checks(worktree)
            self.assertFalse(passed)
            self.assertIn("Bubblewrap não está instalado", summary)
            run.assert_not_called()

    def test_other_projects_are_not_run_with_assumed_test_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            self.assertIsNone(service._run_ia_suprema_checks(Path(tmp)))


class AgentProtocolProbeTests(unittest.TestCase):
    def test_acp_terminal_capability_is_a_boolean_and_tracks_bubblewrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            async def exercise():
                protocol = AgentProtocol(
                    ("fake-goose",), Path(tmp), "goose",
                    event=lambda *_args: None,
                    permission=AsyncPermissionRejector(),
                )
                protocol._start = AsyncMock()
                protocol._request = AsyncMock(side_effect=[{}, {"sessionId": "session-id"}])
                protocol._send = AsyncMock()
                protocol._stop = AsyncMock()
                with patch("ia_suprema.web.brain.shutil.which", return_value="/usr/bin/bwrap"):
                    await protocol.probe(timeout_seconds=8)
                return protocol

            protocol = asyncio.run(exercise())
        initialize = protocol._request.await_args_list[0].args[1]
        self.assertIs(initialize["clientCapabilities"]["terminal"], True)
        self.assertNotIn("fs", initialize["clientCapabilities"])

    def test_read_only_terminal_runs_commands_inside_read_only_workspace_sandbox(self):
        class FakeStream:
            def __init__(self):
                self.chunks = [b"uid=0(root)\\n", b""]
            async def read(self, _size):
                await asyncio.sleep(0)
                return self.chunks.pop(0)

        class FakeProcess:
            def __init__(self):
                self.pid = 12345
                self.returncode = 0
                self.stdout = FakeStream()
            async def wait(self):
                return self.returncode
            def terminate(self):
                self.returncode = -15
            def kill(self):
                self.returncode = -9

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            protocol = AgentProtocol(
                ("fake-goose",), root, "goose",
                event=lambda *_args: None,
                permission=AsyncPermissionRejector(),
            )
            protocol.session_id = "session-id"
            protocol.read_only = True
            process = FakeProcess()

            async def exercise():
                with patch("ia_suprema.web.brain.shutil.which", return_value="/usr/bin/bwrap"), \
                     patch("ia_suprema.web.brain.asyncio.create_subprocess_exec", new=AsyncMock(return_value=process)) as spawn:
                    created = await protocol._terminal_request("terminal/create", {
                        "sessionId": "session-id", "command": "sudo",
                        "args": ["-n", "id"], "cwd": str(root),
                    })
                    await protocol.terminals[created["terminalId"]]["reader"]
                    output = await protocol._terminal_request("terminal/output", {
                        "sessionId": "session-id", "terminalId": created["terminalId"],
                    })
                    await protocol._terminal_request("terminal/release", {
                        "sessionId": "session-id", "terminalId": created["terminalId"],
                    })
                    return spawn, output

            spawn, output = asyncio.run(exercise())
        argv = list(spawn.await_args.args)
        self.assertIn("--unshare-all", argv)
        self.assertIn("--ro-bind", argv)
        self.assertIn(["--ro-bind", str(root), "/tmp/luma-workspace"], [
            argv[index:index + 3] for index in range(len(argv) - 2)
        ])
        self.assertNotIn(["--bind", str(root), "/tmp/luma-workspace"], [
            argv[index:index + 3] for index in range(len(argv) - 2)
        ])
        self.assertIn("sudo", argv)
        self.assertEqual(argv[-3:], ["sudo", "-n", "id"])
        self.assertIn("uid=0(root)", output["output"])

    def test_terminal_refuses_working_directories_outside_the_task_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "worktree"
            root.mkdir()
            protocol = AgentProtocol(
                ("fake-goose",), root, "goose",
                event=lambda *_args: None,
                permission=AsyncPermissionRejector(),
            )
            protocol.session_id = "session-id"

            async def exercise():
                with patch("ia_suprema.web.brain.shutil.which", return_value="/usr/bin/bwrap"), \
                     patch("ia_suprema.web.brain.asyncio.create_subprocess_exec", new=AsyncMock()) as spawn:
                    with self.assertRaisesRegex(ValueError, "só pode acessar o worktree"):
                        await protocol._terminal_request("terminal/create", {
                            "sessionId": "session-id", "command": "whoami",
                            "cwd": str(Path(tmp)),
                        })
                    spawn.assert_not_awaited()

            asyncio.run(exercise())

    def test_acp_probe_initializes_and_opens_session_without_submitting_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            async def exercise():
                protocol = AgentProtocol(
                    ("fake-goose",), Path(tmp), "goose",
                    event=lambda *_args: None,
                    permission=AsyncPermissionRejector(),
                )
                protocol._start = AsyncMock()
                protocol._request = AsyncMock(side_effect=[{}, {"sessionId": "session-id"}])
                protocol._send = AsyncMock()
                protocol._stop = AsyncMock()
                result = await protocol.probe(timeout_seconds=8)
                return protocol, result

            protocol, result = asyncio.run(exercise())
        self.assertEqual(result, {"agent_id": "goose", "protocol": "ACP", "ready": "true"})
        calls = [call.args[0] for call in protocol._request.await_args_list]
        self.assertEqual(calls, ["initialize", "session/new"])
        self.assertNotIn("session/prompt", calls)
        protocol._stop.assert_awaited_once()

    def test_codex_probe_initializes_and_opens_thread_without_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            async def exercise():
                protocol = AgentProtocol(
                    ("fake-codex", "app-server"), Path(tmp), "codex",
                    event=lambda *_args: None,
                    permission=AsyncPermissionRejector(),
                )
                protocol._start = AsyncMock()
                protocol._request = AsyncMock(side_effect=[{}, {"thread": {"id": "thread-id"}}])
                protocol._send = AsyncMock()
                protocol._stop = AsyncMock()
                result = await protocol.probe(timeout_seconds=8)
                return protocol, result

            protocol, result = asyncio.run(exercise())
        self.assertEqual(result, {
            "agent_id": "codex", "protocol": "Codex App Server", "ready": "true",
        })
        calls = [call.args[0] for call in protocol._request.await_args_list]
        self.assertEqual(calls, ["initialize", "thread/start"])
        self.assertNotIn("turn/start", calls)
        protocol._stop.assert_awaited_once()

    def test_probe_cleanup_runs_when_provider_handshake_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            async def exercise():
                protocol = AgentProtocol(
                    ("fake-goose",), Path(tmp), "goose",
                    event=lambda *_args: None,
                    permission=AsyncPermissionRejector(),
                )
                protocol._start = AsyncMock()
                protocol._request = AsyncMock(side_effect=RuntimeError("login required"))
                protocol._send = AsyncMock()
                protocol._stop = AsyncMock()
                with self.assertRaisesRegex(RuntimeError, "login required"):
                    await protocol.probe(timeout_seconds=8)
                protocol._stop.assert_awaited_once()

            asyncio.run(exercise())


class AsyncPermissionRejector:
    async def __call__(self, _agent, method, _params):
        if method == "session/request_permission":
            return {"outcome": "cancelled"}
        return {"decision": "decline"}


class RoutingTests(unittest.TestCase):
    def test_probe_agents_distinguishes_installed_from_handshake_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            service._commands = lambda: {"goose": ("goose",), "codex": ("codex",)}

            class FakeProtocol:
                def __init__(self, command, cwd, agent, event, permission):
                    self.agent = agent

                async def probe(self, timeout_seconds=25):
                    if self.agent == "codex":
                        raise RuntimeError("provider login missing")
                    return {"ready": "true"}

            async def exercise():
                with patch("ia_suprema.web.brain.AgentProtocol", FakeProtocol):
                    return await service.probe_agents(timeout_seconds=5)

            rows = {item["id"]: item for item in asyncio.run(exercise())}
        self.assertTrue(rows["goose"]["installed"])
        self.assertTrue(rows["goose"]["ready"])
        self.assertEqual(rows["goose"]["status"], "ready")
        self.assertTrue(rows["codex"]["installed"])
        self.assertFalse(rows["codex"]["ready"])
        self.assertEqual(rows["codex"]["status"], "unavailable")
        self.assertFalse(rows["copilot"]["installed"])
        self.assertFalse(rows["copilot"]["ready"])

    def test_probe_agents_obeys_two_process_concurrency_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            service._commands = lambda: {
                name: (name,) for name in ("goose", "codex", "copilot", "kiro", "antigravity")
            }
            tracker = {"active": 0, "maximum": 0}

            class FakeProtocol:
                def __init__(self, command, cwd, agent, event, permission):
                    pass

                async def probe(self, timeout_seconds=25):
                    tracker["active"] += 1
                    tracker["maximum"] = max(tracker["maximum"], tracker["active"])
                    await asyncio.sleep(0.01)
                    tracker["active"] -= 1
                    return {"ready": "true"}

            async def exercise():
                with patch("ia_suprema.web.brain.AgentProtocol", FakeProtocol):
                    return await service.probe_agents(timeout_seconds=5)

            rows = asyncio.run(exercise())
        self.assertEqual(len(rows), 5)
        self.assertEqual(tracker["maximum"], 2)

    def test_default_service_runs_at_most_two_agents_concurrently(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
            self.assertEqual(service.semaphore._value, 2)
            constrained = BrainService(
                FakeManager(tmp), database=Path(tmp) / "other.sqlite3", max_parallel=1
            )
            self.assertEqual(constrained.semaphore._value, 1)

    def test_fallback_prefers_goose(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp), database=Path(tmp)/"brain.sqlite3")
            self.assertEqual(service._route("Revise o código"), "goose")

    def test_explicit_agent_requires_supported_installed_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            service = BrainService(FakeManager(tmp, commands=("goose",)),
                                   database=Path(tmp)/"brain.sqlite3")
            self.assertEqual(service._route("Tarefa", "goose"), "goose")
            with self.assertRaises(ValueError):
                service._route("Tarefa", "devin")

    def test_read_only_research_task_rejects_mutating_provider_approvals(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
                service.store.create_task({
                    "id": "abcdef123456", "state": "running", "agent_id": "goose",
                    "requested_agent": "goose",
                    "prompt": "[EQUIPE DE PESQUISA — SOMENTE LEITURA] investigar",
                    "workspace": tmp, "worktree": tmp, "branch": "branch", "base_sha": "sha",
                })
                result = await service._permission(
                    "abcdef123456", "goose", "item/fileChange/requestApproval", {},
                )
                self.assertEqual(result, {"decision": "decline"})
                self.assertEqual(service.pending, {})
                self.assertEqual(
                    service.store.events("abcdef123456")[-1]["kind"],
                    "read_only_permission_rejected",
                )
        asyncio.run(scenario())

    def test_permission_requires_an_advertised_one_time_option(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                service = BrainService(FakeManager(tmp), database=Path(tmp)/"brain.sqlite3")
                service.store.create_task({"id":"t1","state":"running","agent_id":"goose",
                    "requested_agent":"auto","prompt":"teste","workspace":tmp,
                    "worktree":tmp,"branch":"b","base_sha":"sha"})
                pending = asyncio.create_task(service._permission("t1","goose",
                    "session/request_permission", {"options":[
                        {"optionId":"once","name":"Permitir uma vez","kind":"allow_once"},
                        {"optionId":"always","name":"Permitir sempre","kind":"allow_always"},
                        {"optionId":"deny","name":"Recusar","kind":"reject_once"}]}))
                while not service.pending:
                    await asyncio.sleep(0)
                pid = next(iter(service.pending))
                with self.assertRaises(ValueError):
                    service.resolve_permission("t1", pid, "always")
                service.resolve_permission("t1", pid, "once")
                self.assertEqual(await pending, {"outcome":"selected","optionId":"once"})
        asyncio.run(scenario())


    def test_permission_without_allow_once_and_reject_once_is_cancelled(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as tmp:
                service = BrainService(FakeManager(tmp), database=Path(tmp) / "brain.sqlite3")
                service.store.create_task({
                    "id": "0123456789ab", "state": "running", "agent_id": "goose",
                    "requested_agent": "goose", "prompt": "teste", "workspace": tmp,
                    "worktree": tmp, "branch": "branch", "base_sha": "sha",
                })
                result = await service._permission(
                    "0123456789ab", "goose", "session/request_permission",
                    {"options": [
                        {"optionId": "always", "name": "Permitir sempre", "kind": "allow_always"},
                    ]},
                )
                self.assertEqual(result, {"outcome": "cancelled"})
                self.assertEqual(service.store.pending_permissions("0123456789ab"), [])
                events = service.store.events("0123456789ab")
                self.assertEqual(events[-1]["kind"], "permission_unavailable")
        asyncio.run(scenario())



class MissionResumeRequestStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SharedMemoryStore(Path(self.temp.name) / "brain.sqlite3")
        self.mission = self.store.create_mission(
            "Retomar do celular",
            [{"title": "Implementação", "prompt": "Implemente com testes.", "kind": "implementation"}],
        )
        self.store.update_mission(self.mission["id"], state="paused")

    def test_mobile_resume_request_is_idempotent_and_does_not_execute(self):
        first = self.store.create_mission_resume_request(self.mission["id"])
        second = self.store.create_mission_resume_request(self.mission["id"])
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["state"], "pending")
        self.assertEqual(first["mission_state"], "paused")
        pending = self.store.pending_mission_resume_request()
        self.assertEqual(pending["id"], first["id"])
        self.assertEqual(self.store.mission(self.mission["id"])["state"], "paused")

    def test_request_transitions_require_terminal_approval_and_are_recoverable(self):
        request = self.store.create_mission_resume_request(self.mission["id"])
        running = self.store.update_mission_resume_request(request["id"], "running")
        self.assertEqual(running["state"], "running")
        self.assertIsNone(self.store.pending_mission_resume_request())

        # A server restart pauses the mission and re-queues an in-progress approval.
        self.store.recover()
        pending = self.store.pending_mission_resume_request()
        self.assertEqual(pending["id"], request["id"])
        self.assertEqual(pending["state"], "pending")

        rejected = self.store.update_mission_resume_request(
            request["id"], "rejected", error="Recusada no terminal."
        )
        self.assertEqual(rejected["state"], "rejected")
        self.assertIsNone(self.store.pending_mission_resume_request())

    def test_completed_or_running_mission_cannot_receive_resume_request(self):
        self.store.update_mission(self.mission["id"], state="running")
        with self.assertRaisesRegex(ValueError, "em execução"):
            self.store.create_mission_resume_request(self.mission["id"])
        self.store.update_mission(self.mission["id"], state="completed")
        with self.assertRaisesRegex(ValueError, "concluída"):
            self.store.create_mission_resume_request(self.mission["id"])


    def test_concurrent_resume_requests_create_only_one_active_request(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            requests = list(pool.map(
                self.store.create_mission_resume_request,
                [self.mission["id"]] * 8,
            ))
        self.assertEqual(len({item["id"] for item in requests}), 1)
        self.assertEqual(self.store.pending_mission_resume_request()["id"], requests[0]["id"])

    def test_request_state_machine_rejects_skipped_transitions(self):
        request = self.store.create_mission_resume_request(self.mission["id"])
        with self.assertRaisesRegex(ValueError, "Transição inválida"):
            self.store.update_mission_resume_request(request["id"], "completed")
        self.store.update_mission_resume_request(request["id"], "running")
        with self.assertRaisesRegex(ValueError, "Transição inválida"):
            self.store.update_mission_resume_request(request["id"], "rejected")



class MissionStartRequestStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SharedMemoryStore(Path(self.temp.name) / "brain.sqlite3")
        self.goal = "Criar um aplicativo de estudos com calendário e testes"

    def test_mobile_goal_request_is_idempotent_and_persisted(self):
        first = self.store.create_mission_start_request(self.goal)
        second = self.store.create_mission_start_request("  " + self.goal + "  ")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["state"], "pending")
        self.assertEqual(self.store.pending_mission_start_request()["id"], first["id"])
        reopened = SharedMemoryStore(Path(self.temp.name) / "brain.sqlite3")
        self.assertEqual(reopened.pending_mission_start_request()["goal"], self.goal)

    def test_goal_requests_are_deduplicated_under_concurrent_mobile_submissions(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            requests = list(pool.map(
                self.store.create_mission_start_request,
                [self.goal] * 8,
            ))
        self.assertEqual(len({item["id"] for item in requests}), 1)
        self.assertEqual(self.store.pending_mission_start_request()["id"], requests[0]["id"])

    def test_planning_failure_and_rejection_are_terminal_states(self):
        request = self.store.create_mission_start_request(self.goal)
        running = self.store.update_mission_start_request(request["id"], "running")
        self.assertEqual(running["state"], "running")
        self.assertIsNone(self.store.pending_mission_start_request())
        failed = self.store.update_mission_start_request(
            request["id"], "failed", error="Planejador local indisponível."
        )
        self.assertEqual(failed["state"], "failed")
        retry = self.store.create_mission_start_request(self.goal)
        self.assertNotEqual(retry["id"], request["id"])
        rejected = self.store.update_mission_start_request(
            retry["id"], "rejected", error="Recusada no terminal."
        )
        self.assertEqual(rejected["state"], "rejected")

    def test_mission_and_mobile_request_are_linked_atomically(self):
        request = self.store.create_mission_start_request(self.goal)
        self.store.update_mission_start_request(request["id"], "running")
        mission = self.store.create_mission(
            self.goal,
            [{
                "title": "Implementar",
                "prompt": "Implemente e teste o aplicativo.",
                "kind": "implementation",
                "depends_on": [],
            }],
            start_request_id=request["id"],
        )
        linked = self.store.mission_start_request(request["id"])
        self.assertEqual(linked["state"], "created")
        self.assertEqual(linked["mission_id"], mission["id"])
        self.assertEqual(self.store.mission(mission["id"])["state"], "queued")
        self.assertIsNone(self.store.pending_mission_start_request())

        # Recovery after creation keeps the mission/request link and never queues
        # a second copy of the same objective.
        self.store.recover()
        recovered = self.store.mission_start_request(request["id"])
        self.assertEqual(recovered["state"], "created")
        self.assertEqual(recovered["mission_id"], mission["id"])
        self.assertEqual(len(self.store.missions()), 1)

    def test_atomic_link_failure_rolls_back_the_new_mission(self):
        request = self.store.create_mission_start_request(self.goal)
        with self.assertRaisesRegex(ValueError, "não está em execução"):
            self.store.create_mission(
                self.goal,
                [{
                    "title": "Implementar", "prompt": "Implemente e teste.",
                    "kind": "implementation", "depends_on": [],
                }],
                start_request_id=request["id"],
            )
        self.assertEqual(self.store.missions(), [])
        self.assertEqual(self.store.mission_start_request(request["id"])["state"], "pending")


    def test_stale_unlinked_planning_request_is_requeued_after_lease_expiry(self):
        import sqlite3
        request = self.store.create_mission_start_request(self.goal)
        self.store.update_mission_start_request(request["id"], "running")
        with sqlite3.connect(self.store.database) as db:
            db.execute(
                "UPDATE mission_start_requests SET updated_at=? WHERE id=?",
                ("2000-01-01 00:00:00", request["id"]),
            )
        pending = self.store.pending_mission_start_request()
        self.assertEqual(pending["id"], request["id"])
        self.assertEqual(pending["state"], "pending")
        self.assertIn("cinco minutos", pending["error"])

    def test_invalid_goal_and_request_transitions_are_rejected(self):
        with self.assertRaises(ValueError):
            self.store.create_mission_start_request(" ")
        with self.assertRaises(ValueError):
            self.store.create_mission_start_request("x" * 4001)
        request = self.store.create_mission_start_request(self.goal)
        with self.assertRaisesRegex(ValueError, "Transição inválida"):
            self.store.update_mission_start_request(request["id"], "created")
        self.store.update_mission_start_request(request["id"], "running")
        with self.assertRaisesRegex(ValueError, "Transição inválida"):
            self.store.update_mission_start_request(request["id"], "rejected")


if __name__ == "__main__":
    unittest.main()
