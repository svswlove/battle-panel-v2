# -*- coding: utf-8 -*-
"""feed_qmt 辅助纯函数与常量。"""
from __future__ import annotations

from contextlib import suppress
import math
from datetime import datetime, time as _dtime
from typing import Any

from app.shared.codes import suffix_of

def to_ts_code_pure(code: str) -> str | None:
    if not (raw := str(code or "").strip()):
        return None
    if (low := raw.lower())[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        return f"{low[2:]}.{low[:2].upper()}"
    body, _, sfx = raw.partition(".")
    body, sfx = body.strip(), sfx.upper() or (suffix_of(body.strip()) or "")
    return f"{body}.{sfx}" if len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ") else None

QUEUE_MAXSIZE, MAX_LEVELS, FRESH_WINDOW_S = 20000, 5, 120
TICK_MAX_AGE_S, OVERLAY_WINDOW_S = 300.0, 5.0
SUPERVISOR_INTERVAL_S, OFFSESSION_SUPERVISOR_S, OFFSESSION_POLL_S = 1.0, 30.0, 60.0
CONSUME_IDLE_TIMEOUT_S, INTEREST_INTERVAL_S = 5.0, 15.0
_ROW_KEYS = ("lastPrice", "lastClose", "bidPrice", "bidVol", "askPrice", "askVol", "time")

def _in_window(ranges: tuple[tuple[_dtime, _dtime], ...], now: datetime | None, trade_clock: Any) -> bool:
    n = now or datetime.now()
    is_day = n.weekday() < 5
    if trade_clock is not None:
        with suppress(Exception):
            is_day = bool(trade_clock.is_trading_day(n.date()))
    return is_day and any(lo <= n.time() <= hi for lo, hi in ranges)

_in_session = lambda now=None, trade_clock=None: _in_window(((_dtime(9, 30), _dtime(11, 30)), (_dtime(13, 0), _dtime(15, 0))), now, trade_clock)  # noqa: E731
_in_active_window = lambda now=None, trade_clock=None: _in_window(((_dtime(9, 15), _dtime(15, 5)),), now, trade_clock)  # noqa: E731

def _num(v: Any) -> float | None:
    try:
        return f if math.isfinite(f := float(v)) else None
    except (TypeError, ValueError):
        return None

def _fmt_tick_time(v: Any) -> str | None:
    if not (ts := _num(v)) or ts <= 0:
        return None
    try:
        return datetime.fromtimestamp(ts / 1000.0 if ts > 1e11 else ts).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return None

def _fresh_from_time(quote_time: Any, window_s: int = FRESH_WINDOW_S) -> bool:
    if len(s := str(quote_time or "")) < 5:
        return False
    with suppress(TypeError, ValueError):
        qsec = int(s[0:2]) * 3600 + int(s[3:5]) * 60 + (int(s[6:8]) if len(s) >= 8 else 0)
        n = datetime.now()
        return 0 <= (n.hour * 3600 + n.minute * 60 + n.second) - qsec <= window_s
    return False

def _levels(prices: Any, vols: Any) -> list[dict[str, Any]]:
    pl, vl = (prices if isinstance(prices, (list, tuple)) else ()), (vols if isinstance(vols, (list, tuple)) else ())
    return [{"price": round(p, 3), "vol": int(v) if (v := (_num(vl[i]) if i < len(vl) else None)) is not None else None} for i, raw in enumerate(pl[:MAX_LEVELS]) if (p := _num(raw)) is not None and p > 0]

def parse_tick(code: str, payload: Any, now: float, mono_now: float) -> dict[str, Any] | None:
    row = (payload[-1] if payload else None) if isinstance(payload, (list, tuple)) else payload
    if row is None:
        return None
    row = row if isinstance(row, dict) else {k: getattr(row, k, None) for k in _ROW_KEYS}
    last, pre_close = _num(row.get("lastPrice")), _num(row.get("lastClose"))
    if not last or last <= 0 or not pre_close or pre_close <= 0:
        return None
    qt = _fmt_tick_time(row.get("time"))
    return {"code": code, "last": last, "pre_close": pre_close, "quote_time": qt, "bids": _levels(row.get("bidPrice"), row.get("bidVol")), "asks": _levels(row.get("askPrice"), row.get("askVol")), "ts": now, "_ts_init": now, "mono": mono_now, "fresh": _fresh_from_time(qt)}

def build_quote_view(tick: dict[str, Any], now_mono: float, now_wall: float) -> dict[str, Any] | None:
    mono, ts_val, ts_init = tick.get("mono"), float(tick.get("ts") or 0.0), tick.get("_ts_init")
    age = max(0.0, now_mono - float(mono)) if (mono is not None and (ts_init is None or ts_val == float(ts_init))) else (now_wall - ts_val)
    if age > TICK_MAX_AGE_S:
        return None
    out = {k: v for k, v in tick.items() if k != "_ts_init"}
    out.update({"bids": [dict(x) for x in tick.get("bids") or ()], "asks": [dict(x) for x in tick.get("asks") or ()], "age_s": round(age, 3), "fresh": _fresh_from_time(out.get("quote_time"))})
    return out

def apply_order_overlay(base: dict[str, Any], qm: dict[str, Any] | None) -> dict[str, Any]:
    age = float(qm["age_s"]) if (qm and qm.get("age_s") is not None) else 999.0
    if qm is None or age > OVERLAY_WINDOW_S:
        base["src"] = "eltdx"
        return base
    for k in ("last", "quote_time"):
        if qm.get(k) is not None and (k != "quote_time" or qm[k]):
            base[k] = qm[k]
    for side in ("bids", "asks"):
        if qm.get(side):
            base[side] = [dict(x) for x in qm[side]]
    base.update({"fresh": _fresh_from_time(qm.get("quote_time")), "src": "qmt", "qmt_age_s": round(age, 3)})
    return base
