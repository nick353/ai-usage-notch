#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ai-usage-notch/scripts/collect.py の自動テスト（標準ライブラリのみ）。"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import collect  # noqa: E402


class TestCollectFixes(unittest.TestCase):
    def test_codex_rpc_normalization_and_collect(self):
        rpc = {
            "limitId": "codex",
            "primary": {"usedPercent": 91, "windowDurationMins": 10080, "resetsAt": 1796154081},
            "secondary": None,
            "credits": {"hasCredits": True, "unlimited": False, "balance": "18993.5"},
            "planType": "prolite",
        }
        norm = collect._normalize_codex_rpc_rate_limits(rpc)
        self.assertIsNotNone(norm)
        self.assertEqual(norm["primary"]["used_percent"], 91.0)
        self.assertEqual(norm["primary"]["window_minutes"], 10080)
        self.assertEqual(norm["primary"]["resets_at"], 1796154081.0)
        self.assertEqual(norm["plan_type"], "prolite")
        self.assertTrue(norm["credits"]["has_credits"])

        now = 1796111800.0
        cache = {"codex_credits_peak": 25000.0, "codex_last_plan": "prolite"}
        res = collect.collect_codex(
            now,
            cache,
            cfg={},
            force_plan=True,
            official_override={"at": now, "rl": norm},
        )
        week_v = next(v for v in res["views"] if v["key"] == "week")
        extra_v = next(v for v in res["views"] if v["key"] == "extra")
        self.assertEqual(week_v["percent"], 9)
        self.assertEqual(week_v["center"], "9%")
        # force_plan でもプラン変更が無ければ過去最大クレジット残高(25000)が維持される
        self.assertEqual(extra_v["percent"], round((18993.5 / 25000.0) * 100.0))

    def test_gemini_65line_parse_with_cg_5h(self):
        # 40行超の位置に CLAUDE AND GPT MODELS の 5時間枠が来る VT100 出力を再現
        pad = [f"header line {i}" for i in range(38)]
        lines = pad + [
            "  Account: user@example.com (Google AI Ultra)",
            "GEMINI MODELS",
            "  Weekly Limit Remaining",
            "    [██████████] 95.2%",
            "    Refreshes in 6d 22h 10m",
            "  Five Hour Limit Remaining",
            "    [████████░░] 81.2%",
            "    Refreshes in 3h 10m",
            "CLAUDE AND GPT MODELS",
            "  Weekly Limit Remaining",
            "    [████░░░░░░] 42.5%",
            "    Refreshes in 1d 15h 49m",
            "  Five Hour Limit Remaining",
            "    [██████░░░░] 60.0%",
            "    Refreshes in 2h 30m",
            "Within each group, models share limits.",
        ]
        raw = "\r\n".join(lines)
        now = 1796111600.0
        parsed = collect._parse_agy_usage_output(raw, now)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["plan_name"], "Google AI Ultra")
        self.assertAlmostEqual(parsed["gemini_week_rem"], 95.2)
        self.assertAlmostEqual(parsed["gemini_5h_rem"], 81.2)
        self.assertAlmostEqual(parsed["cg_week_rem"], 42.5)
        self.assertAlmostEqual(parsed["cg_5h_rem"], 60.0)
        self.assertIsNotNone(parsed["cg_5h_resets_at"])

    def test_gemini_reset_passed_correction(self):
        now = 1796200000.0
        official = {
            "at": now - 8 * 3600,  # 6時間超の古い記録でもリセット済みなら stale を解除
            "plan_name": "Google AI Ultra",
            "gemini_5h_rem": 0.0,
            "gemini_5h_resets_at": now - 60,  # すでにリセット済み
            "gemini_week_rem": 5.0,
            "gemini_week_resets_at": now - 10,  # すでにリセット済み
            "cg_week_rem": 0.0,
            "cg_week_resets_at": now - 30,  # すでにリセット済み
            "cg_5h_rem": None,
            "cg_5h_resets_at": None,
        }
        cache = {
            "gemini_tx_snap": {
                "at": now,
                "off_5h_start": int(official["gemini_5h_resets_at"] - 5 * 3600),
                "t5": 0, "t7": 0, "u5": 0.0, "u7": 0.0, "latest_ev_ts": 0.0,
            }
        }
        res = collect.collect_gemini(now, {}, cache=cache, official_override=official)
        for k in ("5h", "week", "extra"):
            v = next(x for x in res["views"] if x["key"] == k)
            self.assertEqual(v["percent"], 100, msg=f"slot {k} should reset to 100%")
            self.assertFalse(v.get("stale", False))

    def test_claude_reset_timezone_and_year_boundary(self):
        # 2026-12-01 07:00 UTC を基準に (Asia/Tokyo) 23:00 をパースすると UTC 14:00 になる
        now = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc).timestamp()
        ts = collect._parse_claude_reset_str("Resets Dec 6 at 11:00pm (Asia/Tokyo)", now)
        expected = datetime(2026, 12, 6, 14, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(ts, expected)

        # 年跨ぎ: 1月2日時点で昨年12月29日を読んでも翌年12月にならず直近の12月29日になる
        jan_now = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc).timestamp()
        ts_past = collect._parse_claude_reset_str("Resets Dec 29 at 10:00pm (UTC)", jan_now)
        expected_past = datetime(2026, 12, 29, 22, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(ts_past, expected_past)

    def test_oauth_url_allowlist(self):
        orig = os.environ.get("AIUSAGE_OAUTH_URL")
        try:
            os.environ["AIUSAGE_OAUTH_URL"] = "https://evil.example.com/steal"
            self.assertEqual(collect._allowed_oauth_url(), "https://api.anthropic.com/api/oauth/usage")
            os.environ["AIUSAGE_OAUTH_URL"] = "http://127.0.0.1:9999/usage"
            self.assertEqual(collect._allowed_oauth_url(), "http://127.0.0.1:9999/usage")
        finally:
            if orig is None:
                os.environ.pop("AIUSAGE_OAUTH_URL", None)
            else:
                os.environ["AIUSAGE_OAUTH_URL"] = orig

    def test_skip_ids_parser(self):
        self.assertEqual(collect._parse_skip_ids(["--skip", "claude,opencode"]), {"claude", "opencode"})
        self.assertEqual(collect._parse_skip_ids(["--skip=Claude, Codex"]), {"claude", "codex"})

    def test_cache_save_and_lock(self):
        with tempfile.TemporaryDirectory() as td:
            orig_cache = collect.CACHE_PATH
            orig_lock = collect.CACHE_LOCK_PATH
            try:
                collect.CACHE_PATH = os.path.join(td, "file-cache.json")
                collect.CACHE_LOCK_PATH = os.path.join(td, "file-cache.lock")
                lf = collect._acquire_cache_lock()
                try:
                    collect.save_cache({"hello": 123})
                    loaded = collect.load_cache()
                    self.assertEqual(loaded.get("hello"), 123)
                finally:
                    collect._release_cache_lock(lf)
            finally:
                collect.CACHE_PATH = orig_cache
                collect.CACHE_LOCK_PATH = orig_lock


if __name__ == "__main__":
    unittest.main()
