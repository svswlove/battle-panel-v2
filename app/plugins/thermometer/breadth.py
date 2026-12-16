# -*- coding: utf-8 -*-
"""同源 880005/880006 涨跌家数（`/api/p/thermometer/breadth_880`），纯只读门面访问。"""
from __future__ import annotations

import copy
import datetime as _dt
import threading
import time
from typing import Any, Dict, List, Optional

from app.core.contract import get_sim_context, is_replay
from app.shared.values import is_finite as _finite, is_postclose as _is_postclose

BREADTH_880_STALE_DAYS = 30
BREADTH_DISK_NAME = "breadth_880"
BREADTH_MEM_TTL_S = 15.0
_BREADTH_MEM_LOCK = threading.Lock()
_BREADTH_MEM_CACHE: Dict[tuple, Dict[str, Any]] = {}


def _now_dt() -> _dt.datetime:
    return _dt.datetime.now()


def _now_mono() -> float:
    return time.monotonic()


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


def _empty_side(date: Optional[str] = None, *, with_total: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {"date": date, "up": None, "down": None, "flat": None, "limit_up": None, "limit_down": None, "amount": None}
    if with_total:
        out["total"] = None
    return out


def _is_close_frozen(ctx: Any, now_dt: _dt.datetime) -> bool:
    fn = getattr(getattr(ctx, "trade_clock", None), "in_continuous_session", None)
    if callable(fn):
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


def _breadth_ready(today: Any) -> bool:
    return isinstance(today, dict) and all(_finite(today.get(k)) for k in ("up", "down", "total", "limit_up", "limit_down"))


def _breadth_disk_get(ctx: Any, date8: str) -> Optional[Dict[str, Any]]:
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


def _breadth_disk_put(ctx: Any, date8: str, body: Dict[str, Any]) -> None:
    if not date8 or not _breadth_ready(body.get("today")):
        return
    try:
        ctx.cache_write(BREADTH_DISK_NAME, {"date": date8, "today": body["today"], "prev": body["prev"]})
    except Exception:  # noqa: BLE001
        pass


def _safe_quotes(ctx: Any) -> Any:
    try:
        return getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        return None


def _pack_snap(last: Any, open_: Any, high: Any, amount: Any) -> Optional[tuple]:
    if not _finite(last) or not _finite(open_):
        return None
    return (int(round(float(last))), int(round(float(open_))), int(round(float(high))) if _finite(high) else None, float(amount) if _finite(amount) else None)


def _snapshots_from_live_indices(ctx: Any) -> Dict[str, tuple]:
    idx_map = _call_compat(getattr(_safe_quotes(ctx), "live_indices", None), 0.5, default={})
    if not isinstance(idx_map, dict) or not idx_map:
        return {}
    out: Dict[str, tuple] = {}
    for code in ("880005", "880006"):
        rec = idx_map.get(f"{code}.SH") or idx_map.get(f"sh{code}") or idx_map.get(code)
        if isinstance(rec, dict) and (packed := _pack_snap(rec.get("price") if rec.get("price") is not None else rec.get("last"), rec.get("open"), rec.get("high"), rec.get("amount"))) is not None:
            out[code] = packed
    return out


def _snapshot_880(ctx: Any, code: str) -> Optional[tuple]:
    try:
        res = ctx.quotes.call("quotes.get_snapshots", ["sh" + code])
        recs = list(res) if isinstance(res, (list, tuple)) else list(getattr(res, "snapshots", None) or getattr(res, "records", None) or ())
        if not recs:
            return None
        s = recs[0]
        return _pack_snap(getattr(s, "last_price", None), getattr(s, "open_price", None), getattr(s, "high_price", None), getattr(s, "amount", None))
    except Exception:  # noqa: BLE001
        return None


def _count_880(value: Any) -> Optional[int]:
    return int(round(float(value))) if _finite(value) else None


def _day_880(ctx: Any, code: str, count: int = 6) -> List[tuple]:
    try:
        bars = ctx.quotes.daily_bars("sh" + code, count=count)
    except Exception:  # noqa: BLE001
        return []
    out: List[tuple] = []
    for bar in bars or []:
        t = getattr(bar, "time", None)
        if not hasattr(t, "strftime"):
            continue
        try:
            d = int(t.strftime("%Y%m%d"))
        except (TypeError, ValueError):
            continue
        out.append((d, getattr(bar, "open", None), getattr(bar, "high", None), getattr(bar, "close", None), getattr(bar, "amount", None)))
    out.sort(key=lambda r: r[0])
    return out


def _fill_prev(r5: Optional[tuple], r6: Optional[tuple]) -> Dict[str, Any]:
    prev = _empty_side()
    if r5 is not None:
        d, open_, high, close, amount = r5
        up, down, total = _count_880(close), _count_880(open_), _count_880(high)
        prev.update(date=str(d), up=up, down=down, amount=float(amount) if _finite(amount) else None)
        if total is not None and up is not None and down is not None and total >= up + down:
            prev["flat"] = total - up - down
    if r6 is not None:
        prev["limit_up"], prev["limit_down"] = _count_880(r6[3]), _count_880(r6[1])
        if prev["date"] is None:
            prev["date"] = str(r6[0])
    return prev


def _pick_prev_row(rows: List[tuple], cutoff_int: int, today: _dt.datetime, *, check_last: bool) -> Optional[tuple]:
    if not rows:
        return None
    if check_last:
        try:
            if (today - _dt.datetime.strptime(str(rows[-1][0]), "%Y%m%d")).days > BREADTH_880_STALE_DAYS:
                return None
        except ValueError:
            return None
        return next((r for r in reversed(rows) if r[0] < cutoff_int), None)
    for r in reversed(rows):
        if r[0] >= cutoff_int:
            continue
        try:
            return r if (today - _dt.datetime.strptime(str(r[0]), "%Y%m%d")).days <= BREADTH_880_STALE_DAYS else None
        except ValueError:
            return None
    return None


def _prev_880(ctx: Any, today8: str, rows5: Optional[List[tuple]] = None) -> Dict[str, Any]:
    try:
        t_int, today = int(today8), _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return _empty_side()
    rows5 = _day_880(ctx, "880005") if rows5 is None else rows5
    rows6 = _day_880(ctx, "880006")
    anchor = max((min(int(r[-1][0]), t_int) for r in (rows5, rows6) if r), default=0)
    return _fill_prev(_pick_prev_row(rows5, anchor, today, check_last=True), _pick_prev_row(rows6, anchor, today, check_last=True)) if anchor else _empty_side()


def _replay_prev_880(today8: str, rows5: List[tuple], rows6: List[tuple]) -> Dict[str, Any]:
    try:
        t_int, today = int(today8), _dt.datetime.strptime(today8, "%Y%m%d")
    except (TypeError, ValueError):
        return _empty_side()
    return _fill_prev(_pick_prev_row(rows5, t_int, today, check_last=False), _pick_prev_row(rows6, t_int, today, check_last=False))


def _is_sim_replay(ctx: Any) -> bool:
    fn = getattr(getattr(ctx, "sim", None), "is_replay", None)
    return bool(_call_compat(fn, default=False)) if callable(fn) else bool(is_replay())


def _replay_sim_context(ctx: Any) -> Any:
    fn = getattr(getattr(ctx, "sim", None), "get_sim_context", None)
    return _call_compat(fn, default=get_sim_context()) if callable(fn) else get_sim_context()


def _minute_880(ctx: Any, code: str) -> List[Any]:
    fn = getattr(_safe_quotes(ctx), "minute_bars", None)
    if not callable(fn):
        return []
    try:
        return list(fn("sh" + code, count=241) or ())
    except TypeError:
        return list(_call_compat(fn, "sh" + code, default=()) or ())
    except Exception:  # noqa: BLE001
        return []


def _apply_snap(today: Dict[str, Any], s5: Optional[tuple], s6: Optional[tuple], *, overwrite: bool = False, overwrite_ld: bool = True) -> None:
    if s5 is not None:
        up, down, total, amount = s5
        if up is not None and (overwrite or today["up"] is None):
            today["up"] = up
        if down is not None and (overwrite or today["down"] is None):
            today["down"] = down
        if amount is not None and (overwrite or today["amount"] is None):
            today["amount"] = amount
        if (overwrite or today["total"] is None) and total is not None and today["up"] is not None and today["down"] is not None and total >= today["up"] + today["down"]:
            today["total"], today["flat"] = total, total - today["up"] - today["down"]
    if s6 is not None:
        if s6[0] is not None and (overwrite or today["limit_up"] is None):
            today["limit_up"] = s6[0]
        if s6[1] is not None and ((overwrite and overwrite_ld) or today["limit_down"] is None):
            today["limit_down"] = s6[1]


def _build_replay_breadth_880(ctx: Any) -> Dict[str, Any]:
    sc = _replay_sim_context(ctx)
    today8 = str(getattr(sc, "as_of_date", "") or "") or str(getattr(sc, "daily_watermark", "") or "")
    as_of_time = str(getattr(sc, "as_of_time", "") or "")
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
        last5 = bars5[-1]
        up = _count_880(getattr(last5, "close", None))
        has_ohlc = any((_count_880(getattr(b, "high", None)) != _count_880(getattr(b, "close", None))) or (_count_880(getattr(b, "low", None)) != _count_880(getattr(b, "close", None))) for b in bars5)
        amts = [float(a) for b in bars5 if _finite(a := getattr(b, "amount", None)) and float(a) > 0]
        today["up"] = up
        if amts:
            today["amount"] = sum(amts)
        if has_ohlc:
            total = max((h for b in bars5 if (h := _count_880(getattr(b, "high", None))) is not None), default=None)
            flat = _count_880(getattr(last5, "low", None))
            if total is not None and up is not None and flat is not None and total >= up + flat:
                today["total"], today["flat"], today["down"] = total, flat, total - up - flat
            elif total is not None and up is not None and total >= up:
                today["total"], today["down"] = total, total - up
        elif prev_total is not None and up is not None and prev_total >= up:
            today["total"], today["down"] = prev_total, prev_total - up
    if bars6:
        today["limit_up"] = _count_880(getattr(bars6[-1], "close", None))

    hub_snaps = _snapshots_from_live_indices(ctx)
    _apply_snap(today, hub_snaps.get("880005"), hub_snaps.get("880006"))

    if t_int and (not bars5 or as_of_time >= "15:00:00"):
        r5 = next((r for r in reversed(rows5) if r[0] == t_int), None)
        r6 = next((r for r in reversed(rows6) if r[0] == t_int), None)
        s5 = (_count_880(r5[3]), _count_880(r5[1]), _count_880(r5[2]), float(r5[4]) if _finite(r5[4]) else None) if r5 else None
        s6 = (_count_880(r6[3]), _count_880(r6[1]), None, None) if r6 else None
        _apply_snap(today, s5, s6, overwrite=(as_of_time >= "15:00:00"), overwrite_ld=False)

    has_any = any(today.get(k) is not None for k in ("up", "down", "limit_up", "amount")) or (prev.get("up") is not None)
    return {"today": today, "prev": prev} if has_any else {"today": today, "prev": prev, "sim_sealed": True}


def build_breadth_880(ctx: Any) -> Dict[str, Any]:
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
            if isinstance(entry, dict) and str(entry.get("wall_day8") or "") == wall_day8:
                if (entry.get("frozen") and frozen_now) or (now_mono - float(entry.get("at") or 0.0)) < BREADTH_MEM_TTL_S:
                    return copy.deepcopy(entry["body"])

    try:
        rows5_all = _day_880(ctx, "880005")
        snap8 = str(rows5_all[-1][0]) if rows5_all else ""
    except Exception:  # noqa: BLE001
        snap8, rows5_all = "", []
    today8 = snap8 or wall_day8
    today = _empty_side(today8, with_total=True)
    hub_snaps = _snapshots_from_live_indices(ctx)
    _apply_snap(today, hub_snaps.get("880005") or _snapshot_880(ctx, "880005"), hub_snaps.get("880006") or _snapshot_880(ctx, "880006"), overwrite=True)
    body = {"today": today, "prev": _prev_880(ctx, today8, rows5=rows5_all)}

    if _breadth_ready(today) and not postclose:
        with _BREADTH_MEM_LOCK:
            if len(_BREADTH_MEM_CACHE) > 32:
                _BREADTH_MEM_CACHE.clear()
            _BREADTH_MEM_CACHE[ctx_key] = {"at": now_mono, "wall_day8": wall_day8, "frozen": frozen_now, "body": copy.deepcopy(body)}
    if postclose and str(today.get("date") or expected8) == expected8:
        _breadth_disk_put(ctx, str(today.get("date") or expected8), body)
    return body
