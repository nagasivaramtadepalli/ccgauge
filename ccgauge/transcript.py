"""Analysis of a Claude Code session transcript (JSONL).

Two entry points share one record processor (`_process`):
  * analyze()   - incremental + cached, for the hot status-line path. Parses only the
                  bytes appended since the last render. Also caches the context-window
                  size handed in by Claude Code so report.py can reuse it.
  * full_scan() - one-shot full parse, for report.py. No cache, no offset.

What we extract:
  * fixed_overhead - sum of the FIRST assistant request's input tokens
                     (input + cache_read + cache_creation): the system prompt + all
                     tool/MCP/skill definitions loaded before any work (the "31%").
  * current_total  - same sum for the LATEST request (fallback for older Claude Code
                     versions whose stdin lacks context_window.*).
  * output_total   - cumulative output tokens generated.
  * turns          - assistant requests seen.
  * peak_total     - largest context total seen (used to infer window size offline).
  * compactions / last_compaction_turn - context compactions, detected as a sharp
                     turn-over-turn drop in total context. Drives the post-compaction
                     warning.
  * top_results    - the biggest tool_result blocks ({tokens, label}); largest_tool is
                     top_results[0].
  * tool_tallies   - approximate tokens contributed by each tool's results.
  * repeated_read  - a source file Read >= 3 times (lost-context / thrashing signal).
                     Claude Code's own artifacts (tool results, transcripts, temp) are
                     excluded so the signal stays about the user's files.

Token sizes for tool results are ~4 chars/token estimates; the overhead and current
totals (straight from API usage blocks) are exact.
"""

import json
import os

_CHARS_PER_TOKEN = 4
_MAX_TOOL_NAME_MAP = 400
_MAX_READ_PATHS = 200
_TOP_N = 5
_STATE_VERSION = 2

# Compaction heuristic: total drops to < this fraction of the previous turn AND by at
# least this many absolute tokens. Robust and model-agnostic.
_COMPACT_DROP_FRACTION = 0.6
_COMPACT_DROP_ABS = 15000

_READ_TOOLS = ("Read",)

# The repeated-read signal targets the user's source files, not Claude Code's own
# artifacts (persisted tool results, transcripts, plugin cache, temp scratch).
_ARTIFACT_MARKERS = ("/.claude/", "/tool-results/", "/.git/")
_ARTIFACT_PREFIXES = ("/tmp/", "/private/tmp/", "/private/var/folders/", "/var/folders/")


def _is_artifact_path(fp):
    if not fp:
        return True
    if any(m in fp for m in _ARTIFACT_MARKERS):
        return True
    return fp.startswith(_ARTIFACT_PREFIXES)


def _fresh(session_id):
    return {
        "v": _STATE_VERSION,
        "session_id": session_id,
        "offset": 0,
        "fixed_overhead": None,
        "current_total": None,
        "prev_total": None,
        "peak_total": 0,
        "output_total": 0,
        "turns": 0,
        "compactions": 0,
        "last_compaction_turn": -1,
        "model": None,
        "window_size": None,    # context window, cached from the status-line stdin
        "tool_use_names": {},   # tool_use_id -> tool name
        "tool_tallies": {},     # tool name -> approx tokens
        "top_results": [],      # [{"tokens": int, "label": str}], sorted desc, len<=_TOP_N
        "read_counts": {},      # source file_path -> times Read
    }


def _cache_path(cache_dir, session_id):
    safe = "".join(c for c in (session_id or "unknown") if c.isalnum() or c in "-_")
    return os.path.join(cache_dir, safe + ".json")


def _load_cache(cache_dir, session_id):
    try:
        with open(_cache_path(cache_dir, session_id), "r", encoding="utf-8") as f:
            state = json.load(f)
        if state.get("v") == _STATE_VERSION and state.get("session_id") == session_id:
            return state
    except (OSError, ValueError):
        pass
    return _fresh(session_id)


def _save_cache(cache_dir, session_id, state):
    try:
        os.makedirs(cache_dir, exist_ok=True)
        path = _cache_path(cache_dir, session_id)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, path)
    except OSError:
        pass  # best-effort; never break the status line


def cached_window_size(session_id, cache_dir):
    """Window size the status line last cached for this session, or None."""
    return _load_cache(cache_dir, session_id).get("window_size")


def _cap(d, limit):
    if len(d) > limit:
        for old in list(d)[: len(d) - limit]:
            d.pop(old, None)


def _remember_tool(state, tool_id, name):
    if tool_id and name:
        state["tool_use_names"][tool_id] = name
        _cap(state["tool_use_names"], _MAX_TOOL_NAME_MAP)


def _add_top(state, tokens, label):
    tops = state["top_results"]
    tops.append({"tokens": tokens, "label": label})
    tops.sort(key=lambda r: r["tokens"], reverse=True)
    del tops[_TOP_N:]


def _result_tokens(block):
    content = block.get("content")
    if isinstance(content, str):
        n = len(content)
    elif isinstance(content, list):
        n = len(json.dumps(content))
    elif content is None:
        n = 0
    else:
        n = len(str(content))
    return n // _CHARS_PER_TOKEN


def _account_tool_result(state, block):
    tokens = _result_tokens(block)
    if tokens <= 0:
        return
    name = state["tool_use_names"].get(block.get("tool_use_id"), "tool")
    state["tool_tallies"][name] = state["tool_tallies"].get(name, 0) + tokens
    _add_top(state, tokens, name)


def _process(obj, state):
    t = obj.get("type")
    msg = obj.get("message") or {}
    if t == "assistant":
        usage = msg.get("usage") or {}
        total = (
            (usage.get("input_tokens") or 0)
            + (usage.get("cache_read_input_tokens") or 0)
            + (usage.get("cache_creation_input_tokens") or 0)
        )
        state["output_total"] = state.get("output_total", 0) + (usage.get("output_tokens") or 0)
        if total > 0:
            if not state.get("fixed_overhead"):
                state["fixed_overhead"] = total
            prev = state.get("prev_total")
            if prev and total < prev * _COMPACT_DROP_FRACTION and (prev - total) > _COMPACT_DROP_ABS:
                state["compactions"] = state.get("compactions", 0) + 1
                state["last_compaction_turn"] = state.get("turns", 0)
            state["current_total"] = total
            state["prev_total"] = total
            state["turns"] = state.get("turns", 0) + 1
            if total > state.get("peak_total", 0):
                state["peak_total"] = total
        if msg.get("model"):
            state["model"] = msg["model"]
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                name = block.get("name")
                _remember_tool(state, block.get("id"), name)
                if name in _READ_TOOLS:
                    fp = (block.get("input") or {}).get("file_path")
                    if fp and not _is_artifact_path(fp):
                        rc = state["read_counts"]
                        rc[fp] = rc.get(fp, 0) + 1
                        _cap(rc, _MAX_READ_PATHS)
    elif t == "user":
        content = msg.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    _account_tool_result(state, block)


def _summary(state):
    tops = state.get("top_results") or []
    rc = state.get("read_counts") or {}
    repeated = None
    if rc:
        path, count = max(rc.items(), key=lambda kv: kv[1])
        if count >= 3:
            repeated = {"path": path, "count": count}
    return {
        "fixed_overhead": state.get("fixed_overhead"),
        "current_total": state.get("current_total"),
        "peak_total": state.get("peak_total", 0),
        "output_total": state.get("output_total", 0),
        "model": state.get("model"),
        "window_size": state.get("window_size"),
        "turns": state.get("turns", 0),
        "compactions": state.get("compactions", 0),
        "last_compaction_turn": state.get("last_compaction_turn", -1),
        "largest_tool": tops[0] if tops else None,
        "top_results": list(tops),
        "tool_tallies": dict(state.get("tool_tallies") or {}),
        "repeated_read": repeated,
    }


def analyze(transcript_path, session_id, cache_dir, window_size=None):
    """Parse new transcript bytes since the last render; return a summary dict.

    `window_size` (from Claude Code's stdin) is cached so report.py can reuse the exact
    value. Always returns a dict; never raises for expected I/O problems.
    """
    state = _load_cache(cache_dir, session_id)
    if window_size:
        state["window_size"] = window_size
    if not transcript_path or not os.path.exists(transcript_path):
        return _summary(state)

    try:
        size = os.path.getsize(transcript_path)
    except OSError:
        return _summary(state)

    offset = state.get("offset", 0)
    if offset > size:  # truncated/rotated -> start over (but keep the known window size)
        ws = state.get("window_size")
        state = _fresh(session_id)
        state["window_size"] = ws
        offset = 0

    try:
        with open(transcript_path, "rb") as f:
            f.seek(offset)
            chunk = f.read()
    except OSError:
        return _summary(state)

    if not chunk:
        return _summary(state)

    # Only consume up to the last newline; a trailing partial line may still be mid-write.
    last_nl = chunk.rfind(b"\n")
    if last_nl == -1:
        return _summary(state)
    consumed = chunk[: last_nl + 1]

    for line in consumed.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        try:
            _process(obj, state)
        except Exception:
            continue

    state["offset"] = offset + len(consumed)
    _save_cache(cache_dir, session_id, state)
    return _summary(state)


def full_scan(transcript_path):
    """One-shot full parse (no cache). Used by report.py."""
    state = _fresh("__full__")
    if not transcript_path or not os.path.exists(transcript_path):
        return _summary(state)
    try:
        with open(transcript_path, "rb") as f:
            data = f.read()
    except OSError:
        return _summary(state)
    for line in data.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        try:
            _process(obj, state)
        except Exception:
            continue
    return _summary(state)
