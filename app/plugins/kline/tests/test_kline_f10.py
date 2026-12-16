# -*- coding: utf-8 -*-
"""F10 B2 段（`app/plugins/kline/f10.py`）契约与降级测试（批 3b 从 core/quotes 迁出）。"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import paths as core_paths  # noqa: E402
from app.core import quotes as Q  # noqa: E402
from app.core.contract import PluginContext, load_manifest, scan_plugin_source  # noqa: E402
from app.plugins.kline import f10 as K_F10  # noqa: E402
from app.plugins.quotes_tdx import client as TDX_CLI  # noqa: E402
from app.plugins.quotes_tdx import f10 as TDX_F10  # noqa: E402
from tools.cutover_gate import _check_no_write_code  # noqa: E402

KLINE_DIR = ROOT / "app" / "plugins" / "kline"


class _Table:
    def __init__(self, rows):
        self.rows = tuple(rows)


class _Resp:
    def __init__(self, tables):
        self.result_sets = tuple(_Table(t) for t in tables)

    @property
    def rows(self):
        return self.result_sets[0].rows if self.result_sets else ()


class _FakeF10:
    def __init__(self, fail=(), empty=()):
        self.calls = []
        self.fail = set(fail)
        self.empty = set(empty)

    def _maybe_fail(self, name):
        if name in self.fail:
            raise RuntimeError("http 502: %s" % name)

    def valuation(self, code, req_id="200191", **kw):
        self.calls.append(("valuation", code, req_id))
        self._maybe_fail("valuation")
        if "valuation" in self.empty:
            return _Resp([[], []])
        return _Resp([
            [{"x": 1}],
            [{"DATE": "20261023", "PETTM": "20.49", "PEBFW": "19.06",
              "PBMRQ": "6.64", "PBBFW": "9.65",
              "AVGMVM": "1668858904576.00", "ALIQMV": "9999999999999.00"}],
        ])

    def shareholder_change_plans(self, code, **kw):
        self.calls.append(("plans", code))
        self._maybe_fail("plans")
        if "plans" in self.empty:
            return _Resp([[]])
        return _Resp([[{"N001": "20251230", "N002": "拟增持", "N003": "某集团",
                        "N004": "控股股东", "N011": "完成"},
                       {"N001": "20240101", "N002": "减持", "N003": "某人",
                        "N004": "高管", "N011": "完成"},
                       {"N001": "20230101", "N002": "减持", "N003": "旧事",
                        "N004": "高管", "N011": "完成"}]])

    def northbound_holding(self, code, section="bszj", **kw):
        self.calls.append(("north", code, section))
        self._maybe_fail("north")
        if "north" in self.empty:
            return _Resp([[]])
        return _Resp([[{"N001": "20260930", "N002": "4.42", "N005": "2.8896"}]])

    def profit_forecast(self, code, **kw):
        self.calls.append(("forecast", code))
        self._maybe_fail("forecast")
        if "forecast" in self.empty:
            return _Resp([[], [], [], [], []])
        return _Resp([
            [{"nyear": "2026"}],
            [{"T036": "67.191", "T021": "17775958", "T033": "8442193"}],
            [{"T002": "2023", "T012": "10370866", "T018": "7473407.16"},
             {"T002": "2025", "T012": "11480895", "T018": "8232007"}],
            [],
            [{"t023": "39", "rq": "2026-10-01"}],
        ])

    def stock_score(self, code, section="pf", arg="", **kw):
        self.calls.append(("score", code, section))
        self._maybe_fail("score")
        if "score" in self.empty:
            return _Resp([[]])
        if section == "rzrq":
            return _Resp([[{"N001": "20261023", "N002": "-249968937",
                            "N003": "16104615203", "N004": "-900",
                            "N005": "277744080"},
                           {"N001": "bad-date", "N002": "1"}], []])
        return _Resp([[{"N012": "白酒"}]])

    def call(self, entry, body=None, *, params=None):
        self.calls.append(("call", entry, tuple(params or ())))
        self._maybe_fail(entry)
        if entry in self.empty:
            return _Resp([[]])
        if entry == "CWServ.tdxf10_gg_cwfx":
            return _Resp([[
                {"T002": "2026-06-30", "jyr": "17274370000", "jlrtbzzl": "-6.9",
                 "yysrtb": "-5.23", "mgsy": "13.8186", "xsmll": "89.26"},
                {"T002": "2026-03-31", "jyr": "27242510000", "jlrtbzzl": "1.47",
                 "yysrtb": "6.34", "mgsy": "21.7545", "xsmll": "89.76"},
            ]])
        if entry == "CWServ.tdxf10_gg_gdyj":
            return _Resp([[
                {"T002": "2026-06-30", "T003": "296404", "T004": "4217.4923",
                 "T005": "21.8972", "T006": "-18.107", "T007": "1185.49"},
                {"T002": "bad", "T003": "1"},
            ]])
        return _Resp([[]])


def _make_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake: _FakeF10 | None):
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    real_ctx = PluginContext(load_manifest(KLINE_DIR))

    def _fake_call(fn_name: str, *args, **kwargs):
        if fake is None:
            raise RuntimeError("F10Client 不可用")
        target = fake
        for part in fn_name.split("."):
            target = getattr(target, part)
        return target(*args, **kwargs)

    transport = SimpleNamespace(
        f10_no_proxy=TDX_F10.f10_no_proxy,
        f10_call=_fake_call,
    )
    return SimpleNamespace(
        id=real_ctx.id,
        manifest=real_ctx.manifest,
        cache_read=real_ctx.cache_read,
        cache_write=real_ctx.cache_write,
        quotes=transport,
    )


@pytest.fixture(autouse=True)
def _reset():
    K_F10.reset()
    Q.reset()
    TDX_CLI.reset_client_caches()
    TDX_F10.reset_f10()
    yield
    K_F10.reset()
    Q.reset()
    TDX_CLI.reset_client_caches()
    TDX_F10.reset_f10()


def test_f10_brief_fills_all_segments(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    out = K_F10.f10_brief(ctx, "sh600519")
    assert out["errors"] == []
    assert out["val"] == {
        "pe_ttm": 20.49, "pe_pct": 19.06, "pb_mrq": 6.64,
        "pb_pct": 9.65, "total_mcap": 9999999999999.0, "float_mcap": 1668858904576.0,
    }
    assert [p["date"] for p in out["plans"]] == ["2025-12-30", "2024-01-01"]
    assert out["north"] == {"date": "2026-09-30", "ratio": 4.42, "chg_pct": 2.8896}
    assert out["forecast"] == {"year": 2026, "eps": 67.191, "org_count": 39}
    assert out["sector"] == "白酒"
    assert out["perf"]["years"] == [2023, 2025, 2026, 2027, 2028]
    assert out["perf"]["revenue"][0] == pytest.approx(1037.0866, abs=1e-4)
    assert out["perf"]["yoy_rev"][0] is None
    assert len(out["rzrq"]) == 1 and out["rzrq"][0]["date"] == "2026-10-23"
    assert out["perf_q"]["periods"][0]["rq"] == "2026-06-30"
    assert out["perf_q"]["periods"][0]["net"] == pytest.approx(172.7437, abs=1e-4)
    assert out["perf_q"]["years"]["2026"]["count"] == 2
    assert out["gdhs"]["periods"][0]["holders"] == 296404
    entries = [c for c in fake.calls if c[0] == "call"]
    assert ("call", "CWServ.tdxf10_gg_cwfx", ("600519", "zyzb", "")) in entries
    assert ("call", "CWServ.tdxf10_gg_gdyj", ("600519", "gdrs", "", "", "1", "1", "40")) in entries
    assert ("valuation", "sh600519", "200191") in fake.calls


def test_f10_brief_caches_for_ttl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    K_F10.f10_brief(ctx, "sh600519")
    n = len(fake.calls)
    K_F10.f10_brief(ctx, "sh600519")
    assert len(fake.calls) == n


def test_f10_b2_survives_process_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    first = K_F10.f10_brief(ctx, "sh600519")
    assert first["val"]["pe_ttm"] == 20.49
    n = len(fake.calls)

    K_F10._f10_cache.clear()
    again = K_F10.f10_brief(ctx, "sh600519")
    assert len(fake.calls) == n
    assert again["val"] == first["val"]
    assert again["perf_q"] and again["gdhs"]


def test_f10_b2_expires_across_trading_day(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    K_F10.f10_brief(ctx, "sh600519")
    n = len(fake.calls)

    cname = K_F10._b2_cache_name("sh600519")
    doc = ctx.cache_read(cname)
    doc["trade_date"] = "20200101"
    ctx.cache_write(cname, doc)
    K_F10._f10_cache.clear()

    K_F10.f10_brief(ctx, "sh600519")
    assert len(fake.calls) > n


def test_single_segment_failure_keeps_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10(fail={"valuation"})
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    out = K_F10.f10_brief(ctx, "sh600519")
    assert out["val"] == {}
    assert "valuation" in out["errors"]
    assert out["north"] and out["perf_q"] and out["gdhs"]
    assert out["forecast"]["eps"] == 67.191


def test_empty_tables_are_null_not_zero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10(empty={"valuation", "plans", "north", "forecast",
                           "CWServ.tdxf10_gg_cwfx", "CWServ.tdxf10_gg_gdyj"})
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    out = K_F10.f10_brief(ctx, "sh600519")
    assert out["val"] == {}
    assert out["plans"] == [] and out["north"] is None and out["forecast"] is None
    assert out["perf"] is None and out["perf_q"] is None and out["gdhs"] is None


def test_retries_once_then_gives_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = {"n": 0}

    class _Flaky(_FakeF10):
        def valuation(self, code, req_id="200191", **kw):
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("first 502")
            return super().valuation(code, req_id=req_id, **kw)

    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "out")
    real_ctx = PluginContext(load_manifest(KLINE_DIR))
    flaky = _Flaky()

    def _call_flaky(fn_name, *args, **kwargs):
        cur = flaky
        for part in fn_name.split("."):
            cur = getattr(cur, part)
        return cur(*args, **kwargs)

    # 验证传输层在 1 次失败后可被 retries 或 fallback；此处测传输层真实的 TDX_F10._f10_client 重试次数
    monkeypatch.setattr(TDX_F10, "_f10_client", lambda: flaky)
    ctx_real_transport = SimpleNamespace(
        id=real_ctx.id, manifest=real_ctx.manifest,
        cache_read=real_ctx.cache_read, cache_write=real_ctx.cache_write,
        quotes=SimpleNamespace(f10_no_proxy=TDX_F10.f10_no_proxy, f10_call=TDX_F10.f10_call),
    )
    out = K_F10.f10_brief(ctx_real_transport, "sh600519")
    assert state["n"] == 2
    assert out["val"]["pe_ttm"] == 20.49

    K_F10.reset()
    K_F10.clear_b2_cache(ctx_real_transport, "sh600519")

    class _Always(_FakeF10):
        def valuation(self, code, req_id="200191", **kw):
            state.setdefault("m", 0)
            state["m"] += 1
            raise RuntimeError("always 502")

    monkeypatch.setattr(TDX_F10, "_f10_client", lambda: _Always())
    out2 = K_F10.f10_brief(ctx_real_transport, "sh600519")
    assert out2["val"] == {}
    assert state["m"] == 2


def test_client_unavailable_degrades(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _make_ctx(tmp_path, monkeypatch, None)
    out = K_F10.f10_brief(ctx, "sh600519")
    assert out["val"] == {} and out["plans"] == []
    assert out["errors"]


def test_circuit_opens_after_repeated_total_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10(fail={"valuation", "plans", "north", "forecast", "score",
                          "CWServ.tdxf10_gg_cwfx", "CWServ.tdxf10_gg_gdyj"})
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    for _ in range(K_F10.F10_FAIL_STREAK):
        K_F10.f10_brief(ctx, "sh600519")
    n = len(fake.calls)
    out = K_F10.f10_brief(ctx, "sh600519")
    assert len(fake.calls) == n
    assert "circuit_open" in out["errors"]


def test_bad_code_returns_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    out = K_F10.f10_brief(ctx, "")
    assert out["errors"] == ["bad_code"] and not fake.calls


def test_no_proxy_bypass_covers_f10_hosts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    seen = {}
    orig = _FakeF10.valuation

    def spy(self, code, req_id="200191", **kw):
        seen["no_proxy"] = os.environ.get("no_proxy") or os.environ.get("NO_PROXY") or ""
        return orig(self, code, req_id=req_id, **kw)

    monkeypatch.setattr(_FakeF10, "valuation", spy)
    ctx = _make_ctx(tmp_path, monkeypatch, _FakeF10())
    K_F10.f10_brief(ctx, "sh600519")
    assert "static.tdx.com.cn" in seen["no_proxy"]
    assert "hot.icfqs.com" in seen["no_proxy"]
    assert "localhost" in seen["no_proxy"]
    assert (os.environ.get("no_proxy") or os.environ.get("NO_PROXY")) == "localhost,127.0.0.1"


def test_quotes_core_no_longer_hosts_f10_domain_parsers() -> None:
    """批 3b 守门：quotes.py 只留 F10 HTTP 传输原语，不再放 9 段解析与 B2 业务缓存。"""
    for removed in ("f10_brief", "f10_valuation_only", "_f10_parse_valuation", "_f10_b2_load"):
        assert not hasattr(Q, removed), f"app.core.quotes 不应保留 {removed}"
    assert callable(getattr(Q, "f10_call", None))
    assert callable(getattr(TDX_F10, "f10_no_proxy", None))


def test_kline_f10_passes_arch_guard_and_no_write_scan() -> None:
    src = (KLINE_DIR / "f10.py").read_text(encoding="utf-8")
    hits = scan_plugin_source(src, "app/plugins/kline/f10.py", "kline", set(), {"kline"})
    assert hits == set(), f"kline/f10.py 存在架构违规: {hits}"
    rows = []
    _check_no_write_code(rows)
    assert rows and rows[0]["ok"], rows


def test_quotes_f10_b1_finance_uses_today_str(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：f10_b1_finance 依赖 quotes._today_str() 且命中山内缓存后只拉一次底层。"""
    import types

    calls: list[tuple[str, object]] = []
    rec = types.SimpleNamespace(
        gu_dong_ren_shu_raw_float=123456.0,
        updated_date="2026-09-30",
        ipo_date="2001-08-27",
    )
    TDX_CLI._B1_FIN_CACHE.clear()

    def _fake_call(op: str, codes, **_kw):
        calls.append((op, list(codes)))
        return types.SimpleNamespace(records=[rec])

    monkeypatch.setattr(TDX_CLI, "call", _fake_call)
    expected = {"holders": 123456, "holder_report": "2026-09-30", "ipo_date": "2001-08-27"}
    assert TDX_F10.f10_b1_finance("sh600519") == expected
    assert TDX_F10.f10_b1_finance("sh600519") == expected
    assert calls == [("corporate.finance_batch", ["sh600519"])]


def test_f10_b2_uses_expected_data_date8_on_weekend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """周末/节假日按 trade_clock.expected_data_date8() 对齐周五落盘缓存，不再重复拉 8 路 F10。"""
    fake = _FakeF10()
    ctx = _make_ctx(tmp_path, monkeypatch, fake)
    ctx.trade_clock = SimpleNamespace(expected_data_date8=lambda: "20261211")
    K_F10.f10_brief(ctx, "sh600519")
    n = len(fake.calls)
    doc = ctx.cache_read(K_F10._b2_cache_name("sh600519"))
    assert doc["trade_date"] == "20261211"

    K_F10._f10_cache.clear()
    again = K_F10.f10_brief(ctx, "sh600519")
    assert len(fake.calls) == n
    assert again["val"]["pe_ttm"] == 20.49
