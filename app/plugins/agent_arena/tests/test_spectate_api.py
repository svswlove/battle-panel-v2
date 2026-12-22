# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_spectate_api.py · 面板侧观战握手、游标增量流与盲测同声传译单测。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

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
            "300308.SZ": "中际旭创",
            "300502.SZ": "新易盛",
            "600519.SH": "贵州茅台",
        }


def _make_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, close REAL)")
    conn.commit()
    conn.close()
    app = FastAPI()
    app.include_router(register(_StubCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    return TestClient(app), arena_dir, sim_dir


def test_spectate_handshake_cursor_delta_and_blind_translation(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)

    r_seat = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "xiaoqiao",
        "name": "小乔",
        "style_profile": "short_term",
    })
    assert r_seat.status_code == 200

    # 1. 发起战役生成 ticket_id 与 cursor_seq
    r_prompt = client.post("/api/p/agent_arena/seats/xiaoqiao/campaign_prompt", json={
        "start_date": "20261201",
        "campaign_days": 3,
        "initial_cash": 100000,
        "blind_mode": True,
        "title": "盲测主线实况赛",
    })
    assert r_prompt.status_code == 200
    p_body = r_prompt.json()
    ticket_id = p_body["ticket_id"]
    base_seq = p_body["cursor_seq"]
    assert ticket_id.startswith("tk_")
    assert "thought=" in p_body["exam_prompt"]

    # 2. Agent 尚未响应时轮询 -> handshake.status == "waiting"
    p0 = client.get(f"/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq={base_seq}&ticket_id={ticket_id}").json()
    assert p0["handshake"]["status"] == "waiting"
    assert p0["control"]["spectate_active"] is True

    # 3. Agent 调用 arena_resume 唤醒 -> handshake.status == "awake"
    ev_path = arena_dir / "agents" / "xiaoqiao" / "events.jsonl"
    ev_path.parent.mkdir(parents=True, exist_ok=True)
    ev_path.write_text(json.dumps({
        "ts": "2026-12-18 10:00:01", "trade_date": "20261218", "sim_time": "10:00:01",
        "agent_id": "xiaoqiao", "sim_uid": "arena_xiaoqiao", "mode": "live_paper",
        "session_epoch": 1, "event_type": "RESUME", "payload": {},
    }, ensure_ascii=False) + "\n", encoding="utf-8")

    p1 = client.get(f"/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq={base_seq}&ticket_id={ticket_id}").json()
    assert p1["handshake"]["status"] == "awake"

    # 4. Agent 调用 replay_start 并建好 sim 宇宙 + 盲测映射表 -> handshake.status == "connected"
    ruid = "tm_20261201_xq"
    u_dir = sim_dir / "universes" / ruid
    u_dir.mkdir(parents=True, exist_ok=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": ruid, "name": "盲测主线实况赛", "mode": "tm_campaign",
        "initial_cash": 100000.0, "cash": 78000.0, "trade_date": "20261201", "sim_time": "09:45:00",
        "positions": {
            "300308.SZ": {"name": "中际旭创", "qty": 200, "available_qty": 0, "avg_cost": 110.0, "last_price": 115.5, "stop_loss_1r": 103.5},
        },
        "meta": {"replay": {"start_date": "20261201", "day_index": 1, "campaign_days": 3, "revealed": False, "tier_label": "满血20日", "day_start_equity": 100000.0}},
    }, ensure_ascii=False), encoding="utf-8")

    reg_path = arena_dir / "registry.json"
    reg_doc = json.loads(reg_path.read_text(encoding="utf-8"))
    reg_doc["agents"]["xiaoqiao"]["active_replay_uid"] = ruid
    reg_doc["agents"]["xiaoqiao"]["replay_uids"] = [ruid]
    reg_path.write_text(json.dumps(reg_doc, ensure_ascii=False), encoding="utf-8")

    (arena_dir / "agents" / "xiaoqiao" / "replay_campaigns.json").write_text(json.dumps({
        "schema_version": 1,
        "agent_id": "xiaoqiao",
        "campaigns": {
            ruid: {
                "replay_uid": ruid,
                "status": "ACTIVE",
                "blind_mode": True,
                "blind_spec": {
                    "enabled": True,
                    "price_scale": 0.5,
                    "alias_to_code": {"STK-A": "300308.SZ", "STK-B": "300502.SZ"},
                    "code_to_name": {"300308.SZ": "中际旭创", "300502.SZ": "新易盛"},
                    "sector_name_to_alias": {"光模块": "SEC-NA"},
                    "date_to_alias": {"20261201": "Day-001"},
                },
            },
        },
    }, ensure_ascii=False), encoding="utf-8")

    new_events = [
        {
            "ts": "2026-12-18 10:00:03", "trade_date": "20261201", "sim_time": "08:30:00",
            "agent_id": "xiaoqiao", "sim_uid": ruid, "mode": "replay_campaign",
            "session_epoch": 1, "event_type": "TOOL_SCAN",
            "payload": {"tool": "replay_start", "replay_uid": ruid, "name": "盲测主线实况赛", "campaign_days": 3, "thought": "Day-001 盘前就位，先扫描主线"},
        },
        {
            "ts": "2026-12-18 10:00:06", "trade_date": "20261201", "sim_time": "09:45:00",
            "agent_id": "xiaoqiao", "sim_uid": ruid, "mode": "replay_campaign",
            "session_epoch": 1, "event_type": "ORDER_SUBMIT",
            "payload": {
                "ts_code": "300308.SZ", "side": "BUY", "qty": 200, "price": 110.0, "stop_loss_1r": 103.5,
                "thesis": "Day-001 SEC-NA 走强，STK-A 放量卡位优于 STK-B，先上2成试错",
            },
        },
        {
            "ts": "2026-12-18 10:00:08", "trade_date": "20261201", "sim_time": "09:45:00",
            "agent_id": "xiaoqiao", "sim_uid": ruid, "mode": "replay_campaign",
            "session_epoch": 1, "event_type": "TOOL_SCAN",
            "payload": {
                "tool": "replay_step", "replay_uid": ruid, "minutes": 15, "notice": "推进至 09:45",
                "thought": "继续盯紧 STK-A 分时均线承接",
                "triggered_news": [{"uid": "n1", "grade": "S", "time": "09:44", "title_show": "光模块订单超预期"}],
            },
        },
    ]
    with open(ev_path, "a", encoding="utf-8") as f:
        for e in new_events:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")

    p2 = client.get(f"/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq={p1['cursor_seq']}&ticket_id={ticket_id}").json()
    assert p2["handshake"]["status"] == "connected"
    assert p2["sim_session"]["session_id"] == ruid
    assert p2["sim_session"]["as_of_time"] == "09:45:00"
    assert p2["sim_session"]["equity"] == 101100.0
    assert p2["sim_session"]["frozen_cash"] == 0.0
    assert len(p2["triggered_news"]) == 1

    # 2b. 桌宠详情卡片所需的同行快照字段：权益/现金/冻结/当日盈亏 + 最近买卖操作（盲测已传译）
    peer = next(p for p in p2["peer_active_replays"] if p["agent_id"] == "xiaoqiao")
    assert peer["equity"] == 101100.0
    assert peer["cash"] == 78000.0
    assert peer["frozen_cash"] == 0.0
    assert peer["day_pnl_pct"] == 1.1
    assert peer["blind_mode"] is True
    assert peer["positions"][0]["available_qty"] == 0
    assert peer["positions"][0]["market_value"] == 23100.0
    assert len(peer["recent_ops"]) == 1
    op = peer["recent_ops"][0]
    assert op["side"] == "BUY"
    assert op["ts_code"] == "300308.SZ"
    assert op["sim_time"] == "09:45"
    assert op["stock_name"] == "中际旭创"
    assert "中际旭创" in op["reason"] and "STK-" not in op["reason"]

    # 验证盲测同声传译：STK-A / STK-B / SEC-NA / Day-001 已还原为真实中文简称与历史日期
    order_bub = next(b for b in p2["bubble_items"] if b["event_type"] == "ORDER_SUBMIT")
    assert "中际旭创(300308)" in order_bub["detail"]
    assert "新易盛(300502)" in order_bub["detail"]
    assert "光模块" in order_bub["detail"]
    assert "2026-12-01" in order_bub["detail"]
    assert order_bub["blind_translated"] is True
    assert "中际旭创(300308)" in p2["agent_status"]["thought"]

    # 5. 紧接着用最新 cursor_seq 再轮询 -> 零重复增量
    p3 = client.get(f"/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq={p2['cursor_seq']}&replay_uid={ruid}").json()
    assert p3["feed_items"] == []
    assert p3["bubble_items"] == []
    assert p3["triggered_news"] == []

    # 6. 导播暂停与倍速切换
    c_res = client.post("/api/p/agent_arena/seats/xiaoqiao/spectate/control", json={"paused": True, "pace": "slow"})
    assert c_res.status_code == 200
    assert c_res.json()["control"] == {"spectate_active": True, "paused": True, "pace": "slow"}

    # 7. 全景战役师父锦囊严格隔离实盘：不写入实盘收件箱、不占用实盘每日锦囊额度，按战役交易日独立计额
    lf_res = client.post("/api/p/agent_arena/seats/xiaoqiao/lifeline", json={
        "lifeline_type": "clue_drop",
        "ts_code": "300308.SZ",
        "message": "关注前排承接，勿盲目追高后排",
        "replay_uid": ruid,
    })
    assert lf_res.status_code == 200
    assert lf_res.json()["lifeline"]["remaining"] == 0
    assert lf_res.json()["event"]["mode"] == "replay_campaign"
    assert lf_res.json()["event"]["sim_uid"] == ruid

    # 实盘 /state 中的锦囊额度仍为 1/1，实盘 wake_inbox 与漏斗第一幕零污染
    live_st = client.get("/api/p/agent_arena/state?agent_id=xiaoqiao").json()
    assert live_st["lifeline"]["remaining"] == 1
    assert live_st["wake_inbox"] == []
    assert live_st["funnel"]["stage1_wake"] == []
    hw_st = client.get("/api/p/agent_arena/seats/xiaoqiao/homework").json()
    assert hw_st["coaching"] == []


def test_recent_peer_ops_orders_newest_first_truncates_filters_cancels_dedupes_and_tolerates_bad_qty() -> None:
    from app.plugins.agent_arena.spectate import _recent_peer_ops

    def ev(et: str, sim_time: str, payload: dict[str, Any], *, mode: str = "replay_campaign", uid: str = "ruid") -> dict[str, Any]:
        return {"event_type": et, "mode": mode, "sim_uid": uid, "sim_time": sim_time, "trade_date": "20261201", "payload": payload}

    events = [
        ev("ORDER_SUBMIT", "09:31:00", {"ts_code": "300308.SZ", "side": "BUY", "qty": 100, "price": 10.0, "order_id": "o1", "thesis": "first"}),
        ev("ORDER_CANCEL", "09:32:00", {"ts_code": "300308.SZ", "side": "BUY", "order_id": "o1"}),
        ev("ORDER_SUBMIT", "09:33:00", {"ts_code": "300308.SZ", "side": "SELL", "qty": "bad", "price": 11.0, "order_id": "o2", "thesis": "sell one"}),
        ev("ORDER_FILL", "09:34:00", {"ts_code": "300308.SZ", "side": "SELL", "order_id": "o2", "execution": {"side": "SELL", "price": 11.2, "qty": 50}}),
        ev("ORDER_SUBMIT", "09:35:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 200, "price": 20.0, "order_id": "o3", "kind": "order_cancel", "thesis": "cancelled"}),
        ev("ORDER_SUBMIT", "09:36:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 200, "price": 20.0, "order_id": "o4", "thesis": "buy four"}),
        ev("ORDER_SUBMIT", "09:37:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 100, "price": 21.0, "order_id": "o5", "thesis": "buy five"}),
        ev("ORDER_SUBMIT", "09:38:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 100, "price": 22.0, "order_id": "o6", "thesis": "buy six"}),
        ev("ORDER_SUBMIT", "09:39:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 100, "price": 23.0, "order_id": "o7", "thesis": "buy seven"}),
        ev("ORDER_SUBMIT", "09:40:00", {"ts_code": "300502.SZ", "side": "BUY", "qty": 100, "price": 24.0, "order_id": "o8", "thesis": "buy eight"}),
        ev("ORDER_SUBMIT", "09:41:00", {"ts_code": "600519.SH", "side": "BUY", "qty": "oops", "price": 5.0, "order_id": "o9", "thesis": "bad qty"}),
        ev("ORDER_SUBMIT", "09:42:00", {"ts_code": "600519.SH", "side": "BUY", "qty": 1, "price": 6.0, "order_id": "x1", "thesis": "other mode"}, mode="live_paper", uid="other"),
    ]
    names = {"300308.SZ": "中际旭创", "300502.SZ": "新易盛"}
    top = _recent_peer_ops(events, "ruid", None, names, limit=4)
    assert [o["sim_time"] for o in top] == ["09:41", "09:40", "09:39", "09:38"]
    assert top[0]["qty"] == 0 and top[0]["ts_code"] == "600519.SH"
    assert all(o["side"] == "BUY" for o in top)

    all_ops = _recent_peer_ops(events, "ruid", None, names, limit=10)
    assert [o["sim_time"] for o in all_ops] == ["09:41", "09:40", "09:39", "09:38", "09:37", "09:36", "09:34", "09:31"]
    assert len([o for o in all_ops if o["sim_time"] == "09:35"]) == 0  # kind=order_cancel filtered
    assert all(o["sim_time"] not in ("09:32", "09:33") for o in all_ops)  # ORDER_CANCEL event & deduped submit filtered
    sell = next(o for o in all_ops if o["side"] == "SELL")
    assert sell["sim_time"] == "09:34" and sell["qty"] == 50 and sell["price"] == 11.2
    assert "中际旭创" in sell["reason"]
    assert all(o["ts_code"] != "600519.SH" or o["sim_time"] == "09:41" for o in all_ops)


def test_list_peer_active_replays_isolates_broken_seat_and_marks_blind_mode(tmp_path: Path, monkeypatch: Any) -> None:
    from app.plugins.agent_arena import spectate

    class _StubStore:
        def list_seats(self) -> list[dict[str, Any]]:
            return [
                {"agent_id": "bad", "name": "坏席", "active_replay_uid": "u_bad"},
                {"agent_id": "good", "name": "好席", "active_replay_uid": "u_good", "chibi_skin": "whale"},
            ]

        def load_replay_campaigns(self, aid: str) -> dict[str, Any]:
            return {"campaigns": {"u_bad": {"status": "ACTIVE"}, "u_good": {
                "status": "ACTIVE", "blind_mode": True,
                "blind_spec": {"enabled": True, "alias_to_code": {"STK-A": "300308.SZ"}, "code_to_name": {"300308.SZ": "中际旭创"}},
            }}}

        def read_events(self, aid: str, limit: int = 80) -> list[dict[str, Any]]:
            if aid == "good":
                return [{"event_type": "ORDER_SUBMIT", "mode": "replay_campaign", "sim_uid": "u_good", "sim_time": "09:35:00", "payload": {"ts_code": "300308.SZ", "side": "SELL", "qty": "oops", "price": 12.5, "thesis": "STK-A 冲高卖出"}}]
            return []

    def fake_sess(ruid: str, sim_dir: Path, stock_names: dict[str, str], *, agent_name: str = "AI") -> dict[str, Any]:
        if ruid == "u_bad":
            raise RuntimeError("broken seat")
        return {"day_index": 2, "campaign_days": 5, "as_of_time": "10:00:00", "return_pct": 1.5, "day_pnl_pct": 0.3,
                "equity": 102000.0, "cash": 30000.0, "frozen_cash": 5000.0, "initial_cash": 100000.0, "market_value": 67000.0,
                "positions": [], "cond_orders": [], "pending_orders": []}

    monkeypatch.setattr(spectate, "build_sim_session_for_shell", fake_sess)
    peers = spectate._list_peer_active_replays(_StubStore(), tmp_path, {"300308.SZ": "中际旭创"})
    assert [p["agent_id"] for p in peers] == ["good"]
    p = peers[0]
    assert p["blind_mode"] is True
    assert p["equity"] == 102000.0 and p["frozen_cash"] == 5000.0
    assert p["recent_ops"][0]["side"] == "SELL"
    assert p["recent_ops"][0]["qty"] == 0
    assert "中际旭创" in p["recent_ops"][0]["reason"]

    # 同行头顶气泡栈来源：最近动态带席位署名、盲测还原口径与稳定去重键
    bubs = p["recent_bubbles"]
    assert len(bubs) == 1
    b = bubs[0]
    assert b["agent_id"] == "good" and b["agent_name"] == "好席"
    assert b["chibi_skin"] == "whale" and b["theme_color"] == ""
    assert b["seq"].startswith("pb_")
    assert b["kind"] == "果断卖出" and b["tone"] == "down" and b["icon"] == "📤"
    assert b["ts_code"] == "300308.SZ" and b["stock_name"] == "中际旭创"
    assert b["sim_time"] == "09:35"
    assert "中际旭创" in b["detail"] and "STK-" not in b["detail"]
    assert b["blind_translated"] is True and b["is_peer"] is True
    assert spectate._list_peer_active_replays(_StubStore(), tmp_path, {"300308.SZ": "中际旭创"})[0]["recent_bubbles"][0]["seq"] == b["seq"]


def test_poll_spectate_aggregates_peer_recent_bubbles_with_composite_dedupe_and_blind_restore(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    seats = {"xiaoqiao": ("小乔", "whale"), "zhixia": ("知夏", "gemini"), "broken": ("坏席", "")}
    for aid, (nm, skin) in seats.items():
        r = client.post("/api/p/agent_arena/seats", json={"agent_id": aid, "name": nm, "style_profile": "short_term", "chibi_skin": skin})
        assert r.status_code == 200

    reg_path = arena_dir / "registry.json"
    reg_doc = json.loads(reg_path.read_text(encoding="utf-8"))
    ruids = {"xiaoqiao": "tm_xq_b1", "zhixia": "tm_zx_b1", "broken": "tm_broken_b1"}
    for aid, ruid in ruids.items():
        reg_doc["agents"][aid]["active_replay_uid"] = ruid
        reg_doc["agents"][aid]["replay_uids"] = [ruid]
    reg_path.write_text(json.dumps(reg_doc, ensure_ascii=False), encoding="utf-8")

    blind_spec = {
        "enabled": True, "price_scale": 1.0,
        "alias_to_code": {"STK-A": "300308.SZ", "STK-B": "300502.SZ"},
        "code_to_name": {"300308.SZ": "中际旭创", "300502.SZ": "新易盛"},
    }
    for ruid in ("tm_xq_b1", "tm_zx_b1"):
        u_dir = sim_dir / "universes" / ruid
        u_dir.mkdir(parents=True, exist_ok=True)
        (u_dir / "state.json").write_text(json.dumps({
            "uid": ruid, "name": ruid, "mode": "tm_campaign", "initial_cash": 100000.0, "cash": 50000.0,
            "trade_date": "20261201", "sim_time": "09:45:00", "positions": {},
            "meta": {"replay": {"day_index": 1, "campaign_days": 3}},
        }, ensure_ascii=False), encoding="utf-8")
    for aid, cdoc in (
        ("xiaoqiao", {"status": "ACTIVE"}),
        ("zhixia", {"status": "ACTIVE", "blind_mode": True, "blind_spec": blind_spec}),
        ("broken", {"status": "ACTIVE"}),
    ):
        p = arena_dir / "agents" / aid / "replay_campaigns.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"schema_version": 1, "agent_id": aid, "campaigns": {ruids[aid]: cdoc}}, ensure_ascii=False), encoding="utf-8")

    def ev(aid: str, sim_time: str, et: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"ts": "2026-12-18 10:00:00", "trade_date": "20261201", "sim_time": sim_time, "agent_id": aid,
                "sim_uid": ruids[aid], "mode": "replay_campaign", "session_epoch": 1, "event_type": et, "payload": payload}

    xq_events = [
        ev("xiaoqiao", "09:31:00", "TOOL_SCAN", {"tool": "get_market_overview", "thought": "先看大盘"}),
        ev("xiaoqiao", "09:42:00", "ORDER_SUBMIT", {"ts_code": "300502.SZ", "side": "BUY", "qty": 100, "price": 20.0, "thesis": "新易盛放量突破先试错", "thought": "新易盛放量突破"}),
    ]
    zx_events = [
        ev("zhixia", "09:30:00", "TOOL_SCAN", {"tool": "replay_step", "notice": "推进至 09:30", "thought": "STK-A 盘口承接强，先盯主线"}),
        ev("zhixia", "09:36:00", "ORDER_SUBMIT", {"ts_code": "300308.SZ", "side": "BUY", "qty": 200, "price": 110.0, "stop_loss_1r": 103.5, "thesis": "STK-A 放量突破，比 STK-B 更强"}),
        ev("zhixia", "09:44:00", "ORDER_SUBMIT", {"ts_code": "300502.SZ", "side": "SELL", "qty": 100, "price": 120.5, "thesis": "STK-B 冲高兑现"}),
    ]
    for aid, rows in (("xiaoqiao", xq_events), ("zhixia", zx_events)):
        with open(arena_dir / "agents" / aid / "events.jsonl", "w", encoding="utf-8") as f:
            for e in rows:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")

    p1 = client.get("/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq=1&replay_uid=tm_xq_b1&heartbeat=1").json()
    assert p1["ok"] is True
    items = p1["bubble_items"]
    keys = [f"{b.get('agent_id')}:{b.get('seq')}" for b in items]
    assert len(keys) == len(set(keys)), "bubble_items 不得出现重复的 agent_id:seq 复合键"
    assert all(b.get("agent_id") for b in items)

    own = [b for b in items if b["agent_id"] == "xiaoqiao"]
    assert len(own) == 1 and own[0]["seq"] == 2, "被观战席位的增量气泡保持原样且不被同行列表重复"
    assert own[0]["agent_name"] == "小乔" and own[0]["chibi_skin"] == "whale"

    pzx = next(p for p in p1["peer_active_replays"] if p["agent_id"] == "zhixia")
    peers = [b for b in items if b["agent_id"] == "zhixia"]
    assert [b["kind"] for b in peers] == ["拍板买入", "果断卖出"], "同行最近 2 条动态按旧→新合并入 bubble_items"
    assert all(b["seq"].startswith("pb_") for b in peers)
    assert all(b["agent_name"] == "知夏" and b["chibi_skin"] == "gemini" and b["theme_color"] == pzx["theme_color"] for b in peers)
    buy, sell = peers
    assert buy["tone"] == "up" and buy["icon"] == "🔥" and buy["ts_code"] == "300308.SZ" and buy["stock_name"] == "中际旭创"
    assert "中际旭创" in buy["detail"] and "STK-" not in buy["detail"] and buy["blind_translated"] is True
    assert "委托 ¥110.00" in buy["price_pill"], "盲测同声传译不改变委托价原始展示口径"
    assert sell["tone"] == "down" and sell["icon"] == "📤" and sell["ts_code"] == "300502.SZ" and sell["stock_name"] == "新易盛"
    assert "新易盛" in sell["detail"] and "STK-" not in sell["detail"] and sell["blind_translated"] is True
    assert [b["seq"] for b in pzx["recent_bubbles"]] == [sell["seq"], buy["seq"]], "recent_bubbles 新→旧"
    assert not any(b["agent_id"] == "broken" for b in items), "坏席异常隔离不拖垮全场播报"

    # 重复轮询同一游标：同行动态去重键稳定（前端按 agent_id:seq 抑制重复播报）
    p2 = client.get("/api/p/agent_arena/seats/xiaoqiao/spectate/poll?since_seq=1&replay_uid=tm_xq_b1&heartbeat=1").json()
    assert sorted(b["seq"] for b in p2["bubble_items"] if b["agent_id"] == "zhixia") == sorted(b["seq"] for b in peers)
    p2_keys = [f"{b.get('agent_id')}:{b.get('seq')}" for b in p2["bubble_items"]]
    assert len(p2_keys) == len(set(p2_keys))


def test_peer_bubble_seq_uses_canonical_event_json_and_avoids_same_second_collisions() -> None:
    from app.plugins.agent_arena import spectate_peers as sp

    base = {
        "ts": "2026-12-18 10:00:00", "trade_date": "20261201", "sim_time": "09:35:00",
        "event_type": "ORDER_SUBMIT", "mode": "replay_campaign", "sim_uid": "u1",
        "payload": {"ts_code": "300308.SZ", "side": "BUY", "price": 110.0},
    }
    other_px = {**base, "payload": {**base["payload"], "price": 110.5}}
    assert sp._peer_bubble_seq(base) != sp._peer_bubble_seq(other_px), "同秒同类无 thought 事件不得碰撞"
    reordered = {k: base[k] for k in reversed(list(base))}
    reordered["payload"] = {k: base["payload"][k] for k in reversed(list(base["payload"]))}
    assert sp._peer_bubble_seq(reordered) == sp._peer_bubble_seq(base), "字段顺序不影响去重键"


def test_merge_peer_bubbles_sorts_by_time_and_never_drowns_current_latest() -> None:
    from app.plugins.agent_arena import spectate_peers as sp

    delta = [{"seq": 7, "agent_id": "xq", "trade_date": "20261201", "sim_time": "09:31", "kind": "盘中侦查"}]
    peers = [
        {"agent_id": pid, "recent_bubbles": [
            {"seq": f"{pid}2", "agent_id": pid, "trade_date": "20261201", "sim_time": "09:50", "kind": "盘中侦查"},
            {"seq": f"{pid}1", "agent_id": pid, "trade_date": "20261201", "sim_time": "09:45", "kind": "盘中侦查"},
        ]}
        for pid in ("a", "b", "c")
    ]
    merged = sp.merge_peer_bubbles(delta, peers, "xq", limit=4)
    assert len(merged) == 4
    times = [b["sim_time"] for b in merged]
    assert times == sorted(times), "merged_bubbles 必须按 (trade_date, sim_time, is_current) 排序"
    assert [b["seq"] for b in merged if b["agent_id"] == "xq"] == [7], "本席最新气泡不得被同行截断挤掉"

    tie = sp.merge_peer_bubbles(
        [{"seq": 2, "agent_id": "xq", "trade_date": "20261201", "sim_time": "09:40"}],
        [{"agent_id": "z", "recent_bubbles": [{"seq": 1, "agent_id": "z", "trade_date": "20261201", "sim_time": "09:40"}]}],
        "xq",
    )
    assert [b["agent_id"] for b in tie] == ["z", "xq"], "同一时刻本席排在同行之后"
    same_seq = sp.merge_peer_bubbles(
        [{"seq": 1, "agent_id": "a", "trade_date": "20261201", "sim_time": "09:30"}],
        [{"agent_id": "b", "recent_bubbles": [{"seq": 1, "agent_id": "b", "trade_date": "20261201", "sim_time": "09:31"}]},
         {"agent_id": "a", "recent_bubbles": [{"seq": 1, "agent_id": "a", "trade_date": "20261201", "sim_time": "09:32"}]}],
        "xq",
    )
    assert sorted(f"{b['agent_id']}:{b['seq']}" for b in same_seq) == ["a:1", "b:1"]


def test_peer_snapshot_frozen_cash_tolerates_non_numeric_state(tmp_path: Path) -> None:
    sim_dir = tmp_path / "sim"
    u_dir = sim_dir / "universes" / "u_bad_fc"
    u_dir.mkdir(parents=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": "u_bad_fc", "name": "脏冻结", "mode": "tm_campaign", "initial_cash": 100000.0,
        "cash": "not-a-number", "frozen_cash": "oops", "trade_date": "20261201", "sim_time": "09:45:00",
        "positions": {}, "meta": {"replay": {"day_index": 1, "campaign_days": 3}},
    }, ensure_ascii=False), encoding="utf-8")
    from app.plugins.agent_arena.spectate import build_sim_session_for_shell

    sess = build_sim_session_for_shell("u_bad_fc", sim_dir, {})
    assert sess is not None
    assert sess["frozen_cash"] == 0.0
    assert sess["cash"] == 100000.0
