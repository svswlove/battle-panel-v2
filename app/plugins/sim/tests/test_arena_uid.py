# -*- coding: utf-8 -*-
"""app/plugins/sim/tests/test_arena_uid.py · 验证 POST /api/p/sim/universes 支持显式 uid 与 meta 透传且不篡改 active_live_id。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.sim import backend as sim_backend


class _MinimalCtx:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.quotes = None
        self.feed = None
        self._hooks: dict[str, Any] = {}

    def register_hook(self, name: str, fn: Any) -> None:
        self._hooks[name] = fn


def _make_client(tmp_path: Path) -> TestClient:
    ctx = _MinimalCtx(tmp_path / "sim_data")
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    return TestClient(app)


def test_create_universe_explicit_uid_and_meta_without_touching_active_live(tmp_path: Path) -> None:
    client = _make_client(tmp_path)

    # 先创建一个主模拟盘作为 active_live_id
    first = client.post(
        "/api/p/sim/universes",
        json={"name": "UserMain", "mode": "live_paper", "set_active": True},
    )
    assert first.status_code == 200
    orig_active_live = first.json()["universe"]["uid"]

    # Arena 席位显式指定 uid + meta + set_active=False
    resp = client.post(
        "/api/p/sim/universes",
        json={
            "name": "Arena·Alpha",
            "mode": "live_paper",
            "uid": "arena_alpha",
            "initial_cash": 100000.0,
            "meta": {"arena_agent_id": "alpha"},
            "set_active": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["universe"]["uid"] == "arena_alpha"
    assert body["universe"]["meta"] == {"arena_agent_id": "alpha"}

    # active_live_id 毫发无损
    lst = client.get("/api/p/sim/universes").json()
    assert lst["active_live_id"] == orig_active_live

    # 重复创建同 uid 返回 400
    dup = client.post(
        "/api/p/sim/universes",
        json={"name": "Arena·Alpha", "mode": "live_paper", "uid": "arena_alpha", "set_active": False},
    )
    assert dup.status_code == 400

    # 不传 uid 仍保持自动生成行为
    auto = client.post(
        "/api/p/sim/universes",
        json={"name": "AutoLive", "mode": "live_paper", "set_active": False},
    )
    assert auto.status_code == 200
    assert auto.json()["universe"]["uid"].startswith("live_")


def test_replay_start_and_stop_set_active_false_isolation(tmp_path: Path) -> None:
    ctx = _MinimalCtx(tmp_path / "sim_data")
    app = FastAPI()
    app.include_router(sim_backend.register(ctx), prefix="/api/p/sim")
    client = TestClient(app)

    # 1. 人类用户开启全局时光机战役（默认 set_active=True）
    r_user = client.post(
        "/api/p/sim/replay/start",
        json={"start_date": "20261201", "campaign_days": 5, "name": "人类全局战役"},
    )
    assert r_user.status_code == 200
    user_uid = r_user.json()["session"]["uid"]
    assert client.get("/api/p/sim/universes").json()["active_replay_id"] == user_uid

    # 2. Agent 开启独立全景战役（set_active=False + meta）
    r_agent = client.post(
        "/api/p/sim/replay/start",
        json={
            "start_date": "20261202",
            "campaign_days": 3,
            "name": "宠物独立战役",
            "set_active": False,
            "meta": {"arena_agent_id": "alpha", "blind_mode": True},
        },
    )
    assert r_agent.status_code == 200
    agent_body = r_agent.json()
    agent_uid = agent_body["session"]["uid"]
    assert agent_uid != user_uid
    assert agent_body["universe"]["meta"]["arena_agent_id"] == "alpha"
    assert agent_body["universe"]["meta"]["blind_mode"] is True
    # 绝不抢占用户全局 active_replay_id
    assert client.get("/api/p/sim/universes").json()["active_replay_id"] == user_uid

    # 3. clock_resolve 传 session_id=agent_uid 独立解析，不依赖 active_replay_id
    clock_resolve = ctx._hooks["sim.clock_resolve"]
    sim_ctx = clock_resolve({"session_id": agent_uid})
    assert sim_ctx is not None
    assert sim_ctx.mode == "replay"
    assert sim_ctx.session_id == agent_uid
    assert sim_ctx.as_of_date == "20261202"

    # 4. Agent 结束独立战役（set_active=False）绝不清空用户全局 active_replay_id
    r_stop_agent = client.post(
        "/api/p/sim/replay/stop",
        json={"session_id": agent_uid, "set_active": False},
    )
    assert r_stop_agent.status_code == 200
    assert r_stop_agent.json()["stopped_uid"] == agent_uid
    assert client.get("/api/p/sim/universes").json()["active_replay_id"] == user_uid

    # 5. set_active=False 且未传 session_id 时安全拒绝误停用户全局战役
    r_stop_noop = client.post("/api/p/sim/replay/stop", json={"set_active": False})
    assert r_stop_noop.status_code == 200
    assert r_stop_noop.json()["stopped_uid"] is None
    assert client.get("/api/p/sim/universes").json()["active_replay_id"] == user_uid

    # 6. 人类用户默认 set_active=True 正常结束并清空 active_replay_id
    r_stop_user = client.post("/api/p/sim/replay/stop", json={})
    assert r_stop_user.status_code == 200
    assert r_stop_user.json()["stopped_uid"] == user_uid
    assert client.get("/api/p/sim/universes").json()["active_replay_id"] is None
