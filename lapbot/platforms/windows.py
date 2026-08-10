"""Windows. Same two win32 calls the agent has always used, just boxed up."""

from __future__ import annotations

import ctypes
import subprocess

from .base import Platform


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


class WindowsPlatform(Platform):
    name = "windows"

    def idle_seconds(self) -> float | None:
        info = _LastInputInfo()
        info.cbSize = ctypes.sizeof(_LastInputInfo)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        # Both are 32-bit millisecond counters that wrap after ~49 days of
        # uptime; masking keeps the subtraction right across the wrap instead
        # of reporting a 49-day idle time.
        elapsed = (ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
        return elapsed / 1000.0

    def foreground_app(self) -> str | None:
        import psutil

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        try:
            return psutil.Process(pid.value).name()
        except psutil.Error:
            return None

    def shutdown(self) -> None:
        # /t 0 because lapbot runs its own cancellable countdown first.
        subprocess.run(
            ["shutdown", "/s", "/t", "0"], check=True, capture_output=True, timeout=20
        )
