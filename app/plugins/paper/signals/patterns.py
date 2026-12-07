# -*- coding: utf-8 -*-
"""signals/patterns.py · Breakout / VwapReclaim / HookTurn / MacdDivergence / WeakToStrong 信号。"""
from __future__ import annotations

from typing import Any, List

try:
    from .indicators import Candle, Signal, SignalResult, macd_lines, vwap_series
    from .macd import macd_resonance_check
except ImportError:  # pragma: no cover
    from signals.indicators import Candle, Signal, SignalResult, macd_lines, vwap_series
    from signals.macd import macd_resonance_check


class BreakoutSignal(Signal):
    """BREAKOUT · 放量突破。"""

    name = "BREAKOUT"
    params = {"lookback": 20, "volume_ratio": 1.5, "strict_close": True}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        lb = int(self.params["lookback"])
        ratio = float(self.params["volume_ratio"])
        strict = bool(self.params["strict_close"])
        if len(bars) < lb + 2:
            return SignalResult(False, {"reason": f"K线不足（需 ≥{lb + 2}）"})
        last = bars[-1]
        window = bars[-lb - 1:-1]
        ref_high = max(b.high for b in window)
        avg_vol = sum(b.volume for b in window) / len(window)
        vol_ratio = (last.volume / avg_vol) if avg_vol > 0 else 0.0
        broke = last.close > ref_high if strict else last.high >= ref_high
        if not broke:
            return SignalResult(False, {"ref_high": ref_high, "close": last.close,
                                        "vol_ratio": round(vol_ratio, 2), "reason": "未上穿前高"})
        if vol_ratio < ratio:
            return SignalResult(False, {"ref_high": ref_high, "close": last.close,
                                        "vol_ratio": round(vol_ratio, 2),
                                        "reason": f"量能不足（{vol_ratio:.2f} < {ratio}）"})
        return SignalResult(True, {
            "signal": self.name, "ts": last.ts, "close": last.close,
            "ref_high": round(ref_high, 3), "break_pct": round((last.close / ref_high - 1) * 100, 3),
            "vol_ratio": round(vol_ratio, 2), "volume": last.volume,
            "reason": f"放量突破前{lb}根高点 {ref_high:.3f}（量比 {vol_ratio:.2f}）",
        })


class VwapReclaimSignal(Signal):
    """VWAP_RECLAIM · 收复均价线（含 A1 量价质量门与 A2 MACD 共振增强终闸）。"""

    name = "VWAP_RECLAIM"
    params = {
        "hold_bars": 3, "volume_ratio": 1.5, "lookback": 240,
        "low_higher_count": 2, "require_open_reclaim": True,
        "min_cross_count": 2, "early_penalty": True,
        "macd_resonance": True, "macd_bars_15m": None,
        "macd_min_bars": 40, "macd_min_bars_15m": 35, "macd_zero_band_pct": 0.3,
    }

    def _judge(self, bars: List[Candle]) -> SignalResult:
        hold = int(self.params["hold_bars"])
        ratio = float(self.params["volume_ratio"])
        lb = int(self.params["lookback"])
        low_higher = int(self.params.get("low_higher_count", 2))
        min_cross = int(self.params.get("min_cross_count", 2))
        need_open = bool(self.params.get("require_open_reclaim", True))
        early = bool(self.params.get("early_penalty", True))
        seg = bars[-lb:]
        vwap = vwap_series(seg)
        if len(seg) < 2:
            return SignalResult(False, {"reason": "K线不足"})
        crosses = sum(
            1 for i in range(1, len(seg))
            if seg[i - 1].close <= vwap[i - 1] and seg[i].close > vwap[i]
        )
        avg_vol = sum(b.volume for b in seg[:-1]) / max(len(seg) - 1, 1)
        last = seg[-1]
        above = all(seg[-(k + 1)].close > vwap[-(k + 1)] for k in range(min(hold, len(seg))))
        vol_ratio = (last.volume / avg_vol) if avg_vol > 0 else 0.0
        if not above:
            return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                        "cross_count": crosses, "reason": "未站上均价线"})
        if crosses < min_cross:
            return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                        "cross_count": crosses, "min_cross_count": min_cross,
                                        "reason": f"上穿{crosses}次 < {min_cross}次（首穿不买）"})
        eff_ratio = ratio
        if early:
            try:
                hh, mm = last.ts.split(" ")[1].split(":")[:2]
                if int(hh) * 60 + int(mm) < 10 * 60:
                    eff_ratio = ratio * 1.5
            except (IndexError, ValueError):
                pass
        if ratio > 1 and vol_ratio < eff_ratio:
            return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                        "vol_ratio": round(vol_ratio, 2),
                                        "need_ratio": round(eff_ratio, 2), "reason": "上穿无量"})
        open_reclaim_ok = True
        if need_open:
            today = last.ts[:10]
            day_bars = [b for b in seg if b.ts[:10] == today]
            if day_bars:
                day_open = day_bars[0].open
                open_reclaim_ok = last.close > day_open
                if not open_reclaim_ok:
                    return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                                "day_open": day_open,
                                                "reason": f"未收复开盘价 {day_open:.3f}"})
            else:
                open_reclaim_ok = None
        low_higher_ok = True
        low_seq: List[float] = []
        if low_higher > 0:
            for i in range(2, len(seg)):
                if seg[i - 1].close > vwap[i - 1] and seg[i].close > vwap[i] \
                        and seg[i].close <= seg[i - 1].close:
                    low_seq.append(seg[i].close)
            if len(low_seq) < low_higher:
                return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                            "low_seq": [round(x, 3) for x in low_seq],
                                            "reason": f"站上后回落低点 {len(low_seq)} 个 < {low_higher} 个"})
            last_n = low_seq[-low_higher:]
            if not all(last_n[k] > last_n[k - 1] for k in range(1, len(last_n))):
                return SignalResult(False, {"vwap": round(vwap[-1], 3), "close": last.close,
                                            "low_seq": [round(x, 3) for x in last_n],
                                            "reason": "回落低点未依次抬高（假收复）"})
            low_higher_ok = True
        macd_meta: Any = None
        macd_strong = macd_div_bonus = macd_degraded = False
        macd_reason = ""
        if bool(self.params.get("macd_resonance", True)):
            chk = macd_resonance_check(
                bars, bars_15m=self.params.get("macd_bars_15m"),
                min_bars_1m=int(self.params.get("macd_min_bars", 40)),
                min_bars_15m=int(self.params.get("macd_min_bars_15m", 35)),
                zero_band_pct=float(self.params.get("macd_zero_band_pct", 0.3)),
            )
            macd_meta = chk["meta"]
            macd_strong = bool(chk["macd_strong"])
            macd_div_bonus = bool(chk["macd_div_bonus"])
            macd_degraded = bool(chk["degraded"])
            if chk["veto"]:
                return SignalResult(False, {
                    "signal": self.name, "ts": last.ts, "close": last.close,
                    "vwap": round(vwap[-1], 3), "cross_count": crosses,
                    "vol_ratio": round(vol_ratio, 2),
                    "macd": chk["meta"], "macd_veto": True, "reason": chk["reason"],
                })
            tags = []
            if macd_strong:
                tags.append("0轴上金叉✓")
            if macd_div_bonus:
                tags.append("底背离✓")
            if macd_degraded:
                tags.append("数据不足放行")
            if tags:
                macd_reason = "，MACD：" + "+".join(tags)
        return SignalResult(True, {
            "signal": self.name, "ts": last.ts, "close": last.close,
            "vwap": round(vwap[-1], 3), "cross_count": crosses,
            "vol_ratio": round(vol_ratio, 2), "need_ratio": round(eff_ratio, 2),
            "hold_bars": hold, "open_reclaim_ok": open_reclaim_ok,
            "second_cross": crosses >= 2,
            "low_higher_ok": low_higher_ok, "low_seq": [round(x, 3) for x in low_seq[-3:]],
            "macd": macd_meta, "macd_strong": macd_strong,
            "macd_div_bonus": macd_div_bonus, "macd_degraded": macd_degraded,
            "reason": f"收复均价线 {vwap[-1]:.3f}（上穿{crosses}次，量比 {vol_ratio:.2f}"
                      + (", 低点抬高✓" if low_higher_ok and low_higher > 0 else "")
                      + (", 收复开盘价✓" if open_reclaim_ok else "") + macd_reason + "）",
        })


class HookTurnSignal(Signal):
    """HOOK_TURN · 急速勾头：急跌后 V 型勾头 + 分时量配合。"""

    name = "HOOK_TURN"
    params = {"drop_lookback": 5, "drop_threshold_pct": 2.0, "recover_bars": 3,
              "recover_ratio": 0.5, "vol_ratio": 1.2, "low_lookback": 30}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        dl = int(self.params["drop_lookback"])
        thr = float(self.params["drop_threshold_pct"]) / 100.0
        rb = int(self.params["recover_bars"])
        rec = float(self.params["recover_ratio"])
        vr = float(self.params["vol_ratio"])
        seg = bars[-int(self.params["low_lookback"]):]
        if len(seg) < dl + rb + 2:
            return SignalResult(False, {"reason": "K线不足"})
        low_idx = min(range(len(seg) - 1), key=lambda i: seg[i].low)
        low_b = seg[low_idx]
        drop_start = max(0, low_idx - dl)
        hi_before = max(b.high for b in seg[drop_start:low_idx + 1])
        if hi_before <= 0:
            return SignalResult(False, {"reason": "价格异常（前高非正）"})
        drop_pct = (hi_before - low_b.low) / hi_before
        if drop_pct < thr:
            return SignalResult(False, {"drop_pct": round(drop_pct * 100, 3),
                                        "reason": f"跌幅 {drop_pct * 100:.2f}% < {thr * 100:.1f}%（非急跌）"})
        rise = seg[low_idx + 1:]
        if len(rise) < rb:
            return SignalResult(False, {"reason": "回升段不足"})
        if not all(rise[k].close > rise[k - 1].close for k in range(1, len(rise))):
            return SignalResult(False, {"reason": "回升非连续（V 型不成立）"})
        target = low_b.low * (1 + drop_pct * rec)
        if rise[-1].close < target:
            return SignalResult(False, {"close": rise[-1].close, "target": round(target, 3),
                                        "reason": f"未收复跌幅比例（close {rise[-1].close:.3f} < {target:.3f}）"})
        down_avg = sum(b.volume for b in seg[drop_start:low_idx + 1]) / max(low_idx - drop_start + 1, 1)
        up_avg = sum(b.volume for b in rise[:rb]) / min(len(rise), rb)
        if down_avg > 0 and up_avg < down_avg * vr:
            return SignalResult(False, {"up_vol": round(up_avg, 1), "down_vol": round(down_avg, 1),
                                        "vol_ratio": round(up_avg / down_avg, 2) if down_avg else None,
                                        "reason": f"回升量能不足（{up_avg / down_avg:.2f} < {vr}）"})
        return SignalResult(True, {
            "signal": self.name, "ts": rise[-1].ts, "close": rise[-1].close,
            "low_ts": low_b.ts, "low": round(low_b.low, 3), "drop_pct": round(drop_pct * 100, 3),
            "recover_pct": round((rise[-1].close / low_b.low - 1) * 100, 3),
            "up_vol": round(up_avg, 1), "down_vol": round(down_avg, 1),
            "vol_ratio": round(up_avg / down_avg, 2) if down_avg else None,
            "reason": f"急跌 {drop_pct * 100:.2f}% 后 V 型勾头（收复 {(rise[-1].close / low_b.low - 1) * 100:.2f}%），"
                      f"回升量 {up_avg:.0f} ≥ 下跌均量 {down_avg:.0f} × {vr}",
        })


class MacdDivergenceSignal(Signal):
    """MACD_DIVERGENCE · 底背离待机。"""

    name = "MACD_DIVERGENCE"
    params = {"fast": 12, "slow": 26, "signal": 9, "min_divergences": 2, "lookback": 240}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        seg = bars[-int(self.params["lookback"]):]
        if len(seg) < 40:
            return SignalResult(False, {"reason": "K线不足（底背离至少需 40 根）"})
        dif, _, _ = macd_lines([b.close for b in seg], int(self.params["fast"]),
                               int(self.params["slow"]), int(self.params["signal"]))
        lows_idx = [i for i in range(2, len(seg) - 1)
                    if seg[i].close <= seg[i - 1].close and seg[i].close <= seg[i + 1].close]
        lows_idx = [i for i in lows_idx if seg[i].close <= min(seg[i - 2:i + 3], key=lambda b: b.close).close + 1e-9]
        events = []
        for a, b in zip(lows_idx, lows_idx[1:]):
            if seg[b].close < seg[a].close and dif[b] > dif[a]:
                events.append({"low_idx": b, "price": round(seg[b].close, 3),
                               "prev_low_price": round(seg[a].close, 3),
                               "dif": round(dif[b], 4), "prev_dif": round(dif[a], 4)})
        last_low = seg[lows_idx[-1]] if lows_idx else None
        if len(events) >= int(self.params["min_divergences"]):
            return SignalResult(True, {
                "signal": self.name, "ts": seg[-1].ts, "close": seg[-1].close,
                "divergences": events, "count": len(events), "standby": True,
                "reason": f"底背离×{len(events)}（价格新低 + DIF 不创新低）→ 待机 STANDBY，需金叉/放量反包确认",
            })
        return SignalResult(False, {
            "divergences": events, "count": len(events),
            "last_low": round(last_low.close, 3) if last_low else None,
            "reason": f"底背离 {len(events)} 次 < {int(self.params['min_divergences'])} 次，未达待机标准",
        })


class WeakToStrongSignal(Signal):
    """WEAK_TO_STRONG · 弱转强（第五模式）。"""

    name = "WEAK_TO_STRONG"
    params = {"gap_min": 0.02, "gap_max": 0.05, "vol_ratio_min": 1.5,
              "confirm_bars": 3, "weak_prev": True, "prev_close": None,
              "prev_open": None, "prev_prev_close": None}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        prev_close = self.params.get("prev_close")
        gap_min, gap_max = float(self.params["gap_min"]), float(self.params["gap_max"])
        vol_min, confirm = float(self.params["vol_ratio_min"]), int(self.params["confirm_bars"])
        if prev_close is None or prev_close <= 0:
            return SignalResult(False, {"reason": "缺少有效 prev_close（上层须从日线传入昨收）"})
        if len(bars) < 1 + confirm:
            return SignalResult(False, {"reason": f"K线不足（需 ≥{1 + confirm} 根：首根 + {confirm} 根确认）"})
        first = bars[0]
        gap = first.open / prev_close - 1.0
        if gap < gap_min:
            return SignalResult(False, {"gap": round(gap * 100, 3),
                                        "reason": f"高开 {gap * 100:.2f}% < {gap_min * 100:.1f}%（竞价未超预期）"})
        if gap > gap_max:
            return SignalResult(False, {"gap": round(gap * 100, 3),
                                        "reason": f"高开 {gap * 100:.2f}% > {gap_max * 100:.1f}%（高开过度，非弱转强形态）"})
        tail = bars[1:]
        base_vol = sum(b.volume for b in tail) / len(tail)
        vol_ratio = (first.volume / base_vol) if base_vol > 0 else 0.0
        if vol_ratio < vol_min:
            return SignalResult(False, {"gap": round(gap * 100, 3), "vol_ratio": round(vol_ratio, 2),
                                        "reason": f"首根量比 {vol_ratio:.2f} < {vol_min}（未放量）"})
        vwap = vwap_series(bars)
        open0 = first.open
        for k in range(1, confirm + 1):
            b = bars[k]
            if b.close <= vwap[k]:
                return SignalResult(False, {"gap": round(gap * 100, 3), "vol_ratio": round(vol_ratio, 2),
                                            "k": k, "close": b.close, "vwap": round(vwap[k], 3),
                                            "reason": f"第{k + 1}根收盘 {b.close:.3f} 未站上均价线 {vwap[k]:.3f}"})
            if b.low < open0:
                return SignalResult(False, {"gap": round(gap * 100, 3), "vol_ratio": round(vol_ratio, 2),
                                            "k": k, "low": b.low, "open0": open0,
                                            "reason": f"第{k + 1}根盘中跌破开盘价（{b.low:.3f} < {open0:.3f}）"})
        weak_prev = bool(self.params.get("weak_prev", True))
        weak_check = "skipped"
        if weak_prev:
            weak_check = self._prev_weak(prev_close, self.params.get("prev_open"),
                                         self.params.get("prev_prev_close"))
            if weak_check == "not_weak":
                return SignalResult(False, {"reason": "昨日非弱势（前置不满足，非弱转强场景）"})
        last = bars[confirm]
        return SignalResult(True, {
            "signal": self.name, "ts": last.ts, "close": last.close,
            "gap": round(gap * 100, 3), "prev_close": prev_close, "open0": round(open0, 3),
            "vol_ratio": round(vol_ratio, 2), "base_vol": round(base_vol, 1),
            "vwap": round(vwap[confirm], 3), "confirm_bars": confirm,
            "weak_prev": weak_prev, "weak_check": weak_check,
            "reason": f"昨日弱势→高开 {gap * 100:.2f}%→首根量比 {vol_ratio:.2f}"
                      f"→{confirm} 根站上均价线不破开盘价 → 弱转强",
        })

    def _prev_weak(self, prev_close, prev_open, prev_prev_close):
        if prev_open is not None and prev_open > 0 and prev_close < prev_open:
            return "weak_ying"
        if prev_prev_close is not None and prev_prev_close > 0 and prev_close <= prev_prev_close:
            return "weak_die"
        if prev_open is not None or prev_prev_close is not None:
            return "not_weak"
        return "skipped"
