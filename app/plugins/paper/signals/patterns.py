# -*- coding: utf-8 -*-
"""Breakout / VwapReclaim / HookTurn / MacdDivergence / WeakToStrong 信号。"""
from __future__ import annotations

from typing import Any, List

from .indicators import Candle, Signal, SignalResult, vwap_series
from .macd import macd_resonance_check


def _fail(reason: str, **meta: Any) -> SignalResult:
    return SignalResult(False, {**meta, "reason": reason})


def _hit(name: str, bar: Candle, reason: str, **meta: Any) -> SignalResult:
    return SignalResult(True, {"signal": name, "ts": bar.ts, "close": bar.close, **meta, "reason": reason})


class BreakoutSignal(Signal):
    name = "BREAKOUT"
    params = {"lookback": 20, "volume_ratio": 1.5, "strict_close": True}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        lb, ratio, strict = int(self.params["lookback"]), float(self.params["volume_ratio"]), bool(self.params["strict_close"])
        if len(bars) < lb + 2:
            return _fail(f"K线不足（需 ≥{lb + 2}）")
        last, window = bars[-1], bars[-lb - 1:-1]
        ref_high, avg_vol = max(b.high for b in window), sum(b.volume for b in window) / len(window)
        vr = (last.volume / avg_vol) if avg_vol > 0 else 0.0
        if not (last.close > ref_high if strict else last.high >= ref_high):
            return _fail("未上穿前高", ref_high=ref_high, close=last.close, vol_ratio=round(vr, 2))
        if vr < ratio:
            return _fail(f"量能不足（{vr:.2f} < {ratio}）", ref_high=ref_high, close=last.close, vol_ratio=round(vr, 2))
        return _hit(self.name, last, f"放量突破前{lb}根高点 {ref_high:.3f}（量比 {vr:.2f}）",
                    ref_high=round(ref_high, 3), break_pct=round((last.close / ref_high - 1) * 100, 3), vol_ratio=round(vr, 2), volume=last.volume)


class VwapReclaimSignal(Signal):
    name = "VWAP_RECLAIM"
    params = {
        "hold_bars": 3, "volume_ratio": 1.5, "lookback": 240, "low_higher_count": 2,
        "require_open_reclaim": True, "min_cross_count": 2, "early_penalty": True,
        "macd_resonance": True, "macd_bars_15m": None, "macd_min_bars": 40, "macd_min_bars_15m": 35, "macd_zero_band_pct": 0.3,
    }

    def _judge(self, bars: List[Candle]) -> SignalResult:
        p = self.params
        hold, ratio, lb = int(p["hold_bars"]), float(p["volume_ratio"]), int(p["lookback"])
        low_higher, min_cross = int(p.get("low_higher_count", 2)), int(p.get("min_cross_count", 2))
        seg = bars[-lb:]
        if len(seg) < 2:
            return _fail("K线不足")
        vwap = vwap_series(seg)
        crosses = sum(1 for i in range(1, len(seg)) if seg[i - 1].close <= vwap[i - 1] and seg[i].close > vwap[i])
        avg_vol, last, vw = sum(b.volume for b in seg[:-1]) / max(len(seg) - 1, 1), seg[-1], round(vwap[-1], 3)
        vr = (last.volume / avg_vol) if avg_vol > 0 else 0.0
        if not all(seg[-(k + 1)].close > vwap[-(k + 1)] for k in range(min(hold, len(seg)))):
            return _fail("未站上均价线", vwap=vw, close=last.close, cross_count=crosses)
        if crosses < min_cross:
            return _fail(f"上穿{crosses}次 < {min_cross}次（首穿不买）", vwap=vw, close=last.close, cross_count=crosses, min_cross_count=min_cross)
        eff_ratio = ratio
        if bool(p.get("early_penalty", True)):
            try:
                hh, mm = last.ts.split(" ")[1].split(":")[:2]
                if int(hh) * 60 + int(mm) < 600:
                    eff_ratio = ratio * 1.5
            except (IndexError, ValueError):
                pass
        if ratio > 1 and vr < eff_ratio:
            return _fail("上穿无量", vwap=vw, close=last.close, vol_ratio=round(vr, 2), need_ratio=round(eff_ratio, 2))
        open_ok: Any = True
        if bool(p.get("require_open_reclaim", True)):
            day_bars = [b for b in seg if b.ts[:10] == last.ts[:10]]
            open_ok = (last.close > day_bars[0].open) if day_bars else None
            if open_ok is False:
                return _fail(f"未收复开盘价 {day_bars[0].open:.3f}", vwap=vw, close=last.close, day_open=day_bars[0].open)
        low_seq: List[float] = []
        if low_higher > 0:
            low_seq = [seg[i].close for i in range(2, len(seg))
                       if seg[i - 1].close > vwap[i - 1] and seg[i].close > vwap[i] and seg[i].close <= seg[i - 1].close]
            if len(low_seq) < low_higher:
                return _fail(f"站上后回落低点 {len(low_seq)} 个 < {low_higher} 个", vwap=vw, close=last.close, low_seq=[round(x, 3) for x in low_seq])
            last_n = low_seq[-low_higher:]
            if not all(last_n[k] > last_n[k - 1] for k in range(1, len(last_n))):
                return _fail("回落低点未依次抬高（假收复）", vwap=vw, close=last.close, low_seq=[round(x, 3) for x in last_n])
        m_meta, m_strong, m_div, m_deg, m_txt = None, False, False, False, ""
        if bool(p.get("macd_resonance", True)):
            chk = macd_resonance_check(bars, bars_15m=p.get("macd_bars_15m"), min_bars_1m=int(p.get("macd_min_bars", 40)),
                                       min_bars_15m=int(p.get("macd_min_bars_15m", 35)), zero_band_pct=float(p.get("macd_zero_band_pct", 0.3)))
            m_meta, m_strong, m_div, m_deg = chk["meta"], bool(chk["macd_strong"]), bool(chk["macd_div_bonus"]), bool(chk["degraded"])
            if chk["veto"]:
                return _fail(chk["reason"], signal=self.name, ts=last.ts, close=last.close, vwap=vw,
                             cross_count=crosses, vol_ratio=round(vr, 2), macd=m_meta, macd_veto=True)
            if tags := [t for ok, t in ((m_strong, "0轴上金叉✓"), (m_div, "底背离✓"), (m_deg, "数据不足放行")) if ok]:
                m_txt = "，MACD：" + "+".join(tags)
        return _hit(
            self.name, last,
            f"收复均价线 {vwap[-1]:.3f}（上穿{crosses}次，量比 {vr:.2f}"
            + (", 低点抬高✓" if low_higher > 0 else "") + (", 收复开盘价✓" if open_ok else "") + m_txt + "）",
            vwap=vw, cross_count=crosses, vol_ratio=round(vr, 2), need_ratio=round(eff_ratio, 2), hold_bars=hold,
            open_reclaim_ok=open_ok, second_cross=crosses >= 2, low_higher_ok=True, low_seq=[round(x, 3) for x in low_seq[-3:]],
            macd=m_meta, macd_strong=m_strong, macd_div_bonus=m_div, macd_degraded=m_deg,
        )


class HookTurnSignal(Signal):
    name = "HOOK_TURN"
    params = {"drop_lookback": 5, "drop_threshold_pct": 2.0, "recover_bars": 3, "recover_ratio": 0.5, "vol_ratio": 1.2, "low_lookback": 30}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        p = self.params
        dl, thr, rb, rec, vr = int(p["drop_lookback"]), float(p["drop_threshold_pct"]) / 100.0, int(p["recover_bars"]), float(p["recover_ratio"]), float(p["vol_ratio"])
        seg = bars[-int(p["low_lookback"]):]
        if len(seg) < dl + rb + 2:
            return _fail("K线不足")
        low_idx = min(range(len(seg) - 1), key=lambda i: seg[i].low)
        low_b, drop_start = seg[low_idx], max(0, low_idx - dl)
        if (hi_before := max(b.high for b in seg[drop_start:low_idx + 1])) <= 0:
            return _fail("价格异常（前高非正）")
        if (drop_pct := (hi_before - low_b.low) / hi_before) < thr:
            return _fail(f"跌幅 {drop_pct * 100:.2f}% < {thr * 100:.1f}%（非急跌）", drop_pct=round(drop_pct * 100, 3))
        rise = seg[low_idx + 1:]
        if len(rise) < rb:
            return _fail("回升段不足")
        if not all(rise[k].close > rise[k - 1].close for k in range(1, len(rise))):
            return _fail("回升非连续（V 型不成立）")
        if rise[-1].close < (target := low_b.low * (1 + drop_pct * rec)):
            return _fail(f"未收复跌幅比例（close {rise[-1].close:.3f} < {target:.3f}）", close=rise[-1].close, target=round(target, 3))
        down_avg = sum(b.volume for b in seg[drop_start:low_idx + 1]) / max(low_idx - drop_start + 1, 1)
        up_avg = sum(b.volume for b in rise[:rb]) / min(len(rise), rb)
        vr_act = round(up_avg / down_avg, 2) if down_avg else None
        if down_avg > 0 and up_avg < down_avg * vr:
            return _fail(f"回升量能不足（{up_avg / down_avg:.2f} < {vr}）", up_vol=round(up_avg, 1), down_vol=round(down_avg, 1), vol_ratio=vr_act)
        rec_pct = (rise[-1].close / low_b.low - 1) * 100
        return _hit(self.name, rise[-1],
                    f"急跌 {drop_pct * 100:.2f}% 后 V 型勾头（收复 {rec_pct:.2f}%），回升量 {up_avg:.0f} ≥ 下跌均量 {down_avg:.0f} × {vr}",
                    low_ts=low_b.ts, low=round(low_b.low, 3), drop_pct=round(drop_pct * 100, 3),
                    recover_pct=round(rec_pct, 3), up_vol=round(up_avg, 1), down_vol=round(down_avg, 1), vol_ratio=vr_act)


class WeakToStrongSignal(Signal):
    name = "WEAK_TO_STRONG"
    params = {"gap_min": 0.02, "gap_max": 0.05, "vol_ratio_min": 1.5, "confirm_bars": 3,
              "weak_prev": True, "prev_close": None, "prev_open": None, "prev_prev_close": None}

    def _judge(self, bars: List[Candle]) -> SignalResult:
        p = self.params
        prev_close = p.get("prev_close")
        gap_min, gap_max, vol_min, confirm = float(p["gap_min"]), float(p["gap_max"]), float(p["vol_ratio_min"]), int(p["confirm_bars"])
        if prev_close is None or prev_close <= 0:
            return _fail("缺少有效 prev_close（上层须从日线传入昨收）")
        if len(bars) < 1 + confirm:
            return _fail(f"K线不足（需 ≥{1 + confirm} 根：首根 + {confirm} 根确认）")
        first = bars[0]
        gap = first.open / prev_close - 1.0
        if gap < gap_min:
            return _fail(f"高开 {gap * 100:.2f}% < {gap_min * 100:.1f}%（竞价未超预期）", gap=round(gap * 100, 3))
        if gap > gap_max:
            return _fail(f"高开 {gap * 100:.2f}% > {gap_max * 100:.1f}%（高开过度，非弱转强形态）", gap=round(gap * 100, 3))
        base_vol = sum(b.volume for b in bars[1:]) / (len(bars) - 1)
        vr = (first.volume / base_vol) if base_vol > 0 else 0.0
        if vr < vol_min:
            return _fail(f"首根量比 {vr:.2f} < {vol_min}（未放量）", gap=round(gap * 100, 3), vol_ratio=round(vr, 2))
        vwap, open0 = vwap_series(bars), first.open
        for k in range(1, confirm + 1):
            b = bars[k]
            if b.close <= vwap[k]:
                return _fail(f"第{k + 1}根收盘 {b.close:.3f} 未站上均价线 {vwap[k]:.3f}", gap=round(gap * 100, 3), vol_ratio=round(vr, 2), k=k, close=b.close, vwap=round(vwap[k], 3))
            if b.low < open0:
                return _fail(f"第{k + 1}根盘中跌破开盘价（{b.low:.3f} < {open0:.3f}）", gap=round(gap * 100, 3), vol_ratio=round(vr, 2), k=k, low=b.low, open0=open0)
        weak_prev = bool(p.get("weak_prev", True))
        weak_check = self._prev_weak(prev_close, p.get("prev_open"), p.get("prev_prev_close")) if weak_prev else "skipped"
        if weak_prev and weak_check == "not_weak":
            return _fail("昨日非弱势（前置不满足，非弱转强场景）")
        return _hit(self.name, bars[confirm],
                    f"昨日弱势→高开 {gap * 100:.2f}%→首根量比 {vr:.2f}→{confirm} 根站上均价线不破开盘价 → 弱转强",
                    gap=round(gap * 100, 3), prev_close=prev_close, open0=round(open0, 3), vol_ratio=round(vr, 2),
                    base_vol=round(base_vol, 1), vwap=round(vwap[confirm], 3), confirm_bars=confirm, weak_prev=weak_prev, weak_check=weak_check)

    def _prev_weak(self, prev_close, prev_open, prev_prev_close):
        if prev_open is not None and prev_open > 0 and prev_close < prev_open:
            return "weak_ying"
        if prev_prev_close is not None and prev_prev_close > 0 and prev_close <= prev_prev_close:
            return "weak_die"
        return "not_weak" if (prev_open is not None or prev_prev_close is not None) else "skipped"
