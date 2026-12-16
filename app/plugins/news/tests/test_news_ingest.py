# -*- coding: utf-8 -*-
"""news 插件「快讯立即抓取」（`app/plugins/news/ingest.py`）单元测试（批 3b）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import contract as core_contract  # noqa: E402
from app.core import paths as core_paths  # noqa: E402
from app.core.contract import PluginContext, load_manifest, scan_plugin_source  # noqa: E402
from app.plugins.news import backend as news_backend  # noqa: E402
from app.plugins.news import ingest as ni  # noqa: E402
from tools.cutover_gate import _check_no_write_code  # noqa: E402

NEWS_DIR = ROOT / "app" / "plugins" / "news"


@pytest.fixture(autouse=True)
def _sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    ws = tmp_path / "ws"
    (ws / "projects" / "news-events").mkdir(parents=True, exist_ok=True)
    (ws / "projects" / "news-events" / "run_ingest.py").write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(core_paths, "WS", ws)
    ni._last["started_at"] = 0.0
    ni.bind_ctx(None)
    yield
    ni._last["started_at"] = 0.0
    ni.bind_ctx(None)


def _ctx_with_proc(monkeypatch: pytest.MonkeyPatch, result: dict) -> PluginContext:
    ctx = PluginContext(load_manifest(NEWS_DIR))
    monkeypatch.setattr(ctx, "run_subprocess", lambda *a, **k: dict(result))
    return ctx


def test_page_trigger_runs_and_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx_with_proc(monkeypatch, {"ok": True, "returncode": 0, "duration_ms": 12.0, "stdout": "", "stderr": "", "timed_out": False})
    res = ni.run(trigger="page", ctx=ctx)
    assert res["ok"] is True and res["trigger"] == "page"
    log = (tmp_path / "out" / "news" / "news_ingest.log").read_text(encoding="utf-8")
    assert "trigger=page" in log and "ok=1" in log


def test_unknown_trigger_falls_back_to_manual(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx_with_proc(monkeypatch, {"ok": True, "returncode": 0, "duration_ms": 5.0, "stdout": "", "stderr": "", "timed_out": False})
    assert ni.run(trigger="whatever", ctx=ctx)["trigger"] == "manual"


def test_cooldown_blocks_second_call(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx_with_proc(monkeypatch, {"ok": True, "returncode": 0, "duration_ms": 5.0, "stdout": "", "stderr": "", "timed_out": False})
    assert ni.run(trigger="manual", ctx=ctx)["ok"] is True
    second = ni.run(trigger="page", ctx=ctx)
    assert second["ok"] is False
    assert second["reason"] == "cooldown"
    assert 0 < second["retry_after"] <= 60
    assert ni.cooldown_left() > 0


def test_failure_is_reported_not_swallowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx_with_proc(monkeypatch, {"ok": False, "returncode": 1, "duration_ms": 9.0, "stdout": "", "stderr": "采集侧炸了", "timed_out": False})
    res = ni.run(trigger="manual", ctx=ctx)
    assert res["ok"] is False and res["reason"] == "failed"
    assert "采集侧炸了" in res["detail"]
    log = (tmp_path / "out" / "news" / "news_ingest.log").read_text(encoding="utf-8")
    assert "ok=0" in log and "rc=1" in log


def test_timeout_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx_with_proc(monkeypatch, {"ok": False, "returncode": None, "duration_ms": 90000.0, "stdout": "", "stderr": "timeout", "timed_out": True})
    res = ni.run(trigger="page", ctx=ctx)
    assert res["ok"] is False and res["reason"] == "timeout"
    assert (tmp_path / "out" / "news" / "news_ingest.log").exists()


def test_missing_ingest_entry_returns_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(core_paths, "WS", tmp_path / "empty_ws")
    ctx = _ctx_with_proc(monkeypatch, {"ok": True, "returncode": 0})
    res = ni.run(trigger="manual", ctx=ctx)
    assert res["ok"] is False and res["reason"] == "missing"


def test_news_ingest_http_endpoint_via_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []

    def _fake_run(trigger="manual", ctx=None):
        seen.append(trigger)
        return {"ok": True, "trigger": trigger, "returncode": 0, "ms": 1}

    monkeypatch.setattr(ni, "run", _fake_run)
    ctx = PluginContext(load_manifest(NEWS_DIR))
    news_backend.register(ctx)
    hook = core_contract.get_hook("news.ingest")
    assert callable(hook)
    res2 = hook(trigger="page")
    assert res2["ok"] is True and res2["trigger"] == "page" and seen[-1] == "page"


def test_news_ingest_no_forbidden_subprocess_or_write_tokens() -> None:
    src = (NEWS_DIR / "ingest.py").read_text(encoding="utf-8")
    assert scan_plugin_source(src, "app/plugins/news/ingest.py", "news", set(), {"news"}) == set()
    rows = []
    _check_no_write_code(rows)
    assert rows and rows[0]["ok"], rows
