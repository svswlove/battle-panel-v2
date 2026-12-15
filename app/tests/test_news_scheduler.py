# -*- coding: utf-8 -*-
"""快讯后台分时段自动抓取调度器（app/core/news_scheduler.py）与 HTTP 控制面单测。"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import contract as core_contract
from app.core import main as core_main
from app.core import news_scheduler as ns
from app.core import paths as core_paths
from app.core import sim_clock
from app.core import trade_clock


@pytest.fixture(autouse=True)
def _sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(trade_clock, "is_trading_day", lambda d: d.weekday() < 5)
    yield
    ns.stop()


def test_phase_of_boundaries(monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-12-15 周二（交易日）
    assert ns.phase_of(datetime(2026, 12, 15, 8, 59)) == "off_hours"
    assert ns.phase_of(datetime(2026, 12, 15, 9, 0)) == "trading"
    assert ns.phase_of(datetime(2026, 12, 15, 12, 0)) == "trading"
    assert ns.phase_of(datetime(2026, 12, 15, 15, 15)) == "trading"
    assert ns.phase_of(datetime(2026, 12, 15, 15, 16)) == "off_hours"
    # 周末非交易日
    assert ns.phase_of(datetime(2026, 12, 13, 10, 0)) == "off_hours"
    # 节假日（由 trade_clock 判定非交易日）
    monkeypatch.setattr(trade_clock, "is_trading_day", lambda _d: False)
    assert ns.phase_of(datetime(2026, 12, 15, 10, 0)) == "off_hours"


def test_normalize_and_save_config_clamps_rate_limit_floors() -> None:
    cfg, warns = ns.save_config({
        "enabled": True,
        "trading_interval_s": 20,
        "off_hours_interval_s": 60,
    })
    assert cfg["trading_interval_s"] == ns.MIN_TRADING_S == 60
    assert cfg["off_hours_interval_s"] == ns.MIN_OFF_HOURS_S == 180
    assert len(warns) == 2
    assert "60" in warns[0] and "180" in warns[1]

    # 持久化回读一致
    reloaded = ns.load_config()
    assert reloaded["trading_interval_s"] == 60
    assert reloaded["off_hours_interval_s"] == 180
    assert reloaded["enabled"] is True

    # 非盘中允许 0 表示关闭
    cfg2, warns2 = ns.save_config({"off_hours_interval_s": 0})
    assert cfg2["off_hours_interval_s"] == 0
    assert cfg2["trading_interval_s"] == 60
    assert warns2 == []


def test_tick_respects_interval_pause_cooldown_and_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    outcome = {"res": {"ok": True, "ms": 42, "trigger": "schedule"}}

    def _fake_ingest(trigger="manual"):
        calls.append(trigger)
        return dict(outcome["res"])

    monkeypatch.setitem(core_contract._HOOKS, "news.ingest", _fake_ingest)

    t0 = datetime(2026, 12, 15, 10, 0, 0)  # 交易日盘中
    r1 = ns.tick(now=t0)
    assert r1["ran"] is True and r1["ok"] is True and calls == ["schedule"]

    # 未到 120s 不重复触发
    r2 = ns.tick(now=t0 + timedelta(seconds=80))
    assert r2["ran"] is False and r2["reason"] == "not_due"

    # 到 120s 触发第二次
    r3 = ns.tick(now=t0 + timedelta(seconds=120))
    assert r3["ran"] is True and r3["ok"] is True and len(calls) == 2

    # cooldown 返回不计入连续失败
    outcome["res"] = {"ok": False, "reason": "cooldown", "retry_after": 30}
    r4 = ns.tick(now=t0 + timedelta(seconds=240))
    assert r4["ran"] is True and r4["ok"] is False and r4["reason"] == "cooldown"
    assert ns.status_snapshot(now=t0 + timedelta(seconds=245))["runtime"]["consecutive_failures"] == 0

    # 真实失败后触发指数退避（120 * 2 = 240s），成功后清零
    outcome["res"] = {"ok": False, "reason": "failed", "detail": "upstream err"}
    r5 = ns.tick(now=t0 + timedelta(seconds=360))
    assert r5["ran"] is True and r5["ok"] is False
    snap_fail = ns.status_snapshot(now=t0 + timedelta(seconds=365))
    assert snap_fail["runtime"]["consecutive_failures"] == 1
    assert "upstream err" in snap_fail["runtime"]["last_error"]
    assert ns.tick(now=t0 + timedelta(seconds=500))["reason"] == "not_due"

    outcome["res"] = {"ok": True, "ms": 15}
    r6 = ns.tick(now=t0 + timedelta(seconds=601))
    assert r6["ran"] is True and r6["ok"] is True
    assert ns.status_snapshot(now=t0 + timedelta(seconds=602))["runtime"]["consecutive_failures"] == 0

    # 外部手动抓取重置计时
    ns.note_external_ingest(ok=True, ms=12, now_ts=(t0 + timedelta(seconds=610)).timestamp())
    assert ns.tick(now=t0 + timedelta(seconds=680))["reason"] == "not_due"

    # 非盘中设为 0 时暂停
    ns.save_config({"off_hours_interval_s": 0})
    t_off = datetime(2026, 12, 15, 19, 0, 0)
    assert ns.tick(now=t_off)["reason"] == "paused"

    # 总开关关闭时盘中也暂停
    ns.save_config({"enabled": False})
    assert ns.tick(now=t0 + timedelta(seconds=900))["reason"] == "paused"


def test_tick_skips_when_running_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    called = []
    monkeypatch.setitem(core_contract._HOOKS, "news.ingest", lambda tr="manual": called.append(tr) or {"ok": True})
    t0 = datetime(2026, 12, 15, 10, 0, 0)
    ns._write_json_atomic(ns.state_path(), {"running": True, "running_since": t0.timestamp() - 10})
    res = ns.tick(now=t0)
    assert res["ran"] is False and res["reason"] == "running_elsewhere"
    assert called == []


def test_http_schedule_endpoints_and_replay_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    app_inst = core_main.create_app()
    client = TestClient(app_inst)

    r_get = client.get("/api/news/schedule")
    assert r_get.status_code == 200
    body = r_get.json()
    assert body["ok"] is True
    assert body["trading_interval_s"] == 120
    assert body["off_hours_interval_s"] == 600
    assert body["limits"]["min_trading_s"] == 60
    assert body["limits"]["min_off_hours_s"] == 180

    # 低于下限自动钳位并返回 warnings
    r_post = client.post("/api/news/schedule", json={"trading_interval_s": 10, "off_hours_interval_s": 90})
    assert r_post.status_code == 200
    saved = r_post.json()
    assert saved["trading_interval_s"] == 60
    assert saved["off_hours_interval_s"] == 180
    assert saved["clamped"] is True and len(saved["warnings"]) == 2

    # 非法输入返回 400
    assert client.post("/api/news/schedule", json={"trading_interval_s": "abc"}).status_code == 400
    assert client.post("/api/news/schedule", json={"enabled": "maybe"}).status_code == 400

    # 回放态禁止修改（409）
    monkeypatch.setattr(sim_clock, "is_replay", lambda: True)
    r_rep = client.post("/api/news/schedule", json={"trading_interval_s": 180})
    assert r_rep.status_code == 409
    assert r_rep.json()["error"] == "sim_read_only"
