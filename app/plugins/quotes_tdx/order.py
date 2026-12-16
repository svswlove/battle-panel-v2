# -*- coding: utf-8 -*-
"""下单行情快照、五档盘口 payload 与 ATR14 / MA5 纯指标计算（quotes_tdx）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.plugins.quotes_tdx import client as _cli
from app.shared.values import is_finite as _finite, now_str as _now_str

QUOTE5_MAX_LEVELS, ATR_PERIOD, MIN_BARS = 5, 14, 15
METRICS_TTL, METRICS_BARS, METRICS_USE = 600.0, 40, 30


def _fmt_hhmmss(v: Any) -> str | None:
    try:
        s = str(int(v)).zfill(6)
        hh, mm, ss = int(s[0:2]), int(s[2:4]), int(s[4:6])
        return f"{hh:02d}:{mm:02d}:{ss:02d}" if (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60) else None
    except (TypeError, ValueError):
        return None


def _quote_level(level: Any) -> dict[str, Any] | None:
    try:
        price, vol = float(getattr(level, "price", 0) or 0), int(getattr(level, "volume", 0) or 0)
    except (TypeError, ValueError):
        return None
    return {"price": round(price, 3), "vol": vol} if (_finite(price) and price > 0) else None


def elapsed_minutes(hm: str) -> int | None:
    try:
        t = int(hm[0:2]) * 60 + int(hm[3:5])
    except (TypeError, ValueError, IndexError):
        return None
    if t < 570:
        return 0
    return max(1, min(t - 570, 120) + (min(t - 780, 120) if t >= 780 else 0))


_elapsed_minutes = elapsed_minutes


def build_quote5_payload(
    ts_code: str, rec: Any, ticks: Any = None,
    aux: dict[str, Any] | None = None, asof: str | None = None,
) -> dict[str, Any]:
    aux = aux or {}
    out: dict[str, Any] = {
        "code": str(ts_code or ""), "last": None, "pre_close": None, "change": None, "change_pct": None,
        "high": None, "low": None,
        "limit_up": round(float(aux["limit_up"]), 3) if aux.get("limit_up") else None,
        "limit_down": round(float(aux["limit_down"]), 3) if aux.get("limit_down") else None,
        "quote_time": None, "asks": [], "bids": [],
        "stats": {"now_vol": None, "total_vol": None, "outer": None, "inner": None, "turnover": None, "vol_ratio": None},
        "ticks": list(ticks or []), "asof": asof or _now_str(), "source": "eltdx:depth(0x0547)+ticks(0x0fc5)",
    }
    if rec is None:
        return out
    try:
        px = {k: float(getattr(rec, a, 0) or 0) for k, a in (("last", "last_price"), ("pre_close", "last_close_price"), ("high", "high_price"), ("low", "low_price"))}
    except (TypeError, ValueError):
        return out
    for k, v in px.items():
        if _finite(v) and v > 0:
            out[k] = round(v, 3)
    if out["last"] is not None and out["pre_close"]:
        ch = out["last"] - out["pre_close"]
        out["change"], out["change_pct"] = round(ch, 3), round(ch / out["pre_close"] * 100, 3)
    out["quote_time"] = _fmt_hhmmss(getattr(rec, "update_time_raw", None))
    for side, attr in (("bids", "buy_levels"), ("asks", "sell_levels")):
        out[side] = [row for lv in list(getattr(rec, attr, ()) or ())[:QUOTE5_MAX_LEVELS] if (row := _quote_level(lv))]
    try:
        total, now_vol, outer, inner = (int(getattr(rec, a, 0) or 0) for a in ("total_hand", "current_hand", "outer_disc", "inside_dish"))
    except (TypeError, ValueError):
        total = now_vol = outer = inner = 0
    st = out["stats"]
    st.update({"total_vol": total or None, "now_vol": now_vol or None, "outer": outer or None, "inner": inner or None})
    if (circ := aux.get("circ")) and total:
        st["turnover"] = round(total * 10000.0 / float(circ), 2)
    if (avg5 := aux.get("avg5")) and float(avg5) > 0 and total and (em := elapsed_minutes(out["quote_time"] or "")):
        st["vol_ratio"] = round((total / float(em)) / (float(avg5) / 240.0), 3)
    return out


def _fresh_from_time(qt: str | None, max_lag: int = 120) -> bool:
    try:
        s = str(qt or "")
        if len(s) < 5:
            return False
        qsec = int(s[0:2]) * 3600 + int(s[3:5]) * 60 + (int(s[6:8]) if len(s) >= 8 else 0)
        n = datetime.now()
        return 0 <= (n.hour * 3600 + n.minute * 60 + n.second) - qsec <= max_lag
    except (TypeError, ValueError):
        return False


def _bar_triplet(b: Any) -> dict[str, Any]:
    def _pick(k: str, p: str) -> Any:
        if (v := getattr(b, p, None)) is not None:
            return v
        if (v := getattr(b, k, None)) is not None:
            return v
        return b.get(p, b.get(k)) if isinstance(b, dict) else None

    return {k: _pick(k, p) for k, p in (("high", "high_price"), ("low", "low_price"), ("close", "close_price"))}


def compute_atr14(bars: list[dict[str, Any]]) -> float | None:
    if not bars or len(bars) < MIN_BARS:
        return None
    trs, prev_close = [], None
    for b in bars:
        try:
            h, l, c = float(b["high"]), float(b["low"]), float(b["close"])
        except (KeyError, TypeError, ValueError):
            return None
        if h <= 0 or l <= 0 or c <= 0 or h < l:
            return None
        trs.append((h - l) if prev_close is None else max(h - l, abs(h - prev_close), abs(l - prev_close)))
        prev_close = c
    return round(sum(trs[-ATR_PERIOD:]) / ATR_PERIOD, 4)


def compute_ma5(bars: list[dict[str, Any]]) -> float | None:
    if not bars or len(bars) < 5:
        return None
    try:
        closes = [float(b["close"]) for b in bars[-5:]]
    except (KeyError, TypeError, ValueError):
        return None
    return round(sum(closes) / 5.0, 3) if all(c > 0 for c in closes) else None


def order_metrics(glb: str) -> dict[str, float | None]:
    if (hit := _cli._order_metrics_cache.get(glb, METRICS_TTL)) is not None:
        return dict(hit)
    out: dict[str, float | None] = {"atr14": None, "ma5": None}
    try:
        bars = [_bar_triplet(b) for b in (_cli.daily_bars(glb, METRICS_BARS, adjust="qfq") or [])][-METRICS_USE:]
        out["atr14"], out["ma5"] = compute_atr14(bars), compute_ma5(bars)
    except Exception:  # noqa: BLE001
        pass
    _cli._order_metrics_cache.put(glb, dict(out))
    return dict(out)


def order_quote(ts_code: str) -> dict[str, Any]:
    if not (glb := _cli.normalize(ts_code)):
        return {}
    q = build_quote5_payload(ts_code, _cli.depth(glb), ticks=[], aux=_cli.stock_aux(glb))
    q["fresh"] = _fresh_from_time(q.get("quote_time"))
    q.update(order_metrics(glb))
    return q
