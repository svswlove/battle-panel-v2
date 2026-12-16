# -*- coding: utf-8 -*-
"""kline 板块/概念指数（`*.TI`）K 线模块。"""
from __future__ import annotations

import threading, time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_qs, _db_conn, _rows, _yellow_white = _C._qs, _C._db_conn, _C._rows, _C._yellow_white
AMV_DB, THS_DB, INDEX_DB = _C.AMV_DB, _C.THS_DB, _C.INDEX_DB
YELLOW_WARMUP, KLINE_LIMIT_DEFAULT, KLINE_LIMIT_MIN, KLINE_LIMIT_MAX = _C.YELLOW_WARMUP, _C.KLINE_LIMIT_DEFAULT, _C.KLINE_LIMIT_MIN, _C.KLINE_LIMIT_MAX

_EMPTY_BOARDS: Dict[str, Any] = {"industry": [], "concepts": []}
_THS_WEEK_MEMO: Dict[Any, Tuple[float, Optional[List[Dict[str, Any]]]]] = {}
_THS_WEEK_MEMO_LOCK, _THS_WEEK_MEMO_TTL_S = threading.Lock(), 60.0
_THS_WEEK_UNAVAILABLE = "同花顺指数周线源不可用（1w 返回 5003/空）"

def is_index_kline_code(ts_code: Any) -> bool:
    return str(ts_code or "").strip().upper().endswith(".TI")

def _index_kline_rows(ctx: Any, code: str, period: str, limit: int, before8: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = "SELECT date,o,h,l,c,volume,turnover FROM index_daily WHERE code=? AND o IS NOT NULL" + (" AND date < ?" if before8 else "") + " ORDER BY date DESC LIMIT ?"
    args: List[Any] = [str(code).strip().upper()] + ([str(before8)] if before8 else []) + [int(limit) * (7 if period == "w" else 1)]
    try:
        with _db_conn(ctx, INDEX_DB) as conn:
            rows = _rows(conn, sql, args)
    except Exception:  # noqa: BLE001
        return []
    bars = [{"t": d8, "o": r[1], "h": r[2], "l": r[3], "c": r[4], "v": r[5], "amount": r[6]} for r in reversed(rows) if len(d8 := str(r[0]).replace("-", "")) == 8]
    if period != "w":
        return bars
    out: List[Dict[str, Any]] = []
    cur_key: Optional[Tuple[int, int]] = None
    cur_bar: Optional[Dict[str, Any]] = None
    for b in bars:
        try:
            iso = datetime(int(b["t"][:4]), int(b["t"][4:6]), int(b["t"][6:8])).isocalendar()
            key = (iso[0], iso[1])
        except (TypeError, ValueError):
            continue
        if key != cur_key:
            if cur_bar:
                out.append(cur_bar)
            cur_key, cur_bar = key, dict(b)
        else:
            assert cur_bar is not None
            cur_bar.update(h=max(cur_bar["h"], b["h"]), l=min(cur_bar["l"], b["l"]), c=b["c"], v=(cur_bar["v"] or 0) + (b["v"] or 0), amount=(cur_bar["amount"] or 0) + (b["amount"] or 0), t=b["t"])
    if cur_bar:
        out.append(cur_bar)
    return out

def _index_amv_map(ctx: Any, code: str, dates8: List[str]) -> Dict[str, float]:
    if not dates8:
        return {}
    _d = lambda x: f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s := str(x).replace("-", "")) == 8 else s
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            rows = _rows(conn, "SELECT date, amv FROM sector_daily WHERE level IN ('INDEX','L2','L3','CONCEPT') AND code=? AND date>=? AND date<=?", (str(code).strip().upper(), _d(min(dates8)), _d(max(dates8))))
    except Exception:  # noqa: BLE001
        return {}
    return {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}

def _index_kline_name(ctx: Any, code: str) -> str:
    c = str(code or "").strip().upper()
    for db, sql in ((THS_DB, "SELECT name FROM board WHERE code=?"), (AMV_DB, "SELECT name FROM sector_meta WHERE code=? LIMIT 1")):
        try:
            with _db_conn(ctx, db) as conn:
                row = _rows(conn, sql, (c,))
            if row and row[0][0]:
                return str(row[0][0])
        except Exception:  # noqa: BLE001
            continue
    return ""

def _is_trading_day(d: Any, ctx: Any = None, *, default_ctx: Any = None) -> bool:
    active_ctx = ctx if ctx is not None else default_ctx
    fn = getattr(getattr(active_ctx, "trade_clock", None), "is_trading_day", None) if active_ctx is not None else None
    if callable(fn):
        try:
            return bool(fn(d))
        except Exception:  # noqa: BLE001
            pass
    return getattr(d, "weekday", lambda: 7)() < 5

def _index_expected_latest_date8(today8: str, now: Optional[datetime] = None, ctx: Any = None, *, default_ctx: Any = None) -> str:
    now = now or datetime.now()
    d = datetime.strptime(str(today8), "%Y%m%d").date()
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
    memo_store = memo if memo is not None else _THS_WEEK_MEMO
    ck = str(code).strip().upper()
    memo_key, now = (f"{ck}|{before8}" if before8 else ck), time.time()
    with _THS_WEEK_MEMO_LOCK:
        hit = memo_store.get(memo_key)
    if hit and (now - hit[0]) < _THS_WEEK_MEMO_TTL_S:
        return hit[1]

    try:
        end_dt = datetime.strptime(str(before8), "%Y%m%d") if before8 else datetime.now()
    except (TypeError, ValueError):
        end_dt = datetime.now()
    start8 = (end_dt - timedelta(days=int(max(int(limit), 1) * 7 * 1.6) + 60)).strftime("%Y%m%d")
    end8 = end_dt.strftime("%Y%m%d") if before8 else datetime.now().strftime("%Y%m%d")
    bars: Optional[List[Dict[str, Any]]] = None
    if callable(fn := getattr(_qs(ctx), "ths_index_weekly", None)):
        try:
            raw = fn(ck, start8, end8)
        except Exception:  # noqa: BLE001
            raw = None
        if raw:
            bars = sorted(({"t": t, "o": b.get("o"), "h": b.get("h"), "l": b.get("l"), "c": b.get("c"), "v": b.get("v"), "amount": b.get("amount")} for b in raw if len(t := str(b.get("t") or "").replace("-", "")[:8]) == 8), key=lambda x: x["t"]) or None
    if bars is not None and before8:
        bars = [b for b in bars if b["t"] < str(before8)] or None
    with _THS_WEEK_MEMO_LOCK:
        if len(memo_store) >= 256:
            memo_store.clear()
        memo_store[memo_key] = (now, bars)
    return bars

def _trim_yw(ctx: Any, bars: List[Dict[str, Any]], lim: int, apply: bool):
    if not apply or len(bars) <= lim or (full := _yellow_white(ctx, [float(b["c"]) for b in bars])) is None:
        return None
    return (list(full[0][-lim:]), list(full[1][-lim:]))

def build_index_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = KLINE_LIMIT_DEFAULT,
                      before: Optional[str] = None, today8: Optional[str] = None, now: Optional[datetime] = None,
                      *, owner: Any = None, payload_fn: Any = None) -> Dict[str, Any]:
    assert payload_fn is not None
    code, p = str(ts_code or "").strip().upper(), str(period or "d").strip().lower()
    if p not in ("d", "w"):
        raise HTTPException(status_code=400, detail="板块指数暂无 %s 周期数据（仅日线；分钟与分时需个股逐笔源）" % p)
    try:
        lim = max(getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN), min(getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX), int(limit)))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))

    before8 = str(before or "").strip() or None
    sim_now = _C._sim_now(ctx)
    today8 = today8 or sim_now.strftime("%Y%m%d")
    if now is None and _C._is_sim_replay(ctx):
        now = sim_now
    fetch_total = (lim + 1 if before8 else lim) + (0 if before8 else YELLOW_WARMUP)
    rows_fn = getattr(owner, "_index_kline_rows", _index_kline_rows)

    if p == "w":
        wb = _ths_week_bars(ctx, code, fetch_total, before8=before8, memo=getattr(owner, "_THS_WEEK_MEMO", _THS_WEEK_MEMO))
        week_src = "ths_mcp_index:1w"
        if not wb:
            wb, week_src = rows_fn(ctx, code, "w", fetch_total, before8=before8), "ths_index.db:1w(日线聚合)"
        if not wb:
            payload = payload_fn(ctx, code, p, [], True, "ths_mcp_index:unavailable", boards=_EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None, owner=owner)
            payload.update(index=True, name=_index_kline_name(ctx, code), period_unavailable=True, unavailable_reason=_THS_WEEK_UNAVAILABLE)
            if before8:
                payload.update(has_more=False, next_before=None)
            return payload
        wyw = _trim_yw(ctx, wb, lim, not before8)
        wb = wb[-lim:]
        payload = payload_fn(ctx, code, p, wb, False, week_src, boards=_EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None, yw=wyw, owner=owner)
        payload.update(index=True, name=_index_kline_name(ctx, code))
        if week_src != "ths_mcp_index:1w":
            payload["week_from_daily"] = True
        if before8:
            payload.update(has_more=len(wb) >= lim, next_before=str(wb[0]["t"])[:8] if wb else None)
        return payload

    bars = rows_fn(ctx, code, p, fetch_total, before8=before8)
    yw, has_more = _trim_yw(ctx, bars, lim, not before8), bool(before8 and len(bars) > lim)
    bars = bars[-lim:] if len(bars) > lim else bars
    latest = bars[-1]["t"] if bars else None
    stale = (latest is None) or (latest < getattr(owner, "_index_expected_latest_date8", _index_expected_latest_date8)(today8, now=now, ctx=ctx))
    payload = payload_fn(ctx, code, p, bars, stale, "ths_index.db", boards=_EMPTY_BOARDS, amv_map=_index_amv_map(ctx, code, [b["t"] for b in bars]), float_sh=None, mf=None, yw=yw, owner=owner)
    payload.update(index=True, name=_index_kline_name(ctx, code))
    if before8:
        payload.update(has_more=has_more, next_before=str(bars[0]["t"])[:8] if bars else None)
    return payload
