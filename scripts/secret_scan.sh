#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

declare -a TARGET_FILES=()
declare -a SCAN_FILES=()

if git rev-parse --git-dir >/dev/null 2>&1; then
  while IFS= read -r -d '' file; do
    TARGET_FILES+=("$file")
  done < <(git diff --cached --name-only -z --diff-filter=ACMR)
else
  while IFS= read -r file; do
    TARGET_FILES+=("$file")
  done < <(rg --files)
fi

if ((${#TARGET_FILES[@]} == 0)); then
  echo "[secret-scan] No files to scan."
  exit 0
fi

should_skip() {
  local file="$1"
  case "$file" in
    .env|.env.*|.venv/*|.uv-cache/*|.ruff_cache/*|.pytest_cache/*|data/*|logs/*|*.pyc|uv.lock)
      return 0
      ;;
    *)
      return 1
      ;;
  esac
}

for file in "${TARGET_FILES[@]}"; do
  [[ -f "$file" ]] || continue
  should_skip "$file" && continue
  SCAN_FILES+=("$file")
done

if ((${#SCAN_FILES[@]} == 0)); then
  echo "[secret-scan] No eligible files after filtering."
  exit 0
fi

if command -v gitleaks >/dev/null 2>&1 && git rev-parse --git-dir >/dev/null 2>&1; then
  HELP_TEXT="$(gitleaks --help 2>/dev/null || true)"
  if printf "%s" "$HELP_TEXT" | rg -q '\bprotect\b'; then
    echo "[secret-scan] Running gitleaks protect --staged"
    gitleaks protect --staged
    exit 0
  fi
  if printf "%s" "$HELP_TEXT" | rg -q '\bgit\b'; then
    echo "[secret-scan] Running gitleaks git --staged"
    gitleaks git --staged
    exit 0
  fi
fi

echo "[secret-scan] gitleaks is unavailable, using regex fallback."

FOUND=0

if rg -n --no-heading -H -e '[0-9]{8,10}:[A-Za-z0-9_-]{30,}' "${SCAN_FILES[@]}"; then
  FOUND=1
fi

if rg -n --no-heading -H -e '(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|private[_-]?key)\b\s*[:=]\s*["'"'"']?[A-Za-z0-9_/\-+=]{12,}["'"'"']?' "${SCAN_FILES[@]}"; then
  FOUND=1
fi

if [[ "$FOUND" -eq 1 ]]; then
  echo "[secret-scan] Potential secrets detected. Commit blocked."
  exit 1
fi

echo "[secret-scan] OK: no obvious secrets found."
