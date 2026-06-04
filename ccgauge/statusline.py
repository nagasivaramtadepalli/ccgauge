#!/usr/bin/env python3
"""ccgauge status line entry point.

Claude Code pipes session JSON to stdin and renders whatever we print to stdout. This
runs after every assistant message, so it must be fast and must NEVER crash the UI --
any unexpected error falls back to a minimal one-line status.

Data sources:
  * stdin JSON  -> live, exact context %/tokens/cost/rate limits/model (preferred)
  * transcript  -> fixed overhead (the "31%") + largest tool result, via transcript.py

Run standalone to preview:  echo '<json>' | python3 statusline.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _cache_dir():
    base = os.environ.get("CCGAUGE_CACHE_DIR")
    if base:
        return base
    return os.path.join(os.path.expanduser("~"), ".claude", "ccgauge", "cache")


def _to_int_pct(value):
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def build_context(data):
    """Merge stdin payload + transcript analysis into a flat ctx dict for rendering."""
    import suggest
    import transcript

    model_obj = data.get("model") or {}
    cw = data.get("context_window") or {}
    cost = data.get("cost") or {}
    workspace = data.get("workspace") or {}
    rate = ((data.get("rate_limits") or {}).get("five_hour") or {})

    cw_size = cw.get("context_window_size")
    tdata = {}
    try:
        tdata = transcript.analyze(
            data.get("transcript_path"),
            data.get("session_id", ""),
            _cache_dir(),
            window_size=cw_size,
        )
    except Exception:
        tdata = {}

    window = cw_size or 200000
    used_tokens = cw.get("total_input_tokens")
    if used_tokens is None:
        used_tokens = tdata.get("current_total")
    # bump the denominator if we somehow exceed the default (extended-context models)
    if used_tokens and used_tokens > window:
        window = max(window, 1_000_000)

    used_pct = _to_int_pct(cw.get("used_percentage"))
    if used_pct is None and used_tokens and window:
        used_pct = _to_int_pct(100.0 * used_tokens / window)

    overhead = tdata.get("fixed_overhead")
    overhead_pct = _to_int_pct(100.0 * overhead / window) if overhead and window else None

    current_dir = workspace.get("current_dir") or data.get("cwd") or ""

    ctx = {
        "model": model_obj.get("display_name") or model_obj.get("id") or "Claude",
        "dir": os.path.basename(current_dir.rstrip("/")) if current_dir else None,
        "effort": (data.get("effort") or {}).get("level"),
        "cost_usd": cost.get("total_cost_usd"),
        "used_pct": used_pct,
        "used_tokens": used_tokens,
        "window_size": window,
        "overhead_pct": overhead_pct,
        "exceeds_200k": bool(data.get("exceeds_200k_tokens")),
        "rate_5h_pct": rate.get("used_percentage"),
        "largest_tool": tdata.get("largest_tool"),
        "repeated_read": tdata.get("repeated_read"),
        "duration_ms": cost.get("total_duration_ms"),
    }
    turns = tdata.get("turns") or 0
    last_compaction = tdata.get("last_compaction_turn", -1)
    ctx["just_compacted"] = bool(
        turns and last_compaction is not None and last_compaction >= 0
        and (turns - last_compaction) <= 1
    )
    ctx["suggestion"] = suggest.top(ctx)
    return ctx


def _fallback(data):
    """Minimal status used if rendering blows up. Best-effort, never raises."""
    try:
        model = ((data or {}).get("model") or {}).get("display_name") or "Claude"
        pct = ((data or {}).get("context_window") or {}).get("used_percentage")
        if pct is not None:
            return "{} {}% ctx".format(model, int(round(float(pct))))
        return model
    except Exception:
        return "ccgauge"


def main():
    raw = ""
    data = {}
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
    except Exception:
        data = {}

    try:
        import render
        ctx = build_context(data)
        sys.stdout.write("\n".join(render.render(ctx)))
    except Exception:
        sys.stdout.write(_fallback(data))


if __name__ == "__main__":
    main()
