"""Turning "what is this machine doing" into one short line of text."""

from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Callable

from .config import Config, normalise_process
from .platforms import Platform

RENDERING = "rendering"
DOWNLOADING = "downloading"
IDLE = "idle"
ACTIVE = "active"


def human_duration(seconds: float) -> str:
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h{minutes:02d}m" if minutes else f"{hours}h"


def human_rate(kbps: float) -> str:
    return f"{kbps / 1024:.1f} MB/s" if kbps >= 1024 else f"{kbps:.0f} KB/s"


@dataclass(frozen=True)
class Status:
    state: str
    foreground: str | None = None
    matched_render: tuple[str, ...] = ()
    tracked: tuple[str, ...] = ()
    download_kbps: float = 0.0
    idle_seconds: float | None = None
    battery_percent: int | None = None
    on_battery: bool | None = None
    # Set while a shutdown countdown is running, so /status during the window
    # says so instead of cheerfully reporting "active".
    note: str | None = None

    def summary(self) -> str:
        """The string that ends up in Telegram, so keep it short."""
        if self.state == RENDERING:
            head = f"rendering ({', '.join(self.matched_render)})"
        elif self.state == DOWNLOADING:
            head = f"downloading ({human_rate(self.download_kbps)})"
        elif self.state == IDLE:
            head = f"idle ({human_duration(self.idle_seconds or 0)})"
        elif self.foreground:
            head = f"active ({self.foreground})"
        else:
            head = ACTIVE

        parts = [head] if self.note is None else [self.note, head]
        if self.tracked:
            parts.append("running: " + ", ".join(self.tracked))
        if self.battery_percent is not None:
            plug = "discharging" if self.on_battery else "charging"
            parts.append(f"battery {self.battery_percent}% {plug}")
        return " · ".join(parts)


def _default_process_names() -> set[str]:
    import psutil

    return {p.info["name"] for p in psutil.process_iter(["name"]) if p.info.get("name")}


def _default_bytes_received() -> int:
    import psutil

    return psutil.net_io_counters().bytes_recv


def _default_battery() -> tuple[int | None, bool | None]:
    import psutil

    battery = psutil.sensors_battery()
    if battery is None:  # desktop, VM, or a kernel that won't say
        return None, None
    return int(battery.percent), not battery.power_plugged


def _matches(needles: Iterable[str], haystack: Iterable[str]) -> tuple[str, ...]:
    """Substring match on normalised names, so "chrome" finds chrome.exe,
    chrome, Google Chrome and chrome_crashpad_handler."""
    normalised = [normalise_process(name) for name in haystack]
    return tuple(
        needle for needle in needles if any(needle in name for name in normalised)
    )


class StatusProbe:
    """Everything the agent measures, in one place.

    The OS-touching bits are injected so the tests can run the real logic
    without a real laptop underneath it.
    """

    def __init__(
        self,
        config: Config,
        platform: Platform,
        *,
        process_names: Callable[[], set[str]] = _default_process_names,
        bytes_received: Callable[[], int] = _default_bytes_received,
        battery: Callable[[], tuple[int | None, bool | None]] = _default_battery,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._platform = platform
        self._process_names = process_names
        self._bytes_received = bytes_received
        self._battery = battery
        self._clock = clock
        self._last_bytes = bytes_received()
        self._last_sample = clock()

    def download_kbps(self) -> float:
        """Receive rate since the previous call.

        Has to be called once per tick, unconditionally — these are deltas, so
        skipping a call silently averages the rate over a longer window and
        makes the next reading wrong.
        """
        now_bytes = self._bytes_received()
        now = self._clock()
        elapsed = now - self._last_sample
        if elapsed <= 0:
            return 0.0
        delta = now_bytes - self._last_bytes
        self._last_bytes, self._last_sample = now_bytes, now
        if delta < 0:  # counter reset: the interface came back up
            return 0.0
        return delta / 1024 / elapsed

    def sample(self) -> Status:
        # Measure everything first, decide afterwards. The old version
        # returned early on "rendering" and left the network counters stale.
        running = self._process_names()
        rate = self.download_kbps()
        idle = self._platform.idle_seconds()
        percent, on_battery = self._battery()

        cfg = self._config
        rendering = _matches(cfg.render_processes, running)
        tracked = _matches(cfg.tracked_apps, running)

        if rendering:
            state = RENDERING
        elif rate > cfg.download_threshold_kbps:
            state = DOWNLOADING
        elif idle is not None and idle > cfg.idle_threshold:
            state = IDLE
        else:
            state = ACTIVE

        return Status(
            state=state,
            foreground=self._platform.foreground_app() if state == ACTIVE else None,
            matched_render=rendering,
            tracked=tracked,
            download_kbps=rate,
            idle_seconds=idle,
            battery_percent=percent,
            on_battery=on_battery,
        )
