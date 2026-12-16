# -*- coding: utf-8 -*-
"""daxiao 口径库：四分支纯函数公式，无 IO、不做缺失补值。"""
from __future__ import annotations

import bisect
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

ZONES = ((25.0, "钻石底区", "买入·重仓播种"), (45.0, "婴儿底区", "买入·分批接筹"), (65.0, "合理区", "观望·持有不追"))
_ONE_LINERS = ((25.0, "便宜了就分批买好货"), (45.0, "恐慌中收集筹码"), (65.0, "持有优质资产等兑现"))
_GRADES = ((80.0, "极品好股", "重点关注/逢低布局"), (65.0, "优质好股", "持有/逢跌收集"), (50.0, "一般好股", "中性观察"), (35.0, "谨慎观察", "谨慎/减仓"))
EMO_MAP = {"极度恐惧": 10.0, "偏冷": 30.0, "中性": 50.0, "偏热": 70.0, "极度贪婪": 90.0}
CAP_MAP = {"增持": 10.0, "持平": 50.0, "减持": 90.0, "入场": 10.0, "不动": 50.0, "退出": 90.0}
EMO_OPTIONS, CAP_OPTIONS, FLOW_OPTIONS = ("极度恐惧", "偏冷", "中性", "偏热", "极度贪婪"), ("增持", "持平", "减持"), ("入场", "不动", "退出")

def clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float: return lo if x < lo else (hi if x > hi else x)
def _hinge(x: float, knots: Sequence[float], coefs: Sequence[float]) -> float: return sum(c * max(0.0, x - k) for c, k in zip(coefs, knots))
def zone_of(temp: Optional[float]) -> Tuple[Optional[str], Optional[str]]: return (None, None) if temp is None else next(((z, a) for u, z, a in ZONES if temp <= u), ("地球顶区", "卖出·摘熟苹果止盈"))
def one_liner(temp: Optional[float]) -> Optional[str]: return None if temp is None else next((t for u, t in _ONE_LINERS if temp <= u), "高估了，成熟果实该摘了")

def temp_of(pe_pct: Optional[float], emo: Optional[float], cap: Optional[float]) -> Optional[float]:
    if pe_pct is None or emo is None or cap is None:
        return None
    if not (math.isfinite(pe_pct) and math.isfinite(emo) and math.isfinite(cap)):
        return None
    raw = 0.5 * pe_pct + 0.3 * emo + 0.2 * cap
    if not math.isfinite(raw):
        return None
    return int(raw * 10 + 0.5) / 10.0 if raw >= 0 else -int(-raw * 10 + 0.5) / 10.0

def entry_signals_from_pct(pct: Optional[float]) -> Tuple[str, str, str, str]:
    if pct is None:
        return "持平", "不动", "不动", "中性"
    cap = "增持" if pct <= 45 else ("持平" if pct <= 65 else "减持")
    flow = "入场" if pct <= 45 else "不动"
    emo = "极度恐惧" if pct <= 25 else ("偏冷" if pct <= 45 else ("中性" if pct <= 65 else "偏热"))
    return cap, flow, flow, emo

# 评分卡（分支四，v2.0）
SCORE_DIMS = (
    ("valuation", "估值历史分位", 0.28), ("roe", "ROE水平与稳定性", 0.15), ("profit", "盈利能力", 0.12),
    ("margin", "盈利边际变化", 0.12), ("financial_health", "财务健康度", 0.09), ("mine_risk", "财报排雷分", 0.06),
    ("dividend", "分红综合水平", 0.15), ("stability", "经营稳定性", 0.05), ("lowpoint", "距年内低点涨幅", 0.03),
)
SCORE_WEIGHTS = {k: w for k, _, w in SCORE_DIMS}
SCORE_WEIGHTS_SUM = round(sum(SCORE_WEIGHTS.values()), 2)

def valuation_score(pe_pct: Optional[float], pb_pct: Optional[float]) -> Optional[float]: return None if pe_pct is None or pb_pct is None else round(100.0 - (0.6 * float(pe_pct) + 0.4 * float(pb_pct)), 2)
def grade_of(score: Optional[float]) -> Tuple[Optional[str], Optional[str]]: return (None, None) if score is None else next(((g, a) for lo, g, a in _GRADES if score >= lo), ("回避", "回避/排雷"))
def stars_of(score: Optional[float]) -> Optional[float]: return None if score is None else round(score / 20.0, 1)
def lowpoint_score(pct_from_low: Optional[float]) -> Optional[float]: return None if pct_from_low is None else round(clamp(100.0 - float(pct_from_low)), 2)

def weighted_total(dim_scores: Dict[str, Optional[float]], weights: Optional[Dict[str, float]] = None) -> Optional[float]:
    valid = [(float(dim_scores[k]), float(wt)) for k, wt in (weights or SCORE_WEIGHTS).items() if dim_scores.get(k) is not None]
    den = sum(wt for _, wt in valid)
    return None if den <= 0 else round(sum(s * wt for s, wt in valid) / den, 2)

def pct_rank(values: Sequence[Optional[float]], x: Optional[float]) -> Optional[float]:
    if x is None:
        return None
    vals = [float(v) for v in values if v is not None]
    return None if len(vals) < 5 else sum(1 for v in vals if v <= float(x)) / len(vals) * 100.0

STABILITY_COEF = (50.05578, 0.003014, 1.503182, -1.009194, 0.755001, -1.252905, 0.030536, -70.006907, 69.976352)
ROE_LEVEL_KNOTS = (-20.0, -10.0, 0.0, 10.0, 20.0, 30.0, 40.0, 50.0)
ROE_STD_KNOTS = (0.0, 1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0)
ROE_COEF_BANK = (-0.0768, 0.8324, 1.4084, 1.9845, 1.0508, 0.0, 0.0, 0.0, 0.0, -0.6659, 0.1095, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
ROE_COEF_GEN = (24.2941, 0.0376, -0.1103, 4.0291, 1.2007, -4.2196, -0.9883, 0.0, 0.0, 1.6182, -0.6621, -11.1537, 0.2539, -0.1143, 10.0393, 0.0825, -0.0636)
PROFIT_M_KNOTS = (0.0, 1.0, 5.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0)
PROFIT_C_KNOTS = (0.0, 0.4, 0.5, 0.8, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0)
PROFIT_V_KNOTS = (0.0, 0.3, 0.6, 1.0, 1.5, 2.0, 4.0, 7.0, 8.0, 20.0)
PROFIT_COEF_BANK = (4.5806, 7.6316, 5.7994, -1.5296, -10.6908, 0.9919, -1.9223, -0.375, 0.0229, 0.0, 113.1889, 58.8564, -111.4682, 33.7564, -94.7605, 7.2212, -10.8105, 5.1149, -1.2282, 2.6721, -122.1741, -122.5176, 247.3048, -6.4243, 2.1866, 3.266, -5.2366, 15.2299, -11.4822, -0.1725)
PROFIT_COEF_GEN = (21.0234, 21.2051, -13.7287, -3.9015, -1.1311, -1.228, -0.3796, -1.1714, 0.0, 0.0, 112.3012, -20.1055, 28.6992, -58.1875, -69.0167, 7.4342, -2.2218, 1.6917, -1.414, 1.6237, -118.7123, -120.2891, 242.5558, -1.5357, 0.3832, -3.0348, 1.6468, -1.7206, 0.4713, 0.2409)

def stability_score(cagr: Optional[float], cv: Optional[float]) -> Optional[float]:
    if cagr is None or cv is None:
        return None
    c, v = clamp(float(cagr), -60.0, 60.0), clamp(float(cv), 0.0, 200.0)
    a0, a1, *r = STABILITY_COEF
    return round(clamp(a0 + a1 * c + _hinge(c, (-30.0, -20.0, 0.0, 20.0), r[:4]) + r[4] * v + _hinge(v, (0.3, 0.8), r[5:])), 2)

def _tri_hinge(vals: Sequence[Optional[float]], specs, base: float) -> Optional[float]:
    if any(v is None for v in vals):
        return None
    return round(clamp(base + sum(w * _hinge(clamp(round(float(v), nd), ks[0], ks[-1]), ks, cs) for v, (nd, ks, cs, w) in zip(vals, specs))), 2)

def roe_score(ttm: Optional[float], avg5: Optional[float], std5: Optional[float], bank: bool = False) -> Optional[float]:
    b = ROE_COEF_BANK if bank else ROE_COEF_GEN
    return _tri_hinge((avg5, ttm, std5), ((1, ROE_LEVEL_KNOTS, b[1:9], 0.4), (1, ROE_LEVEL_KNOTS, b[1:9], 0.35), (1, ROE_STD_KNOTS, b[9:17], 0.25)), b[0])

def profit_score(margin: Optional[float], cash: Optional[float], cv: Optional[float], bank: bool = False) -> Optional[float]:
    b = PROFIT_COEF_BANK if bank else PROFIT_COEF_GEN
    return _tri_hinge((margin, cash, cv), ((1, PROFIT_M_KNOTS, b[1:10], 0.4), (2, PROFIT_C_KNOTS, b[10:20], 0.35), (2, PROFIT_V_KNOTS, b[20:30], 0.25)), b[0])

MARGIN_GEN_WEIGHTS = (("kf_yoy", 0.35), ("rev_yoy", 0.30), ("ocf_yoy", 0.20), ("roe_chg", 0.15))
MARGIN_BROKER_WEIGHTS = (("kf_yoy", 0.30), ("gmu_yoy", 0.25), ("rev_yoy", 0.25), ("roe_chg", 0.20))
_MARGIN_YOY_CURVE = ((-50.0, 5.0), (-20.0, 32.0), (0.0, 56.0), (20.0, 78.0), (50.0, 95.0), (100.0, 100.0))
_MARGIN_ROE_PP_CURVE = ((-10.0, 5.0), (-3.0, 35.0), (0.0, 56.0), (3.0, 80.0), (8.0, 96.0), (15.0, 100.0))

def _interp_curve(x: float, pts: Sequence[Tuple[float, float]]) -> float:
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
    return pts[-1][1]

def margin_score(
    kf_yoy: Optional[float], rev_yoy: Optional[float], ocf_yoy: Optional[float], roe_chg: Optional[float],
    *, broker: bool = False, gmu_yoy: Optional[float] = None, base_neg: bool = False, narrowing: bool = False, turn_pos: bool = False,
) -> Optional[float]:
    _c = lambda v, curve=_MARGIN_YOY_CURVE: None if v is None else _interp_curve(float(v), curve)
    if broker:
        parts = [(_c(kf_yoy), 0.30), (_c(gmu_yoy), 0.25), (_c(rev_yoy), 0.25), (_c(roe_chg), 0.20)]
    else:
        kf_s = (72.0 if turn_pos else (46.0 if narrowing else 22.0)) if base_neg else _c(kf_yoy)
        parts = [(kf_s, 0.35), (_c(rev_yoy), 0.30), (_c(ocf_yoy), 0.20), (_c(roe_chg, _MARGIN_ROE_PP_CURVE), 0.15)]
    valid = [(s, w) for s, w in parts if s is not None]
    if not valid:
        return None
    raw = sum(s * w for s, w in valid) / sum(w for _, w in valid)
    return round(clamp(50.0 + (raw - 50.0) * 0.7 if base_neg and not broker else raw), 2)

# 分支一：市场位置温度
_B1_SPECS = (
    ("pos", 0.30, "价格位置", "近 3 年价格区间分位（750 交易日）", "最低=0 钻石底 / 最高=100 地球顶"),
    ("ma", 0.20, "均线偏离", "收盘相对 250 日均线的偏离度", "50=贴合均线，越低越超跌"),
    ("mom", 0.15, "中期动量", "近 60 日涨跌幅", "50=走平，越低跌得越多"),
    ("val", 0.25, "估值位置", "中证 TTM PE 的 2012 年以来分位（窗口见注）", "越低=相对自身历史越便宜"),
    ("heat", 0.10, "成交热度", "成交额相对 20 日均额", "50=常态，越高越放量"),
)
B1_WEIGHTS = {k: w for k, w, *_ in _B1_SPECS}
B1_FACTOR_META = {k: {"name": n, "desc": d, "hint": h} for k, _, n, d, h in _B1_SPECS}

def b1_factors_at(i: int, closes: Sequence[float], amounts: Sequence[float], pe_sorted: Sequence[float], pe_now: Optional[float]) -> Dict[str, Optional[float]]:
    close, win = closes[i], closes[i - 749:i + 1]
    lo, hi, ma250, avg20 = min(win), max(win), sum(closes[i - 249:i + 1]) / 250.0, sum(amounts[i - 19:i + 1]) / 20.0
    return {
        "pos": (close - lo) / (hi - lo) * 100.0 if hi > lo else None,
        "ma": clamp(50.0 + 2.5 * (close / ma250 - 1.0) * 100.0) if ma250 else None,
        "mom": clamp(50.0 + 2.0 * (close / closes[i - 60] - 1.0) * 100.0) if closes[i - 60] else None,
        "val": bisect.bisect_right(pe_sorted, pe_now) / len(pe_sorted) * 100.0 if pe_now is not None and len(pe_sorted) >= 5 else None,
        "heat": clamp(50.0 + 100.0 * (amounts[i] / avg20 - 1.0)) if avg20 else None,
    }

def b1_total(scores: Dict[str, Optional[float]]) -> Optional[float]: return None if any(scores.get(k) is None for k in B1_WEIGHTS) else round(sum(float(scores[k]) * w for k, w in B1_WEIGHTS.items()), 2)

def build_branch1(dates: Sequence[str], closes: Sequence[float], amounts: Sequence[float], pe_pairs: Sequence[Tuple[str, float]]) -> Dict[str, Any]:
    n = len(dates)
    if n < 750:
        raise ValueError("沪深300 日线不足 750 根，无法计算分支一的 750 日窗口")
    pe_aligned: List[Optional[float]] = []
    j, cur = 0, None
    for d in dates:
        while j < len(pe_pairs) and pe_pairs[j][0] <= d:
            cur, j = pe_pairs[j][1], j + 1
        pe_aligned.append(cur)
    start = max(749, n - 750)
    pe_sorted, totals, last_scores = sorted(p for p in pe_aligned[:start] if p is not None), [], {}
    for i in range(start, n):
        if (pe_now := pe_aligned[i]) is not None:
            bisect.insort(pe_sorted, pe_now)
        last_scores = b1_factors_at(i, closes, amounts, pe_sorted, pe_now)
        totals.append(b1_total(last_scores))
    factors = [{"key": k, **B1_FACTOR_META[k], "value": None if (v := last_scores.get(k)) is None else round(v, 1),
                "weight": round(B1_WEIGHTS[k] * 100), "contrib": None if v is None else round(v * B1_WEIGHTS[k], 1)} for k in B1_WEIGHTS]
    idx = list(range(start, n, 3)) + ([n - 1] if (n - 1 - start) % 3 else [])
    _at = lambda back: None if (k := n - 1 - back) < start or totals[k - start] is None else round(totals[k - start], 1)
    pe_now = pe_aligned[-1]
    return {
        "as_of": dates[-1], "index_close": round(closes[-1], 2),
        "index_chg_20d": round((closes[-1] / closes[-21] - 1.0) * 100.0, 2) if (n > 21 and math.isfinite(closes[-1]) and math.isfinite(closes[-21]) and closes[-21] > 0) else None,
        "temp": _at(0), "temp_prev": _at(1), "temp_20d_ago": _at(20), "factors": factors,
        "series": {"dates": [dates[i] for i in idx], "temp": [None if totals[i - start] is None else round(totals[i - start], 1) for i in idx], "close": [round(closes[i], 2) for i in idx]},
        "valuation": {"pe": None if pe_now is None else round(pe_now, 2), "pct": None if last_scores.get("val") is None else round(last_scores["val"], 2),
                      "n": len(pe_sorted), "first": pe_pairs[0][0] if pe_pairs else None},
        "window": {"price": 750, "ma": 250, "mom": 60, "heat": 20},
    }
