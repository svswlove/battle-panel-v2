# -*- coding: utf-8 -*-
"""kline 插件共用基础工具与只读边界助手。"""
from __future__ import annotations

from datetime import datetime
import copy, threading, time, weakref
from typing import Any, Dict, List, Optional, Sequence, Tuple
from fastapi import HTTPException
from app.core.contract import get_hook as _get_hook, get_sim_context, is_replay
from app.shared.panel_io import db_conn_503
from app.shared.values import as_float, is_postclose, now_str

AMV_DB, THS_DB, INDEX_DB, LOCAL_DAILY_DB = "amv_board.db", "ths_board.db", "ths_index.db", "track_pool.db"
KLINE_VERSION, INTRADAY_VERSION = "v1-20260912", "v1-20260917"
KLINE_PERIODS: Dict[str, str] = {"d": "day", "w": "week", "m1": "1m", "m5": "5m", "m15": "15m", "m30": "30m", "m60": "60m"}
KLINE_LIMIT_DEFAULT, KLINE_LIMIT_MIN, KLINE_LIMIT_MAX = 240, 120, 800
BARS_PAGE, YELLOW_WARMUP, BEFORE_MAX_PAGES_DAILY, BEFORE_MAX_PAGES_MINUTE = 800, 113, 8, 5
KLINE_MINUTE_BARS_PER_DAY = {"m1": 241, "m5": 48, "m15": 16, "m30": 8, "m60": 4}
SESSION_START, SESSION_END, AUCTION_START, AUCTION_END = "09:30", "15:00", "09:15", "09:25"
INTRADAY_MULTI_DEFAULT_DAYS, INTRADAY_MULTI_MAX_DAYS = 5, 10
QUOTE5_MAX_LEVELS, QUOTE5_TICKS, KLINE_BG_MAX_DAYS, REGIME_LIB = 5, 30, 800, "amv_regime"
_SUFFIX = {"sh": "SH", "sz": "SZ", "bj": "BJ"}

_f, _now_str, _is_postclose, _db_conn = as_float, now_str, is_postclose, db_conn_503

def _is_sim_replay(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())

def _sim_context(ctx: Any) -> Any:
    sim = getattr(ctx, "sim", None)
    fn = (getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)) if sim is not None else None
    if callable(fn):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            pass
    return get_sim_context()

def _sim_scope(ctx: Any, granularity: str = "stream") -> str:
    if not _is_sim_replay(ctx):
        return ""
    fn = getattr(getattr(ctx, "sim", None), "cache_scope", None)
    if callable(fn):
        try:
            sc = str(fn(granularity) or "")
            return "" if sc == "live" else sc
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    r = int(bool(getattr(c, "reveal", False)))
    if granularity == "daily":
        return f"replay:d:{getattr(c, 'daily_watermark', '')}:r{r}"
    return f"replay:{getattr(c, 'session_id', '')}:{getattr(c, 'as_of_date', '')}:{getattr(c, 'as_of_time', '') or '15:00:00'}:w{getattr(c, 'daily_watermark', '')}:r{r}"

def _sim_now(ctx: Any) -> datetime:
    if not _is_sim_replay(ctx):
        return datetime.now()
    fn = getattr(getattr(ctx, "sim", None), "effective_now", None)
    if callable(fn):
        try:
            if isinstance(dt := fn(), datetime):
                return dt
        except Exception:  # noqa: BLE001
            pass
    c = _sim_context(ctx)
    d8, hms = str(getattr(c, "as_of_date", "") or ""), str(getattr(c, "as_of_time", "") or "") or "15:00:00"
    if len(d8) == 8 and d8.isdigit():
        try:
            return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.now()

def _sim_now_str(ctx: Any) -> str:
    return _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S") if _is_sim_replay(ctx) else _now_str()

def _sim_kline_intraday_bar(ctx: Any, ts_code: str) -> Optional[Dict[str, Any]]:
    if not _is_sim_replay(ctx) or not callable(hook := _get_hook("sim.kline_intraday_bar")):
        return None
    try:
        res = hook(ts_code, _sim_context(ctx))
    except TypeError:
        try:
            res = hook(ts_code)
        except Exception:  # noqa: BLE001
            return None
    except Exception:  # noqa: BLE001
        return None
    return res if isinstance(res, dict) else None

def _cache_date8(ctx: Any) -> str:
    fn = getattr(getattr(ctx, "trade_clock", None), "expected_data_date8", None)
    if callable(fn):
        try:
            v = str(fn() or "").replace("-", "")[:8]
            if len(v) == 8 and v.isdigit():
                return v
        except Exception:  # noqa: BLE001
            pass
    return datetime.now().strftime("%Y%m%d")

def _r(v: Any, dec: int = 3) -> Optional[float]:
    return round(f, dec) if (f := _f(v)) is not None else None

def _qs(ctx: Any) -> Any:
    if (q := getattr(ctx, "quotes", None)) is None:
        raise HTTPException(status_code=503, detail="ctx.quotes 不可用")
    return q

def _glb(ctx: Any, ts_code: str) -> str:
    if not (glb := _qs(ctx).normalize(ts_code)):
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    return glb

def _to_ts(ctx: Any, code: str) -> Optional[str]:
    raw = str(code or "").strip().upper()
    if raw == "ALL":
        code = raw = "880008.SH"
    if raw.endswith(".CSI") and len(body := raw[:-4]) == 6 and body.isdigit():
        code = body + (".SZ" if body.startswith("399") else ".SH")
    glb = _qs(ctx).normalize(code)
    return (glb[2:] + "." + _SUFFIX[glb[:2]]) if glb else None

def _glb_to_ts(glb: str) -> str:
    return glb[2:] + "." + _SUFFIX.get(glb[:2], "SZ")

def _rows(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    cur = conn.execute(sql, tuple(params))
    return [] if cur.description is None else [tuple(r) for r in cur.fetchall()]

def _fetch_dicts(conn: Any, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    if cur.description is None:
        return []
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]

def _decimals(code: str) -> int:
    s = str(code)
    return 3 if (s.startswith("399") or s[:3] in ("510", "511", "512", "513", "515", "516", "518", "159", "501", "502")) else 2

def _yellow_white(ctx: Any, values: List[float]) -> Optional[Tuple[List[Any], List[Any]]]:
    if not callable(getter := getattr(ctx, "lib", None)):
        return None
    try:
        y, w = getter("indicators").yellow_white_lines(values)
        return list(y), list(w)
    except Exception:  # noqa: BLE001
        return None

def _is_broad_index(ctx: Any, ts_code: str) -> bool:
    full = str(ts_code or "").strip().upper()
    if "." not in full:
        return False
    try:
        with _db_conn(ctx, THS_DB) as conn:
            return bool(_rows(conn, "SELECT 1 FROM broad_index WHERE code=? LIMIT 1", (full,)))
    except Exception:  # noqa: BLE001
        return False

def _slots() -> List[str]:
    am = [f"{h:02d}:{m:02d}" for h in (9, 10, 11) for m in range(60) if SESSION_START <= f"{h:02d}:{m:02d}" <= "11:30"]
    pm = [f"{h:02d}:{m:02d}" for h in (13, 14) for m in range(60) if f"{h:02d}:{m:02d}" >= "13:01"]
    return am + pm + ["15:00"]

def _hhmm_t(t: Any) -> str:
    d = "".join(ch for ch in str(t or "") if ch.isdigit())
    return f"{d[8:10]}:{d[10:12]}" if len(d) >= 12 else ""

def _bar_dict(it: Any, minute: bool) -> Optional[Dict[str, Any]]:
    t = getattr(it, "time", None)
    if not hasattr(t, "strftime"):
        return None
    d8 = t.strftime("%Y%m%d")
    try:
        out: Dict[str, Any] = {
            "t": f"{d8} {t.strftime('%H:%M')}" if minute else d8,
            "o": float(it.open), "h": float(it.high), "l": float(it.low), "c": float(it.close),
            "v": float(getattr(it, "volume_lots", 0.0) or 0.0) * 100.0,
        }
    except (TypeError, ValueError):
        return None
    if (amt := getattr(it, "amount", None)) is not None and (f := _f(amt)) is not None:
        out["amount"] = f
    return out

def _weak(obj: Any) -> Any:
    try:
        return None if obj is None else weakref.ref(obj)
    except TypeError:
        return None

def _ttl_get(store: Dict[Any, Any], lock: threading.Lock, key: Any, ctx: Any, q: Any = None, *, deepcopy: bool = True) -> Any:
    now_m = time.monotonic()
    with lock:
        hit = store.get(key)
        if hit is not None:
            if now_m < hit[0] and (hit[2] is None or hit[2]() is ctx) and (hit[3] is None or hit[3]() is q):
                return copy.deepcopy(hit[4]) if deepcopy else hit[4]
            store.pop(key, None)
    return None

def _ttl_put(store: Dict[Any, Any], lock: threading.Lock, max_n: int, key: Any, ctx: Any, q: Any, val: Any, ttl: float, *, deepcopy: bool = True) -> None:
    if ttl <= 0:
        return
    ts_now, snap = time.monotonic(), (copy.deepcopy(val) if deepcopy else val)
    with lock:
        if key not in store and len(store) >= max_n:
            for k in [k for k, v in store.items() if ts_now >= v[0] or (v[2] is not None and v[2]() is None) or (v[3] is not None and v[3]() is None)]:
                store.pop(k, None)
            if len(store) >= max_n:
                store.pop(min(store, key=lambda k: store[k][1]), None)
        store[key] = (ts_now + ttl, ts_now, _weak(ctx), _weak(q), snap)
