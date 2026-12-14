# -*- coding: utf-8 -*-
"""emotion 插件 · 情绪连续打分口径 v2.0（纯函数，零 IO、零第三方依赖）。

## 定位

`track_pool.db::sentiment.stage`（或无 `sentiment` 表时的现算轻兜底）是规则离散档位
（冰点/启动/发酵/高潮/分歧/退潮），本模块把六个横截面因子合成一个 0–100 连续分，
与 `stage` **并列**展示、互不覆盖：两者背离时才看得见分歧。

## 公式（v2.0 · 2026-12-14 圆桌决议 3C + 4A；基准 50 分，clamp [0, 100]）

| # | 因子 | 原始值 | 阈值 | 加减分 |
|---|---|---|---|---|
| 1 | 涨停家数 | `zt_total`（沪深非 ST） | 滚动 60 日 q50（盘中按到达曲线 `p(t)` 缩放） | `clamp((zt − 阈值) × 0.4, −20, +20)` |
| 2 | 涨停连板率 | `all_zt.rate`（昨日全涨停→今日连板） | 20%；分母样本 <10 只不给分 | `clamp((率 − 0.20) × 100, −15, +15)` |
| 3 | 炸板率 | `(zt_ever − zt_total) / zt_ever` | 20%；盘中曾涨停 <10 只暂不给分 | `clamp(20 − 率 × 100, −20, +20)` |
| 4 | 跌停 vs 涨停 | `dt_total` 对 `zt_total` | — | 跌停 > 涨停 −10；涨停 ≥ 跌停×1.5 +10；0 对 0 记 0；其余 0 |
| 5 | 最高板 | `height` | — | ≤2 板 −10；≥5 板 +10；其余 0 |
| 6 | 连板数 | `lb2plus` | 滚动 60 日分位 | `clamp((分位 − 0.5) × 20, −10, +10)` |

## 盘中实时进度曲线（4A 增强版）

全市场涨停到达具有强前置特征（实测 67 天 `09:35` 约出 30%、`10:00` 52%、`11:30` 82%、
`14:30` 达 100%），仅对慢到达的因子 1（`zt_total`）用实测经验进度曲线 `p(t)` 缩放历史
60 日收盘中枢（`eff_threshold = zt_q50 × p(t)`），且盘中实时点绝不塞进历史 60 日窗口污染中枢；
早盘曾涨停 `< 10` 只时炸板率不参与打分，防早盘小样本瞬砸。
"""
from __future__ import annotations

import statistics
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.shared.values import as_float as _f, pct_rank_half_tie as _pct_rank_half_tie

#: 基准分
BASE_SCORE = 50.0
#: 滚动窗口长度（交易日）
WINDOW = 60
#: 晋级率因子的中性基准（v2.0 3C 口径：昨日全涨停→今日连板，0.20 = 20%）
PROMOTION_BASE = 0.20
#: 晋级率因子的最小分母样本（昨日全涨停家数 < 10 只 → 不给分，标注「样本不足」）
MIN_PROMOTION_SAMPLE = 10
#: 晋级率主口径标签
PROMOTION_LABEL = "涨停连板率"
#: 炸板率因子的中性基准（比例口径：0.20 = 20%）
BURST_BASE = 0.20
#: 因子 3 方向：−1 = `20 − 炸板率×100`（炸板率越低越加分）
BURST_SIGN = -1
#: 盘中炸板率保护最小曾涨停样本（<10 只不给分，防早盘 3/5=60% 瞬砸 -20 分）
MIN_LIVE_BURST_SAMPLE = 10

#: 盘中涨停到达经验进度曲线锚点（分钟数, 到达比例），下限钳位 0.30，>=14:30 归 1.00
_INTRADAY_ZT_ANCHORS: Tuple[Tuple[float, float], ...] = (
    (9 * 60 + 35, 0.30),   # 09:35
    (9 * 60 + 45, 0.41),   # 09:45
    (10 * 60 + 0, 0.52),   # 10:00
    (10 * 60 + 30, 0.66),  # 10:30
    (11 * 60 + 30, 0.82),  # 11:30
    (13 * 60 + 0, 0.82),   # 13:00（午休平台）
    (13 * 60 + 30, 0.92),  # 13:30
    (14 * 60 + 0, 0.94),   # 14:00
    (14 * 60 + 30, 1.00),  # 14:30
)

#: 口径版本与修订记录（页面必须显示，避免「同一张图两种算法」）
CALIBER_VERSION = "v2.0"
CALIBER_REVISED = "2026-12-14"
CALIBER_REVISION_NOTE = (
    "沪深非 ST 现算（剔北交/ST/新股前5日+除权昨收修正）；"
    "晋级率升级为 3C 昨日全涨停连板率（基准 20%）；"
    "盘中 4A 因子 1 按到达曲线缩放 + 曾涨停 <10 只炸板保护"
)

#: 档位标签（照总表）：(下界, 标签)，从高到低匹配
BANDS = ((70.0, "亢奋"), (55.0, "偏热"), (40.0, "中性"), (25.0, "偏冷"), (0.0, "冰点"))

#: 六个因子的键与中文名（顺序 = 页面展示顺序）
FACTOR_KEYS = ("zt_total", "promotion", "burst", "dt_vs_zt", "height", "lb2plus")
FACTOR_LABELS = {
    "zt_total": "涨停家数",
    "promotion": PROMOTION_LABEL,
    "burst": "炸板率",
    "dt_vs_zt": "跌停 vs 涨停",
    "height": "最高板",
    "lb2plus": "连板数",
}


def band_of(score: Optional[float]) -> Optional[str]:
    """分数 → 档位标签。None 原样返回（数据缺失不猜档位）。"""
    if score is None:
        return None
    for lower, label in BANDS:
        if score >= lower:
            return label
    return BANDS[-1][1]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _parse_hm_minutes(hm_str: Any) -> Optional[float]:
    """解析 `'HH:MM'` 或 `'HH:MM:SS'` 为当日分钟数；非法返回 None。"""
    s = str(hm_str or "").strip()
    if not s:
        return None
    if len(s) >= 16 and s[10] in (" ", "T"):
        s = s[11:]
    parts = s.split(":")
    if len(parts) < 2:
        return None
    try:
        hh = int(parts[0])
        mm = int(parts[1])
        ss = int(parts[2][:2]) if len(parts) >= 3 and parts[2][:2].isdigit() else 0
    except ValueError:
        return None
    if not (0 <= hh < 24 and 0 <= mm < 60 and 0 <= ss < 60):
        return None
    return hh * 60.0 + mm + ss / 60.0


def intraday_zt_progress(hm_str: str) -> float:
    """盘中涨停家数实测经验到达进度 `p(t)`（区间线性插值，下限钳位 `0.30`，`>=14:30` 为 `1.00`）。"""
    mins = _parse_hm_minutes(hm_str)
    if mins is None:
        return 1.0
    if mins <= _INTRADAY_ZT_ANCHORS[0][0]:
        return _INTRADAY_ZT_ANCHORS[0][1]
    if mins >= _INTRADAY_ZT_ANCHORS[-1][0]:
        return _INTRADAY_ZT_ANCHORS[-1][1]
    for i in range(1, len(_INTRADAY_ZT_ANCHORS)):
        t0, p0 = _INTRADAY_ZT_ANCHORS[i - 1]
        t1, p1 = _INTRADAY_ZT_ANCHORS[i]
        if mins <= t1:
            if t1 == t0:
                return round(p1, 4)
            ratio = (mins - t0) / (t1 - t0)
            return round(p0 + ratio * (p1 - p0), 4)
    return 1.0


def rolling_median(values: Sequence[Optional[float]], window: int = WINDOW) -> List[Optional[float]]:
    """逐点滚动中位数（窗口含当日，样本不足 window 用现有全部）。

    返回列表与输入等长；某点窗口内一个有效值都没有 → None。
    """
    out: List[Optional[float]] = []
    for i in range(len(values)):
        chunk = [v for v in values[max(0, i - window + 1): i + 1] if v is not None]
        out.append(statistics.median(chunk) if chunk else None)
    return out


def pct_rank(window_values: Iterable[Optional[float]], value: Optional[float]) -> Optional[float]:
    """value 在窗口内的分位（0–1，并列按半分）。样本 <5 或 value 缺失 → None。"""
    return _pct_rank_half_tie(window_values, value, min_sample=5)


def rolling_percentile(values: Sequence[Optional[float]], window: int = WINDOW) -> List[Optional[float]]:
    """逐点分位（窗口含当日），供历史序列与当日共用同一口径。"""
    out: List[Optional[float]] = []
    for i in range(len(values)):
        chunk = values[max(0, i - window + 1): i + 1]
        out.append(pct_rank(chunk, values[i]))
    return out


def _factor(key: str, raw: Any, threshold: Any, points: float, participated: bool,
            note: str = "", **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "key": key,
        "label": FACTOR_LABELS[key],
        "raw": raw,                 # 原始值（数值或 None）
        "threshold": threshold,     # 阈值 / 基准（展示用；无阈值因子为 None）
        "points": round(points, 2),
        "participated": bool(participated),
        "note": note,
    }
    if extra:
        item.update(extra)
    return item


def score_factors(
    row: Dict[str, Any],
    *,
    zt_threshold: Optional[float],
    promotion_rate: Optional[float],
    lb_percentile: Optional[float],
    promotion_base: Optional[int] = None,
    is_live: bool = False,
    live_progress: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """六因子逐项打分。row 用日指标字段名（zt_total/zt_ever/dt_total/height/lb2plus）。

    任一因子缺原始值 → `participated=False`、`points=0`（不参与合成，也不补 0 值假装中性）。
    `promotion_base` = 晋级率分母样本（昨日全涨停家数）；< MIN_PROMOTION_SAMPLE 时不给分。
    `is_live=True` 时：
      - 若 `live_progress` 在 `(0, 1)`，因子 1 对比中枢缩放为 `zt_threshold * live_progress`，
        并保留 `raw_threshold` 与 `progress`；
      - 因子 3 若 `zt_ever < 10`，暂不给分（防早盘小样本炸板噪点）。
    """
    zt = _f(row.get("zt_total"))
    ever = _f(row.get("zt_ever"))
    dt = _f(row.get("dt_total"))
    height = _f(row.get("height"))
    lb2 = _f(row.get("lb2plus"))
    rate = _f(promotion_rate)
    prog = _f(live_progress)
    out: List[Dict[str, Any]] = []

    # 1 涨停家数：与滚动中枢比高低（盘中 0 < p < 1 按到达进度缩放中枢）
    if zt is None or zt_threshold is None:
        out.append(_factor("zt_total", zt, zt_threshold, 0.0, False, "缺 zt_total 或阈值样本"))
    elif is_live and prog is not None and 0.0 < prog < 1.0:
        eff_threshold = zt_threshold * prog
        pts = _clamp((zt - eff_threshold) * 0.4, -20.0, 20.0)
        out.append(_factor(
            "zt_total",
            zt,
            round(eff_threshold, 2),
            pts,
            True,
            "同时段预期 %.1f 家（进度 %.0f%%），全天 60 日 q50=%.1f" % (
                eff_threshold, prog * 100.0, zt_threshold,
            ),
            raw_threshold=round(zt_threshold, 2),
            progress=round(prog, 4),
        ))
    else:
        pts = _clamp((zt - zt_threshold) * 0.4, -20.0, 20.0)
        out.append(_factor("zt_total", zt, round(zt_threshold, 2), pts, True,
                           "滚动 60 日 q50 为中枢，每高 1 家 +0.4 分"))

    # 2 涨停连板率（3C：昨日全涨停 → 今日连板，中性基准 20%，分母 <10 只不给分）
    base_n = None if promotion_base is None else int(promotion_base)
    if rate is None:
        out.append(_factor("promotion", None, PROMOTION_BASE, 0.0, False, "该因子不可用（无晋级率样本）"))
    elif base_n is not None and base_n < MIN_PROMOTION_SAMPLE:
        out.append(_factor(
            "promotion",
            round(rate, 4),
            PROMOTION_BASE,
            0.0,
            False,
            "样本不足：昨日全涨停仅 %d 只（<%d），不给分" % (base_n, MIN_PROMOTION_SAMPLE),
        ))
    else:
        pts = _clamp((rate - PROMOTION_BASE) * 100.0, -15.0, 15.0)
        note = "涨停连板率（昨日全涨停→今日连板）"
        if base_n is None:
            note += "·库内原值，无样本数"
        else:
            note += "·分母 %d 只" % base_n
        out.append(_factor("promotion", round(rate, 4), PROMOTION_BASE, pts, True, note))

    # 3 炸板率：(曾涨停 − 涨停) / 曾涨停；盘中曾涨停 <10 只暂不给分
    if ever is None or zt is None or ever <= 0:
        out.append(_factor("burst", None, BURST_BASE, 0.0, False, "缺 zt_ever 或曾涨停为 0"))
    elif is_live and ever < MIN_LIVE_BURST_SAMPLE:
        burst = (ever - zt) / ever
        out.append(_factor(
            "burst",
            round(burst, 4),
            BURST_BASE,
            0.0,
            False,
            "早盘曾涨停样本不足（<10 只），暂不给分",
        ))
    else:
        burst = (ever - zt) / ever
        pts = _clamp(BURST_SIGN * (burst * 100.0 - 20.0), -20.0, 20.0)
        out.append(_factor("burst", round(burst, 4), BURST_BASE, pts, True,
                           "曾涨停 %g 家、涨停 %g 家" % (ever, zt)))

    # 4 跌停 vs 涨停：方向性二元信号（保留 dt==0 & zt==0 -> 0.0 边界防护）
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

    # 5 最高板：阶跃
    if height is None:
        out.append(_factor("height", None, None, 0.0, False, "缺 height"))
    else:
        pts = -10.0 if height <= 2 else (10.0 if height >= 5 else 0.0)
        out.append(_factor("height", height, None, pts, True, "≤2 板 −10；≥5 板 +10"))

    # 6 连板数：滚动窗口分位线性映射
    if lb2 is None or lb_percentile is None:
        out.append(_factor("lb2plus", lb2, lb_percentile, 0.0, False, "缺 lb2plus 或分位样本 <5"))
    else:
        pts = _clamp((lb_percentile - 0.5) * 20.0, -10.0, 10.0)
        out.append(_factor("lb2plus", lb2, round(lb_percentile, 4), pts, True,
                           "滚动 60 日分位 %.0f%%（横向比，无绝对阈值）" % (lb_percentile * 100)))
    return out


def score_series(rows: Sequence[Dict[str, Any]], promotions: Dict[str, Any]) -> List[Dict[str, Any]]:
    """整段历史收盘序列打分。rows 必须按 trade_date 升序（滚动窗口依赖顺序）。

    promotions: {trade_date(YYYYMMDD): 晋级率样本}。值可以是：
      · float —— 只有晋级率比例（没有分母样本数，不做小样本保护）；
      · dict —— `{"rate": float|None, "base": int|None}`。
    """
    zt_series = [_f(r.get("zt_total")) for r in rows]
    lb_series = [_f(r.get("lb2plus")) for r in rows]
    thresholds = rolling_median(zt_series)
    lb_pcts = rolling_percentile(lb_series)

    out: List[Dict[str, Any]] = []
    for i, row in enumerate(rows):
        date = str(row.get("trade_date") or "")
        sample = promotions.get(date)
        if isinstance(sample, dict):
            rate = _f(sample.get("rate"))
            base_n = sample.get("base")
        else:
            rate, base_n = _f(sample), None
        factors = score_factors(
            row,
            zt_threshold=thresholds[i],
            promotion_rate=rate,
            lb_percentile=lb_pcts[i],
            promotion_base=base_n,
        )
        total = BASE_SCORE + sum(f["points"] for f in factors if f["participated"])
        total = _clamp(total, 0.0, 100.0)
        out.append({
            "date": date,
            "score": round(total, 2),
            "band": band_of(total),
            "n_factors": sum(1 for f in factors if f["participated"]),
            "factors": factors,
            "zt_threshold": None if thresholds[i] is None else round(thresholds[i], 2),
            "sample_n": len([v for v in zt_series[max(0, i - WINDOW + 1): i + 1] if v is not None]),
        })
    return out


def score_live_point(
    live_row: Dict[str, Any],
    history_rows: Sequence[Dict[str, Any]],
    *,
    promotion_rate: Optional[float],
    promotion_base: Optional[int] = None,
    live_progress: Optional[float] = None,
) -> Dict[str, Any]:
    """按历史收盘 60 日窗口为基准计算当日盘中实时点（不将盘中半成品塞进历史窗口污染中枢）。"""
    win_rows = list(history_rows[-WINDOW:]) if history_rows else []
    hist_zt = [_f(r.get("zt_total")) for r in win_rows]
    hist_zt_valid = [v for v in hist_zt if v is not None]
    zt_thr = statistics.median(hist_zt_valid) if hist_zt_valid else None

    hist_lb = [_f(r.get("lb2plus")) for r in win_rows]
    lb_pct = pct_rank(hist_lb, _f(live_row.get("lb2plus")))

    factors = score_factors(
        live_row,
        zt_threshold=zt_thr,
        promotion_rate=promotion_rate,
        lb_percentile=lb_pct,
        promotion_base=promotion_base,
        is_live=True,
        live_progress=live_progress,
    )
    total = BASE_SCORE + sum(f["points"] for f in factors if f["participated"])
    total = _clamp(total, 0.0, 100.0)
    return {
        "date": str(live_row.get("trade_date") or ""),
        "score": round(total, 2),
        "band": band_of(total),
        "n_factors": sum(1 for f in factors if f["participated"]),
        "factors": factors,
        "zt_threshold": None if zt_thr is None else round(zt_thr, 2),
        "sample_n": len(hist_zt_valid),
    }
