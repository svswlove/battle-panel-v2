# -*- coding: utf-8 -*-
"""同源 880005/880006 涨跌家数（`/api/p/thermometer/breadth_880`），纯只读门面访问。"""
from __future__ import annotations

import copy
import datetime as _dt
import threading
import time
from typing import Any

from app.core.contract import get_sim_context, is_replay
from app.shared.values import is_finite as _finite, is_postclose as _is_postclose

BREADTH_880_STALE_DAYS, BREADTH_DISK_NAME, BREADTH_MEM_TTL_S = 30, "breadth_880", 15.0
_BREADTH_MEM_LOCK, _BREADTH_MEM_CACHE = threading.Lock(), {}
_now_dt, _now_mono = _dt.datetime.now, time.monotonic
_count_880 = lambda value: int(round(float(value))) if _finite(value) else None
_breadth_ready = lambda today: isinstance(today, dict) and all(_finite(today.get(k)) for k in ("up", "down", "total", "limit_up", "limit_down"))
_empty_side = lambda date=None, *, with_total=False: {"date": date, "up": None, "down": None, "flat": None, "limit_up": None, "limit_down": None, "amount": None, **({"total": None} if with_total else {})}
_pack_snap = lambda last, open_, high, amount: (_count_880(last), _count_880(open_), _count_880(high), float(amount) if _finite(amount) else None) if (_finite(last) and _finite(open_)) else None

def reset_breadth_cache() -> None:
    with _BREADTH_MEM_LOCK:
        _BREADTH_MEM_CACHE.clear()

def _call_compat(fn, *args, fallback_args=(), default=None):
    if not callable(fn):
        return default
    try:
        return fn(*args)
    except TypeError:
        try:
            return fn(*fallback_args)
        except Exception:  # noqa: BLE001
            return default
    except Exception:  # noqa: BLE001
        return default

def _is_close_frozen(ctx: Any, now_dt: _dt.datetime) -> bool:
    if callable(fn := getattr(getattr(ctx, "trade_clock", None), "in_continuous_session", None)):
        in_sess = bool(_call_compat(fn, now_dt, default=False))
    else:
        hm = (now_dt.hour, now_dt.minute)
        in_sess = (now_dt.weekday() < 5) and (((9, 25) <= hm <= (11, 32)) or ((12, 58) <= hm <= (15, 2)))
    return (not in_sess) and (now_dt.hour, now_dt.minute) >= (15, 1)

def _expected_date8(ctx: Any) -> str:
    try:
        return str(ctx.trade_clock.expected_data_date8() or "")
    except Exception:  # noqa: BLE001
        return ""

def _safe_quotes(ctx: Any) -> Any:
    try:
        return getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        return None

def _breadth_disk_get(ctx: Any, date8: str) -> dict[str, Any] | None:
    if not date8:
        return None
    try:
        doc = ctx.cache_read(BREADTH_DISK_NAME)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or str(doc.get("date") or "") != date8:
        return None
    today, prev = doc.get("today"), doc.get("prev")
    return {"today": copy.deepcopy(today), "prev": copy.deepcopy(prev)} if (_breadth_ready(today) and isinstance(prev, dict)) else None

def _breadth_disk_put(ctx: Any, date8: str, body: dict[str, Any]) -> None:
    if date8 and _breadth_ready(body.get("today")):
        try:
            ctx.cache_write(BREADTH_DISK_NAME, {"date": date8, "today": body["today"], "prev": body["prev"]})
        except Exception:  # noqa: BLE001
            pass

def _snapshots_from_live_indices(ctx: Any) -> dict[str, tuple]:
    idx_map = _call_compat(getattr(_safe_quotes(ctx), "live_indices", None), 0.5, default={})
    if not isinstance(idx_map, dict) or not idx_map:
        return {}
    out: dict[str, tuple] = {}
    for code in ("880005", "880006"):
        rec = idx_map.get(f"{code}.SH") or idx_map.get(f"sh{code}") or idx_map.get(code)
        if isinstance(rec, dict) and (packed := _pack_snap(rec.get("price") if rec.get("price") is not None else rec.get("last"), rec.get("open"), rec.get("high"), rec.get("amount"))) is not None:
            out[code] = packed
    return out

def _snapshot_880(ctx: Any, code: str) -> tuple | None:
    try:
        res = ctx.quotes.call("quotes.get_snapshots", ["sh" + code])
        recs = list(res) if isinstance(res, (list, tuple)) else list(getattr(res, "snapshots", None) or getattr(res, "records", None) or ())
        return _pack_snap(getattr(recs[0], "last_price", None), getattr(recs[0], "open_price", None), getattr(recs[0], "high_price", None), getattr(recs[0], "amount", None)) if recs else None
    except Exception:  # noqa: BLE001
        return None

def _day_880(ctx: Any, code: str, count: int = 6) -> list[tuple]:
    try:
        bars = ctx.quotes.daily_bars("sh" + code, count=count)
    except Exception:  # noqa: BLE001
        return []
    out = []
    for bar in bars or []:
        if hasattr(t := getattr(bar, "time", None), "strftime"):
            try:
                out.append((int(t.strftime("%Y%m%d")), getattr(bar, "open", None), getattr(bar, "high", None), getattr(bar, "close", None), getattr(bar, "amount", None)))
            except (TypeError, ValueError):
                pass
    out.sort(key=lambda r: r[0])
    return out

def _fill_prev(r5: tuple | None, r6: tuple | None) -> dict[str, Any]:
    prev = _empty_side()
    if r5 is not None:
        d, open_, high, close, amount = r5
        up, down, total = _count_880(close), _count_880(open_), _count_880(high)
        prev.update(date=str(d), up=up, down=down, amount=float(amount) if _finite(amount) else None)
        if total is not None and up is not None and down is not None and total >= up + down:
            prev["flat"] = total - up - down
    if r6 is not None:
        prev["limit_up"], prev["limit_down"], prev["date"] = _count_880(r6[3]), _count_880(r6[1]), prev["date"] or str(r6[0])
    return prev

def _pick_prev_row(rows: list[tuple], cutoff_int: int, today: _dt.datetime, *, check_last: bool) -> tuple | None:
    if not rows:
        return None
    def _fresh(d_int: int) -> bool:
        try:
            return (today - _dt.datetime.strptime(str(d_int), "%Y%m%d")).days <= BREADTH_880_STALE_DAYS
        except ValueError:
            return False
    if check_last:
        return next((r for r in reversed(rows) if r[0] < cutoff_int), None) if _fresh(rows[-1][0]) else None
    r = next((r for r in reversed(rows) if r[0] < cutoff_int), None)
    return r if (r is not None and _fresh(r[0])) else None

def _prev_880(ctx: Any, today8: str, rows5: list[tuple] | None = None) -> dict[str, Any]:
    try:
        t_int, today = int(today8), _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return _empty_side()
    rows5, rows6 = (_day_880(ctx, "880005") if rows5 is None else rows5), _day_880(ctx, "880006")
    anchor = max((min(int(r[-1][0]), t_int) for r in (rows5, rows6) if r), default=0)
    return _fill_prev(_pick_prev_row(rows5, anchor, today, check_last=True), _pick_prev_row(rows6, anchor, today, check_last=True)) if anchor else _empty_side()

def _replay_prev_880(today8: str, rows5: list[tuple], rows6: list[tuple]) -> dict[str, Any]:
    try:
        t_int, today = int(today8), _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return _empty_side()
    return _fill_prev(_pick_prev_row(rows5, t_int, today, check_last=False), _pick_prev_row(rows6, t_int, today, check_last=False))

_is_sim_replay = lambda ctx: bool(_call_compat(fn, default=False)) if callable(fn := getattr(getattr(ctx, "sim", None), "is_replay", None)) else bool(is_replay())
_replay_sim_context = lambda ctx: _call_compat(fn, default=get_sim_context()) if callable(fn := getattr(getattr(ctx, "sim", None), "get_sim_context", None)) else get_sim_context()

def _minute_880(ctx: Any, code: str) -> list[Any]:
    if not callable(fn := getattr(_safe_quotes(ctx), "minute_bars", None)):
        return []
    try:
        return list(fn("sh" + code, count=241) or ())
    except TypeError:
        return list(_call_compat(fn, "sh" + code, default=()) or ())
    except Exception:  # noqa: BLE001
        return []

def _apply_snap(today: dict[str, Any], s5: tuple | None, s6: tuple | None, *, overwrite: bool = False, overwrite_ld: bool = True) -> None:
    if s5 is not None:
        up, down, total, amount = s5
        for k, v in (("up", up), ("down", down), ("amount", amount)):
            if v is not None and (overwrite or today[k] is None):
                today[k] = v
        if (overwrite or today["total"] is None) and total is not None and today["up"] is not None and today["down"] is not None and total >= today["up"] + today["down"]:
            today["total"], today["flat"] = total, total - today["up"] - today["down"]
    if s6 is not None:
        if s6[0] is not None and (overwrite or today["limit_up"] is None):
            today["limit_up"] = s6[0]
        if s6[1] is not None and ((overwrite and overwrite_ld) or today["limit_down"] is None):
            today["limit_down"] = s6[1]

def _build_replay_breadth_880(ctx: Any) -> dict[str, Any]:
    sc = _replay_sim_context(ctx)
    today8, as_of_time = (str(getattr(sc, "as_of_date", "") or "") or str(getattr(sc, "daily_watermark", "") or "")), str(getattr(sc, "as_of_time", "") or "")
    today, prev = _empty_side(today8 or None, with_total=True), _empty_side()
    if _safe_quotes(ctx) is None:
        return {"today": today, "prev": prev, "sim_sealed": True}
    rows5, rows6 = _day_880(ctx, "880005", count=6), _day_880(ctx, "880006", count=6)
    if today8:
        prev = _replay_prev_880(today8, rows5, rows6)
    try:
        t_int = int(today8) if today8 else 0
    except (TypeError, ValueError):
        t_int = 0
    prev_total = next((_count_880(r[2]) for r in reversed(rows5) if t_int and r[0] < t_int), None)
    bars5, bars6 = _minute_880(ctx, "880005"), _minute_880(ctx, "880006")
    if bars5:
        last5, up = bars5[-1], _count_880(getattr(bars5[-1], "close", None))
        has_ohlc = any((_count_880(getattr(b, "high", None)) != _count_880(getattr(b, "close", None))) or (_count_880(getattr(b, "low", None)) != _count_880(getattr(b, "close", None))) for b in bars5)
        today["up"] = up
        if amts := [float(a) for b in bars5 if _finite(a := getattr(b, "amount", None)) and float(a) > 0]:
            today["amount"] = sum(amts)
        if has_ohlc:
            total, flat = max((h for b in bars5 if (h := _count_880(getattr(b, "high", None))) is not None), default=None), _count_880(getattr(last5, "low", None))
            if total is not None and up is not None and flat is not None and total >= up + flat:
                today["total"], today["flat"], today["down"] = total, flat, total - up - flat
            elif total is not None and up is not None and total >= up:
                today["total"], today["down"] = total, total - up
        elif prev_total is not None and up is not None and prev_total >= up:
            today["total"], today["down"] = prev_total, prev_total - up
    if bars6:
        today["limit_up"] = _count_880(getattr(bars6[-1], "close", None))
    hub = _snapshots_from_live_indices(ctx)
    _apply_snap(today, hub.get("880005"), hub.get("880006"))
    if t_int and (not bars5 or as_of_time >= "15:00:00"):
        r5, r6 = next((r for r in reversed(rows5) if r[0] == t_int), None), next((r for r in reversed(rows6) if r[0] == t_int), None)
        s5 = (_count_880(r5[3]), _count_880(r5[1]), _count_880(r5[2]), float(r5[4]) if _finite(r5[4]) else None) if r5 else None
        s6 = (_count_880(r6[3]), _count_880(r6[1]), None, None) if r6 else None
        _apply_snap(today, s5, s6, overwrite=(as_of_time >= "15:00:00"), overwrite_ld=False)
    has_any = any(today.get(k) is not None for k in ("up", "down", "limit_up", "amount")) or (prev.get("up") is not None)
    return {"today": today, "prev": prev} if has_any else {"today": today, "prev": prev, "sim_sealed": True}

def build_breadth_880(ctx: Any) -> dict[str, Any]:
    if _is_sim_replay(ctx):
        return _build_replay_breadth_880(ctx)
    postclose = _is_postclose(ctx)
    expected8 = _expected_date8(ctx) if postclose else ""
    if postclose and (hit := _breadth_disk_get(ctx, expected8)) is not None:
        return hit
    now_dt, now_mono = _now_dt(), _now_mono()
    wall_day8, ctx_key, frozen_now = now_dt.strftime("%Y%m%d"), (id(ctx), id(_safe_quotes(ctx))), _is_close_frozen(ctx, now_dt)
    if not postclose:
        with _BREADTH_MEM_LOCK:
            entry = _BREADTH_MEM_CACHE.get(ctx_key)
            if isinstance(entry, dict) and str(entry.get("wall_day8") or "") == wall_day8 and ((entry.get("frozen") and frozen_now) or (now_mono - float(entry.get("at") or 0.0)) < BREADTH_MEM_TTL_S):
                return copy.deepcopy(entry["body"])
    try:
        rows5_all = _day_880(ctx, "880005")
        snap8 = str(rows5_all[-1][0]) if rows5_all else ""
    except Exception:  # noqa: BLE001
        snap8, rows5_all = "", []
    today8, hub = snap8 or wall_day8, _snapshots_from_live_indices(ctx)
    today = _empty_side(today8, with_total=True)
    _apply_snap(today, hub.get("880005") or _snapshot_880(ctx, "880005"), hub.get("880006") or _snapshot_880(ctx, "880006"), overwrite=True)
    body = {"today": today, "prev": _prev_880(ctx, today8, rows5=rows5_all)}
    if _breadth_ready(today) and not postclose:
        with _BREADTH_MEM_LOCK:
            if len(_BREADTH_MEM_CACHE) > 32:
                _BREADTH_MEM_CACHE.clear()
            _BREADTH_MEM_CACHE[ctx_key] = {"at": now_mono, "wall_day8": wall_day8, "frozen": frozen_now, "body": copy.deepcopy(body)}
    if postclose and str(today.get("date") or expected8) == expected8:
        _breadth_disk_put(ctx, str(today.get("date") or expected8), body)
    return body
