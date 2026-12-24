# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_agent_arena_api.py · 单宠观战面板插件隔离单测。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register
from app.plugins.agent_arena.store import ArenaPluginStore, today8
from tools.agent_arena.auth import verify_token_hash as s1a_verify_token_hash


class _FakeQuotes:
    def __init__(self, prices: dict[str, float] | None = None) -> None:
        self._prices = prices or {}

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        px = self._prices.get(ts_code)
        return {"last": px} if px is not None else {}


class _FakeCtx:
    def __init__(self, data_dir: Path, db_path: Path, quotes: _FakeQuotes | None = None) -> None:
        self.id = "agent_arena"
        self.data_dir = data_dir
        self.config = {"mcp_port": 8819}
        self._db_path = db_path
        self.quotes = quotes or _FakeQuotes()

    def db_read(self, name: str) -> sqlite3.Connection:
        assert name == "track_pool.db"
        conn = sqlite3.connect(str(self._db_path))
        return conn

    def json_read(self, name: str) -> Any:
        assert name == "stock_names"
        return {"000001.SZ": "平安银行", "600519.SH": "贵州茅台", "300750.SZ": "宁德时代"}


def _seed_kline_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
    conn.executemany(
        "INSERT INTO kline (ts_code, trade_date, close) VALUES (?, ?, ?)",
        [
            ("000001.SZ", "20261216", 10.0),
            ("000001.SZ", "20261217", 11.0),
            ("600519.SH", "20261216", 100.0),
            ("600519.SH", "20261217", 98.0),
            ("300750.SZ", "20261216", 200.0),
            ("300750.SZ", "20261217", 210.0),
        ],
    )
    conn.commit()
    conn.close()


def _make_client(tmp_path: Path, *, quotes: _FakeQuotes | None = None, sim_dir: Path | None = None) -> tuple[TestClient, Path]:
    arena_dir = tmp_path / "agent_arena"
    db_path = tmp_path / "track_pool.db"
    _seed_kline_db(db_path)
    ctx = _FakeCtx(arena_dir, db_path, quotes=quotes)
    app = FastAPI()
    app.include_router(register(ctx, sim_base_dir=sim_dir or (tmp_path / "sim")), prefix="/api/p/agent_arena")
    return TestClient(app), arena_dir


def test_seat_lifecycle_token_parity_and_resume_prompt(tmp_path: Path) -> None:
    client, arena_dir = _make_client(tmp_path)

    r0 = client.get("/api/p/agent_arena/state")
    assert r0.status_code == 200 and r0.json()["seats"] == []

    r_create = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "cat_alpha",
        "name": "阿尔法猫",
        "style_profile": "short_term",
        "ap_daily_budget": 6,
    })
    assert r_create.status_code == 200
    body = r_create.json()
    raw_tok = body["token"]
    assert raw_tok.startswith("arena_tok_")
    assert raw_tok in body["invite_prompt"]
    assert "token_hash" not in body["seat"]

    # 磁盘零明文 Token，且与 S1-A auth.verify_token_hash 100% 互通
    reg_raw = (arena_dir / "registry.json").read_text(encoding="utf-8")
    assert raw_tok not in reg_raw
    reg_doc = json.loads(reg_raw)
    stored_hash = reg_doc["agents"]["cat_alpha"]["token_hash"]
    assert s1a_verify_token_hash(raw_tok, stored_hash) is True

    # 续命提示词绝不泄露明文 Token
    r_res = client.get("/api/p/agent_arena/seats/cat_alpha/resume_prompt")
    assert r_res.status_code == 200
    assert raw_tok not in r_res.json()["resume_prompt"]
    assert "arena_resume()" in r_res.json()["resume_prompt"]

    # 作废重发 Token
    r_rot = client.post("/api/p/agent_arena/seats/cat_alpha/token", json={"rotate": True})
    assert r_rot.status_code == 200 and r_rot.json()["rotated"] is True
    new_tok = r_rot.json()["token"]
    assert new_tok != raw_tok
    reg_doc2 = json.loads((arena_dir / "registry.json").read_text(encoding="utf-8"))
    assert s1a_verify_token_hash(new_tok, reg_doc2["agents"]["cat_alpha"]["token_hash"]) is True
    assert s1a_verify_token_hash(raw_tok, reg_doc2["agents"]["cat_alpha"]["token_hash"]) is False

    # 仅作废暂停
    r_rev = client.post("/api/p/agent_arena/seats/cat_alpha/token", json={"rotate": False})
    assert r_rev.status_code == 200 and r_rev.json()["seat"]["status"] == "PAUSED"


def test_state_funnel_pick_alpha_and_sim_graceful_degrade(tmp_path: Path) -> None:
    quotes = _FakeQuotes({"000001.SZ": 11.0, "600519.SH": 98.0})
    sim_dir = tmp_path / "sim"
    client, arena_dir = _make_client(tmp_path, quotes=quotes, sim_dir=sim_dir)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat1", "name": "狙击猫"})

    # sim 宇宙缺失时优雅降级返回 account=None
    st0 = client.get("/api/p/agent_arena/state?agent_id=cat1").json()
    assert st0["account"] is None

    # 写入模拟宇宙状态
    u_dir = sim_dir / "universes" / "arena_cat1"
    u_dir.mkdir(parents=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": "arena_cat1",
        "name": "Arena·狙击猫",
        "initial_cash": 100000.0,
        "cash": 89000.0,
        "realized_pnl": 0.0,
        "positions": {
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 1000, "available_qty": 0, "avg_cost": 10.0, "last_price": 11.0, "stop_loss_1r": 9.4}
        },
        "cond_orders": [{"cond_id": "c1", "ts_code": "000001.SZ", "type": "stop_loss", "side": "SELL", "trigger_price": 9.4, "status": "ACTIVE"}],
    }), encoding="utf-8")

    # 写入 4 幕事件与哨兵收件箱
    store = ArenaPluginStore(base_dir=arena_dir)
    seat = store.get_seat("cat1")
    assert seat is not None
    store._append_jsonl_locked(store.wake_inbox_path("cat1"), {
        "id": "wk_1001", "ts": "2026-12-17 09:35:00", "read": False,
        "rule_id": "r1", "rule_type": "price_above", "ts_code": "000001.SZ",
        "summary": "000001.SZ 突破 10.0", "wake_prompt": "[唤醒包] 000001.SZ 突破",
    })
    store.append_event(seat, "TOOL_SCAN", {"tool": "get_stock_brief", "ts_code": "000001.SZ", "fresh": True})
    store.append_event(seat, "CANDIDATE_REJECT", {"chosen_ts_code": "000001.SZ", "ts_code": "600519.SH", "reason": "趋势偏弱量能不足"})
    store._append_jsonl_locked(store.events_path("cat1"), {
        "ts": "2026-12-17 09:40:00", "trade_date": "20261216", "sim_time": "09:40:00",
        "agent_id": "cat1", "sim_uid": "arena_cat1", "mode": "live_paper", "session_epoch": 1,
        "event_type": "ORDER_SUBMIT",
        "payload": {
            "ts_code": "000001.SZ", "side": "BUY", "price": 10.0, "stop_loss_1r": 9.4, "horizon": "3d",
            "thesis": "主线共振放量突破", "status": "FILLED",
            "rejected_candidates": [{"ts_code": "600519.SH", "reason": "趋势偏弱量能不足"}],
            "evidence_audit": {"hallucinated": False},
        },
    })

    st = client.get("/api/p/agent_arena/state?agent_id=cat1").json()
    assert st["account"]["equity"] == 100000.0
    assert st["account"]["positions"][0]["t1_locked_qty"] == 1000
    assert st["unread_wake_count"] == 1
    assert len(st["funnel"]["stage2_scans"]) == 1
    assert len(st["funnel"]["stage3_rejects"]) == 1
    assert len(st["funnel"]["stage4_verdict"]) == 1

    # 标记唤醒包已读
    r_ack = client.post("/api/p/agent_arena/seats/cat1/wake_inbox/wk_1001/ack")
    assert r_ack.status_code == 200 and r_ack.json()["acked"] is True
    assert client.get("/api/p/agent_arena/state?agent_id=cat1").json()["unread_wake_count"] == 0

    # Pick Alpha 精确验证：000001.SZ 10->11 (+10%) vs 600519.SH 100->98 (-2%) => alpha = +12.0%
    hw = client.get("/api/p/agent_arena/seats/cat1/homework").json()
    assert hw["ok"] is True and len(hw["items"]) == 1
    item = hw["items"][0]
    assert item["chosen_ret_pct"] == 10.0
    assert item["rejected"][0]["ret_pct"] == -2.0
    assert item["rejected"][0]["pick_alpha_pct"] == 12.0
    assert hw["summary"]["avg_pick_alpha_pct"] == 12.0


def test_coach_actions_and_daily_lifeline_limit(tmp_path: Path) -> None:
    client, _ = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat2", "name": "复盘猫"})

    r_gem = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "gem", "text": "弱转强首阴低吸果断", "ts_code": "000001.SZ", "count": 5})
    assert r_gem.status_code == 200
    assert "弱转强首阴低吸果断" in r_gem.json()["soul_capsule"]["top_gems"]
    assert r_gem.json()["soul_capsule"]["fish_count"] == 5

    # 连点同一条未读小鱼干自动合并计数，不刷屏新增重复行
    r_gem2 = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "gem", "text": "弱转强首阴低吸果断", "ts_code": "000001.SZ", "count": 3})
    assert r_gem2.status_code == 200
    assert r_gem2.json()["item"]["count"] == 8
    hw_cat2 = client.get("/api/p/agent_arena/seats/cat2/homework").json()
    assert hw_cat2["fish_count"] == 8
    assert len(hw_cat2["coaching"]) == 1

    r_mis = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "mistake", "text": "高位放量滞涨不要追高", "count": 2})
    assert r_mis.status_code == 200
    assert "高位放量滞涨不要追高" in r_mis.json()["soul_capsule"]["top_mistakes"]
    assert r_mis.json()["soul_capsule"]["woodfish_count"] == 2

    # 交替点击小鱼干与敲木鱼仍分别合并至各自未读记录，不产生冗余行
    r_gem3 = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "gem", "text": "弱转强首阴低吸果断", "ts_code": "000001.SZ", "count": 2})
    assert r_gem3.status_code == 200 and r_gem3.json()["item"]["count"] == 10
    r_mis2 = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "mistake", "text": "高位放量滞涨不要追高", "count": 3})
    assert r_mis2.status_code == 200 and r_mis2.json()["item"]["count"] == 5
    hw_alt = client.get("/api/p/agent_arena/seats/cat2/homework").json()
    assert hw_alt["fish_count"] == 10 and hw_alt["woodfish_count"] == 5
    assert len(hw_alt["coaching"]) == 2

    r_note = client.post("/api/p/agent_arena/seats/cat2/coach", json={"action": "note", "text": "明天重点盯主线前排换手"})
    assert r_note.status_code == 200

    # 师父锦囊：当日第 1 次成功，第 2 次 400 拒绝
    r_lf1 = client.post("/api/p/agent_arena/seats/cat2/lifeline", json={"lifeline_type": "block_hint", "message": "尾盘分歧大，先别满仓追高", "ts_code": "000001.SZ"})
    assert r_lf1.status_code == 200 and r_lf1.json()["lifeline"]["used_today"] is True
    assert r_lf1.json()["lifeline"]["remaining"] == 0

    r_lf2 = client.post("/api/p/agent_arena/seats/cat2/lifeline", json={"lifeline_type": "clue_drop", "message": "再塞一条线索"})
    assert r_lf2.status_code == 400
    assert today8() in str(r_lf1.json()["event"]["trade_date"])


def test_dojo_events_isolated_from_live_homework_and_funnel(tmp_path: Path) -> None:
    client, arena_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat3", "name": "隔离测试猫"})
    store = ArenaPluginStore(base_dir=arena_dir)
    ev_path = store.events_path("cat3")
    # 写入道场 dojo_run 试买/扫描/观望事件（无 ts_code），应与实盘作业本与 4 幕漏斗彻底隔离
    for row in (
        {"ts": "2026-12-17 12:39:22", "trade_date": "20261217", "sim_time": "12:39:22", "agent_id": "cat3", "sim_uid": "dojo_1", "mode": "dojo_run", "session_epoch": 1, "event_type": "TOOL_SCAN", "payload": {"tool": "dojo_start_blind", "ts_code": "000001.SZ"}},
        {"ts": "2026-12-17 12:40:28", "trade_date": "20261217", "sim_time": "12:40:28", "agent_id": "cat3", "sim_uid": "dojo_1", "mode": "dojo_run", "session_epoch": 1, "event_type": "ORDER_SUBMIT", "payload": {"dojo_uid": "dojo_1", "side": "BUY", "candidate_id": "cand_2", "thesis": "道场试买缩量回踩", "status": "ALLOCATED", "rejected_candidates": []}},
        {"ts": "2026-12-17 12:40:28", "trade_date": "20261217", "sim_time": "12:40:28", "agent_id": "cat3", "sim_uid": "dojo_1", "mode": "dojo_run", "session_epoch": 1, "event_type": "ORDER_FILL", "payload": {"dojo_uid": "dojo_1", "status": "ALLOCATED", "allocations": {"cand_2": 0.5}}},
        {"ts": "2026-12-17 12:40:30", "trade_date": "20261217", "sim_time": "12:40:30", "agent_id": "cat3", "sim_uid": "dojo_1", "mode": "dojo_run", "session_epoch": 1, "event_type": "ORDER_PASS", "payload": {"dojo_uid": "dojo_1", "reason": "道场空仓观望"}},
        {"ts": "2026-12-17 12:41:13", "trade_date": "20261217", "sim_time": "12:41:13", "agent_id": "cat3", "sim_uid": "arena_cat3", "mode": "live_paper", "session_epoch": 2, "event_type": "ORDER_PASS", "payload": {"ts_code": "", "reason": "实盘测试空仓观望", "rejected_candidates": []}},
    ):
        store._append_jsonl_locked(ev_path, row)

    hw = client.get("/api/p/agent_arena/seats/cat3/homework").json()
    assert hw["ok"] is True
    assert len(hw["items"]) == 1
    assert hw["items"][0]["action"] == "PASS"
    assert hw["items"][0]["thesis"] == "实盘测试空仓观望"

    st = client.get("/api/p/agent_arena/state?agent_id=cat3").json()
    assert st["ok"] is True
    assert st["funnel"]["stage2_scans"] == []
    assert len(st["funnel"]["stage4_verdict"]) == 1
    assert st["funnel"]["stage4_verdict"][0]["event_type"] == "ORDER_PASS"


def test_replay_campaign_panel_view_history_prompt_archive_and_isolation(tmp_path: Path) -> None:
    sim_dir = tmp_path / "sim"
    client, arena_dir = _make_client(tmp_path, sim_dir=sim_dir)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat4", "name": "战役猫"})

    # 写入一个进行中全景战役与一个历史已结束战役到 sim 与 agent_arena
    act_uid, fin_uid = "tm_act_1", "tm_fin_1"
    for uid, td, eq, ret, bps in (
        (act_uid, "20261201", 102500.0, 2.5, [{"time": "10:15", "kind": "limit_up", "ts_code": "000001.SZ", "name": "平安银行", "detail": "平安银行触及涨停"}]),
        (fin_uid, "20261125", 104800.0, 4.8, []),
    ):
        udir = sim_dir / "universes" / uid
        udir.mkdir(parents=True)
        (udir / "state.json").write_text(json.dumps({
            "uid": uid, "name": f"战役-{uid}", "mode": "tm_campaign", "initial_cash": 100000.0,
            "cash": eq, "trade_date": td, "sim_time": "10:15:00", "positions": {},
            "equity_curve": [{"date": td, "equity": 100000.0}, {"date": td, "equity": eq}],
            "meta": {"blind_mode": uid == act_uid, "replay": {"start_date": td, "day_index": 2, "campaign_days": 5, "day_start_equity": 100000.0, "breakpoints": bps, "day_history": [{"day_index": 1, "trade_date": "20261130", "end_equity": 101000.0, "revealed": True}]}},
        }, ensure_ascii=False), encoding="utf-8")

    # 绑定活跃战役与历史战役记录
    reg_p = arena_dir / "registry.json"
    reg = json.loads(reg_p.read_text(encoding="utf-8"))
    reg["agents"]["cat4"]["active_replay_uid"] = act_uid
    reg["agents"]["cat4"]["replay_uids"] = [fin_uid, act_uid]
    reg["agents"]["cat4"]["dojo_uids"] = ["dojo_hist_1"]
    reg_p.write_text(json.dumps(reg, ensure_ascii=False, indent=2), encoding="utf-8")

    camp_p = arena_dir / "agents" / "cat4" / "replay_campaigns.json"
    camp_p.write_text(json.dumps({
        "schema_version": 1, "agent_id": "cat4",
        "campaigns": {
            act_uid: {"replay_uid": act_uid, "name": "满血五日盲测", "blind_mode": True, "status": "ACTIVE", "start_date": "20261201", "campaign_days": 5, "day_index": 2},
            fin_uid: {"replay_uid": fin_uid, "name": "历史复盘战", "blind_mode": False, "status": "FINISHED", "start_date": "20261120", "campaign_days": 5, "ended_at": "2026-12-16 15:00:00", "final_summary": {"final_equity": 104800.0, "return_pct": 4.8, "max_drawdown_pct": 1.1, "trade_count": 3, "pass_count": 2, "violation_count": 0, "days_completed": 5, "end_date": "20261125"}},
        },
    }, ensure_ascii=False), encoding="utf-8")

    # 写入 replay_campaign 事件（严禁串味实盘作业本与 4 幕漏斗）
    store = ArenaPluginStore(base_dir=arena_dir)
    store._append_jsonl_locked(store.events_path("cat4"), {
        "ts": "2026-12-17 14:10:00", "trade_date": "20261201", "sim_time": "10:15:00",
        "agent_id": "cat4", "sim_uid": act_uid, "mode": "replay_campaign", "session_epoch": 1,
        "event_type": "ORDER_SUBMIT",
        "payload": {"ts_code": "000001.SZ", "side": "BUY", "thesis": "战役内放量突破买入", "stop_loss_1r": 9.5, "rejected_candidates": [{"ts_code": "600519.SH", "reason": "弹性不足"}]},
    })

    # 实盘作业本与漏斗完全隔离 replay_campaign
    hw = client.get("/api/p/agent_arena/seats/cat4/homework").json()
    assert hw["items"] == []
    st = client.get("/api/p/agent_arena/state?agent_id=cat4").json()
    assert st["funnel"]["stage4_verdict"] == []
    assert st["active_replay"]["replay_uid"] == act_uid
    assert st["active_replay"]["blind_mode"] is True

    # /campaigns 返回实时战况 + 历史战报 + 道场归档
    cp = client.get("/api/p/agent_arena/seats/cat4/campaigns").json()
    assert cp["ok"] is True
    assert cp["active"]["replay_uid"] == act_uid
    assert cp["active"]["breakpoints"][0]["kind_label"] == "触及涨停"
    assert len(cp["active"]["timeline"]) == 1
    assert cp["history"][0]["replay_uid"] == fin_uid and cp["history"][0]["return_pct"] == 4.8
    assert len(cp["dojo_history"]) == 1

    # /campaign_prompt 生成自然中文开考提示词并投递收件箱（不含明文 Token）
    pr = client.post("/api/p/agent_arena/seats/cat4/campaign_prompt", json={
        "preset_id": "ff_recent_5d", "start_date": "20261201", "campaign_days": 5,
        "initial_cash": 100000, "blind_mode": True, "title": "满血近端五日战役", "notify_inbox": True,
    })
    assert pr.status_code == 200
    assert pr.json()["notified_inbox"] is True
    assert "replay_start" in pr.json()["exam_prompt"]
    assert "arena_tok_" not in pr.json()["exam_prompt"]

    # /campaigns/{uid}/archive 安全归档并清空 active_replay_uid
    ar = client.post(f"/api/p/agent_arena/seats/cat4/campaigns/{act_uid}/archive")
    assert ar.status_code == 200 and ar.json()["status"] == "ARCHIVED"
    cp2 = client.get("/api/p/agent_arena/seats/cat4/campaigns").json()
    assert cp2["active"] is None
    assert len(cp2["history"]) == 2


class _IntradayQuotes(_FakeQuotes):
    def __init__(self, last_map: dict[str, float], bars_by_key: dict[tuple[str, str], list[dict[str, Any]]], pre_map: dict[str, float] | None = None) -> None:
        super().__init__(last_map)
        self._bars = bars_by_key
        self._pre = pre_map or {}

    def normalize(self, code: str) -> str:
        body, _, sfx = str(code).upper().partition(".")
        return f"{sfx.lower()}{body}"

    def order_quote(self, code: str) -> dict[str, Any]:
        px = self._prices.get(code)
        pre = self._pre.get(code)
        out: dict[str, Any] = {"last": px} if px is not None else {}
        if pre is not None:
            out["pre_close"] = pre
        return out

    def minute_bars_history(self, glb: str, date8: str) -> list[dict[str, Any]]:
        return self._bars.get((glb, date8), [])


def test_pick_alpha_intraday_pricing_unfilled_and_sell(tmp_path: Path) -> None:
    bars = {
        ("sh600256", "20261223"): [
            {"t": "20261223 09:30", "c": 8.10, "pc": 8.00},
            {"t": "20261223 12:30", "c": 8.20, "pc": 8.00},
            {"t": "20261223 15:00", "c": 8.40, "pc": 8.00},
        ],
    }
    quotes = _IntradayQuotes({"600256.SH": 8.30, "600519.SH": 99.0}, bars, pre_map={"600256.SH": 8.00})
    client, arena_dir = _make_client(tmp_path, quotes=quotes)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat_id", "name": "分时猫"})
    store = ArenaPluginStore(base_dir=arena_dir)
    evp = store.events_path("cat_id")

    for row in (
        # 盘中 12:31 ORDER_PASS 淘汰股应按 12:30 分时价 8.20（而非日收 8.40）算后续涨跌
        {"ts": "2026-12-23 12:31:00", "trade_date": "20261223", "sim_time": "12:31:00", "agent_id": "cat_id", "sim_uid": "arena_cat_id", "mode": "live_paper", "session_epoch": 1, "event_type": "ORDER_PASS",
         "payload": {"ts_code": "600256.SH", "reason": "12:30午间：盘中数据。未到买点，继续观望", "thought": "等回踩8.20再看", "rejected_candidates": [{"ts_code": "600256.SH", "reason": "未到买点"}]}},
        # 盘前 09:00 ORDER_PASS 应使用 prev_close=8.00
        {"ts": "2026-12-23 09:00:30", "trade_date": "20261223", "sim_time": "09:00:30", "agent_id": "cat_id", "sim_uid": "arena_cat_id", "mode": "live_paper", "session_epoch": 1, "event_type": "ORDER_PASS",
         "payload": {"ts_code": "600256.SH", "reason": "盘前只观察", "rejected_candidates": []}},
        # NEEDS_CONFIRM 极低测试限价 7.27 绝不能当作基准价，改用决策时点市价 8.20
        {"ts": "2026-12-23 12:35:00", "trade_date": "20261223", "sim_time": "12:35:00", "agent_id": "cat_id", "sim_uid": "arena_cat_id", "mode": "live_paper", "session_epoch": 1, "event_type": "ORDER_SUBMIT",
         "payload": {"ts_code": "600256.SH", "side": "BUY", "price": 7.27, "status": "NEEDS_CONFIRM", "thesis": "测试单", "rejected_candidates": []}},
        # SELL 也应纳入作业本并按成交价计算卖出后涨跌
        {"ts": "2026-12-23 14:50:00", "trade_date": "20261223", "sim_time": "14:50:00", "agent_id": "cat_id", "sim_uid": "arena_cat_id", "mode": "live_paper", "session_epoch": 1, "event_type": "ORDER_SUBMIT",
         "payload": {"ts_code": "600256.SH", "side": "SELL", "price": 8.40, "status": "FILLED", "thesis": "止盈离场", "rejected_candidates": []}},
        {"ts": "2026-12-23 14:50:01", "trade_date": "20261223", "sim_time": "14:50:01", "agent_id": "cat_id", "sim_uid": "arena_cat_id", "mode": "live_paper", "session_epoch": 1, "event_type": "ORDER_FILL",
         "payload": {"ts_code": "600256.SH", "side": "SELL", "execution": {"price": 8.40}}},
    ):
        store._append_jsonl_locked(evp, row)

    hw = client.get("/api/p/agent_arena/seats/cat_id/homework").json()
    by_ts = {it["ts"]: it for it in hw["items"]}

    pass_mid = by_ts["2026-12-23 12:31:00"]
    assert pass_mid["thought"] == "等回踩8.20再看"
    assert pass_mid["chosen_entry_price"] == 8.20
    assert pass_mid["base_price_source"] == "intraday"
    assert pass_mid["watch_ret_pct"] == round((8.30 / 8.20 - 1.0) * 100.0, 2)
    assert pass_mid["rejected"][0]["base_price"] == 8.20
    assert pass_mid["rejected"][0]["base_price_source"] == "intraday"

    pass_pre = by_ts["2026-12-23 09:00:30"]
    assert pass_pre["chosen_entry_price"] == 8.00
    assert pass_pre["base_price_source"] == "pre_close"
    assert pass_pre["watch_ret_pct"] == round((8.30 / 8.00 - 1.0) * 100.0, 2)

    unfilled = by_ts["2026-12-23 12:35:00"]
    assert unfilled["order_status"] == "NEEDS_CONFIRM"
    assert unfilled["chosen_entry_price"] == 8.20
    assert unfilled["base_price_source"] == "intraday"

    sold = by_ts["2026-12-23 14:50:00"]
    assert sold["action"] == "SELL"
    assert sold["chosen_entry_price"] == 8.40
    assert sold["base_price_source"] == "fill"
    assert sold["chosen_ret_pct"] == round((8.30 / 8.40 - 1.0) * 100.0, 2)


def test_state_wake_rules_enriched_with_live_quotes(tmp_path: Path) -> None:
    quotes = _IntradayQuotes({"600256.SH": 8.32}, {}, pre_map={"600256.SH": 8.00})
    client, arena_dir = _make_client(tmp_path, quotes=quotes)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat_wr", "name": "哨兵猫"})
    store = ArenaPluginStore(base_dir=arena_dir)
    store.wake_rules_path("cat_wr").write_text(json.dumps({"rules": [{"rule_id": "w1", "type": "price_below", "ts_code": "600256.SH", "threshold": 8.20, "enabled": True}]}), encoding="utf-8")

    st = client.get("/api/p/agent_arena/state?agent_id=cat_wr").json()
    assert len(st["wake_rules"]) == 1
    wr = st["wake_rules"][0]
    assert wr["live_price"] == 8.32
    assert wr["live_pct_chg"] == 4.0
