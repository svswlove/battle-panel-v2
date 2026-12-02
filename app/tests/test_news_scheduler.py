# -*- coding: utf-8 -*-
"""news_scheduler（面板内采集定时器）单测，2026-11-21。

覆盖交付要求的四件事：冷启动等待、55 分钟门槛、并发守卫、异常不退出；
外加判据纯函数 `should_run` 的边界（从没成功过 / 陈旧 / 刚试过）。
不真跑采集：`news_ingest.run` 全部用假函数替换。
"""
import json
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import news_scheduler as ns  # noqa: E402

# 生产状态文件的真实位置与「测试会话开始前」的快照（坑一守门用）。
_REAL_STATUS_PATH = ns.STATUS_PATH
_REAL_STATUS_EXISTED_AT_IMPORT = _REAL_STATUS_PATH.exists()


@pytest.fixture(autouse=True)
def _reset(tmp_path, monkeypatch):
    # 坑一（2026-11-21 夏天抓）：_loop 会调 _write_status，测试必须写临时文件，
    # 否则排障用的生产状态文件会被写脏（比没有更糟：排障时照着它判断）。
    monkeypatch.setattr(ns, "STATUS_PATH", tmp_path / "news_scheduler_status.json")
    ns._state.update({"last_attempt": 0.0, "runs": 0, "last_result": None,
                      "last_error": "", "last_failed": False})
    yield
    ns.stop(0.2)
    ns._state.update({"last_attempt": 0.0, "runs": 0, "last_result": None,
                      "last_error": "", "last_failed": False})


# ---------------------------------------------------------------- 判据

def test_should_run_matrix():
    """判据矩阵：三种「有没有失败迹象」的组合，外加从没成功过的边界。

    `should_run` 只认（MIN、上次尝试、重试间隔）；「间隔要不要启用」由 `_tick` 决定：
    两源正常 → 0（只靠 55 分钟）；某源 degraded 或上一轮自己跑挂 → 900s。
    """
    now = 1_000_000.0

    # 边界：库里从没成功过 → 该跑
    assert ns.should_run(now, None, 0.0, retry_gap_s=0.0) is True

    # ① 两源都正常：不启用额外间隔，55 分钟才跑
    both_fresh = now - 600
    assert ns.should_run(now, both_fresh, 0.0, retry_gap_s=0.0) is False
    assert ns.should_run(now, both_fresh, now - 60, retry_gap_s=0.0) is False
    assert ns.should_run(now, now - 56 * 60, 0.0, retry_gap_s=0.0) is True

    # ② 单源 degraded（MIN 被拉旧 + failed=True）：每 15 分钟试一次，不是永远不跑
    stale = now - 3 * 3600
    assert ns.should_run(now, stale, now - 600, retry_gap_s=ns.RETRY_GAP_S) is False
    assert ns.should_run(now, stale, now - 899, retry_gap_s=ns.RETRY_GAP_S) is False
    assert ns.should_run(now, stale, now - 901, retry_gap_s=ns.RETRY_GAP_S) is True

    # ③ 上一轮自己跑挂了：同样吃 900s（由 _tick 的 _state["last_failed"] 驱动）
    ns._state["last_failed"] = True
    ns._state["last_attempt"] = now - 120      # 2 分钟前自己刚试过一次（且挂了）
    r = ns._tick(run_fn=lambda trigger: {"ok": True},
                 read_fn=lambda: {"min_ts": stale, "failed": False, "sources": {}},
                 now_fn=lambda: now)
    assert r["ran"] is False
    assert r["backoff_s"] == ns.RETRY_GAP_S
    ns._state["last_failed"] = False


def test_should_run_threshold_is_55_minutes():
    now = 1_000_000.0
    assert ns.should_run(now, now - 54 * 60, 0.0) is False
    assert ns.should_run(now, now - 56 * 60, 0.0) is True


# ---------------------------------------------------------------- 一轮

def test_tick_skips_when_fresh(tmp_path):
    calls = []
    now = 1_000_000.0
    res = ns._tick(run_fn=lambda trigger: calls.append(trigger) or {"ok": True},
                   read_fn=lambda: {"min_ts": now - 600, "failed": False, "sources": {}}, now_fn=lambda: now)
    assert res["ran"] is False and res["reason"] == "not_due"
    assert calls == []


def test_tick_runs_with_schedule_trigger():
    calls = []
    now = 1_000_000.0
    res = ns._tick(run_fn=lambda trigger: calls.append(trigger) or {"ok": True, "ms": 1200},
                   read_fn=lambda: {"min_ts": now - 3600, "failed": False, "sources": {}}, now_fn=lambda: now)
    assert res["ran"] is True
    assert calls == ["schedule"], "必须复用 news_ingest.run 且 trigger=schedule"


def test_tick_retry_gap_blocks_immediate_retry():
    calls = []
    now = 1_000_000.0
    run = lambda trigger: calls.append(trigger) or {"ok": False, "reason": "failed"}  # noqa: E731
    ns._tick(run_fn=run, read_fn=lambda: {"min_ts": now - 3600, "failed": False, "sources": {}}, now_fn=lambda: now)
    ns._tick(run_fn=run, read_fn=lambda: {"min_ts": now - 3600, "failed": False, "sources": {}}, now_fn=lambda: now + 60)   # 60 秒后
    assert calls == ["schedule"], "失败后 5 分钟内不许再试（不轰炸）"


# ---------------------------------------------------------------- 冷启动等待

def test_loop_waits_boot_delay(monkeypatch):
    events = []
    monkeypatch.setattr(ns, "BOOT_DELAY_S", 0.20)
    monkeypatch.setattr(ns, "INTERVAL_S", 0.05)
    monkeypatch.setattr(ns, "_read_state", lambda: {"min_ts": None, "failed": False, "sources": {}})
    monkeypatch.setattr(ns.news_ingest, "run",
                        lambda trigger: events.append(time.monotonic()) or {"ok": True})

    ev = threading.Event()
    t0 = time.monotonic()
    th = threading.Thread(target=ns._loop, args=(ev,), daemon=True)
    th.start()
    time.sleep(0.10)
    assert events == [], "冷启动延迟内不许跑"
    time.sleep(0.25)
    ev.set()
    th.join(2)
    assert events, "过了冷启动延迟就该跑一轮"
    assert events[0] - t0 >= 0.18


# ---------------------------------------------------------------- 并发守卫

def test_tick_guard_rejects_concurrent(monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_run(trigger):
        started.set()
        release.wait(3)
        return {"ok": True}

    monkeypatch.setattr(ns, "should_run", lambda *a, **k: True)
    worker = threading.Thread(target=ns._tick,
                              kwargs={"run_fn": slow_run, "read_fn": lambda: None,
                                      "now_fn": time.time}, daemon=True)
    worker.start()
    assert started.wait(1)
    res = ns._tick(run_fn=slow_run, read_fn=lambda: None, now_fn=time.time)
    assert res["ran"] is False and res["reason"] == "busy"
    release.set()
    worker.join(3)


# ---------------------------------------------------------------- 异常不退出

def test_tick_swallows_exception_and_releases_guard():
    def boom(trigger):
        raise RuntimeError("采集侧炸了")

    res = ns._tick(run_fn=boom, read_fn=lambda: None, now_fn=time.time)
    assert "采集侧炸了" in res["error"]
    assert "炸了" in ns._state["last_error"]
    # 守卫已释放：下一次还能进来
    ns._state["last_attempt"] = 0.0
    ok = ns._tick(run_fn=lambda trigger: {"ok": True}, read_fn=lambda: None, now_fn=time.time)
    assert ok["ran"] is True


def test_loop_survives_exceptions(monkeypatch):
    calls = []
    monkeypatch.setattr(ns, "BOOT_DELAY_S", 0.01)
    monkeypatch.setattr(ns, "INTERVAL_S", 0.02)
    monkeypatch.setattr(ns, "RETRY_GAP_S", 0.0)
    monkeypatch.setattr(ns, "_read_state", lambda: {"min_ts": None, "failed": False, "sources": {}})

    def boom(trigger):
        calls.append(trigger)
        raise RuntimeError("boom")

    monkeypatch.setattr(ns.news_ingest, "run", boom)
    ev = threading.Event()
    th = threading.Thread(target=ns._loop, args=(ev,), daemon=True)
    th.start()
    time.sleep(0.20)
    alive = th.is_alive()
    ev.set()
    th.join(2)
    assert alive is True, "线程不能因一轮异常退出"
    assert len(calls) >= 2, "异常后应继续下一轮（本测试把重试间隔设为 0）"


# ---------------------------------------------------------------- 生命周期

def test_start_is_idempotent_and_stop_is_safe():
    assert ns.start() is True
    assert ns.start() is False, "重复 start 不应起第二个线程"
    assert ns.status()["alive"] is True
    ns.stop(1.0)
    assert ns.status()["alive"] is False
    ns.stop(1.0)          # 再 stop 一次不抛


# ---------------------------------------------------------------- MIN 判据（2026-11-21 打回）

def _mk_state_db(path, rows):
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE source_state (source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER,"
        " status TEXT, status_reason TEXT, consecutive_failures INTEGER, last_success_at TEXT,"
        " last_nonempty_at TEXT, last_error_at TEXT, last_error TEXT, last_run_id TEXT, updated_at TEXT)")
    for r in rows:
        conn.execute("INSERT INTO source_state(source,status,consecutive_failures,last_success_at)"
                     " VALUES(?,?,?,?)", r)
    conn.commit()
    conn.close()


def test_read_state_uses_min_and_flags_failure(tmp_path, monkeypatch):
    """单源挂：MIN 取被挂那源的时间，且 failed=True（MAX 会把这种情况掩盖成新鲜）。"""
    now = datetime.now(ns.TZ)
    fresh = (now - timedelta(seconds=60)).isoformat(timespec="seconds")
    old = (now - timedelta(hours=3)).isoformat(timespec="seconds")
    db = tmp_path / "news.db"
    _mk_state_db(db, [("cls", "ok", 0, fresh), ("em", "degraded", 3, old)])
    monkeypatch.setitem(ns.paths.READABLE_DB, "news.db", db)

    st = ns._read_state()
    assert st["failed"] is True
    assert abs(st["min_ts"] - ns._parse_ts(old)) < 1, "必须取较早那源，不是 MAX"


def test_read_state_all_ok_uses_min_of_two(tmp_path, monkeypatch):
    now = datetime.now(ns.TZ)
    a = (now - timedelta(minutes=2)).isoformat(timespec="seconds")
    b = (now - timedelta(minutes=6)).isoformat(timespec="seconds")
    db = tmp_path / "news.db"
    _mk_state_db(db, [("cls", "ok", 0, a), ("em", "ok", 0, b)])
    monkeypatch.setitem(ns.paths.READABLE_DB, "news.db", db)

    st = ns._read_state()
    assert st["failed"] is False
    assert abs(st["min_ts"] - ns._parse_ts(b)) < 1


def test_guard_fires_after_backoff_when_one_source_down():
    """单源连挂：不是永远不触发，而是每 15 分钟重试一次。"""
    now = 1_000_000.0
    stale = now - 3 * 3600          # em 挂了 3 小时，MIN 就是它
    assert ns.should_run(now, stale, now - 600, retry_gap_s=ns.RETRY_GAP_S) is False
    assert ns.should_run(now, stale, now - 899, retry_gap_s=ns.RETRY_GAP_S) is False
    assert ns.should_run(now, stale, now - 901, retry_gap_s=ns.RETRY_GAP_S) is True


def test_guard_not_early_when_both_sources_ok():
    """两源都正常：不因 MIN 提前触发，仍按 55 分钟节奏。"""
    now = 1_000_000.0
    both = now - 600                # 两源 10 分钟前都成功
    assert ns.should_run(now, both, 0.0, retry_gap_s=0.0) is False
    assert ns.should_run(now + 55 * 60, both, 0.0, retry_gap_s=0.0) is True


def test_tick_backoff_only_when_failed():
    """同一时刻：源侧有失败 → 受 900s 限制；两源正常 → 不受限。"""
    calls = []
    run = lambda trigger: calls.append(trigger) or {"ok": True}   # noqa: E731
    now = 1_000_000.0
    stale = now - 3 * 3600

    ns._state["last_attempt"] = now - 120          # 2 分钟前刚试过
    r1 = ns._tick(run_fn=run, read_fn=lambda: {"min_ts": stale, "failed": True, "sources": {}},
                  now_fn=lambda: now)
    assert r1["ran"] is False and r1["backoff_s"] == ns.RETRY_GAP_S
    assert calls == []

    ns._state["last_attempt"] = now - 120
    r2 = ns._tick(run_fn=run, read_fn=lambda: {"min_ts": stale, "failed": False, "sources": {}},
                  now_fn=lambda: now)
    assert r2["ran"] is True
    assert calls == ["schedule"]


# ---------------------------------------------------------------- 坑一守门

def test_tests_do_not_touch_production_status_file(tmp_path, monkeypatch):
    """守门：跑一轮会写状态文件的循环，生产状态文件不得被创建/写脏。

    背景（2026-11-21 夏天抓）：`test_loop_survives_exceptions` 曾把 BOOT_DELAY=0.01、
    RETRY_GAP=0、`last_error: RuntimeError: boom` 写进真实
    `data/panel_v2/news_scheduler_status.json`——排障文件被测试污染比没有更糟。
    现在 autouse fixture 会把 STATUS_PATH 指到 tmp；本测试验证它真的生效。
    """
    monkeypatch.setattr(ns, "BOOT_DELAY_S", 0.01)
    monkeypatch.setattr(ns, "INTERVAL_S", 0.02)
    monkeypatch.setattr(ns, "_read_state", lambda: {"min_ts": None, "failed": False, "sources": {}})
    monkeypatch.setattr(ns.news_ingest, "run", lambda trigger: {"ok": True})

    ev = threading.Event()
    th = threading.Thread(target=ns._loop, args=(ev,), daemon=True)
    th.start()
    time.sleep(0.12)
    ev.set()
    th.join(2)

    tmp_status = tmp_path / "news_scheduler_status.json"
    assert tmp_status.exists(), "循环应当把状态写到临时文件（说明 monkeypatch 生效）"
    assert ns.STATUS_PATH == tmp_status

    if not _REAL_STATUS_EXISTED_AT_IMPORT:
        assert not _REAL_STATUS_PATH.exists(), "测试创建了生产状态文件：%s" % _REAL_STATUS_PATH
    else:
        # 生产面板自己每 60s 写一次，mtime 会变；只判「内容像不像测试垃圾」。
        data = json.loads(_REAL_STATUS_PATH.read_text(encoding="utf-8") or "{}")
        assert data.get("interval_s") == 60.0, "生产状态文件被测试写脏：%s" % data
        assert data.get("stale_min") == 55, "生产状态文件被测试写脏：%s" % data
