import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from ia_suprema.control_diagnostics import collect_control_readiness


class ControlReadinessDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.settings_path = Path(self.temp.name) / "settings.json"
        self.environment = {
            "XDG_SESSION_TYPE": "wayland",
            "WAYLAND_DISPLAY": "wayland-0",
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        }

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def _ready_dependencies(command_runner=None):
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        return {
            "executable_finder": lambda name: f"/usr/bin/{name}",
            "module_finder": lambda name: object() if name in {"dbus_next", "pyatspi"} else None,
            "command_runner": command_runner or run,
        }, calls

    def test_diagnostic_is_read_only_and_reports_missing_prerequisites(self):
        self.settings_path.write_text("{}", encoding="utf-8")
        dependencies, calls = self._ready_dependencies()
        result = collect_control_readiness(
            None, settings_path=self.settings_path, environ={},
            now=1000, **dependencies,
        )
        self.assertEqual(result["mode"], "read_only_preflight")
        self.assertFalse(result["physical_actions_executed"])
        self.assertFalse(result["desktop"]["accessibility"]["ready_for_opt_in_inspection"])
        self.assertFalse(result["desktop"]["visual_portal"]["prerequisites_ready"])
        self.assertFalse(result["android"]["command_bridge_ready"])
        self.assertFalse(result["android"]["physical_command_tested"])
        self.assertTrue(all(call[0] in {"busctl", "gst-inspect-1.0"} for call in calls))
        self.assertFalse(any("Start" in call or "NotifyPointer" in call for call in calls))

    def test_visual_prerequisites_do_not_claim_kde_consent_or_live_session(self):
        self.settings_path.write_text(
            json.dumps({"desktop_access_enabled": False}),
            encoding="utf-8",
        )
        dependencies, calls = self._ready_dependencies()
        result = collect_control_readiness(
            None, settings_path=self.settings_path, environ=self.environment,
            now=1000, **dependencies,
        )
        visual = result["desktop"]["visual_portal"]
        self.assertTrue(visual["prerequisites_ready"])
        self.assertFalse(visual["live_session_authorized"])
        self.assertTrue(visual["fresh_kde_consent_required"])
        self.assertEqual(visual["blockers"], [])
        self.assertFalse(result["desktop"]["accessibility"]["ready_for_opt_in_inspection"])
        self.assertEqual(
            [call[3] for call in calls if call[0] == "busctl"],
            ["org.freedesktop.portal.Desktop", "org.a11y.Bus"],
        )

    def test_atspi_readiness_requires_explicit_opt_in_and_all_prerequisites(self):
        self.settings_path.write_text(
            json.dumps({"desktop_access_enabled": True}),
            encoding="utf-8",
        )
        dependencies, _ = self._ready_dependencies()
        result = collect_control_readiness(
            None, settings_path=self.settings_path, environ=self.environment,
            now=1000, **dependencies,
        )
        accessibility = result["desktop"]["accessibility"]
        self.assertTrue(accessibility["prerequisites_ready"])
        self.assertTrue(accessibility["opt_in_enabled"])
        self.assertTrue(accessibility["ready_for_opt_in_inspection"])
        self.assertFalse(accessibility["live_accessibility_tree_tested"])

    def test_android_heartbeat_and_capabilities_are_summarized_without_identifiers(self):
        store = Mock()
        store.device_status.return_value = {
            "connected_count": 1,
            "devices": [
                {
                    "id": "private-device-id",
                    "name": "Meu telefone pessoal",
                    "connected": True,
                    "revoked": False,
                    "last_seen": 990,
                    "capabilities": {
                        "foreground_service_active": True,
                        "accessibility_enabled": True,
                        "notification_listener_enabled": False,
                    },
                },
                {
                    "id": "offline-device",
                    "name": "Telefone antigo",
                    "connected": False,
                    "revoked": False,
                    "last_seen": 800,
                    "capabilities": {
                        "foreground_service_active": False,
                        "accessibility_enabled": True,
                        "notification_listener_enabled": True,
                    },
                },
                {
                    "id": "revoked-device",
                    "name": "Revogado",
                    "connected": False,
                    "revoked": True,
                    "last_seen": 700,
                    "capabilities": {},
                },
            ],
        }
        dependencies, _ = self._ready_dependencies()
        result = collect_control_readiness(
            store, settings_path=self.settings_path, environ=self.environment,
            now=1000, **dependencies,
        )
        android = result["android"]
        self.assertEqual(android["paired_device_count"], 2)
        self.assertEqual(android["connected_device_count"], 1)
        self.assertTrue(android["command_bridge_ready"])
        self.assertTrue(android["accessibility_actions_ready"])
        self.assertFalse(android["notification_actions_ready"])
        self.assertEqual(android["devices"][0]["last_seen_age_seconds"], 10)
        serialized = json.dumps(android, ensure_ascii=False)
        self.assertNotIn("private-device-id", serialized)
        self.assertNotIn("Meu telefone pessoal", serialized)
        self.assertNotIn("offline-device", serialized)
        self.assertFalse(android["physical_command_tested"])

    def test_android_without_fresh_heartbeat_is_not_command_ready(self):
        store = Mock()
        store.device_status.return_value = {
            "devices": [{
                "id": "device",
                "connected": False,
                "revoked": False,
                "last_seen": 900,
                "capabilities": {
                    "foreground_service_active": False,
                    "accessibility_enabled": True,
                    "notification_listener_enabled": True,
                },
            }]
        }
        dependencies, _ = self._ready_dependencies()
        result = collect_control_readiness(
            store, settings_path=self.settings_path, environ={},
            now=1000, **dependencies,
        )
        android = result["android"]
        self.assertEqual(android["paired_device_count"], 1)
        self.assertEqual(android["connected_device_count"], 0)
        self.assertFalse(android["command_bridge_ready"])
        self.assertFalse(android["accessibility_actions_ready"])
        self.assertFalse(android["notification_actions_ready"])

    def test_android_store_failure_returns_sanitized_unavailable_state(self):
        store = Mock()
        store.device_status.side_effect = RuntimeError("private path or database details")
        dependencies, _ = self._ready_dependencies()
        result = collect_control_readiness(
            store, settings_path=self.settings_path, environ={},
            now=1000, **dependencies,
        )
        android = result["android"]
        self.assertFalse(android["command_bridge_ready"])
        self.assertIn("RuntimeError", android["reason"])
        self.assertNotIn("private path", android["reason"])

    def test_missing_or_malformed_settings_fail_closed(self):
        self.settings_path.write_text("{bad json", encoding="utf-8")
        dependencies, _ = self._ready_dependencies()
        result = collect_control_readiness(
            None, settings_path=self.settings_path, environ=self.environment,
            now=1000, **dependencies,
        )
        self.assertFalse(result["desktop"]["accessibility"]["opt_in_enabled"])
        self.assertFalse(result["desktop"]["accessibility"]["ready_for_opt_in_inspection"])


if __name__ == "__main__":
    unittest.main()
