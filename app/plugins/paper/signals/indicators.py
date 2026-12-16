# -*- coding: utf-8 -*-
"""signals/indicators.py · 分钟K 基础结构与纯 OHLCV 指标工具（paper dry-run）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


@dataclass
class Candle:
    ts: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float = 0.0


@dataclass
class SignalResult:
    triggered: bool
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.triggered


class Signal:
    """信号基类：name + params + evaluate(candles)。子类实现 _judge。"""
    name = "BASE"
    params: Dict[str, Any] = {}

    def __init__(self, **params):
        self.params = {**self.params, **{k: v for k, v in params.items() if v is not None}}

    def evaluate(self, candles: List[Candle]) -> SignalResult:
        return SignalResult(False, {"reason": "K线不足"}) if len(candles) < 2 else self._judge(candles)

    def _judge(self, bars: List[Candle]) -> SignalResult:  # pragma: no cover
        raise NotImplementedError


def ema(series: List[float], n: int) -> List[float]:
    out, k, prev = [], 2.0 / (n + 1), None
    for v in series:
        prev = v if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out


def macd_lines(closes: List[float], fast=12, slow=26, signal=9) -> Tuple[List[float], List[float], List[float]]:
    dif = [a - b for a, b in zip(ema(closes, fast), ema(closes, slow))]
    dea = ema(dif, signal)
    return dif, dea, [a - b for a, b in zip(dif, dea)]


def vwap_series(candles: List[Candle]) -> List[float]:
    out, cum_pv, cum_v = [], 0.0, 0.0
    for c in candles:
        cum_pv += c.close * c.volume
        cum_v += c.volume
        out.append(cum_pv / cum_v if cum_v > 0 else c.close)
    return out
