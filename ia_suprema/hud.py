
"""Geometry helpers for Luma's floating desktop HUD."""

HUD_WIDTH = 760
HUD_HEIGHT = 460


def clamp_position(
    x: int,
    y: int,
    width: int,
    height: int,
    screen_width: int,
    screen_height: int,
) -> tuple[int, int]:
    """Keep a HUD rectangle reachable inside the current screen."""
    max_x = max(0, int(screen_width) - max(0, int(width)))
    max_y = max(0, int(screen_height) - max(0, int(height)))
    return (
        min(max(0, int(x)), max_x),
        min(max(0, int(y)), max_y),
    )


def bounded_height(
    requested_height: int,
    minimum: int = 174,
    maximum: int = 264,
) -> int:
    """Bound content-driven HUD height to a compact, usable range."""
    low = max(1, int(minimum))
    high = max(low, int(maximum))
    return min(high, max(low, int(requested_height)))
