# -*- coding: utf-8 -*-
"""emotion 插件 · 情绪连续打分口径 v2.0（纯函数，零 IO、零第三方依赖）。
六因子（涨停家数/涨停连板率/炸板率/跌停vs涨停/最高板/连板数）合成 0–100 连续分，基准 50。
"""
from __future__ import annotations

import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.shared.values import as_float as _f, pct_rank_half_tie as _pct_rank_half_tie

BASE_SCORE = 50.0
WINDOW = 60
PROMOTION_BASE = 0.20
MIN_PROMOTION_SAMPLE = 10
PROMOTION_LABEL = "涨停连板率"
BURST_BASE = 0.20
BURST_SIGN = -1
MIN_LIVE_BURST_SAMPLE = 10

_INTRADAY_ZT_ANCHORS: Tuple[Tuple[float, float], ...] = (
    (575, 0.30), (585, 0.41), (600, 0.52), (630, 0.66), (690, 0.82),
    (780, 0.82), (810, 0.92), (840, 0.94), (870, 1.00),
)

CALIBER_VERSION = "v2.0"
CALIBER_REVISED = "2026-12-14"
CALIBER_REVISION_NOTE = (
    "沪深非 ST 现算（剔北交/ST/新股前5日+除权昨收修正）；"
    "晋级率升级为 3C 昨日全涨停连板率（基准 20%）；"
    "盘中 4A 因子 1 按到达曲线缩放 + 曾涨停 <10 只炸板保护"
)

BANDS = ((70.0, "亢奋"), (55.0, "偏热"), (40.0, "中性"), (25.0, "偏冷"), (0.0, "冰点"))
FACTOR_KEYS = ("zt_total", "promotion", "burst", "dt_vs_zt", "height", "lb2plus")
FACTOR_LABELS = {
    "zt_total": "涨停家数", "promotion": PROMOTION_LABEL, "burst": "炸板率",
    "dt_vs_zt": "跌停 vs 涨停", "height": "最高板", "lb2plus": "连板数",
}


def band_of(score: Optional[float]) -> Optional[str]:
    if score is None:
        return None
    for lower, label in BANDS:
        if score >= lower:
            return label
    return BANDS[-1][1]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _parse_hm_minutes(hm_str: Any) -> Optional[float]:
    s = str(hm_str or "").strip()
    if not s:
        return None
    if len(s) >= 16 and s[10] in (" ", "T"):
        s = s[11:]
    parts = s.split(":")
    if len(parts) < 2:
        return None
    try:
        hh, mm = int(parts[0]), int(parts[1])
        ss = int(parts[2][:2]) if len(parts) >= 3 and parts[2][:2].isdigit() else 0
    except ValueError:
        return None
    return (hh * 60.0 + mm + ss / 60.0) if (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60) else None


def intraday_zt_progress(hm_str: str) -> float:
    """盘中涨停到达经验进度 p(t)（区间线性插值，下限 0.30，>=14:30 为 1.00）。"""
    mins = _parse_hm_minutes(hm_str)
    if mins is None:
        return 1.0
    if mins <= _INTRADAY_ZT_ANCHORS[0][0]:
        return _INTRADAY_ZT_ANCHORS[0][1]
    if mins >= _INTRADAY_ZT_ANCHORS[-1][0]:
        return _INTRADAY_ZT_ANCHORS[-1][1]
    for (t0, p0), (t1, p1) in zip(_INTRADAY_ZT_ANCHORS, _INTRADAY_ZT_ANCHORS[1:]):
        if mins <= t1:
            return round(p1 if t1 == t0 else p0 + (mins - t0) / (t1 - t0) * (p1 - p0), 4)
    return 1.0


def rolling_median(values: Sequence[Optional[float]], window: int = WINDOW) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for i in range(len(values)):
        chunk = [v for v in values[max(0, i - window + 1): i + 1] if v is not None]
        out.append(statistics.median(chunk) if chunk else None)
    return out


def pct_rank(window_values: Iterable[Optional[float]], value: Optional[float]) -> Optional[float]:
    return _pct_rank_half_tie(window_values, value, min_sample=5)


def rolling_percentile(values: Sequence[Optional[float]], window: int = WINDOW) -> List[Optional[float]]:
    return [pct_rank(values[max(0, i - window + 1): i + 1], values[i]) for i in range(len(values))]


def _factor(key: str, raw: Any, threshold: Any, points: float, participated: bool,
            note: str = "", **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "key": key, "label": FACTOR_LABELS[key], "raw": raw, "threshold": threshold,
        "points": round(points, 2), "participated": bool(participated), "note": note,
    }
    if extra:
        item.update(extra)
    return item


def score_factors(
    row: Dict[str, Any], *, zt_threshold: Optional[float], promotion_rate: Optional[float],
    lb_percentile: Optional[float], promotion_base: Optional[int] = None,
    is_live: bool = False, live_progress: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """六因子逐项打分。缺值则 participated=False、points=0。"""
    zt, ever, dt = _f(row.get("zt_total")), _f(row.get("zt_ever")), _f(row.get("dt_total"))
    height, lb2, rate, prog = _f(row.get("height")), _f(row.get("lb2plus")), _f(promotion_rate), _f(live_progress)
    out: List[Dict[str, Any]] = []

    # 1. 涨停家数
    if zt is None or zt_threshold is None:
        out.append(_factor("zt_total", zt, zt_threshold, 0.0, False, "缺 zt_total 或阈值样本"))
    elif is_live and prog is not None and 0.0 < prog < 1.0:
        eff = zt_threshold * prog
        pts = _clamp((zt - eff) * 0.4, -20.0, 20.0)
        out.append(_factor(
            "zt_total", zt, round(eff, 2), pts, True,
            "同时段预期 %.1f 家（进度 %.0f%%），全天 60 日 q50=%.1f" % (eff, prog * 100.0, zt_threshold),
            raw_threshold=round(zt_threshold, 2), progress=round(prog, 4),
        ))
    else:
        pts = _clamp((zt - zt_threshold) * 0.4, -20.0, 20.0)
        out.append(_factor("zt_total", zt, round(zt_threshold, 2), pts, True, "滚动 60 日 q50 为中枢，每高 1 家 +0.4 分"))

    # 2. 涨停连板率（3C）
    base_n = None if promotion_base is None else int(promotion_base)
    if rate is None:
        out.append(_factor("promotion", None, PROMOTION_BASE, 0.0, False, "该因子不可用（无晋级率样本）"))
    elif base_n is not None and base_n < MIN_PROMOTION_SAMPLE:
        out.append(_factor("promotion", round(rate, 4), PROMOTION_BASE, 0.0, False,
                           "样本不足：昨日全涨停仅 %d 只（<%d），不给分" % (base_n, MIN_PROMOTION_SAMPLE)))
    else:
        pts = _clamp((rate - PROMOTION_BASE) * 100.0, -15.0, 15.0)
        tail = "·库内原值，无样本数" if base_n is None else ("·分母 %d 只" % base_n)
        out.append(_factor("promotion", round(rate, 4), PROMOTION_BASE, pts, True, "涨停连板率（昨日全涨停→今日连板）" + tail))

    # 3. 炸板率
    if ever is None or zt is None or ever <= 0:
        out.append(_factor("burst", None, BURST_BASE, 0.0, False, "缺 zt_ever 或曾涨停为 0"))
    else:
        burst = (ever - zt) / ever
        if is_live and ever < MIN_LIVE_BURST_SAMPLE:
            out.append(_factor("burst", round(burst, 4), BURST_BASE, 0.0, False, "早盘曾涨停样本不足（<10 只），暂不给分"))
        else:
            pts = _clamp(BURST_SIGN * (burst * 100.0 - 20.0), -20.0, 20.0)
            out.append(_factor("burst", round(burst, 4), BURST_BASE, pts, True, "曾涨停 %g 家、涨停 %g 家" % (ever, zt)))

    # 4. 跌停 vs 涨停
    if dt is None or zt is None:
        out.append(_factor("dt_vs_zt", None, None, 0.0, False, "缺 dt_total 或 zt_total"))
    else:
        if dt == 0 and zt == 0:
            pts, note = 0.0, "涨停 0 对跌停 0，无方向"
        elif dt > zt:
            pts, note = -10.0, "跌停 %g > 涨停 %g" % (dt, zt)
        elif zt > 0 and zt >= dt * 1.5:
            pts, note = 10.0, "涨停 %g ≥ 跌停 %g × 1.5" % (zt, dt)
        else:
            pts, note = 0.0, "跌停 %g 对涨停 %g，无方向" % (dt, zt)
        out.append(_factor("dt_vs_zt", {"dt": dt, "zt": zt}, None, pts, True, note))

    # 5. 最高板
    if height is None:
        out.append(_factor("height", None, None, 0.0, False, "缺 height"))
    else:
        pts = -10.0 if height <= 2 else (10.0 if height >= 5 else 0.0)
        out.append(_factor("height", height, None, pts, True, "≤2 板 −10；≥5 板 +10"))

    # 6. 连板数
    if lb2 is None or lb_percentile is None:
        out.append(_factor("lb2plus", lb2, lb_percentile, 0.0, False, "缺 lb2plus 或分位样本 <5"))
    else:
        pts = _clamp((lb_percentile - 0.5) * 20.0, -10.0, 10.0)
        out.append(_factor("lb2plus", lb2, round(lb_percentile, 4), pts, True,
                           "滚动 60 日分位 %.0f%%（横向比，无绝对阈值）" % (lb_percentile * 100)))
    return out


def _pack_point(date: str, factors: List[Dict[str, Any]], zt_thr: Optional[float], sample_n: int) -> Dict[str, Any]:
    total = _clamp(BASE_SCORE + sum(f["points"] for f in factors if f["participated"]), 0.0, 100.0)
    return {
        "date": date, "score": round(total, 2), "band": band_of(total),
        "n_factors": sum(1 for f in factors if f["participated"]), "factors": factors,
        "zt_threshold": None if zt_thr is None else round(zt_thr, 2), "sample_n": sample_n,
    }


def score_series(rows: Sequence[Dict[str, Any]], promotions: Dict[str, Any]) -> List[Dict[str, Any]]:
    """整段历史收盘序列打分（rows 须按 trade_date 升序）。"""
    zt_series = [_f(r.get("zt_total")) for r in rows]
    lb_series = [_f(r.get("lb2plus")) for r in rows]
    thresholds, lb_pcts = rolling_median(zt_series), rolling_percentile(lb_series)

    out: List[Dict[str, Any]] = []
    for i, row in enumerate(rows):
        date = str(row.get("trade_date") or "")
        sample = promotions.get(date)
        rate, base_n = (_f(sample.get("rate")), sample.get("base")) if isinstance(sample, dict) else (_f(sample), None)
        factors = score_factors(row, zt_threshold=thresholds[i], promotion_rate=rate, lb_percentile=lb_pcts[i], promotion_base=base_n)
        sample_n = sum(1 for v in zt_series[max(0, i - WINDOW + 1): i + 1] if v is not None)
        out.append(_pack_point(date, factors, thresholds[i], sample_n))
    return out


def score_live_point(
    live_row: Dict[str, Any], history_rows: Sequence[Dict[str, Any]], *,
    promotion_rate: Optional[float], promotion_base: Optional[int] = None, live_progress: Optional[float] = None,
) -> Dict[str, Any]:
    """按历史收盘 60 日窗口为基准计算当日盘中实时点（不污染历史窗口）。"""
    win_rows = list(history_rows[-WINDOW:]) if history_rows else []
    hist_zt_valid = [v for v in (_f(r.get("zt_total")) for r in win_rows) if v is not None]
    zt_thr = statistics.median(hist_zt_valid) if hist_zt_valid else None
    lb_pct = pct_rank([_f(r.get("lb2plus")) for r in win_rows], _f(live_row.get("lb2plus")))
    factors = score_factors(
        live_row, zt_threshold=zt_thr, promotion_rate=promotion_rate, lb_percentile=lb_pct,
        promotion_base=promotion_base, is_live=True, live_progress=live_progress,
    )
    return _pack_point(str(live_row.get("trade_date") or ""), factors, zt_thr, len(hist_zt_valid))
