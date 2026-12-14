# -*- coding: utf-8 -*-
"""daxiao（大霄观测）口径库：四个分支的全部公式，纯函数、无 IO。

为什么单独一个文件：分支一与分支二是**两套并存**的温度（原站就是这样，不做合并）；
分支三、分支四又各有一套温度/评分。公式集中在这里，生成脚本 `tools/jzz_build.py`
与测试共用同一份，避免"口径双源"。

前端只在用户手改单元格时重算三项加权（见 `frontend.js::tempOf`），
它是本文件 `temp_of` 的镜像，常量与取整完全一致，有 `tests/js/daxiao_units.mjs` 对表。

边界（与本插件 README 一致）：
- 不做任何"缺失补 50 / 补均值"的兜底：缺就是 None，页面显示"缺失"。
- 分支一、二、三、四互不引用、不互相校准。
"""
from __future__ import annotations

import bisect
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------- 公共：区间 / 评级

#: 四档分区（原站 zoneOf，闭区间在低档：<=25 / <=45 / <=65 / >65）
ZONES: Tuple[Tuple[float, str, str], ...] = (
    (25.0, "钻石底区", "买入·重仓播种"),
    (45.0, "婴儿底区", "买入·分批接筹"),
    (65.0, "合理区", "观望·持有不追"),
)

#: 情绪信号 → 情绪温度（原站 emoMap 原值，非等距：10/30/50/70/90）
EMO_MAP: Dict[str, float] = {"极度恐惧": 10.0, "偏冷": 30.0, "中性": 50.0, "偏热": 70.0, "极度贪婪": 90.0}
#: 产业资本 / 汇金 / 社保 → 资金温度（原站 capMap 原值：10/50/90）
CAP_MAP: Dict[str, float] = {"增持": 10.0, "持平": 50.0, "减持": 90.0, "入场": 10.0, "不动": 50.0, "退出": 90.0}

EMO_OPTIONS: Tuple[str, ...] = ("极度恐惧", "偏冷", "中性", "偏热", "极度贪婪")
CAP_OPTIONS: Tuple[str, ...] = ("增持", "持平", "减持")
FLOW_OPTIONS: Tuple[str, ...] = ("入场", "不动", "退出")


def clamp(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return lo if x < lo else (hi if x > hi else x)


def zone_of(temp: Optional[float]) -> Tuple[Optional[str], Optional[str]]:
    """温度 → (区间, 操作)。None 原样返回 None，不猜档位。"""
    if temp is None:
        return None, None
    for upper, zone, act in ZONES:
        if temp <= upper:
            return zone, act
    return "地球顶区", "卖出·摘熟苹果止盈"


def one_liner(temp: Optional[float]) -> Optional[str]:
    """入场点表最后一列"一句话"（原站 calcEntry 文案）。"""
    if temp is None:
        return None
    if temp <= 25:
        return "便宜了就分批买好货"
    if temp <= 45:
        return "恐慌中收集筹码"
    if temp <= 65:
        return "持有优质资产等兑现"
    return "高估了，成熟果实该摘了"


def temp_of(pe_pct: Optional[float], emo: Optional[float], cap: Optional[float]) -> Optional[float]:
    """大霄温度 = 0.5×PE分位 + 0.3×情绪温度 + 0.2×资金温度（0 冷 ~ 100 热）。

    任一项缺失 → None（不补 0、不补 50）。取整到 1 位小数，与原站
    `Math.round((...)*10)/10` 同口径；用 floor(x*10+0.5) 避免 Python 银行家舍入。
    """
    if pe_pct is None or emo is None or cap is None:
        return None
    raw = 0.5 * pe_pct + 0.3 * emo + 0.2 * cap
    return int(raw * 10 + 0.5) / 10.0 if raw >= 0 else -int(-raw * 10 + 0.5) / 10.0


def entry_signals_from_pct(pct: Optional[float]) -> Tuple[str, str, str, str]:
    """原站 entrySignalsFromPct：由指数自身 PE 分位派生四个定性信号。

    <=45 增持 / 入场 / 入场 / 偏冷(<=25 极度恐惧)；
    <=65 持平 / 不动 / 不动 / 中性；
    >65  减持 / 不动 / 不动 / 偏热。
    """
    if pct is None:
        return "持平", "不动", "不动", "中性"
    cap = "增持" if pct <= 45 else ("持平" if pct <= 65 else "减持")
    hj = "入场" if pct <= 45 else "不动"
    sb = "入场" if pct <= 45 else "不动"
    if pct <= 25:
        emo = "极度恐惧"
    elif pct <= 45:
        emo = "偏冷"
    elif pct <= 65:
        emo = "中性"
    else:
        emo = "偏热"
    return cap, hj, sb, emo


# ---------------------------------------------------------------- 评分卡（分支四，v2.0）

#: v2.0 九维权重（原站服务端 score_version=v2.0）。**合计 105% 是原样，不归一成 100%**：
#: 总分 = Σ(value×weight)/Σweight，缺失维度自动按有效权重重归一化。
SCORE_WEIGHTS: Dict[str, float] = {
    "valuation": 0.28,
    "roe": 0.15,
    "profit": 0.12,
    "margin": 0.12,
    "financial_health": 0.09,
    "mine_risk": 0.06,
    "dividend": 0.15,
    "stability": 0.05,
    "lowpoint": 0.03,
}
SCORE_WEIGHTS_SUM = round(sum(SCORE_WEIGHTS.values()), 2)

SCORE_DIMS: Tuple[Tuple[str, str, float], ...] = (
    ("valuation", "估值历史分位", 0.28),
    ("roe", "ROE水平与稳定性", 0.15),
    ("profit", "盈利能力", 0.12),
    ("margin", "盈利边际变化", 0.12),
    ("financial_health", "财务健康度", 0.09),
    ("mine_risk", "财报排雷分", 0.06),
    ("dividend", "分红综合水平", 0.15),
    ("stability", "经营稳定性", 0.05),
    ("lowpoint", "距年内低点涨幅", 0.03),
)


def valuation_score(pe_pct: Optional[float], pb_pct: Optional[float]) -> Optional[float]:
    """估值历史分位：PE(TTM) 5 年分位×0.6 + PB 5 年分位×0.4，分位越低分越高。

    原站 rule 还有“PE 高于行业中位数最多扣 20 分”，但 10 只样本的
    `dims_meta.industry_pe_median` 均为 false（行业 PE 中位数缺失），实际未扣分；
    我们同口径不做行业调整，不用自算中位数去补。
    """
    if pe_pct is None or pb_pct is None:
        return None
    return round(100.0 - (0.6 * float(pe_pct) + 0.4 * float(pb_pct)), 2)


def grade_of(score: Optional[float]) -> Tuple[Optional[str], Optional[str]]:
    """总分 → (评级, 动作)。阈值 80/65/50/35（v2.0 同档）。"""
    if score is None:
        return None, None
    if score >= 80:
        return "极品好股", "重点关注/逢低布局"
    if score >= 65:
        return "优质好股", "持有/逢跌收集"
    if score >= 50:
        return "一般好股", "中性观察"
    if score >= 35:
        return "谨慎观察", "谨慎/减仓"
    return "回避", "回避/排雷"


def stars_of(score: Optional[float]) -> Optional[float]:
    """五星 = 总分 / 20（0–5），保留 1 位。"""
    if score is None:
        return None
    return round(score / 20.0, 1)


def weighted_total(dim_scores: Dict[str, Optional[float]],
                   weights: Optional[Dict[str, float]] = None) -> Optional[float]:
    """九维加权总分：`total = Σ(value×weight) / Σweight`，缺失维度不参与分子分母。

    没有任何有效维度 → None（不返回 0）。权重合计 1.05 就是靠这个分母自动吃掉。
    """
    w = weights or SCORE_WEIGHTS
    num = 0.0
    den = 0.0
    for key, weight in w.items():
        score = dim_scores.get(key)
        if score is None:
            continue
        num += float(score) * float(weight)
        den += float(weight)
    if den <= 0:
        return None
    return round(num / den, 2)


def pct_rank(values: Sequence[Optional[float]], x: Optional[float]) -> Optional[float]:
    """x 在 values 中的分位（`<= x` 的占比 ×100）。样本 <5 → None（与 thermometer 同纪律）。"""
    if x is None:
        return None
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 5:
        return None
    le = sum(1 for v in vals if v <= float(x))
    return le / len(vals) * 100.0


def lowpoint_score(pct_from_low: Optional[float]) -> Optional[float]:
    """距年内低点涨幅 → 分（反向：越贴近低点分越高；涨幅 ≥100% 记 0）。"""
    if pct_from_low is None:
        return None
    return round(clamp(100.0 - float(pct_from_low), 0.0, 100.0), 2)


#: 经营稳定性（v2.0）分段线性映射 —— 从原站 123 只样本反解，全部残差 ≤0.34 分。
#: 输入：营收 CAGR（%）与增速变异系数；输出 0–100。
#: 形式：加性分段线性，CAGR 节点 [-30,-20,0,20]，CV 节点 [0.3,0.8]；
#: 训练区间 CAGR [-60.6, 58.6]、CV [0.06, 227.4]，区间外斜率接近 0（自然平延）。
STABILITY_COEF: Tuple[float, ...] = (
    50.05578, 0.003014, 1.503182, -1.009194, 0.755001, -1.252905,
    0.030536, -70.006907, 69.976352,
)


def stability_score(cagr: Optional[float], cv: Optional[float]) -> Optional[float]:
    """经营稳定性 = 营收 CAGR / 增速波动的分段线性分数（原站 123 样本反解，max 残差 0.34）。"""
    if cagr is None or cv is None:
        return None
    c = max(-60.0, min(60.0, float(cagr)))
    v = max(0.0, min(200.0, float(cv)))
    a0, a1, k1, k2, k3, k4, b1, b2, b3 = STABILITY_COEF
    val = (a0 + a1 * c
           + k1 * max(0.0, c + 30.0)
           + k2 * max(0.0, c + 20.0)
           + k3 * max(0.0, c)
           + k4 * max(0.0, c - 20.0)
           + b1 * v
           + b2 * max(0.0, v - 0.3)
           + b3 * max(0.0, v - 0.8))
    return round(clamp(val, 0.0, 100.0), 2)


ROE_LEVEL_KNOTS: Tuple[float, ...] = (-20.0, -10.0, 0.0, 10.0, 20.0, 30.0, 40.0, 50.0)
ROE_STD_KNOTS: Tuple[float, ...] = (0.0, 1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0)
ROE_COEF_BANK: Tuple[float, ...] = (
    -0.0768, 0.8324, 1.4084, 1.9845, 1.0508, 0.0, 0.0, 0.0, 0.0,
    -0.6659, 0.1095, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
)
ROE_COEF_GEN: Tuple[float, ...] = (
    24.2941, 0.0376, -0.1103, 4.0291, 1.2007, -4.2196, -0.9883, 0.0, 0.0,
    1.6182, -0.6621, -11.1537, 0.2539, -0.1143, 10.0393, 0.0825, -0.0636,
)


def roe_score(ttm: Optional[float], avg5: Optional[float], std5: Optional[float],
              bank: bool = False) -> Optional[float]:
    """ROE：0.4·均值 + 0.35·TTM + 0.25·标准差；银行/一般两套系数（各 40/125 样本，max 0.8/0.7）。"""
    if ttm is None or avg5 is None or std5 is None:
        return None
    t = clamp(round(float(ttm), 1), ROE_LEVEL_KNOTS[0], ROE_LEVEL_KNOTS[-1])
    a = clamp(round(float(avg5), 1), ROE_LEVEL_KNOTS[0], ROE_LEVEL_KNOTS[-1])
    s = clamp(round(float(std5), 1), ROE_STD_KNOTS[0], ROE_STD_KNOTS[-1])
    b = ROE_COEF_BANK if bank else ROE_COEF_GEN
    lvl = (0.4 * sum(b[i + 1] * max(0.0, a - k) for i, k in enumerate(ROE_LEVEL_KNOTS))
           + 0.35 * sum(b[i + 1] * max(0.0, t - k) for i, k in enumerate(ROE_LEVEL_KNOTS)))
    st = 0.25 * sum(b[9 + i] * max(0.0, s - k) for i, k in enumerate(ROE_STD_KNOTS))
    return round(clamp(b[0] + lvl + st, 0.0, 100.0), 2)


PROFIT_M_KNOTS: Tuple[float, ...] = (0.0, 1.0, 5.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0)
PROFIT_C_KNOTS: Tuple[float, ...] = (0.0, 0.4, 0.5, 0.8, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0)
PROFIT_V_KNOTS: Tuple[float, ...] = (0.0, 0.3, 0.6, 1.0, 1.5, 2.0, 4.0, 7.0, 8.0, 20.0)
PROFIT_COEF_BANK: Tuple[float, ...] = (
    4.5806, 7.6316, 5.7994, -1.5296, -10.6908, 0.9919, -1.9223, -0.375, 0.0229, 0.0,
    113.1889, 58.8564, -111.4682, 33.7564, -94.7605, 7.2212, -10.8105, 5.1149, -1.2282, 2.6721,
    -122.1741, -122.5176, 247.3048, -6.4243, 2.1866, 3.266, -5.2366, 15.2299, -11.4822, -0.1725,
)
PROFIT_COEF_GEN: Tuple[float, ...] = (
    21.0234, 21.2051, -13.7287, -3.9015, -1.1311, -1.228, -0.3796, -1.1714, 0.0, 0.0,
    112.3012, -20.1055, 28.6992, -58.1875, -69.0167, 7.4342, -2.2218, 1.6917, -1.414, 1.6237,
    -118.7123, -120.2891, 242.5558, -1.5357, 0.3832, -3.0348, 1.6468, -1.7206, 0.4713, 0.2409,
)


def profit_score(margin: Optional[float], cash: Optional[float], cv: Optional[float],
                 bank: bool = False) -> Optional[float]:
    """盈利：0.4·TTM扣非净利率 + 0.35·现金含量 + 0.25·单季扣非波动；银行/一般两套（40/81 样本，max 0.86/1.35）。"""
    if margin is None or cash is None or cv is None:
        return None
    m = clamp(round(float(margin), 1), PROFIT_M_KNOTS[0], PROFIT_M_KNOTS[-1])
    c = clamp(round(float(cash), 2), PROFIT_C_KNOTS[0], PROFIT_C_KNOTS[-1])
    v = clamp(round(float(cv), 2), PROFIT_V_KNOTS[0], PROFIT_V_KNOTS[-1])
    b = PROFIT_COEF_BANK if bank else PROFIT_COEF_GEN
    val = (b[0]
           + 0.4 * sum(b[1 + i] * max(0.0, m - k) for i, k in enumerate(PROFIT_M_KNOTS))
           + 0.35 * sum(b[10 + i] * max(0.0, c - k) for i, k in enumerate(PROFIT_C_KNOTS))
           + 0.25 * sum(b[20 + i] * max(0.0, v - k) for i, k in enumerate(PROFIT_V_KNOTS)))
    return round(clamp(val, 0.0, 100.0), 2)


#: 盈利边际变化（v2.0 第 4 维，权重 12%）：通用与券商两套分项权重
MARGIN_GEN_WEIGHTS: Tuple[Tuple[str, float], ...] = (
    ("kf_yoy", 0.35),
    ("rev_yoy", 0.30),
    ("ocf_yoy", 0.20),
    ("roe_chg", 0.15),
)
MARGIN_BROKER_WEIGHTS: Tuple[Tuple[str, float], ...] = (
    ("kf_yoy", 0.30),
    ("gmu_yoy", 0.25),
    ("rev_yoy", 0.25),
    ("roe_chg", 0.20),
)
_MARGIN_YOY_CURVE: Tuple[Tuple[float, float], ...] = (
    (-50.0, 5.0),
    (-20.0, 32.0),
    (0.0, 56.0),
    (20.0, 78.0),
    (50.0, 95.0),
    (100.0, 100.0),
)
_MARGIN_ROE_PP_CURVE: Tuple[Tuple[float, float], ...] = (
    (-10.0, 5.0),
    (-3.0, 35.0),
    (0.0, 56.0),
    (3.0, 80.0),
    (8.0, 96.0),
    (15.0, 100.0),
)


def _interp_curve(x: float, pts: Sequence[Tuple[float, float]]) -> float:
    """单调分段线性插值（端外平延）。"""
    if x <= pts[0][0]:
        return pts[0][1]
    if x >= pts[-1][0]:
        return pts[-1][1]
    for i in range(1, len(pts)):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        if x <= x1:
            return y0 + (x - x0) / (x1 - x0) * (y1 - y0)
    return pts[-1][1]


def margin_score(
    kf_yoy: Optional[float],
    rev_yoy: Optional[float],
    ocf_yoy: Optional[float],
    roe_chg: Optional[float],
    *,
    broker: bool = False,
    gmu_yoy: Optional[float] = None,
    base_neg: bool = False,
    narrowing: bool = False,
    turn_pos: bool = False,
) -> Optional[float]:
    """盈利边际变化（0–100）：按 eltdx 三大报表分行业计算。

    - 通用（非券商）：扣非累计同比 35% + 营收累计同比 30% + 经营现金流累计同比 20% + ROE(TTM) 同比百分点变化 15%；
      有效子项按真实权重重归一化。基期扣非 <= 0 时按扭亏/减亏/增亏给保守分并乘 0.7 置信系数。
    - 券商（nh==2）：单季扣非同比 30% + 单季归母同比 25% + 单季营收同比 25% + ROE 同比变动 20%。
    """
    if broker:
        parts: List[Tuple[Optional[float], float]] = [
            (_interp_curve(float(kf_yoy), _MARGIN_YOY_CURVE) if kf_yoy is not None else None, 0.30),
            (_interp_curve(float(gmu_yoy), _MARGIN_YOY_CURVE) if gmu_yoy is not None else None, 0.25),
            (_interp_curve(float(rev_yoy), _MARGIN_YOY_CURVE) if rev_yoy is not None else None, 0.25),
            (_interp_curve(float(roe_chg), _MARGIN_YOY_CURVE) if roe_chg is not None else None, 0.20),
        ]
    else:
        kf_s: Optional[float] = None
        if base_neg:
            if turn_pos:
                kf_s = 72.0
            elif narrowing:
                kf_s = 46.0
            else:
                kf_s = 22.0
        elif kf_yoy is not None:
            kf_s = _interp_curve(float(kf_yoy), _MARGIN_YOY_CURVE)

        parts = [
            (kf_s, 0.35),
            (_interp_curve(float(rev_yoy), _MARGIN_YOY_CURVE) if rev_yoy is not None else None, 0.30),
            (_interp_curve(float(ocf_yoy), _MARGIN_YOY_CURVE) if ocf_yoy is not None else None, 0.20),
            (_interp_curve(float(roe_chg), _MARGIN_ROE_PP_CURVE) if roe_chg is not None else None, 0.15),
        ]

    valid = [(s, w) for s, w in parts if s is not None]
    if not valid:
        return None
    raw = sum(s * w for s, w in valid) / sum(w for _, w in valid)
    if base_neg and not broker:
        # 基期为负时降低极端分波动，保留亏损收窄与否的区分度
        raw = 50.0 + (raw - 50.0) * 0.7
    return round(clamp(raw, 0.0, 100.0), 2)


# ---------------------------------------------------------------- 分支一：市场位置温度

B1_WEIGHTS: Dict[str, float] = {"pos": 0.30, "ma": 0.20, "mom": 0.15, "val": 0.25, "heat": 0.10}

B1_FACTOR_META: Dict[str, Dict[str, str]] = {
    "pos": {"name": "价格位置", "desc": "近 3 年价格区间分位（750 交易日）", "hint": "最低=0 钻石底 / 最高=100 地球顶"},
    "ma": {"name": "均线偏离", "desc": "收盘相对 250 日均线的偏离度", "hint": "50=贴合均线，越低越超跌"},
    "mom": {"name": "中期动量", "desc": "近 60 日涨跌幅", "hint": "50=走平，越低跌得越多"},
    "val": {"name": "估值位置", "desc": "中证 TTM PE 的 2012 年以来分位（窗口见注）", "hint": "越低=相对自身历史越便宜"},
    "heat": {"name": "成交热度", "desc": "成交额相对 20 日均额", "hint": "50=常态，越高越放量"},
}


def b1_factors_at(i: int, closes: Sequence[float], amounts: Sequence[float],
                  pe_sorted: Sequence[float], pe_now: Optional[float]) -> Dict[str, Optional[float]]:
    """第 i 个交易日的五因子分（0–100）。i 必须 >= 749。"""
    close = closes[i]
    win = closes[i - 749:i + 1]
    lo, hi = min(win), max(win)
    pos = (close - lo) / (hi - lo) * 100.0 if hi > lo else None
    ma250 = sum(closes[i - 249:i + 1]) / 250.0
    dev = (close / ma250 - 1.0) * 100.0 if ma250 else None
    ma_s = clamp(50.0 + 2.5 * dev) if dev is not None else None
    mom = (close / closes[i - 60] - 1.0) * 100.0 if closes[i - 60] else None
    mom_s = clamp(50.0 + 2.0 * mom) if mom is not None else None
    val_s = None
    if pe_now is not None and len(pe_sorted) >= 5:
        val_s = bisect.bisect_right(pe_sorted, pe_now) / len(pe_sorted) * 100.0
    avg20 = sum(amounts[i - 19:i + 1]) / 20.0
    ratio = amounts[i] / avg20 if avg20 else None
    heat_s = clamp(50.0 + 100.0 * (ratio - 1.0)) if ratio is not None else None
    return {"pos": pos, "ma": ma_s, "mom": mom_s, "val": val_s, "heat": heat_s}


def b1_total(scores: Dict[str, Optional[float]]) -> Optional[float]:
    """五因子加权总分。任一项缺失 → None（不补 0）。"""
    if any(scores.get(k) is None for k in B1_WEIGHTS):
        return None
    total = sum(float(scores[k]) * w for k, w in B1_WEIGHTS.items())
    return round(total, 2)


def build_branch1(dates: Sequence[str], closes: Sequence[float], amounts: Sequence[float],
                  pe_pairs: Sequence[Tuple[str, float]]) -> Dict[str, Any]:
    """按日线 + 中证 PE 序列算分支一（含近 3 年逐日温度序列）。

    `pe_pairs` 为 [(YYYY-MM-DD, pe)] 升序；交易日缺失 PE 时沿用上一可用值（不使用未来值）。
    """
    n = len(dates)
    if n < 750:
        raise ValueError("沪深300 日线不足 750 根，无法计算分支一的 750 日窗口")
    # PE 与交易日对齐（ffill）
    pe_aligned: List[Optional[float]] = []
    j = 0
    cur: Optional[float] = None
    for d in dates:
        while j < len(pe_pairs) and pe_pairs[j][0] <= d:
            cur = pe_pairs[j][1]
            j += 1
        pe_aligned.append(cur)

    start = max(749, n - 750)
    # 分位样本 = 该日之前（含）全部可用 PE，按**交易日**计数（缺失日沿用上一值，也计一天）
    pe_sorted: List[float] = sorted(p for p in pe_aligned[:start] if p is not None)
    totals: List[Optional[float]] = []
    factor_rows: List[Dict[str, Optional[float]]] = []
    for i in range(start, n):
        pe_now = pe_aligned[i]
        if pe_now is not None:
            bisect.insort(pe_sorted, pe_now)
        scores = b1_factors_at(i, closes, amounts, pe_sorted, pe_now)
        factor_rows.append(scores)
        totals.append(b1_total(scores))

    last_scores = factor_rows[-1]
    factors = []
    for key in ("pos", "ma", "mom", "val", "heat"):
        meta = B1_FACTOR_META[key]
        value = last_scores.get(key)
        factors.append({
            "key": key,
            "name": meta["name"],
            "desc": meta["desc"],
            "hint": meta["hint"],
            "value": None if value is None else round(value, 1),
            "weight": round(B1_WEIGHTS[key] * 100),
            "contrib": None if value is None else round(value * B1_WEIGHTS[key], 1),
        })

    # 近 3 年曲线：原站约每周一个点（每 3 个交易日），末点必留
    idx = list(range(start, n, 3))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    series = {
        "dates": [dates[i] for i in idx],
        "temp": [None if totals[i - start] is None else round(totals[i - start], 1) for i in idx],
        "close": [round(closes[i], 2) for i in idx],
    }

    def _at(back: int) -> Optional[float]:
        k = n - 1 - back
        if k < start:
            return None
        v = totals[k - start]
        return None if v is None else round(v, 1)

    pe_now = pe_aligned[-1]
    pe_first = pe_pairs[0][0] if pe_pairs else None
    return {
        "as_of": dates[-1],
        "index_close": round(closes[-1], 2),
        "index_chg_20d": round((closes[-1] / closes[-21] - 1.0) * 100.0, 2) if n > 21 else None,
        "temp": _at(0),
        "temp_prev": _at(1),
        "temp_20d_ago": _at(20),
        "factors": factors,
        "series": series,
        "valuation": {
            "pe": None if pe_now is None else round(pe_now, 2),
            "pct": None if last_scores.get("val") is None else round(last_scores["val"], 2),
            "n": len(pe_sorted),
            "first": pe_first,
        },
        "window": {"price": 750, "ma": 250, "mom": 60, "heat": 20},
    }
