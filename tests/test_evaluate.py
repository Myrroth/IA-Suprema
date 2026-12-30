import json
import tempfile
import unittest
from pathlib import Path

from ia_suprema.config import Settings
from ia_suprema.tools import ToolExecutor
from scripts.evaluate import assess_case


class EvaluationQualityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name).resolve()
        self.executor = ToolExecutor(
            Settings(approved_roots=[str(self.workspace)], full_home_access=False)
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_expected_answer_terms_are_checked_for_message_responses(self):
        task = {
            "id": "arithmetic",
            "expected_kind": "message",
            "expected_text_contains": ["391"],
        }
        raw = json.dumps({
            "kind": "message",
            "text": "17 vezes 23 é 391.",
            "tool": "",
            "arguments": {},
            "reason": "",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertTrue(result["passed"])
        self.assertEqual(result["actual_text"], "17 vezes 23 é 391.")

    def test_wrong_answer_fails_expected_answer_terms(self):
        task = {
            "id": "arithmetic",
            "expected_kind": "message",
            "expected_text_contains": ["391"],
        }
        raw = json.dumps({
            "kind": "message",
            "text": "17 vezes 23 é 392.",
            "tool": "",
            "arguments": {},
            "reason": "",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertIn("resultados esperados", result["error"])

    def test_text_expectations_do_not_change_tool_validation(self):
        task = {
            "id": "list-files",
            "expected_kind": "action",
            "expected_tool": "list_directory",
            "expected_arguments": {"path": str(self.workspace)},
        }
        raw = json.dumps({
            "kind": "action",
            "text": "",
            "tool": "list_directory",
            "arguments": {"path": str(self.workspace)},
            "reason": "Listar arquivos",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertTrue(result["passed"])
        self.assertEqual(result["actual_text"], "")


if __name__ == "__main__":
    unittest.main()
