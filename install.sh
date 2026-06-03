#!/usr/bin/env bash
# Install ccgauge for Claude Code.
#
#   ./install.sh                                  install the per-dev status line
#   ./install.sh --otel                           + enable org telemetry (endpoint localhost:4317)
#   ./install.sh --otel --endpoint URL            + telemetry to a shared collector
#
# Idempotent. Backs up an existing settings.json before touching it.
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/.claude/ccgauge"
SETTINGS="$HOME/.claude/settings.json"

otel=0
endpoint="http://localhost:4317"
while [ $# -gt 0 ]; do
  case "$1" in
    --otel) otel=1 ;;
    --endpoint) shift; endpoint="${1:-}" ;;
    --endpoint=*) endpoint="${1#*=}" ;;
    -h|--help) echo "Usage: ./install.sh [--otel] [--endpoint URL]"; exit 0 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

echo "Installing ccgauge to $DEST ..."
mkdir -p "$DEST"
cp "$SRC/statusline.sh" "$DEST/statusline.sh"
cp "$SRC/report.py" "$DEST/report.py"
rm -rf "$DEST/ccgauge"
cp -R "$SRC/ccgauge" "$DEST/ccgauge"
chmod +x "$DEST/statusline.sh"

CMD="$DEST/statusline.sh"

# --- status line setting -------------------------------------------------
if command -v jq >/dev/null 2>&1; then
  [ -f "$SETTINGS" ] && cp "$SETTINGS" "$SETTINGS.ccgauge.bak"
  tmp="$(mktemp)"
  if [ -s "$SETTINGS" ]; then
    jq --arg cmd "$CMD" '.statusLine = {type:"command", command:$cmd, padding:1}' "$SETTINGS" >"$tmp"
  else
    jq -n --arg cmd "$CMD" '{statusLine:{type:"command", command:$cmd, padding:1}}' >"$tmp"
  fi
  mv "$tmp" "$SETTINGS"
  echo "Updated $SETTINGS (backup at $SETTINGS.ccgauge.bak)."
elif [ ! -f "$SETTINGS" ]; then
  mkdir -p "$(dirname "$SETTINGS")"
  printf '{\n  "statusLine": { "type": "command", "command": "%s", "padding": 1 }\n}\n' "$CMD" >"$SETTINGS"
  echo "Created $SETTINGS."
else
  echo "WARNING: jq not found and $SETTINGS already exists; not modifying it."
  echo "Add this to $SETTINGS manually:"
  echo "  \"statusLine\": { \"type\": \"command\", \"command\": \"$CMD\", \"padding\": 1 }"
fi

# --- optional OpenTelemetry (Phase 3) ------------------------------------
if [ "$otel" -eq 1 ]; then
  if command -v jq >/dev/null 2>&1 && [ -f "$SETTINGS" ]; then
    tmp="$(mktemp)"
    jq --arg ep "$endpoint" '.env = ((.env // {}) + {
        "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
        "OTEL_METRICS_EXPORTER": "otlp",
        "OTEL_LOGS_EXPORTER": "otlp",
        "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
        "OTEL_EXPORTER_OTLP_ENDPOINT": $ep,
        "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative"
      })' "$SETTINGS" >"$tmp" && mv "$tmp" "$SETTINGS"
    echo "Enabled OpenTelemetry export to $endpoint (aggregate metrics only; no prompt/tool content)."
    echo "Start the local stack:  (cd \"$SRC/otel\" && docker compose up -d)  then open http://localhost:3000"
  else
    echo "WARNING: --otel needs jq and an existing settings.json. See otel/README.md to set the env block manually."
  fi
fi

echo "Done. Open a new Claude Code session (or trigger an update) to see the gauge."
