import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ia_suprema.research import (
    _SearchParser, _ensure_no_publish_secrets, _validate_public_url, github_create_pr, github_read_file, github_push_branch,
)


class ResearchSafetyTests(unittest.TestCase):
    def test_private_and_local_addresses_are_rejected(self):
        for url in (
            "http://127.0.0.1/",
            "http://10.0.0.5/",
            "http://192.168.1.20/",
            "http://localhost/",
            "https://printer.local/",
            "file:///etc/passwd",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                _validate_public_url(url)

    def test_public_hostname_is_allowed_after_public_dns_resolution(self):
        with patch("ia_suprema.research.socket.getaddrinfo", return_value=[
            (2, 1, 6, "", ("93.184.216.34", 443))
        ]):
            self.assertEqual(
                _validate_public_url("https://example.com/docs?q=1#section"),
                "https://example.com/docs?q=1",
            )

    def test_hostname_resolving_to_private_address_is_rejected(self):
        with patch("ia_suprema.research.socket.getaddrinfo", return_value=[
            (2, 1, 6, "", ("192.168.1.2", 443))
        ]):
            with self.assertRaises(ValueError):
                _validate_public_url("https://example.com/")

    def test_search_parser_extracts_title_url_and_snippet(self):
        parser = _SearchParser()
        parser.feed(
            '<a class="result__a" href="https://example.org/page">Example title</a>'
            '<a class="result__snippet">Useful summary</a>'
        )
        self.assertEqual(parser.items[0]["title"], "Example title")
        self.assertEqual(parser.items[0]["url"], "https://example.org/page")
        self.assertEqual(parser.snippets[0], "Useful summary")

    def test_remote_file_read_decodes_base64(self):
        payload = '{"type":"file","encoding":"base64","content":"cHJpbnQoJ2hpJyk=","html_url":"https://github.com/o/r/blob/main/a.py"}'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_read_file("owner/repo", "src/a.py", "main")
        self.assertIn("print('hi')", result)
        run.assert_called_once()
        self.assertIn("repos/owner/repo/contents/src/a.py?ref=main", run.call_args.args[0][1])

    def test_push_commits_only_the_reviewed_task_worktree_before_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            worktree = root / ".suprema-worktrees" / "0123456789ab"
            worktree.mkdir(parents=True)
            (root / ".git").mkdir()
            branch = "ia-suprema/task-0123456789ab"
            calls = []

            def fake_git(path, args, timeout=25):
                calls.append((Path(path), args, timeout))
                if args == ["rev-parse", "--show-toplevel"]:
                    return str(worktree)
                if args == ["branch", "--show-current"]:
                    return branch
                if args == ["remote", "get-url", "origin"]:
                    return "https://github.com/owner/repo.git"
                return ""

            with patch("ia_suprema.research._run_git", side_effect=fake_git), \
                 patch("ia_suprema.research.subprocess.run", return_value=SimpleNamespace(
                     returncode=1, stdout="", stderr="",
                 )) as run:
                result = github_push_branch(str(worktree), branch, "owner/repo")

            self.assertIn("Branch publicada", result)
            self.assertTrue(any(args[:2] == ["-c", "user.name=IA-Suprema"] for _, args, _ in calls))
            self.assertTrue(any(args == ["push", "-u", "origin", branch] for _, args, _ in calls))
            run.assert_called_once()
            self.assertIn("diff", run.call_args.args[0])

    def test_publish_secret_scanner_blocks_env_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env.local").write_text("PRIVATE_VALUE=not-for-git\\n", encoding="utf-8")
            with patch("ia_suprema.research._run_git", side_effect=["", ".env.local"]):
                with self.assertRaisesRegex(ValueError, "potencialmente sensível"):
                    _ensure_no_publish_secrets(root)

    def test_publish_secret_scanner_blocks_embedded_github_tokens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.py").write_text(
                'GITHUB_TOKEN = "ghp_' + "A" * 30 + '"\\n', encoding="utf-8"
            )
            with patch("ia_suprema.research._run_git", side_effect=["settings.py", ""]):
                with self.assertRaisesRegex(ValueError, "credencial detectada"):
                    _ensure_no_publish_secrets(root)

    def test_publish_secret_scanner_allows_env_example_template(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env.example").write_text("API_URL=https://example.invalid\\n", encoding="utf-8")
            with patch("ia_suprema.research._run_git", side_effect=["", ".env.example"]):
                _ensure_no_publish_secrets(root)

    def test_push_rejects_a_worktree_on_the_wrong_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            worktree = root / ".suprema-worktrees" / "0123456789ab"
            worktree.mkdir(parents=True)
            (root / ".git").mkdir()

            def fake_git(path, args, timeout=25):
                if args == ["rev-parse", "--show-toplevel"]:
                    return str(worktree)
                if args == ["branch", "--show-current"]:
                    return "ia-suprema/another-task"
                return ""

            with patch("ia_suprema.research._run_git", side_effect=fake_git):
                with self.assertRaisesRegex(ValueError, "não corresponde"):
                    github_push_branch(
                        str(worktree), "ia-suprema/task-0123456789ab", "owner/repo"
                    )

    def test_pull_request_creation_only_accepts_task_branches(self):
        with self.assertRaises(ValueError):
            github_create_pr("owner/repo", "main", "main", "title", "body")


if __name__ == "__main__":
    unittest.main()
