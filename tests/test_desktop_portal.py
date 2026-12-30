import unittest

from ia_suprema.desktop_portal import normalize_key, scaled_dimensions


class DesktopPortalHelpersTests(unittest.TestCase):
    def test_scaled_dimensions_preserves_ratio_and_caps_resolution(self):
        self.assertEqual(scaled_dimensions((1920, 1080)), (960, 540))
        self.assertEqual(scaled_dimensions((1280, 800)), (864, 540))
        self.assertEqual(scaled_dimensions((800, 600)), (800, 600))

    def test_scaled_dimensions_rejects_invalid_size(self):
        with self.assertRaises(ValueError):
            scaled_dimensions((0, 1080))

    def test_safe_keys_and_shortcuts_are_mapped(self):
        self.assertEqual(normalize_key("ENTER"), ((), 0xFF0D))
        self.assertEqual(normalize_key("CTRL+SHIFT+T"), ((0xFFE3, 0xFFE1), 0x0074))
        self.assertEqual(normalize_key("ALT+TAB"), ((0xFFE9,), 0xFF09))

    def test_arbitrary_text_and_unlisted_shortcuts_are_rejected(self):
        for value in ("rm -rf /", "a", "CTRL+ALT+DELETE", "F12"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_key(value)


if __name__ == "__main__":
    unittest.main()
