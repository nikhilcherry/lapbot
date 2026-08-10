"""macOS. Not the target machine, but it was two probes away from working."""

from __future__ import annotations

import re
import subprocess

from .base import Platform, run

# ioreg prints the HID idle time in nanoseconds, buried in a property dump.
_HID_IDLE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')

# Ask System Events for the frontmost app. This needs Automation permission
# the first time; until it is granted the call fails and we report None.
_FRONTMOST = (
    'tell application "System Events" to get name of first application '
    "process whose frontmost is true"
)


class DarwinPlatform(Platform):
    name = "macos"

    @staticmethod
    def parse_idle(ioreg_output: str) -> float | None:
        match = _HID_IDLE.search(ioreg_output)
        return int(match.group(1)) / 1_000_000_000 if match else None

    def idle_seconds(self) -> float | None:
        out = run(["ioreg", "-c", "IOHIDSystem"], timeout=5.0)
        return self.parse_idle(out) if out else None

    def foreground_app(self) -> str | None:
        return run(["osascript", "-e", _FRONTMOST], timeout=5.0) or None

    def shutdown(self) -> None:
        # Via System Events so it doesn't need sudo — same as picking the
        # Apple menu item.
        subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to shut down'],
            check=True,
            capture_output=True,
            timeout=20,
        )
