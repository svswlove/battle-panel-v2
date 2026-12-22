# -*- coding: utf-8 -*-
"""task_scheduler 与 ops_runner dragon_penetration_update 单元测试。"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.ops import backend as ops_backend
from app.plugins.ops import task_registry, task_scheduler, task_store
from tools import ops_runner

CST = timezone(timedelta(hours=8))


def test_ops_runner_dragon_penetration_update_allowlist(monkeypatch):
    monkeypatch.delenv("PANEL_V2_PYTHON", raising=False)
    cmd, cwd, timeout_s = ops_runner.check_script("dragon_penetration_update")
    assert cmd[0] == sys.executable
    assert "--update-today" in cmd and "--wait-retry" in cmd
    assert "--max-retries" in cmd and cmd[cmd.index("--max-retries") + 1] == "0"
    assert Path(cmd[3]).name == "dragon_penetration_build.py"
    assert 0 < timeout_s <= 300
    assert Path(cwd).resolve() == Path(ops_runner.ROOT).resolve()

    # 环境变量 PANEL_V2_PYTHON 覆盖解释器
    monkeypatch.setenv("PANEL_V2_PYTHON", r"C:\custom\python.exe")
    cmd_env, _, _ = ops_runner.check_script("dragon_penetration_update")
    assert cmd_env[0] == r"C:\custom\python.exe"

    # 原有 dragon_penetration_backfill 保持完好
    cmd_bf, _, timeout_bf = ops_runner.check_script("dragon_penetration_backfill")
    assert "--backfill" in cmd_bf and "--update-today" not in cmd_bf
    assert timeout_bf == 300


def test_scheduler_gating_rules():
    cfg = task_scheduler.SCHEDULED_JOBS["dragon_penetration"]
    assert cfg["enabled"] is True

    # 周末跳过（2026-12-26 周六）
    sat = datetime(2026, 12, 26, 22, 30, tzinfo=CST)
    assert task_scheduler.should_run("dragon_penetration", cfg, sat, {"runs": {}, "paused_jobs": {}}) == (False, "weekend")

    # 工作日 22:15 前跳过（2026-12-22 周二）
    early = datetime(2026, 12, 22, 22, 14, tzinfo=CST)
    assert task_scheduler.should_run("dragon_penetration", cfg, early, {"runs": {}, "paused_jobs": {}}) == (False, "before_window")

    # 工作日 22:15 到点无记录 → due
    due_at = datetime(2026, 12, 22, 22, 15, tzinfo=CST)
    assert task_scheduler.should_run("dragon_penetration", cfg, due_at, {"runs": {}, "paused_jobs": {}}) == (True, "due")

    # 已暂停 → skip
    assert task_scheduler.should_run(
        "dragon_penetration", cfg, due_at, {"runs": {}, "paused_jobs": {"dragon_penetration": True}}
    ) == (False, "paused")

    # 当日 done → skip
    assert task_scheduler.should_run(
        "dragon_penetration", cfg, due_at,
        {"runs": {"dragon_penetration::20261222": {"status": "done"}}, "paused_jobs": {}},
    ) == (False, "already_done")

    # 当日 running → skip
    assert task_scheduler.should_run(
        "dragon_penetration", cfg, due_at,
        {"runs": {"dragon_penetration::20261222": {"status": "running"}}, "paused_jobs": {}},
    ) == (False, "running")

    # 22:20 failed，距 22:18 仅 2 分钟（冷却 300s）→ cooldown
    cool_doc = {
        "runs": {"dragon_penetration::20261222": {"status": "failed", "finished_at": "2026-12-22 22:18:00"}},
        "paused_jobs": {},
    }
    assert task_scheduler.should_run("dragon_penetration", cfg, datetime(2026, 12, 22, 22, 20, tzinfo=CST), cool_doc) == (False, "cooldown")

    # 22:25 failed，距 22:18 已 7 分钟且 < 23:30 → retry
    assert task_scheduler.should_run("dragon_penetration", cfg, datetime(2026, 12, 22, 22, 25, tzinfo=CST), cool_doc) == (True, "retry")

    # 23:30 超过重试窗口 → past_retry_window
    assert task_scheduler.should_run("dragon_penetration", cfg, datetime(2026, 12, 22, 23, 30, tzinfo=CST), cool_doc) == (False, "past_retry_window")

    # 非切流任务即使传入 enabled=True 也被 registry 拦下
    assert task_scheduler.should_run(
        "daily_check", {**cfg, "enabled": True}, due_at, {"runs": {}, "paused_jobs": {}}
    ) == (False, "registry_disabled")


def test_scheduler_tick_execution_and_single_flight(tmp_path):
    ledger = tmp_path / "task_ledger.json"
    calls = []

    def fake_dispatch(ctx, cfg):
        calls.append(cfg["runner_key"])
        return {"ok": True, "result": {"ok": True, "name": "dragon_penetration_update", "returncode": 0}}

    now_cst = datetime(2026, 12, 22, 22, 20, tzinfo=CST)
    # 模拟 pending_today（rc=0 但产物 as_of 停在旧日）→ 标记 incomplete，等待冷却后自动重试
    out_pending = task_scheduler.tick(
        None, now=now_cst, ledger_path=ledger, dispatch_fn=fake_dispatch,
        verify_fn=lambda _art, _day: (False, "2026-12-21"),
    )
    assert out_pending["results"]["dragon_penetration"] == "incomplete"
    assert calls == ["dragon_penetration_update"]

    # 冷却期内（+2 分钟）→ cooldown 不重跑
    out_cool = task_scheduler.tick(
        None, now=now_cst + timedelta(minutes=2), ledger_path=ledger, dispatch_fn=fake_dispatch,
        verify_fn=lambda _art, _day: (True, "2026-12-22"),
    )
    assert out_cool["results"]["dragon_penetration"] == "cooldown"
    assert len(calls) == 1

    # 冷却过后（+6 分钟）且产物 as_of 匹配 → done
    out1 = task_scheduler.tick(
        None, now=now_cst + timedelta(minutes=6), ledger_path=ledger, dispatch_fn=fake_dispatch,
        verify_fn=lambda _art, _day: (True, "2026-12-22"),
    )
    assert out1["results"]["dragon_penetration"] == "done"
    assert len(calls) == 2

    # 第二次 tick → 当日已 done，不重跑
    out2 = task_scheduler.tick(
        None, now=now_cst + timedelta(minutes=8), ledger_path=ledger, dispatch_fn=fake_dispatch,
        verify_fn=lambda _art, _day: (True, "2026-12-22"),
    )
    assert out2["results"]["dragon_penetration"] == "already_done"
    assert len(calls) == 2

    # 已有 running 锁（模拟手动/并发触发）→ 不重跑
    day2 = datetime(2026, 12, 23, 22, 20, tzinfo=CST)
    locked, _ = task_store.acquire_job_lock("dragon_penetration", "20261223", path=ledger, pid=os.getpid(), now_ts=day2.timestamp())
    assert locked is True
    out3 = task_scheduler.tick(None, now=day2, ledger_path=ledger, dispatch_fn=fake_dispatch)
    assert out3["results"]["dragon_penetration"] == "running"
    assert len(calls) == 2


def test_scheduler_start_stop_hygiene(monkeypatch):
    # pytest 环境下默认跳过启动
    assert task_scheduler.start(None) is False
    assert task_scheduler.status_snapshot()["thread_alive"] is False

    # ENV=0 时即使无 PYTEST_CURRENT_TEST 也跳过
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setenv(task_scheduler.ENV_SWITCH, "0")
    assert task_scheduler.start(None) is False

    # force_enable=True 可以干净启停 daemon 线程
    monkeypatch.setattr(task_scheduler, "INITIAL_DELAY_S", 60.0)
    assert task_scheduler.start(None, force_enable=True) is True
    assert task_scheduler.status_snapshot()["thread_alive"] is True
    task_scheduler.stop(timeout_s=1.0)
    assert task_scheduler.status_snapshot()["thread_alive"] is False


def test_ops_tasks_api_reflects_live_auto_schedule(tmp_path, monkeypatch):
    ledger = tmp_path / "task_ledger.json"
    monkeypatch.setattr(task_store, "default_ledger_path", lambda: ledger)

    class FakeCtx:
        def register_hook(self, *a, **kw):
            pass

    app = FastAPI()
    app.include_router(ops_backend.register(FakeCtx()))
    client = TestClient(app)

    r = client.get("/ops/tasks?date=20261222")
    assert r.status_code == 200
    body = r.json()
    by_id = {t["id"]: t for t in body["tasks"]}
    assert by_id["dragon_penetration"]["auto_schedule"] is True
    assert by_id["daily_check"]["auto_schedule"] is False
    assert by_id["board_weekly"]["auto_schedule"] is False
    assert by_id["postclose_eod"]["auto_schedule"] is False
    assert "scheduler" in body and body["scheduler"]["active_jobs"] == ["dragon_penetration"]
    assert body["auto_jobs_count"] == 1
    assert task_registry.get_task_spec("daily_check").auto_schedule_default is False
