import unittest

from ia_suprema.hud import HUD_HEIGHT, HUD_WIDTH, bounded_height, clamp_position


class HudGeometryTests(unittest.TestCase):
    def test_floating_hud_has_tablet_overlay_dimensions(self):
        self.assertEqual((HUD_WIDTH, HUD_HEIGHT), (760, 460))
        self.assertEqual(
            clamp_position(1200, 500, HUD_WIDTH, HUD_HEIGHT, 1920, 1080),
            (1160, 500),
        )
    def test_position_remains_inside_screen(self):
        self.assertEqual(
            clamp_position(1600, 900, 440, 220, 1920, 1080),
            (1480, 860),
        )

    def test_position_is_clamped_at_top_left(self):
        self.assertEqual(
            clamp_position(-30, -12, 440, 220, 1920, 1080),
            (0, 0),
        )

    def test_small_screen_keeps_window_origin_reachable(self):
        self.assertEqual(
            clamp_position(400, 300, 800, 600, 640, 480),
            (0, 0),
        )

    def test_height_stays_within_compact_bounds(self):
        self.assertEqual(bounded_height(80), 174)
        self.assertEqual(bounded_height(210), 210)
        self.assertEqual(bounded_height(900), 264)

    def test_custom_height_bounds_are_normalized(self):
        self.assertEqual(bounded_height(8, minimum=120, maximum=200), 120)
        self.assertEqual(bounded_height(250, minimum=200, maximum=150), 200)


if __name__ == "__main__":
    unittest.main()
