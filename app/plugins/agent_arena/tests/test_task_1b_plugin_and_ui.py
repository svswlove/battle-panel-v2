# -*- coding: utf-8 -*-
"""Task 1B 插件侧单测：onboard_meta / campaigns / invites 提示词升级与老席位无损迁移（零 create_app）。"""
from __future__ import annotations

import json
from pathlib import Path

from app.plugins.agent_arena.campaigns import render_campaign_exam_prompt
from app.plugins.agent_arena.invites import create_pending_invite
from app.plugins.agent_arena.onboard_meta import render_invite_prompt_v3, render_resume_prompt_v3
from app.plugins.agent_arena.store import ArenaPluginStore


def test_plugin_prompts_use_builtin_skill_seat_dir_and_anticheat(tmp_path: Path) -> None:
    store = ArenaPluginStore(base_dir=tmp_path / "data" / "panel_v2" / "agent_arena", mcp_port=8819)
    seat, tok, inv_prompt = store.create_seat("p1b_cat", "插件猫", scope="readonly_companion")
    assert seat["scope"] == "readonly_companion"
    assert seat["seat_dir"] == (store.base_dir / "seats" / "p1b_cat").as_posix()
    assert tok not in seat.get("seat_dir", "")

    for txt in (
        inv_prompt,
        render_invite_prompt_v3(seat, tok, base_dir=store.base_dir),
        render_resume_prompt_v3(seat, base_dir=store.base_dir),
        render_campaign_exam_prompt(seat, start_date="20261201", campaign_days=5, base_dir=store.base_dir),
    ):
        assert "examples/agent_skills/agent-arena/" in txt
        assert "--seat-dir" in txt
        assert seat["seat_dir"] in txt
        assert "seat_profile.md" in txt

    exam = render_campaign_exam_prompt(seat, start_date="20261201", campaign_days=5, base_dir=store.base_dir)
    assert "WebSearch" in exam and "WebFetch" in exam and "夏天-activity/每日复盘/" in exam

    inv_res = create_pending_invite(store, "p1b_inv", "邀请猫", scope="readonly_companion", sim_base_dir=tmp_path / "sim")
    assert inv_res["invite"]["scope"] == "readonly_companion"
    assert "--seat-dir" in inv_res["invite"]["onboard_cmd"]
    assert "examples/agent_skills/agent-arena/scripts/arena_client.py" in inv_res["invite"]["onboard_cmd"]


def test_plugin_store_auto_migrates_legacy_seat_profile(tmp_path: Path) -> None:
    arena_dir = tmp_path / "data" / "panel_v2" / "agent_arena"
    store = ArenaPluginStore(base_dir=arena_dir, mcp_port=8819)
    legacy_dir = tmp_path / "ws" / ".agents" / "skills" / "agent-arena-leg_cat"
    legacy_dir.mkdir(parents=True)
    profile = "# 插件侧老席位哲学\n- 不追高\n"
    (legacy_dir / "seat_profile.md").write_text(profile, encoding="utf-8")
    (legacy_dir / ".arena_secret.json").write_text(json.dumps({"agent_id": "leg_cat", "token": "arena_tok_leg"}), encoding="utf-8")
    arena_dir.mkdir(parents=True, exist_ok=True)
    (arena_dir / "registry.json").write_text(json.dumps({
        "schema_version": 1,
        "agents": {"leg_cat": {"agent_id": "leg_cat", "name": "老猫", "sim_uid": "arena_leg_cat", "skill_dir": str(legacy_dir)}},
    }, ensure_ascii=False), encoding="utf-8")

    seat = store.get_seat("leg_cat")
    assert seat is not None
    new_dir = store.seat_dir("leg_cat")
    assert seat["seat_dir"] == new_dir.as_posix()
    assert (new_dir / "seat_profile.md").read_text(encoding="utf-8") == profile
    assert (legacy_dir / "seat_profile.md").is_file()
