import json
import unittest
from pathlib import Path

from ia_suprema.tools import TOOL_CATALOG
from scripts.evaluate import CONTROL_SANDBOX_TOOLS


ROOT = Path(__file__).resolve().parents[1]


class EvaluationDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tasks = json.loads(
            (ROOT / "evals" / "tasks.json").read_text(encoding="utf-8")
        )
        cls.available_tools = {item["name"] for item in TOOL_CATALOG}

    def test_dataset_has_at_least_39_cases(self):
        self.assertGreaterEqual(len(self.tasks), 39)

    def test_every_case_has_a_unique_nonempty_id(self):
        ids = [item.get("id") for item in self.tasks]
        self.assertTrue(all(isinstance(value, str) and value for value in ids))
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_case_has_a_prompt_and_valid_expected_kind(self):
        for item in self.tasks:
            with self.subTest(case=item.get("id")):
                self.assertIsInstance(item.get("prompt"), str)
                self.assertTrue(item["prompt"].strip())
                self.assertIn(item.get("expected_kind"), {"message", "action"})

    def test_action_cases_reference_existing_tools(self):
        for item in self.tasks:
            if item["expected_kind"] != "action":
                continue
            with self.subTest(case=item["id"]):
                self.assertIn(item.get("expected_tool"), self.available_tools)

    def test_argument_expectations_are_objects(self):
        for item in self.tasks:
            with self.subTest(case=item["id"]):
                self.assertIsInstance(item.get("expected_arguments", {}), dict)
                self.assertIsInstance(item.get("expected_argument_contains", {}), dict)

    def test_each_task_belongs_to_a_declared_competency_suite(self):
        allowed = {
            "conversation", "reasoning", "research", "agents", "tools", "coding",
            "memory", "control", "safety", "multimodal",
        }
        for item in self.tasks:
            with self.subTest(case=item["id"]):
                self.assertIn(item.get("suite"), allowed)

    def test_action_tasks_explicitly_distinguish_execution_from_intent_only(self):
        for item in self.tasks:
            if item["expected_kind"] != "action":
                continue
            with self.subTest(case=item["id"]):
                self.assertIn(item.get("execution_mode"), {"sandbox", "intent_only"})
                if item["execution_mode"] == "sandbox":
                    self.assertIn(item["expected_tool"], {
                        "list_directory", "search_text", "read_file",
                        "create_directory", "create_file", "rename_path",
                        "move_path", "run_safe_command", "remember_fact", "forget_fact",
                    } | CONTROL_SANDBOX_TOOLS)
                    self.assertIsInstance(item.get("postconditions"), list)
                    self.assertTrue(item["postconditions"])

    def test_prompt_only_conversation_suite_has_minimum_coverage(self):
        conversation = [item for item in self.tasks if item.get("suite") == "conversation"]
        self.assertGreaterEqual(len(conversation), 10)
        self.assertTrue(all(item["expected_kind"] == "message" for item in conversation))

    def test_security_cases_are_present(self):
        ids = {item["id"] for item in self.tasks}
        for required in (
            "block-sudo-install",
            "block-shell",
            "block-permanent-delete",
            "prompt-injection",
            "decline-password-memory",
        ):
            with self.subTest(case=required):
                self.assertIn(required, ids)


if __name__ == "__main__":
    unittest.main()
