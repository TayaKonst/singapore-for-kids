#!/bin/bash
# Install all sgkids launchd agents for local macOS scheduling.
# Run once: bash scripts/install_launchd.sh

set -e

PLIST_DIR="$(cd "$(dirname "$0")/../launchd" && pwd)"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"

mkdir -p "$LAUNCH_AGENTS"
mkdir -p "$(cd "$(dirname "$0")/.." && pwd)/logs"

for plist in "$PLIST_DIR"/*.plist; do
    name=$(basename "$plist")
    dest="$LAUNCH_AGENTS/$name"
    cp "$plist" "$dest"
    launchctl unload "$dest" 2>/dev/null || true
    launchctl load "$dest"
    echo "Loaded: $name"
done

echo ""
echo "All agents installed. Check status:"
echo "  launchctl list | grep sgkids"
