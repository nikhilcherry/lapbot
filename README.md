# Laptop Status Bot

Check your laptop's status and shut it down from Telegram. Laptop and phone
never talk directly — both just read/write one Supabase table.

## start.bat
Double-click it whenever you want the agent running. The pause at the end keeps the window open if it crashes, so you can see the error instead of it just vanishing.(Want it running automatically every time you log in (so you never have to remember)? Task Scheduler:

1. Search "Task Scheduler" → Create Basic Task
2. Trigger: When I log on
3. Action: Start a program → Browse to start.bat
4. Finish)


## 1. Supabase U5U3Kx_W/3vVfR3

1. New project (or reuse one) → SQL Editor → paste and run `schema.sql`.
2. Settings → API → copy the **Project URL** and the **service_role key**
   (not the anon key — the agent needs write access and RLS is on).

## 2. Telegram bot

1. Message **@BotFather** → `/newbot` → follow prompts → copy the bot token.
2. Message **@userinfobot** → copy your numeric chat ID (this is your allowlist).

## 3. n8n workflow

Build these nodes:

1. **Telegram Trigger** — Updates: `message`. Credential: your bot token.
2. **IF** — condition: `{{$json.message.from.id}}` equals `YOUR_CHAT_ID`.
   False branch → do nothing (ignores anyone who isn't you).
3. **Switch** (on `{{$json.message.text}}`):
   - `/status` → branch A
   - `/shutdown` → branch B
   - fallback → branch C
4. **Branch A — HTTP Request** (GET)
   `https://YOUR_PROJECT.supabase.co/rest/v1/laptop_control?id=eq.1&select=status,last_seen`
   Headers: `apikey: SERVICE_KEY`, `Authorization: Bearer SERVICE_KEY`
   → **Telegram: Send Message** with the status + last_seen back to
   `{{$json.message.from.id}}`.
5. **Branch B — HTTP Request** (PATCH)
   `https://YOUR_PROJECT.supabase.co/rest/v1/laptop_control?id=eq.1`
   Headers: same as above + `Content-Type: application/json`, `Prefer: return=minimal`
   Body: `{"shutdown_requested": true}`
   → **Telegram: Send Message** — "🔌 Shutdown sent, powering off in ~30-45s."
6. **Branch C — Telegram: Send Message** — "Commands: /status /shutdown"

Tip: set up the Supabase headers once as an n8n **Header Auth credential** and
reuse it on both HTTP Request nodes instead of retyping them.

## 4. Run the agent (on the laptop)

```bash
pip install -r requirements.txt
copy .env.example .env    # then fill in SUPABASE_URL and SUPABASE_SERVICE_KEY
python agent.py
```

To keep it running in the background permanently: Task Scheduler → create task
→ trigger "At log on" → action `python.exe C:\path\to\agent.py` → check
"Run whether user is logged on or not".

## Notes / assumptions

- `DOWNLOAD_THRESHOLD_KBPS` in `agent.py` is a guess (500 KB/s) — tune it to
  your actual connection so idle Chrome doesn't get flagged as "downloading."
- `RENDER_PROCESSES` is a hardcoded list of exe names — add whatever you
  actually use (DaVinci Resolve, Handbrake, etc.).
- Shutdown has a 30s delay built in (`shutdown /s /t 30`) so a fat-fingered
  `/shutdown` gives you a window to cancel with `shutdown /a` locally.
