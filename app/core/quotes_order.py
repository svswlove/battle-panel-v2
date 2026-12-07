# -*- coding: utf-8 -*-
"""下单行情快照、五档盘口 payload 与 ATR14 / MA5 纯指标计算。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any

from app.shared.values import is_finite as _finite, now_str as _now_str

QUOTE5_MAX_LEVELS = 5
ATR_PERIOD = 14
MIN_BARS = 15
METRICS_TTL = 600.0
METRICS_BARS = 40
METRICS_USE = 30


def _fmt_hhmmss(v: Any) -> str | None:
    """eltdx update_time_raw（如 153003）→ '15:30:03'；非法 → None。"""
    try:
        s = str(int(v)).zfill(6)
        hh, mm, ss = int(s[0:2]), int(s[2:4]), int(s[4:6])
        if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
            return None
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    except (TypeError, ValueError):
        return None


def _quote_level(level: Any) -> dict[str, Any] | None:
    """eltdx QuoteLevel → {price, vol(手)}；价格非正/字段缺失 → None。"""
    try:
        price = float(getattr(level, "price", 0) or 0)
        vol = int(getattr(level, "volume", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not _finite(price) or price <= 0:
        return None
    return {"price": round(price, 3), "vol": vol}


def elapsed_minutes(hm: str) -> int | None:
    """'15:00' → 当日已开市分钟数（午休不计；9:30 前=0，收盘封顶 240）。"""
    try:
        hh, mm = int(hm[0:2]), int(hm[3:5])
    except (TypeError, ValueError, IndexError):
        return None
    t = hh * 60 + mm
    if t < 9 * 60 + 30:
        return 0
    m = min(t - (9 * 60 + 30), 120)
    if t >= 13 * 60:
        m += min(t - 13 * 60, 120)
    return max(1, m)


_elapsed_minutes = elapsed_minutes


def build_quote5_payload(
    ts_code: str,
    rec: Any,
    ticks: Any = None,
    aux: dict[str, Any] | None = None,
    asof: str | None = None,
) -> dict[str, Any]:
    """盘口卡 payload（纯函数，供 /api/quote5 与单测）。"""
    code = str(ts_code or "")
    aux = aux or {}
    out: dict[str, Any] = {
        "code": code,
        "last": None,
        "pre_close": None,
        "change": None,
        "change_pct": None,
        "high": None,
        "low": None,
        "limit_up": None,
        "limit_down": None,
        "quote_time": None,
        "asks": [],
        "bids": [],
        "stats": {
            "now_vol": None,
            "total_vol": None,
            "outer": None,
            "inner": None,
            "turnover": None,
            "vol_ratio": None,
        },
        "ticks": list(ticks or []),
        "asof": asof or _now_str(),
        "source": "eltdx:depth(0x0547)+ticks(0x0fc5)",
    }
    if aux.get("limit_up"):
        out["limit_up"] = round(float(aux["limit_up"]), 3)
    if aux.get("limit_down"):
        out["limit_down"] = round(float(aux["limit_down"]), 3)
    if rec is None:
        return out
    try:
        last = float(getattr(rec, "last_price", 0) or 0)
        pre = float(getattr(rec, "last_close_price", 0) or 0)
        high = float(getattr(rec, "high_price", 0) or 0)
        low = float(getattr(rec, "low_price", 0) or 0)
    except (TypeError, ValueError):
        return out
    if _finite(last) and last > 0:
        out["last"] = round(last, 3)
    if _finite(pre) and pre > 0:
        out["pre_close"] = round(pre, 3)
    if _finite(high) and high > 0:
        out["high"] = round(high, 3)
    if _finite(low) and low > 0:
        out["low"] = round(low, 3)
    if out["last"] is not None and out["pre_close"]:
        ch = out["last"] - out["pre_close"]
        out["change"] = round(ch, 3)
        out["change_pct"] = round(ch / out["pre_close"] * 100, 3)
    out["quote_time"] = _fmt_hhmmss(getattr(rec, "update_time_raw", None))
    for side, levels in (
        ("bids", getattr(rec, "buy_levels", ()) or ()),
        ("asks", getattr(rec, "sell_levels", ()) or ()),
    ):
        for lv in list(levels)[:QUOTE5_MAX_LEVELS]:
            row = _quote_level(lv)
            if row:
                out[side].append(row)
    try:
        total = int(getattr(rec, "total_hand", 0) or 0)
        now_vol = int(getattr(rec, "current_hand", 0) or 0)
        outer = int(getattr(rec, "outer_disc", 0) or 0)
        inner = int(getattr(rec, "inside_dish", 0) or 0)
    except (TypeError, ValueError):
        total = now_vol = outer = inner = 0
    st = out["stats"]
    st["total_vol"] = total or None
    st["now_vol"] = now_vol if now_vol else None
    st["outer"] = outer or None
    st["inner"] = inner or None
    circ = aux.get("circ")
    if circ and total:
        st["turnover"] = round(total * 10000.0 / float(circ), 2)
    avg5 = aux.get("avg5")
    em = elapsed_minutes(out["quote_time"] or "")
    if avg5 and float(avg5) > 0 and total and em:
        st["vol_ratio"] = round((total / float(em)) / (float(avg5) / 240.0), 3)
    return out


def _fresh_from_time(qt: str | None, max_lag: int = 120) -> bool:
    """quote_time（HH:MM:SS）是否在当前时刻前 max_lag 秒内。"""
    try:
        s = str(qt or "")
        if len(s) < 5:
            return False
        h, m = int(s[0:2]), int(s[3:5])
        sec = int(s[6:8]) if len(s) >= 8 else 0
        qsec = h * 3600 + m * 60 + sec
        n = datetime.now()
        nsec = n.hour * 3600 + n.minute * 60 + n.second
        return 0 <= nsec - qsec <= max_lag
    except (TypeError, ValueError):
        return False


def _bar_triplet(b: Any) -> dict[str, Any]:
    """日线对象 → {"high","low","close"}。"""
    out: dict[str, Any] = {}
    for key, primary in (("high", "high_price"), ("low", "low_price"), ("close", "close_price")):
        v = getattr(b, primary, None)
        if v is None:
            v = getattr(b, key, None)
        if v is None and isinstance(b, dict):
            v = b.get(primary, b.get(key))
        out[key] = v
    return out


def compute_atr14(bars: list[dict[str, Any]]) -> float | None:
    """ATR14 纯函数；不足 MIN_BARS 根或含非法行情 → None。"""
    if not bars or len(bars) < MIN_BARS:
        return None
    trs: list[float] = []
    prev_close: float | None = None
    for b in bars:
        try:
            h, l, c = float(b["high"]), float(b["low"]), float(b["close"])
        except (KeyError, TypeError, ValueError):
            return None
        if h <= 0 or l <= 0 or c <= 0 or h < l:
            return None
        if prev_close is None:
            trs.append(h - l)
        else:
            trs.append(max(h - l, abs(h - prev_close), abs(l - prev_close)))
        prev_close = c
    window = trs[-ATR_PERIOD:]
    return round(sum(window) / ATR_PERIOD, 4)


def compute_ma5(bars: list[dict[str, Any]]) -> float | None:
    """MA5 纯函数：5 个交易日收盘价简单均值。"""
    if not bars or len(bars) < 5:
        return None
    closes: list[float] = []
    for b in bars[-5:]:
        try:
            c = float(b["close"])
        except (KeyError, TypeError, ValueError):
            return None
        if c <= 0:
            return None
        closes.append(c)
    return round(sum(closes) / len(closes), 3)


def order_metrics(glb: str) -> dict[str, float | None]:
    """日线 ATR14 / MA5（保本止损、破五日线条件单用）→ {"atr14","ma5"}。"""
    import app.core.quotes as _q  # noqa: PLC0415

    hit = _q._order_metrics_cache.get(glb, METRICS_TTL)
    if hit is not None:
        return dict(hit)
    out: dict[str, float | None] = {"atr14": None, "ma5": None}
    try:
        rows = _q.daily_bars(glb, METRICS_BARS, adjust="qfq") or []
        bars = [_bar_triplet(b) for b in rows][-METRICS_USE:]
        out["atr14"] = compute_atr14(bars)
        out["ma5"] = compute_ma5(bars)
    except Exception:  # noqa: BLE001
        pass
    _q._order_metrics_cache.put(glb, dict(out))
    return dict(out)


def order_quote(ts_code: str) -> dict[str, Any]:
    """下单用行情快照（eltdx 打底 + fresh + ATR14/MA5）。"""
    import app.core.quotes as _q  # noqa: PLC0415

    glb = _q.normalize(ts_code)
    if not glb:
        return {}
    rec = _q.depth(glb)
    aux = _q.stock_aux(glb)
    q = _q.build_quote5_payload(ts_code, rec, ticks=[], aux=aux)
    q["fresh"] = _fresh_from_time(q.get("quote_time"))
    q.update(_q.order_metrics(glb))
    return q
