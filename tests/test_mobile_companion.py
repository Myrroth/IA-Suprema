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
