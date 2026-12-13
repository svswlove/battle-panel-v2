# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_matching.py · A 股写实撮合、T+1/ETF、除权、条件单与纪律审计单测。"""
from __future__ import annotations

import pytest

from app.plugins.sim.matching import (
    audit_discipline,
    calc_fees,
    calc_limit_prices,
    compute_available_qty,
    evaluate_cond_orders,
    execute_order,
    is_etf,
    match_order,
    price_limit_ratio,
    roll_to_date,
)
from app.plugins.sim.store import default_universe_state


def test_board_recognition_and_limit_prices() -> None:
    assert is_etf("510300.SH") is True
    assert is_etf("560050.SH") is True
    assert is_etf("588000.SH") is True
    assert is_etf("159915.SZ") is True
    assert is_etf("600519.SH") is False
    assert is_etf("300750.SZ") is False

    assert price_limit_ratio("600519.SH", "贵州茅台") == 0.10
    assert price_limit_ratio("600001.SH", "*ST某股") == 0.05
    assert price_limit_ratio("000001.SZ", "退市某股") == 0.05
    assert price_limit_ratio("300750.SZ", "宁德时代") == 0.20
    assert price_limit_ratio("688256.SH", "寒武纪") == 0.20
    assert price_limit_ratio("920001.BJ", "北交所股") == 0.30
    assert price_limit_ratio("830799.BJ", "北交所股") == 0.30

    # A 股四舍五入（ROUND_HALF_UP）：10.05 * 1.1 = 11.055 -> 11.06
    up, dn = calc_limit_prices(10.05, "600000.SH", "浦发银行")
    assert up == 11.06
    assert dn == 9.05

    # ETF 精确到厘（0.001）
    etf_up, etf_dn = calc_limit_prices(1.235, "510300.SH", "沪深300ETF")
    assert etf_up == 1.359
    assert etf_dn == 1.112


def test_fees_stock_vs_etf_stamp_duty_exempt() -> None:
    buy_stock = calc_fees("BUY", 100000.0, "600519.SH")
    assert buy_stock["commission"] == 10.0
    assert buy_stock["transfer_fee"] == 1.0
    assert buy_stock["stamp_duty"] == 0.0
    assert buy_stock["total"] == 11.0

    sell_stock = calc_fees("SELL", 100000.0, "600519.SH")
    assert sell_stock["commission"] == 10.0
    assert sell_stock["transfer_fee"] == 1.0
    assert sell_stock["stamp_duty"] == 50.0
    assert sell_stock["total"] == 61.0

    # ETF 卖出免印花税
    sell_etf = calc_fees("SELL", 100000.0, "510300.SH")
    assert sell_etf["stamp_duty"] == 0.0
    assert sell_etf["commission"] == 10.0
    assert sell_etf["transfer_fee"] == 1.0
    assert sell_etf["total"] == 11.0

    # 支持最低 5 元佣金配置
    small_buy = calc_fees("BUY", 10000.0, "600519.SH", config={"min_commission": 5.0})
    assert small_buy["commission"] == 5.0


def test_strict_t1_stock_and_t0_etf() -> None:
    state = default_universe_state("u1", "T+1测试", initial_cash=200000.0, trade_date="20261202")
    bar = {"open": 10.0, "high": 10.5, "low": 9.8, "close": 10.2, "vol_lots": 50000}

    # 买入主板股票 1000 股 → 当日可用为 0，禁止 T+0 卖出
    ex_b, res_b = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 10.0},
        bar=bar,
        prev_close=10.0,
    )
    assert ex_b is not None and res_b["status"] == "FILLED"
    assert compute_available_qty(state["positions"]["000001.SZ"], "20261202") == 0

    ex_s0, res_s0 = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "SELL", "qty": 1000, "order_type": "market"},
        bar=bar,
        prev_close=10.0,
    )
    assert ex_s0 is None
    assert res_s0["status"] == "REJECTED"
    assert res_s0["code"] == "INSUFFICIENT_T1_AVAILABLE"

    # 买入 ETF 10000 份 → 当日 T+0 直接可卖且免印花税
    etf_bar = {"open": 4.000, "high": 4.050, "low": 3.980, "close": 4.020, "vol_lots": 50000}
    ex_eb, _ = execute_order(
        state,
        {"ts_code": "510300.SH", "side": "BUY", "qty": 10000, "order_type": "limit", "price": 4.000},
        bar=etf_bar,
        prev_close=4.000,
    )
    assert ex_eb is not None
    assert compute_available_qty(state["positions"]["510300.SH"], "20261202") == 10000

    ex_es, res_es = execute_order(
        state,
        {"ts_code": "510300.SH", "side": "SELL", "qty": 10000, "order_type": "limit", "price": 4.020},
        bar=etf_bar,
        prev_close=4.000,
    )
    assert ex_es is not None and res_es["status"] == "FILLED"
    assert ex_es["stamp_duty"] == 0.0
    assert "510300.SH" not in state["positions"]

    # 滚动到下一交易日 → 主板股票 T+1 解锁
    roll_info = roll_to_date(state, "20261203")
    assert "000001.SZ" in roll_info["unlocked_codes"]
    assert compute_available_qty(state["positions"]["000001.SZ"], "20261203") == 1000

    ex_s1, res_s1 = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "SELL", "qty": 1000, "order_type": "limit", "price": 10.4},
        bar={"open": 10.4, "high": 10.6, "low": 10.1, "close": 10.5, "vol_lots": 50000},
        prev_close=10.2,
    )
    assert ex_s1 is not None and res_s1["status"] == "FILLED"
    assert "000001.SZ" not in state["positions"]


def test_one_word_limit_rejection_and_open_board_volume_cap() -> None:
    # 一字涨停（prev_close=10.0, limit_up=11.0）严格拒买
    one_word_up = {"open": 11.0, "high": 11.0, "low": 11.0, "close": 11.0, "vol_lots": 5000}
    res_up = match_order(
        {"ts_code": "600000.SH", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 11.0},
        bar=one_word_up,
        prev_close=10.0,
    )
    assert res_up["status"] == "REJECTED"
    assert res_up["code"] == "ONE_WORD_LIMIT_UP"

    # 一字跌停（limit_down=9.0）严格拒卖
    one_word_dn = {"open": 9.0, "high": 9.0, "low": 9.0, "close": 9.0, "vol_lots": 5000}
    res_dn = match_order(
        {"ts_code": "600000.SH", "side": "SELL", "qty": 1000, "order_type": "limit", "price": 9.0},
        bar=one_word_dn,
        prev_close=10.0,
    )
    assert res_dn["status"] == "REJECTED"
    assert res_dn["code"] == "ONE_WORD_LIMIT_DOWN"

    # 非一字开板 Bar（low < limit_up）：按单 Bar 成交量占比上限（25%）部分成交
    # bar vol_lots = 20 lots = 2000 shares -> 25% = 500 shares（整百 500 股）
    open_board_bar = {"open": 10.8, "high": 11.0, "low": 10.7, "close": 11.0, "vol_lots": 20}
    res_part = match_order(
        {"ts_code": "600000.SH", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 11.0},
        bar=open_board_bar,
        prev_close=10.0,
        config={"max_vol_ratio": 0.25},
    )
    assert res_part["status"] == "PARTIAL"
    assert res_part["filled_qty"] == 500
    assert res_part["remaining_qty"] == 500


def test_quote5_seal_rejection_and_slippage() -> None:
    # 实时五档涨停封板（卖一量=0 且价=涨停）拒买
    q5_sealed = {"last": 11.0, "ask1_p": 0.0, "ask1_v": 0, "bid1_p": 11.0, "bid1_v": 50000, "prev_close": 10.0}
    r1 = match_order(
        {"ts_code": "600000.SH", "side": "BUY", "qty": 100, "order_type": "market"},
        quote5=q5_sealed,
    )
    assert r1["status"] == "REJECTED" and r1["code"] == "LIMIT_UP_SEALED"

    # 正常五档市价买单加 5bps 滑点
    q5_ok = {"last": 20.0, "ask1_p": 20.0, "ask1_v": 500, "bid1_p": 19.99, "bid1_v": 500, "prev_close": 20.0}
    r2 = match_order(
        {"ts_code": "600000.SH", "side": "BUY", "qty": 100, "order_type": "market"},
        quote5=q5_ok,
        config={"slippage_bps": 5.0},
    )
    assert r2["status"] == "FILLED"
    assert r2["filled_price"] == 20.01


def test_corp_action_dividend_and_bonus_split_settlement() -> None:
    state = default_universe_state("u_ca", "除权测试", initial_cash=200000.0, trade_date="20250103")
    ex, _ = execute_order(
        state,
        {"ts_code": "688603.SH", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 100.0, "stop_loss_1r": 90.0},
        bar={"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "vol_lots": 50000},
        prev_close=100.0,
    )
    assert ex is not None
    cash_before = state["cash"]

    # 10 送 4.5 股（m=1.45）+ 每股派息 2.0 元（c=2.0）
    info = roll_to_date(
        state,
        "20250106",
        corp_actions=[{"ts_code": "688603.SH", "event_date": "20250106", "m": 1.45, "c": 2.0}],
        mark_prices={"688603.SH": 68.0},
    )
    assert len(info["corp_actions_applied"]) == 1
    assert state["cash"] == pytest.approx(cash_before + 2000.0, abs=0.01)
    pos = state["positions"]["688603.SH"]
    assert pos["qty"] == 1450
    assert pos["available_qty"] == 1450
    assert pos["avg_cost"] == pytest.approx((ex["price"] + ex["fee"] / 1000 - 2.0) / 1.45, abs=0.01)

    # 零股全清（1450 股不是 100 的整数倍，因等于全部可用量，允许一次性全清！）
    ex_sell, res_sell = execute_order(
        state,
        {"ts_code": "688603.SH", "side": "SELL", "qty": 1450, "order_type": "limit", "price": 68.0},
        bar={"open": 68.0, "high": 69.0, "low": 67.5, "close": 68.5, "vol_lots": 50000},
        prev_close=67.6,
    )
    assert ex_sell is not None and res_sell["status"] == "FILLED"
    assert ex_sell["qty"] == 1450

    # 重复滚动同一日期绝不二次分红
    roll_to_date(
        state,
        "20250106",
        corp_actions=[{"ts_code": "688603.SH", "event_date": "20250106", "m": 1.45, "c": 2.0}],
    )
    assert len(state["meta"]["applied_corp_actions"]) == 1


def test_evaluate_cond_orders_all_types() -> None:
    state = default_universe_state("u_cond", "条件单", trade_date="20261203")
    state["positions"]["600519.SH"] = {
        "ts_code": "600519.SH",
        "qty": 200,
        "available_qty": 200,
        "lots": [{"buy_date": "20261202", "qty": 200, "cost_price": 100.0}],
    }
    conds = [
        {"cond_id": "c1", "ts_code": "600519.SH", "type": "stop_loss", "trigger_price": 95.0, "qty": 100, "status": "ACTIVE"},
        {"cond_id": "c2", "ts_code": "600519.SH", "type": "take_profit", "trigger_price": 110.0, "qty": 100, "status": "ACTIVE"},
        {"cond_id": "c3", "ts_code": "600519.SH", "type": "trailing_sell", "trail_pct": 5.0, "peak_price": 105.0, "qty": 100, "status": "ACTIVE"},
        {"cond_id": "c4", "ts_code": "000001.SZ", "type": "breakout_buy", "trigger_price": 12.0, "qty": 500, "status": "ACTIVE"},
        {"cond_id": "c5", "ts_code": "600519.SH", "type": "ma5_break", "qty": 100, "status": "ACTIVE"},
    ]
    # 第一根 bar 推高 peak 到 120，触发 take_profit 和 breakout_buy
    hits1 = evaluate_cond_orders(
        conds,
        {
            "600519.SH": {"open": 108.0, "high": 120.0, "low": 107.0, "close": 118.0, "ma5": 105.0},
            "000001.SZ": {"open": 11.8, "high": 12.2, "low": 11.7, "close": 12.1},
        },
        state=state,
    )
    assert {h["cond_id"] for h in hits1} == {"c2", "c4"}
    assert conds[2]["peak_price"] == 120.0

    # 第二根 bar 回落至 94（破止损、破移动止盈 120*0.95=114、破 MA5=110）
    hits2 = evaluate_cond_orders(
        conds,
        {"600519.SH": {"open": 108.0, "high": 109.0, "low": 94.0, "close": 94.5, "ma5": 110.0}},
        state=state,
    )
    assert {h["cond_id"] for h in hits2} == {"c1", "c3", "c5"}
    assert all(not h["t1_blocked"] for h in hits2)


def test_audit_discipline_all_five_rules() -> None:
    state = default_universe_state("u_disc", "纪律测试", initial_cash=100000.0, trade_date="20261205")
    env_red = {"gate_status": "red", "position_cap_pct": 30}
    # 触发剩余 4 条红线（已移除 NO_STOP_LOSS）：红灯 + 买 40000(40% > 30% cap 且 > 35% 单票) + 涨幅 8.5% 追高
    audit_bad = audit_discipline(
        {"ts_code": "300308.SZ", "side": "BUY", "qty": 400, "price": 100.0, "change_pct": 8.5},
        state,
        env_red,
    )
    assert audit_bad["severity"] == "violation"
    assert audit_bad["requires_cooldown"] is True
    assert audit_bad["cooldown_sec"] == 3
    assert "NO_STOP_LOSS" not in audit_bad["flag_codes"]
    assert set(audit_bad["flag_codes"]) == {
        "RED_GATE", "OVER_CAP", "CHASING_HIGH", "OVER_CONCENTRATED",
    }

    # 合规单：绿灯 + 20% 仓位 + 未设事前止损（止损事后拖动设置，不再触发违纪）+ 涨幅 2%
    env_ok = {"gate_status": "green", "position_cap_pct": 70}
    audit_ok = audit_discipline(
        {"ts_code": "300308.SZ", "side": "BUY", "qty": 200, "price": 100.0, "change_pct": 2.0},
        state,
        env_ok,
    )
    assert audit_ok["severity"] == "ok"
    assert audit_ok["requires_cooldown"] is False
    assert audit_ok["flags"] == []

    # 计划内打板豁免 CHASING_HIGH；卖单不触发开仓违纪
    audit_plan = audit_discipline(
        {"ts_code": "300308.SZ", "side": "BUY", "qty": 200, "price": 100.0, "stop_loss_1r": 95.0, "change_pct": 9.5, "in_plan": True},
        state,
        env_ok,
    )
    assert audit_plan["severity"] == "ok"
    assert audit_discipline({"ts_code": "300308.SZ", "side": "SELL", "qty": 200, "price": 100.0}, state, env_red)["severity"] == "ok"


def test_t_plus_zero_rule_same_day_unlimited_roundtrips() -> None:
    """验证 t_plus_zero=True 规则：买入新建 lot locked=False、available_qty==qty、当日无限买卖做 T 且条件单不被 T+1 拦截。"""
    state = default_universe_state("u_t0", "分时T0测试", initial_cash=200000.0, trade_date="20261202")
    state["rules"] = {"t_plus_zero": True}
    bar1 = {"open": 10.0, "high": 10.5, "low": 9.8, "close": 10.0, "vol_lots": 50000}
    bar2 = {"open": 10.3, "high": 10.6, "low": 10.1, "close": 10.4, "vol_lots": 50000}

    # 第 1 轮：同日买入 -> lot.locked=False 且 available_qty==qty -> 同日立刻卖出
    ex_b1, r_b1 = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 10.0},
        bar=bar1,
        prev_close=10.0,
    )
    assert ex_b1 is not None and r_b1["status"] == "FILLED"
    pos = state["positions"]["000001.SZ"]
    assert pos["lots"][0]["locked"] is False
    assert pos["available_qty"] == 1000
    assert compute_available_qty(pos, "20261202", "000001.SZ") == 1000

    # 条件止损单同日也不应被 T+1 锁定
    hits = evaluate_cond_orders(
        [{"cond_id": "sl_t0", "ts_code": "000001.SZ", "type": "stop_loss", "trigger_price": 9.9, "qty": 1000, "status": "ACTIVE"}],
        {"000001.SZ": {"open": 9.95, "high": 10.0, "low": 9.85, "close": 9.88}},
        state=state,
    )
    assert len(hits) == 1 and hits[0]["t1_blocked"] is False

    ex_s1, r_s1 = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "SELL", "qty": 1000, "order_type": "limit", "price": 10.4},
        bar=bar2,
        prev_close=10.0,
    )
    assert ex_s1 is not None and r_s1["status"] == "FILLED"
    assert "000001.SZ" not in state["positions"]

    # 第 2 轮：同日再次买回再卖出，验证无限次做 T
    ex_b2, _ = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 500, "order_type": "market"},
        bar=bar1,
        prev_close=10.0,
    )
    assert ex_b2 is not None
    assert state["positions"]["000001.SZ"]["available_qty"] == 500
    ex_s2, r_s2 = execute_order(
        state,
        {"ts_code": "000001.SZ", "side": "SELL", "qty": 500, "order_type": "market"},
        bar=bar2,
        prev_close=10.0,
    )
    assert ex_s2 is not None and r_s2["status"] == "FILLED"
    assert "000001.SZ" not in state["positions"]

    # 显式 t_plus_zero=False（默认 A 股）保持 T+1 锁定不变
    state_t1 = default_universe_state("u_t1", "T1回归", initial_cash=200000.0, trade_date="20261202")
    execute_order(state_t1, {"ts_code": "000001.SZ", "side": "BUY", "qty": 500, "order_type": "market"}, bar=bar1, prev_close=10.0)
    assert state_t1["positions"]["000001.SZ"]["lots"][0]["locked"] is True
    assert state_t1["positions"]["000001.SZ"]["available_qty"] == 0


def test_matching_edge_cases_lot_cage_cash_and_t1_cond() -> None:
    state = default_universe_state("u_edge", "边界测试", initial_cash=5000.0, trade_date="20261204")
    bar = {"open": 10.0, "high": 10.5, "low": 9.6, "close": 10.2, "vol_lots": 5000}

    # 非整手买单拒单
    r_lot = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 150, "order_type": "limit", "price": 10.0}, bar=bar, prev_close=10.0)
    assert r_lot["status"] == "REJECTED" and r_lot["code"] == "INVALID_LOT_SIZE"

    # 价格越过涨停笼子拒单
    r_cage = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 11.5}, bar=bar, prev_close=10.0)
    assert r_cage["status"] == "REJECTED" and r_cage["code"] == "PRICE_OUT_OF_LIMIT"

    # 资金不足拒单（需要 > 10000 > 可用 5000）
    r_cash = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 1000, "order_type": "limit", "price": 10.0}, state=state, bar=bar, prev_close=10.0)
    assert r_cash["status"] == "REJECTED" and r_cash["code"] == "INSUFFICIENT_CASH"

    # 限价未穿价 → PENDING
    r_pend = match_order({"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 9.5}, bar=bar, prev_close=10.0)
    assert r_pend["status"] == "PENDING" and r_pend["code"] == "LIMIT_NOT_CROSSED"

    # 跳空低开限价买：按 open 成交（不占 low 的便宜）
    r_gap = match_order(
        {"ts_code": "000001.SZ", "side": "BUY", "qty": 100, "order_type": "limit", "price": 10.2},
        bar={"open": 10.0, "high": 10.3, "low": 9.5, "close": 10.1, "vol_lots": 5000},
        prev_close=10.0,
        config={"slippage_bps": 0.0},
    )
    assert r_gap["status"] == "FILLED" and r_gap["filled_price"] == 10.0

    # 五档跌停封板拒卖
    q5_dn = {"last": 9.0, "ask1_p": 9.0, "ask1_v": 90000, "bid1_p": 0.0, "bid1_v": 0, "prev_close": 10.0}
    r_dn = match_order({"ts_code": "000001.SZ", "side": "SELL", "qty": 100, "order_type": "market"}, quote5=q5_dn)
    assert r_dn["status"] == "REJECTED" and r_dn["code"] == "LIMIT_DOWN_SEALED"

    # 当日买入后条件止损单应标记 t1_blocked=True
    execute_order(state, {"ts_code": "000001.SZ", "side": "BUY", "qty": 200, "order_type": "limit", "price": 10.0}, bar=bar, prev_close=10.0)
    hits = evaluate_cond_orders(
        [{"cond_id": "sl1", "ts_code": "000001.SZ", "type": "stop_loss", "trigger_price": 9.8, "qty": 200, "status": "ACTIVE"}],
        {"000001.SZ": {"open": 9.9, "high": 9.9, "low": 9.6, "close": 9.7}},
        state=state,
    )
    assert len(hits) == 1 and hits[0]["t1_blocked"] is True
