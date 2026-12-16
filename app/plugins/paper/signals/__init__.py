# -*- coding: utf-8 -*-
"""app/plugins/paper/signals · 纯 OHLCV 信号模板库门面（不改算法与参数）。"""
from .library import (
    BreakoutSignal, Candle, HookTurnSignal, PullbackSignal,
    SignalResult, VwapReclaimSignal, WeakToStrongSignal,
)

__all__ = [
    "BreakoutSignal", "Candle", "HookTurnSignal", "PullbackSignal",
    "SignalResult", "VwapReclaimSignal", "WeakToStrongSignal",
]
