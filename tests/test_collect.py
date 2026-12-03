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
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self._orig_home = collect.HOME
        self._orig_cache = collect.CACHE_PATH
        self._orig_lock = collect.CACHE_LOCK_PATH
        self._orig_ext = os.environ.get("AIUSAGE_EXTERNAL_DIR")
        collect.HOME = self._td.name
        collect.CACHE_PATH = os.path.join(self._td.name, ".cache", "ai-usage-notch", "file-cache.json")
        collect.CACHE_LOCK_PATH = os.path.join(self._td.name, ".cache", "ai-usage-notch", "file-cache.lock")
        os.environ["AIUSAGE_EXTERNAL_DIR"] = os.path.join(self._td.name, ".config", "aos")

    def tearDown(self):
        collect.HOME = self._orig_home
        collect.CACHE_PATH = self._orig_cache
        collect.CACHE_LOCK_PATH = self._orig_lock
        if self._orig_ext is None:
            os.environ.pop("AIUSAGE_EXTERNAL_DIR", None)
        else:
            os.environ["AIUSAGE_EXTERNAL_DIR"] = self._orig_ext
        self._td.cleanup()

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
        # "Refreshes in 1d 15h 49m" の "15h" を "5h" 見出しに誤爆せず正確に 1d15h49m を読めること
        self.assertEqual(parsed["cg_week_resets_at"], now + 86400 + 15 * 3600 + 49 * 60)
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


    def test_future_gemini_models_and_third_group(self):
        # 将来 Gemini 5 や第3のモデルグループ（VIDEO MODELS）が追加されたケース
        self.assertEqual(collect.gemini_model_rates("gemini-5-carbon-preview"), (4.0, 0.20, 20.0))
        self.assertEqual(collect.gemini_model_rates("gemini-5-flash-lite"), (0.15, 0.015, 0.60))

        raw = "\r\n".join([
            "  Account: user@example.com (Google AI Ultra)",
            "GEMINI MODELS",
            "  7-Day Quota Remaining",
            "    [██████████] 90.0%",
            "    Resets in 5d 10h",
            "  5-Hour Limit Remaining",
            "    [████████░░] 80.0%",
            "    Resets in 2h 0m",
            "CLAUDE AND GPT MODELS",
            "  Weekly Limit Remaining",
            "    [██████░░░░] 60.0%",
            "    Refreshes in 2d 5h",
            "VIDEO MODELS",
            "  Weekly Limit Remaining",
            "    [█░░░░░░░░░] 10.0%",
            "    Refreshes in 1d 2h",
            "Within each group, models share limits.",
        ])
        now = 1796111600.0
        parsed = collect._parse_agy_usage_output(raw, now)
        self.assertIsNotNone(parsed)
        self.assertAlmostEqual(parsed["gemini_week_rem"], 90.0)
        self.assertAlmostEqual(parsed["gemini_5h_rem"], 80.0)
        # 最も残りが少ない VIDEO MODELS (10%) が最優先で代表枠になる
        self.assertAlmostEqual(parsed["cg_week_rem"], 10.0)
        self.assertEqual(len(parsed["extra_groups"]), 2)
        self.assertEqual(parsed["extra_groups"][0]["name"], "Video")

        cache = {"gemini_tx_snap": {"at": now, "off_5h_start": int(parsed["gemini_5h_resets_at"] - 5 * 3600), "t5": 0, "t7": 0, "u5": 0.0, "u7": 0.0, "latest_ev_ts": 0.0}}
        res = collect.collect_gemini(now, {}, cache=cache, official_override=parsed)
        ex = next(v for v in res["views"] if v["key"] == "extra")
        self.assertEqual(ex["percent"], 10)
        self.assertIn("Video", ex["tip1"])
        self.assertIn("Claude・GPT", ex["tip2"])

    def test_future_claude_multiple_extra_pools_and_loose_headers(self):
        # 枠線つき・英語表記ゆれ・複数モデル別枠（残りが少ない方を優先表示）
        raw = "\r\n".join([
            "│ 5-hour limit",
            "│   25% used · Resets in 2h 30m",
            "│ Weekly limit (all models)",
            "│   40% used · Resets Dec 6 at 11:00pm (Asia/Tokyo)",
            "│ Weekly (Sonnet)",
            "│   15% used · Resets Dec 6 at 11:00pm (Asia/Tokyo)",
            "│ Weekly (Opus)",
            "│   92% used · Resets Dec 6 at 11:00pm (Asia/Tokyo)",
        ])
        now = datetime(2026, 12, 1, 7, 0, tzinfo=timezone.utc).timestamp()
        parsed = collect._parse_claude_usage_output(raw, now)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["five_used"], 25.0)
        self.assertEqual(parsed["week_used"], 40.0)
        self.assertEqual(len(parsed["extra_weeks"]), 2)

        aos = {"claude_5h_tok": 0, "claude_5h_usd": 0.0, "claude_24h_tok": 0, "claude_24h_usd": 0.0}
        res = collect.collect_claude(now, aos, {}, cfg={"claude_oauth": False}, official_override=parsed, skip_probe=True)
        ex = next(v for v in res["views"] if v["key"] == "extra")
        # Opus (残8%) が Sonnet (残85%) より危険なため前面に出る
        self.assertEqual(ex["percent"], 8)
        self.assertIn("Opus", ex["tip1"])
        self.assertIn("Sonnet", ex["tip2"])

    def test_future_codex_daily_window_and_extra_pool(self):
        # 1日枠(1440分)とモデル別追加枠(extra_pools)の動作を検証
        now = 1796111800.0
        rl = {
            "primary": {"used_percent": 30.0, "window_minutes": 1440, "resets_at": now + 3600},
            "secondary": {"used_percent": 50.0, "window_minutes": 10080, "resets_at": now + 86400},
            "credits": {"has_credits": False, "unlimited": False, "balance": None},
            "plan_type": "pro",
            "extra_pools": [
                {"name": "o4-pro", "primary": {"used_percent": 85.0, "window_minutes": 10080, "resets_at": now + 86400}, "secondary": None}
            ],
        }
        res = collect.collect_codex(now, {}, cfg={}, official_override={"at": now, "rl": rl})
        v5 = next(v for v in res["views"] if v["key"] == "5h")
        vex = next(v for v in res["views"] if v["key"] == "extra")
        self.assertEqual(v5["percent"], 70)
        self.assertIn(v5["sub"], ("1日", "24h"))
        self.assertEqual(vex["percent"], 15)
        self.assertIn("o4-pro", vex["tip1"])

    def test_gemini_format_change_warning(self):
        now = 1796111800.0
        cache = {
            "gemini_official_usage_v1": {"at": now - 10, "parse_error": True},
            "gemini_plan_probe_v1": {"at": now, "plan": "ultra", "fallback": False},
        }
        res = collect.collect_gemini(now, {}, cache=cache, official_override=None, skip_probe=True)
        vw = next(v for v in res["views"] if v["key"] == "week")
        self.assertTrue("形式変更" in vw["tip2"] or "format may have changed" in vw["tip2"])

    def test_save_cache_drops_old_gemini_tx_v2(self):
        with tempfile.TemporaryDirectory() as td:
            orig_cache = collect.CACHE_PATH
            try:
                collect.CACHE_PATH = os.path.join(td, "file-cache.json")
                collect.save_cache({"gemini_tx_v2": {"huge": 1}, "gemini_tx_v3": {"abc": ["1:1", 10, 0.1, 1.0]}})
                loaded = collect.load_cache()
                self.assertNotIn("gemini_tx_v2", loaded)
                self.assertIn("gemini_tx_v3", loaded)
            finally:
                collect.CACHE_PATH = orig_cache

    def test_save_cache_locked_honors_deleted_keys(self):
        with tempfile.TemporaryDirectory() as td:
            orig_cache = collect.CACHE_PATH
            orig_lock = collect.CACHE_LOCK_PATH
            try:
                collect.CACHE_PATH = os.path.join(td, "file-cache.json")
                collect.CACHE_LOCK_PATH = os.path.join(td, "file-cache.lock")
                collect.save_cache({"keep": 1, "stale_key": "old", "aos_usage_v2": {"old": True}})
                c = collect.load_cache()
                collect._mark_cache_deleted(c, "stale_key")
                c["fresh"] = 2
                collect.save_cache_locked(c)
                loaded = collect.load_cache()
                self.assertEqual(loaded.get("keep"), 1)
                self.assertEqual(loaded.get("fresh"), 2)
                self.assertNotIn("stale_key", loaded)
                self.assertNotIn("aos_usage_v2", loaded)
                self.assertNotIn("_deleted_keys", loaded)
            finally:
                collect.CACHE_PATH = orig_cache
                collect.CACHE_LOCK_PATH = orig_lock

    def test_aos_usage_reads_archive_recent_and_staged(self):
        with tempfile.TemporaryDirectory() as td:
            now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc).timestamp()
            cur_path = os.path.join(td, "claude-usage.jsonl")
            arch_dir = os.path.join(td, "archive")
            os.makedirs(arch_dir, exist_ok=True)
            recent_path = os.path.join(arch_dir, "claude-usage-recent-20261201-123.jsonl")
            staged_path = os.path.join(arch_dir, "claude-usage-staged-20261201-456.jsonl")

            # 現行ファイルが空でも archive/recent と staged から直近30日分が透過集計されること
            with open(cur_path, "w", encoding="utf-8") as f:
                f.write("")
            with open(recent_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({
                    "at": "2026-11-29T08:00:00.000Z",
                    "model": "grok-4.7",
                    "go_allowance_usd": 1.5,
                }) + "\n")
                f.write(json.dumps({
                    "at": "2026-11-15T08:00:00.000Z",
                    "model": "grok-4.7",
                    "go_allowance_usd": 4.0,
                }) + "\n")
            with open(staged_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({
                    "at": "2026-12-01T08:00:00.000Z",
                    "model": "grok-4.7",
                    "go_allowance_usd": 0.5,
                }) + "\n")

            cache = {}
            res1 = collect.collect_aos_usage(now, cache=cache, usage_path=cur_path)
            self.assertAlmostEqual(res1["go_5h"], 0.5, places=4)
            self.assertAlmostEqual(res1["go_7d"], 2.0, places=4)
            self.assertAlmostEqual(res1["go_30d"], 6.0, places=4)

            # 現行ファイルへ新規追記されても二重計上せず差分だけ加算されること
            with open(cur_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "at": "2026-12-01T08:30:00.000Z",
                    "model": "grok-4.7",
                    "go_allowance_usd": 0.25,
                }) + "\n")
            res2 = collect.collect_aos_usage(now, cache=cache, usage_path=cur_path)
            self.assertAlmostEqual(res2["go_5h"], 0.75, places=4)
            self.assertAlmostEqual(res2["go_7d"], 2.25, places=4)
            self.assertAlmostEqual(res2["go_30d"], 6.25, places=4)

    def test_claude_sub_off_still_shows_live_remaining_plan(self):
        # 解約手続き後(sub_off=True)でも契約期間が残っていて公式 /usage が取れればそのまま表示する
        now = 1796117000.0
        aos = {"claude_5h_tok": 0, "claude_5h_usd": 0.0, "claude_24h_tok": 0, "claude_24h_usd": 0.0}
        live = {
            "at": now,
            "plan_name": "Claude Ultra",
            "five_used": None,
            "five_resets": None,
            "week_used": 1.0,
            "week_resets": now + 86400 * 5,
            "extra_weeks": [],
        }
        res = collect.collect_claude(now, aos, {}, cfg={"claude_oauth": False}, official_override=live, skip_probe=True, sub_off=True)
        self.assertFalse(bool(res.get("sub_ended")))
        vw = next(v for v in res["views"] if v["key"] == "week")
        self.assertEqual(vw["percent"], 99)
        self.assertEqual(vw["center"], "99%")

    def test_claude_never_auto_removed_even_with_stale_api_billing_cache(self):
        # 契約中に過去の api_or_signed_out キャッシュが残っていても、claude-week.json を無視せず表示し sub_ended=False を維持する
        now = 1796117000.0
        ext_dir = os.environ["AIUSAGE_EXTERNAL_DIR"]
        os.makedirs(ext_dir, exist_ok=True)
        with open(os.path.join(ext_dir, "claude-week.json"), "w", encoding="utf-8") as f:
            json.dump({
                "used": 0.19,
                "resetsAt": datetime.fromtimestamp(now + 86400 * 3, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                "at": datetime.fromtimestamp(now - 60, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            }, f)
        aos = {"claude_5h_tok": 0, "claude_5h_usd": 0.0, "claude_24h_tok": 0, "claude_24h_usd": 0.0}
        cache = {"claude_official_usage_v1": {"billing_mode": "api_or_signed_out", "retry_after": now + 1800}}
        res = collect.collect_claude(now, aos, cache, cfg={"claude_oauth": False}, official_override=None, skip_probe=True, sub_off=True)
        self.assertFalse(bool(res.get("sub_ended")))
        vw = next(v for v in res["views"] if v["key"] == "week")
        self.assertEqual(vw["percent"], 81)
        self.assertEqual(vw["used_percent"], 19.0)
        self.assertEqual(vw["remaining_percent"], 81.0)
        self.assertIn("19%", vw["tip2"])
        # billing_mode が自動で掃除されること
        self.assertNotIn("billing_mode", cache.get("claude_official_usage_v1", {}))

        # claude-week.json が無い場合でも自動で sub_ended=True（除外）にしないこと
        os.remove(os.path.join(ext_dir, "claude-week.json"))
        res2 = collect.collect_claude(now, aos, cache, cfg={"claude_oauth": False}, official_override=None, skip_probe=True, sub_off=True)
        self.assertFalse(bool(res2.get("sub_ended")))

    def test_gemini_official_without_banner_uses_cached_plan_without_reprobe(self):
        now = 1796117000.0
        official = {
            "at": now,
            "plan_name": None,
            "gemini_5h_rem": 70.0,
            "gemini_5h_resets_at": now + 3600,
            "gemini_week_rem": 90.0,
            "gemini_week_resets_at": now + 86400 * 5,
            "cg_week_rem": 0.0,
            "cg_week_resets_at": now + 86400,
            "cg_5h_rem": None,
            "cg_5h_resets_at": None,
            "extra_groups": [],
        }
        cache = {
            "gemini_plan_probe_v1": {"at": 0, "plan": "ultra", "fallback": False},
            "gemini_tx_snap": {"at": now, "off_5h_start": int(official["gemini_5h_resets_at"] - 5 * 3600), "t5": 0, "t7": 0, "u5": 0.0, "u7": 0.0, "latest_ev_ts": 0.0},
        }
        orig_probe = collect._probe_gemini_plan
        try:
            def _fail_if_called(*args, **kwargs):
                raise AssertionError("_probe_gemini_plan should not be called when official usage succeeded with cached plan")
            collect._probe_gemini_plan = _fail_if_called
            res = collect.collect_gemini(now, {}, cache=cache, force_plan=True, official_override=official)
            self.assertEqual(res["plan"], "ultra")
            self.assertEqual(res["plan_label"], "Google AI Ultra")
        finally:
            collect._probe_gemini_plan = orig_probe

    def test_official_gemini_cli_sessions(self):
        now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc).timestamp()
        chats_dir = os.path.join(collect.HOME, ".gemini", "tmp", "proj1", "chats")
        os.makedirs(chats_dir, exist_ok=True)
        with open(os.path.join(chats_dir, "session-001.json"), "w", encoding="utf-8") as f:
            json.dump({
                "messages": [
                    {"type": "user", "timestamp": "2026-12-01T10:00:00Z"},
                    {"type": "gemini", "timestamp": "2026-12-01T10:01:00Z", "tokens": {"input": 1000, "output": 500, "cached": 200}},
                    {"type": "gemini", "timestamp": "2026-12-01T11:30:00Z", "tokens": {"total": 2500}},
                ]
            }, f)
        res = collect.collect_gemini(now, {"gemini_cli_daily_limit": 100}, cache={}, official_override=None, skip_probe=True)
        self.assertEqual(res["plan"], "cli")
        self.assertEqual(res["plan_label"], "Gemini CLI")
        v5 = next(v for v in res["views"] if v["key"] == "5h")
        self.assertEqual(v5["percent"], 98)
        self.assertIn("2 / 100", v5["tip1"])

    def test_cursor_quota_and_jwt_sub(self):
        import base64
        payload = base64.urlsafe_b64encode(json.dumps({"sub": "auth0|user_abc123"}).encode()).decode().rstrip("=")
        self.assertEqual(collect._decode_jwt_sub(f"hdr.{payload}.sig"), "user_abc123")
        now = 1796117000.0
        api_data = {
            "at": now,
            "plan": "pro",
            "raw": {
                "gpt-4": {"numRequests": 125, "maxRequestUsage": 500},
                "startOfMonth": "2026-11-15T00:00:00.000Z",
            },
        }
        res = collect.collect_cursor(now, {}, cfg={}, api_override=api_data)
        self.assertEqual(res["id"], "cursor")
        self.assertEqual(res["plan_label"], "Pro")
        vw = next(v for v in res["views"] if v["key"] == "week")
        self.assertEqual(vw["percent"], 75)
        self.assertIn("375 / 500", vw["tip1"])

    def test_copilot_premium_quota(self):
        now = 1796117000.0
        api_data = {
            "at": now,
            "raw": {
                "copilot_plan": "individual_pro",
                "quota_reset_date": "2026-12-31T00:00:00Z",
                "quota_snapshots": {
                    "premium_interactions": {"percent_remaining": 62.4, "remaining": 187, "entitlement": 300, "unlimited": False},
                    "chat": {"percent_remaining": 90.0, "unlimited": False},
                },
            },
        }
        res = collect.collect_copilot(now, {}, cfg={}, api_override=api_data)
        self.assertEqual(res["id"], "copilot")
        vw = next(v for v in res["views"] if v["key"] == "week")
        self.assertEqual(vw["percent"], 62)
        self.assertIn("187/300", vw["tip1"])

    def test_burn_rate_pace_note(self):
        now = 1796117000.0
        # 5h window: 2h elapsed (40%), 80% used -> 2.0x pace (runs out early)
        note_fast = collect.compute_pace_note(80, now + 3 * 3600, 5 * 3600, now)
        self.assertIsNotNone(note_fast)
        self.assertIn("2.0x", note_fast)
        # 5h window: 3h elapsed (60%), 30% used -> 0.5x pace (on track)
        note_ok = collect.compute_pace_note(30, now + 2 * 3600, 5 * 3600, now)
        self.assertIsNotNone(note_ok)
        self.assertIn("0.5x", note_ok)

    def test_detect_active_agents_and_statusline(self):
        now = 1796117000.0
        cdir = os.path.join(collect.HOME, ".claude", "projects", "demo")
        os.makedirs(cdir, exist_ok=True)
        jpath = os.path.join(cdir, "sess.jsonl")
        with open(jpath, "w", encoding="utf-8") as f:
            f.write("{}\n")
        os.utime(jpath, (now - 10, now - 10))
        act = collect.detect_active_agents(now, window_sec=90)
        self.assertEqual(act["claude"], 1)

        line = collect.format_statusline(
            {
                "recommended_slot": "week",
                "items": [
                    {"id": "claude", "label": "Claude", "present": True, "active": True, "views": [{"slot": "week", "percent": 72, "center": "72%"}]},
                    {"id": "codex", "label": "Codex", "present": True, "active": False, "views": [{"slot": "week", "percent": 40, "center": "40%"}]},
                    {"id": "cursor", "label": "Cursor", "present": False, "active": False, "views": [{"slot": "week", "percent": 10, "center": "10%"}]},
                ],
            }
        )
        self.assertIn("● Claude 72%", line)
        self.assertIn("Codex 40%", line)
        self.assertNotIn("Cursor", line)

    def test_last_payload_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            orig_cache = collect.CACHE_PATH
            try:
                collect.CACHE_PATH = os.path.join(td, "file-cache.json")
                sample = {
                    "updated_at": 1796117000,
                    "recommended_slot": "week",
                    "items": [
                        {"id": "claude", "label": "Claude", "present": True, "active": False, "views": [{"slot": "week", "percent": 88, "center": "88%"}]}
                    ],
                }
                collect._save_last_payload(sample)
                loaded = collect._load_last_payload()
                self.assertIsNotNone(loaded)
                self.assertEqual(loaded["items"][0]["id"], "claude")
                self.assertEqual(collect.format_statusline(loaded), "Claude 88%")
            finally:
                collect.CACHE_PATH = orig_cache

    def test_used_and_remaining_percent_consistency_across_providers(self):
        now = 1796117000.0
        aos = {"claude_5h_tok": 1000, "claude_5h_usd": 0.0, "claude_24h_tok": 2000, "claude_24h_usd": 0.0, "go_5h": 1.4, "go_7d": 3.5, "go_30d": 14.0}
        # Claude
        cl = collect.collect_claude(
            now, aos, {}, cfg={"claude_oauth": False},
            official_override={"at": now, "plan_name": "Claude Ultra", "five_used": 12.5, "five_resets": now + 3600, "week_used": 19.0, "week_resets": now + 86400 * 3, "extra_weeks": [{"name": "Fable", "used": 1.0, "resets": now + 86400 * 3}]},
            skip_probe=True,
        )
        # Codex
        cx = collect.collect_codex(
            now, {}, cfg={},
            official_override={"at": now, "rl": {"primary": {"used_percent": 2.0, "window_minutes": 10080, "resets_at": now + 86400 * 5}, "secondary": None, "credits": {"has_credits": True, "unlimited": False, "balance": "9000"}, "plan_type": "prolite"}},
        )
        # Gemini
        gm = collect.collect_gemini(
            now, {}, cache={"gemini_tx_snap": {"at": now, "off_5h_start": int(now - 3600), "t5": 0, "t7": 0, "u5": 0.0, "u7": 0.0, "latest_ev_ts": 0.0}},
            official_override={"at": now, "plan_name": "Google AI Ultra", "gemini_5h_rem": 89.3, "gemini_5h_resets_at": now + 3600 * 4, "gemini_week_rem": 25.47, "gemini_week_resets_at": now + 86400 * 4, "cg_week_rem": 97.16, "cg_week_resets_at": now + 86400 * 6, "cg_5h_rem": 97.44, "cg_5h_resets_at": now + 3600 * 3, "extra_groups": [{"name": "Claude・GPT", "week_rem": 97.16, "week_resets_at": now + 86400 * 6, "five_rem": 97.44, "five_resets_at": now + 3600 * 3}]},
        )
        # OpenCode
        oc = collect.collect_opencode(now, aos, {"opencode_plan": "go"}, cache={})
        # Cursor
        cur = collect.collect_cursor(now, {}, cfg={}, api_override={"at": now, "plan": "pro", "raw": {"gpt-4": {"numRequests": 100, "maxRequestUsage": 500}, "startOfMonth": "2026-11-15T00:00:00Z"}})
        # Copilot
        cop = collect.collect_copilot(now, {}, cfg={}, api_override={"at": now, "raw": {"copilot_plan": "pro", "quota_snapshots": {"premium_interactions": {"percent_remaining": 62.4, "remaining": 187, "entitlement": 300}}}})

        for item in (cl, cx, gm, oc, cur, cop):
            for v in item["views"]:
                if v["percent"] is not None:
                    self.assertIsNotNone(v.get("used_percent"), msg=f"{item['id']}:{v['key']} missing used_percent")
                    self.assertIsNotNone(v.get("remaining_percent"), msg=f"{item['id']}:{v['key']} missing remaining_percent")
                    self.assertAlmostEqual(v["used_percent"] + v["remaining_percent"], 100.0, places=1)
                    self.assertEqual(v["percent"], int(round(v["remaining_percent"])))

        # OpenCode 消費%: 5h = 1.4/7 = 20%, week = 3.5/17.5 = 20%, month = 14/35 = 40%
        oc_5h = next(v for v in oc["views"] if v["key"] == "5h")
        oc_m = next(v for v in oc["views"] if v["key"] == "month")
        self.assertEqual(oc_5h["used_percent"], 20.0)
        self.assertEqual(oc_5h["percent"], 80)
        self.assertEqual(oc_m["used_percent"], 40.0)
        self.assertEqual(oc_m["percent"], 60)

    def test_codex_timestamp_delta_5h_vs_24h_accuracy(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).timestamp()
        dt_now = datetime.fromtimestamp(now, tz=collect.JST)
        day_dir = os.path.join(collect.HOME, ".codex", "sessions", dt_now.strftime("%Y"), dt_now.strftime("%m"), dt_now.strftime("%d"))
        os.makedirs(day_dir, exist_ok=True)
        fp = os.path.join(day_dir, "rollout-test.jsonl")
        t_10h_ago = datetime.fromtimestamp(now - 10 * 3600, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        t_1h_ago = datetime.fromtimestamp(now - 1 * 3600, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"timestamp": t_10h_ago, "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 50000}}}}) + "\n")
            f.write(json.dumps({"timestamp": t_1h_ago, "payload": {"type": "token_count", "info": {"total_token_usage": {"total_tokens": 62000}}}}) + "\n")
        os.utime(fp, (now - 3600, now - 3600))
        res = collect.collect_codex(
            now, {}, cfg={},
            official_override={"at": now, "rl": {"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": now + 86400}, "secondary": None, "credits": {}, "plan_type": "prolite"}},
        )
        v5 = next(v for v in res["views"] if v["key"] == "5h")
        vw = next(v for v in res["views"] if v["key"] == "week")
        # 10時間前の 50K は 5h に入らず、1時間前の増分 12K だけが 5h に入り、24h は 62K になること
        self.assertIn("12K", v5["tip2"])
        self.assertIn("62K", vw["tip2"])

    def test_opencode_db_filters_non_opencode_providers(self):
        import sqlite3
        now = 1796117000.0
        db_dir = os.path.join(collect.HOME, ".local", "share", "opencode")
        os.makedirs(db_dir, exist_ok=True)
        dbp = os.path.join(db_dir, "opencode.db")
        con = sqlite3.connect(dbp)
        con.execute("CREATE TABLE message (time_created INTEGER, data TEXT)")
        tc_ms = int((now - 3600) * 1000)
        con.execute("INSERT INTO message VALUES (?, ?)", (tc_ms, json.dumps({"providerID": "opencode-go", "cost": 2.5})))
        con.execute("INSERT INTO message VALUES (?, ?)", (tc_ms, json.dumps({"providerID": "anthropic", "cost": 99.0})))
        con.commit()
        con.close()
        u5, u7, u30 = collect.collect_opencode_db(now, cache={})
        self.assertAlmostEqual(u5, 2.5, places=4)
        self.assertAlmostEqual(u7, 2.5, places=4)
        self.assertAlmostEqual(u30, 2.5, places=4)

    def test_aos_usage_excludes_non_claude_models_with_estimated_usd(self):
        with tempfile.TemporaryDirectory() as td:
            now = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc).timestamp()
            cur_path = os.path.join(td, "claude-usage.jsonl")
            with open(cur_path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"at": "2026-12-01T08:30:00Z", "model": "claude-opus-5-5", "tokens": {"input": 1000, "output": 500}, "estimated_usd": 1.25}) + "\n")
                f.write(json.dumps({"at": "2026-12-01T08:35:00Z", "model": "gemini-4-neon", "tokens": {"input": 999999, "output": 999999}, "estimated_usd": 50.0}) + "\n")
                f.write(json.dumps({"at": "2026-12-01T08:40:00Z", "model": "deepseek-v4", "tokens": {"input": 888888, "output": 0}, "estimated_usd": 20.0}) + "\n")
            res = collect.collect_aos_usage(now, cache={}, usage_path=cur_path)
            self.assertEqual(res["claude_5h_tok"], 1500)
            self.assertAlmostEqual(res["claude_5h_usd"], 1.25, places=4)

    def test_claude_projects_keeps_max_tokens_for_duplicate_request_id(self):
        now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc).timestamp()
        pdir = os.path.join(collect.HOME, ".claude", "projects", "projA")
        os.makedirs(pdir, exist_ok=True)
        fp = os.path.join(pdir, "s1.jsonl")
        ts = datetime.fromtimestamp(now - 600, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(json.dumps({"timestamp": ts, "requestId": "req_1", "message": {"usage": {"input_tokens": 100, "output_tokens": 1}}}) + "\n")
            f.write(json.dumps({"timestamp": ts, "requestId": "req_1", "message": {"usage": {"input_tokens": 100, "output_tokens": 500}}}) + "\n")
        os.utime(fp, (now - 600, now - 600))
        t5, t24 = collect.collect_claude_projects(now, {}, force=True)
        self.assertEqual(t5, 600)
        self.assertEqual(t24, 600)


if __name__ == "__main__":
    unittest.main()
