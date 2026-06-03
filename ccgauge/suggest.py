"""Threshold-based suggestion rules.

Each rule returns (priority, severity, text); lower priority wins. The status line shows
one suggestion, so callers usually render only `top()`.

Honest framing: these are *risk indicators*, not hallucination detection. High context
occupancy and post-compaction state correlate with degraded accuracy; we surface that.
"""

CRIT = "crit"
WARN = "warn"
INFO = "info"


def _fmt_tokens(n):
    if n is None:
        return "?"
    if n >= 1_000_000:
        return "{:.1f}M".format(n / 1_000_000)
    if n >= 1_000:
        return "{:.0f}K".format(n / 1_000)
    return str(int(n))


def _fmt_duration(ms):
    if not ms:
        return ""
    mins = ms / 60000.0
    if mins >= 60:
        return "{:.1f}h".format(mins / 60.0)
    return "{:.0f}m".format(mins)


def _basename(path):
    return path.rsplit("/", 1)[-1] if path else path


def evaluate(ctx):
    """Return all firing suggestions as a sorted list of (priority, severity, text)."""
    out = []
    used = ctx.get("used_pct")
    window = ctx.get("window_size") or 200000

    if ctx.get("exceeds_200k") and window <= 200000:
        out.append((0, CRIT, "over 200K tokens — quality degrades here; /compact or start fresh"))

    if used is not None and used >= 80:
        out.append((1, CRIT,
                    "{}% context — /compact or start a fresh session before quality degrades".format(used)))

    if ctx.get("just_compacted"):
        out.append((2, WARN,
                    "just compacted — context was summarized; re-share anything Claude must not lose"))

    overhead = ctx.get("overhead_pct")
    if overhead is not None and overhead >= 25:
        out.append((3, WARN,
                    "tools/MCP defs use {}% of your window before you type — trim unused MCPs via /mcp".format(overhead)))

    largest = ctx.get("largest_tool")
    if largest and largest.get("tokens", 0) >= 25000:
        out.append((4, WARN,
                    "a {} result added {} — read specific ranges next time".format(
                        largest.get("label", "tool"), _fmt_tokens(largest["tokens"]))))

    repeat = ctx.get("repeated_read")
    if repeat and repeat.get("count", 0) >= 3:
        out.append((5, WARN,
                    "re-read {} {}× — it may have dropped from context; keep it pinned or summarize".format(
                        _basename(repeat.get("path")), repeat["count"])))

    rate = ctx.get("rate_5h_pct")
    if rate is not None and rate >= 85:
        out.append((6, WARN, "5-hour usage at {:.0f}% — pace the remaining work".format(rate)))

    dur = ctx.get("duration_ms")
    cost = ctx.get("cost_usd")
    if (dur and dur >= 90 * 60000) or (cost and cost >= 5):
        bits = [b for b in (_fmt_duration(dur), ("${:.2f}".format(cost) if cost else "")) if b]
        out.append((7, INFO,
                    "long session ({}) — a fresh session keeps context lean for the next task".format(", ".join(bits))))

    # Gentle heads-up only if nothing more urgent fired.
    if used is not None and 60 <= used < 80 and not out:
        out.append((8, INFO, "{}% context — plan a /compact point soon".format(used)))

    out.sort(key=lambda r: r[0])
    return out


def top(ctx):
    """Highest-priority firing suggestion as (severity, text), or None."""
    rules = evaluate(ctx)
    if not rules:
        return None
    _, severity, text = rules[0]
    return severity, text
