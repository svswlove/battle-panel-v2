# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_pending_invite_lifecycle.py · 网关侧待连接票据两步握手、原子转正与新手关卡资格单测。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from app.plugins.agent_arena.invites import cancel_pending_invite, create_pending_invite, get_pending_invite, refresh_pending_invite
from app.plugins.agent_arena.store import ArenaPluginStore
from tools.agent_arena.auth import ArenaAuthError, ArenaValidationError, AuthManager, verify_token_hash
from tools.agent_arena.invites_gateway import promote_invite_to_seat
from tools.agent_arena.mcp_server import build_http_gateway_app
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage


class _StubPanel:
    def ensure_live_universe(self, uid: str, name: str, *, agent_id: str = "") -> dict[str, Any]:
        return {"uid": uid, "name": name, "agent_id": agent_id}

    def get_universe_detail(self, uid: str, *, sim_session: str | None = None) -> dict[str, Any]:
        return {"universe": {"uid": uid, "cash": 500000.0, "positions": {}}, "positions_list": [], "summary": {}}

    def cancel_order(self, uid: str, order_id: str, *, sim_session: str | None = None) -> dict[str, Any]:
        return {
            "ok": True,
            "status": "CANCELLED",
            "order": {"order_id": order_id, "ts_code": "000938.SZ", "side": "BUY", "qty": 200, "price": 22.0},
            "universe": {"cash": 500000.0, "frozen_cash": 0.0, "pending_orders": []},
        }


def test_pending_invite_bootstrap_then_atomic_checkin_and_onboard(tmp_path: Path) -> None:
    arena_dir = tmp_path / "arena"
    panel_store = ArenaPluginStore(base_dir=arena_dir)
    gw_storage = ArenaStorage(base_dir=arena_dir)
    auth = AuthManager(gw_storage)
    svc = ArenaService(gw_storage, auth, _StubPanel())  # type: ignore[arg-type]
    http_client = TestClient(build_http_gateway_app(svc))

    # 1. 面板签发临时配对票据：正式席位列表为 0
    created = create_pending_invite(panel_store, "nov_cat", "新手橘猫", onboarding_mode="novice", ttl_seconds=600)
    iid = created["invite"]["invite_id"]
    raw_tok = created["token"]
    assert gw_storage.list_seats() == []
    assert panel_store.list_seats() == []

    # 2. 尚未 checkin 前调用业务工具应被明确拒绝，且仍不产生正式席位
    with pytest.raises(ArenaValidationError) as exc_info:
        svc.get_account_state(raw_tok)
    assert exc_info.value.error_code == "invite_not_checked_in"
    assert gw_storage.list_seats() == []

    # 3. 第一步：调用 /arena/bootstrap 拉取 Skill 装备包，仅推进为 BOOTSTRAPPED，绝不提前转正
    r_boot = http_client.post(
        "/arena/bootstrap",
        headers={"Authorization": f"Bearer {raw_tok}"},
        json={"skill_dir": ".agents/skills/agent-arena-nov_cat", "bind_tag": "nov_cat:abc123"},
    )
    assert r_boot.status_code == 200
    assert r_boot.json()["ok"] is True
    assert gw_storage.list_seats() == []
    st_boot = get_pending_invite(panel_store, iid)
    assert st_boot["invite"]["stage"] == "bootstrapped"

    # 4. 第二步：执行 arena_checkin 原子转正，正式增加席位并完整保留新手关卡资格
    ck = svc.arena_checkin(raw_tok, client_type="skill-cli", trading_experience="none")
    assert ck["ok"] is True
    assert ck["status"] == "ONLINE"
    assert ck["session_epoch"] == 1
    assert ck["onboarding"]["graduated"] is False
    assert ck["onboarding"]["status"] == "PENDING"
    assert len(gw_storage.list_seats()) == 1

    # 面板侧轮询票据状态立即感知 CONNECTED 并返回正式 seat
    st_conn = get_pending_invite(panel_store, iid)
    assert st_conn["invite"]["stage"] == "connected"
    assert st_conn["seat"]["agent_id"] == "nov_cat"
    assert st_conn["seat"]["onboarding"]["graduated"] is False

    # 5. 使用同一把凭证无缝进入 4 关新手靶场，不受任何阻断
    ob = svc.arena_onboard(raw_tok, action="start")
    assert ob["ok"] is True
    assert ob["next_stage"] == "drill_order"

    # 6. 验证 cancel_order 事件补全 ts_code/side/qty/price
    svc.cancel_order(raw_tok, session_epoch=1, order_id="ord_test_1", reason="测试撤单")
    evs = gw_storage.read_events("nov_cat")
    cancel_ev = next(e for e in evs if e["event_type"] == "ORDER_SUBMIT" and e["payload"].get("kind") == "order_cancel")
    assert cancel_ev["payload"]["ts_code"] == "000938.SZ"
    assert cancel_ev["payload"]["side"] == "BUY"
    assert cancel_ev["payload"]["qty"] == 200


def test_expired_and_cancelled_invite_rejected_cleanly(tmp_path: Path) -> None:
    arena_dir = tmp_path / "arena"
    panel_store = ArenaPluginStore(base_dir=arena_dir)
    gw_storage = ArenaStorage(base_dir=arena_dir)
    auth = AuthManager(gw_storage)
    svc = ArenaService(gw_storage, auth, _StubPanel())  # type: ignore[arg-type]

    # 取消的票据不能握手
    c1 = create_pending_invite(panel_store, "can_cat", "取消猫")
    cancel_pending_invite(panel_store, c1["invite"]["invite_id"])
    with pytest.raises(ArenaAuthError):
        svc.arena_checkin(c1["token"])
    assert gw_storage.list_seats() == []

    # 过期的票据不能握手
    c2 = create_pending_invite(panel_store, "exp_cat", "过期猫", ttl_seconds=60)
    reg_p = arena_dir / "registry.json"
    reg = json.loads(reg_p.read_text(encoding="utf-8"))
    reg["pending_invites"][c2["invite"]["invite_id"]]["expires_ts"] = time.time() - 10
    reg_p.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ArenaAuthError):
        svc.arena_checkin(c2["token"])
    assert gw_storage.list_seats() == []


def test_promote_revalidates_token_hash_inside_lock(tmp_path: Path) -> None:
    arena_dir = tmp_path / "arena"
    panel_store = ArenaPluginStore(base_dir=arena_dir)
    gw_storage = ArenaStorage(base_dir=arena_dir)
    auth = AuthManager(gw_storage)
    svc = ArenaService(gw_storage, auth, _StubPanel())  # type: ignore[arg-type]

    created = create_pending_invite(panel_store, "race_cat", "并发猫")
    iid = created["invite"]["invite_id"]
    old_tok = created["token"]

    # 旧 token 已通过鉴权（拿到 _is_pending_invite 快照），紧接着面板侧并发 refresh 轮换 token
    synthetic = auth.authenticate(old_tok, allow_pending=True)
    assert synthetic["_is_pending_invite"] is True
    refreshed = refresh_pending_invite(panel_store, iid)
    new_tok = refreshed["token"]
    assert new_tok != old_tok

    promote_kwargs = dict(
        actual_uid="arena_race_cat", client_type="skill-cli", chosen_color="cyan",
        norm_av={}, norm_skin="", norm_caps={}, norm_ob={}, bound_sess=None, wake_transport=None,
    )
    # 锁内复核 token_hash：旧 token 不能借轮换后的新 hash 完成转正
    with pytest.raises(ArenaAuthError):
        promote_invite_to_seat(gw_storage, iid, raw_token=old_tok, **promote_kwargs)
    assert gw_storage.list_seats() == []
    assert get_pending_invite(panel_store, iid)["invite"]["stage"] == "waiting"

    # 持最新 token 的调用方可在锁内校验通过并原子转正，席位 token_hash 为新 hash
    seat = promote_invite_to_seat(gw_storage, iid, raw_token=new_tok, **promote_kwargs)
    assert seat["agent_id"] == "race_cat" and len(gw_storage.list_seats()) == 1
    assert seat["token_hash"] != "" and verify_token_hash(new_tok, seat["token_hash"])
    assert svc.get_account_state(new_tok)["ok"] is True
