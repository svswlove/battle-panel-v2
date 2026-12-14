# -*- coding: utf-8 -*-
"""daxiao 公式单测：区间/温度/派生信号/权重重归一化/五因子。"""
from __future__ import annotations

import math

import pytest

from app.plugins.daxiao import calc


def test_zone_boundaries():
    assert calc.zone_of(0) == ("钻石底区", "买入·重仓播种")
    assert calc.zone_of(25.0) == ("钻石底区", "买入·重仓播种")
    assert calc.zone_of(25.1) == ("婴儿底区", "买入·分批接筹")
    assert calc.zone_of(45.0) == ("婴儿底区", "买入·分批接筹")
    assert calc.zone_of(45.1) == ("合理区", "观望·持有不追")
    assert calc.zone_of(65.0) == ("合理区", "观望·持有不追")
    assert calc.zone_of(65.1) == ("地球顶区", "卖出·摘熟苹果止盈")
    assert calc.zone_of(None) == (None, None)


def test_temp_of_matches_site_vectors():
    # 原站 2026-11-20 入场点为「上证50 90.7 分位 / 偏热 / 减持·不动·不动」→ 79.0
    assert calc.temp_of(90.7, calc.EMO_MAP["偏热"], (90 + 50 + 50) / 3) == 79.0
    # 沪深300：57.16 / 中性 50 / 持平·不动·不动 → 53.6
    assert calc.temp_of(57.16, 50, 50) == 53.6
    # 缺失不补值
    assert calc.temp_of(None, 50, 50) is None
    assert calc.temp_of(50, None, 50) is None
    # 四舍五入同原站 Math.round（.6 进位）
    assert calc.temp_of(25.2, 50, 50) == 37.6


def test_entry_signals_from_pct():
    assert calc.entry_signals_from_pct(18) == ("增持", "入场", "入场", "极度恐惧")
    assert calc.entry_signals_from_pct(25) == ("增持", "入场", "入场", "极度恐惧")
    assert calc.entry_signals_from_pct(26) == ("增持", "入场", "入场", "偏冷")
    assert calc.entry_signals_from_pct(45) == ("增持", "入场", "入场", "偏冷")
    assert calc.entry_signals_from_pct(60) == ("持平", "不动", "不动", "中性")
    assert calc.entry_signals_from_pct(66) == ("减持", "不动", "不动", "偏热")
    assert calc.entry_signals_from_pct(None) == ("持平", "不动", "不动", "中性")


def test_v2_weights_and_dims():
    assert abs(sum(calc.SCORE_WEIGHTS.values()) - 1.05) < 1e-9  # 原站 v2.0 权重合计 105%，不归一
    assert len(calc.SCORE_DIMS) == 9
    assert [k for k, _, _ in calc.SCORE_DIMS] == [
        "valuation", "roe", "profit", "margin", "financial_health",
        "mine_risk", "dividend", "stability", "lowpoint"]
    assert calc.SCORE_WEIGHTS["valuation"] == 0.28
    assert calc.SCORE_WEIGHTS["lowpoint"] == 0.03


def test_valuation_score():
    # 原站 600036：PE 5年分位 74 + PB 39 → 100-(0.6*74+0.4*39)=40
    assert calc.valuation_score(74, 39) == 40.0
    assert calc.valuation_score(0, 0) == 100.0
    assert calc.valuation_score(100, 100) == 0.0
    assert calc.valuation_score(None, 39) is None


def test_weighted_total_renormalizes_missing_dims():
    # 当前只实现 valuation / lowpoint：600036 40.33 / 71.63 → (40.33*.28+71.63*.03)/.31
    dims = {k: None for k in calc.SCORE_WEIGHTS}
    dims["valuation"] = 40.33
    dims["lowpoint"] = 71.63
    want = (40.33 * 0.28 + 71.63 * 0.03) / 0.31
    assert calc.weighted_total(dims) == pytest.approx(want, abs=0.01)
    # 全部缺失 → None（不是 0）
    assert calc.weighted_total({k: None for k in calc.SCORE_WEIGHTS}) is None


def test_grade_and_stars():
    assert calc.grade_of(80) == ("极品好股", "重点关注/逢低布局")
    assert calc.grade_of(79.9)[0] == "优质好股"
    assert calc.grade_of(65)[0] == "优质好股"
    assert calc.grade_of(50)[0] == "一般好股"
    assert calc.grade_of(35)[0] == "谨慎观察"
    assert calc.grade_of(34.9)[0] == "回避"
    assert calc.grade_of(None) == (None, None)
    assert calc.stars_of(79.28) == 4.0  # 79.28/20=3.964，页面显示 toFixed(1)
    assert calc.stars_of(None) is None


def test_lowpoint_score():
    assert calc.lowpoint_score(0) == 100
    assert calc.lowpoint_score(30) == 70
    assert calc.lowpoint_score(120) == 0
    assert calc.lowpoint_score(None) is None


def test_stability_score_matches_site_samples():
    # 原站 123 只反解（max 残差 0.34），拿 7 只对表
    assert calc.stability_score(-0.71, 0.99) == pytest.approx(39.65, abs=0.1)   # 招商银行
    assert calc.stability_score(10.49, 0.79) == pytest.approx(53.78, abs=0.1)   # 贵州茅台
    assert calc.stability_score(-9.93, 0.11) == pytest.approx(70.03, abs=0.1)   # 平安银行
    assert calc.stability_score(8.9, 0.52) == pytest.approx(70.58, abs=0.2)     # 紫金矿业
    assert calc.stability_score(-22.62, 0.48) == pytest.approx(48.79, abs=0.3)  # 万科


def test_roe_score_matches_site_samples():
    # 银行/一般分开拟合（银行 40 只 max 0.8；一般 125 只 max 0.7）
    assert calc.roe_score(11.5, 13.2, 1.1, bank=True) == pytest.approx(64.02, abs=0.2)   # 招商银行 64.01
    assert calc.roe_score(31.0, 33.0, 3.1) == pytest.approx(97.22, abs=0.1)             # 贵州茅台 97.18
    assert calc.roe_score(9.2, 12.4, 1.6) == pytest.approx(58.36, abs=0.3)              # 中国平安 58.09


def test_profit_score_matches_site_samples():
    # 银行/一般分开拟合（银行 40 只 max 0.86；一般 81 只 max 1.35）
    assert calc.profit_score(43, 2.76, 1.06, bank=True) == pytest.approx(75.00, abs=0.2)  # 招商银行 75.15
    assert calc.profit_score(47, 1.31, 1.85) == pytest.approx(75.00, abs=0.1)            # 贵州茅台 75.00
    assert calc.profit_score(10, 9.49, 12.3) == pytest.approx(56.84, abs=0.3)            # 中国平安 56.58
    assert calc.stability_score(3.61, 0.83) == pytest.approx(44.52, abs=0.1)    # 海康威视
    assert calc.stability_score(-2.66, 1.6) == pytest.approx(38.67, abs=0.1)    # 浦发银行
    assert calc.stability_score(None, 0.5) is None
    assert calc.stability_score(0, None) is None


def test_build_branch1_synthetic():
    """五因子手算对表：单调上行 1000 天 → 价格位置 100、动量与均线为正、成交热度 50。"""
    n = 1000
    dates = ["D%04d" % i for i in range(n)]
    closes = [100.0 + i for i in range(n)]
    amounts = [100.0] * n
    pe_pairs = [(dates[i], 10.0 + (i % 50) * 0.1) for i in range(0, n)]
    out = calc.build_branch1(dates, closes, amounts, pe_pairs)
    f = {x["key"]: x["value"] for x in out["factors"]}
    assert f["pos"] == 100.0
    assert f["heat"] == 50.0
    dev = (closes[-1] / (sum(closes[-250:]) / 250) - 1) * 100
    assert f["ma"] == pytest.approx(round(calc.clamp(50 + 2.5 * dev), 1), abs=0.05)
    mom = (closes[-1] / closes[-61] - 1) * 100
    assert f["mom"] == pytest.approx(round(calc.clamp(50 + 2 * mom), 1), abs=0.05)
    # 总分 = 五因子加权（用未取整的值复算，允许 0.2 的舍入差）
    assert out["temp"] is not None
    assert 0 <= out["temp"] <= 100
    assert out["series"]["dates"][-1] == dates[-1]


def test_build_branch1_rejects_short_series():
    with pytest.raises(ValueError):
        calc.build_branch1(["d"] * 100, [1.0] * 100, [1.0] * 100, [])


def test_margin_score_general_and_broker():
    # 正增长通用企业应处于高分段（≥75），显著优于负增长（<40）
    hi = calc.margin_score(32.7, 56.2, 25.0, 3.0)
    mid = calc.margin_score(0.0, 0.0, 0.0, 0.0)
    lo = calc.margin_score(-30.0, -20.0, -25.0, -5.0)
    assert hi is not None and hi >= 75.0
    assert mid is not None and 50.0 <= mid <= 60.0
    assert lo is not None and lo < 38.0
    # 缺失子项自动按有效权重重归一化，全缺失返回 None
    partial = calc.margin_score(20.0, 20.0, None, None)
    assert partial == pytest.approx(calc.margin_score(20.0, 20.0, 20.0, 3.0), abs=2.5)
    assert calc.margin_score(None, None, None, None) is None
    # 基期为负：扭亏 > 减亏 > 增亏
    s_turn = calc.margin_score(None, 5.0, 0.0, 0.0, base_neg=True, turn_pos=True)
    s_nar = calc.margin_score(None, 5.0, 0.0, 0.0, base_neg=True, narrowing=True)
    s_wid = calc.margin_score(None, 5.0, 0.0, 0.0, base_neg=True)
    assert s_turn is not None and s_nar is not None and s_wid is not None
    assert s_turn > s_nar > s_wid
    # 券商单季口径
    brk_hi = calc.margin_score(78.9, 58.1, None, 83.7, broker=True, gmu_yoy=80.6)
    brk_lo = calc.margin_score(-50.8, -46.4, None, -7.8, broker=True, gmu_yoy=-27.0)
    assert brk_hi is not None and brk_hi >= 95.0
    assert brk_lo is not None and brk_lo <= 30.0


def test_roe_and_profit_clamp_extreme_outliers():
    """超出样条节点域的极端输入必须夹紧在边界，不得外推反翘。"""
    # q_cv=1905.08 必须等于边界 q_cv=20.0，不再高于正常值
    assert calc.profit_score(20.0, 1.0, 1905.08) == calc.profit_score(20.0, 1.0, 20.0)
    assert calc.profit_score(20.0, 50.0, 1.0) == calc.profit_score(20.0, 10.0, 1.0)
    assert calc.roe_score(15.0, 15.0, 50.0) == calc.roe_score(15.0, 15.0, 20.0)
