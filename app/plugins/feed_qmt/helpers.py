# -*- coding: utf-8 -*-
"""feed_qmt 辅助纯函数与常量。"""
from __future__ import annotations

import math
from datetime import datetime, time as _dtime
from typing import Any

QUEUE_MAXSIZE, MAX_LEVELS, FRESH_WINDOW_S = 20000, 5, 120
TICK_MAX_AGE_S, OVERLAY_WINDOW_S = 300.0, 5.0
SUPERVISOR_INTERVAL_S, OFFSESSION_SUPERVISOR_S, OFFSESSION_POLL_S = 1.0, 30.0, 60.0
CONSUME_IDLE_TIMEOUT_S, INTEREST_INTERVAL_S = 5.0, 15.0


def to_ts_code_pure(code: str) -> str | None:
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        return f"{low[2:]}.{low[:2].upper()}"
    body, _, suffix = raw.partition(".")
    body, sfx = body.strip(), suffix.upper()
    if len(body) != 6 or not body.isdigit() or (suffix and sfx not in ("SH", "SZ", "BJ")):
        return None
    if sfx:
        return f"{body}.{sfx}"
    if body.startswith("920") or body[0] in "48":
        return f"{body}.BJ"
    return f"{body}.SH" if body[0] in "659" else (f"{body}.SZ" if body[0] in "013" else None)


def _is_trading_day(n: datetime, trade_clock: Any = None) -> bool:
    if trade_clock is not None:
        try:
            return bool(trade_clock.is_trading_day(n.date()))
        except Exception:  # noqa: BLE001
            pass
    return n.weekday() < 5


def _in_session(now: datetime | None = None, trade_clock: Any = None) -> bool:
    n = now or datetime.now()
    t = n.time()
    return _is_trading_day(n, trade_clock) and ((_dtime(9, 30) <= t <= _dtime(11, 30)) or (_dtime(13, 0) <= t <= _dtime(15, 0)))


def _in_active_window(now: datetime | None = None, trade_clock: Any = None) -> bool:
    n = now or datetime.now()
    return _is_trading_day(n, trade_clock) and _dtime(9, 15) <= n.time() <= _dtime(15, 5)


def _num(v: Any) -> float | None:
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _fmt_tick_time(v: Any) -> str | None:
    ts = _num(v)
    if ts is None or ts <= 0:
        return None
    try:
        return datetime.fromtimestamp(ts / 1000.0 if ts > 1e11 else ts).strftime("%H:%M:%S")
    except (OverflowError, OSError, ValueError):
        return None


def _fresh_from_time(quote_time: Any, window_s: int = FRESH_WINDOW_S) -> bool:
    try:
        s = str(quote_time or "")
        if len(s) < 5:
            return False
        qsec = int(s[0:2]) * 3600 + int(s[3:5]) * 60 + (int(s[6:8]) if len(s) >= 8 else 0)
        n = datetime.now()
        return 0 <= (n.hour * 3600 + n.minute * 60 + n.second) - qsec <= window_s
    except (TypeError, ValueError):
        return False


def _levels(prices: Any, vols: Any) -> list[dict[str, Any]]:
    plist = list(prices) if isinstance(prices, (list, tuple)) else []
    vlist = list(vols) if isinstance(vols, (list, tuple)) else []
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(plist[:MAX_LEVELS]):
        if (price := _num(raw)) is None or price <= 0:
            continue
        try:
            vol = int(vlist[i]) if i < len(vlist) else None
        except (TypeError, ValueError):
            vol = None
        out.append({"price": round(price, 3), "vol": vol})
    return out


def parse_tick(code: str, payload: Any, now: float, mono_now: float) -> dict[str, Any] | None:
    row = payload[-1] if isinstance(payload, (list, tuple)) and payload else (None if isinstance(payload, (list, tuple)) else payload)
    if row is None:
        return None
    if not isinstance(row, dict):
        row = {k: getattr(row, k, None) for k in ("lastPrice", "lastClose", "bidPrice", "bidVol", "askPrice", "askVol", "time")}
    last, pre_close = _num(row.get("lastPrice")), _num(row.get("lastClose"))
    if not last or last <= 0 or not pre_close or pre_close <= 0:
        return None
    qt = _fmt_tick_time(row.get("time"))
    return {
        "code": code, "last": last, "pre_close": pre_close,
        "bids": _levels(row.get("bidPrice"), row.get("bidVol")),
        "asks": _levels(row.get("askPrice"), row.get("askVol")),
        "quote_time": qt, "ts": now, "_ts_init": now, "mono": mono_now, "fresh": _fresh_from_time(qt),
    }


def build_quote_view(tick: dict[str, Any], now_mono: float, now_wall: float) -> dict[str, Any] | None:
    mono, ts_val, ts_init = tick.get("mono"), float(tick.get("ts") or 0.0), tick.get("_ts_init")
    age = max(0.0, now_mono - float(mono)) if (mono is not None and (ts_init is None or ts_val == float(ts_init))) else (now_wall - ts_val)
    if age > TICK_MAX_AGE_S:
        return None
    out = {k: v for k, v in tick.items() if k != "_ts_init"}
    out["bids"] = [dict(x) for x in tick.get("bids") or ()]
    out["asks"] = [dict(x) for x in tick.get("asks") or ()]
    out["age_s"], out["fresh"] = round(age, 3), _fresh_from_time(out.get("quote_time"))
    return out


def apply_order_overlay(base: dict[str, Any], qm: dict[str, Any] | None) -> dict[str, Any]:
    if qm is not None and float(qm["age_s"] if qm.get("age_s") is not None else 999.0) <= OVERLAY_WINDOW_S:
        if qm.get("last") is not None:
            base["last"] = qm["last"]
        for side in ("bids", "asks"):
            if qm.get(side):
                base[side] = [dict(x) for x in qm[side]]
        if qm.get("quote_time"):
            base["quote_time"] = qm["quote_time"]
        base["fresh"], base["src"] = _fresh_from_time(qm.get("quote_time")), "qmt"
        base["qmt_age_s"] = round(float(qm.get("age_s") or 0.0), 3)
    else:
        base["src"] = "eltdx"
    return base
