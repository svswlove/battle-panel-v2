# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_spectate_pacing.py · 观战导播节拍阀、thought 落盘、暂停心跳与防死锁单测。"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from tools.agent_arena import spectate_pacing as _pacing
from tools.agent_arena.auth import AuthManager
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.service import ArenaService
from tools.agent_arena.storage import ArenaStorage, atomic_write_json


def _build_mock_panel() -> tuple[PanelClient, dict[str, Any]]:
    st: dict[str, Any] = {
        "step_bodies": [],
        "sim_time": "08:30:00",
        "replays": {},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}

        if path == "/api/p/sim/replay/windows":
            return httpx.Response(200, json={
                "ok": True,
                "windows": {"full_fidelity": {"available": True, "start": "20261201", "end": "20261217"}},
                "presets": [{"id": "ff_recent_5d", "title": "满血五日", "start_date": "20261201", "campaign_days": 3}],
            })
        if method == "POST" and path == "/api/p/sim/universes":
            return httpx.Response(200, json={"ok": True, "universe": {"uid": body.get("uid") or "arena_cat", "mode": "live_paper", "cash": 100000.0}})
        if method == "POST" and path == "/api/p/sim/replay/start":
            uid = "tm_spec_1"
            sess = {
                "uid": uid, "session_id": uid, "name": body.get("name") or "实况战役",
                "start_date": body["start_date"], "trade_date": body["start_date"], "as_of_date": body["start_date"],
                "sim_time": "08:30:00", "as_of_time": "08:30:00", "day_index": 1, "campaign_days": 3,
                "phase": "premarket", "phase_label": "盘前晨读", "revealed": False, "can_next_day": False,
                "equity": 100000.0, "cash": 100000.0, "return_pct": 0.0, "day_pnl_pct": 0.0, "position_count": 0,
            }
            st["replays"][uid] = sess
            return httpx.Response(200, json={"ok": True, "session": sess})
        if method == "POST" and path == "/api/p/sim/replay/step":
            st["step_bodies"].append(body)
            uid = body["session_id"]
            sess = st["replays"][uid]
            if body.get("target_time"):
                st["sim_time"] = str(body["target_time"])
            elif body.get("minutes") == 15:
                st["sim_time"] = "09:45:00"
            elif body.get("minutes") == 20:
                st["sim_time"] = "09:50:00"
            else:
                st["sim_time"] = "10:00:00"
            sess["sim_time"] = sess["as_of_time"] = st["sim_time"]
            sess["phase"], sess["phase_label"] = "intraday", "盘中推演"
            return httpx.Response(200, json={
                "ok": True,
                "session": sess,
                "breakpoint_hit": False,
                "news_auto_paused": True,
                "notice": f"推进至 {st['sim_time'][:5]}",
                "events": [],
                "triggered_alerts": [],
                "triggered_news": [
                    {"uid": "nw_1", "grade": "S", "mine": True, "time": "09:50", "title_show": "突发算力重磅催化", "codes": ["300308.SZ"], "names": ["中际旭创"]},
                ],
            })
        if path == "/api/p/amv/summary":
            return httpx.Response(200, json={"trade_date": "2026-12-01", "asof": "2026-12-01 08:30:00", "regime": {"state": "进攻"}, "position_cap": {"final_pct": 70}, "breadth": {"advance": 3000, "decline": 1500, "flat": 100}})
        if path == "/api/p/emotion/meta":
            return httpx.Response(200, json={"ok": True, "asof": "20261201", "score": 66.0, "stage": "发酵"})
        if path == "/api/panic":
            return httpx.Response(200, json={"ok": True, "asof": "2026-12-01 08:30:00", "value": 45.0, "state": "常态", "series": [{"date": "20261201", "value": 45.0}]})
        return httpx.Response(404, json={"detail": path})

    client = PanelClient(
        base_url="http://127.0.0.1:8810",
        cache_ttl_s=4.0,
        http_client=httpx.Client(base_url="http://127.0.0.1:8810", transport=httpx.MockTransport(handler)),
    )
    return client, st


def test_handshake_ticket_thoughts_clamping_pause_and_stale_unblock(tmp_path: Path, monkeypatch) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    panel, mock = _build_mock_panel()
    svc = ArenaService(storage, auth, panel)
    _, tok = auth.create_seat("spec_cat", "实况猫")
    ck = svc.arena_checkin(tok)
    ep = ck["session_epoch"]

    # 预先写入等待握手的开考票据 + 活跃观战心跳
    ctrl_file = _pacing.control_path(storage, "spec_cat")
    now0 = time.time()
    atomic_write_json(ctrl_file, {
        "schema_version": 1,
        "agent_id": "spec_cat",
        "spectate_active": True,
        "paused": False,
        "pace": "normal",
        "viewer_heartbeat_ts": now0,
        "last_step_ts": 0.0,
        "launch_ticket": {"ticket_id": "tk_001", "status": "WAITING"},
    })

    # 1. replay_start 自动标记握手 CONNECTED 并写入 thought
    res_start = svc.replay_start(tok, session_epoch=ep, preset_id="ff_recent_5d", thought="已入场，先看盘前情绪和主线")
    assert res_start["ok"] is True
    ctrl_after = _pacing.load_control(storage, "spec_cat")
    assert ctrl_after["launch_ticket"]["status"] == "CONNECTED"
    assert ctrl_after["launch_ticket"]["connected_replay_uid"] == "tm_spec_1"

    # 2. 侦查工具 thought 正常落盘
    svc.get_market_overview(tok, thought="大盘处于进攻态，仓位上限 70%")
    evs = storage.read_events("spec_cat")
    assert evs[-1]["payload"]["thought"] == "大盘处于进攻态，仓位上限 70%"

    # 3. 盘前 08:30 试图一步瞬移到 15:00 收盘 -> 被导播自动停靠在 09:30 开盘
    monkeypatch.setattr(_pacing, "DEFAULT_PAUSE_WAIT_SEC", 0.08)
    step1 = svc.replay_step(tok, session_epoch=ep, target_time="15:00:00", thought="准备开盘")
    assert step1["pacing_clamped"] is True
    assert mock["step_bodies"][-1].get("target_time") == "09:30:00"

    # 4. 盘中 09:30 试图一次推进 90 分钟 -> normal 档位自动限幅为 +20m，且透传 triggered_news
    ctrl_doc = _pacing.load_control(storage, "spec_cat")
    ctrl_doc["last_step_ts"] = 0.0
    ctrl_doc["viewer_heartbeat_ts"] = time.time()
    atomic_write_json(ctrl_file, ctrl_doc)

    step2 = svc.replay_step(tok, session_epoch=ep, minutes=90, thought="看早盘前20分钟承接")
    assert step2["pacing_clamped"] is True
    assert mock["step_bodies"][-1]["minutes"] == 20
    assert len(step2["triggered_news"]) == 1
    assert step2["triggered_news"][0]["uid"] == "nw_1"
    last_ev = storage.read_events("spec_cat")[-1]
    assert last_ev["payload"]["triggered_news"][0]["title_show"] == "突发算力重磅催化"

    # 5. 主人按下暂停 (paused=True) -> 挂起超时后返回无错心跳 paused_by_viewer=True，不推进 :8810 时钟
    prev_step_calls = len(mock["step_bodies"])
    ctrl_doc = _pacing.load_control(storage, "spec_cat")
    ctrl_doc["paused"] = True
    ctrl_doc["viewer_heartbeat_ts"] = time.time()
    atomic_write_json(ctrl_file, ctrl_doc)

    paused_hit, _ = _pacing.gate_before_clock_advance(storage, "spec_cat", pause_wait_s=0.06)
    assert paused_hit is True
    # 通过 monkeypatch 缩短默认等待，验证 replay_step 返回无错暂停提示
    orig_gate = _pacing.gate_before_clock_advance
    monkeypatch.setattr(_pacing, "gate_before_clock_advance", lambda s, a, **kw: orig_gate(s, a, pause_wait_s=0.05))
    step_paused = svc.replay_step(tok, session_epoch=ep, minutes=15, thought="尝试继续步进")
    assert step_paused["ok"] is True and step_paused["paused_by_viewer"] is True
    assert len(mock["step_bodies"]) == prev_step_calls

    # 6. 浏览器关闭导致心跳超时 (>18s) -> 即使 paused=True 也自动解除封锁，零死锁推进
    ctrl_doc["viewer_heartbeat_ts"] = time.time() - (_pacing.HEARTBEAT_TTL_SEC + 5.0)
    atomic_write_json(ctrl_file, ctrl_doc)
    step_unblocked = svc.replay_step(tok, session_epoch=ep, minutes=60, thought="观众离开后全速推进")
    assert not step_unblocked.get("paused_by_viewer")
    assert not step_unblocked.get("pacing_clamped")
    assert mock["step_bodies"][-1]["minutes"] == 60

    # 7. 盘中战役师父锦囊直投：未读 replay_uid 锦囊在下一步 replay_step 自动注入 urgent_lifeline
    storage.append_coaching("spec_cat", {
        "kind": "lifeline",
        "mode": "replay_campaign",
        "replay_uid": "tm_spec_1",
        "lifeline_type": "clue_drop",
        "ts_code": "300308.SZ",
        "note": "[观察线索投喂] 注意光模块分时承接与前高压力",
    })
    step_lf = svc.replay_step(tok, session_epoch=ep, minutes=15, thought="接收锦囊并观察")
    assert len(step_lf.get("urgent_lifeline") or []) == 1
    assert "注意光模块分时承接" in step_lf["urgent_lifeline"][0]["note"]
    assert "收到师父盘中锦囊" in step_lf["notice"]
    # 再次步进不再重复消费同一条锦囊
    step_after_lf = svc.replay_step(tok, session_epoch=ep, minutes=15)
    assert "urgent_lifeline" not in step_after_lf
