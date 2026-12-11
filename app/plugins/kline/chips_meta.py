# -*- coding: utf-8 -*-
"""kline 筹码元信息只读助手：按日对齐历史流通股本、自由流通倍率与前复权 VWAP 位置。"""
from __future__ import annotations

from bisect import bisect_right
import threading
import time
import weakref
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_f = _C._f
_glb = _C._glb
_db_conn = _C._db_conn
_rows = _C._rows
_is_broad_index = _C._is_broad_index
AMV_DB = _C.AMV_DB
LOCAL_DAILY_DB = _C.LOCAL_DAILY_DB

_TL_MEMO: Dict[Tuple[int, str], Tuple[float, float, Any, Tuple[Tuple[str, ...], Tuple[float, ...]]]] = {}
_TL_MEMO_LOCK = threading.Lock()
_TL_MEMO_MAX = 128
_TL_TTL_S = 300.0


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _d8(raw: Any) -> str:
    s = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return s[:8] if len(s) >= 8 else ""


def _is_non_stock(ctx: Any, code: str) -> bool:
    return bool(_is_broad_index(ctx, code) or _LD._is_index_like(code) or _LD._is_fund_like(code))


def _tl_get(key: Tuple[int, str], ctx: Any) -> Optional[Tuple[Tuple[str, ...], Tuple[float, ...]]]:
    now_m = time.monotonic()
    with _TL_MEMO_LOCK:
        hit = _TL_MEMO.get(key)
        if hit is not None:
            if now_m < hit[0] and _same_obj(hit[2], ctx):
                return hit[3]
            _TL_MEMO.pop(key, None)
    return None


def _tl_put(key: Tuple[int, str], ctx: Any, pair: Tuple[Tuple[str, ...], Tuple[float, ...]]) -> None:
    now_m = time.monotonic()
    with _TL_MEMO_LOCK:
        if key not in _TL_MEMO and len(_TL_MEMO) >= _TL_MEMO_MAX:
            expired = [k for k, v in _TL_MEMO.items() if now_m >= v[0] or (v[2] is not None and v[2]() is None)]
            for k in expired:
                _TL_MEMO.pop(k, None)
            if len(_TL_MEMO) >= _TL_MEMO_MAX:
                oldest = min(_TL_MEMO, key=lambda k: _TL_MEMO[k][1])
                _TL_MEMO.pop(oldest, None)
        _TL_MEMO[key] = (now_m + _TL_TTL_S, now_m, _weak(ctx), pair)


def _merge_float_points(
    ss_rows: List[Tuple[str, float]],
    ev_rows: List[Tuple[str, Optional[float], float]],
    ca_rows: List[Tuple[str, float]],
) -> Tuple[Tuple[str, ...], Tuple[float, ...]]:
    pts: Dict[str, float] = {}
    max_ev = ""
    if ev_rows:
        first_prev = ev_rows[0][1]
        if first_prev is not None and first_prev > 0:
            pts["00000000"] = first_prev
        for d, _prev, sh in ev_rows:
            if d and sh > 0:
                pts[d] = sh
                if d > max_ev:
                    max_ev = d

    if ss_rows:
        min_ss_d, min_ss_sh = ss_rows[0]
        if not ev_rows:
            # 无历史股本表时，用近期 stock_state 结合 corp_action 拆股倍率向前回推
            prior_splits = [(d, m) for d, m in ca_rows if d and d <= min_ss_d and m > 0]
            if prior_splits:
                cur = min_ss_sh
                pts[min_ss_d] = cur
                for d, m in reversed(prior_splits):
                    pts[d] = cur
                    cur = cur / m
                pts["00000000"] = cur
            prev_sh: Optional[float] = None
            for d, sh in ss_rows:
                if prev_sh is None or abs(sh - prev_sh) > 1e-3:
                    pts[d] = sh
                    prev_sh = sh
        else:
            gap_splits = [(d, m) for d, m in ca_rows if max_ev < d <= min_ss_d and m > 0]
            if gap_splits and gap_splits[-1][0] < min_ss_d:
                cur = min_ss_sh
                for d, m in reversed(gap_splits):
                    pts[d] = cur
                    cur = cur / m
            prev_sh = None
            for d, sh in ss_rows:
                if d > max_ev and (prev_sh is None or abs(sh - prev_sh) > 1e-3):
                    pts[d] = sh
                    prev_sh = sh

    if not pts:
        return (), ()
    ordered = sorted(pts.items())
    return tuple(k for k, _ in ordered), tuple(v for _, v in ordered)


def _load_float_timeline(ctx: Any, code: str) -> Tuple[Tuple[str, ...], Tuple[float, ...]]:
    code6 = str(code).split(".")[0]
    ss_rows: List[Tuple[str, float]] = []
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            raw = _rows(conn, "SELECT date, sh FROM stock_state WHERE stock=? AND sh > 0 ORDER BY date ASC", (code6,))
            for d_raw, sh_raw in raw:
                d = _d8(d_raw)
                sh = _f(sh_raw)
                if d and sh and sh > 0:
                    ss_rows.append((d, sh))
    except Exception:  # noqa: BLE001
        ss_rows = []

    ev_rows: List[Tuple[str, Optional[float], float]] = []
    ca_rows: List[Tuple[str, float]] = []
    try:
        with _db_conn(ctx, LOCAL_DAILY_DB) as conn:
            try:
                raw_ev = _rows(
                    conn,
                    "SELECT eff_date, prev_float, float_shares FROM float_shares_events "
                    "WHERE ts_code=? ORDER BY eff_date ASC",
                    (code,),
                )
                for d_raw, pf_raw, sh_raw in raw_ev:
                    d = _d8(d_raw)
                    sh = _f(sh_raw)
                    pf = _f(pf_raw)
                    if d and sh and sh > 0:
                        ev_rows.append((d, pf if (pf and pf > 0) else None, sh))
            except Exception:  # noqa: BLE001
                ev_rows = []
            try:
                raw_ca = _rows(
                    conn,
                    "SELECT event_date, m FROM corp_action "
                    "WHERE ts_code=? AND m IS NOT NULL AND ABS(m - 1.0) > 1e-4 ORDER BY event_date ASC",
                    (code,),
                )
                for d_raw, m_raw in raw_ca:
                    d = _d8(d_raw)
                    m = _f(m_raw)
                    if d and m and m > 0:
                        ca_rows.append((d, m))
            except Exception:  # noqa: BLE001
                ca_rows = []
    except Exception:  # noqa: BLE001
        pass

    return _merge_float_points(ss_rows, ev_rows, ca_rows)


def float_shares_timeline(ctx: Any, code: str) -> Tuple[Callable[[str], Optional[float]], Optional[float]]:
    """返回 `(at(date8) -> float_shares, latest_float_shares)`；指数与基金返回 None。"""
    if not code or _is_non_stock(ctx, code):
        return (lambda _d: None), None
    key = (id(ctx), str(code))
    pair = _tl_get(key, ctx)
    if pair is None:
        pair = _load_float_timeline(ctx, code)
        if pair[0]:
            _tl_put(key, ctx, pair)
    dates, vals = pair
    if not dates:
        return (lambda _d: None), None

    def _at(d8: str) -> Optional[float]:
        i = bisect_right(dates, d8) - 1
        return vals[i] if i >= 0 else vals[0]

    return _at, vals[-1]


def _factor_map(ctx: Any, code: str, dates8: List[str]) -> Dict[str, Tuple[float, float]]:
    if not dates8:
        return {}
    lo, hi = min(dates8), max(dates8)
    try:
        with _db_conn(ctx, LOCAL_DAILY_DB) as conn:
            rows = _rows(
                conn,
                "SELECT trade_date, qfq_scale, qfq_offset FROM factor "
                "WHERE ts_code=? AND trade_date>=? AND trade_date<=?",
                (code, lo, hi),
            )
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, Tuple[float, float]] = {}
    for d_raw, sc_raw, off_raw in rows:
        d = _d8(d_raw)
        sc = _f(sc_raw)
        off = _f(off_raw)
        if d and sc is not None and sc > 0:
            out[d] = (sc, 0.0 if off is None else off)
    return out


def build_chips_meta(
    ctx: Any,
    code: str,
    period: str,
    bars: List[Dict[str, Any]],
    latest_float: Optional[float],
) -> Dict[str, Any]:
    """构建筹码元信息：流通/自由流通股本倍率 + 日线前复权 VWAP 相对位置 `[0, 1]`。"""
    free_ff: Optional[float] = None
    ff_ratio: Optional[float] = None
    if latest_float and latest_float > 0 and not _is_non_stock(ctx, code):
        q = getattr(ctx, "quotes", None)
        ff_fn = getattr(q, "free_float", None)
        if callable(ff_fn):
            try:
                val = _f(ff_fn(_glb(ctx, code)))
                if val and val > 0:
                    free_ff = val
            except Exception:  # noqa: BLE001
                free_ff = None
        if free_ff and free_ff > 0:
            if free_ff <= latest_float * 1.05:
                ff_ratio = round(max(1.0, min(6.0, latest_float / free_ff)), 4)
            else:
                ff_ratio = 1.0

    vwap_pos: Optional[List[Optional[float]]] = None
    if period == "d" and bars:
        dates8 = [_d8(b.get("t")) for b in bars]
        fmap = _factor_map(ctx, code, [d for d in dates8 if d])
        max_fd = max(fmap) if fmap else None
        out_pos: List[Optional[float]] = []
        for i, b in enumerate(bars):
            d = dates8[i]
            fac = fmap.get(d)
            if fac is None and max_fd is not None and d > max_fd:
                fac = (1.0, 0.0)
            if fac is None:
                out_pos.append(None)
                continue
            v = _f(b.get("v"))
            amt = _f(b.get("amount"))
            h = _f(b.get("h"))
            l = _f(b.get("l"))
            if not (v and v > 0 and amt and amt > 0 and h is not None and l is not None and h > l + 1e-9):
                out_pos.append(None)
                continue
            vwap_q = (amt / v) * fac[0] + fac[1]
            tol = max(0.01, (h - l) * 0.02)
            if l - tol <= vwap_q <= h + tol:
                pos = max(0.0, min(1.0, (vwap_q - l) / (h - l)))
                out_pos.append(round(pos, 4))
            else:
                out_pos.append(None)
        vwap_pos = out_pos

    return {
        "float_shares": latest_float,
        "free_float": free_ff,
        "free_float_ratio": ff_ratio,
        "vwap_pos": vwap_pos,
    }
