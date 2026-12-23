# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_evolution_phase1.py · Phase 1 纯数学、5态判卷与插件只读进化接口单测。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena import backend as aa_backend
from app.shared.arena_call_grader import grade_due_calls, grade_tomorrow_call, validate_tomorrow_calls
from app.shared.arena_evolution_math import (
    build_daily_regime_series,
    build_position_episodes,
    compute_clean_move_pass_audit,
    compute_playbook_regime_stats,
    compute_regime_benchmark_alpha,
    compute_unfilled_limit_stats,
    map_macro_regime,
)


def test_macro_regime_hysteresis_prevents_jitter() -> None:
    assert map_macro_regime("空", "冰点", 15.0) == "HEADWIND"
    # 滞后带：前日 HEADWIND，情绪分微升到 27（<= 25+3）仍留 HEADWIND
    assert map_macro_regime("震荡", "分歧", 27.0, prev_regime="HEADWIND") == "HEADWIND"
    assert map_macro_regime("震荡", "修复", 45.0, prev_regime="HEADWIND") == "CHOPPY"
    assert map_macro_regime("多", "发酵", 68.0, prev_regime="CHOPPY") == "TAILWIND"
    assert map_macro_regime("震荡", "分歧", 58.0, prev_regime="TAILWIND") == "TAILWIND"


def test_position_episode_single_playbook_inheritance_and_t1_lock_trap() -> None:
    execs = [
        {"exec_id": "e1", "order_id": "o1", "ts_code": "600256.SH", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 5.0, "trade_date": "20261221", "ts": "2026-12-21 10:00:00"},
        {"exec_id": "e2", "order_id": "o2", "ts_code": "600256.SH", "side": "BUY", "qty": 500, "price": 10.2, "fee": 3.0, "trade_date": "20261221", "ts": "2026-12-21 14:00:00"},
        {"exec_id": "e3", "order_id": "o3", "ts_code": "600256.SH", "side": "SELL", "qty": 1500, "price": 9.1, "fee": 15.0, "trade_date": "20261222", "ts": "2026-12-22 09:35:00"},
    ]
    decs = [
        {"order_id": "o1", "action": "BUY", "ts_code": "600256.SH", "trade_date": "20261221", "logic_tag": "P1_breakout", "stop_loss_1r": 9.5, "env_snapshot": {"regime": {"state": "多"}, "sentiment": {"stage": "发酵", "score": 66}}},
        {"order_id": "o2", "action": "BUY", "ts_code": "600256.SH", "trade_date": "20261221", "logic_tag": "P2_other", "stop_loss_1r": 9.5},
    ]
    bars = {
        "600256.SH": [
            {"trade_date": "20261221", "open": 9.9, "high": 10.3, "low": 9.7, "close": 9.75},
            {"trade_date": "20261222", "open": 9.2, "high": 9.3, "low": 9.0, "close": 9.15},
        ]
    }
    eps = build_position_episodes(execs, decs, price_series_fn=lambda c, s, e: bars.get(c, []))
    assert len(eps) == 1
    assert eps[0]["playbook_id"] == "P1_breakout"  # 加仓强制继承首笔招式
    assert eps[0]["legs"] == 2
    assert eps[0]["entry_regime"] == "TAILWIND"
    assert eps[0]["excursion_cause"] == "t1_lock_trap"

    pb_stats = compute_playbook_regime_stats(
        eps,
        [{"playbook_id": "P1_breakout", "name": "突破", "status": "INCUBATING", "target_regimes": ["TAILWIND"]}],
        today_macro_regime="HEADWIND",
    )
    assert pb_stats[0]["dormant_today"] is True
    assert pb_stats[0]["in_regime"]["win_rate_pct"] is None  # <5 笔脱敏


def test_regime_benchmark_alpha_cash_drag_and_clean_move_and_unfilled() -> None:
    daily = build_daily_regime_series(
        amv_regime_doc={"date": "2026-12-23", "state": "多", "recent_switches": [{"date": "2026-12-18", "dir": "多"}]},
        panic_series=[
            {"date": "20261221", "median_pct": 1.8, "panic": 68, "state": "发酵"},
            {"date": "20261222", "median_pct": 1.2, "panic": 65, "state": "发酵"},
            {"date": "20261223", "median_pct": 0.9, "panic": 64, "state": "发酵"},
        ],
    )
    # 席位全程空仓 500000 零波动 -> 顺风期跑输全 A 触发 CASH_DRAG
    eq_pts = [{"date": d, "equity": 500000.0} for d in ("20261221", "20261222", "20261223")]
    ba = compute_regime_benchmark_alpha(eq_pts, daily, window_days=20)
    assert ba["by_regime"]["TAILWIND"]["cash_drag"] is True
    assert any("CASH_DRAG" in f for f in ba["flags"])

    # Clean Move: 3 日内未先破 -5% (-1R) 即涨超 +7.5% (+1.5R) -> MISSED_EDGE
    pass_evs = [{"mode": "live_paper", "event_type": "ORDER_PASS", "trade_date": "20261221", "payload": {"ts_code": "600256.SH", "rejected_candidates": [{"ts_code": "600256.SH", "reason": "怕高"}]}}]
    bars_cm = {"600256.SH": [
        {"trade_date": "20261221", "open": 10.0, "high": 10.1, "low": 9.9, "close": 10.0},
        {"trade_date": "20261222", "open": 10.0, "high": 10.9, "low": 9.8, "close": 10.8},
    ]}
    pa = compute_clean_move_pass_audit(pass_evs, [{"playbook_id": "P1", "status": "ACTIVE", "target_regimes": ["TAILWIND"]}], daily, price_series_fn=lambda c, s, e: bars_cm.get(c, []))
    assert pa["missed_edge_count"] == 1

    # Unfilled DAY limit rate
    decs = [
        {"order_id": "ord_1", "action": "BUY", "ts_code": "600256.SH", "trade_date": "20261221"},
        {"order_id": "ord_1", "action": "CANCEL", "logic_tag": "收盘失效", "ts_code": "600256.SH", "trade_date": "20261221"},
        {"order_id": "ord_2", "action": "BUY", "ts_code": "600256.SH", "trade_date": "20261221"},
    ]
    execs = [{"order_id": "ord_2", "side": "BUY", "ts_code": "600256.SH", "trade_date": "20261221"}]
    unf = compute_unfilled_limit_stats(decs, execs, price_series_fn=lambda c, s, e: bars_cm.get(c, []))
    assert unf["unfilled_limit_missed_rate_pct"] == 50.0
    assert unf["expired_buy_next_day_avg_pct"] == 8.0


def test_tomorrow_call_5_states_and_one_word_limit_exempt() -> None:
    calls = validate_tomorrow_calls([{
        "target_trade_date": "2026-12-24",
        "symbol": "600256",
        "playbook_id": "P1_ice",
        "trigger_cond": {"price_gte": 8.11, "min_vol_ratio": 1.5},
        "planned_action": "BUY",
        "invalidation_price": 7.85,
    }])
    c = calls[0]
    assert c["symbol"] == "600256.SH"

    # 1) TRIGGERED_AND_EXECUTED
    r1 = grade_tomorrow_call(c, day_bar={"open": 8.0, "high": 8.25, "low": 7.95, "close": 8.20, "vol": 200}, prev_close=8.0, avg_vol_5d=100, day_orders=[{"ts_code": "600256.SH", "side": "BUY"}])
    assert r1["verdict"] == "TRIGGERED_AND_EXECUTED"

    # 2) TRIGGERED_BUT_HESITATED
    r2 = grade_tomorrow_call(c, day_bar={"open": 8.0, "high": 8.25, "low": 7.95, "close": 8.20, "vol": 200}, prev_close=8.0, avg_vol_5d=100, day_orders=[])
    assert r2["verdict"] == "TRIGGERED_BUT_HESITATED"

    # 3) INVALIDATED_AND_DISCIPLINED
    r3 = grade_tomorrow_call(c, day_bar={"open": 7.95, "high": 8.0, "low": 7.80, "close": 7.82, "vol": 120}, prev_close=8.0, avg_vol_5d=100, day_orders=[])
    assert r3["verdict"] == "INVALIDATED_AND_DISCIPLINED"

    # 4) INVALIDATED_BUT_FORCED
    r4 = grade_tomorrow_call(c, day_bar={"open": 7.95, "high": 8.0, "low": 7.80, "close": 7.82, "vol": 120}, prev_close=8.0, avg_vol_5d=100, day_orders=[{"ts_code": "600256.SH", "side": "BUY"}])
    assert r4["verdict"] == "INVALIDATED_BUT_FORCED"

    # 5) UNTRIGGERED + one-word limit-up exemption
    r5 = grade_tomorrow_call(c, day_bar={"open": 8.80, "high": 8.80, "low": 8.80, "close": 8.80, "vol": 50}, prev_close=8.0, avg_vol_5d=100, day_orders=[])
    assert r5["verdict"] == "UNTRIGGERED" and r5["one_word_limit_exempt"] is True


def test_evolution_endpoint_end_to_end(tmp_path: Path) -> None:
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL)")
    conn.execute("CREATE TABLE sentiment (trade_date TEXT, stage TEXT, up_cnt REAL, down_cnt REAL, zt_total REAL, dt_total REAL)")
    conn.execute("INSERT INTO kline VALUES ('600256.SH','20261223',8.0,8.05,7.9,8.0,100,800)")
    conn.execute("INSERT INTO kline VALUES ('600256.SH','20261224',8.05,8.30,7.95,8.25,200,1650)")
    conn.execute("INSERT INTO sentiment VALUES ('20261223','退潮',700,4500,30,30)")
    conn.execute("INSERT INTO sentiment VALUES ('20261224','发酵',3800,1200,80,5)")
    conn.commit()
    conn.close()

    out_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    out_dir.mkdir(parents=True, exist_ok=True)
    sim_dir.mkdir(parents=True, exist_ok=True)

    class _FakeCtx:
        id = "agent_arena"
        data_dir = out_dir
        config = {"mcp_port": 8819}
        def db_read(self, name: str) -> sqlite3.Connection: return sqlite3.connect(db_path)
        def json_read(self, name: str) -> dict[str, Any]: return {"600256.SH": "广汇能源"}
        def panel_json(self, name: str) -> dict[str, Any]:
            if name == "amv_regime_latest":
                return {"date": "2026-12-24", "state": "多", "recent_switches": [{"date": "2026-12-23", "dir": "空"}, {"date": "2026-12-24", "dir": "多"}]}
            return {"series": [{"date": "20261223", "median_pct": -2.1, "panic": 15.0, "state": "冰点"}, {"date": "20261224", "median_pct": 1.6, "panic": 65.0, "state": "发酵"}]}

    app = FastAPI()
    app.include_router(aa_backend.register(_FakeCtx(), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)
    r_create = client.post("/api/p/agent_arena/seats", json={"agent_id": "xiaoqiao", "name": "小乔"})
    assert r_create.status_code == 200
    j_path = out_dir / "agents" / "xiaoqiao" / "journal.jsonl"
    j_path.parent.mkdir(parents=True, exist_ok=True)
    j_path.write_text(
        json.dumps({"trade_date": "20261223", "note": "盯紧量价", "tomorrow_calls": [{"target_trade_date": "2026-12-24", "target_trade_date8": "20261224", "symbol": "600256.SH", "playbook_id": "P1", "trigger_cond": {"price_gte": 8.11, "min_vol_ratio": 1.5}, "planned_action": "BUY", "invalidation_price": 7.85}]}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    resp = client.get("/api/p/agent_arena/seats/xiaoqiao/evolution?today_date=20261224")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["today_macro_regime"] == "TAILWIND"
    assert len(body["summary_6lines"]) == 6
    assert body["graded_tomorrow_calls"][0]["verdict"] == "TRIGGERED_BUT_HESITATED"
