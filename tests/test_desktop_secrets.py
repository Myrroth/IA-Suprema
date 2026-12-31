import subprocess
import unittest
from unittest.mock import call, patch

from ia_suprema import desktop_secrets


class DesktopSecretStoreTests(unittest.TestCase):
    def test_store_sends_secret_only_over_stdin_and_not_in_command_arguments(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, "", ""),
        ) as run:
            desktop_secrets.store_restore_token("opaque-restore-token-123456")

        args, kwargs = run.call_args
        self.assertEqual(args[0][0:2], ["/usr/bin/secret-tool", "store"])
        self.assertNotIn("opaque-restore-token-123456", " ".join(args[0]))
        self.assertEqual(kwargs["input"], "opaque-restore-token-123456")
        self.assertNotIn("stdin", kwargs)
        self.assertIn("purpose", args[0])
        self.assertIn("desktop-restore-token", args[0])

    def test_lookup_returns_only_nonempty_valid_token(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, "token-from-wallet\n", ""),
        ) as run:
            result = desktop_secrets.load_restore_token()
        self.assertEqual(result, "token-from-wallet")
        self.assertEqual(run.call_args.args[0][1], "lookup")
        self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)

    def test_missing_item_is_not_treated_as_a_restore_token(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 1, "", ""),
        ):
            self.assertIsNone(desktop_secrets.load_restore_token())

    def test_probe_stores_and_removes_an_ephemeral_item(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            side_effect=[
                subprocess.CompletedProcess([], 0, "", ""),
                subprocess.CompletedProcess([], 0, "", ""),
            ],
        ) as run:
            desktop_secrets.probe_secret_service()
        self.assertEqual(run.call_count, 2)
        store_args, store_kwargs = run.call_args_list[0]
        clear_args, clear_kwargs = run.call_args_list[1]
        self.assertEqual(store_args[0][1], "store")
        self.assertEqual(clear_args[0][1], "clear")
        self.assertEqual(
            store_args[0][store_args[0].index("session") + 1],
            clear_args[0][clear_args[0].index("session") + 1],
        )
        self.assertEqual(store_kwargs["input"], clear_kwargs.get("input"))

    def test_probe_fails_before_portal_consent_when_wallet_cannot_store(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 1, "", "No collection"),
        ):
            with self.assertRaisesRegex(RuntimeError, "não aceitou uma gravação"):
                desktop_secrets.probe_secret_service()

    def test_clear_reports_secret_service_errors(self):
        with patch.object(
            desktop_secrets.shutil, "which", return_value="/usr/bin/secret-tool"
        ), patch.object(
            desktop_secrets.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 1, "", "D-Bus unavailable"),
        ):
            with self.assertRaisesRegex(RuntimeError, "remover a autorização"):
                desktop_secrets.clear_restore_token()

    def test_invalid_restore_tokens_are_rejected(self):
        for token in ("", "token with spaces", "line\nbreak", "x" * 2049):
            with self.subTest(token_length=len(token)), self.assertRaises(ValueError):
                desktop_secrets.store_restore_token(token)

    def test_missing_secret_tool_fails_closed(self):
        with patch.object(desktop_secrets.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "instale libsecret"):
                desktop_secrets.probe_secret_service()


if __name__ == "__main__":
    unittest.main()
