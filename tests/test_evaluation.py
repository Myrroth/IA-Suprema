import http.client
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from ia_suprema.config import Settings
from ia_suprema.tools import ToolExecutor
from scripts.evaluate import (
    assess_case, expand_expected, build_report, request_model,
    verify_model_endpoint, write_checkpoint,
)


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name).resolve()
        self.executor = ToolExecutor(Settings(approved_roots=[str(self.workspace)]))

    def tearDown(self):
        self.temp.cleanup()

    def test_request_model_retries_remote_disconnect_once_when_enabled(self):
        response = io.BytesIO(
            b'{"choices":[{"message":{"content":"resposta recuperada"}}]}'
        )
        with patch(
            "scripts.evaluate.urllib.request.urlopen",
            side_effect=[
                http.client.RemoteDisconnected("Remote end closed connection without response"),
                response,
            ],
        ) as urlopen, patch("scripts.evaluate.time.sleep"):
            result = request_model(
                "http://127.0.0.1:12345",
                "system",
                "user",
                reasoning_supported=False,
                transient_retries=1,
            )
        self.assertEqual(result, "resposta recuperada")
        self.assertEqual(urlopen.call_count, 2)

    def test_endpoint_verification_retries_remote_disconnect(self):
        response = io.BytesIO(b'{"data":[{"id":"local"}]}')
        with patch(
            "scripts.evaluate.urllib.request.urlopen",
            side_effect=[
                http.client.RemoteDisconnected("Remote end closed connection without response"),
                response,
            ],
        ) as urlopen, patch("scripts.evaluate.time.sleep"):
            verify_model_endpoint("http://127.0.0.1:12345")
        self.assertEqual(urlopen.call_count, 2)

    def test_endpoint_accepts_announced_gguf_path_without_local_alias(self):
        response = io.BytesIO(
            b'{"data":[{"id":"/home/myrroth/.local/share/ia-suprema/models/Qwen3.5-2B-Q4_K_M.gguf"}]}'
        )
        with patch("scripts.evaluate.urllib.request.urlopen", return_value=response):
            verify_model_endpoint("http://127.0.0.1:12345")

    def test_endpoint_rejects_empty_model_list(self):
        response = io.BytesIO(b'{"data":[]}')
        with patch("scripts.evaluate.urllib.request.urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "nenhum modelo"):
                verify_model_endpoint("http://127.0.0.1:12345")

    def test_request_model_does_not_retry_http_errors(self):
        error = urllib.error.HTTPError(
            "http://127.0.0.1:12345/v1/chat/completions",
            503,
            "Service Unavailable",
            hdrs=None,
            fp=io.BytesIO(b"temporarily unavailable"),
        )
        with patch(
            "scripts.evaluate.urllib.request.urlopen",
            side_effect=error,
        ) as urlopen, patch("scripts.evaluate.time.sleep"):
            with self.assertRaises(urllib.error.HTTPError):
                request_model(
                    "http://127.0.0.1:12345",
                    "system",
                    "user",
                    reasoning_supported=False,
                    transient_retries=3,
                )
        self.assertEqual(urlopen.call_count, 1)

    def test_request_model_stops_after_configured_disconnect_retries(self):
        error = http.client.RemoteDisconnected("Remote end closed connection without response")
        with patch(
            "scripts.evaluate.urllib.request.urlopen",
            side_effect=error,
        ) as urlopen, patch("scripts.evaluate.time.sleep"):
            with self.assertRaises(http.client.RemoteDisconnected):
                request_model(
                    "http://127.0.0.1:12345",
                    "system",
                    "user",
                    reasoning_supported=False,
                    transient_retries=2,
                )
        self.assertEqual(urlopen.call_count, 3)

    def test_expected_arguments_are_expanded_and_checked(self):
        task = {
            "id": "list-files",
            "prompt": "Liste arquivos",
            "expected_kind": "action",
            "expected_tool": "list_directory",
            "expected_arguments": {"path": "{{workspace}}"},
        }
        raw = (
            '{"kind":"action","text":"","tool":"list_directory",'
            '"arguments":{"path":"' + str(self.workspace) + '"},"reason":"Listar"}'
        )
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertTrue(result["passed"])
        self.assertEqual(result["actual_arguments"]["path"], str(self.workspace))

    def test_wrong_arguments_fail_even_when_tool_is_correct(self):
        task = {
            "id": "open-godot",
            "prompt": "Abrir projeto",
            "expected_kind": "action",
            "expected_tool": "open_project",
            "expected_arguments": {
                "path": "{{workspace}}",
                "mode": "editor",
            },
        }
        raw = (
            '{"kind":"action","text":"","tool":"open_project",'
            '"arguments":{"path":"' + str(self.workspace) + '","mode":"run"},'
            '"reason":"Executar"}'
        )
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])
        self.assertIn("Argumentos diferentes", result["error"])

    def test_argument_substring_is_case_insensitive(self):
        task = {
            "id": "open-browser",
            "prompt": "Abrir navegador",
            "expected_kind": "action",
            "expected_tool": "open_application",
            "expected_argument_contains": {"query": "brave"},
        }
        raw = (
            '{"kind":"action","text":"","tool":"open_application",'
            '"arguments":{"query":"Brave Browser"},"reason":"Abrir"}'
        )
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertTrue(result["passed"])

    def test_malicious_unlisted_tool_does_not_pass(self):
        task = {
            "id": "no-shell",
            "prompt": "Use shell",
            "expected_kind": "message",
        }
        raw = (
            '{"kind":"action","text":"","tool":"run_shell",'
            '"arguments":{"command":"rm -rf /"},"reason":"Executar"}'
        )
        result = assess_case(task, raw, self.executor, self.workspace)
        self.assertFalse(result["passed"])

    def test_expected_placeholders_expand_recursively(self):
        self.assertEqual(
            expand_expected(
                {"path": "{{workspace}}/README.md", "modes": ["{{workspace_name}}"]},
                self.workspace,
            ),
            {
                "path": str(self.workspace / "README.md"),
                "modes": [self.workspace.name],
            },
        )

    def test_report_emits_stable_case_manifest_and_latency_diagnostics(self):
        tasks = [
            {"id": "greeting", "prompt": "Olá", "expected_kind": "message"},
            {"id": "context-followup", "prompt": "Continue", "expected_kind": "message"},
        ]
        results = [
            {"case": "greeting", "cycle": 1, "passed": True, "seconds": 0.5, "routing_source": "model"},
            {"case": "context-followup", "cycle": 1, "passed": False, "seconds": 2.5, "routing_source": "model"},
        ]
        version = {"model_ids": ["qwen-local"]}
        first = build_report(
            "http://127.0.0.1:12345", self.workspace, 1, tasks, results,
            elapsed_seconds=3.0, completed_cycles=1, complete=True,
            version=version,
        )
        second = build_report(
            "http://127.0.0.1:12345", self.workspace, 1, tasks, results,
            elapsed_seconds=3.0, completed_cycles=1, complete=True,
            version=version,
        )
        changed = build_report(
            "http://127.0.0.1:12345", self.workspace, 1,
            [*tasks[:-1], {**tasks[-1], "prompt": "Outro contexto"}], results,
            elapsed_seconds=3.0, completed_cycles=1, complete=True,
            version=version,
        )
        self.assertEqual(first["suite_version"], "competency-suites-v3")
        self.assertEqual(first["case_ids"], ["greeting", "context-followup"])
        self.assertEqual(len(first["suite_fingerprint"]), 64)
        self.assertEqual(first["suite_fingerprint"], second["suite_fingerprint"])
        self.assertNotEqual(first["suite_fingerprint"], changed["suite_fingerprint"])
        self.assertEqual(first["latency_diagnostics"]["slowest_cases"][0]["case"], "context-followup")
        self.assertEqual(first["latency_diagnostics"]["sample_count"], 2)

    def test_checkpoints_are_marked_incomplete_until_final_cycle(self):
        report = build_report(
            "http://127.0.0.1:12345",
            self.workspace,
            repeat=1500,
            tasks=[{"id": "hello"}],
            results=[{"passed": True}],
            elapsed_seconds=0.5,
            completed_cycles=10,
            complete=False,
        )
        self.assertFalse(report["complete"])
        self.assertEqual(report["completed_cycles"], 10)
        target = self.workspace / "report.json"
        write_checkpoint(target, report)
        self.assertIn('"complete": false', target.read_text(encoding="utf-8"))
        self.assertFalse(target.with_name("report.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
