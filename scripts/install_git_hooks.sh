#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v git >/dev/null 2>&1; then
  echo "git is not installed."
  exit 1
fi

if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "Current directory is not a git repository."
  exit 1
fi

chmod +x scripts/secret_scan.sh .githooks/pre-commit
git config core.hooksPath .githooks

echo "Git hooks installed. pre-commit now runs scripts/secret_scan.sh"
