# -*- coding: utf-8 -*-
"""Batch D 回归测试：不再向 Agent 唤醒/晚间复盘 Prompt 与 arena_save_debrief 回执注入 384KB 会话文件超重日切提醒，保留 skill_sync_note 与战役完赛提示。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.evolution_ops import save_debrief_atomic_op
from tools.agent_arena.nightly_review import build_evening_review_prompt
from tools.agent_arena.storage import ArenaStorage, TZ_SH
from tools.agent_arena.wake_context_pack import build_tiered_wake_packet, inspect_session_rollover


def test_batch_d_suppress_384kb_rollover_hints_preserve_skill_sync_and_panel_inspect(tmp_path: Path) -> None:
    big_sess = tmp_path / "sess_5mb.jsonl"
    big_sess.write_bytes(b"x" * (540 * 1024))

    st = ArenaStorage(tmp_path / "agent_arena")
    auth = AuthManager(st)
    seat, _ = auth.create_seat("zx", "知夏")
    seat = st.mutate_seat("zx", lambda s: s.update({
        "status": "ONLINE", "session_epoch": 20,
        "bound_session": {
            "session_id": "s_zx", "session_path": str(big_sess), "state": "BOUND",
            "binding_source": "bind_tag", "auto_wake_enabled": True, "agent_id": "zx",
        },
    }))

    # 1. inspect_session_rollover 状态数据仍保留供面板后台查询，但不产出面向 agent 的换会话 hint 文案
    info = inspect_session_rollover(seat)
    assert info["needs_rollover"] is True and info["threshold_kb"] == 384
    assert info["hint"] == ""

    # 2. 09:00 唤醒脉冲即使传入 rollover_info 也不再向 wake_prompt 拼接 [日切轻装提醒]，但保留 skill_sync_note
    now_dt = _dt.datetime(2026, 12, 25, 9, 0, 5, tzinfo=TZ_SH)
    pkt = build_tiered_wake_packet(
        seat=seat,
        rules=[{"rule_id": "pulse_0900", "type": "schedule_time", "at": "09:00"}],
        summaries=["定时脉冲 09:00 到达"],
        target_snapshots=[{}],
        market_overview={"latest": {"amv_regime": "震荡", "emotion_score": 45}},
        now_dt=now_dt,
        rollover_info={"needs_rollover": True, "hint": "假警报"},
        is_tier_a=True,
        skill_sync_note="[技能热同步] 已自动更新 SKILL.md",
    )
    assert "日切轻装提醒" not in pkt["wake_prompt"]
    assert "假警报" not in pkt["wake_prompt"]
    assert "[技能热同步] 已自动更新 SKILL.md" in pkt["wake_prompt"]

    # 3. 晚间 21:00 复盘与周日体检 Prompt 不含 [日切轻装提醒]，且严格保留 skill_sync_note
    for kind in ("nightly_review", "weekly_review"):
        ev_prompt = build_evening_review_prompt(
            seat, kind=kind, trade_date="20261225", now_dt=_dt.datetime(2026, 12, 25, 21, 0, 5, tzinfo=TZ_SH),
            market_latest={"amv_regime": "震荡", "emotion_score": 45},
            skill_sync_note="[技能热同步] 晚间规约已更新",
        )
        assert "日切轻装提醒" not in ev_prompt
        assert "[技能热同步] 晚间规约已更新" in ev_prompt

    # 4. arena_save_debrief 回执不再夹带 context_rollover 顶层提醒字段
    res = save_debrief_atomic_op(st, seat, session_epoch=20, card={"headline": "守纪观望", "summary": "按纪律空仓观察"})
    assert "context_rollover" not in res

    # 5. replay_ops.py 战役完赛 context_rollover_hint 保持原样未动
    replay_src = (Path(__file__).resolve().parents[1] / "replay_ops.py").read_text(encoding="utf-8")
    assert "context_rollover_hint" in replay_src
