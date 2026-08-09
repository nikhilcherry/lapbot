"""
Laptop status agent.
Pushes status to Supabase every POLL_INTERVAL seconds, and shuts the
laptop down if a shutdown has been requested (from the Telegram bot).

Windows only (uses ctypes user32/kernel32 for idle time + foreground window).
"""

import ctypes
import os
import time
from datetime import datetime, timezone

import psutil
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

session = requests.Session()
retries = Retry(total=3, backoff_factor=1, status_forcelist=[500, 502, 503, 504])
session.mount("https://", HTTPAdapter(max_retries=retries))

# ---------- tiny .env loader (avoids needing python-dotenv) ----------
def load_dotenv(path=".env"):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip())

load_dotenv()

# ---------- config ----------
SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_KEY"]
TABLE = "laptop_control"

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
}

POLL_INTERVAL = 15            # seconds between each status push / shutdown check
IDLE_THRESHOLD_SECONDS = 300  # 5 min with no input = "idle"
DOWNLOAD_THRESHOLD_KBPS = 500 # tune this to your connection — anything above = "downloading"

RENDER_PROCESSES = ["ffmpeg.exe", "Adobe Premiere Pro.exe", "AfterFX.exe", "Blender.exe"]
TRACKED_APPS = ["chrome.exe", "steam.exe", "EpicGamesLauncher.exe", "WindowsTerminal.exe", "cmd.exe", "powershell.exe"]

def get_running_tracked_apps() -> list:
    running = running_process_names()
    return [app for app in TRACKED_APPS if app in running]
# ---------- windows idle time / foreground app ----------
class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

def get_idle_seconds() -> float:
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
    millis = ctypes.windll.kernel32.GetTickCount() - lii.dwTime
    return millis / 1000.0

def get_foreground_app() -> str:
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name()
    except Exception:
        return "unknown"

# ---------- network throughput (proxy for "downloading something") ----------
_last_net = psutil.net_io_counters()
_last_net_time = time.time()

def get_download_rate_kbps() -> float:
    global _last_net, _last_net_time
    now = psutil.net_io_counters()
    now_time = time.time()
    elapsed = max(now_time - _last_net_time, 1)
    kbps = (now.bytes_recv - _last_net.bytes_recv) / 1024 / elapsed
    _last_net, _last_net_time = now, now_time
    return kbps

def running_process_names() -> set:
    return {p.info["name"] for p in psutil.process_iter(["name"]) if p.info["name"]}

# ---------- status logic ----------
def compute_status() -> str:
    running = running_process_names()
    if any(p in running for p in RENDER_PROCESSES):
        return "rendering"

    if get_download_rate_kbps() > DOWNLOAD_THRESHOLD_KBPS:
        return "downloading"

    idle = get_idle_seconds()
    if idle > IDLE_THRESHOLD_SECONDS:
        return "idle"

    tracked = get_running_tracked_apps()
    tracked_str = f" | running: {', '.join(tracked)}" if tracked else ""
    return f"active ({get_foreground_app()}){tracked_str}"

# ---------- supabase i/o ----------
def push_status(status: str):
    body = {"id": 1, "status": status, "last_seen": datetime.now(timezone.utc).isoformat()}
    r = session.post(
        f"{SUPABASE_URL}/rest/v1/{TABLE}",
        headers={**HEADERS, "Prefer": "resolution=merge-duplicates"},
        json=body,
        timeout=10,
    )
    r.raise_for_status()

def check_shutdown_flag() -> bool:
    r = session.get(
        f"{SUPABASE_URL}/rest/v1/{TABLE}?id=eq.1&select=shutdown_requested",
        headers=HEADERS,
        timeout=10,
    )
    r.raise_for_status()
    rows = r.json()
    return bool(rows and rows[0].get("shutdown_requested"))

def clear_shutdown_flag():
    session.patch(
        f"{SUPABASE_URL}/rest/v1/{TABLE}?id=eq.1",
        headers=HEADERS,
        json={"shutdown_requested": False},
        timeout=10,
    )

# ---------- main loop ----------
def main():
    print("Laptop agent running. Ctrl+C to stop.")
    while True:
        try:
            status = compute_status()
            push_status(status)
            print(f"[{datetime.now().strftime('%H:%M:%S')}] status: {status}")

            if check_shutdown_flag():
                clear_shutdown_flag()
                print("Shutdown requested — shutting down in 30s.")
                os.system("shutdown /s /t 30")
        except Exception as e:
            print(f"[agent error] {e}")

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
