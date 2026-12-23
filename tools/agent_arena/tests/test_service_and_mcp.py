# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_service_and_mcp.py · 18 工具全链路、Dojo 隔离、Resume 预算与 FastMCP/CLI 单测。"""
from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from tools.agent_arena.auth import ArenaEpochConflictError, ArenaForbiddenError, AuthManager
from tools.agent_arena.cli import main as cli_main
from tools.agent_arena.mcp_server import ALL_TOOL_NAMES, V1_TOOL_NAMES, assert_loopback_host, build_mcp_server
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService, RESUME_TOKEN_BUDGET
from tools.agent_arena.storage import ArenaStorage


def _build_mock_panel(*, honor_explicit_uid: bool = True) -> tuple[PanelClient, dict[str, Any]]:
    state: dict[str, Any] = {
        "active_live_id": "live_user_main",
        "universes": {},
        "dojos": {},
        "cond_seq": 0,
        "dojo_seq": 0,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-17", "asof": "2026-12-17 10:30:00", "phase": "MORNING",
                "amv": 1.4e13, "amv_pct": 0.8, "regime": {"state": "进攻"}, "position_cap": {"final_pct": 70},
                "breadth": {"advance": 3200, "decline": 1800, "flat": 100},
            })
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261217", "score": 68.5, "stage": "修复", "is_live": True})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-17 10:30:00", "value": 42.0, "state": "常态", "series": [{"date": "20261217", "value": 42.0}, {"date": "20261216", "value": 48.0}]})
        if path == "/api/p/sector/mainline":
            return httpx.Response(200, json={"available": True, "asof": "2026-12-17", "sectors": [{"code": "886008.TI", "name": "减速器", "grade": "S", "mainline_score": 95.0, "leaders": [{"code6": "000026", "name": "飞亚达"}]}]})
        if path == "/api/p/sector/rank":
            return httpx.Response(200, json={"date": "2026-12-17", "rows": [{"code": "886008.TI", "name": "减速器", "rank": 1}]})
        if path.startswith("/api/p/kline/bars/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": code, "bars": [{"date": "20261216", "close": 100.0}, {"date": "20261217", "close": 102.0}]})
        if path.startswith("/api/p/kline/quote5/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": code, "ok": True, "last": 102.0, "pre_close": 100.0, "change_pct": 2.0, "limit_up": 110.0, "limit_down": 90.0, "quote_time": "10:30:00", "asks": [{"price": 102.1, "vol": 20}], "bids": [{"price": 101.9, "vol": 30}], "fresh": True})
        if path.startswith("/api/f10_brief/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": code, "pe_ttm": 20.0, "pb_mrq": 3.5})
        if path.startswith("/api/p/kline/volume_profile/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": code, "asof": "2026-12-17", "total_v": 5000, "buckets": [1, 2, 3]})
        if path in ("/api/p/news/list", "/api/p/news/latest"):
            return httpx.Response(200, json={"ok": True, "rows": [{"uid": "n1", "source_ts": 100, "trade_date": "20261217", "time": "10:00", "title_show": "行业快讯"}]})

        if method == "POST" and path == "/api/p/sim/universes":
            assert body.get("set_active") is False  # 绝不篡改 active_live_id
            uid = body["uid"] if (honor_explicit_uid and body.get("uid")) else f"live_auto_{len(state['universes']) + 1}"
            uni = {"uid": uid, "name": body.get("name"), "mode": "live_paper", "cash": 100000.0, "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            state["universes"][uid] = uni
            return httpx.Response(200, json={"ok": True, "universe": uni})

        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.split("/api/p/sim/universe/", 1)[1]
            if uid not in state["universes"]:
                return httpx.Response(404, json={"detail": f"宇宙不存在: {uid}"})
            return httpx.Response(200, json={"ok": True, "universe": state["universes"][uid], "positions_list": [], "summary": {"equity": 100000.0}})

        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 102.0, "limit_up": 110.0, "limit_down": 90.0, "fresh": True}})

        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/order", 1)[0]
            uni = state["universes"][uid]
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": 100, "price": 102.0}, "order": {"order_id": "ord_1"}, "universe": uni})

        if method == "POST" and path.endswith("/pass"):
            return httpx.Response(200, json={"ok": True, "decision": {"action": "PASS", "note": body.get("note")}})

        if method == "POST" and path.endswith("/cond_order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/cond_order", 1)[0]
            state["cond_seq"] += 1
            cid = f"cond_{state['cond_seq']}"
            rec = {"cond_id": cid, "ts_code": body["ts_code"], "type": body["type"], "status": "ACTIVE", "trigger_price": body.get("trigger_price")}
            state["universes"][uid]["cond_orders"].append(rec)
            return httpx.Response(200, json={"ok": True, "cond_order": rec})

        if method == "POST" and "/cond_order/" in path and path.endswith("/cancel"):
            cid = path.split("/cond_order/", 1)[1].split("/cancel", 1)[0]
            return httpx.Response(200, json={"ok": True, "cond_id": cid, "status": "CANCELLED"})

        if method == "POST" and path == "/api/p/sim/dojo/start":
            state["dojo_seq"] += 1
            duid = f"dojo_test_{state['dojo_seq']}"
            sess = {
                "uid": duid, "scenario": body.get("scenario"), "blind": True, "multi_stock": body.get("scenario") == "mainline_seat",
                "candidates": [{"candidate_id": "cand_1", "alias": "候选-A", "mini_bars": [{"day_index": 2, "c": 101}, {"day_index": 1, "c": 100}]}],
            }
            state["dojos"][duid] = sess
            return httpx.Response(200, json={"ok": True, "uid": duid, "session": sess})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/order"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/order", 1)[0]
            return httpx.Response(200, json={"ok": True, "uid": duid, "status": "ALLOCATED", "allocations": {"cand_1": 0.6}, "session": state["dojos"][duid]})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/step"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/step", 1)[0]
            return httpx.Response(200, json={"ok": True, "uid": duid, "events": [{"type": "stepped"}], "session": state["dojos"][duid]})

        if method == "POST" and path.startswith("/api/p/sim/dojo/") and path.endswith("/reveal"):
            duid = path.split("/api/p/sim/dojo/", 1)[1].split("/reveal", 1)[0]
            return httpx.Response(200, json={"ok": True, "uid": duid, "reveal": {"grade": "A", "score": 85.0, "quadrant": "真龙卡位王"}, "session": state["dojos"][duid]})

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, state


def test_full_service_lifecycle_dojo_isolation_and_resume_budget(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock_state = _build_mock_panel(honor_explicit_uid=True)
    svc = ArenaService(storage, auth, panel)

    _, tok_a = auth.create_seat("alpha", "阿尔法猫", style_profile="balanced")
    _, tok_b = auth.create_seat("beta", "贝塔龟", style_profile="value")

    # 1. Checkin 绑定 arena_alpha 且不碰 active_live_id
    ck = svc.arena_checkin(tok_a, client_type="hana")
    assert ck["ok"] is True and ck["status"] == "ONLINE" and ck["session_epoch"] == 1
    assert ck["sim_uid"] == "arena_alpha"
    assert mock_state["active_live_id"] == "live_user_main"

    svc.arena_checkin(tok_b, client_type="claude")

    # 2. 只读情报 + 白盒下单 + 条件单 + 哨兵 + PASS
    ov_c = svc.get_market_overview(tok_a)
    assert ov_c["compact"] is True and "panic" not in ov_c
    ov = svc.get_market_overview(tok_a, compact=False)
    assert ov["latest"]["amv_regime"] == "进攻"
    assert ov["panic"]["series"]["order"] == "ascending_old_to_new"
    assert svc.get_sector_leaders(tok_a)["mainline_top"][0]["name"] == "减速器"
    assert svc.get_stock_brief(tok_a, ts_code="600519.SH")["quote"]["fresh"] is True
    assert svc.compare_stocks(tok_a, ts_codes=["600519.SH", "000001.SZ"])["count"] == 2
    assert svc.get_news_brief(tok_a, query="行业")["news"]["count"] == 1
    assert svc.get_account_state(tok_a)["sim_uid"] == "arena_alpha"

    ord_res = svc.place_order(
        tok_a, session_epoch=1, ts_code="600519.SH", side="BUY", qty=100, price=102.0,
        thesis="板块强势且 PE 估值合理，回踩承接买点清晰", stop_loss_1r=96.0, horizon="1-3d",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "弹性不足且量能偏弱"}],
    )
    assert ord_res["ok"] is True
    assert ord_res["evidence_audit"]["hallucinated"] is False

    assert svc.record_pass(tok_a, session_epoch=1, reason="情绪高潮分歧期管住手等待确认")["ok"] is True
    mock_state["universes"]["arena_alpha"]["positions"]["600519.SH"] = {"qty": 100, "available_qty": 100}
    c_add = svc.manage_cond_order(tok_a, action="add", session_epoch=1, ts_code="600519.SH", trigger_price=96.0, qty=100)
    assert c_add["ok"] is True
    assert svc.manage_cond_order(tok_a, action="cancel", session_epoch=1, cond_id=c_add["cond_order"]["cond_id"])["ok"] is True
    assert svc.set_wake_rules(tok_a, session_epoch=1, rules=[{"type": "price_above", "ts_code": "600519.SH", "threshold": 108.0}])["rule_count"] == 1

    # 3. Dojo 双盲全链路 + 跨席位 403 隔离
    dj = svc.dojo_start_blind(tok_a, session_epoch=1, scenario="mainline_seat")
    duid = dj["dojo_uid"]
    assert dj["session"]["candidates"][0]["mini_bars"][0]["day_index"] == 1  # 升序归一化
    assert svc.dojo_order(tok_a, session_epoch=1, dojo_uid=duid, candidate_id="cand_1", weight=0.6, thesis="放量突破卡位龙头")["ok"] is True
    assert svc.dojo_step(tok_a, session_epoch=1, dojo_uid=duid, allocations={"cand_1": 0.6})["ok"] is True
    assert svc.dojo_reveal(tok_a, session_epoch=1, dojo_uid=duid)["reveal"]["grade"] == "A"

    with pytest.raises(ArenaForbiddenError):
        svc.dojo_step(tok_b, session_epoch=1, dojo_uid=duid)

    # 4. 塞入大量 coaching/plans 验证 arena_resume 硬预算 <= 1500 tokens + 旧 epoch 409
    for i in range(15):
        storage.append_coaching("alpha", {"type": "COACH_NOTE", "note": f"第{i}条很长的复盘批改意见" * 15})
    storage.append_wake_inbox("alpha", {"rule_id": "r1", "ts_code": "600519.SH", "summary": "突破 108"})

    res = svc.arena_resume(tok_a)
    assert res["session_epoch"] == 2
    assert res["token_estimate"] <= RESUME_TOKEN_BUDGET

    with pytest.raises(ArenaEpochConflictError) as old_err:
        svc.set_wake_rules(tok_a, session_epoch=1, rules=[])
    assert old_err.value.status_code == 409

    # 拉取 inbox 与 coaching
    assert svc.get_wake_inbox(tok_a)["count"] == 1
    assert svc.get_coaching_feedback(tok_a)["count"] == 15


def test_unrestarted_8810_fallback_uid_compat(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _build_mock_panel(honor_explicit_uid=False)
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("compat_cat", "兼容猫")
    ck = svc.arena_checkin(tok)
    assert ck["sim_uid"].startswith("live_auto_")
    assert storage.get_seat("compat_cat")["sim_uid"] == ck["sim_uid"]


def test_mcp_tool_registry_http_fallback_loopback_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # 非回环绑定必须拒绝
    assert assert_loopback_host("127.0.0.1") == "127.0.0.1"
    with pytest.raises(ValueError, match="回环"):
        assert_loopback_host("0.0.0.0")

    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _build_mock_panel(honor_explicit_uid=True)
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("mcp_cat", "网关猫")

    if importlib.util.find_spec("fastmcp") is not None:
        mcp = build_mcp_server(svc)
        registered = asyncio.run(mcp.list_tools())
        reg_names = {t.name for t in registered}
        assert set(ALL_TOOL_NAMES) == reg_names
        assert len(V1_TOOL_NAMES) == 18
        assert len(reg_names) == len(ALL_TOOL_NAMES) >= 33

        # 测试 /arena/health 与 /arena/call/{tool_name} 本机 JSON-HTTP 回退端点
        app = mcp.http_app()
        with TestClient(app) as client:
            h = client.get("/arena/health")
            assert h.status_code == 200 and h.json()["tool_count"] == len(ALL_TOOL_NAMES)

            unauth = client.post("/arena/call/arena_checkin", json={})
            assert unauth.status_code == 401

            ok_ck = client.post(
                "/arena/call/arena_checkin",
                headers={"Authorization": f"Bearer {tok}"},
                json={"client_type": "http_fallback"},
            )
            assert ok_ck.status_code == 200 and ok_ck.json()["session_epoch"] == 1

            ok_res = client.post(
                "/arena/call/arena_resume",
                headers={"Authorization": f"Bearer {tok}"},
                json={},
            )
            assert ok_res.status_code == 200 and ok_res.json()["session_epoch"] == 2

            conflict = client.post(
                "/arena/call/set_wake_rules",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_epoch": 1, "rules": []},
            )
            assert conflict.status_code == 409 and conflict.json()["error"] == "session_superseded"

    # CLI 端到端测试：create-seat / list-seats / print-resume / revoke-token
    cli_dir = str(tmp_path / "cli_arena")
    assert cli_main(["--data-dir", cli_dir, "create-seat", "--agent-id", "cli_cat", "--name", "命令行猫", "--print-invite"]) == 0
    out_inv = capsys.readouterr().out
    assert "arena_checkin" in out_inv and "arena_tok_" in out_inv

    assert cli_main(["--data-dir", cli_dir, "list-seats"]) == 0
    out_list = json.loads(capsys.readouterr().out)
    assert out_list["count"] == 1 and "token_hash" not in out_list["seats"][0]

    assert cli_main(["--data-dir", cli_dir, "print-resume", "--agent-id", "cli_cat"]) == 0
    assert "arena_resume" in capsys.readouterr().out

    assert cli_main(["--data-dir", cli_dir, "revoke-token", "--agent-id", "cli_cat", "--rotate"]) == 0
    out_rot = json.loads(capsys.readouterr().out)
    assert out_rot["rotated"] is True and out_rot["token"].startswith("arena_tok_")
