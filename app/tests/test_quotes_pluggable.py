# -*- coding: utf-8 -*-
"""可插拔行情与整推提供方（quotes_tdx / feed_qmt）契约与端到端回归测试。

验证 4 条核心架构不变量：
1. 替换 `quotes_tdx` 为自定义 `quotes_mock` 提供方后，100% `ctx.quotes` 调用无缝路由，零 Core / Domain 修改；
2. 拔除/禁用全部行情与整推提供方后，`create_app()` 与 `/api/health` / `/api/live_quotes/status` 零崩溃安全降级；
3. Core 的 `sim_clock` 时光机回放闸门常驻 L0，即使装入任意自定义提供方也 100% Fail-Closed，绝不泄露实盘；
4. 两个同时启用的 provider 声明重复能力（如 `"quotes"`）时被插件总线清晰拒绝（能力冲突）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import amvlive, contract, feed, live_quotes, main as core_main, quotes, sim_clock  # noqa: E402
from app.core.contract import PluginContext, SimContext, validate_manifest  # noqa: E402
from app.core.quotes_protocol import (  # noqa: E402
    NULL_AMV_LIVE_PROVIDER,
    NULL_FEED_PROVIDER,
    NULL_LIVE_QUOTES_PROVIDER,
    NULL_QUOTES_PROVIDER,
)


@pytest.fixture(autouse=True)
def _isolate_hooks_and_sim():
    saved_hooks = dict(contract._HOOKS)
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        yield
    finally:
        sim_clock.reset_sim_context(tok)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved_hooks)


def _write_plugin(
    root: Path,
    pid: str,
    *,
    kind: str = "provider",
    provides: list[str] | None = None,
    enabled: bool = True,
    backend_code: str = "from fastapi import APIRouter\ndef register(ctx):\n    return APIRouter()\n",
    data: dict[str, Any] | None = None,
) -> Path:
    pdir = root / pid
    pdir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "manifest_version": 1,
        "id": pid,
        "name": pid,
        "version": "1.0.0",
        "min_core_version": "0.5.0",
        "enabled": enabled,
        "kind": kind,
        "backend": {"module": "backend", "entry": "register", "timeout_ms": 5000, "permissions": []},
        "frontend": {"module": "frontend.js", "cards": []},
        "data": data or {"read": [], "panel": [], "write": []},
        "config": {},
        "depends": [],
    }
    if provides is not None:
        manifest["provides"] = provides
    (pdir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (pdir / "backend.py").write_text(backend_code, encoding="utf-8")
    (pdir / "frontend.js").write_text("export function mount() {}\n", encoding="utf-8")
    return pdir


def test_swap_quotes_tdx_for_custom_mock_provider(tmp_path: Path) -> None:
    """1. 用自定义 quotes_mock 替换 quotes_tdx，100% ctx.quotes 调用路由至 mock，零 Core/Domain 改动。"""
    pdir = tmp_path / "plugins"
    mock_backend = '''
from fastapi import APIRouter

class MockQuotesProvider:
    def __init__(self):
        self.calls = []
    def call(self, fn_name, *a, **kw):
        self.calls.append(("call", fn_name, a))
        return {"mock_call": fn_name, "args": a}
    def hist_call(self, fn_name, *a, **kw):
        self.calls.append(("hist_call", fn_name))
        return {"mock_hist": fn_name}
    def depth(self, glb):
        self.calls.append(("depth", glb))
        return {"mock_depth": glb}
    def daily_bars(self, glb, count=8, adjust=None):
        self.calls.append(("daily_bars", glb, count, adjust))
        return [{"t": "20261210", "c": 123.45}]
    def order_quote(self, ts_code):
        self.calls.append(("order_quote", ts_code))
        return {"code": ts_code, "last": 99.9, "source": "quotes_mock"}
    def global_ex_quote(self, codes, **kw):
        self.calls.append(("global_ex_quote", list(codes)))
        return {"NVDA.US": {"price": 150.0, "source": "quotes_mock"}}
    def f10_b1_flow(self, glb):
        self.calls.append(("f10_b1_flow", glb))
        return {"main_net_today": 42.0}
    def reset(self):
        self.calls.append(("reset",))

class MockLiveHub:
    def start(self): pass
    def stop(self): pass
    def live_snapshot(self, codes=None, **kw):
        return {"trade_date": "20261210", "asof": "10:00:00", "phase": "intraday",
                "frozen_close": False, "source": "quotes_mock:live", "count": 1,
                "quotes": {"600519.SH": {"code": "600519.SH", "price": 1688.0}}}
    def live_indices(self, **kw):
        return {"000001.SH": {"last": 3500.0, "source": "quotes_mock"}}
    def status(self, now=None):
        return {"running": True, "source": "quotes_mock:live"}
    def reset(self): pass

_PROV = MockQuotesProvider()
_HUB = MockLiveHub()

def register(ctx):
    ctx.register_hook("quotes.provider", lambda: _PROV)
    ctx.register_hook("live_quotes.provider", lambda: _HUB)
    ctx.register_hook("live_quotes.status", _HUB.status)
    return APIRouter()
'''
    _write_plugin(
        pdir, "quotes_mock", kind="provider",
        provides=["quotes", "quotes_ex", "quotes_f10", "live_quotes"],
        backend_code=mock_backend,
    )
    consumer_backend = '''
from fastapi import APIRouter

def register(ctx):
    r = APIRouter()
    @r.get("/probe")
    def probe():
        return {
            "depth": ctx.quotes.depth("sh600519"),
            "order": ctx.quotes.order_quote("600519.SH"),
            "ex": ctx.quotes.global_ex_quote(["NVDA.US"]),
            "flow": ctx.quotes.f10_b1_flow("sh600519"),
            "live": ctx.quotes.live_snapshot(["600519.SH"]),
            "hist": ctx.quotes.hist_call("bars.get", "sh600519"),
        }
    return r
'''
    _write_plugin(
        pdir, "consumer_demo", kind="domain",
        backend_code=consumer_backend,
        data={"read": [], "panel": [], "write": [], "quotes": True},
    )

    app = core_main.create_app(plugins_dir=pdir)
    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert sorted(r_health.json()["plugins"]) == ["consumer_demo", "quotes_mock"]

    r_probe = client.get("/api/p/consumer_demo/probe")
    assert r_probe.status_code == 200
    body = r_probe.json()
    assert body["depth"] == {"mock_depth": "sh600519"}
    assert body["order"]["source"] == "quotes_mock"
    assert body["ex"]["NVDA.US"]["source"] == "quotes_mock"
    assert body["flow"] == {"main_net_today": 42.0}
    assert body["live"]["source"] == "quotes_mock:live"
    assert body["hist"] == {"mock_hist": "bars.get"}

    # /api/live_quotes/status 也自动走 mock 钩子
    r_st = client.get("/api/live_quotes/status")
    assert r_st.status_code == 200
    assert r_st.json()["source"] == "quotes_mock:live"


def test_all_quote_and_feed_providers_disabled_degrades_safely(tmp_path: Path) -> None:
    """2. 禁用/拔出全部 quotes 与 feed provider 后，create_app() / /api/health / 所有门面零崩溃安全降级。"""
    pdir = tmp_path / "plugins_no_providers"
    _write_plugin(pdir, "quotes_tdx", kind="provider", provides=["quotes", "live_quotes"], enabled=False)
    _write_plugin(pdir, "feed_qmt", kind="provider", provides=["feed", "amv_live"], enabled=False)
    _write_plugin(
        pdir, "domain_demo", kind="domain",
        data={"read": [], "panel": [], "write": [], "quotes": True, "feed": True, "amv_live": True},
    )

    app = core_main.create_app(plugins_dir=pdir)
    with TestClient(app) as client:
        r_h = client.get("/api/health")
        assert r_h.status_code == 200
        assert r_h.json()["ok"] is True
        assert r_h.json()["plugins"] == ["domain_demo"]

        r_ph = client.get("/_plugins/health")
        assert r_ph.status_code == 200
        assert r_ph.json()["ok"] is True

        r_lq = client.get("/api/live_quotes/status")
        assert r_lq.status_code == 200
        assert r_lq.json()["source"] == "live_quotes:disabled"
        assert r_lq.json()["running"] is False

    # 门面全部退回 NullProvider 且零异常
    assert quotes._provider() is NULL_QUOTES_PROVIDER
    assert quotes.depth("sh600519") is None
    assert quotes.daily_bars("sh600519") == []
    assert quotes.order_quote("600519.SH") == {}
    assert quotes.global_ex_quote(["NVDA.US"]) == {}
    assert quotes.http_get_text("https://example.com") == (503, "")
    assert quotes.normalize("600519.SH") == "sh600519"
    assert quotes.resolve_global_index("NVDA.US")["code"] == "NVDA.US"

    assert feed.get_feed() is NULL_FEED_PROVIDER
    assert feed.get_feed().status()["state"] == "DISABLED"
    assert feed.get_feed().quote("600519.SH") is None
    assert feed.get_feed().order_quote("600519.SH") == {}

    assert live_quotes.get_hub() is NULL_LIVE_QUOTES_PROVIDER
    assert live_quotes.live_snapshot()["source"] == "live_quotes:disabled"

    assert amvlive._provider() is NULL_AMV_LIVE_PROVIDER
    assert amvlive.snapshot() is None
    assert amvlive.last_error() == "disabled"


def test_core_sim_replay_veil_blocks_custom_provider_fail_closed() -> None:
    """3. Core 回放闸门常驻 L0：即使装入自定义 provider，回放态也 100% 拦截且绝不触发 provider 方法。"""

    class _ExplodingProvider:
        def __getattr__(self, name: str):
            def _boom(*args: Any, **kwargs: Any) -> Any:
                raise AssertionError(f"回放态绝不可穿透调用 provider.{name}!")

            return _boom

    boom = _ExplodingProvider()
    contract._HOOKS.clear()
    contract.register_hook("quotes.provider", lambda: boom)
    contract.register_hook("live_quotes.provider", lambda: boom)
    contract.register_hook("amv_live.provider", lambda: boom)

    replay_ctx = SimContext(
        mode="replay",
        session_id="test-replay-veil",
        as_of_date="20261203",
        as_of_time="10:30:00",
        daily_watermark="20261202",
        stream_ts=1796265000,
    )
    tok = sim_clock.set_sim_context(replay_ctx)
    try:
        assert quotes.call("quotes.get_depth", ["sh600519"]) is None
        assert quotes.depth("sh600519") is None
        assert quotes.today_ticks("sh600519") == []
        assert quotes.minute_bars("sh600519") == []
        assert quotes.daily_bars("sh600519") == []
        assert quotes.order_quote("600519.SH") == {}
        assert quotes.order_metrics("sh600519") == {"atr14": None, "ma5": None}
        assert quotes.global_ex_quote(["NVDA.US"]) == {}
        assert quotes.global_ex_kline("NVDA.US")["ok"] is False
        assert quotes.f10_call("valuation", "sh600519") is None
        assert quotes.http_get_text("https://example.com") == (503, "")

        # live_quotes 回放态同样在 Core 拦截
        snap = live_quotes.live_snapshot()
        assert snap["source"] == "sim:empty"
        assert snap["quotes"] == {}
        assert live_quotes.live_status()["source"] == "sim:replay"

        # amv_live 回放态同样在 Core 拦截
        assert amvlive.snapshot() is None
        assert amvlive.last_error() is None

        # hist_call 白名单在 Core 强制执行
        with pytest.raises(PermissionError):
            quotes.hist_call("quotes.get_depth", ["sh600519"])
    finally:
        sim_clock.reset_sim_context(tok)


def test_duplicate_enabled_quotes_providers_rejected(tmp_path: Path) -> None:
    """4. 两个同时启用的 provider 都声明 'quotes' 能力时，被插件总线以能力冲突清晰拒绝。"""
    pdir = tmp_path / "plugins_dup"
    _write_plugin(pdir, "quotes_alpha", kind="provider", provides=["quotes"], enabled=True)
    _write_plugin(pdir, "quotes_beta", kind="provider", provides=["quotes"], enabled=True)

    app = core_main.create_app(plugins_dir=pdir)
    client = TestClient(app)

    r_ph = client.get("/_plugins/health")
    assert r_ph.status_code == 200
    body = r_ph.json()
    assert body["ok"] is False
    by_id = {p["id"]: p for p in body["plugins"]}
    assert by_id["quotes_alpha"]["ok"] is True
    assert by_id["quotes_beta"]["ok"] is False
    assert "能力冲突" in (by_id["quotes_beta"]["error"] or "")
    assert "quotes" in (by_id["quotes_beta"]["error"] or "")
