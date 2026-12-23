# -*- coding: utf-8 -*-
"""Regression tests for 2026-12-23 cat arena feedback on sim plugin (zero create_app)."""
from __future__ import annotations

from pathlib import Path

from app.plugins.sim._helpers import live_quote_phase
from app.plugins.sim.market_data import SimMarketData, _derive_gate_status
from app.plugins.sim.matching import audit_discipline


class _ReviewDirCtx:
    def __init__(self, review_dir: Path) -> None:
        self._review_dir = review_dir

    def text_dir(self, name: str) -> Path | None:
        return self._review_dir if name == "daily_review" else None


def test_daily_review_blocks_inline_weekend_backfill_header(tmp_path: Path) -> None:
    rdir = tmp_path / "reviews"
    rdir.mkdir()
    (rdir / "日复盘 2026-12-04.md").write_text(
        "# 日复盘 2026-12-04（周五 · 放量破位）\n\n"
        "> 数据时点：**20261204 收盘**｜⚠ **延后执行**：本文件写于 2026-12-06 周日晚（周末补周五场），"
        "MD 日期=交易日，含 12-05～12-06 增量消息｜六格 `review_six_build` 12-06 20:00\n"
        "正文含周末增量消息...\n",
        encoding="utf-8",
    )
    (rdir / "日复盘 2026-12-08.md").write_text(
        "# 日复盘 2026-12-08（周二）\n\n"
        "> 数据时点：20261208 收盘｜下次更新日期：2026-12-09\n"
        "> 今日新挂（2026-12-09 到期）：H20261208-1\n"
        "正常当日复盘正文。\n",
        encoding="utf-8",
    )
    md = SimMarketData(ctx=_ReviewDirCtx(rdir))

    leaked = md.get_daily_review("20261204")
    assert leaked["found"] is True
    assert leaked["future_filtered"] is True
    assert leaked["written_date"] == "2026-12-06"
    assert leaked["content"] == ""

    clean = md.get_daily_review("20261208")
    assert clean["found"] is True
    assert clean["future_filtered"] is False
    assert "正常当日复盘正文" in clean["content"]

    # 覆盖历史复盘全语料写法：生成于 / 实际写于 MM-DD（无年份） / 实际撰写 / 执行时点
    cases = [
        ("20261211", "日复盘 2026-12-11.md", "> 数据时点：2026-12-11｜⚠ **周末延后执行**：生成于 2026-12-14 00:50\n正文", "2026-12-14"),
        ("20261106", "日复盘 2026-11-06.md", "> ⏱ 周末延后执行：MD 日期 = 交易日 11-06，实际写于 11-08 20:0x（周日）\n正文", "2026-11-08"),
        ("20261023", "日复盘 2026-10-23.md", "> **本篇为周末延后执行**：MD 日期=交易日 2026-10-23，实际撰写 2026-10-25 20:5x\n正文", "2026-10-25"),
        ("20260918", "日复盘 2026-09-18.md", "> **本次执行时点：2026-09-20 夜间（延后执行周末版）**\n正文", "2026-09-20"),
        ("20260911", "日复盘 2026-09-11.md", "# 日复盘\n\n\n\n\n> **周末版**：消息面覆盖至 9/13 周日\n正文", "2026-09-13"),
        ("20261120", "日复盘 2026-11-20.md", "# 日复盘\n\n> 本文件为**周末版**，实际执行 2026-11-22 21:10\n正文", "2026-11-22"),
        ("20260828", "日复盘 2026-08-28.md", "# 日复盘\n\n> 执行于 2026-08-30\n" + "\n" * 30 + "## 周末消息面（8/29-8/30）\n正文", "2026-08-30"),
        ("20260821", "日复盘 2026-08-21.md", "\n" * 33 + "## 周末消息面（8/22-8/23）\n正文", "周末消息面（8/22"),
        ("20261022", "日复盘 2026-10-22.md", "# 日复盘\n" + "正文\n" * 180 + "> 复盘执行时点：2026-10-23 02:30–03:10（延后执行）\n", "2026-10-23"),
    ]
    for d8, fn, txt, exp_written in cases:
        (rdir / fn).write_text(txt, encoding="utf-8")
        got = md.get_daily_review(d8)
        assert got["future_filtered"] is True and got["written_date"] == exp_written and got["content"] == ""


def test_live_quote_phase_distinguishes_0925_open_auction() -> None:
    assert live_quote_phase("08:30:00") == "pre_open"
    assert live_quote_phase("09:24:59") == "pre_open"
    assert live_quote_phase("09:25:00") == "open_auction"
    assert live_quote_phase("09:29:59") == "open_auction"
    assert live_quote_phase("09:30:00") == "intraday"
    assert live_quote_phase("14:59:00") == "intraday"
    assert live_quote_phase("15:00:00") == "post_close"


def test_audit_discipline_red_gate_includes_gate_details_and_auto_clears_on_warmth() -> None:
    human_state = {"initial_cash": 500000.0, "cash": 500000.0, "positions": {}, "meta": {}}
    arena_state = {"initial_cash": 500000.0, "cash": 500000.0, "positions": {}, "meta": {"arena_agent_id": "xiaoqiao"}}
    order = {"ts_code": "600256.SH", "side": "BUY", "qty": 9100, "price": 8.24, "change_pct": 8.5}

    env_ice = {
        "regime": {"state": "空"},
        "sentiment": {"stage": "冰点", "score": 39.09},
        "position_cap_pct": 15,
        "gate_status": _derive_gate_status("空", "冰点", 15),
    }
    # 人类模拟盘：维持 RED_GATE / CHASING_HIGH 纪律提醒与冷静期确认
    res_human = audit_discipline(order, human_state, env_ice)
    assert "RED_GATE" in res_human["flag_codes"]
    assert "CHASING_HIGH" in res_human["flag_codes"]
    assert res_human["requires_cooldown"] is True
    assert "39.09" in res_human["flags"][0]["detail"]

    # Agent Arena 席位：去单一流派择时钢印，冰点弱转强或 >7% 突破均零拦截、零违纪标签，仅保留客观遥测
    res_ice = audit_discipline(order, arena_state, env_ice)
    assert res_ice["flag_codes"] == []
    assert res_ice["requires_cooldown"] is False
    assert res_ice["is_compliant"] is True
    gd = res_ice["gate_details"]
    assert gd["arena_blocking"] is False
    assert gd["amv_regime"] == "空"
    assert gd["sentiment_stage"] == "冰点"
    assert gd["sentiment_score"] == 39.09
    assert gd["trend_baseline_ref_pct"] == 15
    assert "bear_and_ebb_or_ice" in gd["red_triggers"]

    env_warm = {
        "regime": {"state": "空"},
        "sentiment": {"stage": "分歧", "score": 43.16},
        "position_cap_pct": 15,
        "gate_status": _derive_gate_status("空", "分歧", 15),
    }
    res_warm = audit_discipline(order, human_state, env_warm)
    assert "RED_GATE" not in res_warm["flag_codes"]
    assert res_warm["gate_details"]["gate_status"] == "yellow"
    assert res_warm["is_compliant"] is True

    env_cap0 = {
        "regime": {"state": "空"},
        "sentiment": {"stage": "分歧", "score": 43.16},
        "position_cap_pct": 0,
        "gate_status": _derive_gate_status("空", "分歧", 0),
    }
    res_cap0_human = audit_discipline(order, human_state, env_cap0)
    assert "RED_GATE" in res_cap0_human["flag_codes"]
    assert "position_cap_zero" in res_cap0_human["gate_details"]["red_triggers"]
    res_cap0_arena = audit_discipline(order, arena_state, env_cap0)
    assert res_cap0_arena["flag_codes"] == []
    assert res_cap0_arena["requires_cooldown"] is False
