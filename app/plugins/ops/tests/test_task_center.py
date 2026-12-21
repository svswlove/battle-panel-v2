# -*- coding: utf-8 -*-
"""ops 任务中心（task_registry / task_store / task_runner / FastAPI 路由）单测。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.plugins.ops import backend as ops_backend
from app.plugins.ops import task_registry, task_runner, task_store

OPS_DIR = Path(__file__).resolve().parent.parent


def test_registry_tiers_and_shadow_defaults():
    specs = task_registry.list_registry()
    tiers = {s.tier for s in specs}
    assert tiers == {"phase1", "phase2", "external"}
    dp = task_registry.get_task_spec("dragon_penetration")
    dc = task_registry.get_task_spec("daily_check")
    assert dp is not None and dp.tier == "phase1" and dp.auto_schedule_default is False
    assert dp.ops_runner_mode == "script" and dp.ops_runner_key == "dragon_penetration_backfill"
    assert dc is not None and dc.tier == "phase1" and dc.auto_schedule_default is False
    assert not dc.ops_runner_mode and not dc.ops_runner_key
    assert task_registry.get_task_spec("ext_keepalive").windows_task == "PanelV2_KeepAlive"
    assert task_registry.is_redline_job("qmt_autobuy_bot") is True
    assert task_registry.is_redline_job("amv_refresh") is False


def test_store_single_flight_and_stale_reconciliation(tmp_path):
    ledger = tmp_path / "task_ledger.json"
    ok1, rec1 = task_store.acquire_job_lock("amv_refresh", "20261221", path=ledger, pid=12345, now_ts=1000.0)
    assert ok1 is True and rec1["status"] == "running" and rec1["attempt"] == 1

    # 活进程重复抢锁 → 拒绝
    ok2, rec2 = task_store.acquire_job_lock("amv_refresh", "20261221", path=ledger, pid=12345, now_ts=1010.0, pid_checker=lambda _p: True)
    assert ok2 is False and rec2["status"] == "running"

    # 死进程 → 显式收敛为 incomplete 并允许重跑
    snap = task_store.get_tasks_snapshot("20261221", path=ledger, now_ts=1020.0, pid_checker=lambda _p: False)
    amv = next(t for t in snap["tasks"] if t["id"] == "amv_refresh")
    assert amv["status"] == "incomplete" and "lock_dead_pid" in amv["error_summary"]
    assert snap["shadow_mode"] is True and snap["summary"]["incomplete"] == 1

    ok3, rec3 = task_store.acquire_job_lock("amv_refresh", "20261221", path=ledger, pid=22222, now_ts=1030.0, pid_checker=lambda _p: True)
    assert ok3 is True and rec3["attempt"] == 2

    # 活进程超过普通 timeout_s（60s）但未达硬上限时仍保持 running，防误杀双跑
    snap_alive = task_store.get_tasks_snapshot("20261221", path=ledger, now_ts=1100.0, pid_checker=lambda _p: True)
    amv_alive = next(t for t in snap_alive["tasks"] if t["id"] == "amv_refresh")
    assert amv_alive["status"] == "running"

    # 超过硬上限（>4h）→ 强制释放为 incomplete
    snap2 = task_store.get_tasks_snapshot("20261221", path=ledger, now_ts=1030.0 + 14401.0, pid_checker=lambda _p: True)
    amv2 = next(t for t in snap2["tasks"] if t["id"] == "amv_refresh")
    assert amv2["status"] == "incomplete" and "lock_heartbeat_stale" in amv2["error_summary"]

    # 等待方拿不到文件锁时不得误删持锁者的锁文件，且 FileLockTimeout 转译为 TimeoutError（P1-1 回归测试）
    import threading
    from app.core.contract import exclusive_lock as _core_exclusive_lock
    lock_file = ledger.with_name(f"{ledger.name}.lock")
    held = threading.Event()
    release = threading.Event()
    def _holder():
        # 直接持核心文件锁，绕过 _MEM_LOCK，覆盖跨进程 FileLockTimeout -> TimeoutError 分支
        with _core_exclusive_lock(ledger, timeout_s=2.0):
            held.set()
            release.wait(timeout=2.0)
    t = threading.Thread(target=_holder)
    t.start()
    try:
        assert held.wait(timeout=2.0)
        with pytest.raises(TimeoutError):
            with task_store._exclusive_lock(ledger, timeout_s=0.12):
                pass
        assert lock_file.exists(), "timeout waiter must not unlink holder lock file"
    finally:
        release.set()
        t.join(timeout=2.0)

    # 非法 status 强制降级为 incomplete
    fin = task_store.finish_job_run("amv_refresh", "20261221", status="bogus", path=ledger, now_ts=2010.0)
    assert fin["status"] == "incomplete"


def test_runner_guards_and_outcomes(tmp_path):
    ledger = tmp_path / "task_ledger.json"

    def fake_ctx_ok(name, args, timeout_s=30.0):
        assert name == "ops_runner"
        payload = {"ok": True, "result": {"ok": True, "message": "ok-run"}}
        return {"stdout": "__OPS_RUNNER_JSON__:" + json.dumps(payload), "stderr": "", "timed_out": False}

    def fake_ctx_timeout(name, args, timeout_s=30.0):
        return {"stdout": "", "stderr": "timeout", "timed_out": True}

    ctx_ok = SimpleNamespace(run_subprocess=fake_ctx_ok)
    ctx_to = SimpleNamespace(run_subprocess=fake_ctx_timeout)

    # 红线 403 / 未知 404
    assert task_runner.run_task(ctx_ok, "auto_buy_main", ledger_path=ledger)["http"] == 403
    assert task_runner.run_task(ctx_ok, "no_such_job", ledger_path=ledger)["http"] == 404

    # 影子只读任务（防双写）→ 409 incomplete
    sh = task_runner.run_task(ctx_ok, "daily_check", target_date="20261221", ledger_path=ledger)
    assert sh["http"] == 409 and sh["status"] == "incomplete" and sh["ok"] is False

    # dragon_penetration 手动回填走固定 script 通道，保留单飞锁 409 与 auto_schedule=False
    seen_calls = []
    def fake_ctx_dp(name, args, timeout_s=30.0):
        seen_calls.append((name, list(args), timeout_s))
        payload = {"ok": True, "result": {"ok": True, "name": "dragon_penetration_backfill", "returncode": 0}}
        return {"stdout": "__OPS_RUNNER_JSON__:" + json.dumps(payload), "stderr": "", "timed_out": False}
    dp_ok = task_runner.run_task(SimpleNamespace(run_subprocess=fake_ctx_dp), "dragon_penetration", target_date="20261221", ledger_path=ledger)
    assert dp_ok["http"] == 200 and dp_ok["status"] == "done" and dp_ok["ok"] is True
    assert seen_calls == [("ops_runner", ["script", "dragon_penetration_backfill"], 310.0)]

    # 已有 running 锁时重复触发 → 409 busy
    import os
    locked, _ = task_store.acquire_job_lock("dragon_penetration", "20261223", path=ledger, pid=os.getpid())
    assert locked is True
    dp_busy = task_runner.run_task(SimpleNamespace(run_subprocess=fake_ctx_dp), "dragon_penetration", target_date="20261223", ledger_path=ledger)
    assert dp_busy["http"] == 409 and dp_busy["status"] == "busy" and dp_busy["ok"] is False

    # ops_runner 返回 reason=busy 时同样返回 409
    def fake_ctx_runner_busy(name, args, timeout_s=30.0):
        payload = {"ok": True, "result": {"ok": False, "name": "dragon_penetration_backfill", "reason": "busy", "detail": "上一次还没跑完"}}
        return {"stdout": "__OPS_RUNNER_JSON__:" + json.dumps(payload), "stderr": "", "timed_out": False}
    dp_rbusy = task_runner.run_task(SimpleNamespace(run_subprocess=fake_ctx_runner_busy), "dragon_penetration", target_date="20261224", ledger_path=ledger)
    assert dp_rbusy["http"] == 409 and dp_rbusy["status"] == "incomplete" and dp_rbusy["ok"] is False

    # 正常执行 → 200 done
    ok = task_runner.run_task(ctx_ok, "amv_refresh", target_date="20261221", ledger_path=ledger)
    assert ok["http"] == 200 and ok["status"] == "done" and ok["ok"] is True

    # 超时 → 504 incomplete（释放锁，不留僵锁）
    to = task_runner.run_task(ctx_to, "amv_refresh", target_date="20261222", ledger_path=ledger)
    assert to["http"] == 504 and to["status"] == "incomplete"
    assert to["record"]["lock"] is None

    # 暂停开关
    p = task_runner.pause_task("dragon_penetration", True, ledger_path=ledger)
    assert p["ok"] is True and p["paused"] is True


def test_task_center_routes(tmp_path, monkeypatch):
    ledger = tmp_path / "task_ledger.json"
    monkeypatch.setattr(task_store, "default_ledger_path", lambda: ledger)

    class FakeCtx:
        def register_hook(self, *a, **kw):
            pass

        def run_subprocess(self, name, args, timeout_s=30.0):
            return {
                "stdout": "__OPS_RUNNER_JSON__:" + json.dumps({"ok": True, "result": {"ok": True, "message": "done"}}),
                "stderr": "",
                "timed_out": False,
            }

    app = FastAPI()
    app.include_router(ops_backend.register(FakeCtx()))
    client = TestClient(app)

    r_list = client.get("/ops/tasks?date=20261221")
    assert r_list.status_code == 200
    body = r_list.json()
    assert body["ok"] is True and body["shadow_mode"] is True and len(body["tasks"]) >= 15

    r_bad = client.get("/ops/tasks?date=bad")
    assert r_bad.status_code == 422

    r_shadow = client.post("/ops/tasks/daily_check/run", json={"date": "20261221"})
    assert r_shadow.status_code == 409

    r_dp = client.post("/ops/tasks/dragon_penetration/run", json={"date": "20261221"})
    assert r_dp.status_code == 200 and r_dp.json()["status"] == "done"

    r_ok = client.post("/ops/tasks/amv_refresh/run", json={"date": "20261221"})
    assert r_ok.status_code == 200 and r_ok.json()["status"] == "done"

    r_pause = client.post("/ops/tasks/dragon_penetration/pause", json={"paused": True})
    assert r_pause.status_code == 200 and r_pause.json()["paused"] is True

    r_log = client.get("/ops/tasks/amv_refresh/log?lines=40")
    assert r_log.status_code == 200 and r_log.json()["ok"] is True


def test_task_center_static_guards():
    tc_js = (OPS_DIR / "frontend" / "task_center.js").read_text(encoding="utf-8")
    css_js = (OPS_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "window.confirm(" not in tc_js
    assert not re.search(r"\bconfirm\s*\(", tc_js)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", tc_js)
    assert not re.search(r"\brgba?\(", tc_js)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css_js)
    assert not re.search(r"\brgba?\(", css_js)
    for rel in (
        "task_registry.py",
        "task_store.py",
        "task_runner.py",
        "backend.py",
        "frontend.js",
        "frontend/task_center.js",
        "frontend/css.js",
        "frontend/inspector.js",
    ):
        line_count = len((OPS_DIR / rel).read_text(encoding="utf-8").splitlines())
        assert line_count <= 600, f"{rel} has {line_count} lines (>600)"


def test_ops_runner_dragon_penetration_backfill_command(monkeypatch):
    import sys
    from tools import ops_runner

    monkeypatch.setenv("PANEL_V2_PYTHON", "C:/fake/python.exe")
    cmd, cwd, timeout_s = ops_runner.check_script("dragon_penetration_backfill")
    assert cmd[0] == "C:/fake/python.exe"
    assert cmd[1:3] == ["-X", "utf8"]
    assert cmd[3].replace("\\", "/").endswith("tools/dragon_penetration_build.py")
    assert cmd[4:] == ["--backfill"]
    assert timeout_s == 300
    assert Path(cwd).resolve() == ops_runner.ROOT.resolve()

    monkeypatch.delenv("PANEL_V2_PYTHON", raising=False)
    cmd2, _, _ = ops_runner.check_script("dragon_penetration_backfill")
    assert cmd2[0] == sys.executable

    with pytest.raises(ValueError):
        ops_runner.check_script("dragon_penetration_backfill --evil")
