# -*- coding: utf-8 -*-
"""MACD 共振增强层（工单 A2：1m 触发级水下禁区 + 15m 动能背景 + 底背离加分，参数锁定 12/26/9）。"""
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from .indicators import ema as _ema, macd_lines
except ImportError:  # pragma: no cover
    from signals.indicators import ema as _ema, macd_lines  # type: ignore[no-redef]

MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
MIN_BARS_1M = 40
MIN_BARS_15M = 35
STRONG_RECENT_BARS = 60
DIV_WINDOW = 60
DIV_PRICE_TOL = 0.002


def macd_from_closes(closes: List[float]) -> Tuple[List[float], List[float], List[float]]:
    return macd_lines(closes, MACD_FAST, MACD_SLOW, MACD_SIGNAL)


def macd_from_bars(bars: Sequence[Any]) -> Dict[str, List[float]]:
    dif, dea, hist = macd_from_closes([float(b.close) for b in bars])
    return {"dif": dif, "dea": dea, "hist": hist}


@dataclass
class ResampledBar:
    ts: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float = 0.0


def resample_15m(bars: Sequence[Any]) -> List[ResampledBar]:
    buckets: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for b in bars:
        ts = str(b.ts)
        try:
            hh, mm = int(ts[11:13]), int(ts[14:16])
        except (ValueError, IndexError):
            continue
        key = f"{ts[:10]} {hh:02d}:{(mm // 15) * 15:02d}"
        vol, amt = float(getattr(b, "volume", 0.0) or 0.0), float(getattr(b, "amount", 0.0) or 0.0)
        agg = buckets.get(key)
        if agg is None:
            buckets[key] = {"ts": ts, "open": float(b.open), "high": float(b.high),
                            "low": float(b.low), "close": float(b.close), "volume": vol, "amount": amt}
            order.append(key)
        else:
            agg["high"], agg["low"], agg["close"], agg["ts"] = max(agg["high"], float(b.high)), min(agg["low"], float(b.low)), float(b.close), ts
            agg["volume"] += vol
            agg["amount"] += amt
    return [ResampledBar(**buckets[k]) for k in order]


def _cross_events(dif: List[float], dea: List[float]) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for i in range(1, len(dif)):
        prev, cur = dif[i - 1] - dea[i - 1], dif[i] - dea[i]
        if prev <= 0 < cur:
            events.append({"idx": i, "kind": "golden", "dif": dif[i]})
        elif prev >= 0 > cur:
            events.append({"idx": i, "kind": "dead", "dif": dif[i]})
    return events


def trigger_verdict(bars: Sequence[Any], min_bars: int = MIN_BARS_1M,
                    zero_band_pct: float = 0.3, strong_recent_bars: int = STRONG_RECENT_BARS,
                    macd: Optional[Tuple[List[float], List[float], List[float]]] = None) -> Dict[str, Any]:
    n = len(bars)
    if n < max(int(min_bars), 2):
        return {"veto": False, "degraded": True, "reason": None, "strong": False,
                "meta": {"level": "1m", "n_bars": n, "min_bars": int(min_bars), "reason": "MACD 数据不足"}}
    dif, dea, hist = macd if macd is not None else macd_from_closes([float(b.close) for b in bars])
    dif_now, dea_now, hist_now = dif[-1], dea[-1], hist[-1]
    underwater = dif_now < 0 and dea_now < 0
    veto, reason = False, None
    if underwater:
        veto = True
        reason = ("A2-3 死叉水下（DIF<0 且 DEA<0 且 DIF<DEA），动能仍空头 → 禁买（主人 2026-09-05 拍板）"
                  if dif_now < dea_now else
                  "A2-2 0 轴下金叉只算反弹（DIF<0 且 DEA<0），刚下杀完不追 → 禁买（主人 2026-09-05 拍板）")
    events = _cross_events(dif, dea)
    last = events[-1] if events else None
    band = abs(float(bars[-1].close)) * float(zero_band_pct) / 100.0
    strong = bool((not veto) and last and last["kind"] == "golden"
                  and last["dif"] >= -band and (n - 1 - last["idx"]) <= int(strong_recent_bars))
    meta = {
        "level": "1m", "n_bars": n, "min_bars": int(min_bars),
        "dif": round(dif_now, 4), "dea": round(dea_now, 4), "hist": round(hist_now, 4),
        "underwater": underwater, "zero_band": round(band, 4),
        "last_cross": ({"kind": last["kind"], "ts": bars[last["idx"]].ts,
                        "dif": round(last["dif"], 4), "bars_ago": n - 1 - last["idx"]} if last else None),
    }
    return {"veto": veto, "degraded": False, "reason": reason, "strong": strong, "meta": meta}


def divergence_bonus(bars: Sequence[Any], dif: Optional[List[float]],
                     window: int = DIV_WINDOW, price_tol: float = DIV_PRICE_TOL) -> Dict[str, Any]:
    n = len(bars)
    meta: Dict[str, Any] = {"window": int(window), "price_tol": float(price_tol), "lows": []}
    if dif is None or len(dif) < n or n < 5:
        meta["reason"] = "MACD 数据不足，无法判底背离"
        return {"bonus": False, "meta": meta}
    start = max(1, n - int(window))
    lows_idx = [i for i in range(start, n - 1)
                if float(bars[i].low) <= float(bars[i - 1].low) and float(bars[i].low) <= float(bars[i + 1].low)]
    merged: List[int] = []
    for i in lows_idx:
        if merged and i - merged[-1] <= 1:
            if float(bars[i].low) < float(bars[merged[-1]].low):
                merged[-1] = i
        else:
            merged.append(i)
    meta["lows"] = [{"ts": bars[i].ts, "low": round(float(bars[i].low), 3), "dif": round(dif[i], 4)} for i in merged[-2:]]
    if len(merged) < 2:
        meta["reason"] = f"回踩低点 {len(merged)} 个 < 2，无法比较"
        return {"bonus": False, "meta": meta}
    i1, i2 = merged[-2], merged[-1]
    price_hold = float(bars[i2].low) >= float(bars[i1].low) * (1 - float(price_tol))
    dif_higher = dif[i2] > dif[i1]
    meta.update(price_hold=price_hold, dif_higher=dif_higher,
                prev_low=round(float(bars[i1].low), 3), last_low=round(float(bars[i2].low), 3),
                prev_dif=round(dif[i1], 4), last_dif=round(dif[i2], 4))
    bonus = bool(price_hold and dif_higher)
    if not bonus:
        meta["reason"] = "回踩破前低，底背离不成立" if not price_hold else "DIF 创新低，底背离不成立"
    return {"bonus": bonus, "meta": meta}


def background_15m(bars_15m: Sequence[Any], min_bars: int = MIN_BARS_15M) -> Dict[str, Any]:
    n = len(bars_15m)
    meta: Dict[str, Any] = {"level": "15m", "n_bars": n, "min_bars": int(min_bars)}
    if n < max(int(min_bars), 2):
        meta["reason"] = "15m MACD 数据不足"
        return {"veto": False, "degraded": True, "reason": None, "meta": meta}
    dif, dea, _ = macd_from_closes([float(b.close) for b in bars_15m])
    dif_now, dea_now = dif[-1], dea[-1]
    dead_underwater = dif_now < dea_now and dif_now < 0 and dea_now < 0
    meta.update(dif=round(dif_now, 4), dea=round(dea_now, 4), dead_underwater=dead_underwater)
    if dead_underwater:
        return {"veto": True, "degraded": False,
                "reason": "A2-5 15m 动能背景空头（死叉水下：DIF<0 且 DEA<0 且 DIF<DEA）→ 当日不做（主人 2026-09-05 拍板）",
                "meta": meta}
    return {"veto": False, "degraded": False, "reason": None, "meta": meta}


def macd_resonance_check(bars: Sequence[Any], bars_15m: Optional[Sequence[Any]] = None,
                         min_bars_1m: int = MIN_BARS_1M, min_bars_15m: int = MIN_BARS_15M,
                         zero_band_pct: float = 0.3) -> Dict[str, Any]:
    notes: List[str] = []
    n = len(bars)
    macd = macd_from_closes([float(b.close) for b in bars]) if n >= max(int(min_bars_1m), 2) else None
    tv = trigger_verdict(bars, min_bars=min_bars_1m, zero_band_pct=zero_band_pct, macd=macd)
    if tv["degraded"]:
        notes.append(f"MACD 数据不足（1m {n} < {int(min_bars_1m)} 根，放行）")
    src_bars, source = (list(bars_15m), "injected") if bars_15m else (resample_15m(bars), "synthesized_1m")
    bg = background_15m(src_bars, min_bars=min_bars_15m)
    if bg["degraded"]:
        notes.append(f"15m MACD 数据不足（{len(src_bars)} < {int(min_bars_15m)} 桶，放行）")
    dv = divergence_bonus(bars, macd[0] if macd else None)
    return {
        "veto": bool(tv["veto"] or bg["veto"]), "reason": tv["reason"] or bg["reason"],
        "degraded": bool(tv["degraded"] or bg["degraded"]),
        "macd_strong": bool(tv.get("strong")), "macd_div_bonus": bool(dv["bonus"]),
        "meta": {"trigger": tv["meta"], "background": {**bg["meta"], "source": source},
                 "divergence": dv["meta"], "notes": notes},
    }
