from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes


def apply_title_bar(hwnd: int) -> None:
    if sys.platform != "win32" or sys.getwindowsversion().build < 22000:
        return
    try:
        set_attribute = ctypes.windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        set_attribute.restype = ctypes.c_long
        # COLORREF stores red in the low byte, followed by green and blue.
        for attr, value in ((20, 1), (35, 0x20110B), (34, 0x3B291E)):
            data = wintypes.DWORD(value)
            set_attribute(hwnd, attr, ctypes.byref(data), ctypes.sizeof(data))
    except (AttributeError, OSError):
        pass
