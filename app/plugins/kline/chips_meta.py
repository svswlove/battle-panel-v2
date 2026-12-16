# -*- coding: utf-8 -*-
"""kline 筹码元信息只读助手：按日对齐历史流通股本、自由流通倍率与前复权 VWAP 位置。"""
from __future__ import annotations

from bisect import bisect_right
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_f, _glb, _db_conn, _rows, _is_broad_index = _C._f, _C._glb, _C._db_conn, _C._rows, _C._is_broad_index
AMV_DB, LOCAL_DAILY_DB = _C.AMV_DB, _C.LOCAL_DAILY_DB

_TL_MEMO: Dict[Tuple[int, str], Tuple[float, float, Any, Tuple[Tuple[str, ...], Tuple[float, ...]]]] = {}
_TL_MEMO_LOCK, _TL_MEMO_MAX, _TL_TTL_S = threading.Lock(), 128, 300.0

def _d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""

def _is_non_stock(ctx: Any, code: str) -> bool:
    return bool(_is_broad_index(ctx, code) or _LD._is_index_like(code) or _LD._is_fund_like(code))

def _tl_get(key: Tuple[int, str], ctx: Any) -> Optional[Tuple[Tuple[str, ...], Tuple[float, ...]]]:
    return _C._ttl_get(_TL_MEMO, _TL_MEMO_LOCK, key, ctx, deepcopy=False)

def _tl_put(key: Tuple[int, str], ctx: Any, pair: Tuple[Tuple[str, ...], Tuple[float, ...]]) -> None:
    _C._ttl_put(_TL_MEMO, _TL_MEMO_LOCK, _TL_MEMO_MAX, key, ctx, None, pair, _TL_TTL_S, deepcopy=False)

def _merge_float_points(
    ss_rows: List[Tuple[str, float]],
    ev_rows: List[Tuple[str, Optional[float], float]],
    ca_rows: List[Tuple[str, float]],
) -> Tuple[Tuple[str, ...], Tuple[float, ...]]:
    pts: Dict[str, float] = {}
    max_ev = ""
    if ev_rows:
        if ev_rows[0][1] is not None and ev_rows[0][1] > 0:
            pts["00000000"] = ev_rows[0][1]
        for d, _, sh in ev_rows:
            if d and sh > 0:
                pts[d] = sh
                max_ev = max(max_ev, d)

    if ss_rows:
        min_ss_d, min_ss_sh = ss_rows[0]
        splits = [(d, m) for d, m in ca_rows if d and (max_ev < d if ev_rows else True) and d <= min_ss_d and m > 0]
        if splits and (not ev_rows or splits[-1][0] < min_ss_d):
            cur = min_ss_sh
            if not ev_rows:
                pts[min_ss_d] = cur
            for d, m in reversed(splits):
                pts[d] = cur
                cur /= m
            if not ev_rows:
                pts["00000000"] = cur
        prev_sh: Optional[float] = None
        for d, sh in ss_rows:
            if (not ev_rows or d > max_ev) and (prev_sh is None or abs(sh - prev_sh) > 1e-3):
                pts[d] = prev_sh = sh

    if not pts:
        return (), ()
    ordered = sorted(pts.items())
    return tuple(k for k, _ in ordered), tuple(v for _, v in ordered)

def _load_float_timeline(ctx: Any, code: str) -> Tuple[Tuple[str, ...], Tuple[float, ...]]:
    ss_rows: List[Tuple[str, float]] = []
    ev_rows: List[Tuple[str, Optional[float], float]] = []
    ca_rows: List[Tuple[str, float]] = []
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            ss_rows = [(d, sh) for d_r, sh_r in _rows(conn, "SELECT date, sh FROM stock_state WHERE stock=? AND sh > 0 ORDER BY date ASC", (str(code).split(".")[0],)) if (d := _d8(d_r)) and (sh := _f(sh_r)) and sh > 0]
    except Exception:  # noqa: BLE001
        pass
    try:
        with _db_conn(ctx, LOCAL_DAILY_DB) as conn:
            try:
                ev_rows = [(d, pf if (pf := _f(pf_r)) and pf > 0 else None, sh) for d_r, pf_r, sh_r in _rows(conn, "SELECT eff_date, prev_float, float_shares FROM float_shares_events WHERE ts_code=? ORDER BY eff_date ASC", (code,)) if (d := _d8(d_r)) and (sh := _f(sh_r)) and sh > 0]
            except Exception:  # noqa: BLE001
                pass
            try:
                ca_rows = [(d, m) for d_r, m_r in _rows(conn, "SELECT event_date, m FROM corp_action WHERE ts_code=? AND m IS NOT NULL AND ABS(m - 1.0) > 1e-4 ORDER BY event_date ASC", (code,)) if (d := _d8(d_r)) and (m := _f(m_r)) and m > 0]
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass
    return _merge_float_points(ss_rows, ev_rows, ca_rows)

def float_shares_timeline(ctx: Any, code: str) -> Tuple[Callable[[str], Optional[float]], Optional[float]]:
    if not code or _is_non_stock(ctx, code):
        return (lambda _d: None), None
    key = (id(ctx), str(code))
    if (pair := _tl_get(key, ctx)) is None:
        pair = _load_float_timeline(ctx, code)
        if pair[0]:
            _tl_put(key, ctx, pair)
    dates, vals = pair
    if not dates:
        return (lambda _d: None), None
    return (lambda d8: vals[i] if (i := bisect_right(dates, d8) - 1) >= 0 else vals[0]), vals[-1]

def _factor_map(ctx: Any, code: str, dates8: List[str]) -> Dict[str, Tuple[float, float]]:
    if not dates8:
        return {}
    try:
        with _db_conn(ctx, LOCAL_DAILY_DB) as conn:
            rows = _rows(conn, "SELECT trade_date, qfq_scale, qfq_offset FROM factor WHERE ts_code=? AND trade_date>=? AND trade_date<=?", (code, min(dates8), max(dates8)))
    except Exception:  # noqa: BLE001
        return {}
    return {d: (sc, 0.0 if (off := _f(off_r)) is None else off) for d_r, sc_r, off_r in rows if (d := _d8(d_r)) and (sc := _f(sc_r)) is not None and sc > 0}

def build_chips_meta(ctx: Any, code: str, period: str, bars: List[Dict[str, Any]], latest_float: Optional[float]) -> Dict[str, Any]:
    free_ff = ff_ratio = None
    if latest_float and latest_float > 0 and not _is_non_stock(ctx, code):
        if callable(ff_fn := getattr(getattr(ctx, "quotes", None), "free_float", None)):
            try:
                if (val := _f(ff_fn(_glb(ctx, code)))) and val > 0:
                    free_ff = val
            except Exception:  # noqa: BLE001
                pass
        if free_ff and free_ff > 0:
            ff_ratio = round(max(1.0, min(6.0, latest_float / free_ff)), 4) if free_ff <= latest_float * 1.05 else 1.0

    vwap_pos: Optional[List[Optional[float]]] = None
    if period == "d" and bars:
        dates8 = [_d8(b.get("t")) for b in bars]
        fmap = _factor_map(ctx, code, [d for d in dates8 if d])
        max_fd = max(fmap) if fmap else None
        vwap_pos = []
        for i, b in enumerate(bars):
            d = dates8[i]
            fac = fmap.get(d) or ((1.0, 0.0) if (max_fd is not None and d > max_fd) else None)
            v, amt, h, l = _f(b.get("v")), _f(b.get("amount")), _f(b.get("h")), _f(b.get("l"))
            if fac is None or not (v and v > 0 and amt and amt > 0 and h is not None and l is not None and h > l + 1e-9):
                vwap_pos.append(None)
                continue
            vwap_q, tol = (amt / v) * fac[0] + fac[1], max(0.01, (h - l) * 0.02)
            vwap_pos.append(round(max(0.0, min(1.0, (vwap_q - l) / (h - l))), 4) if (l - tol <= vwap_q <= h + tol) else None)

    return {"float_shares": latest_float, "free_float": free_ff, "free_float_ratio": ff_ratio, "vwap_pos": vwap_pos}
