# -*- coding: utf-8 -*-
"""signals/pullback.py · PullbackSignal（回踩不破三段与 v3 企稳确认）。"""
from __future__ import annotations

from typing import List

from .indicators import Candle, Signal, SignalResult, macd_lines, vwap_series


class PullbackSignal(Signal):
    """PULLBACK · 回踩不破（§11.4 三段确认）：先有突破锚点，随后回踩进伏击区且不破下沿。"""
    name = "PULLBACK"
    params = {
        "anchor_lookback": 20, "zone_low": None, "zone_high": None, "pullback_tolerance": 0.01, "max_touch_bars": 10,
        "close_below_fail": True, "anchor": "structure", "break_allowance": 0.0, "recover_bars": 3, "stabilize_bars": 4,
        "touch_count_min": 1, "volume_decay_check": False, "macd_div_confirm": False, "anchor_price": None,
        "confirm_bars": 2, "anchor_max_age_bars": 60,
    }
    TOUCH_TOL, FOOT_VOL_WINDOW = 0.003, 3

    def _judge(self, bars: List[Candle]) -> SignalResult:
        lb = int(self.params["anchor_lookback"])
        if len(bars) < lb + 3:
            return SignalResult(False, {"reason": "K线不足"})
        anchor_idx = next((i for i in range(len(bars) - 1, lb - 1, -1) if bars[i].close > max(b.high for b in bars[i - lb:i])), None)
        if anchor_idx is None:
            return SignalResult(False, {"reason": "回看窗口内无突破锚点（三段确认缺第一段）"})
        max_age, age = int(self.params.get("anchor_max_age_bars") or 0), len(bars) - 1 - anchor_idx
        if max_age > 0 and age > max_age:
            return SignalResult(False, {"reason": f"结构锚过旧（锚 {bars[anchor_idx].ts} 距末根 {age} 根 > {max_age} 根，变盘后隔时锚不触发）",
                                        "anchor_ts": bars[anchor_idx].ts, "anchor_age_bars": age})
        zctx = self._resolve_zone(bars, anchor_idx)
        return self._judge_v3(bars, anchor_idx, zctx) if self._v3_enabled() else self._judge_legacy(bars, anchor_idx, zctx)

    def _v3_enabled(self) -> bool:
        p = self.params
        return (float(p.get("break_allowance", 0.0)) > 0 or int(p.get("touch_count_min", 1)) > 1
                or bool(p.get("volume_decay_check", False)) or bool(p.get("macd_div_confirm", False)))

    def _resolve_zone(self, bars: List[Candle], anchor_idx: int):
        p = self.params
        lb, tol, anchor_mode = int(p["anchor_lookback"]), float(p.get("pullback_tolerance", 0.01)), p.get("anchor", "structure")
        vwap_vals = vwap_series(bars) if anchor_mode == "vwap" else None
        struct = max(b.high for b in bars[anchor_idx - lb:anchor_idx])
        zl, zh = p.get("zone_low"), p.get("zone_high")
        if anchor_mode != "vwap" and (zl is None or zh is None):
            zl, zh = struct * (1 - tol), struct * (1 + tol)
        return anchor_mode, tol, vwap_vals, struct, zl, zh

    def _zone_at(self, idx, anchor_mode, vwap_vals, zl, zh, tol, struct, anchor_price):
        if anchor_mode == "vwap":
            v = vwap_vals[idx]
            return v * (1 - tol), v * (1 + tol), v
        return zl, zh, (anchor_price if anchor_price is not None else struct)

    def _judge_legacy(self, bars: List[Candle], anchor_idx: int, zctx) -> SignalResult:
        anchor_mode, tol, vwap_vals, struct, zone_low, zone_high = zctx
        max_touch, confirm_bars, last_idx = int(self.params["max_touch_bars"]), int(self.params.get("confirm_bars") or 0), len(bars) - 1
        for j in range(max(anchor_idx + 1, last_idx + 1 - max_touch), min(len(bars), anchor_idx + 1 + max_touch)):
            b = bars[j]
            zl, zh, _ = self._zone_at(j, anchor_mode, vwap_vals, zone_low, zone_high, tol, struct, None)
            touched, broke = zl <= b.low <= zh, (b.close < zl if self.params["close_below_fail"] else b.low < zl)
            if touched and not broke:
                if confirm_bars <= 0:
                    return self._legacy_hit(b, zl, zh, struct, bars[anchor_idx].ts, anchor_mode, confirm_bars, [])
                if j + confirm_bars > last_idx:
                    return SignalResult(False, {
                        "reason": f"{b.ts} 触及伏击区但确认数据不足（需触及后 {confirm_bars} 根收盘站稳下沿，现有 {last_idx - j} 根）",
                        "touch_ts": b.ts, "touch_low": round(b.low, 3), "zone": [round(zl, 3), round(zh, 3)],
                        "confirm_bars": confirm_bars, "confirm_have": last_idx - j, "pending_confirm": True,
                    })
                confirm = bars[j + 1:j + 1 + confirm_bars]
                if (broken := next((k for k, c in enumerate(confirm, start=j + 1) if c.close < zl), None)) is not None:
                    return SignalResult(False, {"reason": f"{bars[broken].ts} 触及后确认段收盘破下沿（{bars[broken].close:.3f} < {zl:.3f}，假突破，第二笔永不触发 §11.4）"})
                return self._legacy_hit(b, zl, zh, struct, bars[anchor_idx].ts, anchor_mode, confirm_bars, [(c.ts, c.close) for c in confirm])
            if broke:
                return SignalResult(False, {"reason": f"{b.ts} 已破伏击区下沿（假突破，第二笔永不触发 §11.4）"})
        return SignalResult(False, {"reason": "回踩窗口内未触伏击区或已破位"})

    def _legacy_hit(self, b, zl, zh, struct, anchor_ts, anchor_mode, confirm_bars, confirm_closes):
        conf_txt = f"，触及后 {confirm_bars} 根收盘站稳下沿（企稳确认 ✓）" if confirm_bars else "（触及即触发·显式豁免确认）"
        anchor_lbl = "分时均价线" if anchor_mode == "vwap" else "突破颈线"
        return SignalResult(True, {
            "signal": self.name, "ts": b.ts, "close": b.close, "zone": [round(zl, 3), round(zh, 3)],
            "touch_low": round(b.low, 3), "structure_anchor": round(struct, 3), "anchor_ts": anchor_ts,
            "anchor_mode": anchor_mode, "confirm_bars": confirm_bars, "confirm_closes": [(ts, round(c, 3)) for ts, c in confirm_closes],
            "reason": f"突破({anchor_ts} 收盘站上前高)后回踩 {b.low:.3f} 于 [{zl:.3f},{zh:.3f}] 不破（锚={anchor_lbl}）→ 三段确认{conf_txt}",
        })

    def _judge_v3(self, bars: List[Candle], anchor_idx: int, zctx) -> SignalResult:
        anchor_mode, tol, vwap_vals, struct, zone_low, zone_high = zctx
        p = self.params
        max_touch, anchor_price = int(p["max_touch_bars"]), p.get("anchor_price")
        allowance, recover_bars, stabilize_bars = float(p.get("break_allowance", 0.0)), int(p.get("recover_bars", 3)), int(p.get("stabilize_bars", 4))
        volume_decay, macd_div = bool(p.get("volume_decay_check", False)), bool(p.get("macd_div_confirm", False))
        eff_min = max(int(p.get("touch_count_min", 1)), 2 if (volume_decay or macd_div) else 1)
        dif, _, hist = macd_lines([b.close for b in bars]) if macd_div else (None, None, None)

        touches, i = [], max(anchor_idx + 1, len(bars) - max_touch)
        while i < len(bars) and len(touches) < eff_min:
            foot, fail = self._scan_one_foot(bars, i, max_touch, anchor_mode, vwap_vals, zone_low, zone_high,
                                             tol, struct, anchor_price, allowance, recover_bars, stabilize_bars)
            if foot is None:
                return SignalResult(False, {"reason": f"回踩确认 {len(touches)}/{eff_min} 次，{fail or '窗口内无有效回踩'}"})
            touches.append(foot)
            if len(touches) >= 2:
                f1, f2 = touches[-2], touches[-1]
                if f2["low"] < f1["low"]:
                    return SignalResult(False, {"reason": f"二脚({f2['ts']} 低点 {f2['low']:.3f})破一脚({f1['ts']} 低点 {f1['low']:.3f})，支撑证伪",
                                                "first_low": round(f1["low"], 3), "second_low": round(f2["low"], 3)})
                if volume_decay and not (f2["vol"] < f1["vol"]):
                    return SignalResult(False, {"reason": f"第二脚回踩段量 {f2['vol']:.0f} ≥ 第一脚 {f1['vol']:.0f}，抛压未递减",
                                                "first_vol": round(f1["vol"], 1), "second_vol": round(f2["vol"], 1)})
                if macd_div and not (dif[f2["idx"]] > dif[f1["idx"]] or (hist[f2["idx"]] > hist[f1["idx"]] and hist[f1["idx"]] < 0)):
                    return SignalResult(False, {"reason": "二次回踩 MACD 底背离未确认（DIF/绿柱未抬高）",
                                                "first_dif": round(dif[f1["idx"]], 4), "second_dif": round(dif[f2["idx"]], 4)})
            i = foot["confirm_end"] + 1

        last = bars[touches[-1]["confirm_end"]]
        zone_info = [round(zone_low, 3), round(zone_high, 3)] if anchor_mode != "vwap" else {"vwap_dynamic": True}
        return SignalResult(True, {
            "signal": self.name, "ts": last.ts, "close": last.close, "zone": zone_info, "structure_anchor": round(struct, 3),
            "anchor_ts": bars[anchor_idx].ts, "anchor_mode": anchor_mode, "v3": True, "touch_count": len(touches), "touch_count_min": eff_min,
            "touches": [{"ts": t["ts"], "low": round(t["low"], 3), "close": round(t["close"], 3), "vol": round(t["vol"], 1)} for t in touches],
            "break_allowance": allowance, "recover_bars": recover_bars, "stabilize_bars": stabilize_bars,
            "volume_decay_check": volume_decay, "macd_div_confirm": macd_div,
            "reason": f"回踩×{len(touches)} 企稳确认（{'W底' if eff_min >= 2 else '单脚'}"
                      f"{'，量能递减✓' if volume_decay else ''}{'，MACD底背离✓' if macd_div else ''}）→ 触发",
        })

    def _scan_one_foot(self, bars, start, max_touch, anchor_mode, vwap_vals, zone_low, zone_high,
                       tol, struct, anchor_price, allowance, recover_bars, stabilize_bars):
        for j in range(start, min(len(bars), start + max_touch)):
            b = bars[j]
            zl, zh, anchor = self._zone_at(j, anchor_mode, vwap_vals, zone_low, zone_high, tol, struct, anchor_price)
            if b.low > zh:
                continue
            touch_ok, close_ok = b.low >= zl * (1 - self.TOUCH_TOL), b.close >= anchor * (1 - allowance)
            if not (touch_ok or close_ok) or (b.close < zl and not close_ok):
                return None, f"{b.ts} 收盘深破锚区（{b.close:.3f} < 容忍线 {anchor * (1 - allowance):.3f}，假突破 §11.4）"
            if b.close < zl:
                base_idx = next((k for k in range(j + 1, min(len(bars), j + 1 + recover_bars))
                                 if bars[k].close >= (vwap_vals[k] * (1 - tol) if anchor_mode == "vwap" else zl)), None)
                if base_idx is None:
                    return None, f"{b.ts} 浅破后 {recover_bars} 根内未收回锚区上方（支撑未修复）"
                err_msg = f"{b.ts} 收回后 {stabilize_bars} 根内未企稳（创新低）"
            else:
                base_idx, err_msg = j, f"{b.ts} 触及未破但 {stabilize_bars} 根内未企稳（创新低）"
            if len(bars) < base_idx + 1 + stabilize_bars or not all(
                x.low >= bars[base_idx].low for x in bars[base_idx + 1:base_idx + 1 + stabilize_bars]
            ):
                return None, err_msg
            seg = bars[max(0, j - self.FOOT_VOL_WINDOW + 1):j + 1]
            return {"idx": j, "ts": b.ts, "low": b.low, "close": b.close,
                    "vol": sum(x.volume for x in seg) / len(seg), "confirm_end": base_idx + stabilize_bars}, None
        return None, "窗口内未触及伏击区"
