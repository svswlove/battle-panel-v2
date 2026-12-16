# -*- coding: utf-8 -*-
"""独立扩展行情门面（quotes_ex.py / MacExClient 7727）单元测试。"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import date as dt_date
from datetime import datetime as dt_datetime
from datetime import time as dt_time
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import contract, paths, quotes as Q, sim_clock  # noqa: E402
from app.core.contract import PluginContext, SimContext, load_manifest, register_hook  # noqa: E402
from app.plugins.quotes_tdx import (  # noqa: E402
    backend as tdx_backend,
    client as tdx_client,
    ex_catalog as QX_CAT,
    ex_client as QX,
    ex_specs as QX_SPECS,
)


@pytest.fixture(autouse=True)
def _reset_ex_caches():
    QX.reset_ex_cache()
    saved_hooks = dict(contract._HOOKS)
    saved_ctx = tdx_client.get_context()
    for k in [k for k in contract._HOOKS if k.startswith("sim.")]:
        contract._HOOKS.pop(k, None)
    tdx_ctx = PluginContext(load_manifest(ROOT / "app" / "plugins" / "quotes_tdx"))
    tdx_backend.register(tdx_ctx)
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        yield
    finally:
        QX.reset_ex_cache()
        sim_clock.reset_sim_context(tok)
        tdx_client.set_context(saved_ctx)
        contract._HOOKS.clear()
        contract._HOOKS.update(saved_hooks)


class _FakeMacExClient:
    def __init__(self, timeout: float = 4.0) -> None:
        self.timeout = timeout
        self.closed = False

    def __enter__(self) -> "_FakeMacExClient":
        return self

    def __exit__(self, *args: object) -> None:
        self.closed = True

    def goods_quotes(self, pairs: list[tuple[int, str]]) -> list[SimpleNamespace]:
        return [
            SimpleNamespace(
                market=m,
                code=cd,
                name="道琼斯" if cd == "A_DJI" else cd,
                fields={"pre_close": 50000.0, "close": 49500.0} if cd == "A_DJI" else {"pre_close": 0.0, "close": 0.0},
            )
            for m, cd in pairs
        ]

    def goods_tick_chart(self, market: int, code: str, query_date: Any = None) -> SimpleNamespace:
        if code == "A_DJI":
            return SimpleNamespace(
                name="道琼斯",
                pre_close=50000.0,
                close=49500.0,
                charts=[
                    SimpleNamespace(time=dt_time(22, 30), price=49900.0, avg=49900.0, vol=100),
                    SimpleNamespace(time=dt_time(22, 31), price=49500.0, avg=49700.0, vol=200),
                ],
            )
        if code == "A_IXIC":
            return SimpleNamespace(
                name="纳斯达克综合",
                pre_close=23334.0,
                close=0.0,
                charts=[SimpleNamespace(time=dt_time(22, 30), price=23334.0, avg=0.0, vol=0)],
            )
        raise RuntimeError("boom")


# ---------------------------------------------------------------- 1. 兼容旧 global_ex_ticks


def test_global_ex_ticks_normalizes_and_isolates_ashare_client() -> None:
    sentinel = object()
    old_client = tdx_client._CLIENT
    tdx_client._CLIENT = sentinel
    try:
        res = Q.global_ex_ticks(("A_DJI", "A_IXIC", "BAD"), client_factory=_FakeMacExClient)
        assert tdx_client._CLIENT is sentinel, "扩展行情绝不可触碰 A 股 7709 单例客户端"
        assert QX._EX_LOCK is not tdx_client._LOCK
    finally:
        tdx_client._CLIENT = old_client

    assert "A_DJI" in res
    assert res["A_DJI"]["ok"] is True
    assert res["A_DJI"]["pre_close"] == 50000.0
    assert res["A_DJI"]["last_price"] == 49500.0
    assert res["A_DJI"]["n_pts"] == 2
    assert res["A_DJI"]["points"] == [{"t": "22:30", "price": 49900.0}, {"t": "22:31", "price": 49500.0}]

    assert "A_IXIC" in res
    assert res["A_IXIC"]["n_pts"] == 1
    assert "BAD" not in res


def test_global_ex_ticks_degrades_gracefully_on_connect_error() -> None:
    def _boom(timeout: float) -> object:
        raise OSError("7727 unreachable")

    res = QX.global_ex_ticks(("A_DJI",), client_factory=_boom)
    assert res == {}


# ---------------------------------------------------------------- 2. resolve_global_index


def test_resolve_global_index_all_specs_case_and_url_unquote() -> None:
    expected_hero = {
        "^IXIC": (12, "A_IXIC", (), "纳斯达克"),
        "^GSPC": (12, "A_SPX", (), "标普500"),
        "^DJI": (12, "A_DJI", (), "道琼斯"),
        "^N225": (12, "NK0Y", ("C_NQJP",), "日经225"),
        "^KS11": (12, "D_NQKR", (), "韩国KOSPI"),
        "NQ=F": (12, "A_NDX", (), "纳指期货"),
    }
    for code, (mkt, ex_cd, fbs, name) in expected_hero.items():
        sp = Q.resolve_global_index(code)
        assert sp == {
            "code": code,
            "market": mkt,
            "ex_code": ex_cd,
            "fallbacks": fbs,
            "name": name,
            "decimals": 2,
            "kind": "外盘",
            "is_stock": False,
        }

    # 大小写不敏感 + URL 编码还原（%5E / %3D）
    assert Q.resolve_global_index("  %5eixic ")["code"] == "^IXIC"
    assert Q.resolve_global_index("%5EN225")["ex_code"] == "NK0Y"
    assert Q.resolve_global_index("nq%3df")["code"] == "NQ=F"
    assert Q.resolve_global_index("nq%3DF")["ex_code"] == "A_NDX"

    # 直接传 eltdx 扩展代码兼容（mkt 12 与 HSI/HZ5017 mkt 27 + B_DAX mkt 12）
    for ex_cd in ("A_IXIC", "A_SPX", "A_DJI", "A_NDX", "NK0Y", "C_NQJP", "D_NQKR", "A_SOX", "A_HXC", "CNY0", "B_DAX"):
        sp = Q.resolve_global_index(ex_cd.lower())
        assert sp is not None
        assert sp["code"] == ex_cd
        assert sp["market"] == 12
        assert sp["ex_code"] == ex_cd
        assert sp["decimals"] == 2
        assert sp["kind"] == "外盘" and sp["is_stock"] is False

    hsi = Q.resolve_global_index("hsi")
    assert hsi is not None and hsi["code"] == "HSI" and hsi["market"] == 27 and hsi["ex_code"] == "HSI"
    hstech = Q.resolve_global_index("hz5017")
    assert hstech is not None and hstech["code"] == "HZ5017" and hstech["market"] == 27 and hstech["name"] == "恒生科技指数"
    dax = Q.resolve_global_index("b_dax")
    assert dax is not None and dax["code"] == "B_DAX" and dax["market"] == 12 and dax["name"] == "德国DAX"

    # 美股规范码 <TICKER>.US 与 US:<TICKER>（零冲突：裸 ALL 不命中，ALL.US 命中美股）
    assert Q.resolve_global_index("ALL") is None
    sp_all_us = Q.resolve_global_index("all.us")
    assert sp_all_us is not None and sp_all_us["code"] == "ALL.US" and sp_all_us["market"] == 74 and sp_all_us["kind"] == "美股" and sp_all_us["is_stock"] is True

    sp_nvda = Q.resolve_global_index("nvda.us")
    assert sp_nvda == {
        "code": "NVDA.US",
        "market": 74,
        "ex_code": "NVDA",
        "fallbacks": (),
        "name": "英伟达",
        "decimals": 2,
        "kind": "美股",
        "is_stock": True,
    }
    assert Q.resolve_global_index("US:NVDA") == sp_nvda
    assert Q.resolve_global_index("us%3Anvda") == sp_nvda

    sp_amd = Q.resolve_global_index("AMD.US")
    assert sp_amd is not None and sp_amd["name"] == "超威半导体" and sp_amd["ex_code"] == "AMD" and sp_amd["market"] == 74

    sp_brkb = Q.resolve_global_index("brk.b.us")
    assert sp_brkb is not None and sp_brkb["code"] == "BRK.B.US" and sp_brkb["ex_code"] == "BRK.B" and sp_brkb["name"] == "伯克希尔B"
    assert Q.resolve_global_index("US:brk.b")["code"] == "BRK.B.US"

    # 未在内置热词表且内存目录未加载时，名称回退 ex_code
    sp_ionq = Q.resolve_global_index("ionq.us")
    assert sp_ionq is not None and sp_ionq["code"] == "IONQ.US" and sp_ionq["name"] == "IONQ"

    # 港股规范码 <5位>.HK（4位自动左补零；08开头路由48创业板，其余路由31主板）
    sp_700 = Q.resolve_global_index("00700.hk")
    assert sp_700 == {
        "code": "00700.HK",
        "market": 31,
        "ex_code": "00700",
        "fallbacks": (),
        "name": "腾讯控股",
        "decimals": 3,
        "kind": "港股",
        "is_stock": True,
    }
    assert Q.resolve_global_index("0700.HK") == sp_700
    assert Q.resolve_global_index("HK:0700") == sp_700

    sp_gem = Q.resolve_global_index("08017.hk")
    assert sp_gem is not None and sp_gem["code"] == "08017.HK" and sp_gem["market"] == 48 and sp_gem["ex_code"] == "08017" and sp_gem["kind"] == "港股" and sp_gem["is_stock"] is True
    assert Q.resolve_global_index("8017.HK")["market"] == 48

    # 未命中（A股/非法前后缀/空串/None）
    for bad in ("600519.SH", "000001.SH", "sh600519", "881101.TI", "", "   ", None, "UNKNOWN", ".US", "..US", "12345.US", "00000.HK", "700000"):
        assert Q.resolve_global_index(bad) is None  # type: ignore[arg-type]

    # 返回副本防调用方污染 GLOBAL_INDEX_SPECS
    sp_mut = Q.resolve_global_index("^IXIC")
    assert sp_mut is not None
    sp_mut["name"] = "TAMPERED"
    assert Q.resolve_global_index("^IXIC")["name"] == "纳斯达克"


# ---------------------------------------------------------------- 3. global_ex_kline


def test_global_ex_kline_all_7_periods_sorting_filtering_and_cache() -> None:
    from eltdx.mac.enums import Period

    calls: list[tuple[int, str, Any, int, int]] = []

    class _PeriodClient:
        def __init__(self, timeout: float = 5.0) -> None:
            self.timeout = timeout

        def __enter__(self) -> "_PeriodClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_kline(self, market: int, code: str, *, period: Any, start: int = 0, count: int = 240) -> list[Any]:
            calls.append((market, code, period, start, count))
            if period in (Period.DAILY, Period.WEEKLY):
                # 故意乱序 + 注入非法 <=0 / NaN 价测试过滤与升序排列
                return [
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 0, 0), open=23358.5, high=23717.3, low=23278.0, close=23587.9, vol=100.0, amount=0.0),
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 10, 0, 0), open=23872.0, high=24194.9, low=23303.2, close=23334.3, vol=90.0, amount=10.0),
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 9, 0, 0), open=0.0, high=100.0, low=90.0, close=95.0, vol=1.0, amount=0.0),
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 8, 0, 0), open=100.0, high=math.nan, low=90.0, close=95.0, vol=1.0, amount=0.0),
                ]
            return [
                SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 5, 0), open=23550.0, high=23600.0, low=23540.0, close=23587.9, vol=12.0, amount=0.0),
                SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 4, 55), open=23520.0, high=23560.0, low=23510.0, close=23552.8, vol=8.0, amount=0.0),
            ]

    period_expect = [
        ("d", Period.DAILY, False),
        ("w", Period.WEEKLY, False),
        ("m60", Period.MIN_60, True),
        ("m30", Period.MIN_30, True),
        ("m15", Period.MIN_15, True),
        ("m5", Period.MIN_5, True),
        ("m1", Period.MIN_1, True),
    ]
    for p_str, p_enum, is_min in period_expect:
        res = Q.global_ex_kline("^IXIC", period=p_str, count=120, start=0, client_factory=_PeriodClient)
        assert res["ok"] is True
        assert res["code"] == "^IXIC"
        assert res["ex_code"] == "A_IXIC"
        assert res["name"] == "纳斯达克"
        assert res["period"] == p_str
        assert len(res["bars"]) == 2
        if is_min:
            assert [b["t"] for b in res["bars"]] == ["20261211 04:55", "20261211 05:00"]
        else:
            assert [b["t"] for b in res["bars"]] == ["20261210", "20261211"]
        assert calls[-1] == (12, "A_IXIC", p_enum, 0, 120)

    assert len(calls) == 7

    # 30s TTL 缓存命中：同 key 不再打 7727
    res_cached = Q.global_ex_kline("%5Eixic", period="d", count=120, start=0, client_factory=_PeriodClient)
    assert res_cached["ok"] is True and len(calls) == 7

    # 按 (ex_code, period, start, count) 键隔离：改 start 触发新拉取
    res_p2 = Q.global_ex_kline("^IXIC", period="d", count=120, start=120, client_factory=_PeriodClient)
    assert res_p2["ok"] is True and len(calls) == 8
    assert calls[-1][3] == 120


def test_global_ex_kline_pagination_and_fallback_and_errors() -> None:
    page_calls: list[tuple[str, int, int]] = []

    class _FallbackAndPageClient:
        def __init__(self, timeout: float = 5.0) -> None:
            pass

        def __enter__(self) -> "_FallbackAndPageClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_kline(self, market: int, code: str, *, period: Any, start: int = 0, count: int = 240) -> list[Any]:
            page_calls.append((code, start, count))
            if code == "NK0Y":
                # 主代码返回空，触发 fallbacks=("C_NQJP",)
                return []
            if code == "C_NQJP":
                return [
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 0, 0), open=2466.0, high=2470.0, low=2441.0, close=2447.8, vol=0.0, amount=0.0)
                ]
            if code == "A_SPX":
                # 大于 700 根时自动分两页拉取（start=0 最新 700 根，start=700 更旧 50 根）
                base = dt_datetime(2025, 1, 1, 0, 0) if start == 0 else dt_datetime(2024, 10, 1, 0, 0)
                n = count if start == 0 else min(count, 50)
                return [
                    SimpleNamespace(
                        datetime=base + timedelta(days=i),
                        open=7000.0 + i,
                        high=7010.0 + i,
                        low=6990.0 + i,
                        close=7005.0 + i,
                        vol=10.0,
                        amount=0.0,
                    )
                    for i in range(n)
                ]
            raise RuntimeError("unexpected")

    # ^N225 兜底到 C_NQJP
    r_jp = Q.global_ex_kline("^N225", period="d", count=60, start=0, client_factory=_FallbackAndPageClient)
    assert r_jp["ok"] is True
    assert r_jp["code"] == "^N225"
    assert r_jp["ex_code"] == "C_NQJP"
    assert r_jp["name"] == "日经225"
    assert len(r_jp["bars"]) == 1

    # count=750 翻页：先 (0, 700) 再 (700, 50)，合并后按时间升序共 750 根
    r_big = Q.global_ex_kline("^GSPC", period="d", count=750, start=0, client_factory=_FallbackAndPageClient)
    assert r_big["ok"] is True
    assert len(r_big["bars"]) == 750
    assert r_big["bars"][0]["t"] == "20241001"
    assert r_big["bars"][-1]["t"] > "20260101"
    spx_pages = [(s, c) for cd, s, c in page_calls if cd == "A_SPX"]
    assert spx_pages == [(0, 700), (700, 50)]


def test_global_ex_kline_preserves_cross_midnight_minute_chronology() -> None:
    """外盘分钟 K 线同一交易日跨午夜（如美股 23:30->00:30->05:00）必须保留真实时序。"""

    class _CrossMidnightKlineClient:
        def __init__(self, timeout: float = 5.0) -> None:
            pass

        def __enter__(self) -> "_CrossMidnightKlineClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_kline(self, market: int, code: str, *, period: Any, start: int = 0, count: int = 240) -> list[Any]:
            return [
                SimpleNamespace(datetime=dt_datetime(2026, 12, 10, 5, 0), open=23350.0, high=23380.0, low=23320.0, close=23334.3, vol=0.0, amount=0.0),
                SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 23, 30), open=23360.0, high=23480.0, low=23350.0, close=23453.5, vol=0.0, amount=0.0),
                SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 0, 30), open=23453.5, high=23670.0, low=23440.0, close=23657.7, vol=0.0, amount=0.0),
                SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 5, 0), open=23550.0, high=23600.0, low=23540.0, close=23587.9, vol=0.0, amount=0.0),
            ]

    res = Q.global_ex_kline("^IXIC", period="m60", count=20, client_factory=_CrossMidnightKlineClient)
    assert res["ok"] is True
    assert [b["t"] for b in res["bars"]] == [
        "20261210 05:00",
        "20261211 23:30",
        "20261211 00:30",
        "20261211 05:00",
    ]
    assert res["bars"][-1]["c"] == 23587.9

    # 未知代码 / 非法周期 / 网络异常安全降级且不碰 A 股 _CLIENT
    sentinel = object()
    old_client = tdx_client._CLIENT
    tdx_client._CLIENT = sentinel
    try:
        assert Q.global_ex_kline("600519.SH")["ok"] is False
        assert Q.global_ex_kline("^IXIC", period="bad_p")["ok"] is False

        def _boom(timeout: float) -> object:
            raise ConnectionRefusedError("7727 down")

        err = Q.global_ex_kline("^DJI", client_factory=_boom)
        assert err["ok"] is False and err["bars"] == [] and err["code"] == "^DJI"
        assert tdx_client._CLIENT is sentinel
    finally:
        tdx_client._CLIENT = old_client


# ---------------------------------------------------------------- 4. global_ex_intraday


def test_global_ex_intraday_cross_midnight_dedupe_dates_and_fallback() -> None:
    seen_calls: list[tuple[int, str, Any]] = []

    class _IntradayClient:
        def __init__(self, timeout: float = 5.0) -> None:
            pass

        def __enter__(self) -> "_IntradayClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_tick_chart(self, market: int, code: str, query_date: Any = None) -> SimpleNamespace:
            seen_calls.append((market, code, query_date))
            if code == "A_IXIC":
                # 跨午夜美股 22:30 -> 23:59 -> 00:00 -> 04:59，并含重复 22:31 和非法 0 价
                return SimpleNamespace(
                    name="纳斯达克综合",
                    pre_close=23334.34,
                    close=0.0,  # 历史分时常为 0，需退回到末点 close
                    charts=[
                        SimpleNamespace(time=dt_time(22, 30), price=23400.0, avg=23380.0, vol=10),
                        SimpleNamespace(time=dt_time(22, 31), price=23410.0, avg=0.0, vol=20),
                        SimpleNamespace(time=dt_time(22, 31), price=23415.0, avg=23390.0, vol=25),
                        SimpleNamespace(time=dt_time(23, 59), price=0.0, avg=0.0, vol=0),  # 过滤非法价
                        SimpleNamespace(time=dt_time(0, 0), price=23500.0, avg=23450.0, vol=30),
                        SimpleNamespace(time=dt_time(4, 59), price=23587.96, avg=23490.0, vol=40),
                    ],
                )
            if code == "NK0Y":
                raise RuntimeError("NK0Y timeout")
            if code == "C_NQJP":
                # 跨午夜日经 14:55 -> 05:14
                return SimpleNamespace(
                    name="纳斯达克日本",
                    pre_close=2514.1,
                    close=2447.8,
                    charts=[
                        SimpleNamespace(time=dt_time(14, 55), price=2500.0, avg=2500.0, vol=5),
                        SimpleNamespace(time=dt_time(5, 14), price=2447.8, avg=2470.0, vol=15),
                    ],
                )
            raise RuntimeError("unknown")

    # 1) 美股跨午夜 + YYYY-MM-DD 解析 + 去重对齐 + last_price 补齐
    r_us = Q.global_ex_intraday("^IXIC", query_date="2026-12-10", client_factory=_IntradayClient)
    assert r_us["ok"] is True
    assert r_us["code"] == "^IXIC"
    assert r_us["ex_code"] == "A_IXIC"
    assert r_us["date"] == "20261210"
    assert r_us["prev_close"] == 23334.34
    assert r_us["last_price"] == 23587.96
    assert r_us["slots"] == ["22:30", "22:31", "00:00", "04:59"]
    assert [p["t"] for p in r_us["points"]] == r_us["slots"]
    assert r_us["points"][1] == {"t": "22:31", "close": 23415.0, "avg": 23390.0, "volume": 25.0, "amount": 0.0}
    assert seen_calls[-1] == (12, "A_IXIC", dt_date(2026, 12, 10))

    # 2) 15s TTL 缓存命中：同日传 YYYYMMDD / date 对象均命中同一缓存
    n_before = len(seen_calls)
    r_us2 = Q.global_ex_intraday("^IXIC", query_date="20261210", client_factory=_IntradayClient)
    r_us3 = Q.global_ex_intraday("^IXIC", query_date=dt_date(2026, 12, 10), client_factory=_IntradayClient)
    assert len(seen_calls) == n_before
    assert r_us2["slots"] == r_us["slots"] and r_us3["last_price"] == 23587.96

    # 3) ^N225 主代码异常兜底到 C_NQJP + 跨午夜保序
    r_jp = Q.global_ex_intraday("^N225", query_date=None, client_factory=_IntradayClient)
    assert r_jp["ok"] is True
    assert r_jp["ex_code"] == "C_NQJP"
    assert r_jp["slots"] == ["14:55", "05:14"]
    assert r_jp["points"][0]["t"] == "14:55" and r_jp["points"][1]["t"] == "05:14"

    # 4) 非法日期 / 未知代码 / 连接异常安全降级
    assert Q.global_ex_intraday("^IXIC", query_date="not-a-date", client_factory=_IntradayClient)["ok"] is False
    assert Q.global_ex_intraday("600519.SH", client_factory=_IntradayClient)["ok"] is False
    assert Q.global_ex_intraday("^DJI", client_factory=lambda t: (_ for _ in ()).throw(OSError("down")))["ok"] is False


# ---------------------------------------------------------------- 5. global_ex_quote


def test_global_ex_quote_batch_fallback_kline_and_ttl_cache() -> None:
    quote_calls: list[list[tuple[int, str]]] = []
    kline_calls: list[tuple[int, str]] = []

    class _QuoteClient:
        def __init__(self, timeout: float = 4.0) -> None:
            pass

        def __enter__(self) -> "_QuoteClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_quotes(self, pairs: list[tuple[int, str]]) -> list[SimpleNamespace]:
            quote_calls.append(list(pairs))
            out: list[SimpleNamespace] = []
            for m, cd in pairs:
                if cd == "A_IXIC":
                    out.append(SimpleNamespace(
                        market=m, code=cd, name="纳斯达克综合",
                        fields={"pre_close": 23000.0, "close": 23460.0, "open": 23100.0, "high": 23500.0, "low": 23050.0},
                    ))
                elif cd == "A_NDX":
                    # 缺失 pre_close -> 触发 goods_kline(DAILY, count=2) 补齐
                    out.append(SimpleNamespace(
                        market=m, code=cd, name="纳斯达克100",
                        fields={"pre_close": 0.0, "close": 26250.0, "open": 26000.0, "high": 26300.0, "low": 25950.0},
                    ))
                elif cd == "HSI":
                    out.append(SimpleNamespace(
                        market=m, code=cd, name="恒生指数",
                        fields={"pre_close": 22000.0, "close": 22220.0, "open": 22100.0, "high": 22300.0, "low": 21950.0},
                    ))
                elif cd == "C_NQJP":
                    out.append(SimpleNamespace(
                        market=m, code=cd, name="纳斯达克日本",
                        fields={"pre_close": 2500.0, "close": 2450.0, "open": 2480.0, "high": 2490.0, "low": 2440.0},
                    ))
            return out

        def goods_kline(self, market: int, code: str, *, period: Any, start: int = 0, count: int = 2) -> list[Any]:
            kline_calls.append((market, code))
            if code == "A_NDX":
                return [
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 10, 0, 0), open=25900.0, high=26100.0, low=25800.0, close=26000.0, vol=0.0, amount=0.0),
                    SimpleNamespace(datetime=dt_datetime(2026, 12, 11, 0, 0), open=26000.0, high=26300.0, low=25950.0, close=26250.0, vol=0.0, amount=0.0),
                ]
            return []

    res = Q.global_ex_quote(["^IXIC", "NQ=F", "^N225", "HSI", "600519.SH"], client_factory=_QuoteClient)
    assert set(res.keys()) == {"^IXIC", "NQ=F", "^N225", "HSI"}

    assert res["^IXIC"]["price"] == 23460.0
    assert res["^IXIC"]["prev_close"] == 23000.0
    assert res["^IXIC"]["change_pct"] == 2.0
    assert res["^IXIC"]["source"] == "eltdx:ex"

    # NQ=F 通过日线补齐 pre_close=26000.0 与 asof="2026-12-11"
    assert res["NQ=F"]["ex_code"] == "A_NDX"
    assert res["NQ=F"]["name"] == "纳指期货"
    assert res["NQ=F"]["price"] == 26250.0
    assert res["NQ=F"]["prev_close"] == 26000.0
    assert res["NQ=F"]["change_pct"] == round((26250.0 - 26000.0) / 26000.0 * 100.0, 4)
    assert res["NQ=F"]["asof"] == "2026-12-11"
    assert (12, "A_NDX") in kline_calls

    # ^N225 NK0Y 缺失 -> 兜底 C_NQJP
    assert res["^N225"]["ex_code"] == "C_NQJP"
    assert res["^N225"]["price"] == 2450.0
    assert res["^N225"]["change_pct"] == -2.0

    # HSI mkt=27
    assert res["HSI"]["price"] == 22220.0 and res["HSI"]["change_pct"] == 1.0

    # 15s TTL 缓存命中：再次查询不再发起 RPC
    n_q = len(quote_calls)
    res2 = Q.global_ex_quote(["^IXIC", "NQ=F"], client_factory=_QuoteClient)
    assert len(quote_calls) == n_q
    assert res2["^IXIC"]["price"] == 23460.0


# ---------------------------------------------------------------- 6. 回放态安全封存与钩子委派


def test_global_ex_sealed_in_replay_and_delegates_to_sim_hook() -> None:
    def _boom(timeout: float) -> object:
        raise AssertionError("回放态绝不允许连接 7727 外盘实盘通道!")

    sim_ctx = SimContext(mode="replay", session_id="s1", as_of_date="20261203", as_of_time="10:30:00")
    with sim_clock.use_sim_context(sim_ctx):
        # 纯函数映射在回放态仍正常可用
        sp = Q.resolve_global_index("^IXIC")
        assert sp is not None and sp["ex_code"] == "A_IXIC"

        # 无钩子时物理封存，返回安全空值，绝不触发 _boom
        rk = Q.global_ex_kline("^IXIC", period="d", count=60, client_factory=_boom)
        assert rk["ok"] is False and rk["bars"] == [] and rk["code"] == "^IXIC"

        ri = Q.global_ex_intraday("^N225", client_factory=_boom)
        assert ri["ok"] is False and ri["slots"] == [] and ri["points"] == [] and ri["code"] == "^N225"

        rq = Q.global_ex_quote(["^IXIC", "NQ=F"], client_factory=_boom)
        assert rq == {}

        rt = Q.global_ex_ticks(("A_DJI",), client_factory=_boom)
        assert rt == {}

        # 搜索与目录预热在回放态默认封存为空列表 / 0，防现代新股剧透
        rs = Q.search_global_symbols("英伟达", client_factory=_boom)
        assert rs == []
        rw = Q.warm_global_catalog(blocking=True, client_factory=_boom)
        assert rw == 0

        # 注册 sim.quotes 钩子时准确委派
        register_hook(
            "sim.quotes",
            lambda method, sc, *a, **kw: (
                {"ok": True, "code": "^IXIC", "ex_code": "A_IXIC", "name": "纳斯达克", "period": "d", "bars": [{"t": sc.as_of_date, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 0.0, "amount": 0.0}], "float_shares": None}
                if method == "global_ex_kline"
                else (
                    {"^IXIC": {"code": "^IXIC", "price": 20000.0, "source": "sim:hook"}}
                    if method == "global_ex_quote"
                    else (
                        [{"code": "AAPL.US", "name": "苹果", "kind": "美股", "market": 74, "ex_code": "AAPL", "exact": True}]
                        if method == "search_global_symbols"
                        else None
                    )
                )
            ),
        )
        rk_hook = Q.global_ex_kline("^IXIC", client_factory=_boom)
        assert rk_hook["ok"] is True and rk_hook["bars"][0]["t"] == "20261203"
        rq_hook = Q.global_ex_quote(["^IXIC"], client_factory=_boom)
        assert rq_hook["^IXIC"]["source"] == "sim:hook"
        rs_hook = Q.search_global_symbols("AAPL", client_factory=_boom)
        assert len(rs_hook) == 1 and rs_hook[0]["code"] == "AAPL.US"


# ---------------------------------------------------------------- 7. 美股/港股量纲与流通股增强 + 全域双层搜索引擎


def test_global_ex_kline_us_hk_volume_scaling_and_float_shares() -> None:
    class _StockKlineClient:
        def __init__(self, timeout: float = 5.0) -> None:
            pass

        def __enter__(self) -> "_StockKlineClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def goods_kline(self, market: int, code: str, *, period: Any, start: int = 0, count: int = 240) -> list[Any]:
            if (market, code) == (74, "NVDA"):
                return [
                    SimpleNamespace(
                        datetime=dt_datetime(2026, 12, 10, 0, 0),
                        open=124.0, high=126.5, low=123.5, close=125.5,
                        vol=260_000_000.0, amount=32_600_000_000.0, float_shares=2_400_000.0,
                    ),
                    SimpleNamespace(
                        datetime=dt_datetime(2026, 12, 11, 0, 0),
                        open=126.0, high=128.0, low=125.0, close=127.5,
                        vol=273_731_712.0, amount=34_685_227_008.0, float_shares=2_450_000.0,
                    ),
                ]
            if (market, code) == (31, "00700"):
                # 港股主板：vol 单位为百股(手)，需乘 100.0 归一为股；float_shares 单位为万股，乘 10000.0 为股
                return [
                    SimpleNamespace(
                        datetime=dt_datetime(2026, 12, 11, 0, 0),
                        open=345.0, high=350.0, low=344.0, close=347.2,
                        vol=187_794.0, amount=6_471_740_928.0, float_shares=909_055.8125,
                    ),
                ]
            if (market, code) == (48, "08017"):
                # 港股创业板 mkt=48：分钟线同样将 v 乘 100.0
                return [
                    SimpleNamespace(
                        datetime=dt_datetime(2026, 12, 11, 10, 0),
                        open=0.82, high=0.86, low=0.81, close=0.85,
                        vol=6_360.0, amount=537_580.0, float_shares=70_000.25,
                    ),
                ]
            return [
                SimpleNamespace(
                    datetime=dt_datetime(2026, 12, 11, 0, 0),
                    open=23000.0, high=23500.0, low=22900.0, close=23400.0,
                    vol=100.0, amount=0.0, float_shares=0.0,
                ),
            ]

    # 1) 美股 NVDA.US：vol 保持原值（股），float_shares = 2_450_000 * 10000 = 24_500_000_000 股
    r_us = Q.global_ex_kline("NVDA.US", period="d", count=10, client_factory=_StockKlineClient)
    assert r_us["ok"] is True
    assert r_us["code"] == "NVDA.US" and r_us["name"] == "英伟达"
    assert r_us["bars"][-1]["v"] == 273_731_712.0
    assert r_us["float_shares"] == 24_500_000_000.0

    # 缓存命中亦完整保留 float_shares
    r_us_cached = Q.global_ex_kline("US:nvda", period="d", count=10, client_factory=_StockKlineClient)
    assert r_us_cached["float_shares"] == 24_500_000_000.0

    # 2) 港股主板 00700.HK（及 0700.HK 归一）：vol 乘 100.0 归一为股，float_shares 乘 10000.0 归一为股
    r_hk = Q.global_ex_kline("0700.HK", period="d", count=10, client_factory=_StockKlineClient)
    assert r_hk["ok"] is True
    assert r_hk["code"] == "00700.HK" and r_hk["ex_code"] == "00700" and r_hk["name"] == "腾讯控股"
    assert r_hk["bars"][-1]["v"] == pytest.approx(18_779_400.0)
    assert r_hk["float_shares"] == pytest.approx(909_055.8125 * 10000.0)

    # 3) 港股创业板 08017.HK 分钟线：vol 同样乘 100.0
    r_gem = Q.global_ex_kline("08017.HK", period="m15", count=10, client_factory=_StockKlineClient)
    assert r_gem["ok"] is True and r_gem["bars"][-1]["v"] == pytest.approx(636_000.0)
    assert r_gem["float_shares"] == pytest.approx(70_000.25 * 10000.0)

    # 4) 外盘指数 float_shares=0 -> 返回 None
    r_idx = Q.global_ex_kline("^IXIC", period="d", count=5, client_factory=_StockKlineClient)
    assert r_idx["ok"] is True and r_idx["float_shares"] is None


def test_tier0_seed_search_zero_network_and_aliases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Tier 0 内置 100+ 热词表：冷启动无磁盘缓存且不触网时 0ms 瞬时命中。"""
    monkeypatch.setattr(QX_CAT, "_CATALOG_CACHE_PATH", tmp_path / "no_cache_yet.json")
    assert len(QX_SPECS._SEED_LIST) >= 100

    # PYTEST_CURRENT_TEST 环境下未传 client_factory 绝不发起真实网络请求
    def _forbid_net(timeout: float) -> object:
        raise AssertionError("Tier 0 搜索在 pytest 无缓存下绝不允许发起真实网络连接!")

    monkeypatch.setattr(QX_CAT, "default_mac_ex_client", _forbid_net)

    expect_top1 = [
        ("英伟达", "NVDA.US", "美股", 74, "NVDA", True),
        ("NVDA", "NVDA.US", "美股", 74, "NVDA", True),
        ("nvidia", "NVDA.US", "美股", 74, "NVDA", True),
        ("ywd", "NVDA.US", "美股", 74, "NVDA", True),
        ("AMD", "AMD.US", "美股", 74, "AMD", True),
        ("超威半导体", "AMD.US", "美股", 74, "AMD", True),
        ("cwbdt", "AMD.US", "美股", 74, "AMD", True),
        ("超威", "AMD.US", "美股", 74, "AMD", False),
        ("腾讯", "00700.HK", "港股", 31, "00700", True),
        ("00700", "00700.HK", "港股", 31, "00700", True),
        ("0700", "00700.HK", "港股", 31, "00700", True),
        ("tx", "00700.HK", "港股", 31, "00700", True),
        ("恒生科技", "HZ5017", "外盘", 27, "HZ5017", True),
        ("德国DAX", "B_DAX", "外盘", 12, "B_DAX", True),
        ("纳斯达克", "^IXIC", "外盘", 12, "A_IXIC", True),
        ("伯克希尔B", "BRK.B.US", "美股", 74, "BRK.B", True),
    ]
    for query, exp_code, exp_kind, exp_mkt, exp_ex, exp_exact in expect_top1:
        hits = Q.search_global_symbols(query, limit=8)
        assert hits, f"query={query!r} 未命中任何标的"
        top = hits[0]
        assert set(top.keys()) == {"code", "name", "kind", "market", "ex_code", "exact"}
        assert top["code"] == exp_code, f"query={query!r} top1={top}"
        assert top["kind"] == exp_kind
        assert top["market"] == exp_mkt
        assert top["ex_code"] == exp_ex
        assert top["exact"] is exp_exact

    assert Q.search_global_symbols("") == []
    assert Q.search_global_symbols("   ") == []
    assert Q.search_global_symbols("NVDA", limit=0) == []


def test_tier1_catalog_disk_cache_ranking_over_leveraged_etfs_and_multiword(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tier 1 全量目录：清理控制字符、原子落盘缓存、正股排第 1 压过 2x/3x 杠杆 ETF、多词分词。"""
    monkeypatch.setattr(paths, "OUT_DIR", tmp_path)
    cache_file = paths.plugin_cache_path("quotes_tdx", "global_ex_catalog_v1")
    monkeypatch.setattr(QX_CAT, "_CATALOG_CACHE_PATH", None)
    monkeypatch.setattr(QX_CAT, "_CATALOG_FETCH_PAGE", 3)  # 同时验证小页多次 start 翻页

    inst_calls: list[tuple[int, int, int]] = []
    mock_data: dict[int, list[SimpleNamespace]] = {
        74: [
            SimpleNamespace(market=74, code="AMDL", name="GraniteShares 2倍做多AMD每日ETF"),
            SimpleNamespace(market=74, code="AMDU", name="2倍做多超威半导体ETF"),
            SimpleNamespace(market=74, code="AMD", name="超威半导体\x00"),
            SimpleNamespace(market=74, code="NVDB", name="2倍做多英伟达ETF"),
            SimpleNamespace(market=74, code="NVDL", name="GraniteShares 2倍做多NVDA"),
            SimpleNamespace(market=74, code="NVDA", name="英伟达\x00"),
            SimpleNamespace(market=74, code="IONQ", name="IonQ\x00\x01"),
            SimpleNamespace(market=74, code="RDDT", name="Reddit"),
            SimpleNamespace(market=74, code="AAC+", name="SPAC权证应过滤"),
        ],
        31: [
            SimpleNamespace(market=31, code="07200", name="FL二南方腾讯杠杆"),
            SimpleNamespace(market=31, code="00700", name="腾讯控股\x00"),
            SimpleNamespace(market=31, code="09988", name="阿里巴巴－Ｗ\x00"),  # 全角符号归一
        ],
        48: [
            SimpleNamespace(market=48, code="08017", name="捷利交易宝\x00"),
        ],
        12: [
            SimpleNamespace(market=12, code="A_IXIC", name="纳斯达克综合"),
            SimpleNamespace(market=12, code="B_DAX", name="德国DAX指数"),
            SimpleNamespace(market=12, code="A_NBI", name="纳指生物科技指数"),
        ],
        27: [
            SimpleNamespace(market=27, code="HSI", name="恒生指数"),
            SimpleNamespace(market=27, code="HZ5017", name="恒生科技指数"),
            SimpleNamespace(market=27, code="HZ5014", name="恒生国企指数"),
        ],
    }

    class _CatalogClient:
        def __init__(self, timeout: float = 10.0) -> None:
            pass

        def __enter__(self) -> "_CatalogClient":
            return self

        def __exit__(self, *args: object) -> None:
            pass

        def instruments(self, market: int, start: int = 0, count: int = 600) -> list[SimpleNamespace]:
            inst_calls.append((market, start, count))
            rows = mock_data.get(market, [])
            return rows[start : start + count]

    total = Q.warm_global_catalog(blocking=True, client_factory=_CatalogClient)
    assert total > 100
    assert cache_file.is_file()
    raw_disk = cache_file.read_text(encoding="utf-8")
    assert "\x00" not in raw_disk and "\x01" not in raw_disk
    assert "AAC+" not in raw_disk

    # 1) 内存目录加载后，resolve_global_index 自动返回真实中文/官方名与扩展目录指数
    assert Q.resolve_global_index("IONQ.US")["name"] == "IonQ"
    assert Q.resolve_global_index("08017.HK")["name"] == "捷利交易宝"
    assert Q.resolve_global_index("09988.HK")["name"] == "阿里巴巴-W"
    sp_nbi = Q.resolve_global_index("a_nbi")
    assert sp_nbi is not None and sp_nbi["code"] == "A_NBI" and sp_nbi["market"] == 12 and sp_nbi["name"] == "纳指生物科技指数"

    # 2) 精准排序：正股排第 1，严格压过 2倍做多衍生 ETF
    for q_str, must_first in (
        ("英伟达", "NVDA.US"),
        ("NVDA", "NVDA.US"),
        ("AMD", "AMD.US"),
        ("超威", "AMD.US"),
        ("超威半导体", "AMD.US"),
        ("腾讯", "00700.HK"),
        ("00700", "00700.HK"),
        ("0700", "00700.HK"),
        ("IONQ", "IONQ.US"),
        ("RDDT", "RDDT.US"),
        ("捷利交易宝", "08017.HK"),
    ):
        res = Q.search_global_symbols(q_str, limit=10, client_factory=_CatalogClient)
        assert res and res[0]["code"] == must_first, f"q={q_str!r} got={res[:3]}"

    # 验证衍生 ETF 仍在后续候选中可搜到，但排在正股之后
    amd_hits = [r["code"] for r in Q.search_global_symbols("AMD", limit=10, client_factory=_CatalogClient)]
    assert amd_hits[0] == "AMD.US" and "AMDL.US" in amd_hits[1:]
    nv_hits = [r["code"] for r in Q.search_global_symbols("英伟达", limit=10, client_factory=_CatalogClient)]
    assert nv_hits[0] == "NVDA.US" and "NVDB.US" in nv_hits[1:]

    # 3) 多词空格分词检索
    mw1 = Q.search_global_symbols("nvda 英伟达", limit=5, client_factory=_CatalogClient)
    assert mw1 and mw1[0]["code"] == "NVDA.US" and mw1[0]["exact"] is True
    mw2 = Q.search_global_symbols("阿里巴巴 港股", limit=5, client_factory=_CatalogClient)
    assert mw2 and mw2[0]["code"] == "09988.HK"

    # 4) 清空内存缓存后，第二次 warm_global_catalog 直接命中磁盘缓存，零 RPC 调用
    calls_before = len(inst_calls)
    QX.reset_ex_cache()
    reloaded = Q.warm_global_catalog(blocking=False, client_factory=_CatalogClient)
    assert reloaded == total
    assert len(inst_calls) == calls_before
    assert Q.search_global_symbols("IONQ", limit=3, client_factory=_CatalogClient)[0]["code"] == "IONQ.US"

    # 5) 非阻塞后台单飞热身验证（缓存过期后异步线程刷新）
    doc = json.loads(cache_file.read_text(encoding="utf-8"))
    doc["updated_at"] = time.time() - QX_CAT.EX_CATALOG_TTL_S - 100
    cache_file.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    QX.reset_ex_cache()

    Q.warm_global_catalog(blocking=False, client_factory=_CatalogClient)
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if Q.resolve_global_index("IONQ.US")["name"] == "IonQ":
            break
        time.sleep(0.02)
    assert Q.resolve_global_index("IONQ.US")["name"] == "IonQ"
