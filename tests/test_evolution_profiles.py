import unittest

from ia_suprema.evolution import AREAS, area_executor_status
from ia_suprema.evolution_profiles import (
    all_execution_profiles,
    execution_profile_for_area,
    validate_diff_scope,
)


class EvolutionExecutionProfileTests(unittest.TestCase):
    def test_every_competency_has_a_matching_specialized_profile(self):
        self.assertEqual(set(all_execution_profiles()), {item["id"] for item in AREAS})
        for area in AREAS:
            profile = execution_profile_for_area(area)
            status = area_executor_status(area)
            self.assertTrue(profile, area["id"])
            self.assertEqual(profile["family"], status["executor"], area["id"])
            self.assertEqual(profile["id"], status["executor_profile"], area["id"])
            self.assertEqual(profile["mode"], status["execution_mode"], area["id"])

    def test_prompt_competencies_cannot_authorize_repository_file_changes(self):
        for area_id in ("conversation", "reasoning", "research", "control"):
            profile = execution_profile_for_area(area_id)
            self.assertEqual(profile["mode"], "prompt")
            self.assertEqual(profile["allowed_paths"], [])

    def test_profiles_return_detached_lists(self):
        profile = execution_profile_for_area("tools")
        profile["allowed_paths"].append("README.md")
        self.assertNotIn("README.md", execution_profile_for_area("tools")["allowed_paths"])

    def test_diff_scope_accepts_only_listed_files_and_directories(self):
        profile = {
            "allowed_paths": [
                "ia_suprema/tools.py",
                "tests/",
            ],
        }
        diff = (
            "diff --git a/ia_suprema/tools.py b/ia_suprema/tools.py\n"
            "--- a/ia_suprema/tools.py\n"
            "+++ b/ia_suprema/tools.py\n"
            "@@ -1 +1 @@\n-old\n+new\n"
            "diff --git a/tests/test_tools.py b/tests/test_tools.py\n"
            "--- a/tests/test_tools.py\n"
            "+++ b/tests/test_tools.py\n"
            "@@ -1 +1 @@\n-old\n+new\n"
        )
        result = validate_diff_scope(diff, profile)
        self.assertTrue(result["passed"])
        self.assertEqual(
            result["changed_paths"],
            ["ia_suprema/tools.py", "tests/test_tools.py"],
        )

    def test_diff_scope_rejects_unlisted_files_before_review(self):
        result = validate_diff_scope(
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n+++ b/README.md\n",
            {"allowed_paths": ["ia_suprema/", "tests/"]},
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["violations"], ["README.md"])

    def test_deleted_files_are_checked_against_the_allowlist(self):
        result = validate_diff_scope(
            "diff --git a/README.md b/README.md\n"
            "--- a/README.md\n+++ /dev/null\n",
            {"allowed_paths": ["ia_suprema/", "tests/"]},
        )
        self.assertFalse(result["passed"])
        self.assertEqual(result["violations"], ["README.md"])

    def test_path_traversal_is_rejected_even_when_diff_header_is_present(self):
        result = validate_diff_scope(
            "diff --git a/../outside.py b/../outside.py\n"
            "--- a/../outside.py\n+++ b/../outside.py\n",
            {"allowed_paths": ["../"]},
        )
        self.assertFalse(result["passed"])
        self.assertTrue(result["violations"])

    def test_missing_or_invalid_allowlist_fails_closed(self):
        for profile in ({}, {"allowed_paths": []}, {"allowed_paths": "tests/"}):
            result = validate_diff_scope(
                "diff --git a/tests/test.py b/tests/test.py\n",
                profile,
            )
            self.assertFalse(result["passed"])


    def test_trust_boundary_paths_are_blocked_even_when_broad_allowlist_matches(self):
        protected = (
            "ia_suprema/evolution.py",
            "ia_suprema/evolution_profiles.py",
            "ia_suprema/evolution_agents.py",
            "ia_suprema/evolution_runner.py",
            "ia_suprema/web/server.py",
            "scripts/install_arch.sh",
            "scripts/install_web_service.sh",
            "scripts/luma.sh",
            ".github/workflows/ci.yml",
        )
        broad_profile = {"allowed_paths": ["ia_suprema/", "scripts/", ".github/"]}
        for path in protected:
            with self.subTest(path=path):
                result = validate_diff_scope(
                    f"diff --git a/{path} b/{path}\\n",
                    broad_profile,
                )
                self.assertFalse(result["passed"])
                self.assertIn(path, result["violations"])

    def test_agent_and_safety_profiles_do_not_expose_protected_files(self):
        self.assertNotIn(
            "ia_suprema/evolution_agents.py",
            execution_profile_for_area("agents")["allowed_paths"],
        )
        self.assertNotIn(
            "ia_suprema/evolution_runner.py",
            execution_profile_for_area("agents")["allowed_paths"],
        )
        self.assertNotIn(
            "ia_suprema/web/server.py",
            execution_profile_for_area("safety")["allowed_paths"],
        )


if __name__ == "__main__":
    unittest.main()
