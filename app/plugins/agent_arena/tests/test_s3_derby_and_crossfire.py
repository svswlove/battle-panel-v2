# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_s3_derby_and_crossfire.py · S3 首期多宠净值赛马跑道、同票交火警报与多席位同题擂台隔离单测（零 create_app）。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register
from app.plugins.agent_arena.store import ArenaPluginStore, atomic_write_json_file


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
        return {
            "date": "2026-12-18",
            "names": {
                "000001": "平安银行",
                "600519": "贵州茅台",
                "300308": "中际旭创",
                "300750": "宁德时代",
            },
        }


def _seed_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    rows = [
        ("000001.SH", "20261210", 2990.0, 3000.0),
        ("000001.SH", "20261214", 3010.0, 3030.0),
        ("000001.SH", "20261217", 3040.0, 3060.0),
        ("880008.SH", "20261210", 995.0, 1000.0),
        ("880008.SH", "20261214", 1010.0, 1020.0),
        ("880008.SH", "20261217", 1030.0, 1040.0),
        ("000001.SH", "20251120", 3200.0, 3210.0),
        ("000001.SH", "20251121", 3210.0, 3242.1),
        ("880008.SH", "20251120", 1100.0, 1100.0),
        ("880008.SH", "20251121", 1105.0, 1122.0),
        ("600519.SH", "20261210", 98.0, 100.0),
        ("600519.SH", "20261217", 108.0, 110.0),
        ("300308.SZ", "20261214", 395.0, 400.0),
        ("300308.SZ", "20261217", 435.0, 440.0),
        ("300308.SZ", "20251120", 198.0, 200.0),
        ("300308.SZ", "20251121", 215.0, 220.0),
        ("000001.SZ", "20261214", 9.9, 10.0),
        ("000001.SZ", "20261217", 10.1, 10.4),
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


def test_live_derby_track_risk_divergence_and_four_crossfires(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "alpha_cat", "name": "猛虎游资猫", "style_profile": "short_term"})
    client.post("/api/p/agent_arena/seats", json={"agent_id": "beta_turtle", "name": "玄武价投龟", "style_profile": "value"})

    store = ArenaPluginStore(base_dir=arena_dir)
    s_alpha = store.get_seat("alpha_cat")
    s_beta = store.get_seat("beta_turtle")
    assert s_alpha is not None and s_beta is not None

    # 为 alpha_cat 写入自报风控契约 (单票<=45%)
    soul_a = store.load_soul_capsule("alpha_cat")
    soul_a["risk_contract"] = {"max_single_pct": 45.0, "max_total_pct": 95.0, "max_1r_pct": 7.0}
    atomic_write_json_file(store.soul_capsule_path("alpha_cat"), soul_a, indent=2)

    # 实盘宇宙账本（两人同持 000001.SZ 且止损位错位：9.6 vs 9.1）
    u_a = sim_dir / "universes" / "arena_alpha_cat"
    u_b = sim_dir / "universes" / "arena_beta_turtle"
    u_a.mkdir(parents=True)
    u_b.mkdir(parents=True)
    (u_a / "state.json").write_text(json.dumps({
        "uid": "arena_alpha_cat", "initial_cash": 100000.0, "cash": 97600.0, "trade_date": "20261217",
        "positions": {
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 10.4, "stop_loss_1r": 9.6},
        },
        "equity_curve": [
            {"date": "20261210", "equity": 100000.0},
            {"date": "20261214", "equity": 103500.0},
            {"date": "20261217", "equity": 108000.0},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    (u_b / "state.json").write_text(json.dumps({
        "uid": "arena_beta_turtle", "initial_cash": 100000.0, "cash": 90600.0, "trade_date": "20261217",
        "positions": {
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 10.4, "stop_loss_1r": 9.1},
        },
        "equity_curve": [
            {"date": "20261214", "equity": 100000.0},
            {"date": "20261217", "equity": 101000.0},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    # 哨兵撞车：两宠均蹲守 300750.SZ
    atomic_write_json_file(store.wake_rules_path("alpha_cat"), {"rules": [{"id": "r1", "type": "price_above", "ts_code": "300750.SZ", "enabled": True, "note": "突破放量打板"}]}, indent=2)
    atomic_write_json_file(store.wake_rules_path("beta_turtle"), {"rules": [{"id": "r2", "type": "pct_change", "ts_code": "300750.SZ", "enabled": True, "note": "回踩企稳低吸"}]}, indent=2)

    # 交易事件：
    # 1) 反手对狙：20261210 alpha 买 600519.SH @ 100，beta 卖 600519.SH @ 100（后续涨至 110，买方胜 +10%）
    # 2) 弃子打脸：20261214 beta 买 000001.SZ 时淘汰 300308.SZ，alpha 却重仓买 300308.SZ @ 400（后续涨至 440，买方打脸 +10%）
    store.append_event(s_alpha, "ORDER_SUBMIT", {"ts_code": "600519.SH", "side": "BUY", "price": 100.0, "stop_loss_1r": 94.0, "thesis": "放量企稳反转"}, trade_date="20261210", sim_time="10:05:00")
    store.append_event(s_beta, "ORDER_SUBMIT", {"ts_code": "600519.SH", "side": "SELL", "price": 100.0, "thesis": "触及估值上沿止盈"}, trade_date="20261210", sim_time="10:12:00")
    store.append_event(s_beta, "ORDER_SUBMIT", {
        "ts_code": "000001.SZ", "side": "BUY", "price": 10.0, "stop_loss_1r": 9.1,
        "thesis": "低市净率安全垫",
        "rejected_candidates": [{"ts_code": "300308.SZ", "reason": "短期涨幅过大怕追高站岗"}],
    }, trade_date="20261214", sim_time="09:45:00")
    store.append_event(s_alpha, "ORDER_SUBMIT", {
        "ts_code": "300308.SZ", "side": "BUY", "price": 400.0, "stop_loss_1r": 376.0,
        "thesis": "算力主线核心龙头分歧转一致",
        "rejected_candidates": [{"ts_code": "300750.SZ", "reason": "弹性不及算力前排"}],
    }, trade_date="20261214", sim_time="10:00:00")

    r_state = client.get("/api/p/agent_arena/state")
    assert r_state.status_code == 200
    brief = r_state.json()["derby_brief"]
    assert brief["seat_count"] == 2
    assert brief["crossfire_count"] == 4

    resp = client.get("/api/p/agent_arena/derby?scope=live")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["seat_count"] == 2
    assert body["diversity"]["status"] == "diverse"
    assert "45%" in body["diversity"]["summary"]

    # 赛马轨道：统一对齐 3 个日期节点 + 双基准兔子
    track = body["track"]
    assert track["available"] is True
    assert track["dates"] == ["20261210", "20261214", "20261217"]
    assert track["sh_latest_pct"] == 2.0
    assert track["alla_latest_pct"] == 4.0
    assert len(track["series"]) == 2
    # beta_turtle 1214 才入场，1210 起点补 0.0%
    beta_tr = next(s for s in track["series"] if s["agent_id"] == "beta_turtle")
    assert beta_tr["returns"] == [0.0, 0.0, 1.0]

    # 龙虎榜排名：alpha_cat (+8.0%) 第 1，beta_turtle (+1.0%) 第 2
    board = body["leaderboard"]
    assert [b["agent_id"] for b in board] == ["alpha_cat", "beta_turtle"]
    assert board[0]["rank"] == 1 and board[0]["return_pct"] == 8.0 and board[0]["excess_vs_sh_pct"] == 6.0
    assert board[0]["risk_contract"]["declared"] is True
    assert board[0]["risk_contract"]["max_single_pct"] == 45.0

    # 四类交火全部命中且行情裁判准确
    cf = body["crossfire"]
    assert cf["summary"] == {"total": 4, "head_on": 1, "reject_slap": 1, "co_hold": 1, "sentinel_clash": 1}
    by_cat = {it["category"]: it for it in cf["items"]}
    assert "买方胜" in by_cat["head_on"]["verdict_badge"]
    assert by_cat["head_on"]["post_ret_pct"] == 10.0
    assert "买方打脸" in by_cat["reject_slap"]["verdict_badge"]
    assert by_cat["reject_slap"]["post_ret_pct"] == 10.0
    assert "防线错位" in by_cat["co_hold"]["verdict_badge"]
    assert by_cat["sentinel_clash"]["ts_code"] == "300750.SZ"


def test_campaign_derby_blind_translation_batch_prompts_and_peer_replays(tmp_path: Path) -> None:
    client, arena_dir, sim_dir = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_one", "name": "一号猎手", "style_profile": "balanced"})
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_two", "name": "二号猎手", "style_profile": "balanced"})

    # 1. 测试一键签发同题多宠开考提示词
    r_batch = client.post("/api/p/agent_arena/derby/campaign_prompts", json={
        "start_date": "20251120",
        "campaign_days": 5,
        "initial_cash": 100000,
        "blind_mode": True,
        "title": "冰点反核双宠擂台",
        "notify_inbox": True,
    })
    assert r_batch.status_code == 200
    batch = r_batch.json()
    assert batch["count"] == 2
    assert all("replay_start" in it["exam_prompt"] and it["notified_inbox"] is True for it in batch["items"])

    # 2. 模拟两只宠物各自启动独立盲测战役（同起始日 20251120，各自随机盲测代号不同：STK-A vs STK-Z 均映射至 300308.SZ）
    store = ArenaPluginStore(base_dir=arena_dir)
    uid1, uid2 = "tm_arena_pet1", "tm_arena_pet2"
    for aid, uid, eq2, alias in (("pet_one", uid1, 109000.0, "STK-A"), ("pet_two", uid2, 98000.0, "STK-Z")):
        u_dir = sim_dir / "universes" / uid
        u_dir.mkdir(parents=True)
        (u_dir / "state.json").write_text(json.dumps({
            "uid": uid, "name": "冰点反核双宠擂台", "mode": "tm_campaign",
            "initial_cash": 100000.0, "cash": eq2, "trade_date": "20251121", "sim_time": "10:30:00",
            "positions": {},
            "meta": {"replay": {"start_date": "20251120", "day_index": 2, "campaign_days": 5, "day_history": [{"day_index": 1, "trade_date": "20251120", "end_equity": 100000.0, "revealed": True}]}},
        }, ensure_ascii=False), encoding="utf-8")
        atomic_write_json_file(store.replay_campaigns_path(aid), {
            "schema_version": 1, "agent_id": aid,
            "campaigns": {
                uid: {
                    "replay_uid": uid, "name": "冰点反核双宠擂台", "status": "ACTIVE",
                    "blind_mode": True, "start_date": "20251120", "trade_date": "20251121",
                    "day_index": 2, "campaign_days": 5, "initial_cash": 100000.0,
                    "blind_spec": {"enabled": True, "alias_to_code": {alias: "300308.SZ"}, "code_to_name": {"300308.SZ": "中际旭创"}},
                },
            },
        }, indent=2)
    reg = json.loads(store.registry_path.read_text(encoding="utf-8"))
    reg["agents"]["pet_one"]["active_replay_uid"] = uid1
    reg["agents"]["pet_two"]["active_replay_uid"] = uid2
    atomic_write_json_file(store.registry_path, reg, indent=2)

    s1, s2 = store.get_seat("pet_one"), store.get_seat("pet_two")
    assert s1 and s2
    store.append_event(s1, "ORDER_SUBMIT", {"ts_code": "300308.SZ", "side": "BUY", "price": 200.0, "thesis": "确认 STK-A 率先反核领涨"}, mode="replay_campaign", sim_uid=uid1, trade_date="20251120", sim_time="09:45:00")
    store.append_event(s2, "CANDIDATE_REJECT", {"ts_code": "300308.SZ", "reason": "担心 STK-Z 冲高回落先放弃"}, mode="replay_campaign", sim_uid=uid2, trade_date="20251120", sim_time="09:40:00")

    # 3. 验证同题战役擂台：自动归入 20251120 窗口 + 同质化风控预警 + 跨随机盲测罩识别弃子打脸并同声传译真实股名
    r_camp = client.get("/api/p/agent_arena/derby?scope=campaign")
    assert r_camp.status_code == 200
    cbody = r_camp.json()
    assert cbody["selected_window"] == "20251120"
    assert cbody["campaign_windows"][0]["seat_count"] == 2
    assert cbody["diversity"]["homogenized"] is True
    assert [b["agent_id"] for b in cbody["leaderboard"]] == ["pet_one", "pet_two"]
    assert cbody["crossfire"]["summary"]["reject_slap"] == 1
    slap = cbody["crossfire"]["items"][0]
    assert "中际旭创(300308)" in slap["sides"][0]["reason"]
    assert "中际旭创(300308)" in slap["sides"][1]["reason"]
    assert "STK-" not in slap["sides"][0]["reason"]

    # 4. 验证全屏观战轮询返回 peer_active_replays 支持导播台秒切视角
    r_poll = client.get(f"/api/p/agent_arena/seats/pet_one/spectate/poll?since_seq=-1&replay_uid={uid1}")
    assert r_poll.status_code == 200
    peers = r_poll.json()["peer_active_replays"]
    assert len(peers) == 2
    assert {p["agent_id"] for p in peers} == {"pet_one", "pet_two"}


def test_campaign_prompts_manual_start_date_beats_preset(tmp_path: Path) -> None:
    """手填 start_date 与遗留默认 preset_id 同时到达时，start_date 必须优先下发，不得被预设静默覆盖。"""
    client, _, _ = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "pet_manual", "name": "手填日期猫", "style_profile": "balanced"})

    r_both = client.post("/api/p/agent_arena/derby/campaign_prompts", json={
        "preset_id": "ff_recent_5d",
        "start_date": "20261118",
        "campaign_days": 5,
        "initial_cash": 100000,
        "title": "手填日期战役",
    })
    assert r_both.status_code == 200
    prompt = r_both.json()["items"][0]["exam_prompt"]
    assert 'start_date="20261118"' in prompt
    assert "preset_id=" not in prompt

    # 未填 start_date 时，预设仍作为唯一口径下发
    r_preset_only = client.post("/api/p/agent_arena/derby/campaign_prompts", json={
        "preset_id": "ff_recent_5d",
        "start_date": "",
        "campaign_days": 5,
        "initial_cash": 100000,
    })
    assert r_preset_only.status_code == 200
    preset_prompt = r_preset_only.json()["items"][0]["exam_prompt"]
    assert 'preset_id="ff_recent_5d"' in preset_prompt
    assert "start_date=" not in preset_prompt
