#!/usr/bin/env bash
# Download the free cloudflared binary (Cloudflare quick tunnels, no account) into ./bin/.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/bin"
curl -fsSL -o "$ROOT/bin/cloudflared.part" \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
chmod +x "$ROOT/bin/cloudflared.part" && mv "$ROOT/bin/cloudflared.part" "$ROOT/bin/cloudflared"
"$ROOT/bin/cloudflared" --version
