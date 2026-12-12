# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_analytics.py · FIFO RoundTrip、MAE/MFE、Tiltmeter 与复盘单单测。"""
from __future__ import annotations

import pytest

from app.plugins.sim.analytics import (
    build_round_trips,
    compute_summary,
    generate_postmortem_markdown,
)
from app.plugins.sim.store import default_universe_state


def _mock_price_series(ts_code: str, start_date: str, end_date: str) -> list[dict]:
    if ts_code == "600519.SH":
        return [
            {"trade_date": "20261201", "open": 100.0, "high": 102.0, "low": 97.0, "close": 101.0},
            {"trade_date": "20261202", "open": 101.0, "high": 112.0, "low": 100.0, "close": 108.0},
            {"trade_date": "20261203", "open": 108.0, "high": 110.0, "low": 105.0, "close": 106.0},
            # 卖后 5 日继续大涨至 120（卖飞测试）
            {"trade_date": "20261204", "open": 106.0, "high": 115.0, "low": 106.0, "close": 114.0},
            {"trade_date": "20261205", "open": 114.0, "high": 120.0, "low": 113.0, "close": 119.0},
        ]
    return [
        {"trade_date": "20261204", "open": 50.0, "high": 51.0, "low": 46.0, "close": 47.0},
        {"trade_date": "20261205", "open": 47.0, "high": 48.0, "low": 45.0, "close": 46.0},
    ]


def test_fifo_round_trips_mae_mfe_and_sold_too_early() -> None:
    executions = [
        # 600519.SH 分两批买，一次性全卖（计划内合规单）
        {
            "exec_id": "e1", "order_id": "o1", "ts": "2026-12-01 09:35:00", "trade_date": "20261201",
            "ts_code": "600519.SH", "name": "贵州茅台", "side": "BUY", "qty": 100, "price": 100.0,
            "fee": 5.0, "stop_loss_1r": 95.0, "logic_tag": "回踩白线", "discipline_flags": [],
        },
        {
            "exec_id": "e2", "order_id": "o2", "ts": "2026-12-02 10:00:00", "trade_date": "20261202",
            "ts_code": "600519.SH", "name": "贵州茅台", "side": "BUY", "qty": 100, "price": 104.0,
            "fee": 5.0, "stop_loss_1r": 99.0, "logic_tag": "回踩白线", "discipline_flags": [],
        },
        {
            "exec_id": "e3", "order_id": "o3", "ts": "2026-12-03 14:30:00", "trade_date": "20261203",
            "ts_code": "600519.SH", "name": "贵州茅台", "side": "SELL", "qty": 200, "price": 108.0,
            "fee": 15.0, "discipline_flags": [],
        },
        # 300308.SZ 违纪追高亏钱单
        {
            "exec_id": "e4", "order_id": "o4", "ts": "2026-12-04 10:05:00", "trade_date": "20261204",
            "ts_code": "300308.SZ", "name": "中际旭创", "side": "BUY", "qty": 200, "price": 50.0,
            "fee": 5.0, "stop_loss_1r": None, "logic_tag": "情绪追高", "discipline_flags": ["RED_GATE", "NO_STOP_LOSS"],
        },
        {
            "exec_id": "e5", "order_id": "o5", "ts": "2026-12-05 10:05:00", "trade_date": "20261205",
            "ts_code": "300308.SZ", "name": "中际旭创", "side": "SELL", "qty": 200, "price": 46.0,
            "fee": 10.0, "discipline_flags": [],
        },
    ]
    decisions = [
        {
            "order_id": "o1", "ts": "2026-12-01 09:35:00", "trade_date": "20261201", "action": "BUY",
            "ts_code": "600519.SH", "logic_tag": "回踩白线", "mood_tag": "冷静",
            "env_snapshot": {"regime": {"state": "多"}, "sentiment": {"stage": "发酵"}},
        },
        {
            "order_id": "o4", "ts": "2026-12-04 10:05:00", "trade_date": "20261204", "action": "BUY",
            "ts_code": "300308.SZ", "logic_tag": "情绪追高", "mood_tag": "FOMO上头",
            "discipline_flags": ["RED_GATE", "NO_STOP_LOSS"],
            "env_snapshot": {"regime": {"state": "空"}, "sentiment": {"stage": "退潮"}},
        },
        {
            "ts": "2026-12-05 14:00:00", "trade_date": "20261205", "action": "PASS",
            "ts_code": "000001.SZ", "mood_tag": "冷静", "discipline_flags": [],
        },
    ]

    rts = build_round_trips(executions, decisions, price_series_fn=_mock_price_series)
    assert len(rts) == 2

    rt_win = rts[0]
    assert rt_win["ts_code"] == "600519.SH"
    assert rt_win["qty"] == 200
    assert rt_win["entry_price"] == 102.0
    assert rt_win["exit_price"] == 108.0
    # 毛利 (108-102)*200 = 1200，扣总费 25 = 1175
    assert rt_win["pnl"] == 1175.0
    # 1R 风险 = 100*(100-95) + 100*(104-99) = 1000 -> R = 1.18
    assert rt_win["r_multiple"] == pytest.approx(1.18, abs=0.01)
    assert rt_win["mae_pct"] < 0
    assert rt_win["mfe_pct"] > 0
    assert rt_win["capture_ratio"] is not None and 0 < rt_win["capture_ratio"] < 1.0
    # 卖价 108，卖后 5 日最高 120 -> +11.11% 卖飞！
    assert rt_win["post_exit_mfe_pct"] == pytest.approx(11.11, abs=0.05)
    assert rt_win["is_sold_too_early"] is True
    assert rt_win["discipline_status"] == "plan"
    assert rt_win["env_regime"] == "多"

    rt_loss = rts[1]
    assert rt_loss["ts_code"] == "300308.SZ"
    assert rt_loss["pnl"] == -815.0
    assert rt_loss["r_multiple"] is None
    assert rt_loss["discipline_status"] == "violation"
    assert rt_loss["env_regime"] == "空"

    state = default_universe_state("u_ana", "归因测试", initial_cash=100000.0, trade_date="20261205")
    state["cash"] = 100360.0
    state["realized_pnl"] = 360.0
    state["equity_curve"] = [
        {"date": "20261201", "equity": 100000.0},
        {"date": "20261202", "equity": 102000.0},
        {"date": "20261203", "equity": 101175.0},
        {"date": "20261204", "equity": 100500.0},
        {"date": "20261205", "equity": 100360.0},
    ]

    summary = compute_summary(
        state,
        executions,
        decisions,
        rts,
        benchmark_bars=[
            {"trade_date": "20261201", "open": 100.0, "close": 101.0},
            {"trade_date": "20261202", "open": 101.0, "close": 105.0},
            {"trade_date": "20261203", "open": 105.0, "close": 103.0},
            {"trade_date": "20261204", "open": 103.0, "close": 104.0},
            {"trade_date": "20261205", "open": 104.0, "close": 102.0},
        ],
    )
    assert summary["win_rate"] == 50.0
    assert summary["sold_too_early_count"] == 1
    assert summary["max_drawdown_pct"] > 0
    assert summary["discipline_breakdown"]["plan"]["total_pnl"] == 1175.0
    assert summary["discipline_breakdown"]["violation"]["total_pnl"] == -815.0
    assert summary["tiltmeter"]["max_score"] >= 70.0
    assert summary["tiltmeter"]["current_score"] < summary["tiltmeter"]["max_score"]
    assert len(summary["regime_logic_matrix"]) == 2
    assert summary["benchmarks"]["available"] is True
    assert summary["benchmarks"]["buy_and_hold_pct"] == 2.0

    md = generate_postmortem_markdown(state, summary, rts, premarket_note="今日只做主升回踩，绝不追高")
    assert "毒舌纪律手术刀复盘单" in md
    assert "盘前预判对照" in md
    assert "违纪直接放血" in md
    assert "卖飞 `1` 笔" in md
    assert "600519.SH" in md
    assert "市场 Regime × 买点逻辑归因矩阵" in md


def test_partial_closed_and_empty_analytics_safe() -> None:
    execs = [
        {"exec_id": "e1", "trade_date": "20261201", "ts_code": "000001.SZ", "side": "BUY", "qty": 200, "price": 10.0, "fee": 2.0},
        {"exec_id": "e2", "trade_date": "20261202", "ts_code": "000001.SZ", "side": "SELL", "qty": 100, "price": 11.0, "fee": 1.5},
    ]
    rts = build_round_trips(execs, [])
    assert len(rts) == 1
    assert rts[0]["status"] == "partial_closed"
    assert rts[0]["qty"] == 100
    # 买入按比例分摊手续费 1.0 + 卖出 1.5 = 2.5 -> 净赚 100 - 2.5 = 97.5
    assert rts[0]["pnl"] == 97.5

    empty_state = default_universe_state("u_empty", "空账本")
    empty_sum = compute_summary(empty_state, [], [], [])
    assert empty_sum["trade_count"] == 0 and empty_sum["win_rate"] == 0.0
    md = generate_postmortem_markdown(empty_state, empty_sum, [])
    assert "暂无已结案回合" in md
