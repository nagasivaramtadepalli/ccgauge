#!/usr/bin/env python3
"""ccgauge report — a full context breakdown for a Claude Code session.

Run it in a SEPARATE terminal so it never consumes the session's own context:

    python3 report.py                 # latest session in ~/.claude/projects
    python3 report.py <session-id>    # match by session id (transcript file stem)
    python3 report.py /path/to.jsonl  # explicit transcript
    python3 report.py --window 1000000

It reads the transcript directly (no stdin, no Claude Code involvement) and prints the
fixed overhead, current usage, top context consumers, compaction count, and re-read
files. Token sizes for tool results are ~4 chars/token estimates; overhead/current
totals are exact. For dollar spend use Claude Code's /cost or the status line.
"""

import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "ccgauge"))

import render      # noqa: E402  (fmt_tokens, colors, NO_COLOR handling)
import transcript  # noqa: E402

_PROJECTS = os.path.join(os.path.expanduser("~"), ".claude", "projects")


def _cache_dir():
    return os.environ.get("CCGAUGE_CACHE_DIR") or os.path.join(
        os.path.expanduser("~"), ".claude", "ccgauge", "cache")


def resolve_window(explicit, session_id, cache_dir, summary):
    """Best available context-window size for percentage math.

    Priority: explicit --window > the size the status line cached for this session
    (exact, from Claude Code's stdin) > inference from peak usage (200k vs 1M tiers).
    Without this, a lightly-used 1M-window session would be scaled against 200k and
    report an inflated percentage.
    """
    if explicit:
        return explicit
    cached = transcript.cached_window_size(session_id, cache_dir)
    if cached:
        return cached
    peak = max(summary.get("peak_total") or 0, summary.get("current_total") or 0)
    return 1_000_000 if peak > 200_000 else 200_000


def _resolve(arg):
    files = glob.glob(os.path.join(_PROJECTS, "**", "*.jsonl"), recursive=True)
    if arg and arg not in ("latest", "") and arg.endswith(".jsonl") and os.path.exists(arg):
        return arg
    if arg and arg not in ("latest", ""):
        matches = [f for f in files if arg in os.path.basename(f)]
        if matches:
            return max(matches, key=os.path.getmtime)
        return None
    return max(files, key=os.path.getmtime) if files else None


def _bar(value, peak, width=22):
    if not peak or peak <= 0:
        filled = 0
    else:
        filled = int(round(width * min(value, peak) / peak))
    filled = max(0, min(width, filled))
    return "▕" + "█" * filled + render._c(render.DIM, "░" * (width - filled)) + "▏"


def _pct_bar(value, total, width=22):
    pct = 0 if not total else max(0, min(100, round(100 * value / total)))
    return render.gauge(pct, width), pct


def _heading(text):
    return render._c(render.BOLD, text)


def main(argv=None):
    p = argparse.ArgumentParser(description="ccgauge session context report")
    p.add_argument("session", nargs="?", default="latest",
                   help="session id, transcript path, or 'latest' (default)")
    p.add_argument("--window", type=int, default=None, help="context window size (default: auto)")
    args = p.parse_args(argv)

    path = _resolve(args.session)
    if not path:
        print("No transcript found (looked under {}).".format(_PROJECTS))
        return 1

    data = transcript.full_scan(path)
    fmt = render.fmt_tokens

    session_id = os.path.splitext(os.path.basename(path))[0]
    window = resolve_window(args.window, session_id, _cache_dir(), data)
    current = data.get("current_total") or 0
    overhead = data.get("fixed_overhead") or 0

    print()
    print(_heading("ccgauge report") + "  ·  {}".format(data.get("model") or "unknown model"))
    print(render._c(render.DIM, os.path.basename(path)))
    print(render._c(render.DIM, "{} turns · window {}".format(data.get("turns", 0), fmt(window))))
    print()

    print(_heading("Context window"))
    ob, opct = _pct_bar(overhead, window)
    cb, cpct = _pct_bar(current, window)
    print("  fixed overhead  {:>6}  {} {:>3}%   {}".format(
        fmt(overhead), ob, opct, render._c(render.DIM, "(system + tools + MCP + skills)")))
    print("  current usage   {:>6}  {} {:>3}%".format(fmt(current), cb, cpct))
    print("  output so far   {:>6}".format(fmt(data.get("output_total", 0))))
    print()

    compactions = data.get("compactions", 0)
    repeat = data.get("repeated_read")
    if compactions or repeat:
        print(_heading("Signals"))
        if compactions:
            print("  compaction events: {}  {}".format(
                compactions, render._c(render.DIM, "(context summarized — detail may be lost)")))
        if repeat:
            print("  re-read: {} ×{}  {}".format(
                os.path.basename(repeat["path"]), repeat["count"],
                render._c(render.DIM, "(may have dropped from context)")))
        print()

    tallies = data.get("tool_tallies") or {}
    if tallies:
        print(_heading("Top context consumers") + render._c(render.DIM, "  (tool results, estimated)"))
        ranked = sorted(tallies.items(), key=lambda kv: kv[1], reverse=True)[:8]
        peak = ranked[0][1] if ranked else 0
        for name, tok in ranked:
            print("  {:<22} {:>6}  {}".format(name[:22], fmt(tok), _bar(tok, peak)))
        print()

    tops = data.get("top_results") or []
    if tops:
        print(_heading("Largest single results"))
        for r in tops:
            print("  {:<14} {:>6}".format(r.get("label", "tool")[:14], fmt(r.get("tokens", 0))))
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
