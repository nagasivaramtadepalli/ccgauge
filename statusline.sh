#!/usr/bin/env bash
# ccgauge status line wrapper.
#
# The status line must never break the Claude Code UI, so this degrades gracefully:
#   python3 present -> full multi-line gauge
#   else jq present -> minimal one-line status
#   else            -> a static label
#
# Works both in the repo (./ccgauge/statusline.py) and when installed to
# ~/.claude/ccgauge/ (same relative layout).
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3 || command -v python || true)"

if [ -n "$PY" ] && [ -f "$DIR/ccgauge/statusline.py" ]; then
  exec "$PY" "$DIR/ccgauge/statusline.py"
fi

if command -v jq >/dev/null 2>&1; then
  jq -r '"[\(.model.display_name // "Claude")] \(.context_window.used_percentage // 0)% ctx"'
else
  cat >/dev/null 2>&1 || true   # drain stdin so the pipe closes cleanly
  printf 'ccgauge'
fi
