import subprocess
import unittest
from unittest.mock import patch

from ia_suprema.desktop_portal import (
    check_gstreamer_elements, normalize_key, scaled_dimensions,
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


if __name__ == "__main__":
    unittest.main()
