# -*- coding: utf-8 -*-
"""独立扩展行情门面（quotes_ex.py / MacExClient 7727）单元测试。"""
from __future__ import annotations

import math
import sys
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

from app.core import contract, quotes as Q, quotes_ex as QX, sim_clock  # noqa: E402
from app.core.contract import SimContext, register_hook  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_ex_caches():
    QX.reset_ex_cache()
    saved_hooks = dict(contract._HOOKS)
    for k in [k for k in contract._HOOKS if k.startswith("sim.")]:
        contract._HOOKS.pop(k, None)
    tok = sim_clock.set_sim_context(sim_clock.LIVE_CONTEXT)
    try:
        yield
    finally:
        QX.reset_ex_cache()
        sim_clock.reset_sim_context(tok)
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
    old_client = Q._CLIENT
    Q._CLIENT = sentinel
    try:
        res = Q.global_ex_ticks(("A_DJI", "A_IXIC", "BAD"), client_factory=_FakeMacExClient)
        assert Q._CLIENT is sentinel, "扩展行情绝不可触碰 A 股 7709 单例客户端"
        assert QX._EX_LOCK is not Q._LOCK
    finally:
        Q._CLIENT = old_client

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
        }

    # 大小写不敏感 + URL 编码还原（%5E / %3D）
    assert Q.resolve_global_index("  %5eixic ")["code"] == "^IXIC"
    assert Q.resolve_global_index("%5EN225")["ex_code"] == "NK0Y"
    assert Q.resolve_global_index("nq%3df")["code"] == "NQ=F"
    assert Q.resolve_global_index("nq%3DF")["ex_code"] == "A_NDX"

    # 直接传 eltdx 扩展代码兼容（mkt 12 与 HSI mkt 27）
    for ex_cd in ("A_IXIC", "A_SPX", "A_DJI", "A_NDX", "NK0Y", "C_NQJP", "D_NQKR", "A_SOX", "A_HXC", "CNY0"):
        sp = Q.resolve_global_index(ex_cd.lower())
        assert sp is not None
        assert sp["code"] == ex_cd
        assert sp["market"] == 12
        assert sp["ex_code"] == ex_cd
        assert sp["decimals"] == 2

    hsi = Q.resolve_global_index("hsi")
    assert hsi is not None and hsi["code"] == "HSI" and hsi["market"] == 27 and hsi["ex_code"] == "HSI"

    # 未命中（A股/空串/None）
    for bad in ("600519.SH", "000001.SH", "sh600519", "881101.TI", "", "   ", None, "UNKNOWN"):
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
    old_client = Q._CLIENT
    Q._CLIENT = sentinel
    try:
        assert Q.global_ex_kline("600519.SH")["ok"] is False
        assert Q.global_ex_kline("^IXIC", period="bad_p")["ok"] is False

        def _boom(timeout: float) -> object:
            raise ConnectionRefusedError("7727 down")

        err = Q.global_ex_kline("^DJI", client_factory=_boom)
        assert err["ok"] is False and err["bars"] == [] and err["code"] == "^DJI"
        assert Q._CLIENT is sentinel
    finally:
        Q._CLIENT = old_client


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

        # 注册 sim.quotes 钩子时准确委派
        register_hook(
            "sim.quotes",
            lambda method, sc, *a, **kw: (
                {"ok": True, "code": "^IXIC", "ex_code": "A_IXIC", "name": "纳斯达克", "period": "d", "bars": [{"t": sc.as_of_date, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 0.0, "amount": 0.0}]}
                if method == "global_ex_kline"
                else (
                    {"^IXIC": {"code": "^IXIC", "price": 20000.0, "source": "sim:hook"}}
                    if method == "global_ex_quote"
                    else None
                )
            ),
        )
        rk_hook = Q.global_ex_kline("^IXIC", client_factory=_boom)
        assert rk_hook["ok"] is True and rk_hook["bars"][0]["t"] == "20261203"
        rq_hook = Q.global_ex_quote(["^IXIC"], client_factory=_boom)
        assert rq_hook["^IXIC"]["source"] == "sim:hook"
