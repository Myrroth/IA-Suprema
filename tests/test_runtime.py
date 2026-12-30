import json
import unittest
from unittest.mock import MagicMock, Mock, patch

from ia_suprema.config import Settings
from ia_suprema.runtime import LocalModelRuntime


class RuntimeReasoningTests(unittest.TestCase):
    def _run_chat(self, supported: bool, budget: int, response_tokens: int = 1600):
        runtime = LocalModelRuntime(Settings())
        runtime.reasoning_supported = supported
        response = Mock()
        response.read.return_value = json.dumps({
            "choices": [{"message": {"content": "{\"kind\":\"message\",\"text\":\"ok\"}"}}]
        }).encode("utf-8")
        manager = MagicMock()
        manager.__enter__.return_value = response
        manager.__exit__.return_value = False
        with patch("ia_suprema.runtime.urllib.request.urlopen", return_value=manager) as urlopen:
            result = runtime.chat(
                [{"role": "user", "content": "Analise este problema."}],
                thinking_budget_tokens=budget,
                response_tokens=response_tokens,
            )
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        return result, payload

    def test_new_llama_cpp_uses_per_request_reasoning_budget(self):
        result, payload = self._run_chat(supported=True, budget=768)
        self.assertEqual(result, "{\"kind\":\"message\",\"text\":\"ok\"}")
        self.assertEqual(payload["thinking_budget_tokens"], 768)
        self.assertNotIn("chat_template_kwargs", payload)
        self.assertEqual(payload["max_tokens"], 2368)
        self.assertEqual(payload["temperature"], 0.6)
        self.assertEqual(payload["top_k"], 20)

    def test_simple_request_can_disable_thinking_without_extra_tokens(self):
        _result, payload = self._run_chat(supported=True, budget=0)
        self.assertEqual(payload["thinking_budget_tokens"], 0)
        self.assertEqual(payload["max_tokens"], 1600)
        self.assertEqual(payload["temperature"], 0.25)

    def test_older_llama_cpp_uses_compatible_template_toggle(self):
        _result, payload = self._run_chat(supported=False, budget=256)
        self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": True})
        self.assertNotIn("thinking_budget_tokens", payload)
        self.assertEqual(payload["max_tokens"], 1856)

    def test_long_response_budget_is_accepted_without_exceeding_the_generation_cap(self):
        _result, payload = self._run_chat(
            supported=True, budget=768, response_tokens=4096
        )
        self.assertEqual(payload["max_tokens"], 4864)
        self.assertEqual(payload["thinking_budget_tokens"], 768)

    def test_reasoning_budget_rejects_invalid_values(self):
        runtime = LocalModelRuntime(Settings())
        with self.assertRaises(ValueError):
            runtime.chat([], thinking_budget_tokens=-1)
        with self.assertRaises(ValueError):
            runtime.chat([], thinking_budget_tokens=2049)
        with self.assertRaises(ValueError):
            runtime.chat([], thinking_budget_tokens=True)
        with self.assertRaises(ValueError):
            runtime.chat([], response_tokens=100)
        with self.assertRaises(ValueError):
            runtime.chat([], response_tokens=5000)

    def test_reasoning_support_requires_both_runtime_controls(self):
        with patch(
            "ia_suprema.runtime.subprocess.run",
            return_value=Mock(stdout="--reasoning on/off --reasoning-budget N", stderr=""),
        ):
            self.assertTrue(LocalModelRuntime._supports_bounded_reasoning("llama-server"))
        with patch(
            "ia_suprema.runtime.subprocess.run",
            return_value=Mock(stdout="--reasoning on/off", stderr=""),
        ):
            self.assertFalse(LocalModelRuntime._supports_bounded_reasoning("llama-server"))


if __name__ == "__main__":
    unittest.main()
