#!/usr/bin/env bash
# Install and start the two systemd USER units (no sudo). Touches only social-automation*.service.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ ! -f "$ROOT/.env" ]; then echo "Missing $ROOT/.env (copy .env.example, fill it in, chmod 600)." >&2; exit 1; fi
chmod 600 "$ROOT/.env"; chmod 700 "$ROOT/secrets" 2>/dev/null || true
mkdir -p "$HOME/.config/systemd/user"
UNITS="social-automation-web.service"
if grep -qE '^TELEGRAM_BOT_TOKEN=.+' "$ROOT/.env" && grep -qE '^TELEGRAM_ALLOWED_USER_IDS=.+' "$ROOT/.env"; then
  UNITS="social-automation.service $UNITS"
else
  echo "TELEGRAM_BOT_TOKEN / TELEGRAM_ALLOWED_USER_IDS are empty in .env: only the website is started." >&2
  echo "Fill them in and run this script again to start the bot." >&2
fi
for unit in $UNITS; do
  install -m 644 "$ROOT/systemd/$unit" "$HOME/.config/systemd/user/$unit"
done
systemctl --user daemon-reload
systemctl --user enable --now $UNITS
loginctl enable-linger "$USER" 2>/dev/null || true   # keep running after logout
systemctl --user --no-pager status $UNITS | head -n 20
