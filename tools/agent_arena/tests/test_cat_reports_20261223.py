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
    assert ("POST", "/api/amv_refresh") in calls
    lt = res["latest"]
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
    assert "MA10" in lt["position_cap_note"]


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

    rules_man = get_arena_manual_op(seat, topic="a_share_rules")
    assert "RED_GATE" in rules_man["content"]
    assert "MA10" in rules_man["content"]
    assert "首日盘中无止损保护" in rules_man["content"]

    charter_man = get_arena_manual_op(seat, topic="strategy_charter")
    assert charter_man["is_blank_template"] is True
    assert "初始化空白模板提示" in charter_man["content"]
    assert "初始化空白模板提示" not in charter_man["files"][0]["content"]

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
    assert lt["phase"] == "AFTERNOON"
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
