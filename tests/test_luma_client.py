import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ia_suprema.web.luma_client import LumaTaskClient


class _Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.body[:limit]


class LumaTaskClientTests(unittest.TestCase):
    def test_bridge_is_available_only_when_internal_token_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token):
                self.assertFalse(client.available)
                token.write_text("a" * 64, encoding="utf-8")
                self.assertTrue(client.available)

    def test_submit_uses_only_the_loopback_internal_api_and_token_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({"task": {"id": "0123456789ab"}}).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.submit("Revise os testes", "codex")
            request = open_url.call_args.args[0]
            self.assertEqual(request.full_url, "https://127.0.0.1:8443/api/internal/luma/tasks")
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(json.loads(request.data), {
                "prompt": "Revise os testes", "agent_id": "codex",
            })
            self.assertEqual(result["task"]["id"], "0123456789ab")

    def test_server_ready_checks_the_loopback_coordinator(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            client = LumaTaskClient()
            body = json.dumps({"ok": True, "task_service": True}).encode()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                self.assertTrue(client.server_ready())
            self.assertEqual(open_url.call_args.kwargs["timeout"], 2)

    def test_server_ready_returns_false_when_coordinator_is_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       side_effect=OSError("offline")):
                self.assertFalse(client.server_ready())

    def test_missing_token_fails_closed_before_network_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "missing-token"
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen") as open_url:
                with self.assertRaisesRegex(RuntimeError, "não está configurada"):
                    client.submit("Melhore a Luma")
                open_url.assert_not_called()


if __name__ == "__main__":
    unittest.main()
