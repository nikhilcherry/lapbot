"""Linux.

Idle time is the hard part. X11 has one good answer (XScreenSaver); Wayland
has no portable answer at all, so each compositor family needs its own, and
some have none. Rather than pick one and call Linux "supported", the agent
tries a chain of backends at startup and keeps the first that works:

    XScreenSaver  -> X11, exact, cheap
    Mutter        -> GNOME on Wayland, exact, cheap
    ScreenSaver   -> KDE on Wayland, exact, cheap
    /dev/input    -> any compositor, exact, needs the `input` group
    logind        -> anything with systemd, coarse (whole-session idle hint)
    none          -> we say so, and the agent stops reporting "idle"

`python agent.py --probe` prints which one won.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import glob
import json
import logging
import os
import re
import select
import subprocess
import threading
import time

from .base import Platform, run

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------
# idle backends
# --------------------------------------------------------------------------
class _XScreenSaver:
    """The X11 answer. libXss keeps a counter of ms since the last input."""

    name = "xscreensaver"

    class _Info(ctypes.Structure):
        _fields_ = [
            ("window", ctypes.c_ulong),
            ("state", ctypes.c_int),
            ("kind", ctypes.c_int),
            ("since", ctypes.c_ulong),
            ("idle", ctypes.c_ulong),
            ("event_mask", ctypes.c_ulong),
        ]

    def __init__(self) -> None:
        if not os.environ.get("DISPLAY"):
            raise OSError("no DISPLAY")
        xlib_name = ctypes.util.find_library("X11")
        xss_name = ctypes.util.find_library("Xss")
        if not xlib_name or not xss_name:
            raise OSError("libX11/libXss not installed")

        self._xlib = ctypes.CDLL(xlib_name)
        self._xss = ctypes.CDLL(xss_name)

        self._xlib.XOpenDisplay.restype = ctypes.c_void_p
        self._xlib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        self._xlib.XDefaultRootWindow.restype = ctypes.c_ulong
        self._xss.XScreenSaverAllocInfo.restype = ctypes.POINTER(self._Info)
        self._xss.XScreenSaverQueryInfo.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(self._Info),
        ]

        self._display = self._xlib.XOpenDisplay(None)
        if not self._display:
            raise OSError("could not open X display")

        # Ask before querying. XWayland answers XOpenDisplay happily but has
        # no MIT-SCREEN-SAVER, and going straight to QueryInfo makes libX11
        # print its own complaint to stderr before failing.
        event_base, error_base = ctypes.c_int(), ctypes.c_int()
        if not self._xss.XScreenSaverQueryExtension(
            ctypes.c_void_p(self._display),
            ctypes.byref(event_base),
            ctypes.byref(error_base),
        ):
            raise OSError("MIT-SCREEN-SAVER not available on this display")

        self._root = self._xlib.XDefaultRootWindow(self._display)
        self._info = self._xss.XScreenSaverAllocInfo()
        self.read()  # fail here rather than mid-loop

    def read(self) -> float:
        if not self._xss.XScreenSaverQueryInfo(self._display, self._root, self._info):
            raise OSError("XScreenSaverQueryInfo failed")
        return self._info.contents.idle / 1000.0


class _DBusIdle:
    """GNOME's Mutter and KDE's ScreenSaver both just hand back a number."""

    def __init__(self, name: str, argv: list[str], divisor: float) -> None:
        self.name = name
        self._argv = argv
        self._divisor = divisor
        self.read()

    def read(self) -> float:
        out = run(self._argv, timeout=2.0)
        if out is None:
            raise OSError(f"{self.name} did not answer")
        match = re.search(r"(\d+)", out)
        if not match:
            raise OSError(f"{self.name} returned {out!r}")
        return int(match.group(1)) / self._divisor


def _mutter() -> _DBusIdle:
    return _DBusIdle(
        "mutter",
        [
            "gdbus", "call", "--session",
            "--dest", "org.gnome.Mutter.IdleMonitor",
            "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
            "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime",
        ],
        divisor=1000.0,  # milliseconds
    )


def _kde() -> _DBusIdle:
    return _DBusIdle(
        "kde-screensaver",
        [
            "gdbus", "call", "--session",
            "--dest", "org.freedesktop.ScreenSaver",
            "--object-path", "/ScreenSaver",
            "--method", "org.freedesktop.ScreenSaver.GetSessionIdleTime",
        ],
        divisor=1.0,  # seconds
    )


class _EvdevIdle:
    """Compositor-agnostic fallback: watch the input devices themselves.

    Works anywhere (COSMIC, Hyprland, a bare TTY) because it sits below the
    display server entirely. Requires membership of the `input` group.

    It never decodes what it reads. A readable fd means "a key or the mouse
    moved", the bytes are dropped on the floor, and that is the whole feature.
    """

    name = "evdev"

    def __init__(self) -> None:
        self._fds: list[int] = []
        for path in sorted(glob.glob("/dev/input/event*")):
            try:
                self._fds.append(os.open(path, os.O_RDONLY | os.O_NONBLOCK))
            except OSError:
                continue
        if not self._fds:
            raise OSError(
                "no readable /dev/input/event* devices "
                "(try: sudo usermod -aG input $USER, then log out and back in)"
            )
        self._last = time.monotonic()
        self._lock = threading.Lock()
        threading.Thread(target=self._watch, name="lapbot-evdev", daemon=True).start()

    def _watch(self) -> None:
        while True:
            try:
                ready, _, _ = select.select(self._fds, [], [], 1.0)
            except (OSError, ValueError):
                return
            for fd in ready:
                try:
                    while os.read(fd, 4096):  # drain, discard
                        pass
                except BlockingIOError:
                    pass
                except OSError:
                    continue
            if ready:
                with self._lock:
                    self._last = time.monotonic()

    def read(self) -> float:
        with self._lock:
            return time.monotonic() - self._last


class _LogindIdle:
    """Last resort. systemd only flips IdleHint at the session idle timeout,
    so this is a coarse yes/no dressed up as a number — enough to answer "is
    anyone there", not enough for a 5 minute threshold."""

    name = "logind"

    def __init__(self) -> None:
        self._session = os.environ.get("XDG_SESSION_ID") or "self"
        self.read()

    @staticmethod
    def parse(out: str, now: float) -> float:
        fields = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        if fields.get("IdleHint") != "yes":
            return 0.0
        since = int(fields.get("IdleSinceHint") or 0)
        if since <= 0:
            return 0.0
        return max(0.0, now - since / 1_000_000)

    def read(self) -> float:
        out = run(
            ["loginctl", "show-session", self._session,
             "-p", "IdleHint", "-p", "IdleSinceHint"],
            timeout=2.0,
        )
        if out is None:
            raise OSError("loginctl did not answer")
        return self.parse(out, time.time())


def _build_idle_backend():
    """First backend that constructs without throwing wins."""
    candidates = (
        ("xscreensaver", _XScreenSaver),
        ("mutter", _mutter),
        ("kde-screensaver", _kde),
        ("evdev", _EvdevIdle),
        ("logind", _LogindIdle),
    )
    for label, factory in candidates:
        try:
            backend = factory()
        except Exception as exc:  # noqa: BLE001 - any failure just means "next"
            log.debug("idle backend %s unavailable: %s", label, exc)
            continue
        log.info("idle backend: %s", label)
        return backend
    log.warning(
        "no idle backend on this session (%s/%s); the agent will not report 'idle'",
        os.environ.get("XDG_SESSION_TYPE", "?"),
        os.environ.get("XDG_CURRENT_DESKTOP", "?"),
    )
    return None


# --------------------------------------------------------------------------
# foreground window
# --------------------------------------------------------------------------
def _pid_from_hyprland() -> int | None:
    out = run(["hyprctl", "activewindow", "-j"], timeout=2.0)
    if not out:
        return None
    try:
        return int(json.loads(out).get("pid") or 0) or None
    except (ValueError, AttributeError):
        return None


def _focused_pid(tree: dict) -> int | None:
    """Walk a sway/i3 tree looking for the node that has focus."""
    stack = [tree]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        if node.get("focused") and node.get("pid"):
            return int(node["pid"])
        stack.extend(node.get("nodes") or [])
        stack.extend(node.get("floating_nodes") or [])
    return None


def _pid_from_sway() -> int | None:
    out = run(["swaymsg", "-t", "get_tree"], timeout=3.0)
    if not out:
        return None
    try:
        return _focused_pid(json.loads(out))
    except ValueError:
        return None


def _pid_from_x11() -> int | None:
    if not os.environ.get("DISPLAY"):
        return None
    active = run(["xprop", "-root", "_NET_ACTIVE_WINDOW"], timeout=2.0)
    if not active:
        return None
    window = re.search(r"(0x[0-9a-fA-F]+)", active)
    if not window:
        return None
    prop = run(["xprop", "-id", window.group(1), "_NET_WM_PID"], timeout=2.0)
    if not prop:
        return None
    pid = re.search(r"=\s*(\d+)", prop)
    return int(pid.group(1)) if pid else None


_FOREGROUND_BACKENDS = (
    ("hyprland", _pid_from_hyprland),
    ("sway", _pid_from_sway),
    ("x11", _pid_from_x11),
)


# --------------------------------------------------------------------------
class LinuxPlatform(Platform):
    name = "linux"

    def __init__(self) -> None:
        self._idle = _build_idle_backend()
        self._window_backend: str | None = None

    def idle_seconds(self) -> float | None:
        if self._idle is None:
            return None
        try:
            return self._idle.read()
        except Exception as exc:  # noqa: BLE001
            # A backend can vanish mid-session (X restart, dbus bounce).
            # Drop it and re-pick on the next tick.
            log.warning("idle backend %s failed (%s), re-detecting", self._idle.name, exc)
            self._idle = _build_idle_backend()
            return None

    def foreground_app(self) -> str | None:
        import psutil

        for label, probe in _FOREGROUND_BACKENDS:
            pid = probe()
            if not pid:
                continue
            self._window_backend = label
            try:
                return psutil.Process(pid).name()
            except psutil.Error:
                return None
        return None

    def shutdown(self) -> None:
        attempts = []
        for cmd in (
            ["systemctl", "poweroff"],
            ["loginctl", "poweroff"],
            ["shutdown", "-h", "now"],
        ):
            try:
                subprocess.run(cmd, check=True, capture_output=True, timeout=20)
                return
            except (OSError, subprocess.SubprocessError) as exc:
                attempts.append(f"{cmd[0]}: {exc}")
        raise RuntimeError("could not power off — tried " + "; ".join(attempts))

    def describe(self) -> str:
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "?")
        session = os.environ.get("XDG_SESSION_TYPE", "?")
        idle = self._idle.name if self._idle else "none"
        return f"linux ({desktop}/{session}, idle: {idle})"
