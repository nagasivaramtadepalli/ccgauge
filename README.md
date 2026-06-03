# ccgauge — a context & cost gauge for Claude Code

A status line that makes the **context window** visible: how full it is, how much your
tool/MCP/skill definitions cost you *before you type*, session spend, and a one-line
nudge when you're heading for the quality cliff.

```
Opus 4.8 · claude-exps · ◐ high · $1.24
▕███████░░░░░░░░░░▏ 42%  84K/200K   ⚙ tools 31%   5h 23%
⚠ tools/MCP defs use 31% of your window before you type — trim unused MCPs via /mcp
```

Why it matters: the context window is the model's whole working memory per turn. As it
fills, accuracy degrades (before it's even "full"), turns cost more, and auto-compaction
silently drops detail. Most early occupancy is overhead you never chose — tool/MCP/skill
schemas loaded up front. Seeing it changes behavior: clear/compact *before* the cliff,
prune MCPs you aren't using, read file ranges not whole files.

## Install

```bash
./install.sh
```

This copies the helper to `~/.claude/ccgauge/` and sets `statusLine` in
`~/.claude/settings.json` (backing up any existing file). Open a new Claude Code session
to see it. Requires `python3` (falls back to a minimal `jq` line if absent).

To remove: run `/statusline` in Claude Code and ask it to clear the status line, or delete
the `statusLine` field from `~/.claude/settings.json`.

## What each field means

| Field | Source | Meaning |
|-------|--------|---------|
| gauge + `42%` | stdin `context_window.used_percentage` | how full the window is (green <60 / yellow 60–80 / red >80) |
| `84K/200K` | stdin `total_input_tokens` / `context_window_size` | tokens used vs the model's window (handles 200K and 1M models) |
| `⚙ tools 31%` | transcript (first request) | share of the window taken by system + tool/MCP/skill definitions *before any work* |
| `$1.24` | stdin `cost.total_cost_usd` | estimated session cost |
| `5h 23%` | stdin `rate_limits.five_hour` | 5-hour rate-limit usage |
| line 3 | derived | the single most important suggestion, only when one fires |

**Ground-truth check:** the `⚙ tools` number and total should line up with Claude Code's
built-in `/context` command. Only the overhead/total are exact (straight from API token
usage); per-file attribution used internally is a ~4-chars/token estimate.

## How it works

`statusline.sh` pipes Claude Code's session JSON into `ccgauge/statusline.py`, which:
1. reads exact live numbers (context %, tokens, cost, rate limits, model) from stdin;
2. parses the session transcript **incrementally** (cached per session under
   `~/.claude/ccgauge/cache/`, scanning only newly appended bytes) to compute the fixed
   overhead and spot oversized tool results;
3. renders a width-aware, color-coded line and at most one suggestion.

It runs after every assistant message (300ms debounce) and is wrapped so that any error
falls back to a minimal status — it never breaks the UI.

## Develop / test

```bash
python3 -m unittest discover -s tests        # unit tests (no dependencies)
echo '{"model":{"display_name":"Opus 4.8"},"context_window":{"used_percentage":42,"total_input_tokens":84000,"context_window_size":200000},"cost":{"total_cost_usd":1.24}}' | python3 ccgauge/statusline.py
```

## Deeper breakdown — `report.py` (Phase 2)

Run in a **separate** terminal so it never spends the session's own context:

```bash
python3 report.py            # latest session
python3 report.py <id|path>  # a specific session
```

Prints fixed overhead vs current usage, top context consumers, compaction count, and
re-read files. Dollar spend stays in the status line / `/cost`.

The status line also gains Phase 2 nudges: a post-compaction warning, repeated-re-read
detection, and long-session "natural breakpoint" hints.

## Org-wide telemetry (Phase 3)

```bash
cd otel && docker compose up -d     # OTLP collector + Prometheus + Grafana
./install.sh --otel                 # point Claude Code at it (or --endpoint <collector>)
open http://localhost:3000          # "Claude Code — Org Usage" dashboard
```

Built on Claude Code's OpenTelemetry export: fleet cost, tokens by model/type, and the
fleet-scale version of the overhead insight — **tokens by MCP server / skill**, so you can
see which integrations are loaded everywhere but used nowhere. Aggregate metrics only; no
prompt or tool content leaves the machine. See [otel/README.md](otel/README.md).

## Roadmap status

- **Phase 1 — done:** rich per-dev status line + seed suggestions.
- **Phase 2 — done:** post-compaction / re-read / long-session rules + `report.py`.
- **Phase 3 — done:** OpenTelemetry stack + Grafana org dashboard via `install.sh --otel`.
