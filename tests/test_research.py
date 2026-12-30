import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from ia_suprema.research import (
    _SearchParser, _ensure_no_publish_secrets, _validate_public_url,
    github_create_pr, github_inspect_repository, github_list_commits,
    github_read_file, github_push_branch, search_web,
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

    def test_search_falls_back_to_bing_rss_when_duckduckgo_has_no_parseable_results(self):
        bing = """<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel><item>
        <title>Illuminati da Baviera - fonte histórica</title>
        <link>https://example.org/illuminati</link>
        <description>Adam Weishaupt fundou a sociedade em 1776.</description>
        </item></channel></rss>"""
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=["<html><body>HTML alterado</body></html>", bing],
        ) as download:
            result = search_web("Illuminati história")
        self.assertIn("provedor: Bing RSS", result)
        self.assertIn("Illuminati da Baviera", result)
        self.assertIn("https://example.org/illuminati", result)
        self.assertIn("Adam Weishaupt", result)
        self.assertEqual(download.call_count, 2)

    def test_search_uses_wikipedia_api_after_empty_duckduckgo_and_bing(self):
        wikipedia = json.dumps({
            "query": {"search": [{
                "title": "Illuminati",
                "snippet": "Sociedade secreta fundada em <span>1776</span>.",
            }]}
        })
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=[
                "<html></html>",
                "<rss><channel></channel></rss>",
                wikipedia,
            ],
        ) as download:
            result = search_web("Illuminati")
        self.assertIn("provedor: Wikipédia", result)
        self.assertIn("Illuminati", result)
        self.assertIn("https://pt.wikipedia.org/wiki/Illuminati", result)
        self.assertIn("1776", result)
        self.assertEqual(download.call_count, 3)

    def test_search_reports_provider_failures_without_claiming_topic_does_not_exist(self):
        with patch(
            "ia_suprema.research._download_search_page",
            side_effect=TimeoutError("rede indisponível"),
        ):
            result = search_web("Illuminati")
        self.assertIn("PESQUISA INDISPONÍVEL", result)
        self.assertIn("DuckDuckGo", result)
        self.assertIn("Bing RSS", result)
        self.assertIn("Wikipédia", result)
        self.assertIn("rede indisponível", result)
        self.assertIn("não prova", result)

    def test_search_preserves_the_400_character_query_limit(self):
        with self.assertRaisesRegex(ValueError, "1 e 400"):
            search_web("x" * 401)

    def test_remote_file_read_decodes_base64(self):
        payload = '{"type":"file","encoding":"base64","content":"cHJpbnQoJ2hpJyk=","html_url":"https://github.com/o/r/blob/main/a.py"}'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_read_file("owner/repo", "src/a.py", "main")
        self.assertIn("print('hi')", result)
        run.assert_called_once()
        self.assertIn("repos/owner/repo/contents/src/a.py?ref=main", run.call_args.args[0][1])

    def test_remote_commit_listing_uses_requested_branch_and_formats_links(self):
        payload = '[{"sha":"1234567890abcdef","commit":{"message":"Fix GitHub route\\n\\nDetails","author":{"date":"2026-12-29T20:00:00Z"}},"html_url":"https://github.com/owner/repo/commit/1234567890abcdef"}]'
        with patch("ia_suprema.research._run_gh", return_value=payload) as run:
            result = github_list_commits("owner/repo", "feat/example", "3")
        self.assertIn("1234567", result)
        self.assertIn("Fix GitHub route", result)
        self.assertIn("https://github.com/owner/repo/commit/1234567890abcdef", result)
        self.assertIn("sha=feat%2Fexample", run.call_args.args[0][1])

    def test_combined_github_inspection_reports_default_branch_branches_pr_and_commits(self):
        repo = '{"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo","isPrivate":false,"defaultBranchRef":{"name":"main"}}'
        branches = '[{"name":"main","commit":{"sha":"aaaaaaaaaaaa"}},{"name":"feat/example","commit":{"sha":"bbbbbbbbbbbb"}}]'
        pr = '{"number":3,"title":"A change","state":"OPEN","url":"https://github.com/owner/repo/pull/3","headRefName":"feat/example","baseRefName":"main","mergedAt":null,"isDraft":false,"updatedAt":"2026-12-29T20:00:00Z"}'
        commits = '[{"sha":"1234567890abcdef","commit":{"message":"Recent change","author":{"date":"2026-12-29T20:00:00Z"}},"html_url":"https://github.com/owner/repo/commit/1234567890abcdef"}]'
        local = {"root": "/tmp/IA-Suprema", "branch": "feat/example",
                 "commit": "bbbbbbbbbbbb", "dirty_paths": ["README.md"]}
        with patch("ia_suprema.research._run_gh", side_effect=[repo, branches, commits, pr]) as run, \
             patch("ia_suprema.research._local_git_snapshot", return_value=local):
            result = github_inspect_repository("owner/repo", "feat/example", "3", "5")
        self.assertIn("Branch padrão: main", result)
        self.assertIn("feat/example", result)
        self.assertIn("PR #3", result)
        self.assertIn("· OPEN", result)
        self.assertIn("Recent change", result)
        self.assertEqual(run.call_count, 4)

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
