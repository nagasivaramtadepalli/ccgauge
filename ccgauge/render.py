"""Render the context gauge into ANSI text lines.

Layout (wide terminals, multi-line):
    Opus 4.8 · claude-exps · ◐ high · $1.24
    ▕███████░░░░░░░░░░▏ 42%  84K/200K   ⚙ tools 31%   5h 23%
    ⚠ tools/MCP defs use 31% of your window before you type — trim unused MCPs via /mcp

Narrow terminals collapse to a single compact line. Colors follow the gauge thresholds
(green <60, yellow 60-80, red >80) and honor the NO_COLOR convention.
"""

import os

from suggest import CRIT, WARN

_NO_COLOR = bool(os.environ.get("NO_COLOR"))

RESET = "\033[0m"
DIM = "\033[2m"
BOLD = "\033[1m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
GREY = "\033[90m"
CYAN = "\033[36m"


def _c(code, text):
    if _NO_COLOR or not code:
        return text
    return code + text + RESET


def _threshold_color(pct):
    if pct is None:
        return GREY
    if pct >= 80:
        return RED
    if pct >= 60:
        return YELLOW
    return GREEN


def fmt_tokens(n):
    if n is None:
        return "?"
    if n >= 1_000_000:
        return "{:.1f}M".format(n / 1_000_000)
    if n >= 1_000:
        return "{:.0f}K".format(n / 1_000)
    return str(int(n))


def _columns(default=100):
    try:
        return int(os.environ.get("COLUMNS", default))
    except (TypeError, ValueError):
        return default


def gauge(pct, width):
    p = 0 if pct is None else max(0, min(100, pct))
    filled = int(round(width * p / 100.0))
    filled = max(0, min(width, filled))
    color = _threshold_color(pct)
    bar = _c(color, "█" * filled) + _c(DIM, "░" * (width - filled))
    return "▕" + bar + "▏"


def _severity_mark(severity):
    if severity == CRIT:
        return _c(RED, "⚠")   # red warning sign
    if severity == WARN:
        return _c(YELLOW, "⚠")
    return _c(CYAN, "ℹ")      # info "i"


def render(ctx):
    """Return a list of strings (one per line) for the status line."""
    cols = _columns()
    model = ctx.get("model") or "Claude"
    used = ctx.get("used_pct")
    used_tokens = ctx.get("used_tokens")
    window = ctx.get("window_size") or 200000
    cost = ctx.get("cost_usd")
    overhead_pct = ctx.get("overhead_pct")
    suggestion = ctx.get("suggestion")  # (severity, text) or None

    used_str = "—" if used is None else "{}%".format(used)
    cost_str = "" if cost is None else "${:.2f}".format(cost)

    # --- narrow terminals: one compact line -------------------------------
    if cols < 60:
        parts = [model, _c(_threshold_color(used), used_str),
                 "{}/{}".format(fmt_tokens(used_tokens), fmt_tokens(window))]
        if cost_str:
            parts.append(cost_str)
        if suggestion:
            parts.append(_severity_mark(suggestion[0]))
        return [" ".join(p for p in parts if p)]

    # --- line 1: identity -------------------------------------------------
    sep = _c(GREY, "·")
    line1 = [_c(BOLD, model)]
    dir_name = ctx.get("dir")
    if dir_name:
        line1 += [sep, dir_name]
    effort = ctx.get("effort")
    if effort:
        line1 += [sep, "◐ " + effort]
    if cost_str:
        line1 += [sep, cost_str]
    line_one = " ".join(line1)

    # --- line 2: the gauge ------------------------------------------------
    gauge_w = max(8, min(18, cols // 6))
    seg = [gauge(used, gauge_w),
           _c(_threshold_color(used), used_str),
           _c(DIM, "{}/{}".format(fmt_tokens(used_tokens), fmt_tokens(window)))]
    if overhead_pct is not None:
        oc = RED if overhead_pct >= 25 else DIM
        seg.append(_c(oc, "⚙ tools {}%".format(overhead_pct)))
    rate = ctx.get("rate_5h_pct")
    if rate is not None:
        seg.append(_c(DIM, "5h {:.0f}%".format(rate)))
    line_two = "  ".join(seg)

    lines = [line_one, line_two]

    # --- line 3: at most one suggestion ----------------------------------
    if suggestion:
        severity, text = suggestion
        lines.append("{} {}".format(_severity_mark(severity), text))

    return lines
