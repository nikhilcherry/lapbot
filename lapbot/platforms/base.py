"""What every platform has to be able to answer."""

from __future__ import annotations

import shutil
import subprocess


class Platform:
    """One machine's OS-specific bits.

    The two probes return ``None`` rather than a fake value when the OS can't
    answer. "I don't know how idle you are" and "you have been idle for 0
    seconds" are very different claims, and only one of them is true on a
    Wayland desktop with no idle backend available.
    """

    name = "unknown"

    def idle_seconds(self) -> float | None:
        """Seconds since the last keyboard/mouse input, or None if unknowable."""
        return None

    def foreground_app(self) -> str | None:
        """Process name of the focused window, or None if unknowable."""
        return None

    def shutdown(self) -> None:
        """Power the machine off now. The countdown already happened."""
        raise NotImplementedError

    def describe(self) -> str:
        """One line naming which backends actually got picked, for the log."""
        return self.name


def run(cmd: list[str], timeout: float = 5.0) -> str | None:
    """Run a command, return stdout, or None if it isn't there or it failed.

    Most OS probes here are "shell out to the thing that knows", so this is the
    single place that swallows the resulting mess.
    """
    if shutil.which(cmd[0]) is None:
        return None
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip()
