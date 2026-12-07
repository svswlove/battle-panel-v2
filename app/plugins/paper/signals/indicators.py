# -*- coding: utf-8 -*-
"""signals/indicators.py · 分钟K 基础结构与纯 OHLCV 指标工具（paper dry-run）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Candle:
    """单根K线。ts 为 'YYYY-MM-DD HH:MM:SS'；open/high/low/close 元。"""

    ts: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float = 0.0


@dataclass
class SignalResult:
    """信号判定结果。triggered=True 表示该信号在最后一根K线触发。"""

    triggered: bool
    meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self):
        return self.triggered


class Signal:
    """信号基类：name + params + evaluate(candles)。子类实现 _judge。"""

    name = "BASE"
    params: Dict[str, Any] = {}

    def __init__(self, **params):
        merged = dict(self.params)
        merged.update({k: v for k, v in params.items() if v is not None})
        self.params = merged

    def evaluate(self, candles) -> SignalResult:
        bars = candles if isinstance(candles, list) else candles_from_dataframe(candles)
        if len(bars) < 2:
            return SignalResult(False, {"reason": "K线不足"})
        return self._judge(bars)

    def _judge(self, bars: List[Candle]) -> SignalResult:  # pragma: no cover
        raise NotImplementedError


def candles_from_dataframe(df) -> List[Candle]:
    """pandas DataFrame → list[Candle]。"""
    rows: List[Candle] = []
    for i in range(len(df)):
        row = df.iloc[i]
        ts = _bar_ts(df, i, row)
        rows.append(Candle(
            ts=ts,
            open=float(row["open"]), high=float(row["high"]),
            low=float(row["low"]), close=float(row["close"]),
            volume=float(row.get("volume") or 0.0),
            amount=float(row.get("amount") or 0.0),
        ))
    return rows


def _bar_ts(df, i, row) -> str:
    idx = df.index[i]
    if hasattr(idx, "strftime"):
        return idx.strftime("%Y-%m-%d %H:%M:%S")
    s = str(idx)
    if s.isdigit() and len(s) == 14:
        return f"{s[0:4]}-{s[4:6]}-{s[6:8]} {s[8:10]}:{s[10:12]}:{s[12:14]}"
    if s.isdigit() and len(s) == 13:
        import datetime
        return datetime.datetime.fromtimestamp(int(s) / 1000.0).strftime("%Y-%m-%d %H:%M:%S")
    if "time" in df.columns and i < len(df):
        t = df["time"].iloc[i]
        try:
            import datetime
            return datetime.datetime.fromtimestamp(float(t) / 1000.0).strftime("%Y-%m-%d %H:%M:%S")
        except (TypeError, ValueError, OSError, OverflowError):
            pass
    return s


def ma(series: List[float], n: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    s = 0.0
    for i, v in enumerate(series):
        s += v
        if i >= n:
            s -= series[i - n]
        out.append(s / n if i >= n - 1 else None)
    return out


def ema(series: List[float], n: int) -> List[float]:
    out: List[float] = []
    k = 2.0 / (n + 1)
    prev = None
    for v in series:
        prev = v if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out


def macd_lines(closes: List[float], fast=12, slow=26, signal=9) -> Tuple[List[float], List[float], List[float]]:
    ef = ema(closes, fast)
    es = ema(closes, slow)
    dif = [a - b for a, b in zip(ef, es)]
    dea = ema(dif, signal)
    hist = [a - b for a, b in zip(dif, dea)]
    return dif, dea, hist


def _wilder_rsi(closes: List[float], n=3) -> List[float]:
    out: List[float] = []
    gains, losses = [], []
    for i in range(1, len(closes)):
        chg = closes[i] - closes[i - 1]
        gains.append(max(chg, 0.0))
        losses.append(max(-chg, 0.0))
    for i in range(len(closes)):
        if i == 0:
            out.append(50.0)
            continue
        window = gains[max(0, i - n):i]
        wl = losses[max(0, i - n):i]
        if not window:
            out.append(50.0)
            continue
        ag = sum(window) / len(window)
        al = sum(wl) / len(wl)
        out.append(100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al))
    return out


def kdj_lines(closes: List[float], highs: List[float], lows: List[float], n=9) -> Tuple[List[float], List[float], List[float]]:
    k, d, j = [], [], []
    pk = pd_ = 50.0
    for i in range(len(closes)):
        if i >= n - 1:
            hh = max(highs[i - n + 1:i + 1])
            ll = min(lows[i - n + 1:i + 1])
            rsv = 50.0 if hh == ll else (closes[i] - ll) / (hh - ll) * 100.0
        else:
            rsv = 50.0
        pk = (2.0 * pk + rsv) / 3.0
        pd_ = (2.0 * pd_ + pk) / 3.0
        k.append(pk)
        d.append(pd_)
        j.append(3.0 * pk - 2.0 * pd_)
    return k, d, j


def huangxian(closes: List[float]) -> List[Optional[float]]:
    m14, m28, m57, m114 = ma(closes, 14), ma(closes, 28), ma(closes, 57), ma(closes, 114)
    out: List[Optional[float]] = []
    for a, b, c, d in zip(m14, m28, m57, m114):
        out.append(None if None in (a, b, c, d) else (a + b + c + d) / 4.0)
    return out


def _huangzhu(closes, highs, lows, vol_ratio=1.0) -> List[float]:
    _, _, j = kdj_lines(closes, highs, lows)
    r = _wilder_rsi(closes)
    out: List[float] = []
    for i in range(len(closes)):
        dj = (j[i] - j[i - 1]) if i > 0 else 0.0
        dr = (r[i] - r[i - 1]) if i > 0 else 0.0
        out.append((dj + dr) / 2.0 * min(max(vol_ratio, 0.5), 2.0))
    return out


def vwap_series(candles: List[Candle]) -> List[float]:
    out: List[float] = []
    cum_pv = 0.0
    cum_v = 0.0
    for c in candles:
        cum_pv += c.close * c.volume
        cum_v += c.volume
        out.append(cum_pv / cum_v if cum_v > 0 else c.close)
    return out
