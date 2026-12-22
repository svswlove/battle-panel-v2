from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.sim.matching import evaluate_cond_orders
from app.plugins.sim.replay import build_replay_session_payload
from app.shared.ashare_matching import match_historical_bar
from tools.agent_arena.replay_ops import _peer_paused_response


class _DummyStore:
    def load_executions(self, uid: str):
        return []

    def load_decisions(self, uid: str):
        return []


class _DummyMD:
    def get_stock_name(self, code: str) -> str:
        return code

    def get_bars_with_intraday_synthesis(self, *args, **kwargs):
        return {"last_price": 10.0, "prev_close": 10.0}

    def next_trading_date(self, cur_date8: str) -> str:
        return "20261126"


def test_t1_locked_qty_excludes_frozen_qty() -> None:
    st = {
        "uid": "u_test",
        "mode": "tm_campaign",
        "trade_date": "20261125",
        "sim_time": "10:15:00",
        "cash": 100000.0,
        "initial_cash": 100000.0,
        "watchlist": [],
        "positions": {
            "600036.SH": {
                "ts_code": "600036.SH",
                "qty": 1000,
                "frozen_qty": 300,
                "avg_cost": 10.0,
                "last_price": 10.0,
                "lots": [
                    {"qty": 600, "buy_date": "20261124", "cost_price": 10.0, "locked": False},
                    {"qty": 400, "buy_date": "20261125", "cost_price": 10.0, "locked": True},
                ],
            }
        },
        "meta": {"replay": {"day_index": 1, "campaign_days": 5}},
    }
    payload = build_replay_session_payload(st, _DummyStore(), _DummyMD(), refresh_marks=False)
    pos = payload["positions"][0]
    assert pos["qty"] == 1000
    assert pos["available_qty"] == 300
    assert pos["frozen_qty"] == 300
    assert pos["t1_locked_qty"] == 400


def test_cond_order_expired_uses_sim_time_in_replay() -> None:
    state = {"mode": "tm_campaign", "trade_date": "20261126", "sim_time": "09:35:00"}
    conds = [{
        "cond_id": "c1",
        "ts_code": "600036.SH",
        "side": "SELL",
        "type": "stop_loss",
        "trigger_price": 30.0,
        "valid_until": "20261125",
        "status": "ACTIVE",
    }]
    evaluate_cond_orders(conds, {}, state=state)
    assert conds[0]["status"] == "EXPIRED"
    assert conds[0]["closed_at"] == "2026-11-26 09:35:00"


def test_zero_volume_0930_bar_not_formed_vs_real_halt() -> None:
    bar_open = {"time": "09:30", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0}
    res_open = match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_open, ts_code="600036.SH")
    assert res_open["code"] == "BAR_NOT_FORMED"
    assert "尚未成型" in res_open["reason"]

    bar_mid = {"time": "10:15", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0}
    res_mid = match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_mid, ts_code="600036.SH")
    assert res_mid["code"] == "SUSPENDED_ZERO_VOLUME"

    bar_halt_open = {"time": "09:30", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0, "halted": True}
    res_halt_open = match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_halt_open, ts_code="600036.SH")
    assert res_halt_open["code"] == "SUSPENDED_ZERO_VOLUME"

    bar_spot_no_keys = {"time": "09:30", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0, "is_spot": True}
    res_spot_no_keys = match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_spot_no_keys, ts_code="600036.SH")
    assert res_spot_no_keys["code"] == "BAR_NOT_FORMED"

    bar_spot_empty = {"time": "09:30", "open": 10.0, "high": 10.0, "low": 10.0, "close": 10.0, "volume": 0, "is_spot": True, "bids": [], "asks": []}
    res_spot_empty = match_historical_bar("BUY", 100, order_type="limit", limit_price=10.0, bar=bar_spot_empty, ts_code="600036.SH")
    assert res_spot_empty["code"] == "SUSPENDED_ZERO_VOLUME"


def test_peer_paused_response_fields() -> None:
    class _FakeStorage:
        pass

    camp = {"blind_mode": False, "name": "c", "trade_date": "20261125", "sim_time": "10:00:00"}
    out = _peer_paused_response(_FakeStorage(), {"agent_id": "a1"}, "uid1", camp, [], "waiting")
    assert out["ok"] is True
    assert out["advanced"] is False
    assert out["retry_after_sec"] == 3
    assert out["paused_by_peer"] is True


def test_mainline_premarket_state_in_replay(monkeypatch) -> None:
    from app.plugins.sector import mainline as ml

    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(ml._store, "_db_conn", lambda ctx, db: _FakeConn())
    monkeypatch.setattr(ml._store, "_sim_now", lambda ctx: dt.datetime(2026, 11, 25, 9, 15, 0))
    monkeypatch.setattr(ml._store, "_resolve_date_latest", lambda conn, d: ("20261124", None))
    monkeypatch.setattr(ml._store, "_meta_map", lambda conn, lv: {})
    monkeypatch.setattr(
        ml._store,
        "_fetch",
        lambda conn, sql, params: [{"code": "880100.SH", "name": "AI算力", "amv": 1.2, "share": 5.0, "rank": 1}],
    )
    monkeypatch.setattr(ml._store, "_top_of_sector", lambda conn, ds, code, n: [])
    monkeypatch.setattr(ml._live_pct, "get_board_live_pct", lambda ctx, ds, extra_codes=None: ({}, None, {}))

    rows = ml._build_replay_fallback_mainline(SimpleNamespace(), level="L2")
    assert rows[0]["state"] == "PRE_MARKET"
    assert rows[0]["lifecycle_cn"] == "盘前暂无实时主线"
