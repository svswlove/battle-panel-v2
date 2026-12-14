# -*- coding: utf-8 -*-
"""日线「本地库优先 + eltdx 补最后一根」（2026-12-06 主人拍板）的守门测试。

守四件事：
  1. 前复权还原：价格 = 原始价 × qfq_scale + qfq_offset，成交量单位 = 股；
  2. 本地已到「应到日期」→ **完全不出网**（eltdx 调用次数 = 0），source = "local"；
  3. 本地落后（盘中/盘后未入库）→ 只向 eltdx 要最后几根补齐，source = "local+eltdx"；
  4. 回退开关 PANEL_KLINE_LOCAL=0 → 回到原路径（本地不参与）。

口径与 eltdx 的比对不在这里做（属一次性实测，见修改日志）：测试只守「怎么用本地库」。
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from app.plugins.kline import root_routes as rr  # noqa: E402


class _Bar:
    def __init__(self, day: str, close: float):
        self.time = datetime.strptime(day + "1500", "%Y%m%d%H%M")
        self.open = self.high = self.low = self.close = close
        self.volume_lots = 100.0
        self.amount = 1e6


class _Page:
    def __init__(self, bars):
        self.bars = list(bars)


class _Quotes:
    def __init__(self, daily=None):
        self.daily = daily or []
        self.calls = []

    def normalize(self, code):
        return str(code)

    def call(self, fn_name, *args, **kwargs):
        self.calls.append((fn_name, kwargs.get("period")))
        if fn_name == "bars.get":
            return _Page(self.daily)
        return None


class _Clock:
    def __init__(self, day8):
        self.day8 = day8

    def expected_data_date8(self):
        return self.day8


class _Ctx:
    def __init__(self, db_path, expected, quotes):
        self._db = db_path
        self.trade_clock = _Clock(expected)
        self.quotes = quotes

    def db_read(self, name):
        if name != rr.LOCAL_DAILY_DB:
            raise FileNotFoundError(name)
        con = sqlite3.connect("file:%s?mode=ro" % str(self._db).replace("\\", "/"), uri=True)
        con.row_factory = sqlite3.Row
        return con

    def lib(self, name):
        raise FileNotFoundError(name)


def _mk_db(tmp_path: Path, rows, factor=None):
    p = tmp_path / "track_pool.db"
    con = sqlite3.connect(str(p))
    con.execute("CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL,"
                " low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))")
    con.execute("CREATE TABLE factor (ts_code TEXT, trade_date TEXT, qfq_scale REAL,"
                " qfq_offset REAL, PRIMARY KEY (ts_code, trade_date))")
    con.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", rows)
    for r in factor or []:
        con.execute("INSERT INTO factor VALUES (?,?,?,?)", r)
    con.commit()
    con.close()
    return p


def _rows(code="000001.SZ", days=("20261201", "20261202", "20261203")):
    out = []
    for i, d in enumerate(days):
        base = 10.0 + i
        out.append((code, d, base, base + 0.2, base - 0.3, base + 0.1, 1000.0 * (i + 1), 1e6 * (i + 1)))
    return out


@pytest.fixture()
def local_on(monkeypatch):
    """默认关（等因子对齐）；这几条用例显式打开，专测本地路径本身。"""
    monkeypatch.setattr(rr, "LOCAL_DAILY_ON", True)
    return True


def test_local_daily_applies_qfq_factor(tmp_path, local_on):
    db = _mk_db(tmp_path, _rows(), factor=[("000001.SZ", "20261201", 2.0, 1.0),
                                          ("000001.SZ", "20261202", 2.0, 1.0)])
    ctx = _Ctx(db, "20261203", _Quotes())
    bars = rr._local_daily_bars(ctx, "000001.SZ", 10)
    assert bars is not None and len(bars) == 3
    assert [b["t"] for b in bars] == ["20261201", "20261202", "20261203"]
    # 有因子的两天按 2x+1 还原；缺因子的第三天按 1/0（不复权）
    assert bars[0]["o"] == pytest.approx(10.0 * 2 + 1)
    assert bars[1]["c"] == pytest.approx(11.1 * 2 + 1)
    assert bars[2]["c"] == pytest.approx(12.1)
    assert bars[2]["v"] == pytest.approx(3000.0), "成交量单位必须是股"


def test_local_current_skips_eltdx(tmp_path, local_on):
    db = _mk_db(tmp_path, _rows())
    q = _Quotes()
    ctx = _Ctx(db, "20261203", q)          # 应到日期 = 本地最后一根
    got = rr._local_daily_with_topup(ctx, "000001.SZ", "000001", "day", 240, "qfq")
    assert got is not None
    bars, source = got
    assert source == "local"
    assert len(bars) == 3
    assert q.calls == [], "本地已到应到日期就不该再打 eltdx"


def test_local_lagging_tops_up_from_eltdx(tmp_path, local_on):
    db = _mk_db(tmp_path, _rows())
    q = _Quotes(daily=[_Bar("20261203", 12.1), _Bar("20261204", 13.0)])
    ctx = _Ctx(db, "20261204", q)          # 本地只到 12-03
    got = rr._local_daily_with_topup(ctx, "000001.SZ", "000001", "day", 240, "qfq")
    assert got is not None
    bars, source = got
    assert source == "local+eltdx"
    assert [b["t"] for b in bars] == ["20261201", "20261202", "20261203", "20261204"]
    assert bars[-1]["c"] == pytest.approx(13.0)
    assert len(q.calls) == 1, "补齐只允许打一次 eltdx"
    # 同日期一律以本地为准（不拿 eltdx 的 12-03 覆盖）
    assert bars[2]["c"] == pytest.approx(12.1)


def test_local_disabled_by_default(tmp_path):
    """未设 PANEL_KLINE_LOCAL=1 时（默认），本地库不参与取数。"""
    db = _mk_db(tmp_path, _rows())
    ctx = _Ctx(db, "20261203", _Quotes())
    assert rr._local_daily_bars(ctx, "000001.SZ", 10) is None


def test_local_disabled_by_switch(tmp_path, monkeypatch):
    db = _mk_db(tmp_path, _rows())
    monkeypatch.setattr(rr, "LOCAL_DAILY_ON", False)
    ctx = _Ctx(db, "20261203", _Quotes())
    assert rr._local_daily_bars(ctx, "000001.SZ", 10) is None
    assert rr._local_daily_with_topup(ctx, "000001.SZ", "000001", "day", 240, "qfq") is None


def test_local_missing_db_falls_back(tmp_path):
    ctx = _Ctx(tmp_path / "nope.db", "20261203", _Quotes())
    assert rr._local_daily_bars(ctx, "000001.SZ", 10) is None


def test_fund_never_uses_local(tmp_path, local_on):
    """ETF/场内基金不走本地：vipdoc 不下载基金日线（实测 sh510300.day 只有 4 根）。"""
    rows = [(c, d, 3.0, 3.1, 2.9, 3.05, 1000.0, 1e6)
            for c in ("510300.SH", "159915.SZ")
            for d in ("20261201", "20261202", "20261203")]
    db = _mk_db(tmp_path, rows)
    ctx = _Ctx(db, "20261203", _Quotes())
    assert rr._local_daily_bars(ctx, "510300.SH", 10) is None
    assert rr._local_daily_bars(ctx, "159915.SZ", 10) is None
    assert rr._local_eligible("600519.SH") and rr._local_eligible("000001.SZ")
    assert not rr._local_eligible("000001.SH") and not rr._local_eligible("510300.SH")


def test_big_lag_falls_back_to_full_eltdx(tmp_path, local_on):
    """本地落后超过 3 根 → 整段走 eltdx（拼出来的序列会断档，比慢更糟）。"""
    db = _mk_db(tmp_path, _rows(days=("20261118", "20261119", "20261120")))
    q = _Quotes(daily=[_Bar("20261124", 10.0), _Bar("20261125", 10.2),
                       _Bar("20261126", 10.3), _Bar("20261201", 10.6),
                       _Bar("20261202", 10.8), _Bar("20261203", 11.0)])
    ctx = _Ctx(db, "20261203", q)          # 本地停在 11-20，落后 6 根
    assert rr._local_daily_with_topup(ctx, "000001.SZ", "000001", "day", 240, "qfq") is None


def test_small_lag_still_merges(tmp_path, local_on):
    """落后 3 根以内（正常盘中/盘后未入库）→ 继续用本地 + 补齐。"""
    db = _mk_db(tmp_path, _rows(days=("20261124", "20261125", "20261126")))
    q = _Quotes(daily=[_Bar("20261124", 10.0), _Bar("20261125", 10.2),
                       _Bar("20261126", 10.3), _Bar("20261201", 10.6),
                       _Bar("20261202", 10.8), _Bar("20261203", 11.0)])
    ctx = _Ctx(db, "20261203", q)
    got = rr._local_daily_with_topup(ctx, "000001.SZ", "000001", "day", 240, "qfq")
    assert got is not None and got[1] == "local+eltdx"
    assert got[0][-1]["t"] == "20261203"


def test_local_intraday_overlays_today_live_bar_via_should_overlay_live(tmp_path, local_on):
    """盘中（09:25–14:59）expected_data_date8 仍为昨交易日，须靠 should_overlay_live 触发补齐当日实时日K；周末不出网。"""
    db = _mk_db(tmp_path, _rows(days=("20261209", "20261210", "20261211")))

    class _IntradayClock:
        def expected_data_date8(self):
            return "20261211"

        def should_overlay_live(self, last8):
            return (str(last8) < "20261214", "intraday")

    q_live = _Quotes(daily=[_Bar("20261211", 12.1), _Bar("20261214", 12.02)])
    ctx_live = _Ctx(db, "20261211", q_live)
    ctx_live.trade_clock = _IntradayClock()
    got = rr._local_daily_with_topup(ctx_live, "000001.SZ", "000001", "day", 240, "qfq")
    assert got is not None and got[1] == "local+eltdx"
    assert got[0][-1]["t"] == "20261214" and got[0][-1]["c"] == pytest.approx(12.02)
    assert len(q_live.calls) == 1

    class _WeekendClock:
        def expected_data_date8(self):
            return "20261211"

        def should_overlay_live(self, last8):
            return (False, "non_trading")

    q_wknd = _Quotes(daily=[_Bar("20261211", 12.1)])
    ctx_wknd = _Ctx(db, "20261211", q_wknd)
    ctx_wknd.trade_clock = _WeekendClock()
    got2 = rr._local_daily_with_topup(ctx_wknd, "000001.SZ", "000001", "day", 240, "qfq")
    assert got2 is not None and got2[1] == "local"
    assert got2[0][-1]["t"] == "20261211"
    assert q_wknd.calls == []
