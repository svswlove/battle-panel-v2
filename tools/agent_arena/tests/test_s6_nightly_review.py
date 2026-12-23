# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_s6_nightly_review.py · S6 晚 21:00 复盘与周日清理隔离单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import Any

from tools.agent_arena.auth import AuthManager
from tools.agent_arena.nightly_review import (
    DEBRIEF_MAX_CHARS,
    DEBRIEF_MAX_LINES,
    build_evening_review_prompt,
    compress_intraday_thoughts,
    latest_debrief_path,
    resolve_evening_review_kind,
    run_evening_reviews,
    save_compact_debrief,
    truncate_debrief_text,
)
from tools.agent_arena.sdk_templates import build_skill_markdown
from tools.agent_arena.storage import ArenaStorage, TZ_SH, read_json_safe, read_jsonl_safe
from tools.agent_arena.wake_loop import run_once


class _FakePanel:
    def get_market_overview(self) -> dict[str, Any]:
        return {"latest": {"trade_date": "20261221", "amv_regime": "BULL", "position_cap_pct": 70, "emotion_score": 62}}

    def get_sector_leaders(self, *, level: str = "L2", top_n: int = 8, sector_code: str | None = None) -> dict[str, Any]:
        return {"mainline_top": [], "rank_top": []}

    def get_stock_brief(self, ts_code: str, *, daily_limit: int = 30, include_news: bool = True, style_profile: str = "balanced") -> dict[str, Any]:
        return {}

    def get_universe_detail(self, sim_uid: str) -> dict[str, Any]:
        return {"universe": {"cash": 100000.0}, "positions_list": []}


def _make_bound_seat(
    storage: ArenaStorage,
    agent_id: str,
    *,
    hana_agent_id: str = "exec-helper",
    arena_enabled: bool | None = None,
    status: str = "ONLINE",
    binding_source: str = "bind_tag",
    auto_wake_enabled: bool = True,
) -> dict[str, Any]:
    auth = AuthManager(storage)
    auth.create_seat(agent_id, f"宠物{agent_id}", ap_daily_budget=6, wake_transport="bound_session")

    def _mut(s: dict[str, Any]) -> None:
        s["status"] = status
        s["session_epoch"] = 2
        s["bound_session"] = {
            "host": "hana",
            "agent_id": hana_agent_id,
            "session_id": f"sess_{agent_id}",
            "state": "BOUND",
            "binding_source": binding_source,
            "auto_wake_enabled": auto_wake_enabled,
        }
        if arena_enabled is not None:
            s["arena_enabled"] = arena_enabled

    return storage.mutate_seat(agent_id, _mut)


def test_cadence_trading_days_incl_fri_sat_skip_sun_weekly() -> None:
    # 2026-12-21 is Monday; Spec v1.1: trading days (incl. Friday) -> nightly_review; Saturday -> None; Sunday -> weekly_review
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 21, 20, 59, tzinfo=TZ_SH)) is None
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 21, 21, 0, tzinfo=TZ_SH)) == "nightly_review"   # Mon
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 22, 21, 15, tzinfo=TZ_SH)) == "nightly_review"  # Tue
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 23, 22, 0, tzinfo=TZ_SH)) == "nightly_review"   # Wed
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 24, 21, 5, tzinfo=TZ_SH)) == "nightly_review"   # Thu
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 25, 21, 15, tzinfo=TZ_SH)) == "nightly_review"  # Fri (trading day)
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 25, 21, 15, tzinfo=TZ_SH), holidays={"20261225"}) is None  # holiday skip
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 26, 21, 15, tzinfo=TZ_SH)) is None              # Sat
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 27, 21, 0, tzinfo=TZ_SH)) == "weekly_review"    # Sun
    assert resolve_evening_review_kind(_dt.datetime(2026, 12, 27, 23, 36, tzinfo=TZ_SH)) is None


def test_run_once_dedupe_fri_sat_quiet_and_sun_weekly(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _make_bound_seat(storage, "cat1")
    panel = _FakePanel()
    sent: list[tuple[str, str]] = []

    def _deliver(seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append((seat["agent_id"], prompt))
        return {"transport": "bound_session", "delivered": True, "session_id": seat["bound_session"]["session_id"]}

    # Monday 21:05 -> nightly_review wakes once
    t_mon = _dt.datetime(2026, 12, 21, 21, 5, tzinfo=TZ_SH)
    r_mon1 = run_once(storage, panel, now=t_mon, bound_deliver_fn=_deliver)
    ev_mon1 = [h for h in r_mon1["hits"] if h.get("review_kind") == "nightly_review"]
    assert len(ev_mon1) == 1
    assert ev_mon1[0]["ap_exempt"] is True
    assert "无需事先请示" in sent[-1][1]
    assert "严禁删除任何原始交易账本" in sent[-1][1]
    assert "严禁写小作文" in sent[-1][1]

    # Same Monday evening -> deduped via last_nightly_date8; 21:15 must NOT double-wake pulse_2115
    r_mon2 = run_once(storage, panel, now=_dt.datetime(2026, 12, 21, 21, 15, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert [h for h in r_mon2["hits"] if h.get("review_kind") == "nightly_review" or h["rule_id"] == "pulse_2115"] == []
    st_mon = read_json_safe(storage.agent_dir("cat1") / "wake_state.json", {})
    assert st_mon.get("last_nightly_date8") == "20261221"

    # Friday 21:20 -> trading day runs DAILY_DEBRIEF once (and does not fire pulse_2115)
    from tools.agent_arena.storage import atomic_write_json
    atomic_write_json(storage.agent_dir("cat1") / "wake_state.json", {
        "trade_date": "20261225",
        "fired": {pid: "2026-12-25T15:00:00+08:00" for pid in ("pulse_0900", "pulse_0925", "pulse_1230", "pulse_1440")},
        "last_nightly_date8": "20261221",
        "last_weekly_date8": "",
    })
    before_fri = len(sent)
    r_fri = run_once(storage, panel, now=_dt.datetime(2026, 12, 25, 21, 20, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert [h.get("review_kind") for h in r_fri["hits"] if h.get("review_kind")] == ["nightly_review"]
    assert [h for h in r_fri["hits"] if h["rule_id"] == "pulse_2115"] == []
    assert len(sent) == before_fri + 1

    # Saturday 21:20 -> completely quiet
    r_sat = run_once(storage, panel, now=_dt.datetime(2026, 12, 26, 21, 20, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert r_sat.get("skipped") == "off_trading_hours"
    assert r_sat["hits"] == []

    # Sunday 21:05 -> weekly_review wakes once and dedupes
    t_sun = _dt.datetime(2026, 12, 27, 21, 5, tzinfo=TZ_SH)
    r_sun1 = run_once(storage, panel, now=t_sun, bound_deliver_fn=_deliver)
    assert [h["review_kind"] for h in r_sun1["hits"]] == ["weekly_review"]
    assert "周日 21:00 周度流派体检" in sent[-1][1]

    r_sun2 = run_once(storage, panel, now=_dt.datetime(2026, 12, 27, 21, 30, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert r_sun2["hits"] == []
    st_sun = read_json_safe(storage.agent_dir("cat1") / "wake_state.json", {})
    assert st_sun.get("last_weekly_date8") == "20261227"


def test_arena_disabled_and_zhixia_blocked(tmp_path: Path) -> None:
    storage = ArenaStorage(tmp_path)
    _make_bound_seat(storage, "ok_pet", hana_agent_id="exec-helper")
    _make_bound_seat(storage, "off_pet", hana_agent_id="exec-helper", arena_enabled=False)
    _make_bound_seat(storage, "zx_verified", hana_agent_id="zhixia", binding_source="bind_tag", auto_wake_enabled=True)
    _make_bound_seat(storage, "zx_unverified", hana_agent_id="zhixia", binding_source="legacy_unverified", auto_wake_enabled=False)
    sent: list[str] = []

    def _deliver(seat: dict[str, Any], prompt: str) -> dict[str, Any]:
        sent.append(seat["agent_id"])
        return {"transport": "bound_session", "delivered": True, "session_id": "s1"}

    t_mon = _dt.datetime(2026, 12, 21, 21, 0, tzinfo=TZ_SH)
    res = run_evening_reviews(storage, now=t_mon, bound_deliver_fn=_deliver)
    assert sorted(h["agent_id"] for h in res["hits"]) == ["ok_pet", "zx_verified"]
    assert sorted(sent) == ["ok_pet", "zx_verified"]
    reasons = {x["agent_id"]: x["reason"] for x in res["skipped_seats"]}
    assert reasons["off_pet"] == "seat_arena_disabled"
    assert reasons["zx_unverified"] == "binding_unverified"

    # Global arena_enabled=false skips everything
    from tools.agent_arena.storage import atomic_write_json
    reg_p = storage.base_dir / "registry.json"
    reg = read_json_safe(reg_p, {})
    reg["arena_enabled"] = False
    atomic_write_json(reg_p, reg)
    res_off = run_evening_reviews(storage, now=_dt.datetime(2026, 12, 22, 21, 0, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert res_off.get("skipped") == "arena_disabled"
    assert res_off["hits"] == []

    # Re-enable global; per-seat arena_enabled=False must also be skipped by wake_loop.run_once
    reg["arena_enabled"] = True
    atomic_write_json(reg_p, reg)
    r_loop = run_once(storage, _FakePanel(), now=_dt.datetime(2026, 12, 22, 9, 2, tzinfo=TZ_SH), bound_deliver_fn=_deliver)
    assert "off_pet" not in [h["agent_id"] for h in r_loop["hits"]]


def test_debrief_truncation_ledger_preservation_and_skill_prompt(tmp_path: Path) -> None:
    long_text = "# 标题\n第一行总结今日主线切换\n第二行调整了观察池与1R防线\n第三行明日关注600036突破\n第四行不应保留\n" + ("很长" * 160)
    capped = truncate_debrief_text(long_text)
    assert len(capped) <= DEBRIEF_MAX_CHARS
    assert len(capped.splitlines()) <= DEBRIEF_MAX_LINES
    assert "第四行" not in capped

    storage = ArenaStorage(tmp_path)
    _make_bound_seat(storage, "cat2")
    storage.append_event(
        agent_id="cat2", sim_uid="arena_cat2", mode="live_paper", session_epoch=2,
        event_type="ORDER_FILL", trade_date="20261221", sim_time="10:15:00",
        payload={"ts_code": "600036.SH", "side": "BUY", "qty": 100},
    )
    for i in range(25):
        storage.append_event(
            agent_id="cat2", sim_uid="arena_cat2", mode="live_paper", session_epoch=2,
            event_type="TOOL_SCAN", trade_date="20261221", sim_time="10:20:00",
            payload={"tool": "get_stock_brief", "i": i},
        )
    comp = compress_intraday_thoughts(storage, "cat2", keep_recent=20)
    assert comp["raw_ledger_preserved"] == 1
    assert comp["compressible_scans"] == 5
    # Raw trade ledger remains untouched in events.jsonl
    ev_rows = read_jsonl_safe(storage.agent_dir("cat2") / "events.jsonl")
    assert sum(1 for r in ev_rows if r.get("event_type") == "ORDER_FILL") == 1

    saved = save_compact_debrief(
        storage, "cat2", kind="nightly_review", trade_date="20261221",
        summary=long_text, focus_stocks=["600036.SH 突破", "300750.SZ 回踩", "多余第三个"],
        session_id="sess_cat2",
    )
    assert len(saved["summary"]) <= DEBRIEF_MAX_CHARS
    assert len(saved["focus_stocks"]) == 2
    assert read_json_safe(latest_debrief_path(storage, "cat2"), {}).get("kind") == "nightly_review"

    skill_md = build_skill_markdown({"agent_id": "cat2", "name": "宠物cat2"})
    assert "21:00" in skill_md and "arena_save_debrief" in skill_md and "无需事先请示" in skill_md and "严禁删除任何原始交易账本" in skill_md
    p_txt = build_evening_review_prompt({"agent_id": "cat2", "name": "宠物cat2", "session_epoch": 2}, kind="nightly_review", trade_date="20261221", now_dt=_dt.datetime(2026, 12, 21, 21, 0, tzinfo=TZ_SH), market_latest=None)
    assert "专属绑定会话" in p_txt and "AMV=None" not in p_txt and "arena_save_debrief" in p_txt


def test_mcp_arena_save_debrief_and_atomic_wake_state(tmp_path: Path) -> None:
    from tools.agent_arena.auth import ArenaError
    from tools.agent_arena.mcp_server import ALL_TOOL_NAMES, dispatch_tool_call
    from tools.agent_arena.nightly_review import thought_archive_path, update_wake_state_atomic
    from tools.agent_arena.sdk_templates import build_seat_profile_markdown
    from tools.agent_arena.service import ArenaService

    assert "arena_save_debrief" in ALL_TOOL_NAMES
    assert "21:00" in build_seat_profile_markdown({"agent_id": "cat3", "name": "猫3"})
    assert "21:15" not in build_seat_profile_markdown({"agent_id": "cat3", "name": "猫3"})

    storage = ArenaStorage(tmp_path)
    auth = AuthManager(storage)
    _, tok_ok = auth.create_seat("cat3", "猫3", wake_transport="bound_session")
    storage.mutate_seat("cat3", lambda s: s.update({"status": "ONLINE", "bound_session": {"host": "hana", "agent_id": "exec-helper", "session_id": "s3", "state": "BOUND", "binding_source": "bind_tag", "auto_wake_enabled": True}}))
    _, tok_zx = auth.create_seat("zx3", "智夏未验", wake_transport="bound_session")
    storage.mutate_seat("zx3", lambda s: s.update({"status": "ONLINE", "bound_session": {"host": "hana", "agent_id": "zhixia", "session_id": "sz", "state": "BOUND"}}))

    for i in range(24):
        storage.append_event(
            agent_id="cat3", sim_uid="arena_cat3", mode="live_paper", session_epoch=1,
            event_type="TOOL_SCAN", trade_date="20261221", sim_time="10:00:00",
            payload={"tool": "get_stock_brief", "thought": f"scan-{i}"},
        )
    svc = ArenaService(storage, auth, _FakePanel())
    res = dispatch_tool_call(svc, "arena_save_debrief", tok_ok, {
        "kind": "weekly_review",
        "trade_date": "20261227",
        "summary": "本周严守1R纪律\n减配高波动题材\n下周关注600036回踩",
        "focus_stocks": ["600036.SH", "300750.SZ", "000001.SZ"],
    })
    assert res["ok"] is True
    assert len(res["debrief"]["focus_stocks"]) == 2
    assert res["archive"]["archive_written"] is True
    assert thought_archive_path(storage, "cat3").is_file()
    assert read_json_safe(latest_debrief_path(storage, "cat3"), {}).get("kind") == "weekly_review"

    try:
        dispatch_tool_call(svc, "arena_save_debrief", tok_zx, {"summary": "应被拦截"})
        raise AssertionError("unverified binding should be blocked")
    except ArenaError as exc:
        assert exc.error_code in ("wake_disabled", "binding_unverified")

    # Atomic wake_state update preserves both fired and last_nightly_date8
    update_wake_state_atomic(storage, "cat3", "20261221", lambda st: st.__setitem__("last_nightly_date8", "20261221"))
    update_wake_state_atomic(storage, "cat3", "20261221", lambda st: st["fired"].__setitem__("pulse_0900", "2026-12-21T09:00:00+08:00"))
    wst = read_json_safe(storage.agent_dir("cat3") / "wake_state.json", {})
    assert wst["last_nightly_date8"] == "20261221" and "pulse_0900" in wst["fired"]
