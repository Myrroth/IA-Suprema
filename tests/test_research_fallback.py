import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ia_suprema.research import _run_gh, github_inspect_repository


class GitHubFallbackTests(unittest.TestCase):
    def test_cli_network_failure_uses_read_only_rest_fallback(self):
        failed = SimpleNamespace(
            returncode=1, stdout="", stderr="error connecting to api.github.com"
        )
        with patch("ia_suprema.research.shutil.which", return_value="/usr/bin/gh"), \
             patch("ia_suprema.research.subprocess.run", return_value=failed), \
             patch("ia_suprema.research._rest_fallback", return_value='{"full_name":"owner/repo"}') as fallback:
            result = _run_gh(["repo", "view", "owner/repo", "--json", "nameWithOwner"])
        self.assertIn("owner/repo", result)
        fallback.assert_called_once()

    def test_write_command_never_uses_read_only_rest_fallback(self):
        failed = SimpleNamespace(
            returncode=1, stdout="", stderr="network unavailable"
        )
        with patch("ia_suprema.research.shutil.which", return_value="/usr/bin/gh"), \
             patch("ia_suprema.research.subprocess.run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "(?i)fallback REST também falhou"):
                _run_gh(["pr", "create", "--repo", "owner/repo"])

    def test_inspection_compares_remote_branch_with_local_commit(self):
        repo = (
            '{"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo",'
            '"description":"test","isPrivate":false,"defaultBranchRef":{"name":"main"}}'
        )
        branches = '[{"name":"feat/example","commit":{"sha":"aaaaaaaaaaaa"}}]'
        commits = (
            '[{"sha":"aaaaaaaaaaaa","commit":{"message":"Remote head",'
            '"author":{"date":"2026-12-29T20:00:00Z"}}}]'
        )
        local = {
            "root": "/tmp/IA-Suprema",
            "branch": "feat/example",
            "commit": "bbbbbbbbbbbb",
            "dirty_paths": ["README.md"],
        }
        compare = {"status": "ahead", "ahead_by": 2, "behind_by": 0}
        with patch(
            "ia_suprema.research._run_gh",
            side_effect=[repo, branches, commits],
        ), patch(
            "ia_suprema.research._local_git_snapshot", return_value=local
        ), patch(
            "ia_suprema.research._github_rest_get", return_value=compare
        ) as rest:
            report = github_inspect_repository("owner/repo", "feat/example", "", "5")
        self.assertIn("2 commit(s) locais à frente", report)
        self.assertIn("bbbbbbbbbbbb", report)
        self.assertIn("README.md", report)
        rest.assert_called_once_with(
            "repos/owner/repo/compare/aaaaaaaaaaaa...bbbbbbbbbbbb"
        )

    def test_inspection_does_not_invent_comparison_if_local_sha_is_unknown(self):
        repo = (
            '{"nameWithOwner":"owner/repo","url":"https://github.com/owner/repo",'
            '"isPrivate":false,"defaultBranchRef":{"name":"main"}}'
        )
        branches = '[{"name":"feat/example","commit":{"sha":"aaaaaaaaaaaa"}}]'
        commits = "[]"
        local = {"root": "/tmp/IA-Suprema", "branch": "feat/example",
                 "commit": None, "dirty_paths": []}
        with patch(
            "ia_suprema.research._run_gh", side_effect=[repo, branches, commits]
        ), patch("ia_suprema.research._local_git_snapshot", return_value=local):
            report = github_inspect_repository("owner/repo", "feat/example", "", "5")
        self.assertIn("comparação indisponível", report)


if __name__ == "__main__":
    unittest.main()
