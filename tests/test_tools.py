import hashlib
import json
import stat
import tempfile
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from ia_suprema.config import Settings
from ia_suprema.memory import ConversationMemory
import ia_suprema.tools as tools_module
from ia_suprema.tools import SafetyError, TOOL_CATALOG, ToolExecutor

class ToolSecurityTests(unittest.TestCase):

    def test_full_home_access_includes_the_user_home_as_a_root(self):
        tools = ToolExecutor(Settings(approved_roots=[], full_home_access=True))
        self.assertIn(Path.home().resolve(), tools._roots())

    def test_nested_approved_roots_are_not_duplicated_under_home_access(self):
        home = Path.home().resolve()
        nested = home / "Documents"
        if not nested.is_dir():
            self.skipTest("A pasta Documents não existe neste ambiente de teste.")
        tools = ToolExecutor(Settings(approved_roots=[str(nested)], full_home_access=True))
        roots = tools._roots()
        self.assertEqual(roots.count(home), 1)
        self.assertNotIn(nested, roots)

    def test_open_application_maps_breve_to_brave_executable(self):
        with patch.object(tools_module.shutil, "which", side_effect=lambda name: "/usr/bin/brave" if name == "brave" else None):
            with patch.object(self.tools, "_spawn_external") as launch:
                result = self.tools._tool_open_application("Brevê")
        launch.assert_called_once_with(["/usr/bin/brave"], label="brave")
        self.assertIn("Brave", result)
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.tools = ToolExecutor(Settings(approved_roots=[str(self.root)], full_home_access=False))

    def tearDown(self):
        self.temp.cleanup()


    def test_inspect_self_reports_real_installation_state_without_credentials(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        tools = ToolExecutor(Settings(full_home_access=False), memory)
        result = json.loads(tools.execute("inspect_self", {}))
        self.assertEqual(result["identity"], "Luma — agente local e cérebro principal da IA-Suprema")
        self.assertEqual(result["interface_in_use"], "terminal TUI (entrada oficial: luma)")
        self.assertIn("inspect_self", result["available_tools"])
        self.assertIn("list_available_agents", result["available_tools"])
        self.assertNotIn("luma-internal-token", json.dumps(result, ensure_ascii=False))

    def test_agent_inventory_distinguishes_detected_clis_from_delegation_connectors(self):
        fake_manager = Mock()
        fake_manager.catalog.return_value = [
            {
                "id": "codex", "name": "Codex", "installed": True, "executable": "/usr/bin/codex",
                "capabilities": ["coding", "test_execution"],
                "limitations": ["Login é verificado no início da tarefa."],
                "cost_model": "account_plan_or_usage", "cost_note": "Plano/conta; preço exato não consultado.",
            },
            {
                "id": "claude", "name": "Claude Code", "installed": True, "executable": "/usr/bin/claude",
                "capabilities": ["coding"], "limitations": ["CLI sem conector neste fluxo."],
                "cost_model": "account_plan_or_usage", "cost_note": "Plano/conta; preço não consultado.",
            },
        ]
        fake_manager._find_executable.side_effect = lambda name: (
            "/usr/bin/" + name if name == "codex" else None
        )
        with patch("ia_suprema.web.agents.AgentManager", return_value=fake_manager):
            self.tools.task_submitter = lambda *_args: {}
            self.tools.task_reader = lambda *_args: {}
            self.tools.task_waiter = lambda *_args, **_kwargs: {}
            self.tools.task_permission_handler = lambda *_args: False
            report = json.loads(self.tools.execute("list_available_agents", {}))
        agents = {item["id"]: item for item in report["detected_agents"]}
        self.assertTrue(agents["codex"]["usable_for_task_delegation"])
        self.assertEqual(agents["codex"]["authentication_status"], "not_checked")
        self.assertFalse(agents["codex"]["connector_handshake_verified"])
        self.assertEqual(agents["codex"]["capabilities"], ["coding", "test_execution"])
        self.assertEqual(agents["codex"]["cost_model"], "account_plan_or_usage")
        self.assertIn("preço exato não consultado", agents["codex"]["cost_note"])
        self.assertTrue(agents["claude"]["limitations"])
        self.assertTrue(agents["claude"]["installed"])
        self.assertFalse(agents["claude"]["usable_for_task_delegation"])

    def test_delegate_task_transmits_context_and_returns_the_agent_result(self):
        task_id = "0123456789ab"
        handoff = (
            "[PACOTE DE CONTEXTO DA LUMA]\n"
            "OBJETIVO: revisar a implementação\n"
            "CONTEXTO: decisão anterior preserva a TUI\n"
            "CRITÉRIOS: relatar testes e limitações"
        )
        self.tools.task_submitter = Mock(return_value={
            "task": {"id": task_id, "state": "queued"},
        })
        self.tools.task_reader = Mock(return_value={"id": task_id, "state": "queued"})
        self.tools.task_waiter = Mock(return_value={
            "id": task_id,
            "state": "completed",
            "agent_id": "codex",
            "branch": "ia-suprema/task-" + task_id,
            "result": "A implementação foi revisada e os testes passaram.",
            "diff_check": "passed",
            "diff": "diff --git a/example.py b/example.py",
        })
        self.tools.task_permission_handler = lambda _permission: False

        result = json.loads(self.tools.execute("delegate_code_task", {
            "prompt": handoff,
            "agent_id": "codex",
        }))

        self.tools.task_submitter.assert_called_once_with(handoff, "codex")
        self.tools.task_waiter.assert_called_once()
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["agent_id"], "codex")
        self.assertEqual(result["diff_check"], "passed")
        self.assertIn("testes passaram", result["result"])

    def test_integrate_delegated_task_requires_completed_verified_task(self):
        task_id = "0123456789ab"
        self.tools.task_reader = lambda _requested: {
            "id": task_id, "state": "completed", "diff_check": "passed",
            "branch": "ia-suprema/task-" + task_id,
        }
        self.tools.task_merger = lambda _requested: {"id": task_id, "state": "merged"}
        self.tools.validate("integrate_delegated_task", {"task_id": task_id})
        self.tools.task_reader = lambda _requested: {
            "id": task_id, "state": "completed", "diff_check": "failed",
            "branch": "ia-suprema/task-" + task_id,
        }
        with self.assertRaisesRegex(SafetyError, "verificação independente"):
            self.tools.validate("integrate_delegated_task", {"task_id": task_id})

    def test_path_inside_root(self):
        self.assertEqual(self.tools.resolve_path("note.txt"), self.root / "note.txt")

    def test_outside_path_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.resolve_path("/etc/passwd")

    def test_missing_file_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.resolve_path("missing.txt", must_exist=True)

    def test_create_never_overwrites(self):
        target = self.root / "note.txt"
        target.write_text("original", encoding="utf-8")
        with self.assertRaises(SafetyError):
            self.tools.execute("create_file", {"path": str(target), "content": "new"})
        self.assertEqual(target.read_text(encoding="utf-8"), "original")

    def test_analyze_memory_is_read_only_and_needs_no_approved_folder(self):
        tools = ToolExecutor(Settings(approved_roots=[]))
        with patch("ia_suprema.tools.analyze_memory_usage", return_value="DIAGNÓSTICO DE MEMÓRIA"):
            result = tools.execute("analyze_memory", {})
        self.assertEqual(result, "DIAGNÓSTICO DE MEMÓRIA")
        with self.assertRaises(SafetyError):
            tools.validate("analyze_memory", {"path": "/home"})

    def test_local_time_tool_returns_computer_date_and_time(self):
        result = self.tools.execute("get_local_time", {})
        self.assertRegex(result, r"^Agora são \d{2}h\d{2}\. Hoje é ")
        self.assertRegex(result, r"\bde \d{4}\.$")

    def test_local_time_tool_rejects_arguments(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("get_local_time", {"timezone": "UTC"})

    def test_inspect_desktop_requires_explicit_permission(self):
        tools = ToolExecutor(Settings(approved_roots=[], desktop_access_enabled=False))
        with self.assertRaisesRegex(SafetyError, "acesso visual ao desktop está desativado"):
            tools.execute("inspect_desktop", {})

    def test_inspect_desktop_returns_accessibility_snapshot_when_enabled(self):
        with patch("ia_suprema.tools.inspect_accessible_desktop", return_value="JANELAS ATIVAS") as inspect:
            tools = ToolExecutor(Settings(approved_roots=[], desktop_access_enabled=True))
            self.assertEqual(tools.execute("inspect_desktop", {}), "JANELAS ATIVAS")
        inspect.assert_called_once_with()

    def test_luma_cannot_edit_its_own_repository_directly(self):
        import subprocess
        repository = self.root / "IA-Suprema"
        (repository / "ia_suprema").mkdir(parents=True)
        (repository / "ia_suprema" / "agent.py").write_text("# Luma\\n", encoding="utf-8")
        (repository / "pyproject.toml").write_text("[project]\\nname='ia-suprema'\\n", encoding="utf-8")
        subprocess.run(["git", "init", str(repository)], capture_output=True, check=True)
        with self.assertRaisesRegex(SafetyError, "worktree isolado"):
            self.tools.validate("create_file", {
                "path": str(repository / "new_module.py"), "content": "pass\\n",
            })

    def test_luma_can_edit_its_own_repository_inside_task_worktree(self):
        import subprocess
        repository = self.root / "IA-Suprema"
        (repository / "ia_suprema").mkdir(parents=True)
        (repository / "ia_suprema" / "agent.py").write_text("# Luma\\n", encoding="utf-8")
        (repository / "pyproject.toml").write_text("[project]\\nname='ia-suprema'\\n", encoding="utf-8")
        subprocess.run(["git", "init", str(repository)], capture_output=True, check=True)
        subprocess.run([
            "git", "-C", str(repository), "-c", "user.name=Test", "-c",
            "user.email=test@example.invalid", "add", "-A",
        ], capture_output=True, check=True)
        subprocess.run([
            "git", "-C", str(repository), "-c", "user.name=Test", "-c",
            "user.email=test@example.invalid", "commit", "-m", "initial",
        ], capture_output=True, check=True)
        worktrees = repository / ".suprema-worktrees"
        worktrees.mkdir()
        worktree = worktrees / "task-test"
        subprocess.run([
            "git", "-C", str(repository), "worktree", "add", "-b",
            "ia-suprema/task-test", str(worktree), "HEAD",
        ], capture_output=True, check=True)
        self.tools.validate("create_file", {
            "path": str(worktree / "new_module.py"), "content": "pass\\n",
        })

    def test_github_push_requires_a_completed_verified_task_and_exact_worktree(self):
        from pathlib import Path
        task_id = "0123456789ab"
        worktree = self.root / ".suprema-worktrees" / task_id
        worktree.mkdir(parents=True)
        branch = "ia-suprema/task-" + task_id
        self.tools.task_reader = lambda requested: {
            "id": requested, "state": "completed", "diff_check": "passed",
            "branch": branch, "worktree": str(worktree), "workspace": str(self.root),
        }
        self.tools.validate("github_push_branch", {
            "path": str(worktree), "branch": branch,
            "repo": "Myrroth/IA-Suprema", "task_id": task_id,
        })

    def test_github_push_rejects_unverified_tasks(self):
        from pathlib import Path
        task_id = "0123456789ab"
        worktree = self.root / ".suprema-worktrees" / task_id
        worktree.mkdir(parents=True)
        branch = "ia-suprema/task-" + task_id
        self.tools.task_reader = lambda requested: {
            "id": requested, "state": "completed", "diff_check": "failed",
            "branch": branch, "worktree": str(worktree), "workspace": str(self.root),
        }
        with self.assertRaisesRegex(SafetyError, "verificação independente"):
            self.tools.validate("github_push_branch", {
                "path": str(worktree), "branch": branch,
                "repo": "Myrroth/IA-Suprema", "task_id": task_id,
            })

    def test_github_push_rejects_a_path_that_is_not_the_registered_worktree(self):
        task_id = "0123456789ab"
        worktree = self.root / ".suprema-worktrees" / task_id
        worktree.mkdir(parents=True)
        other = self.root / "other-worktree"
        other.mkdir()
        branch = "ia-suprema/task-" + task_id
        self.tools.task_reader = lambda requested: {
            "id": requested, "state": "completed", "diff_check": "passed",
            "branch": branch, "worktree": str(worktree), "workspace": str(self.root),
        }
        with self.assertRaisesRegex(SafetyError, "exatamente o worktree"):
            self.tools.validate("github_push_branch", {
                "path": str(other), "branch": branch,
                "repo": "Myrroth/IA-Suprema", "task_id": task_id,
            })

    def test_project_context_detects_github_origin_without_exposing_credentials(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        remote = "https://x-access-token:secret-value@github.com/Myrroth/IA-Suprema.git\n"
        with patch("ia_suprema.tools.subprocess.run", return_value=SimpleNamespace(
            returncode=0, stdout=remote, stderr="",
        )):
            context = self.tools.project_context()
        self.assertIn("Myrroth/IA-Suprema", context)
        self.assertNotIn("secret-value", context)

    def test_unlisted_tool_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.execute("run_shell", {"command": "echo nope"})

    def test_safe_command_allowlist(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("run_safe_command", {"command": "rm", "path": str(self.root)})

    def test_extra_arguments_blocked(self):
        with self.assertRaises(SafetyError):
            self.tools.validate("open_terminal", {"path": str(self.root), "shell": "bash"})

    def test_read_file_can_return_a_line_range(self):
        target = self.root / "sample.py"
        target.write_text("one\ntwo\nthree\n", encoding="utf-8")
        result = self.tools.execute("read_file", {
            "path": str(target), "start_line": "2", "end_line": "2"
        })
        self.assertIn("Linhas 2-2", result)
        self.assertIn("2: two", result)
        self.assertNotIn("1: one", result)

    def test_edit_text_replaces_one_exact_occurrence_and_creates_backup(self):
        target = self.root / "source.py"
        target.write_text("answer = 41\n", encoding="utf-8")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        result = self.tools.execute("edit_text", {
            "path": str(target),
            "find_text": "answer = 41",
            "replacement_text": "answer = 42",
            "expected_sha256": digest,
        })
        self.assertEqual(target.read_text(encoding="utf-8"), "answer = 42\n")
        self.assertIn("Backup:", result)

    def test_edit_text_preserves_crlf_and_raw_hash(self):
        target = self.root / "windows-style.py"
        original = b"answer = 41\r\n"
        target.write_bytes(original)
        digest = hashlib.sha256(original).hexdigest()
        result = self.tools.execute("edit_text", {
            "path": str(target), "find_text": "answer = 41",
            "replacement_text": "answer = 42", "expected_sha256": digest,
        })
        self.assertEqual(target.read_bytes(), b"answer = 42\r\n")
        backup_path = Path(result.split("Backup: ", 1)[1])
        self.assertEqual(backup_path.read_bytes(), original)

    def test_edit_text_refuses_ambiguous_replacement(self):
        target = self.root / "source.py"
        target.write_text("x = 1\nx = 1\n", encoding="utf-8")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        with self.assertRaises(SafetyError):
            self.tools.execute("edit_text", {
                "path": str(target), "find_text": "x = 1",
                "replacement_text": "x = 2", "expected_sha256": digest,
            })
        self.assertEqual(target.read_text(encoding="utf-8"), "x = 1\nx = 1\n")

    def test_edit_text_backup_names_do_not_collide(self):
        target = self.root / "repeat.py"
        target.write_text("value = 1\n", encoding="utf-8")
        backups = []
        for old, new in [("value = 1", "value = 2"), ("value = 2", "value = 3")]:
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
            result = self.tools.execute("edit_text", {
                "path": str(target), "find_text": old,
                "replacement_text": new, "expected_sha256": digest,
            })
            backups.append(Path(result.split("Backup: ", 1)[1]))
        self.assertNotEqual(backups[0], backups[1])
        self.assertTrue(all(path.is_file() for path in backups))

    def test_replace_file_creates_backup_with_original_contents(self):
        target = self.root / "replace.py"
        original = "hello = 1\\n"
        target.write_text(original, encoding="utf-8")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        result = self.tools.execute("replace_file", {
            "path": str(target),
            "content": "hello = 2\\n",
            "expected_sha256": digest,
        })
        backup = Path(result.split("Backup: ", 1)[1])
        self.assertEqual(backup.read_text(encoding="utf-8"), original)
        self.assertEqual(target.read_text(encoding="utf-8"), "hello = 2\\n")

    def test_edit_text_preserves_executable_permissions(self):
        target = self.root / "script.sh"
        target.write_text("#!/bin/sh\\necho original\\n", encoding="utf-8")
        target.chmod(0o750)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        self.tools.execute("edit_text", {
            "path": str(target), "find_text": "original",
            "replacement_text": "updated", "expected_sha256": digest,
        })
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o750)

    def test_replace_file_preserves_executable_permissions(self):
        target = self.root / "launch.sh"
        target.write_text("#!/bin/sh\\necho old\\n", encoding="utf-8")
        target.chmod(0o755)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        self.tools.execute("replace_file", {
            "path": str(target), "content": "#!/bin/sh\\necho new\\n",
            "expected_sha256": digest,
        })
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755)

    def test_move_directory_into_itself_is_blocked(self):
        parent = self.root / "parent"
        child = parent / "child"
        child.mkdir(parents=True)
        target = child / "moved"
        with self.assertRaises(SafetyError):
            self.tools.execute("move_path", {
                "path": str(parent), "destination": str(target),
            })
        self.assertTrue(parent.is_dir())
        self.assertFalse(target.exists())

    def test_edit_text_refuses_stale_hash(self):
        target = self.root / "source.py"
        target.write_text("x = 1\n", encoding="utf-8")
        with self.assertRaises(SafetyError):
            self.tools.execute("edit_text", {
                "path": str(target), "find_text": "x = 1",
                "replacement_text": "x = 2", "expected_sha256": "0" * 64,
            })
        self.assertEqual(target.read_text(encoding="utf-8"), "x = 1\n")

    def test_create_directory(self):
        target = self.root / "subfolder"
        result = self.tools.execute("create_directory", {"path": str(target)})
        self.assertTrue(target.is_dir())
        self.assertIn("Pasta criada", result)

    def test_search_text_finds_text_inside_approved_folder(self):
        target = self.root / "source.py"
        target.write_text("answer = 42\n", encoding="utf-8")
        result = self.tools.execute("search_text", {"path": str(self.root), "query": "answer"})
        self.assertIn("source.py:1", result)

    def test_inspect_project_tree_lists_nested_files_and_excludes_generated_directories(self):
        source = self.root / "src" / "nested"
        source.mkdir(parents=True)
        (source / "module.py").write_text("value = 1\n", encoding="utf-8")
        (self.root / "README.md").write_text("# Project\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "dependency.js").write_text("ignored\n", encoding="utf-8")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("ignored\n", encoding="utf-8")

        result = self.tools.execute("inspect_project_tree", {"path": str(self.root)})

        self.assertIn("[PASTA] src/", result)
        self.assertIn("[PASTA] src/nested/", result)
        self.assertIn("[ARQUIVO] src/nested/module.py", result)
        self.assertIn("[ARQUIVO] README.md", result)
        self.assertNotIn("node_modules/dependency.js", result)
        self.assertNotIn(".git/config", result)
        self.assertIn("Pastas: 2 | Arquivos: 2", result)
        self.assertIn("Diretórios ignorados", result)
        self.assertIn("INVENTÁRIO COMPLETO", result)

    def test_inspect_project_tree_cannot_escape_approved_roots(self):
        outside = tempfile.TemporaryDirectory()
        try:
            with self.assertRaises(SafetyError):
                self.tools.execute("inspect_project_tree", {"path": outside.name})
        finally:
            outside.cleanup()

    def test_external_apps_use_a_separate_systemd_scope(self):
        with patch("ia_suprema.tools.shutil.which", return_value="/usr/bin/systemd-run"):
            with patch("ia_suprema.tools.subprocess.Popen") as popen:
                self.tools._spawn_external(["/usr/bin/konsole"], cwd=self.root, label="konsole")
        command = popen.call_args.args[0]
        self.assertEqual(command[0], "/usr/bin/systemd-run")
        self.assertIn("--slice=app.slice", command)
        self.assertIn("--scope", command)
        self.assertIn("/usr/bin/konsole", command)

    def test_external_app_launch_fails_closed_without_systemd(self):
        with patch("ia_suprema.tools.shutil.which", return_value=None):
            with self.assertRaises(SafetyError):
                self.tools._spawn_external(["/usr/bin/godot"], label="godot")

    def test_flatpak_desktop_apps_are_discovered(self):
        flatpak_apps = self.root / "flatpak-apps"
        flatpak_apps.mkdir()
        (flatpak_apps / "org.example.Game.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=Example Game\nExec=example-game\n",
            encoding="utf-8",
        )
        with patch.object(tools_module, "APPLICATION_DIRS", (flatpak_apps,)):
            entries = self.tools._desktop_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0][0], "Example Game")
        self.assertEqual(entries[0][2].name, "org.example.Game.desktop")

    def test_open_application_uses_discovered_desktop_entry(self):
        applications = self.root / "applications"
        applications.mkdir()
        desktop_file = applications / "com.brave.Browser.desktop"
        desktop_file.write_text(
            "[Desktop Entry]\nType=Application\nName=Brave Browser\nExec=brave\n",
            encoding="utf-8",
        )
        with patch.object(tools_module, "APPLICATION_DIRS", (applications,)):
            with patch("ia_suprema.tools.shutil.which", return_value="/usr/bin/gio"):
                with patch.object(self.tools, "_spawn_external") as spawn:
                    result = self.tools.execute(
                        "open_application", {"query": "Brave"}
                    )
        self.assertIn("Brave Browser", result)
        spawn.assert_called_once()
        self.assertEqual(
            spawn.call_args.args[0],
            ["/usr/bin/gio", "launch", str(desktop_file)],
        )

    def test_relative_path_requires_single_root(self):
        other = tempfile.TemporaryDirectory()
        try:
            tools = ToolExecutor(Settings(approved_roots=[str(self.root), str(Path(other.name))]))
            with self.assertRaises(SafetyError):
                tools.resolve_path("note.txt")
        finally:
            other.cleanup()

    def test_remember_fact_tool_saves_only_through_executor(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)]), memory)
        result = tools.execute("remember_fact", {
            "key": "Projeto principal", "value": "Godot em ~/Prodes-life",
        })
        self.assertEqual(memory.recall("projeto principal"), "Godot em ~/Prodes-life")
        self.assertIn("Memória salva", result)

    def test_forget_fact_tool_removes_requested_fact(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        memory.remember("Projeto", "Godot")
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)]), memory)
        result = tools.execute("forget_fact", {"key": "Projeto"})
        self.assertIsNone(memory.recall("Projeto"))
        self.assertIn("Memória removida", result)

    def test_structured_memory_tools_create_search_and_delete_exact_records(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)]), memory)
        result = tools.execute("remember_knowledge", {
            "kind": "decision", "title": "SQLite local",
            "content": "Manter os dados no computador.",
            "project": "IA-Suprema",
        })
        records = memory.search_knowledge("SQLite")
        self.assertEqual(len(records), 1)
        self.assertIn("revisão 1", result)
        history = tools.execute("get_knowledge_history", {"record_id": str(records[0]["id"])})
        self.assertIn("Manter os dados no computador", history)
        removed = tools.execute("forget_knowledge", {
            "kind": "decision", "title": "SQLite local", "project": "IA-Suprema",
        })
        self.assertIn("Memória removida", removed)
        self.assertEqual(memory.search_knowledge("SQLite"), [])

    def test_structured_memory_tools_reject_credentials(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)]), memory)
        with self.assertRaises(SafetyError):
            tools.validate("remember_knowledge", {
                "kind": "preference", "title": "Senha Wi-Fi",
                "content": "Senha: palavra-secreta-2026",
                "project": "",
            })

    def test_structured_memory_search_is_read_only_and_fails_closed_without_store(self):
        memory = ConversationMemory(self.root / "memory.sqlite3")
        memory.remember_knowledge("learning", "Contexto", "A Luma usa SQLite.")
        tools = ToolExecutor(Settings(approved_roots=[str(self.root)]), memory)
        output = tools.execute("search_knowledge", {
            "query": "SQLite", "kind": "all", "project": "",
        })
        self.assertIn("A Luma usa SQLite", output)
        with self.assertRaises(SafetyError):
            ToolExecutor(Settings()).execute("search_knowledge", {
                "query": "", "kind": "all", "project": "",
            })

    def test_remember_fact_rejects_password_values(self):
        cases = (
            ("senha", "Minha senha é 'teste-secreto-123'."),
            ("api", "api_key = abcdefghijklmnopqrstuvwxyz"),
            ("token", "Bearer abcdefghijklmnopqrstuvwxyz"),
            ("private key", "-----BEGIN PRIVATE KEY-----"),
        )
        for key, value in cases:
            with self.subTest(key=key):
                with self.assertRaises(SafetyError):
                    self.tools.validate(
                        "remember_fact",
                        {"key": key, "value": value},
                    )

    def test_memory_tools_fail_closed_when_no_memory_store_is_connected(self):
        with self.assertRaises(SafetyError):
            self.tools.execute("remember_fact", {"key": "Projeto", "value": "Godot"})

    def test_apply_text_changes_updates_multiple_files_and_creates_backups(self):
        first = self.root / "one.py"
        second = self.root / "two.py"
        first_original = "answer = 41\\n"
        second_original = "TITLE = 'old'\\n"
        first.write_text(first_original, encoding="utf-8")
        second.write_text(second_original, encoding="utf-8")
        changes = [
            {
                "path": str(first), "find_text": "answer = 41",
                "replacement_text": "answer = 42",
                "expected_sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
            },
            {
                "path": str(second), "find_text": "'old'",
                "replacement_text": "'new'",
                "expected_sha256": hashlib.sha256(second.read_bytes()).hexdigest(),
            },
        ]
        with patch("ia_suprema.tools.APP_DATA_DIR", self.root / "app-data"):
            result = self.tools.execute("apply_text_changes", {"changes": changes})
        self.assertEqual(first.read_text(encoding="utf-8"), "answer = 42\\n")
        self.assertEqual(second.read_text(encoding="utf-8"), "TITLE = 'new'\\n")
        backup_paths = [
            Path(line.split("Backup: ", 1)[1])
            for line in result.splitlines() if "Backup: " in line
        ]
        self.assertEqual(len(backup_paths), 2)
        self.assertEqual(backup_paths[0].read_text(encoding="utf-8"), first_original)
        self.assertEqual(backup_paths[1].read_text(encoding="utf-8"), second_original)

    def test_apply_text_changes_stale_hash_leaves_every_file_untouched(self):
        first = self.root / "one.py"
        second = self.root / "two.py"
        first.write_text("answer = 41\\n", encoding="utf-8")
        second.write_text("title = 'new'\\n", encoding="utf-8")
        changes = [
            {
                "path": str(first), "find_text": "41", "replacement_text": "42",
                "expected_sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
            },
            {
                "path": str(second), "find_text": "'new'", "replacement_text": "'old'",
                "expected_sha256": "0" * 64,
            },
        ]
        with self.assertRaises(SafetyError):
            self.tools.execute("apply_text_changes", {"changes": changes})
        self.assertEqual(first.read_text(encoding="utf-8"), "answer = 41\\n")
        self.assertEqual(second.read_text(encoding="utf-8"), "title = 'new'\\n")

    def test_apply_text_changes_ambiguous_match_changes_no_files(self):
        first = self.root / "one.py"
        second = self.root / "two.py"
        first.write_text("answer = 41\\n", encoding="utf-8")
        second.write_text("x = 1\\nx = 1\\n", encoding="utf-8")
        changes = [
            {
                "path": str(first), "find_text": "41", "replacement_text": "42",
                "expected_sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
            },
            {
                "path": str(second), "find_text": "x = 1", "replacement_text": "x = 2",
                "expected_sha256": hashlib.sha256(second.read_bytes()).hexdigest(),
            },
        ]
        with self.assertRaises(SafetyError):
            self.tools.execute("apply_text_changes", {"changes": changes})
        self.assertEqual(first.read_text(encoding="utf-8"), "answer = 41\\n")
        self.assertEqual(second.read_text(encoding="utf-8"), "x = 1\\nx = 1\\n")

    def test_apply_text_changes_rejects_duplicate_file_paths(self):
        target = self.root / "same.py"
        target.write_text("value = 1\\n", encoding="utf-8")
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        change = {
            "path": str(target), "find_text": "1", "replacement_text": "2",
            "expected_sha256": digest,
        }
        with self.assertRaises(SafetyError):
            self.tools.validate("apply_text_changes", {"changes": [change, dict(change)]})
        self.assertEqual(target.read_text(encoding="utf-8"), "value = 1\\n")

    def test_apply_text_changes_rolls_back_if_a_replacement_fails(self):
        first = self.root / "one.py"
        second = self.root / "two.py"
        first_original = "answer = 41\\n"
        second_original = "title = 'old'\\n"
        first.write_text(first_original, encoding="utf-8")
        second.write_text(second_original, encoding="utf-8")
        changes = [
            {
                "path": str(first), "find_text": "41", "replacement_text": "42",
                "expected_sha256": hashlib.sha256(first.read_bytes()).hexdigest(),
            },
            {
                "path": str(second), "find_text": "'old'", "replacement_text": "'new'",
                "expected_sha256": hashlib.sha256(second.read_bytes()).hexdigest(),
            },
        ]
        real_replace = tools_module.os.replace
        calls = 0

        def fail_second_replace(source, destination):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated write failure")
            return real_replace(source, destination)

        with patch("ia_suprema.tools.APP_DATA_DIR", self.root / "app-data"):
            with patch("ia_suprema.tools.os.replace", side_effect=fail_second_replace):
                with self.assertRaisesRegex(SafetyError, "restaurados"):
                    self.tools.execute("apply_text_changes", {"changes": changes})
        self.assertEqual(first.read_text(encoding="utf-8"), first_original)
        self.assertEqual(second.read_text(encoding="utf-8"), second_original)


    def test_analyze_storage_reports_volume_folders_and_large_files(self):
        videos = self.root / "Videos"
        nested = videos / "Clips"
        nested.mkdir(parents=True)
        (nested / "large-video.bin").write_bytes(b"x" * (128 * 1024))
        (self.root / "root-file.bin").write_bytes(b"y" * (64 * 1024))

        result = self.tools.execute("analyze_storage", {"path": str(self.root)})

        self.assertIn("ANÁLISE DE ARMAZENAMENTO (somente leitura)", result)
        self.assertIn("Volume:", result)
        self.assertIn("Videos", result)
        self.assertIn("Conteúdo imediato observado", result)
        self.assertIn("Clips/", result)
        self.assertIn("large-video.bin", result)
        self.assertIn("Análise concluída.", result)

    def test_analyze_storage_rejects_paths_outside_approved_roots(self):
        outside = tempfile.TemporaryDirectory()
        try:
            with self.assertRaises(SafetyError):
                self.tools.execute("analyze_storage", {"path": outside.name})
        finally:
            outside.cleanup()

    def test_analyze_storage_does_not_follow_symlinks(self):
        outside = tempfile.TemporaryDirectory()
        try:
            outside_file = Path(outside.name) / "secret-large-file.bin"
            outside_file.write_bytes(b"z" * (256 * 1024))
            link = self.root / "external-link"
            link.symlink_to(Path(outside.name), target_is_directory=True)
            (self.root / "local.txt").write_text("local", encoding="utf-8")

            result = self.tools.execute("analyze_storage", {"path": str(self.root)})

            self.assertNotIn("secret-large-file.bin", result)
            self.assertIn("ANÁLISE DE ARMAZENAMENTO", result)
        finally:
            outside.cleanup()


    def test_delegate_code_task_waits_and_returns_agent_result_to_luma(self):
        task = {
            "id": "0123456789ab", "state": "queued", "agent_id": "goose",
            "branch": "ia-suprema/task-0123456789ab",
        }
        completed = {
            "id": "0123456789ab", "state": "completed", "agent_id": "goose",
            "branch": "ia-suprema/task-0123456789ab",
            "result": "Implementação concluída.", "diff_check": "passed",
            "diff": "diff --git a/file b/file",
        }
        self.tools.task_submitter = lambda prompt, agent_id: {"task": task}
        seen = {}
        def wait(task_id, *, permission_handler=None):
            seen["task_id"] = task_id
            seen["permission_handler"] = permission_handler
            return completed
        handler = lambda permission: True
        self.tools.task_waiter = wait
        self.tools.task_permission_handler = handler

        result = self.tools._tool_delegate_code_task("Revise e corrija o projeto", "goose")
        payload = __import__("json").loads(result)

        self.assertEqual(seen["task_id"], "0123456789ab")
        self.assertIs(seen["permission_handler"], handler)
        self.assertEqual(payload["state"], "completed")
        self.assertEqual(payload["result"], "Implementação concluída.")
        self.assertEqual(payload["diff_check"], "passed")


    def test_visual_desktop_control_requires_both_explicit_permissions_and_approval(self):
        settings = Settings(
            full_home_access=False, screen_capture_enabled=True,
            desktop_visual_control_enabled=False,
        )
        tools = ToolExecutor(settings)
        arguments = {
            "action": "click", "x": 120, "y": 80, "key": "", "scroll_y": 0,
        }
        with self.assertRaisesRegex(SafetyError, "controle visual está desativado"):
            tools.execute("control_desktop_visual", arguments)

        settings.desktop_visual_control_enabled = True
        with patch.object(tools.desktop_portal, "control", return_value="clique enviado") as control:
            result = tools.execute("control_desktop_visual", arguments)
        self.assertEqual(result, "clique enviado")
        control.assert_called_once_with("click", x=120, y=80, key="", scroll_y=0)

    def test_visual_desktop_control_rejects_out_of_frame_coordinates_and_unsafe_shortcuts(self):
        tools = ToolExecutor(Settings(
            full_home_access=False, screen_capture_enabled=True,
            desktop_visual_control_enabled=True,
        ))
        with self.assertRaisesRegex(SafetyError, "x precisa ser"):
            tools.validate("control_desktop_visual", {
                "action": "click", "x": 1200, "y": 80, "key": "", "scroll_y": 0,
            })
        with self.assertRaisesRegex(SafetyError, "Tecla não permitida"):
            tools.validate("control_desktop_visual", {
                "action": "press_key", "x": 0, "y": 0, "key": "CTRL+ALT+DELETE", "scroll_y": 0,
            })

    def test_code_improvement_team_uses_distinct_implementer_and_read_only_reviewer(self):
        tools = ToolExecutor(Settings(full_home_access=False))
        tools._tool_list_available_agents = Mock(return_value=json.dumps({
            "delegatable_agents": ["goose", "codex"],
        }))
        submitted = []
        tasks = {
            "111111111111": {
                "id": "111111111111", "state": "completed", "agent_id": "goose",
                "branch": "ia-suprema/task-111111111111", "diff_check": "passed",
                "result": "Implementei a correção e os testes passaram.",
                "diff": "diff --git a/module.py b/module.py\n+value = 42",
            },
            "222222222222": {
                "id": "222222222222", "state": "completed", "agent_id": "codex",
                "diff_check": "review-only", "diff": "",
                "result": "APROVADO COM RESSALVAS: adicionar teste para entrada vazia.",
            },
        }
        def submit(prompt, agent_id):
            submitted.append((prompt, agent_id))
            task_id = "111111111111" if len(submitted) == 1 else "222222222222"
            return {"task": {"id": task_id, "state": "queued"}}
        def wait(task_id, *, permission_handler=None):
            self.assertIs(permission_handler, tools.task_permission_handler)
            return tasks[task_id]
        tools.task_submitter = submit
        tools.task_waiter = wait
        tools.task_permission_handler = lambda _permission: True

        result = json.loads(tools._tool_delegate_code_team(
            "Corrija o erro e acrescente testes de regressão.", "auto"
        ))

        self.assertEqual([agent for _prompt, agent in submitted], ["goose", "codex"])
        self.assertIn("[AUTOAPERFEIÇOAMENTO — IMPLEMENTAÇÃO]", submitted[0][0])
        self.assertIn("[REVISÃO DE CÓDIGO — SOMENTE LEITURA]", submitted[1][0])
        self.assertIn("diff --git a/module.py", submitted[1][0])
        self.assertEqual(result["decision"], "review-ready")
        self.assertEqual(result["implementation"]["task_id"], "111111111111")
        self.assertTrue(result["review"]["read_only_verified"])
        self.assertIn("integrate_delegated_task", result["merge_policy"])

    def test_code_improvement_team_blocks_unverified_implementation_and_reviewer_writes(self):
        tools = ToolExecutor(Settings(full_home_access=False))
        tools._tool_list_available_agents = Mock(return_value=json.dumps({
            "delegatable_agents": ["goose", "codex"],
        }))
        tools.task_submitter = lambda prompt, agent_id: {
            "task": {"id": "111111111111" if agent_id == "goose" else "222222222222"}
        }
        implementation = {
            "id": "111111111111", "state": "completed", "agent_id": "goose",
            "diff_check": "failed", "diff": "unverified change",
        }
        tools.task_waiter = lambda task_id, **_kwargs: implementation
        tools.task_permission_handler = lambda _permission: True
        blocked = json.loads(tools._tool_delegate_code_team("Faça a melhoria.", "auto"))
        self.assertEqual(blocked["decision"], "blocked")
        self.assertIsNone(blocked["review"])

        implementation["diff_check"] = "passed"
        implementation["result"] = "Teste passou."
        review = {
            "id": "222222222222", "state": "completed", "agent_id": "codex",
            "diff_check": "failed: revisor modificou arquivos",
            "diff": "diff --git a/unauthorized.txt b/unauthorized.txt",
            "result": "APROVADO",
        }
        tools.task_waiter = lambda task_id, **_kwargs: implementation if task_id == "111111111111" else review
        report = json.loads(tools._tool_delegate_code_team("Faça a melhoria.", "auto"))
        self.assertEqual(report["decision"], "review-incomplete")
        self.assertTrue(report["review"]["unexpected_changes"])
        self.assertFalse(report["review"]["read_only_verified"])

    def test_tool_executor_records_latency_and_success_metrics(self):
        memory = ConversationMemory(self.root / "metrics.sqlite3")
        tools = ToolExecutor(
            Settings(approved_roots=[str(self.root)], full_home_access=False),
            memory,
        )
        tools.execute("list_directory", {"path": str(self.root)})
        report = tools.execute("analyze_tool_metrics", {})
        self.assertIn("list_directory", report)
        metrics = {item["tool"]: item for item in memory.tool_metrics_summary()}
        self.assertEqual(metrics["list_directory"]["calls"], 1)
        self.assertEqual(metrics["list_directory"]["failures"], 0)
        self.assertGreaterEqual(metrics["list_directory"]["average_ms"], 0)

    def test_desktop_control_is_opt_in_and_uses_exact_approved_target(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=False))
        arguments = {
            "window_name": "Brave",
            "control_name": "Nova guia",
            "action": "activate",
        }
        with self.assertRaisesRegex(SafetyError, "acesso visual ao desktop está desativado"):
            tools.execute("control_desktop", arguments)

        tools.settings.desktop_access_enabled = True
        before = "JANELA: Brave\n- frame: Brave\\n  - push button: Nova guia [habilitado]"
        after = before + "\n  - label: Página inicial [visível]"
        with patch.object(
            tools_module, "inspect_accessible_window", side_effect=[before, after]
        ) as inspect, patch.object(
            tools_module, "control_accessible_desktop",
            return_value="AT-SPI aceitou a solicitação de ativação.",
        ) as control:
            result = tools.execute("control_desktop", arguments)
        self.assertIn("mudança observável", result)
        self.assertIn("não prova por si só", result)
        self.assertEqual(inspect.call_count, 2)
        self.assertEqual(inspect.call_args_list[0].kwargs, {"window_name": "Brave"})
        self.assertEqual(inspect.call_args_list[1].kwargs, {"window_name": "Brave"})
        control.assert_called_once_with(
            window_name="Brave", control_name="Nova guia", action="activate", text=""
        )

    def test_desktop_control_refuses_incomplete_pre_action_snapshot(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=True))
        with patch.object(
            tools_module, "inspect_accessible_window",
            return_value="JANELA: Brave\n… inspeção reduzida pelos limites de profundidade/tamanho.",
        ), patch.object(tools_module, "control_accessible_desktop") as control:
            with self.assertRaisesRegex(SafetyError, "snapshot AT-SPI anterior"):
                tools.execute("control_desktop", {
                    "window_name": "Brave", "control_name": "Nova guia", "action": "activate",
                })
        control.assert_not_called()

    def test_desktop_control_reports_unconfirmed_when_post_action_inspection_fails(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=True))
        before = "JANELA: Brave\n- frame: Brave\\n  - push button: Nova guia [habilitado]"
        with patch.object(
            tools_module, "inspect_accessible_window",
            side_effect=[before, RuntimeError("AT-SPI indisponível")],
        ), patch.object(
            tools_module, "control_accessible_desktop",
            return_value="AT-SPI aceitou a solicitação de ativação.",
        ):
            result = tools.execute("control_desktop", {
                "window_name": "Brave", "control_name": "Nova guia", "action": "activate",
            })
        self.assertIn("Verificação pós-ação indisponível", result)
        self.assertIn("Resultado não confirmado", result)

    def test_desktop_control_reports_no_observable_change_without_claiming_success(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=True))
        snapshot = "JANELA: Brave\n- frame: Brave\\n  - entry: Pesquisar [com foco]"
        with patch.object(
            tools_module, "inspect_accessible_window", side_effect=[snapshot, snapshot]
        ), patch.object(
            tools_module, "control_accessible_desktop",
            return_value="AT-SPI aceitou a solicitação de preenchimento.",
        ):
            result = tools.execute("control_desktop", {
                "window_name": "Brave", "control_name": "Pesquisar",
                "action": "set_text", "text": "CachyOS",
            })
        self.assertIn("nenhum nome, função ou estado acessível mudou", result)
        self.assertIn("conteúdo do campo não foi confirmado", result)
        self.assertNotIn("CachyOS", result)

    def test_desktop_control_requires_text_only_for_set_text(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=True))
        with self.assertRaisesRegex(SafetyError, "exige o argumento text"):
            tools.validate("control_desktop", {
                "window_name": "Brave",
                "control_name": "Pesquisar",
                "action": "set_text",
            })
        with self.assertRaisesRegex(SafetyError, "não aceita texto"):
            tools.validate("control_desktop", {
                "window_name": "Brave",
                "control_name": "Nova guia",
                "action": "activate",
                "text": "não permitido",
            })


    def test_manage_window_requires_opt_in_and_valid_action(self):
        tools = ToolExecutor(Settings(full_home_access=False, desktop_access_enabled=False))
        arguments = {"window_name": "Brave", "action": "close"}
        with self.assertRaisesRegex(SafetyError, "acesso visual ao desktop está desativado"):
            tools.execute("manage_window", arguments)

        tools.settings.desktop_access_enabled = True
        with self.assertRaisesRegex(SafetyError, "Ação de janela não permitida"):
            tools.validate("manage_window", {"window_name": "Brave", "action": "kill"})

        with patch.object(
            tools_module, "control_accessible_window",
            return_value="Janela 'Brave' fechada pela ação AT-SPI.",
        ) as manage:
            result = tools.execute("manage_window", arguments)

        self.assertIn("fechada", result)
        manage.assert_called_once_with(window_name="Brave", action="close")

    def test_research_team_starts_two_distinct_agents_before_waiting_and_returns_one_report(self):
        events = []
        submissions = {
            "goose": {"task": {"id": "111111111111", "state": "queued"}},
            "codex": {"task": {"id": "222222222222", "state": "queued"}},
        }
        results = {
            "111111111111": {
                "id": "111111111111", "state": "completed", "agent_id": "goose",
                "result": "Fontes oficiais: https://example.test/primary",
                "diff": "", "branch": "ia-suprema/task-111111111111",
            },
            "222222222222": {
                "id": "222222222222", "state": "completed", "agent_id": "codex",
                "result": "Verificação independente: confirmou a fonte e achou uma ressalva.",
                "diff": "", "branch": "ia-suprema/task-222222222222",
            },
        }

        def submit(prompt, agent_id):
            events.append("submit:" + agent_id)
            return submissions[agent_id]

        def wait(task_id, *, permission_handler=None):
            events.append("wait:" + task_id)
            return results[task_id]

        self.tools.task_submitter = submit
        self.tools.task_waiter = wait
        self.tools.task_permission_handler = lambda _permission: False
        with patch.object(
            self.tools, "_tool_list_available_agents",
            return_value=json.dumps({"delegatable_agents": ["codex", "goose"]}),
        ):
            report = json.loads(self.tools.execute("delegate_research_team", {
                "prompt": "Investigue o estado da tecnologia e verifique fontes.",
                "agent_ids": "auto",
            }))

        self.assertEqual(events[:2], ["submit:goose", "submit:codex"])
        self.assertEqual(set(events[2:]), {"wait:111111111111", "wait:222222222222"})
        self.assertEqual(report["team_size"], 2)
        self.assertEqual(report["completed"], 2)
        self.assertFalse(report["partial"])
        agents = {item["agent_id"]: item for item in report["agents"]}
        self.assertEqual(agents["goose"]["role"], "pesquisador principal")
        self.assertEqual(agents["codex"]["role"], "verificador independente")
        self.assertIn("uma única resposta", report["synthesis_instructions"])
        self.assertFalse(any(item["unexpected_changes"] for item in report["agents"]))

    def test_research_team_refuses_duplicate_or_unavailable_agents(self):
        with self.assertRaisesRegex(SafetyError, "dois IDs de agentes distintos"):
            self.tools.validate("delegate_research_team", {
                "prompt": "Investigue.", "agent_ids": "codex,codex",
            })

        self.tools.task_submitter = Mock()
        self.tools.task_waiter = Mock()
        self.tools.task_permission_handler = Mock()
        with patch.object(
            self.tools, "_tool_list_available_agents",
            return_value=json.dumps({"delegatable_agents": ["codex"]}),
        ):
            with self.assertRaisesRegex(SafetyError, "dois agentes distintos"):
                self.tools.execute("delegate_research_team", {
                    "prompt": "Investigue.", "agent_ids": "auto",
                })
        self.tools.task_submitter.assert_not_called()

    def test_research_team_marks_unexpected_file_changes_and_partial_results(self):
        self.tools.task_submitter = Mock(side_effect=[
            {"task": {"id": "111111111111", "state": "queued"}},
            {"task": {"id": "222222222222", "state": "queued"}},
        ])
        self.tools.task_waiter = Mock(side_effect=[
            {
                "id": "111111111111", "state": "completed",
                "result": "Relatório A.", "diff": "diff --git a/a.py b/a.py",
            },
            {
                "id": "222222222222", "state": "running",
                "result": "Relatório parcial.", "diff": "", "wait_timed_out": True,
            },
        ])
        self.tools.task_permission_handler = lambda _permission: False
        with patch.object(
            self.tools, "_tool_list_available_agents",
            return_value=json.dumps({"delegatable_agents": ["codex", "goose"]}),
        ):
            report = json.loads(self.tools.execute("delegate_research_team", {
                "prompt": "Compare duas abordagens.", "agent_ids": "codex,goose",
            }))
        self.assertTrue(report["partial"])
        self.assertTrue(report["agents"][0]["unexpected_changes"])
        self.assertIn("somente leitura", report["agents"][0]["warning"])
        self.assertTrue(report["agents"][1]["wait_timed_out"])
        self.assertIn("não terminou", report["agents"][1]["warning"].lower())

    def test_research_team_preserves_codex_report_when_goose_fails_context_limit(self):
        submitted_prompts = {}
        tasks = {
            "goose": {"task": {"id": "111111111111", "state": "queued"}},
            "codex": {"task": {"id": "222222222222", "state": "queued"}},
        }

        def submit(prompt, agent_id):
            submitted_prompts[agent_id] = prompt
            return tasks[agent_id]

        def wait(task_id, *, permission_handler=None):
            if task_id == "111111111111":
                return {
                    "id": task_id, "state": "failed", "agent_id": "goose",
                    "error": "Context length exceeded: 4096 tokens.", "result": "", "diff": "",
                }
            return {
                "id": task_id, "state": "completed", "agent_id": "codex",
                "result": "Fonte verificada: https://example.org/history",
                "diff": "",
            }

        self.tools.task_submitter = submit
        self.tools.task_waiter = wait
        self.tools.task_permission_handler = lambda _permission: False
        with patch.object(
            self.tools, "_tool_list_available_agents",
            return_value=json.dumps({"delegatable_agents": ["codex", "goose"]}),
        ):
            report = json.loads(self.tools.execute("delegate_research_team", {
                "prompt": "Investigue os Illuminati da Baviera.", "agent_ids": "auto",
            }))

        self.assertEqual(set(submitted_prompts), {"goose", "codex"})
        self.assertTrue(all(len(item) <= 6000 for item in submitted_prompts.values()))
        self.assertTrue(all("até 1.800 caracteres" in item for item in submitted_prompts.values()))
        self.assertEqual(report["completed"], 1)
        self.assertTrue(report["partial"])
        agents = {item["agent_id"]: item for item in report["agents"]}
        self.assertEqual(agents["goose"]["state"], "failed")
        self.assertIn("4096 tokens", agents["goose"]["error"])
        self.assertIn("https://example.org/history", agents["codex"]["result"])

    def test_inspect_window_requires_desktop_opt_in_and_returns_window_metadata(self):
        tools = ToolExecutor(Settings(approved_roots=[], desktop_access_enabled=False))
        with self.assertRaisesRegex(SafetyError, "acesso visual ao desktop está desativado"):
            tools.execute("inspect_window", {"window_name": "Brave"})

        tools.settings.desktop_access_enabled = True
        with patch(
            "ia_suprema.tools.inspect_accessible_window",
            return_value="JANELA: Brave",
        ) as inspect:
            result = tools.execute("inspect_window", {"window_name": "Brave"})

        self.assertEqual(result, "JANELA: Brave")
        inspect.assert_called_once_with(window_name="Brave")

    def _verified_publication_tasks(self):
        task_id = "111111111111"
        review_id = "222222222222"
        worktree = self.root / ".suprema-worktrees" / task_id
        worktree.mkdir(parents=True)
        implementation = {
            "id": task_id,
            "state": "completed",
            "agent_id": "goose",
            "diff_check": "passed",
            "diff": "diff --git a/module.py b/module.py\\n+return True",
            "branch": "ia-suprema/task-" + task_id,
            "worktree": str(worktree),
            "workspace": str(self.root),
            "result": "Implementei a melhoria e os testes passaram.",
        }
        review = {
            "id": review_id,
            "state": "completed",
            "agent_id": "codex",
            "diff_check": "review-only",
            "diff": "",
            "result": "APROVADO. Sem ressalvas.",
        }
        self.tools.task_reader = lambda requested: {
            task_id: implementation,
            review_id: review,
        }.get(requested)
        arguments = {
            "task_id": task_id,
            "review_task_id": review_id,
            "repo": "Myrroth/IA-Suprema",
            "base": "feat/web-control-prototype",
            "title": "Melhorias verificadas",
            "body": "Resumo, testes e revisão independente.",
        }
        return implementation, review, arguments

    def test_verified_pr_publication_requires_distinct_clean_approval(self):
        implementation, review, arguments = self._verified_publication_tasks()

        self.tools.validate("github_publish_verified_pr", arguments)

        review["result"] = "APROVADO COM RESSALVAS: falta cobrir um caso."
        with self.assertRaisesRegex(SafetyError, "sem ressalvas"):
            self.tools.validate("github_publish_verified_pr", arguments)

        review["result"] = "REPROVADO: regressão de segurança."
        with self.assertRaisesRegex(SafetyError, "sem ressalvas"):
            self.tools.validate("github_publish_verified_pr", arguments)

        review["result"] = "APROVADO. Sem ressalvas."
        review["agent_id"] = "goose"
        with self.assertRaisesRegex(SafetyError, "agentes distintos"):
            self.tools.validate("github_publish_verified_pr", arguments)

        review["agent_id"] = "codex"
        implementation["diff_check"] = "failed"
        with self.assertRaisesRegex(SafetyError, "concluída, testada e verificada"):
            self.tools.validate("github_publish_verified_pr", arguments)

    def test_verified_pr_publication_pushes_and_opens_pr_after_confirmation(self):
        _implementation, _review, arguments = self._verified_publication_tasks()
        self.tools._tool_github_push_branch = Mock(return_value="Branch publicada.")
        self.tools._tool_github_create_pr = Mock(return_value="Pull request criado: https://github.com/Myrroth/IA-Suprema/pull/99")

        result = self.tools.execute("github_publish_verified_pr", arguments)

        self.assertIn("Branch publicada.", result)
        self.assertIn("Pull request criado:", result)
        self.tools._tool_github_push_branch.assert_called_once()
        self.tools._tool_github_create_pr.assert_called_once_with(
            "Myrroth/IA-Suprema",
            "ia-suprema/task-111111111111",
            "feat/web-control-prototype",
            "Melhorias verificadas",
            "Resumo, testes e revisão independente.",
        )


    def test_trusted_research_tools_use_the_saved_domain_allowlist(self):
        self.tools.settings.trusted_research_domains = ["docs.python.org"]
        with patch(
            "ia_suprema.research.search_trusted_web", return_value="Fonte oficial."
        ) as search, patch(
            "ia_suprema.research.fetch_trusted_webpage", return_value="Página verificada."
        ) as fetch:
            self.assertEqual(
                self.tools._tool_trusted_web_search("Python dataclasses"),
                "Fonte oficial.",
            )
            self.assertEqual(
                self.tools._tool_trusted_web_fetch("https://docs.python.org/library/dataclasses.html"),
                "Página verificada.",
            )
        search.assert_called_once_with("Python dataclasses", ["docs.python.org"])
        fetch.assert_called_once_with(
            "https://docs.python.org/library/dataclasses.html", ["docs.python.org"]
        )

    def test_trusted_research_tools_are_exposed_in_catalog_as_read_only(self):
        names = {item["name"] for item in TOOL_CATALOG}
        self.assertIn("trusted_web_search", names)
        self.assertIn("trusted_web_fetch", names)
        self.assertEqual(
            next(item for item in TOOL_CATALOG if item["name"] == "trusted_web_search")["arguments"],
            {"query": "termos da pesquisa factual"},
        )
        self.assertEqual(
            next(item for item in TOOL_CATALOG if item["name"] == "trusted_web_fetch")["arguments"],
            {"url": "URL de fonte aprovada"},
        )


    def test_trusted_source_tools_are_wired_and_open_is_not_autonomous(self):
        from ia_suprema.agent import AUTONOMOUS_TOOL_NAMES

        names = {item["name"] for item in TOOL_CATALOG}
        self.assertIn("list_trusted_sources", names)
        self.assertIn("open_trusted_source", names)
        self.assertIn("list_trusted_sources", AUTONOMOUS_TOOL_NAMES)
        self.assertNotIn("open_trusted_source", AUTONOMOUS_TOOL_NAMES)

        with patch(
            "ia_suprema.research.list_trusted_sources",
            return_value="Fontes registradas.",
        ) as listing:
            self.assertEqual(
                self.tools.execute(
                    "list_trusted_sources", {"query": "Python", "limit": "5"}
                ),
                "Fontes registradas.",
            )
        listing.assert_called_once_with("Python", "5")

        with patch(
            "ia_suprema.research.open_trusted_source",
            return_value="Fonte aberta no Brave.",
        ) as opening:
            self.assertEqual(
                self.tools.execute(
                    "open_trusted_source", {"source_id": "0123456789ab"}
                ),
                "Fonte aberta no Brave.",
            )
        opening.assert_called_once_with(
            "0123456789ab", self.tools.settings.trusted_research_domains
        )

    def test_trusted_source_tools_reject_invalid_ids_and_limits(self):
        with self.assertRaisesRegex(SafetyError, "ID de fonte inválido"):
            self.tools.validate("open_trusted_source", {"source_id": "../bad"})
        with self.assertRaisesRegex(SafetyError, "limite de fontes"):
            self.tools.validate(
                "list_trusted_sources", {"query": "", "limit": "999"}
            )
        with self.assertRaisesRegex(SafetyError, "filtro de fontes"):
            self.tools.validate(
                "list_trusted_sources", {"query": "x" * 121, "limit": "5"}
            )
        with self.assertRaisesRegex(SafetyError, "filtro de fontes"):
            self.tools.validate(
                "list_trusted_sources", {"query": ["not", "text"], "limit": "5"}
            )

if __name__ == "__main__":
    unittest.main()
