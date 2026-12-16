# -*- coding: utf-8 -*-
"""Phase 0 后端性能缓存与单飞（singleflight）守门测试。"""
from __future__ import annotations

import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core import quotes as Q  # noqa: E402
from app.plugins.kline import daily as D  # noqa: E402
from app.plugins.kline import intraday as I  # noqa: E402
from app.plugins.kline import local_daily as LD  # noqa: E402
from app.plugins.kline import root_routes as rr  # noqa: E402
from app.plugins.quotes_tdx import client as TDX_CLI  # noqa: E402
from app.plugins.quotes_tdx.client_cache import _Cache  # noqa: E402


# ---------------------------------------------------------------- 1. _Cache.get_or_load 单飞


def test_cache_get_or_load_singleflight_dedups_concurrent_threads() -> None:
    """并发两线程读同一 key：loader 只执行一次，两线程拿到同一值。"""
    c = _Cache(keep=8)
    started = threading.Event()
    release = threading.Event()
    calls = {"n": 0}
    results: List[Any] = [None, None]
    errors: List[BaseException] = []

    def loader() -> Dict[str, int]:
        calls["n"] += 1
        started.set()
        assert release.wait(timeout=5.0)
        return {"v": 42}

    def worker(idx: int) -> None:
        try:
            results[idx] = c.get_or_load("sh600519", 10.0, loader)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker, args=(0,))
    t1.start()
    assert started.wait(timeout=5.0)

    t2 = threading.Thread(target=worker, args=(1,))
    t2.start()
    time.sleep(0.03)
    assert t2.is_alive(), "第二线程应在 inflight Event 上等待，不得抢跑"

    release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert not errors
    assert calls["n"] == 1
    assert results == [{"v": 42}, {"v": 42}]
    assert c.get("sh600519", 10.0) == {"v": 42}
    assert c._inflight == {}


def test_cache_get_or_load_exception_wakes_waiter() -> None:
    """领跑线程 loader 抛异常必须清理 inflight 并唤醒等待线程，绝不死锁。"""
    c = _Cache(keep=8)
    started = threading.Event()
    release = threading.Event()
    calls = {"n": 0}
    res1: List[Any] = []
    res2: List[Any] = []

    def flaky_loader() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            started.set()
            assert release.wait(timeout=5.0)
            raise RuntimeError("upstream boom")
        return "recovered"

    def run1() -> None:
        try:
            c.get_or_load("k1", 10.0, flaky_loader)
        except RuntimeError as exc:
            res1.append(str(exc))

    def run2() -> None:
        res2.append(c.get_or_load("k1", 10.0, flaky_loader))

    t1 = threading.Thread(target=run1)
    t1.start()
    assert started.wait(timeout=5.0)

    t2 = threading.Thread(target=run2)
    t2.start()
    time.sleep(0.03)
    assert t2.is_alive()

    release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert not t1.is_alive() and not t2.is_alive()
    assert res1 == ["upstream boom"]
    assert res2 == ["recovered"]
    assert calls["n"] == 2
    assert c._inflight == {}


def test_cache_get_or_load_cache_none_flag() -> None:
    c = _Cache(keep=4)
    n = {"v": 0}

    def load_none() -> None:
        n["v"] += 1
        return None

    assert c.get_or_load("k", 10.0, load_none, cache_none=False) is None
    assert c.get_or_load("k", 10.0, load_none, cache_none=False) is None
    assert n["v"] == 2

    assert c.get_or_load("k2", 10.0, load_none, cache_none=True) is None
    assert c.get_or_load("k2", 10.0, load_none, cache_none=True) is None
    assert n["v"] == 3


def test_quotes_today_ticks_concurrent_singleflight(monkeypatch) -> None:
    """并发调用 quotes_tdx.client.today_ticks 共享单次 eltdx 拉取。"""
    TDX_CLI.reset_client_caches()
    started = threading.Event()
    release = threading.Event()
    calls = {"n": 0}

    def fake_call(fn_name: str, glb: str, start: int = 0, count: int = 1800, **kw):
        calls["n"] += 1
        started.set()
        assert release.wait(timeout=5.0)
        return SimpleNamespace(ticks=[SimpleNamespace(price=10.0)], count=1)

    monkeypatch.setattr(TDX_CLI, "call", fake_call)
    out: List[Any] = [None, None]
    t1 = threading.Thread(target=lambda: out.__setitem__(0, TDX_CLI.today_ticks("sh600519")))
    t2 = threading.Thread(target=lambda: out.__setitem__(1, TDX_CLI.today_ticks("sh600519")))
    t1.start()
    assert started.wait(timeout=5.0)
    t2.start()
    time.sleep(0.03)
    release.set()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert calls["n"] == 1
    assert len(out[0]) == 1 and len(out[1]) == 1
    TDX_CLI.reset_client_caches()


# ---------------------------------------------------------------- 2. _AUCTION_MEMO


class _FakeAuctionPt:
    def __init__(self, tl: str, price: float, matched: float = 100.0) -> None:
        self.time_label = tl
        self.price = price
        self.matched_volume = matched
        self.unmatched_volume = 10.0
        self.unmatched_direction_raw = 1


def _fake_dt_cls(fixed: datetime):
    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):  # noqa: ANN001
            return fixed
    return _FixedDatetime


def test_auction_memo_and_pre0927_empty_not_cached(monkeypatch) -> None:
    """09:27 前空列表不缓存；非空短 TTL=10s；09:27 后/历史长缓存且跨 quotes 隔离。"""
    I._AUCTION_MEMO.clear()

    class _AQ:
        def __init__(self) -> None:
            self.calls = 0
            self.pts: List[Any] = []

        def call(self, fn: str, glb: str, date_iso: str):
            assert fn == "auctions.series"
            self.calls += 1
            return SimpleNamespace(points=list(self.pts))

    q1 = _AQ()
    ctx1 = SimpleNamespace(quotes=q1)

    # 1) 当日 09:20 且返回空 [] → 不缓存，第二次仍重查
    monkeypatch.setattr(I, "datetime", _fake_dt_cls(datetime(2026, 12, 9, 9, 20, 0)))
    assert I._auction(ctx1, "sh600519", "20261209") == []
    assert I._auction(ctx1, "sh600519", "20261209") == []
    assert q1.calls == 2

    # 2) 当日 09:20 返回非空 → 命中 10s 缓存
    q1.pts = [_FakeAuctionPt("09:20:00", 10.5)]
    out1 = I._auction(ctx1, "sh600519", "20261209")
    assert len(out1) == 1 and out1[0]["price"] == 10.5
    out1[0]["price"] = 999.0  # 外部篡改不得污染缓存
    out2 = I._auction(ctx1, "sh600519", "20261209")
    assert q1.calls == 3
    assert out2[0]["price"] == 10.5

    # 3) 09:27 之后与历史日期：缓存 12h（含空列表），且跨 quotes 实例隔离
    monkeypatch.setattr(I, "datetime", _fake_dt_cls(datetime(2026, 12, 9, 9, 28, 0)))
    q2 = _AQ()
    ctx2 = SimpleNamespace(quotes=q2)
    assert I._auction(ctx2, "sh600519", "20261209") == []
    assert I._auction(ctx2, "sh600519", "20261209") == []
    assert q2.calls == 1

    # 历史日期 12h 缓存
    q2.pts = [_FakeAuctionPt("09:25:00", 11.2)]
    assert len(I._auction(ctx2, "sh600519", "20261208")) == 1
    assert len(I._auction(ctx2, "sh600519", "20261208")) == 1
    assert q2.calls == 2

    # 上限 256 淘汰校验
    for i in range(I._AUCTION_MEMO_MAX + 10):
        I._auction(ctx2, f"sh60{i:04d}", "20261208")
    assert len(I._AUCTION_MEMO) <= I._AUCTION_MEMO_MAX


# ---------------------------------------------------------------- 3. _FACTOR_BAD_MEMO


def _mk_factor_db(path: Path, bad_codes: List[str]) -> Path:
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE factor_health (ts_code TEXT PRIMARY KEY, status TEXT)")
    for c in bad_codes:
        con.execute("INSERT INTO factor_health VALUES (?, 'mismatch')", (c,))
    con.commit()
    con.close()
    return path


def test_factor_health_bad_memo_and_ctx_isolation(tmp_path: Path) -> None:
    """同一 ctx 60s 内只读库一次；不同 ctx 彼此隔离；返回 set 副本防篡改。"""
    LD._FACTOR_BAD_MEMO.clear()
    db1 = _mk_factor_db(tmp_path / "a.db", ["000001.SZ"])
    db2 = _mk_factor_db(tmp_path / "b.db", ["600519.SH"])

    class _Ctx:
        def __init__(self, db_path: Path) -> None:
            self.db_path = db_path
            self.reads = 0

        def db_read(self, _name: str):
            self.reads += 1
            return sqlite3.connect("file:%s?mode=ro" % str(self.db_path).replace("\\", "/"), uri=True)

    ctx1 = _Ctx(db1)
    ctx2 = _Ctx(db2)

    s1 = LD._factor_health_bad(ctx1)
    assert s1 == {"000001.SZ"}
    s1.add("MUTATED.SZ")
    assert LD._factor_health_bad(ctx1) == {"000001.SZ"}
    assert ctx1.reads == 1

    # 另一个 ctx 必须隔离，不能串到 ctx1 的缓存
    assert LD._factor_health_bad(ctx2) == {"600519.SH"}
    assert ctx2.reads == 1


# ---------------------------------------------------------------- 4. build_kline / _KLINE_MEMO / refresh / include_mf


class _BarObj:
    def __init__(self, day: str, close: float) -> None:
        self.time = datetime.strptime(day + "1500", "%Y%m%d%H%M")
        self.open = self.high = self.low = self.close = close
        self.volume_lots = 100.0
        self.amount = 1e6


class _StubMf:
    def __init__(self, tag: str = "live") -> None:
        self.tag = tag
        self.calls: List[Dict[str, Any]] = []

    def build_mf(self, ts_code: str, dates: List[str], closes: Any,
                 lookback: int = 20, records: int = 700) -> Dict[str, Any]:
        self.calls.append({"ts_code": ts_code, "lookback": lookback, "n": len(dates)})
        n = len(dates)
        return {
            "lookback": lookback,
            "主力资金": [1.0] * n, "主买": [2.0] * n,
            "占成交": [0.1] * n, "占流通": [0.2] * n, "q": [3.0] * n,
            "source": self.tag,
        }


class _KlineQuotes:
    def __init__(self, close: float = 10.0) -> None:
        self.close = close
        self.bar_calls = 0

    def normalize(self, code: str):
        return Q.normalize(code)

    def call(self, fn_name: str, *args, **kwargs):
        if fn_name == "bars.get":
            self.bar_calls += 1
            return SimpleNamespace(bars=[
                _BarObj("20261201", self.close),
                _BarObj("20261202", self.close + 1.0),
                _BarObj("20261203", self.close + 2.0),
            ])
        return None


class _KlineCtx:
    def __init__(self, quotes: Any, mf_stub: _StubMf, *, postclose: bool = False) -> None:
        self.quotes = quotes
        self._mf = mf_stub
        self.trade_clock = SimpleNamespace(postclose=lambda: postclose)

    def db_read(self, name: str):
        raise FileNotFoundError(name)

    def lib(self, name: str):
        if name == "l2_mf":
            return self._mf
        raise FileNotFoundError(name)


def test_build_kline_include_mf_false_and_lookback_zero_clamp() -> None:
    """include_mf=False 跳过 build_mf(mf=None)；mf_lookback=0 仍夹到 1。"""
    D._KLINE_MEMO.clear()
    stub = _StubMf()
    q = _KlineQuotes(close=10.0)
    ctx = _KlineCtx(q, stub)

    app = FastAPI()
    app.include_router(rr.register_root(ctx), prefix="/api")
    client = TestClient(app)

    # include_mf=0 → 跳过 build_mf，mf 为 None
    r_no_mf = client.get("/api/kline/600519.SH?limit=3&include_mf=0").json()
    assert r_no_mf["mf"] is None
    assert len(r_no_mf["bars"]) == 3
    assert len(stub.calls) == 0

    # mf_lookback=0（默认 include_mf=1）→ 仍调 build_mf 且夹到 1（保 test_kline_compat.py:813）
    r_lb0 = client.get("/api/kline/600519.SH?limit=3&mf_lookback=0").json()
    assert r_lb0["mf"]["lookback"] == 1
    assert len(stub.calls) == 1
    assert stub.calls[0]["lookback"] == 1


def test_build_kline_memo_refresh_bypass_and_cross_ctx_isolation() -> None:
    """_KLINE_MEMO 命中免重拉；refresh=True 强制穿透；不同 ctx 彼此隔离；返回深拷贝。"""
    D._KLINE_MEMO.clear()
    stub1 = _StubMf("src1")
    q1 = _KlineQuotes(close=10.0)
    ctx1 = _KlineCtx(q1, stub1, postclose=True)

    p1 = rr.build_kline(ctx1, "600519.SH", period="d", limit=120)
    assert q1.bar_calls == 1
    assert p1["bars"][0]["c"] == 10.0
    p1["bars"][0]["c"] = -999.0  # 外部篡改不得污染缓存

    # 第二次命中 _KLINE_MEMO
    p2 = rr.build_kline(ctx1, "600519.SH", period="d", limit=120)
    assert q1.bar_calls == 1
    assert p2["bars"][0]["c"] == 10.0

    # refresh=True 穿透缓存并刷新
    q1.close = 20.0
    p3 = rr.build_kline(ctx1, "600519.SH", period="d", limit=120, refresh=True)
    assert q1.bar_calls == 2
    assert p3["bars"][0]["c"] == 20.0

    # 跨 ctx 隔离（即使不同 quotes 或同 quotes 不同 ctx 都不得串味）
    stub2 = _StubMf("src2")
    q2 = _KlineQuotes(close=50.0)
    ctx2 = _KlineCtx(q2, stub2)
    p_other = rr.build_kline(ctx2, "600519.SH", period="d", limit=120)
    assert q2.bar_calls == 1
    assert p_other["bars"][0]["c"] == 50.0
    assert p_other["mf"]["source"] == "src2"

    # 同 quotes 不同 ctx 也隔离
    ctx3 = _KlineCtx(q2, _StubMf("src3"))
    p_same_q = rr.build_kline(ctx3, "600519.SH", period="d", limit=120)
    assert q2.bar_calls == 2
    assert p_same_q["mf"]["source"] == "src3"


def test_build_intraday_refresh_bypasses_disk_cache() -> None:
    """盘后 `/api/intraday/{code}?refresh=1` 跳过磁盘缓存重拉。"""
    today8 = datetime.now().strftime("%Y%m%d")
    disk: Dict[str, Any] = {
        f"intraday_root_sh600519_{today8}": {
            "v": rr._INTRADAY_DISK_VER,
            "date8": today8,
            "payload": {
                "version": "intraday-" + rr.INTRADAY_VERSION,
                "code": "600519.SH", "date": today8, "adj": "front",
                "stale": False, "vol_unit": "股", "source": "disk-cached",
                "prev_close": 10.0, "session": {}, "auction": [],
                "points": [{"t": "09:30", "close": 10.0}], "count": 1,
                "date_fallback": False,
            },
        }
    }

    class _IQ:
        def __init__(self) -> None:
            self.m_calls = 0

        def normalize(self, code: str):
            return Q.normalize(code)

        def minute_bars(self, glb: str, count: int = 241):
            self.m_calls += 1
            b = SimpleNamespace(
                time=datetime.strptime(today8 + "0931", "%Y%m%d%H%M"),
                open=11.0, high=11.2, low=10.9, close=11.1,
                volume_lots=50.0, amount=55500.0,
            )
            return [b]

        def daily_bars(self, glb: str, count: int = 8, adjust=None):
            return []

        def call(self, fn_name: str, *args, **kwargs):
            return None

    q = _IQ()
    ctx = SimpleNamespace(
        quotes=q,
        trade_clock=SimpleNamespace(postclose=lambda: True),
        cache_read=lambda name: disk[name],
        cache_write=lambda name, doc: disk.__setitem__(name, doc),
    )

    hit = rr.build_intraday(ctx, "600519.SH")
    assert hit["source"] == "disk-cached"
    assert q.m_calls == 0

    fresh = rr.build_intraday(ctx, "600519.SH", refresh=True)
    assert fresh["source"] == "eltdx"
    assert q.m_calls == 1


def test_quotes_free_float_caches_and_circuit_breaks_resource_format_error(monkeypatch) -> None:
    """quotes_tdx.client.free_float 缓存正值；遇到 ResourceFormatError 不丢连接不重试并熔断后续调用。"""
    TDX_CLI.reset_client_caches()
    drops: List[int] = []
    calls: List[List[str]] = []

    class ResourceFormatError(Exception):
        pass

    class _HelpersOk:
        def daily_share_capital(self, codes):
            calls.append(list(codes))
            return SimpleNamespace(rows=[SimpleNamespace(full_code="sh600519", free_float_shares=1256197800.0)])

    class _HelpersBroken:
        def daily_share_capital(self, codes):
            calls.append(list(codes))
            raise ResourceFormatError("duplicate security keys: 0:301272")

    cli_box = [SimpleNamespace(helpers=_HelpersOk(), close=lambda: None)]
    monkeypatch.setattr(TDX_CLI, "_client", lambda: cli_box[0])
    monkeypatch.setattr(TDX_CLI, "_drop_client", lambda: drops.append(1))

    # 1) 正常值命中 12h 缓存
    assert TDX_CLI.free_float("600519.SH") == 1256197800.0
    assert TDX_CLI.free_float("sh600519") == 1256197800.0
    assert len(calls) == 1

    # 2) ResourceFormatError 立即熔断：只调 1 次、不 _drop_client、后续 0 次调用直返 None
    cli_box[0] = SimpleNamespace(helpers=_HelpersBroken(), close=lambda: None)
    assert TDX_CLI.free_float("000858.SZ") is None
    assert len(calls) == 2
    assert len(drops) == 0
    assert TDX_CLI.free_float("300750.SZ") is None
    assert len(calls) == 2
    TDX_CLI.reset_client_caches()


def test_daily_build_mf_injects_shares_fn_and_memoizes() -> None:
    """build_mf 仅在签名支持时注入 shares_fn，并命中 _MF_MEMO（refresh=True 穿透）。"""
    D._MF_MEMO.clear()
    seen_shares: List[Any] = []

    class _MfWithShares:
        def __init__(self) -> None:
            self.n = 0

        def build_mf(self, ts_code: str, dates: List[str], closes: Any = None,
                     lookback: int = 20, records: int = 700, shares_fn=None) -> Dict[str, Any]:
            self.n += 1
            seen_shares.append(shares_fn(ts_code) if callable(shares_fn) else None)
            return {
                "lookback": lookback, "主力资金": [1.0] * len(dates), "主买": [1.0] * len(dates),
                "占成交": [0.1] * len(dates), "占流通": [0.2] * len(dates), "q": [1.0] * len(dates),
                "source": "live",
            }

    mf_lib = _MfWithShares()
    q = SimpleNamespace(normalize=Q.normalize, free_float=lambda glb: 987654.0 if glb == "sh600519" else None)
    ctx = SimpleNamespace(quotes=q, lib=lambda name: mf_lib)
    bars = [{"t": "20261209", "c": 10.0}, {"t": "20261210", "c": 10.5}]

    r1 = D.build_mf(ctx, "600519.SH", bars, lookback=20)
    assert r1["source"] == "live"
    assert mf_lib.n == 1
    assert seen_shares == [987654.0]

    # 命中 _MF_MEMO
    r2 = D.build_mf(ctx, "600519.SH", bars, lookback=20)
    assert r2["source"] == "live"
    assert mf_lib.n == 1

    # refresh=True 穿透 _MF_MEMO
    D.build_mf(ctx, "600519.SH", bars, lookback=20, refresh=True)
    assert mf_lib.n == 2


def test_build_intraday_multi_root_fetches_exact_days_without_pagination() -> None:
    """无 end/before/after 时仅拉 n 天；带翻页参数时拉 INTRADAY_MULTI_MAX_DAYS。"""
    asked: List[int] = []

    class _MQ:
        def normalize(self, code: str):
            return Q.normalize(code)

        def minute_bars_days(self, glb: str, days: int = 5):
            asked.append(days)
            return {
                "20261209": [SimpleNamespace(
                    time=datetime(2026, 12, 9, 9, 31), open=10.0, high=10.2, low=9.9, close=10.1,
                    volume_lots=10.0, amount=10100.0,
                )],
                "20261210": [SimpleNamespace(
                    time=datetime(2026, 12, 10, 9, 31), open=10.1, high=10.3, low=10.0, close=10.2,
                    volume_lots=12.0, amount=12240.0,
                )],
            }

        def daily_bars(self, glb: str, count: int = 8, adjust=None):
            return []

    ctx = SimpleNamespace(quotes=_MQ())
    out_plain = I.build_intraday_multi_root(ctx, "600519.SH", days=2)
    assert out_plain["source"] == "eltdx"
    assert asked == [2]

    I.build_intraday_multi_root(ctx, "600519.SH", days=2, end="20261209")
    assert asked == [2, I.INTRADAY_MULTI_MAX_DAYS]


def test_weekend_expected_date_postclose_caches_and_base_kline_reuse() -> None:
    """周末 expected_data_date8 命中周五盘后落盘缓存（intraday/multi/bars/quote5）+ build_kline 复用 inc_mf=0。"""
    from app.plugins.kline import quote5 as Q5  # noqa: PLC0415

    D._KLINE_MEMO.clear()
    D._MF_MEMO.clear()
    D._BARS_MEMO.clear()
    Q5._Q5_MEMO.clear()
    disk: Dict[str, Any] = {}
    fri = "20261211"

    class _FullQ:
        def __init__(self) -> None:
            self.m_calls = 0
            self.md_calls = 0
            self.d_calls = 0
            self.q5_calls = 0
            self.bar_calls = 0

        def normalize(self, code: str):
            return Q.normalize(code)

        def minute_bars(self, glb: str, count: int = 241):
            self.m_calls += 1
            return [SimpleNamespace(
                time=datetime.strptime(fri + "0931", "%Y%m%d%H%M"),
                open=10.0, high=10.2, low=9.9, close=10.1, volume_lots=50.0, amount=50500.0,
            )]

        def minute_bars_days(self, glb: str, days: int = 5):
            self.md_calls += 1
            return {
                "20261210": [SimpleNamespace(
                    time=datetime.strptime("202612100931", "%Y%m%d%H%M"),
                    open=9.9, high=10.0, low=9.8, close=10.0, volume_lots=40.0, amount=40000.0,
                )],
                fri: [SimpleNamespace(
                    time=datetime.strptime(fri + "0931", "%Y%m%d%H%M"),
                    open=10.0, high=10.2, low=9.9, close=10.1, volume_lots=50.0, amount=50500.0,
                )],
            }

        def daily_bars(self, glb: str, count: int = 8, adjust=None):
            self.d_calls += 1
            return [_BarObj("20261210", 10.0), _BarObj(fri, 10.1)]

        def stock_aux(self, glb: str):
            return {"limit_up": 11.0, "limit_down": 9.0, "circ": 1e8, "avg5": 1000.0}

        def depth(self, glb: str):
            self.q5_calls += 1
            return SimpleNamespace(
                last_price=10.1, last_close_price=10.0, high_price=10.2, low_price=9.9,
                update_time_raw=150000,
                buy_levels=[SimpleNamespace(price=10.09, volume=10)],
                sell_levels=[SimpleNamespace(price=10.11, volume=12)],
                total_hand=500, current_hand=5, outer_disc=300, inside_dish=200,
            )

        def today_ticks(self, glb: str):
            return []

        def call(self, fn_name: str, *args, **kwargs):
            if fn_name == "bars.get":
                self.bar_calls += 1
                return SimpleNamespace(bars=[_BarObj("20261210", 10.0), _BarObj(fri, 10.1)])
            return None

    mf_seen_exp: List[Any] = []

    class _MfCap:
        def build_mf(self, ts_code: str, dates: List[str], closes: Any = None,
                     lookback: int = 20, records: int = 700, expected8: Any = None) -> Dict[str, Any]:
            mf_seen_exp.append(expected8)
            n = len(dates)
            return {
                "lookback": lookback, "主力资金": [1.0] * n, "主买": [1.0] * n,
                "占成交": [0.1] * n, "占流通": [0.2] * n, "q": [1.0] * n, "source": "cache",
            }

    fq = _FullQ()
    ctx = SimpleNamespace(
        quotes=fq,
        trade_clock=SimpleNamespace(postclose=lambda: True, expected_data_date8=lambda: fri),
        cache_read=lambda name: disk[name],
        cache_write=lambda name, doc: disk.__setitem__(name, doc),
        db_read=lambda name: (_ for _ in ()).throw(FileNotFoundError(name)),
        lib=lambda name: _MfCap() if name == "l2_mf" else (_ for _ in ()).throw(FileNotFoundError(name)),
    )

    # 1) intraday_multi_plugin & root 盘后落盘命中 + refresh=True 穿透
    I.build_intraday_multi_plugin(ctx, "000001.SH", days=2)
    assert fq.md_calls == 1
    I.build_intraday_multi_plugin(ctx, "000001.SH", days=2)
    assert fq.md_calls == 1

    I.build_intraday_multi_root(ctx, "600519.SH", days=2)
    assert fq.md_calls == 2
    I.build_intraday_multi_root(ctx, "600519.SH", days=2)
    assert fq.md_calls == 2
    I.build_intraday_multi_root(ctx, "600519.SH", days=2, refresh=True)
    assert fq.md_calls == 3

    # 2) build_bars 盘后落盘命中（清内存仍命中磁盘）
    D.build_bars(ctx, "000001.SH", 180, "qfq")
    d_after_first = fq.d_calls
    D._BARS_MEMO.clear()
    D.build_bars(ctx, "000001.SH", 180, "qfq")
    assert fq.d_calls == d_after_first

    # 3) build_quote5 盘后落盘命中（清内存仍命中磁盘）
    Q5.build_quote5(ctx, "600519.SH", include_ok=False)
    assert fq.q5_calls == 1
    Q5._Q5_MEMO.clear()
    Q5.build_quote5(ctx, "600519.SH", include_ok=False)
    assert fq.q5_calls == 1

    # 4) build_kline 先 include_mf=0 后 include_mf=1 复用基础缓存（bar_calls 不增），并透传 expected8
    r_fast = rr.build_kline(ctx, "600519.SH", period="d", limit=120, include_mf=False)
    assert r_fast["mf"] is None and fq.bar_calls == 1
    r_full = rr.build_kline(ctx, "600519.SH", period="d", limit=120, include_mf=True)
    assert r_full["mf"] is not None and r_full["mf"]["source"] == "cache"
    assert fq.bar_calls == 1, "include_mf=1 应复用 include_mf=0 的基础 K 线缓存"
    assert mf_seen_exp == [fri], "盘后 build_mf 应透传 expected8"
