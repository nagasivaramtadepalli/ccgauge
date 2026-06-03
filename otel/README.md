# ccgauge — org-wide telemetry (Phase 3)

The per-dev status line shows one developer their context. This layer rolls the same
insight up across the whole org using Claude Code's built-in **OpenTelemetry** export:
fleet cost, token usage by model/type, and — the headline — **which MCP servers and
skills actually consume tokens** versus just sitting loaded in everyone's context.

## What's here

| File | Purpose |
|------|---------|
| `docker-compose.yml` | OTLP collector → Prometheus → Grafana, all wired up |
| `otel-collector-config.yaml` | receives OTLP, exposes Prometheus metrics, logs events |
| `prometheus.yml` | scrapes the collector |
| `grafana/` | auto-provisioned Prometheus datasource + the **Claude Code — Org Usage** dashboard |

## Quick start (local trial)

```bash
cd otel
docker compose up -d
# point your own Claude Code at it and start a session:
../install.sh --otel            # writes the OTEL env block to ~/.claude/settings.json
open http://localhost:3000      # Grafana → "Claude Code — Org Usage"
```

`install.sh --otel` sets, in `~/.claude/settings.json` under `env`:

```json
{
  "CLAUDE_CODE_ENABLE_TELEMETRY": "1",
  "OTEL_METRICS_EXPORTER": "otlp",
  "OTEL_LOGS_EXPORTER": "otlp",
  "OTEL_EXPORTER_OTLP_PROTOCOL": "grpc",
  "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317",
  "OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE": "cumulative"
}
```

Use `./install.sh --otel --endpoint http://collector.internal:4317` to target a shared
collector instead of localhost.

## The metrics behind the dashboard

Built on documented metrics (`add_metric_suffixes: false`, so names stay clean):

| Panel | PromQL |
|-------|--------|
| Total spend | `sum(claude_code_cost_usage)` |
| Tokens by type | `sum by (type) (increase(claude_code_token_usage[$__rate_interval]))` |
| Spend by model | `sum by (model) (increase(claude_code_cost_usage[$__rate_interval]))` |
| **Tokens by MCP server** | `sum by (mcp_server_name) (claude_code_token_usage)` |
| **Tokens by skill** | `sum by (skill_name) (claude_code_token_usage)` |
| Spend by developer | `sum by (user_email) (claude_code_cost_usage)` |

`claude_code.token.usage` and `claude_code.cost.usage` carry `model`, `type`,
`mcp_server.name`, `mcp_tool.name`, `skill.name`, and `plugin.name` attributes — so the
"loaded everywhere, used nowhere" analysis comes straight from metrics. An MCP server that
appears in `claude_code.mcp_server_connection` events but barely shows up in
`claude_code_token_usage{mcp_server_name=...}` is a candidate to make opt-in.

> User-configured (non-registry) MCP server names are reported as `"custom"` and
> third-party skills/plugins as `"third-party"`; built-in and official-marketplace names
> appear verbatim. That's a Claude Code redaction default, not something we change.

## Privacy posture (deliberate)

We export **aggregate metrics only**. The content-logging switches
(`OTEL_LOG_USER_PROMPTS`, `OTEL_LOG_TOOL_DETAILS`, `OTEL_LOG_TOOL_CONTENT`,
`OTEL_LOG_RAW_API_BODIES`) are **left disabled** — no prompt text, tool inputs/outputs, or
API bodies leave the machine. To trim metric cardinality further, set
`OTEL_METRICS_INCLUDE_SESSION_ID=false` or `OTEL_METRICS_INCLUDE_ACCOUNT_UUID=false`.

## Rolling out to the org

This repo's model is "shared repo + setup script": developers `git pull` and run
`./install.sh --otel --endpoint <collector>`. For zero-touch enforcement, the same `env`
block can instead live in the **managed settings file** (distributable via MDM), which
users cannot override — see Claude Code's monitoring docs.
