# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_s3c_onboarding_and_scripts.py · S3-C 新手实操靶场、SKILL/SDK 落盘、伴生脚本免踢锁、幂等防重单与 PIT 回测单测。"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from tools.agent_arena.auth import ArenaAuthError, ArenaError, ArenaEpochConflictError, ArenaForbiddenError, ArenaValidationError, AuthManager
from tools.agent_arena.mcp_server import _extract_bearer, build_http_gateway_app, dispatch_tool_call
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.prompts import render_invite_prompt
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage
from tools.agent_arena.wake_loop import run_once as wake_run_once


def _build_s3c_mock_panel() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {"universes": {}, "replays": {}, "order_hits": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if method == "POST" and path == "/api/p/sim/universes":
            uid = body["uid"]
            st["universes"][uid] = {
                "uid": uid, "name": body.get("name"), "mode": "live_paper",
                "initial_cash": 100000.0, "cash": 100000.0, "frozen_cash": 0.0,
                "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": [],
            }
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid]})

        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.split("/api/p/sim/universe/", 1)[1]
            uni = st["universes"].get(uid)
            if uni is None:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"ok": True, "universe": uni, "positions_list": list(uni["positions"].values()), "summary": {"equity": uni["cash"]}})

        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 35.0, "limit_up": 38.5, "limit_down": 31.5, "fresh": True}})

        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            st["order_hits"] += 1
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/", 1)[0]
            uni = st["universes"][uid]
            qty = int(body.get("qty") or 200)
            px = float(body.get("price") or 35.0)
            if body.get("side") == "SELL" and st.get("reject_t1"):
                return httpx.Response(200, json={"ok": False, "status": "REJECTED", "match": {"code": "T1_LOCKED", "reason": "当日新买持仓受 T+1 限制不可卖出"}})
            uni["cash"] = round(uni["cash"] - qty * px, 2)
            uni["positions"][body["ts_code"]] = {"ts_code": body["ts_code"], "qty": qty, "available_qty": 0, "t1_locked_qty": qty, "avg_cost": px, "stop_loss_1r": body.get("stop_loss_1r")}
            return httpx.Response(200, json={
                "ok": True, "status": "FILLED", "needs_confirm": False,
                "order": {"order_id": f"ord_{st['order_hits']}"},
                "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": qty, "price": px},
                "universe": uni,
            })

        if method == "POST" and path.endswith("/cond_order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/", 1)[0]
            uni = st["universes"][uid]
            cid = f"co_{len(uni['cond_orders']) + 1}"
            co = {"cond_id": cid, "ts_code": body["ts_code"], "type": body["type"], "trigger_price": body.get("trigger_price"), "trail_pct": body.get("trail_pct"), "status": "ACTIVE"}
            uni["cond_orders"].append(co)
            return httpx.Response(200, json={"ok": True, "cond_order": co, "universe": uni})

        if method == "POST" and "/cond_order/" in path and path.endswith("/cancel"):
            parts = path.split("/api/p/sim/universe/", 1)[1].split("/")
            uid, cid = parts[0], parts[2]
            uni = st["universes"][uid]
            for c in uni["cond_orders"]:
                if c["cond_id"] == cid:
                    c["status"] = "CANCELLED"
            return httpx.Response(200, json={"ok": True, "status": "CANCELLED", "universe": uni})

        if path.startswith("/api/p/kline/bars/"):
            code = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={
                "code": code,
                "bars": [
                    {"date": "20261215", "open": 33.8, "high": 34.5, "low": 33.6, "close": 34.2, "vol": 1000},
                    {"date": "20261216", "open": 34.2, "high": 35.1, "low": 34.0, "close": 34.9, "vol": 1200},
                    {"date": "20261217", "open": 34.9, "high": 35.4, "low": 34.7, "close": 35.0, "vol": 1100},
                    {"date": "20261218", "open": 35.0, "high": 36.8, "low": 34.9, "close": 36.5, "vol": 1800},
                    {"date": "20261219", "open": 36.5, "high": 38.0, "low": 36.2, "close": 37.8, "vol": 2100},
                ],
            })

        if path.startswith("/api/intraday/"):
            return httpx.Response(200, json={
                "ok": True, "date": request.url.params.get("date") or "20261217", "prev_close": 34.9,
                "points": [
                    {"t": "09:31:00", "p": 34.95, "v": 100},
                    {"t": "10:00:00", "p": 35.10, "v": 150},
                    {"t": "14:30:00", "p": 35.00, "v": 130},
                ],
            })

        if method == "POST" and path == "/api/p/sim/replay/start":
            uid = "tm_s3c_1"
            sess = {
                "uid": uid, "session_id": uid, "name": "盲测回测防穿越局",
                "start_date": "20261216", "trade_date": "20261216", "as_of_date": "20261216",
                "sim_time": "10:00:00", "as_of_time": "10:00:00", "day_index": 1, "campaign_days": 2,
                "phase": "intraday", "phase_label": "盘中推演", "revealed": False, "can_next_day": False,
                "equity": 100000.0, "cash": 100000.0,
                "watchlist": [{"code": "600036.SH", "name": "招商银行", "last": 34.9, "pct": 2.0}],
            }
            st["replays"][uid] = sess
            st["universes"][uid] = {"uid": uid, "mode": "tm_campaign", "trade_date": "20261216", "initial_cash": 100000.0, "cash": 100000.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "session": sess, "universe": st["universes"][uid]})

        if method == "POST" and path == "/api/p/sim/replay/stop":
            return httpx.Response(200, json={"ok": True, "stopped_uid": body.get("session_id"), "active": False})

        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=0.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, st


def test_three_tier_invites_capability_handshake_and_zero_pollution_onboarding(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock_st = _build_s3c_mock_panel()
    svc = ArenaService(storage, auth, panel)

    # 1. 三档邀请函均不含策略教条且分别适配新手/标准/老手
    s_nov, tok_nov = auth.create_seat("novice_cat", "白纸萌新猫", onboarding_mode="novice")
    s_aut, tok_aut = auth.create_seat("quant_cat", "量化老手猫", onboarding_mode="autonomous")
    inv_nov = render_invite_prompt(s_nov, tok_nov)
    inv_aut = render_invite_prompt(s_aut, tok_aut)
    assert "绝不干涉你的交易思想" in inv_nov
    assert 'trading_experience="none"' in inv_nov and "strategy_charter" in inv_nov
    assert "skip_tutorial=True" in inv_aut and 'get_arena_manual(topic="all_files")' in inv_aut

    # 2. 零交易训练背景模型报到 -> 自动获得靶场与空白策略宪章指引
    ck = svc.arena_checkin(
        tok_nov, client_type="cherry_studio", has_local_files=False, has_local_python=False, trading_experience="none",
    )
    assert ck["capabilities"]["trading_experience"] == "none"
    assert ck["onboarding"]["graduated"] is False
    assert any("strategy_charter" in s for s in ck["recommended_next_steps"])

    # 3. 4 关交互式实操靶场（故意犯错验证 fix_hint 自愈 -> 修正通关 -> 正式实盘宇宙 0 污染）
    ob0 = svc.arena_onboard(tok_nov, action="start")
    assert ob0["next_stage"] == "drill_order"

    # 第1关：故意传非100整数倍 qty=150 与 position_pct=20 -> 拿到 fix_hint
    e_pct = svc.arena_onboard(tok_nov, action="drill_order", position_pct=20, stop_loss_1r=33.8, thesis="测试百分比误传")
    assert e_pct["passed"] is False and e_pct["error_code"] == "invalid_position_pct" and "0.2" in e_pct["fix_hint"]

    e_lot = svc.arena_onboard(tok_nov, action="drill_order", qty=150, price=35.0, stop_loss_1r=33.8, thesis="测试非整手买入")
    assert e_lot["passed"] is False and e_lot["error_code"] == "odd_lot_buy_rejected" and "100" in e_lot["fix_hint"]

    ok1 = svc.arena_onboard(tok_nov, action="drill_order", qty=200, price=35.0, stop_loss_1r=33.8, thesis="演练整手限价买单与1R失效位")
    assert ok1["passed"] is True and ok1["next_stage"] == "drill_cond" and "t1_locked_qty=200" in ok1["lesson"]

    # 试卖体验 T+1 锁仓讲解
    t1_try = svc.arena_onboard(tok_nov, action="drill_order", side="SELL", ts_code="600036.SH")
    assert "T+1" in t1_try["lesson"]

    # 第2关：故意把 stop_loss 触发价设得高于买入价 -> fix_hint -> 修正通过
    e_cond = svc.arena_onboard(tok_nov, action="drill_cond", cond_type="stop_loss", trigger_price=36.0)
    assert e_cond["passed"] is False and e_cond["error_code"] == "invalid_stop_trigger"
    ok2 = svc.arena_onboard(tok_nov, action="drill_cond", cond_type="stop_loss", trigger_price=33.5)
    assert ok2["passed"] is True and ok2["next_stage"] == "drill_wake"

    # 第3关：盘中异动哨兵
    ok3 = svc.arena_onboard(tok_nov, action="drill_wake", rules=[{"type": "price_below", "ts_code": "600036.SH", "threshold": 34.2, "note": "回踩唤醒二次确认"}])
    assert ok3["passed"] is True and ok3["next_stage"] == "drill_script"

    # 第4关：纯对话二次确认演练通关！
    ok4 = svc.arena_onboard(tok_nov, action="drill_script", secondary_confirm_note="触及预警位先看分时量能与板块承接再决定去留，绝不机械砍在洗盘下影线")
    assert ok4["passed"] is True and ok4["graduated"] is True

    # 验证正式实盘账本 100% 零污染（现金仍为 100000，无任何持仓，order_hits == 0）
    acct = svc.get_account_state(tok_nov)
    assert acct["account"]["cash"] == 100000.0 and acct["account"]["positions"] == []
    assert mock_st["order_hits"] == 0


def test_python_sdk_execution_companion_antikick_idempotency_and_pit_backtest(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock_st = _build_s3c_mock_panel()
    svc = ArenaService(storage, auth, panel)

    _, tok = auth.create_seat("coder_cat", "脚本量化猫", onboarding_mode="standard")
    svc.arena_checkin(tok, client_type="claude_code", has_local_files=True, has_local_python=True, trading_experience="quant")

    # 1. get_arena_manual("all_files") 返回零 Token 泄露的完整纯 Skill 目录装备包（含 SKILL.md、seat_profile.md、.gitignore 与可直接编译运行的 arena_client.py）
    manual = svc.get_arena_manual(tok, topic="all_files")
    assert manual["ok"] is True
    by_name = {f["filename"]: f["content"] for f in manual["files"]}
    expected_files = {
        ".gitignore", "SKILL.md", "seat_profile.md", "arena_client.py", "STRATEGY_CHARTER.md",
        "daily-companion.md", "live-arena.md", "exam-replay.md", "evening-debrief.md",
    }
    assert expected_files == set(by_name)
    assert len(by_name["SKILL.md"].splitlines()) <= 55, "SKILL.md 入口须保持精简路由表以符合渐进式披露"
    assert "[ROUTE:DAILY_COMPANION]" in by_name["SKILL.md"] and "[ROUTE:EXAM_CAMPAIGN]" in by_name["SKILL.md"]
    assert "position_cap" in by_name["daily-companion.md"] and "严禁" in by_name["daily-companion.md"]
    assert "arena_tok_" not in json.dumps(manual, ensure_ascii=False).replace("arena_tok_xxx", "").replace("arena_tok_*", "")

    sdk_ns: dict[str, Any] = {}
    compile(by_name["arena_client.py"], "arena_client.py", "exec")
    exec(by_name["arena_client.py"], sdk_ns)  # noqa: S102

    # 2. 通过桥接 /arena/call/{tool_name} HTTP 分发器真实执行生成的 ArenaClient（--selftest + 伴生脚本免踢 + 幂等防重单）
    def _fake_urlopen(req, timeout=15.0):
        _ = timeout
        path = "/" + req.full_url.split("://", 1)[1].split("/", 1)[1]
        assert path.startswith("/arena/call/")
        tool_name = path.split("/arena/call/", 1)[1]
        hdrs = {k: v for k, v in req.header_items()}
        bearer_tok = _extract_bearer(hdrs)
        body = json.loads(req.data.decode("utf-8")) if req.data else {}
        try:
            payload = dispatch_tool_call(svc, tool_name, bearer_tok, body)
            code = 200
        except ArenaError as exc:
            payload = exc.to_dict()
            code = exc.status_code
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if code >= 400:
            import urllib.error as _ue
            raise _ue.HTTPError(req.full_url, code, "ArenaError", {}, io.BytesIO(raw_bytes))

        class _Resp:
            def __enter__(self_s):
                return self_s

            def __exit__(self_s, *exc):
                return False

            def read(self_s) -> bytes:
                return raw_bytes

        return _Resp()

    with patch("urllib.request.urlopen", side_effect=_fake_urlopen), patch.dict("os.environ", {"ARENA_TOKEN": tok}):
        assert sdk_ns["run_selftest"]("http://127.0.0.1:8819", complete_drill=True) == 0
        st_seat = storage.get_seat("coder_cat")
        assert st_seat["onboarding"]["script_verified"] is True

        sdk_cli = sdk_ns["ArenaClient"](token=tok, base_url="http://127.0.0.1:8819", min_interval_s=0.01)

        # 主对话窗口连续调用两次 arena_resume()，session_epoch 升到 3
        assert svc.arena_resume(tok)["session_epoch"] == 2
        assert svc.arena_resume(tok)["session_epoch"] == 3

        # 主对话窗口若误拿旧 session_epoch=1 下单 -> 409 session_superseded（且附带脚本免踢 fix_hint）
        with pytest.raises(ArenaEpochConflictError) as ep_err:
            svc.place_order(
                tok, session_epoch=1, ts_code="600036.SH", side="BUY", qty=200,
                price=35.0, stop_loss_1r=33.8, horizon="1-3d", thesis="旧聊天窗口误发写请求",
            )
        assert ep_err.value.status_code == 409 and "client_role='script'" in ep_err.value.details["fix_hint"]

        # 后台伴生脚本（client_role="script", session_epoch=0）完全不受聊天窗口切换 epoch 影响，且无需凑 rejected_candidates、豁免外部回测论据轨迹！
        r1 = sdk_cli.place_order(
            ts_code="600036.SH", side="BUY", qty=200, price=35.0, stop_loss_1r=33.8,
            horizon="1-3d", thesis="私下量化回测 ROE 因子与盘中分时放量二次确认共振买入",
            client_order_id="idem_buy_001",
        )
        assert r1["ok"] is True and r1["status"] == "FILLED" and r1["deduplicated"] is False
        assert r1["evidence_audit"]["hallucinated"] is False
        assert mock_st["order_hits"] == 1

        # 网络抖动重试同一 client_order_id -> 5 分钟幂等窗口直接命中缓存，绝不二次扣款买单！
        r2 = sdk_cli.place_order(
            ts_code="600036.SH", side="BUY", qty=200, price=35.0, stop_loss_1r=33.8,
            horizon="1-3d", thesis="私下量化回测 ROE 因子与盘中分时放量二次确认共振买入",
            client_order_id="idem_buy_001",
        )
        assert r2["ok"] is True and r2["deduplicated"] is True
        assert mock_st["order_hits"] == 1

        # 模拟 T+1 当日误卖拒单 -> 自动附带可读 fix_hint
        mock_st["reject_t1"] = True
        r_t1 = sdk_cli.place_order(
            ts_code="600036.SH", side="SELL", qty=200, price=35.2, stop_loss_1r=33.8,
            horizon="exit", thesis="测试当日回转卖出触发T+1提示", client_order_id="idem_sell_t1",
        )
        assert r_t1["status"] == "REJECTED" and "T+1" in r_t1["fix_hint"]

    # 3. get_backtest_bars 严格按 end_date 截断（防未来函数穿越）+ 战役盲测自动钳制与脱敏
    with pytest.raises(ArenaValidationError) as odd_err:
        svc.place_order(
            tok, session_epoch=3, ts_code="600036.SH", side="BUY", qty=150,
            price=35.0, stop_loss_1r=33.8, horizon="1-3d", thesis="测试网关层非100整数倍拦单",
        )
    assert odd_err.value.error_code == "odd_lot_buy_rejected" and "qty=100" in odd_err.value.details["fix_hint"]

    bt = svc.get_backtest_bars(tok, ts_codes=["600036.SH"], end_date="2026-12-17", period="d", limit=10)
    dates = [b["date"] for b in bt["series"]["600036.SH"]["items"]]
    assert dates == ["20261215", "20261216", "20261217"]
    assert "20261218" not in dates and "20261219" not in dates

    bt_1m = svc.get_backtest_bars(tok, ts_codes=["600036.SH"], end_date="20261217", period="1m", limit=10)
    assert bt_1m["series"]["600036.SH"]["count"] == 3

    # 进入盲测战役（当前模拟时刻 20261216 10:00:00）-> 故意请求未来日期 20261231，必须被钳制在 Day-001 且分时截断在 10:00:00！
    started = svc.replay_start(tok, session_epoch=3, start_date="20261216", campaign_days=2, blind_mode=True)
    alias_code = started["session"]["watchlist"][0]["code"]
    bt_blind = svc.get_backtest_bars(tok, ts_codes=[alias_code], end_date="20261231", period="d", limit=10)
    assert bt_blind["clamped_by_replay"] is True
    assert bt_blind["effective_end_date"] == "Day-001"
    assert len(bt_blind["series"][alias_code]["items"]) == 2  # 仅 1215 与 1216，绝不泄露 1217~1219

    # 盲测态下即便传 evidence_source="backtest"，未查 F10 瞎编 ROE 依然会被抓 HALLUCINATED_REASON（防盲测作弊）
    blind_ord = svc.place_order(
        tok, session_epoch=3, ts_code=alias_code, side="BUY", qty=100,
        price=float(started["session"]["watchlist"][0]["last"]),
        stop_loss_1r=round(float(started["session"]["watchlist"][0]["last"]) * 0.95, 2),
        horizon="1-3d", thesis="盲测里瞎编 ROE 高达 35% 且 PE 极低", evidence_source="backtest",
    )
    assert blind_ord["evidence_audit"]["hallucinated"] is True
    svc.replay_stop(tok, session_epoch=3)

    # 4. 一旦作废席位 Token，伴生脚本同样立即被 403/401 阻断（安全边界闭环）
    auth.revoke_or_rotate_token("coder_cat", rotate=False)
    with pytest.raises(Exception):
        svc.place_order(
            tok, session_epoch=0, client_role="script", ts_code="600036.SH", side="BUY",
            qty=100, price=35.0, stop_loss_1r=33.8, horizon="1-3d", thesis="作废后伴生脚本同样被拦截",
        )


def test_s3d_pure_skill_bootstrap_pause_resume_and_delete_seat(tmp_path: Path) -> None:
    from starlette.testclient import TestClient

    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, _ = _build_s3c_mock_panel()
    svc = ArenaService(storage, auth, panel)
    gw_client = TestClient(build_http_gateway_app(svc))

    seat, tok = auth.create_seat("skill_cat", "纯技能省流猫", onboarding_mode="standard")
    inv = render_invite_prompt(seat, tok)
    assert "严禁将席位号、Token 或交易规则写入你的全局置顶记忆" in inv
    assert "/arena/bootstrap" in inv
    assert "mcpServers" not in inv

    # 1. 通过 /arena/bootstrap 一键落盘自包含 Skill 目录，且无需配置任何环境变量即可自动读取 ../.arena_secret.json
    r_boot = gw_client.post("/arena/bootstrap", headers={"Authorization": f"Bearer {tok}"}, json={})
    assert r_boot.status_code == 200
    bundle = r_boot.json()
    assert bundle["ok"] is True and bundle["agent_id"] == "skill_cat"

    skill_dir = tmp_path / ".agents" / "skills" / "agent-arena-skill_cat"
    for f in bundle["files"]:
        fp = skill_dir / f["rel_path"]
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(f["content"], encoding="utf-8")

    assert (skill_dir / "SKILL.md").exists()
    assert (skill_dir / "seat_profile.md").exists()
    assert ".arena_secret.json" in (skill_dir / ".gitignore").read_text(encoding="utf-8")
    assert tok not in (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    assert tok not in (skill_dir / "seat_profile.md").read_text(encoding="utf-8")
    assert json.loads((skill_dir / ".arena_secret.json").read_text(encoding="utf-8"))["token"] == tok

    # 加载落盘的 scripts/arena_client.py，模拟无 ARENA_TOKEN 环境变量时自动寻址同级 ../.arena_secret.json
    client_py_path = skill_dir / "scripts" / "arena_client.py"
    mod_ns: dict[str, Any] = {"__file__": str(client_py_path), "__name__": "arena_client_disk"}
    exec(compile(client_py_path.read_text(encoding="utf-8"), str(client_py_path), "exec"), mod_ns)  # noqa: S102

    def _bridge_urlopen(req, timeout=15.0):
        _ = timeout
        path = "/" + req.full_url.split("://", 1)[1].split("/", 1)[1]
        hdrs = {k: v for k, v in req.header_items()}
        resp = gw_client.request(req.get_method(), path, headers=hdrs, content=req.data or b"")
        if resp.status_code >= 400:
            import urllib.error as _ue
            raise _ue.HTTPError(req.full_url, resp.status_code, "HTTP", {}, io.BytesIO(resp.content))

        class _R:
            def __enter__(self_s):
                return self_s

            def __exit__(self_s, *exc):
                return False

            def read(self_s) -> bytes:
                return resp.content

        return _R()

    with patch("urllib.request.urlopen", side_effect=_bridge_urlopen), patch.dict("os.environ", {}, clear=False):
        import os as _os
        _os.environ.pop("ARENA_TOKEN", None)
        assert mod_ns["_cli_main"](["checkin", "--experience", "basic", "--skip-tutorial"]) == 0
        assert mod_ns["_cli_main"](["resume"]) == 0
        sdk = mod_ns["ArenaClient"](min_interval_s=0.0)
        assert sdk.get_account_state()["ok"] is True

        # 2. 盘中一键无损暂停休战：不销毁 token_hash，哨兵 0 唤醒零消耗，伴生脚本立即收到 ArenaSeatPausedError 停机
        paused_seat = auth.set_seat_paused("skill_cat", paused=True, reason="暂时省Token休战")
        assert paused_seat["status"] == "PAUSED"

        wake_res = wake_run_once(storage, panel, force=True, persist_heartbeat=False)
        assert wake_res["seats_checked"] == 0 and wake_res["hits"] == []

        with pytest.raises(mod_ns["ArenaSeatPausedError"]) as p_err:
            sdk.get_account_state()
        assert p_err.value.status_code == 403 and p_err.value.error_code == "seat_paused"

        # 一键恢复参战：原本地 .arena_secret.json 无需重装即可无缝恢复通信！
        resumed_seat = auth.set_seat_paused("skill_cat", paused=False)
        assert resumed_seat["status"] == "ONLINE"
        assert sdk.get_account_state()["ok"] is True

    # 3. 彻底删除席位：从注册表移除、清理席位状态目录，旧 Token 立即 401 失效
    del_res = auth.delete_seat("skill_cat", purge_files=True)
    assert del_res["agent_id"] == "skill_cat"
    assert not storage.agent_dir("skill_cat").exists()
    assert [s["agent_id"] for s in storage.list_seats()] == []
    with pytest.raises(ArenaAuthError):
        svc.get_account_state(tok)
