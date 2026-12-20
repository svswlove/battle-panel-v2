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
