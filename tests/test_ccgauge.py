"""Unit tests for ccgauge. Run: python3 -m unittest discover -s tests

No external dependencies. NO_COLOR is set before importing render so assertions can
match plain text without ANSI escapes.
"""

import json
import os
import sys
import tempfile
import unittest

os.environ["NO_COLOR"] = "1"
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "ccgauge"))
sys.path.insert(0, _REPO)  # so `import report` (repo root) works

import render      # noqa: E402
import suggest     # noqa: E402
import transcript  # noqa: E402


def _line(obj):
    return json.dumps(obj) + "\n"


def _assistant(input_t, cache_read, cache_create, content=None):
    return _line({
        "type": "assistant",
        "message": {
            "model": "claude-opus-4-8",
            "usage": {
                "input_tokens": input_t,
                "cache_read_input_tokens": cache_read,
                "cache_creation_input_tokens": cache_create,
            },
            "content": content or [],
        },
    })


def _tool_result(tool_use_id, text):
    return _line({
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": tool_use_id, "content": text}]},
    })


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cache = os.path.join(self.tmp, "cache")
        self.path = os.path.join(self.tmp, "session.jsonl")
        self.sid = "sess-1"

    def _write(self, *lines, append=False):
        mode = "a" if append else "w"
        with open(self.path, mode, encoding="utf-8") as f:
            for ln in lines:
                f.write(ln)

    def test_fixed_overhead_and_largest_tool(self):
        first = _assistant(5000, 10000, 3000, content=[
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {}},
        ])
        result = _tool_result("t1", "x" * 120000)   # 120000/4 = 30000 tokens
        later = _assistant(20000, 28000, 2000)        # current total 50000
        self._write(first, result, later)

        out = transcript.analyze(self.path, self.sid, self.cache)
        self.assertEqual(out["fixed_overhead"], 18000)   # 5000+10000+3000
        self.assertEqual(out["current_total"], 50000)    # 20000+28000+2000
        self.assertIsNotNone(out["largest_tool"])
        self.assertEqual(out["largest_tool"]["tokens"], 30000)
        self.assertEqual(out["largest_tool"]["label"], "Read")

    def test_incremental_resume_preserves_overhead(self):
        first = _assistant(5000, 10000, 3000)
        self._write(first)
        out1 = transcript.analyze(self.path, self.sid, self.cache)
        self.assertEqual(out1["fixed_overhead"], 18000)
        self.assertEqual(out1["current_total"], 18000)

        later = _assistant(40000, 0, 0)
        self._write(later, append=True)
        out2 = transcript.analyze(self.path, self.sid, self.cache)
        self.assertEqual(out2["fixed_overhead"], 18000)  # unchanged
        self.assertEqual(out2["current_total"], 40000)   # advanced

    def test_missing_transcript_is_safe(self):
        out = transcript.analyze("/no/such/file.jsonl", self.sid, self.cache)
        self.assertIsNone(out["fixed_overhead"])
        self.assertIsNone(out["current_total"])


class SuggestTests(unittest.TestCase):
    def test_high_context_is_critical(self):
        sev, text = suggest.top({"used_pct": 85, "window_size": 200000})
        self.assertEqual(sev, suggest.CRIT)
        self.assertIn("compact", text.lower())

    def test_overhead_warning(self):
        sev, text = suggest.top({"used_pct": 40, "overhead_pct": 31, "window_size": 200000})
        self.assertEqual(sev, suggest.WARN)
        self.assertIn("tools/MCP", text)
        self.assertIn("31%", text)

    def test_large_tool_result(self):
        sev, text = suggest.top({"used_pct": 30, "largest_tool": {"tokens": 38000, "label": "Read"}})
        self.assertEqual(sev, suggest.WARN)
        self.assertIn("38K", text)

    def test_exceeds_200k_is_top_priority(self):
        sev, text = suggest.top({"used_pct": 50, "exceeds_200k": True, "window_size": 200000})
        self.assertEqual(sev, suggest.CRIT)
        self.assertIn("200K", text)

    def test_quiet_when_healthy(self):
        self.assertIsNone(suggest.top({"used_pct": 42, "window_size": 200000}))


class RenderTests(unittest.TestCase):
    def test_gauge_fill(self):
        self.assertEqual(render.gauge(50, 10), "▕" + "█" * 5 + "░" * 5 + "▏")
        self.assertEqual(render.gauge(0, 8), "▕" + "░" * 8 + "▏")
        self.assertEqual(render.gauge(100, 8), "▕" + "█" * 8 + "▏")
        self.assertEqual(render.gauge(None, 8), "▕" + "░" * 8 + "▏")

    def test_fmt_tokens(self):
        self.assertEqual(render.fmt_tokens(840), "840")
        self.assertEqual(render.fmt_tokens(84000), "84K")
        self.assertEqual(render.fmt_tokens(200000), "200K")
        self.assertEqual(render.fmt_tokens(1_500_000), "1.5M")

    def test_multiline_with_suggestion(self):
        os.environ["COLUMNS"] = "120"
        ctx = {
            "model": "Opus 4.8", "dir": "claude-exps", "effort": "high",
            "cost_usd": 1.24, "used_pct": 85, "used_tokens": 170000,
            "window_size": 200000, "overhead_pct": 31, "rate_5h_pct": 23.5,
            "suggestion": (suggest.CRIT, "85% context — /compact or start a fresh session"),
        }
        lines = render.render(ctx)
        self.assertEqual(len(lines), 3)
        self.assertIn("Opus 4.8", lines[0])
        self.assertIn("85%", lines[1])
        self.assertTrue(lines[2].startswith("⚠"))

    def test_narrow_collapses_to_one_line(self):
        os.environ["COLUMNS"] = "40"
        ctx = {"model": "Opus", "used_pct": 42, "used_tokens": 84000,
               "window_size": 200000, "cost_usd": 1.0, "suggestion": None}
        lines = render.render(ctx)
        self.assertEqual(len(lines), 1)
        del os.environ["COLUMNS"]


class IntegrationTests(unittest.TestCase):
    def test_build_context_merges_stdin_and_transcript(self):
        import statusline
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "s.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write(_assistant(5000, 10000, 3000))  # overhead 18000 -> 9% of 200k
        data = {
            "model": {"display_name": "Opus 4.8"},
            "workspace": {"current_dir": "/x/claude-exps"},
            "cost": {"total_cost_usd": 1.24},
            "context_window": {"total_input_tokens": 84000, "context_window_size": 200000, "used_percentage": 42},
            "session_id": "intg",
            "transcript_path": path,
            "effort": {"level": "high"},
            "rate_limits": {"five_hour": {"used_percentage": 23.5}},
        }
        os.environ["CCGAUGE_CACHE_DIR"] = os.path.join(tmp, "cache")
        ctx = statusline.build_context(data)
        self.assertEqual(ctx["model"], "Opus 4.8")
        self.assertEqual(ctx["dir"], "claude-exps")
        self.assertEqual(ctx["used_pct"], 42)
        self.assertEqual(ctx["overhead_pct"], 9)   # 18000 / 200000
        del os.environ["CCGAUGE_CACHE_DIR"]


class Phase2TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "s.jsonl")

    def _write(self, *lines):
        with open(self.path, "w", encoding="utf-8") as f:
            for ln in lines:
                f.write(ln)

    def test_compaction_detected_on_drop(self):
        self._write(
            _assistant(10000, 90000, 0),    # 100000
            _assistant(10000, 100000, 0),   # 110000 (peak)
            _assistant(5000, 25000, 0),     # 30000  -> sharp drop => compaction
            _assistant(6000, 30000, 0),     # 36000  (no new compaction)
        )
        out = transcript.full_scan(self.path)
        self.assertEqual(out["compactions"], 1)
        self.assertEqual(out["turns"], 4)
        self.assertEqual(out["last_compaction_turn"], 2)

    def test_repeated_read(self):
        reads = [
            _assistant(1000, 0, 0, content=[
                {"type": "tool_use", "id": "r%d" % i, "name": "Read", "input": {"file_path": "/x/foo.py"}}])
            for i in range(3)
        ]
        self._write(*reads)
        out = transcript.full_scan(self.path)
        self.assertEqual(out["repeated_read"], {"path": "/x/foo.py", "count": 3})

    def test_top_results_ranked(self):
        first = _assistant(1000, 0, 0, content=[
            {"type": "tool_use", "id": "t1", "name": "Read", "input": {}},
            {"type": "tool_use", "id": "t2", "name": "Bash", "input": {}},
        ])
        self._write(first, _tool_result("t1", "x" * 80000), _tool_result("t2", "y" * 40000))
        out = transcript.full_scan(self.path)
        self.assertEqual(out["top_results"][0], {"tokens": 20000, "label": "Read"})
        self.assertEqual(out["largest_tool"]["tokens"], 20000)


class Phase2SuggestTests(unittest.TestCase):
    def test_just_compacted(self):
        sev, text = suggest.top({"used_pct": 30, "just_compacted": True})
        self.assertEqual(sev, suggest.WARN)
        self.assertIn("compacted", text.lower())

    def test_repeated_read_suggestion(self):
        sev, text = suggest.top({"used_pct": 30, "repeated_read": {"path": "/a/b/foo.py", "count": 4}})
        self.assertEqual(sev, suggest.WARN)
        self.assertIn("foo.py", text)
        self.assertIn("4", text)

    def test_long_session_info(self):
        sev, text = suggest.top({"used_pct": 20, "duration_ms": 120 * 60000, "cost_usd": 6.0})
        self.assertEqual(sev, suggest.INFO)
        self.assertIn("fresh session", text)

    def test_priority_compaction_over_overhead(self):
        sev, text = suggest.top({"used_pct": 50, "just_compacted": True, "overhead_pct": 40})
        self.assertEqual(sev, suggest.WARN)
        self.assertIn("compacted", text.lower())


class ArtifactReadFilterTests(unittest.TestCase):
    def _scan(self, file_path, n):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "s.jsonl")
        lines = [
            _assistant(1000, 0, 0, content=[
                {"type": "tool_use", "id": "r%d" % i, "name": "Read", "input": {"file_path": file_path}}])
            for i in range(n)
        ]
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(lines)
        return transcript.full_scan(path)

    def test_internal_artifacts_not_flagged(self):
        out = self._scan("/Users/x/.claude/projects/p/tool-results/toolu_abc.txt", 4)
        self.assertIsNone(out["repeated_read"])

    def test_tmp_paths_not_flagged(self):
        out = self._scan("/tmp/scratch.txt", 4)
        self.assertIsNone(out["repeated_read"])

    def test_source_file_still_flagged(self):
        out = self._scan("/proj/src/app.py", 3)
        self.assertEqual(out["repeated_read"], {"path": "/proj/src/app.py", "count": 3})


class ReportWindowTests(unittest.TestCase):
    def test_explicit_wins(self):
        import report
        self.assertEqual(report.resolve_window(500000, "x", "/no/dir", {}), 500000)

    def test_cached_window_preferred(self):
        import report
        cache_dir = tempfile.mkdtemp()
        state = transcript._fresh("sid1")
        state["window_size"] = 1_000_000
        transcript._save_cache(cache_dir, "sid1", state)
        self.assertEqual(report.resolve_window(None, "sid1", cache_dir, {"peak_total": 50000}), 1_000_000)

    def test_peak_inference(self):
        import report
        self.assertEqual(report.resolve_window(None, "none", "/no/dir", {"peak_total": 300000}), 1_000_000)
        self.assertEqual(report.resolve_window(None, "none", "/no/dir", {"current_total": 40000}), 200_000)


if __name__ == "__main__":
    unittest.main()
