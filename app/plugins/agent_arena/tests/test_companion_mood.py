# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/tests/test_companion_mood.py · 战绩驱动微饰品 mood & 多宠真实分歧 clash 单测。"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

from app.plugins.agent_arena import companion_mood as _mood
from app.plugins.agent_arena import store as _store
from app.plugins.agent_arena.tests.test_s4_companion import _setup_env

TZ_SH = _store.TZ_SH


def _make_client(tmp_path: Path):
    client, _, store, _, sim_dir = _setup_env(tmp_path)
    return client, store, sim_dir


def test_derive_pet_mood_all_states() -> None:
    now = _dt.datetime(2026, 12, 21, 14, 0, tzinfo=TZ_SH)
    recent_ts = "2026-12-21 10:30:00"
    old_ts = "2026-12-18 10:30:00"

    # sparkle: recent big winning SELL fill
    m_sp = _mood.derive_pet_mood(
        {"agent_id": "a"},
        {"return_pct": 1.2, "positions": []},
        [{"event_type": "ORDER_FILL", "ts": recent_ts, "payload": {"side": "SELL", "pnl_pct": 4.2, "pnl": 850.0}}],
        now_dt=now,
    )
    assert m_sp["mood"] == "sparkle"

    # crown: high return_pct >= 3%
    m_cr1 = _mood.derive_pet_mood({"agent_id": "a"}, {"return_pct": 3.5, "positions": [{"ts_code": "600036.SH"}]}, [], now_dt=now)
    assert m_cr1["mood"] == "crown"

    # crown: winning streak >= 2 (older fills so sparkle doesn't preempt)
    m_cr2 = _mood.derive_pet_mood(
        {"agent_id": "a"},
        {"return_pct": 1.0, "positions": [{"ts_code": "600036.SH"}]},
        [
            {"event_type": "ORDER_FILL", "ts": old_ts, "payload": {"side": "SELL", "pnl_pct": 1.1}},
            {"event_type": "ORDER_FILL", "ts": old_ts, "payload": {"side": "SELL", "pnl_pct": 0.8}},
        ],
        now_dt=now,
    )
    assert m_cr2["mood"] == "crown" and m_cr2["win_streak"] >= 2

    # bandage: drawdown <= -3%
    m_bd1 = _mood.derive_pet_mood({"agent_id": "a"}, {"return_pct": -3.4, "positions": [{"ts_code": "600036.SH"}]}, [], now_dt=now)
    assert m_bd1["mood"] == "bandage"

    # bandage: recent losing SELL fill
    m_bd2 = _mood.derive_pet_mood(
        {"agent_id": "a"},
        {"return_pct": -0.5, "positions": []},
        [{"event_type": "ORDER_FILL", "ts": recent_ts, "payload": {"side": "SELL", "pnl": -320.0}}],
        now_dt=now,
    )
    assert m_bd2["mood"] == "bandage"

    # yawn: flat cash & no recent actions
    m_yw = _mood.derive_pet_mood({"agent_id": "a"}, {"return_pct": 0.0, "positions": []}, [], now_dt=now)
    assert m_yw["mood"] == "yawn"

    # neutral: has position, modest return, no recent big win/loss
    m_nt = _mood.derive_pet_mood({"agent_id": "a"}, {"return_pct": 0.6, "positions": [{"ts_code": "600036.SH"}]}, [], now_dt=now)
    assert m_nt["mood"] == "neutral"


def _set_online(store: _store.ArenaPluginStore, agent_id: str) -> None:
    import json
    reg_p = store.base_dir / "registry.json"
    doc = json.loads(reg_p.read_text(encoding="utf-8"))
    doc["agents"][agent_id]["status"] = "ONLINE"
    reg_p.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")


def test_multi_pet_clash_and_single_pet_degrade(tmp_path: Path) -> None:
    client, store, _ = _make_client(tmp_path)
    client.post("/api/p/agent_arena/seats", json={"agent_id": "bull_cat", "name": "多头猫"})
    s_bull = store.get_seat("bull_cat")
    _set_online(store, "bull_cat")
    store.append_event(s_bull, "ORDER_SUBMIT", {"ts_code": "600036.SH", "side": "BUY"})

    # Single pet -> has_clash must be False
    r1 = client.get("/api/p/agent_arena/companion/state?agent_id=bull_cat&code=600036.SH").json()
    assert r1["companion"]["mood"]["mood"] in _mood.MOOD_META
    assert r1["companion"]["clash"]["has_clash"] is False

    # Add second pet with opposing ORDER_PASS on the same stock
    client.post("/api/p/agent_arena/seats", json={"agent_id": "bear_fox", "name": "谨慎狐"})
    s_bear = store.get_seat("bear_fox")
    _set_online(store, "bear_fox")
    store.append_event(s_bear, "ORDER_PASS", {"ts_code": "600036.SH", "reason": "高位观望"})

    r2 = client.get("/api/p/agent_arena/companion/state?agent_id=bull_cat&code=600036.SH").json()
    clash = r2["companion"]["clash"]
    assert clash["has_clash"] is True
    assert clash["ts_code"] == "600036.SH"
    assert len(clash["sides"]) == 2
    stances = {x["stance"] for x in clash["sides"]}
    assert stances == {"bullish", "cautious"}
