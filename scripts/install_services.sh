#!/usr/bin/env bash
# Install and start the two systemd USER units (no sudo). Touches only social-automation*.service.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [ ! -f "$ROOT/.env" ]; then echo "Missing $ROOT/.env (copy .env.example, fill it in, chmod 600)." >&2; exit 1; fi
chmod 600 "$ROOT/.env"; chmod 700 "$ROOT/secrets" 2>/dev/null || true
mkdir -p "$HOME/.config/systemd/user"
for unit in social-automation.service social-automation-web.service; do
  install -m 644 "$ROOT/systemd/$unit" "$HOME/.config/systemd/user/$unit"
done
systemctl --user daemon-reload
systemctl --user enable --now social-automation.service social-automation-web.service
loginctl enable-linger "$USER" 2>/dev/null || true   # keep running after logout
systemctl --user --no-pager status social-automation.service social-automation-web.service | head -n 20
