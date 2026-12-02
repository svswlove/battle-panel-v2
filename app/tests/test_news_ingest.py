# -*- coding: utf-8 -*-
"""core 的「快讯立即抓取」门面测试（2026-11-21）。

只测门面自身：冷却、触发来源归一、日志落盘、超时/失败如实返回。
**不真跑子进程**（monkeypatch subprocess.run），避免测试去拉外网。
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import news_ingest as ni  # noqa: E402


class _Proc:
    def __init__(self, rc=0, out="", err=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


@pytest.fixture(autouse=True)
def _sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(ni, "LOG_PATH", tmp_path / "logs" / "news_ingest.log")
    ni._last["started_at"] = 0.0
    yield
    ni._last["started_at"] = 0.0


def test_page_trigger_runs_and_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(ni.subprocess, "run", lambda *a, **k: _Proc(0))
    res = ni.run(trigger="page")
    assert res["ok"] is True and res["trigger"] == "page"
    log = (tmp_path / "logs" / "news_ingest.log").read_text(encoding="utf-8")
    assert "trigger=page" in log and "ok=1" in log


def test_unknown_trigger_falls_back_to_manual(tmp_path, monkeypatch):
    monkeypatch.setattr(ni.subprocess, "run", lambda *a, **k: _Proc(0))
    assert ni.run(trigger="whatever")["trigger"] == "manual"


def test_cooldown_blocks_second_call(tmp_path, monkeypatch):
    monkeypatch.setattr(ni.subprocess, "run", lambda *a, **k: _Proc(0))
    assert ni.run(trigger="manual")["ok"] is True
    second = ni.run(trigger="page")
    assert second["ok"] is False
    assert second["reason"] == "cooldown"
    assert 0 < second["retry_after"] <= 60
    assert ni.cooldown_left() > 0


def test_failure_is_reported_not_swallowed(tmp_path, monkeypatch):
    monkeypatch.setattr(ni.subprocess, "run", lambda *a, **k: _Proc(1, out="", err="采集侧炸了"))
    res = ni.run(trigger="manual")
    assert res["ok"] is False and res["reason"] == "failed"
    assert "采集侧炸了" in res["detail"]
    log = (tmp_path / "logs" / "news_ingest.log").read_text(encoding="utf-8")
    assert "ok=0" in log and "rc=1" in log


def test_timeout_is_reported(tmp_path, monkeypatch):
    def _boom(*a, **k):
        raise ni.subprocess.TimeoutExpired(cmd="x", timeout=ni.TIMEOUT_S)

    monkeypatch.setattr(ni.subprocess, "run", _boom)
    res = ni.run(trigger="page")
    assert res["ok"] is False and res["reason"] == "timeout"
    assert (tmp_path / "logs" / "news_ingest.log").exists()
