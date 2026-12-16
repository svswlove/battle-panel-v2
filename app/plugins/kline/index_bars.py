# -*- coding: utf-8 -*-
"""kline 板块/概念指数（`*.TI`）K 线模块。"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_EMPTY_BOARDS: Dict[str, Any] = {"industry": [], "concepts": []}
_THS_WEEK_MEMO: Dict[Any, Tuple[float, Optional[List[Dict[str, Any]]]]] = {}
_THS_WEEK_MEMO_LOCK, _THS_WEEK_MEMO_TTL_S = threading.Lock(), 60.0
_THS_WEEK_UNAVAILABLE = "同花顺指数周线源不可用（1w 返回 5003/空）"

def is_index_kline_code(ts_code: Any) -> bool:
    return str(ts_code or "").strip().upper().endswith(".TI")
def _index_amv_map(ctx: Any, code: str, dates8: List[str]) -> Dict[str, float]:
    if not dates8:
        return {}
    rows = _C._db_rows(ctx, _C.AMV_DB, "SELECT date, amv FROM sector_daily WHERE level IN ('INDEX','L2','L3','CONCEPT') AND code=? AND date>=? AND date<=?", (str(code).strip().upper(), _C._d8_dash(min(dates8)), _C._d8_dash(max(dates8))))
    return {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}
def _index_kline_name(ctx: Any, code: str) -> str:
    c = str(code or "").strip().upper()
    for db, sql in ((_C.THS_DB, "SELECT name FROM board WHERE code=?"), (_C.AMV_DB, "SELECT name FROM sector_meta WHERE code=? LIMIT 1")):
        if (row := _C._db_rows(ctx, db, sql, (c,))) and row[0][0]:
            return str(row[0][0])
    return ""
def _is_trading_day(d: Any, ctx: Any = None, *, default_ctx: Any = None) -> bool:
    tc = getattr(ctx if ctx is not None else default_ctx, "trade_clock", None)
    return bool(res) if (res := _C._safe_call(tc, "is_trading_day", d)) is not None else (getattr(d, "weekday", lambda: 7)() < 5)

def _index_kline_rows(ctx: Any, code: str, period: str, limit: int, before8: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT date,o,h,l,c,volume,turnover FROM index_daily WHERE code=? AND o IS NOT NULL" + (" AND date < ?" if before8 else "") + " ORDER BY date DESC LIMIT ?"
    args: List[Any] = [str(code).strip().upper()] + ([str(before8)] if before8 else []) + [int(limit) * (7 if period == "w" else 1)]
    bars = [{"t": d8, "o": r[1], "h": r[2], "l": r[3], "c": r[4], "v": r[5], "amount": r[6]} for r in reversed(_C._db_rows(ctx, _C.INDEX_DB, sql, args)) if len(d8 := str(r[0]).replace("-", "")) == 8]
    return _C._rollup_weekly(bars) if period == "w" else bars

def _index_expected_latest_date8(today8: str, now: Optional[datetime] = None, ctx: Any = None, *, default_ctx: Any = None) -> str:
    now, d = (now or datetime.now()), datetime.strptime(str(today8), "%Y%m%d").date()
    if _is_trading_day(d, ctx=ctx, default_ctx=default_ctx) and now.strftime("%H%M") >= "1505":
        return d.strftime("%Y%m%d")
    for _ in range(10):
        d -= timedelta(days=1)
        if _is_trading_day(d, ctx=ctx, default_ctx=default_ctx):
            return d.strftime("%Y%m%d")
    return str(today8)

def _ths_week_bars(ctx: Any, code: str, limit: int, before8: Optional[str] = None, *, memo: Optional[Dict[Any, Any]] = None) -> Optional[List[Dict[str, Any]]]:
    if _C._is_sim_replay(ctx):
        return None
    store, ck = (memo if memo is not None else _THS_WEEK_MEMO), str(code).strip().upper()
    memo_key, now = (f"{ck}|{before8}" if before8 else ck), time.time()
    with _THS_WEEK_MEMO_LOCK:
        hit = store.get(memo_key)
    if hit and (now - hit[0]) < _THS_WEEK_MEMO_TTL_S:
        return hit[1]
    try:
        end_dt = datetime.strptime(str(before8), "%Y%m%d") if before8 else datetime.now()
    except (TypeError, ValueError):
        end_dt = datetime.now()
    start8 = (end_dt - timedelta(days=int(max(int(limit), 1) * 7 * 1.6) + 60)).strftime("%Y%m%d")
    end8 = end_dt.strftime("%Y%m%d") if before8 else datetime.now().strftime("%Y%m%d")
    raw = _C._safe_call(_C._qs(ctx), "ths_index_weekly", ck, start8, end8)
    bars = sorted(({"t": t, "o": b.get("o"), "h": b.get("h"), "l": b.get("l"), "c": b.get("c"), "v": b.get("v"), "amount": b.get("amount")} for b in (raw or ()) if len(t := str(b.get("t") or "").replace("-", "")[:8]) == 8), key=lambda x: x["t"]) or None
    if bars is not None and before8:
        bars = [b for b in bars if b["t"] < str(before8)] or None
    with _THS_WEEK_MEMO_LOCK:
        if len(store) >= 256:
            store.clear()
        store[memo_key] = (now, bars)
    return bars

def build_index_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = _C.KLINE_LIMIT_DEFAULT,
                      before: Optional[str] = None, today8: Optional[str] = None, now: Optional[datetime] = None,
                      *, owner: Any = None, payload_fn: Any = None) -> Dict[str, Any]:
    assert payload_fn is not None
    code, p = str(ts_code or "").strip().upper(), str(period or "d").strip().lower()
    if p not in ("d", "w"):
        raise HTTPException(status_code=400, detail="板块指数暂无 %s 周期数据（仅日线；分钟与分时需个股逐笔源）" % p)
    lim = _C._clamp_int(limit, getattr(owner, "KLINE_LIMIT_MIN", _C.KLINE_LIMIT_MIN), getattr(owner, "KLINE_LIMIT_MAX", _C.KLINE_LIMIT_MAX), "limit")
    before8, sim_now = (str(before or "").strip() or None), _C._sim_now(ctx)
    today8, now = (today8 or sim_now.strftime("%Y%m%d")), (sim_now if (now is None and _C._is_sim_replay(ctx)) else now)
    fetch_total = (lim + 1 if before8 else lim) + (0 if before8 else _C.YELLOW_WARMUP)
    rows_fn = getattr(owner, "_index_kline_rows", _index_kline_rows)
    extra: Dict[str, Any] = {"index": True, "name": _index_kline_name(ctx, code)}

    if p == "w":
        bars, src = _ths_week_bars(ctx, code, fetch_total, before8=before8, memo=getattr(owner, "_THS_WEEK_MEMO", _THS_WEEK_MEMO)), "ths_mcp_index:1w"
        if not bars:
            bars, src = rows_fn(ctx, code, "w", fetch_total, before8=before8), "ths_index.db:1w(日线聚合)"
        if not bars:
            extra.update(period_unavailable=True, unavailable_reason=_THS_WEEK_UNAVAILABLE)
            bars, src, stale, amv_map, yw, has_more = [], "ths_mcp_index:unavailable", True, {}, None, False
        else:
            if src != "ths_mcp_index:1w":
                extra["week_from_daily"] = True
            bars, yw = _C._trim_yw(ctx, bars, lim, not before8)
            stale, amv_map, has_more = False, {}, len(bars) >= lim
    else:
        bars = rows_fn(ctx, code, p, fetch_total, before8=before8)
        has_more = bool(before8 and len(bars) > lim)
        bars, yw = _C._trim_yw(ctx, bars, lim, not before8)
        latest = bars[-1]["t"] if bars else None
        stale = (latest is None) or (latest < getattr(owner, "_index_expected_latest_date8", _index_expected_latest_date8)(today8, now=now, ctx=ctx))
        src, amv_map = "ths_index.db", _index_amv_map(ctx, code, [b["t"] for b in bars])

    payload = payload_fn(ctx, code, p, bars, stale, src, boards=_EMPTY_BOARDS, amv_map=amv_map, float_sh=None, mf=None, yw=yw, owner=owner)
    payload.update(extra)
    if before8:
        payload.update(has_more=has_more, next_before=str(bars[0]["t"])[:8] if bars else None)
    return payload
