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
_qs = _C._qs
_db_conn = _C._db_conn
_rows = _C._rows
_yellow_white = _C._yellow_white
AMV_DB = _C.AMV_DB
THS_DB = _C.THS_DB
INDEX_DB = _C.INDEX_DB
YELLOW_WARMUP = _C.YELLOW_WARMUP
KLINE_LIMIT_DEFAULT = _C.KLINE_LIMIT_DEFAULT
KLINE_LIMIT_MIN = _C.KLINE_LIMIT_MIN
KLINE_LIMIT_MAX = _C.KLINE_LIMIT_MAX

_EMPTY_BOARDS: Dict[str, Any] = {"industry": [], "concepts": []}
_THS_WEEK_MEMO: Dict[Any, Tuple[float, Optional[List[Dict[str, Any]]]]] = {}
_THS_WEEK_MEMO_LOCK = threading.Lock()
_THS_WEEK_MEMO_TTL_S = 60.0
_THS_WEEK_UNAVAILABLE = "同花顺指数周线源不可用（1w 返回 5003/空）"


def is_index_kline_code(ts_code: Any) -> bool:
    return str(ts_code or "").strip().upper().endswith(".TI")


def _index_kline_rows(ctx: Any, code: str, period: str, limit: int,
                      before8: Optional[str] = None) -> List[Dict[str, Any]]:
    sql = ("SELECT date,o,h,l,c,volume,turnover FROM index_daily "
           "WHERE code=? AND o IS NOT NULL")
    args: List[Any] = [str(code).strip().upper()]
    if before8:
        sql += " AND date < ?"
        args.append(str(before8))
    sql += " ORDER BY date DESC LIMIT ?"
    args.append(int(limit) * (7 if period == "w" else 1))
    try:
        with _db_conn(ctx, INDEX_DB) as conn:
            rows = _rows(conn, sql, args)
    except Exception:  # noqa: BLE001
        return []
    rows.reverse()
    bars: List[Dict[str, Any]] = []
    for r in rows:
        d8 = str(r[0]).replace("-", "")
        if len(d8) != 8:
            continue
        bars.append({"t": d8, "o": r[1], "h": r[2], "l": r[3], "c": r[4],
                     "v": r[5], "amount": r[6]})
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
            cur_bar["h"] = max(cur_bar["h"], b["h"])
            cur_bar["l"] = min(cur_bar["l"], b["l"])
            cur_bar["c"] = b["c"]
            cur_bar["v"] = (cur_bar["v"] or 0) + (b["v"] or 0)
            cur_bar["amount"] = (cur_bar["amount"] or 0) + (b["amount"] or 0)
            cur_bar["t"] = b["t"]
    if cur_bar:
        out.append(cur_bar)
    return out


def _index_amv_map(ctx: Any, code: str, dates8: List[str]) -> Dict[str, float]:
    if not dates8:
        return {}

    def _d(x: Any) -> str:
        s = str(x).replace("-", "")
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) == 8 else s

    try:
        with _db_conn(ctx, AMV_DB) as conn:
            rows = _rows(conn,
                         "SELECT date, amv FROM sector_daily "
                         "WHERE level IN ('INDEX','L2','L3','CONCEPT') AND code=? AND date>=? AND date<=?",
                         (str(code).strip().upper(), _d(min(dates8)), _d(max(dates8))))
    except Exception:  # noqa: BLE001
        return {}
    return {str(r[0]).replace("-", ""): float(r[1]) for r in rows if r[1] is not None}


def _index_kline_name(ctx: Any, code: str) -> str:
    c = str(code or "").strip().upper()
    for db, sql in ((THS_DB, "SELECT name FROM board WHERE code=?"),
                    (AMV_DB, "SELECT name FROM sector_meta WHERE code=? LIMIT 1")):
        try:
            with _db_conn(ctx, db) as conn:
                row = _rows(conn, sql, (c,))
        except Exception:  # noqa: BLE001
            continue
        if row and row[0][0]:
            return str(row[0][0])
    return ""


def _is_trading_day(d: Any, ctx: Any = None, *, default_ctx: Any = None) -> bool:
    active_ctx = ctx if ctx is not None else default_ctx
    tc = getattr(active_ctx, "trade_clock", None) if active_ctx is not None else None
    fn = getattr(tc, "is_trading_day", None) if tc is not None else None
    if callable(fn):
        try:
            return bool(fn(d))
        except Exception:  # noqa: BLE001
            pass
    return getattr(d, "weekday", lambda: 7)() < 5


def _index_expected_latest_date8(today8: str, now: Optional[datetime] = None,
                                 ctx: Any = None, *, default_ctx: Any = None) -> str:
    now = now or datetime.now()
    d = datetime.strptime(str(today8), "%Y%m%d").date()
    if _is_trading_day(d, ctx=ctx, default_ctx=default_ctx) and now.strftime("%H%M") >= "1505":
        return d.strftime("%Y%m%d")
    d = d - timedelta(days=1)
    for _ in range(10):
        if _is_trading_day(d, ctx=ctx, default_ctx=default_ctx):
            return d.strftime("%Y%m%d")
        d = d - timedelta(days=1)
    return str(today8)


def _ths_week_bars(ctx: Any, code: str, limit: int,
                   before8: Optional[str] = None,
                   *, memo: Optional[Dict[Any, Any]] = None) -> Optional[List[Dict[str, Any]]]:
    if _C._is_sim_replay(ctx):
        return None
    memo_store = memo if memo is not None else _THS_WEEK_MEMO
    ck = str(code).strip().upper()
    memo_key = ck if not before8 else f"{ck}|{before8}"
    now = time.time()
    with _THS_WEEK_MEMO_LOCK:
        hit = memo_store.get(memo_key)
    if hit and (now - hit[0]) < _THS_WEEK_MEMO_TTL_S:
        return hit[1]

    today8 = datetime.now().strftime("%Y%m%d")
    try:
        end_dt = datetime.strptime(str(before8), "%Y%m%d") if before8 else datetime.now()
    except (TypeError, ValueError):
        end_dt = datetime.now()
    span = int(max(int(limit), 1) * 7 * 1.6) + 60
    start8 = (end_dt - timedelta(days=span)).strftime("%Y%m%d")
    end8 = end_dt.strftime("%Y%m%d") if before8 else today8
    fn = getattr(_qs(ctx), "ths_index_weekly", None)
    bars: Optional[List[Dict[str, Any]]] = None
    if callable(fn):
        try:
            raw = fn(ck, start8, end8)
        except Exception:  # noqa: BLE001
            raw = None
        if raw:
            bars = []
            for b in raw:
                t = str(b.get("t") or "").replace("-", "")[:8]
                if len(t) != 8:
                    continue
                bars.append({"t": t, "o": b.get("o"), "h": b.get("h"),
                             "l": b.get("l"), "c": b.get("c"),
                             "v": b.get("v"), "amount": b.get("amount")})
            bars.sort(key=lambda x: x["t"])
            bars = bars or None
    if bars is not None and before8:
        bars = [b for b in bars if b["t"] < str(before8)] or None
    with _THS_WEEK_MEMO_LOCK:
        if len(memo_store) >= 256:
            memo_store.clear()
        memo_store[memo_key] = (now, bars)
    return bars


def _trim_yw(ctx: Any, bars: List[Dict[str, Any]], lim: int, apply: bool):
    if not apply or len(bars) <= lim:
        return None
    full = _yellow_white(ctx, [float(b["c"]) for b in bars])
    if full is None:
        return None
    return (list(full[0][-lim:]), list(full[1][-lim:]))


def build_index_kline(ctx: Any, ts_code: str, period: str = "d",
                      limit: Any = KLINE_LIMIT_DEFAULT,
                      before: Optional[str] = None,
                      today8: Optional[str] = None,
                      now: Optional[datetime] = None,
                      *, owner: Any = None, payload_fn: Any = None) -> Dict[str, Any]:
    """板块/概念指数 K 线（`payload_fn` 由 daily.py 注入以避免循环）。"""
    assert payload_fn is not None
    code = str(ts_code or "").strip().upper()
    p = str(period or "d").strip().lower()
    if p not in ("d", "w"):
        raise HTTPException(status_code=400,
                            detail="板块指数暂无 %s 周期数据（仅日线；分钟与分时需个股逐笔源）" % p)
    lim_min = getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN)
    lim_max = getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX)
    try:
        lim = int(limit)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))
    lim = max(lim_min, min(lim_max, lim))

    raw_before = str(before or "").strip()
    before8: Optional[str] = raw_before if raw_before else None
    sim_now = _C._sim_now(ctx)
    today8 = today8 or sim_now.strftime("%Y%m%d")
    if now is None and _C._is_sim_replay(ctx):
        now = sim_now
    fetch_n = lim + 1 if before8 else lim
    rows_fn = getattr(owner, "_index_kline_rows", _index_kline_rows)
    memo = getattr(owner, "_THS_WEEK_MEMO", _THS_WEEK_MEMO)
    exp_fn = getattr(owner, "_index_expected_latest_date8", _index_expected_latest_date8)

    if p == "w":
        wb = _ths_week_bars(ctx, code, fetch_n + (0 if before8 else YELLOW_WARMUP),
                            before8=before8, memo=memo)
        week_src = "ths_mcp_index:1w"
        if not wb:
            wb = rows_fn(ctx, code, "w", fetch_n + (0 if before8 else YELLOW_WARMUP), before8=before8)
            week_src = "ths_index.db:1w(日线聚合)"
        if not wb:
            payload = payload_fn(ctx, code, p, [], True, "ths_mcp_index:unavailable",
                                 boards=_EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None, owner=owner)
            payload["index"] = True
            payload["name"] = _index_kline_name(ctx, code)
            payload["period_unavailable"] = True
            payload["unavailable_reason"] = _THS_WEEK_UNAVAILABLE
            if before8:
                payload["has_more"] = False
                payload["next_before"] = None
            return payload
        wyw = _trim_yw(ctx, wb, lim, not before8)
        wb = wb[-lim:]
        payload = payload_fn(ctx, code, p, wb, False, week_src, boards=_EMPTY_BOARDS,
                             amv_map={}, float_sh=None, mf=None, yw=wyw, owner=owner)
        payload["index"] = True
        payload["name"] = _index_kline_name(ctx, code)
        if week_src != "ths_mcp_index:1w":
            payload["week_from_daily"] = True
        if before8:
            payload["has_more"] = len(wb) >= lim
            payload["next_before"] = str(wb[0]["t"])[:8] if wb else None
        return payload

    bars = rows_fn(ctx, code, p, fetch_n + (0 if before8 else YELLOW_WARMUP), before8=before8)
    yw = _trim_yw(ctx, bars, lim, not before8)
    has_more = bool(before8 and len(bars) > lim)
    if len(bars) > lim:
        bars = bars[-lim:]
    latest = bars[-1]["t"] if bars else None
    expect8 = exp_fn(today8, now=now, ctx=ctx)
    stale = (latest is None) or (latest < expect8)
    payload = payload_fn(ctx, code, p, bars, stale, "ths_index.db",
                         boards=_EMPTY_BOARDS,
                         amv_map=_index_amv_map(ctx, code, [b["t"] for b in bars]),
                         float_sh=None, mf=None, yw=yw, owner=owner)
    payload["index"] = True
    payload["name"] = _index_kline_name(ctx, code)
    if before8:
        payload["has_more"] = has_more
        payload["next_before"] = str(bars[0]["t"])[:8] if bars else None
    return payload
