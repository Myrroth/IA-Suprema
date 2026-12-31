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

    def test_merge_task_uses_only_the_authenticated_loopback_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({"task": {"id": "0123456789ab", "state": "merged"}}).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.merge_task("0123456789ab")
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/tasks/0123456789ab/merge",
            )
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.headers["X-luma-internal-token"], "secret-local-token")
            self.assertEqual(result["state"], "merged")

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


    def test_wait_for_task_returns_only_after_worker_completion(self):
        client = LumaTaskClient()
        queued = {"id": "0123456789ab", "state": "running", "pending_permissions": []}
        completed = {
            "id": "0123456789ab", "state": "completed",
            "result": "resultado do agente", "diff_check": "passed",
            "pending_permissions": [],
        }
        with patch.object(client, "get_task", side_effect=[queued, completed]), \
             patch("ia_suprema.web.luma_client.time.sleep") as sleep:
            result = client.wait_for_task("0123456789ab", timeout=5, poll_interval=0.25)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["result"], "resultado do agente")
        sleep.assert_called_once()

    def test_wait_for_task_relays_approval_once_and_then_receives_result(self):
        client = LumaTaskClient()
        permission = {
            "id": "abcdef123456",
            "provider": "goose",
            "payload": {"options": [
                {"optionId": "allow-once", "kind": "allow_once"},
                {"optionId": "reject-once", "kind": "reject_once"},
            ]},
        }
        waiting = {
            "id": "0123456789ab", "state": "running",
            "pending_permissions": [permission],
        }
        completed = {
            "id": "0123456789ab", "state": "completed",
            "result": "agente concluiu", "pending_permissions": [],
        }
        handler = lambda item: item["provider"] == "goose"
        with patch.object(client, "get_task", side_effect=[waiting, completed]), \
             patch.object(client, "resolve_permission") as resolve, \
             patch("ia_suprema.web.luma_client.time.sleep"):
            result = client.wait_for_task(
                "0123456789ab", permission_handler=handler,
                timeout=5, poll_interval=0.25,
            )
        self.assertEqual(result["state"], "completed")
        resolve.assert_called_once_with("0123456789ab", "abcdef123456", "allow-once")

    def test_wait_for_task_rejects_pending_permissions_without_ui_handler(self):
        client = LumaTaskClient()
        permission = {
            "id": "abcdef123456",
            "payload": {"options": [
                {"optionId": "allow-once", "kind": "allow_once"},
                {"optionId": "reject-once", "kind": "reject_once"},
            ]},
        }
        with patch.object(client, "get_task", side_effect=[
            {"id": "0123456789ab", "state": "running", "pending_permissions": [permission]},
            {"id": "0123456789ab", "state": "completed", "pending_permissions": []},
        ]), patch.object(client, "resolve_permission") as resolve, \
             patch("ia_suprema.web.luma_client.time.sleep"):
            client.wait_for_task("0123456789ab", timeout=5, poll_interval=0.25)
        resolve.assert_called_once_with("0123456789ab", "abcdef123456", "reject-once")


    def test_pending_action_uses_the_authenticated_loopback_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            action = {
                "action_id": "a" * 32, "kind": "action",
                "tool": "open_application", "arguments": {"app": "brave"},
            }
            body = json.dumps({"action": action}).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.pending_action()
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/pending-action",
            )
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(result["action_id"], "a" * 32)

    def test_resolve_pending_action_posts_exact_action_id_to_loopback(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({"kind": "message", "text": "Ação concluída."}).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.resolve_pending_action(True, "b" * 32)
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/action",
            )
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.data), {
                "approved": True, "action_id": "b" * 32,
            })
            self.assertEqual(result["kind"], "message")

    def test_resolve_pending_action_rejects_invalid_ids_before_network(self):
        client = LumaTaskClient()
        with patch("ia_suprema.web.luma_client.urllib.request.urlopen") as open_url:
            with self.assertRaises(ValueError):
                client.resolve_pending_action(True, "short")
            open_url.assert_not_called()


    def test_pending_mission_resume_request_uses_internal_loopback_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({
                "request": {"id": "a" * 12, "mission_id": "b" * 12, "state": "pending"}
            }).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.pending_mission_resume_request()
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/mission-resume-requests/pending",
            )
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(result["id"], "a" * 12)

    def test_mission_resume_decision_uses_authenticated_patch_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({
                "request": {"id": "a" * 12, "state": "completed"}
            }).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.update_mission_resume_request(
                    "a" * 12, "completed", result="Retomada concluída."
                )
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/mission-resume-requests/" + "a" * 12,
            )
            self.assertEqual(request.method, "PATCH")
            self.assertEqual(json.loads(request.data), {
                "state": "completed", "result": "Retomada concluída.", "error": "",
            })
            self.assertEqual(result["state"], "completed")

    def test_mission_resume_decision_rejects_invalid_ids_and_states(self):
        client = LumaTaskClient()
        with patch("ia_suprema.web.luma_client.urllib.request.urlopen") as open_url:
            with self.assertRaises(ValueError):
                client.update_mission_resume_request("short", "running")
            with self.assertRaises(ValueError):
                client.update_mission_resume_request("a" * 12, "always")
            open_url.assert_not_called()


    def test_create_mission_atomically_links_the_mobile_start_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({"mission": {"id": "d" * 12, "state": "queued"}}).encode()
            client = LumaTaskClient()
            steps = [{
                "title": "Implementar",
                "prompt": "Implemente e teste.",
                "kind": "implementation",
                "depends_on": [],
            }]
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.create_mission("Criar app", steps, start_request_id="c" * 12)
            request = open_url.call_args.args[0]
            self.assertEqual(request.full_url, "https://127.0.0.1:8443/api/internal/luma/missions")
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(json.loads(request.data), {
                "goal": "Criar app", "steps": steps, "start_request_id": "c" * 12,
            })
            self.assertEqual(result["id"], "d" * 12)

    def test_get_mission_start_request_uses_non_conflicting_internal_route(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({
                "request": {"id": "c" * 12, "state": "created", "mission_id": "d" * 12}
            }).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.get_mission_start_request("c" * 12)
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/mission-start-requests/by-id/" + "c" * 12,
            )
            self.assertEqual(request.method, "GET")
            self.assertEqual(result["mission_id"], "d" * 12)


    def test_create_mission_artifact_uses_authenticated_internal_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({
                "artifact": {
                    "id": "a" * 12, "name": "implementation.patch",
                    "sha256": "b" * 64,
                }
            }).encode()
            client = LumaTaskClient()
            content = "diff --git a/a.py b/a.py\\n+print('ok')\\n"
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                result = client.create_mission_artifact(
                    "c" * 12, "c" * 12 + "-01", "implementation.patch",
                    "text/x-diff", content, "d" * 12,
                )
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/missions/"
                + "c" * 12 + "/artifacts",
            )
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.data), {
                "step_id": "c" * 12 + "-01",
                "name": "implementation.patch",
                "media_type": "text/x-diff",
                "content": content,
                "source_task_id": "d" * 12,
            })
            self.assertEqual(result["sha256"], "b" * 64)

    def test_list_mission_artifacts_uses_explicit_source_steps_and_content_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            token = Path(tmp) / "luma-internal-token"
            token.write_text("secret-local-token", encoding="utf-8")
            body = json.dumps({"artifacts": [{
                "step_id": "c" * 12 + "-01",
                "name": "verification.json",
                "content": "{\"ok\":true}",
            }]}).encode()
            client = LumaTaskClient()
            with patch("ia_suprema.web.luma_client.TOKEN_FILE", token), \
                 patch("ia_suprema.web.luma_client.urllib.request.urlopen",
                       return_value=_Response(body)) as open_url:
                artifacts = client.list_mission_artifacts(
                    "c" * 12, ["c" * 12 + "-01"], include_content=True
                )
            request = open_url.call_args.args[0]
            self.assertEqual(
                request.full_url,
                "https://127.0.0.1:8443/api/internal/luma/missions/"
                + "c" * 12 + "/artifacts?include_content=true&step_ids="
                + "c" * 12 + "-01",
            )
            self.assertEqual(request.get_header("X-luma-internal-token"), "secret-local-token")
            self.assertEqual(artifacts[0]["content"], "{\"ok\":true}")

    def test_artifact_client_rejects_oversized_content_and_invalid_step_lists(self):
        client = LumaTaskClient()
        with patch("ia_suprema.web.luma_client.urllib.request.urlopen") as open_url:
            with self.assertRaises(ValueError):
                client.create_mission_artifact(
                    "c" * 12, "c" * 12 + "-01", "too-large.txt",
                    "text/plain", "x" * 8193,
                )
            with self.assertRaises(ValueError):
                client.list_mission_artifacts("c" * 12, ["invalid-step"])
            self.assertEqual(client.list_mission_artifacts("c" * 12, []), [])
            open_url.assert_not_called()

if __name__ == "__main__":
    unittest.main()
