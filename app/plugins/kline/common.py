# -*- coding: utf-8 -*-
"""kline 插件共用基础工具与只读边界助手。"""
from __future__ import annotations

import copy, threading, time, weakref
from datetime import datetime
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
_SLOTS_TUPLE: Tuple[str, ...] = tuple(
    [f"{h:02d}:{m:02d}" for h in (9, 10, 11) for m in range(60) if SESSION_START <= f"{h:02d}:{m:02d}" <= "11:30"]
    + [f"{h:02d}:{m:02d}" for h in (13, 14) for m in range(60) if f"{h:02d}:{m:02d}" >= "13:01"]
    + ["15:00"]
)
_HHMM_CACHE: Dict[str, str] = {}
_EMPTY_BOARDS: Dict[str, Any] = {k: [] for k in ("industry", "concepts", "industry_detail", "concept_detail", "industry3", "industry3_detail")}
_f, _now_str, _is_postclose, _db_conn = as_float, now_str, is_postclose, db_conn_503

def _safe_call(obj: Any, attr: str, *args: Any, default: Any = None, **kw: Any) -> Any:
    if not callable(fn := getattr(obj, attr, None)):
        return default
    try:
        return fn(*args, **kw)
    except Exception:  # noqa: BLE001
        return default

def _is_sim_replay(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    return bool(_safe_call(sim, "is_replay", default=False)) if (sim is not None and callable(getattr(sim, "is_replay", None))) else bool(is_replay())
def _sim_context(ctx: Any) -> Any:
    sim = getattr(ctx, "sim", None)
    return _safe_call(sim, "current") or _safe_call(sim, "get_sim_context") or get_sim_context()

def _sim_scope(ctx: Any, granularity: str = "stream") -> str:
    if not _is_sim_replay(ctx):
        return ""
    if (sc := _safe_call(getattr(ctx, "sim", None), "cache_scope", granularity)) is not None:
        return "" if (s := str(sc or "")) == "live" else s
    c = _sim_context(ctx)
    r = int(bool(getattr(c, "reveal", False)))
    if granularity == "daily":
        return f"replay:d:{getattr(c, 'daily_watermark', '')}:r{r}"
    return f"replay:{getattr(c, 'session_id', '')}:{getattr(c, 'as_of_date', '')}:{getattr(c, 'as_of_time', '') or '15:00:00'}:w{getattr(c, 'daily_watermark', '')}:r{r}"

def _sim_now(ctx: Any) -> datetime:
    if not _is_sim_replay(ctx):
        return datetime.now()
    if isinstance(dt := _safe_call(getattr(ctx, "sim", None), "effective_now"), datetime):
        return dt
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
    for args in ((ts_code, _sim_context(ctx)), (ts_code,)):
        try:
            res = hook(*args)
            return res if isinstance(res, dict) else None
        except TypeError:
            continue
        except Exception:  # noqa: BLE001
            return None
    return None

def _d8(raw: Any) -> str: return s[:8] if len(s := "".join(ch for ch in str(raw or "") if ch.isdigit())) >= 8 else ""
def _d8_dash(raw: Any) -> str: return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if (s := _d8(raw)) else str(raw or "").strip()
def _cache_date8(ctx: Any) -> str: return v if len(v := _d8(_safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8"))) == 8 else datetime.now().strftime("%Y%m%d")
def _r(v: Any, dec: int = 3) -> Optional[float]: return round(f, dec) if (f := _f(v)) is not None else None
def _glb_to_ts(glb: str) -> str: return glb[2:] + "." + _SUFFIX.get(glb[:2], "SZ")
def _hhmm_t(t: Any) -> str:
    if type(t) is str:
        if (hit := _HHMM_CACHE.get(t)) is not None: return hit
        n = len(t)
        if n >= 16 and t[13] == ":" and t[4] == "-" and t[7] == "-" and t[10] in (" ", "T") and t[11:13].isdigit() and t[14:16].isdigit() and t[0:4].isdigit() and t[5:7].isdigit() and t[8:10].isdigit():
            res = t[11:16]
        elif n >= 14 and t[11] == ":" and t[8] == " " and t[0:8].isdigit() and t[9:11].isdigit() and t[12:14].isdigit():
            res = t[9:14]
        else:
            d = "".join(ch for ch in t if ch.isdigit())
            res = f"{d[8:10]}:{d[10:12]}" if len(d) >= 12 else ""
        if len(_HHMM_CACHE) >= 4096: _HHMM_CACHE.clear()
        _HHMM_CACHE[t] = res
        return res
    d = "".join(ch for ch in str(t or "") if ch.isdigit())
    return f"{d[8:10]}:{d[10:12]}" if len(d) >= 12 else ""
def _decimals(code: str) -> int:
    s = str(code)
    return 3 if (s.startswith("399") or s[:3] in ("510", "511", "512", "513", "515", "516", "518", "159", "501", "502")) else 2

def _opt_d8(v: Optional[str], field: str, *, strict: bool = False) -> Optional[str]:
    if not str(v or "").strip():
        return None
    s = _d8(v)
    try:
        if len(s) != 8:
            raise ValueError
        if strict:
            datetime.strptime(s, "%Y%m%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="非法 %s：%r（需 YYYYMMDD）" % (field, v))
    return s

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

def _req_ts(ctx: Any, ts_code: str) -> str:
    if not (code := _to_ts(ctx, ts_code)):
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    return code

def _clamp_int(val: Any, lo: int, hi: int, field: str, default: Optional[int] = None) -> int:
    try:
        v = default if (default is not None and val in (None, "")) else int(val)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="非法 %s：%r（需整数）" % (field, val))
    return max(int(lo), min(int(hi), v))

def _rows(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    cur = conn.execute(sql, tuple(params))
    return [] if cur.description is None else [tuple(r) for r in cur.fetchall()]

def _db_rows(ctx: Any, db: str, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    try:
        with _db_conn(ctx, db) as conn:
            return _rows(conn, sql, params)
    except Exception:  # noqa: BLE001
        return []

def _yellow_white(ctx: Any, values: List[float]) -> Optional[Tuple[List[Any], List[Any]]]:
    try:
        y, w = ctx.lib("indicators").yellow_white_lines(values)
        return list(y), list(w)
    except Exception:  # noqa: BLE001
        return None

def _trim_yw(ctx: Any, bars: List[Dict[str, Any]], lim: int, warm: Any = True) -> Tuple[List[Dict[str, Any]], Any]:
    yw = (list(full[0][-lim:]), list(full[1][-lim:])) if (warm and len(bars) > lim and (full := _yellow_white(ctx, [float(b["c"]) for b in bars])) is not None) else None
    return (bars[-lim:] if len(bars) > lim else bars), yw

def _is_broad_index(ctx: Any, ts_code: str) -> bool:
    full = str(ts_code or "").strip().upper()
    return ("." in full) and bool(_db_rows(ctx, THS_DB, "SELECT 1 FROM broad_index WHERE code=? LIMIT 1", (full,)))

def _date_window(available: List[str], days: int, end: Optional[str], before: Optional[str], after: Optional[str]) -> List[str]:
    ds = sorted(set(available))
    return [d for d in ds if d < before][-days:] if before else ([d for d in ds if d > after][:days] if after else ([d for d in ds if d <= end][-days:] if end else ds[-days:]))

def _bar_dict(it: Any, minute: bool) -> Optional[Dict[str, Any]]:
    if not hasattr(t := getattr(it, "time", None), "strftime"):
        return None
    d8 = t.strftime("%Y%m%d")
    try:
        out: Dict[str, Any] = {"t": f"{d8} {t.strftime('%H:%M')}" if minute else d8, "o": float(it.open), "h": float(it.high), "l": float(it.low), "c": float(it.close), "v": float(getattr(it, "volume_lots", 0.0) or 0.0) * 100.0}
    except (TypeError, ValueError):
        return None
    if (amt := getattr(it, "amount", None)) is not None and (f := _f(amt)) is not None:
        out["amount"] = f
    return out

def _ohlcv(raw: Dict[str, Any], t_val: str, *, round_px: bool = False, keep_zero_amt: bool = True) -> Optional[Dict[str, Any]]:
    o, h, l, c = (_f(raw[k] if k in raw else raw.get(k[0])) for k in ("open", "high", "low", "close"))
    if None in (o, h, l, c) or min(o, h, l, c) <= 0:  # type: ignore[type-var]
        return None
    v = _f(raw["volume"] if "volume" in raw else raw.get("v"))
    if v is None and raw.get("vol_lots") is not None:
        v = (vl * 100.0) if (vl := _f(raw.get("vol_lots"))) is not None else 0.0
    px = (lambda x: round(float(x), 3)) if round_px else float
    out: Dict[str, Any] = {"t": t_val, "o": px(o), "h": px(h), "l": px(l), "c": px(c), "v": float(v) if (v is not None and v >= 0.0) else 0.0}
    if (amt := _f(raw.get("amount"))) is not None and (amt >= 0.0 or not keep_zero_amt):
        out["amount"] = float(amt)
    elif keep_zero_amt:
        out["amount"] = 0.0
    return out

def _rollup_weekly(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    wbars, cur_wk, cur_b = [], None, None
    for b in bars:
        t8 = str(b["t"])[:8]
        try:
            wk = datetime(int(t8[:4]), int(t8[4:6]), int(t8[6:8])).isocalendar()[:2]
        except (TypeError, ValueError):
            continue
        if wk != cur_wk:
            if cur_b is not None:
                wbars.append(cur_b)
            cur_wk, cur_b = wk, dict(b)
        else:
            assert cur_b is not None
            cur_b.update(h=max(float(cur_b["h"]), float(b["h"])), l=min(float(cur_b["l"]), float(b["l"])), c=b["c"], t=t8, v=float(cur_b.get("v") or 0.0) + float(b.get("v") or 0.0))
            if "amount" in cur_b or "amount" in b:
                cur_b["amount"] = float(cur_b.get("amount") or 0.0) + float(b.get("amount") or 0.0)
    return wbars + ([cur_b] if cur_b is not None else [])

def _disk_read(ctx: Any, name: str, ver: int, d8: str) -> Optional[Dict[str, Any]]:
    hit = _safe_call(ctx, "cache_read", name) if name else None
    return hit["payload"] if (isinstance(hit, dict) and hit.get("v") == ver and hit.get("date8") == d8 and isinstance(hit.get("payload"), dict)) else None
def _disk_write(ctx: Any, name: str, ver: int, d8: str, payload: Dict[str, Any]) -> None:
    if name: _safe_call(ctx, "cache_write", name, {"v": ver, "date8": d8, "payload": payload})
def _weak(obj: Any) -> Any:
    try: return None if obj is None else weakref.ref(obj)
    except TypeError: return None
def _slots() -> List[str]: return list(_SLOTS_TUPLE)
def _session_obj(slots: List[str], *, fixed: bool = False) -> Dict[str, Any]:
    return {"start": SESSION_START if fixed else (slots[0] if slots else ""), "end": SESSION_END if fixed else (slots[-1] if slots else ""), "slots": slots, "slot_count": len(slots)}

def _ttl_get(store: Dict[Any, Any], lock: threading.Lock, key: Any, ctx: Any, q: Any = None, *, deepcopy: bool = True) -> Any:
    now_m = time.monotonic()
    with lock:
        if (hit := store.get(key)) is not None:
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
