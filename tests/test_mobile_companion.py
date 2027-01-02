import tempfile
import unittest
from pathlib import Path

from ia_suprema.mobile_companion import MobileCompanionStore, validate_mobile_command


class MobileCompanionStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = MobileCompanionStore(Path(self.tmp.name) / "mobile.sqlite3")
        self.registration = self.store.register_device("A075M")
        self.device_id = self.registration["device_id"]
        self.token = self.registration["device_token"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_authentication_and_hash_only_storage(self):
        self.assertEqual(self.store.authenticate(self.token), self.device_id)
        self.assertIsNone(self.store.authenticate("wrong-token"))
        import sqlite3
        with sqlite3.connect(self.store.path) as db:
            stored = db.execute("SELECT token_hash FROM devices WHERE id=?", (self.device_id,)).fetchone()[0]
        self.assertNotEqual(stored, self.token)

    def test_command_is_delivered_only_to_its_paired_device_and_result_returns(self):
        self.assertIsNone(self.store.enqueue_for_active("global_action", {"action": "BACK"}))
        self.store.update_heartbeat(self.device_id, {"foreground_service_active": True})
        queued = self.store.enqueue_for_active("global_action", {"action": "BACK"})
        self.assertIsNotNone(queued)
        command = self.store.next_command(self.device_id)
        self.assertEqual(command["id"], queued["command_id"])
        self.assertEqual(command["action"], "global_action")
        self.assertTrue(
            self.store.complete_command(
                self.device_id, command["id"], True, {"message": "Voltou"}
            )
        )
        result = self.store.wait_for_result(self.device_id, command["id"], timeout=0.1)
        self.assertEqual(result["state"], "completed")
        self.assertEqual(result["message"], "Voltou")

    def test_device_result_cannot_override_server_command_state_or_success(self):
        self.store.update_heartbeat(self.device_id, {"foreground_service_active": True})

        failed = self.store.enqueue_for_active("global_action", {"action": "BACK"})
        failed_command = self.store.next_command(self.device_id)
        self.assertEqual(failed_command["id"], failed["command_id"])
        self.assertTrue(self.store.complete_command(
            self.device_id, failed_command["id"], False,
            {"state": "completed", "ok": True, "error": "Android recusou a ação."},
        ))
        failed_result = self.store.wait_for_result(
            self.device_id, failed_command["id"], timeout=0.1
        )
        self.assertEqual(failed_result["state"], "failed")
        self.assertFalse(failed_result["ok"])
        self.assertEqual(failed_result["error"], "Android recusou a ação.")

        completed = self.store.enqueue_for_active("global_action", {"action": "HOME"})
        completed_command = self.store.next_command(self.device_id)
        self.assertEqual(completed_command["id"], completed["command_id"])
        self.assertTrue(self.store.complete_command(
            self.device_id, completed_command["id"], True,
            {"state": "failed", "ok": False, "message": "Tela inicial aberta."},
        ))
        completed_result = self.store.wait_for_result(
            self.device_id, completed_command["id"], timeout=0.1
        )
        self.assertEqual(completed_result["state"], "completed")
        self.assertTrue(completed_result["ok"])
        self.assertEqual(completed_result["message"], "Tela inicial aberta.")

    def test_newly_paired_device_is_not_marked_connected_until_heartbeat(self):
        self.assertFalse(self.store.device_status()["devices"][0]["connected"])
        self.store.update_heartbeat(self.device_id, {"foreground_service_active": True})
        self.assertTrue(self.store.device_status()["devices"][0]["connected"])

    def test_expired_command_is_not_delivered_later(self):
        import sqlite3
        self.store.update_heartbeat(self.device_id, {"foreground_service_active": True})
        queued = self.store.enqueue_for_active("global_action", {"action": "HOME"})
        with sqlite3.connect(self.store.path) as db:
            db.execute("UPDATE commands SET created_at=? WHERE id=?",
                       (0, queued["command_id"]))
        self.assertIsNone(self.store.next_command(self.device_id))
        result = self.store.wait_for_result(self.device_id, queued["command_id"], timeout=0.1)
        self.assertEqual(result["state"], "failed")
        self.assertIn("expirou", result["error"])

    def test_revoked_device_cannot_authenticate_or_receive_commands(self):
        self.assertTrue(self.store.revoke_device(self.device_id))
        self.assertIsNone(self.store.authenticate(self.token))
        self.assertIsNone(self.store.enqueue_for_active("global_action", {"action": "HOME"}))

    def test_command_vocabulary_rejects_shell_and_unknown_fields(self):
        with self.assertRaises(ValueError):
            validate_mobile_command("shell", {"command": "id"})
        with self.assertRaises(ValueError):
            validate_mobile_command("global_action", {"action": "BACK", "extra": "yes"})
        with self.assertRaises(ValueError):
            validate_mobile_command("global_action", {"action": "POWER_OFF"})

    def test_heartbeat_reports_capabilities_without_accepting_arbitrary_fields(self):
        status = {
            "accessibility_enabled": True,
            "notification_listener_enabled": False,
            "foreground_service_active": True,
            "unexpected_secret": "must not be stored",
        }
        self.assertTrue(self.store.update_heartbeat(self.device_id, status))
        row = self.store.list_devices()[0]
        self.assertEqual(row["capabilities"]["accessibility_enabled"], True)
        self.assertNotIn("unexpected_secret", row["capabilities"])


if __name__ == "__main__":
    unittest.main()
