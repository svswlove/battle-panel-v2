# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_s2b_performance_and_discipline.py · S2-B 净值基准、多维度档案、纪律审计与哨兵心跳单测。"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register
from app.plugins.agent_arena.sentinel_style import build_sentinel_status
from app.plugins.agent_arena.store import ArenaPluginStore, TZ_SH


class _FakeCtx:
    def __init__(self, data_dir: Path, db_path: Path) -> None:
        self.id = "agent_arena"
        self.data_dir = data_dir
        self.config = {"mcp_port": 8819}
        self._db_path = db_path
        self.quotes = None

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "track_pool.db"
        return sqlite3.connect(str(self._db_path))

    def json_read(self, name: str) -> Any:
        assert name == "stock_names"
        return {"date": "2026-12-17", "names": {"000001": "平安银行", "600519": "贵州茅台", "300750": "宁德时代"}}


def _seed_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    rows = [
        # 上证指数: 1210=3000 -> 1217=3060 (+2.0%)
        ("000001.SH", "20261210", 2990.0, 3000.0),
        ("000001.SH", "20261211", 3005.0, 3015.0),
        ("000001.SH", "20261214", 3010.0, 3030.0),
        ("000001.SH", "20261215", 3020.0, 3045.0),
        ("000001.SH", "20261216", 3030.0, 3050.0),
        ("000001.SH", "20261217", 3040.0, 3060.0),
        # 全A等权: 1210=1000 -> 1217=1040 (+4.0%)
        ("880008.SH", "20261210", 995.0, 1000.0),
        ("880008.SH", "20261211", 1000.0, 1010.0),
        ("880008.SH", "20261214", 1010.0, 1020.0),
        ("880008.SH", "20261215", 1018.0, 1025.0),
        ("880008.SH", "20261216", 1022.0, 1030.0),
        ("880008.SH", "20261217", 1030.0, 1040.0),
        # 个股 000001.SZ: 1210 买10.0 (止损9.5, 周期1-3d -> 第3日1215收盘10.1), 现价8.9 (破1R且超期)
        ("000001.SZ", "20261210", 9.9, 10.0),
        ("000001.SZ", "20261211", 9.8, 10.2),
        ("000001.SZ", "20261214", 9.7, 10.3),
        ("000001.SZ", "20261215", 9.6, 10.1),
        ("000001.SZ", "20261216", 9.2, 9.3),
        ("000001.SZ", "20261217", 8.8, 8.9),
        # 个股 600519.SH: 稳健止盈 +400 元
        ("600519.SH", "20261210", 99.0, 100.0),
        ("600519.SH", "20261211", 101.0, 104.0),
        # 个股 300750.SZ: 强闯红灯买入后亏损
        ("300750.SZ", "20261216", 198.0, 200.0),
        ("300750.SZ", "20261217", 190.0, 192.0),
    ]
    conn.executemany("INSERT INTO kline (ts_code, trade_date, low, close) VALUES (?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    _seed_db(db_path)
    ctx = _FakeCtx(arena_dir, db_path)
    app = FastAPI()
    app.include_router(register(ctx, sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    return TestClient(app), arena_dir, sim_dir


def test_performance_curve_archive_discipline_audit_and_sentinel(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "s2b_cat", "name": "纪律审计猫", "style_profile": "short_term"})

    store = ArenaPluginStore(base_dir=arena_dir)
    seat = store.get_seat("s2b_cat")
    assert seat is not None

    # 1. 构造实盘宇宙账本：
    # - 600519.SH: 100 股 @100 买 (stop=96, horizon=3d), 次日 @104 卖 (纯盈利 +400)，虽带历史 RED_GATE 标签但环境择时不扣纪律分，平仓后撤条件单也不算违纪
    # - 000001.SZ: 1000 股 @10 买 (stop=9.5, horizon=1-3d), 盘中撤了保护条件单 + 扛到 8.9 (破1R 且超期)
    # - 300750.SZ: 100 股 @200 突破自身申报契约 SELF_CONTRACT_SINGLE_CAP 买入, 现价 192 (亏 -800)
    u_dir = sim_dir / "universes" / "arena_s2b_cat"
    u_dir.mkdir(parents=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": "arena_s2b_cat",
        "name": "Arena·纪律审计猫",
        "initial_cash": 100000.0,
        "cash": 70400.0,
        "realized_pnl": 400.0,
        "trade_date": "20261217",
        "positions": {
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 8.9, "stop_loss_1r": 9.5},
            "300750.SZ": {"ts_code": "300750.SZ", "name": "宁德时代", "qty": 100, "available_qty": 0, "avg_cost": 200.0, "last_price": 192.0, "stop_loss_1r": 188.0},
        },
        "cond_orders": [
            {"cond_id": "c_pa_stop", "ts_code": "000001.SZ", "type": "stop_loss", "trigger_price": 9.5, "status": "CANCELLED", "closed_at": "2026-12-15 10:00:00"},
            {"cond_id": "c_mt_clean", "ts_code": "600519.SH", "type": "stop_loss", "trigger_price": 96.0, "status": "CANCELLED", "cancel_reason": "position_closed", "closed_at": "2026-12-11 10:00:00"},
        ],
        "equity_curve": [
            {"date": "20261210", "time": "09:30:00", "equity": 100000.0},
            {"date": "20261211", "time": "15:00:00", "equity": 100600.0},
            {"date": "20261215", "time": "15:00:00", "equity": 100500.0},
            {"date": "20261217", "time": "15:00:00", "equity": 98500.0},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    exec_rows = [
        {"exec_id": "e1", "order_id": "o1", "ts": "2026-12-10 09:35:00", "trade_date": "20261210", "ts_code": "600519.SH", "name": "贵州茅台", "side": "BUY", "qty": 100, "price": 100.0, "fee": 0.0, "stop_loss_1r": 96.0, "discipline_flags": ["RED_GATE", "STYLE_SINGLE_CAP"]},
        {"exec_id": "e2", "order_id": "o2", "ts": "2026-12-11 10:00:00", "trade_date": "20261211", "ts_code": "600519.SH", "name": "贵州茅台", "side": "SELL", "qty": 100, "price": 104.0, "fee": 0.0},
        {"exec_id": "e3", "order_id": "o3", "ts": "2026-12-10 09:40:00", "trade_date": "20261210", "ts_code": "000001.SZ", "name": "平安银行", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "e4", "order_id": "o4", "ts": "2026-12-16 10:15:00", "trade_date": "20261216", "ts_code": "300750.SZ", "name": "宁德时代", "side": "BUY", "qty": 100, "price": 200.0, "fee": 0.0, "stop_loss_1r": 188.0, "discipline_flags": ["SELF_CONTRACT_SINGLE_CAP"]},
    ]
    (u_dir / "executions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in exec_rows), encoding="utf-8")

    dec_rows = [
        {"order_id": "o1", "ts": "2026-12-10 09:35:00", "trade_date": "20261210", "action": "BUY", "ts_code": "600519.SH", "logic_tag": "3d", "stop_loss_1r": 96.0, "discipline_flags": ["RED_GATE"]},
        {"order_id": "o3", "ts": "2026-12-10 09:40:00", "trade_date": "20261210", "action": "BUY", "ts_code": "000001.SZ", "logic_tag": "1-3d", "stop_loss_1r": 9.5},
        {"order_id": "o4", "ts": "2026-12-16 10:15:00", "trade_date": "20261216", "action": "BUY", "ts_code": "300750.SZ", "logic_tag": "1-3d", "stop_loss_1r": 188.0, "discipline_flags": ["SELF_CONTRACT_SINGLE_CAP"], "note": "突破自身风控契约买入"},
        {"order_id": "o_pass", "ts": "2026-12-17 09:30:00", "trade_date": "20261217", "action": "PASS", "ts_code": "", "note": "空仓观望"},
        {"order_id": "o_can", "ts": "2026-12-17 10:00:00", "trade_date": "20261217", "action": "CANCEL", "ts_code": "000001.SZ", "note": "盘中撤掉补仓挂单"},
    ]
    (u_dir / "decisions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in dec_rows), encoding="utf-8")

    # 补充 1 场已结束历史战役 + 1 局道场揭示 + 外置哨兵心跳
    (arena_dir / "agents" / "s2b_cat" / "replay_campaigns.json").write_text(json.dumps({
        "schema_version": 1, "agent_id": "s2b_cat",
        "campaigns": {"tm_h1": {"replay_uid": "tm_h1", "name": "历史战役1", "blind_mode": True, "status": "FINISHED", "start_date": "20261201", "campaign_days": 5, "ended_at": "2026-12-16 15:00:00", "final_summary": {"final_equity": 106000.0, "return_pct": 6.0, "max_drawdown_pct": 1.8, "trade_count": 2, "pass_count": 1, "violation_count": 0, "days_completed": 5, "end_date": "20261205"}}},
    }, ensure_ascii=False), encoding="utf-8")
    store._append_jsonl_locked(store.events_path("s2b_cat"), {
        "ts": "2026-12-17 09:25:02", "trade_date": "20261217", "sim_time": "09:25:02",
        "agent_id": "s2b_cat", "sim_uid": "arena_s2b_cat", "mode": "live_paper", "session_epoch": 1,
        "event_type": "WAKE_HIT", "payload": {"rule_id": "pulse_0925", "rule_type": "schedule_time", "summary": "早盘竞价定策到达", "ap_remaining": 7},
    })
    store._append_jsonl_locked(store.events_path("s2b_cat"), {
        "ts": "2026-12-17 11:00:00", "trade_date": "20261217", "sim_time": "11:00:00",
        "agent_id": "s2b_cat", "sim_uid": "dojo_1", "mode": "dojo_run", "session_epoch": 1,
        "event_type": "TOOL_SCAN", "payload": {"tool": "dojo_reveal", "dojo_uid": "dojo_1", "grade": "S", "score": 92.0, "quadrant": "真龙卡位王"},
    })
    now_hb = _dt.datetime.now(TZ_SH).strftime("%Y-%m-%d %H:%M:%S")
    (arena_dir / "wake_heartbeat.json").write_text(json.dumps({
        "schema_version": 1, "status": "RUNNING", "mode": "loop", "pid": 12345, "interval_s": 15.0,
        "trade_date": _dt.datetime.now(TZ_SH).strftime("%Y%m%d"), "last_heartbeat_at": now_hb,
        "cycle_count": 4, "total_hits_today": 1, "total_t1_muted_today": 2,
        "per_agent": {"s2b_cat": {"hits_today": 1, "t1_muted_today": 2, "last_hit_at": now_hb, "last_rule_id": "pulse_0925", "last_summary": "早盘竞价定策到达"}},
        "recent_hits": [{"ts": now_hb, "agent_id": "s2b_cat", "rule_id": "pulse_0925", "summary": "早盘竞价定策到达"}],
    }, ensure_ascii=False), encoding="utf-8")

    # 请求 /performance 与 /discipline
    r_perf = client.get("/api/p/agent_arena/seats/s2b_cat/performance")
    assert r_perf.status_code == 200
    perf = r_perf.json()
    assert perf["ok"] is True

    # 1. 曲线与基准对比：实盘 100000 -> 98500 (-1.5%), 上证 +2.0%, 全A +4.0% => excess_vs_sh = -3.5%
    curve = perf["curve"]
    assert curve["available"] is True and len(curve["points"]) == 4
    assert curve["latest_return_pct"] == -1.5
    assert curve["sh_return_pct"] == 2.0
    assert curve["alla_return_pct"] == 4.0
    assert curve["excess_vs_sh_pct"] == -3.5
    assert curve["excess_vs_alla_pct"] == -5.5
    assert curve["max_drawdown_pct"] == 2.09  # (100600 - 98500) / 100600 * 100

    # 2. 多维度档案
    arch = perf["archive"]
    assert arch["live"]["win_rate_pct"] == 100.0  # 600519 已平仓唯一回合盈利
    assert arch["campaign"]["finished_count"] == 1 and arch["campaign"]["avg_return_pct"] == 6.0
    assert arch["dojo"]["revealed_count"] == 1 and arch["dojo"]["avg_score"] == 92.0
    assert arch["dojo"]["high_grade_rate_pct"] == 100.0

    # 3. 纪律审计：1/3 交易完全合规 (33.3%), 含 cond_cancel + stop_breach + horizon_overdue + force_override + order_cancel
    disc = perf["discipline"]
    dsum = disc["summary"]
    assert dsum["total_planned_trades"] == 3
    assert dsum["compliant_trades"] == 1
    assert dsum["discipline_1r_rate_pct"] == 33.3
    assert dsum["cond_cancel_count"] == 1  # 600519 平仓后撤单未误报，仅 000001.SZ 命中
    assert dsum["stop_breach_count"] == 1
    assert dsum["horizon_overdue_count"] == 1
    assert dsum["force_override_count"] == 1
    assert dsum["order_cancel_count"] == 1
    # 000001.SZ 最严重 net diff = (8.9 - 10.1)*1000 = -1200.0 (horizon_overdue) vs -600.0 (stop_breach/cond_cancel); 300750.SZ = -800.0 => total_equity_diff = -2000.0
    assert dsum["total_equity_diff"] == -2000.0

    r_disc = client.get("/api/p/agent_arena/seats/s2b_cat/discipline")
    assert r_disc.status_code == 200 and r_disc.json()["summary"]["discipline_1r_rate_pct"] == 33.3

    # 4. 流派参考画像与哨兵心跳状态
    assert perf["style_meta"]["id"] == "short_term"
    assert perf["style_meta"]["f10_enabled"] is True
    assert perf["style_meta"]["max_daily_bars"] == 500
    assert perf["style_meta"]["blocked_wake_rule_types"] == []
    assert perf["style_meta"]["max_single_position_pct"] == 25.0
    assert perf["sentinel"]["state"] == "RUNNING"
    assert perf["sentinel"]["hits_today"] == 1
    assert perf["sentinel"]["t1_muted_today"] == 2

    # 5. 验证哨兵心跳超时降级为 STALE
    stale_hb = build_sentinel_status(
        store, seat,
        now_dt=_dt.datetime.now(TZ_SH) + _dt.timedelta(minutes=5),
    )
    assert stale_hb["state"] == "STALE"
