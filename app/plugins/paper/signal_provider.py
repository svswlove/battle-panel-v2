# -*- coding: utf-8 -*-
"""signal_buy 条件单的信号判定提供器（取当日分钟K → Candle → 信号类判定 → bool，永不抛）。"""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.plugins.paper.signals import library

__all__ = ["SIGNAL_CLASSES", "CACHE_TTL", "MIN_BARS", "BARS_COUNT", "make_signal_provider"]

SIGNAL_CLASSES: Dict[str, Any] = {
    "BREAKOUT": library.BreakoutSignal, "PULLBACK": library.PullbackSignal,
    "VWAP_RECLAIM": library.VwapReclaimSignal, "HOOK_TURN": library.HookTurnSignal,
    "WEAK_TO_STRONG": library.WeakToStrongSignal,
}
CACHE_TTL, MIN_BARS, BARS_COUNT = 20.0, 5, 241


def _pick(bar: Any, *names: str) -> Optional[float]:
    return next((float(v) for n in names if (v := getattr(bar, n, None)) is not None), None)


def _to_candle(bar: Any) -> library.Candle:
    o, h, lo, c = (_pick(bar, f"{k}_price", k) for k in ("open", "high", "low", "close"))
    if None in (o, h, lo, c):
        raise ValueError("分钟K缺 OHLC 字段")
    return library.Candle(ts=getattr(bar, "time", None).strftime("%Y-%m-%d %H:%M:%S"), open=o, high=h, low=lo, close=c,
                          volume=_pick(bar, "volume_lots", "volume") or 0.0, amount=_pick(bar, "amount") or 0.0)


def _today_candles(quotes: Any, glb: str) -> List[library.Candle]:
    today = time.strftime("%Y%m%d")
    return [_to_candle(bar) for bar in (quotes.minute_bars(glb, BARS_COUNT) or [])
            if hasattr(t := getattr(bar, "time", None), "strftime") and t.strftime("%Y%m%d") == today]


def make_signal_provider(quotes_module: Any = None) -> Callable[[str, str], bool]:
    """构造 signal_provider(code, signal) -> bool（闭包级 20s 缓存，任何异常兜成 False）。"""
    cache: Dict[Tuple[str, str], Tuple[float, bool]] = {}

    def provider(ts_code: str, signal: str) -> bool:
        try:
            name = str(signal or "").strip().upper()
            cls = SIGNAL_CLASSES.get(name)
            q = (quotes_module() if callable(quotes_module) else quotes_module) if cls else None
            if not q or not (glb := q.normalize(str(ts_code or ""))):
                return False
            key, now = (glb, name), time.monotonic()
            if (hit := cache.get(key)) is not None and (now - hit[0]) < CACHE_TTL:
                return hit[1]
            candles = _today_candles(q, glb)
            res = False if len(candles) < MIN_BARS else bool(getattr(cls().evaluate(candles), "triggered", False))
            cache[key] = (now, res)
            return res
        except Exception:  # noqa: BLE001
            return False

    return provider
