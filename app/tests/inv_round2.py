# -*- coding: utf-8 -*-
"""Round 2 Formal Invariants & Counterexample Hunter (Domains 7–10).

Companion catalog: docs/INVARIANTS.md (Domains 7–10, CE #6–#12).
"""
from __future__ import annotations

import json
import math
import random
import tempfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import amvlive, contract, live_quotes, quotes, quotes_protocol, sim_clock, themes, trade_clock
from app.core.main import create_app
from app.lib import indicators
from app.plugins.concept import render as concept_render
from app.plugins.daxiao import calc as daxiao_calc
from app.plugins.kline import intraday as kline_intraday
from app.plugins.news import cleaning as news_cleaning
from app.plugins.review import render as review_render
from app.plugins.sim import dojo, matching
from app.plugins.sim.store import SimStore

# ============================================================ Domain 7: Sim Replay / Dojo PIT & Corp Actions


def check_domain7_timestamp_watermark_boundaries() -> None:
    """Invariant 7.1: Exact trading-session & daily_watermark boundary transitions."""
    # 2026-01-05 is a Monday trading day; prior trading day is 2025-12-31.
    d8 = "20260105"
    prev_d8 = trade_clock.prev_trading_date("20260105").strftime("%Y%m%d")
    assert prev_d8 < d8

    cases = [
        ("09:24:59", prev_d8, "pre_open", False),
        ("09:25:00", prev_d8, "intraday", True),
        ("09:30:00", prev_d8, "intraday", True),
        ("11:30:00", prev_d8, "intraday", True),
        ("13:00:00", prev_d8, "intraday", True),
        ("14:59:59", prev_d8, "intraday", True),
        ("15:00:00", d8, "post_close", True),
    ]
    prev_ts = 0
    for hms, exp_wm, exp_phase, exp_cont in cases:
        ctx = sim_clock.SimContext(mode="replay", session_id="s1", as_of_date=d8, as_of_time=hms)
        dt = sim_clock.effective_now(ctx)
        assert ctx.daily_watermark == exp_wm, f"{hms}: got wm={ctx.daily_watermark}, expected {exp_wm}"
        assert sim_clock.daily_watermark(ctx) == exp_wm
        assert trade_clock.market_phase(dt) == exp_phase, f"{hms}: phase mismatch"
        assert trade_clock.in_continuous_session(dt) is exp_cont, f"{hms}: continuous mismatch"
        assert ctx.stream_ts > prev_ts, f"stream_ts not strictly increasing at {hms}"
        prev_ts = ctx.stream_ts

    # Weekend / non-trading day always resolves watermark to latest prior trading day regardless of time
    for hms in ("09:00:00", "14:59:59", "15:00:00"):
        sat_ctx = sim_clock.SimContext(mode="replay", as_of_date="20260103", as_of_time=hms)
        assert sat_ctx.daily_watermark == prev_d8
        assert trade_clock.market_phase(sim_clock.effective_now(sat_ctx)) == "non_trading"


def check_domain7_corp_action_conservation_fuzz() -> None:
    """Invariant 7.2: Multi-day corporate splits/dividends conservation, edge cases & idempotence."""
    rng = random.Random(702)
    state: dict[str, Any] = {
        "uid": "inv7_ca", "trade_date": "20260105", "sim_time": "15:00:00",
        "initial_cash": 500000.0, "cash": 500000.0, "frozen_cash": 0.0, "realized_pnl": 0.0,
        "positions": {}, "pending_orders": [], "cond_orders": [], "equity_curve": [], "meta": {},
    }
    ex, _ = matching.execute_order(
        state,
        {"ts_code": "600519.SH", "name": "贵州茅台", "side": "BUY", "qty": 400, "order_type": "limit", "price": 100.0, "trade_date": "20260105"},
        bar={"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "volume": 100000},
    )
    assert ex is not None

    def _cost_basis(st: dict[str, Any]) -> float:
        return sum(int(lt["qty"]) * float(lt["cost_price"]) for p in st["positions"].values() for lt in p.get("lots", []))

    # Edge cases: (1) zero cash dividend + 1.5x split; (2) dividend only; (3) zero-position stock ignored; (4) fractional 1.25x
    events = [
        ("20260106", [{"ts_code": "600519.SH", "event_date": "20260106", "m": 1.5, "c": 0.0}]),
        ("20260107", [{"ts_code": "600519.SH", "event_date": "20260107", "m": 1.0, "c": 2.5}]),
        ("20260108", [
            {"ts_code": "600519.SH", "event_date": "20260108", "m": 1.25, "c": 1.2},
            {"ts_code": "000001.SZ", "event_date": "20260108", "m": 2.0, "c": 10.0},  # zero position
        ]),
    ]
    for d8, cas in events:
        matching.roll_to_date(state, d8, corp_actions=cas)
        diff = abs(state["cash"] + _cost_basis(state) - (state["initial_cash"] + state["realized_pnl"]))
        assert diff <= 0.15, f"Conservation broken on {d8}: diff={diff}"
        assert "000001.SZ" not in state["positions"]

    # Idempotence: re-rolling same date with same corp_action must be a no-op
    cash_snap = state["cash"]
    qty_snap = state["positions"]["600519.SH"]["qty"]
    res_dup = matching.roll_to_date(state, "20260108", corp_actions=events[-1][1])
    assert res_dup["corp_actions_applied"] == []
    assert state["cash"] == cash_snap and state["positions"]["600519.SH"]["qty"] == qty_snap

    # Fractional non-integer split (e.g. m=1.3333 on 100 shares): cash non-negative, bounded truncation
    for trial in range(15):
        s2: dict[str, Any] = {
            "uid": f"inv7_frac_{trial}", "trade_date": "20260105", "sim_time": "15:00:00",
            "initial_cash": 100000.0, "cash": 100000.0, "frozen_cash": 0.0, "realized_pnl": 0.0,
            "positions": {}, "pending_orders": [], "cond_orders": [], "equity_curve": [], "meta": {},
        }
        matching.execute_order(
            s2, {"ts_code": "000001.SZ", "side": "BUY", "qty": 300, "order_type": "limit", "price": 20.0, "trade_date": "20260105"},
            bar={"open": 20.0, "high": 20.5, "low": 19.5, "close": 20.0, "volume": 100000},
        )
        m = rng.choice([1.0, 1.1, 1.2, 1.3333, 1.5, 2.0])
        c = round(rng.uniform(0.0, 2.0), 2)
        matching.roll_to_date(s2, "20260106", corp_actions=[{"ts_code": "000001.SZ", "event_date": "20260106", "m": m, "c": c}])
        assert s2["cash"] >= 0
        pos = s2["positions"]["000001.SZ"]
        assert pos["qty"] == int(300 * m + 1e-9)
        # Conservation holds within 1 share of new cost + rounding
        max_trunc = (20.0 / m) + 0.1
        diff = abs(s2["cash"] + _cost_basis(s2) - (s2["initial_cash"] + s2["realized_pnl"]))
        assert diff <= max_trunc, f"Fractional split conservation exceeded bound: diff={diff} > {max_trunc}"


class _FakeDojoMD:
    class _Mem:
        def batch_load_1m_days(self, *a: Any, **k: Any) -> None:
            return None

    mem_cache = _Mem()

    def _yellow_white(self, closes: list[float]) -> tuple[list[Any], list[float]]:
        return [None] * len(closes), list(closes)

    def list_trading_dates(self, end_date: str | None = None, limit: int = 10) -> list[str]:
        return ["20260105", "20260106", "20260107"]

    def get_daily_bars(self, code: str, d8: str, limit: int = 10, adjust: str = "raw", strict_before: bool = False, session_id: str = "") -> list[dict[str, Any]]:
        bars = [
            {"trade_date": "20260105", "open": 50.0, "high": 52.0, "low": 49.0, "close": 51.0, "raw_open": 50.0, "raw_high": 52.0, "raw_low": 49.0, "raw_close": 51.0, "volume": 10000, "amount": 510000},
            {"trade_date": "20260106", "open": 51.0, "high": 53.0, "low": 50.5, "close": 52.0, "raw_open": 51.0, "raw_high": 53.0, "raw_low": 50.5, "raw_close": 52.0, "volume": 12000, "amount": 624000},
        ]
        return [b for b in bars if (b["trade_date"] < d8 if strict_before else b["trade_date"] <= d8)]

    def get_bars_with_intraday_synthesis(self, code: str, d8: str, hms: str, limit: int = 240, adjust: str = "qfq_at_asof", session_id: str = "") -> dict[str, Any]:
        bars = self.get_daily_bars(code, d8, limit=limit)
        return {
            "bars": bars, "today_bar": bars[-1], "last_price": 52.0, "prev_close": 51.0,
            "limit_up": 56.1, "limit_down": 45.9,
            "intraday_bars": [{"time": "09:35", "hhmm": 935, "open": 51.0, "high": 52.2, "low": 50.9, "close": 52.0, "volume": 500, "amount": 26000}],
            "intraday_freq": "5m",
        }

    def get_intraday_bars(self, code: str, d8: str, as_of_time: str = "15:00:00", freq: str = "auto", session_id: str = "") -> dict[str, Any]:
        return {"bars": [{"time": "09:35", "hhmm": 935, "open": 51.0, "high": 52.2, "low": 50.9, "close": 52.0, "volume": 500, "amount": 26000}], "prev_close": 51.0}

    def get_auction_series(self, code: str, d8: str, hms: str, session_id: str = "") -> list[dict[str, Any]]:
        return [{"t": f"{d8} 09:25:00", "price": 51.2, "matched": 100, "unmatched": 0, "un_dir": 0}]

    def build_env_snapshot(self, d8: str, hms: str, is_live: bool = False, focus_ts_code: str = "") -> dict[str, Any]:
        return {
            "regime": {"state": "多", "pct": 70}, "position_cap_pct": 80, "gate_status": "green",
            "sentiment": {"stage": "主升", "score": 75, "zt_total": 60, "dt_total": 2},
            "index_880008": [{"date": "2026-01-05", "close": 5000.0}, {"date": "2026-01-06", "close": 5100.0}],
            "top_sectors": [{"rank": 1, "code": "881121", "name": "秘密半导体板块", "d1": 0.03, "d5": 0.08}],
            "stock_sector_ranks": [{"rank": 1}],
        }


def _make_blind_dojo(store: SimStore) -> dict[str, Any]:
    st = store.create_universe(
        name="道场·盲测·代号-K777", mode="dojo_run", initial_cash=100000.0,
        trade_date="20260106", sim_time="10:30:00",
        meta={"dojo": {
            "scenario": "random_blind", "scenario_name": "随机双盲", "train_mode": "blind", "train_view": "kline",
            "blind": True, "revealed": False, "day_index": 1, "total_days": 10, "multi_stock": False,
            "alias_code": "代号-K777", "ts_code": "688981.SH", "real_name": "中芯国际绝密",
            "sector_code": "881121", "sector_name": "秘密半导体板块",
            "start_date": "20260105", "current_date": "20260106", "run_dates": ["20260105", "20260106"],
            "all_future_dates": ["20260107"], "anchor_raw_close": 51.0, "scale_factor": 100.0 / 51.0,
        }},
    )
    store.save_universe(st)
    return st


def check_domain7_dojo_blind_kline_intraday_view_zero_leak() -> None:
    """Invariant 7.3 (read paths): Zero leakage across dojo/view, dojo/kline (d/w/m5), dojo/intraday."""
    secrets = ("688981", "中芯国际绝密", "20260105", "20260106", "2026-01-05", "2026-01-06", "881121", "秘密半导体板块")
    with tempfile.TemporaryDirectory() as td:
        store = SimStore(Path(td))
        st = _make_blind_dojo(store)
        md = _FakeDojoMD()
        for label, payload in (
            ("dojo/view", dojo.build_dojo_view(st, store, md)),
            ("dojo/kline:d", dojo.build_dojo_kline(st, store, md, period="d")),
            ("dojo/kline:w", dojo.build_dojo_kline(st, store, md, period="w")),
            ("dojo/kline:m5", dojo.build_dojo_kline(st, store, md, period="m5")),
            ("dojo/intraday", dojo.build_dojo_intraday(st, store, md)),
        ):
            blob = json.dumps(payload, ensure_ascii=False)
            for tok in secrets:
                assert tok not in blob, f"Blind leak in {label}: found {tok!r}"


def check_domain7_ce6_dojo_blind_pending_order_id_date_leak() -> None:
    """CE #6: Placing a pending order in blind dojo leaks real trade_date inside pending_orders[].order_id."""
    with tempfile.TemporaryDirectory() as td:
        store = SimStore(Path(td))
        st = _make_blind_dojo(store)
        md = _FakeDojoMD()
        res = dojo.place_dojo_order(st["uid"], store, md, {"side": "BUY", "order_type": "limit", "qty": 100, "price": 95.0})
        assert res["status"] == "PENDING"
        view = dojo.build_dojo_view(store.get_universe(st["uid"]), store, md)
        blob = json.dumps(view, ensure_ascii=False)
        assert "20260106" not in blob, f"CE #6: real date 20260106 leaked in blind dojo/view: {view['pending_orders']}"


# ============================================================ Domain 8: Pluggable Quotes/Feed Security & Symbol Algebra


def check_domain8_hist_allowed_methods_whitelist_fuzz() -> None:
    """Invariant 8.1: hist_call strictly enforces HIST_ALLOWED_METHODS and rejects all live/dunder/case variants."""
    bad_names = [
        "", "   ", None, "BARS.GET", "Bars.Get", "__init__", "__class__", "quotes.get_depth",
        "minutes.today", "quotes.get_quote", "bars.get;DROP", "bars.get\x00", "bars.get\n",
        "workdays.is_workday ", " bars.get\t\r", "call", "depth", "today_ticks", "f10.get",
    ]
    # Note: strip() on exact valid method names is allowed ONLY for clean names in HIST_ALLOWED_METHODS;
    # any non-whitelist / uppercase / live / NUL / dunder RPC MUST raise PermissionError.
    for name in bad_names:
        if isinstance(name, str) and name.strip() in quotes.HIST_ALLOWED_METHODS:
            continue
        with pytest.raises(PermissionError):
            quotes.hist_call(name)  # type: ignore[arg-type]

    # Exact whitelist members must NOT raise PermissionError (NullQuotesProvider returns None)
    for ok_name in sorted(quotes.HIST_ALLOWED_METHODS):
        quotes.hist_call(ok_name)


def check_domain8_global_symbol_algebra_valid_cases() -> None:
    """Invariant 8.2 (valid domain): A-share, BSE 920xxx, HK 4/5-digit GEM/mainboard, US, URL-encoded global indices."""
    assert quotes.normalize("920001") == "bj920001"
    assert quotes.to_ts_code("920001") == "920001.BJ"
    assert quotes.normalize("600519.SH") == "sh600519"
    assert quotes.normalize("000001") == "sz000001"
    assert quotes.normalize("430047") == "bj430047"
    assert quotes.normalize("830799") == "bj830799"
    for bad in ("", "   ", None, "12345", "1234567", "0700.HK", "600519.XX", "nan", "AAPL"):
        assert quotes.normalize(bad) is None  # type: ignore[arg-type]

    # HK 4-digit -> 5-digit zfill; 08xxx -> GEM (market 48) vs mainboard (market 31)
    hk700 = quotes.resolve_global_index("0700.HK")
    assert hk700 is not None and hk700["code"] == "00700.HK" and hk700["market"] == 31
    hk700_p = quotes.resolve_global_index("HK:0700")
    assert hk700_p is not None and hk700_p["code"] == "00700.HK" and hk700_p["market"] == 31
    hk_gem = quotes.resolve_global_index("08001.HK")
    assert hk_gem is not None and hk_gem["code"] == "08001.HK" and hk_gem["market"] == 48
    assert quotes.resolve_global_index("00000.HK") is None

    # URL-encoded ^ (%5E) and = (%3D)
    ixic = quotes.resolve_global_index("%5EIXIC")
    assert ixic is not None and ixic["code"] == "^IXIC"
    nq = quotes.resolve_global_index("NQ%3DF")
    assert nq is not None and nq["code"] == "NQ=F"

    # Invalid / NUL / empty / unicode / NaN inputs
    for bad in ("", "  ", None, "nan", "NaN", "US:AAPL\x00", "US:..A", "US:12345", "HK:0000", "🔥.HK"):
        assert quotes.resolve_global_index(bad) is None  # type: ignore[arg-type]


def check_domain8_ce7_quotes_normalize_unvalidated_prefix() -> None:
    """CE #7: quotes.normalize() accepts arbitrary non-digit/injected suffixes on sh/sz/bj prefixes."""
    for bad in ("shabcdef", "sh000001;DROP", "sh000001\x00x", "sh123456789", "sz!@#$%^"):
        assert quotes.normalize(bad) is None, f"CE #7: normalize({bad!r}) returned {quotes.normalize(bad)!r}"
        assert quotes.to_ts_code(bad) is None, f"CE #7: to_ts_code({bad!r}) returned {quotes.to_ts_code(bad)!r}"


def check_domain8_replay_fail_closed_all_facades() -> None:
    """Invariant 8.3: Under sim_clock.is_replay(), zero live provider calls leak across quotes/live_quotes/amvlive."""
    called: list[str] = []

    class _SpyProvider:
        def __getattr__(self, name: str) -> Any:
            def _trap(*a: Any, **k: Any) -> Any:
                called.append(name)
                raise AssertionError(f"Live provider method {name!r} called during replay!")
            return _trap

    spy = _SpyProvider()
    saved_hooks = dict(contract._HOOKS)  # noqa: SLF001
    try:
        contract._HOOKS["quotes.provider"] = lambda: spy  # noqa: SLF001
        contract._HOOKS["live_quotes.provider"] = lambda: spy  # noqa: SLF001
        contract._HOOKS["amv_live.provider"] = lambda: spy  # noqa: SLF001
        contract._HOOKS.pop("sim.quotes", None)  # noqa: SLF001
        contract._HOOKS.pop("sim.amv_live", None)  # noqa: SLF001
        ctx = sim_clock.SimContext(mode="replay", session_id="spy", as_of_date="20260105", as_of_time="10:30:00")
        with sim_clock.use_sim_context(ctx):
            assert quotes.call("quotes.get_depth", "sh600519") is None
            assert quotes.depth("sh600519") is None
            assert quotes.today_ticks("sh600519") == []
            assert quotes.minute_bars("sh600519") == []
            assert quotes.daily_bars("sh600519") == []
            assert quotes.index_daily_bars("000001.SH") == []
            assert quotes.minute_bars_days("sh600519") == {}
            assert quotes.minute_bars_history("sh600519", "20260105") == []
            assert quotes.xdxr("600519.SH") == []
            assert quotes.free_float("sh600519") is None
            assert quotes.order_quote("600519.SH") == {}
            assert quotes.global_ex_ticks("A_DJI") == {}
            assert quotes.global_ex_quote(["A_DJI"]) == {}
            assert quotes.global_ex_kline("^IXIC")["ok"] is False
            assert quotes.global_ex_intraday("^IXIC")["ok"] is False
            assert quotes.search_global_symbols("AAPL") == []
            assert quotes.warm_global_catalog() == 0
            assert quotes.f10_call("finance", "sh600519") is None
            assert quotes.f10_b1_flow("sh600519") == {}
            assert quotes.f10_b1_finance("sh600519") == {}
            assert quotes.money_flow_daily("600519.SH") == []
            assert quotes.ths_index_weekly("881121", "20260101") is None
            assert quotes.http_get_text("https://example.com") == (503, "")
            assert quotes.resolve_global_index("^IXIC")["code"] == "^IXIC"
            assert live_quotes.live_snapshot(["600519.SH"])["source"] == "sim:empty"
            assert live_quotes.live_quotes_map(["600519.SH"]) == {}
            assert live_quotes.live_quote("600519.SH") is None
            assert live_quotes.live_indices() == {}
            assert live_quotes.live_status()["source"] == "sim:replay"
            assert amvlive.snapshot() is None
            assert amvlive.last_error() is None
            assert isinstance(amvlive.in_session(), bool)
        assert called == [], f"Leaked live provider calls during replay: {called}"
    finally:
        contract._HOOKS.clear()  # noqa: SLF001
        contract._HOOKS.update(saved_hooks)  # noqa: SLF001


# ============================================================ Domain 9: Core HTTP Security & Control-Plane Isolation

_CACHED_CLIENT: TestClient | None = None


def _get_client() -> TestClient:
    global _CACHED_CLIENT
    if _CACHED_CLIENT is None:
        _CACHED_CLIENT = TestClient(create_app())
    return _CACHED_CLIENT


def check_domain9_csrf_origin_and_sim_blocked_paths() -> None:
    """Invariant 9.1 & 9.3 (enforced subset): Evil Origins/Referers -> 403; control paths blocked under replay."""
    client = _get_client()
    for origin in (
        "http://localhost.evil.com", "http://127.0.0.1.attacker.com", "https://evil.com:8810",
        "null", "file://", "http://localhost@evil.com",
    ):
        r = client.post("/api/notify/test", json={}, headers={"Origin": origin})
        assert r.status_code == 403, f"Origin {origin!r} was not rejected (got {r.status_code})"

    for ref in ("http://localhost.evil.com/x", "https://127.0.0.1.attacker.com/"):
        r = client.post("/api/notify/test", json={}, headers={"Referer": ref})
        assert r.status_code == 403, f"Referer {ref!r} was not rejected (got {r.status_code})"

    # _SIM_BLOCKED_CONTROL_PATHS under replay: exact, trailing slash -> 409; double-slash/case -> 404 (never 200)
    replay_hdrs = {"x-sim-date": "20260105", "x-sim-time": "10:30:00"}
    for path in ("/api/notify/test", "/api/notify/test/", "/api/notify/enqueue", "/api/shell/restart", "/api/ai/hosts/select", "/api/ai/runs", "/api/ai/runs/dummy/commit", "/api/ai/runs/dummy/cancel"):
        r = client.post(path, json={"confirm": True}, headers=replay_hdrs)
        assert r.status_code == 409, f"Replay control path {path} not 409 (got {r.status_code})"
    for path in ("//api/notify/test", "/API/notify/test"):
        r = client.post(path, json={"confirm": True}, headers=replay_hdrs)
        assert r.status_code in (404, 409), f"Variant control path {path} unexpectedly returned {r.status_code}"

    # Theme pack asset traversal containment
    for url in (
        "/themes/dark/%2e%2e/light/theme.json",
        "/themes/dark/assets/%2e%2e/theme.json",
        "/themes/dark/theme.json%00.css",
        "/themes/dark/C:/Windows/win.ini",
        "/themes/../dark/theme.json",
    ):
        r = client.get(url)
        assert r.status_code == 404, f"Theme asset traversal {url} returned {r.status_code}"


def check_domain9_ce8_csrf_schemeless_null_referer_bypass() -> None:
    """CE #8: _csrf_origin_guard lets schemeless / 'null' Referer headers bypass 403."""
    client = _get_client()
    for bad_ref in ("null", "evil.com/attack", "javascript:alert(1)"):
        r = client.post("/api/notify/test", json={}, headers={"Referer": bad_ref})
        assert r.status_code == 403, f"CE #8: Referer {bad_ref!r} bypassed CSRF guard (got {r.status_code})"


def check_domain9_ce9_plugin_asset_intra_plugin_traversal() -> None:
    """CE #9: plugin_asset() leaks backend Python source & plugin.json via frontend/%2e%2e/ or frontend/..\\."""
    client = _get_client()
    for url in (
        "/plugins/kline/frontend/%2e%2e/backend.py",
        "/plugins/kline/frontend/%2e%2e/plugin.json",
        "/plugins/kline/frontend/..\\plugin.json",
        "/plugins/kline/frontend/..%5cbackend.py",
    ):
        r = client.get(url)
        assert r.status_code == 404, f"CE #9: {url} leaked {len(r.content)} bytes (HTTP {r.status_code})"


def check_domain9_ce10_themes_write_missing_replay_guard() -> None:
    """CE #10: POST /api/themes/import & DELETE /api/themes/{id} are not blocked with 409 under replay."""
    client = _get_client()
    replay_hdrs = {"x-sim-date": "20260105", "x-sim-time": "10:30:00"}
    r1 = client.post("/api/themes/import", content=b"not-a-zip", headers=replay_hdrs)
    assert r1.status_code == 409, f"CE #10: POST /api/themes/import under replay returned {r1.status_code}"
    r2 = client.delete("/api/themes/custom-probe", headers=replay_hdrs)
    assert r2.status_code == 409, f"CE #10: DELETE /api/themes/custom-probe under replay returned {r2.status_code}"


# ============================================================ Domain 10: Domain Plugin Numerical & XSS Robustness


def check_domain10_valid_numerical_and_news_cleaning() -> None:
    """Invariant 10.1 & 10.2 (non-failing baseline): zero/negative prices & news cleaning never crash."""
    # Zero/negative prices in indicators
    y0, w0 = indicators.yellow_white_lines([0.0] * 130)
    assert all(v == 0.0 for v in w0) and all(v == 0.0 for v in y0[113:])
    yn, wn = indicators.yellow_white_lines([-5.0] * 130)
    assert all(math.isfinite(v) for v in wn) and all(v is not None and math.isfinite(v) for v in yn[113:])

    # Zero prices in daxiao.b1_factors_at (must return None, never ZeroDivisionError)
    zeros = [0.0] * 750
    f0 = daxiao_calc.b1_factors_at(749, zeros, zeros, [10.0] * 10, 10.0)
    assert f0["pos"] is None and f0["ma"] is None and f0["mom"] is None and f0["heat"] is None

    # News cleaning with hostile/XSS/NUL/unicode inputs must never crash
    for txt in ("<ScRiPt>alert(1)</ScRiPt>", "a\x00b", "【财联社1月5日电】测试", "", None):
        out = news_cleaning.clean_title_show(txt, txt)
        assert isinstance(out, str)


def check_domain10_ce11_numerical_nan_inf_zero_crashes() -> None:
    """CE #11: daxiao.calc crashes on NaN/Inf/zero[-21]; indicators & intraday emit NaN/Inf."""
    # 1. daxiao.calc.temp_of must not crash on NaN/Inf and must return None
    assert daxiao_calc.temp_of(float("nan"), 50.0, 50.0) is None
    assert daxiao_calc.temp_of(float("inf"), 50.0, 50.0) is None

    # 2. daxiao.calc.build_branch1 must not ZeroDivisionError when closes[-21] == 0.0
    dates = [f"202501{i:02d}" for i in range(750)]
    closes = [10.0] * 750
    closes[-21] = 0.0
    rep = daxiao_calc.build_branch1(dates, closes, [100.0] * 750, [("20250100", 12.0)] * 10)
    assert rep["index_chg_20d"] is None

    # 3. indicators.ma_series must not permanently poison window to NaN after inf exits
    ma = indicators.ma_series([10.0] * 14 + [float("inf")] + [10.0] * 20, 14)
    assert ma[-1] is not None and math.isfinite(ma[-1]), f"CE #11: ma[-1]={ma[-1]}"

    # 4. kline.intraday._intraday_points must not emit NaN close
    slots = ["09:30", "09:31", "09:32"]
    _, pts = kline_intraday._intraday_points(  # noqa: SLF001
        [{"t": "20260105 09:31", "o": 10.0, "h": 10.2, "l": 9.9, "c": float("nan"), "v": 100.0, "amount": 1000.0}],
        slots, 10.0,
    )
    for pt in pts:
        assert pt["close"] is None or math.isfinite(pt["close"]), f"CE #11: intraday emitted non-finite close: {pt}"


def check_domain10_ce12_xss_sanitizer_bypasses() -> None:
    """CE #12: concept.render.md_to_html & review.render._sanitize_html bypassed by slash-attrs, data:, entities, nested tags."""
    # 1. Slash-separated event handlers
    for payload in ("<svg/onload=alert(1)>", "<img/src=x/onerror=alert(1)>"):
        for out in (concept_render.md_to_html(payload), review_render._sanitize_html(payload)):  # noqa: SLF001
            low = out.lower()
            assert "onload=" not in low and "onerror=" not in low, f"CE #12: event handler survived: {out!r}"

    # 2. data:text/html and HTML-entity encoded javascript:
    for payload in (
        '<a href="data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==">x</a>',
        '<a href="&#106;avascript:alert(1)">x</a>',
    ):
        for out in (concept_render.md_to_html(payload), review_render._sanitize_html(payload)):  # noqa: SLF001
            low = out.lower()
            assert "data:text/html" not in low and "&#106;avascript:" not in low, f"CE #12: URI payload survived: {out!r}"

    # 3. Single-pass nested tag reassembly
    nested = "<scr<iframe/>ipt>alert(1)</scr<iframe/>ipt>"
    out_rev = review_render._sanitize_html(nested)  # noqa: SLF001
    assert "<script" not in out_rev.lower(), f"CE #12: nested tag reassembled <script>: {out_rev!r}"
