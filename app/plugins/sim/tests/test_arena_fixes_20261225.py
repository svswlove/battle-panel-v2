# -*- coding: utf-8 -*-
"""Regression tests for 2026-12-25 Agent Arena & Sim fixes (A1, A2, P1-1, P2-4 N3, P0-4 QUEUED_T1)."""
from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.sim import analytics as sim_analytics
from app.plugins.sim import backend as sim_backend
from app.plugins.sim import matching as sim_matching
from app.plugins.sim import replay as sim_replay
from app.plugins.sim._helpers import TZ_SH, make_price_series_fn
from app.plugins.sim.market_data import SimMarketData
from app.plugins.sim.store import SimStore

_DT_DAY1 = _dt.datetime(2026, 12, 10, 10, 0, 0, tzinfo=TZ_SH)


def test_a1_intraday_exit_no_post_exit_high_leak_and_5day_window_gate() -> None:
    md = MagicMock()
    daily_bars = [
        {"trade_date": "20261201", "open": 24.0, "high": 24.3, "low": 23.8, "close": 24.2, "raw_open": 24.0, "raw_high": 24.3, "raw_low": 23.8, "raw_close": 24.2},
        # Full-day high on 20261202 was 26.80 in afternoon, AFTER 09:35 exit @ 24.50!
        {"trade_date": "20261202", "open": 24.4, "high": 26.8, "low": 23.1, "close": 26.5, "raw_open": 24.4, "raw_high": 26.8, "raw_low": 23.1, "raw_close": 26.5},
        {"trade_date": "20261203", "open": 26.5, "high": 27.15, "low": 26.0, "close": 27.0, "raw_open": 26.5, "raw_high": 27.15, "raw_low": 26.0, "raw_close": 27.0},
        {"trade_date": "20261204", "open": 27.0, "high": 27.3, "low": 26.5, "close": 26.9, "raw_open": 27.0, "raw_high": 27.3, "raw_low": 26.5, "raw_close": 26.9},
        {"trade_date": "20261207", "open": 26.9, "high": 27.4, "low": 26.6, "close": 27.1, "raw_open": 26.9, "raw_high": 27.4, "raw_low": 26.6, "raw_close": 27.1},
        {"trade_date": "20261208", "open": 27.1, "high": 27.5, "low": 26.8, "close": 27.2, "raw_open": 27.1, "raw_high": 27.5, "raw_low": 26.8, "raw_close": 27.2},
        {"trade_date": "20261209", "open": 27.2, "high": 27.8, "low": 27.0, "close": 27.6, "raw_open": 27.2, "raw_high": 27.8, "raw_low": 27.0, "raw_close": 27.6},
    ]
    md.get_daily_bars.side_effect = lambda code, e8, **kw: [b for b in daily_bars if b["trade_date"] <= e8]

    def _intra(code: str, td: str, as_of_time: Any = 1500, **kw: Any) -> dict[str, Any]:
        cap = int(as_of_time) if isinstance(as_of_time, int) else 1500
        if td == "20261202":
            pts = [
                {"hhmm": 931, "time": "09:31", "open": 24.4, "high": 24.55, "low": 24.35, "close": 24.48},
                {"hhmm": 935, "time": "09:35", "open": 24.48, "high": 24.60, "low": 24.40, "close": 24.50},
                {"hhmm": 1430, "time": "14:30", "open": 25.0, "high": 26.80, "low": 23.10, "close": 26.50},
            ]
            return {"bars": [p for p in pts if p["hhmm"] <= cap]}
        return {"bars": []}

    md.get_intraday_bars.side_effect = _intra
    md.get_bars_with_intraday_synthesis.side_effect = lambda code, d8, hms, **kw: {
        "bars": [
            daily_bars[0],
            {"trade_date": "20261202", "open": 24.4, "high": 24.60, "low": 24.35, "close": 24.50, "raw_open": 24.4, "raw_high": 24.60, "raw_low": 24.35, "raw_close": 24.50},
        ]
    }
    execs = [
        {"exec_id": "e1", "order_id": "o1", "trade_date": "20261201", "ts": "2026-12-01 09:30:00", "ts_code": "000938.SZ", "name": "紫光股份", "side": "BUY", "qty": 100, "price": 24.0, "fee": 0.0},
        {"exec_id": "e2", "order_id": "o2", "trade_date": "20261202", "ts": "2026-12-02 09:35:00", "ts_code": "000938.SZ", "name": "紫光股份", "side": "SELL", "qty": 100, "price": 24.5, "fee": 0.0},
    ]

    # 1) Immediately at 09:35 on 20261202: afternoon high 26.80 MUST NOT leak into mfe_pct!
    ps_0935 = make_price_series_fn(md, as_of_date="20261202", as_of_time="09:35:00")
    rt_0935 = sim_analytics.build_round_trips(execs, [], price_series_fn=ps_0935, max_date="20261202", max_time="09:35:00")[0]
    assert rt_0935["mfe_pct"] == round((24.60 / 24.0 - 1.0) * 100.0, 2)
    assert rt_0935["mae_pct"] == round((23.80 / 24.0 - 1.0) * 100.0, 2)
    assert rt_0935["post_exit_mfe_pct"] is None
    assert rt_0935["is_sold_too_early"] is False

    # 2) On 20261203 (only 1 post-exit day elapsed): post_exit_mfe_pct observed, but is_sold_too_early MUST remain False (<5 days)!
    ps_d1 = make_price_series_fn(md, as_of_date="20261203", as_of_time="15:00:00")
    rt_d1 = sim_analytics.build_round_trips(execs, [], price_series_fn=ps_d1, max_date="20261203", max_time="15:00:00")[0]
    assert rt_d1["mfe_pct"] == round((24.60 / 24.0 - 1.0) * 100.0, 2)  # Still capped at 09:35 exit timestamp!
    assert rt_d1["post_exit_window_days"] == 1 and rt_d1["post_exit_window_complete"] is False
    assert rt_d1["is_sold_too_early"] is False

    # 3) On 20261209 15:00 (5 full post-exit trading days completed): is_sold_too_early unlocks!
    ps_d5 = make_price_series_fn(md, as_of_date="20261209", as_of_time="15:00:00")
    rt_d5 = sim_analytics.build_round_trips(execs, [], price_series_fn=ps_d5, max_date="20261209", max_time="15:00:00")[0]
    assert rt_d5["post_exit_window_days"] == 5 and rt_d5["post_exit_window_complete"] is True
    assert rt_d5["is_sold_too_early"] is True


def test_a2_daily_review_blocks_same_day_evening_file_at_1500_reveal(tmp_path: Path) -> None:
    rdir = tmp_path / "reviews"
    rdir.mkdir()
    f_eve = rdir / "日复盘 2026-12-24.md"
    f_eve.write_text("# 日复盘 2026-12-24\n> 数据时点：2026-12-24 收盘\n盘后迎东信和平、恒宝股份晚间澄清无收入。\n", encoding="utf-8")
    eve_ts = _dt.datetime(2026, 12, 24, 23, 20, 3, tzinfo=TZ_SH).timestamp()
    os.utime(f_eve, (eve_ts, eve_ts))

    f_clean = rdir / "日复盘 2026-12-23.md"
    f_clean.write_text("# 日复盘 2026-12-23\n> 数据时点：2026-12-23 收盘\n大金融缩量护盘。\n", encoding="utf-8")
    clean_ts = _dt.datetime(2026, 12, 23, 15, 0, 0, tzinfo=TZ_SH).timestamp()
    os.utime(f_clean, (clean_ts, clean_ts))

    class _Ctx:
        def text_dir(self, name: str) -> Path | None:
            return rdir if name == "daily_review" else None

    md = SimMarketData(ctx=_Ctx())

    # At 15:00 on 2026-12-24 -> blocked!
    rev_1500 = md.get_daily_review("20261224", as_of_date="20261224", as_of_time="15:00:00")
    assert rev_1500["found"] is True
    assert rev_1500["future_filtered"] is True
    assert rev_1500["content"] == ""
    assert "2026-12-24 23:20:03" in rev_1500["written_at"]

    # Next trading day 08:30 -> unlocked!
    rev_next = md.get_daily_review("20261224", as_of_date="20261225", as_of_time="08:30:00")
    assert rev_next["future_filtered"] is False
    assert "东信和平" in rev_next["content"]

    # Clean file generated <= 15:00 without evening markers -> allowed at 15:00!
    rev_clean = md.get_daily_review("20261223", as_of_date="20261223", as_of_time="15:00:00")
    assert rev_clean["future_filtered"] is False
    assert "大金融缩量护盘" in rev_clean["content"]


def test_p2_4_n3_0930_opening_bar_triggers_stop_loss_and_breadth_fallback() -> None:
    store, md = MagicMock(), MagicMock()
    md.get_stock_name.return_value = "中际旭创"
    md.get_auction_series.return_value = [
        {"t": "20261211 09:24:57", "price": 390.0, "matched": 7495.0, "volume": 7495.0, "amount": 2923050.0}
    ]
    md.get_bars_with_intraday_synthesis.return_value = {
        "prev_close": 410.0,
        "bars": [{"trade_date": "20261210", "close": 410.0}],
        "today_bar": {"trade_date": "20261211", "open": 390.0, "high": 390.0, "low": 390.0, "close": 390.0, "raw_open": 390.0, "raw_high": 390.0, "raw_low": 390.0, "raw_close": 390.0, "vol_lots": 7495.0, "volume": 749500.0},
        "intraday_bars": [],  # At 09:30, 1m bars (starting at 09:31) are still empty!
    }
    state = {
        "uid": "u_0930",
        "mode": "tm_campaign",
        "trade_date": "20261211",
        "sim_time": "09:30:00",
        "cash": 100000.0,
        "positions": {
            "300308.SZ": {
                "ts_code": "300308.SZ",
                "name": "中际旭创",
                "qty": 100,
                "available_qty": 100,
                "avg_cost": 405.0,
                "last_price": 410.0,
                "lots": [{"buy_date": "20261210", "qty": 100, "cost_price": 405.0, "locked": False}],
            }
        },
        "cond_orders": [
            {"cond_id": "c_open", "id": "c_open", "ts_code": "300308.SZ", "side": "SELL", "type": "stop_loss", "qty": 100, "trigger_price": 398.5, "status": "ACTIVE"},
        ],
        "pending_orders": [],
    }
    evs = sim_replay._process_pending_and_conds(state, store, md, "20261211", "09:30:00", prev_hms="09:25:00")
    assert any(e["kind"] == "cond_executed" for e in evs)
    assert state["cond_orders"][0]["status"] == "TRIGGERED"
    assert "300308.SZ" not in state["positions"]

    # Also verify 09:30 breadth fallback uses 09:31 open without leaking 09:31 close
    md_b = SimMarketData.__new__(SimMarketData)
    md_b.get_daily_bars = MagicMock(side_effect=lambda c, d, **kw: [{"trade_date": "20261203", "raw_open": 2000.0, "raw_high": 5583.0, "raw_low": 50.0, "raw_close": 3533.0, "amount": 1e12}] if (c == "880005.SH" and kw.get("strict_before")) else [])
    md_b._query_sentiment_at = MagicMock(return_value={"trade_date": "20261203", "ts": "close", "zt_total": 92.0, "dt_total": 15.0})

    def _fake_1m(code: str, d8: str, as_of_time: Any = 1500, session_id: str = "default") -> dict[str, Any]:
        if int(as_of_time) <= 930:
            return {"freq": "1m", "bars": []}
        if code == "880005.SH":
            return {"freq": "1m", "bars": [{"hhmm": 931, "time": "09:31", "open": 1725.0, "high": 5583.0, "low": 40.0, "close": 3482.0}]}
        if code == "880006.SH":
            return {"freq": "1m", "bars": [{"hhmm": 931, "time": "09:31", "open": 2.0, "high": 15.0, "low": 2.0, "close": 14.0}]}
        return {"freq": "1m", "bars": []}

    md_b.get_intraday_1m = MagicMock(side_effect=_fake_1m)
    br = md_b.get_breadth_880_replay("20261204", "09:30:00")
    assert br["prev"]["limit_down"] == 15 and br["prev"]["limit_up"] == 92
    assert br["today"]["up"] == 1725 and br["today"]["limit_up"] == 2
    assert br["today"]["limit_down"] is None and "暂缺" in br["today"]["limit_down_note"]


def test_p0_4_queued_t1_prequeue_unlock_and_quota_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sim_matching, "now_beijing", lambda: _DT_DAY1)

    class _Ctx:
        def state_dir(self, name: str) -> Path:
            p = tmp_path / name
            p.mkdir(parents=True, exist_ok=True)
            return p

        quotes = type("_Q", (), {
            "order_quote": staticmethod(lambda code: {"code": code, "last": 10.0, "pre_close": 9.8, "limit_up": 10.78, "limit_down": 8.82, "asks": [{"price": 10.0, "vol": 5000}], "bids": [{"price": 9.99, "vol": 5000}], "fresh": True, "src": "stub"})
        })()

    ctx = _Ctx()
    store, md = SimStore(ctx=ctx), SimMarketData(ctx=ctx)
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    u = client.post("/api/p/sim/universes", json={"name": "T1测试", "mode": "live_paper", "initial_cash": 500000, "trade_date": "20261210"}).json()["universe"]["uid"]

    # 0) Empty position -> still rejects with no_sellable_position
    r_empty = client.post(f"/api/p/sim/universe/{u}/cond_order", json={"ts_code": "600256.SH", "type": "stop_loss", "qty": 1000, "trigger_price": 9.2})
    assert r_empty.status_code == 400 and r_empty.json()["detail"]["error_code"] == "no_sellable_position"

    # 1) Buy 9000 shares on Day 1 -> T+1 locked (available_qty == 0)
    r_buy = client.post(f"/api/p/sim/universe/{u}/order", json={"ts_code": "600256.SH", "side": "BUY", "qty": 9000, "order_type": "market", "stop_loss_1r": 9.4, "playbook_id": "N4"})
    assert r_buy.status_code == 200 and r_buy.json()["execution"]["playbook_id"] == "N4"

    # 2) Add stop_loss for 9000 shares on Day 1 -> succeeds with status="QUEUED_T1"
    r_co = client.post(f"/api/p/sim/universe/{u}/cond_order", json={"ts_code": "600256.SH", "type": "stop_loss", "qty": 9000, "trigger_price": 9.3, "sync_stop_loss_1r": True})
    assert r_co.status_code == 200
    co = r_co.json()["cond_order"]
    assert co["status"] == "QUEUED_T1"
    assert r_co.json()["universe"]["positions"]["600256.SH"]["stop_loss_1r"] == 9.3

    # 3) Over-quota second cond order on Day 1 -> rejected with cond_qty_exceeds_available
    r_over = client.post(f"/api/p/sim/universe/{u}/cond_order", json={"ts_code": "600256.SH", "type": "take_profit", "qty": 100, "trigger_price": 11.2})
    assert r_over.status_code == 400 and r_over.json()["detail"]["error_code"] == "cond_qty_exceeds_available"

    # 4) Standalone stop_loss_1r update without creating cond order
    r_upd = client.post(f"/api/p/sim/universe/{u}/cond_order", json={"ts_code": "600256.SH", "trigger_price": 9.25, "only_sync_stop_1r": True})
    assert r_upd.status_code == 200 and r_upd.json()["stop_loss_1r"] == 9.25

    # 5) Roll to Day 2 (20261211) -> QUEUED_T1 automatically promotes to ACTIVE and triggers on price drop!
    st = store.get_universe(u)
    assert st is not None
    roll_info = sim_matching.roll_to_date(st, "20261211")
    assert co["cond_id"] in roll_info["promoted_conds"]
    assert st["cond_orders"][0]["status"] == "ACTIVE"
    trigs = sim_matching.evaluate_cond_orders(st["cond_orders"], {"600256.SH": {"close": 9.2, "low": 9.2, "high": 9.35}}, state=st)
    assert len(trigs) == 1 and trigs[0]["t1_blocked"] is False
