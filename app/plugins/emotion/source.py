# -*- coding: utf-8 -*-
"""emotion 插件 · 取数层 v2.0（只读；沪深非 ST kline 现算 + 缓存 + 盘中叠加 + 旧库回退）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import json
import threading
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from app.core import paths
from app.core.contract import get_sim_context, is_replay
from app.shared import live_overlay
from app.shared.plugin_kit import load_sibling_module

engine = load_sibling_module(__file__, __package__ or "", "emotion", "engine")
calc = load_sibling_module(__file__, __package__ or "", "emotion", "calc")
legacy = load_sibling_module(__file__, __package__ or "", "emotion", "legacy")

PROMOTION_LEVELS = legacy.PROMOTION_LEVELS
MIN_PROMOTION_SAMPLE = engine.MIN_PROMOTION_SAMPLE
DISK_CACHE_NAME, CACHE_SCHEMA_VERSION, PK_BATCH_SIZE = "daily_stats_v2", 3, 500
_ANCHOR_CODES: Tuple[str, ...] = ("000001.SH", "000001.SZ", "600519.SH", "600000.SH", "300750.SZ")
_POINT_DAY_FIELDS = ("stage", "stage_note", "zt_total", "zt_ever", "dt_total", "height", "lb2plus", "up_cnt", "down_cnt", "reseal_rate")

_FILE_CACHE: Dict[str, Any] = {}
_DAILY_MEM_CACHE: Dict[str, Any] = {}
_NAMES_MEM_CACHE: Dict[str, Any] = {}
_REPLAY_CACHE_LOCK = threading.RLock()
_REPLAY_MEM_MAX = 16
_REPLAY_MEM_CACHE: "OrderedDict[Tuple[Any, ...], Dict[str, Any]]" = OrderedDict()
_REPLAY_FILE_CACHE: "OrderedDict[Tuple[Any, ...], Any]" = OrderedDict()

cache_dir = legacy.cache_dir
panel_dir = legacy.panel_dir
derive_promotions = legacy.derive_promotions


def _sim_watermark() -> Tuple[bool, str]:
    if not is_replay():
        return False, ""
    wm = str(getattr(get_sim_context(), "daily_watermark", "") or "").replace("-", "")[:8]
    return True, (wm if len(wm) == 8 and wm.isdigit() else "")


def _lru_put(cache: "OrderedDict[Any, Any]", key: Any, val: Any) -> None:
    with _REPLAY_CACHE_LOCK:
        cache[key] = val
        cache.move_to_end(key)
        while len(cache) > _REPLAY_MEM_MAX:
            cache.popitem(last=False)


def _file_sig(p: Path) -> Optional[Tuple[str, int, int]]:
    try:
        rp = p.resolve()
        if rp.is_file():
            st = rp.stat()
            return (str(rp), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        pass
    return None


def _load_stock_names_bundle(ctx: Any = None) -> Tuple[Dict[str, str], str, Dict[str, str], List[str]]:
    sn_path = paths.json_path("stock_names")
    file_sig = _file_sig(Path(sn_path)) if sn_path is not None else None
    jread_fn = getattr(ctx, "json_read", None) if ctx is not None else None
    unpatched = ctx is None or (type(ctx).__name__ == "PluginContext" and getattr(jread_fn, "__func__", None) is getattr(type(ctx), "json_read", None))
    use_cache = file_sig is not None and unpatched
    if use_cache and (cached := _NAMES_MEM_CACHE.get("bundle")) is not None and cached[0] == file_sig:
        return cached[1]
    raw: Any = None
    if callable(jread_fn):
        with contextlib.suppress(Exception):
            raw = jread_fn("stock_names")
    elif ctx is None and sn_path is not None and Path(sn_path).is_file():
        with contextlib.suppress(OSError, ValueError):
            raw = json.loads(Path(sn_path).read_text(encoding="utf-8"))
    names_map = calc.parse_stock_names(raw)
    if not names_map:
        res: Tuple[Dict[str, str], str, Dict[str, str], List[str]] = ({}, "empty", {}, [])
    else:
        crc = zlib.crc32("|".join(f"{k}:{names_map[k]}" for k in sorted(names_map)).encode("utf-8")) & 0xFFFFFFFF
        eligible = calc.filter_eligible_names(names_map, exclude_nc=False)
        res = (names_map, f"{len(names_map)}:{crc:08x}", eligible, sorted(eligible))
    if use_cache:
        _NAMES_MEM_CACHE["bundle"] = (file_sig, res)
    return res


def _existing_tables(conn) -> Set[str]:
    try:
        return {str(r[0]) for r in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')").fetchall() if r and r[0]}
    except Exception:  # noqa: BLE001
        return set()


def _table_columns_info(conn, table_name: str) -> Dict[str, str]:
    try:
        return {str(r[1]): str(r[2] or "").upper() for r in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()}
    except Exception:  # noqa: BLE001
        return {}


def _db_file_sig(conn) -> Optional[Tuple[str, int, int]]:
    try:
        for _seq, name, db_file in conn.execute("PRAGMA database_list"):
            if name == "main" and db_file:
                return _file_sig(Path(db_file))
    except Exception:  # noqa: BLE001
        pass
    return None


def _wm_sql(base_sql: str, params: Sequence[Any], wm_val: Any = "", col: str = "trade_date", tail: str = "") -> Tuple[str, Tuple[Any, ...]]:
    return (f"{base_sql} AND {col} <= ?{tail}", (*params, wm_val)) if (wm_val != "" and wm_val is not None) else (f"{base_sql}{tail}", tuple(params))


def _batches_of(codes: Sequence[str]) -> List[Optional[Sequence[str]]]:
    return [codes[i: i + PK_BATCH_SIZE] for i in range(0, len(codes), PK_BATCH_SIZE)] if codes else [None]


def _probe_kline_calendar(conn, eligible_codes: Sequence[str], *, wm8: str = "") -> Tuple[List[str], Optional[str], Optional[str]]:
    lim = len(eligible_codes) if len(eligible_codes) <= 80 else 8
    cal_set: Set[str] = set()
    hits, max_hits = 0, (80 if len(eligible_codes) <= 80 else 3)
    for code in dict.fromkeys(c for c in (*_ANCHOR_CODES, *eligible_codes[:lim]) if c):
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date ASC")
        if (rows := conn.execute(sql, params).fetchall()):
            cal_set.update(d8 for r in rows if (d8 := calc.normalize_date8(r[0])))
            hits += 1
            if hits >= max_hits:
                break
    if not cal_set:
        cur_code = ""
        for _ in range(6):
            row = conn.execute("SELECT ts_code FROM kline WHERE ts_code > ? ORDER BY ts_code ASC LIMIT 1", (cur_code,)).fetchone()
            if not row:
                break
            cur_code = str(row[0])
            sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (cur_code,), wm8, tail=" ORDER BY trade_date ASC")
            cal_set.update(d8 for r in conn.execute(sql, params).fetchall() if (d8 := calc.normalize_date8(r[0])))
    if not cal_set:
        return [], None, None
    dates = sorted(cal_set)
    return dates, dates[0], dates[-1]


def _probe_max_kline_date(conn, eligible_codes: Sequence[str], *, wm8: str = "") -> Optional[str]:
    best, hits = None, 0
    for code in dict.fromkeys((*_ANCHOR_CODES, *eligible_codes[:4])):
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date DESC LIMIT 1")
        row = conn.execute(sql, params).fetchone()
        if row and row[0]:
            if (d8 := calc.normalize_date8(row[0])) and (best is None or d8 > best):
                best = d8
            hits += 1
            if hits >= 2:
                break
    return best


def _load_kline_bars(conn, eligible_codes: Sequence[str], start_date: str, *, wm8: str = "") -> Dict[str, List[Tuple[str, Any, Any, Any, Any]]]:
    bars: Dict[str, List[Tuple[str, Any, Any, Any, Any]]] = {}
    old_rf = getattr(conn, "row_factory", None)
    with contextlib.suppress(Exception):
        conn.row_factory = None
    try:
        for batch in _batches_of(eligible_codes):
            sql, params = (
                _wm_sql(f"SELECT ts_code, trade_date, open, high, close FROM kline WHERE ts_code IN ({','.join('?' * len(batch))}) AND trade_date >= ?", (*batch, start_date), wm8)
                if batch is not None else
                _wm_sql("SELECT ts_code, trade_date, open, high, close FROM kline WHERE trade_date >= ?", (start_date,), wm8)
            )
            for ts_code, td, o, h, c in conn.execute(sql, params):
                code = ts_code if batch is not None else str(ts_code)
                if batch is None and not calc.is_hs_a_share(code):
                    continue
                if (d8 := td if (type(td) is str and len(td) == 8) else calc.normalize_date8(td)):
                    bars.setdefault(code, []).append((d8, o, h, None, c))
    finally:
        if old_rf is not None:
            with contextlib.suppress(Exception):
                conn.row_factory = old_rf
    for lst in bars.values():
        if len(lst) > 1:
            lst.sort(key=lambda x: x[0])
    return bars


def _probe_ipo_first_dates(conn, bars_by_code: Mapping[str, Sequence[Tuple[str, Any, Any, Any, Any]]], *, db_min_date: Optional[str], wm8: str = "") -> Tuple[Dict[str, str], Dict[str, int]]:
    if not bars_by_code or not db_min_date:
        return {}, {}
    window_min = min(b[0][0] for b in bars_by_code.values() if b)
    suspects = list(bars_by_code) if len(bars_by_code) <= 100 else [c for c, b in bars_by_code.items() if b and b[0][0] > window_min]
    first_dates, prior_counts = {}, {}
    for code in suspects:
        first_in_win = bars_by_code[code][0][0]
        sql, params = _wm_sql("SELECT trade_date FROM kline WHERE ts_code = ?", (code,), wm8, tail=" ORDER BY trade_date ASC LIMIT 5")
        if (early := [d8 for r in conn.execute(sql, params).fetchall() if (d8 := calc.normalize_date8(r[0]))]):
            first_dates[code], prior_counts[code] = early[0], sum(1 for d in early if d < first_in_win)
    return first_dates, prior_counts


def _load_ex_dividend_data(conn, tables: Set[str], eligible_codes: Sequence[str], start_date: str, *, wm8: str = "") -> Tuple[Optional[Dict[str, List[Tuple[str, float, float]]]], Optional[Dict[str, Dict[str, Tuple[float, float]]]], str]:
    if "corp_action" in tables:
        cols = _table_columns_info(conn, "corp_action")
        dcol = "event_date" if "event_date" in cols else ("ex_date" if "ex_date" in cols else None)
        if dcol and {"ts_code", "m", "c"}.issubset(cols):
            is_int = "INT" in cols.get(dcol, "")
            sql, params = _wm_sql(f'SELECT ts_code, "{dcol}", m, c FROM corp_action WHERE "{dcol}" >= ?', (int(start_date) if is_int else str(start_date),), (int(wm8) if is_int else str(wm8)) if wm8 else "", col=f'"{dcol}"', tail=f' ORDER BY ts_code, "{dcol}"')
            ca_map: Dict[str, List[Tuple[str, float, float]]] = {}
            for ts_code, ed, m, c in conn.execute(sql, params).fetchall():
                code, d8, mv, cv = str(ts_code), calc.normalize_date8(ed), calc._as_float(m), calc._as_float(c)
                if calc.is_hs_a_share(code) and d8 and mv is not None and mv > 0.0 and cv is not None:
                    ca_map.setdefault(code, []).append((d8, mv, cv))
            return ca_map, None, "corp_action"

    if "factor" in tables and {"ts_code", "trade_date", "qfq_scale", "qfq_offset"}.issubset(_table_columns_info(conn, "factor")):
        fac_map: Dict[str, Dict[str, Tuple[float, float]]] = {}
        for batch in _batches_of(eligible_codes):
            sql, params = (
                _wm_sql(f"SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor WHERE ts_code IN ({','.join('?' * len(batch))}) AND trade_date >= ?", (*batch, start_date), wm8)
                if batch is not None else
                _wm_sql("SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor WHERE trade_date >= ?", (start_date,), wm8)
            )
            for ts_code, td, sc, off in conn.execute(sql, params):
                code = str(ts_code)
                if batch is None and not calc.is_hs_a_share(code):
                    continue
                d8, sv, ov = calc.normalize_date8(td), calc._as_float(sc), calc._as_float(off)
                if d8 and sv is not None and sv > 0.0 and ov is not None:
                    fac_map.setdefault(code, {})[d8] = (sv, ov)
        return None, fac_map, "factor"
    return None, None, "none"


def _load_sentiment_stages(conn, tables: Set[str], *, wm8: str = "") -> Dict[str, Tuple[Optional[str], Optional[str]]]:
    if "sentiment" not in tables or not {"trade_date", "ts", "stage"}.issubset(cols := _table_columns_info(conn, "sentiment")):
        return {}
    sel = "trade_date, stage, stage_note" if "stage_note" in cols else "trade_date, stage, NULL"
    try:
        sql, params = _wm_sql(f"SELECT {sel} FROM sentiment WHERE ts='close'", (), wm8, tail=" ORDER BY trade_date")
        return {d8: (str(st), None if note is None else str(note)) for td, st, note in conn.execute(sql, params).fetchall() if (d8 := calc.normalize_date8(td)) and st}
    except Exception:  # noqa: BLE001
        return {}


def _cache_matches(doc: Any, *, max_kline_date: str, names_sig: str, db_sig: Tuple[str, int, int], need_days: int) -> bool:
    return (isinstance(doc, dict) and doc.get("schema") == CACHE_SCHEMA_VERSION
            and doc.get("max_kline_date") == max_kline_date and doc.get("names_sig") == names_sig
            and (doc.get("db_file"), doc.get("db_mtime_ns"), doc.get("db_size")) == db_sig
            and int(doc.get("need_days") or 0) >= need_days and isinstance(doc.get("days"), list))


def _read_daily_cache(ctx: Any, *, max_kline_date: str, names_sig: str, db_sig: Optional[Tuple[str, int, int]], need_days: int) -> Optional[Dict[str, Any]]:
    if db_sig is None:
        return None
    kw = dict(max_kline_date=max_kline_date, names_sig=names_sig, db_sig=db_sig, need_days=need_days)
    if _cache_matches(mem := _DAILY_MEM_CACHE.get(DISK_CACHE_NAME), **kw):
        return mem
    if callable(cread := getattr(ctx, "cache_read", None) if ctx is not None else None):
        with contextlib.suppress(Exception):
            if _cache_matches(disk := cread(DISK_CACHE_NAME), **kw):
                _DAILY_MEM_CACHE[DISK_CACHE_NAME] = disk
                return disk
    return None


def _compute_or_load_kline_history(
    conn, *, history_days: int, ctx: Any, tables: Set[str], names_sig: str,
    eligible_names: Dict[str, str], eligible_codes: List[str], in_replay: bool, wm8: str,
) -> Optional[Dict[str, Any]]:
    need_days = max((int(history_days) if history_days and history_days > 0 else 60) + 60, 260)
    db_sig, eff_wm = _db_file_sig(conn), (wm8 if in_replay else "")

    if in_replay and wm8 and db_sig is not None:
        key = (wm8, names_sig, db_sig)
        with _REPLAY_CACHE_LOCK:
            doc_r = _REPLAY_MEM_CACHE.get(key)
            if isinstance(doc_r, dict) and doc_r.get("schema") == CACHE_SCHEMA_VERSION and int(doc_r.get("need_days") or 0) >= need_days and isinstance(doc_r.get("days"), list):
                _REPLAY_MEM_CACHE.move_to_end(key)
                return doc_r
    elif not in_replay and db_sig is not None:
        if (fast_max := _probe_max_kline_date(conn, eligible_codes)) and (hit := _read_daily_cache(ctx, max_kline_date=fast_max, names_sig=names_sig, db_sig=db_sig, need_days=need_days)) is not None:
            return hit

    cal_dates, db_min_date, max_kline_date = _probe_kline_calendar(conn, eligible_codes, wm8=eff_wm)
    if len(cal_dates) < 2 or not max_kline_date:
        return None
    if not in_replay and db_sig is not None and (hit := _read_daily_cache(ctx, max_kline_date=max_kline_date, names_sig=names_sig, db_sig=db_sig, need_days=need_days)) is not None:
        return hit

    start_date = cal_dates[-(need_days + 1)] if len(cal_dates) > need_days + 1 else cal_dates[0]
    if not (bars_by_code := _load_kline_bars(conn, eligible_codes, start_date, wm8=eff_wm)):
        return None
    stock_first_dates, prior_counts = _probe_ipo_first_dates(conn, bars_by_code, db_min_date=db_min_date, wm8=eff_wm)
    corp_actions, factors, ex_div_source = _load_ex_dividend_data(conn, tables, eligible_codes, start_date, wm8=eff_wm)
    days, last_zt_streaks, recent_ipo_counts = calc.compute_daily_metrics(
        bars_by_code, eligible_names=eligible_names or None, corp_actions=corp_actions, factors=factors,
        stock_first_dates=stock_first_dates, db_min_date=db_min_date, prior_bar_counts=prior_counts,
    )
    if not days:
        return None
    sent_stages, prev_day = _load_sentiment_stages(conn, tables, wm8=eff_wm), None
    for d in days:
        d["stage"], d["stage_note"] = sent_stages[d["trade_date"]] if d["trade_date"] in sent_stages else calc.infer_stage(d, prev_day)
        prev_day = d

    doc: Dict[str, Any] = {
        "schema": CACHE_SCHEMA_VERSION, "max_kline_date": max_kline_date, "names_sig": names_sig,
        "db_file": db_sig[0] if db_sig else None, "db_mtime_ns": db_sig[1] if db_sig else None,
        "db_size": db_sig[2] if db_sig else None, "need_days": need_days, "ex_div_source": ex_div_source,
        "sentiment_present": bool(sent_stages), "eligible_count": len(eligible_codes),
        "days": days, "last_zt_streaks": last_zt_streaks, "recent_ipo_counts": recent_ipo_counts,
    }
    if db_sig is not None:
        if in_replay:
            if wm8:
                _lru_put(_REPLAY_MEM_CACHE, (wm8, names_sig, db_sig), doc)
        else:
            _DAILY_MEM_CACHE[DISK_CACHE_NAME] = doc
            if callable(cwrite := getattr(ctx, "cache_write", None) if ctx is not None else None):
                with contextlib.suppress(Exception):
                    cwrite(DISK_CACHE_NAME, doc)
    return doc


def _extract_hm(raw: Any) -> Optional[str]:
    s = str(raw or "").strip()
    s = s[11:] if (len(s) >= 16 and s[10] in (" ", "T")) else s
    if len(s) >= 5 and s[2] == ":" and s[:2].isdigit() and s[3:5].isdigit():
        hh, mm = int(s[:2]), int(s[3:5])
        if 0 <= hh < 24 and 0 <= mm < 60:
            return f"{hh:02d}:{mm:02d}"
    return None


def _resolve_live_state(
    ctx: Any, *, latest_kline_date: str, last_zt_streaks: Mapping[str, int],
    recent_ipo_counts: Mapping[str, int], names_map: Mapping[str, str], in_replay: bool,
    now: Optional[_dt.datetime] = None,
) -> Dict[str, Any]:
    closed: Dict[str, Any] = {"live_phase": "CLOSE", "is_live": False, "live_time": None, "live_progress": None, "live_early": False, "live_row": None, "preopen_premium": None}
    if in_replay or ctx is None:
        return closed
    should_live, _ = live_overlay.should_overlay(ctx, latest_kline_date, now=now)
    if not should_live:
        q_mod = getattr(ctx, "quotes", None)
        if getattr(q_mod, "__name__", "") == "app.core.quotes" and getattr(getattr(q_mod, "live_snapshot", None), "__module__", "") == "app.core.live_quotes":
            return closed
    snap = live_overlay.get_live_snapshot(ctx, include_etf=False, allow_fetch=should_live, wait_s=1.0 if should_live else 0.0, now=now)
    quotes = snap.get("quotes") if isinstance(snap, Mapping) else None
    quote_date = calc.normalize_date8(snap.get("trade_date") if isinstance(snap, Mapping) else None)
    if not quote_date or not isinstance(quotes, Mapping) or not quotes or (latest_kline_date and quote_date <= latest_kline_date):
        return closed

    hm = (_extract_hm(snap.get("asof")) or (now.strftime("%H:%M") if now is not None else None)
          or max((c for rec in quotes.values() if isinstance(rec, Mapping) and (c := _extract_hm(rec.get("quote_time")))), default="")
          or _dt.datetime.now().strftime("%H:%M"))
    is_frozen = bool(snap.get("frozen_close")) or str(snap.get("phase") or "") == "post_close"
    elig = calc.filter_eligible_names(names_map, exclude_nc=True) if names_map else None
    if is_frozen or hm >= "15:00":
        lr = calc.compute_live_day(quote_date, quotes, last_zt_streaks, eligible_names_live=elig, use_orderbook=False, recent_ipo_counts=recent_ipo_counts)
        return closed if lr is None else {**closed, "live_phase": "POST_CLOSE_LIVE", "is_live": True, "live_time": "15:00", "live_progress": 1.0, "live_row": lr}
    if hm >= "09:30":
        lr = calc.compute_live_day(quote_date, quotes, last_zt_streaks, eligible_names_live=elig, use_orderbook=True, recent_ipo_counts=recent_ipo_counts)
        return closed if lr is None else {**closed, "live_phase": "INTRADAY", "is_live": True, "live_time": hm, "live_progress": engine.intraday_zt_progress(hm), "live_early": hm < "09:45", "live_row": lr}
    if hm >= "09:25":
        return {**closed, "live_phase": "PREOPEN", "live_time": hm, "preopen_premium": calc.compute_preopen_premium(quotes, last_zt_streaks, eligible_names_live=elig)}
    return closed


def _base_payload(*, today: Optional[Dict[str, Any]], window: List[Dict[str, Any]], full_n: int, n_trade_dates: int,
                  promotion: Dict[str, Any], checks: Dict[str, Any], caliber: Dict[str, Any], live: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    lv = live or {}
    return {
        "ok": True, "asof": today["date"] if today else None,
        "is_live": bool(lv.get("is_live", False)), "live_phase": lv.get("live_phase", "CLOSE"),
        "live_time": lv.get("live_time"), "live_progress": lv.get("live_progress"), "live_early": bool(lv.get("live_early", False)),
        "premium": today.get("premium") if today else None, "preopen_premium": lv.get("preopen_premium"),
        "today": today, "history": window, "history_full_n": full_n, "n_trade_dates": n_trade_dates,
        "window": engine.WINDOW, "base_score": engine.BASE_SCORE,
        "bands": [{"lower": lo, "label": lbl} for lo, lbl in engine.BANDS],
        "burst_sign": engine.BURST_SIGN, "min_promotion_sample": engine.MIN_PROMOTION_SAMPLE,
        "caliber_version": engine.CALIBER_VERSION, "caliber_revised": engine.CALIBER_REVISED, "caliber_revision_note": engine.CALIBER_REVISION_NOTE,
        "promotion": promotion, "checks": checks, "caliber": caliber,
    }


def _enrich_point(point: Dict[str, Any], row: Dict[str, Any], *, rate: Any, base: Any, src: Any,
                  promo_detail: Any = None, premium: Any = None, is_live: bool = False,
                  live_phase: str = "CLOSE", live_time: Optional[str] = None, live_progress: Optional[float] = None,
                  live_early: bool = False, preopen_premium: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    point.update({k: row.get(k) for k in _POINT_DAY_FIELDS})
    point.update({
        "promotion_2b": rate, "promotion_base": base, "promotion_source": src, "promotion_label": engine.PROMOTION_LABEL,
        "promotions_detail": promo_detail, "premium": premium, "is_live": bool(is_live), "live_phase": live_phase,
        "live_time": live_time, "live_progress": live_progress, "live_early": bool(live_early), "preopen_premium": preopen_premium,
    })
    return point


def _cross_checks(series: Sequence[Dict[str, Any]], in_replay: bool, wm8: str) -> Dict[str, Any]:
    totals = legacy.sector_ladder_totals(in_replay, wm8, _FILE_CACHE, _REPLAY_FILE_CACHE, _REPLAY_CACHE_LOCK, _lru_put, base=panel_dir())
    return legacy.attach_cross_checks(series, totals)


def build_payload(conn, history_days: int = 60, ctx: Any = None, *, now: Optional[_dt.datetime] = None) -> Dict[str, Any]:
    tables = _existing_tables(conn)
    in_replay, wm8 = _sim_watermark()
    if "kline" in tables:
        names_map, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
        hist_pkg = _compute_or_load_kline_history(
            conn, history_days=history_days, ctx=ctx, tables=tables, names_sig=names_sig,
            eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=in_replay, wm8=wm8,
        )
        if hist_pkg and hist_pkg.get("days"):
            days: List[Dict[str, Any]] = hist_pkg["days"]
            promotions = {d["trade_date"]: {"rate": az["rate"], "base": az.get("base"), "source": "kline_calc"}
                          for d in days if (az := (d.get("promotions_detail") or {}).get("all_zt") or {}).get("rate") is not None}
            series = engine.score_series(days, promotions)
            for pt, dr in zip(series, days):
                az = (dr.get("promotions_detail") or {}).get("all_zt") or {}
                _enrich_point(pt, dr, rate=az.get("rate"), base=az.get("base"), src="kline_calc", promo_detail=dr.get("promotions_detail"), premium=dr.get("premium"))
            live = _resolve_live_state(
                ctx, latest_kline_date=str(hist_pkg.get("max_kline_date") or days[-1]["trade_date"]),
                last_zt_streaks=hist_pkg.get("last_zt_streaks") or {}, recent_ipo_counts=hist_pkg.get("recent_ipo_counts") or {},
                names_map=names_map, in_replay=in_replay, now=now,
            )
            if live["is_live"] and live.get("live_row") is not None:
                lr = dict(live["live_row"])
                lr["stage"], lr["stage_note"] = calc.infer_stage(lr, days[-1])
                az_l = (lr.get("promotions_detail") or {}).get("all_zt") or {}
                lpt = engine.score_live_point(lr, days, promotion_rate=az_l.get("rate"), promotion_base=az_l.get("base"), live_progress=live["live_progress"])
                _enrich_point(lpt, lr, rate=az_l.get("rate"), base=az_l.get("base"), src="live_quotes", promo_detail=lr.get("promotions_detail"),
                              premium=lr.get("premium"), is_live=True, live_phase=live["live_phase"], live_time=live["live_time"], live_progress=live["live_progress"], live_early=live["live_early"])
                series.append(lpt)
            elif live["live_phase"] == "PREOPEN" and series:
                series[-1].update({"live_phase": "PREOPEN", "live_time": live["live_time"], "preopen_premium": live["preopen_premium"]})
            promo_dates = [p["date"] for p in series if p.get("promotion_2b") is not None]
            has_prem, ex_src = any(p.get("premium") is not None for p in series), hist_pkg.get("ex_div_source") or "none"
            promo_meta = {
                "factor_available": bool(promo_dates), "n_dates": len(promo_dates),
                "first_date": promo_dates[0] if promo_dates else None, "last_date": promo_dates[-1] if promo_dates else None,
                "min_sample": engine.MIN_PROMOTION_SAMPLE, "base_threshold": engine.PROMOTION_BASE, "label": engine.PROMOTION_LABEL,
                "pool_dates": len(series), "pool_first": series[0]["date"], "pool_last": series[-1]["date"], "premium_available": has_prem,
                "premium_reason": "基于沪深非 ST 日线与除权昨收现算昨日全涨停股今日涨幅（含 09:25 竞价溢价），暂不入 6 因子总分" if has_prem else "当前样本不足 2 个相邻交易日，暂无法计算昨日涨停溢价",
                "caliber": f"3C 涨停连板率 = |昨日全涨停 ∩ 今日涨停| / |昨日全涨停|（中性基准 20%，分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分）；副栏并列展示 1进2 与 ≥2板综合",
            }
            caliber = {
                "version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE,
                "source": f"track_pool.db::kline 现算（除权源={ex_src}）+ stock_names.json" + (" + LiveQuoteHub 盘中实时" if live["is_live"] else ""),
                "universe": "仅沪深非 ST A 股（60/68.SH、00/30.SZ，剔北交所/ST/退/上市前5日新股；盘中叠加剔 N/C）" if names_map else "仅沪深 A 股（60/68.SH、00/30.SZ，未提供 stock_names.json 时跳过 ST 名称过滤）",
                "ex_dividend_source": ex_src, "st_lookahead_note": "历史回溯按当日 stock_names.json 剔除 ST/退，67 日实测摘戴帽前视偏差约 0.27%",
                "stage": "sentiment.stage 优先，缺失时由现算轻规则兜底；与连续分并列展示、不合并", "window_includes_today": True, "live_window_isolated": True,
                "burst_formula": "clamp(20 − 炸板率×100, ±20)；盘中曾涨停 <10 只暂不给分",
                "promotion_formula": f"clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分",
            }
            return _base_payload(today=series[-1], window=series[-history_days:] if history_days and history_days > 0 else series,
                                 full_n=len(series), n_trade_dates=len(series), promotion=promo_meta, checks=_cross_checks(series, in_replay, wm8), caliber=caliber, live=live)

    if "sentiment" in tables:
        rows = legacy.load_sentiment(conn, wm8 if in_replay else "")
        promotions, promo_meta = legacy.load_promotions(conn, in_replay, wm8, _FILE_CACHE, base=cache_dir())
        series = engine.score_series(rows, promotions)
        by_date = {r["trade_date"]: r for r in rows}
        for pt in series:
            s = promotions.get(pt["date"]) or {}
            _enrich_point(pt, by_date.get(pt["date"]) or {}, rate=s.get("rate"), base=s.get("base"), src=s.get("source"))
        caliber = {
            "version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE,
            "source": "track_pool.db::sentiment (ts=close) + xiaoshi_cache 涨停池（无 kline 回退）",
            "stage": "stage/stage_note 是规则硬判，与打分并列展示、不合并", "window_includes_today": True,
            "burst_formula": "clamp(20 − 炸板率×100, ±20)",
            "promotion_formula": f"clamp((涨停连板率 − 0.20) × 100, ±15)；分母 < {engine.MIN_PROMOTION_SAMPLE} 只不给分",
        }
        return _base_payload(
            today=series[-1] if series else None, window=series[-history_days:] if history_days and history_days > 0 else series,
            full_n=len(series), n_trade_dates=len(rows), promotion={k: v for k, v in promo_meta.items() if k != "origin"},
            checks=_cross_checks(series, in_replay, wm8), caliber=caliber,
        )

    return _base_payload(
        today=None, window=[], full_n=0, n_trade_dates=0,
        promotion={"factor_available": False, "n_dates": 0, "min_sample": engine.MIN_PROMOTION_SAMPLE},
        checks={"sector_ladder_files": 0, "zt_total_mismatch": [], "zt_total_mismatch_n": 0},
        caliber={"version": engine.CALIBER_VERSION, "revised": engine.CALIBER_REVISED, "revision_note": engine.CALIBER_REVISION_NOTE},
    )


def load_daily_history(conn, *, min_days: int = 260, ctx: Any = None) -> Tuple[List[Dict[str, Any]], str]:
    tables = _existing_tables(conn)
    if "kline" not in tables:
        return [], "none"
    in_replay, wm8 = _sim_watermark()
    _, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn, history_days=max(int(min_days) - 60, 200), ctx=ctx, tables=tables,
        names_sig=names_sig, eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=in_replay, wm8=wm8,
    )
    if not (days := (hist_pkg or {}).get("days") or []):
        return [], "none"
    return [{
        "trade_date": str(d.get("trade_date") or ""),
        **{k: d.get(k) for k in ("up_cnt", "down_cnt", "zt_total", "dt_total", "zt_ever", "height", "lb2plus")},
        "promotion_2b": None if (pr := ((d.get("promotions_detail") or {}).get("all_zt") or {}).get("rate")) is None else round(float(pr) * 100.0, 4),
        "promotion_base": ((d.get("promotions_detail") or {}).get("all_zt") or {}).get("base"),
    } for d in days], "emotion_v2"


def prewarm_replay(conn, *, wm8: str, history_days: int = 200, ctx: Any = None) -> Dict[str, Any]:
    if not (w8 := calc.normalize_date8(wm8)):
        return {"ok": False, "reason": "invalid_wm8"}
    if "kline" not in (tables := _existing_tables(conn)):
        return {"ok": False, "reason": "no_kline_table"}
    _, names_sig, eligible_names, eligible_codes = _load_stock_names_bundle(ctx)
    hist_pkg = _compute_or_load_kline_history(
        conn, history_days=max(int(history_days or 200), 200), ctx=ctx, tables=tables,
        names_sig=names_sig, eligible_names=eligible_names, eligible_codes=eligible_codes, in_replay=True, wm8=w8,
    )
    return {"ok": bool(hist_pkg and hist_pkg.get("days")), "wm8": w8, "days": len((hist_pkg or {}).get("days") or [])}


def clear_cache() -> None:
    _FILE_CACHE.clear()
    _DAILY_MEM_CACHE.clear()
    _NAMES_MEM_CACHE.clear()
    with _REPLAY_CACHE_LOCK:
        _REPLAY_MEM_CACHE.clear()
        _REPLAY_FILE_CACHE.clear()
