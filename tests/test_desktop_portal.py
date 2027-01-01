import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from ia_suprema.desktop_portal import (
    DesktopPortal, check_gstreamer_elements, normalize_key, scaled_dimensions,
)


class DesktopPortalHelpersTests(unittest.TestCase):
    def test_scaled_dimensions_preserves_ratio_and_caps_resolution(self):
        self.assertEqual(scaled_dimensions((1920, 1080)), (960, 540))
        self.assertEqual(scaled_dimensions((1280, 800)), (864, 540))
        self.assertEqual(scaled_dimensions((800, 600)), (720, 540))

    def test_scaled_dimensions_rejects_invalid_size(self):
        with self.assertRaises(ValueError):
            scaled_dimensions((0, 1080))

    def test_safe_keys_and_shortcuts_are_mapped(self):
        self.assertEqual(normalize_key("ENTER"), ((), 0xFF0D))
        self.assertEqual(normalize_key("CTRL+SHIFT+T"), ((0xFFE3, 0xFFE1), 0x0074))
        self.assertEqual(normalize_key("ALT+TAB"), ((0xFFE9,), 0xFF09))

    def test_gstreamer_preflight_accepts_pipewire_and_jpeg_elements(self):
        with (
            patch("ia_suprema.desktop_portal.shutil.which", return_value="/usr/bin/gst-inspect-1.0"),
            patch(
                "ia_suprema.desktop_portal.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, "", ""),
            ) as run,
        ):
            check_gstreamer_elements()

        self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["pipewiresrc", "jpegenc"])

    def test_gstreamer_preflight_explains_missing_jpeg_package_and_registry(self):
        with (
            patch("ia_suprema.desktop_portal.shutil.which", return_value="/usr/bin/gst-inspect-1.0"),
            patch(
                "ia_suprema.desktop_portal.subprocess.run",
                side_effect=[
                    subprocess.CompletedProcess([], 0, "", ""),
                    subprocess.CompletedProcess([], 1, "", "no element"),
                ],
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "gst-plugins-good") as error:
                check_gstreamer_elements()

        self.assertIn("registry.*.bin", str(error.exception))
        self.assertIn("gst-inspect-1.0 jpegenc", str(error.exception))

    def test_gstreamer_preflight_reports_missing_inspector(self):
        with patch("ia_suprema.desktop_portal.shutil.which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "GStreamer"):
                check_gstreamer_elements()

    def test_arbitrary_text_and_unlisted_shortcuts_are_rejected(self):
        for value in ("rm -rf /", "a", "CTRL+ALT+DELETE", "F12"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_key(value)


class DesktopPortalPersistenceTests(unittest.IsolatedAsyncioTestCase):
    def test_kde_portal_package_version_is_parsed_from_pacman(self):
        with patch(
            "ia_suprema.desktop_portal.shutil.which", return_value="/usr/bin/pacman"
        ), patch(
            "ia_suprema.desktop_portal.subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 0, "xdg-desktop-portal-kde 6.6.6-1\n", ""
            ),
        ):
            self.assertEqual(DesktopPortal._installed_kde_portal_version(), (6, 6, 6))

    async def test_persistent_consent_requires_remote_desktop_v2(self):
        portal = DesktopPortal()
        portal._portal_interface_version = AsyncMock(return_value=1)
        portal._installed_kde_portal_version = lambda: (6, 8, 4)
        with patch("ia_suprema.desktop_secrets.probe_secret_service") as probe:
            with self.assertRaisesRegex(RuntimeError, "RemoteDesktop v2"):
                await portal._check_persistent_support()
        probe.assert_not_called()

    async def test_persistent_consent_requires_kde_portal_666(self):
        portal = DesktopPortal()
        portal._portal_interface_version = AsyncMock(return_value=2)
        portal._installed_kde_portal_version = lambda: (6, 6, 5)
        with patch("ia_suprema.desktop_secrets.probe_secret_service") as probe:
            with self.assertRaisesRegex(RuntimeError, "6.6.6"):
                await portal._check_persistent_support()
        probe.assert_not_called()

    async def test_persistent_consent_preflights_secret_service(self):
        portal = DesktopPortal()
        portal._portal_interface_version = AsyncMock(return_value=2)
        portal._installed_kde_portal_version = lambda: (6, 6, 6)
        with patch(
            "ia_suprema.desktop_secrets.probe_secret_service",
            side_effect=RuntimeError("wallet locked"),
        ):
            with self.assertRaisesRegex(RuntimeError, "KDE Wallet"):
                await portal._check_persistent_support()

    async def _run_fake_session(self, start_result, restore_token="old-token"):
        portal = DesktopPortal()
        portal._check_persistent_support = AsyncMock()
        portal._connect = AsyncMock()
        requests = []

        async def fake_request(interface, member, signature, body, options, **kwargs):
            requests.append((interface, member, signature, body, options))
            if member == "CreateSession":
                return {"session_handle": "/org/freedesktop/portal/session/1"}
            if member == "Start":
                return start_result
            return {}

        portal._portal_request = AsyncMock(side_effect=fake_request)
        portal._method = AsyncMock(
            return_value=SimpleNamespace(unix_fds=[55], body=[0])
        )
        fake_dbus = SimpleNamespace(Variant=lambda kind, value: (kind, value))
        return portal, requests, fake_dbus, restore_token

    async def test_restore_token_is_rotated_and_saved_only_after_portal_returns_new_token(self):
        started = {
            "streams": [(7, {"size": (1920, 1080), "logical_size": (1920, 1080)})],
            "devices": 3,
            "restore_token": "new-token-from-portal",
        }
        portal, requests, fake_dbus, old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token", return_value=old_token) as load, \
             patch("ia_suprema.desktop_secrets.store_restore_token") as store:
            await portal._open_session(with_input=True, persistent=True)
            device_options = next(item[4] for item in requests if item[1] == "SelectDevices")
            self.assertEqual(device_options["persist_mode"], ("u", 2))
            self.assertEqual(device_options["restore_token"], ("s", old_token))
            store.assert_called_once_with("new-token-from-portal")
            load.assert_called_once()
            self.assertTrue(portal._persistence_active)
            self.assertEqual(portal._devices, 3)
            await portal._close_session()

    async def test_kde_denial_of_restore_checkbox_keeps_session_only_and_clears_consumed_token(self):
        started = {
            "streams": [(7, {"size": (1280, 720), "logical_size": (1280, 720)})],
            "devices": 3,
        }
        portal, requests, fake_dbus, _old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token", return_value=None), \
             patch("ia_suprema.desktop_secrets.store_restore_token") as store, \
             patch("ia_suprema.desktop_secrets.clear_restore_token") as clear:
            await portal._open_session(with_input=True, persistent=True)
            store.assert_not_called()
            clear.assert_called_once()
            self.assertFalse(portal._persistence_active)
            await portal._close_session()

    async def test_regular_session_never_reads_or_requests_restore_token(self):
        started = {
            "streams": [(7, {"size": (1280, 720), "logical_size": (1280, 720)})],
            "devices": 3,
        }
        portal, requests, fake_dbus, _old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token") as load, \
             patch("ia_suprema.desktop_secrets.store_restore_token") as store:
            await portal._open_session(with_input=True, persistent=False)
            options = next(item[4] for item in requests if item[1] == "SelectDevices")
            self.assertEqual(options, {"types": ("u", 3)})
            load.assert_not_called()
            store.assert_not_called()
            portal._check_persistent_support.assert_not_called()
            await portal._close_session()

    async def test_partial_device_grant_clears_persistent_token_and_closes_session(self):
        started = {
            "streams": [(7, {"size": (1280, 720), "logical_size": (1280, 720)})],
            "devices": 1,
            "restore_token": "token-for-incomplete-input",
        }
        portal, _requests, fake_dbus, _old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token", return_value=None), \
             patch("ia_suprema.desktop_secrets.store_restore_token") as store, \
             patch("ia_suprema.desktop_secrets.clear_restore_token") as clear:
            with self.assertRaisesRegex(RuntimeError, "teclado e ponteiro"):
                await portal._enable_input(persistent=True)
        store.assert_called_once_with("token-for-incomplete-input")
        clear.assert_called_once()
        self.assertIsNone(portal._session_handle)
        self.assertFalse(portal._persistence_active)
        self.assertEqual(portal._devices, 0)

    async def test_partial_device_grant_closes_session_even_if_wallet_cleanup_fails(self):
        started = {
            "streams": [(7, {"size": (1280, 720), "logical_size": (1280, 720)})],
            "devices": 1,
            "restore_token": "token-for-partial-grant",
        }
        portal, _requests, fake_dbus, _old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token", return_value=None), \
             patch("ia_suprema.desktop_secrets.store_restore_token"), \
             patch(
                 "ia_suprema.desktop_secrets.clear_restore_token",
                 side_effect=RuntimeError("wallet unavailable"),
             ):
            with self.assertRaisesRegex(RuntimeError, "wallet unavailable"):
                await portal._enable_input(persistent=True)
        self.assertIsNone(portal._session_handle)
        self.assertFalse(portal._persistence_active)

    async def test_failed_token_storage_closes_session_and_clears_old_token(self):
        started = {
            "streams": [(7, {"size": (1280, 720), "logical_size": (1280, 720)})],
            "devices": 3,
            "restore_token": "new-token",
        }
        portal, _requests, fake_dbus, _old_token = await self._run_fake_session(started)
        with patch.dict(sys.modules, {"dbus_next": fake_dbus}), \
             patch("ia_suprema.desktop_portal.os.dup", return_value=77), \
             patch("ia_suprema.desktop_portal.os.close"), \
             patch("ia_suprema.desktop_secrets.load_restore_token", return_value=None), \
             patch(
                 "ia_suprema.desktop_secrets.store_restore_token",
                 side_effect=RuntimeError("wallet unavailable"),
             ), patch("ia_suprema.desktop_secrets.clear_restore_token") as clear:
            with self.assertRaisesRegex(RuntimeError, "wallet unavailable"):
                await portal._open_session(with_input=True, persistent=True)
        clear.assert_called()
        self.assertIsNone(portal._session_handle)
        self.assertFalse(portal._persistence_active)




if __name__ == "__main__":
    unittest.main()
