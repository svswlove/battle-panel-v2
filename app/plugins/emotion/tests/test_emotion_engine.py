# -*- coding: utf-8 -*-
"""情绪打分 v2.0 · 口径与现算纯函数单测（零 IO、零数据库）。

覆盖：
1. engine v2.0：档位、滚动中位/分位、3C 涨停连板率（基准 20%、分母 <10 保护）、
   dt==0 & zt==0 边界防护、4A 盘中到达进度曲线与线性插值、盘中因子 1 中枢缩放、
   早盘 zt_ever <10 炸板保护、`score_live_point` 历史窗口零污染。
2. calc v2.0：沪深非 ST 白名单（剔北交所/B 股/指数/ETF/ST/退/盘中 N&C）、
   Decimal ROUND_HALF_UP 涨跌停价、corp_action & factor 除权昨收修正、
   新股前 5 日守门（`stock_first_date > db_min_date` 仅剔真新股、不误清便携库前 5 天）、
   盘口真封板/清盘态回落、三口径晋级率 `promotions_detail` 与昨涨停溢价 `premium`。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.emotion import calc, engine  # noqa: E402


# ---------------------------------------------------------------- 档位 & 常量

def test_v2_caliber_constants():
    assert engine.CALIBER_VERSION == "v2.0"
    assert engine.CALIBER_REVISED == "2026-12-14"
    assert engine.PROMOTION_BASE == pytest.approx(0.20)
    assert engine.MIN_PROMOTION_SAMPLE == 10
    assert engine.BURST_BASE == pytest.approx(0.20)
    assert engine.BURST_SIGN == -1
    assert engine.FACTOR_LABELS["promotion"] == "涨停连板率"


@pytest.mark.parametrize("score,label", [
    (100.0, "亢奋"), (70.0, "亢奋"), (69.99, "偏热"), (55.0, "偏热"),
    (54.99, "中性"), (40.0, "中性"), (39.99, "偏冷"), (25.0, "偏冷"),
    (24.99, "冰点"), (0.0, "冰点"),
])
def test_band_boundaries(score, label):
    assert engine.band_of(score) == label


def test_band_none_passthrough():
    assert engine.band_of(None) is None


# ---------------------------------------------------------------- 滚动分位

def test_rolling_median_includes_today_and_uses_available_samples():
    vals = [10.0, 20.0, 30.0, 40.0]
    out = engine.rolling_median(vals, window=60)
    assert out == [10.0, 15.0, 20.0, 25.0]


def test_rolling_median_window_length():
    vals = [1.0, 2.0, 3.0, 100.0]
    out = engine.rolling_median(vals, window=3)
    assert out == [1.0, 1.5, 2.0, 3.0]


def test_rolling_median_skips_none():
    assert engine.rolling_median([None, 5.0, None], window=60) == [None, 5.0, 5.0]


def test_pct_rank_ties_count_half():
    sample = [1.0, 2.0, 2.0, 3.0, 4.0]
    assert engine.pct_rank(sample, 2.0) == pytest.approx(0.4)
    assert engine.pct_rank(sample, 1.0) == pytest.approx(0.1)
    assert engine.pct_rank(sample, 5.0) == pytest.approx(1.0)


def test_pct_rank_needs_enough_samples():
    assert engine.pct_rank([1.0, 2.0], 2.0) is None
    assert engine.pct_rank([1.0] * 5, None) is None


# ---------------------------------------------------------------- 六因子公式（v2.0 3C）

TODAY = {"zt_total": 39, "zt_ever": 64, "dt_total": 42, "height": 4, "lb2plus": 10}


def _by_key(factors):
    return {f["key"]: f for f in factors}


def test_six_factors_v2_points():
    """v2.0 口径：涨停 39 / 曾涨停 64 / 跌停 42 / 最高 4 板 / 连板 10 / 3C 晋级率 25%（分母 60）。"""
    factors = _by_key(engine.score_factors(
        TODAY, zt_threshold=60.5, promotion_rate=0.25, lb_percentile=0.2959, promotion_base=60))
    assert len(factors) == 6
    assert factors["zt_total"]["points"] == pytest.approx(-8.6)
    assert factors["promotion"]["participated"] is True
    assert factors["promotion"]["threshold"] == pytest.approx(0.20)
    assert factors["promotion"]["points"] == pytest.approx(5.0)          # (0.25 − 0.20) × 100
    assert "涨停连板率" in factors["promotion"]["note"]
    assert factors["burst"]["points"] == pytest.approx(-19.06)          # 20 − 39.06
    assert factors["burst"]["raw"] == pytest.approx(round((64 - 39) / 64, 4))
    assert factors["dt_vs_zt"]["points"] == pytest.approx(-10.0)
    assert factors["height"]["points"] == pytest.approx(0.0)
    assert factors["lb2plus"]["points"] == pytest.approx(-4.08)
    assert sum(1 for f in factors.values() if f["participated"]) == 6


def test_promotion_small_sample_guard():
    """分母 <10 只不给分；≥10 只按 20% 基准算。"""
    small = _by_key(engine.score_factors(
        TODAY, zt_threshold=60.5, promotion_rate=0.40, lb_percentile=0.5, promotion_base=9))
    assert small["promotion"]["participated"] is False
    assert small["promotion"]["points"] == 0.0
    assert "样本不足" in small["promotion"]["note"]

    ok = _by_key(engine.score_factors(
        TODAY, zt_threshold=60.5, promotion_rate=0.35, lb_percentile=0.5, promotion_base=10))
    assert ok["promotion"]["participated"] is True
    assert ok["promotion"]["points"] == pytest.approx(15.0)             # (0.35 − 0.20) × 100


def test_promotion_without_sample_still_scores():
    """旧库原值无分母样本时按 20% 基准参与，不跨源硬拼分母。"""
    factors = _by_key(engine.score_factors(
        TODAY, zt_threshold=60.5, promotion_rate=0.10, lb_percentile=0.5, promotion_base=None))
    assert factors["promotion"]["participated"] is True
    assert factors["promotion"]["points"] == pytest.approx(-10.0)       # (0.10 − 0.20) × 100


@pytest.mark.parametrize("zt,dt,expect", [
    (39, 42, -10.0),
    (60, 40, 10.0),
    (60, 41, 0.0),
    (60, 40.0, 10.0),
    (0, 0, 0.0),       # 0 涨停 0 跌停 → 无方向（不误给 +10）
])
def test_dt_vs_zt_directions(zt, dt, expect):
    factors = _by_key(engine.score_factors(
        {"zt_total": zt, "zt_ever": zt, "dt_total": dt, "height": 4, "lb2plus": 10},
        zt_threshold=zt, promotion_rate=0.20, lb_percentile=0.5))
    assert factors["dt_vs_zt"]["points"] == pytest.approx(expect)


@pytest.mark.parametrize("height,expect", [(2, -10.0), (3, 0.0), (4, 0.0), (5, 10.0), (8, 10.0)])
def test_height_steps(height, expect):
    factors = _by_key(engine.score_factors(
        {"zt_total": 50, "zt_ever": 50, "dt_total": 1, "height": height, "lb2plus": 10},
        zt_threshold=50, promotion_rate=0.20, lb_percentile=0.5))
    assert factors["height"]["points"] == pytest.approx(expect)


def test_zt_points_clamped():
    high = _by_key(engine.score_factors(
        {"zt_total": 300, "zt_ever": 300, "dt_total": 0, "height": 6, "lb2plus": 10},
        zt_threshold=50, promotion_rate=0.20, lb_percentile=0.5))
    assert high["zt_total"]["points"] == pytest.approx(20.0)
    low = _by_key(engine.score_factors(
        {"zt_total": 0, "zt_ever": 0, "dt_total": 0, "height": 6, "lb2plus": 10},
        zt_threshold=100, promotion_rate=0.20, lb_percentile=0.5))
    assert low["zt_total"]["points"] == pytest.approx(-20.0)


def test_missing_factors_do_not_participate():
    factors = _by_key(engine.score_factors(
        {"zt_total": 39, "zt_ever": None, "dt_total": 42, "height": None, "lb2plus": None},
        zt_threshold=60.5, promotion_rate=None, lb_percentile=None))
    assert factors["promotion"]["participated"] is False
    assert factors["burst"]["participated"] is False
    assert factors["height"]["participated"] is False
    assert factors["lb2plus"]["participated"] is False
    assert factors["zt_total"]["participated"] is True


def test_burst_zero_ever_is_unavailable():
    factors = _by_key(engine.score_factors(
        {"zt_total": 0, "zt_ever": 0, "dt_total": 0, "height": 5, "lb2plus": 5},
        zt_threshold=50, promotion_rate=0.20, lb_percentile=0.5))
    assert factors["burst"]["participated"] is False


# ---------------------------------------------------------------- 4A 盘中进度曲线 & 护栏

@pytest.mark.parametrize("hm,expect", [
    ("09:30", 0.30),   # 下限钳位 0.30
    ("09:35", 0.30),
    ("09:40", 0.355),  # 09:35(0.30) ~ 09:45(0.41) 中点
    ("09:45", 0.41),
    ("10:00", 0.52),
    ("10:15", 0.59),   # 10:00(0.52) ~ 10:30(0.66) 中点
    ("10:30", 0.66),
    ("11:30", 0.82),
    ("12:15", 0.82),   # 午休平台
    ("13:00", 0.82),
    ("13:30", 0.92),
    ("14:00", 0.94),
    ("14:30", 1.00),
    ("15:00", 1.00),
])
def test_intraday_zt_progress_curve(hm, expect):
    assert engine.intraday_zt_progress(hm) == pytest.approx(expect, abs=1e-4)


def test_live_factor1_scaling_and_burst_guard():
    """4A：盘中因子 1 按 p(t) 缩放中枢并透出 raw_threshold/progress；ever < 10 炸板不给分。"""
    row_early = {"zt_total": 20, "zt_ever": 8, "dt_total": 2, "height": 5, "lb2plus": 12}
    f_early = _by_key(engine.score_factors(
        row_early,
        zt_threshold=60.0,
        promotion_rate=0.25,
        lb_percentile=0.5,
        promotion_base=40,
        is_live=True,
        live_progress=0.30,
    ))
    zt_f = f_early["zt_total"]
    assert zt_f["threshold"] == pytest.approx(18.0)          # 60 * 0.30
    assert zt_f["raw_threshold"] == pytest.approx(60.0)
    assert zt_f["progress"] == pytest.approx(0.30)
    assert zt_f["points"] == pytest.approx(0.8)              # (20 - 18) * 0.4
    assert "同时段预期" in zt_f["note"] and "30%" in zt_f["note"]

    # 早盘 zt_ever=8 < 10 → 炸板暂不给分
    burst_f = f_early["burst"]
    assert burst_f["participated"] is False
    assert burst_f["points"] == 0.0
    assert "早盘曾涨停样本不足（<10 只），暂不给分" in burst_f["note"]

    # 盘中 zt_ever=10 → 恢复正常打分；收盘态 zt_ever=8 也不受早盘护栏影响
    f_ok = _by_key(engine.score_factors(
        {"zt_total": 8, "zt_ever": 10, "dt_total": 0, "height": 5, "lb2plus": 10},
        zt_threshold=60.0, promotion_rate=0.20, lb_percentile=0.5, promotion_base=40,
        is_live=True, live_progress=0.52,
    ))
    assert f_ok["burst"]["participated"] is True
    assert f_ok["burst"]["points"] == pytest.approx(0.0)     # burst=20% -> 0

    f_close_small = _by_key(engine.score_factors(
        {"zt_total": 4, "zt_ever": 8, "dt_total": 0, "height": 3, "lb2plus": 2},
        zt_threshold=60.0, promotion_rate=0.20, lb_percentile=0.5, promotion_base=40,
        is_live=False,
    ))
    assert f_close_small["burst"]["participated"] is True    # 收盘态正常给分


def test_score_live_point_does_not_pollute_history_window():
    """盘中实时点用历史收盘 60 日窗口作基准，绝不把今日半成品塞进中枢。"""
    hist = [
        {"trade_date": f"202609{i:02d}", "zt_total": 60, "zt_ever": 80, "dt_total": 2, "height": 4, "lb2plus": 10}
        for i in range(1, 11)
    ]
    live_row = {"trade_date": "20260911", "zt_total": 18, "zt_ever": 22, "dt_total": 1, "height": 5, "lb2plus": 10}
    pt = engine.score_live_point(
        live_row, hist, promotion_rate=0.20, promotion_base=60, live_progress=0.30
    )
    assert pt["zt_threshold"] == pytest.approx(60.0)         # 纯历史收盘中枢，不被 18 拉低
    assert pt["sample_n"] == 10
    zt_f = _by_key(pt["factors"])["zt_total"]
    assert zt_f["threshold"] == pytest.approx(18.0)          # 60 * 0.30
    assert zt_f["points"] == pytest.approx(0.0)


# ---------------------------------------------------------------- 序列合成

def _rows():
    return [
        {"trade_date": "20260801", "zt_total": 100, "zt_ever": 120, "dt_total": 0, "height": 6, "lb2plus": 20},
        {"trade_date": "20260804", "zt_total": 80, "zt_ever": 100, "dt_total": 1, "height": 5, "lb2plus": 18},
        {"trade_date": "20260805", "zt_total": 40, "zt_ever": 70, "dt_total": 30, "height": 3, "lb2plus": 8},
    ]


def test_series_total_is_base_plus_factors_and_clamped():
    series = engine.score_series(_rows(), {"20260805": 0.05})
    for point in series:
        parts = sum(f["points"] for f in point["factors"] if f["participated"])
        assert point["score"] == pytest.approx(max(0.0, min(100.0, 50.0 + parts)), abs=0.01)
    assert [p["n_factors"] for p in series] == [4, 4, 5]


def test_series_zt_threshold_uses_rolling_window():
    series = engine.score_series(_rows(), {})
    assert series[0]["zt_threshold"] == pytest.approx(100.0)
    assert series[1]["zt_threshold"] == pytest.approx(90.0)
    assert series[2]["zt_threshold"] == pytest.approx(80.0)


def test_series_accepts_dict_samples():
    rows = _rows()
    series = engine.score_series(rows, {"20260805": {"rate": 0.40, "base": 4}})
    promo = next(f for f in series[-1]["factors"] if f["key"] == "promotion")
    assert promo["participated"] is False
    series2 = engine.score_series(rows, {"20260805": {"rate": 0.40, "base": 12}})
    promo2 = next(f for f in series2[-1]["factors"] if f["key"] == "promotion")
    assert promo2["participated"] is True


# ---------------------------------------------------------------- calc.py 现算纯函数

def test_calc_universe_filters_hs_st_bj_nc():
    raw_names = {
        "names": {
            "600519": "贵州茅台",
            "688981": "中芯国际",
            "000001": "平安银行",
            "300750": "宁德时代",
            "600111": "*ST测试",
            "000222": "st小写",
            "300333": "某某退",
            "301661": "C猎奇",
            "603999": "N新股",
            "920001": "北交一",
            "830799": "旧北交",
            "430047": "老三板",
            "900901": "沪B股",
            "200002": "深B股",
        }
    }
    parsed = calc.parse_stock_names(raw_names)
    assert set(parsed.keys()) == {
        "600519.SH", "688981.SH", "000001.SZ", "300750.SZ",
        "600111.SH", "000222.SZ", "300333.SZ", "301661.SZ", "603999.SH",
    }
    # 历史过滤：剔 ST / 退，保留 N/C（历史靠 5 日守门）
    hist_elig = calc.filter_eligible_names(parsed, exclude_nc=False)
    assert "600111.SH" not in hist_elig
    assert "000222.SZ" not in hist_elig
    assert "300333.SZ" not in hist_elig
    assert "301661.SZ" in hist_elig
    # 盘中过滤：额外剔 N / C 前缀
    live_elig = calc.filter_eligible_names(parsed, exclude_nc=True)
    assert "301661.SZ" not in live_elig
    assert "603999.SH" not in live_elig
    assert set(live_elig.keys()) == {"600519.SH", "688981.SH", "000001.SZ", "300750.SZ"}
    # 指数 000001.SH 不是沪深 A 股（00.SZ 才是）
    assert calc.is_hs_a_share("000001.SH") is False
    assert calc.is_hs_a_share("000001.SZ") is True


def test_calc_limit_prices_decimal_round_half_up():
    # 10.05 * 1.10 = 11.055 -> ROUND_HALF_UP = 11.06（Python 内置 round 会银行家舍入到 11.06/偶，此处测 10.15）
    # 10.15 * 1.10 = 11.165 -> ROUND_HALF_UP = 11.17（round(11.165, 2) 浮点可能得 11.16）
    up10, dn10 = calc.limit_prices("600001.SH", 10.15)
    assert up10 == pytest.approx(11.17)
    assert dn10 == pytest.approx(9.14)    # 10.15 * 0.90 = 9.135 -> 9.14

    # 20cm 双创
    up20, dn20 = calc.limit_prices("300001.SZ", 10.00)
    assert up20 == pytest.approx(12.00)
    assert dn20 == pytest.approx(8.00)
    up68, dn68 = calc.limit_prices("688001.SH", 10.02)
    assert up68 == pytest.approx(12.02)   # 10.02 * 1.2 = 12.024 -> 12.02
    assert dn68 == pytest.approx(8.02)    # 10.02 * 0.8 = 8.016 -> 8.02


def test_calc_orderbook_seal_and_clearing_fallback():
    # 盘中真封板：ask_vol1==0 封死；ask_vol1>0 触板未封（zt=False, zt_ever=True）
    assert calc.classify_bar("600001.SH", 10.0, 11.0, 11.0, ask_vol1=0, bid_vol1=5000, use_orderbook=True) == (True, True, False)
    assert calc.classify_bar("600001.SH", 10.0, 11.0, 11.0, ask_vol1=120, bid_vol1=500, use_orderbook=True) == (False, True, False)
    # 盘中真跌停：bid_vol1==0 and ask_vol1>0
    assert calc.classify_bar("600001.SH", 10.0, 9.0, 9.5, ask_vol1=3000, bid_vol1=0, use_orderbook=True) == (False, False, True)
    assert calc.classify_bar("600001.SH", 10.0, 9.0, 9.5, ask_vol1=3000, bid_vol1=50, use_orderbook=True) == (False, False, False)
    # 清盘态买卖全 0 → 优雅回落价格判定（绝不把全市场误判 100% 炸板）
    assert calc.classify_bar("600001.SH", 10.0, 11.0, 11.0, ask_vol1=0, bid_vol1=0, use_orderbook=True) == (True, True, False)
    assert calc.classify_bar("600001.SH", 10.0, 9.0, 9.5, ask_vol1=0, bid_vol1=0, use_orderbook=True) == (False, False, True)
    # 缺失盘口量 → 回落价格判定
    assert calc.classify_bar("600001.SH", 10.0, 11.0, 11.0, use_orderbook=True) == (True, True, False)


def test_calc_daily_metrics_ipo_guard_ex_div_promos_and_premium():
    """端到端纯函数验证：新股前 5 日守门 + 除权修正 + 三口径晋级率 + 昨涨停溢价。"""
    # 7 个交易日：d0..d6
    dates = [f"2026100{i}" for i in range(1, 8)]
    bars = {
        # 老股 A（首板 d1 -> 2板 d2 -> 3板 d3 -> d4 断板涨 +5%）
        "600001.SH": [
            (dates[0], 10.0, 10.0, 10.0, 10.0),
            (dates[1], 10.5, 11.0, 10.5, 11.0),    # ZT (1B)
            (dates[2], 11.5, 12.1, 11.5, 12.1),    # ZT (2B)
            (dates[3], 12.8, 13.31, 12.8, 13.31),  # ZT (3B)
            (dates[4], 13.5, 14.0, 13.4, 13.98),   # ~+5.03%
            (dates[5], 14.0, 14.1, 13.9, 14.0),
            (dates[6], 14.0, 14.2, 13.9, 14.1),
        ],
        # 老股 B（d1 涨停 1B -> d2 断板跌 -2%；d3 除权 m=1.4, c=0.2，除权昨收=(10.78-0.2)/1.4=7.56，涨停=8.32）
        "600002.SH": [
            (dates[0], 10.0, 10.0, 10.0, 10.0),
            (dates[1], 10.2, 11.0, 10.2, 11.0),    # ZT (1B)
            (dates[2], 10.9, 11.0, 10.7, 10.78),   # -2.0%
            (dates[3], 7.80, 8.32, 7.80, 8.32),    # 除权后涨停 1B（不除权会被误判跌停！）
            (dates[4], 8.50, 9.15, 8.50, 9.15),    # ZT (2B)
            (dates[5], 9.20, 9.50, 9.10, 9.20),
            (dates[6], 9.20, 9.30, 9.10, 9.20),
        ],
        # 新股 C（d1 上市 > db_min_date=d0：d1..d5 为前 5 日全部豁免，即使暴涨 +50% 也不算涨停；d6 第 6 日涨停计入！）
        "600003.SH": [
            (dates[1], 10.0, 18.0, 10.0, 15.0),    # 上市第 1 日（无昨收）
            (dates[2], 16.0, 20.0, 15.0, 20.0),    # 第 2 日 (+33%，豁免)
            (dates[3], 20.0, 25.0, 20.0, 25.0),    # 第 3 日 (+25%，豁免)
            (dates[4], 25.0, 30.0, 25.0, 30.0),    # 第 4 日 (+20%，豁免)
            (dates[5], 30.0, 35.0, 30.0, 35.0),    # 第 5 日 (+16%，豁免)
            (dates[6], 36.0, 38.5, 36.0, 38.5),    # 第 6 日 (+10% = 38.50，正式计入涨停！)
        ],
        # ST 股（放宽至 10% 后封板也不得计入）
        "600004.SH": [
            (d, 10.0, 11.0, 10.0, 11.0) for d in dates
        ],
        # 北交所（剔除）
        "920001.BJ": [
            (d, 10.0, 13.0, 10.0, 13.0) for d in dates
        ],
    }
    names = calc.filter_eligible_names({
        "600001.SH": "老股甲",
        "600002.SH": "老股乙",
        "600003.SH": "新股丙",
        "600004.SH": "*ST壳股",
        "920001.BJ": "北交股",
    })
    corp_actions = {"600002.SH": [(dates[3], 1.4, 0.2)]}

    days, last_streaks, recent_ipos = calc.compute_daily_metrics(
        bars,
        eligible_names=names,
        corp_actions=corp_actions,
        stock_first_dates={"600003.SH": dates[1]},
        db_min_date=dates[0],
    )
    by_d = {d["trade_date"]: d for d in days}

    # d1：老股 A/B 双首板，新股 C 首日不计，ST/BJ 已剔除
    assert by_d[dates[1]]["zt_total"] == 2
    assert by_d[dates[1]]["height"] == 1
    assert by_d[dates[1]]["promotions_detail"]["all_zt"]["rate"] is None  # 无昨日涨停池

    # d2：昨日全涨停 {A(1B), B(1B)} -> 今日仅 A 晋级 2B，B 跌 -2%；新股 C 第 2 日暴涨被守门拦截！
    d2 = by_d[dates[2]]
    assert d2["zt_total"] == 1
    assert d2["height"] == 2
    assert d2["lb2plus"] == 1
    assert d2["promotions_detail"]["all_zt"] == {"rate": 0.5, "hit": 1, "base": 2}
    assert d2["promotions_detail"]["b1_to_2"] == {"rate": 0.5, "hit": 1, "base": 2}
    assert d2["promotions_detail"]["b2plus"] == {"rate": None, "hit": 0, "base": 0}
    # 溢价：A +10%, B -2% -> mean=+4.0%, median=+4.0%, win_rate=0.5, base=2
    assert d2["premium"]["mean"] == pytest.approx(4.0, abs=0.01)
    assert d2["premium"]["win_rate"] == pytest.approx(0.5)
    assert d2["premium"]["base"] == 2

    # d3：A 晋级 3B（b2plus = 1/1 = 1.0），B 除权后正确判为涨停（dt=0, zt=2）
    d3 = by_d[dates[3]]
    assert d3["zt_total"] == 2
    assert d3["dt_total"] == 0
    assert d3["height"] == 3
    assert d3["promotions_detail"]["all_zt"] == {"rate": 1.0, "hit": 1, "base": 1}
    assert d3["promotions_detail"]["b2plus"] == {"rate": 1.0, "hit": 1, "base": 1}

    # d5：新股 C 仍在第 5 日，被豁免（zt_total == 0）
    assert by_d[dates[5]]["zt_total"] == 0
    # d6：新股 C 第 6 日涨停，正式计入（zt_total == 1）
    assert by_d[dates[6]]["zt_total"] == 1
    assert last_streaks == {"600003.SH": 1}
    assert recent_ipos == {}


def test_calc_truncated_window_old_stocks_not_cleared_when_omitted_from_first_map():
    """回归：长库截窗时老股首棒对齐 window_start 且不在 first_map，绝不能被误清空前 5 天。"""
    dates = [f"2026071{i}" for i in range(1, 8)]  # 20260711..20260717
    bars = {
        "600001.SH": [
            (dates[0], 10.0, 10.0, 10.0, 10.0),
            (dates[1], 10.5, 11.0, 10.5, 11.0),    # ZT
            (dates[2], 11.5, 12.1, 11.5, 12.1),    # ZT
            (dates[3], 12.5, 13.31, 12.5, 13.31),  # ZT
            (dates[4], 13.5, 14.64, 13.5, 14.64),  # ZT
            (dates[5], 14.8, 15.0, 14.7, 14.9),
            (dates[6], 15.0, 15.2, 14.9, 15.1),
        ],
        "600002.SH": [
            (dates[0], 10.0, 10.0, 10.0, 10.0),
            (dates[1], 10.1, 10.3, 10.0, 10.2),
            (dates[2], 10.2, 10.4, 10.1, 10.3),
            (dates[3], 10.3, 10.5, 10.2, 10.4),
            (dates[4], 10.4, 10.6, 10.3, 10.5),
            (dates[5], 10.5, 10.7, 10.4, 10.6),
            (dates[6], 10.6, 10.8, 10.5, 10.7),
        ],
        # 窗内真新股（首棒在 dates[1] > window_start）：前 5 日应剔除
        "603999.SH": [
            (dates[1], 10.0, 15.0, 10.0, 15.0),
            (dates[2], 16.0, 20.0, 15.0, 20.0),
            (dates[3], 20.0, 25.0, 20.0, 25.0),
            (dates[4], 25.0, 30.0, 25.0, 30.0),
            (dates[5], 30.0, 35.0, 30.0, 35.0),
            (dates[6], 36.0, 38.5, 36.0, 38.5),    # 第 6 日涨停计入
        ],
    }
    names = {"600001.SH": "老股1", "600002.SH": "老股2", "603999.SH": "新股"}
    days, _, _ = calc.compute_daily_metrics(
        bars,
        eligible_names=names,
        stock_first_dates={"603999.SH": dates[1]},  # 模拟生产仅探测 suspects，老股不在 first_map
        db_min_date="19901219",                     # 库极早于 window_start
    )
    by_d = {d["trade_date"]: d for d in days}
    # 窗口前 4 个交易日（dates[1..4]）全市场老股必须正常计入，绝不归零
    for d in dates[1:5]:
        assert by_d[d]["zt_total"] == 1
        assert by_d[d]["up_cnt"] == 2
    # 新股前 5 日被拦，第 6 日（dates[6]）正式计入
    assert by_d[dates[5]]["zt_total"] == 0
    assert by_d[dates[6]]["zt_total"] == 1

