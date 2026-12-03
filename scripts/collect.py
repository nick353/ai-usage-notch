#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""各AIサブスク（Claude / Codex / Gemini / OpenCode）の残り%と消費量を時間軸ごとに高速集計して JSON で返す。
ふだんはこの Mac の中の記録だけを読む。Claude の週・5時間の枠だけは、ほかに記録が無いとき、
Claude Code のログイン情報で Anthropic の使用量の窓口に聞く（config.json の claude_oauth: false で止められる）。
ログイン情報は Anthropic にだけ渡し、保存も表示もしない。"""

import json
import os
import sys
import time

# Fast-path for --statusline before importing heavy stdlib modules (urllib/ssl/sqlite3/etc.)
if __name__ == "__main__" and "--statusline" in sys.argv and "--fresh" not in sys.argv and "--refresh-plan" not in sys.argv:
    _home = os.path.expanduser("~")
    _lp = os.path.join(_home, ".cache", "ai-usage-notch", "last-payload.json")
    try:
        with open(_lp, encoding="utf-8") as _f:
            _payload = json.load(_f)
        if isinstance(_payload, dict) and isinstance(_payload.get("items"), list):
            _slot = None
            for _i, _a in enumerate(sys.argv[1:]):
                if _a == "--slot" and _i + 2 < len(sys.argv):
                    _slot = sys.argv[_i + 2]
                elif _a.startswith("--slot="):
                    _slot = _a.split("=", 1)[1]
            _target = _slot or _payload.get("recommended_slot") or "week"
            _parts = []
            for _it in _payload.get("items") or []:
                if not _it.get("present"):
                    continue
                _views = _it.get("views") or []
                _chosen = next((_v for _v in _views if (_v.get("slot") or _v.get("key")) == _target), None)
                if _chosen is None and _views:
                    _chosen = _views[0]
                if not _chosen:
                    continue
                _val = _chosen.get("center") or "--"
                if _val in ("--", "—") and _chosen.get("percent") is None:
                    continue
                _pulse = "● " if _it.get("active") else ""
                _parts.append(f"{_pulse}{_it.get('label', _it.get('id'))} {_val}")
            _age = time.time() - float(_payload.get("updated_at") or 0)
            if _age >= 120 and "--no-bg" not in sys.argv:
                import subprocess as _sp
                _sp.Popen(
                    [sys.executable, os.path.abspath(__file__), "--bg-refresh"],
                    stdin=_sp.DEVNULL,
                    stdout=_sp.DEVNULL,
                    stderr=_sp.DEVNULL,
                    start_new_session=True,
                )
            sys.stdout.write((" · ".join(_parts) if _parts else "AI Usage: --") + "\n")
            sys.exit(0)
    except Exception:
        pass

from concurrent.futures import ThreadPoolExecutor
import base64
import calendar
import glob
import hashlib
import re
import select
import shutil
import signal
import sqlite3
import struct
import subprocess
try:
    import fcntl
except Exception:
    fcntl = None
try:
    import pty
except Exception:
    pty = None
try:
    import termios
except Exception:
    termios = None
try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~")
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_PATH = os.path.join(HOME, ".cache", "ai-usage-notch", "file-cache.json")
JST = None  # 時刻はこの Mac の地域の時刻で出す


def _detect_lang():
    if "--lang" in sys.argv:
        i = sys.argv.index("--lang")
        if i + 1 < len(sys.argv):
            return "ja" if sys.argv[i + 1].startswith("ja") else "en"
    v = os.environ.get("AIUSAGE_LANG")
    if v:
        return "ja" if v.startswith("ja") else "en"
    if "--statusline" in sys.argv and "--fresh" not in sys.argv and "--refresh-plan" not in sys.argv:
        return "ja" if (os.environ.get("LANG") or "").lower().startswith("ja") else "en"
    try:
        out = subprocess.run(["/usr/bin/defaults", "read", "-g", "AppleLanguages"],
                             capture_output=True, text=True, timeout=3).stdout
        langs = [x.strip(' ",()') for x in out.splitlines()]
        langs = [x for x in langs if x]
        return "ja" if langs and langs[0].startswith("ja") else "en"
    except Exception:
        return "en"


LANG = _detect_lang()


def T(ja, en):
    return ja if LANG == "ja" else en


CLICK = T("｜押すと全AI一斉切替", " | click to switch all")
SEP = T("・", " · ")


def usd_note(v):
    return T(f"・目安 ${v:.1f}", f" · ~${v:.1f}") if v and v > 0 else ""


def load_config():
    candidates = [
        os.environ.get("AIUSAGE_CONFIG_PATH"),
        os.path.join(HOME, ".config", "ai-usage-notch", "config.json"),
        os.path.join(BASE, "config.json"),
    ]
    for p in candidates:
        if not p or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                c = json.load(f)
                if isinstance(c, dict):
                    return c
        except Exception:
            continue
    return {}


def _external_usage_dir():
    return os.environ.get("AIUSAGE_EXTERNAL_DIR") or os.path.join(HOME, ".config", "aos")


CACHE_LOCK_PATH = os.path.join(HOME, ".cache", "ai-usage-notch", "file-cache.lock")


def _acquire_cache_lock():
    """file-cache.json への同時読み書き競合を防ぐ軽量ロック（失敗時はロックなしで続行）。"""
    if fcntl is None:
        return None
    try:
        os.makedirs(os.path.dirname(CACHE_LOCK_PATH), exist_ok=True)
        lf = open(CACHE_LOCK_PATH, "a+")
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return lf
    except BlockingIOError:
        try:
            # 他の実行が終わるのを最大3秒だけ待つ
            deadline = time.time() + 3.0
            while time.time() < deadline:
                time.sleep(0.05)
                try:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return lf
                except BlockingIOError:
                    continue
            lf.close()
        except Exception:
            pass
        return None
    except Exception:
        return None


def _release_cache_lock(lf):
    if lf is None:
        return
    try:
        if fcntl is not None:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        lf.close()
    except Exception:
        pass


def load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            raw = f.read()
            d = json.loads(raw)
            if isinstance(d, dict):
                d["_prev_raw_len"] = len(raw)
                return d
    except Exception:
        pass
    return {}


def _mark_cache_deleted(cache, key):
    """save_cache_locked 時のディスク側マージでも確実に消すため削除キーを記録する。"""
    if not isinstance(cache, dict):
        return
    cache.pop(key, None)
    dels = cache.get("_deleted_keys")
    if not isinstance(dels, list):
        dels = []
        cache["_deleted_keys"] = dels
    if key not in dels:
        dels.append(key)


def save_cache(cache):
    try:
        # 旧バージョンの巨大キャッシュを掃除
        for old_k in ("gemini_tx_v1", "gemini_tx_v2", "codex", "codex_v2", "codex_v3", "aos_usage_v1", "aos_usage_v2", "aos_usage_v3", "opencode_db_v1"):
            cache.pop(old_k, None)
        prev_len = cache.pop("_prev_raw_len", None)
        cache.pop("_deleted_keys", None)
        body = json.dumps(cache, separators=(",", ":"))
        if prev_len == len(body) and os.path.isfile(CACHE_PATH):
            try:
                with open(CACHE_PATH, encoding="utf-8") as f:
                    if f.read() == body:
                        return
            except Exception:
                pass
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        tmp = f"{CACHE_PATH}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(tmp, CACHE_PATH)
    except Exception:
        pass


def save_cache_locked(cache, deleted_keys=None):
    """短時間ロック下で最新キャッシュとマージ保存し、並列実行による巻き戻りを防ぐ。"""
    lf = _acquire_cache_lock()
    try:
        disk = load_cache()
        disk.pop("_prev_raw_len", None)
        disk.pop("_deleted_keys", None)
        merged = dict(disk)
        dels = set(deleted_keys or ())
        if isinstance(cache.get("_deleted_keys"), list):
            dels.update(k for k in cache["_deleted_keys"] if isinstance(k, str))
        for k in dels:
            if k not in cache:
                merged.pop(k, None)
        for k, v in cache.items():
            if k in ("_prev_raw_len", "_deleted_keys"):
                continue
            merged[k] = v
        if "_prev_raw_len" in cache:
            merged["_prev_raw_len"] = cache["_prev_raw_len"]
        save_cache(merged)
    finally:
        _release_cache_lock(lf)


def _set_pty_winsize(fd, rows, cols):
    """PTY に端末サイズを通知し、TUI が縦横幅を正しく認識できるようにする。"""
    if fcntl is None or termios is None:
        return
    try:
        winsize = struct.pack("HHHH", int(rows), int(cols), 0, 0)
        fcntl.ioctl(fd, termios.TIOCSWINSZ, winsize)
    except Exception:
        pass


def fmt_tokens(n):
    n = int(n or 0)
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.1f}B"
    if n >= 10_000_000:
        return f"{n / 1_000_000:.0f}M"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.0f}K"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def fmt_short_num(n):
    n = float(n or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.0f}K"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return f"{n:.0f}"


def fmt_jst(ts):
    if not ts:
        return ""
    try:
        dt = datetime.fromtimestamp(ts)
        return dt.strftime("%-m/%-d %H:%M")
    except Exception:
        return ""


STALE_SEC = 6 * 3600


def stale_info(ts, now):
    """記録時刻が6時間以上前なら (True, '約○時間前') を返す。"""
    if not ts or not isinstance(ts, (int, float)):
        return False, ""
    age = now - float(ts)
    if age < STALE_SEC:
        return False, ""
    if age >= 86400:
        days = int(age // 86400)
        return True, T(f"約{days}日前", f"~{days}d ago")
    hrs = int(age // 3600)
    return True, T(f"約{hrs}時間前", f"~{hrs}h ago")


def with_stale_sub(sub, is_stale):
    if not is_stale:
        return sub
    return T(f"{sub}・古", f"{sub}·old")


def parse_iso(s):
    if not s or not isinstance(s, str):
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def rem_status(rem_pct):
    """残り%に応じた色判定（バッテリー残量と同じ直感）"""
    if rem_pct is None:
        return "info"
    if rem_pct <= 20:
        return "danger"
    if rem_pct <= 40:
        return "warn"
    return "ok"


def _pct_pair(*, used=None, remaining=None):
    """消費%・残り%を 0.0〜100.0（小数1桁）と表示用整数残り%へ一貫計算する。
    常に used_percent + remaining_percent == 100.0 を満たす。"""
    if used is not None:
        u = round(max(0.0, min(100.0, float(used))), 1)
        r = round(max(0.0, min(100.0, 100.0 - u)), 1)
    elif remaining is not None:
        r = round(max(0.0, min(100.0, float(remaining))), 1)
        u = round(max(0.0, min(100.0, 100.0 - r)), 1)
    else:
        return None, None, None
    return int(round(r)), u, r


def _fmt_pct(v):
    """パーセント表示を整形する（整数ぴったりなら '19%'、端数があれば '7.4%'）。"""
    if v is None:
        return "--"
    vf = round(float(v), 1)
    if abs(vf - round(vf)) < 0.05:
        return f"{int(round(vf))}%"
    return f"{vf:.1f}%"


def _used_note(used_pct):
    """ツールチップ用の消費%表記を返す。"""
    if used_pct is None:
        return ""
    s = _fmt_pct(used_pct)
    return T(f"消費 {s}", f"{s} used")


def read_tail_lines(path, max_bytes):
    if not os.path.isfile(path):
        return []
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as f:
            if sz > max_bytes:
                f.seek(sz - max_bytes)
                f.readline()
            data = f.read().decode("utf-8", errors="ignore")
        return data.splitlines()
    except Exception:
        return []


def _aos_usage_paths(usage_path, now):
    """現行 claude-usage.jsonl と、直近35日以内の無損失アーカイブ（recent / staged）を返す。"""
    paths = []
    d = os.path.dirname(usage_path)
    stem = os.path.splitext(os.path.basename(usage_path))[0]
    arch_dir = os.path.join(d, "archive")
    cutoff_mtime = now - 40 * 86400
    if os.path.isdir(arch_dir):
        for pat in (f"{stem}-recent-*.jsonl", f"{stem}-staged-*.jsonl"):
            for fp in sorted(glob.glob(os.path.join(arch_dir, pat))):
                try:
                    if os.stat(fp).st_mtime >= cutoff_mtime:
                        paths.append(fp)
                except Exception:
                    continue
    if os.path.isfile(usage_path):
        paths.append(usage_path)
    return paths


def collect_aos_usage(now, cache=None, usage_path=None):
    """Read optional local external usage log (~/.config/aos/claude-usage.jsonl if present)
    and aggregate 5h/24h/7d/30d totals with per-file incremental caching."""
    p = usage_path or os.path.join(_external_usage_dir(), "claude-usage.jsonl")
    empty = {
        "claude_5h_tok": 0, "claude_5h_usd": 0.0,
        "claude_24h_tok": 0, "claude_24h_usd": 0.0,
        "claude_7d_tok": 0, "claude_7d_usd": 0.0,
        "claude_30d_tok": 0, "claude_30d_usd": 0.0,
        "claude_hours": {},
        "go_5h": 0.0, "go_7d": 0.0, "go_30d": 0.0, "go_unknown_7d": 0,
    }
    target_paths = _aos_usage_paths(p, now)
    if not target_paths:
        return empty

    cutoff_30d = now - 30 * 86400
    cutoff_7d = now - 7 * 86400
    cutoff_24h = now - 86400
    cutoff_5h = now - 5 * 3600
    cutoff_hour_30d = int(cutoff_30d // 3600) * 3600

    c_all = cache.get("aos_usage_v4") if isinstance(cache, dict) else None
    files_cache = dict(c_all.get("files") or {}) if isinstance(c_all, dict) else {}
    go_keywords = ("go_allowance_usd", "grok-", "glm-", "kimi-", "qwen", "minimax", "deepseek")
    non_claude_prefixes = ("gpt-", "o1", "o3", "o4", "codex", "gemini", "grok", "deepseek", "glm", "kimi", "qwen", "minimax")

    active_paths = set()
    all_go_rows = []
    all_go_unk_rows = []
    all_cl_recent = []
    all_cl_hours = {}

    for fp in target_paths:
        try:
            st = os.stat(fp)
        except Exception:
            continue
        active_paths.add(fp)
        fc = files_cache.get(fp)
        if isinstance(fc, dict) and fc.get("ino") == st.st_ino and isinstance(fc.get("offset"), int) and 0 <= fc["offset"] <= st.st_size:
            offset = fc["offset"]
            go_rows = [r for r in (fc.get("go_rows") or []) if r[0] >= cutoff_30d]
            go_unk_rows = [t for t in (fc.get("go_unk_rows") or []) if t >= cutoff_7d]
            cl_recent = [r for r in (fc.get("cl_recent") or []) if r[0] >= cutoff_24h]
            cl_hours = {k: list(v) for k, v in (fc.get("cl_hours") or {}).items() if int(k) >= cutoff_hour_30d}
            seen_order = list(fc.get("seen_ids") or [])
            seen = set(seen_order)
        else:
            offset = 0
            go_rows = []
            go_unk_rows = []
            cl_recent = []
            cl_hours = {}
            seen_order = []
            seen = set()

        new_offset = offset
        if st.st_size > offset:
            try:
                with open(fp, "rb") as f:
                    f.seek(offset)
                    raw = f.read()
                last_nl = raw.rfind(b"\n")
                if last_nl >= 0:
                    chunk = raw[:last_nl + 1]
                    new_offset = offset + len(chunk)
                    for line in chunk.decode("utf-8", errors="ignore").splitlines():
                        if not line:
                            continue
                        has_go = any(k in line for k in go_keywords)
                        has_cl = ("claude" in line.lower()) or ("estimated_usd" in line)
                        if not has_go and not has_cl:
                            continue
                        try:
                            r = json.loads(line)
                        except Exception:
                            continue
                        if not isinstance(r, dict):
                            continue
                        rid = r.get("id")
                        if rid:
                            if rid in seen:
                                continue
                            seen.add(rid)
                            seen_order.append(rid)
                        at = parse_iso(r.get("at"))
                        if at is None:
                            continue
                        age = now - at
                        if age < -300 or age > 30 * 86400:
                            continue

                        go_a = r.get("go_allowance_usd")
                        if go_a is not None:
                            try:
                                val = float(go_a)
                                if val >= 0:
                                    go_rows.append([int(at), val])
                            except Exception:
                                pass
                        elif has_go and at >= cutoff_7d:
                            model = str(r.get("model") or "")
                            if any(k in model for k in ("grok-", "glm-", "kimi-", "qwen", "minimax", "deepseek")):
                                if r.get("ok") or r.get("tokens"):
                                    go_unk_rows.append(int(at))

                        if has_cl:
                            model = str(r.get("model") or "")
                            ml = model.strip().lower()
                            actual = r.get("actualModels") or []
                            is_other = bool(ml) and any(ml.startswith(px) for px in non_claude_prefixes)
                            is_claude = (
                                "claude" in ml
                                or any("claude" in str(m).lower() for m in actual)
                                or (r.get("estimated_usd") is not None and not is_other)
                            )
                            if is_claude:
                                t = r.get("tokens")
                                tok = 0
                                if isinstance(t, dict):
                                    tok = (
                                        int(t.get("input") or 0)
                                        + int(t.get("cache_read") or 0)
                                        + int(t.get("cache_write") or 0)
                                        + int(t.get("output") or 0)
                                    )
                                usd = r.get("estimated_usd")
                                usd_val = float(usd) if isinstance(usd, (int, float)) and usd >= 0 else 0.0
                                if tok > 0 or usd_val > 0:
                                    hk = str(int(at // 3600) * 3600)
                                    cur = cl_hours.get(hk)
                                    if cur is None:
                                        cl_hours[hk] = [tok, round(usd_val, 6)]
                                    else:
                                        cur[0] += tok
                                        cur[1] = round(cur[1] + usd_val, 6)
                                    if at >= cutoff_24h:
                                        cl_recent.append([int(at), tok, usd_val])
            except Exception:
                pass

        files_cache[fp] = {
            "ino": st.st_ino,
            "offset": new_offset,
            "go_rows": go_rows,
            "go_unk_rows": go_unk_rows,
            "cl_recent": cl_recent,
            "cl_hours": cl_hours,
            "seen_ids": seen_order[-4000:],
        }

        all_go_rows.extend(go_rows)
        all_go_unk_rows.extend(go_unk_rows)
        all_cl_recent.extend(cl_recent)
        for hk, (tok, usd_val) in cl_hours.items():
            cur = all_cl_hours.get(hk)
            if cur is None:
                all_cl_hours[hk] = [tok, round(usd_val, 6)]
            else:
                cur[0] += tok
                cur[1] = round(cur[1] + usd_val, 6)

    for k in list(files_cache.keys()):
        if k not in active_paths:
            del files_cache[k]

    if isinstance(cache, dict):
        cache["aos_usage_v4"] = {"files": files_cache}
        _mark_cache_deleted(cache, "aos_usage_v1")
        _mark_cache_deleted(cache, "aos_usage_v2")
        _mark_cache_deleted(cache, "aos_usage_v3")

    claude_5h_tok = 0
    claude_5h_usd = 0.0
    claude_24h_tok = 0
    claude_24h_usd = 0.0
    for ts, tok, usd_val in all_cl_recent:
        if ts >= cutoff_24h:
            claude_24h_tok += tok
            claude_24h_usd += usd_val
            if ts >= cutoff_5h:
                claude_5h_tok += tok
                claude_5h_usd += usd_val

    claude_7d_tok = 0
    claude_7d_usd = 0.0
    claude_30d_tok = 0
    claude_30d_usd = 0.0
    for hk, (tok, usd_val) in all_cl_hours.items():
        hts = int(hk)
        if hts >= cutoff_hour_30d:
            claude_30d_tok += tok
            claude_30d_usd += usd_val
            if hts >= cutoff_7d - 3600:
                claude_7d_tok += tok
                claude_7d_usd += usd_val

    go_5h = go_7d = go_30d = 0.0
    for ts, val in all_go_rows:
        if ts >= cutoff_30d:
            go_30d += val
            if ts >= cutoff_7d:
                go_7d += val
            if ts >= cutoff_5h:
                go_5h += val
    go_unknown_7d = sum(1 for ts in all_go_unk_rows if ts >= cutoff_7d)

    return {
        "claude_5h_tok": claude_5h_tok,
        "claude_5h_usd": claude_5h_usd,
        "claude_24h_tok": claude_24h_tok,
        "claude_24h_usd": claude_24h_usd,
        "claude_7d_tok": claude_7d_tok,
        "claude_7d_usd": claude_7d_usd,
        "claude_30d_tok": claude_30d_tok,
        "claude_30d_usd": claude_30d_usd,
        "claude_hours": all_cl_hours,
        "go_5h": go_5h,
        "go_7d": go_7d,
        "go_30d": go_30d,
        "go_unknown_7d": go_unknown_7d,
    }


def collect_claude_projects(now, cache, force=False):
    """~/.claude/projects 配下で24時間以内に更新された会話ログから 5h / 24h トークンを集計する。"""
    base = os.path.join(HOME, ".claude", "projects")
    if not os.path.isdir(base):
        return 0, 0
    snap = cache.get("claude_proj_snap")
    if not force and isinstance(snap, dict) and snap.get("at") and (now - float(snap["at"])) < 90:
        return int(snap.get("t5") or 0), int(snap.get("t24") or 0)
    cutoff_24h = now - 86400
    cutoff_5h = now - 5 * 3600
    proj_cache = cache.setdefault("claude_proj", {})
    tot_5h = 0
    tot_24h = 0
    active_keys = set()

    for root, dirs, files in os.walk(base):
        # 24時間以上更新されていないプロジェクトフォルダの深い探索を抑える
        if root == base:
            kept = []
            for d in dirs:
                dp = os.path.join(root, d)
                try:
                    if os.stat(dp).st_mtime >= cutoff_24h - 3600:
                        kept.append(d)
                except Exception:
                    kept.append(d)
            dirs[:] = kept
        for fn in files:
            if not fn.endswith(".jsonl"):
                continue
            fp = os.path.join(root, fn)
            try:
                st = os.stat(fp)
            except Exception:
                continue
            if st.st_mtime < cutoff_24h:
                continue
            active_keys.add(fp)
            sig = f"{int(st.st_mtime)}:{st.st_size}"
            ent = proj_cache.get(fp)
            if isinstance(ent, dict) and ent.get("sig") == sig:
                for ts_val, tok_val in ent.get("rows", []):
                    if ts_val >= cutoff_24h:
                        tot_24h += tok_val
                    if ts_val >= cutoff_5h:
                        tot_5h += tok_val
                continue

            rows = []
            req_best = {}
            no_req_rows = []
            try:
                with open(fp, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if '"usage"' not in line:
                            continue
                        try:
                            d = json.loads(line)
                        except Exception:
                            continue
                        ts = parse_iso(d.get("timestamp"))
                        if ts is None or ts < cutoff_24h:
                            continue
                        msg = d.get("message")
                        u = msg.get("usage") if isinstance(msg, dict) else None
                        if isinstance(u, dict):
                            tok = (
                                int(u.get("input_tokens") or 0)
                                + int(u.get("cache_read_input_tokens") or 0)
                                + int(u.get("cache_creation_input_tokens") or 0)
                                + int(u.get("output_tokens") or 0)
                            )
                            if tok > 0:
                                req_id = d.get("requestId")
                                if req_id:
                                    # 同一 requestId のストリーミング途中行と確定行がある場合は最大値（確定値）を採用
                                    prev = req_best.get(req_id)
                                    if prev is None or tok >= prev[1]:
                                        req_best[req_id] = [int(ts), tok]
                                else:
                                    no_req_rows.append([int(ts), tok])
            except Exception:
                pass
            rows = list(req_best.values()) + no_req_rows
            for ts_val, tok_val in rows:
                tot_24h += tok_val
                if ts_val >= cutoff_5h:
                    tot_5h += tok_val
            proj_cache[fp] = {"sig": sig, "rows": rows}

    for k in list(proj_cache.keys()):
        if k not in active_keys:
            del proj_cache[k]
    cache["claude_proj_snap"] = {"at": now, "t5": tot_5h, "t24": tot_24h}
    return tot_5h, tot_24h


def _claude_token(now):
    """Claude Code のログイン情報から使える鍵を1つ返す（無い・期限切れなら None）。保存も表示もしない。"""
    tok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if tok:
        return tok.strip()
    raw = ""
    fp = os.path.join(HOME, ".claude", ".credentials.json")
    if os.path.isfile(fp):
        try:
            with open(fp, encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            raw = ""
    if not raw and sys.platform == "darwin":
        try:
            # 初回だけ macOS が「キーチェーンへのアクセスを許可しますか？」と聞く（「常に許可」で次から出ない）
            raw = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
                capture_output=True, text=True, timeout=20).stdout.strip()
        except Exception:
            raw = ""
    if not raw:
        return None
    try:
        o = (json.loads(raw) or {}).get("claudeAiOauth") or {}
        exp = o.get("expiresAt")
        if isinstance(exp, (int, float)) and exp / 1000.0 < now:
            return None  # 期限切れ。Claude Code を次に使ったときに自動で新しくなる
        return o.get("accessToken") or None
    except Exception:
        return None


def _allowed_oauth_url():
    """OAuth トークンの送信先を公式 API またはローカルテスト用ループバックのみに制限する。"""
    default_url = "https://api.anthropic.com/api/oauth/usage"
    raw = (os.environ.get("AIUSAGE_OAUTH_URL") or "").strip()
    if not raw:
        return default_url
    try:
        p = urllib.parse.urlparse(raw)
        host = (p.hostname or "").lower()
        if p.scheme == "https" and host == "api.anthropic.com":
            return raw
        if p.scheme in ("http", "https") and host in ("127.0.0.1", "localhost", "::1"):
            return raw
    except Exception:
        pass
    return default_url


def collect_claude_oauth(now, cache, cfg):
    """Anthropic の使用量の窓口から Claude の5時間・週の枠（使った%）を聞く。5分に1回まで。"""
    if cfg.get("claude_oauth") is False:
        return None
    c = cache.get("claude_oauth") or {}
    interval = max(120, int(cfg.get("claude_oauth_interval_sec") or 300))
    if c.get("at") and now - c["at"] < interval:
        data = c.get("data")
        return {**data, "at": c["at"]} if isinstance(data, dict) else data
    if c.get("retry_after") and now < c["retry_after"]:
        data = c.get("data")
        return {**data, "at": c.get("at")} if isinstance(data, dict) else data
    token = _claude_token(now)
    if not token:
        cache["claude_oauth"] = {**c, "retry_after": now + 1800}
        data = c.get("data")
        return {**data, "at": c.get("at")} if isinstance(data, dict) else data
    req = urllib.request.Request(
        _allowed_oauth_url(),
        headers={
            "Authorization": f"Bearer {token}",
            "anthropic-beta": "oauth-2025-04-20",
            "Accept": "application/json",
            "User-Agent": "claude-cli/2.1.0 (external, cli)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            body = json.loads(r.read().decode("utf-8"))
    except Exception:
        cache["claude_oauth"] = {**c, "retry_after": now + 600}
        data = c.get("data")
        return {**data, "at": c.get("at")} if isinstance(data, dict) else data

    def win(key):
        w = body.get(key)
        if not isinstance(w, dict) or not isinstance(w.get("utilization"), (int, float)):
            return None
        return {"used": max(0.0, min(100.0, float(w["utilization"]))), "resets": parse_iso(w.get("resets_at"))}

    data = {"five": win("five_hour"), "week": win("seven_day"), "at": now}
    cache["claude_oauth"] = {"at": now, "data": data}
    return data


def _render_vt100(raw_text, rows=45, cols=120):
    """PTY 出力のカーソル制御を簡易エミュレートし、最終画面のテキスト行リストを返す。"""
    grid = [[" "] * cols for _ in range(rows)]
    r_cur = 0
    c_cur = 0
    i = 0
    n = len(raw_text)
    while i < n:
        ch = raw_text[i]
        if ch == "\x1b" and i + 1 < n and raw_text[i + 1] == "[":
            j = i + 2
            while j < n and raw_text[j] in "0123456789;?":
                j += 1
            cmd = raw_text[j] if j < n else ""
            params = raw_text[i + 2:j].lstrip("?")
            nums = [int(x) for x in params.split(";") if x.isdigit()]
            if cmd in ("H", "f"):
                r_cur = max(0, min(rows - 1, (nums[0] if len(nums) >= 1 else 1) - 1))
                c_cur = max(0, min(cols - 1, (nums[1] if len(nums) >= 2 else 1) - 1))
            elif cmd == "A":
                r_cur = max(0, r_cur - (nums[0] if nums else 1))
            elif cmd == "B":
                r_cur = min(rows - 1, r_cur + (nums[0] if nums else 1))
            elif cmd == "C":
                c_cur = min(cols - 1, c_cur + (nums[0] if nums else 1))
            elif cmd == "D":
                c_cur = max(0, c_cur - (nums[0] if nums else 1))
            elif cmd == "G":
                c_cur = max(0, min(cols - 1, (nums[0] if nums else 1) - 1))
            elif cmd == "J":
                mode = nums[0] if nums else 0
                if mode == 2:
                    grid = [[" "] * cols for _ in range(rows)]
                elif mode == 0:
                    for cc in range(c_cur, cols):
                        grid[r_cur][cc] = " "
                    for rr in range(r_cur + 1, rows):
                        grid[rr] = [" "] * cols
            elif cmd == "K":
                mode = nums[0] if nums else 0
                if mode == 0:
                    for cc in range(c_cur, cols):
                        grid[r_cur][cc] = " "
                elif mode == 2:
                    grid[r_cur] = [" "] * cols
            i = j + 1
        elif ch == "\x1b" and i + 1 < n and raw_text[i + 1] == "]":
            bel = raw_text.find("\x07", i + 2)
            i = bel + 1 if bel >= 0 else i + 2
        elif ch == "\x1b":
            i += 2
        elif ch == "\r":
            c_cur = 0
            i += 1
        elif ch == "\n":
            r_cur = min(rows - 1, r_cur + 1)
            i += 1
        elif ord(ch) >= 32:
            if 0 <= r_cur < rows and 0 <= c_cur < cols:
                grid[r_cur][c_cur] = ch
                c_cur += 1
            i += 1
        else:
            i += 1
    return ["".join(row).rstrip() for row in grid]


def _find_claude_bin():
    for cand in (
        os.environ.get("AIUSAGE_CLAUDE_BIN"),
        os.environ.get("AOS_CLAUDE_BIN"),
        os.path.join(HOME, ".local", "bin", "claude"),
        "/usr/local/bin/claude",
        "/opt/homebrew/bin/claude",
        shutil.which("claude"),
    ):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _find_claude_trusted_cwd():
    """Claude Code が既に信頼済みのフォルダを1つ選ぶ（macOS の TCC 対象フォルダは避ける）。"""
    tcc_avoid = tuple(os.path.join(HOME, d) for d in ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music"))
    cj = os.path.join(HOME, ".claude.json")
    candidates = []
    try:
        with open(cj, encoding="utf-8") as f:
            d = json.load(f)
        projs = d.get("projects")
        if isinstance(projs, dict):
            for p, info in projs.items():
                if not isinstance(info, dict) or not info.get("hasTrustDialogAccepted") or not os.path.isdir(p):
                    continue
                if any(p == t or p.startswith(t + os.sep) for t in tcc_avoid):
                    continue
                candidates.append(p)
    except Exception:
        pass
    if BASE in candidates:
        return BASE
    for p in candidates:
        if p.startswith(os.path.join(HOME, "Projects") + os.sep):
            return p
    if candidates:
        return candidates[0]
    return BASE


_MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _parse_claude_reset_str(s, now):
    """'Resets Nov 29 at 10:59pm (Asia/Tokyo)' や 'Resets 7pm' / 'Resets in 2h 15m' をタイムスタンプに変換する。"""
    if not s:
        return None
    m_in = re.search(r"Resets\s+in\s+([0-9dhms ]+)", s, re.I)
    if m_in:
        dur = _parse_duration_sec(m_in.group(1).strip())
        if dur:
            return now + dur
    tz = None
    m_tz = re.search(r"\(([A-Za-z0-9_+/:-]+)\)", s)
    if m_tz:
        tz_name = m_tz.group(1).strip()
        if tz_name.upper() in ("UTC", "GMT", "Z"):
            tz = timezone.utc
        elif ZoneInfo is not None:
            try:
                tz = ZoneInfo(tz_name)
            except Exception:
                tz = None
    now_dt = datetime.fromtimestamp(now, tz=tz)
    # 例: Resets Nov 29 at 10:59pm / Resets Nov 29, 11pm
    m_dt = re.search(
        r"Resets\s+([A-Za-z]{3})\s+(\d{1,2})(?:\s+at|\s*,)?\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)",
        s,
        re.I,
    )
    if m_dt:
        mon = _MONTH_MAP.get(m_dt.group(1).lower())
        if mon:
            day = int(m_dt.group(2))
            hh = int(m_dt.group(3)) % 12
            if m_dt.group(5).lower() == "pm":
                hh += 12
            mm = int(m_dt.group(4) or 0)
            best = None
            for yr in (now_dt.year - 1, now_dt.year, now_dt.year + 1):
                try:
                    dt = datetime(yr, mon, day, hh, mm, tzinfo=tz) if tz else datetime(yr, mon, day, hh, mm)
                    cand = dt.timestamp()
                    # リセット時刻は前後30日以内（特に未来14日以内）が自然。最も近い候補を選ぶ
                    if abs(cand - now) <= 35 * 86400:
                        if best is None or abs(cand - now) < abs(best - now):
                            best = cand
                except Exception:
                    continue
            if best is not None:
                return best
    # 例: Resets 7:30pm / Resets 11pm
    m_tm = re.search(r"Resets\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)", s, re.I)
    if m_tm:
        hh = int(m_tm.group(1)) % 12
        if m_tm.group(3).lower() == "pm":
            hh += 12
        mm = int(m_tm.group(2) or 0)
        dt = datetime(now_dt.year, now_dt.month, now_dt.day, hh, mm, tzinfo=tz) if tz else datetime(now_dt.year, now_dt.month, now_dt.day, hh, mm)
        cand = dt.timestamp()
        if cand < now - 60:
            cand = (dt + timedelta(days=1)).timestamp()
        return cand
    return None


def _parse_claude_usage_output(raw_text, now):
    """Claude Code CLI (`claude`) の `/usage` 画面から公式の使用率とリセット時刻を抜く。"""
    if not raw_text:
        return None
    raw_lines = _render_vt100(raw_text, rows=45, cols=120)
    lines = [re.sub(r"^[\s│┃┆┇┊┋|•·▸▹>\-\*]+", "", l).strip() for l in raw_lines]
    lines = [l for l in lines if l]
    plan_name = None
    for l in lines[:10]:
        m_pl = re.search(r"·\s*(Claude\s+[A-Za-z0-9 +_-]+)", l)
        if m_pl:
            plan_name = m_pl.group(1).strip()
            break

    five_used = None
    five_resets = None
    week_used = None
    week_resets = None
    extra_weeks = []

    i = 0
    while i < len(lines):
        l = lines[i]
        ll = l.lower()
        is_five_hdr = bool(re.match(r"^(?:current\s+session|5[- ]?hour(?:\s+limit)?|session\s+limit)\b", ll))
        is_week_hdr = bool(re.match(r"^(?:current\s+week|weekly(?:\s+limit)?|7[- ]?day(?:\s+limit)?)\b", ll))
        if is_five_hdr or is_week_hdr:
            # 直後数行から % used / % left と Resets を拾う
            pct = None
            rst = None
            for j in range(i, min(len(lines), i + 4)):
                if pct is None:
                    mp = re.search(r"(\d+(?:\.\d+)?)\s*%\s*used", lines[j], re.I)
                    if mp:
                        pct = max(0.0, min(100.0, float(mp.group(1))))
                    else:
                        ml = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:left|remaining)", lines[j], re.I)
                        if ml:
                            pct = max(0.0, min(100.0, 100.0 - float(ml.group(1))))
                if rst is None and ("reset" in lines[j].lower() or "refresh" in lines[j].lower()):
                    rst = _parse_claude_reset_str(lines[j], now)
            if pct is not None:
                if is_five_hdr:
                    if five_used is None or pct > five_used:
                        five_used = pct
                        five_resets = rst
                elif "all models" in ll or re.match(r"^(?:current\s+week|weekly(?:\s+limit)?|7[- ]?day(?:\s+limit)?)\s*$", ll):
                    if week_used is None or pct > week_used:
                        week_used = pct
                        week_resets = rst
                else:
                    m_lbl = re.search(r"\(([^()]+)\)", l)
                    ename = m_lbl.group(1).strip() if m_lbl else re.sub(r"^(?:current\s+week|weekly|7[- ]?day)\s*[-:]?\s*", "", l, flags=re.I).strip()
                    if ename:
                        extra_weeks.append({
                            "name": ename,
                            "used": pct,
                            "resets": rst,
                        })
        i += 1

    if five_used is None and week_used is None:
        return None
    return {
        "at": now,
        "plan_name": plan_name,
        "five_used": five_used,
        "five_resets": five_resets,
        "week_used": week_used,
        "week_resets": week_resets,
        "extra_weeks": extra_weeks,
    }


def _probe_claude_usage(now, cache, cfg, force=False):
    """公式 CLI (`claude`) の `/usage` 画面を PTY で読み、公式の使用率を取得する（既定5分キャッシュ）。"""
    if cfg.get("claude_cli_usage") is False or pty is None:
        return None

    c = cache.get("claude_official_usage_v1") or {}
    cached_data = c.get("data") if isinstance(c.get("data"), dict) else None
    interval = max(60, int(cfg.get("claude_usage_interval_sec") or 300))

    if not force and cached_data and c.get("at"):
        rst_passed = False
        for rk in ("five_resets", "week_resets"):
            rv = cached_data.get(rk)
            if isinstance(rv, (int, float)) and rv > 0 and now >= rv:
                rst_passed = True
                break
        if not rst_passed and (now - float(c["at"])) < interval:
            return cached_data

    if not force and c.get("retry_after") and now < float(c["retry_after"]):
        if cached_data and c.get("at") and (now - float(c["at"])) < 3600:
            return cached_data
        return None

    cl = _find_claude_bin()
    if not cl:
        cache["claude_official_usage_v1"] = {**c, "retry_after": now + 600}
        return cached_data if (cached_data and c.get("at") and (now - float(c["at"])) < 3600) else None

    master = None
    proc = None
    buf = b""
    saw_api_billing = False
    try:
        master, slave = pty.openpty()
        _set_pty_winsize(slave, 45, 120)
        env = os.environ.copy()
        env.pop("ANTHROPIC_API_KEY", None)
        user_name = env.get("USER") or os.path.basename(HOME)
        env["USER"] = user_name
        env.setdefault("LOGNAME", user_name)
        extra_path = os.path.join(HOME, ".local", "bin") + ":/opt/homebrew/bin:/usr/local/bin"
        env["PATH"] = extra_path + ":" + env.get("PATH", "/usr/bin:/bin")
        env["TERM"] = "xterm-256color"
        env["COLUMNS"] = "120"
        env["LINES"] = "45"
        proc = subprocess.Popen(
            [cl],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            cwd=_find_claude_trusted_cwd(),
            close_fds=True,
            start_new_session=True,
        )
        os.close(slave)

        t0 = time.time()
        deadline = t0 + 18.0
        sent = 0
        t_sent = 0.0
        while time.time() < deadline:
            r, _, _ = select.select([master], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(master, 65536)
                    if not chunk:
                        break
                    buf += chunk
                except OSError:
                    break
            txt = _ANSI_ESCAPE_RE.sub(" ", buf.decode("utf-8", errors="ignore"))
            if "Do you trust the files" in txt or "Do you trust the contents" in txt:
                break
            if (
                "API Usage Billing" in txt
                or "Select login method" in txt
                or "Not logged in" in txt
            ) and (time.time() - t0) > 1.5:
                saw_api_billing = True
                break
            if sent == 0:
                if "Make auto mode" in txt:
                    os.write(master, b"\x1b")
                    time.sleep(0.25)
                    os.write(master, b"/usage\r")
                    sent = 1
                    t_sent = time.time()
                elif ("Try " in txt or "shortcuts" in txt or "bypass permissions" in txt) and (time.time() - t0) > 1.8:
                    os.write(master, b"/usage\r")
                    sent = 1
                    t_sent = time.time()
            else:
                if ("Current week" in txt or "Current session" in txt) and "% used" in txt and (
                    "Usage credits" in txt or "Extra usage" in txt or (time.time() - t_sent) > 2.5
                ):
                    end2 = time.time() + 0.45
                    while time.time() < end2:
                        r2, _, _ = select.select([master], [], [], 0.05)
                        if r2:
                            try:
                                c2 = os.read(master, 65536)
                                if not c2:
                                    break
                                buf += c2
                            except OSError:
                                break
                    break
    except Exception:
        pass
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                pass
            try:
                proc.wait(timeout=0.8)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=0.5)
                except Exception:
                    pass
        if master is not None:
            try:
                os.close(master)
            except Exception:
                pass

    raw_out = buf.decode("utf-8", errors="ignore")
    parsed = _parse_claude_usage_output(raw_out, now)
    if parsed:
        cache["claude_official_usage_v1"] = {"at": now, "data": parsed, "billing_mode": "subscription", "parse_error": False}
        return parsed

    # 一時的な未ログイン／画面遷移で永続ブロックしないよう 5 分バックオフにとどめる
    backoff = 300
    saw_usage_screen = ("usage" in raw_out.lower() or "%" in raw_out) and not saw_api_billing and len(raw_out) > 200
    next_c = {**c, "retry_after": now + backoff, "parse_error": bool(saw_usage_screen)}
    if saw_api_billing:
        next_c["last_probe_note"] = "api_or_signed_out"
    next_c.pop("billing_mode", None)
    cache["claude_official_usage_v1"] = next_c
    if cached_data and c.get("at") and (now - float(c["at"])) < 3600:
        return cached_data
    return None


_UNSET = object()


def collect_claude(now, aos, cache, cfg=None, force_probe=False, official_override=_UNSET, skip_probe=False, sub_off=None):
    ext_dir = _external_usage_dir()
    week_path = os.path.join(ext_dir, "claude-week.json")
    limit_path = os.path.join(ext_dir, "claude-limit.json")
    hist_path = os.path.join(ext_dir, "claude-week-history.jsonl")

    # 過去の自動除外フラグが残っていてもクリアし、契約中なのに勝手に外される事故を防ぐ
    last_cl_ent = cache.get("claude_official_usage_v1") or {}
    if isinstance(last_cl_ent, dict) and last_cl_ent.get("billing_mode") == "api_or_signed_out":
        last_cl_ent = {k: v for k, v in last_cl_ent.items() if k != "billing_mode"}
        cache["claude_official_usage_v1"] = last_cl_ent

    week_used = None
    week_resets = None
    updated_at = None
    if os.path.isfile(week_path):
        try:
            with open(week_path, encoding="utf-8") as f:
                w = json.load(f)
            u = w.get("used")
            if isinstance(u, (int, float)):
                uf = float(u)
                week_used = round(max(0.0, min(100.0, uf * 100.0 if uf <= 1.0 else uf)), 1)
            week_resets = parse_iso(w.get("resetsAt"))
            updated_at = parse_iso(w.get("at"))
        except Exception:
            pass

    # 5時間枠の公式記録があれば拾う
    five_used = None
    five_resets = None
    extra_weeks = []
    plan_name = None
    is_cli_official = False

    # 直近24時間以内に判明した公式プラン名だけ「週のみプランか」の判定に使う（古いキャッシュの誤表示を防ぐ）
    last_cl_data = last_cl_ent.get("data") if isinstance(last_cl_ent.get("data"), dict) else None
    last_cl_at = last_cl_ent.get("at")
    known_plan_name = (
        last_cl_data.get("plan_name")
        if (last_cl_data and isinstance(last_cl_at, (int, float)) and (now - float(last_cl_at)) < 86400)
        else None
    )

    # claude-week.json が無い・5分以上古い・強制更新時は claude CLI の公式 /usage から最新実測を取る
    need_cli = force_probe or week_used is None or not updated_at or (now - updated_at) > 300
    cli_official = None if official_override is _UNSET else official_override
    if official_override is _UNSET and need_cli:
        cli_official = _probe_claude_usage(now, cache, cfg or {}, force=force_probe)

    if isinstance(cli_official, dict):
        cli_at = cli_official.get("at") or now
        cli_plan = cli_official.get("plan_name")
        if cli_plan:
            plan_name = cli_plan
            known_plan_name = cli_plan
        # プランが変わった／公式の方が新しい／強制更新時は公式実測で上書きする
        plan_changed = bool(cli_plan and cache.get("claude_last_plan") and cli_plan != cache.get("claude_last_plan"))
        if cli_plan:
            cache["claude_last_plan"] = cli_plan
        cli_is_newer = (
            updated_at is None
            or cli_at >= updated_at
            or force_probe
            or plan_changed
            or official_override is not _UNSET
        )
        if cli_is_newer:
            if cli_official.get("week_used") is not None:
                week_used = round(max(0.0, min(100.0, float(cli_official["week_used"]))), 1)
                if cli_official.get("week_resets"):
                    week_resets = cli_official["week_resets"]
                updated_at = cli_at
                is_cli_official = True
            if cli_official.get("five_used") is not None:
                five_used = round(max(0.0, min(100.0, float(cli_official["five_used"]))), 1)
                five_resets = cli_official.get("five_resets")
                is_cli_official = True
        elif cli_official.get("five_used") is not None and five_used is None:
            five_used = round(max(0.0, min(100.0, float(cli_official["five_used"]))), 1)
            five_resets = cli_official.get("five_resets")
        if cli_official.get("extra_weeks"):
            extra_weeks = cli_official.get("extra_weeks") or []

    oauth = None
    if not skip_probe and not is_cli_official and (week_used is None or not updated_at or now - updated_at > 6 * 3600):
        oauth = collect_claude_oauth(now, cache, cfg or {})
    if oauth and oauth.get("week"):
        oa_at = oauth.get("at") or now
        if week_used is None or updated_at is None or oa_at >= updated_at:
            week_used = round(max(0.0, min(100.0, float(oauth["week"]["used"]))), 1)
            week_resets = oauth["week"]["resets"]
            updated_at = oa_at
    if five_used is None and not is_cli_official:
        for hl in reversed(read_tail_lines(hist_path, max_bytes=32_000)):
            if "fiveLast" not in hl:
                continue
            try:
                hd = json.loads(hl)
                fl = hd.get("fiveLast")
                if isinstance(fl, (int, float)):
                    hat = parse_iso(hd.get("at"))
                    fr = parse_iso(hd.get("fiveLastResetsAt"))
                    if fr and fr <= now:
                        five_used = 0.0
                        five_resets = fr
                        break
                    if hat is not None and (now - hat) > 6 * 3600 and not fr:
                        continue
                    ff = float(fl)
                    five_used = round(max(0.0, min(100.0, ff * 100.0 if ff <= 1.0 else ff)), 1)
                    five_resets = fr
                    break
            except Exception:
                pass

    if oauth and oauth.get("five"):
        five_used = round(max(0.0, min(100.0, float(oauth["five"]["used"]))), 1)
        five_resets = oauth["five"]["resets"]

    # リセット時刻を既に過ぎている古い記録ならリセット済み（残り100%）として扱う
    five_reset_passed = False
    if five_used is not None and five_resets and now >= five_resets:
        five_used = 0.0
        five_reset_passed = True
    week_reset_passed = False
    if week_used is not None and week_resets and now >= week_resets:
        week_used = 0.0
        week_reset_passed = True

    limit_active = None
    if os.path.isfile(limit_path):
        try:
            with open(limit_path, encoding="utf-8") as f:
                lim = json.load(f)
            until = parse_iso(lim.get("until"))
            at = parse_iso(lim.get("at"))
            # プラン変更や上限後の新しい正常取得があれば上限表示を自動解除する
            recovered = bool(updated_at and at and updated_at > at + 10 and (week_used is not None and week_used < 100))
            if lim.get("kind") == "signed_out":
                if not is_cli_official and not oauth:
                    limit_active = T("サインアウト中", "Signed out")
            elif not recovered and until and until > now:
                limit_active = T(f"上限中（{fmt_jst(until)} まで）", f"Limit reached (until {fmt_jst(until)})")
            elif not recovered and at and (now - at) < 6 * 3600 and not until:
                limit_active = T("上限中", "Limit reached")
        except Exception:
            pass

    chat_5h, chat_24h = collect_claude_projects(now, cache, force=force_probe)
    tok_5h = max(aos["claude_5h_tok"], chat_5h)
    tok_24h = max(aos["claude_24h_tok"], chat_24h)
    rec_str = T(f"記録 {fmt_jst(updated_at)}", f"recorded {fmt_jst(updated_at)}") if updated_at else ""
    is_stale, stale_str = stale_info(updated_at, now)
    stale_w = is_stale and not week_reset_passed
    disp_plan = plan_name or known_plan_name
    short_plan = re.sub(r"^Claude\s+", "", disp_plan, flags=re.I) if disp_plan else None
    if short_plan and is_cli_official:
        plan_tag = T(f" ({short_plan}・公式)", f" ({short_plan} · official)")
    elif short_plan:
        plan_tag = f" ({short_plan})"
    else:
        plan_tag = ""

    # 全AI共通の3スロット順: 1:5時間 -> 2:週間 -> 3:その他（別枠・月間・残クレなど各AI固有）
    # Claude には月間の縛りは無い。Ultra 等で公式5時間枠が無いと確認できたときだけ「週のみ」、未取得なら「未取得」とする。
    views = []
    confirmed_weekly_only = bool(
        (is_cli_official and five_used is None)
        or (disp_plan and "ultra" in disp_plan.lower())
    )

    # 1) 5時間スロット
    if five_used is not None:
        rem5, used5_f, rem5_f = _pct_pair(used=five_used)
        rst5 = T("（リセット済み）", " (reset)") if five_reset_passed else (
            T(f"（{fmt_jst(five_resets)} に戻る）", f" (resets {fmt_jst(five_resets)})") if five_resets else ""
        )
        stale5 = is_stale and not five_reset_passed
        age5 = T(f"・{stale_str}の記録", f" · {stale_str}") if stale5 else ""
        pace5 = compute_pace_note(used5_f, five_resets, 5 * 3600, now)
        parts5 = [_used_note(used5_f), T(f"5時間 {fmt_tokens(tok_5h)}", f"5h {fmt_tokens(tok_5h)} tokens")]
        if aos["claude_5h_usd"] > 0:
            parts5.append(T(f"目安 ${aos['claude_5h_usd']:.1f}", f"~${aos['claude_5h_usd']:.1f}"))
        if pace5:
            parts5.append(pace5)
        if rec_str:
            parts5.append(rec_str)
        views.append({
            "key": "5h",
            "slot": "5h",
            "sub": with_stale_sub(T("5時間", "5h"), stale5),
            "mode": "percent",
            "percent": rem5,
            "used_percent": used5_f,
            "remaining_percent": rem5_f,
            "center": f"{rem5}%",
            "status": rem_status(rem5),
            "stale": stale5,
            "pace": pace5,
            "tip1": T(f"Claude{plan_tag}  5時間 残り {_fmt_pct(rem5_f)}{rst5}{age5}", f"Claude{plan_tag}  5h: {_fmt_pct(rem5_f)} left{rst5}{age5}"),
            "tip2": SEP.join(parts5) + CLICK,
        })
    else:
        rem_w_tmp, used_w_tmp, rem_w_f_tmp = _pct_pair(used=week_used) if week_used is not None else (None, None, None)
        rem_w_note = T(f"週間 残り {_fmt_pct(rem_w_f_tmp)}（消費 {_fmt_pct(used_w_tmp)}）", f"week {_fmt_pct(rem_w_f_tmp)} left ({_fmt_pct(used_w_tmp)} used)") if week_used is not None else ""
        parts5 = [T(f"直近5時間 {fmt_tokens(tok_5h)}", f"last 5h {fmt_tokens(tok_5h)} tokens")]
        if aos["claude_5h_usd"] > 0:
            parts5.append(T(f"目安 ${aos['claude_5h_usd']:.1f}", f"~${aos['claude_5h_usd']:.1f}"))
        if rem_w_note:
            parts5.append(rem_w_note)
        cl_parse_err = bool(last_cl_ent.get("parse_error")) and not is_cli_official
        if cl_parse_err:
            parts5.append(T("公式画面の形式変更の可能性", "official UI format may have changed"))
        if confirmed_weekly_only:
            sub5 = T("週のみ", "Wk only")
            tip1_5 = T(f"Claude{plan_tag}  5時間枠なし（週間枠のみのプラン）", f"Claude{plan_tag}  No 5h limit (weekly-only plan)")
        else:
            sub5 = T("未取得", "N/A")
            tip1_5 = T(f"Claude{plan_tag}  5時間枠 未取得（公式 /usage を取得できず）", f"Claude{plan_tag}  5h limit unavailable")
        views.append({
            "key": "5h",
            "slot": "5h",
            "sub": sub5,
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "—",
            "status": "none",
            "tip1": tip1_5,
            "tip2": SEP.join(parts5) + CLICK,
        })

    # 2) 週間スロット（公式）
    if limit_active:
        views.append({
            "key": "week",
            "slot": "week",
            "sub": T("週間", "Week"),
            "mode": "percent",
            "percent": 0,
            "used_percent": 100.0,
            "remaining_percent": 0.0,
            "center": "0%",
            "status": "danger",
            "tip1": f"Claude{plan_tag}  {limit_active}",
            "tip2": SEP.join([_used_note(100.0), T(f"24時間 {fmt_tokens(tok_24h)}", f"24h {fmt_tokens(tok_24h)} tokens")]) + usd_note(aos['claude_24h_usd']) + CLICK,
        })
    elif week_used is not None:
        rem_w, used_w_f, rem_w_f = _pct_pair(used=week_used)
        rst_w = T("（リセット済み）", " (reset)") if week_reset_passed else (
            T(f"（{fmt_jst(week_resets)} に戻る）", f" (resets {fmt_jst(week_resets)})") if week_resets else ""
        )
        age_w = T(f"・{stale_str}の記録", f" · {stale_str}") if stale_w else ""
        pace_w = compute_pace_note(used_w_f, week_resets, 7 * 86400, now)
        parts = [_used_note(used_w_f), T(f"24時間 {fmt_tokens(tok_24h)}", f"24h {fmt_tokens(tok_24h)} tokens")]
        if aos["claude_24h_usd"] > 0:
            parts.append(T(f"目安 ${aos['claude_24h_usd']:.1f}", f"~${aos['claude_24h_usd']:.1f}"))
        if pace_w:
            parts.append(pace_w)
        if rec_str:
            parts.append(rec_str)
        views.append({
            "key": "week",
            "slot": "week",
            "sub": with_stale_sub(T("週間", "Week"), stale_w),
            "mode": "percent",
            "percent": rem_w,
            "used_percent": used_w_f,
            "remaining_percent": rem_w_f,
            "center": f"{rem_w}%",
            "status": rem_status(rem_w),
            "stale": stale_w,
            "pace": pace_w,
            "tip1": T(f"Claude{plan_tag}  週間 残り {_fmt_pct(rem_w_f)}{rst_w}{age_w}", f"Claude{plan_tag}  Week: {_fmt_pct(rem_w_f)} left{rst_w}{age_w}"),
            "tip2": SEP.join(parts) + CLICK,
        })
    else:
        views.append({
            "key": "week",
            "slot": "week",
            "sub": T("未取得", "N/A"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "--",
            "status": "none",
            "tip1": T("Claude  週間枠 未取得", "Claude  Weekly limit unavailable"),
            "tip2": T(f"24時間 {fmt_tokens(tok_24h)} トークン", f"24h {fmt_tokens(tok_24h)} tokens") + CLICK,
        })

    # 3) その他スロット（モデル別週間枠が複数あれば最も残りが少ない危険な枠を優先表示）
    if extra_weeks:
        def _ew_rem(e):
            rst = e.get("resets")
            if isinstance(rst, (int, float)) and rst > 0 and now >= float(rst):
                return 100
            return max(0, 100 - round(float(e.get("used") or 0)))

        ranked = sorted(extra_weeks, key=_ew_rem)
        ew = ranked[0]
        ename = str(ew.get("name") or "Extra").strip()
        ew_rst = ew.get("resets")
        ew_passed = bool(isinstance(ew_rst, (int, float)) and ew_rst > 0 and now >= float(ew_rst))
        ew_used_raw = 0.0 if ew_passed else float(ew.get("used") or 0.0)
        ew_rem, ew_used_f, ew_rem_f = _pct_pair(used=ew_used_raw)
        ew_rst_s = T("（リセット済み）", " (reset)") if ew_passed else (
            T(f"（{fmt_jst(ew_rst)} に戻る）", f" (resets {fmt_jst(ew_rst)})") if ew_rst else ""
        )
        other_notes = [f"{str(o.get('name') or 'Other').strip()} {_ew_rem(o)}%" for o in ranked[1:3]]
        parts_ew = [_used_note(ew_used_f)]
        if other_notes:
            parts_ew.append(T("ほか " + "・".join(other_notes), "also " + ", ".join(other_notes)))
        parts_ew.append(T(f"24時間 {fmt_tokens(tok_24h)}", f"24h {fmt_tokens(tok_24h)} tokens"))
        if rec_str:
            parts_ew.append(rec_str)
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": ename[:6],
            "mode": "percent",
            "percent": ew_rem,
            "used_percent": ew_used_f,
            "remaining_percent": ew_rem_f,
            "center": f"{ew_rem}%",
            "status": rem_status(ew_rem),
            "tip1": T(f"Claude ({ename})  別枠 残り {_fmt_pct(ew_rem_f)}{ew_rst_s}", f"Claude ({ename})  Pool: {_fmt_pct(ew_rem_f)} left{ew_rst_s}"),
            "tip2": SEP.join(parts_ew) + CLICK,
        })
    else:
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": T("別枠なし", "No extra"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "—",
            "status": "none",
            "tip1": T("Claude  別枠・月間枠なし", "Claude  No extra or monthly limit"),
            "tip2": T(f"24時間 {fmt_tokens(tok_24h)}", f"24h {fmt_tokens(tok_24h)} tokens") + usd_note(aos['claude_24h_usd']) + CLICK,
        })

    res = {"id": "claude", "label": "Claude", "views": views, "sub_ended": False}
    if disp_plan:
        res["plan_label"] = disp_plan
    return res


def parse_codex_tail(fp, tail_bytes=96_000):
    lines = read_tail_lines(fp, max_bytes=tail_bytes)
    last_rl = None
    last_ts = None
    last_tok = 0
    for line in reversed(lines):
        if "token_count" not in line and "rate_limits" not in line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        p = d.get("payload")
        if not isinstance(p, dict):
            continue
        if last_rl is None:
            rl = p.get("rate_limits")
            if isinstance(rl, dict) and rl.get("primary"):
                last_rl = rl
                last_ts = parse_iso(d.get("timestamp"))
        if last_tok == 0:
            info = p.get("info")
            if isinstance(info, dict):
                tu = info.get("total_token_usage")
                if isinstance(tu, dict):
                    tt = int(tu.get("total_tokens") or 0)
                    if tt > 0:
                        last_tok = tt
        if last_rl is not None and last_tok > 0:
            break
    return last_rl, last_ts, last_tok


_CODEX_PLAN_LABELS = {
    "free": "Free",
    "plus": "Plus",
    "prolite": "Pro Lite",
    "pro_lite": "Pro Lite",
    "pro": "Pro",
    "team": "Team",
    "business": "Business",
    "enterprise": "Enterprise",
    "edu": "Edu",
}


def _codex_plan_label(plan_type):
    if not plan_type or not isinstance(plan_type, str):
        return None
    k = plan_type.strip().lower().replace("-", "_")
    return _CODEX_PLAN_LABELS.get(k, plan_type.strip().title())


def _find_codex_bin():
    for cand in (
        os.environ.get("AIUSAGE_CODEX_BIN"),
        os.environ.get("AOS_CODEX_BIN"),
        os.path.join(HOME, ".local", "bin", "codex"),
        "/opt/homebrew/bin/codex",
        "/usr/local/bin/codex",
        shutil.which("codex"),
    ):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _normalize_codex_rpc_rate_limits(rl_obj):
    """codex app-server の account/rateLimits/read 応答（camelCase）をセッション形式（snake_case）へ揃える。"""
    if not isinstance(rl_obj, dict):
        return None

    def _win(w):
        if not isinstance(w, dict):
            return None
        up = w.get("usedPercent") if "usedPercent" in w else w.get("used_percent")
        if not isinstance(up, (int, float)):
            return None
        wmin = w.get("windowDurationMins") if "windowDurationMins" in w else w.get("window_minutes")
        rst = w.get("resetsAt") if "resetsAt" in w else w.get("resets_at")
        return {
            "used_percent": max(0.0, min(100.0, float(up))),
            "window_minutes": int(wmin or 10080),
            "resets_at": float(rst) if isinstance(rst, (int, float)) else None,
        }

    prim = _win(rl_obj.get("primary"))
    sec = _win(rl_obj.get("secondary"))
    if prim is None and sec is None:
        return None
    cr_raw = rl_obj.get("credits") or {}
    credits = {
        "has_credits": bool(cr_raw.get("hasCredits") if "hasCredits" in cr_raw else cr_raw.get("has_credits")),
        "unlimited": bool(cr_raw.get("unlimited")),
        "balance": cr_raw.get("balance"),
    }
    return {
        "primary": prim,
        "secondary": sec,
        "credits": credits,
        "plan_type": rl_obj.get("planType") or rl_obj.get("plan_type"),
    }


def _probe_codex_usage(now, cache, cfg, force=False):
    """公式 CLI (`codex app-server`) から最新の rateLimits を取得する（既定5分キャッシュ）。
    --ephemeral 実行でセッションログが残らない利用分も正確に反映する。"""
    if cfg.get("codex_rpc_usage") is False:
        return None

    c = cache.get("codex_official_usage_v1") or {}
    cached_rl = c.get("rl") if isinstance(c.get("rl"), dict) else None
    interval = max(60, int(cfg.get("codex_usage_interval_sec") or 300))

    if not force and cached_rl and c.get("at"):
        rst_passed = False
        for wk in ("primary", "secondary"):
            w = cached_rl.get(wk)
            if isinstance(w, dict):
                rv = w.get("resets_at")
                if isinstance(rv, (int, float)) and rv > 0 and now >= rv:
                    rst_passed = True
                    break
        if not rst_passed and (now - float(c["at"])) < interval:
            return {"at": float(c["at"]), "rl": cached_rl}

    if not force and c.get("retry_after") and now < float(c["retry_after"]):
        if cached_rl and c.get("at") and (now - float(c["at"])) < 3600:
            return {"at": float(c["at"]), "rl": cached_rl}
        return None

    cx = _find_codex_bin()
    if not cx:
        cache["codex_official_usage_v1"] = {**c, "retry_after": now + 600}
        return {"at": float(c["at"]), "rl": cached_rl} if (cached_rl and c.get("at") and (now - float(c["at"])) < 3600) else None

    proc = None
    parsed_rl = None
    try:
        env = os.environ.copy()
        extra_path = os.path.join(HOME, ".local", "bin") + ":/opt/homebrew/bin:/usr/local/bin"
        env["PATH"] = extra_path + ":" + env.get("PATH", "/usr/bin:/bin")
        proc = subprocess.Popen(
            [cx, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
            env=env,
            close_fds=True,
            start_new_session=True,
        )
        assert proc.stdin is not None and proc.stdout is not None
        req_payload = (
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "ai-usage-notch", "version": "1.0"}}}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "method": "initialized", "params": {}}) + "\n"
            + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read", "params": {}}) + "\n"
        ).encode("utf-8")
        proc.stdin.write(req_payload)
        proc.stdin.flush()

        # 非バッファ os.read + 自前改行分割で select と先読みバッファの不整合（同時到着時のタイムアウト）を防ぐ
        fd = proc.stdout.fileno()
        buf = b""
        deadline = time.time() + 12.0
        found = False
        while time.time() < deadline and not found:
            r, _, _ = select.select([fd], [], [], 0.2)
            if not r:
                if proc.poll() is not None:
                    break
                continue
            try:
                chunk = os.read(fd, 65536)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                raw_line, buf = buf.split(b"\n", 1)
                if not raw_line:
                    continue
                try:
                    msg = json.loads(raw_line.decode("utf-8", errors="ignore"))
                except Exception:
                    continue
                if msg.get("id") == 2:
                    res = msg.get("result")
                    if isinstance(res, dict):
                        rl_raw = res.get("rateLimits")
                        by_id = res.get("rateLimitsByLimitId") if isinstance(res.get("rateLimitsByLimitId"), dict) else {}
                        if not isinstance(rl_raw, dict) and by_id:
                            rl_raw = by_id.get("codex") or next(iter(by_id.values()), None)
                        parsed_rl = _normalize_codex_rpc_rate_limits(rl_raw)
                        # 将来モデル別の複数枠（rateLimitsByLimitId の2個目以降）が増えた場合も取りこぼさない
                        if parsed_rl and len(by_id) > 1:
                            main_lid = (rl_raw.get("limitId") or "codex") if isinstance(rl_raw, dict) else "codex"
                            extra_pools = []
                            for lid, obj in by_id.items():
                                if lid == main_lid:
                                    continue
                                n_ep = _normalize_codex_rpc_rate_limits(obj)
                                if n_ep:
                                    name = (obj.get("limitName") or lid) if isinstance(obj, dict) else str(lid)
                                    n_ep["name"] = str(name)
                                    extra_pools.append(n_ep)
                            if extra_pools:
                                parsed_rl["extra_pools"] = extra_pools
                    found = True
                    break
    except Exception:
        pass
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                pass
            try:
                proc.wait(timeout=0.8)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=0.5)
                except Exception:
                    pass

    if parsed_rl:
        cache["codex_official_usage_v1"] = {"at": now, "rl": parsed_rl}
        return {"at": now, "rl": parsed_rl}

    cache["codex_official_usage_v1"] = {**c, "retry_after": now + 300}
    if cached_rl and c.get("at") and (now - float(c["at"])) < 3600:
        return {"at": float(c["at"]), "rl": cached_rl}
    return None


def parse_codex_token_events(fp):
    """Codex セッション JSONL から各 token_count のタイムスタンプ別トークン増分を正確に抽出する。"""
    events = []
    prev_tot = 0
    try:
        with open(fp, encoding="utf-8", errors="ignore") as f:
            for line in f:
                if "token_count" not in line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                ts = parse_iso(d.get("timestamp"))
                p = d.get("payload")
                if not isinstance(p, dict):
                    continue
                info = p.get("info")
                if not isinstance(info, dict):
                    continue
                tu = info.get("total_token_usage")
                if not isinstance(tu, dict):
                    continue
                tot = int(tu.get("total_tokens") or 0)
                if tot > prev_tot:
                    inc = tot - prev_tot
                    if ts is not None:
                        events.append([int(ts), inc])
                    prev_tot = tot
    except Exception:
        pass
    return events


def collect_codex(now, cache, cfg=None, force_plan=False, official_override=_UNSET):
    dt_now = datetime.fromtimestamp(now, tz=JST)
    codex_cache = cache.setdefault("codex_v4", {})
    cache.pop("codex", None)
    cache.pop("codex_v2", None)
    cache.pop("codex_v3", None)
    official = _probe_codex_usage(now, cache, cfg or {}, force=force_plan) if official_override is _UNSET else official_override
    latest_rl = official.get("rl") if isinstance(official, dict) else None
    latest_ts = official.get("at") if isinstance(official, dict) else None
    is_rpc_official = bool(latest_rl)
    cutoff_24h = now - 86400
    cutoff_5h = now - 5 * 3600
    tok_5h = 0
    tok_24h = 0
    peak_bal = float(cache.get("codex_credits_peak") or 0.0)
    active_keys = set()

    # 新しい日付から順に辿り、直近3日（24時間トークン用）を見終えて rate_limits も取れたら即終了する
    for d_off in range(0, 31):
        if d_off >= 3 and latest_rl is not None:
            break
        d = dt_now - timedelta(days=d_off)
        day_dir = os.path.join(HOME, ".codex", "sessions", d.strftime("%Y"), d.strftime("%m"), d.strftime("%d"))
        if not os.path.isdir(day_dir):
            continue
        day_files = glob.glob(os.path.join(day_dir, "*.jsonl"))
        if not day_files:
            continue
        def _safe_mtime(p):
            try:
                return os.path.getmtime(p)
            except OSError:
                return 0.0
        day_files.sort(key=_safe_mtime, reverse=True)
        for fp in day_files:
            try:
                st = os.stat(fp)
            except Exception:
                continue
            if st.st_mtime < cutoff_24h and latest_rl is not None:
                continue
            active_keys.add(fp)
            sig = f"{int(st.st_mtime)}:{st.st_size}"
            ent = codex_cache.get(fp)
            if isinstance(ent, dict) and ent.get("sig") == sig:
                rl = ent.get("rl")
                ts = ent.get("ts")
                tok = int(ent.get("tok") or 0)
                bal = ent.get("bal")
                evs = ent.get("evs")
            else:
                rl, ts, tok = parse_codex_tail(fp, 96_000)
                if rl is None and tok == 0 and st.st_size > 96_000 and st.st_mtime >= cutoff_24h:
                    rl, ts, tok = parse_codex_tail(fp, 512_000)
                evs = parse_codex_token_events(fp) if st.st_mtime >= cutoff_24h else []
                bal = None
                if isinstance(rl, dict):
                    cr = rl.get("credits") or {}
                    if cr.get("balance") is not None:
                        try:
                            bal = float(cr["balance"])
                        except Exception:
                            bal = None
                codex_cache[fp] = {"sig": sig, "rl": rl, "ts": ts, "tok": tok, "bal": bal, "evs": evs}

            if rl is not None and not is_rpc_official:
                if latest_rl is None or (ts and (latest_ts is None or ts > latest_ts)):
                    latest_rl = rl
                    latest_ts = ts
            if isinstance(bal, (int, float)) and bal > peak_bal:
                peak_bal = float(bal)
            if st.st_mtime >= cutoff_24h:
                if isinstance(evs, list) and evs:
                    for ev_ts, ev_tok in evs:
                        if ev_ts >= cutoff_24h:
                            tok_24h += ev_tok
                            if ev_ts >= cutoff_5h:
                                tok_5h += ev_tok
                elif tok > 0:
                    tok_24h += tok
                    if st.st_mtime >= cutoff_5h:
                        tok_5h += tok

    for k in list(codex_cache.keys()):
        if k not in active_keys:
            del codex_cache[k]

    plan_type = None
    plan_label = None
    credits_bal = None
    has_balance = False
    win_5h = None
    win_week = None

    if latest_rl:
        plan_type = latest_rl.get("plan_type")
        plan_label = _codex_plan_label(plan_type)
        # プランが変わった（アップグレード／ダウングレード）ときは過去のクレジット最大値を基準ごとリセット
        prev_plan = cache.get("codex_last_plan")
        if plan_type and prev_plan and plan_type != prev_plan:
            peak_bal = 0.0
        if plan_type:
            cache["codex_last_plan"] = plan_type

        credits = latest_rl.get("credits") or {}
        if credits.get("has_credits") and credits.get("balance") is not None:
            try:
                credits_bal = float(credits["balance"])
                has_balance = credits_bal > 0
                if credits_bal > peak_bal:
                    peak_bal = credits_bal
            except Exception:
                pass

        def _win_rem(wobj):
            rst = wobj.get("resets_at")
            if isinstance(rst, (int, float)) and rst > 0 and now >= float(rst):
                return 100.0
            return max(0.0, 100.0 - float(wobj.get("used_percent") or 0.0))

        for wobj in (latest_rl.get("primary"), latest_rl.get("secondary")):
            if isinstance(wobj, dict) and isinstance(wobj.get("used_percent"), (int, float)):
                wmin = int(wobj.get("window_minutes") or 10080)
                if wmin >= 2880:
                    # 2日以上（週間など）。複数ある場合は残りが少ない危険な枠を優先
                    if win_week is None or _win_rem(wobj) < _win_rem(win_week[1]):
                        win_week = (wmin, wobj)
                else:
                    # 1時間・5時間・日次（24h）など短期枠。複数ある場合は残りが少ない枠を優先
                    if win_5h is None or _win_rem(wobj) < _win_rem(win_5h[1]):
                        win_5h = (wmin, wobj)

    # モデル別の追加枠プール（rateLimitsByLimitId の2個目以降）があれば、最も残りが少ない枠を拾う
    codex_extra_pool = None
    if isinstance(latest_rl, dict) and isinstance(latest_rl.get("extra_pools"), list):
        best_ep = None
        best_ep_rem = 101.0
        for ep in latest_rl["extra_pools"]:
            if not isinstance(ep, dict):
                continue
            for wk in ("primary", "secondary"):
                w = ep.get(wk)
                if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float)):
                    rst = w.get("resets_at")
                    rem = 100.0 if (isinstance(rst, (int, float)) and rst > 0 and now >= float(rst)) else max(0.0, 100.0 - float(w["used_percent"]))
                    if rem < best_ep_rem:
                        best_ep_rem = rem
                        best_ep = {"name": str(ep.get("name") or "Extra"), "rem": round(rem), "resets_at": rst, "window_minutes": int(w.get("window_minutes") or 10080)}
        codex_extra_pool = best_ep

    if peak_bal > 0:
        cache["codex_credits_peak"] = peak_bal
    elif force_plan:
        _mark_cache_deleted(cache, "codex_credits_peak")

    plan_tag = f" ({plan_label})" if plan_label else ""
    bal_note = T(f"残クレジット {credits_bal:,.0f}", f"credits left {credits_bal:,.0f}") if has_balance else ""
    rec_note = T(f"記録 {fmt_jst(latest_ts)}", f"recorded {fmt_jst(latest_ts)}") if latest_ts else ""
    is_stale, stale_str = stale_info(latest_ts, now)

    # 全AI共通の3スロット順: 1:5時間 -> 2:週間 -> 3:その他（追加クレジット残高など）
    # Codex には月間の縛りは無い。Pro Lite 等で公式5時間枠が無い場合は「週のみ（—）」とする。
    views = []

    # 1) 5時間スロット
    if win_5h:
        wmin, wobj = win_5h
        rst = wobj.get("resets_at")
        reset_passed = bool(isinstance(rst, (int, float)) and now >= float(rst))
        if reset_passed:
            rem_pct, used_f, rem_f = _pct_pair(used=0.0)
            rst_str = T("（リセット済み）", " (reset)")
        else:
            rem_pct, used_f, rem_f = _pct_pair(used=float(wobj["used_percent"]))
            rst_str = T(f"（{fmt_jst(rst)} に戻る）", f" (resets {fmt_jst(rst)})") if rst else ""
        h = max(1, int(wmin // 60))
        short_lbl_ja = "1日" if h == 24 else f"{h}時間"
        short_lbl_en = "24h" if h == 24 else f"{h}h"
        st = "warn" if (rem_pct == 0 and has_balance) else rem_status(rem_pct)
        stale5 = is_stale and not reset_passed
        age5 = T(f"・{stale_str}の記録", f" · {stale_str}") if stale5 else ""
        pace5 = compute_pace_note(used_f, rst, wmin * 60, now) if not reset_passed else None
        parts = [_used_note(used_f), T(f"5時間 {fmt_tokens(tok_5h)}", f"5h {fmt_tokens(tok_5h)} tokens")]
        if pace5:
            parts.append(pace5)
        if rec_note:
            parts.append(rec_note)
        views.append({
            "key": "5h",
            "slot": "5h",
            "sub": with_stale_sub(T(short_lbl_ja, short_lbl_en), stale5),
            "mode": "percent",
            "percent": rem_pct,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem_pct}%",
            "status": st,
            "stale": stale5,
            "pace": pace5,
            "tip1": T(f"Codex{plan_tag}  {short_lbl_ja} 残り {_fmt_pct(rem_f)}{rst_str}{age5}", f"Codex{plan_tag}  {short_lbl_en}: {_fmt_pct(rem_f)} left{rst_str}{age5}"),
            "tip2": SEP.join(parts) + CLICK,
        })
    else:
        w_note = ""
        if win_week:
            w_rst = win_week[1].get("resets_at")
            if isinstance(w_rst, (int, float)) and now >= float(w_rst):
                _, w_u_tmp, w_r_tmp = _pct_pair(used=0.0)
            else:
                _, w_u_tmp, w_r_tmp = _pct_pair(used=float(win_week[1]["used_percent"]))
            w_note = T(f"週間 残り {_fmt_pct(w_r_tmp)}（消費 {_fmt_pct(w_u_tmp)}）", f"week {_fmt_pct(w_r_tmp)} left ({_fmt_pct(w_u_tmp)} used)")
        parts5 = [T(f"直近5時間 {fmt_tokens(tok_5h)}", f"last 5h {fmt_tokens(tok_5h)} tokens")]
        if w_note:
            parts5.append(w_note)
        views.append({
            "key": "5h",
            "slot": "5h",
            "sub": T("週のみ", "Wk only") if win_week else T("未取得", "N/A"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "—",
            "status": "none",
            "tip1": T(f"Codex{plan_tag}  5時間枠なし（週間枠のみのプラン）", f"Codex{plan_tag}  No 5h limit (weekly-only plan)") if win_week else T("Codex  5時間枠 未取得", "Codex  5h limit unavailable"),
            "tip2": SEP.join(parts5) + CLICK,
        })

    # 2) 週間スロット（公式）
    if win_week:
        wmin_w, wobj = win_week
        rst = wobj.get("resets_at")
        reset_passed = bool(isinstance(rst, (int, float)) and now >= float(rst))
        if reset_passed:
            rem_pct, used_f, rem_f = _pct_pair(used=0.0)
            rst_str = T("（リセット済み）", " (reset)")
        else:
            rem_pct, used_f, rem_f = _pct_pair(used=float(wobj["used_percent"]))
            rst_str = T(f"（{fmt_jst(rst)} に戻る）", f" (resets {fmt_jst(rst)})") if rst else ""
        st = "warn" if (rem_pct == 0 and has_balance) else rem_status(rem_pct)
        stale_w = is_stale and not reset_passed
        age_w = T(f"・{stale_str}の記録", f" · {stale_str}") if stale_w else ""
        pace_w = compute_pace_note(used_f, rst, wmin_w * 60, now) if not reset_passed else None
        parts = [_used_note(used_f)]
        if bal_note:
            parts.append(bal_note)
        parts.append(T(f"24時間 {fmt_tokens(tok_24h)}", f"24h {fmt_tokens(tok_24h)} tokens"))
        if pace_w:
            parts.append(pace_w)
        if rec_note:
            parts.append(rec_note)
        views.append({
            "key": "week",
            "slot": "week",
            "sub": with_stale_sub(T("週間", "Week"), stale_w),
            "mode": "percent",
            "percent": rem_pct,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem_pct}%",
            "status": st,
            "stale": stale_w,
            "pace": pace_w,
            "tip1": T(f"Codex{plan_tag}  週間 残り {_fmt_pct(rem_f)}{rst_str}{age_w}", f"Codex{plan_tag}  Week: {_fmt_pct(rem_f)} left{rst_str}{age_w}"),
            "tip2": SEP.join(parts) + CLICK,
        })
    else:
        views.append({
            "key": "week",
            "slot": "week",
            "sub": T("未取得", "N/A"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "--",
            "status": "none",
            "tip1": T("Codex  週間枠 未取得", "Codex  Weekly limit unavailable"),
            "tip2": T(f"24時間 {fmt_tokens(tok_24h)} トークン", f"24h {fmt_tokens(tok_24h)} tokens") + CLICK,
        })

    # 3) その他スロット（追加クレジット残高、またはモデル別の別枠プールがあれば表示）
    if has_balance and credits_bal is not None:
        base_cr = max(peak_bal, credits_bal, 1.0)
        rem_cr, used_cr_f, rem_cr_f = _pct_pair(remaining=(credits_bal / base_cr) * 100.0)
        ep_note = (
            T(f"別枠({codex_extra_pool['name']}) 残{codex_extra_pool['rem']}%・", f"pool({codex_extra_pool['name']}) {codex_extra_pool['rem']}% left · ")
            if codex_extra_pool
            else ""
        )
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": with_stale_sub(T("残クレ", "Credits"), is_stale),
            "mode": "percent",
            "percent": rem_cr,
            "used_percent": used_cr_f,
            "remaining_percent": rem_cr_f,
            "center": f"{rem_cr}%",
            "status": rem_status(rem_cr),
            "stale": is_stale,
            "tip1": T(f"Codex{plan_tag}  追加クレジット 残り {_fmt_pct(rem_cr_f)}（{credits_bal:,.0f} / {base_cr:,.0f}）", f"Codex{plan_tag}  extra credits: {_fmt_pct(rem_cr_f)} left ({credits_bal:,.0f} / {base_cr:,.0f})"),
            "tip2": _used_note(used_cr_f) + SEP + ep_note + T("週間枠を使い切ってもこの残高から稼働（過去最大残高比）", "used after weekly limit (vs peak balance)") + CLICK,
        })
    elif codex_extra_pool is not None:
        ep_rst = codex_extra_pool.get("resets_at")
        ep_passed = bool(isinstance(ep_rst, (int, float)) and ep_rst > 0 and now >= float(ep_rst))
        ep_rem, ep_used_f, ep_rem_f = _pct_pair(remaining=100.0 if ep_passed else float(codex_extra_pool["rem"]))
        ep_rst_s = T("（リセット済み）", " (reset)") if ep_passed else (
            T(f"（{fmt_jst(ep_rst)} に戻る）", f" (resets {fmt_jst(ep_rst)})") if ep_rst else ""
        )
        ep_name = codex_extra_pool["name"]
        ep_parts = [_used_note(ep_used_f)]
        if rec_note:
            ep_parts.append(rec_note)
        else:
            ep_parts.append(T(f"24時間 {fmt_tokens(tok_24h)} トークン", f"24h {fmt_tokens(tok_24h)} tokens"))
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": with_stale_sub(ep_name[:6], is_stale and not ep_passed),
            "mode": "percent",
            "percent": ep_rem,
            "used_percent": ep_used_f,
            "remaining_percent": ep_rem_f,
            "center": f"{ep_rem}%",
            "status": rem_status(ep_rem),
            "stale": is_stale and not ep_passed,
            "tip1": T(f"Codex{plan_tag}  別枠({ep_name}) 残り {_fmt_pct(ep_rem_f)}{ep_rst_s}", f"Codex{plan_tag}  Pool({ep_name}): {_fmt_pct(ep_rem_f)} left{ep_rst_s}"),
            "tip2": SEP.join(ep_parts) + CLICK,
        })
    else:
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": T("残クレなし", "No credits"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "—",
            "status": "none",
            "tip1": T(f"Codex{plan_tag}  追加クレジット・月間枠なし", f"Codex{plan_tag}  No extra credits or monthly limit"),
            "tip2": T(f"24時間 {fmt_tokens(tok_24h)} トークン", f"24h {fmt_tokens(tok_24h)} tokens") + CLICK,
        })

    res = {"id": "codex", "label": "Codex", "views": views}
    if plan_type:
        res["plan"] = plan_type
    if plan_label:
        res["plan_label"] = plan_label
    return res


def gemini_model_rates(model):
    """Antigravity / Gemini モデルの100万トークンあたり目安単価（入力, キャッシュ読込, 出力 USD）。世代番号に依存しない。"""
    m = str(model or "").lower()
    if "opus" in m:
        return (5.0, 0.50, 25.0)
    if "sonnet" in m:
        return (3.0, 0.30, 15.0)
    if "haiku" in m:
        return (1.0, 0.10, 5.0)
    if re.search(r"(?:^|[-_/\s])(?:flash-lite|lite|mini|nano)(?:$|[-_/\s])", m):
        return (0.15, 0.015, 0.60)
    if "flash" in m:
        return (0.30, 0.03, 2.50)
    if "hydrogen" in m or "argon" in m:
        return (1.25, 0.125, 10.0)
    if "carbon" in m or "ultra" in m:
        return (4.0, 0.20, 20.0)
    if "gpt-" in m or "codex" in m:
        return (2.5, 0.25, 10.0)
    # neon / pro 系の既定（Gemini Pro/Neon 目安単価）
    return (3.0, 0.15, 15.0)


def _gemini_transcript_paths():
    """Antigravity（CLI・T3 Code 経由の両方）の会話ログ transcript.jsonl を重複なしで返す。"""
    pats = [
        os.path.join(HOME, ".gemini", "antigravity*", "brain", "*", ".system_generated", "logs", "transcript.jsonl"),
        os.path.join(HOME, ".t3", "userdata", "providers", "antigravity", "*", "antigravity-acp", "brain", "*", ".system_generated", "logs", "transcript.jsonl"),
    ]
    seen = set()
    out = []
    for pat in pats:
        for fp in glob.glob(pat):
            rp = os.path.realpath(fp)
            if rp not in seen:
                seen.add(rp)
                out.append(fp)
    return out


def _gemini_log_paths():
    """Antigravity（CLI・T3 Code 経由の両方）の実行ログを重複なしで返す。"""
    pats = [
        os.path.join(HOME, ".gemini", "antigravity*", "log", "*.log"),
        os.path.join(HOME, ".t3", "userdata", "providers", "antigravity", "*", "antigravity-acp", "log", "*.log"),
    ]
    seen = set()
    out = []
    for pat in pats:
        for fp in glob.glob(pat):
            rp = os.path.realpath(fp)
            if rp not in seen:
                seen.add(rp)
                out.append(fp)
    return out


_GEMINI_429_RE = re.compile(
    r"^E(\d{2})(\d{2}) (\d{2}):(\d{2}):(\d{2})\.\d+.*Individual quota reached.*Resets in ((?:\d+d)?(?:\d+h)?(?:\d+m)?(?:\d+s)?)"
)


def _parse_duration_sec(s):
    """'2h24m35s' のような残り時間表記を秒数に変換する。"""
    if not s:
        return None
    total = 0
    for val, unit in re.findall(r"(\d+)([dhms])", s):
        n = int(val)
        if unit == "d":
            total += n * 86400
        elif unit == "h":
            total += n * 3600
        elif unit == "m":
            total += n * 60
        elif unit == "s":
            total += n
    return total if total > 0 else None


def _collect_gemini_quota_resets(now, cache):
    """Antigravity の実行ログから 429 枠切れのリセット確定時刻を拾う。
    戻り値: (active_reset_ts or None, sorted known_reset_ts list)"""
    cutoff = now - 36 * 3600
    log_cache = cache.setdefault("gemini_429_v1", {})
    active_keys = set()
    pairs = []

    for fp in _gemini_log_paths():
        try:
            st = os.stat(fp)
        except Exception:
            continue
        if st.st_mtime < cutoff:
            continue
        active_keys.add(fp)
        sig = f"{int(st.st_mtime)}:{st.st_size}"
        ent = log_cache.get(fp)
        if isinstance(ent, dict) and ent.get("sig") == sig:
            rows = ent.get("rows") or []
        else:
            rows = []
            year = datetime.fromtimestamp(st.st_mtime).year
            try:
                with open(fp, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if "Individual quota reached" not in line or "Resets in" not in line:
                            continue
                        m = _GEMINI_429_RE.match(line)
                        if not m:
                            continue
                        mo, dy, hh, mm, ss = (int(m.group(i)) for i in range(1, 6))
                        dur = _parse_duration_sec(m.group(6))
                        if not dur:
                            continue
                        try:
                            dt = datetime(year, mo, dy, hh, mm, ss)
                            if dt.timestamp() > now + 86400:
                                dt = datetime(year - 1, mo, dy, hh, mm, ss)
                            log_ts = dt.timestamp()
                            rows.append([log_ts, log_ts + dur])
                        except Exception:
                            continue
            except Exception:
                pass
            log_cache[fp] = {"sig": sig, "rows": rows}
        for log_ts, reset_ts in rows:
            pairs.append((float(log_ts), float(reset_ts)))

    for k in list(log_cache.keys()):
        if k not in active_keys:
            del log_cache[k]

    if not pairs:
        return None, None, []

    pairs.sort(key=lambda x: x[0])
    active_reset = None
    active_429_at = None
    for log_ts, reset_ts in pairs:
        if reset_ts > now:
            active_reset = reset_ts
            active_429_at = log_ts

    # 同じ枠の複数429（数秒の揺れ）を1つの確定リセット時刻にまとめる
    raw_resets = sorted(r for _, r in pairs)
    known = []
    for r in raw_resets:
        if known and abs(r - known[-1]) <= 600:
            known[-1] = r
        else:
            known.append(r)
    return active_reset, active_429_at, known


def _compute_gemini_5h_window(events, now, known_resets):
    """Gemini の5時間枠を固定5時間ブロック（使い始めた瞬間から5時間後にリセット）で集計する。
    429ログから得た確定リセット時刻があれば終了時刻をそこに合わせる。"""
    five_h = 5 * 3600
    events_sorted = sorted(events, key=lambda x: x[0])
    win_start = None
    win_end = None
    u5 = 0.0
    t5 = 0

    for ts, usd, tok in events_sorted:
        if win_start is None or ts >= win_end:
            win_start = ts
            win_end = ts + five_h
            u5 = 0.0
            t5 = 0
            for r in known_resets:
                if win_start < r <= win_end + 600:
                    win_end = r
                    break
        u5 += usd
        t5 += tok

    if win_start is None or now >= win_end:
        return {"active": False, "win_start": None, "win_end": None, "usd": 0.0, "tok": 0}
    return {"active": True, "win_start": win_start, "win_end": win_end, "usd": u5, "tok": t5}


# Gemini / Google AI プラン別の目安上限（USD 換算。公式 /usage が取れないときのフォールバック用）
GEMINI_PLAN_ORDER = ("free", "plus", "pro", "ultra")
GEMINI_PLANS = {
    "free":  {"label": "Google AI Free",  "5h": 6.0,   "week": 15.0,  "month": 50.0},
    "plus":  {"label": "Google AI Plus",  "5h": 12.0,  "week": 32.0,  "month": 100.0},
    "pro":   {"label": "Google AI Pro",   "5h": 25.0,  "week": 65.0,  "month": 200.0},
    "ultra": {"label": "Google AI Ultra", "5h": 125.0, "week": 325.0, "month": 1000.0},
}
GEMINI_PLAN_ALIASES = {
    "free": "free",
    "google_ai_free": "free",
    "plus": "plus",
    "google_ai_plus": "plus",
    "pro": "pro",
    "google_ai_pro": "pro",
    "20": "pro",
    "ultra": "ultra",
    "google_ai_ultra": "ultra",
    "ultra5": "ultra",
    "ultra5x": "ultra",
    "ultra_5x": "ultra",
    "5x": "ultra",
    "100": "ultra",
    "ultra20": "ultra",
    "ultra20x": "ultra",
    "ultra_20x": "ultra",
    "20x": "ultra",
    "200": "ultra",
}


def _find_agy_bin():
    for cand in (
        os.environ.get("AIUSAGE_AGY_BIN"),
        os.environ.get("AOS_AGY_BIN"),
        os.path.join(HOME, ".local", "bin", "agy"),
        shutil.which("agy"),
    ):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


_ANSI_ESCAPE_RE = re.compile(
    r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[()][0-9A-Za-z]|\x1b[=>]"
)


_AGY_WEEK_HDR_RE = re.compile(r"(?:\b(?:weekly|7[- ]?day)\b|週間)[^\n]{0,30}(?:limit|quota|remaining|枠)", re.I)
_AGY_SHORT_HDR_RE = re.compile(r"(?:\b(?:five[- ]?hour|5[- ]?hour|5h|daily|24[- ]?hour|24h|hourly|1[- ]?hour)\b|5時間|1日|24時間)[^\n]{0,30}(?:limit|quota|remaining|枠)", re.I)
_AGY_GROUP_HDR_RE = re.compile(r"(?m)^\s*([A-Z][A-Z0-9 /&+\-]{2,40}\s+MODELS)\s*$")


def _parse_agy_quota_block(block, now):
    """Models & Quota の1グループ分から 週間 / 短期（5時間・日次等）の残り%とリセット時刻をゆるく抜く。"""
    def _extract(sub):
        if not sub:
            return None, None
        m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", sub)
        rem = max(0.0, min(100.0, float(m_pct.group(1)))) if m_pct else None
        m_rst = re.search(r"(?:refreshes?|resets?)\s+in\s+([0-9dhms ]+)", sub, re.I)
        resets_at = None
        if m_rst:
            dur = _parse_duration_sec(m_rst.group(1).strip())
            if dur:
                resets_at = now + dur
        return rem, resets_at

    mw = _AGY_WEEK_HDR_RE.search(block)
    m5 = _AGY_SHORT_HDR_RE.search(block)
    idx_w = mw.start() if mw else -1
    idx_5 = m5.start() if m5 else -1
    w_sub = ""
    h5_sub = ""
    if idx_w >= 0:
        end_w = idx_5 if idx_5 > idx_w else len(block)
        w_sub = block[idx_w:end_w]
    if idx_5 >= 0:
        end_5 = idx_w if idx_w > idx_5 else len(block)
        h5_sub = block[idx_5:end_5]
    w_rem, w_rst = _extract(w_sub)
    h5_rem, h5_rst = _extract(h5_sub)
    return w_rem, w_rst, h5_rem, h5_rst


def _parse_agy_usage_output(raw_text, now):
    """Antigravity CLI (`agy`) の `/usage` 画面出力から公式の残り%・リセット時刻・プラン名・全グループを抜く。"""
    if not raw_text:
        return None
    clean = _ANSI_ESCAPE_RE.sub(" ", raw_text)
    clean = re.sub(r"[ \t]+", " ", clean)
    vt_text = "\n".join(_render_vt100(raw_text, rows=65, cols=120))

    plan_name = None
    for src in (vt_text, clean):
        m_plan = re.search(r"[^\s@]+@[^\s@]+\s+\(([^()\r\n]{2,40})\)", src)
        if m_plan:
            plan_name = m_plan.group(1).strip()
            break
        m_plan2 = re.search(r"\(((?:Google AI|Gemini|Antigravity)[^()\r\n]{1,35})\)", src, re.I)
        if m_plan2:
            plan_name = m_plan2.group(1).strip()
            break

    def _extract_from(src):
        idx_tail = src.find("Within each group")
        body = src[:idx_tail] if idx_tail >= 0 else src

        # 汎用セクション分割: "GEMINI MODELS", "CLAUDE AND GPT MODELS", 将来の第3・第4グループも全部拾う
        matches = list(_AGY_GROUP_HDR_RE.finditer(body))
        sections = []
        if matches:
            for k, m in enumerate(matches):
                start = m.start()
                end = matches[k + 1].start() if k + 1 < len(matches) else len(body)
                sections.append((m.group(1).strip(), body[start:end]))
        else:
            # 改行が潰れた clean 用のフォールバック（既知見出し＋汎用 MODELS 見出し）
            inline_matches = list(re.finditer(r"\b((?:GEMINI|CLAUDE(?:\s+AND\s+GPT)?|THIRD[- ]PARTY|OTHER|VIDEO|IMAGE|[A-Z0-9]{2,15}(?:\s+[A-Z0-9&+/]{2,15}){0,3})\s+MODELS)\b", body))
            for k, m in enumerate(inline_matches):
                start = m.start()
                end = inline_matches[k + 1].start() if k + 1 < len(inline_matches) else len(body)
                sections.append((m.group(1).strip(), body[start:end]))

        if not sections:
            # 見出し名が大きく変わっても、Weekly / Five Hour の枠自体があればメイン枠として拾う
            g_w_rem, g_w_rst, g_5_rem, g_5_rst = _parse_agy_quota_block(body, now)
            if g_w_rem is None and g_5_rem is None:
                return None
            return {
                "at": now,
                "plan_name": plan_name,
                "gemini_5h_rem": g_5_rem,
                "gemini_5h_resets_at": g_5_rst,
                "gemini_week_rem": g_w_rem,
                "gemini_week_resets_at": g_w_rst,
                "cg_5h_rem": None,
                "cg_5h_resets_at": None,
                "cg_week_rem": None,
                "cg_week_resets_at": None,
                "extra_groups": [],
            }

        g_w_rem = g_w_rst = g_5_rem = g_5_rst = None
        extra_groups = []
        for gname, gblock in sections:
            w_rem, w_rst, h5_rem, h5_rst = _parse_agy_quota_block(gblock, now)
            if w_rem is None and h5_rem is None:
                continue
            if "GEMINI" in gname.upper() and g_w_rem is None and g_5_rem is None:
                g_w_rem, g_w_rst, g_5_rem, g_5_rst = w_rem, w_rst, h5_rem, h5_rst
            else:
                short_name = re.sub(r"\s+MODELS$", "", gname, flags=re.I).strip().title()
                short_name = re.sub(r"\s+And\s+Gpt\b", "・GPT", short_name)
                short_name = re.sub(r"\s+And\s+", "・", short_name)
                extra_groups.append({
                    "name": short_name,
                    "week_rem": w_rem,
                    "week_resets_at": w_rst,
                    "five_rem": h5_rem,
                    "five_resets_at": h5_rst,
                })

        if g_w_rem is None and g_5_rem is None:
            return None

        # 既存互換のため最も残りが少ない別枠を cg_* フィールドにも代表格納する
        def _eg_min(eg):
            vals = [v for v in (eg.get("week_rem"), eg.get("five_rem")) if isinstance(v, (int, float))]
            return min(vals) if vals else 101.0

        extra_groups.sort(key=_eg_min)
        top_eg = extra_groups[0] if extra_groups else None
        return {
            "at": now,
            "plan_name": plan_name,
            "gemini_5h_rem": g_5_rem,
            "gemini_5h_resets_at": g_5_rst,
            "gemini_week_rem": g_w_rem,
            "gemini_week_resets_at": g_w_rst,
            "cg_5h_rem": top_eg["five_rem"] if top_eg else None,
            "cg_5h_resets_at": top_eg["five_resets_at"] if top_eg else None,
            "cg_week_rem": top_eg["week_rem"] if top_eg else None,
            "cg_week_resets_at": top_eg["week_resets_at"] if top_eg else None,
            "extra_groups": extra_groups,
        }

    # VT100 再構築画面を優先し、取りこぼした項目だけ生ストリーム側で補完する
    vt_res = _extract_from(vt_text)
    cl_res = _extract_from(clean)
    if vt_res and cl_res:
        merged = dict(vt_res)
        for k, v in cl_res.items():
            if k == "extra_groups":
                if len(v or []) > len(merged.get(k) or []):
                    merged[k] = v
            elif merged.get(k) is None and v is not None:
                merged[k] = v
        return merged
    return vt_res or cl_res


def _find_agy_trusted_cwd():
    """agy が追加の信頼確認を出さずに開ける、既存の信頼済みフォルダを1つ選ぶ。"""
    settings_path = os.path.join(HOME, ".gemini", "antigravity-cli", "settings.json")
    try:
        with open(settings_path, encoding="utf-8") as f:
            st = json.load(f)
        for p in st.get("trustedWorkspaces") or []:
            if isinstance(p, str) and os.path.isdir(p):
                return p
    except Exception:
        pass
    last_conv = os.path.join(HOME, ".gemini", "antigravity-cli", "cache", "last_conversations.json")
    try:
        with open(last_conv, encoding="utf-8") as f:
            lc = json.load(f)
        if isinstance(lc, dict):
            for p in lc.keys():
                if isinstance(p, str) and os.path.isdir(p) and "/tmp" not in p and "antigravity-tmp" not in p:
                    return p
    except Exception:
        pass
    return BASE


def _probe_gemini_usage(now, cache, cfg, force=False):
    """公式 CLI (`agy`) の `/usage` 画面を PTY で読み、公式の 5時間/週間 残り% を取得する（既定5分キャッシュ）。"""
    if cfg.get("gemini_usage_official") is False or pty is None:
        return None

    c = cache.get("gemini_official_usage_v1") or {}
    cached_data = c.get("data") if isinstance(c.get("data"), dict) else None
    interval = max(60, int(cfg.get("gemini_usage_interval_sec") or 300))

    if not force and cached_data and c.get("at"):
        rst_passed = False
        for rk in ("gemini_5h_resets_at", "gemini_week_resets_at", "cg_5h_resets_at", "cg_week_resets_at"):
            rv = cached_data.get(rk)
            if isinstance(rv, (int, float)) and rv > 0 and now >= rv:
                rst_passed = True
                break
        if not rst_passed and (now - float(c["at"])) < interval:
            return cached_data

    if not force and c.get("retry_after") and now < float(c["retry_after"]):
        if cached_data and c.get("at") and (now - float(c["at"])) < 3600:
            return cached_data
        return None

    agy = _find_agy_bin()
    if not agy:
        cache["gemini_official_usage_v1"] = {**c, "retry_after": now + 600}
        return cached_data if (cached_data and c.get("at") and (now - float(c["at"])) < 3600) else None

    master = None
    proc = None
    buf = b""
    try:
        master, slave = pty.openpty()
        _set_pty_winsize(slave, 65, 120)
        env = os.environ.copy()
        env["TERM"] = "xterm-256color"
        env["COLUMNS"] = "120"
        env["LINES"] = "65"
        env["AGY_BARE"] = "1"
        proc = subprocess.Popen(
            [agy],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            cwd=_find_agy_trusted_cwd(),
            close_fds=True,
            start_new_session=True,
        )
        os.close(slave)

        t0 = time.time()
        deadline = t0 + 20.0
        sent = 0
        t_sent = 0.0
        t_ready = None
        t_not_signed = None
        while time.time() < deadline:
            r, _, _ = select.select([master], [], [], 0.1)
            if r:
                try:
                    chunk = os.read(master, 65536)
                    if not chunk:
                        break
                    buf += chunk
                except OSError:
                    break
            txt = _ANSI_ESCAPE_RE.sub(" ", buf.decode("utf-8", errors="ignore"))
            if "Do you trust the contents" in txt:
                break
            if sent == 0:
                has_plan_banner = bool(re.search(r"\((?:Google AI|Gemini|Antigravity)[^()\r\n]{1,35}\)", txt, re.I))
                has_account = bool(re.search(r"[^\s@]+@[^\s@]+\.[^\s@]+", txt))
                if "? for shortcuts" in txt or "esc to dismiss" in txt:
                    if t_ready is None:
                        t_ready = time.time()
                    # ログイン完了後に描かれる公式プラン名バナーが出るまで最大 3.0 秒待ってから /usage を送る
                    if has_plan_banner or (time.time() - t_ready) >= 3.0:
                        time.sleep(0.15)
                        os.write(master, b"/usage")
                        time.sleep(0.2)
                        os.write(master, b"\r")
                        sent = 1
                        t_sent = time.time()
                elif "not signed in" in txt.lower() and "signing in" not in txt.lower() and not has_account and not has_plan_banner:
                    # agy は起動直後に一瞬だけ "not signed in" を描いてから自動ログインするため、5秒以上変わらなければ未ログインとみなす
                    if t_not_signed is None:
                        t_not_signed = time.time()
                    elif (time.time() - t_not_signed) >= 5.0:
                        break
            else:
                has_gem = "GEMINI MODELS" in txt and "Five Hour Limit Remaining" in txt
                # 下部の CLAUDE AND GPT MODELS（5時間枠・フッター）まで描き終わるのを待つ
                has_tail = (
                    "Within each group" in txt
                    or ("CLAUDE AND GPT MODELS" in txt and (txt.count("%") >= 4 or "Disabled:" in txt))
                    or (has_gem and (time.time() - t_sent) > 3.0 and txt.count("%") >= 2)
                )
                if has_gem and has_tail:
                    end2 = time.time() + 0.35
                    while time.time() < end2:
                        r2, _, _ = select.select([master], [], [], 0.05)
                        if r2:
                            try:
                                c2 = os.read(master, 65536)
                                if not c2:
                                    break
                                buf += c2
                            except OSError:
                                break
                    break
    except Exception:
        pass
    finally:
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                pass
            try:
                proc.wait(timeout=0.8)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait(timeout=0.5)
                except Exception:
                    pass
        if master is not None:
            try:
                os.close(master)
            except Exception:
                pass

    raw_out = buf.decode("utf-8", errors="ignore")
    parsed = _parse_agy_usage_output(raw_out, now)
    if parsed:
        cache["gemini_official_usage_v1"] = {"at": now, "data": parsed, "parse_error": False}
        return parsed

    saw_quota_screen = ("quota" in raw_out.lower() or "limit" in raw_out.lower() or "%" in raw_out) and len(raw_out) > 200
    cache["gemini_official_usage_v1"] = {**c, "retry_after": now + 300, "parse_error": bool(saw_quota_screen)}
    if cached_data and c.get("at") and (now - float(c["at"])) < 3600:
        return cached_data
    return None


def _probe_gemini_plan(now, cache, force=False):
    """公式 CLI の `agy models` から現在の Google AI プランを推定する（30分キャッシュ・世代番号に依存しない）。"""
    c = cache.get("gemini_plan_probe_v1") or {}
    if not force and c.get("plan") in GEMINI_PLANS:
        ttl = 300 if c.get("fallback") else 1800
        if c.get("at") and (now - float(c["at"])) < ttl:
            return c["plan"]

    agy = _find_agy_bin()
    if not agy:
        plan = c.get("plan") if c.get("plan") in GEMINI_PLANS else "pro"
        cache["gemini_plan_probe_v1"] = {"at": now, "plan": plan, "fallback": True}
        return plan

    try:
        r = subprocess.run([agy, "models"], capture_output=True, text=True, timeout=18)
        txt = ((r.stdout or "") + "\n" + (r.stderr or "")).lower()
        detected = None
        if r.returncode == 0 and txt.strip():
            # 世代番号（gemini-4-* / gemini-5-* / g1-* / g2-* 等）が変わっても追従できるよう名称パターンで判定
            if re.search(r"(?:gemini-\d[\w.-]*carbon|g\d+-ultra|orchestrator-ultra|\bcarbon\b|google ai ultra)", txt):
                detected = "ultra"
            elif re.search(r"(?:gemini-\d[\w.-]*(?:neon|pro)|g\d+-pro|\bneon\b|google ai pro)", txt):
                detected = "pro"
            elif re.search(r"(?:gemini-\d[\w.-]*(?:hydrogen|plus)|google ai plus|\bhydrogen\b)", txt):
                detected = "plus"
            elif "gemini" in txt:
                detected = "free"
        if detected:
            cache["gemini_plan_probe_v1"] = {"at": now, "plan": detected, "fallback": False}
            return detected
    except Exception:
        pass

    plan = c.get("plan") if c.get("plan") in GEMINI_PLANS else "pro"
    cache["gemini_plan_probe_v1"] = {"at": now, "plan": plan, "fallback": True}
    return plan


def _resolve_gemini_plan(now, cfg, cache, u5, active_reset, force_plan=False):
    raw = str(cfg.get("gemini_plan") or "auto").strip().lower().replace("-", "_").replace(" ", "_")
    alias = GEMINI_PLAN_ALIASES.get(raw)
    if alias in GEMINI_PLANS:
        plan_key = alias
        plan_mode = "manual"
    else:
        plan_key = _probe_gemini_plan(now, cache, force=force_plan)
        plan_mode = "auto"
        # 429 枠切れしていないのに現プランの5時間目安を大きく超えて動いている場合は上位プランへ自動格上げ
        if active_reset is None and u5 > GEMINI_PLANS[plan_key]["5h"] * 1.25:
            idx = GEMINI_PLAN_ORDER.index(plan_key)
            for cand in GEMINI_PLAN_ORDER[idx + 1:]:
                plan_key = cand
                if u5 <= GEMINI_PLANS[cand]["5h"] * 1.25:
                    break
        # 逆に、現プランの半分未満の消費で 429 枠切れした場合はダウングレードを自動検知して下位プランへ引き下げ
        elif active_reset is not None and u5 > 0.5 and u5 < GEMINI_PLANS[plan_key]["5h"] * 0.5:
            idx = GEMINI_PLAN_ORDER.index(plan_key)
            for cand in reversed(GEMINI_PLAN_ORDER[:idx]):
                plan_key = cand
                if u5 >= GEMINI_PLANS[cand]["5h"] * 0.5:
                    break

    spec = GEMINI_PLANS[plan_key]
    def _cap(cfg_key, default_val):
        v = cfg.get(cfg_key)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
        return float(default_val)

    cap_5h = _cap("gemini_5h_usd", spec["5h"])
    cap_w = _cap("gemini_week_usd", spec["week"])
    cap_m = _cap("gemini_month_usd", spec["month"])
    return plan_key, plan_mode, spec["label"], cap_5h, cap_w, cap_m


def collect_gemini(now, cfg, cache=None, force_plan=False, official_override=_UNSET, skip_probe=False):
    if cache is None:
        cache = {}

    official = _probe_gemini_usage(now, cache, cfg, force=force_plan) if official_override is _UNSET else official_override
    has_official = bool(official and (official.get("gemini_5h_rem") is not None or official.get("gemini_week_rem") is not None))

    cutoff_7d = now - 7 * 86400
    cutoff_5h_scan = now - 6 * 3600
    if official and official.get("gemini_5h_resets_at"):
        off_5h_start = float(official["gemini_5h_resets_at"]) - 5 * 3600
        cutoff_5h_scan = min(cutoff_5h_scan, off_5h_start - 300)
    else:
        off_5h_start = None

    # 1. Antigravity の会話ログ（超軽量配列キャッシュ gemini_tx_v3：短いキー＋配列圧縮でサイズを約1/5以下へ削減）
    tx_cache = cache.setdefault("gemini_tx_v3", {})
    cache.pop("gemini_tx_v1", None)
    cache.pop("gemini_tx_v2", None)
    snap = cache.get("gemini_tx_snap")
    use_snap = (
        has_official
        and not force_plan
        and isinstance(snap, dict)
        and snap.get("at")
        and (now - float(snap["at"])) < 300
        and snap.get("off_5h_start") == (int(off_5h_start) if off_5h_start else None)
    )

    t5 = t7 = 0
    u5 = u7 = 0.0
    events_recent = []
    latest_ev_ts = 0.0

    if use_snap:
        t5 = int(snap.get("t5") or 0)
        t7 = int(snap.get("t7") or 0)
        u5 = float(snap.get("u5") or 0.0)
        u7 = float(snap.get("u7") or 0.0)
        latest_ev_ts = float(snap.get("latest_ev_ts") or 0.0)
    else:
        active_keys = set()
        for fp in _gemini_transcript_paths():
            try:
                st = os.stat(fp)
            except Exception:
                continue
            if st.st_mtime < cutoff_7d:
                continue
            fk = hashlib.md5(fp.encode("utf-8", errors="ignore")).hexdigest()[:12]
            active_keys.add(fk)
            is_recent_file = st.st_mtime >= cutoff_5h_scan
            sig = f"{int(st.st_mtime)}:{st.st_size}"
            ent = tx_cache.get(fk)
            # 配列形式 [sig, tok, usd, max_ts]（直近6時間以内のみ5要素目に rows）で巨大化を防ぐ
            if isinstance(ent, list) and len(ent) >= 4 and ent[0] == sig and (not is_recent_file or len(ent) >= 5):
                if not is_recent_file and len(ent) >= 5:
                    ent = ent[:4]
                    tx_cache[fk] = ent
            else:
                f_tok = 0
                f_usd = 0.0
                f_max_ts = 0.0
                rows = []
                try:
                    with open(fp, encoding="utf-8", errors="ignore") as f:
                        for line in f:
                            if "_tokens" not in line:
                                continue
                            try:
                                d = json.loads(line)
                            except Exception:
                                continue
                            it = int(d.get("input_tokens") or 0)
                            ct = int(d.get("cache_read_tokens") or 0)
                            ot = int(d.get("output_tokens") or 0)
                            tok = it + ct + ot
                            if tok <= 0:
                                continue
                            ts = parse_iso(d.get("created_at"))
                            if ts is None or ts < cutoff_7d:
                                continue
                            ri, rc, ro = gemini_model_rates(d.get("model"))
                            usd = (it * ri + ct * rc + ot * ro) / 1_000_000.0
                            f_tok += tok
                            f_usd += usd
                            if ts > f_max_ts:
                                f_max_ts = ts
                            if is_recent_file and ts >= cutoff_5h_scan:
                                rows.append([round(ts, 1), round(usd, 5), tok])
                except Exception:
                    pass
                ent = [sig, f_tok, round(f_usd, 4), round(f_max_ts, 1)]
                if is_recent_file:
                    ent.append(rows)
                tx_cache[fk] = ent

            t7 += int(ent[1] or 0)
            u7 += float(ent[2] or 0.0)
            mts = float(ent[3] or 0.0)
            if mts > latest_ev_ts:
                latest_ev_ts = mts
            if is_recent_file and len(ent) >= 5:
                for ts_r, usd_r, tok_r in (ent[4] or []):
                    events_recent.append((ts_r, usd_r, tok_r))

        for k in list(tx_cache.keys()):
            if k not in active_keys:
                del tx_cache[k]

        win_5h_cut = off_5h_start if off_5h_start is not None else (now - 5 * 3600)
        if has_official:
            t5 = sum(tok for ts, _, tok in events_recent if ts >= win_5h_cut)
            u5 = sum(usd for ts, usd, _ in events_recent if ts >= win_5h_cut)
            cache["gemini_tx_snap"] = {
                "at": now,
                "off_5h_start": int(off_5h_start) if off_5h_start else None,
                "t5": t5,
                "t7": t7,
                "u5": round(u5, 4),
                "u7": round(u7, 4),
                "latest_ev_ts": latest_ev_ts,
            }

    # 公式 /usage が取れているときは 2,000件超の 429 ログ走査をスキップして軽量化する
    active_reset = None
    active_429_at = None
    known_resets = []
    win = {"active": False, "win_start": off_5h_start, "win_end": None, "usd": u5, "tok": t5}
    if not has_official:
        active_reset, active_429_at, known_resets = _collect_gemini_quota_resets(now, cache)
        if active_reset is not None and active_429_at is not None and latest_ev_ts > active_429_at + 10:
            # 429 枠切れのあとに正常な応答が返っている（プラン変更等で解除済み）
            active_reset = None
        win = _compute_gemini_5h_window(events_recent, now, known_resets)
        u5 = win["usd"]
        t5 = win["tok"]
    else:
        _mark_cache_deleted(cache, "gemini_429_v1")

    win_start = off_5h_start if off_5h_start is not None else win["win_start"]
    win_end = win["win_end"]

    cached_pl_ent = cache.get("gemini_plan_probe_v1") or {}
    cached_pl = cached_pl_ent.get("plan") if isinstance(cached_pl_ent, dict) else None
    raw_cfg_plan = str(cfg.get("gemini_plan") or "auto").strip().lower().replace("-", "_").replace(" ", "_")
    manual_plan_alias = GEMINI_PLAN_ALIASES.get(raw_cfg_plan)

    if official and official.get("plan_name"):
        pname = official["plan_name"]
        pl = pname.lower()
        if "ultra" in pl:
            plan_key = "ultra"
        elif "pro" in pl:
            plan_key = "pro"
        elif "plus" in pl:
            plan_key = "plus"
        elif "free" in pl:
            plan_key = "free"
        else:
            plan_key = "pro"
        plan_mode = "official"
        plan_label = pname
        # 公式バナーから判明したプランをキャッシュにも保存し、次回バナー未取得時に直列 agy models を避ける
        cache["gemini_plan_probe_v1"] = {"at": now, "plan": plan_key, "fallback": False}
        spec = GEMINI_PLANS[plan_key]
        cap_5h = float(cfg.get("gemini_5h_usd") or spec["5h"])
        cap_w = float(cfg.get("gemini_week_usd") or spec["week"])
        cap_m = float(cfg.get("gemini_month_usd") or spec["month"])
    elif has_official and (manual_plan_alias in GEMINI_PLANS or cached_pl in GEMINI_PLANS):
        # 公式 /usage の残量自体は取れているため、高負荷時に重い agy models を直列で追い打ちしない
        plan_key = manual_plan_alias if manual_plan_alias in GEMINI_PLANS else cached_pl
        plan_mode = "manual" if manual_plan_alias in GEMINI_PLANS else "official"
        spec = GEMINI_PLANS[plan_key]
        plan_label = spec["label"]
        cap_5h = float(cfg.get("gemini_5h_usd") or spec["5h"])
        cap_w = float(cfg.get("gemini_week_usd") or spec["week"])
        cap_m = float(cfg.get("gemini_month_usd") or spec["month"])
    elif skip_probe:
        plan_key = cached_pl if cached_pl in GEMINI_PLANS else "pro"
        plan_mode = "auto"
        spec = GEMINI_PLANS[plan_key]
        plan_label = spec["label"]
        cap_5h = float(cfg.get("gemini_5h_usd") or spec["5h"])
        cap_w = float(cfg.get("gemini_week_usd") or spec["week"])
        cap_m = float(cfg.get("gemini_month_usd") or spec["month"])
    else:
        plan_key, plan_mode, plan_label, cap_5h, cap_w, cap_m = _resolve_gemini_plan(
            now, cfg, cache, u5, active_reset, force_plan=force_plan
        )

    if official:
        plan_mode = "official"
    plan_tag = f" ({plan_label}" + (
        T("・公式)", " · official)") if official else (T("・自動)", " · auto)") if plan_mode == "auto" else ")")
    )
    est_tag = f" ({plan_label}" + (T("・目安)", " · est.)") if official else (T("・自動)", " · auto)") if plan_mode == "auto" else ")"))
    plan_hint = T("••• からプラン変更可", "change plan in ••• menu")

    # 2. Optional local Gemini usage log & official Gemini CLI (@google/gemini-cli) sessions
    gp = os.path.join(_external_usage_dir(), "gemini-usage.jsonl")
    for line in read_tail_lines(gp, max_bytes=2_000_000):
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        ts = parse_iso(r.get("at"))
        if ts is None or ts < cutoff_7d:
            continue
        t = r.get("tokens")
        if isinstance(t, dict):
            it = int(t.get("input") or 0)
            ct = int(t.get("cache_read") or 0)
            ot = int(t.get("output") or 0)
            tok = it + ct + ot
            t7 += tok
            if win_start is not None and ts >= win_start:
                t5 += tok

    gcli = _collect_official_gemini_cli_usage(now)
    t5 += gcli["tok_5h"]
    t7 += gcli["tok_7d"]
    if not official and not active_reset and gcli["has_cli"] and u5 == 0.0 and u7 == 0.0:
        daily_cap = max(1, int(cfg.get("gemini_cli_daily_limit") or 1000))
        req_24h = gcli["req_24h"]
        rem_d, used_d_f, rem_d_f = _pct_pair(used=(req_24h / float(daily_cap)) * 100.0)
        cli_tag = " (Gemini CLI)"
        view_day = {
            "key": "5h",
            "slot": "5h",
            "sub": T("本日", "Today"),
            "mode": "percent",
            "percent": rem_d,
            "used_percent": used_d_f,
            "remaining_percent": rem_d_f,
            "center": f"{rem_d}%",
            "status": rem_status(rem_d),
            "tip1": T(
                f"Gemini{cli_tag}  本日 残り {_fmt_pct(rem_d_f)}（{req_24h} / {daily_cap} 回）",
                f"Gemini{cli_tag}  Today: {_fmt_pct(rem_d_f)} left ({req_24h} / {daily_cap} reqs)",
            ),
            "tip2": _used_note(used_d_f) + SEP + T(
                f"24時間 {fmt_tokens(gcli['tok_24h'])} トークン・上限は config.json で調整可",
                f"24h {fmt_tokens(gcli['tok_24h'])} tokens · adjust cap in config.json",
            ) + CLICK,
        }
        view_wk = {
            "key": "week",
            "slot": "week",
            "sub": T("7日", "7d"),
            "mode": "percent",
            "percent": rem_d,
            "used_percent": used_d_f,
            "remaining_percent": rem_d_f,
            "center": f"{rem_d}%",
            "status": rem_status(rem_d),
            "tip1": T(
                f"Gemini{cli_tag}  7日間 {gcli['req_7d']} 回（{fmt_tokens(gcli['tok_7d'])} トークン）",
                f"Gemini{cli_tag}  7d: {gcli['req_7d']} reqs ({fmt_tokens(gcli['tok_7d'])} tokens)",
            ),
            "tip2": _used_note(used_d_f) + SEP + T(
                f"本日 {req_24h} / {daily_cap} 回",
                f"Today {req_24h} / {daily_cap} reqs",
            ) + CLICK,
        }
        view_ex = {
            "key": "extra",
            "slot": "extra",
            "sub": T("トークン", "Tokens"),
            "mode": "tokens",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": fmt_tokens(gcli["tok_24h"]),
            "status": "info",
            "tip1": T(
                f"Gemini{cli_tag}  直近24時間 {fmt_tokens(gcli['tok_24h'])} トークン",
                f"Gemini{cli_tag}  Last 24h: {fmt_tokens(gcli['tok_24h'])} tokens",
            ),
            "tip2": T(
                f"7日間 {fmt_tokens(gcli['tok_7d'])} トークン（{gcli['req_7d']} 回）",
                f"7d {fmt_tokens(gcli['tok_7d'])} tokens ({gcli['req_7d']} reqs)",
            ) + CLICK,
        }
        return {
            "id": "gemini",
            "label": "Gemini",
            "plan": "cli",
            "plan_mode": "cli",
            "plan_label": "Gemini CLI",
            "views": [view_day, view_wk, view_ex],
        }

    off_at = official.get("at") if official else None
    rec_note = T(f"記録 {fmt_jst(off_at)}", f"recorded {fmt_jst(off_at)}") if off_at else ""
    off_stale, off_stale_str = stale_info(off_at, now)
    off_age_tag = T(f"・{off_stale_str}の記録", f" · {off_stale_str}") if off_stale else ""

    # 5時間ビュー: 公式 `/usage` が取れたら実測値を最優先、無いときだけ429ログ・固定5時間枠の推計
    if official and official.get("gemini_5h_rem") is not None:
        rst = official.get("gemini_5h_resets_at")
        rst_passed = bool(isinstance(rst, (int, float)) and rst > 0 and now >= float(rst))
        if rst_passed:
            rem_5h, used_f, rem_f = _pct_pair(remaining=100.0)
            rst_s = T("（リセット済み）", " (reset)")
        else:
            rem_5h, used_f, rem_f = _pct_pair(remaining=float(official["gemini_5h_rem"]))
            rst_s = T(f"（{fmt_jst(rst)} に戻る）", f" (resets {fmt_jst(rst)})") if rst else ""
        stale_5 = off_stale and not rst_passed
        age_5 = off_age_tag if stale_5 else ""
        pace5 = compute_pace_note(used_f, rst, 5 * 3600, now) if not rst_passed else None
        parts = [T(f"消費 {used_f:.1f}%", f"{used_f:.1f}% used"), T(f"5時間 {fmt_tokens(t5)}", f"5h {fmt_tokens(t5)} tokens")]
        if pace5:
            parts.append(pace5)
        if rec_note:
            parts.append(rec_note)
        view_5h = {
            "key": "5h",
            "slot": "5h",
            "sub": with_stale_sub(T("5時間", "5h"), stale_5),
            "mode": "percent",
            "percent": rem_5h,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem_5h}%",
            "status": rem_status(rem_5h),
            "stale": stale_5,
            "pace": pace5,
            "tip1": T(f"Gemini{plan_tag}  5時間 残り {rem_f:.1f}%{rst_s}{age_5}", f"Gemini{plan_tag}  5h: {rem_f:.1f}% left{rst_s}{age_5}"),
            "tip2": SEP.join(parts) + CLICK,
        }
    elif active_reset is not None:
        rst_s = T(f"（{fmt_jst(active_reset)} に戻る）", f" (resets {fmt_jst(active_reset)})")
        view_5h = {
            "key": "5h",
            "slot": "5h",
            "sub": T("5時間", "5h"),
            "mode": "percent",
            "percent": 0,
            "used_percent": 100.0,
            "remaining_percent": 0.0,
            "center": "0%",
            "status": "danger",
            "tip1": T(f"Gemini{plan_tag}  5時間 上限中{rst_s}", f"Gemini{plan_tag}  5h: Limit reached{rst_s}"),
            "tip2": _used_note(100.0) + SEP + T(f"消費 {fmt_tokens(t5)} トークン（目安 ${u5:.2f}・{plan_hint}）", f"{fmt_tokens(t5)} tokens used (est. ${u5:.2f} · {plan_hint})") + CLICK,
        }
    elif not win["active"]:
        view_5h = {
            "key": "5h",
            "slot": "5h",
            "sub": T("5時間", "5h"),
            "mode": "percent",
            "percent": 100,
            "used_percent": 0.0,
            "remaining_percent": 100.0,
            "center": "100%",
            "status": "ok",
            "tip1": T(f"Gemini{plan_tag}  5時間 残り 100%（リセット済み・目安 $0.00 / ${cap_5h:.0f}）", f"Gemini{plan_tag}  5h: 100% left (reset · est. $0.00 / ${cap_5h:.0f})"),
            "tip2": _used_note(0.0) + SEP + T(f"消費 0 トークン（{plan_hint}）", f"0 tokens used ({plan_hint})") + CLICK,
        }
    else:
        raw_used_5 = (u5 / cap_5h) * 100.0 if cap_5h > 0 else 0.0
        rem_5h, used_5_f, rem_5_f = _pct_pair(used=raw_used_5)
        rst_s = T(f"{fmt_jst(win_end)} に戻る・", f"resets {fmt_jst(win_end)} · ") if win_end else ""
        view_5h = {
            "key": "5h",
            "slot": "5h",
            "sub": T("5時間", "5h"),
            "mode": "percent",
            "percent": rem_5h,
            "used_percent": used_5_f,
            "remaining_percent": rem_5_f,
            "center": f"{rem_5h}%",
            "status": rem_status(rem_5h),
            "tip1": T(f"Gemini{plan_tag}  5時間 残り 約{rem_5h}%（{rst_s}目安 ${u5:.2f} / ${cap_5h:.0f}）", f"Gemini{plan_tag}  5h: ~{rem_5h}% left ({rst_s}est. ${u5:.2f} / ${cap_5h:.0f})"),
            "tip2": _used_note(used_5_f) + SEP + T(f"{fmt_tokens(t5)} トークン（{plan_hint}）", f"{fmt_tokens(t5)} tokens ({plan_hint})") + CLICK,
        }

    gm_parse_err = bool((cache.get("gemini_official_usage_v1") or {}).get("parse_error")) and not has_official
    fmt_warn = T("・公式画面の形式変更の可能性", " · official UI format may have changed") if gm_parse_err else ""

    def make_est_view(key, slot, sub, title, usd, cap, tok):
        raw_used = (usd / cap) * 100.0 if cap > 0 else 0.0
        rem, used_f, rem_f = _pct_pair(used=raw_used)
        return {
            "key": key,
            "slot": slot,
            "sub": sub,
            "mode": "percent",
            "percent": rem,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem}%",
            "status": rem_status(rem),
            "tip1": T(f"Gemini{est_tag}  {title} 残り 約{rem}%（目安 ${usd:.2f} / ${cap:.0f}）", f"Gemini{est_tag}  {title}: ~{rem}% left (est. ${usd:.2f} / ${cap:.0f})"),
            "tip2": _used_note(used_f) + SEP + T(f"{fmt_tokens(tok)} トークン（{plan_hint}{fmt_warn}）", f"{fmt_tokens(tok)} tokens ({plan_hint}{fmt_warn})") + CLICK,
        }

    # 週間ビュー: 公式 `/usage` が取れたら実測値を最優先
    if official and official.get("gemini_week_rem") is not None:
        rst = official.get("gemini_week_resets_at")
        rst_passed = bool(isinstance(rst, (int, float)) and rst > 0 and now >= float(rst))
        if rst_passed:
            rem_w, used_f, rem_f = _pct_pair(remaining=100.0)
            rst_s = T("（リセット済み）", " (reset)")
        else:
            rem_w, used_f, rem_f = _pct_pair(remaining=float(official["gemini_week_rem"]))
            rst_s = T(f"（{fmt_jst(rst)} に戻る）", f" (resets {fmt_jst(rst)})") if rst else ""
        stale_w = off_stale and not rst_passed
        age_w = off_age_tag if stale_w else ""
        pace_w = compute_pace_note(used_f, rst, 7 * 86400, now) if not rst_passed else None
        parts = [T(f"消費 {used_f:.1f}%", f"{used_f:.1f}% used"), T(f"7日 {fmt_tokens(t7)}", f"7d {fmt_tokens(t7)} tokens")]
        if pace_w:
            parts.append(pace_w)
        if rec_note:
            parts.append(rec_note)
        view_week = {
            "key": "week",
            "slot": "week",
            "sub": with_stale_sub(T("週間", "Week"), stale_w),
            "mode": "percent",
            "percent": rem_w,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem_w}%",
            "status": rem_status(rem_w),
            "stale": stale_w,
            "pace": pace_w,
            "tip1": T(f"Gemini{plan_tag}  週間 残り {rem_f:.1f}%{rst_s}{age_w}", f"Gemini{plan_tag}  Week: {rem_f:.1f}% left{rst_s}{age_w}"),
            "tip2": SEP.join(parts) + CLICK,
        }
    else:
        view_week = make_est_view("week", "week", T("週間", "Week"), T("週間", "Week"), u7, cap_w, t7)

    # 全AI共通の3スロット順: 1:5時間 -> 2:週間 -> 3:その他（契約内Claude/GPT別枠）
    # Gemini にも公式の月間枠は無いため、月間スロットは作らない。
    views = [view_5h, view_week]
    if official and (official.get("cg_week_rem") is not None or official.get("cg_5h_rem") is not None):
        has_cg_w = official.get("cg_week_rem") is not None
        cg_rst = official.get("cg_week_resets_at") if has_cg_w else official.get("cg_5h_resets_at")
        cg_rst_passed = bool(isinstance(cg_rst, (int, float)) and cg_rst > 0 and now >= float(cg_rst))
        if cg_rst_passed:
            cg_main_rem, cg_used_f, cg_main_f = _pct_pair(remaining=100.0)
            cg_rst_s = T("（リセット済み）", " (reset)")
        else:
            raw_cg = official["cg_week_rem"] if has_cg_w else official["cg_5h_rem"]
            cg_main_rem, cg_used_f, cg_main_f = _pct_pair(remaining=float(raw_cg))
            cg_rst_s = T(f"（{fmt_jst(cg_rst)} に戻る）", f" (resets {fmt_jst(cg_rst)})") if cg_rst else ""
        stale_cg = off_stale and not cg_rst_passed
        age_cg = off_age_tag if stale_cg else ""
        extra_groups = official.get("extra_groups") if isinstance(official.get("extra_groups"), list) else []
        top_gname = extra_groups[0].get("name") if extra_groups else None
        cg_title = top_gname or "Claude・GPT"
        cg_parts = [T(f"消費 {cg_used_f:.1f}%", f"{cg_used_f:.1f}% used")]
        if has_cg_w and official.get("cg_5h_rem") is not None:
            cg5_rst = official.get("cg_5h_resets_at")
            cg5_passed = bool(isinstance(cg5_rst, (int, float)) and cg5_rst > 0 and now >= float(cg5_rst))
            cg5_f = 100.0 if cg5_passed else max(0.0, min(100.0, float(official["cg_5h_rem"])))
            cg5_rst_note = T(f"（{fmt_jst(cg5_rst)}戻）", f" (resets {fmt_jst(cg5_rst)})") if (cg5_rst and not cg5_passed) else ""
            cg_parts.append(T(f"5時間 残り {cg5_f:.1f}%{cg5_rst_note}", f"5h {cg5_f:.1f}% left{cg5_rst_note}"))
        if len(extra_groups) > 1:
            others = []
            for og in extra_groups[1:3]:
                oraw = og.get("week_rem") if og.get("week_rem") is not None else og.get("five_rem")
                if isinstance(oraw, (int, float)):
                    others.append(f"{og.get('name', 'Other')} {round(oraw)}%")
            if others:
                cg_parts.append(T("ほか " + "・".join(others), "also " + ", ".join(others)))
        cg_parts.append(T(f"契約内の {cg_title} 別枠", f"{cg_title} pool in same plan"))
        if rec_note:
            cg_parts.append(rec_note)
        cg_label = T("週間", "Week") if has_cg_w else T("5時間", "5h")
        cg_sub = T("別枠週", "Other Wk") if has_cg_w else T("別枠5h", "Other 5h")
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": with_stale_sub(cg_sub, stale_cg),
            "mode": "percent",
            "percent": cg_main_rem,
            "used_percent": cg_used_f,
            "remaining_percent": cg_main_f,
            "center": f"{cg_main_rem}%",
            "status": rem_status(cg_main_rem),
            "stale": stale_cg,
            "tip1": T(f"Gemini契約内 {cg_title}  {cg_label} 残り {cg_main_f:.1f}%{cg_rst_s}{age_cg}", f"Gemini plan {cg_title}  {cg_label}: {cg_main_f:.1f}% left{cg_rst_s}{age_cg}"),
            "tip2": SEP.join(cg_parts) + CLICK,
        })
    else:
        views.append({
            "key": "extra",
            "slot": "extra",
            "sub": T("別枠なし", "No extra"),
            "mode": "percent",
            "percent": None,
            "used_percent": None,
            "remaining_percent": None,
            "center": "—",
            "status": "none",
            "tip1": T(f"Gemini ({plan_label})  別枠データなし", f"Gemini ({plan_label})  No extra pool data"),
            "tip2": T("公式 /usage が取れたときに Claude・GPT 別枠を表示", "Shows Claude/GPT pool when official /usage is available") + CLICK,
        })

    return {
        "id": "gemini",
        "label": "Gemini",
        "plan": plan_key,
        "plan_mode": plan_mode,
        "plan_label": plan_label,
        "views": views,
    }

def _collect_official_gemini_cli_usage(now):
    """Scan official Google Gemini CLI (@google/gemini-cli) session logs under ~/.gemini/tmp/*/chats/."""
    gem_dir = os.path.join(HOME, ".gemini")
    has_cli = (
        os.path.isfile(os.path.join(gem_dir, "oauth_creds.json"))
        or os.path.isfile(os.path.join(gem_dir, "settings.json"))
    )
    req_24h = 0
    req_7d = 0
    tok_5h = 0
    tok_24h = 0
    tok_7d = 0
    cutoff_5h = now - 5 * 3600
    cutoff_24h = now - 86400
    cutoff_7d = now - 7 * 86400
    pattern = os.path.join(gem_dir, "tmp", "*", "chats", "session-*.json")
    for path in glob.glob(pattern):
        has_cli = True
        try:
            if os.path.getmtime(path) < cutoff_7d:
                continue
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        msgs = data.get("messages") if isinstance(data, dict) else None
        if not isinstance(msgs, list):
            continue
        for m in msgs:
            if not isinstance(m, dict):
                continue
            mtype = str(m.get("type") or m.get("role") or "").lower()
            toks = m.get("tokens")
            if mtype not in ("gemini", "model", "assistant") and not isinstance(toks, dict):
                continue
            ts = parse_iso(m.get("timestamp") or m.get("createdAt"))
            if ts is None or ts < cutoff_7d:
                continue
            req_7d += 1
            if ts >= cutoff_24h:
                req_24h += 1
            total = 0
            if isinstance(toks, dict):
                total = int(toks.get("total") or 0)
                if total <= 0:
                    total = (
                        int(toks.get("input") or 0)
                        + int(toks.get("output") or 0)
                        + int(toks.get("cached") or 0)
                        + int(toks.get("thoughts") or 0)
                    )
            tok_7d += total
            if ts >= cutoff_24h:
                tok_24h += total
            if ts >= cutoff_5h:
                tok_5h += total
    return {
        "has_cli": has_cli,
        "req_24h": req_24h,
        "req_7d": req_7d,
        "tok_5h": tok_5h,
        "tok_24h": tok_24h,
        "tok_7d": tok_7d,
    }


def _cursor_state_db_path():
    return os.path.join(HOME, "Library", "Application Support", "Cursor", "User", "globalStorage", "state.vscdb")


def _cursor_present():
    auth = _read_cursor_local_auth()
    return bool(auth.get("cursorAuth/accessToken") or auth.get("cursorAuth/stripeMembershipType"))


def _decode_jwt_sub(token):
    if not token or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) < 2:
        return None
    try:
        payload = parts[1]
        pad = "=" * ((4 - len(payload) % 4) % 4)
        raw = base64.urlsafe_b64decode(payload + pad)
        obj = json.loads(raw.decode("utf-8", errors="ignore"))
        sub = obj.get("sub")
        if isinstance(sub, str) and sub:
            return sub.split("|", 1)[-1]
    except Exception:
        return None
    return None


def _read_cursor_local_auth():
    dbp = _cursor_state_db_path()
    if not os.path.isfile(dbp):
        return {}
    out = {}
    con = None
    try:
        uri = "file:" + urllib.parse.quote(dbp) + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=1.0)
        cur = con.cursor()
        cur.execute(
            "SELECT key, value FROM ItemTable WHERE key IN ("
            "'cursorAuth/accessToken','cursorAuth/stripeMembershipType','cursorAuth/cachedEmail'"
            ")"
        )
        for k, v in cur.fetchall():
            if isinstance(v, bytes):
                v = v.decode("utf-8", errors="ignore")
            out[str(k)] = str(v) if v is not None else ""
    except Exception:
        return {}
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return out


def _allowed_cursor_url(uid):
    safe_uid = urllib.parse.quote(str(uid), safe="_-")
    return f"https://cursor.com/api/usage?user={safe_uid}"


def _probe_cursor_usage(now, cache, cfg, force=False):
    if cfg.get("cursor_api") is False:
        return None
    ent = cache.get("cursor_official_usage_v1") if isinstance(cache, dict) else None
    interval = max(120, int(cfg.get("cursor_api_interval_sec") or 300))
    if not force and isinstance(ent, dict):
        if ent.get("retry_after") and now < float(ent["retry_after"]):
            return ent.get("data")
        if isinstance(ent.get("at"), (int, float)) and (now - float(ent["at"])) < interval and isinstance(ent.get("data"), dict):
            return ent["data"]

    auth = _read_cursor_local_auth()
    tok = (auth.get("cursorAuth/accessToken") or "").strip()
    uid = _decode_jwt_sub(tok)
    if not tok or not uid:
        return None
    url = _allowed_cursor_url(uid)
    parsed_u = urllib.parse.urlparse(url)
    if parsed_u.scheme != "https" or parsed_u.hostname != "cursor.com":
        return None
    req = urllib.request.Request(
        url,
        headers={
            "Cookie": f"WorkosCursorSessionToken={uid}%3A%3A{tok}",
            "Accept": "application/json",
            "User-Agent": "ai-usage-notch",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if isinstance(raw, dict):
            data = {"at": now, "raw": raw, "plan": auth.get("cursorAuth/stripeMembershipType") or ""}
            if isinstance(cache, dict):
                cache["cursor_official_usage_v1"] = {"at": now, "data": data}
            return data
    except Exception:
        if isinstance(cache, dict):
            prev = ent.get("data") if isinstance(ent, dict) else None
            cache["cursor_official_usage_v1"] = {"at": now, "data": prev, "retry_after": now + 600}
            return prev
    return None


def _next_month_ts(iso_str):
    ts = parse_iso(iso_str)
    if ts is None:
        return None
    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    y = dt.year + (1 if dt.month == 12 else 0)
    m = 1 if dt.month == 12 else dt.month + 1
    day = min(dt.day, calendar.monthrange(y, m)[1])
    return dt.replace(year=y, month=m, day=day).timestamp()


def collect_cursor(now, cache, cfg=None, force=False, api_override=_UNSET):
    cfg = cfg or {}
    auth = _read_cursor_local_auth() if api_override is _UNSET else {}
    data = api_override if api_override is not _UNSET else _probe_cursor_usage(now, cache, cfg, force=force)
    raw = data.get("raw") if isinstance(data, dict) else None
    plan_raw = (data.get("plan") if isinstance(data, dict) else None) or auth.get("cursorAuth/stripeMembershipType") or ""
    plan_label = plan_raw.replace("_", " ").strip().title() if plan_raw else "Cursor"

    if isinstance(raw, dict):
        primary = raw.get("gpt-4") if isinstance(raw.get("gpt-4"), dict) else None
        if not primary:
            for v in raw.values():
                if isinstance(v, dict) and "numRequests" in v:
                    primary = v
                    break
        if isinstance(primary, dict):
            used = int(primary.get("numRequests") or 0)
            limit = primary.get("maxRequestUsage")
            rst_ts = _next_month_ts(raw.get("startOfMonth"))
            rst_s = T(f"（{fmt_jst(rst_ts)} に戻る）", f" (resets {fmt_jst(rst_ts)})") if rst_ts else ""
            if isinstance(limit, (int, float)) and limit > 0:
                rem, used_f, rem_f = _pct_pair(used=(used / float(limit)) * 100.0)
                rem_cnt = max(0, int(limit) - used)
                v_month = {
                    "key": "extra",
                    "slot": "extra",
                    "sub": T("月間", "Month"),
                    "mode": "percent",
                    "percent": rem,
                    "used_percent": used_f,
                    "remaining_percent": rem_f,
                    "center": f"{rem}%",
                    "status": rem_status(rem),
                    "tip1": T(
                        f"Cursor ({plan_label})  Fast 残り {_fmt_pct(rem_f)}（残 {rem_cnt} / {int(limit)}）{rst_s}",
                        f"Cursor ({plan_label})  Fast: {_fmt_pct(rem_f)} left ({rem_cnt} / {int(limit)}){rst_s}",
                    ),
                    "tip2": _used_note(used_f) + SEP + T(f"今月 {used} 回使用", f"{used} requests used this cycle") + CLICK,
                }
                v_week = dict(v_month, key="week", slot="week", sub=T("Fast枠", "Fast"))
                v_5h = dict(v_month, key="5h", slot="5h", sub=T("Fast枠", "Fast"))
                return {"id": "cursor", "label": "Cursor", "plan_label": plan_label, "views": [v_5h, v_week, v_month]}
            v_cnt = {
                "key": "extra",
                "slot": "extra",
                "sub": T("今月", "Month"),
                "mode": "tokens",
                "percent": None,
                "center": str(used)[:5],
                "status": "info",
                "tip1": T(f"Cursor ({plan_label})  今月 {used} 回使用{rst_s}", f"Cursor ({plan_label})  {used} requests this cycle{rst_s}"),
                "tip2": T("上限なしプランまたは上限未設定", "Unlimited or no hard request cap") + CLICK,
            }
            return {
                "id": "cursor",
                "label": "Cursor",
                "plan_label": plan_label,
                "views": [dict(v_cnt, key="5h", slot="5h"), dict(v_cnt, key="week", slot="week"), v_cnt],
            }

    short_plan = plan_label[:5] if plan_raw else "--"
    v_fb = {
        "key": "week",
        "slot": "week",
        "sub": T("ローカル", "Local"),
        "mode": "percent",
        "percent": None,
        "center": short_plan,
        "status": "info" if plan_raw else "none",
        "tip1": T(f"Cursor ({plan_label})  残量API未取得", f"Cursor ({plan_label})  Usage API unavailable"),
        "tip2": T("Cursor にログイン中かつ cursor_api: true で残量表示", "Sign into Cursor with cursor_api: true to show quota") + CLICK,
    }
    return {
        "id": "cursor",
        "label": "Cursor",
        "plan_label": plan_label,
        "views": [dict(v_fb, key="5h", slot="5h"), v_fb, dict(v_fb, key="extra", slot="extra")],
    }


def _copilot_present():
    if os.path.isdir(os.path.join(HOME, ".config", "github-copilot")):
        return True
    for base in (os.path.join(HOME, ".vscode", "extensions"), os.path.join(HOME, ".cursor", "extensions")):
        if glob.glob(os.path.join(base, "github.copilot*")):
            return True
    return False


def _read_copilot_token(cfg):
    cfg_dir = os.path.join(HOME, ".config", "github-copilot")
    for fname in ("hosts.json", "apps.json"):
        p = os.path.join(cfg_dir, fname)
        if not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict):
                for v in obj.values():
                    if isinstance(v, dict) and isinstance(v.get("oauth_token"), str) and v["oauth_token"].strip():
                        return v["oauth_token"].strip()
        except Exception:
            continue
    if cfg.get("copilot_gh_cli", True):
        gh = shutil.which("gh") or ("/opt/homebrew/bin/gh" if os.path.isfile("/opt/homebrew/bin/gh") else "/usr/local/bin/gh")
        if gh and os.path.isfile(gh) and os.access(gh, os.X_OK):
            try:
                r = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, timeout=3)
                if r.returncode == 0 and r.stdout.strip():
                    return r.stdout.strip()
            except Exception:
                pass
    return None


def _probe_copilot_usage(now, cache, cfg, force=False):
    if cfg.get("copilot_api") is False:
        return None
    ent = cache.get("copilot_official_usage_v1") if isinstance(cache, dict) else None
    interval = max(120, int(cfg.get("copilot_api_interval_sec") or 300))
    if not force and isinstance(ent, dict):
        if ent.get("retry_after") and now < float(ent["retry_after"]):
            return ent.get("data")
        if isinstance(ent.get("at"), (int, float)) and (now - float(ent["at"])) < interval and isinstance(ent.get("data"), dict):
            return ent["data"]

    tok = _read_copilot_token(cfg)
    if not tok:
        return None
    url = "https://api.github.com/copilot_internal/user"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"token {tok}",
            "Accept": "application/json",
            "Editor-Version": "vscode/1.99.0",
            "User-Agent": "ai-usage-notch",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=6) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
        if isinstance(raw, dict):
            data = {"at": now, "raw": raw}
            if isinstance(cache, dict):
                cache["copilot_official_usage_v1"] = {"at": now, "data": data}
            return data
    except Exception:
        if isinstance(cache, dict):
            prev = ent.get("data") if isinstance(ent, dict) else None
            cache["copilot_official_usage_v1"] = {"at": now, "data": prev, "retry_after": now + 600}
            return prev
    return None


def collect_copilot(now, cache, cfg=None, force=False, api_override=_UNSET):
    cfg = cfg or {}
    data = api_override if api_override is not _UNSET else _probe_copilot_usage(now, cache, cfg, force=force)
    raw = data.get("raw") if isinstance(data, dict) else None
    plan_raw = str(raw.get("copilot_plan") or "").strip() if isinstance(raw, dict) else ""
    plan_label = plan_raw.replace("_", " ").title() if plan_raw else "Copilot"

    if isinstance(raw, dict):
        snaps = raw.get("quota_snapshots") if isinstance(raw.get("quota_snapshots"), dict) else {}
        prem = snaps.get("premium_interactions") if isinstance(snaps.get("premium_interactions"), dict) else None
        chat = snaps.get("chat") if isinstance(snaps.get("chat"), dict) else None
        rst_date = str(raw.get("quota_reset_date") or "").strip()
        rst_ts = parse_iso(rst_date) if rst_date else None
        rst_s = T(f"（{fmt_jst(rst_ts)} に戻る）", f" (resets {fmt_jst(rst_ts)})") if rst_ts else (f" ({rst_date})" if rst_date else "")

        def _snap_pct(s):
            if not isinstance(s, dict):
                return None, None, None
            if s.get("unlimited"):
                return 100.0, None, None
            pr = s.get("percent_remaining")
            if isinstance(pr, (int, float)):
                return max(0.0, min(100.0, float(pr))), s.get("remaining"), s.get("entitlement")
            rem_v = s.get("remaining")
            ent_v = s.get("entitlement")
            if isinstance(rem_v, (int, float)) and isinstance(ent_v, (int, float)) and ent_v > 0:
                return max(0.0, min(100.0, (float(rem_v) / float(ent_v)) * 100.0)), rem_v, ent_v
            return None, None, None

        prem_pct, prem_rem, prem_ent = _snap_pct(prem)
        chat_pct, _, _ = _snap_pct(chat)
        if prem_pct is not None:
            rem_i, used_f, rem_f = _pct_pair(remaining=prem_pct)
            cnt_note = f" ({int(prem_rem)}/{int(prem_ent)})" if (prem_rem is not None and prem_ent is not None) else ""
            v_prem = {
                "key": "extra",
                "slot": "extra",
                "sub": T("月間", "Month"),
                "mode": "percent",
                "percent": rem_i,
                "used_percent": used_f,
                "remaining_percent": rem_f,
                "center": f"{rem_i}%",
                "status": rem_status(rem_i),
                "tip1": T(
                    f"GitHub Copilot ({plan_label})  Premium 残り {_fmt_pct(rem_f)}{cnt_note}{rst_s}",
                    f"GitHub Copilot ({plan_label})  Premium: {_fmt_pct(rem_f)} left{cnt_note}{rst_s}",
                ),
                "tip2": _used_note(used_f) + SEP + (
                    T(f"Chat 残り {round(chat_pct)}%", f"Chat {round(chat_pct)}% left")
                    if chat_pct is not None
                    else T("プレミアムリクエスト残量", "Premium request quota")
                ) + CLICK,
            }
            v_w = dict(v_prem, key="week", slot="week", sub=T("Premium", "Premium"))
            v_5 = dict(v_prem, key="5h", slot="5h", sub=T("Premium", "Premium"))
            return {"id": "copilot", "label": "Copilot", "plan_label": plan_label, "views": [v_5, v_w, v_prem]}

    v_fb = {
        "key": "week",
        "slot": "week",
        "sub": T("ローカル", "Local"),
        "mode": "percent",
        "percent": None,
        "center": "--",
        "status": "none",
        "tip1": T(f"GitHub Copilot ({plan_label})  残量API未取得", f"GitHub Copilot ({plan_label})  Quota unavailable"),
        "tip2": T("Copilot ログインまたは gh auth login が必要です", "Sign into GitHub Copilot or gh auth login") + CLICK,
    }
    return {
        "id": "copilot",
        "label": "Copilot",
        "plan_label": plan_label,
        "views": [dict(v_fb, key="5h", slot="5h"), v_fb, dict(v_fb, key="extra", slot="extra")],
    }


def _opencode_db_path():
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg:
        cand = os.path.join(xdg, "opencode", "opencode.db")
        if os.path.isfile(cand):
            return cand
    return os.path.join(HOME, ".local", "share", "opencode", "opencode.db")


def collect_opencode_db(now, cache=None):
    dbp = _opencode_db_path()
    if not os.path.isfile(dbp):
        return 0.0, 0.0, 0.0
    try:
        st = os.stat(dbp)
        wal = dbp + "-wal"
        wal_sig = ""
        if os.path.isfile(wal):
            wst = os.stat(wal)
            wal_sig = f":{int(wst.st_mtime)}:{wst.st_size}"
        sig = f"{int(st.st_mtime)}:{st.st_size}{wal_sig}"
        c5_ms = int((now - 5 * 3600) * 1000)
        c7_ms = int((now - 7 * 86400) * 1000)
        c30_ms = int((now - 30 * 86400) * 1000)

        ent = cache.get("opencode_db_v2") if isinstance(cache, dict) else None
        if isinstance(ent, dict) and ent.get("sig") == sig:
            rows_parsed = ent.get("rows") or []
        else:
            con = None
            try:
                con = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True, timeout=2.0)
                con.execute("PRAGMA query_only = ON")
                rows = con.execute(
                    "SELECT time_created, data FROM message WHERE time_created >= ?",
                    (c30_ms,),
                ).fetchall()
            except Exception:
                if con is not None:
                    try:
                        con.close()
                    except Exception:
                        pass
                con = sqlite3.connect(f"file:{dbp}?mode=ro&immutable=1", uri=True)
                rows = con.execute(
                    "SELECT time_created, data FROM message WHERE time_created >= ?",
                    (c30_ms,),
                ).fetchall()
            finally:
                if con is not None:
                    try:
                        con.close()
                    except Exception:
                        pass
            rows_parsed = []
            for tc, raw in rows:
                if not raw:
                    continue
                try:
                    d = json.loads(raw)
                    # 他社APIプロバイダー（anthropic/openai等）のコストが OpenCode 枠へ誤混入しないよう除外
                    prov = str(d.get("providerID") or d.get("provider") or "").strip().lower()
                    if prov and "opencode" not in prov:
                        continue
                    c = d.get("cost")
                    if isinstance(c, (int, float)) and c > 0:
                        rows_parsed.append([int(tc), float(c)])
                except Exception:
                    pass
            if isinstance(cache, dict):
                cache["opencode_db_v2"] = {"sig": sig, "rows": rows_parsed}
                _mark_cache_deleted(cache, "opencode_db_v1")

        u5 = u7 = u30 = 0.0
        for tc, val in rows_parsed:
            if tc >= c30_ms:
                u30 += val
                if tc >= c7_ms:
                    u7 += val
                if tc >= c5_ms:
                    u5 += val
        return u5, u7, u30
    except Exception:
        return 0.0, 0.0, 0.0


OPENCODE_PLANS = {
    "go":    {"label": "Go",     "5h": 7.0,  "week": 17.5, "month": 35.0},
    "go_2x": {"label": "Go 2x",  "5h": 14.0, "week": 35.0, "month": 70.0},
    "pro":   {"label": "Pro",    "5h": 25.0, "week": 75.0, "month": 150.0},
}


def collect_opencode(now, aos, cfg, cache=None):
    raw_plan = str(cfg.get("opencode_plan") or "go").strip().lower().replace("-", "_").replace(" ", "_")
    plan_key = raw_plan if raw_plan in OPENCODE_PLANS else "go"
    spec = OPENCODE_PLANS[plan_key]
    cap_5h = float(cfg.get("opencode_5h_usd") or spec["5h"])
    cap_w = float(cfg.get("opencode_week_usd") or spec["week"])
    cap_m = float(cfg.get("opencode_month_usd") or spec["month"])
    plan_label = spec["label"]

    state_path = os.path.join(_external_usage_dir(), "council-state.json")
    down_until = None
    down_limit = None
    if os.path.isfile(state_path):
        try:
            with open(state_path, encoding="utf-8") as f:
                st = json.load(f)
            u = st.get("goDownUntil")
            if isinstance(u, (int, float)) and (u / 1000.0) > now:
                down_until = u / 1000.0
                down_limit = str(st.get("goLimit") or "")
        except Exception:
            pass

    db5, db7, db30 = collect_opencode_db(now, cache)
    usd_5h = aos["go_5h"] + db5
    usd_w = aos["go_7d"] + db7
    usd_m = aos["go_30d"] + db30

    def make_view(key, slot, sub, title, usd, cap, hit_down):
        if hit_down and down_until:
            rem, used_f, rem_f = _pct_pair(used=100.0)
            st = "danger"
            tip1 = T(f"OpenCode {plan_label}  {title} 残り 0%（{fmt_jst(down_until)} まで停止）", f"OpenCode {plan_label}  {title}: 0% left (paused until {fmt_jst(down_until)})")
        else:
            raw_used = (usd / cap) * 100.0 if cap > 0 else 0.0
            rem, used_f, rem_f = _pct_pair(used=raw_used)
            st = rem_status(rem)
            tip1 = T(f"OpenCode {plan_label}  {title} 残り {_fmt_pct(rem_f)}（目安 ${usd:.2f} / ${cap:.1f}）", f"OpenCode {plan_label}  {title}: {_fmt_pct(rem_f)} left (est. ${usd:.2f} / ${cap:.1f})")
        return {
            "key": key,
            "slot": slot,
            "sub": sub,
            "mode": "percent",
            "percent": rem,
            "used_percent": used_f,
            "remaining_percent": rem_f,
            "center": f"{rem}%",
            "status": st,
            "tip1": tip1,
            "tip2": _used_note(used_f) + SEP + T(f"5h ${usd_5h:.2f}・週 ${usd_w:.2f}・月 ${usd_m:.2f}・••• からプラン変更可", f"5h ${usd_5h:.2f} · week ${usd_w:.2f} · month ${usd_m:.2f} · change plan in •••") + CLICK,
        }

    # 全AI共通の3スロット順: 1:5時間 -> 2:週間 -> 3:その他（OpenCode は月間枠）
    views = [
        make_view("5h", "5h", T("5時間", "5h"), T("5時間", "5h"), usd_5h, cap_5h, down_until is not None),
        make_view("week", "week", T("週間", "Week"), T("週間", "Week"), usd_w, cap_w, down_until is not None and "week" in (down_limit or "").lower()),
        make_view("month", "extra", T("月間", "Month"), T("月間", "Month"), usd_m, cap_m, down_until is not None and "month" in (down_limit or "").lower()),
    ]
    return {"id": "opencode", "label": "OpenCode", "plan": plan_key, "plan_label": plan_label, "views": views}


def collect_custom(cfg):
    """config.json の "custom" に足した自分の項目。コマンドが出す数字（残り%）か JSON を丸にする。
    JSON の形: {"percent": 42, "center": "42%", "sub": "週", "tip1": "...", "tip2": "..."} か、その一覧（押すと切り替わる）。"""
    out = []
    seen = set()
    for i, c in enumerate(cfg.get("custom") or []):
        if not isinstance(c, dict):
            continue
        label = str(c.get("label") or f"Custom {i + 1}")[:14]
        cid = "custom:" + label
        if cid in seen:
            cid = f"{cid}:{i}"
        seen.add(cid)
        cmd = c.get("command")
        views = []
        if isinstance(cmd, str) and cmd.strip():
            try:
                r = subprocess.run(["/bin/bash", "-lc", cmd], capture_output=True, text=True,
                                   timeout=float(c.get("timeout") or 8))
                txt = (r.stdout or "").strip()
                raw = None
                try:
                    raw = json.loads(txt)
                except Exception:
                    raw = None
                if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                    raw = {"percent": raw}
                elif raw is None and txt:
                    try:
                        raw = {"percent": float(txt.split()[0].rstrip("%"))}
                    except Exception:
                        raw = {"center": txt[:5], "tip2": txt[:120]}
                for j, v in enumerate(raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []):
                    if not isinstance(v, dict):
                        continue
                    raw_pct = v.get("percent")
                    raw_used = v.get("used_percent")
                    if isinstance(raw_pct, (int, float)) and not isinstance(raw_pct, bool):
                        pct, used_f, rem_f = _pct_pair(remaining=float(raw_pct))
                    elif isinstance(raw_used, (int, float)) and not isinstance(raw_used, bool):
                        pct, used_f, rem_f = _pct_pair(used=float(raw_used))
                    else:
                        pct, used_f, rem_f = None, None, None
                    views.append({
                        "key": str(v.get("key") or f"v{j}"),
                        "sub": str(v.get("sub") or "")[:8],
                        "mode": "percent" if pct is not None else "tokens",
                        "percent": pct,
                        "used_percent": used_f,
                        "remaining_percent": rem_f,
                        "center": str(v.get("center") or (f"{pct}%" if pct is not None else "--"))[:5],
                        "status": v.get("status") or (rem_status(pct) if pct is not None else "info"),
                        "tip1": str(v.get("tip1") or (f"{label}  " + (T(f"残り {pct}%", f"{pct}% left") if pct is not None else ""))),
                        "tip2": str(v.get("tip2") or T("自分で足した項目", "Your own item")) + (CLICK if isinstance(raw, list) and len(raw) > 1 else ""),
                    })
                if r.returncode != 0 and not views:
                    views.append({"key": "err", "sub": "", "mode": "percent", "percent": None, "center": "!",
                                  "status": "danger", "tip1": f"{label}  " + T("コマンドが失敗しました", "Command failed"),
                                  "tip2": (r.stderr or "").strip()[:120]})
            except subprocess.TimeoutExpired:
                views.append({"key": "err", "sub": "", "mode": "percent", "percent": None, "center": "…",
                              "status": "warn", "tip1": f"{label}  " + T("時間切れ", "Timed out"), "tip2": cmd[:120]})
            except Exception as e:
                views.append({"key": "err", "sub": "", "mode": "percent", "percent": None, "center": "!",
                              "status": "danger", "tip1": f"{label}  " + T("エラー", "Error"), "tip2": str(e)[:120]})
        if not views:
            views.append({"key": "none", "sub": "", "mode": "percent", "percent": None, "center": "--", "status": "none",
                          "tip1": label, "tip2": T("コマンドが何も出しませんでした", "The command printed nothing")})
        out.append({"id": cid, "label": label, "views": views, "custom": True})
    return out


def _parse_skip_ids(argv):
    """--skip claude,opencode のように非表示AIを受け取り、重い公式プローブを省く対象セットを返す。"""
    out = set()
    for i, a in enumerate(argv):
        if a == "--skip" and i + 1 < len(argv):
            for part in argv[i + 1].split(","):
                s = part.strip().lower()
                if s:
                    out.add(s)
        elif a.startswith("--skip="):
            for part in a.split("=", 1)[1].split(","):
                s = part.strip().lower()
                if s:
                    out.add(s)
    return out


def compute_pace_note(percent, resets_at, window_sec, now):
    """使用率とリセット残り時間から消費ペース（burn rate）と枯渇予測を返す。"""
    if percent is None or resets_at is None or window_sec <= 0:
        return None
    rem = float(resets_at) - float(now)
    if rem <= 60 or rem >= window_sec:
        return None
    elapsed = window_sec - rem
    if elapsed < max(300.0, window_sec * 0.04):
        return None
    used_ratio = max(0.0, min(1.0, float(percent) / 100.0))
    if used_ratio <= 0.05:
        return None
    elapsed_ratio = elapsed / float(window_sec)
    pace = used_ratio / max(elapsed_ratio, 1e-4)
    if pace >= 1.25:
        est_total_sec = elapsed / used_ratio
        runout_in = max(0.0, est_total_sec - elapsed)
        early_sec = max(0.0, rem - runout_in)
        if early_sec >= 3600:
            early_str = f"~{int(round(early_sec / 3600.0))}h"
        else:
            early_str = f"~{max(1, int(round(early_sec / 60.0)))}m"
        return T(f"消費ペース {pace:.1f}x（リセット{early_str}前に枯渇予測）", f"Pace {pace:.1f}x (runs out {early_str} early)")
    if pace <= 0.85:
        return T(f"ペース良好 ({pace:.1f}x)", f"On track ({pace:.1f}x)")
    return T(f"ペース標準 ({pace:.1f}x)", f"Steady ({pace:.1f}x)")


def _count_recent_files(patterns, cutoff_ts):
    count = 0
    for pat in patterns:
        for path in glob.glob(pat, recursive=True):
            try:
                if os.path.getmtime(path) >= cutoff_ts:
                    count += 1
            except OSError:
                continue
    return count


def detect_active_agents(now, window_sec=90):
    """ローカルの最新セッションログ更新時刻から稼働中AIエージェント数を軽量検出する。"""
    cutoff = float(now) - float(window_sec)
    claude_n = _count_recent_files(
        [os.path.join(HOME, ".claude", "projects", "*", "*.jsonl")],
        cutoff,
    )
    codex_n = _count_recent_files(
        [
            os.path.join(HOME, ".codex", "sessions", "*.jsonl"),
            os.path.join(HOME, ".codex", "sessions", "*", "*", "*", "*.jsonl"),
        ],
        cutoff,
    )
    gemini_n = _count_recent_files(
        [
            os.path.join(HOME, ".gemini", "tmp", "*", "chats", "session-*.json"),
            os.path.join(HOME, ".gemini", "antigravity*", "brain", "*", ".system_generated", "logs", "transcript.jsonl"),
            os.path.join(HOME, ".t3", "userdata", "providers", "antigravity", "*", "antigravity-acp", "brain", "*", ".system_generated", "logs", "transcript.jsonl"),
        ],
        cutoff,
    )
    return {
        "claude": claude_n,
        "codex": codex_n,
        "gemini": gemini_n,
    }


def format_statusline(payload, slot=None):
    """Claude Code statusLine / tmux / Starship 向けの1行サマリー文字列を返す。"""
    target_slot = slot or payload.get("recommended_slot") or "week"
    parts = []
    for it in payload.get("items") or []:
        if not it.get("present"):
            continue
        views = it.get("views") or []
        chosen = next((v for v in views if (v.get("slot") or v.get("key")) == target_slot), None)
        if chosen is None and views:
            chosen = views[0]
        if not chosen:
            continue
        val = chosen.get("center") or "--"
        if val in ("--", "—") and chosen.get("percent") is None:
            continue
        pulse = "● " if it.get("active") else ""
        parts.append(f"{pulse}{it.get('label', it.get('id'))} {val}")
    return " · ".join(parts) if parts else "AI Usage: --"


def _last_payload_path():
    return os.path.join(os.path.dirname(CACHE_PATH), "last-payload.json")


def _load_last_payload():
    path = _last_payload_path()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data
    except Exception:
        pass
    return None


def _save_last_payload(payload):
    path = _last_payload_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def _spawn_background_refresh():
    try:
        cmd = [sys.executable, os.path.abspath(__file__), "--bg-refresh"]
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        pass


def _parse_slot_arg(argv):
    for i, a in enumerate(argv):
        if a == "--slot" and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith("--slot="):
            return a.split("=", 1)[1]
    return None


def main():
    now = time.time()
    cfg = load_config()
    force_refresh = "--refresh-plan" in sys.argv or "--fresh" in sys.argv
    is_statusline = "--statusline" in sys.argv
    if is_statusline and not force_refresh:
        cached_payload = _load_last_payload()
        if cached_payload is not None:
            refresh_sec = max(30, int(cfg.get("refresh_sec") or 120))
            age = now - float(cached_payload.get("updated_at") or 0)
            if age >= refresh_sec and "--no-bg" not in sys.argv:
                _spawn_background_refresh()
            sys.stdout.write(format_statusline(cached_payload, slot=_parse_slot_arg(sys.argv[1:])) + "\n")
            return
    skip_ids = set() if force_refresh else _parse_skip_ids(sys.argv[1:])
    hide = set(cfg.get("hide") or [])
    if not force_refresh:
        skip_ids |= {str(x).strip().lower() for x in hide if isinstance(x, str)}

    cache = load_cache()
    if force_refresh:
        # プラン変更直後の強制更新時は、一時キャッシュを明示削除して取り直す。
        # gemini_plan_probe_v1 は失敗時に直前プラン(Ultra等)を保てるよう期限だけ切る。
        for k in ("claude_oauth", "gemini_tx_snap", "claude_proj_snap"):
            _mark_cache_deleted(cache, k)
        if isinstance(cache.get("gemini_plan_probe_v1"), dict):
            cache["gemini_plan_probe_v1"]["at"] = 0
        for k in ("claude_official_usage_v1", "codex_official_usage_v1", "gemini_official_usage_v1"):
            if isinstance(cache.get(k), dict):
                cache[k].pop("retry_after", None)
    aos = collect_aos_usage(now, cache)

    # Claude / Codex / Gemini / Cursor / Copilot official usage probes run in parallel outside the cache lock
    ext_dir = _external_usage_dir()
    cursor_installed = _cursor_present()
    copilot_installed = _copilot_present()

    skip_claude_probe = "claude" in skip_ids
    skip_codex_probe = "codex" in skip_ids
    skip_gemini_probe = "gemini" in skip_ids
    skip_cursor_probe = ("cursor" in skip_ids) or (not cursor_installed)
    skip_copilot_probe = ("copilot" in skip_ids) or (not copilot_installed)

    claude_cache_sub = {"claude_official_usage_v1": cache.get("claude_official_usage_v1")}
    codex_cache_sub = {"codex_official_usage_v1": cache.get("codex_official_usage_v1")}
    gemini_cache_sub = {"gemini_official_usage_v1": cache.get("gemini_official_usage_v1")}
    cursor_cache_sub = {"cursor_official_usage_v1": cache.get("cursor_official_usage_v1")}
    copilot_cache_sub = {"copilot_official_usage_v1": cache.get("copilot_official_usage_v1")}

    cached_cl_ent = cache.get("claude_official_usage_v1") or {}
    claude_off = (
        cached_cl_ent.get("data")
        if (
            isinstance(cached_cl_ent.get("data"), dict)
            and isinstance(cached_cl_ent.get("at"), (int, float))
            and (now - float(cached_cl_ent["at"])) < 3600
        )
        else None
    )
    cached_cx_ent = cache.get("codex_official_usage_v1") or {}
    codex_off = (
        {"at": float(cached_cx_ent["at"]), "rl": cached_cx_ent["rl"]}
        if (
            isinstance(cached_cx_ent.get("rl"), dict)
            and isinstance(cached_cx_ent.get("at"), (int, float))
            and (now - float(cached_cx_ent["at"])) < 3600
        )
        else None
    )
    cached_gm_ent = cache.get("gemini_official_usage_v1") or {}
    gemini_off = (
        cached_gm_ent.get("data")
        if (
            isinstance(cached_gm_ent.get("data"), dict)
            and isinstance(cached_gm_ent.get("at"), (int, float))
            and (now - float(cached_gm_ent["at"])) < 3600
        )
        else None
    )
    cursor_off = None
    copilot_off = None

    with ThreadPoolExecutor(max_workers=5) as ex:
        fut_c = None if skip_claude_probe else ex.submit(_probe_claude_usage, now, claude_cache_sub, cfg, force_refresh)
        fut_x = None if skip_codex_probe else ex.submit(_probe_codex_usage, now, codex_cache_sub, cfg, force_refresh)
        fut_g = None if skip_gemini_probe else ex.submit(_probe_gemini_usage, now, gemini_cache_sub, cfg, force_refresh)
        fut_cur = None if skip_cursor_probe else ex.submit(_probe_cursor_usage, now, cursor_cache_sub, cfg, force_refresh)
        fut_cop = None if skip_copilot_probe else ex.submit(_probe_copilot_usage, now, copilot_cache_sub, cfg, force_refresh)
        if fut_c is not None:
            try:
                claude_off = fut_c.result()
            except Exception:
                claude_off = None
        if fut_x is not None:
            try:
                codex_off = fut_x.result()
            except Exception:
                codex_off = None
        if fut_g is not None:
            try:
                gemini_off = fut_g.result()
            except Exception:
                gemini_off = None
        if fut_cur is not None:
            try:
                cursor_off = fut_cur.result()
            except Exception:
                cursor_off = None
        if fut_cop is not None:
            try:
                copilot_off = fut_cop.result()
            except Exception:
                copilot_off = None

    if claude_cache_sub.get("claude_official_usage_v1") is not None:
        cache["claude_official_usage_v1"] = claude_cache_sub["claude_official_usage_v1"]
    if codex_cache_sub.get("codex_official_usage_v1") is not None:
        cache["codex_official_usage_v1"] = codex_cache_sub["codex_official_usage_v1"]
    if gemini_cache_sub.get("gemini_official_usage_v1") is not None:
        cache["gemini_official_usage_v1"] = gemini_cache_sub["gemini_official_usage_v1"]
    if cursor_cache_sub.get("cursor_official_usage_v1") is not None:
        cache["cursor_official_usage_v1"] = cursor_cache_sub["cursor_official_usage_v1"]
    if copilot_cache_sub.get("copilot_official_usage_v1") is not None:
        cache["copilot_official_usage_v1"] = copilot_cache_sub["copilot_official_usage_v1"]

    claude_item = collect_claude(now, aos, cache, cfg, force_probe=force_refresh, official_override=claude_off, skip_probe=skip_claude_probe)
    items = [
        claude_item,
        collect_codex(now, cache, cfg, force_plan=force_refresh, official_override=codex_off),
        collect_gemini(now, cfg, cache, force_plan=force_refresh, official_override=gemini_off, skip_probe=skip_gemini_probe),
        collect_cursor(now, cache, cfg, force=force_refresh, api_override=cursor_off),
        collect_copilot(now, cache, cfg, force=force_refresh, api_override=copilot_off),
        collect_opencode(now, aos, cfg, cache),
    ] + collect_custom(cfg)
    save_cache_locked(cache)

    gem_dir = os.path.join(HOME, ".gemini")
    present = {
        "claude": os.path.isdir(os.path.join(HOME, ".claude")),
        "codex": os.path.isdir(os.path.join(HOME, ".codex")),
        "gemini": bool(glob.glob(os.path.join(gem_dir, "antigravity*", "brain")))
        or bool(glob.glob(os.path.join(HOME, ".t3", "userdata", "providers", "antigravity", "*", "antigravity-acp", "brain")))
        or os.path.isfile(os.path.join(gem_dir, "oauth_creds.json"))
        or os.path.isfile(os.path.join(gem_dir, "settings.json"))
        or bool(glob.glob(os.path.join(gem_dir, "tmp", "*", "chats", "session-*.json")))
        or os.path.isfile(os.path.join(ext_dir, "gemini-usage.jsonl")),
        "cursor": cursor_installed,
        "copilot": copilot_installed,
        "opencode": os.path.isfile(_opencode_db_path())
        or aos.get("go_30d", 0) > 0,
    }
    active_counts = detect_active_agents(now)
    for it in items:
        it["present"] = bool(present.get(it["id"], True)) and it["id"] not in hide and it.get("label") not in hide
        act_n = int(active_counts.get(it["id"], 0))
        it["active"] = act_n > 0
        it["active_sessions"] = act_n
        if act_n > 0:
            live_tag = T(f"稼働中({act_n})", f"Live ({act_n})")
            for v in it.get("views") or []:
                t1 = v.get("tip1") or it.get("label", "")
                if live_tag not in t1:
                    v["tip1"] = f"● {live_tag} · {t1}"

    # 表示中AIのうち実数値が一番多く埋まるスロットを自動推奨（同数なら week 優先、次に 5h）
    slot_scores = {"week": 0, "5h": 0, "extra": 0}
    for it in items:
        if not it.get("present"):
            continue
        for v in it.get("views") or []:
            sl = v.get("slot")
            if sl in slot_scores and v.get("percent") is not None:
                slot_scores[sl] += 1
    recommended_slot = max(("week", "5h", "extra"), key=lambda s: slot_scores[s])

    out = {
        "updated_at": int(now),
        "updated_str": fmt_jst(now),
        "recommended_slot": recommended_slot,
        "active_agents": {k: v for k, v in active_counts.items() if v > 0},
        "items": items,
    }
    _save_last_payload(out)
    if "--bg-refresh" in sys.argv:
        return
    if is_statusline:
        sys.stdout.write(format_statusline(out, slot=_parse_slot_arg(sys.argv[1:])) + "\n")
        return
    json.dump(out, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
