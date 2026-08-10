#!/usr/bin/env bash
# Set lapbot up as a systemd *user* service. Run it from anywhere:
#
#   ./deploy/install-linux.sh
#
# No sudo needed for the service itself. A user service runs as you and
# inherits your graphical session, which is where idle time actually lives.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
VENV="$REPO/.venv"

say() { printf '\033[1m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[33mwarn\033[0m %s\n' "$*"; }

say "installing into $REPO"

if [[ ! -d "$VENV" ]]; then
  say "creating a virtualenv"
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install --quiet --upgrade pip
"$VENV/bin/pip" install --quiet -e "$REPO"

if [[ ! -f "$REPO/.env" ]]; then
  cp "$REPO/.env.example" "$REPO/.env"
  warn "wrote a blank $REPO/.env — put your Supabase URL and service key in it"
fi
chmod 600 "$REPO/.env"

say "installing the systemd user unit"
mkdir -p "$UNIT_DIR"
sed -e "s|%h/lapbot|$REPO|g" "$REPO/deploy/lapbot.service" > "$UNIT_DIR/lapbot.service"

systemctl --user daemon-reload
systemctl --user enable --now lapbot.service

# Keep running after you log out, so the laptop still answers /status while
# it sits at the login screen.
if ! loginctl show-user "$USER" -p Linger --value 2>/dev/null | grep -q yes; then
  warn "enabling linger so the agent survives logout (needs sudo once)"
  sudo loginctl enable-linger "$USER" || warn "skipped — it will stop at logout"
fi

# The evdev idle backend is the only one that works on compositors with no
# D-Bus idle API (COSMIC, Hyprland, a bare TTY), and it needs this group.
if ! id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
  warn "you are not in the 'input' group."
  warn "on a Wayland desktop without a D-Bus idle service, idle detection"
  warn "falls back to logind, which is much coarser. To fix:"
  warn "    sudo usermod -aG input $USER   # then log out and back in"
fi

say "done. useful commands:"
echo "    systemctl --user status lapbot     # is it alive"
echo "    journalctl --user -u lapbot -f     # what is it saying"
echo "    $VENV/bin/python -m lapbot --probe # what can it actually see"
