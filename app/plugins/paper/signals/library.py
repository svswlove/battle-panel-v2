# -*- coding: utf-8 -*-
"""signals/library.py · 信号模板库兼容门面（indicators / pullback / patterns）。"""
from __future__ import annotations

from .indicators import Candle, Signal, SignalResult, ema, macd_lines, vwap_series
from .patterns import BreakoutSignal, HookTurnSignal, VwapReclaimSignal, WeakToStrongSignal
from .pullback import PullbackSignal

__all__ = [
    "BreakoutSignal", "Candle", "HookTurnSignal", "PullbackSignal", "Signal",
    "SignalResult", "VwapReclaimSignal", "WeakToStrongSignal", "ema", "macd_lines", "vwap_series",
]
