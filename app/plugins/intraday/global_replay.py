# -*- coding: utf-8 -*-
"""历史回放外盘（严格因果截断 + 进程/磁盘双级缓存；零网络库导入）。"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Tuple

REPLAY_DISK_PREFIX = "global_indices_replay_v1_"
REPLAY_CACHE_MAX_DAYS = 16
_REPLAY_LOCK = threading.Lock()
_REPLAY_CACHE: Dict[str, Dict[str, Any]] = {}


def clear_replay_cache() -> None:
    with _REPLAY_LOCK:
        _REPLAY_CACHE.clear()


def _norm_hms(raw: Any, default: str = "15:00:00") -> str:
    parts = str(raw or "").strip().split(":")
    if not parts[0]:
        return default
    try:
        vals = [int(parts[i]) if i < len(parts) else 0 for i in range(3)]
        return f"{max(0, min(23, vals[0])):02d}:{max(0, min(59, vals[1])):02d}:{max(0, min(59, vals[2])):02d}"
    except ValueError:
        return default


def _replay_rec(code: str, spec: Dict[str, Any], ok: bool, **kw: Any) -> Dict[str, Any]:
    return {
        "ok": ok, "code": code, "name": spec["name"], "source": kw.get("source", "none"),
        "degraded_daily": kw.get("degraded_daily", False), "pre_close": kw.get("pre_close"),
        "bars": [[int(t), float(c)] for t, c in kw.get("bars", ())],
        "sess_start": kw.get("sess_start"), "sess_end": kw.get("sess_end"),
        "lunch_gap_min": kw.get("lunch_gap_min", 0), "sym_date": kw.get("sym_date", ""), "error": kw.get("error", ""),
    }


def _select_session(gi: Any, code: str, parsed: Dict[str, Any], target_iso: str, is_us: bool) -> Dict[str, Any]:
    bars: List[Tuple[int, float]] = list(parsed.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed.get("error") or "no_bars"}
    target_day = datetime.strptime(target_iso, "%Y-%m-%d").replace(tzinfo=gi.TZ_BJT)
    spec = gi.SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})
    src = str(parsed.get("source") or "yahoo")
    day_ts = lambda h, m=0: int((target_day + timedelta(hours=h, minutes=m)).timestamp())
    ymd = lambda ts: gi._bjt_dt(ts).strftime("%Y-%m-%d")
    hm = lambda ts: gi._bjt_dt(ts).strftime("%H:%M")

    if is_us:
        causal = [b for b in bars if b[0] <= day_ts(8, 30)]
        if not causal:
            return {"ok": False, "code": code, "error": "no_overnight_us_bars"}
        sessions: List[List[Tuple[int, float]]] = [[causal[0]]]
        for it in causal[1:]:
            (sessions.append([it]) if it[0] - sessions[-1][-1][0] > 6 * 3600 else sessions[-1].append(it))
        picked, pre = sessions[-1], (sessions[-2][-1][1] if len(sessions) >= 2 else parsed.get("pre_close"))
        return _replay_rec(code, spec, True, source=src, pre_close=float(pre) if (pre and pre > 0) else float(picked[0][1]), bars=picked, sess_start=int(picked[0][0]), sess_end=int(picked[0][0]) + 390 * 60, sym_date=ymd(picked[-1][0]))

    if code == "NQ=F":
        day_bars = [b for b in bars if ymd(b[0]) == target_iso and "08:00" <= hm(b[0]) <= "15:00"]
        if not day_bars:
            return {"ok": False, "code": code, "error": "no_asian_nq_bars"}
        pre_cands = [c for ts, c in bars if ymd(ts) == target_iso and "04:50" <= hm(ts) <= "05:59"] or [c for ts, c in bars if ts < day_ts(6)]
        return _replay_rec(code, spec, True, source=src, pre_close=float(pre_cands[-1] if pre_cands else (parsed.get("pre_close") or day_bars[0][1])), bars=day_bars, sess_start=day_ts(8), sess_end=day_ts(15), sym_date=target_iso)

    day_bars = [b for b in bars if ymd(b[0]) == target_iso]
    if not day_bars:
        return {"ok": False, "code": code, "error": f"no_asian_bars_{target_iso}"}
    prev_bars = [b for b in bars if ymd(b[0]) < target_iso]
    return _replay_rec(code, spec, True, source=src, pre_close=float(prev_bars[-1][1] if prev_bars else (parsed.get("pre_close") or day_bars[0][1])), bars=day_bars, sess_start=day_ts(8), sess_end=day_ts(14, 30), lunch_gap_min=int(spec.get("lunch_gap_min") or 0), sym_date=target_iso)


def _select_daily_fallback(gi: Any, code: str, parsed_1d: Dict[str, Any], target_iso: str, is_us: bool) -> Dict[str, Any]:
    bars: List[Tuple[int, float]] = list(parsed_1d.get("bars") or [])
    if not bars:
        return {"ok": False, "code": code, "error": parsed_1d.get("error") or "no_daily_bars"}
    spec = gi.SYMBOL_BY_CODE.get(code, {"code": code, "name": code, "lunch_gap_min": 0})
    dated = [(gi._bjt_dt(ts).strftime("%Y-%m-%d"), ts, c) for ts, c in bars]
    prev = [x for x in dated if x[0] < target_iso]
    if is_us:
        if not prev:
            return {"ok": False, "code": code, "error": "no_us_daily_bar"}
        picked, pre = prev[-1], (prev[-2][2] if len(prev) >= 2 else parsed_1d.get("pre_close"))
    else:
        exact = [x for x in dated if x[0] == target_iso]
        if not exact:
            return {"ok": False, "code": code, "error": f"no_asian_daily_bar_{target_iso}"}
        picked, pre = exact[-1], (prev[-1][2] if prev else parsed_1d.get("pre_close"))
    if pre is None or pre <= 0:
        return {"ok": False, "code": code, "error": "no_daily_pre_close"}
    return _replay_rec(code, spec, True, source="yahoo_1d", degraded_daily=True, pre_close=float(pre), bars=[(picked[1], picked[2])], sym_date=picked[0])


def _fetch_replay_symbol(gi: Any, gs: Any, spec: Dict[str, Any], d8: str, http_get: Any, ex_kline: Any) -> Tuple[str, Dict[str, Any]]:
    code, is_us, iso = spec["code"], spec.get("group") == "us", gi._d8_to_iso(d8)
    target_day = datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=gi.TZ_BJT)
    p1, p2 = int((target_day - timedelta(days=5)).timestamp()), int((target_day + timedelta(days=1, hours=2)).timestamp())
    last_err = "http_get_unavailable"

    def _yahoo_hist(start_ts: int, iv: str) -> Dict[str, Any]:
        body, err = gi._http_text(http_get, gi.YAHOO_HIST_URL_TPL.format(encoded=spec["encoded"], p1=start_ts, p2=p2, iv=iv), headers=gi.YAHOO_HEADERS, timeout=gi.HTTP_TIMEOUT_S + 2.0, use_proxy=True, encoding="utf-8")
        return {"ok": False, "code": code, **err} if err else gi.parse_yahoo_chart(code, body or "", spec)

    if callable(http_get):
        res_5m = _yahoo_hist(p1, "5m")
        picked = _select_session(gi, code, res_5m, iso, is_us) if res_5m.get("ok") else res_5m
        if picked.get("ok"):
            return code, picked
        last_err = picked.get("error") or "yahoo_5m_failed"
    if callable(ex_kline):
        for ex_cd in gs.ELTDX_KLINE_CANDIDATES.get(code, ()):
            try:
                parsed_kl = gs.parse_eltdx_kline_bars(code, ex_kline(ex_cd, period="5m", count=400), spec)
            except Exception:  # noqa: BLE001
                continue
            if parsed_kl.get("ok") and (picked := _select_session(gi, code, parsed_kl, iso, is_us)).get("ok"):
                return code, picked
    if callable(http_get):
        res_1d = _yahoo_hist(int((target_day - timedelta(days=12)).timestamp()), "1d")
        if res_1d.get("ok"):
            fb = _select_daily_fallback(gi, code, res_1d, iso, is_us)
            if fb.get("ok"):
                return code, fb
            last_err = fb.get("error") or last_err
    return code, _replay_rec(code, spec, False, lunch_gap_min=int(spec.get("lunch_gap_min") or 0), error=last_err)


def get_replay_bundle(gi: Any, gs: Any, d8: str, ctx: Any = None, *, http_get: Any = None, ex_kline: Any = None, force: bool = False) -> Dict[str, Any]:
    d8_n = gi._norm_d8(d8)
    iso = gi._d8_to_iso(d8_n)
    if not d8_n:
        return {"v": 1, "date": "", "symbols": {}}
    if not force:
        with _REPLAY_LOCK:
            if d8_n in _REPLAY_CACHE:
                return _REPLAY_CACHE[d8_n]
        if http_get is None and ex_kline is None:
            raw = gi._cache_io(ctx, False, REPLAY_DISK_PREFIX + d8_n)
            if isinstance(raw, dict) and raw.get("v") == 1 and raw.get("date") == iso:
                with _REPLAY_LOCK:
                    _REPLAY_CACHE[d8_n] = raw
                return raw

    quotes = getattr(ctx, "quotes", None) if ctx is not None else None
    getter = http_get if http_get is not None else getattr(quotes, "http_get_text", None)
    ex_kl = ex_kline if ex_kline is not None else getattr(quotes, "global_ex_kline", None)
    sym_map = gi._run_batch(lambda sp: _fetch_replay_symbol(gi, gs, sp, d8_n, getter, ex_kl), gi.SYMBOLS, gi.HTTP_TIMEOUT_S + 4.0)
    for spec in gi.SYMBOLS:
        sym_map.setdefault(spec["code"], _replay_rec(spec["code"], spec, False, lunch_gap_min=int(spec.get("lunch_gap_min") or 0), error="timeout"))
    bundle = {"v": 1, "date": iso, "symbols": sym_map}
    if any(r.get("ok") for r in sym_map.values()):
        with _REPLAY_LOCK:
            if len(_REPLAY_CACHE) >= REPLAY_CACHE_MAX_DAYS:
                _REPLAY_CACHE.pop(next(iter(_REPLAY_CACHE)), None)
            _REPLAY_CACHE[d8_n] = bundle
        if http_get is None and ex_kline is None:
            gi._cache_io(ctx, True, REPLAY_DISK_PREFIX + d8_n, bundle)
    return bundle


def preload_replay(gi: Any, gs: Any, d8: str, ctx: Any = None, *, http_get: Any = None, ex_kline: Any = None, force: bool = False) -> Dict[str, Any]:
    if not (d8_n := gi._norm_d8(d8)):
        return {"ok": False, "date": "", "symbols_ok": 0}
    with _REPLAY_LOCK:
        was_cached = (not force) and (d8_n in _REPLAY_CACHE)
    bundle = get_replay_bundle(gi, gs, d8_n, ctx=ctx, http_get=http_get, ex_kline=ex_kline, force=force)
    ok_cnt = sum(1 for r in (bundle.get("symbols") or {}).values() if isinstance(r, dict) and r.get("ok"))
    return {"ok": ok_cnt > 0, "date": d8_n, "cached": was_cached, "symbols_ok": ok_cnt}


def _put_daily(gi: Any, series: Dict, meta_map: Dict, code: str, rec: Dict, iso: str, hms: str, key: str, val: Any, hide: bool, close_asof: str, overwrite: bool) -> None:
    pre, raw_bars = gi._pos_num(rec.get("pre_close")), rec.get("bars") or []
    px = gi._pos_num(raw_bars[-1][1]) if raw_bars else None
    gi._put_entry(
        series, meta_map, code, key, val, overwrite_meta=overwrite, status="stale",
        source=str(rec.get("source") or "yahoo_1d"), snapshot_only=True, date=rec.get("sym_date") or iso,
        asof=hms[:5] if hide else close_asof, pre_close=pre, last_price=None if hide else px, last_pct=None if hide else gi._pct(px, pre),
        stale_reason="早期日期超出分钟线保留窗口（收盘后可见日线）" if hide else "早期日期超出分钟线保留窗口，展示日线收盘涨跌幅",
    )


def slice_replay(gi: Any, bundle: Dict[str, Any], as_of_date: str, as_of_time: str = "15:00:00") -> Dict[str, Any]:
    """按回放时钟 (as_of_date, as_of_time) 对全天外盘缓存做 O(1) 严格因果截断。"""
    d8 = gi._norm_d8(as_of_date) or gi._norm_d8(bundle.get("date"))
    iso, hms = gi._d8_to_iso(d8), _norm_hms(as_of_time, "15:00:00")
    cutoff_ts = int(datetime.strptime(f"{iso} {hms}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=gi.TZ_BJT).timestamp())
    syms_raw, asian_series, overnight_series, meta_map = bundle.get("symbols") or {}, {}, {}, {}

    for is_asian, codes, target, s_key, close_asof in (
        (True, gi.ASIAN_CODES, asian_series, "points", "15:00"),
        (False, gi.OVERNIGHT_CODES, overnight_series, "pcts", "收盘"),
    ):
        for code in codes:
            rec, is_us = syms_raw.get(code) or {}, gi.SYMBOL_BY_CODE[code].get("group") == "us"
            empty_val = [] if is_asian else [None] * gi.OVERNIGHT_SLOTS
            if rec.get("ok") and rec.get("degraded_daily"):
                _put_daily(gi, target, meta_map, code, rec, iso, hms, s_key, empty_val, (is_asian or not is_us) and hms < "14:30:00", close_asof, is_asian)
            elif rec.get("ok") and rec.get("bars"):
                pre = gi._pos_num(rec.get("pre_close"))
                raw_bars = [(int(t), float(c)) for t, c in rec["bars"]]
                bars_use = raw_bars if (not is_asian and is_us) else [b for b in raw_bars if b[0] <= cutoff_ts]
                val = gi._bars_to_asian_points(bars_use, pre)[0] if is_asian else (
                    gi._resample_session_to_241(bars_use, pre, rec.get("sess_start"), rec.get("sess_end"), int(rec.get("lunch_gap_min") or 0)) if bars_use else empty_val
                )
                kw = dict(last_price=bars_use[-1][1], last_pct=gi._pct(bars_use[-1][1], pre), asof=gi._bjt_dt(bars_use[-1][0]).strftime("%H:%M"), status="ok") if bars_use else dict(asof=hms[:5], status="stale", stale_reason="尚未开盘")
                gi._put_entry(target, meta_map, code, s_key, val, overwrite_meta=is_asian, source=str(rec.get("source") or "yahoo"), date=rec.get("sym_date") or iso, pre_close=pre, **kw)
            else:
                gi._put_entry(target, meta_map, code, s_key, empty_val, overwrite_meta=is_asian, error=rec.get("error") or "fetch_failed")

    return {
        "ok": any(m.get("status") in ("ok", "stale") for m in meta_map.values()), "replay": True, "replay_date": iso,
        "asof": f"{iso} {hms}", "cache_ttl_s": 0, "cached": True, "symbols": meta_map,
        "asian_beijing": gi._asian_wrap(iso, asian_series),
        "overnight_norm": {"slot_count": gi.OVERNIGHT_SLOTS, "progress_pct": list(gi._PROGRESS_PCT), "series": overnight_series},
    }
