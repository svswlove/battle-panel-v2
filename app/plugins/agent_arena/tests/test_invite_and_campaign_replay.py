# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_invite_and_campaign_replay.py · 待连接邀请票据与副本历史战报本地回放单测。"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena import campaign_detail as _campaign_detail
from app.plugins.agent_arena.backend import register
from app.plugins.agent_arena.store import ArenaPluginStore, verify_token_hash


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
        return {"000938.SZ": "紫光股份", "600519.SH": "贵州茅台", "000001.SH": "上证指数"}


def _seed_kline_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL)")
    rows = [
        ("000938.SZ", "20261126", 21.8, 22.2, 21.5, 22.0, 100000),
        ("000938.SZ", "20261127", 22.0, 22.8, 21.9, 22.6, 150000),
        ("000938.SZ", "20261130", 22.9, 24.8, 22.7, 24.5, 220000),
        ("000938.SZ", "20261201", 24.4, 24.9, 23.6, 23.9, 130000),
        ("000001.SH", "20261127", 3300.0, 3320.0, 3290.0, 3310.0, 1000),
        ("000001.SH", "20261130", 3315.0, 3340.0, 3305.0, 3330.0, 1000),
    ]
    conn.executemany("INSERT INTO kline VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    _seed_kline_db(db_path)
    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    return TestClient(app), arena_dir, sim_dir


def test_pending_invite_does_not_occupy_seat_and_supports_refresh_cancel_expiry(tmp_path: Path) -> None:
    client, arena_dir, _ = _make_client(tmp_path)

    # 1. 签发临时配对票据：不写入 formal agents、不创建 agents/<id> 目录
    r = client.post("/api/p/agent_arena/invites", json={
        "agent_id": "fox_new", "name": "新手狐", "onboarding_mode": "novice", "ttl_seconds": 600,
    })
    assert r.status_code == 200
    body = r.json()
    iid = body["invite"]["invite_id"]
    tok1 = body["token"]
    assert tok1.startswith("arena_tok_") and tok1 in body["invite_prompt"]
    assert body["invite"]["stage"] == "waiting"
    assert not (arena_dir / "agents" / "fox_new").exists()

    # /state 中 formal seats 仍为空，但 pending_invites 列表可见该待连接票据
    st = client.get("/api/p/agent_arena/state").json()
    assert st["seats"] == []
    assert len(st["pending_invites"]) == 1 and st["pending_invites"][0]["invite_id"] == iid

    # 2. 发函前切换皮肤会刷新提示词与密钥且依然不占位
    r_skin = client.post(f"/api/p/agent_arena/invites/{iid}/skin", json={"chibi_skin": "gemini"})
    assert r_skin.status_code == 200
    assert r_skin.json()["invite"]["chibi_skin"] == "gemini"
    assert "--chibi-skin gemini" in r_skin.json()["invite_prompt"]
    assert r_skin.json()["token"] != tok1
    assert client.get("/api/p/agent_arena/state").json()["seats"] == []

    # 3. 换新码重置 TTL 与密钥
    r_ref = client.post(f"/api/p/agent_arena/invites/{iid}/refresh", json={"ttl_seconds": 900})
    assert r_ref.status_code == 200
    assert r_ref.json()["token"] != r_skin.json()["token"]
    assert r_ref.json()["invite"]["stage"] == "waiting"

    # 4. 取消邀请后彻底释放，无任何正式席位残留
    r_can = client.post(f"/api/p/agent_arena/invites/{iid}/cancel")
    assert r_can.status_code == 200 and r_can.json()["invite"]["stage"] == "cancelled"
    assert client.get("/api/p/agent_arena/invites").json()["invites"] == []

    # 5. TTL 过期检测
    r2 = client.post("/api/p/agent_arena/invites", json={"agent_id": "fox_exp", "name": "过期狐", "ttl_seconds": 60})
    iid2 = r2.json()["invite"]["invite_id"]
    reg_p = arena_dir / "registry.json"
    reg = json.loads(reg_p.read_text(encoding="utf-8"))
    reg["pending_invites"][iid2]["expires_ts"] = time.time() - 5
    reg_p.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    r_chk = client.get(f"/api/p/agent_arena/invites/{iid2}")
    assert r_chk.status_code == 200
    assert r_chk.json()["invite"]["stage"] == "expired"
    assert r_chk.json()["invite"]["is_expired"] is True


def test_campaign_detail_full_replay_and_legacy_degrade(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    store = ArenaPluginStore(base_dir=arena_dir)
    seat, _, _ = store.create_seat("cat_rep", "回放猫", sim_base_dir=sim_dir)

    # 先写入 340 条无关实盘事件，验证详情接口不会因 limit=300 截断历史战役事件
    for i in range(340):
        store.append_event(seat, "TOOL_SCAN", {"tool": "get_market_overview", "idx": i}, mode="live_paper")

    uid_full = "tm_20261127_full01"
    uid_old = "tm_20261120_old01"
    # 写入战役事件（位于更早的位置，但仍应被全量扫描到）
    store.append_event(seat, "TOOL_SCAN", {"tool": "replay_start", "name": "紫光五日战", "thought": "先看主线强弱"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261127", sim_time="08:30:00")
    store.append_event(seat, "ORDER_SUBMIT", {"ts_code": "000938.SZ", "side": "BUY", "qty": 100, "price": 22.14, "stop_loss_1r": 21.45, "horizon": "1-3d", "thesis": "主线龙头放量突破试仓", "status": "FILLED", "thought": "放量承接强，先买一手"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261127", sim_time="10:15:00")
    store.append_event(seat, "ORDER_SUBMIT", {"kind": "cond_order_add", "cond_order": {"ts_code": "000938.SZ", "type": "stop_loss", "side": "SELL", "qty": 100, "trigger_price": 21.45}, "thought": "挂好1R底线止损"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261127", sim_time="10:16:00")
    store.append_event(seat, "ORDER_SUBMIT", {"kind": "order_cancel", "order_id": "ord_cancel_1", "ts_code": "000938.SZ", "side": "BUY", "qty": 100, "price": 21.9, "reason": "盘口转弱撤回加仓挂单"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261127", sim_time="13:20:00")
    store.append_event(seat, "ORDER_PASS", {"ts_code": "600519.SH", "reason": "高位分歧观望"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261127", sim_time="14:00:00")
    store.append_event(seat, "TOOL_SCAN", {"tool": "replay_stop", "thought": "止盈落袋收官"}, mode="replay_campaign", sim_uid=uid_full, trade_date="20261130", sim_time="15:00:00")

    # 写入 replay_campaigns.json（包含完整新局与极简早期旧局）
    camp_doc = {
        "schema_version": 1,
        "agent_id": "cat_rep",
        "campaigns": {
            uid_full: {
                "replay_uid": uid_full, "name": "紫光五日战", "start_date": "20261127",
                "campaign_days": 5, "initial_cash": 500000.0, "blind_mode": False,
                "status": "FINISHED", "cohort_id": "coh_demo_1", "ended_at": "2026-12-22 18:00:00",
                "final_summary": {"final_equity": 500234.26, "return_pct": 0.05, "days_completed": 2, "end_date": "20261130"},
            },
            uid_old: {
                "replay_uid": uid_old, "name": "早期无逐笔旧局", "start_date": "20261120",
                "campaign_days": 3, "initial_cash": 500000.0, "blind_mode": False,
                "status": "FINISHED", "ended_at": "2026-12-15 12:00:00",
                "final_summary": {"final_equity": 498000.0, "return_pct": -0.4, "days_completed": 3, "end_date": "20261124"},
            },
        },
    }
    store.replay_campaigns_path("cat_rep").write_text(json.dumps(camp_doc, ensure_ascii=False), encoding="utf-8")

    # 写入完整局 sim 宇宙文件
    udir = sim_dir / "universes" / uid_full
    udir.mkdir(parents=True)
    (udir / "state.json").write_text(json.dumps({
        "uid": uid_full, "initial_cash": 500000.0, "cash": 500234.26, "trade_date": "20261130",
        "positions": {}, "meta": {"replay": {"start_date": "20261127", "campaign_days": 5, "day_index": 2}},
        "equity_curve": [
            {"date": "20261127", "time": "08:30:00", "equity": 500000.0, "cash": 500000.0, "market_value": 0.0},
            {"date": "20261127", "time": "10:15:00", "equity": 499999.76, "cash": 497785.76, "market_value": 2214.0},
            {"date": "20261130", "time": "09:31:00", "equity": 500234.26, "cash": 500234.26, "market_value": 0.0},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    (udir / "executions.jsonl").write_text("\n".join([
        json.dumps({"exec_id": "ex_1", "order_id": "ord_b1", "ts": "2026-11-27 10:15:00", "trade_date": "20261127", "ts_code": "000938.SZ", "name": "紫光股份", "side": "BUY", "qty": 100, "price": 22.14, "amount": 2214.0, "fee": 0.24, "stop_loss_1r": 21.45, "discipline_flags": []}),
        json.dumps({"exec_id": "ex_2", "order_id": "ord_s1", "ts": "2026-11-30 09:31:00", "trade_date": "20261130", "ts_code": "000938.SZ", "name": "紫光股份", "side": "SELL", "qty": 100, "price": 24.50, "amount": 2450.0, "fee": 1.50, "realized_pnl": 234.26, "realized_pnl_pct": 10.58, "discipline_flags": []}),
    ]) + "\n", encoding="utf-8")
    (udir / "decisions.jsonl").write_text(json.dumps({"order_id": "ord_b1", "ts": "2026-11-27 10:15:00", "trade_date": "20261127", "action": "BUY", "ts_code": "000938.SZ", "stop_loss_1r": 21.45, "note": "主线龙头放量突破试仓", "discipline_flags": []}) + "\n", encoding="utf-8")

    # 校验完整局回放数据
    r_full = client.get(f"/api/p/agent_arena/seats/cat_rep/campaigns/{uid_full}/detail")
    assert r_full.status_code == 200
    df = r_full.json()
    assert df["data_completeness"]["level"] == "full"
    assert df["summary"]["fill_count"] == 2
    assert df["summary"]["roundtrip_count"] == 1
    assert df["summary"]["win_rate_pct"] == 100.0
    assert df["summary"]["profit_factor"] == 3.0
    assert df["summary"]["cancel_count"] == 1
    assert df["summary"]["stop_loss_1r"]["with_1r_count"] == 1
    assert df["summary"]["stop_loss_1r"]["cond_stop_added"] == 1
    assert df["pet_growth"]["xp_awarded"] == 60  # coh_ 组队 +20%
    assert len(df["pet_growth"]["dimension_deltas"]) == 5
    assert "000938.SZ" in df["kline_by_code"] and len(df["kline_by_code"]["000938.SZ"]) == 4
    assert len(df["stocks"][0]["markers"]) == 2
    assert any(r["category"] == "cancel" and r["ts_code"] == "000938.SZ" for r in df["trades"])
    assert any(r["thought"] == "放量承接强，先买一手" for r in df["timeline"])

    # 校验早期极简旧局优雅降级
    r_old = client.get(f"/api/p/agent_arena/seats/cat_rep/campaigns/{uid_old}/detail")
    assert r_old.status_code == 200
    do = r_old.json()
    assert do["data_completeness"]["level"] == "summary_only"
    assert "早期" in do["data_completeness"]["notice"]
    assert do["summary"]["return_pct"] == -0.4


def _reg_of(arena_dir: Path) -> dict[str, Any]:
    return json.loads((arena_dir / "registry.json").read_text(encoding="utf-8"))


def test_invite_get_progress_is_readonly_and_bootstrapped_skin_keeps_token(tmp_path: Path) -> None:
    client, arena_dir, _ = _make_client(tmp_path)
    r = client.post("/api/p/agent_arena/invites", json={"agent_id": "ro_fox", "name": "只读狐", "ttl_seconds": 900})
    iid = r.json()["invite"]["invite_id"]
    tok1 = r.json()["token"]
    hash0 = _reg_of(arena_dir)["pending_invites"][iid]["token_hash"]

    # GET 进度只读：反复查询不轮换 token、不改状态（前端「查看连接进度」走的就是 GET）
    for _ in range(3):
        g = client.get(f"/api/p/agent_arena/invites/{iid}")
        assert g.status_code == 200 and g.json()["invite"]["stage"] == "waiting"
    rec = _reg_of(arena_dir)["pending_invites"][iid]
    assert rec["token_hash"] == hash0 and rec["status"] == "WAITING"
    assert verify_token_hash(tok1, rec["token_hash"])

    # WAITING 阶段改皮肤仍按原行为重签新码并重置为 WAITING
    r_wait = client.post(f"/api/p/agent_arena/invites/{iid}/skin", json={"chibi_skin": "gemini"})
    assert r_wait.status_code == 200 and r_wait.json()["token_rotated"] is True
    tok2 = r_wait.json()["token"]
    assert tok2 != tok1

    # 推进到 BOOTSTRAPPED（模拟 Agent 已拉取 Skill 并拿到本地凭证）
    reg = _reg_of(arena_dir)
    reg["pending_invites"][iid]["status"] = "BOOTSTRAPPED"
    reg["pending_invites"][iid]["bootstrapped_at"] = "2026-12-23 10:00:00"
    (arena_dir / "registry.json").write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")

    # BOOTSTRAPPED 阶段改皮肤：保留原 token 与原状态，不作废旧 .arena_secret.json
    hash_boot = _reg_of(arena_dir)["pending_invites"][iid]["token_hash"]
    r_boot = client.post(f"/api/p/agent_arena/invites/{iid}/skin", json={"chibi_skin": ""})
    assert r_boot.status_code == 200
    body = r_boot.json()
    assert body["token_rotated"] is False and body["token"] == "" and body["invite_prompt"] == ""
    assert body["invite"]["stage"] == "bootstrapped"
    rec2 = _reg_of(arena_dir)["pending_invites"][iid]
    assert rec2["status"] == "BOOTSTRAPPED"
    assert rec2["token_hash"] == hash_boot and rec2["token_hash"] != hash0
    assert verify_token_hash(tok2, rec2["token_hash"])
    assert rec2["bootstrapped_at"] == "2026-12-23 10:00:00"


def test_campaign_detail_cancel_dedupe_missing_exec_and_event_scan_cap(tmp_path: Path, monkeypatch: Any) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    store = ArenaPluginStore(base_dir=arena_dir)
    seat, _, _ = store.create_seat("cat_audit", "审计猫", sim_base_dir=sim_dir)
    uid = "tm_20261201_audit1"

    store.append_event(seat, "TOOL_SCAN", {"tool": "replay_start", "thought": "开局观察"}, mode="replay_campaign", sim_uid=uid, trade_date="20261201", sim_time="09:30:00")
    # 同一 order_id 重复上报撤单
    for _ in range(2):
        store.append_event(seat, "ORDER_SUBMIT", {"kind": "order_cancel", "order_id": "ord_dup_1", "ts_code": "000938.SZ", "side": "BUY", "qty": 100, "price": 21.9, "reason": "盘口转弱撤单"}, mode="replay_campaign", sim_uid=uid, trade_date="20261201", sim_time="10:00:00")
    # 无 order_id 时保留原行为
    for _ in range(2):
        store.append_event(seat, "ORDER_SUBMIT", {"kind": "order_cancel", "ts_code": "000938.SZ", "reason": "无单号撤单"}, mode="replay_campaign", sim_uid=uid, trade_date="20261201", sim_time="10:05:00")

    camp_doc = {
        "schema_version": 1, "agent_id": "cat_audit",
        "campaigns": {uid: {
            "replay_uid": uid, "name": "无成交审计局", "start_date": "20261201",
            "campaign_days": 2, "initial_cash": 500000.0, "blind_mode": False,
            "status": "FINISHED", "ended_at": "2026-12-23 10:00:00",
            "final_summary": {"final_equity": 500100.0, "return_pct": 0.02, "days_completed": 2, "end_date": "20261202"},
        }},
    }
    store.replay_campaigns_path("cat_audit").write_text(json.dumps(camp_doc, ensure_ascii=False), encoding="utf-8")
    udir = sim_dir / "universes" / uid
    udir.mkdir(parents=True)
    (udir / "state.json").write_text(json.dumps({
        "uid": uid, "initial_cash": 500000.0, "cash": 500100.0, "trade_date": "20261202", "positions": {},
        "equity_curve": [
            {"date": "20261201", "time": "09:30:00", "equity": 500000.0, "cash": 500000.0, "market_value": 0.0},
            {"date": "20261202", "time": "15:00:00", "equity": 500100.0, "cash": 500100.0, "market_value": 0.0},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    # 不写 executions.jsonl：模拟缺失逐笔成交的旧局

    r = client.get(f"/api/p/agent_arena/seats/cat_audit/campaigns/{uid}/detail")
    assert r.status_code == 200
    d = r.json()
    assert d["summary"]["cancel_count"] == 3  # 1 次去重后的有单号撤单 + 2 次无单号撤单
    cancel_rows = [row for row in d["timeline"] if row.get("category") == "cancel" and row.get("order_id") == "ord_dup_1"]
    assert len(cancel_rows) == 1
    dc = d["data_completeness"]
    assert dc["has_executions"] is False
    assert dc["level"] == "partial" and dc["level"] != "full"
    assert "逐笔成交明细" in dc["missing_parts"]
    assert "逐笔成交明细" in dc["notice"]
    assert dc["events_truncated"] is False

    # 事件日志超出扫描上限：返回标注截断
    monkeypatch.setattr(_campaign_detail, "EVENTS_SCAN_MAX_LINES", 2)
    d2 = client.get(f"/api/p/agent_arena/seats/cat_audit/campaigns/{uid}/detail").json()
    assert d2["data_completeness"]["events_truncated"] is True
    assert d2["data_completeness"]["level"] == "partial"
    assert "超出扫描上限" in d2["data_completeness"]["notice"]


def test_campaign_detail_siblings_cohort_exact_and_fallback_started_at(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    store = ArenaPluginStore(base_dir=arena_dir)
    s_cat, _, _ = store.create_seat("cat_a", "游资猫", theme_color="coral", chibi_skin="claude", sim_base_dir=sim_dir)
    s_fox, _, _ = store.create_seat("fox_b", "量化狐", theme_color="cyan", chibi_skin="glm", sim_base_dir=sim_dir)
    s_owl, _, _ = store.create_seat("owl_c", "价投枭", theme_color="violet", chibi_skin="qwen", sim_base_dir=sim_dir)
    assert s_cat["agent_id"] == "cat_a" and s_fox["agent_id"] == "fox_b" and s_owl["agent_id"] == "owl_c"

    def _seed_universe(uid: str, eq_end: float, exec_rows: list[dict[str, Any]]) -> None:
        ud = sim_dir / "universes" / uid
        ud.mkdir(parents=True, exist_ok=True)
        (ud / "state.json").write_text(json.dumps({
            "uid": uid, "initial_cash": 500000.0, "cash": eq_end, "trade_date": "20261130", "positions": {},
            "equity_curve": [
                {"date": "20261127", "time": "09:30:00", "equity": 500000.0, "cash": 500000.0, "market_value": 0.0},
                {"date": "20261130", "time": "15:00:00", "equity": eq_end, "cash": eq_end, "market_value": 0.0},
            ],
        }, ensure_ascii=False), encoding="utf-8")
        if exec_rows:
            (ud / "executions.jsonl").write_text("\n".join(json.dumps(r) for r in exec_rows) + "\n", encoding="utf-8")

    # 场景 1：精确匹配非空 cohort_id（owl_c 虽同起点但不同 cohort_id，不应混入）
    _seed_universe("tm_coh_cat", 510000.0, [
        {"exec_id": "e1", "order_id": "o1", "ts": "2026-11-27 10:00:00", "trade_date": "20261127", "ts_code": "000938.SZ", "side": "BUY", "qty": 1000, "price": 22.0, "stop_loss_1r": 21.0},
        {"exec_id": "e2", "order_id": "o2", "ts": "2026-11-30 14:00:00", "trade_date": "20261130", "ts_code": "000938.SZ", "side": "SELL", "qty": 1000, "price": 32.0, "realized_pnl": 10000.0, "realized_pnl_pct": 45.45},
    ])
    _seed_universe("tm_coh_fox", 495000.0, [
        {"exec_id": "e3", "order_id": "o3", "ts": "2026-11-27 11:00:00", "trade_date": "20261127", "ts_code": "000938.SZ", "side": "BUY", "qty": 1000, "price": 22.5, "stop_loss_1r": 21.5},
        {"exec_id": "e4", "order_id": "o4", "ts": "2026-11-30 10:30:00", "trade_date": "20261130", "ts_code": "000938.SZ", "side": "SELL", "qty": 1000, "price": 17.5, "realized_pnl": -5000.0, "realized_pnl_pct": -22.22},
    ])
    _seed_universe("tm_solo_owl", 502000.0, [])

    # 场景 2：无 cohort_id 回退匹配 start_date + campaign_days + blind_mode，且同席位多条取 started_at 最接近的一条
    _seed_universe("tm_fb_cat", 504000.0, [])
    _seed_universe("tm_fb_fox_old", 480000.0, [])
    _seed_universe("tm_fb_fox_near", 512000.0, [])

    store.replay_campaigns_path("cat_a").write_text(json.dumps({
        "schema_version": 1, "agent_id": "cat_a",
        "campaigns": {
            "tm_coh_cat": {
                "replay_uid": "tm_coh_cat", "name": "组队同题赛", "cohort_id": "coh_match_01",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": False, "status": "FINISHED",
                "started_at": "2026-12-25 10:00:00",
                "final_summary": {"final_equity": 510000.0, "return_pct": 2.0, "pass_count": 1, "violation_count": 0, "end_date": "20261130"},
            },
            "tm_fb_cat": {
                "replay_uid": "tm_fb_cat", "name": "自定义同开局", "cohort_id": "",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": True, "status": "FINISHED",
                "started_at": "2026-12-25 21:00:10",
                "final_summary": {"final_equity": 504000.0, "return_pct": 0.8, "pass_count": 2, "violation_count": 0, "end_date": "20261130"},
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    store.replay_campaigns_path("fox_b").write_text(json.dumps({
        "schema_version": 1, "agent_id": "fox_b",
        "campaigns": {
            "tm_coh_fox": {
                "replay_uid": "tm_coh_fox", "name": "组队同题赛", "cohort_id": "coh_match_01",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": False, "status": "FINISHED",
                "started_at": "2026-12-25 10:00:05",
                "final_summary": {"final_equity": 495000.0, "return_pct": -1.0, "pass_count": 3, "violation_count": 1, "end_date": "20261130"},
            },
            "tm_fb_fox_old": {
                "replay_uid": "tm_fb_fox_old", "name": "三天前旧盲测", "cohort_id": "",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": True, "status": "FINISHED",
                "started_at": "2026-12-22 09:00:00",
                "final_summary": {"final_equity": 480000.0, "return_pct": -4.0, "end_date": "20261130"},
            },
            "tm_fb_fox_near": {
                "replay_uid": "tm_fb_fox_near", "name": "同晚盲测开局", "cohort_id": "",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": True, "status": "FINISHED",
                "started_at": "2026-12-25 21:00:28",
                "final_summary": {"final_equity": 512000.0, "return_pct": 2.4, "pass_count": 4, "violation_count": 0, "end_date": "20261130"},
            },
            "tm_fb_fox_wrong_days": {
                "replay_uid": "tm_fb_fox_wrong_days", "name": "天数不同干扰项", "cohort_id": "",
                "start_date": "20261127", "campaign_days": 3, "blind_mode": True, "status": "FINISHED",
                "started_at": "2026-12-25 21:00:11",
                "final_summary": {"final_equity": 530000.0, "return_pct": 6.0, "end_date": "20261130"},
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    store.replay_campaigns_path("owl_c").write_text(json.dumps({
        "schema_version": 1, "agent_id": "owl_c",
        "campaigns": {
            "tm_solo_owl": {
                "replay_uid": "tm_solo_owl", "name": "独闯同日窗口", "cohort_id": "solo_999",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": False, "status": "FINISHED",
                "started_at": "2026-12-25 10:00:02",
                "final_summary": {"final_equity": 502000.0, "return_pct": 0.4, "end_date": "20261130"},
            },
            "tm_solo_blind_owl": {
                "replay_uid": "tm_solo_blind_owl", "name": "带cohort_id的盲测独闯干扰项", "cohort_id": "solo_blind_888",
                "start_date": "20261127", "campaign_days": 5, "blind_mode": True, "status": "FINISHED",
                "started_at": "2026-12-25 21:00:11",
                "final_summary": {"final_equity": 518000.0, "return_pct": 3.6, "end_date": "20261130"},
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    # 校验 1：cohort_id 精确匹配仅包含 cat_a 与 fox_b，且 21 个契约字段完整齐备
    d_coh = client.get("/api/p/agent_arena/seats/cat_a/campaigns/tm_coh_cat/detail").json()
    sibs = d_coh["siblings"]
    assert [s["agent_id"] for s in sibs] == ["cat_a", "fox_b"]
    required_keys = {
        "agent_id", "agent_name", "chibi_skin", "theme_color", "theme_color_var", "avatar",
        "replay_uid", "is_current", "status", "status_label", "return_pct", "final_equity",
        "initial_cash", "max_drawdown_pct", "win_rate_pct", "profit_factor",
        "discipline_1r_rate_pct", "trade_count", "pass_count", "violation_count", "equity_curve",
    }
    for item in sibs:
        assert required_keys.issubset(item.keys())
        assert len(item["equity_curve"]) >= 2

    assert sibs[0]["is_current"] is True and sibs[0]["return_pct"] == 2.0 and sibs[0]["trade_count"] == 2
    assert sibs[1]["is_current"] is False and sibs[1]["return_pct"] == -1.0 and sibs[1]["violation_count"] == 1
    assert sibs[1]["win_rate_pct"] == 0.0 and sibs[1]["discipline_1r_rate_pct"] == 100.0

    # 从 fox_b 视角查询：伙伴顺序保持稳定，is_current 翻转至 fox_b
    d_fox = client.get("/api/p/agent_arena/seats/fox_b/campaigns/tm_coh_fox/detail").json()
    assert [s["agent_id"] for s in d_fox["siblings"]] == ["cat_a", "fox_b"]
    assert d_fox["siblings"][0]["is_current"] is False and d_fox["siblings"][1]["is_current"] is True
    assert sibs[1]["final_equity"] == d_fox["summary"]["final_equity"]

    # 校验 2：solo_999 单独查询时仅返回自身 1 条，不误吸其他同起点记录
    d_owl = client.get("/api/p/agent_arena/seats/owl_c/campaigns/tm_solo_owl/detail").json()
    assert len(d_owl["siblings"]) == 1 and d_owl["siblings"][0]["agent_id"] == "owl_c"

    # 校验 3：无 cohort_id 回退匹配，同席位多条同起点记录精准命中 started_at 最接近的 tm_fb_fox_near，且排除带非空 cohort_id 的 owl_c
    d_fb = client.get("/api/p/agent_arena/seats/cat_a/campaigns/tm_fb_cat/detail").json()
    assert [(s["agent_id"], s["replay_uid"]) for s in d_fb["siblings"]] == [
        ("cat_a", "tm_fb_cat"),
        ("fox_b", "tm_fb_fox_near"),
    ]
    assert d_fb["siblings"][1]["return_pct"] == 2.4

    # 校验 4：include_siblings=0 仅返回当前席位自身（避免二次热切/对比预取 O(N^2) 重复全席位扫描）
    d_nosib = client.get("/api/p/agent_arena/seats/cat_a/campaigns/tm_coh_cat/detail?include_siblings=0").json()
    assert [s["agent_id"] for s in d_nosib["siblings"]] == ["cat_a"]

    # 校验 5：无采样点早期记录兜底曲线不伪造 0.0 基准（sh_ret_pct/alla_ret_pct 为 None），且 ORDER_PASS 事件与 state.meta.blind_mode 兜底口径一致
    ud_legacy = sim_dir / "universes" / "tm_legacy_cat"
    ud_legacy.mkdir(parents=True, exist_ok=True)
    (ud_legacy / "state.json").write_text(json.dumps({
        "uid": "tm_legacy_cat", "initial_cash": 500000.0, "cash": 505000.0, "trade_date": "20261130",
        "meta": {"blind_mode": True, "replay": {"start_date": "20261127", "campaign_days": 5}},
        "equity_curve": [],
    }), encoding="utf-8")
    store.append_event(s_cat, "ORDER_PASS", {"reason": "耐心空仓等待"}, mode="replay_campaign", sim_uid="tm_legacy_cat")
    camp_cat = json.loads(store.replay_campaigns_path("cat_a").read_text(encoding="utf-8"))
    camp_cat["campaigns"]["tm_legacy_cat"] = {
        "replay_uid": "tm_legacy_cat", "name": "早期无曲线盲测局", "status": "FINISHED",
        "started_at": "2026-12-25 21:00:25",
    }
    store.replay_campaigns_path("cat_a").write_text(json.dumps(camp_cat, ensure_ascii=False), encoding="utf-8")
    d_leg = client.get("/api/p/agent_arena/seats/cat_a/campaigns/tm_legacy_cat/detail").json()
    assert d_leg["summary"]["blind_mode"] is True
    assert d_leg["summary"]["pass_count"] == 1
    assert d_leg["siblings"][0]["pass_count"] == 1
    assert all(pt["sh_ret_pct"] is None and pt["alla_ret_pct"] is None for pt in d_leg["siblings"][0]["equity_curve"])
    assert ("fox_b", "tm_fb_fox_near") in [(s["agent_id"], s["replay_uid"]) for s in d_leg["siblings"]]
