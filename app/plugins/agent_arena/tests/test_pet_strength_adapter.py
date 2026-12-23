# -*- coding: utf-8 -*-
"""tests/test_pet_strength_adapter.py · 宠物等级与五维战力后端接线、多宠隔离与边界单测。"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register
from app.plugins.agent_arena.store import ArenaPluginStore

PLUGIN_DIR = Path(__file__).resolve().parents[1]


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
        return {"000001.SZ": "平安银行", "600519.SH": "贵州茅台", "300750.SZ": "宁德时代"}


def _make_client(tmp_path: Path) -> tuple[TestClient, ArenaPluginStore, Path]:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    conn.executemany(
        "INSERT INTO kline (ts_code, trade_date, low, close) VALUES (?, ?, ?, ?)",
        [
            ("000001.SZ", "20261210", 9.8, 10.0),
            ("000001.SZ", "20261211", 10.2, 11.2),
            ("000001.SZ", "20261212", 10.8, 11.5),
            ("600519.SH", "20261210", 99.0, 100.0),
            ("600519.SH", "20261211", 92.0, 93.0),
            ("000001.SH", "20261210", 3000.0, 3010.0),
            ("000001.SH", "20261211", 3005.0, 3020.0),
        ],
    )
    conn.commit()
    conn.close()
    ctx = _FakeCtx(arena_dir, db_path)
    app = FastAPI()
    app.include_router(register(ctx, sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    return TestClient(app), ArenaPluginStore(base_dir=arena_dir), sim_dir


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def test_empty_and_new_pet_neutral_profile_and_backward_compat(tmp_path: Path) -> None:
    client, _, _ = _make_client(tmp_path)

    # 无席位时 pet_profile 为 None 且不破坏旧字段
    r0 = client.get("/api/p/agent_arena/state")
    assert r0.status_code == 200
    d0 = r0.json()
    assert d0["ok"] is True and d0["seats"] == [] and d0["pet_profile"] is None

    # 新招募席位：缺失指标传 None -> 中性 50 分基准 + Lv.1 见习猫，且 /state 旧字段键集完整保留
    client.post("/api/p/agent_arena/seats", json={"agent_id": "fresh_cat", "name": "萌新猫"})
    d1 = client.get("/api/p/agent_arena/state?agent_id=fresh_cat").json()
    legacy_keys = {
        "ok", "arena_enabled", "mcp_port", "seats", "active_agent_id", "seat", "account",
        "wake_rules", "wake_inbox", "unread_wake_count", "funnel", "soul_capsule", "mood",
        "lifeline", "homework_summary", "active_replay", "campaign_stats", "style_meta",
        "sentinel", "discipline_summary", "derby_brief", "theme_colors", "avatar_presets",
        "chibi_skins", "skin_packs",
    }
    assert legacy_keys.issubset(set(d1.keys()))
    prof = d1["pet_profile"]
    assert prof is not None
    assert prof["agent_id"] == "fresh_cat"
    assert prof["has_data"] is False
    assert prof["xp_level"]["level"] == 1
    assert prof["xp_level"]["title"] == "见习猫"
    assert prof["xp_level"]["xp"] == 0
    assert prof["strength"]["radar"] == {
        "offense": 50.0, "defense": 50.0, "discipline": 50.0, "sharpness": 50.0, "diligence": 0.0,
    }
    assert "手痒劳模 · 越忙越亏" not in prof["strength"]["tags"]


def test_real_stats_aggregation_fifo_and_performance_parity(tmp_path: Path) -> None:
    client, store, sim_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "sniper_cat", "name": "狙击猫"})
    seat = store.get_seat("sniper_cat")
    assert seat is not None

    # 写入真实实盘宇宙状态与 FIFO 闭环成交流水（带 1R 止损位）
    u_dir = sim_dir / "universes" / seat["sim_uid"]
    u_dir.mkdir(parents=True, exist_ok=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": seat["sim_uid"],
        "initial_cash": 100000.0,
        "cash": 112000.0,
        "trade_date": "20261212",
        "positions": {},
        "equity_curve": [
            {"date": "20261210", "equity": 100000.0},
            {"date": "20261211", "equity": 106000.0},
            {"date": "20261212", "equity": 112000.0},
        ],
    }), encoding="utf-8")
    _write_jsonl(u_dir / "executions.jsonl", [
        {"order_id": "o1", "ts": "2026-12-10 09:40:00", "trade_date": "20261210", "ts_code": "000001.SZ", "side": "BUY", "qty": 5000, "price": 10.0, "fee": 5.0, "stop_loss_1r": 9.5},
        {"order_id": "o2", "ts": "2026-12-11 10:15:00", "trade_date": "20261211", "ts_code": "000001.SZ", "side": "SELL", "qty": 5000, "price": 11.2, "fee": 5.0},
        {"order_id": "o3", "ts": "2026-12-11 13:20:00", "trade_date": "20261211", "ts_code": "000001.SZ", "side": "BUY", "qty": 5000, "price": 11.0, "fee": 5.0, "stop_loss_1r": 10.4},
        {"order_id": "o4", "ts": "2026-12-12 10:10:00", "trade_date": "20261212", "ts_code": "000001.SZ", "side": "SELL", "qty": 5000, "price": 11.6, "fee": 5.0},
    ])

    # 写入看盘、唤醒命中、晚间/周度复盘与组队副本完成记录
    store.append_event(seat, "CHECKIN", {"client_type": "hana"}, trade_date="20261210")
    store.append_event(seat, "TOOL_SCAN", {"tool": "get_stock_brief", "ts_code": "000001.SZ"}, trade_date="20261210")
    store.append_event(seat, "NIGHTLY_REVIEW", {"review_kind": "nightly_review"}, trade_date="20261210")
    store.append_event(seat, "WEEKLY_REVIEW", {"review_kind": "weekly_review"}, trade_date="20261213")
    store._append_jsonl_locked(store.wake_inbox_path("sniper_cat"), {
        "id": "wk_1", "ts": "2026-12-10 09:35:00", "trade_date": "20261210",
        "rule_type": "price_above", "ts_code": "000001.SZ", "read": True,
    })
    (store.replay_campaigns_path("sniper_cat")).write_text(json.dumps({
        "schema_version": 1,
        "agent_id": "sniper_cat",
        "campaigns": {
            "rep_1": {
                "replay_uid": "rep_1", "name": "组队战", "status": "FINISHED",
                "cohort_id": "coh_1700000_ab12", "start_date": "20261201",
                "final_summary": {"return_pct": 8.0, "max_drawdown_pct": 2.0, "trade_count": 4},
            },
        },
    }), encoding="utf-8")

    st = client.get("/api/p/agent_arena/state?agent_id=sniper_cat").json()
    perf = client.get("/api/p/agent_arena/seats/sniper_cat/performance").json()
    prof = st["pet_profile"]
    assert prof["has_data"] is True
    assert prof["xp_level"]["squad_bonus_applied"] is True
    # watch(20) + dungeon(50) + nightly(30) + weekly(80) = 180 -> squad * 1.2 = 216 -> Lv.2
    assert prof["xp_level"]["xp"] >= 200 and prof["xp_level"]["level"] >= 2
    assert prof["strength"]["radar"]["offense"] > 60.0
    assert prof["strength"]["radar"]["defense"] > 75.0
    assert prof["strength"]["meta"]["closed_trades"] == 2
    assert prof["strength"]["meta"]["small_sample"] is True
    assert perf["pet_profile"]["xp_level"]["xp"] == prof["xp_level"]["xp"]
    assert perf["pet_profile"]["strength"]["radar"] == prof["strength"]["radar"]


def test_multi_pet_strict_isolation_and_no_xp_drop_after_many_events(tmp_path: Path) -> None:
    client, store, sim_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_steady", "name": "稳健猫"})
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_hyper", "name": "手痒猫"})
    steady = store.get_seat("pet_steady")
    hyper = store.get_seat("pet_hyper")
    assert steady is not None and hyper is not None

    # 稳健猫：高收益低回撤
    u_s = sim_dir / "universes" / steady["sim_uid"]
    u_s.mkdir(parents=True, exist_ok=True)
    (u_s / "state.json").write_text(json.dumps({
        "uid": steady["sim_uid"], "initial_cash": 100000.0, "cash": 118000.0, "trade_date": "20261212",
        "positions": {},
        "equity_curve": [{"date": "20261210", "equity": 100000.0}, {"date": "20261212", "equity": 118000.0}],
    }), encoding="utf-8")
    store.append_event(steady, "NIGHTLY_REVIEW", {}, trade_date="20261210")

    # 手痒猫：高频操作 + 大量副本与复盘 + 明显亏损 + 高回撤 -> 命中「手痒劳模 · 越忙越亏」
    u_h = sim_dir / "universes" / hyper["sim_uid"]
    u_h.mkdir(parents=True, exist_ok=True)
    (u_h / "state.json").write_text(json.dumps({
        "uid": hyper["sim_uid"], "initial_cash": 100000.0, "cash": 85000.0, "trade_date": "20261212",
        "positions": {},
        "equity_curve": [
            {"date": "20261210", "equity": 100000.0},
            {"date": "20261211", "equity": 90000.0},
            {"date": "20261212", "equity": 85000.0},
        ],
    }), encoding="utf-8")
    hyper_execs = []
    for i in range(12):
        hyper_execs.append({"order_id": f"b{i}", "ts": f"2026-12-10 09:{30+i:02d}:00", "trade_date": "20261210", "ts_code": "600519.SH", "side": "BUY", "qty": 100, "price": 100.0, "fee": 5.0})
        hyper_execs.append({"order_id": f"s{i}", "ts": f"2026-12-11 09:{30+i:02d}:00", "trade_date": "20261211", "ts_code": "600519.SH", "side": "SELL", "qty": 100, "price": 93.0, "fee": 5.0})
    _write_jsonl(u_h / "executions.jsonl", hyper_execs)
    for d in range(12):
        store.append_event(hyper, "NIGHTLY_REVIEW", {}, trade_date=f"202612{10 + (d % 10):02d}")
    for w in range(3):
        store.append_event(hyper, "WEEKLY_REVIEW", {}, trade_date=f"202612{20 + w:02d}")
    (store.replay_campaigns_path("pet_hyper")).write_text(json.dumps({
        "schema_version": 1,
        "agent_id": "pet_hyper",
        "campaigns": {
            f"rep_{k}": {
                "replay_uid": f"rep_{k}", "name": f"副本{k}", "status": "FINISHED",
                "cohort_id": f"coh_{k}", "start_date": f"202611{10+k:02d}",
                "final_summary": {"return_pct": -6.0, "max_drawdown_pct": 14.0, "trade_count": 8},
            }
            for k in range(14)
        },
    }), encoding="utf-8")

    # 校验多宠隔离：两只宠物完全独立、零串扰
    p_s = client.get("/api/p/agent_arena/state?agent_id=pet_steady").json()["pet_profile"]
    p_h = client.get("/api/p/agent_arena/state?agent_id=pet_hyper").json()["pet_profile"]
    assert p_s["agent_id"] == "pet_steady" and p_h["agent_id"] == "pet_hyper"
    assert p_s["strength"]["radar"]["offense"] > p_h["strength"]["radar"]["offense"]
    assert p_s["strength"]["radar"]["defense"] > p_h["strength"]["radar"]["defense"]
    assert p_h["strength"]["radar"]["diligence"] >= 70.0
    assert "手痒劳模 · 越忙越亏" in p_h["strength"]["tags"]
    assert "手痒劳模 · 越忙越亏" not in p_s["strength"]["tags"]
    assert p_h["xp_level"]["level"] > p_s["xp_level"]["level"]

    # XP 只增不减：追加 150 条 TOOL_SCAN 后，早期复盘经验不得被截断，且 /state 与 /performance 雷达完全一致
    xp_before = p_s["xp_level"]["xp"]
    store.append_event(steady, "ORDER_SUBMIT", {
        "ts_code": "000001.SZ", "side": "BUY", "price": 10.0, "stop_loss_1r": 9.5, "horizon": "3d",
        "rejected_candidates": [{"ts_code": "600519.SH", "reason": "偏弱"}],
        "evidence_audit": {"hallucinated": False},
    }, trade_date="20261210")
    for i in range(150):
        store.append_event(steady, "TOOL_SCAN", {"tool": "get_market_overview", "seq": i}, trade_date="20261212")
    p_s_after = client.get("/api/p/agent_arena/state?agent_id=pet_steady").json()["pet_profile"]
    perf_s_after = client.get("/api/p/agent_arena/seats/pet_steady/performance").json()["pet_profile"]
    assert p_s_after["xp_level"]["xp"] >= xp_before
    assert p_s_after["strength"]["radar"] == perf_s_after["strength"]["radar"]
    assert p_s_after["xp_level"]["xp"] == perf_s_after["xp_level"]["xp"]

    # 删除他宠后，留存宠物的 XP 与等级绝不掉级
    xp_hyper_before = p_h["xp_level"]["xp"]
    lv_hyper_before = p_h["xp_level"]["level"]
    r_del = client.post("/api/p/agent_arena/seats/pet_steady/delete", json={"archive_ledger": True})
    assert r_del.status_code == 200
    p_h_after = client.get("/api/p/agent_arena/state?agent_id=pet_hyper").json()["pet_profile"]
    assert p_h_after["xp_level"]["xp"] == xp_hyper_before
    assert p_h_after["xp_level"]["level"] == lv_hyper_before


def test_adapter_read_only_and_backend_line_budget() -> None:
    adapter_src = (PLUGIN_DIR / "pet_strength_adapter.py").read_text(encoding="utf-8")
    backend_src = (PLUGIN_DIR / "backend.py").read_text(encoding="utf-8")
    assert len(adapter_src.splitlines()) <= 600
    assert len(backend_src.splitlines()) <= 600
    assert not re.search(r"^\s*(?:from|import)\s+tools\b", adapter_src, re.M)
    for tok in (".write_text(", ".write_bytes(", "json.dump(", "os.remove(", "sqlite3.connect"):
        assert tok not in adapter_src
