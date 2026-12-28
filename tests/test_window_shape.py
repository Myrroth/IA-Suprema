import unittest

from ia_suprema.window_shape import apply_circular_window_shape


class CircularWindowShapeTests(unittest.TestCase):
    def test_rejects_zero_or_negative_window_dimensions(self):
        self.assertFalse(apply_circular_window_shape(0, 128))
        self.assertFalse(apply_circular_window_shape(-1, 128))
        self.assertFalse(apply_circular_window_shape(1, 0))
        self.assertFalse(apply_circular_window_shape(1, -8))

    def test_rejects_non_integer_arguments(self):
        self.assertFalse(apply_circular_window_shape("not-a-window", 128))
        self.assertFalse(apply_circular_window_shape(123, None))


if __name__ == "__main__":
    unittest.main()
