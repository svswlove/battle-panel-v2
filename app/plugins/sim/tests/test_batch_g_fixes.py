# -*- coding: utf-8 -*-
from __future__ import annotations

from unittest.mock import MagicMock

from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.matching import match_order
from app.plugins.sim import replay as sim_replay
from app.plugins.sim.store import SimStore


def test_matching_limit_order_historical_bar_zero_slippage():
    bar = {
        "open": 416.0,
        "high": 420.0,
        "low": 414.0,
        "close": 417.0,
        "volume": 500000,
        "amount": 208000000.0,
    }
    order = {
        "ts_code": "300308.SZ",
        "side": "BUY",
        "qty": 100,
        "order_type": "limit",
        "price": 415.5,
        "slippage_bps": 5.0,
    }
    res = match_order(
        order,
        bar=bar,
        prev_close=415.0,
        allow_off_hours=True,
        config={"slippage_bps": 5.0},
    )
    assert res["status"] == "FILLED"
    assert res["filled_price"] == 415.5
    assert res["slippage_bps"] == 0.0


def test_matching_market_order_historical_bar_applies_slippage():
    bar = {
        "open": 100.0,
        "high": 101.0,
        "low": 99.0,
        "close": 100.0,
        "volume": 500000,
        "amount": 50000000.0,
    }
    order = {
        "ts_code": "600036.SH",
        "side": "BUY",
        "qty": 100,
        "order_type": "market",
    }
    res = match_order(
        order,
        bar=bar,
        prev_close=100.0,
        allow_off_hours=True,
        config={"slippage_bps": 5.0},
    )
    assert res["status"] == "FILLED"
    assert res["slippage_bps"] == 5.0


def test_compute_pct_5m_at_0930_uses_prev_close():
    md = SimMarketData.__new__(SimMarketData)
    md.get_intraday_1m = MagicMock(
        return_value={
            "freq": "1m_hist",
            "prev_close": 10.0,
            "bars": [{"time": "09:30", "hhmm": 930, "open": 10.1, "high": 10.2, "low": 10.0, "close": 10.2}],
        }
    )
    assert md.compute_pct_5m_from_1m("600036.SH", "20261127", "09:30:00") == 2.0
    assert md.compute_pct_5m_from_1m("600036.SH", "20261127", "09:29:00") is None


def test_breadth_880_replay_keeps_limit_down_none_without_real_down_limit_feed():
    md = SimMarketData.__new__(SimMarketData)
    md.get_daily_bars = MagicMock(return_value=[])

    def _fake_1m(code, d8, as_of_time=1500, session_id="default"):
        if code == "880005.SH":
            return {
                "freq": "1m",
                "prev_close": 2500.0,
                "bars": [{"time": "10:00", "open": 2000.0, "high": 5000.0, "low": 100.0, "close": 3000.0, "amount": 1000.0}],
            }
        if code == "880006.SH":
            return {
                "freq": "1m",
                "bars": [{"time": "10:00", "open": 12.0, "high": 65.0, "low": 12.0, "close": 65.0}],
            }
        return {"freq": "1m", "bars": []}

    md.get_intraday_1m = MagicMock(side_effect=_fake_1m)
    res = md.get_breadth_880_replay("20261127", "10:00:00")
    assert res["today"]["limit_up"] == 65
    assert res["today"]["limit_down"] is None


def test_breadth_880_replay_keeps_limit_down_none_when_1m_hist_flat():
    md = SimMarketData.__new__(SimMarketData)
    md.get_daily_bars = MagicMock(return_value=[])

    def _fake_1m(code, d8, as_of_time=1500, session_id="default"):
        if code == "880005.SH":
            return {
                "freq": "1m_hist",
                "prev_close": 2500.0,
                "bars": [{"time": "10:00", "open": 3000.0, "high": 5000.0, "low": 0.0, "close": 3000.0, "amount": 1000.0}],
            }
        if code == "880006.SH":
            return {
                "freq": "1m_hist",
                "bars": [{"time": "10:00", "open": 65.0, "high": 65.0, "low": 65.0, "close": 65.0}],
            }
        return {"freq": "1m_hist", "bars": []}

    md.get_intraday_1m = MagicMock(side_effect=_fake_1m)
    res = md.get_breadth_880_replay("20261127", "10:00:00")
    assert res["today"]["limit_up"] == 65
    assert res["today"]["limit_down"] is None


def test_replay_anomaly_detail_labels_1min_pulse():
    md = MagicMock()
    md.get_stock_name.return_value = "紫光股份"
    md.get_daily_bars.return_value = [{"raw_close": 20.0}]
    md.get_intraday_bars.return_value = {
        "bars": [
            {"hhmm": 930, "time": "09:30", "open": 20.0, "high": 20.0, "low": 20.0, "close": 20.0},
            {"hhmm": 931, "time": "09:31", "open": 20.0, "high": 20.8, "low": 20.0, "close": 20.8},
        ]
    }
    md.get_news_stream.return_value = []
    state = {"uid": "u1", "positions": {"000938.SZ": {"qty": 100}}, "watchlist": [], "cond_orders": []}
    _, events = sim_replay._scan_breakpoints(state, md, "20261127", "09:30:00", "09:31:00")
    impulse = [e for e in events if e["kind"] == "impulse"]
    assert impulse
    assert "1分钟脉冲" in impulse[0]["detail"]
    assert "较上分" in impulse[0]["detail"]


def test_replay_ops_notice_includes_clamp_note():
    from pathlib import Path
    text = Path("tools/agent_arena/replay_ops.py").read_text(encoding="utf-8")
    assert 'out["notice"] = f"{cur_notice}；{clamp_note}"' in text
    assert 'viewer_heartbeat' in text or '观战心跳已超时' in text
