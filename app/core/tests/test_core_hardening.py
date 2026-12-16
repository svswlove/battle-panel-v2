"""核心层性能优化与安全边界回归测试。"""

from __future__ import annotations

import os
import time
import warnings
from pathlib import Path

from fastapi.testclient import TestClient

from app.core import contract, main, paths, quotes
from app.plugins.feed_qmt.quote_feed import QuoteFeed


def test_normalize_bj_920() -> None:
    assert quotes.normalize("920123") == "bj920123"
    assert quotes.normalize("920123.BJ") == "bj920123"
    assert quotes.normalize("600519") == "sh600519"
    assert quotes.normalize("300750") == "sz300750"
    assert quotes.normalize("830799") == "bj830799"


def test_read_json_cache_hit_invalidate_and_shallow_copy(tmp_path: Path) -> None:
    fp = tmp_path / "sample.json"
    fp.write_text('{"a": 1, "b": [10]}', encoding="utf-8")
    contract.invalidate_json_cache(fp)

    d1 = contract._read_json_file(fp, use_cache=True)
    d1["extra"] = "mutated"
    d2 = contract._read_json_file(fp, use_cache=True)
    assert "extra" not in d2
    assert d2["a"] == 1

    # 修改文件内容与 mtime 应自动失效
    time.sleep(0.01)
    fp.write_text('{"a": 2, "b": [20, 30]}', encoding="utf-8")
    st = fp.stat()
    os.utime(fp, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    d3 = contract._read_json_file(fp, use_cache=True)
    assert d3["a"] == 2
    contract.invalidate_json_cache(fp)


def test_ast_guard_catches_bare_app_core_and_kwargs() -> None:
    src = """
import app.core
from app.core.paths import plugin_output_file

def run(ctx):
    app.core.main.create_app()
    ctx.output_read(plugin_id="other_plugin", name="x")
    plugin_output_file(plugin_id="other_plugin", name="y")
"""
    hits = contract.scan_plugin_source(src, "app/plugins/demo/backend.py", "demo", set(), {"demo", "other_plugin"})
    rules = {(r, s) for _, r, s in hits}
    assert ("R1_CORE_IMPORT", "app.core.main") in rules
    assert ("R3_CROSS_PLUGIN_OUTPUT", "output_read:other_plugin") in rules
    assert ("R3_CROSS_PLUGIN_OUTPUT", "plugin_output_file:other_plugin") in rules


def test_lifespan_no_deprecation_and_csrf_guard() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        app = main.create_app()
        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
            r_bad = client.post("/_nonexistent", headers={"Origin": "https://evil.example"})
            assert r_bad.status_code == 403
            r_local = client.post("/_nonexistent", headers={"Origin": "http://localhost:8810"})
            assert r_local.status_code != 403
    on_event_warns = [w for w in caught if "on_event is deprecated" in str(w.message)]
    assert on_event_warns == []


def test_feed_monotonic_age_and_poll_stop(monkeypatch) -> None:
    feed = QuoteFeed()
    row = {
        "lastPrice": 10.5,
        "lastClose": 10.0,
        "bidPrice": [10.4],
        "bidVol": [100],
        "askPrice": [10.5],
        "askVol": [200],
        "time": "10:00:00",
    }
    now0 = time.time()
    tick = feed._parse_tick("600000.SH", row, now=now0)
    assert tick is not None and "mono" in tick
    with feed._lock:
        feed._quotes["600000.SH"] = tick
        feed._poll_started = True
        feed._started = True
    monkeypatch.setattr(time, "time", lambda: now0 + 9999.0)
    got = feed.quote("600000.SH")
    assert got is not None
    assert got["age_s"] < 5.0
    feed.stop()
    assert feed._poll_started is False
