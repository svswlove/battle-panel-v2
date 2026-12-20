# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_s3b_visual_and_kline_marks.py · 面板侧战袍主题色、像素头像与多宠同图 K 线买卖点/止损线单测。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register


class _FakeCtx:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.config = {"mcp_port": 8819}
        self.quotes = None


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def test_seat_profile_and_multi_pet_kline_marks_live_and_replay(tmp_path: Path) -> None:
    arena_dir = tmp_path / "arena"
    sim_dir = tmp_path / "sim"
    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)

    # 1. 招募两只宠物：主题色自动防碰撞，且支持 /profile 更新像素头像与战袍色
    r1 = client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_one", "name": "小乔", "theme_color": "amber"}).json()
    r2 = client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_two", "name": "周瑜", "theme_color": "amber"}).json()
    assert r1["ok"] and r1["seat"]["theme_color"] == "amber"
    assert r2["ok"] and r2["seat"]["theme_color"] != "amber"

    # 试图撞色改为 amber 应返回 400
    clash = client.post("/api/p/agent_arena/seats/pet_two/profile", json={"theme_color": "amber"})
    assert clash.status_code == 400

    ok_prof = client.post("/api/p/agent_arena/seats/pet_two/profile", json={"theme_color": "cyan", "avatar": "pixel_dragon"})
    assert ok_prof.status_code == 200 and ok_prof.json()["seat"]["theme_color"] == "cyan"

    # 2. 日常实盘模拟（live_paper）：两只宠物不在竞技场回放时，在各自日常账本交易同一只 300308.SZ
    _write_json(sim_dir / "universes" / "arena_pet_one" / "state.json", {
        "uid": "arena_pet_one", "cash": 40000.0,
        "positions": {"300308.SZ": {"qty": 1000, "avg_cost": 61.2, "last_price": 64.5, "stop_loss_1r": 58.5}},
    })
    _write_jsonl(sim_dir / "universes" / "arena_pet_one" / "executions.jsonl", [
        {"ts_code": "300308.SZ", "side": "BUY", "price": 61.2, "qty": 1000, "trade_date": "20261217", "sim_time": "09:35"},
    ])
    _write_jsonl(arena_dir / "agents" / "pet_one" / "events.jsonl", [
        {"ts": "2026-12-17 09:35:00", "trade_date": "20261217", "sim_time": "09:35:00", "agent_id": "pet_one", "sim_uid": "arena_pet_one", "mode": "live_paper", "event_type": "ORDER_SUBMIT", "payload": {"ts_code": "300308.SZ", "side": "BUY", "price": 61.2, "qty": 1000, "stop_loss_1r": 58.5, "horizon": "3d", "thesis": "算力光模块龙头放量突破"}},
    ])

    _write_json(sim_dir / "universes" / "arena_pet_two" / "state.json", {"uid": "arena_pet_two", "cash": 105000.0, "positions": {}})
    _write_jsonl(sim_dir / "universes" / "arena_pet_two" / "executions.jsonl", [
        {"ts_code": "300308.SZ", "side": "SELL", "price": 64.0, "qty": 800, "trade_date": "20261217", "sim_time": "14:42"},
    ])
    _write_jsonl(arena_dir / "agents" / "pet_two" / "events.jsonl", [
        {"ts": "2026-12-17 14:42:00", "trade_date": "20261217", "sim_time": "14:42:00", "agent_id": "pet_two", "sim_uid": "arena_pet_two", "mode": "live_paper", "event_type": "ORDER_SUBMIT", "payload": {"ts_code": "300308.SZ", "side": "SELL", "price": 64.0, "qty": 800, "stop_loss_1r": 60.0, "horizon": "1d", "thesis": "尾盘兑现冲高筹码"}},
    ])

    live_res = client.get("/api/p/agent_arena/kline_marks?code=300308.SZ").json()
    assert live_res["ok"] and live_res["mode"] == "live_paper"
    assert len(live_res["marks"]) == 2
    by_agent = {m["agent_id"]: m for m in live_res["marks"]}
    assert by_agent["pet_one"]["theme_color"] == "amber" and by_agent["pet_one"]["side"] == "BUY" and "光模块" in by_agent["pet_one"]["thesis"]
    assert by_agent["pet_two"]["theme_color"] == "cyan" and by_agent["pet_two"]["side"] == "SELL"
    assert len(live_res["stop_lines"]) == 1 and live_res["stop_lines"][0]["stop_loss_1r"] == 58.5

    # 3. 同题回放战役（replay_campaign）：因果截断防未来剧透 + 盲测代号同声传译
    _write_json(arena_dir / "agents" / "pet_one" / "replay_campaigns.json", {
        "schema_version": 1, "agent_id": "pet_one",
        "campaigns": {
            "rep_p1": {
                "replay_uid": "rep_p1", "status": "ACTIVE", "start_date": "20250924", "blind_mode": True,
                "blind_spec": {"enabled": True, "alias_to_code": {"STK-ALPHA": "300308.SZ"}, "code_to_name": {"300308.SZ": "中际旭创"}},
            }
        },
    })
    _write_json(arena_dir / "agents" / "pet_two" / "replay_campaigns.json", {
        "schema_version": 1, "agent_id": "pet_two",
        "campaigns": {"rep_p2": {"replay_uid": "rep_p2", "status": "ACTIVE", "start_date": "20250924", "blind_mode": False}},
    })
    _write_json(sim_dir / "universes" / "rep_p1" / "state.json", {
        "uid": "rep_p1", "trade_date": "20250925", "sim_time": "10:30",
        "meta": {"replay": {"start_date": "20250924"}},
        "positions": {"300308.SZ": {"qty": 500, "avg_cost": 55.0, "stop_loss_1r": 52.0}},
    })
    _write_jsonl(sim_dir / "universes" / "rep_p1" / "executions.jsonl", [
        {"ts_code": "300308.SZ", "side": "BUY", "price": 55.0, "qty": 500, "trade_date": "20250925", "sim_time": "09:45", "thesis": "STK-ALPHA 竞价弱转强"},
        {"ts_code": "300308.SZ", "side": "SELL", "price": 59.0, "qty": 500, "trade_date": "20250926", "sim_time": "11:00", "thesis": "未来次日卖单不应剧透"},
    ])
    _write_json(sim_dir / "universes" / "rep_p2" / "state.json", {
        "uid": "rep_p2", "trade_date": "20250925", "sim_time": "10:15",
        "meta": {"replay": {"start_date": "20250924"}}, "positions": {},
    })
    _write_jsonl(sim_dir / "universes" / "rep_p2" / "executions.jsonl", [
        {"ts_code": "300308.SZ", "side": "SELL", "price": 55.2, "qty": 600, "trade_date": "20250925", "sim_time": "10:10", "thesis": "早盘逢高换手落袋"},
    ])

    rep_res = client.get("/api/p/agent_arena/kline_marks?code=300308.SZ&replay_uid=rep_p1").json()
    assert rep_res["ok"] and rep_res["mode"] == "replay_campaign"
    # 20250926 的未来卖单必须被严格过滤，仅剩 20250925 10:30 前的两宠交火成交！
    assert len(rep_res["marks"]) == 2
    p1_mk = next(m for m in rep_res["marks"] if m["agent_id"] == "pet_one")
    assert "中际旭创" in p1_mk["thesis"] and "STK-ALPHA" not in p1_mk["thesis"]
