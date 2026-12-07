# -*- coding: utf-8 -*-
"""signals/stops.py · 止损触发与止损锚择优器。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from .indicators import Candle, Signal, SignalResult
except ImportError:  # pragma: no cover
    from signals.indicators import Candle, Signal, SignalResult


class StopSignal(Signal):
    """STOP · 止损触发（止损锚经 StopAnchorPicker 择优）。"""

    name = "STOP"
    params = {"stop_price": None, "basis": "", "mode": "close"}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        stop = self.params.get("stop_price")
        if stop is None or stop <= 0:
            return SignalResult(False, {"reason": "缺少有效 stop_price"})
        last = bars[-1]
        mode = self.params.get("mode", "close")
        hit = (last.low <= stop) if mode == "intraday" else (last.close < stop)
        if not hit:
            return SignalResult(False, {"stop_price": stop, "close": last.close, "mode": mode,
                                        "distance_pct": round((last.close / stop - 1) * 100, 3),
                                        "reason": "未触止损"})
        return SignalResult(True, {
            "signal": self.name, "ts": last.ts, "close": last.close, "low": last.low,
            "stop_price": stop, "mode": mode, "basis": self.params.get("basis", ""),
            "distance_pct": round((last.close / stop - 1) * 100, 3),
            "reason": f"{mode}触发止损 {stop:.3f}（basis={self.params.get('basis', '')}）",
        })


def _safe(x):
    try:
        x = float(x)
        return x == x and abs(x) != float("inf")
    except (TypeError, ValueError):
        return False


def select_stop_anchor(candidates, buy_price, target_price, min_dist=0.01, max_dist=0.08):
    if not _safe(buy_price) or not _safe(target_price) or buy_price <= 0:
        return {"ok": False, "reason": "买点/目标价无效"}
    if target_price <= buy_price:
        return {"ok": False, "reason": "目标价未高于买点（目标=前N型高点须在买点上方）"}
    best = None
    for c in candidates or []:
        p = c.get("price")
        if not _safe(p) or p <= 0:
            continue
        dist = (buy_price - p) / buy_price
        if dist < min_dist - 1e-9 or dist > max_dist:
            continue
        rr = (target_price - buy_price) / (buy_price - p)
        key = (rr, -dist)
        if best is None or key > best[0]:
            best = (key, c["name"], p, dist, rr)
    if best is None:
        return {"ok": False, "reason": f"候选全部剔除（止损距离须在 {min_dist:.0%}~{max_dist:.0%} 之间）"}
    _, name, p, dist, rr = best
    return {
        "ok": True, "anchor": name, "stop_price": round(p, 3),
        "distance_pct": round(dist * 100, 3), "rr": round(rr, 3),
        "basis": f"{name}，止损 {dist * 100:.2f}%，盈亏比 {rr:.2f}",
    }


def b2_stop_candidates(attack_candle) -> List[Dict[str, Any]]:
    half = (attack_candle.open + attack_candle.close) / 2.0
    return [{"name": "B2阳线实体一半", "price": half}, {"name": "B2阳线低点", "price": attack_candle.low}]


def b3_stop_candidates(attack_candle, self_low) -> List[Dict[str, Any]]:
    half = (attack_candle.open + attack_candle.close) / 2.0
    return [{"name": "B3自身最低点", "price": self_low}, {"name": "B3阳线实体一半", "price": half}]


def ek_stop_candidates(bars: List[Candle], ek_hits: Optional[List[int]] = None) -> List[Dict[str, Any]]:
    if ek_hits is None:
        ek_hits = simplified_ek_hits(bars)
    return [{"name": f"动能K低点({bars[idx].ts[11:16]})×0.999",
             "price": round(bars[idx].low * 0.999, 3)} for idx in ek_hits[-2:]]


def simplified_ek_hits(bars: List[Candle], vol_mult=1.0, vol_ma=10) -> List[int]:
    hits = []
    vols = [b.volume for b in bars]
    for i in range(max(2, vol_ma), len(bars)):
        prev_avg = sum(vols[i - vol_ma:i - 1]) / (vol_ma - 1)
        if prev_avg > 0 and vols[i] > vols[i - 1] * vol_mult and vols[i] > prev_avg and bars[i].close >= bars[i].open:
            hits.append(i)
    return hits


def previous_n_high(candles: List[Candle], lookback=60) -> Optional[float]:
    if len(candles) < 2:
        return None
    return max(b.high for b in candles[-lookback - 1:-1])


class StopAnchorPicker:
    """止损锚择优器：B1 / B2 / B3 共用同一择优函数。"""

    def __init__(self, buy_price, target_price, min_dist=0.01, max_dist=0.08):
        self.buy_price = buy_price
        self.target_price = target_price
        self.min_dist = min_dist
        self.max_dist = max_dist
        self._candidates: List[Dict[str, Any]] = []

    def add_candidate(self, name, price):
        self._candidates.append({"name": name, "price": price})
        return self

    def pick(self):
        return select_stop_anchor(self._candidates, self.buy_price, self.target_price,
                                  self.min_dist, self.max_dist)
