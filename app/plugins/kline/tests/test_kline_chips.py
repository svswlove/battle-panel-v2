# -*- coding: utf-8 -*-
"""kline 筹码后端单元测试：历史按日股本对齐、宽基撞码防护、chips_meta（自由流通+前复权VWAP）、09:25 逐笔映射。"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.kline import root_routes as backend  # noqa: E402
from app.plugins.kline.tests.test_kline_compat import (  # noqa: E402
    OLD_KLINE_BAR,
    OLD_KLINE_TOP,
)


class _Bar:
    def __init__(self, ts: str, o: float, h: float, l: float, c: float,
                 lots: float = 100.0, amount: float = 1e6):
        self.time = datetime.strptime(ts, "%Y%m%d%H%M")
        self.open, self.high, self.low, self.close = o, h, l, c
        self.volume_lots = lots
        self.amount = amount


class _Tick:
    def __init__(self, hhmm: str, price: float, vol: int, kind: str = "trade"):
        self.time_label = hhmm
        self.price = price
        self.volume = vol
        self.side = "B"
        self.order_count = 1
        self.event_kind = kind


class _FakeQuotes:
    def __init__(self, daily: Optional[List[_Bar]] = None,
                 free_float_map: Optional[Dict[str, float]] = None,
                 ticks: Optional[List[_Tick]] = None):
        self._daily = daily or []
        self._ff = free_float_map or {}
        self._ticks = ticks or []

    def normalize(self, code: str) -> Optional[str]:
        s = str(code or "").strip().upper()
        if "." in s:
            body, sfx = s.split(".", 1)
            if len(body) == 6 and body.isdigit() and sfx in ("SH", "SZ", "BJ"):
                return sfx.lower() + body
        return None

    def call(self, fn: str, *args: Any, **kwargs: Any) -> Any:
        if fn == "bars.get":
            return SimpleNamespace(bars=list(self._daily))
        return None

    def free_float(self, glb: str) -> Optional[float]:
        return self._ff.get(glb)

    def today_ticks(self, glb: str) -> List[_Tick]:
        return list(self._ticks)

    def depth(self, glb: str) -> Any:
        return SimpleNamespace(last_close_price=10.0)

    def stock_aux(self, glb: str) -> Dict[str, Any]:
        return {"limit_up": 11.0, "limit_down": 9.0}


def _build_ctx(
    tmp_path: Path,
    quotes: _FakeQuotes,
    *,
    state_rows: List[tuple] = (),
    float_events: List[tuple] = (),
    corp_actions: List[tuple] = (),
    factor_rows: List[tuple] = (),
    broad_indices: List[str] = (),
) -> Any:
    amv_db = tmp_path / "amv_board.db"
    c = sqlite3.connect(str(amv_db))
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL)")
    c.execute("CREATE TABLE stock_state(date TEXT, stock TEXT, sh REAL)")
    c.executemany("INSERT INTO stock_state VALUES(?,?,?)", state_rows)
    c.commit(); c.close()

    tp_db = tmp_path / "track_pool.db"
    c = sqlite3.connect(str(tp_db))
    c.execute(
        "CREATE TABLE float_shares_events("
        "ts_code TEXT, eff_date TEXT, category INTEGER, category_name TEXT, "
        "prev_float REAL, prev_total REAL, float_shares REAL, total_shares REAL)"
    )
    c.execute("CREATE TABLE corp_action(ts_code TEXT, event_date INTEGER, m REAL, c REAL, source TEXT, updated_at TEXT)")
    c.execute("CREATE TABLE factor(ts_code TEXT, trade_date TEXT, qfq_scale REAL, qfq_offset REAL)")
    c.executemany("INSERT INTO float_shares_events VALUES(?,?,?,?,?,?,?,?)", float_events)
    c.executemany("INSERT INTO corp_action VALUES(?,?,?,?,?,?)", corp_actions)
    c.executemany("INSERT INTO factor VALUES(?,?,?,?)", factor_rows)
    c.commit(); c.close()

    ths_db = tmp_path / "ths_board.db"
    c = sqlite3.connect(str(ths_db))
    c.execute("CREATE TABLE broad_index(code TEXT)")
    c.execute("CREATE TABLE board(code TEXT, name TEXT, sw_level INTEGER)")
    c.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT)")
    c.execute("CREATE TABLE concept(code TEXT, name TEXT)")
    c.execute("CREATE TABLE concept_member(concept_code TEXT, stock TEXT)")
    c.executemany("INSERT INTO broad_index VALUES(?)", [(x,) for x in broad_indices])
    c.commit(); c.close()

    dbs = {"amv_board.db": amv_db, "track_pool.db": tp_db, "ths_board.db": ths_db}

    class Ctx:
        def __init__(self) -> None:
            self.quotes = quotes

        def db_read(self, name: str) -> sqlite3.Connection:
            p = dbs[name]
            con = sqlite3.connect("file:%s?mode=ro" % str(p).replace("\\", "/"), uri=True)
            con.row_factory = sqlite3.Row
            return con

    return Ctx()


def _client(ctx: Any) -> TestClient:
    app = FastAPI()
    app.include_router(backend.register_root(ctx), prefix="/api")
    return TestClient(app)


def test_historical_float_shares_aligned_across_unlock_and_split(tmp_path: Path) -> None:
    """解禁翻 3 倍 + 停牌 0 量日：每日 turnover 按当日历史流通股本精确计算，0 量日输出 0.0。"""
    bars = [
        _Bar("202609080000", 20.0, 21.0, 19.5, 20.5, lots=10000.0, amount=20500000.0),  # 100万股 / 2000万 = 5.0%
        _Bar("202609090000", 20.5, 20.5, 20.5, 20.5, lots=0.0, amount=0.0),              # 停牌 0 成交 = 0.0%
        _Bar("202609100000", 20.5, 22.0, 20.0, 21.5, lots=30000.0, amount=64500000.0),  # 解禁日：300万股 / 6000万 = 5.0%
        _Bar("202611100000", 15.0, 16.0, 14.5, 15.5, lots=42000.0, amount=65100000.0),  # 10转4后：420万股 / 8400万 = 5.0%
    ]
    ctx = _build_ctx(
        tmp_path,
        _FakeQuotes(daily=bars, free_float_map={"sz301575": 42000000.0}),
        state_rows=[("2026-10-29", "301575", 60000000.0), ("2026-11-10", "301575", 84000000.0)],
        float_events=[
            ("301575.SZ", "20260618", 5, "转配股上市", 10000000.0, 10000000.0, 20000000.0, 20000000.0),
            ("301575.SZ", "20260910", 5, "股本变化", 20000000.0, 20000000.0, 60000000.0, 60000000.0),
        ],
    )
    c = _client(ctx)

    # 默认不传 include_chips_meta：严格维持 OLD_KLINE_TOP / OLD_KLINE_BAR 契约
    body0 = c.get("/api/kline/301575.SZ?period=d&limit=120&include_mf=0").json()
    assert set(body0) == OLD_KLINE_TOP
    assert set(body0["bars"][0]) == OLD_KLINE_BAR
    assert [b["turnover"] for b in body0["bars"]] == [5.0, 0.0, 5.0, 5.0]


def test_broad_index_does_not_steal_stock_float_shares(tmp_path: Path) -> None:
    """宽基指数 000688.SH（科创50）不得撞码拿 000688.SZ 的股本算假换手。"""
    bars = [_Bar("202612100000", 1000.0, 1020.0, 990.0, 1010.0, lots=50000.0, amount=5e9)]
    ctx = _build_ctx(
        tmp_path,
        _FakeQuotes(daily=bars),
        state_rows=[("2026-12-10", "000688", 100000000.0)],
        broad_indices=["000688.SH"],
    )
    body = _client(ctx).get("/api/kline/000688.SH?period=d&limit=120&include_mf=0&include_chips_meta=1").json()
    assert body["bars"][0]["turnover"] is None
    assert body["chips_meta"]["float_shares"] is None
    assert body["chips_meta"]["free_float_ratio"] is None


def test_include_chips_meta_free_float_and_qfq_vwap(tmp_path: Path) -> None:
    """include_chips_meta=1 返回自由流通倍率与前复权对齐的 vwap_pos，并拦截异常 VWAP。"""
    # Day1: scale=0.5, offset=0 -> raw vwap = 2000/100 = 20.0 -> qfq vwap = 10.0，位于 [9.0, 11.0] 中点 0.5
    # Day2: scale=1.0, offset=0 -> raw vwap = 1080/100 = 10.8，位于 [10.0, 11.0] 的 0.8
    # Day3: 异常 amount 令 vwap 落到区间外 -> 置 None（不污染）
    bars = [
        _Bar("202612080000", 9.5, 11.0, 9.0, 10.5, lots=1.0, amount=2000.0),
        _Bar("202612090000", 10.2, 11.0, 10.0, 10.9, lots=1.0, amount=1080.0),
        _Bar("202612100000", 10.5, 11.0, 10.0, 10.6, lots=1.0, amount=5000.0),
    ]
    ctx = _build_ctx(
        tmp_path,
        _FakeQuotes(daily=bars, free_float_map={"sh600519": 500000000.0}),
        state_rows=[("2026-12-10", "600519", 1250000000.0)],
        factor_rows=[
            ("600519.SH", "20261208", 0.5, 0.0),
            ("600519.SH", "20261209", 1.0, 0.0),
            ("600519.SH", "20261210", 1.0, 0.0),
        ],
    )
    body = _client(ctx).get("/api/kline/600519.SH?period=d&limit=120&include_mf=0&include_chips_meta=1").json()
    cm = body["chips_meta"]
    assert cm["float_shares"] == 1250000000.0
    assert cm["free_float"] == 500000000.0
    assert cm["free_float_ratio"] == 2.5
    assert cm["vwap_pos"] == [0.5, 0.8, None]


def test_volume_ticks_maps_0925_trade_to_slot0_and_keeps_auction_excluded(tmp_path: Path) -> None:
    """volume_ticks：真实成交的 09:25 集合竞价归入 slot 0；event_kind=auction 仍剔除。"""
    ticks = [
        _Tick("09:25", 10.0, 500, kind="auction"),   # 竞价快照：必须剔除
        _Tick("09:25", 10.1, 300, kind="trade"),     # 09:25 撮合成交：归入 slot 0
        _Tick("09:30", 10.1, 100, kind="trade"),     # 与 09:25 同价合并为 400
        _Tick("09:31", 10.2, 50, kind="trade"),
    ]
    ctx = _build_ctx(tmp_path, _FakeQuotes(ticks=ticks))
    body = _client(ctx).get("/api/volume_ticks/600519.SH").json()
    assert body["rows"] == [[0, 10100, 400], [1, 10200, 50]]
