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
    assert len(p2["triggered_news"]) == 1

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
