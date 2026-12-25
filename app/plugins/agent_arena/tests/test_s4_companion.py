# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_s4_companion.py · S4-Companion 面板侧 6 态优先级派生、1R 防线预警与原会话陪看入队单测。"""
from __future__ import annotations

import datetime as _dt
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena import companion as _comp
from app.plugins.agent_arena import store as _store
from app.plugins.agent_arena.backend import register


class _StubCtx:
    def __init__(self, data_dir: Path, db_path: Path) -> None:
        self.id = "agent_arena"
        self.data_dir = data_dir
        self.config = {"mcp_port": 8819}
        self._db_path = db_path
        self.quotes = None

    def db_read(self, name: str) -> sqlite3.Connection:
        return sqlite3.connect(str(self._db_path))

    def json_read(self, name: str) -> Any:
        return {
            "600030.SH": "中信证券",
            "300308.SZ": "中际旭创",
            "600519.SH": "贵州茅台",
        }


def _setup_env(tmp_path: Path) -> tuple[TestClient, _StubCtx, _store.ArenaPluginStore, Path, Path]:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
    conn.commit()
    conn.close()
    ctx = _StubCtx(arena_dir, db_path)
    st = _store.ArenaPluginStore(ctx=ctx, mcp_port=8819)
    app = FastAPI()
    app.include_router(register(ctx, sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    return TestClient(app), ctx, st, arena_dir, sim_dir


def _patch_registry_seat(arena_dir: Path, agent_id: str, patch: dict[str, Any]) -> None:
    reg_p = arena_dir / "registry.json"
    doc = json.loads(reg_p.read_text(encoding="utf-8"))
    doc["agents"][agent_id].update(patch)
    reg_p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def test_companion_6_states_priority_and_1r_guard(tmp_path: Path) -> None:
    client, ctx, st, arena_dir, sim_dir = _setup_env(tmp_path)

    # 0. 无席位 -> has_seats=False
    r0 = client.get("/api/p/agent_arena/companion/state").json()
    assert r0["ok"] is True and r0["has_seats"] is False and r0["companion"] is None

    # 创建席位 cat_s4 并设为 ONLINE + 已绑定会话
    r_create = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "cat_s4",
        "name": "小乔伴飞猫",
        "style_profile": "short_term",
        "theme_color": "amber",
    })
    assert r_create.status_code == 200
    sim_uid = r_create.json()["seat"]["sim_uid"]
    trade_dt = _dt.datetime(2026, 12, 18, 10, 15, 0, tzinfo=_store.TZ_SH)  # 周五盘中 10:15

    _patch_registry_seat(arena_dir, "cat_s4", {
        "status": "ONLINE",
        "ap_date": "20261218",
        "ap_used_today": 2,
        "ap_daily_budget": 8,
        "wake_transport": "bound_session",
        "bound_session": {
            "host": "hana",
            "host_label": "HANA",
            "agent_id": "xiaoqiao",
            "agent_name": "小乔",
            "session_id": "sess_xq_001",
            "state": "BOUND",
        },
    })

    # 6. SLEEPING：无生效 wake_rules 时安静陪伴，且在休市 / PAUSED / AP=0 时均为 SLEEPING
    s_sleep = _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_sleep["companion"]["pose_state"] == "SLEEPING"

    # 5. SNIPER_WATCH：ONLINE + 盘中 + 有生效 wake_rules
    rules_p = arena_dir / "agents" / "cat_s4" / "wake_rules.json"
    rules_p.parent.mkdir(parents=True, exist_ok=True)
    rules_p.write_text(json.dumps({
        "schema_version": 1,
        "rules": [
            {"rule_id": "r_600030", "type": "price_above", "ts_code": "600030.SH", "threshold": 26.8, "enabled": True},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    s_sniper = _comp.build_companion_state(ctx, st, agent_id="cat_s4", current_code="600030", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_sniper["companion"]["pose_state"] == "SNIPER_WATCH"
    assert s_sniper["companion"]["sniper_summary"]["active_count"] == 1
    assert s_sniper["companion"]["sniper_summary"]["watch_stocks"][0]["name"] == "中信证券"
    assert s_sniper["companion"]["current_stock"]["ts_code"] == "600030.SH"
    assert s_sniper["companion"]["current_stock"]["in_sniper"] is True

    # 休市时间（21:30）或 AP 耗尽 -> 回落 SLEEPING
    night_dt = _dt.datetime(2026, 12, 18, 21, 30, 0, tzinfo=_store.TZ_SH)
    assert _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=night_dt)["companion"]["pose_state"] == "SLEEPING"

    # 4. POSITION_GUARD：持仓距 1R <= 1.5% -> near_1r 小头盔预警；总收益 >= +2.0% -> profit_proud
    univ_dir = sim_dir / "universes" / sim_uid
    univ_dir.mkdir(parents=True, exist_ok=True)
    (univ_dir / "state.json").write_text(json.dumps({
        "uid": sim_uid,
        "initial_cash": 100000.0,
        "cash": 75500.0,
        "positions": {
            "600030.SH": {
                "ts_code": "600030.SH",
                "name": "中信证券",
                "qty": 1000,
                "available_qty": 1000,
                "avg_cost": 25.0,
                "last_price": 24.5,
                "stop_loss_1r": 24.2,  # (24.5 - 24.2) / 24.5 = 1.22% <= 1.5%
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    s_guard = _comp.build_companion_state(ctx, st, agent_id="cat_s4", current_code="600030.SH", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_guard["companion"]["pose_state"] == "POSITION_GUARD"
    assert s_guard["companion"]["pose_submode"] == "near_1r"
    assert s_guard["companion"]["guard_summary"]["near_1r"][0]["dist_1r_pct"] == pytest.approx(1.22, abs=0.02)
    assert s_guard["companion"]["current_stock"]["in_positions"] is True

    # 浮盈 >= +2.0% 且远离 1R -> profit_proud
    (univ_dir / "state.json").write_text(json.dumps({
        "uid": sim_uid,
        "initial_cash": 100000.0,
        "cash": 75000.0,
        "positions": {
            "600030.SH": {
                "ts_code": "600030.SH",
                "name": "中信证券",
                "qty": 1000,
                "available_qty": 1000,
                "avg_cost": 25.0,
                "last_price": 28.2,  # equity = 103,200 (+3.2%)
                "stop_loss_1r": 24.2,
            },
        },
    }, ensure_ascii=False), encoding="utf-8")
    s_proud = _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_proud["companion"]["pose_state"] == "POSITION_GUARD"
    assert s_proud["companion"]["pose_submode"] == "profit_proud"

    # 3. ALERT_ACTION（优先级高于 POSITION_GUARD）：近期发生 ORDER_SUBMIT / WAKE_HIT / ORDER_PASS
    ev_p = arena_dir / "agents" / "cat_s4" / "events.jsonl"
    ev_p.write_text(json.dumps({
        "ts": "2026-12-18 10:14:30",
        "trade_date": "20261218",
        "sim_time": "10:14:30",
        "agent_id": "cat_s4",
        "sim_uid": sim_uid,
        "mode": "live_paper",
        "session_epoch": 1,
        "event_type": "ORDER_SUBMIT",
        "payload": {"ts_code": "300308.SZ", "side": "BUY", "price": 128.5, "thesis": "光模块主线放量突破分时均线"},
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    s_alert = _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_alert["companion"]["pose_state"] == "ALERT_ACTION"
    assert s_alert["companion"]["latest_bubble"]["stock_name"] == "中际旭创"
    assert s_alert["companion"]["event_seq"] == 1

    # 2. THINKING（优先级高于 ALERT_ACTION）：wake_heartbeat.json 标记 is_streaming=True
    (arena_dir / "wake_heartbeat.json").write_text(json.dumps({
        "trade_date": "20261218",
        "status": "RUNNING",
        "trading_window": True,
        "last_heartbeat_at": "2026-12-18 10:14:55",
        "per_agent": {
            "cat_s4": {"is_streaming": True, "streaming_updated_at": "2026-12-18 10:14:58"},
        },
    }, ensure_ascii=False), encoding="utf-8")
    s_think = _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_think["companion"]["pose_state"] == "THINKING"
    assert s_think["companion"]["is_streaming"] is True

    # 1. SESSION_LOST（最高优先级）：bound_session.state == "LOST"
    _patch_registry_seat(arena_dir, "cat_s4", {
        "bound_session": {"host": "hana", "agent_id": "xiaoqiao", "session_id": "sess_xq_001", "state": "LOST"},
    })
    s_lost = _comp.build_companion_state(ctx, st, agent_id="cat_s4", sim_base_dir=sim_dir, now_dt=trade_dt)
    assert s_lost["companion"]["pose_state"] == "SESSION_LOST"


def test_companion_ask_api_queue_and_validation_guards(tmp_path: Path) -> None:
    client, ctx, st, arena_dir, _ = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat_ask", "name": "陪看猫"})

    # 未报到 / 未绑定会话 -> 400
    r_pending = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": "600030.SH"})
    assert r_pending.status_code == 400

    # 激活并绑定专属看盘会话
    _patch_registry_seat(arena_dir, "cat_ask", {
        "status": "ONLINE",
        "session_epoch": 1,
        "ap_date": _store.today8(),
        "ap_used_today": 3,
        "ap_daily_budget": 8,
        "bound_session": {"host": "hana", "host_label": "HANA", "agent_id": "xiaoqiao", "agent_name": "小乔", "session_id": "sess_live_9", "state": "BOUND"},
    })

    # 一键「陪我看这只票」（6位代码自动补后缀 + stock_names 解析 + 免扣 AP）
    r_ok = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={
        "ts_code": "600030",
        "prompt_kind": "watch_together",
    })
    assert r_ok.status_code == 200
    req = r_ok.json()["request"]
    assert req["ts_code"] == "600030.SH"
    assert req["stock_name"] == "中信证券"
    assert req["status"] == "QUEUED"
    assert req["ap_exempt"] is True

    # 校验 companion_queue.jsonl 与 events.jsonl 落盘且 AP 未被扣减
    q_rows = [json.loads(line) for line in (arena_dir / "companion_queue.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(q_rows) == 1 and q_rows[0]["req_id"] == req["req_id"]
    evs = st.read_events("cat_ask")
    assert evs[-1]["event_type"] == "COMPANION_ASK"
    assert st.get_seat("cat_ask")["ap"]["used_today"] == 3

    # 刚发出陪看请求后，GET /companion/state 自动进入 THINKING (ask_pending)
    s_after = client.get("/api/p/agent_arena/companion/state?agent_id=cat_ask&code=600030.SH").json()
    assert s_after["companion"]["pose_state"] == "THINKING"
    assert s_after["companion"]["last_ask"]["req_id"] == req["req_id"]

    # PAUSED 席位拒绝陪看请求
    client.post("/api/p/agent_arena/seats/cat_ask/pause", json={"paused": True})
    r_paused = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": "600030.SH"})
    assert r_paused.status_code == 400
    client.post("/api/p/agent_arena/seats/cat_ask/pause", json={"paused": False})

    # 防幻觉门控 1：空 ts_code 严禁调用 watch_together / eval_1r；板块码/乱填字符同样 400 拦截
    for bad_kind in ("watch_together", "eval_1r"):
        r_empty = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": "", "prompt_kind": bad_kind})
        assert r_empty.status_code == 400
    for bad_code in ("881155.TI", "BK0475", "光通信"):
        r_sector_code = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": bad_code, "prompt_kind": "watch_together"})
        assert r_sector_code.status_code == 400

    # 防幻觉门控 2：market_overview 支持空 ts_code 聊大盘与持仓，绝不套个股分时/买点话术
    r_mkt = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": "", "prompt_kind": "market_overview"})
    assert r_mkt.status_code == 200
    mkt_req = r_mkt.json()["request"]
    assert mkt_req["ts_code"] == ""
    assert "整体仓位上限" in mkt_req["message"] and "切勿凭空编造具体个股" in mkt_req["message"]

    # 防泄题门控 3：席位存在活跃模拟战役（active_replay_uid）时，服务端硬拦截实盘 companion/ask 防跨标签页串台
    _patch_registry_seat(arena_dir, "cat_ask", {"active_replay_uid": "rep_blind_01"})
    st_active = client.get("/api/p/agent_arena/companion/state?agent_id=cat_ask").json()
    assert st_active["companion"]["active_replay"]["replay_uid"] == "rep_blind_01"
    r_fence = client.post("/api/p/agent_arena/seats/cat_ask/companion/ask", json={"ts_code": "600519.SH", "prompt_kind": "watch_together"})
    assert r_fence.status_code == 400 and "模拟战役" in r_fence.json()["detail"]


def test_invitation_chibi_skin_contract_and_persistence(tmp_path: Path) -> None:
    client, ctx, st, arena_dir, _ = _setup_env(tmp_path)
    r_create = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "gem_pet",
        "name": "小乔出击",
        "chibi_skin": "gemini",
        "theme_color": "violet",
    })
    assert r_create.status_code == 200
    body = r_create.json()
    assert body["seat"]["chibi_skin"] == "gemini"
    assert body["seat"]["chibi_skin_label"] == "Gemini娘"
    assert "--chibi-skin gemini" in body["invite_prompt"]
    assert "已缔结桌宠伴侣形象" in body["invite_prompt"]

    comp = client.get("/api/p/agent_arena/companion/state?agent_id=gem_pet").json()
    assert comp["seat"]["chibi_skin"] == "gemini"
    assert comp["seats"][0]["chibi_skin"] == "gemini"

    r_bad = client.post("/api/p/agent_arena/seats/gem_pet/profile", json={"chibi_skin": "invalid_skin"})
    assert r_bad.status_code == 400

    # 伙伴形象防撞车：已被 gem_pet 选用的 gemini 不可被新席位或其他席位重复选择（即使原席位休战仍保留专属形象）
    r_dup_create = client.post("/api/p/agent_arena/seats", json={"agent_id": "other_pet", "name": "二号伙伴", "chibi_skin": "gemini"})
    assert r_dup_create.status_code == 400 and "小乔出击" in r_dup_create.json()["detail"]

    r_ok2 = client.post("/api/p/agent_arena/seats", json={"agent_id": "other_pet", "name": "二号伙伴", "chibi_skin": "qwen"})
    assert r_ok2.status_code == 200 and r_ok2.json()["seat"]["chibi_skin"] == "qwen"

    client.post("/api/p/agent_arena/seats/gem_pet/pause", json={"paused": True})
    r_dup_prof = client.post("/api/p/agent_arena/seats/other_pet/profile", json={"chibi_skin": "gemini"})
    assert r_dup_prof.status_code == 400 and "小乔出击" in r_dup_prof.json()["detail"]


def test_arena_enabled_toggle_and_multi_pet_campaign_auto_wake(tmp_path: Path) -> None:
    client, _, _, arena_dir, _ = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_bound", "name": "在线小乔", "chibi_skin": "gemini"})
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_lost", "name": "断线青狐", "chibi_skin": "glm"})
    _patch_registry_seat(arena_dir, "pet_bound", {
        "status": "ONLINE",
        "bound_session": {
            "host": "hana", "host_label": "HANA", "agent_id": "xiaoqiao", "agent_name": "小乔",
            "session_id": "sess_ok_1", "state": "BOUND",
            "binding_source": "bind_tag", "auto_wake_enabled": True,
        },
    })
    _patch_registry_seat(arena_dir, "pet_lost", {
        "status": "ONLINE",
        "bound_session": {"host": "hana", "agent_id": "fox", "session_id": "sess_dead", "state": "LOST"},
    })

    # 1. 全局「AI 桌宠陪伴」一键开关（/enabled 与 /companion/state 双向一致）
    assert client.get("/api/p/agent_arena/enabled").json()["arena_enabled"] is True
    r_off = client.post("/api/p/agent_arena/enabled", json={"enabled": False})
    assert r_off.status_code == 200 and r_off.json()["arena_enabled"] is False
    assert client.get("/api/p/agent_arena/state").json()["arena_enabled"] is False
    assert client.get("/api/p/agent_arena/companion/state").json()["arena_enabled"] is False
    r_on = client.post("/api/p/agent_arena/companion/state", json={"enabled": True})
    assert r_on.status_code == 200 and r_on.json()["arena_enabled"] is True

    # 2. 战役天数 < 2 直接 422 拦截；>= 2 时对在线绑定宠物自动入队 campaign_wake，失联宠物降级复制兜底
    r_1d = client.post("/api/p/agent_arena/derby/campaign_prompts", json={
        "agent_ids": ["pet_bound", "pet_lost"],
        "start_date": "20261120",
        "campaign_days": 1,
    })
    assert r_1d.status_code == 422

    r_wake = client.post("/api/p/agent_arena/derby/campaign_prompts", json={
        "agent_ids": ["pet_bound", "pet_lost"],
        "start_date": "20261120",
        "campaign_days": 5,
        "blind_mode": True,
        "title": "双宠同题盲测",
        "auto_wake": True,
    })
    assert r_wake.status_code == 200
    data = r_wake.json()
    assert data["auto_woken_count"] == 1
    by_id = {it["agent_id"]: it for it in data["items"]}
    assert by_id["pet_bound"]["auto_wake"] is True and by_id["pet_bound"]["wake_status"] == "QUEUED"
    assert by_id["pet_lost"]["auto_wake"] is False and by_id["pet_lost"]["wake_status"] == "SESSION_LOST"
    assert "真实股价" in by_id["pet_bound"]["exam_prompt"]

    q_rows = [json.loads(line) for line in (arena_dir / "companion_queue.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(q_rows) == 1
    assert q_rows[0]["agent_id"] == "pet_bound" and q_rows[0]["prompt_kind"] == "campaign_wake"


def test_companion_surfaces_compact_debrief(tmp_path: Path) -> None:
    client, _, _, arena_dir, _ = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat_db", "name": "复盘猫"})
    d_path = arena_dir / "agents" / "cat_db" / "latest_debrief.json"
    d_path.parent.mkdir(parents=True, exist_ok=True)
    d_path.write_text(json.dumps({
        "kind": "nightly_review",
        "trade_date": "20261221",
        "summary": "L1 今日微调观察池\nL2 强化1R止损\nL3 明日看600036\nL4 应截断",
        "focus_stocks": ["600036.SH", "300750.SZ", "000001.SZ"],
        "continuation_hook": "如需深聊，请在你的专属绑定会话里继续。",
    }, ensure_ascii=False), encoding="utf-8")
    res = client.get("/api/p/agent_arena/companion/state?agent_id=cat_db").json()
    db = res["companion"]["debrief"]
    assert db["kind"] == "nightly_review"
    assert db["kind_label"] == "晚间简报"
    assert len(db["summary"].splitlines()) == 3
    assert "L4" not in db["summary"]
    assert len(db["focus_stocks"]) == 2


def test_companion_surfaces_nightly_and_weekly_review_bubbles(tmp_path: Path) -> None:
    client, _, store, _, _ = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "cat_rv", "name": "夜猫"})
    seat = store.get_seat("cat_rv")
    store.append_event(seat, "NIGHTLY_REVIEW", {"summary": "晚 21:00 复盘与次日计划", "ap_exempt": True})
    res = client.get("/api/p/agent_arena/companion/state?agent_id=cat_rv").json()
    bub = res["companion"]["latest_bubble"]
    assert bub["event_type"] == "NIGHTLY_REVIEW"
    assert bub["kind_label"] == "晚间复盘"
    assert res["companion"]["pose_state"] == "ALERT_ACTION"

    store.append_event(seat, "WEEKLY_REVIEW", {"summary": "周日 21:00 周度总结与清理", "ap_exempt": True})
    res_w = client.get("/api/p/agent_arena/companion/state?agent_id=cat_rv").json()
    bub_w = res_w["companion"]["latest_bubble"]
    assert bub_w["event_type"] == "WEEKLY_REVIEW"
    assert bub_w["kind_label"] == "周度复盘"


def test_multi_pet_desktop_enabled_toggle_and_persistence(tmp_path: Path) -> None:
    client, _, _, arena_dir, _ = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_a", "name": "小乔出击", "chibi_skin": "gemini"})
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_b", "name": "狙击游资猫", "chibi_skin": "glm"})

    # 默认均开启桌面常驻
    s0 = client.get("/api/p/agent_arena/companion/state").json()
    assert [p["agent_id"] for p in s0["desktop_pets"]] == ["pet_a", "pet_b"]
    assert all(s["desktop_enabled"] is True for s in s0["seats"])

    # 在管理台关闭 pet_b 桌面常驻并持久化到 registry.json
    r_off = client.post("/api/p/agent_arena/seats/pet_b/desktop", json={"enabled": False})
    assert r_off.status_code == 200 and r_off.json()["desktop_enabled"] is False
    reg = json.loads((arena_dir / "registry.json").read_text(encoding="utf-8"))
    assert reg["agents"]["pet_b"]["desktop_enabled"] is False

    s1 = client.get("/api/p/agent_arena/companion/state").json()
    assert [p["agent_id"] for p in s1["desktop_pets"]] == ["pet_a"]
    by_id = {s["agent_id"]: s["desktop_enabled"] for s in s1["seats"]}
    assert by_id == {"pet_a": True, "pet_b": False}

    # 重新开启 pet_b
    r_on = client.post("/api/p/agent_arena/seats/pet_b/desktop", json={"enabled": True})
    assert r_on.status_code == 200 and r_on.json()["desktop_enabled"] is True
    s2 = client.get("/api/p/agent_arena/companion/state").json()
    assert [p["agent_id"] for p in s2["desktop_pets"]] == ["pet_a", "pet_b"]

    # 不存在的席位 -> 404
    assert client.post("/api/p/agent_arena/seats/no_such_pet/desktop", json={"enabled": False}).status_code == 404


def test_answered_ask_immediately_clears_thinking_despite_recent_tool_scan(tmp_path: Path) -> None:
    client, ctx, st, arena_dir, sim_dir = _setup_env(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_ans", "name": "小乔出击"})
    _patch_registry_seat(arena_dir, "pet_ans", {
        "status": "ONLINE",
        "bound_session": {"host": "hana", "agent_id": "xiaoqiao", "session_id": "sess_1", "state": "BOUND"},
    })
    seat = st.get_seat("pet_ans")
    # 模拟 9 秒前刚执行过 TOOL_SCAN「再核一次盘面有没有更新」，随后本轮主动提问在 16:27:24 已落 ANSWERED
    ev_p = arena_dir / "agents" / "pet_ans" / "events.jsonl"
    ev_p.parent.mkdir(parents=True, exist_ok=True)
    ev_p.write_text(json.dumps({
        "ts": "2026-12-20 16:27:15",
        "trade_date": "20261220",
        "sim_time": "16:27:15",
        "agent_id": "pet_ans",
        "sim_uid": seat["sim_uid"],
        "mode": "live_paper",
        "session_epoch": 1,
        "event_type": "TOOL_SCAN",
        "payload": {"tool": "get_market_overview", "thought": "再核一次盘面有没有更新"},
    }, ensure_ascii=False) + "\n", encoding="utf-8")

    st_p = arena_dir / "agents" / "pet_ans" / "companion_status.json"
    st_p.write_text(json.dumps({
        "req_id": "cask_done_1",
        "agent_id": "pet_ans",
        "prompt_kind": "market_overview",
        "prompt_route": "DAILY_COMPANION",
        "status": "ANSWERED",
        "queued_at": "2026-12-20 16:27:06",
        "delivered_at": "2026-12-20 16:27:06",
        "answered_at": "2026-12-20 16:27:24",
        "updated_at": "2026-12-20 16:27:24",
        "reply_text": "- **盘面定性**：跌多涨少，防守为主。",
        "feedback": "伙伴已回复",
    }, ensure_ascii=False), encoding="utf-8")

    now_dt = _dt.datetime(2026, 12, 20, 16, 27, 26, tzinfo=_store.TZ_SH)
    snap = _comp.build_companion_state(ctx, st, agent_id="pet_ans", sim_base_dir=sim_dir, now_dt=now_dt)
    assert snap["companion"]["pose_state"] != "THINKING", "已 ANSWERED 的请求不得被本轮旧 TOOL_SCAN 卡在 THINKING"
    assert snap["companion"]["last_ask"]["status"] == "ANSWERED"
    assert "盘面定性" in snap["companion"]["last_ask"]["reply_text"]
    assert snap["companion"]["gateway_online"] is False


def test_skin_packs_zip_discovery_asset_serving_and_custom_skin_seat(tmp_path: Path) -> None:
    """可插拔桌宠皮肤扩展包：空态默认 MIT 像素宠，放入 .zip 扩展包即自动识别、吐图长缓存、防穿越并支持自研皮肤 slug。"""
    import zipfile

    client, ctx, st, arena_dir, sim_dir = _setup_env(tmp_path)
    r0 = client.get("/api/p/agent_arena/skin_packs")
    assert r0.status_code == 200 and r0.json()["has_external_packs"] is False

    sp_dir = arena_dir / "skin_packs"
    sp_dir.mkdir(parents=True, exist_ok=True)
    zpath = sp_dir / "my-diy.zip"
    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><rect width="16" height="16"/></svg>'
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("skin_pack.json", json.dumps({
            "schema_version": 1,
            "id": "my-diy",
            "name": "自研测试皮肤包",
            "version": "1.2.0",
            "license": "MIT",
            "skins": [{"id": "diy_tiger", "label": "自研猛虎", "model": "原创", "badge": "自研"}],
        }, ensure_ascii=False))
        zf.writestr("diy_tiger/idle.svg", svg_bytes)

    r1 = client.get("/api/p/agent_arena/skin_packs")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["has_external_packs"] is True and b1["pack_count"] == 1
    assert b1["skins"][0]["id"] == "diy_tiger"

    # 精确姿势 & 缺失姿势自动回退 idle & 24h 长缓存头
    r_idle = client.get("/api/p/agent_arena/skin_packs/my-diy/diy_tiger/idle")
    assert r_idle.status_code == 200 and r_idle.content == svg_bytes
    assert "max-age=86400" in r_idle.headers.get("cache-control", "")
    r_fb = client.get("/api/p/agent_arena/skin_packs/my-diy/diy_tiger/sleep")
    assert r_fb.status_code == 200 and r_fb.content == svg_bytes

    # 非法姿势与路径穿越必须拦截
    assert client.get("/api/p/agent_arena/skin_packs/my-diy/diy_tiger/not_a_pose").status_code == 404
    assert client.get("/api/p/agent_arena/skin_packs/..bad/diy_tiger/idle").status_code == 400

    # 已安装的自研皮肤 slug 允许写入席位档案
    r_seat = client.post("/api/p/agent_arena/seats", json={"agent_id": "diy_pet", "name": "自研猛虎", "chibi_skin": "diy_tiger"})
    assert r_seat.status_code == 200 and r_seat.json()["seat"]["chibi_skin"] == "diy_tiger"


def test_panel_skin_pack_upload_sha256_nested_zip_and_uninstall(tmp_path: Path) -> None:
    """面板原生 :8810 皮肤包上传/卸载：支持防 CSRF 门禁、SHA256 校验、Windows 顶层目录包裹 .zip 扫描吐图与即时缓存失效。"""
    import hashlib
    import io
    import zipfile

    client, ctx, st, arena_dir, sim_dir = _setup_env(tmp_path)
    r0 = client.get("/api/p/agent_arena/skin_packs")
    assert r0.status_code == 200 and r0.json()["writable"] is True

    svg_bytes = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/></svg>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("wrapped-pack/skin_pack.json", json.dumps({
            "schema_version": 1,
            "id": "wrapped-pack",
            "name": "单层目录包裹皮肤包",
            "version": "1.0.0",
            "license": "MIT",
            "skins": [{"id": "nest_fox", "label": "包裹小狐", "model": "原创", "badge": "自研"}],
        }, ensure_ascii=False))
        zf.writestr("wrapped-pack/nest_fox/idle.svg", svg_bytes)
    zip_bytes = buf.getvalue()
    sha = hashlib.sha256(zip_bytes).hexdigest()

    # 1. 缺少 X-Requested-With 或非回环 Origin -> 403
    assert client.post("/api/p/agent_arena/skin_packs/upload", content=zip_bytes).status_code == 403
    assert client.post(
        "/api/p/agent_arena/skin_packs/upload",
        content=zip_bytes,
        headers={"Origin": "https://evil.example.com", "X-Requested-With": "BattlePanel-V2"},
    ).status_code == 403

    hdr = {"Origin": "http://127.0.0.1:8810", "X-Requested-With": "BattlePanel-V2", "Content-Type": "application/zip"}

    # 2. SHA256 不匹配 -> 400 拒绝落盘
    r_bad_sha = client.post(
        "/api/p/agent_arena/skin_packs/upload?pack_id=wrapped-pack&sha256=" + ("0" * 64),
        content=zip_bytes,
        headers=hdr,
    )
    assert r_bad_sha.status_code == 400
    assert not (arena_dir / "skin_packs" / "wrapped-pack.zip").exists()

    # 3. 合法上传 -> 落盘 + 单层目录包裹的 .zip 立即被扫描识别并可吐出素材
    r_up = client.post(
        f"/api/p/agent_arena/skin_packs/upload?pack_id=wrapped-pack&sha256={sha}",
        content=zip_bytes,
        headers=hdr,
    )
    assert r_up.status_code == 200 and r_up.json()["ok"] is True
    assert r_up.json()["pack"]["id"] == "wrapped-pack"

    r_list = client.get("/api/p/agent_arena/skin_packs").json()
    assert r_list["has_external_packs"] is True and r_list["skins"][0]["id"] == "nest_fox"
    r_asset = client.get("/api/p/agent_arena/skin_packs/wrapped-pack/nest_fox/idle")
    assert r_asset.status_code == 200 and r_asset.content == svg_bytes
    assert "sandbox" in r_asset.headers.get("content-security-policy", "")
    assert r_asset.headers.get("x-content-type-options") == "nosniff"

    # 4. 卸载 -> 立即失效回退空态
    r_un = client.post(
        "/api/p/agent_arena/skin_packs/uninstall",
        json={"pack_id": "wrapped-pack"},
        headers={"Origin": "http://127.0.0.1:8810", "X-Requested-With": "BattlePanel-V2"},
    )
    assert r_un.status_code == 200 and r_un.json()["removed"] is True
    assert client.get("/api/p/agent_arena/skin_packs").json()["has_external_packs"] is False





