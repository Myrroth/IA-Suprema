"""Optional X11/XWayland window shaping for the compact Luma orb.

Tk's overrideredirect windows are rectangular by default. On X11 and XWayland,
the Shape extension lets the compositor expose only the circular part of the
window. Failure is harmless: the orb artwork still renders without the mask.
"""
from __future__ import annotations

import ctypes
import ctypes.util


def apply_circular_window_shape(window_id: int, size: int) -> bool:
    """Apply a circular XShape bounding mask to an existing Tk window.

    Returns False when no X display or Shape extension is available. This is
    best-effort because some Wayland-native backends do not expose an X display.
    """
    try:
        window_id = int(window_id)
        size = int(size)
    except (TypeError, ValueError, OverflowError):
        return False
    if window_id <= 0 or size <= 0:
        return False

    x11_name = ctypes.util.find_library("X11")
    xext_name = ctypes.util.find_library("Xext")
    if not x11_name or not xext_name:
        return False

    display = None
    pixmap = 0
    gc = None
    try:
        x11 = ctypes.CDLL(x11_name)
        xext = ctypes.CDLL(xext_name)

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XCreatePixmap.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_uint,
            ctypes.c_uint, ctypes.c_uint,
        ]
        x11.XCreatePixmap.restype = ctypes.c_ulong
        x11.XCreateGC.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.c_void_p,
        ]
        x11.XCreateGC.restype = ctypes.c_void_p
        x11.XSetForeground.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
        ]
        x11.XFillRectangle.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
        ]
        x11.XFillArc.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_uint,
            ctypes.c_int, ctypes.c_int,
        ]
        x11.XFreeGC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XFlush.argtypes = [ctypes.c_void_p]
        xext.XShapeQueryExtension.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        xext.XShapeQueryExtension.restype = ctypes.c_int
        xext.XShapeCombineMask.argtypes = [
            ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, ctypes.c_ulong, ctypes.c_int,
        ]

        display = x11.XOpenDisplay(None)
        if not display:
            return False

        event_base = ctypes.c_int()
        error_base = ctypes.c_int()
        if not xext.XShapeQueryExtension(
            display, ctypes.byref(event_base), ctypes.byref(error_base)
        ):
            return False

        drawable = ctypes.c_ulong(int(window_id))
        pixmap = x11.XCreatePixmap(
            display, drawable, int(size), int(size), 1
        )
        if not pixmap:
            return False

        gc = x11.XCreateGC(display, pixmap, 0, None)
        if not gc:
            return False

        # A depth-1 pixmap starts undefined; clear it before drawing the mask.
        x11.XSetForeground(display, gc, 0)
        x11.XFillRectangle(
            display, pixmap, gc, 0, 0, int(size), int(size)
        )
        x11.XSetForeground(display, gc, 1)
        x11.XFillArc(
            display, pixmap, gc, 0, 0, int(size), int(size), 0, 360 * 64
        )

        # ShapeBounding = 0, ShapeSet = 0.
        xext.XShapeCombineMask(
            display, drawable, 0, 0, 0, pixmap, 0
        )
        x11.XFlush(display)
        return True
    except (AttributeError, OSError, TypeError, ValueError):
        return False
    finally:
        if display:
            try:
                if gc:
                    x11.XFreeGC(display, gc)
                if pixmap:
                    x11.XFreePixmap(display, pixmap)
                x11.XCloseDisplay(display)
            except Exception:
                pass
