# -*- coding: utf-8 -*-
"""emotion 插件 · 旧 sentiment 回退、涨停池与 sector_ladder 交叉校验。"""
from __future__ import annotations

import contextlib
import json
import os
import re
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import paths
from app.shared.plugin_kit import load_sibling_module

engine = load_sibling_module(__file__, __package__ or "", "emotion", "engine")

CACHE_DIRNAME = "xiaoshi_cache"
LIMITUP_RE = re.compile(r"hithink_(\d{8})_limitup\.json$")
LADDER_RE = re.compile(r"hithink_(\d{8})_ladder\.json$")
SECTOR_LADDER_RE = re.compile(r"sector_ladder_(\d{8})\.json$")
PROMOTION_LEVELS, MIN_PROMOTION_SAMPLE, CACHE_TTL_S = (2, 3, 4, 5), engine.MIN_PROMOTION_SAMPLE, 180.0
_SENTIMENT_COLUMNS = (
    "trade_date", "zt_total", "zt_ever", "dt_total", "height", "lb2plus", "up_cnt", "down_cnt",
    "reseal_rate", "stage", "stage_note", "promotion_2b", "promotion_3b", "promotion_4b", "promotion_5b", "premium",
)

cache_dir = lambda: Path(paths.SUMMER_TOOLS_DIR) / CACHE_DIRNAME
panel_dir = lambda: Path(paths.DATA_DIR) / "panel"


def _read_json(path: Path) -> Optional[Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _dir_sig(base: Path, pattern: "re.Pattern[str]") -> Tuple[int, float]:
    if not base.is_dir():
        return (0, 0.0)
    count, newest = 0, 0.0
    for name in os.listdir(base):
        if pattern.search(name):
            count += 1
            with contextlib.suppress(OSError):
                newest = max(newest, (base / name).stat().st_mtime)
    return (count, round(newest, 3))


def _limitup_levels(payload: Any) -> Optional[Dict[int, set]]:
    try:
        items = payload["data"]["data"]["item"]
    except (TypeError, KeyError):
        return None
    levels: Dict[int, set] = {}
    for row in items or []:
        if (code := row.get("thscode") or row.get("ticker")) and isinstance(cnt := row.get("continue_day_cnt"), (int, float)):
            levels.setdefault(int(cnt), set()).add(code)
    return levels


def _ladder_levels(payload: Any) -> Optional[Dict[int, set]]:
    try:
        inner = payload["data"]["data"]
        date_list, items = inner["window"]["date_list"], inner["item"]
    except (TypeError, KeyError):
        return None
    today, levels = (date_list[0] if date_list else None), {}
    for row in items or []:
        if today and row.get("date") != today:
            continue
        for board in (row.get("boards") or {}).values():
            if isinstance(board, list):
                for s in board:
                    if (code := s.get("thscode") or s.get("ticker")) and isinstance(num := s.get("board_num"), (int, float)):
                        levels.setdefault(int(num), set()).add(code)
    return levels


def _scan_pool(base: Path, wm8: str = "") -> Tuple[Dict[str, Dict[int, set]], Dict[str, str]]:
    pool, src = {}, {}
    if not base.is_dir():
        return pool, src
    names = sorted(os.listdir(base))
    for rx, parser, tag in ((LIMITUP_RE, _limitup_levels, "limitup"), (LADDER_RE, _ladder_levels, "ladder")):
        for name in names:
            if (m := rx.search(name)) and not (wm8 and m.group(1) > wm8) and not (tag == "ladder" and m.group(1) in pool):
                if (levels := parser(_read_json(base / name))):
                    pool[m.group(1)], src[m.group(1)] = levels, tag
    return pool, src


def load_pool(in_replay: bool, wm8: str, file_cache: Dict[str, Any], base: Optional[Path] = None) -> Tuple[Dict[str, Dict[int, set]], Dict[str, str]]:
    base = base or cache_dir()
    if in_replay:
        return _scan_pool(base, wm8) if wm8 else ({}, {})
    sig = _dir_sig(base, LIMITUP_RE) + _dir_sig(base, LADDER_RE)
    if (cached := file_cache.get("pool")) and cached[0] == sig and (time.time() - cached[1]) < CACHE_TTL_S:
        return cached[2]
    res = _scan_pool(base)
    file_cache["pool"] = (sig, time.time(), res)
    return res


def derive_promotions(pool: Dict[str, Dict[int, set]], trade_dates: Optional[List[str]] = None) -> Dict[str, Dict[str, Any]]:
    dates = sorted(pool)
    td_s = sorted({str(d) for d in trade_dates if d}) if trade_dates else []
    prev_td_of = {td_s[i]: td_s[i - 1] for i in range(1, len(td_s))} if td_s else None
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(1, len(dates)):
        date, prev = dates[i], dates[i - 1]
        if prev_td_of is not None and date in prev_td_of and prev != prev_td_of[date]:
            continue
        row: Dict[str, Any] = {"prev_date": prev}
        for n in PROMOTION_LEVELS:
            base_set, up_set = pool[prev].get(n) or set(), pool[date].get(n + 1) or set()
            hit = base_set & up_set
            row[f"promotion_{n}b"] = (len(hit) / len(base_set)) if base_set else None
            row[f"base_{n}b"], row[f"hit_{n}b"] = len(base_set), len(hit)
        out[date] = row
    return out


def load_sentiment(conn, wm8: str = "") -> List[Dict[str, Any]]:
    tail = " AND trade_date <= ? ORDER BY trade_date" if wm8 else " ORDER BY trade_date"
    return [dict(r) for r in conn.execute(f"SELECT {', '.join(_SENTIMENT_COLUMNS)} FROM sentiment WHERE ts='close'{tail}", (wm8,) if wm8 else ())]


def load_promotions(conn, in_replay: bool, wm8: str, file_cache: Dict[str, Any], base: Optional[Path] = None) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    pool, pool_source = load_pool(in_replay, wm8, file_cache, base=base)
    tail = " AND trade_date <= ? ORDER BY trade_date" if (in_replay and wm8) else " ORDER BY trade_date"
    db_rows = [dict(r) for r in conn.execute(f"SELECT trade_date, promotion_2b FROM sentiment WHERE ts='close'{tail}", (wm8,) if (in_replay and wm8) else ())]
    derived = derive_promotions(pool, trade_dates=[str(r["trade_date"]) for r in db_rows if r.get("trade_date")])
    samples = {d: {"rate": float(row["promotion_2b"]), "base": row.get("base_2b"), "source": pool_source.get(d, "limitup")} for d, row in derived.items() if row.get("promotion_2b") is not None}
    for r in db_rows:
        if r["promotion_2b"] is not None:
            with contextlib.suppress(TypeError, ValueError):
                samples[str(r["trade_date"])] = {"rate": float(r["promotion_2b"]) / 100.0, "base": None, "source": "db"}
    avail = sorted(samples)
    meta = {
        "factor_available": bool(avail), "n_dates": len(avail), "first_date": avail[0] if avail else None, "last_date": avail[-1] if avail else None,
        "origin": {d: samples[d]["source"] for d in avail}, "min_sample": MIN_PROMOTION_SAMPLE, "base_threshold": engine.PROMOTION_BASE,
        "label": engine.PROMOTION_LABEL, "pool_dates": len(pool), "pool_first": min(pool) if pool else None, "pool_last": max(pool) if pool else None,
        "premium_available": False, "premium_reason": "旧 sentiment 回退模式（库内无 kline 表），无法现算昨日涨停股今日涨幅",
        "caliber": f"回退口径：sentiment + xiaoshi_cache 涨停池；分母 < {MIN_PROMOTION_SAMPLE} 只不给分",
    }
    return samples, meta


def _scan_ladder_totals(base: Path, wm8: str = "") -> Dict[str, float]:
    out: Dict[str, float] = {}
    if not base.is_dir():
        return out
    for name in os.listdir(base):
        if (m := SECTOR_LADDER_RE.search(name)) and not (wm8 and m.group(1) > wm8):
            if isinstance(payload := _read_json(base / name), dict) and payload.get("limitup_total") is not None:
                with contextlib.suppress(TypeError, ValueError):
                    out[m.group(1)] = float(payload["limitup_total"])
    return out


def sector_ladder_totals(in_replay: bool, wm8: str, file_cache: Dict[str, Any], replay_cache: "OrderedDict[Any, Any]", lock: Any, lru_put: Any, base: Optional[Path] = None) -> Dict[str, float]:
    base = base or panel_dir()
    if in_replay:
        if not wm8:
            return {}
        r_key = ("ladder_totals", str(base), wm8, _dir_sig(base, SECTOR_LADDER_RE))
        with lock:
            if (hit_r := replay_cache.get(r_key)) is not None:
                replay_cache.move_to_end(r_key)
                return dict(hit_r)
        out_r = _scan_ladder_totals(base, wm8)
        lru_put(replay_cache, r_key, dict(out_r))
        return out_r
    cached, now_ts = file_cache.get("ladder_totals"), time.time()
    if cached and cached[3] == base and (now_ts - cached[1]) < CACHE_TTL_S:
        return cached[2]
    sig = _dir_sig(base, SECTOR_LADDER_RE)
    out = cached[2] if (cached and cached[3] == base and cached[0] == sig) else _scan_ladder_totals(base)
    file_cache["ladder_totals"] = (sig, now_ts, out, base)
    return out


def attach_cross_checks(series: Sequence[Dict[str, Any]], totals: Dict[str, float]) -> Dict[str, Any]:
    diffs = [{"date": p["date"], "sector_ladder": ref, "sentiment": p["zt_total"]} for p in series if (ref := totals.get(p["date"])) is not None and p.get("zt_total") is not None and abs(ref - float(p["zt_total"])) > 0.5]
    return {"sector_ladder_files": len(totals), "zt_total_mismatch": diffs[:10], "zt_total_mismatch_n": len(diffs)}
