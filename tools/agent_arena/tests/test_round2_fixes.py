# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_round2_fixes.py · 二轮实测 P1/P2 回归：跨日缓存分日、回放盘口新鲜度、跨日连续交易钟、步进限幅文案。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from tools.agent_arena import spectate_pacing as _pacing
from tools.agent_arena.auth import AuthManager
from tools.agent_arena.panel_client import PanelClient, _infer_quote_fresh
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, now_str


def test_infer_quote_fresh_replay_compares_with_sim_date_not_wall_clock() -> None:
    q = {"last": 10.0, "pre_close": 9.8, "quote_time": "09:45:00", "asof": "2026-12-04 09:45:00", "asks": [{"price": 10.01, "vol": 10}], "source": "eltdx:depth(0x0547)+ticks(0x0fc5)"}
    assert _infer_quote_fresh(q, sim_date="20261204") == (True, "replay_quote_date")
    assert _infer_quote_fresh(q, sim_date="2026-12-07") == (False, "stale_quote_date")
    assert _infer_quote_fresh({**q, "source": "sim:replay"}) == (True, "replay_quote")
    # 现实盘口仍按当天日期判旧（回归：不放松非回放场景）
    assert _infer_quote_fresh(q) == (False, "stale_quote_date")


def _overview_client(state: dict[str, Any]) -> PanelClient:
    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/api/p/amv/summary":
            d = state["day"]
            return httpx.Response(200, json={
                "trade_date": f"2026-12-{d:02d}", "asof": f"2026-12-{d:02d} 08:30:00", "phase": "pre_open",
                "amv_pct": 0.5, "regime": {"state": "多"}, "position_cap": {"final_pct": 55}, "breadth": {"up": 10, "down": 5},
            })
        if p == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261204", "live_phase": "CLOSE", "score": 30.0})
        if p == "/api/panic":
            return httpx.Response(200, json={"ok": True, "trade_date": "2026-12-04", "value": 10.0, "series": []})
        if p == "/api/p/sim/universes":
            return httpx.Response(200, json={"ok": True, "universe": {"uid": "arena_ov", "mode": "live_paper", "cash": 500000.0}})
        if p.startswith("/api/p/sim/universe/"):
            return httpx.Response(404, json={"detail": "nope"})
        return httpx.Response(404, json={"detail": p})

    return PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=60.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )


def test_market_overview_cache_is_day_scoped_across_day_roll(tmp_path: Path) -> None:
    state: dict[str, Any] = {"day": 4}
    cli = _overview_client(state)
    ov1 = cli.get_market_overview(sim_session="tm_day", sim_day="20261204#1", compact=True)
    assert ov1["latest"]["trade_date"] == "2026-12-04" and ov1["latest"]["amv_regime"] == "多"
    # 面板侧跨入次日（无论是否走过 replay_ops）：分日标签变了就绝不复用前一日缓存
    state["day"] = 7
    ov2 = cli.get_market_overview(sim_session="tm_day", sim_day="20261207#2", compact=True)
    assert ov2["latest"]["trade_date"] == "2026-12-07"
    # 对照：不带分日标签时同一 sim_session 键在 TTL 内会复用旧日快照（P1 缓存缺口）
    assert cli.get_market_overview(sim_session="tm_bare", compact=True)["latest"]["trade_date"] == "2026-12-07"
    state["day"] = 8
    assert cli.get_market_overview(sim_session="tm_bare", compact=True)["latest"]["trade_date"] == "2026-12-07"
    # invalidate_session_cache 的分前缀清理对带标签的键仍生效
    cli.invalidate_session_cache("tm_bare")
    assert cli.get_market_overview(sim_session="tm_bare", compact=True)["latest"]["trade_date"] == "2026-12-08"

    # 服务层端到端：camp 跨日后（即使未走 invalidate）市场全景即刻刷新到新交易日
    storage = ArenaStorage(tmp_path / "arena_ov")
    auth = AuthManager(storage)
    _, tok = auth.create_seat("ov_cat", "全景猫")
    svc = ArenaService(storage, auth, cli)
    svc.arena_checkin(tok)
    base_camp = {"replay_uid": "tm_ov", "agent_id": "ov_cat", "status": "ACTIVE", "blind_mode": False, "blind_spec": None,
                 "start_date": "20261204", "trade_date": "20261204", "day_index": 1, "campaign_days": 3, "sim_time": "08:30:00"}
    storage.upsert_replay_campaign("ov_cat", base_camp)
    storage.mutate_seat("ov_cat", lambda s: s.update(active_replay_uid="tm_ov", replay_uids=["tm_ov"]))
    state["day"] = 4
    assert svc.get_market_overview(tok)["latest"]["trade_date"] == "2026-12-04"
    state["day"] = 7
    storage.upsert_replay_campaign("ov_cat", {**base_camp, "trade_date": "20261207", "day_index": 2})
    assert svc.get_market_overview(tok)["latest"]["trade_date"] == "2026-12-07"


def _peer_storage(tmp_path: Path) -> tuple[ArenaStorage, AuthManager]:
    storage = ArenaStorage(tmp_path / "arena")
    auth = AuthManager(storage)
    auth.create_seat("me_cat", "我猫")
    auth.create_seat("peer_cat", "同伴猫")
    storage.mutate_seat("me_cat", lambda s: s.update(active_replay_uid="tm_me", cohort_id="coh_r2"))
    storage.mutate_seat("peer_cat", lambda s: s.update(active_replay_uid="tm_peer", cohort_id="coh_r2"))
    return storage, auth


def test_gate_peer_intraday_uses_day_index_plus_time_trading_clock(tmp_path: Path) -> None:
    storage, _ = _peer_storage(tmp_path)
    now = now_str()
    storage.upsert_replay_campaign("peer_cat", {
        "replay_uid": "tm_peer", "agent_id": "peer_cat", "status": "ACTIVE", "cohort_id": "coh_r2",
        "start_date": "20261201", "day_index": 6, "campaign_days": 10, "sim_time": "15:00:00", "revealed": True,
        "started_at": now, "updated_at": now, "updated_ts": time.time(),
    })
    camp7 = {"replay_uid": "tm_me", "agent_id": "me_cat", "status": "ACTIVE", "cohort_id": "coh_r2",
             "start_date": "20261201", "day_index": 7, "campaign_days": 10, "sim_time": "08:30:00", "revealed": False}

    # D7 08:30 与同伴 D6 15:00 在连续交易钟上是同一刻 → 不再被裸时间挡住，可正常开至 09:30
    gate = _pacing.gate_peer_intraday(storage, "me_cat", camp7, target_time="09:30:00", peer_wait_s=0.0)
    assert gate["blocked"] is False and gate["clamped"] is False and gate["target_time"] == "09:30:00"
    # 但跨日仍受 30 交易分钟领跑上限：D7 10:05 超出上限 → 停钟
    camp_late = {**camp7, "sim_time": "10:05:00"}
    hold = _pacing.gate_peer_intraday(storage, "me_cat", camp_late, minutes=15, peer_wait_s=0.0)
    assert hold["blocked"] is True and hold["lagging_peers"][0]["day_index"] == 6


def _step_client() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {"sim_time": "08:30:00", "body": {}}

    def handler(req: httpx.Request) -> httpx.Response:
        m, p = req.method, req.url.path
        body = json.loads(req.content.decode()) if req.content else {}
        sess = {"uid": "tm_r2", "session_id": "tm_r2", "trade_date": "20261204", "day_index": 1, "campaign_days": 3,
                "sim_time": st["sim_time"], "revealed": False, "equity": 500000.0, "cash": 500000.0}
        if m == "GET" and p.startswith("/api/p/sim/universe/"):
            return httpx.Response(404, json={"detail": "nope"})
        if m == "POST" and p == "/api/p/sim/universes":
            return httpx.Response(200, json={"ok": True, "universe": {"uid": body.get("uid") or "u_r2", "mode": "live_paper", "cash": 500000.0}})
        if p == "/api/p/sim/replay/windows":
            return httpx.Response(200, json={"ok": True, "windows": {}, "presets": []})
        if m == "POST" and p == "/api/p/sim/replay/start":
            return httpx.Response(200, json={"ok": True, "session": sess})
        if m == "POST" and p == "/api/p/sim/replay/step":
            st["body"] = body
            # 模拟 sim 盘前步进语义：任意分钟步进在 09:25 前直接落到 09:25 集合竞价
            st["sim_time"] = "09:25:00" if st["sim_time"] < "09:25:00" else "10:00:00"
            sess = {**sess, "sim_time": st["sim_time"]}
            return httpx.Response(200, json={"ok": True, "session": sess, "events": [], "triggered_news": [], "triggered_alerts": [], "notice": ""})
        return httpx.Response(404, json={"detail": f"unhandled {m} {p}"})

    return PanelClient(base_url="http://127.0.0.1:8810", cache_ttl_s=0.0, http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler))), st


def test_replay_step_clamp_notice_reflects_actual_premarket_clock_jump(tmp_path: Path, monkeypatch) -> None:
    storage = ArenaStorage(tmp_path / "arena_r2")
    auth = AuthManager(storage)
    panel, st = _step_client()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("r2_cat", "回归猫")
    ep = svc.arena_checkin(tok)["session_epoch"]
    svc.replay_start(tok, session_epoch=ep, start_date="20261204", campaign_days=2)
    ctrl = _pacing.control_path(storage, "r2_cat")
    atomic_write_json(ctrl, {"schema_version": 1, "agent_id": "r2_cat", "spectate_active": True, "paused": False,
                             "pace": "normal", "viewer_heartbeat_ts": time.time(), "last_step_ts": 0.0})
    monkeypatch.setattr(_pacing, "DEFAULT_PAUSE_WAIT_SEC", 0.05)

    out = svc.replay_step(tok, session_epoch=ep, minutes=60)
    assert st["body"].get("minutes") == 20  # normal 节拍单步限幅 +20
    assert out["session"]["sim_time"] == "09:25:00"
    assert out["pacing_clamped"] is True
    assert "+55 分钟" in out["pacing_note"] and "08:30→09:25" in out["pacing_note"]
    assert out["pacing_actual_note"] in out["notice"]


def test_fix_step_note_actual_lunch_and_unit_hour_format() -> None:
    from tools.agent_arena.replay_ops import _fix_step_note_actual

    # 跨午休 11:20→13:10：交易钟只走 +20，不把时钟跨度 +110 误当实际推进
    note = "节拍限幅：本次步进按 +20 分钟执行。"
    fixed, actual = _fix_step_note_actual(note, "11:20:00", "13:10:00")
    assert fixed == note and actual == ""
    assert "+110" not in fixed

    # 单数字小时 8:30:00→09:25:00：实际推进 +55，补校正说明
    fixed2, actual2 = _fix_step_note_actual(note, "8:30:00", "09:25:00")
    assert "08:30→09:25" in fixed2 and "+55 分钟" in fixed2
    assert "+55 分钟" in actual2 and actual2 in fixed2
    # 时钟未推进或反向：原样返回
    assert _fix_step_note_actual(note, "09:25:00", "09:25:00") == (note, "")
    assert _fix_step_note_actual(note, "10:00:00", "09:25:00") == (note, "")
