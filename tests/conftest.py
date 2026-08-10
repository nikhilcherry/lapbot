"""Shared fakes. Nothing here touches a network or a real machine."""

from __future__ import annotations

import pytest

from lapbot.config import Config
from lapbot.platforms import Platform
from lapbot.probes import Status


@pytest.fixture
def cfg() -> Config:
    return Config(
        supabase_url="https://example.supabase.co",
        supabase_key="test-key",
        device_name="test-laptop",
        poll_interval=15.0,
        idle_threshold=300.0,
        download_threshold_kbps=500.0,
        shutdown_grace=30.0,
        render_processes=("ffmpeg", "blender"),
        tracked_apps=("chrome", "steam"),
    )


class FakePlatform(Platform):
    name = "fake"

    def __init__(self, idle: float | None = 0.0, foreground: str | None = "editor"):
        self.idle = idle
        self.foreground = foreground
        self.shutdown_calls = 0

    def idle_seconds(self) -> float | None:
        return self.idle

    def foreground_app(self) -> str | None:
        return self.foreground

    def shutdown(self) -> None:
        self.shutdown_calls += 1


class FakeStore:
    def __init__(self, shutdown_requested: bool = False):
        self.flag = shutdown_requested
        self.pushed: list[Status] = []
        self.cleared = 0
        self.fail_next = False

    def push_status(self, status: Status, platform_name: str) -> None:
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("supabase is having a moment")
        self.pushed.append(status)

    def shutdown_requested(self) -> bool:
        return self.flag

    def clear_shutdown(self) -> None:
        self.cleared += 1
        self.flag = False


class FakeClock:
    """Monotonic time we control, in seconds."""

    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
