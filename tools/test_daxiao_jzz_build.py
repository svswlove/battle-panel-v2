# -*- coding: utf-8 -*-
"""tools/daxiao/jzz_build.py 指数韧性回归单测：直连判定、补捞重试、不清空成功项与诚实缓存兜底。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tools" / "daxiao") not in sys.path:
    sys.path.insert(0, str(ROOT / "tools" / "daxiao"))

import pytest

pytest.importorskip("eltdx")
from tools.daxiao import jzz_build as jb  # noqa: E402


def _make_series(code: str, day: str = "2026-12-14", close: float = 3998.25, pe: float = 13.05):
    return {
        "code": code,
        "dates": [f"2026-11-{i:02d}" for i in range(1, 25)] + [day],
        "closes": [close - 20 + i for i in range(24)] + [close],
        "pe": [(f"2026-11-{i:02d}", pe - 0.5 + i * 0.02) for i in range(1, 25)] + [(day, pe)],
    }


def test_prefer_direct_domestic_hosts():
    assert jb._prefer_direct("https://www.csindex.com.cn/csindex-home/perf/index-perf") is True
    assert jb._prefer_direct("https://danjuanfunds.com/djapi/index_eva/pe_history/SZ399006") is True
    assert jb._prefer_direct("http://push2his.eastmoney.com/api/qt/stock/kline/get") is True
    assert jb._prefer_direct("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get") is True
    assert jb._prefer_direct("https://example.com/api") is False


def test_fetch_all_indices_rescues_transient_failures_and_falls_back_honestly(tmp_path, monkeypatch):
    cache_dir = tmp_path / "http"
    cache_dir.mkdir(parents=True)
    monkeypatch.setattr(jb, "HTTP_CACHE_DIR", cache_dir)
    monkeypatch.setattr(jb.time, "sleep", lambda *_a, **_k: None)

    # 给 000985 放一份历史缓存（2026-12-10），模拟当日实时+补捞全失败时诚实回退
    prior_doc = {
        "data": [
            {"tradeDate": f"202611{i:02d}", "close": 4900.0 + i, "peg": 15.5 + i * 0.05}
            for i in range(1, 25)
        ] + [{"tradeDate": "20261210", "close": 4974.14, "peg": 16.15}]
    }
    (cache_dir / "csi_000985_20261210.json").write_text(json.dumps(prior_doc), encoding="utf-8")

    calls = {}

    def fake_fetch_csi(code, start="20120101", force=False, timeout=30.0, retries=2):
        calls[code] = calls.get(code, 0) + 1
        # 000001 首轮失败，补捞成功
        if code == "000001" and calls[code] == 1:
            raise RuntimeError("transient timeout")
        # 000985 始终失败 → 应诚实回退 2026-12-10 缓存
        if code == "000985":
            raise RuntimeError("persistent timeout")
        # 000016 始终失败且无缓存 → 应诚实标缺，不编造
        if code == "000016":
            raise RuntimeError("persistent timeout no cache")
        return _make_series(code, day="2026-12-14")

    def fake_fetch_sz(code, dj_code, force=False, timeout=30.0, retries=2):
        return _make_series(code, day="2026-12-14")

    monkeypatch.setattr(jb, "fetch_csi", fake_fetch_csi)
    monkeypatch.setattr(jb, "fetch_sz_index", fake_fetch_sz)

    csi = jb.fetch_all_indices(target_iso="2026-12-14", target_trade=True, attempts=1,
                               retry_wait_s=0.0, rescue_wait_s=0.0)
    assert "000001" in csi and not csi["000001"].get("stale_cache")
    assert calls["000001"] == 2
    assert "000985" in csi and csi["000985"].get("stale_cache") is True
    assert csi["000985"]["pe"][-1][0] == "2026-12-10"
    assert "000016" not in csi

    b2 = jb.build_branch2(csi, "2026-12-14", "2026-12-14")
    by_code = {r["code"]: r for r in b2["rows"]}
    assert by_code["000001"]["close"] is not None and not by_code["000001"].get("stale_cache")
    assert by_code["000985"]["close"] == 4974.14
    assert by_code["000985"]["pe_as_of"] == "2026-12-10"
    assert by_code["000985"]["stale_cache"] is True
    assert "2026-12-10" in (by_code["000985"].get("note") or "")
    assert by_code["000016"]["close"] is None
    assert by_code["000016"]["note"] == "指数估值序列不可用"
