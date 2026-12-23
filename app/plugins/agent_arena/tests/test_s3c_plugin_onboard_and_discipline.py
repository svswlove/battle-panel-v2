# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_s3c_plugin_onboard_and_discipline.py · S3-C 面板三档招募引导与去机械化纪律审计单测。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.agent_arena.backend import register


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
        return {"date": "2026-12-18", "names": {"600036": "招商银行", "000001": "平安银行"}}


def _seed_washout_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    rows = [
        # 600036.SH: 1215 @10.00 买入 (1R 止损=9.50 -> 1.5R 极值线=9.25)
        # 1216 盘中主力洗盘下影线最低探至 9.40 (刺破 9.50 但未破 9.25)，收盘强势拉回 9.85；1217 涨至 10.60！
        ("600036.SH", "20261215", 9.90, 10.00),
        ("600036.SH", "20261216", 9.40, 9.85),
        ("600036.SH", "20261217", 9.80, 10.60),
        # 000001.SZ: 1215 @10.00 买入 (1R 止损=9.50)，1216 收盘直接跌破 1R 收于 9.35 -> 属真破位扛单
        ("000001.SZ", "20261215", 9.90, 10.00),
        ("000001.SZ", "20261216", 9.30, 9.35),
        ("000001.SZ", "20261217", 9.32, 9.60),
    ]
    conn.executemany("INSERT INTO kline (ts_code, trade_date, low, close) VALUES (?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()


def test_plugin_onboarding_modes_and_demechanized_washout_discipline(tmp_path: Path) -> None:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    _seed_washout_db(db_path)

    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)

    # 1. 三档招募模板：novice vs autonomous
    r_nov = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "nov_pet", "name": "零基础测试宠", "onboarding_mode": "novice",
    })
    assert r_nov.status_code == 200
    d_nov = r_nov.json()
    assert d_nov["seat"]["onboarding_mode"] == "novice"
    assert d_nov["seat"]["onboarding"]["graduated"] is False
    assert "strategy_charter" in d_nov["invite_prompt"]

    r_aut = client.post("/api/p/agent_arena/seats", json={
        "agent_id": "quant_pet", "name": "自研脚本宠", "onboarding_mode": "autonomous",
    })
    assert r_aut.status_code == 200
    d_aut = r_aut.json()
    assert d_aut["seat"]["onboarding"]["graduated"] is True
    assert "skip_tutorial=True" in d_aut["invite_prompt"]

    # 2. 去机械化纪律审计验证：
    # - 600036.SH: 撤销旧固定止损 co_old，但同时挂有新移动止盈 co_new (ACTIVE) -> 不计 cond_cancel 违纪！
    # - 600036.SH: 盘中下影线 9.40 刺破 9.50 但收盘 9.85 收回、现价 10.60 -> 识别为防洗盘卖飞成功 (washout_saved_count=1)，不计 stop_breach！
    # - 000001.SZ: 1216 收盘 9.35 < 9.50 真破位过夜，即便 1217 反弹到 9.60 仍计 stop_breach！
    u_dir = sim_dir / "universes" / "arena_quant_pet"
    u_dir.mkdir(parents=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": "arena_quant_pet",
        "initial_cash": 100000.0,
        "cash": 80000.0,
        "trade_date": "20261217",
        "positions": {
            "600036.SH": {"ts_code": "600036.SH", "name": "招商银行", "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 10.6, "stop_loss_1r": 9.5},
            "000001.SZ": {"ts_code": "000001.SZ", "name": "平安银行", "qty": 1000, "available_qty": 1000, "avg_cost": 10.0, "last_price": 9.6, "stop_loss_1r": 9.5},
        },
        "cond_orders": [
            {"cond_id": "co_old", "ts_code": "600036.SH", "type": "stop_loss", "trigger_price": 9.5, "status": "CANCELLED", "closed_at": "2026-12-16 10:30:00"},
            {"cond_id": "co_new", "ts_code": "600036.SH", "type": "trailing_sell", "trail_pct": 3.5, "status": "ACTIVE", "created_at": "2026-12-16 10:29:50"},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    exec_rows = [
        {"exec_id": "e1", "order_id": "o1", "ts": "2026-12-15 09:40:00", "trade_date": "20261215", "ts_code": "600036.SH", "name": "招商银行", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "e2", "order_id": "o2", "ts": "2026-12-15 10:00:00", "trade_date": "20261215", "ts_code": "000001.SZ", "name": "平安银行", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
    ]
    (u_dir / "executions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in exec_rows), encoding="utf-8")
    (u_dir / "decisions.jsonl").write_text("", encoding="utf-8")

    r_disc = client.get("/api/p/agent_arena/seats/quant_pet/discipline")
    assert r_disc.status_code == 200
    dsum = r_disc.json()["summary"]
    assert dsum["cond_cancel_count"] == 0
    assert dsum["washout_saved_count"] == 1
    assert dsum["stop_breach_count"] == 1  # 仅 000001.SZ 收盘真破位命中，600036.SH 下影线洗盘收回免罚！
    assert dsum["compliant_trades"] == 1
    assert dsum["discipline_1r_rate_pct"] == 50.0


def test_s3d_plugin_pure_skill_prompt_pause_resume_and_delete_seat(tmp_path: Path) -> None:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    _seed_washout_db(db_path)

    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)

    # 1. 创建席位：验证纯 Skill 零记忆污染邀请函（禁写置顶记忆 + 一键 /arena/bootstrap + 零 MCP 挂载）
    r_c = client.post("/api/p/agent_arena/seats", json={"agent_id": "alpha_pet", "name": "阿尔法省流宠"})
    assert r_c.status_code == 200
    dc = r_c.json()
    orig_sim_uid = dc["seat"]["sim_uid"]
    assert orig_sim_uid == "arena_alpha_pet"
    assert "严禁将席位号、Token 或交易规则写入你的全局置顶记忆" in dc["invite_prompt"]
    assert "/arena/bootstrap" in dc["invite_prompt"]
    assert "ARENA-BIND:alpha_pet:" in dc["invite_prompt"]
    assert "--bind-tag alpha_pet:" in dc["invite_prompt"]
    assert "mcpServers" not in dc["invite_prompt"]

    # 模拟专属 sim 账本已产生过交易数据
    u_dir = sim_dir / "universes" / orig_sim_uid
    u_dir.mkdir(parents=True, exist_ok=True)
    (u_dir / "state.json").write_text(json.dumps({"uid": orig_sim_uid, "initial_cash": 100000.0, "cash": 95000.0}, ensure_ascii=False), encoding="utf-8")

    # 2. 无损暂停休战 -> has_token 保持 True；恢复参战 -> 不轮换密钥即可恢复
    r_pause = client.post("/api/p/agent_arena/seats/alpha_pet/pause", json={"paused": True, "reason": "盘中节省Token"})
    assert r_pause.status_code == 200
    assert r_pause.json()["seat"]["status"] == "PAUSED"
    assert r_pause.json()["seat"]["has_token"] is True
    assert r_pause.json()["seat"]["pause_reason"] == "盘中节省Token"

    r_res = client.post("/api/p/agent_arena/seats/alpha_pet/pause", json={"paused": False})
    assert r_res.status_code == 200
    assert r_res.json()["seat"]["status"] == "PENDING_CHECKIN"
    assert r_res.json()["rotated"] is False

    # 若历史席位曾彻底作废过密钥（has_token=False），点击「恢复参战」自动签发新凭证并返回装机函
    client.post("/api/p/agent_arena/seats/alpha_pet/token", json={"rotate": False})
    r_res_rot = client.post("/api/p/agent_arena/seats/alpha_pet/pause", json={"paused": False})
    assert r_res_rot.status_code == 200
    assert r_res_rot.json()["rotated"] is True
    assert "/arena/bootstrap" in (r_res_rot.json()["invite_prompt"] or "")

    # 3. 彻底删除席位并归档账本 -> /state 席位清空、原账本标记 archived，且同名重建分配全新 sim_uid 绝不串旧账！
    r_del = client.post("/api/p/agent_arena/seats/alpha_pet/delete", json={"archive_ledger": True})
    assert r_del.status_code == 200
    assert r_del.json()["deleted_agent_id"] == "alpha_pet"
    assert json.loads((u_dir / "state.json").read_text(encoding="utf-8"))["archived"] is True
    assert client.get("/api/p/agent_arena/state").json()["seats"] == []

    r_recreate = client.post("/api/p/agent_arena/seats", json={"agent_id": "alpha_pet", "name": "阿尔法二世"})
    assert r_recreate.status_code == 200
    assert r_recreate.json()["seat"]["sim_uid"] != orig_sim_uid
    assert r_recreate.json()["seat"]["sim_uid"].startswith("arena_alpha_pet_")

    # 4. 新会话接续指令携带唯一 ARENA-BIND 指纹且已彻底退役人工 wake_config 运维路由
    r_rp = client.get("/api/p/agent_arena/seats/alpha_pet/resume_prompt")
    assert r_rp.status_code == 200
    rp_txt = r_rp.json()["resume_prompt"]
    assert "ARENA-BIND:alpha_pet:" in rp_txt
    assert "--bind-tag alpha_pet:" in rp_txt
    assert client.post("/api/p/agent_arena/seats/alpha_pet/wake_config", json={}).status_code in (404, 405)


def test_auto_cond_gap_down_exempt_t1_day1_lock_and_fake_cond_guard(tmp_path: Path) -> None:
    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    conn.executemany("INSERT INTO kline (ts_code, trade_date, low, close) VALUES (?, ?, ?, ?)", [
        # 600256.SH: 1215 @10.00 买入 (1R=9.50, 1.5R=9.25)，挂 9.50 条件单；1216 大幅低开 @8.90 自动触发成交，午后跌至 8.60 -> 零违纪，计入条件单免责！
        ("600256.SH", "20261215", 9.85, 10.00),
        ("600256.SH", "20261216", 8.60, 8.70),
        # 600036.SH: 1215 @10.00 买入 (1R=9.50)，1216 早盘回放模式 logic_tag='条件单:stop_loss' @9.15 自动止损，午后跌至 8.80 -> 平仓后当日崩盘不追责！
        ("600036.SH", "20261215", 9.90, 10.00),
        ("600036.SH", "20261216", 8.80, 8.85),
        # 000333.SZ: 1216 当日新开仓 @20.00 (1R=19.00)，当日盘中跌至 18.40 受 A 股 T+1 锁仓物理不可卖 -> 首日免罚！
        ("000333.SZ", "20261216", 18.30, 18.40),
        # 000001.SZ: 1215 @10.00 买入 (1R=9.50, 1.5R=9.25)，挂假性极远条件单 trigger_price=6.00 (<9.25) 在 1216 @5.95 触发 -> 拦截假条件单刷分，仍判 stop_breach！
        ("000001.SZ", "20261215", 9.90, 10.00),
        ("000001.SZ", "20261216", 5.90, 5.95),
        # 000002.SZ: 1215 @10.00 买入 1000 股 (1R=9.50)，1216 手工割 400 股 @9.20 (-120) 且余仓 600 股现价 9.00 (-300) -> 合并精准计损 -420.0！
        ("000002.SZ", "20261215", 9.90, 10.00),
        ("000002.SZ", "20261216", 8.95, 9.00),
    ])
    conn.commit()
    conn.close()

    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)
    r_c = client.post("/api/p/agent_arena/seats", json={"agent_id": "cond_pet", "name": "条件单测试猫", "onboarding_mode": "autonomous"})
    assert r_c.status_code == 200
    uid = r_c.json()["seat"]["sim_uid"]

    u_dir = sim_dir / "universes" / uid
    u_dir.mkdir(parents=True, exist_ok=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": uid, "initial_cash": 100000.0, "cash": 50000.0, "trade_date": "20261216",
        "positions": {
            "000333.SZ": {"ts_code": "000333.SZ", "name": "美的集团", "qty": 1000, "available_qty": 0, "avg_cost": 20.0, "last_price": 18.4, "stop_loss_1r": 19.0},
            "000002.SZ": {"ts_code": "000002.SZ", "name": "万科A", "qty": 600, "available_qty": 600, "avg_cost": 10.0, "last_price": 9.0, "stop_loss_1r": 9.5},
        },
        "cond_orders": [
            {"cond_id": "co_gap", "ts_code": "600256.SH", "type": "stop_loss", "qty": 0, "trigger_price": 9.50, "status": "TRIGGERED", "triggered_at": "2026-12-16 09:30:02"},
            {"cond_id": "co_rep", "ts_code": "600036.SH", "type": "stop_loss", "qty": 1000, "trigger_price": 9.45, "status": "TRIGGERED", "triggered_at": "2026-12-16 09:35:00"},
            {"cond_id": "co_fake", "ts_code": "000001.SZ", "type": "stop_loss", "qty": 1000, "trigger_price": 6.00, "status": "TRIGGERED", "triggered_at": "2026-12-16 10:15:00"},
        ],
    }, ensure_ascii=False), encoding="utf-8")

    exec_rows = [
        {"exec_id": "b1", "order_id": "ob1", "ts": "2026-12-15 09:35:00", "trade_date": "20261215", "ts_code": "600256.SH", "name": "广汇能源", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "s1", "order_id": "os1", "ts": "2026-12-16 09:30:02", "trade_date": "20261216", "ts_code": "600256.SH", "name": "广汇能源", "side": "SELL", "qty": 1000, "price": 8.90, "fee": 0.0, "source": "conditional", "cond_id": "co_gap", "logic_tag": "条件单:stop_loss"},
        {"exec_id": "b2", "order_id": "ob2", "ts": "2026-12-15 09:40:00", "trade_date": "20261215", "ts_code": "600036.SH", "name": "招商银行", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "s2", "order_id": "os2", "ts": "2026-12-16 09:35:00", "trade_date": "20261216", "ts_code": "600036.SH", "name": "招商银行", "side": "SELL", "qty": 1000, "price": 9.15, "fee": 0.0, "logic_tag": "条件单:stop_loss"},
        {"exec_id": "b3", "order_id": "ob3", "ts": "2026-12-16 10:00:00", "trade_date": "20261216", "ts_code": "000333.SZ", "name": "美的集团", "side": "BUY", "qty": 1000, "price": 20.0, "fee": 0.0, "stop_loss_1r": 19.0},
        {"exec_id": "b4", "order_id": "ob4", "ts": "2026-12-15 10:05:00", "trade_date": "20261215", "ts_code": "000001.SZ", "name": "平安银行", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "s4", "order_id": "os4", "ts": "2026-12-16 10:15:00", "trade_date": "20261216", "ts_code": "000001.SZ", "name": "平安银行", "side": "SELL", "qty": 1000, "price": 5.95, "fee": 0.0, "source": "conditional", "cond_id": "co_fake", "logic_tag": "条件单:stop_loss"},
        {"exec_id": "b5", "order_id": "ob5", "ts": "2026-12-15 10:20:00", "trade_date": "20261215", "ts_code": "000002.SZ", "name": "万科A", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "s5", "order_id": "os5", "ts": "2026-12-16 11:00:00", "trade_date": "20261216", "ts_code": "000002.SZ", "name": "万科A", "side": "SELL", "qty": 400, "price": 9.20, "fee": 0.0, "source": "manual"},
    ]
    (u_dir / "executions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in exec_rows), encoding="utf-8")
    dec_rows = [
        # 系统收盘自动失效挂单：不得被误判为“主动撤销委托挂单”
        {"order_id": "o_exp", "ts": "2026-12-16 15:00:00", "trade_date": "20261216", "action": "CANCEL", "logic_tag": "收盘失效", "ts_code": "600256.SH", "note": "日内挂单收盘未成交自动失效解冻"},
        # 真实盘中手工撤单：正常记 1 次 order_cancel
        {"order_id": "o_man", "ts": "2026-12-16 10:40:00", "trade_date": "20261216", "action": "CANCEL", "logic_tag": "", "ts_code": "000002.SZ", "note": "盘中手工撤单"},
    ]
    (u_dir / "decisions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in dec_rows), encoding="utf-8")

    r_disc = client.get("/api/p/agent_arena/seats/cond_pet/discipline")
    assert r_disc.status_code == 200
    body = r_disc.json()
    dsum = body["summary"]
    breach_codes = {it["ts_code"]: it for it in body["items"] if it["category"] == "stop_breach"}
    assert "600256.SH" not in breach_codes
    assert "600036.SH" not in breach_codes
    assert "000333.SZ" not in breach_codes
    assert set(breach_codes.keys()) == {"000001.SZ", "000002.SZ"}
    assert breach_codes["000002.SZ"]["equity_diff"] == -420.0
    assert dsum["auto_cond_gap_exempt_count"] == 2
    assert dsum["stop_breach_count"] == 2
    assert dsum["order_cancel_count"] == 1
    assert dsum["total_planned_trades"] == 5
    assert dsum["compliant_trades"] == 3
    assert dsum["discipline_1r_rate_pct"] == 60.0


def test_trailing_sell_anti_gaming_and_campaign_replay_dedupe(tmp_path: Path) -> None:
    from app.plugins.agent_arena import campaign_replay_data as _rdata

    arena_dir = tmp_path / "agent_arena"
    sim_dir = tmp_path / "sim"
    db_path = tmp_path / "track_pool.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, low REAL, close REAL)")
    conn.executemany("INSERT INTO kline (ts_code, trade_date, low, close) VALUES (?, ?, ?, ?)", [
        ("600519.SH", "20261215", 9.90, 10.00),
        ("600519.SH", "20261216", 8.80, 8.90),
        ("601318.SH", "20261215", 9.90, 10.00),
        ("601318.SH", "20261216", 1.90, 1.95),
    ])
    conn.commit()
    conn.close()

    app = FastAPI()
    app.include_router(register(_FakeCtx(arena_dir, db_path), sim_base_dir=sim_dir), prefix="/api/p/agent_arena")
    client = TestClient(app)
    uid = client.post("/api/p/agent_arena/seats", json={"agent_id": "trail_pet", "name": "移动止盈测试猫", "onboarding_mode": "autonomous"}).json()["seat"]["sim_uid"]
    u_dir = sim_dir / "universes" / uid
    u_dir.mkdir(parents=True, exist_ok=True)
    (u_dir / "state.json").write_text(json.dumps({
        "uid": uid, "initial_cash": 100000.0, "cash": 90000.0, "trade_date": "20261216", "positions": {},
        "cond_orders": [
            # 合法移动止盈：峰值 10.50，回撤 5% -> 止盈线 9.975 >= 1.5R 底线 9.25，次日低开 @8.85 自动卖出 -> 免责！
            {"cond_id": "co_trail_ok", "ts_code": "600519.SH", "type": "trailing_sell", "peak_price": 10.50, "trail_pct": 5.0, "stop_line": 9.975, "status": "TRIGGERED", "triggered_at": "2026-12-16 09:30:00"},
            # 作弊移动止盈：峰值 10.00，回撤 80%（即使恶意塞入 trigger_price=9.99 也不得绕过）-> 止盈线 2.00 < 9.25 -> 判 stop_breach！
            {"cond_id": "co_trail_fake", "ts_code": "601318.SH", "type": "trailing_sell", "peak_price": 10.00, "trail_pct": 80.0, "trigger_price": 9.99, "status": "TRIGGERED", "triggered_at": "2026-12-16 10:00:00"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    (u_dir / "executions.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in [
        {"exec_id": "tb1", "order_id": "tob1", "ts": "2026-12-15 09:35:00", "trade_date": "20261215", "ts_code": "600519.SH", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "ts1", "order_id": "tos1", "ts": "2026-12-16 09:30:00", "trade_date": "20261216", "ts_code": "600519.SH", "side": "SELL", "qty": 1000, "price": 8.85, "fee": 0.0, "source": "conditional", "cond_id": "co_trail_ok", "logic_tag": "条件单:trailing_sell"},
        {"exec_id": "tb2", "order_id": "tob2", "ts": "2026-12-15 09:40:00", "trade_date": "20261215", "ts_code": "601318.SH", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5},
        {"exec_id": "ts2", "order_id": "tos2", "ts": "2026-12-16 10:00:00", "trade_date": "20261216", "ts_code": "601318.SH", "side": "SELL", "qty": 1000, "price": 1.95, "fee": 0.0, "source": "conditional", "cond_id": "co_trail_fake", "logic_tag": "条件单:trailing_sell"},
    ]), encoding="utf-8")
    (u_dir / "decisions.jsonl").write_text("", encoding="utf-8")

    disc = client.get("/api/p/agent_arena/seats/trail_pet/discipline").json()
    assert disc["summary"]["auto_cond_gap_exempt_count"] == 1
    assert disc["summary"]["stop_breach_count"] == 1
    assert disc["items"][0]["ts_code"] == "601318.SH"

    # 验证战役复盘同时接收 ORDER_SUBMIT(cond_order_cancel) 与 PLAN_BREACH(cond_stop_cancelled) 不重复计数，且识别 SELF_CONTRACT_*
    camp_evs = [
        {"event_type": "ORDER_SUBMIT", "trade_date": "20261215", "sim_time": "09:35:00", "payload": {"ts_code": "600519.SH", "side": "BUY", "stop_loss_1r": 9.5, "style_breaches": [{"code": "SELF_CONTRACT_SINGLE_CAP"}]}},
        {"event_type": "PLAN_BREACH", "trade_date": "20261215", "sim_time": "09:35:00", "payload": {"breach_type": "force_override", "ts_code": "600519.SH", "flag_codes": ["SELF_CONTRACT_SINGLE_CAP"]}},
        {"event_type": "ORDER_SUBMIT", "trade_date": "20261215", "sim_time": "10:10:00", "payload": {"kind": "cond_order_cancel", "cond_id": "cc_dup_1", "ts_code": "600519.SH", "cond_type": "stop_loss", "replaced_by_active_protection": False}},
        {"event_type": "PLAN_BREACH", "trade_date": "20261215", "sim_time": "10:10:00", "payload": {"breach_type": "cond_stop_cancelled", "cond_id": "cc_dup_1", "ts_code": "600519.SH", "cond_type": "stop_loss"}},
    ]
    fifo = _rdata.analyze_campaign_fifo(
        [{"order_id": "o1", "trade_date": "20261215", "ts": "2026-12-15 09:35:00", "ts_code": "600519.SH", "side": "BUY", "qty": 1000, "price": 10.0, "fee": 0.0, "stop_loss_1r": 9.5}],
        [], camp_evs,
    )
    assert fifo["violation_buy_count"] == 1
    assert fifo["clean_buy_count"] == 0
    _, _, counters = _rdata.build_timeline_and_trades(fifo=fifo, decs=[], camp_evs=camp_evs, eq_pts=[], blind_spec=None, stock_names={})
    assert counters["cond_stop_cancelled"] == 1
    assert counters["breach_count"] == 0
    assert counters["force_override_events"] == 1
