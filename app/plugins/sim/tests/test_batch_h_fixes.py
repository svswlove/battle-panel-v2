# -*- coding: utf-8 -*-
from __future__ import annotations

from unittest.mock import MagicMock

from app.plugins.sim import analytics as sim_analytics
from app.plugins.sim.matching import apply_fill_to_state
from app.plugins.sim import replay as sim_replay


def test_build_round_trips_respects_max_date_no_future_leak():
    execs = [
        {"exec_id": "e1", "order_id": "o1", "trade_date": "20261127", "ts": "2026-11-27 09:40:00", "ts_code": "000938.SZ", "name": "紫光股份", "side": "BUY", "qty": 100, "price": 24.0, "fee": 5.0},
        {"exec_id": "e2", "order_id": "o2", "trade_date": "20261128", "ts": "2026-11-28 09:45:00", "ts_code": "000938.SZ", "name": "紫光股份", "side": "SELL", "qty": 100, "price": 24.5, "fee": 5.0},
    ]

    def _series(code: str, s8: str, e8: str):
        all_bars = [
            {"trade_date": "20261127", "low": 23.5, "high": 24.6},
            {"trade_date": "20261128", "low": 24.1, "high": 24.83},
            {"trade_date": "20261129", "low": 24.5, "high": 27.15},
        ]
        return [b for b in all_bars if s8 <= b["trade_date"] <= e8]

    rts_capped = sim_analytics.build_round_trips(execs, [], price_series_fn=_series, max_date="20261128")
    assert len(rts_capped) == 1
    assert rts_capped[0]["post_exit_mfe_pct"] is None
    assert rts_capped[0]["mfe_pct"] == round((24.83 / 24.0 - 1.0) * 100.0, 2)

    rts_uncapped = sim_analytics.build_round_trips(execs, [], price_series_fn=_series, max_date="20261129")
    assert rts_uncapped[0]["post_exit_mfe_pct"] == round((27.15 / 24.5 - 1.0) * 100.0, 2)


def test_apply_fill_auto_cancels_and_clamps_orphan_sell_cond_orders():
    state = {
        "mode": "tm_campaign",
        "trade_date": "20261128",
        "sim_time": "10:15:00",
        "cash": 100000.0,
        "frozen_cash": 0.0,
        "realized_pnl": 0.0,
        "positions": {
            "000938.SZ": {
                "ts_code": "000938.SZ",
                "name": "紫光股份",
                "qty": 200,
                "available_qty": 200,
                "avg_cost": 22.0,
                "last_price": 24.0,
                "lots": [{"qty": 200, "cost": 22.0, "buy_date": "20261127", "locked": False}],
            }
        },
        "cond_orders": [
            {"cond_id": "c1", "id": "c1", "ts_code": "000938.SZ", "side": "SELL", "type": "stop_loss", "qty": 200, "trigger_price": 21.5, "status": "ACTIVE"},
        ],
    }

    # Partial sell 100 -> clamp c1 qty from 200 to 100
    apply_fill_to_state(
        state,
        {"order_id": "o1", "ts": "2026-11-28 10:15:00", "trade_date": "20261128", "ts_code": "000938.SZ", "side": "SELL"},
        {"status": "FILLED", "filled_qty": 100, "filled_price": 24.0, "amount": 2400.0, "fees": {"total": 5.0}},
    )
    assert state["cond_orders"][0]["status"] == "ACTIVE"
    assert state["cond_orders"][0]["qty"] == 100
    assert state["cond_orders"][0]["adjusted_at"] == "2026-11-28 10:15:00"

    # Remaining sell 100 -> position closed -> auto-cancel c1 with sim time
    apply_fill_to_state(
        state,
        {"order_id": "o2", "ts": "2026-11-28 10:20:00", "trade_date": "20261128", "ts_code": "000938.SZ", "side": "SELL"},
        {"status": "FILLED", "filled_qty": 100, "filled_price": 24.2, "amount": 2420.0, "fees": {"total": 5.0}},
    )
    assert "000938.SZ" not in state["positions"]
    assert state["cond_orders"][0]["status"] == "CANCELLED"
    assert state["cond_orders"][0]["closed_at"] == "2026-11-28 10:20:00"
    assert state["cond_orders"][0]["cancel_reason"] == "position_closed"


def test_cond_t1_blocked_deduped_once_per_trading_day():
    store = MagicMock()
    md = MagicMock()
    md.get_stock_name.return_value = "紫光股份"
    sample_bars = [
        {"hhmm": 931, "time": "09:31", "open": 21.0, "high": 21.2, "low": 20.5, "close": 20.8, "volume": 10000},
        {"hhmm": 932, "time": "09:32", "open": 20.8, "high": 20.9, "low": 20.4, "close": 20.6, "volume": 10000},
        {"hhmm": 933, "time": "09:33", "open": 20.6, "high": 20.7, "low": 20.3, "close": 20.5, "volume": 10000},
    ]
    md.get_intraday_bars.return_value = {"bars": sample_bars}
    md.get_bars_with_intraday_synthesis.return_value = {"prev_close": 22.0, "bars": [], "intraday_bars": sample_bars}
    state = {
        "uid": "u1",
        "mode": "tm_campaign",
        "trade_date": "20261127",
        "sim_time": "09:33:00",
        "positions": {
            "000938.SZ": {
                "qty": 100,
                "available_qty": 0,
                "lots": [{"qty": 100, "cost": 22.0, "buy_date": "20261127", "locked": True}],
            }
        },
        "cond_orders": [
            {"cond_id": "c_t1", "id": "c_t1", "ts_code": "000938.SZ", "side": "SELL", "type": "stop_loss", "qty": 100, "trigger_price": 21.5, "status": "ACTIVE"},
        ],
        "pending_orders": [],
    }
    evs1 = sim_replay._process_pending_and_conds(state, store, md, "20261127", "09:33:00", prev_hms="09:30:00")
    t1_evs = [e for e in evs1 if e["kind"] == "cond_t1_blocked"]
    assert len(t1_evs) == 1
    assert state["cond_orders"][0]["last_t1_blocked_date"] == "20261127"

    # Re-running on same day does not emit again
    evs2 = sim_replay._process_pending_and_conds(state, store, md, "20261127", "09:33:00", prev_hms="09:30:00")
    assert len([e for e in evs2 if e["kind"] == "cond_t1_blocked"]) == 0
