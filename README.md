# lapbot

Check your laptop's status and shut it down from Telegram.

```
you: /status
bot: 🟢 active (firefox) · running: steam · battery 34% discharging [thinkpad]
     updated 4s ago

you: /shutdown
bot: 🔌 Shutdown queued. The laptop powers off in ~30s — send /cancel if that was a mistake.
```

Runs on **Linux, Windows and macOS**. The laptop and your phone never talk to
each other; both just read and write one row in Supabase.

---

## How it works

Nothing listens on the laptop. No port forwarding, no dynamic DNS, no inbound
anything — which is the entire reason it's built this way. The laptop only
ever makes outbound HTTPS calls, so it works the same on hotel wifi as it does
at home.

```mermaid
flowchart LR
    phone["📱 Telegram"]
    n8n["n8n<br/><i>allowlist + commands</i>"]
    db[("Supabase<br/><b>laptop_control</b><br/>one row")]
    agent["agent<br/><i>on the laptop</i>"]
    os["the OS<br/><i>idle · procs · battery</i>"]

    phone -->|"/status /shutdown /cancel"| n8n
    n8n -->|"read status<br/>set shutdown flag"| db
    agent -->|"push status every 15s"| db
    db -.->|"poll the flag"| agent
    agent -->|"power off"| os
    os -.->|"probe"| agent

    style db fill:#2d3748,stroke:#4a5568,color:#fff
    style agent fill:#276749,stroke:#38a169,color:#fff
```

The table is the entire API between the two halves:

| column | written by | what it's for |
| --- | --- | --- |
| `status` | agent | the line you see in Telegram |
| `last_seen` | agent | how n8n knows the agent died |
| `hostname` / `platform` | agent | which machine answered |
| `battery_percent` / `on_battery` | agent | it is a *laptop* bot |
| `agent_version` | agent | which build is actually running |
| `shutdown_requested` | n8n | the only thing that flows the other way |

`last_seen` matters more than it looks. A power cut kills the agent without
warning, and a row that stops updating is the only evidence — so n8n treats
anything older than 90 seconds as `⚪ offline` instead of cheerfully repeating
the last thing the laptop said before it died.

---

## What "status" actually means

Four states, checked in priority order. First match wins.

```mermaid
flowchart TD
    start(["every 15s"]) --> measure["measure everything:<br/>processes · network · idle · battery"]
    measure --> render{"a render process<br/>is running?"}
    render -->|yes| r["🎬 rendering"]
    render -->|no| down{"downloading faster<br/>than the threshold?"}
    down -->|yes| d["⬇ downloading"]
    down -->|no| idle{"no input for<br/>5 minutes?"}
    idle -->|yes| i["😴 idle"]
    idle -->|"no, or can't tell"| a["⌨️ active (foreground app)"]

    style r fill:#744210,stroke:#d69e2e,color:#fff
    style d fill:#2a4365,stroke:#4299e1,color:#fff
    style i fill:#4a5568,stroke:#718096,color:#fff
    style a fill:#276749,stroke:#38a169,color:#fff
```

Everything is measured *before* anything is decided. That ordering is
deliberate: the network rate is a delta between two samples, so skipping the
measurement on a tick that returns early makes the *next* tick's rate wrong.

"can't tell" is a real answer. If the platform can't determine idle time the
agent reports `active` rather than guessing — which happens more than you'd
think, for the reason below.

---

## Idle detection on Linux

This is the part that made "just add Linux support" a bigger job than it
sounds. X11 has one good answer. Wayland has no portable answer at all — each
compositor family does its own thing, and some expose nothing.

So the agent tries a chain at startup and keeps the first backend that works:

```mermaid
flowchart TD
    s(["startup"]) --> x{"XScreenSaver<br/><small>X11</small>"}
    x -->|works| xw["✅ exact, cheap"]
    x -->|"no DISPLAY,<br/>or XWayland"| m{"Mutter IdleMonitor<br/><small>GNOME, D-Bus</small>"}
    m -->|works| mw["✅ exact, cheap"]
    m -->|"not GNOME"| k{"org.freedesktop.ScreenSaver<br/><small>KDE, D-Bus</small>"}
    k -->|works| kw["✅ exact, cheap"]
    k -->|"not KDE"| e{"/dev/input/event*<br/><small>any compositor</small>"}
    e -->|"in the 'input' group"| ew["✅ exact<br/><small>COSMIC, Hyprland, bare TTY</small>"]
    e -->|"permission denied"| l{"logind IdleHint<br/><small>systemd</small>"}
    l -->|works| lw["⚠️ coarse<br/><small>session-level only</small>"]
    l -->|nothing| n["❌ no idle detection<br/><small>says so, and never reports 'idle'</small>"]

    style xw fill:#276749,stroke:#38a169,color:#fff
    style mw fill:#276749,stroke:#38a169,color:#fff
    style kw fill:#276749,stroke:#38a169,color:#fff
    style ew fill:#276749,stroke:#38a169,color:#fff
    style lw fill:#744210,stroke:#d69e2e,color:#fff
    style n fill:#742a2a,stroke:#e53e3e,color:#fff
```

Run `python -m lapbot --probe` to see which one your machine picked:

```
$ python -m lapbot --probe
lapbot 0.2.0
platform      : linux (COSMIC/wayland, idle: evdev)
idle seconds  : 0.0
foreground    : unavailable
status        : active · running: firefox
```

**About the `/dev/input` backend.** It's the only thing that works on
compositors with no D-Bus idle service, because it sits below the display
server entirely. It watches the input devices for *readability* and throws the
bytes away without decoding them — it never learns which keys you pressed,
only that you pressed one. It needs group membership:

```bash
sudo usermod -aG input $USER   # then log out and back in
```

Without it you fall back to logind, which only flips at the session idle
timeout — fine for "is anyone there", useless for a 5-minute threshold.

**Foreground app** has the same problem and fewer answers: Hyprland and sway
can be asked, X11 can be asked via `xprop`, and GNOME/KDE/COSMIC on Wayland
deliberately don't expose it. When it can't be determined the status just says
`active` without the app name.

| | idle time | foreground app | shutdown |
| --- | --- | --- | --- |
| Windows | `GetLastInputInfo` | `GetForegroundWindow` | `shutdown /s` |
| macOS | `ioreg` HIDIdleTime | `osascript` | `osascript` |
| Linux / X11 | XScreenSaver | `xprop` | `systemctl poweroff` |
| Linux / GNOME | Mutter D-Bus | — | `systemctl poweroff` |
| Linux / KDE | ScreenSaver D-Bus | — | `systemctl poweroff` |
| Linux / sway · Hyprland | `/dev/input` | `swaymsg` · `hyprctl` | `systemctl poweroff` |
| Linux / COSMIC · other | `/dev/input` | — | `systemctl poweroff` |

---

## Shutting down

`/shutdown` doesn't pull the plug. It starts a countdown the agent keeps
re-checking, so `/cancel` actually works — including from the phone you
fat-fingered it on.

```mermaid
stateDiagram-v2
    [*] --> Running
    Running --> Pending: flag is true
    Pending --> Running: flag went false (/cancel)
    Pending --> Pending: still counting<br/>(polls every 3s)
    Pending --> Off: grace expired
    Off --> [*]

    note right of Pending
        /status reports
        "shutting down in 18s"
    end note
    note right of Off
        clears the flag BEFORE powering off,
        so the machine doesn't boot up,
        read a stale true and kill itself again
    end note
```

Polling speeds up from 15s to 3s during the countdown, so a cancel lands
inside the window instead of a tick and a half later.

---

## Setup

### 1. Supabase

New project → SQL Editor → paste and run [`schema.sql`](schema.sql). It's
idempotent, so re-running it on an older install just adds the new columns.

Then Settings → API → copy the **Project URL** and the **service_role key**.
Not the anon key: RLS is on with no anon policy, on purpose. The service key
belongs on the laptop and in n8n, and nowhere near anything your phone runs.

### 2. Telegram

- **@BotFather** → `/newbot` → copy the token.
- **@userinfobot** → copy your numeric chat ID. That ID is the entire access
  control model; anyone else who messages the bot gets silence.

### 3. n8n

Import [`n8n/lapbot.workflow.json`](n8n/lapbot.workflow.json) (Workflows →
Import from File), then:

1. Replace `YOUR_CHAT_ID` in the **Is it me?** node.
2. Replace `YOUR-PROJECT` in the three HTTP Request node URLs.
3. Attach a **Telegram** credential, and a **Header Auth** credential carrying
   `apikey` and `Authorization: Bearer <service_role key>`.

```mermaid
flowchart LR
    t["Telegram<br/>Trigger"] --> me{"is it me?"}
    me -->|no| x["ignore"]
    me -->|yes| sw{"which<br/>command?"}
    sw -->|/status| get["GET the row"] --> stale["offline if<br/>last_seen > 90s"] --> r1["reply"]
    sw -->|/shutdown| p1["PATCH flag = true"] --> r2["reply"]
    sw -->|/cancel| p2["PATCH flag = false"] --> r3["reply"]
    sw -->|anything else| help["send the help text"]

    style x fill:#742a2a,stroke:#e53e3e,color:#fff
    style me fill:#744210,stroke:#d69e2e,color:#fff
```

### 4. The agent

**Linux** — one script. Sets up a venv, installs a systemd *user* service,
enables linger so it survives logout, and tells you if you're missing the
`input` group:

```bash
git clone https://github.com/adityabrabb/lapbot.git ~/lapbot
cd ~/lapbot
./deploy/install-linux.sh
$EDITOR .env          # SUPABASE_URL + SUPABASE_SERVICE_KEY
systemctl --user restart lapbot
```

```bash
systemctl --user status lapbot     # is it alive
journalctl --user -u lapbot -f     # what is it saying
```

A *user* service, not a system one — it runs as you and inherits your
graphical session, which is where idle time lives.

**Windows**

```bat
pip install -e .
copy .env.example .env
deploy\start.bat
```

To start it at login: Task Scheduler → Create Basic Task → trigger *When I log
on* → action *Start a program* → browse to `deploy\start.bat`.

**macOS**

```bash
pip install -e .
cp .env.example .env
python -m lapbot
```

Foreground-app detection needs Automation permission the first time; until
it's granted the status just omits the app name.

---

## Configuration

Everything lives in `.env` — see [`.env.example`](.env.example) for the full
list with defaults. The ones worth touching:

| variable | default | notes |
| --- | --- | --- |
| `DOWNLOAD_THRESHOLD_KBPS` | `500` | tune to your connection, or idle Chrome looks like a download |
| `IDLE_THRESHOLD_SECONDS` | `300` | how long counts as away |
| `SHUTDOWN_GRACE_SECONDS` | `30` | how long you get to `/cancel` |
| `RENDER_PROCESSES` | ffmpeg, blender, … | add whatever you actually use |
| `DEVICE_NAME` | hostname | shown in Telegram, useful with two machines |

Process names are matched case-insensitively with `.exe` stripped, so one list
covers all three platforms: `chrome` matches `chrome.exe`, `chrome` and
`Google Chrome`.

---

## Development

```bash
pip install -e ".[dev]"
pytest        # no network and no real laptop needed
ruff check .
```

The OS-touching parts are injected, so the status logic and the shutdown state
machine are tested against fake clocks and fake platforms rather than against
whatever the machine running CI happens to be doing. CI runs the suite on
Linux, Windows and macOS across Python 3.9 and 3.13 — the platform split is
the whole point, so all three have to stay green.

```
lapbot/
├── config.py        env parsing and validation
├── probes.py        what the machine is doing → one line of text
├── store.py         the Supabase row
├── agent.py         the loop and the shutdown countdown
└── platforms/
    ├── base.py      the three questions every OS has to answer
    ├── linux.py     the backend chain above
    ├── windows.py
    └── darwin.py
```

---

## License

MIT — see [LICENSE](LICENSE).
