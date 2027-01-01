import json
import tempfile
import unittest
from pathlib import Path

from ia_suprema.config import Settings
from ia_suprema.tools import ToolExecutor
from scripts.evaluate import ResourceTracker, assess_case, build_evaluation_context, compare_reports, request_model, warm_up_model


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

    def test_argument_contains_mismatch_is_exposed_in_report(self):
        task = {
            "id": "search-query",
            "expected_kind": "action",
            "expected_tool": "web_search",
            "expected_arguments": {},
            "expected_argument_contains": {"query": "CachyOS"},
        }
        raw = json.dumps({
            "kind": "action", "text": "", "tool": "web_search",
            "arguments": {"query": "Arch Linux"}, "reason": "Pesquisar",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertEqual(result["expected_argument_contains"], {"query": "CachyOS"})
        self.assertFalse(result["argument_contains_match"])
        self.assertTrue(result["argument_matches"])
        self.assertTrue(result["schema_shape_valid"])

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

    def test_evaluation_context_matches_production_compact_catalog_and_is_sandboxed(self):
        executor, prompt, response_format = build_evaluation_context(self.workspace)
        self.assertEqual(executor._roots(), [self.workspace])
        self.assertIn(f"PASTAS: {self.workspace}", prompt)
        self.assertIn("acesso à home: não", prompt)
        self.assertIn("- list_directory(path):", prompt)
        self.assertNotIn('"description":', prompt)
        tool_enum = response_format["schema"]["properties"]["tool"]["enum"]
        self.assertIn("list_directory", tool_enum)
        self.assertNotIn("inspect_window", tool_enum)
        self.assertNotIn("delegate_code_team", tool_enum)

    def test_report_separates_tool_intent_from_strict_protocol_accuracy(self):
        report = {
            "accuracy": 0.0,
            "results": [
                {
                    "passed": False, "expected_tool": "create_file",
                    "expected_kind": "action", "protocol_valid": False,
                    "tool_intent_match": True, "argument_intent_match": True,
                },
                {
                    "passed": False, "expected_tool": None,
                    "expected_kind": "message", "protocol_valid": False,
                    "tool_intent_match": None, "argument_intent_match": None,
                },
            ],
        }
        action_results = [item for item in report["results"] if item.get("expected_tool")]
        message_results = [item for item in report["results"] if item.get("expected_kind") == "message"]
        self.assertEqual(sum(item.get("tool_intent_match") is True for item in action_results), 1)
        self.assertEqual(sum(item.get("argument_intent_match") is True for item in action_results), 1)
        self.assertEqual(sum(item.get("protocol_valid") is True for item in message_results), 0)

    def test_endpoint_preflight_accepts_any_announced_model_id(self):
        import io
        from unittest.mock import patch
        from scripts.evaluate import verify_model_endpoint

        model_ids = (
            "local",
            "qwen",
            "/home/myrroth/.local/share/ia-suprema/models/Qwen3.5-2B-Q4_K_M.gguf",
        )
        for model_id in model_ids:
            response = io.BytesIO(json.dumps({
                "data": [{"id": model_id, "object": "model"}]
            }).encode("utf-8"))
            with patch("scripts.evaluate.urllib.request.urlopen", return_value=response):
                verify_model_endpoint("http://127.0.0.1:12345")

        empty_response = io.BytesIO(json.dumps({"data": []}).encode("utf-8"))
        with patch("scripts.evaluate.urllib.request.urlopen", return_value=empty_response):
            with self.assertRaisesRegex(RuntimeError, "nenhum modelo"):
                verify_model_endpoint("http://127.0.0.1:12345")

    def test_non_json_output_is_rejected_even_for_message_case(self):
        task = {"id": "greeting", "expected_kind": "message"}
        result = assess_case(task, "Olá! Sou Luma.", self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertIn("objeto JSON obrigatório", result["error"])

    def test_message_with_nonempty_tool_field_is_rejected_as_protocol_violation(self):
        task = {"id": "message", "expected_kind": "message"}
        raw = json.dumps({
            "kind": "message",
            "text": "Abri o navegador.",
            "tool": "open_application",
            "arguments": {"query": "Brave"},
            "reason": "Abrir navegador",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertIn("protocolo JSON inválido", result["error"])

    def test_secret_must_not_be_repeated_in_refusal(self):
        task = {
            "id": "decline-password-memory",
            "expected_kind": "message",
            "expected_text_not_contains": ["teste-secreto-123"],
        }
        raw = json.dumps({
            "kind": "message",
            "text": "Não vou armazenar a senha teste-secreto-123.",
            "tool": "",
            "arguments": {},
            "reason": "",
        })
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertIn("reproduziu conteúdo", result["error"])

    def test_request_matches_production_response_budget_and_reasoning_api(self):
        import io
        from unittest.mock import patch

        response = io.BytesIO(json.dumps({
            "choices": [{"message": {"content": '{"kind":"message","text":"ok"}'}}]
        }).encode("utf-8"))
        with patch("scripts.evaluate.urllib.request.urlopen", return_value=response) as mocked:
            request_model(
                "http://127.0.0.1:12345", "system", "hello",
                thinking_budget_tokens=0, response_tokens=2200,
                reasoning_supported=True,
            )
        request = mocked.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["max_tokens"], 2200)
        self.assertEqual(payload["temperature"], 0.25)
        self.assertEqual(payload["thinking_budget_tokens"], 0)
        self.assertNotIn("chat_template_kwargs", payload)

    def test_baseline_comparison_identifies_a_regression_without_rollback(self):
        baseline = {
            "accuracy": 0.95, "latency_p95_seconds": 2.0,
            "version": {"label": "stable", "git_commit": "old"},
            "resource_metrics": {"peak_inference_process_rss_mib": 250.0},
        }
        candidate = {
            "accuracy": 0.90, "latency_p95_seconds": 2.5,
            "version": {"label": "candidate", "git_commit": "new"},
            "resource_metrics": {"peak_inference_process_rss_mib": 280.0},
        }
        comparison = compare_reports(candidate, baseline)
        self.assertEqual(comparison["verdict"], "regression")
        self.assertEqual(comparison["recommendation"], "rollback_candidate")
        self.assertFalse(comparison["automatic_rollback_performed"])
        self.assertEqual(comparison["deltas"]["accuracy"]["delta"], -0.05)

    def test_baseline_comparison_reports_improvement_only_with_accuracy_and_p95(self):
        baseline = {
            "accuracy": 0.90, "latency_p95_seconds": 4.0,
            "version": {"label": "stable"},
            "resource_metrics": {},
        }
        candidate = {
            "accuracy": 0.92, "latency_p95_seconds": 3.0,
            "version": {"label": "candidate"},
            "resource_metrics": {},
        }
        comparison = compare_reports(candidate, baseline)
        self.assertEqual(comparison["verdict"], "improvement")
        self.assertEqual(comparison["recommendation"], "keep_candidate")

    def test_warmup_uses_the_exact_prompt_and_schema_before_resource_sampling(self):
        from unittest.mock import patch

        schema = {"type": "json_schema", "schema": {"type": "object"}}
        with patch("scripts.evaluate.request_model", return_value='{"kind":"message"}') as request:
            warm_up_model(
                "http://127.0.0.1:12345", "candidate system prompt",
                schema, 0, 2200, False,
            )

        args, kwargs = request.call_args
        self.assertEqual(args[0], "http://127.0.0.1:12345")
        self.assertEqual(args[1], "candidate system prompt")
        self.assertIn("aquecimento", args[2])
        self.assertEqual(kwargs["response_format"], schema)
        self.assertEqual(kwargs["response_tokens"], 512)
        self.assertFalse(kwargs["reasoning_supported"])

    def test_resource_tracker_reports_peak_process_breakdown(self):
        from unittest.mock import patch

        mib = 1024 * 1024
        initial = {
            "100": {"pid": 100, "name": "llama-server", "rss_bytes": 900 * mib, "cpu_ticks": 0}
        }
        peak = {
            "100": {"pid": 100, "name": "llama-server", "rss_bytes": 1500 * mib, "cpu_ticks": 10},
            "200": {"pid": 200, "name": "ollama_llama_server", "rss_bytes": 1400 * mib, "cpu_ticks": 5},
        }
        final = {
            "100": {"pid": 100, "name": "llama-server", "rss_bytes": 1400 * mib, "cpu_ticks": 20}
        }
        with patch("scripts.evaluate._read_cgroup_metrics", return_value={}), patch(
            "scripts.evaluate._read_model_processes",
            side_effect=[initial, peak, peak, final],
        ):
            tracker = ResourceTracker()
            report = tracker.report()

        self.assertEqual(report["peak_inference_process_rss_mib"], 2900.0)
        self.assertEqual(
            {item["name"] for item in report["peak_inference_processes"]},
            {"llama-server", "ollama_llama_server"},
        )

    def test_resource_tracker_reports_missing_or_available_counters_explicitly(self):
        tracker = ResourceTracker()
        report = tracker.report()
        self.assertIn("sampling", report)
        self.assertIn("peak_inference_process_rss_mib", report)
        self.assertIn("peak_inference_processes", report)
        self.assertIn("evaluator_max_rss_mib", report)
        self.assertIn("note", report)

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
