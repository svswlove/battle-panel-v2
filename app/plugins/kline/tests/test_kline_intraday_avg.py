# -*- coding: utf-8 -*-
"""分时均价口径（2026-12-07 主人：上证50/沪深300/全A 的分时被压成一条直线）。

守三件事：
  1. 个股口径不动：amount/vol 与当前价同量级 → 均价 = 累计成交额/累计成交量；
  2. 指数合成口径：eltdx 分钟 amount 是「volume×100」的合成值（实测 sh000001 240 根），
     相除得 100.0 这种「不是价格」的值，会把涨跌幅轴撑到 ±100% → 自动退到
     量加权价 Σ(收盘×量)/Σ量；
  3. backend / root_routes 两份实现结果必须一致（`/api/p/kline/intraday` 与
     `/api/intraday` 两条路由都在跑，口径不许分叉）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.kline import backend  # noqa: E402
from app.plugins.kline import root_routes as rr  # noqa: E402


def test_stock_avg_keeps_amount_over_volume():
    """个股：成交额与成交量成比例，均价就是 额/量（原口径，一位小数都不许变）。"""
    assert backend._avg_price(1_000_000.0, 100_000.0, 9_990_000.0, 10.0) == pytest.approx(10.0)
    # 边缘：ratio 恰在 close×0.5 上，仍算「像价格」
    assert backend._avg_price(500.0, 100.0, 600.0, 10.0) == pytest.approx(5.0)


def test_index_synthetic_amount_falls_back_to_vwap():
    """指数：amount = volume×100（100 不是价）→ 用量加权价，且与收盘同量级。"""
    vol = 679_720_399.0          # 实测 sh000016 11:29 的 cum_volume
    amt = vol * 100.0            # 合成额
    pv = 2818.40 * vol           # 量加权收盘
    avg = backend._avg_price(amt, vol, pv, 2818.499)
    assert 2810.0 < avg < 2825.0, avg
    assert avg != pytest.approx(100.0)


def test_zero_volume_and_missing_close_are_safe():
    assert backend._avg_price(0.0, 0.0, 0.0, 2818.0) == pytest.approx(2818.0)
    assert backend._avg_price(0.0, 0.0, 0.0, None) is None
    assert backend._avg_price(1500.0, 100.0, 1600.0, None) == pytest.approx(15.0)


def test_two_implementations_agree():
    """backend 与 root_routes 两份 _avg_price 必须逐例一致（防两份代码漂移）。"""
    cases = [
        (1_000_000.0, 100_000.0, 9_990_000.0, 10.0),
        (679_720_399.0 * 100.0, 679_720_399.0, 2818.40 * 679_720_399.0, 2818.499),
        (0.0, 0.0, 0.0, 2818.0),
        (1500.0, 100.0, 1600.0, None),
        (7_009_624.0, 1_719_900.0, 7_005_000.0, 4.068),   # ETF：额/量 = 4.076 与价同量级 → 走原口径
    ]
    for amt, vol, pv, close in cases:
        a = backend._avg_price(amt, vol, pv, close)
        b = rr._avg_price(amt, vol, pv, close)
        if a is None or b is None:
            assert a is None and b is None, (a, b)
        else:
            assert a == pytest.approx(b), (amt, vol, close, a, b)
