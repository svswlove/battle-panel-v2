# -*- coding: utf-8 -*-
"""kline 本地日线（track_pool.db）读取与因子健康门禁模块。"""
from __future__ import annotations

import os, threading
from typing import Any, Dict, List, Optional, Tuple
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
LOCAL_DAILY_DB, BARS_PAGE = _C.LOCAL_DAILY_DB, _C.BARS_PAGE
FACTOR_HEALTH_BAD_STATUS, FACTOR_HEALTH_UNEXPLAINED_MAX, LOCAL_MAX_LAG_BARS = ("known_diff", "mismatch"), 5, 3
_INDEX_PREFIXES, _FUND_PREFIXES = {"SH": ("000", "880", "999"), "SZ": ("399",)}, {"SH": ("5",), "SZ": ("15", "16", "18")}
_FACTOR_BAD_MEMO: Dict[Tuple[int, str], Tuple[float, Any, frozenset]] = {}
_FACTOR_BAD_MEMO_LOCK, _FACTOR_BAD_MEMO_MAX, _FACTOR_BAD_MEMO_TTL_S = threading.Lock(), 16, 60.0
_HIST_BARS_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, List[Dict[str, Any]]]] = {}
_HIST_BARS_MEMO_LOCK, _HIST_BARS_MEMO_MAX, _HIST_BARS_TTL_S = threading.Lock(), 256, 120.0
_KLINE_SQL = "SELECT k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, f.qfq_scale, f.qfq_offset FROM kline k LEFT JOIN factor f ON f.ts_code = k.ts_code AND f.trade_date = k.trade_date "

def _fetch_page(ctx: Any, glb: str, period: str, start: int, count: int, adjust: Optional[str]) -> Optional[List[Any]]:
    kw: Dict[str, Any] = {"period": period, "start": max(0, int(start)), "count": max(1, min(BARS_PAGE, int(count)))}
    if adjust:
        kw["adjust"] = adjust
    res = _C._qs(ctx).call("bars.get", glb, **kw)
    return None if res is None else list(getattr(res, "bars", None) or getattr(res, "items", None) or [])

def _latest_bars(ctx: Any, glb: str, period: str, want: int, adjust: Optional[str]) -> List[Dict[str, Any]]:
    if (items := _fetch_page(ctx, glb, period, 0, want, adjust)) is None:
        return []
    bars = sorted((b for it in items if (b := _C._bar_dict(it, period not in ("day", "week"))) is not None), key=lambda b: b["t"])
    return bars[-want:] if want and len(bars) > want else bars

def _expected_data_date8(ctx: Any) -> Optional[str]:
    return v if len(v := str(_C._safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8") or "")) == 8 and v.isdigit() else None
def _is_index_like(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    return body.startswith(_INDEX_PREFIXES.get(sfx.upper(), ()))
def _is_fund_like(ts_code: str) -> bool:
    body, _, sfx = str(ts_code or "").partition(".")
    return body.startswith(_FUND_PREFIXES.get(sfx.upper(), ()))
def _local_eligible(ts_code: str, *, owner: Any = None) -> bool:
    return not (getattr(owner, "_is_index_like", _is_index_like)(ts_code) or _is_fund_like(ts_code))

def _factor_health_bad(ctx: Any, *, owner: Any = None) -> set:
    if _C._is_sim_replay(ctx):
        return set()
    db = str(getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB))
    key = (id(ctx), db)
    if (hit := _C._ttl_get(_FACTOR_BAD_MEMO, _FACTOR_BAD_MEMO_LOCK, key, ctx, deepcopy=False)) is not None:
        return set(hit)
    bad = frozenset(str(r[0]) for r in _C._db_rows(ctx, db, "SELECT ts_code FROM factor_health WHERE status IN (?,?)", FACTOR_HEALTH_BAD_STATUS))
    _C._ttl_put(_FACTOR_BAD_MEMO, _FACTOR_BAD_MEMO_LOCK, _FACTOR_BAD_MEMO_MAX, key, ctx, None, bad, _FACTOR_BAD_MEMO_TTL_S, deepcopy=False)
    return set(bad)

def _decode_local_rows(rows: List[Any], *, use_qfq: bool = True, s_anc: float = 1.0, b_anc: float = 0.0) -> Optional[List[Dict[str, Any]]]:
    def _adj(v: Any, sc: Any, off: Any) -> Optional[float]:
        if (fv := _C._f(v)) is None:
            return None
        if not use_qfq:
            return round(fv, 3)
        sd, bd = (1.0 if (s := _C._f(sc)) is None else s), (0.0 if (b := _C._f(off)) is None else b)
        return round(fv * (sd / s_anc) + (bd - b_anc) / s_anc, 3)
    out = []
    for d, o, h, l, c, vol, amount, sc, off in reversed(rows):
        if None not in (px := (_adj(o, sc, off), _adj(h, sc, off), _adj(l, sc, off), _adj(c, sc, off))):
            out.append({"t": str(d), "o": px[0], "h": px[1], "l": px[2], "c": px[3], "v": float(vol or 0.0), **({"amount": a} if (a := _C._f(amount)) is not None else {})})
    return out or None

def _local_daily_bars(ctx: Any, code: str, want: int, *, owner: Any = None) -> Optional[List[Dict[str, Any]]]:
    if not getattr(owner, "LOCAL_DAILY_ON", False):
        return None
    elig_fn, bad_fn = getattr(owner, "_local_eligible", None), getattr(owner, "_factor_health_bad", None)
    if not (elig_fn(code) if callable(elig_fn) else _local_eligible(code, owner=owner)) or code in (bad_fn(ctx) if callable(bad_fn) else _factor_health_bad(ctx, owner=owner)):
        return None
    db_path = str(getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB))
    want_n = max(1, int(want))
    use_memo = (not _C._is_sim_replay(ctx)) and (not _C._is_postclose(ctx))
    db_sig = None
    if use_memo and callable(rp := getattr(ctx, "db_path", None)):
        try:
            st = os.stat(rp(db_path))
            db_sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            db_sig = None
    hkey = (id(ctx), db_path, code, want_n, _C._sim_now(ctx).strftime("%Y%m%d"), db_sig) if use_memo else None
    if hkey is not None and (hit := _C._ttl_get(_HIST_BARS_MEMO, _HIST_BARS_MEMO_LOCK, hkey, ctx)) is not None:
        return hit
    rows = _C._db_rows(ctx, db_path, _KLINE_SQL + "WHERE k.ts_code = ? ORDER BY k.trade_date DESC LIMIT ?", (code, want_n))
    out = _decode_local_rows(rows) if rows else None
    if out and hkey is not None:
        _C._ttl_put(_HIST_BARS_MEMO, _HIST_BARS_MEMO_LOCK, _HIST_BARS_MEMO_MAX, hkey, ctx, None, out, _HIST_BARS_TTL_S)
    return out

def build_factor_health(ctx: Any, *, owner: Any = None) -> Dict[str, Any]:
    mode, max_unexp = ("LOCAL" if bool(getattr(owner, "LOCAL_DAILY_ON", False)) else "ELTDX"), int(getattr(owner, "FACTOR_HEALTH_UNEXPLAINED_MAX", FACTOR_HEALTH_UNEXPLAINED_MAX))
    try:
        with _C._db_conn(ctx, getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB)) as conn:
            rows = _C._rows(conn, "SELECT ts_code, status, anchor_date, local_close, remote_close, diff, checked_at, detail FROM factor_health")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "mode": mode, "lamp": "unknown", "detail": f"factor_health 不可读: {exc}", "total": 0, "by_status": {}, "unexplained": [], "unexplained_count": 0, "healed": 0, "checked_at": ""}
    by_status, unexplained, healed, checked = {}, [], 0, ""
    for ts, st, anchor, lc, rc, diff, ck, _ in rows:
        st = str(st or "")
        by_status[st], checked = by_status.get(st, 0) + 1, max(checked, str(ck or ""))
        if st in FACTOR_HEALTH_BAD_STATUS:
            unexplained.append({"ts_code": ts, "status": st, "anchor": anchor, "local": lc, "remote": rc, "diff": diff})
        elif st == "auto_healed":
            healed += 1
    n_bad = len(unexplained)
    lamp = "unknown" if not rows else ("red" if (by_status.get("mismatch", 0) > 0 or n_bad > max_unexp) else "yellow" if n_bad > 0 else "green")
    return {"ok": True, "mode": mode, "lamp": lamp, "total": len(rows), "by_status": by_status, "healed": healed, "unexplained_count": n_bad, "unexplained": unexplained[:30], "checked_at": checked}

def _normalize_sim_bar(raw: Any, fallback_date8: str = "") -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict) or len(d8 := _C._d8(raw.get("t") or raw.get("trade_date") or raw.get("date") or fallback_date8)) != 8:
        return None
    return _C._ohlcv(raw, d8, round_px=True, keep_zero_amt=False)

def _local_daily_bars_replay(ctx: Any, code: str, want: int, *, adjust: Optional[str] = "qfq", before8: Optional[str] = None, owner: Any = None) -> Optional[List[Dict[str, Any]]]:
    where = "WHERE k.ts_code = ?" + (" AND k.trade_date < ?" if before8 else "")
    params: List[Any] = [code] + ([str(before8)] if before8 else []) + [max(1, int(want))]
    s_anc, b_anc = 1.0, 0.0
    try:
        with _C._db_conn(ctx, getattr(owner, "LOCAL_DAILY_DB", LOCAL_DAILY_DB)) as conn:
            rows = _C._rows(conn, _KLINE_SQL + f"{where} ORDER BY k.trade_date DESC LIMIT ?", params)
            if adjust == "qfq":
                anc = _C._rows(conn, "SELECT qfq_scale, qfq_offset FROM factor WHERE ts_code = ? ORDER BY trade_date DESC LIMIT 1", (code,))
                if anc and anc[0][0] is not None and (sa := _C._f(anc[0][0])):
                    s_anc, b_anc = sa, (_C._f(anc[0][1]) or 0.0)
    except Exception:  # noqa: BLE001
        return None
    return _decode_local_rows(rows, use_qfq=(adjust == "qfq"), s_anc=s_anc, b_anc=b_anc) if rows else None

def _needs_live_topup(ctx: Any, last8: str) -> bool:
    if (expected := _expected_data_date8(ctx)) and last8 < expected:
        return True
    return bool(res[0]) if (res := _C._safe_call(getattr(ctx, "trade_clock", None), "should_overlay_live", last8)) else False

def _local_daily_with_topup(ctx: Any, code: str, glb: str, period_key: str, want: int, adjust: Optional[str], *, owner: Any = None) -> Optional[Tuple[List[Dict[str, Any]], str]]:
    if _C._is_sim_replay(ctx):
        local = _local_daily_bars_replay(ctx, code, want, adjust=adjust, owner=owner) or []
        as_of8, sim_pack, merged = str(getattr(_C._sim_context(ctx), "as_of_date", "") or ""), _C._sim_kline_intraday_bar(ctx, code), False
        if isinstance(sim_pack, dict):
            if not local and isinstance(sim_pack.get("bars"), list):
                local = [nb for rb in sim_pack["bars"] if (nb := _normalize_sim_bar(rb)) is not None]
            raw_today = sim_pack.get("today_bar") if "today_bar" in sim_pack else (sim_pack if ("o" in sim_pack or "open" in sim_pack) else None)
            if (tb := _normalize_sim_bar(raw_today, fallback_date8=as_of8)) is not None:
                if local and str(local[-1]["t"])[:8] == tb["t"]:
                    local[-1], merged = tb, True
                elif not local or tb["t"] > str(local[-1]["t"])[:8]:
                    local.append(tb)
                    merged = True
        return ((local[-want:] if len(local) > want else local), ("sim:local+intraday" if merged else "sim:local")) if local else None
    if adjust is not None and adjust != "qfq":
        return None
    if adjust is None:
        return None
    fn = getattr(owner, "_local_daily_bars", None)
    if not (local := fn(ctx, code, want) if callable(fn) else _local_daily_bars(ctx, code, want, owner=owner)):
        return None
    source, last8 = "local", str(local[-1]["t"])[:8]
    if _needs_live_topup(ctx, last8) and (top := _latest_bars(ctx, glb, period_key, LOCAL_MAX_LAG_BARS + 3, adjust)):
        top_dates = [str(b["t"])[:8] for b in top]
        if len(top_dates) > LOCAL_MAX_LAG_BARS and last8 < top_dates[-(LOCAL_MAX_LAG_BARS + 1)]:
            return None
        have = {str(b["t"])[:8] for b in local}
        if extra := [b for b in top if str(b["t"])[:8] > last8 and str(b["t"])[:8] not in have]:
            local, source = local + extra, "local+eltdx"
    return (local[-want:] if len(local) > want else local), source
