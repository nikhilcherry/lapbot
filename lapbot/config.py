"""Config, read from the environment (with an optional .env alongside it)."""

from __future__ import annotations

import os
import socket
from dataclasses import dataclass, field
from pathlib import Path

# Process names are matched case-insensitively, with any .exe stripped, so one
# list works on all three platforms: "chrome" matches chrome.exe on Windows,
# chrome on Linux and "Google Chrome" on macOS.
DEFAULT_RENDER_PROCESSES = (
    "ffmpeg",
    "handbrake",
    "blender",
    "premiere pro",
    "afterfx",
    "resolve",
)
DEFAULT_TRACKED_APPS = (
    "chrome",
    "firefox",
    "steam",
    "code",
    "epicgameslauncher",
    "windowsterminal",
)


class ConfigError(RuntimeError):
    """Raised when the environment is missing or malformed."""


def normalise_process(name: str) -> str:
    """chrome.exe / Google Chrome / CHROME -> a comparable lowercase name."""
    name = name.strip().lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return name


def load_dotenv(path: str | os.PathLike[str] = ".env") -> None:
    """Read KEY=VALUE lines into os.environ. Existing vars always win.

    Deliberately not python-dotenv: the agent runs on machines where the only
    thing installed is whatever `pip install -r requirements.txt` pulled in,
    and this is a dozen lines.
    """
    p = Path(path)
    if not p.is_file():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), val)


def _env_float(key: str, default: float) -> float:
    raw = os.environ.get(key)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ConfigError(f"{key} must be a number, got {raw!r}") from None
    if value <= 0:
        raise ConfigError(f"{key} must be greater than 0, got {value}")
    return value


def _env_list(key: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = os.environ.get(key)
    if raw is None or raw.strip() == "":
        return tuple(normalise_process(item) for item in default)
    return tuple(normalise_process(part) for part in raw.split(",") if part.strip())


@dataclass(frozen=True)
class Config:
    supabase_url: str
    supabase_key: str
    table: str = "laptop_control"
    row_id: int = 1
    device_name: str = field(default_factory=socket.gethostname)

    poll_interval: float = 15.0
    idle_threshold: float = 300.0
    download_threshold_kbps: float = 500.0

    # How long between "/shutdown" arriving and the machine actually going
    # down. The agent keeps polling during this window, so /cancel calls it off.
    shutdown_grace: float = 30.0

    render_processes: tuple[str, ...] = DEFAULT_RENDER_PROCESSES
    tracked_apps: tuple[str, ...] = DEFAULT_TRACKED_APPS
    log_level: str = "INFO"

    @property
    def rest_url(self) -> str:
        return f"{self.supabase_url}/rest/v1/{self.table}"

    @property
    def row_filter(self) -> str:
        return f"id=eq.{self.row_id}"

    @classmethod
    def from_env(cls) -> Config:
        url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
        key = os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
        missing = [
            name
            for name, value in (("SUPABASE_URL", url), ("SUPABASE_SERVICE_KEY", key))
            if not value
        ]
        if missing:
            raise ConfigError(
                f"missing {' and '.join(missing)}. Copy .env.example to .env and "
                "fill it in, or export them in your shell."
            )
        if not url.startswith(("http://", "https://")):
            raise ConfigError(f"SUPABASE_URL must start with https://, got {url!r}")

        return cls(
            supabase_url=url,
            supabase_key=key,
            table=os.environ.get("SUPABASE_TABLE", "laptop_control").strip(),
            device_name=os.environ.get("DEVICE_NAME", "").strip() or socket.gethostname(),
            poll_interval=_env_float("POLL_INTERVAL", 15.0),
            idle_threshold=_env_float("IDLE_THRESHOLD_SECONDS", 300.0),
            download_threshold_kbps=_env_float("DOWNLOAD_THRESHOLD_KBPS", 500.0),
            shutdown_grace=_env_float("SHUTDOWN_GRACE_SECONDS", 30.0),
            render_processes=_env_list("RENDER_PROCESSES", DEFAULT_RENDER_PROCESSES),
            tracked_apps=_env_list("TRACKED_APPS", DEFAULT_TRACKED_APPS),
            log_level=os.environ.get("LOG_LEVEL", "INFO").strip().upper() or "INFO",
        )
