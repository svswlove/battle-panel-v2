# -*- coding: utf-8 -*-
"""signals/library.py · 信号模板库兼容门面（拆分至 indicators / pullback / patterns / stops）。"""
from __future__ import annotations

try:
    from .indicators import (
        Candle,
        Signal,
        SignalResult,
        _bar_ts,
        _huangzhu,
        _wilder_rsi,
        candles_from_dataframe,
        ema,
        huangxian,
        kdj_lines,
        ma,
        macd_lines,
        vwap_series,
    )
    from .patterns import (
        BreakoutSignal,
        HookTurnSignal,
        MacdDivergenceSignal,
        VwapReclaimSignal,
        WeakToStrongSignal,
    )
    from .pullback import PullbackSignal
    from .stops import (
        StopAnchorPicker,
        StopSignal,
        _safe,
        b2_stop_candidates,
        b3_stop_candidates,
        ek_stop_candidates,
        previous_n_high,
        select_stop_anchor,
        simplified_ek_hits,
    )
except ImportError:  # pragma: no cover
    from signals.indicators import (  # type: ignore[no-redef]
        Candle,
        Signal,
        SignalResult,
        _bar_ts,
        _huangzhu,
        _wilder_rsi,
        candles_from_dataframe,
        ema,
        huangxian,
        kdj_lines,
        ma,
        macd_lines,
        vwap_series,
    )
    from signals.patterns import (  # type: ignore[no-redef]
        BreakoutSignal,
        HookTurnSignal,
        MacdDivergenceSignal,
        VwapReclaimSignal,
        WeakToStrongSignal,
    )
    from signals.pullback import PullbackSignal  # type: ignore[no-redef]
    from signals.stops import (  # type: ignore[no-redef]
        StopAnchorPicker,
        StopSignal,
        _safe,
        b2_stop_candidates,
        b3_stop_candidates,
        ek_stop_candidates,
        previous_n_high,
        select_stop_anchor,
        simplified_ek_hits,
    )
