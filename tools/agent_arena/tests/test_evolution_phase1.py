# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_evolution_phase1.py · Phase 1 网关日历、标签透传、原子复盘与自动变更台账单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

import pytest

from tools.agent_arena.auth import ArenaValidationError, AuthManager
from tools.agent_arena.evolution_ops import changelog_path, journal_path, save_debrief_atomic_op
from tools.agent_arena.nightly_review import build_evening_review_prompt, latest_debrief_path, resolve_evening_review_kind
from tools.agent_arena.storage import ArenaStorage, TZ_SH, read_json_safe, read_jsonl_safe
from tools.agent_arena.trade_calendar import is_trading_day, next_trading_day_iso, week_had_trading_day
from tools.agent_arena.trade_ops import place_order_op, set_wake_rules_op
from tools.agent_arena.validators import ToolTraceRecorder


def test_trade_calendar_friday_and_long_holiday_pointer() -> None:
    # 周五 2026-12-25 正常交易日 -> 下一交易日跳过周末为 2026-12-28
    assert is_trading_day("2026-12-25", holidays=set()) is True
    assert next_trading_day_iso("2026-12-25", holidays=set()) == "2026-12-28"
    # 跨元旦/长假：若 2026-12-28 与 2026-12-29 休市，指针直达 2026-12-30
    assert next_trading_day_iso("2026-12-25", holidays={"20261228", "20261229"}) == "2026-12-30"
    # 全周法定休市（如春节）-> 周日不触发 WEEKLY_EVOLUTION
    spring_week = {"20260216", "20260217", "20260218", "20260219", "20260220"}
    assert week_had_trading_day("2026-02-22", holidays=spring_week) is False
    assert resolve_evening_review_kind(_dt.datetime(2026, 2, 22, 21, 5, tzinfo=TZ_SH), holidays=spring_week) is None


def test_atomic_debrief_writes_card_mood_journal_and_protects_wake_rules(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    auth = AuthManager(storage)
    seat, _ = auth.create_seat("xiaoqiao", "小乔")
    storage.save_wake_rules("xiaoqiao", [{"rule_id": "r1", "type": "price_above", "ts_code": "600256.SH", "threshold": 8.11, "enabled": True}])
    cap = storage.load_soul_capsule("xiaoqiao")
    cap["top_gems"] = ["主人亲赐小鱼干"]
    storage.save_soul_capsule("xiaoqiao", cap)

    # 1) 传 next_wake_rules=[] 不应误清空现有哨兵
    res = save_debrief_atomic_op(
        storage, seat,
        card={"headline": "忍住没追高，明看放量确认", "summary": "今天没乱动\n明天盯 600256", "details": "8.11 突破且量比>1.5 才考虑", "focus_stocks": ["600256.SH 广汇能源"]},
        journal={"note": "盘中有点手痒但按计划忍住了", "hypothesis_tag": "P1_ice", "tomorrow_calls": [{"target_trade_date": "2026-12-24", "symbol": "600256", "playbook_id": "P1_ice", "trigger_cond": {"price_gte": 8.11, "min_vol_ratio": 1.5}, "planned_action": "BUY", "invalidation_price": 7.85}]},
        next_wake_rules=[],
        trade_date="20261223",
    )
    assert res["ok"] is True
    assert res["journal_saved"] is True
    assert res["tomorrow_calls_count"] == 1
    assert res["wake_rules_action"] == "unchanged_empty_list"
    assert len(storage.load_wake_rules("xiaoqiao")["rules"]) == 1  # 未被误清空

    deb = read_json_safe(latest_debrief_path(storage, "xiaoqiao"), {})
    assert deb["headline"] == "忍住没追高，明看放量确认"
    assert deb["details"] == "8.11 突破且量比>1.5 才考虑"
    cap_after = storage.load_soul_capsule("xiaoqiao")
    assert cap_after["mood"]["diary"] == "忍住没追高，明看放量确认"
    assert cap_after["top_gems"] == ["主人亲赐小鱼干"]  # 主人批改槽零污染

    jrows = read_jsonl_safe(journal_path(storage, "xiaoqiao"))
    assert len(jrows) == 1 and jrows[0]["tomorrow_calls"][0]["symbol"] == "600256.SH"

    # 2) 非法 tomorrow_calls 整笔拒绝，绝不半截落盘
    with pytest.raises(ArenaValidationError):
        save_debrief_atomic_op(
            storage, seat,
            card={"headline": "应被回滚", "summary": "应被回滚"},
            journal={"note": "坏单", "tomorrow_calls": [{"symbol": "600256", "planned_action": "BUY", "trigger_cond": {"price_gte": 8.0}}]},  # 缺 invalidation_price
        )
    assert read_json_safe(latest_debrief_path(storage, "xiaoqiao"), {})["headline"] == "忍住没追高，明看放量确认"


def test_place_order_hypothesis_tag_passthrough_and_episode_inherit_and_changelog(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    auth = AuthManager(storage)
    seat, _ = auth.create_seat("xq", "小乔")
    seat = storage.mutate_seat("xq", lambda s: s.__setitem__("session_epoch", 1))
    captured_orders: list[dict[str, Any]] = []
    held_qty = {"600256.SH": 0}

    class _FakePanel:
        def preview_order(self, uid: str, payload: dict[str, Any], **kw: Any) -> dict[str, Any]:
            return {"quote": {"last": 8.20, "fresh": True, "limit_up": 9.0, "limit_down": 7.4}, "preview": {"est_amount": 8200.0}}
        def get_universe_detail(self, uid: str, **kw: Any) -> dict[str, Any]:
            pos = {"600256.SH": {"qty": held_qty["600256.SH"], "market_value": held_qty["600256.SH"] * 8.2}} if held_qty["600256.SH"] > 0 else {}
            return {"universe": {"cash": 500000.0, "positions": pos}, "summary": {"equity": 500000.0}, "executions": []}
        def place_order(self, uid: str, payload: dict[str, Any], **kw: Any) -> dict[str, Any]:
            captured_orders.append(dict(payload))
            held_qty["600256.SH"] += int(payload.get("qty") or 1000)
            return {"ok": True, "status": "FILLED", "execution": {"order_id": f"o{len(captured_orders)}", "price": 8.20, "qty": 1000}}

    tracer = ToolTraceRecorder()
    tracer.record("xq", 1, tool="get_stock_brief", ts_codes=["600256.SH"], sections=["quote", "bars"])

    # 首笔按 P1_ice_breakout 建仓 -> sim.logic_tag 必须是 P1_ice_breakout（不再被 horizon 覆写）
    r1 = place_order_op(
        storage, auth, _FakePanel(), tracer, seat,
        session_epoch=1, ts_code="600256.SH", side="BUY", qty=1000, price=8.20,
        thesis="放量突破关键阻力位确认承接", stop_loss_1r=7.85, horizon="1-3d", hypothesis_tag="P1_ice_breakout",
    )
    assert r1["ok"] is True
    assert captured_orders[0]["logic_tag"] == "P1_ice_breakout"

    # 同票未清仓前换标签加仓 -> 自动继承 P1_ice_breakout 并发 warning
    r2 = place_order_op(
        storage, auth, _FakePanel(), tracer, seat,
        session_epoch=1, ts_code="600256.SH", side="BUY", qty=1000, price=8.25,
        thesis="二次放量回踩确认承接加仓", stop_loss_1r=7.85, horizon="1-3d", hypothesis_tag="P2_other",
    )
    assert captured_orders[1]["logic_tag"] == "P1_ice_breakout"
    assert any("EPISODE_TAG_INHERITED" in w for w in r2["warnings"])

    # set_wake_rules 自动记入 strategy_changelog.jsonl
    set_wake_rules_op(
        storage, auth, seat, session_epoch=1,
        rules=[{"rule_id": "r_new", "type": "price_above", "ts_code": "600256.SH", "threshold": 8.5}],
        risk_contract={"max_single_position_pct": 25.0},
        thought="更新风控与哨兵",
    )
    logs = read_jsonl_safe(changelog_path(storage, "xq"))
    targets = {x["target"] for x in logs}
    assert {"risk_contract", "wake_rules"} <= targets


def test_evening_prompt_contains_graded_calls_and_6lines_without_zero_pct_anchor() -> None:
    seat = {"agent_id": "xq", "name": "小乔", "session_epoch": 3}
    p = build_evening_review_prompt(
        seat, kind="nightly_review", trade_date="20261224",
        now_dt=_dt.datetime(2026, 12, 24, 21, 0, tzinfo=TZ_SH),
        market_latest={"amv_regime": "空", "emotion_score": 19.3, "emotion_stage": "退潮", "trend_baseline_ref_pct": 0},
        evolution_ctx={
            "next_trade_date": "2026-12-25",
            "graded_lines": ["- 600256.SH => 【TRIGGERED_BUT_HESITATED】临阵退缩"],
            "summary_6lines": ["1) 宏观气象: HEADWIND", "2) 招式台账: P1", "3) 病因: 无", "4) 踏空: 0", "5) 计划: 100%", "6) 标注: 0%"],
        },
    )
    assert "[ROUTE:DAILY_DEBRIEF]" in p
    assert "TRIGGERED_BUT_HESITATED" in p
    assert "右侧趋势参考=0%" not in p
    assert "2026-12-25" in p
