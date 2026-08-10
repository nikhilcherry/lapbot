"""Pick the right platform for whatever we're running on."""

from __future__ import annotations

import sys

from .base import Platform


class UnsupportedPlatform(RuntimeError):
    pass


def detect() -> Platform:
    if sys.platform.startswith("linux"):
        from .linux import LinuxPlatform

        return LinuxPlatform()
    if sys.platform == "win32":
        from .windows import WindowsPlatform

        return WindowsPlatform()
    if sys.platform == "darwin":
        from .darwin import DarwinPlatform

        return DarwinPlatform()
    raise UnsupportedPlatform(
        f"no platform support for {sys.platform!r} — "
        "lapbot knows about linux, win32 and darwin."
    )


__all__ = ["Platform", "UnsupportedPlatform", "detect"]
