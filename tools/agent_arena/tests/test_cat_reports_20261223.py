# -*- coding: utf-8 -*-
"""Regression tests for 2026-12-23 cat arena feedback (zhixia / xiaoqiao / xiatian)."""
from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.plugins.agent_arena.companion import _compact_debrief
from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.market_overview_ops import TZ_SH, build_market_overview
from tools.agent_arena.mcp_server import dispatch_tool_call
from tools.agent_arena.nightly_review import build_evening_review_prompt, normalize_focus_stocks
from tools.agent_arena.panel_client import PanelClient, normalize_time_series
from tools.agent_arena.sdk_templates import get_arena_manual_op
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage
from tools.agent_arena.wake_loop import build_wake_packet


def test_live_market_overview_auto_triggers_amv_refresh_when_stale() -> None:
    calls: list[tuple[str, str]] = []
    state = {"refreshed": False}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        if req.method == "POST" and req.url.path == "/api/amv_refresh":
            state["refreshed"] = True
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-23 09:31:05"})
        if req.url.path == "/api/p/amv/summary":
            if not state["refreshed"]:
                return httpx.Response(200, json={
                    "trade_date": "2026-12-22", "asof": "2026-12-22 13:53:10", "phase": "AFTERNOON",
                    "amv_pct": -1.9216, "regime": {"state": "空", "date": "2026-12-22"},
                    "position_cap": {"trade_date": "2026-12-22", "final_pct": 15},
                    "breadth": {"advance": 1232, "decline": 3843, "flat": 141},
                })
            return httpx.Response(200, json={
                "trade_date": "2026-12-23", "asof": "2026-12-23 09:31:05", "phase": "MORNING",
                "amv_pct": -0.85, "regime": {"state": "空", "date": "2026-12-22"},
                "position_cap": {"trade_date": "2026-12-22", "final_pct": 15},
                "breadth": {"advance": 1850, "decline": 3100, "flat": 160},
            })
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261223", "score": 39.09, "stage": "冰点", "is_live": True})
        if req.url.path == "/api/panic":
            return httpx.Response(200, json={"asof": "2026-12-23 09:31:00", "value": 28.5, "state": "冰点", "series": []})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    now_morning = datetime(2026, 12, 23, 9, 31, 10, tzinfo=TZ_SH)
    res = build_market_overview(pc, compact=True, now_dt=now_morning, normalize_series_fn=normalize_time_series)
    assert res["amv_refreshing"] is True and res["latest"]["amv_refreshing"] is True
    import time
    for _ in range(20):
        if ("POST", "/api/amv_refresh") in calls and state["refreshed"]:
            break
        time.sleep(0.02)
    assert ("POST", "/api/amv_refresh") in calls
    time.sleep(0.05)
    res2 = build_market_overview(pc, compact=True, now_dt=now_morning, normalize_series_fn=normalize_time_series)
    lt = res2["latest"]
    assert lt["trade_date"] == "2026-12-23"
    assert lt["asof"] == "2026-12-23 09:31:05"
    assert lt["breadth"]["advance"] == 1850
    assert lt["amv_stale"] is False
    assert lt["position_cap_date"] == "2026-12-22"


def test_live_market_overview_marks_stale_and_wake_warns_when_refresh_fails() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-22", "asof": "2026-12-22 13:53:10", "phase": "AFTERNOON",
                "amv_pct": -1.9216, "regime": {"state": "空", "date": "2026-12-22"},
                "position_cap": {"trade_date": "2026-12-22", "final_pct": 15},
                "breadth": {"advance": 1232, "decline": 3843, "flat": 141},
            })
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261223", "score": 37.42, "stage": "分歧", "is_live": True})
        if req.url.path == "/api/panic":
            return httpx.Response(200, json={"asof": "2026-12-23 12:30:00", "value": 32.13, "state": "正常", "series": []})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    now_noon = datetime(2026, 12, 23, 12, 30, 0, tzinfo=TZ_SH)
    ov = build_market_overview(pc, compact=True, now_dt=now_noon, normalize_series_fn=normalize_time_series)
    lt = ov["latest"]
    assert lt["amv_stale"] is True
    assert lt["mixed_asof"] is True
    assert "amv_stale_vs_emotion" in lt["freshness_reason"]

    pkt = build_wake_packet(
        seat={"agent_id": "xiaoqiao", "name": "小乔", "session_epoch": 3},
        rule={"rule_id": "pulse_1230", "type": "schedule_time"},
        summary="定时脉冲 12:30",
        target_snapshot={},
        market_overview=ov,
        acct_detail=None,
        now_dt=now_noon,
    )
    assert "⚠ AMV快照滞后" in pkt["wake_prompt"]


def test_postclose_market_overview_synthesizes_close_phase_and_all_a_breadth() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-23", "asof": "2026-12-23 14:52:19", "phase": "AFTERNOON",
                "amv_pct": -3.1146,
                "regime": {"state": "空", "date": "2026-12-23", "pct": -3.12},
                "position_cap": {"trade_date": "2026-12-23", "final_pct": 0, "note": "AMV 空档 20%→ 最终 0%"},
                "breadth": {"advance": 697, "decline": 4469, "flat": 50},
            })
        if req.url.path == "/api/p/amv/all_a":
            return httpx.Response(200, json={"date": "20261223", "up_count": 717, "down_count": 4815})
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261223", "score": 19.36, "stage": "退潮", "is_live": False})
        if req.url.path == "/api/panic":
            return httpx.Response(200, json={"asof": "2026-12-23 15:00:00", "value": 12.53, "state": "冰点", "series": []})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    now_ev = datetime(2026, 12, 23, 21, 0, 44, tzinfo=TZ_SH)
    ov = build_market_overview(pc, compact=True, now_dt=now_ev, normalize_series_fn=normalize_time_series)
    lt = ov["latest"]
    assert lt["phase"] == "CLOSE"
    assert lt["asof"] == "2026-12-23 15:00:00"
    assert lt["amv_live_last_asof"] == "2026-12-23 14:52:19"
    assert lt["amv_pct"] == -3.12
    assert lt["breadth"]["advance"] == 717
    assert lt["amv_stale"] is False
    assert "position_cap_note" not in lt
    ov_full = build_market_overview(pc, compact=False, now_dt=now_ev, normalize_series_fn=normalize_time_series)
    assert "MA10" in ov_full["latest"]["position_cap_note"]


def test_arena_save_debrief_session_epoch_and_focus_stocks_objects(tmp_path: Path) -> None:
    assert normalize_focus_stocks([
        {"ts_code": "000721.SZ", "name": "西安饮食", "reason": "餐饮领涨"},
        {"code": "600256.SH", "name": "广汇能源"},
        "002320.SZ 海峡股份",
    ]) == ["西安饮食 000721.SZ", "广汇能源 600256.SH"]

    with pytest.raises(ArenaValidationError):
        normalize_focus_stocks([{"reason": "缺代码和名称"}])

    salvaged = _compact_debrief({
        "summary": "今日空仓观望",
        "focus_stocks": ["{'ts_code': '000721.SZ', 'name': '西安饮食'", "{'name': '广汇能源', 'ts_code': '600256.SH'}"],
    })
    assert salvaged is not None
    assert salvaged["focus_stocks"] == ["西安饮食 000721.SZ", "广汇能源 600256.SH"]

    st = ArenaStorage(base_dir=tmp_path)
    auth = AuthManager(st)
    seat, tok = auth.create_seat("xiatian", "夏天", wake_transport="bound_session")
    st.mutate_seat("xiatian", lambda s: s.update({
        "status": "ONLINE",
        "session_epoch": 8,
        "bound_session": {"host": "hana", "agent_id": "exec-helper", "session_id": "sess_xt", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True},
    }))
    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})), base_url="http://test"))
    svc = ArenaService(st, auth, pc)

    res = dispatch_tool_call(svc, "arena_save_debrief", tok, {
        "kind": "nightly_review",
        "session_epoch": 8,
        "summary": "空仓观望\n等待情绪转暖",
        "focus_stocks": [{"ts_code": "300308.SZ", "name": "中际旭创", "reason": "观察承接"}],
    })
    assert res["ok"] is True
    assert res["debrief"]["focus_stocks"] == ["中际旭创 300308.SZ"]


def test_evening_prompt_manual_and_sector_leaders_enhancements() -> None:
    seat = {"agent_id": "xiaoqiao", "name": "小乔", "session_epoch": 5, "style_profile": "balanced"}
    ev_prompt = build_evening_review_prompt(
        seat, kind="nightly_review", trade_date="20261223",
        now_dt=datetime(2026, 12, 23, 21, 0, tzinfo=TZ_SH),
        market_latest={"amv_regime": "空", "position_cap_pct": 0, "emotion_score": 19.36},
    )
    assert "龙虎榜" not in ev_prompt
    assert "仓位上限=" not in ev_prompt
    assert "右侧趋势参考=0%" not in ev_prompt
    assert "[ROUTE:DAILY_DEBRIEF]" in ev_prompt and "前次预判客观硬判卷" in ev_prompt and "近20日自身体检6行摘要" in ev_prompt

    rules_man = get_arena_manual_op(seat, topic="a_share_rules")
    assert "零流派立场" in rules_man["content"] and "零拦截零扣分" in rules_man["content"]
    assert "红灯禁开新仓" not in rules_man["content"]
    assert "MA10" in rules_man["content"]
    assert "新手生存底线" in rules_man["content"]
    assert "首日盘中无止损保护" in rules_man["content"]

    charter_man = get_arena_manual_op(seat, topic="strategy_charter")
    assert charter_man["is_blank_template"] is True
    assert "初始化空白模板提示" in charter_man["content"]
    assert "初始化空白模板提示" not in charter_man["files"][0]["content"]
    assert "Edge Hypothesis" in charter_man["content"]
    assert "大盘恐慌退潮期或无共振买点时坚决空仓" not in charter_man["content"]

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/sector/mainline":
            return httpx.Response(200, json={
                "available": True, "asof": "2026-12-23",
                "sectors": [
                    {"code": "881153.TI", "name": "航运", "grade": "A", "mainline_score": 86.2, "pct": -0.73, "leaders": [{"code6": "002320"}, {"code6": "600026"}, {"code6": "601919"}]},
                    {"code": "885977.TI", "name": "DRG/DIP", "grade": "B", "mainline_score": 91.2, "pct": -2.42, "leaders": []},
                ],
            })
        if req.url.path == "/api/p/sector/rank":
            return httpx.Response(200, json={"date": "2026-12-23", "rows": [{"code": "881153.TI", "name": "航运", "rank": 1, "real_pct": -0.73}]})
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-23", "regime": {"state": "空"}})
        return httpx.Response(404, json={})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    sec = pc.get_sector_leaders(top_n=120, compact=True)
    assert sec["top_n_clamped"] is True
    assert sec["top_n_requested"] == 120
    assert sec["top_n_effective"] == 50
    assert sec["compact"] is True
    assert len(sec["mainline_top"][0]["leaders"]) == 2
    assert sec["mainline_top"][0]["rank"] == 1
    assert sec["latest"]["mainline_sorted_by"] == "grade_desc_then_mainline_score_desc"
    assert sec["latest"]["top_by_score"]["name"] == "DRG/DIP"


def test_place_order_t1_stop_notice_and_red_gate_top_level_details(tmp_path: Path) -> None:
    st = ArenaStorage(base_dir=tmp_path)
    auth = AuthManager(st)
    seat, tok = auth.create_seat("zhixia", "知夏")
    st.mutate_seat("zhixia", lambda s: s.update({"status": "ONLINE", "session_epoch": 2, "sim_uid": "arena_zx"}))
    mode = {"red": True}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        if req.url.path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": "300308.SZ", "last": 100.0, "limit_up": 120.0, "limit_down": 80.0, "fresh": True}})
        if req.url.path == "/api/p/sim/universe/arena_zx":
            return httpx.Response(200, json={"ok": True, "universe": {"uid": "arena_zx", "cash": 500000.0, "positions": {}}, "positions_list": [], "summary": {"equity": 500000.0}})
        if req.url.path.endswith("/order"):
            if mode["red"]:
                return httpx.Response(200, json={
                    "ok": False, "needs_confirm": True, "message": "触发交易纪律红线",
                    "discipline": {
                        "flag_codes": ["RED_GATE"], "requires_cooldown": True,
                        "gate_details": {"gate_status": "red", "amv_regime": "空", "sentiment_stage": "冰点", "sentiment_score": 39.09, "position_cap_pct": 15, "red_triggers": ["bear_and_ebb_or_ice"]},
                    },
                })
            return httpx.Response(200, json={"ok": True, "status": "FILLED", "needs_confirm": False, "execution": {"ts_code": body["ts_code"], "side": "BUY", "qty": 100, "price": 100.0}, "order": {"order_id": "o1"}, "discipline": {"flag_codes": []}})
        return httpx.Response(200, json={"ok": True})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    svc = ArenaService(st, auth, pc)

    r_red = svc.place_order(tok, session_epoch=2, ts_code="300308.SZ", side="BUY", qty=100, price=100.0, stop_loss_1r=95.0, horizon="1-3d", thesis="测试红灯回执明细")
    assert r_red["needs_confirm"] is True
    assert r_red["gate_details"]["sentiment_score"] == 39.09

    mode["red"] = False
    r_ok = svc.place_order(tok, session_epoch=2, ts_code="300308.SZ", side="BUY", qty=100, price=100.0, stop_loss_1r=95.0, horizon="1-3d", thesis="测试首日T1无止损提醒")
    assert r_ok["ok"] is True
    assert "新成交买仓首日锁仓" in r_ok["t1_stop_notice"]


def test_preopen_0905_does_not_disguise_yesterday_as_fresh_close_and_checks_epoch_truncation(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-22", "asof": "2026-12-22 13:53:10", "phase": "AFTERNOON",
                "amv_pct": -1.9216,
                "regime": {"state": "空", "date": "2026-12-22", "pct": -1.92},
                "position_cap": {"trade_date": "2026-12-22", "final_pct": 15},
                "breadth": {"advance": 1232, "decline": 3843, "flat": 141},
            })
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261222", "score": 13.26, "stage": "冰点", "is_live": False})
        if req.url.path == "/api/panic":
            return httpx.Response(200, json={"asof": "2026-12-22 15:00:00", "value": 20.8, "state": "冰点", "series": []})
        return httpx.Response(404, json={"detail": "not_found"})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    now_pre = datetime(2026, 12, 23, 9, 5, 0, tzinfo=TZ_SH)
    ov = build_market_overview(pc, compact=True, now_dt=now_pre, normalize_series_fn=normalize_time_series)
    lt = ov["latest"]
    assert lt["phase"] == "CLOSE"
    assert lt["asof"] == "2026-12-22 15:00:00"
    assert lt["amv_pct"] == -1.92
    assert lt["amv_stale"] is True
    assert "amv_prev_trading_day" in lt["freshness_reason"]

    # sections 跳过 amv 时不谎报 amv_stale=False
    ov_emo = build_market_overview(pc, sections=["emotion"], now_dt=now_pre, normalize_series_fn=normalize_time_series)
    assert ov_emo["latest"]["amv_stale"] is None
    assert ov_emo["latest"]["freshness_reason"] == "amv_section_skipped"

    # 盘后 CLOSE 若缺 all_a，须标记 mixed_asof=True
    def handler_no_alla(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-23", "asof": "2026-12-23 14:52:19", "phase": "AFTERNOON",
                "regime": {"state": "空", "date": "2026-12-23", "pct": -3.12},
                "position_cap": {"trade_date": "2026-12-23", "final_pct": 0},
                "breadth": {"advance": 697, "decline": 4469},
            })
        return httpx.Response(404, json={"detail": "not_found"})

    pc2 = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler_no_alla), base_url="http://test"))
    ov_ev = build_market_overview(pc2, compact=True, now_dt=datetime(2026, 12, 23, 21, 0, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    assert ov_ev["latest"]["phase"] == "CLOSE"
    assert ov_ev["latest"]["mixed_asof"] is True
    assert "breadth_intraday_tail" in ov_ev["latest"]["freshness_reason"]

    # arena_save_debrief 过期 epoch 拦截 + 超 2 个标的回传 truncated
    from tools.agent_arena.auth import ArenaError
    st = ArenaStorage(base_dir=tmp_path)
    auth = AuthManager(st)
    _, tok = auth.create_seat("cat_ep", "测猫", wake_transport="bound_session")
    st.mutate_seat("cat_ep", lambda s: s.update({
        "status": "ONLINE", "session_epoch": 8,
        "bound_session": {"host": "hana", "agent_id": "exec-helper", "session_id": "s_ep", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True},
    }))
    svc = ArenaService(st, auth, pc)
    with pytest.raises(ArenaError) as ei:
        dispatch_tool_call(svc, "arena_save_debrief", tok, {"session_epoch": 7, "summary": "旧代次"})
    assert ei.value.error_code == "stale_session_epoch"

    res_trunc = dispatch_tool_call(svc, "arena_save_debrief", tok, {
        "session_epoch": 8, "summary": "正常代次",
        "focus_stocks": ["600036.SH", "300308.SZ", "000721.SZ"],
    })
    assert res_trunc["focus_stocks_truncated"] is True
    assert res_trunc["focus_stocks_dropped"] == ["000721.SZ"]

    from tools.agent_arena.market_overview_ops import _refresh_stamp_path
    assert _refresh_stamp_path(pc) is None
    pc_real = PanelClient(base_url="http://127.0.0.1:8810")
    try:
        assert _refresh_stamp_path(pc_real) is not None
    finally:
        pc_real.close()


def test_three_layer_evolution_novice_guard_graduation_and_derby_contract(tmp_path: Path) -> None:
    from app.plugins.agent_arena.derby import _extract_risk_contract
    from tools.agent_arena.auth import ArenaValidationError

    st = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(st)
    _, tok_nov = auth.create_seat("nov_cat", "白纸萌新", onboarding_mode="novice", style_profile="short_term")

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content.decode("utf-8")) if req.content else {}
        if req.url.path == "/api/p/sim/universes":
            return httpx.Response(200, json={"ok": True, "universe": {"uid": body["uid"], "cash": 500000.0}})
        if req.url.path.startswith("/api/p/sim/universe/") and req.url.path.endswith("/order/preview"):
            return httpx.Response(200, json={"ok": True, "quote": {"ts_code": body["ts_code"], "last": 8.24, "limit_up": 9.06, "limit_down": 7.42, "fresh": True}})
        if req.url.path.startswith("/api/p/sim/universe/") and req.url.path.endswith("/order"):
            return httpx.Response(200, json={
                "ok": True, "status": "FILLED", "needs_confirm": False,
                "execution": {"order_id": "ord_nov", "ts_code": body["ts_code"], "side": body["side"], "qty": body.get("qty") or 1000, "price": body.get("price") or 8.24},
                "order": {"order_id": "ord_nov"},
                "discipline": {
                    "flag_codes": [], "requires_cooldown": False,
                    "gate_details": {"amv_regime": "空", "sentiment_stage": "冰点", "sentiment_score": 39.09, "trend_baseline_ref_pct": 0, "arena_blocking": False},
                },
            })
        if req.url.path.startswith("/api/p/sim/universe/"):
            return httpx.Response(200, json={"ok": True, "universe": {"uid": "arena_nov_cat", "cash": 500000.0, "positions": {}}, "positions_list": [], "summary": {"equity": 500000.0}})
        return httpx.Response(200, json={"ok": True})

    pc = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler), base_url="http://test"))
    svc = ArenaService(st, auth, pc)

    ck = svc.arena_checkin(tok_nov, trading_experience="none")
    assert ck["style_rules"]["position_sizing_mode"] == "novice_survival_guard"
    assert svc.get_account_state(tok_nov)["style_rules"]["position_sizing_mode"] == "novice_survival_guard"

    # D4: risk_contract 统一按 0..100 百分数解析（1.0 即 1.0%，0.3 小数明确报错防歧义）
    with pytest.raises(ArenaValidationError) as exc_rc:
        svc.set_wake_rules(tok_nov, session_epoch=1, rules=[], risk_contract={"max_single_pct": 0.3})
    assert exc_rc.value.error_code == "invalid_risk_contract"

    # 1. 新手在冰点(39.09) + 趋势参考0% 下试错 600256.SH（9100股@8.24=15%仓位，止损8.05 -> 1R权益风险0.35% <= 2%）：完全自由放行！
    r_ok = svc.place_order(
        tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=9100,
        price=8.24, stop_loss_1r=8.05, horizon="1-3d", thesis="冰点情绪逆势抗跌放量转强首笔试错",
    )
    assert r_ok["ok"] is True
    assert r_ok["env_telemetry"]["arena_blocking"] is False
    assert r_ok["env_telemetry"]["trend_baseline_ref_pct"] == 0

    # 2. 新手若单票重仓 >30%（20000股@8.24=32.96%）：物理生存护栏拦截并给出精确 max_safe_qty
    with pytest.raises(ArenaValidationError) as exc_single:
        svc.place_order(
            tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=20000,
            price=8.24, stop_loss_1r=8.05, horizon="1-3d", thesis="新手冲动重仓超过30%单票护栏",
        )
    assert exc_single.value.error_code == "novice_survival_cap_exceeded"
    assert exc_single.value.details["max_safe_qty"] == 18200
    assert "qty<=18200" in exc_single.value.details["fix_hint"]

    # 3. 新手若单票未超 30%（15000股@8.24=24.72%），但止损设太宽（7.45 -> 每股亏0.79 -> 11850元 = 2.37% > 2.0% 1R权益上限）：按损定仓拦截
    with pytest.raises(ArenaValidationError) as exc_1r:
        svc.place_order(
            tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=15000,
            price=8.24, stop_loss_1r=7.45, horizon="1-3d", thesis="新手宽止损导致单笔1R亏损超2%权益",
        )
    assert exc_1r.value.error_code == "novice_survival_cap_exceeded"
    assert exc_1r.value.details["max_safe_qty"] == 12600

    # 3b. D1: 若模拟账本快照故障（无法读取 equity），新手保护期必须 fail-closed 拒单而非静默绕过
    fail_acct = {"down": True}
    orig_get_uni = pc.get_universe_detail
    pc.get_universe_detail = lambda *a, **kw: (_ for _ in ()).throw(ArenaValidationError("sim offline")) if fail_acct["down"] else orig_get_uni(*a, **kw)  # type: ignore[method-assign]
    with pytest.raises(ArenaValidationError) as exc_closed:
        svc.place_order(
            tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=20000,
            price=8.24, stop_loss_1r=8.05, horizon="1-3d", thesis="账本快照异常时新手护栏不得静默放行",
        )
    assert exc_closed.value.error_code == "novice_survival_cap_exceeded"
    assert exc_closed.value.details["reason"] == "missing_equity_or_reference_price"
    fail_acct["down"] = False

    # 4. SELL / 道场成交 / 同一买单部分成交均不虚增新手毕业计数；补足 8 笔独立实盘/战役 BUY 成交 + 自报 risk_contract 后自动毕业！
    st.append_event(agent_id="nov_cat", sim_uid="dojo_1", mode="dojo_run", session_epoch=1, event_type="ORDER_FILL", payload={"side": "BUY", "order_id": "d_1"})
    st.append_event(agent_id="nov_cat", sim_uid="arena_nov_cat", mode="live_paper", session_epoch=1, event_type="ORDER_FILL", payload={"side": "SELL", "order_id": "s_1"})
    st.append_event(agent_id="nov_cat", sim_uid="arena_nov_cat", mode="live_paper", session_epoch=1, event_type="ORDER_FILL", payload={"side": "BUY", "execution": {"order_id": "ord_nov", "side": "BUY"}})
    assert svc.get_account_state(tok_nov)["style_rules"]["position_sizing_mode"] == "novice_survival_guard"
    for i in range(5):
        st.append_event(agent_id="nov_cat", sim_uid="arena_nov_cat", mode="replay_campaign", session_epoch=1, event_type="ORDER_FILL", payload={"side": "BUY", "execution": {"order_id": f"ord_rep_{i}", "side": "BUY"}})
    # 其余 2 笔为限价挂单延迟成交（仅落在 sim/universes/arena_nov_cat/executions.jsonl，无 ORDER_FILL 事件）+ 1 笔重复 order_id 验证去重
    sim_u = tmp_path / "sim" / "universes" / "arena_nov_cat"
    sim_u.mkdir(parents=True, exist_ok=True)
    (sim_u / "executions.jsonl").write_text(
        json.dumps({"order_id": "ord_nov", "side": "BUY", "qty": 9100, "price": 8.24}) + "\n"
        + json.dumps({"order_id": "ord_pend_delay_1", "side": "BUY", "qty": 1000, "price": 8.10}) + "\n"
        + json.dumps({"order_id": "ord_pend_delay_2", "side": "BUY", "qty": 1000, "price": 8.05}) + "\n"
        + json.dumps({"order_id": "ord_sell_ignore", "side": "SELL", "qty": 1000, "price": 8.50}) + "\n",
        encoding="utf-8",
    )
    svc.set_wake_rules(
        tok_nov, session_epoch=1,
        rules=[{"rule_id": "w1", "type": "price_above", "ts_code": "600256.SH", "threshold": 8.50}],
        risk_contract={"max_single_pct": 45.0, "max_1r_equity_pct": 3.0},
    )
    # Spec v1.1: 仅刷满 8 笔成交但名下尚无 ACTIVE 招式时仍受新手保护，拥有 >=1 条实盘 ACTIVE 招式 + risk_contract 才毕业
    assert svc.arena_resume(tok_nov, current_epoch=1)["style_rules"]["position_sizing_mode"] == "novice_survival_guard"
    pb_file = tmp_path / "arena" / "agents" / "nov_cat" / "playbooks.json"
    pb_file.parent.mkdir(parents=True, exist_ok=True)
    pb_file.write_text(json.dumps({"schema_version": 1, "schema_revision": 1, "playbooks": [{"playbook_id": "P1_live", "status": "ACTIVE", "target_regimes": ["HEADWIND"], "version": 1}]}), encoding="utf-8")
    res_grad = svc.arena_resume(tok_nov, current_epoch=1)
    assert res_grad["style_rules"]["position_sizing_mode"] == "self_contract"

    # 毕业后买 40% 单票（24000股@8.24=39.56% <= 自定45%）：不再受 30% 新手护栏限制！
    r_grad_ok = svc.place_order(
        tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=24000,
        price=8.24, stop_loss_1r=8.05, horizon="1-3d", thesis="毕业后按自定集中突破流派契约建仓",
    )
    assert r_grad_ok["ok"] is True
    assert r_grad_ok["warnings"] == []

    # 毕业后若违背自己立下的 45% 契约（买 30000股@8.24=49.44%）：记录 SELF_CONTRACT_SINGLE_CAP + PLAN_BREACH
    r_self_breach = svc.place_order(
        tok_nov, session_epoch=1, ts_code="600256.SH", side="BUY", qty=30000,
        price=8.24, stop_loss_1r=8.05, horizon="1-3d", thesis="盘中上头突破自己立下的45%契约",
    )
    assert any(w.startswith("SELF_CONTRACT_SINGLE_CAP:") for w in r_self_breach["warnings"])
    breach_evs = st.read_events("nov_cat", event_type="PLAN_BREACH")
    assert any("SELF_CONTRACT_SINGLE_CAP" in (e["payload"].get("flag_codes") or []) for e in breach_evs)

    # 5. Derby 看板正确识别 normalize_risk_contract 落盘的标准键名
    soul_saved = st.load_soul_capsule("nov_cat")
    rc_view = _extract_risk_contract(st.get_seat("nov_cat"), soul_saved)
    assert rc_view["declared"] is True
    assert rc_view["max_single_pct"] == 45.0


def test_dec24_live_defects_l2_l5_l6_and_preopen_zero_bar() -> None:
    # L5: trade_date 仍停在上一交易日 2026-12-23，但 asof 带有今日 2026-12-24 09:26:09 探测戳时，禁止拼出“上一交易日 2026-12-24”
    def handler_l5(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-23", "asof": "2026-12-24 09:26:09", "phase": "MORNING",
                "amv_pct": -1.15,
                "regime": {"state": "空", "date": "2026-12-23", "pct": -1.28},
                "position_cap": {"trade_date": "2026-12-23", "final_pct": 20},
                "breadth": {"advance": 980, "decline": 4100},
            })
        if req.url.path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"asof": "20261223", "score": 22.0, "stage": "冰点", "is_live": False})
        return httpx.Response(404, json={"detail": "not_found"})

    pc_l5 = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler_l5), base_url="http://test"))
    ov_l5 = build_market_overview(pc_l5, compact=True, now_dt=datetime(2026, 12, 24, 9, 26, 15, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    lt_l5 = ov_l5["latest"]
    assert lt_l5["asof"] == "2026-12-23"
    assert lt_l5["amv_probe_asof"] == "2026-12-24 09:26:09"
    assert lt_l5["prev_eod_amv_pct"] == -1.28
    assert "amv_prev_trading_day" in lt_l5["freshness_reason"]
    assert "上一交易日 2026-12-24" not in lt_l5["freshness_reason"]

    # L2: 工作日 15:20 盘后日结尚未写入（regime.date 仍为前日，amv 停在 14:40 AFTERNOON），须明确标记 intraday_tail_pending_eod + amv_stale
    def handler_l2(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/amv/summary":
            return httpx.Response(200, json={
                "trade_date": "2026-12-24", "asof": "2026-12-24 14:40:25", "phase": "AFTERNOON",
                "amv_pct": -0.58,
                "regime": {"state": "空", "date": "2026-12-23", "pct": -1.28},
                "position_cap": {"trade_date": "2026-12-23", "final_pct": 20},
                "breadth": {"advance": 1800, "decline": 3200},
            })
        return httpx.Response(404, json={"detail": "not_found"})

    pc_l2 = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler_l2), base_url="http://test"))
    ov_l2 = build_market_overview(pc_l2, compact=True, now_dt=datetime(2026, 12, 24, 15, 20, 0, tzinfo=TZ_SH), normalize_series_fn=normalize_time_series)
    assert ov_l2["latest"]["phase"] == "AFTERNOON"
    assert ov_l2["latest"]["amv_stale"] is True
    assert "intraday_tail_pending_eod" in ov_l2["latest"]["freshness_reason"]

    # L6 + 盘前零成交量占位日 K 过滤
    def handler_l6(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/p/kline/bars/880005.SH":
            return httpx.Response(200, json={"bars": [
                {"date": "2026-12-23", "open": 1200.0, "high": 1500.0, "low": 900.0, "close": 1100.0, "volume": 10000.0},
                {"date": "2026-12-24", "open": 1100.0, "high": 1100.0, "low": 1100.0, "close": 1100.0, "volume": 0.0},
            ]})
        if req.url.path == "/api/p/kline/quote5/880005.SH":
            return httpx.Response(200, json={
                "last": 420.0, "pre_close": 1100.0, "change_pct": -61.82,
                "high": 9999.0, "low": 1.0, "quote_time": "09:21:05", "asof": "2026-12-24",
                "volume": 10.0,
            })
        return httpx.Response(404, json={"detail": "not_found"})

    pc_l6 = PanelClient(http_client=httpx.Client(transport=httpx.MockTransport(handler_l6), base_url="http://test"))
    sb = pc_l6.get_stock_brief("880005.SH", compact=False, now_dt=datetime(2026, 12, 24, 9, 21, 10, tzinfo=TZ_SH))
    assert sb["latest"]["last_bar_date"] == "2026-12-23"
    assert sb["daily_bars"]["count"] == 1
    assert sb["quote"]["fresh"] is False
    assert sb["quote"]["freshness_reason"] == "auction_breadth_unsettled"
    assert sb["quote"]["last"] is None
    assert sb["quote"]["high"] is None and sb["quote"]["low"] is None and sb["quote"]["change_pct"] is None
    assert sb["latest"]["last"] == 1100.0
    assert sb["latest"]["change_pct"] is None and sb["latest"]["fresh"] is False
