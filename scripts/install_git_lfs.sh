#!/usr/bin/env bash
# Download the free Git LFS binary into ./bin (used when a reel video is over 50 MB). No sudo.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$ROOT/bin"
TAG=$(curl -fsSL https://api.github.com/repos/git-lfs/git-lfs/releases/latest | python3 -c "import json,sys;print(json.load(sys.stdin)['tag_name'])")
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/lfs.tgz" "https://github.com/git-lfs/git-lfs/releases/download/${TAG}/git-lfs-linux-amd64-${TAG}.tar.gz"
tar -xzf "$TMP/lfs.tgz" -C "$TMP"
install -m 755 "$(find "$TMP" -name git-lfs -type f | head -1)" "$ROOT/bin/git-lfs"
rm -rf "$TMP"
PATH="$ROOT/bin:$PATH" git -C "$ROOT" lfs install --local >/dev/null
PATH="$ROOT/bin:$PATH" git lfs version
