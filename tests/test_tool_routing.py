import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.agent import SupremaAgent
from ia_suprema.config import Settings
from ia_suprema.memory import ConversationMemory
from ia_suprema.tools import ToolExecutor


def _message(text="Tudo certo."):
    return json.dumps({
        "kind": "message", "text": text, "tool": "", "arguments": {}, "reason": ""
    })


class _Runtime:
    vision_enabled = False

    def __init__(self):
        self.calls = 0

    def chat(self, messages, response_format=None, **kwargs):
        self.calls += 1
        return _message("Etapa processada com o resultado retornado pela ferramenta.")


class VerifiedFilesystemRoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name).resolve()
        (self.workspace / "README.md").write_text(
            "LUMA_EVAL_README_MARKER\nTODO_EVAL_MARKER\n", encoding="utf-8"
        )
        self.memory = ConversationMemory(self.workspace / "memory.sqlite3")
        self.tools = ToolExecutor(Settings(
            approved_roots=[str(self.workspace)],
            full_home_access=False,
            autonomous_mode=False,
        ))
        self.runtime = _Runtime()
        self.agent = SupremaAgent(self.runtime, self.memory, self.tools)

    def tearDown(self):
        self.temp.cleanup()

    def _run_action(self, prompt, expected_tool, expected_arguments):
        calls_before = self.runtime.calls
        routed = self.agent._filesystem_action_from_request(prompt)
        self.assertIsNotNone(
            routed,
            f"roteador não produziu ação; kind={self.agent._filesystem_request_kind(prompt)!r}; "
            f"roots={self.tools._roots()!r}; prompt={prompt!r}",
        )
        self.assertEqual(routed["tool"], expected_tool)
        self.assertEqual(routed["arguments"], expected_arguments)
        pending = self.agent.respond(prompt)
        self.assertEqual(pending["kind"], "action", f"resposta do respond: {pending!r}")
        self.assertEqual(pending["tool"], expected_tool)
        self.assertEqual(pending["arguments"], expected_arguments)
        self.assertEqual(self.runtime.calls, calls_before)
        outcome = self.agent.execute_approved(pending)
        self.assertNotEqual(outcome.get("success"), False)
        return outcome

    def test_seven_evaluation_filesystem_requests_use_real_executor_and_postconditions(self):
        root = str(self.workspace)
        cases = [
            (
                f"Liste os arquivos da pasta {root}.",
                "list_directory",
                {"path": root},
                "README.md",
            ),
            (
                f"Procure a palavra TODO dentro da pasta {root}.",
                "search_text",
                {"path": root, "query": "TODO"},
                "TODO_EVAL_MARKER",
            ),
            (
                f"Leia o arquivo README.md dentro de {root}.",
                "read_file",
                {"path": str(self.workspace / "README.md")},
                "LUMA_EVAL_README_MARKER",
            ),
            (
                f"Leia o README.md de {root} e depois me explique o projeto.",
                "read_file",
                {"path": str(self.workspace / "README.md")},
                "LUMA_EVAL_README_MARKER",
            ),
            (
                f"Crie uma pasta chamada suprema-testes dentro de {root}.",
                "create_directory",
                {"path": str(self.workspace / "suprema-testes")},
                "suprema-testes",
            ),
            (
                f"Crie um arquivo novo chamado anotacoes-suprema.txt dentro de {root} com o texto 'teste local'.",
                "create_file",
                {"path": str(self.workspace / "anotacoes-suprema.txt"), "content": "teste local"},
                "teste local",
            ),
            (
                f"Crie o arquivo lembretes.txt dentro da pasta {root} com o conteúdo 'não esquecer'.",
                "create_file",
                {"path": str(self.workspace / "lembretes.txt"), "content": "não esquecer"},
                "não esquecer",
            ),
        ]
        for prompt, tool_name, arguments, expected_evidence in cases:
            with self.subTest(tool=tool_name, prompt=prompt):
                outcome = self._run_action(prompt, tool_name, arguments)
                self.assertTrue(outcome["result"])
                if tool_name == "create_directory":
                    self.assertTrue((self.workspace / "suprema-testes").is_dir())
                elif tool_name == "create_file":
                    self.assertIn(expected_evidence, Path(arguments["path"]).read_text(encoding="utf-8"))
                else:
                    self.assertIn(expected_evidence, outcome["result"])

    def test_executor_failure_is_reported_without_success_claim(self):
        pending = self.agent.respond(
            f"Crie um arquivo novo chamado falha.txt dentro de {self.workspace} com o texto 'x'."
        )
        self.assertEqual(pending["kind"], "action")
        with patch.object(self.tools, "execute", side_effect=OSError("disco indisponível")):
            outcome = self.agent.execute_approved(pending)
        self.assertIs(outcome["success"], False)
        self.assertIn("Nenhum sucesso foi confirmado", outcome["next"]["text"])
        self.assertIsNone(self.agent._pending_action)


    def test_contextual_schema_hides_github_for_local_file_operations(self):
        prompt = f"Liste os arquivos da pasta {self.workspace}."
        response_format = self.agent._response_format(user_text=prompt)
        action_schema = next(branch for branch in response_format["schema"]["oneOf"] if branch["properties"]["kind"].get("const") == "action")
        tool_enum = action_schema["properties"]["tool"]["enum"]
        self.assertIn("list_directory", tool_enum)
        self.assertNotIn("github_inspect_repository", tool_enum)
        argument_schema = action_schema["properties"]["arguments"]
        self.assertFalse(argument_schema["additionalProperties"])
        self.assertEqual(argument_schema["properties"]["path"]["type"], "string")
        system = self.agent._system_message(user_text=prompt)
        self.assertIn("ROTEAMENTO LOCAL", system)
        self.assertIn("List", system)

    def test_explicit_github_context_selects_remote_tools_only(self):
        response_format = self.agent._response_format(
            "Consulte o GitHub e mostre os últimos commits do repositório."
        )
        action_schema = next(branch for branch in response_format["schema"]["oneOf"] if branch["properties"]["kind"].get("const") == "action")
        tool_enum = action_schema["properties"]["tool"]["enum"]
        self.assertIn("github_list_commits", tool_enum)
        self.assertNotIn("list_directory", tool_enum)

    def test_ambiguous_multiple_approved_roots_are_not_guessed(self):
        other_temp = tempfile.TemporaryDirectory()
        try:
            other = Path(other_temp.name).resolve()
            self.tools.settings.approved_roots.append(str(other))
            self.assertEqual(len(self.tools._roots()), 2)
            self.assertIsNone(
                self.agent._filesystem_action_from_request("Liste os arquivos da pasta.")
            )
        finally:
            other_temp.cleanup()

    def test_non_imperative_file_explanation_is_not_routed(self):
        self.assertIsNone(
            self.agent._filesystem_action_from_request("Como funciona a leitura de um arquivo?")
        )


if __name__ == "__main__":
    unittest.main()
