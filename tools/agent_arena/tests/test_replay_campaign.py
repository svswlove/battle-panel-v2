# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_replay_campaign.py · 全景时光机战役、X-Sim-Session 透传、盲测罩与 S1-V 修复单测。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from tools.agent_arena.auth import ArenaForbiddenError, ArenaValidationError, AuthManager
from tools.agent_arena.mcp_server import build_mcp_server, dispatch_tool_call
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService, RESUME_TOKEN_BUDGET
from tools.agent_arena.storage import ArenaStorage


def _build_replay_mock_panel() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {
        "active_live_id": "live_user_main",
        "active_replay_id": "tm_user_global",
        "headers_seen": [],
        "start_bodies": [],
        "stop_bodies": [],
        "orders_seen": [],
        "price_tick": 0,
        "replays": {},
        "universes": {},
        "force_needs_confirm": False,
        "force_match_reject": None,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        sim_hdr = request.headers.get("x-sim-session")
        st["headers_seen"].append((method, path, sim_hdr))

        if path == "/api/p/sim/replay/windows":
            return httpx.Response(200, json={
                "ok": True,
                "windows": {"full_fidelity": {"available": True, "start": "20261120", "end": "20261217"}},
                "presets": [{"id": "ff_recent_5d", "title": "满血近端五日战役", "start_date": "20261201", "campaign_days": 2, "tier_label": "满血20日"}],
            })

        if method == "POST" and path == "/api/p/sim/replay/start":
            st["start_bodies"].append(body)
            assert body.get("set_active") is False
            uid = f"tm_arena_{len(st['replays']) + 1}"
            sess = {
                "uid": uid, "session_id": uid, "name": body.get("name") or "战役",
                "start_date": body["start_date"], "trade_date": body["start_date"], "as_of_date": body["start_date"],
                "sim_time": "08:30:00", "as_of_time": "08:30:00", "day_index": 1, "campaign_days": body.get("campaign_days", 2),
                "phase": "premarket", "phase_label": "盘前晨读", "revealed": False, "can_next_day": False,
                "equity": float(body.get("initial_cash", 100000.0)), "cash": float(body.get("initial_cash", 100000.0)),
                "market_value": 0.0, "return_pct": 0.0, "day_pnl_pct": 0.0, "position_count": 0, "positions": [],
                "watchlist": [{"code": "600519.SH", "name": "贵州茅台", "last": 100.0, "pct": 0.0}],
                "watchlist_codes": ["600519.SH"], "breakpoints": [], "day_history": [],
            }
            st["replays"][uid] = sess
            st["universes"][uid] = {"uid": uid, "name": sess["name"], "mode": "tm_campaign", "trade_date": body["start_date"], "cash": sess["cash"], "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "session": sess, "universe": st["universes"][uid]})

        if method == "POST" and path == "/api/p/sim/replay/step":
            uid = body["session_id"]
            sess = st["replays"][uid]
            st["price_tick"] += 1
            sess["sim_time"] = sess["as_of_time"] = body.get("target_time") or "09:45:00"
            sess["phase"], sess["phase_label"] = "intraday", "盘中推演"
            return httpx.Response(200, json={"ok": True, "session": sess, "breakpoint_hit": False, "breakpoint_msg": "", "notice": "推进至 09:45", "events": [], "triggered_alerts": []})

        if method == "POST" and path == "/api/p/sim/replay/jump_anomaly":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["sim_time"] = sess["as_of_time"] = "10:12:00"
            anom = {"time": "10:12", "time_hms": "10:12:00", "ts_code": "600519.SH", "name": "贵州茅台", "detail": "贵州茅台(600519.SH) 10:12 脉冲 +3.2%"}
            return httpx.Response(200, json={"ok": True, "found": True, "anomaly": anom, "notice": "⚡ 跳转异动 @ 10:12", "events": [], "session": sess})

        if method == "POST" and path == "/api/p/sim/replay/reveal":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["sim_time"] = sess["as_of_time"] = "15:00:00"
            sess["revealed"] = True
            sess["can_next_day"] = sess["day_index"] < sess["campaign_days"]
            rev = {"trade_date": sess["trade_date"], "left_pane": {"day_pnl": 1200.0, "day_pnl_pct": 1.2, "violation_count": 0, "discipline_clean": True, "tilt_score": 10.0}, "right_pane": {"daily_review": f"{sess['trade_date']} 贵州茅台领涨"}}
            return httpx.Response(200, json={"ok": True, "session": sess, "reveal": rev, "notice": f"已揭晓 {sess['trade_date']}"})

        if method == "POST" and path == "/api/p/sim/replay/next_day":
            uid = body["session_id"]
            sess = st["replays"][uid]
            sess["day_index"] += 1
            sess["trade_date"] = sess["as_of_date"] = "20261202"
            sess["sim_time"] = sess["as_of_time"] = "08:30:00"
            sess["revealed"] = False
            sess["can_next_day"] = False
            st["universes"][uid]["trade_date"] = "20261202"
            return httpx.Response(200, json={"ok": True, "session": sess, "roll_result": {"unlocked": 1, "unlocked_codes": ["600519.SH"]}, "notice": "进入第 2 日 2026-12-02"})

        if method == "POST" and path == "/api/p/sim/replay/stop":
            st["stop_bodies"].append(body)
            assert body.get("set_active") is False
            return httpx.Response(200, json={"ok": True, "stopped_uid": body.get("session_id"), "active": False})

        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-01", "asof": "2026-12-01 09:45:00", "phase": "MORNING", "amv": 1.4e13, "amv_pct": 0.6, "regime": {"state": "进攻"}, "position_cap": {"final_pct": 70}, "breadth": {"up": 3000}})
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261201", "score": 66.0, "stage": "修复"})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-01 09:45:00", "value": 45.0, "state": "常态", "series": [{"date": "20261201", "value": 45.0}]})
        if path == "/api/p/sector/mainline":
            return httpx.Response(200, json={"asof": "2026-12-01", "sectors": [{"code": "886008.TI", "name": "白酒", "l1": "食品饮料", "grade": "S", "mainline_score": 92.0, "leaders": [{"code": "600519.SH", "name": "贵州茅台"}]}]})
        if path == "/api/p/sector/rank":
            return httpx.Response(200, json={"date": "2026-12-01", "rows": [{"code": "886008.TI", "name": "白酒", "l1": "食品饮料", "rank": 1}]})
        if path.startswith("/api/p/sector/leaders/"):
            sec = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json={"code": sec, "dates": ["2026-12-01"], "rows": [{"date": "2026-12-01", "rows": [{"date": "2026-12-01", "stock_code": "002008", "stock_name": "大族激光", "amt": 1.9e10, "rank": 1}]}]})
        if path.startswith("/api/p/kline/bars/"):
            code = path.rsplit("/", 1)[-1]
            px = 100.0 + st["price_tick"] * 2.0
            return httpx.Response(200, json={"code": code, "bars": [{"date": "20261130", "close": 98.0}, {"date": "20261201", "close": px}]})
        if path.startswith("/api/p/kline/quote5/"):
            code = path.rsplit("/", 1)[-1]
            px = 100.0 + st["price_tick"] * 2.0
            return httpx.Response(200, json={"code": code, "ok": True, "last": px, "pre_close": 98.0, "change_pct": 2.0, "limit_up": 110.0, "limit_down": 90.0, "quote_time": "09:45:00", "asks": [{"price": px + 0.1, "vol": 20}], "bids": [{"price": px - 0.1, "vol": 20}], "fresh": True})
        if path.startswith("/api/f10_brief/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "asof": "2026-12-17 14:37:16", "sector": "通信设备", "ipo_date": "2012-04-10", "holder_report": "2026-12-05", "float_mcap": 5.0e11, "total_mcap": 6.0e11, "perf": {"years": [2024, 2025, 2026], "revenue": [50.0, 90.0, 140.0], "net": [5.0, 12.0, 20.0]}, "gd_plans": [{"date": "2026-01-16", "who": "示例控股股东有限公司", "status": "完成"}], "pe_ttm": 25.0, "pb_mrq": 6.0})
        if path.startswith("/api/p/kline/volume_profile/"):
            return httpx.Response(200, json={"code": path.rsplit("/", 1)[-1], "asof": "2026-12-01", "total_v": 1000, "buckets": [1, 2]})
        if path in ("/api/p/news/list", "/api/p/news/latest"):
            return httpx.Response(200, json={"ok": True, "rows": [{"uid": "n1", "source_ts": 100, "trade_date": "20261201", "time": "09:40", "title_show": "2026-12-01 立讯精密、贵州茅台放量拉升", "codes": ["002475.SZ", "600519.SH"], "names": ["立讯精密", "贵州茅台"]}]})

        if method == "POST" and path == "/api/p/sim/universes":
            uid = body.get("uid") or "live_auto"
            st["universes"][uid] = {"uid": uid, "name": body.get("name"), "mode": "live_paper", "cash": 100000.0, "frozen_cash": 0.0, "realized_pnl": 0.0, "positions": {}, "pending_orders": [], "cond_orders": []}
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid]})
        if method == "GET" and path.startswith("/api/p/sim/universe/"):
            uid = path.split("/api/p/sim/universe/", 1)[1]
            if uid not in st["universes"]:
                return httpx.Response(404, json={"detail": "not found"})
            return httpx.Response(200, json={"ok": True, "universe": st["universes"][uid], "positions_list": [], "executions": [], "decisions": [], "summary": {"equity": 101200.0, "total_return_pct": 1.2, "max_drawdown_pct": 0.5}})
        if method == "POST" and path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body.get("ts_code"), "last": 102.0, "limit_up": 110.0, "limit_down": 90.0, "fresh": True}})
        if method == "POST" and path.startswith("/api/p/sim/universe/") and path.endswith("/order"):
            uid = path.split("/api/p/sim/universe/", 1)[1].split("/order", 1)[0]
            st["orders_seen"].append((uid, sim_hdr, body))
            if st["force_match_reject"] is not None:
                return httpx.Response(200, json={"ok": False, "needs_confirm": False, "status": "REJECTED", "match": st["force_match_reject"], "discipline": {"requires_cooldown": False, "flag_codes": []}, "universe": st["universes"][uid]})
            if st["force_needs_confirm"] and not body.get("force_override"):
                return httpx.Response(200, json={"ok": False, "needs_confirm": True, "discipline": {"requires_cooldown": True, "flag_codes": ["CHASE_HIGH"]}, "message": "触发交易纪律红线，请冷静 3 秒确认后再强制下单"})
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"ts_code": body["ts_code"], "side": body["side"], "qty": 100, "price": body.get("price") or 102.0}, "order": {"order_id": "ord_20261201_1a2db63b"}, "universe": st["universes"][uid]})
        if method == "POST" and path.endswith("/pass"):
            return httpx.Response(200, json={"ok": True, "decision": {"action": "PASS", "note": body.get("note")}})
        if method == "POST" and path.endswith("/cond_order"):
            return httpx.Response(200, json={"ok": True, "cond_order": {"cond_id": "cond_r1", "ts_code": body["ts_code"], "trigger_price": body.get("trigger_price"), "status": "ACTIVE"}})
        return httpx.Response(404, json={"detail": f"unhandled {method} {path}"})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, st


def test_replay_campaign_full_loop_passthrough_isolation_and_blind_mode(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_replay_mock_panel()
    svc = ArenaService(storage, auth, panel)

    _, tok_a = auth.create_seat("alpha", "阿尔法猫")
    _, tok_b = auth.create_seat("beta", "贝塔龟")
    svc.arena_checkin(tok_a)
    svc.arena_checkin(tok_b)

    # 1. 查预设 & 开启盲测 2 日全景战役（恒传 set_active=False）
    presets = svc.replay_list_presets(tok_a)
    assert presets["ok"] is True and presets["presets"][0]["id"] == "ff_recent_5d"

    started = svc.replay_start(tok_a, session_epoch=1, preset_id="ff_recent_5d", campaign_days=2, blind_mode=True)
    ruid = started["replay_uid"]
    assert started["blind_mode"] is True
    assert mock["start_bodies"][0]["set_active"] is False
    assert mock["active_replay_id"] == "tm_user_global"
    # 盲测罩：起始日映射为 Day-001，股票代码映射为 STK-A，真实代码与日期不外泄
    assert started["session"]["trade_date"] == "Day-001"
    stk_a = started["session"]["watchlist"][0]["code"]
    assert stk_a == "STK-A"
    assert "600519" not in json.dumps(started, ensure_ascii=False)
    assert "20261201" not in json.dumps(started, ensure_ascii=False)

    # 2. 战役中自动透传 X-Sim-Session 头，且盲测下可直接用 STK-A 查票/对比/看快讯
    ov = svc.get_market_overview(tok_a)
    assert ov["mode"] == "replay_campaign"
    assert any(h == ruid for _, p, h in mock["headers_seen"] if p == "/api/p/amv/summary")
    assert "2026-12-01" not in json.dumps(ov, ensure_ascii=False)

    # 逃生舱 replay_uid="live" 不透传 X-Sim-Session
    live_ov = svc.get_market_overview(tok_a, replay_uid="live")
    assert live_ov["mode"] == "live_paper"

    # 步进后缓存自动失效，能拿到最新价格
    b_before = svc.get_stock_brief(tok_a, ts_code=stk_a)
    assert b_before["ts_code"] == "STK-A"
    svc.replay_step(tok_a, session_epoch=1, minutes=75)
    b_after = svc.get_stock_brief(tok_a, ts_code=stk_a)
    assert b_after["quote"]["last"] != b_before["quote"]["last"]
    assert "贵州茅台" not in json.dumps(b_after, ensure_ascii=False)

    # 注册第二只候选股用于淘汰对比
    cmp_res = svc.compare_stocks(tok_a, ts_codes=[stk_a, "000001.SZ"])
    stk_b = cmp_res["items"][1]["ts_code"]
    assert stk_b.startswith("STK-") and stk_b != stk_a

    # 3. 盲测白盒下单：传入 STK-A 与缩放价，网关自动还原真实代码与真实价发往 :8810，且不污染实盘 soul_capsule
    scaled_px = float(b_after["quote"]["last"])
    scaled_sl = round(scaled_px * 0.94, 2)
    ord_res = svc.place_order(
        tok_a, session_epoch=1, ts_code=stk_a, side="BUY", qty=100, price=scaled_px,
        stop_loss_1r=scaled_sl, horizon="1-2d",
        thesis="放量突破形态清晰且承接扎实",
        rejected_candidates=[{"ts_code": stk_b, "reason": "趋势偏弱且量能不足"}],
    )
    assert ord_res["ok"] is True and ord_res["mode"] == "replay_campaign"
    assert mock["orders_seen"][-1][0] == ruid
    assert mock["orders_seen"][-1][1] == ruid
    assert mock["orders_seen"][-1][2]["ts_code"] == "600519.SH"
    # 实盘 soul_capsule.open_plans 严禁被战役下单污染
    assert storage.load_soul_capsule("alpha")["open_plans"] == []

    # 4. 跨席位 403 隔离
    with pytest.raises(ArenaForbiddenError):
        svc.replay_step(tok_b, session_epoch=1, replay_uid=ruid, minutes=5)

    # 5. arena_resume 附带 active_replay 且严格 <= 1500 tokens
    resumed = svc.arena_resume(tok_a)
    assert resumed["session_epoch"] == 2
    assert resumed["active_replay"]["replay_uid"] == ruid
    assert resumed["active_replay"]["trade_date"] == "Day-001"
    assert resumed["token_estimate"] <= RESUME_TOKEN_BUDGET

    # 6. 跳异动 + 第 1 日揭晓（多日盲测未到终日必须保持盲测罩防剧透）+ 下一日 + 终日揭晓 + 结束归档
    jmp = svc.replay_jump_anomaly(tok_a, session_epoch=2)
    assert jmp["found"] is True and "贵州茅台" not in json.dumps(jmp, ensure_ascii=False)

    rev1 = svc.replay_reveal(tok_a, session_epoch=2)
    assert rev1["blind_locked_until_finish"] is True
    assert "blind_reveal_map" not in rev1
    assert "20261201" not in json.dumps(rev1, ensure_ascii=False)

    nxt = svc.replay_next_day(tok_a, session_epoch=2)
    assert nxt["session"]["trade_date"] == "Day-002"

    rev2 = svc.replay_reveal(tok_a, session_epoch=2)
    assert rev2["blind_locked_until_finish"] is False
    assert "blind_reveal_map" in rev2

    stopped = svc.replay_stop(tok_a, session_epoch=2)
    assert stopped["ok"] is True and stopped["status"] == "FINISHED"
    assert mock["stop_bodies"][0]["set_active"] is False
    assert mock["active_replay_id"] == "tm_user_global"
    assert any(x["ts_code"] == "600519.SH" for x in stopped["blind_reveal_map"]["stocks"])

    # 结束后不再透传 X-Sim-Session，回到 live_paper
    after_ov = svc.get_market_overview(tok_a)
    assert after_ov["mode"] == "live_paper"
    assert mock["headers_seen"][-1][2] is None


def test_unknown_param_returns_400_and_red_light_hints_force_override(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_replay_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("fix_cat", "修复猫")
    svc.arena_checkin(tok)
    svc.get_stock_brief(tok, ts_code="600519.SH")

    # 1. dispatch_tool_call 遇到未知参数返回 400 (unknown_parameter) 而非 500
    with pytest.raises(ArenaValidationError) as exc_u:
        dispatch_tool_call(svc, "place_order", tok, {"session_epoch": 1, "bogus_kw": 123})
    assert exc_u.value.status_code == 400 and exc_u.value.error_code == "unknown_parameter"

    # 2. HTTP /arena/call/{tool_name} 遇到未知参数返回 400（仅在安装 fastmcp 的环境校验 HTTP 包装层）
    if importlib.util.find_spec("fastmcp") is not None:
        app = build_mcp_server(svc).http_app()
        with TestClient(app) as client:
            r_bad = client.post(
                "/arena/call/place_order",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_epoch": 1, "unknown_param": True},
            )
            assert r_bad.status_code == 400 and r_bad.json()["error"] == "unknown_parameter"

            r_miss = client.post(
                "/arena/call/place_order",
                headers={"Authorization": f"Bearer {tok}"},
                json={"session_epoch": 1},
            )
            assert r_miss.status_code == 400 and r_miss.json()["error"] == "invalid_parameters"

    # 3. NEEDS_CONFIRM 红灯拦单明确提示 force_override=True 与 override_reason
    mock["force_needs_confirm"] = True
    blocked = svc.place_order(
        tok, session_epoch=1, ts_code="600519.SH", side="BUY", qty=100, price=102.0,
        stop_loss_1r=96.0, horizon="1-3d", thesis="测试红灯拦单强行覆盖提示信息",
        rejected_candidates=[{"ts_code": "000001.SZ", "reason": "弹性弱且量能不足"}],
    )
    assert blocked["ok"] is False
    assert blocked["needs_confirm"] is True
    assert "force_override=True" in blocked["message"]
    assert "override_reason" in blocked["message"]
    assert blocked["override_hint"]["force_override"] is True

    # 4. sector_leaders stock_name/l1 + F10 字段在盲测下全掩码，审计时间戳不篡改 day_counter，撮合 REJECTED 透传清晰原因
    started = svc.replay_start(tok, session_epoch=1, preset_id="ff_recent_5d", campaign_days=2, blind_mode=True)
    sec_res = svc.get_sector_leaders(tok, sector_code="SEC-A")
    sec_json = json.dumps(sec_res, ensure_ascii=False)
    for leaked in ("大族激光", "002008", "食品饮料", "白酒"):
        assert leaked not in sec_json

    brief_res = svc.get_stock_brief(tok, ts_code="STK-A", compact=False)
    brief_json = json.dumps(brief_res, ensure_ascii=False)
    for leaked in ("通信设备", "2012", "示例控股股东", "2026", "立讯精密"):
        assert leaked not in brief_json
    assert brief_res["f10"]["perf"]["years"] == ["Y1", "Y2", "Y3"]
    assert str(brief_res["f10"]["asof"]).startswith("SYS ")

    # force_override=True 成功越过红灯，同时审计 trace 时间戳走 SYS、order_id 剥离真实日期
    ov_res = svc.place_order(
        tok, session_epoch=1, ts_code="STK-A", side="BUY", qty=100,
        price=float(brief_res["quote"]["last"]), stop_loss_1r=round(float(brief_res["quote"]["last"]) * 0.94, 2),
        horizon="1-3d", thesis="验证强行覆盖红灯可正常成交且不污染日程计数",
        rejected_candidates=[{"ts_code": "002008.SZ", "reason": "备选相对略弱先淘汰"}],
        force_override=True, override_reason="复核盘口确认放行",
    )
    assert ov_res["ok"] is True and ov_res["status"] == "FILLED"
    assert "20261201" not in str(ov_res["order"]["order_id"])
    assert all(str(tr.get("ts") or "").startswith("SYS ") for tr in ov_res["evidence_audit"]["tool_call_trace"])

    # match.reason REJECTED 在无顶层 message 时也能透传清晰原因且不泄真实金额
    mock["force_match_reject"] = {"code": "INSUFFICIENT_CASH", "reason": "可用资金不足（需 103700.00 > 可用 100000.00）"}
    rej_res = svc.place_order(
        tok, session_epoch=1, ts_code="STK-A", side="BUY", qty=100,
        price=float(brief_res["quote"]["last"]), stop_loss_1r=round(float(brief_res["quote"]["last"]) * 0.94, 2),
        horizon="1-3d", thesis="验证现金不足拒单提示清晰且盲测不泄真实金额",
        rejected_candidates=[{"ts_code": "002008.SZ", "reason": "备选相对略弱先淘汰"}],
        force_override=True, override_reason="测试现金不足拒单文案",
    )
    assert rej_res["ok"] is False and rej_res["status"] == "REJECTED"
    assert rej_res["match_code"] == "INSUFFICIENT_CASH"
    assert "可用资金不足" in rej_res["message"] and "103700" not in rej_res["message"]

    rev_d1 = svc.replay_reveal(tok, session_epoch=1)
    assert rev_d1["blind_locked_until_finish"] is True and "锁定至终日再揭晓" in rev_d1["notice"]

    nxt_day = svc.replay_next_day(tok, session_epoch=1)
    assert nxt_day["session"]["trade_date"] == "Day-002"
    assert nxt_day["roll_result"]["unlocked_codes"] == ["STK-A"]
