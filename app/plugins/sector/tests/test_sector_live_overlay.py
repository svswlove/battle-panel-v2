# -*- coding: utf-8 -*-
"""sector 实时/盘后过渡期真实涨跌叠加与 /track 盘后冻结缓存单元测试。"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND_PY = PLUGIN_DIR / "backend.py"
ROOT = PLUGIN_DIR.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="module")
def backend():
    spec = importlib.util.spec_from_file_location("sector_backend_live_overlay_test", BACKEND_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def _reset_caches(backend):
    backend._FLOW_CACHE.clear()
    backend._RECENT_CACHE.clear()
    backend._BULL_MEM.clear()
    backend._STRUCT_CACHE.clear()
    backend._SCORES_CACHE.clear()
    backend._SEC_RANK_CACHE.clear()
    backend._IDX_CACHE.clear()
    backend._STAMP.update(t=0.0, v="")
    backend._live_pct.clear_caches()
    yield
    backend._FLOW_CACHE.clear()
    backend._IDX_CACHE.clear()
    backend._live_pct.clear_caches()


class _FakeClock:
    def __init__(self, *, today8: str = "20261006", phase: str = "intraday", postclose: bool = False):
        self.today8 = today8
        self.phase = phase
        self.postclose_flag = postclose

    def postclose(self) -> bool:
        return self.postclose_flag

    def market_phase(self, now=None) -> str:
        return self.phase

    def expected_data_date8(self) -> str:
        return self.today8

    def status(self, now=None) -> Dict[str, Any]:
        return {"today": self.today8, "market_phase": self.phase, "postclose": self.postclose_flag}

    def should_overlay_live(self, solidified_date: Any, now=None):
        if self.phase in ("non_trading", "pre_open"):
            return False, self.phase
        sol8 = str(solidified_date or "").replace("-", "")[:8]
        if sol8 and sol8 >= self.today8:
            return False, "post_close_solidified"
        if self.phase == "intraday":
            return True, "intraday"
        return True, "post_close_transition"


class _Bar:
    def __init__(self, day: dt.date, hhmm: str, close: float, open_: Optional[float] = None):
        hh, mm = int(hhmm[:2]), int(hhmm[3:5])
        self.time = dt.datetime(day.year, day.month, day.day, hh, mm)
        self.close = close
        self.open = close if open_ is None else open_


class _FakeQuotes:
    def __init__(self, snap: Dict[str, Any], indices: Dict[str, Dict[str, Any]],
                 minutes: Optional[Dict[str, List[_Bar]]] = None,
                 dailies: Optional[Dict[str, List[_Bar]]] = None):
        self.snap = snap
        self.indices = indices
        self.minutes = minutes or {}
        self.dailies = dailies or {}
        self.daily_calls: List[str] = []
        self.minute_calls: List[str] = []

    def normalize(self, code: str) -> str:
        body, _, sfx = str(code).partition(".")
        return ("sh" if sfx.upper() == "SH" else "sz") + body

    def live_snapshot(self, codes=None, *, include_etf=False, allow_fetch=True, wait_s=0.0, **kw):
        return self.snap

    def live_indices(self, *, allow_fetch=True, wait_s=0.0, **kw):
        return self.indices

    def daily_bars(self, glb: str, count: int = 500, adjust=None):
        self.daily_calls.append(glb)
        return list(self.dailies.get(glb, ()))

    def minute_bars(self, glb: str, count: int = 241):
        self.minute_calls.append(glb)
        return list(self.minutes.get(glb, ()))


class _FakeCtx:
    def __init__(self, dbs: Dict[str, Path], *, panels: Optional[Dict[str, Any]] = None,
                 quotes: Any = None, clock: Optional[_FakeClock] = None):
        self.dbs = dbs
        self.panels = panels or {}
        self.jsons = {"stock_names": {"names": {"300308": "中际旭创", "300502": "新易盛", "600519": "贵州茅台"}}}
        self._quotes = quotes
        self.clock = clock or _FakeClock()
        self.cache_docs: Dict[str, Any] = {}
        self.cache_reads: List[str] = []
        self.cache_writes: List[str] = []
        self._libs: Dict[str, Any] = {}

    @property
    def trade_clock(self):
        return self.clock

    @property
    def quotes(self):
        return self._quotes

    def db_read(self, name: str):
        p = self.dbs.get(name)
        if p is None or not Path(p).exists():
            raise FileNotFoundError(name)
        conn = sqlite3.connect(f"file:{str(p).replace(chr(92), '/')}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def panel_json(self, name: str):
        if name not in self.panels:
            raise FileNotFoundError(name)
        return self.panels[name]

    def json_read(self, name: str):
        if name not in self.jsons:
            raise FileNotFoundError(name)
        return self.jsons[name]

    def cache_read(self, name: str):
        self.cache_reads.append(name)
        if name not in self.cache_docs:
            raise FileNotFoundError(name)
        return json.loads(json.dumps(self.cache_docs[name]))

    def cache_write(self, name: str, payload: Dict[str, Any]):
        self.cache_writes.append(name)
        self.cache_docs[name] = json.loads(json.dumps(payload))
        return Path(name + ".json")

    def lib(self, name: str):
        if name in self._libs:
            return self._libs[name]
        from app.core import paths as core_paths
        path = core_paths.lib_path(name)
        spec = importlib.util.spec_from_file_location(f"_live_test_lib_{name}", path)
        mod = importlib.util.module_from_spec(spec)
        parent = str(path.parent)
        inserted = parent not in sys.path
        if inserted:
            sys.path.append(parent)
        try:
            spec.loader.exec_module(mod)
        finally:
            if inserted and parent in sys.path:
                sys.path.remove(parent)
        self._libs[name] = mod
        return mod


def _make_dbs(tmp_path: Path) -> Dict[str, Path]:
    dates = ["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04", "2026-10-05"]
    amv = tmp_path / "amv_board.db"
    c = sqlite3.connect(str(amv))
    c.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    c.executemany("INSERT INTO daily_total VALUES(?,?)", [(d, 1e11 + i * 1e9) for i, d in enumerate(dates)])
    c.execute(
        "CREATE TABLE sector_meta(level TEXT, code TEXT, name TEXT, l1 TEXT, "
        "exclude INTEGER DEFAULT 0, is_unmap INTEGER DEFAULT 0, level_num INTEGER, ord INTEGER, PRIMARY KEY(level,code))"
    )
    c.executemany("INSERT INTO sector_meta VALUES(?,?,?,?,?,?,?,?)", [
        ("L2", "881101.TI", "种植业与林业", "农林牧渔", 0, 0, 2, 0),
        ("L3", "884001.TI", "种子生产", "农林牧渔", 0, 0, 3, 0),
        ("CONCEPT", "885311.TI", "智能电网", "题材", 0, 0, None, 0),
        ("CONCEPT", "999001.TI", "自建光模块", "自建", 0, 0, None, 1),
        ("INDEX", "000001.SH", "上证综指", None, 0, 0, None, 0),
        ("INDEX", "ALL", "沪深全A", None, 0, 0, None, 1),
    ])
    c.execute(
        "CREATE TABLE sector_daily(date TEXT, level TEXT, code TEXT, name TEXT, "
        "amv REAL, share REAL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL, PRIMARY KEY(date,level,code))"
    )
    srows = []
    for i, d in enumerate(dates):
        srows.append((d, "L2", "881101.TI", "种植业与林业", (1.0 + i * 0.1) * 1e10, 0.005 + i * 0.0001, 1, 0, 0, 0))
        srows.append((d, "L3", "884001.TI", "种子生产", (0.4 + i * 0.02) * 1e10, 0.002, 1, 0, 0, 0))
        srows.append((d, "CONCEPT", "885311.TI", "智能电网", (1.5 + i * 0.05) * 1e10, 0.007, 1, 0, 0, 0))
        srows.append((d, "CONCEPT", "999001.TI", "自建光模块", (0.8 + i * 0.05) * 1e10, 0.004, 2, 0, 0, 0))
        srows.append((d, "INDEX", "000001.SH", "上证综指", 3.0e10, 0.01, 1, 0, 0, 0))
        srows.append((d, "INDEX", "ALL", "沪深全A", (10.0 + i * 0.1) * 1e10, 1.0, 2, 0, 0, 0))
    c.executemany("INSERT INTO sector_daily VALUES(?,?,?,?,?,?,?,?,?,?)", srows)
    c.execute(
        "CREATE TABLE board_flow(date TEXT, board_code TEXT, flow_calc REAL, flow_main REAL, close REAL, "
        "PRIMARY KEY(date,board_code))"
    )
    frows = []
    for i, d in enumerate(dates):
        frows.append((d, "881101.TI", 2e8, 5000.0, 100.0 + i))
        frows.append((d, "884001.TI", 1e8, 2000.0, 50.0 + i))
        frows.append((d, "885311.TI", 1e8, 1000.0, 80.0 + i))
        frows.append((d, "000001.SH", 0.0, 0.0, 3000.0 + i * 10))
        frows.append((d, "ALL", 0.0, 0.0, 1200.0 + i * 5))
    c.executemany("INSERT INTO board_flow VALUES(?,?,?,?,?)", frows)
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL, PRIMARY KEY(date,stock))")
    c.executemany("INSERT INTO stock_amv VALUES(?,?,?)", [
        ("2026-10-04", "300308", 9e8), ("2026-10-05", "300308", 1.0e9),
        ("2026-10-04", "300502", 4e8), ("2026-10-05", "300502", 0.5e9),
        ("2026-10-04", "600519", 2e9), ("2026-10-05", "600519", 2.1e9),
    ])
    c.execute("CREATE TABLE stock_flow(date TEXT, stock_code TEXT, main_flow REAL, PRIMARY KEY(date,stock_code))")
    c.executemany("INSERT INTO stock_flow VALUES(?,?,?)", [("2026-10-05", "300308", 10.0), ("2026-10-05", "300502", -5.0)])
    c.execute("CREATE TABLE stock_state(date TEXT, stock TEXT, alive REAL, sh REAL, PRIMARY KEY(date,stock))")
    c.executemany("INSERT INTO stock_state VALUES(?,?,?,?)", [
        ("2026-10-04", "300308", 1e7, 1.2e7), ("2026-10-05", "300308", 1e7, 1.2e7),
        ("2026-10-04", "300502", 5e6, 6e6), ("2026-10-05", "300502", 5e6, 6e6),
    ])
    c.commit()
    c.close()

    ths = tmp_path / "ths_board.db"
    c2 = sqlite3.connect(str(ths))
    c2.execute("CREATE TABLE board(code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, l1 TEXT, n_members INTEGER)")
    c2.executemany("INSERT INTO board VALUES(?,?,?,?,?)", [
        ("881101.TI", "种植业与林业", 2, "农林牧渔", 2),
        ("884001.TI", "种子生产", 3, "农林牧渔", 2),
    ])
    c2.execute("CREATE TABLE concept(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER)")
    c2.executemany("INSERT INTO concept VALUES(?,?,?)", [("885311.TI", "智能电网", 1), ("999001.TI", "自建光模块", 2)])
    c2.execute("CREATE TABLE broad_index(code TEXT PRIMARY KEY, name TEXT, n_members INTEGER)")
    c2.execute("INSERT INTO broad_index VALUES('000001.SH','上证综指',1)")
    c2.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT, PRIMARY KEY(board_code,stock))")
    c2.executemany("INSERT INTO board_member VALUES(?,?)", [
        ("881101.TI", "300308"), ("881101.TI", "300502"),
        ("884001.TI", "300308"), ("884001.TI", "300502"),
    ])
    c2.execute("CREATE TABLE concept_member(concept_code TEXT, stock TEXT, PRIMARY KEY(concept_code,stock))")
    c2.executemany("INSERT INTO concept_member VALUES(?,?)", [
        ("885311.TI", "600519"),
        ("999001.TI", "300308"), ("999001.TI", "300502"),
    ])
    c2.execute("CREATE TABLE broad_index_member(index_code TEXT, stock TEXT, PRIMARY KEY(index_code,stock))")
    c2.execute("INSERT INTO broad_index_member VALUES('000001.SH','600519')")
    c2.commit()
    c2.close()

    pool = tmp_path / "track_pool.db"
    c3 = sqlite3.connect(str(pool))
    c3.execute("CREATE TABLE pool(ts_code TEXT PRIMARY KEY, name TEXT)")
    c3.executemany("INSERT INTO pool VALUES(?,?)", [
        ("300308.SZ", "中际旭创"), ("300502.SZ", "新易盛"), ("600519.SH", "贵州茅台"),
    ])
    c3.execute("CREATE TABLE kline(ts_code TEXT, trade_date TEXT, close REAL, PRIMARY KEY(ts_code,trade_date))")
    c3.executemany("INSERT INTO kline VALUES(?,?,?)", [
        ("300308.SZ", "20261004", 100.0), ("300308.SZ", "20261005", 101.0),
        ("300502.SZ", "20261004", 50.0), ("300502.SZ", "20261005", 50.5),
        ("600519.SH", "20261004", 1500.0), ("600519.SH", "20261005", 1500.0),
    ])
    c3.commit()
    c3.close()

    sig = tmp_path / "buy_signal.db"
    c4 = sqlite3.connect(str(sig))
    c4.execute("CREATE TABLE stock_signal(stock TEXT PRIMARY KEY, daily_date TEXT, daily_sigs TEXT, weekly_date TEXT, weekly_sigs TEXT)")
    c4.commit()
    c4.close()
    return {"amv_board.db": amv, "ths_board.db": ths, "track_pool.db": pool, "buy_signal.db": sig}


def _live_fixture():
    snap = {
        "trade_date": "20261006",
        "asof": "2026-10-06 14:30:00",
        "phase": "intraday",
        "quotes": {
            "300308.SZ": {"code": "300308.SZ", "price": 106.0, "pct": 4.95, "asof": "2026-10-06 14:30:00"},
            "300502.SZ": {"code": "300502.SZ", "price": 51.0, "pct": 1.05, "asof": "2026-10-06 14:30:00"},
            "600519.SH": {"code": "600519.SH", "price": 1485.0, "pct": -1.0, "asof": "2026-10-06 14:30:00"},
        },
    }
    indices = {
        "880008.SH": {"code": "880008.SH", "price": 1350.0, "last": 1350.0, "pct": 1.85, "asof": "2026-10-06 14:30:00"},
        "000001.SH": {"code": "000001.SH", "price": 3080.0, "last": 3080.0, "pct": 0.92, "asof": "2026-10-06 14:30:00"},
    }
    track = {
        "dates": {
            "20261006": [
                {
                    "ts": "2026-10-06 14:30:00",
                    "all": 1.1,
                    "boards": {
                        "881101.TI": {"name": "种植业与林业", "amv_pct": 9.99, "chg_w": 2.40, "change_pct": 2.10},
                    },
                }
            ]
        }
    }
    return snap, indices, track


def _app_client(backend, ctx):
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/sector")
    return TestClient(app)


def test_board_flow_live_overlay_and_amv_pct_untouched(backend, tmp_path: Path) -> None:
    dbs = _make_dbs(tmp_path)
    snap, indices, track = _live_fixture()
    q = _FakeQuotes(snap, indices)
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    ctx = _FakeCtx(dbs, panels={"amv_live_sector_track": track}, quotes=q, clock=clock)
    client = _app_client(backend, ctx)

    body = client.get("/api/p/sector/board_flow?period=1").json()
    assert body["real_pct_live"] is True
    assert body["real_pct_date"] == "2026-10-06"
    assert body["live_phase"] == "intraday"
    # L2 优先走 amv_live_sector_track.chg_w（2.40），绝不拿 track 的 amv_pct(9.99) 覆写！
    assert body["real_pct"]["881101.TI"] == 2.40
    # L3 / 自建概念按成分股均值聚合：(4.95 + 1.05)/2 = 3.00
    assert body["real_pct"]["884001.TI"] == 3.00
    assert body["real_pct"]["999001.TI"] == 3.00
    assert body["real_pct"]["885311.TI"] == -1.00
    # ALL 走 880008.SH，INDEX 走 live_indices
    assert body["real_pct"]["ALL"] == 1.85
    assert body["real_pct"]["000001.SH"] == 0.92
    # 铁律：amv_pct 严禁被实时涨幅覆写（881101.TI EOD: 1.4/1.3 - 1 = 7.69）
    assert body["amv_pct"]["881101.TI"] == 7.69
    assert body["diverge"]["881101.TI"] == round(7.69 - 2.40, 2)
    # 盘中零落盘 I/O
    assert ctx.cache_reads == [] and ctx.cache_writes == []

    # 更新实时行情后再次请求（命中 _FLOW_CACHE 底表，但叠加层必须即时反映最新值！）
    q.indices["880008.SH"]["pct"] = 2.55
    body2 = client.get("/api/p/sector/board_flow?period=1").json()
    assert body2["real_pct"]["ALL"] == 2.55

    # 历史日期查询（date=2026-10-04 < latest=2026-10-05）不叠加当日实时
    hist = client.get("/api/p/sector/board_flow?period=1&date=2026-10-04").json()
    assert "real_pct_live" not in hist
    assert hist["real_pct"]["881101.TI"] == round((103.0 / 102.0 - 1) * 100, 2)

    # 盘后滞后过渡期（postclose=True 但 DB 仍是 T-1）：保持实时叠加且不把半成品写盘
    clock.phase = "post_close"
    clock.postclose_flag = True
    trans = client.get("/api/p/sector/board_flow?period=1&level=L2").json()
    assert trans["real_pct_live"] is True
    assert trans["live_phase"] == "post_close_transition"
    assert trans["real_pct"]["881101.TI"] == 2.40
    assert ctx.cache_writes == []

    # 固化切换（amv_board.db 落盘今日 2026-10-06，库戳变化）：自动切回收盘 EOD 并正常落盘
    conn_w = sqlite3.connect(str(dbs["amv_board.db"]))
    conn_w.execute("INSERT INTO daily_total VALUES('2026-10-06', 1.06e11)")
    conn_w.execute(
        "INSERT INTO sector_daily VALUES('2026-10-06','L2','881101.TI','种植业与林业',1.47e10,0.0055,1,0,0,0)"
    )
    conn_w.execute("INSERT INTO board_flow VALUES('2026-10-06','881101.TI',3e8,6000.0,106.08)")
    conn_w.commit()
    conn_w.close()
    backend._STAMP.update(t=0.0, v="")
    solid = client.get("/api/p/sector/board_flow?period=1&level=L2").json()
    assert solid["date"] == "2026-10-06"
    assert "real_pct_live" not in solid
    assert solid["real_pct"]["881101.TI"] == round((106.08 / 104.0 - 1) * 100, 2)
    assert ctx.cache_writes == ["board_flow"]


def test_rank_series_card_live_overlay_and_strict_keys(backend, tmp_path: Path) -> None:
    dbs = _make_dbs(tmp_path)
    snap, indices, track = _live_fixture()
    q = _FakeQuotes(snap, indices)
    clock = _FakeClock(today8="20261006", phase="post_close", postclose=False)
    ctx = _FakeCtx(dbs, panels={"amv_live_sector_track": track}, quotes=q, clock=clock)
    client = _app_client(backend, ctx)

    # /rank：严格 9 键 + diverge 公式不变 + amv_pct 未动
    rk = client.get("/api/p/sector/rank?level=L2&period=1").json()
    assert rk["real_pct_live"] is True
    row = next(r for r in rk["rows"] if r["code"] == "881101.TI")
    assert set(row) == {"code", "name", "l1", "amv", "weight", "rank", "amv_pct", "real_pct", "diverge"}
    assert row["amv_pct"] == 7.69
    assert row["real_pct"] == 2.40
    assert row["diverge"] == round(row["amv_pct"] - row["real_pct"], 2)

    # /series ALL：走 live_indices 880008.SH，0 次 daily_bars RPC
    sr = client.get("/api/p/sector/series?code=ALL&days=5&period=1").json()
    assert sr["real_pct"] == 1.85
    assert sr["real_pct_live"] is True
    assert sr["live_phase"] == "post_close_transition"
    assert q.daily_calls == []

    # /card：win=1 叠加实时，严格 7 键，仅覆写 real_pct，不改 amv_pct
    card = client.get("/api/p/sector/card?codes=881101.TI&level=L2&days=5&win=1").json()
    item = card["881101.TI"]
    assert set(item) == {"close", "amv", "main_net", "w_delta", "amv_pct", "real_pct", "win"}
    assert item["real_pct"] == 2.40
    assert item["amv_pct"] == round((1.4 / 1.3 - 1.0) * 100, 2)


def test_members_contrib_mainline_live_overlay(backend, tmp_path: Path) -> None:
    dbs = _make_dbs(tmp_path)
    snap, indices, track = _live_fixture()
    ml_doc = {
        "meta": {"asof": "2026-10-05", "generated_at": "2026-10-05T18:00:00", "amv_regime": {"state": "多"}},
        "sectors": [{
            "code": "999001.TI", "name": "自建光模块", "level": "CONCEPT", "grade": "S",
            "state": "MAIN_ACCEL", "label": "主升", "badge_key": "accel",
            "pct": -0.50, "mainline_score": 88.0, "days_in_pool": 3,
            "leaders": [{"code6": "300308", "name": "中际旭创", "pct": 0.5}],
            "core_mids": [{"code6": "300502", "name": "新易盛", "pct": -0.2}],
        }],
        "by_code": {
            "999001.TI": {
                "code": "999001.TI", "name": "自建光模块", "level": "CONCEPT", "grade": "S",
                "state": "MAIN_ACCEL", "label": "主升", "badge_key": "accel",
                "pct": -0.50, "mainline_score": 88.0, "days_in_pool": 3, "cooldown_left": 0,
            }
        },
        "sector_roles": {},
        "stock_summary": {},
    }
    q = _FakeQuotes(snap, indices)
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    ctx = _FakeCtx(dbs, panels={"amv_live_sector_track": track, "amv_mainline_latest": ml_doc},
                   quotes=q, clock=clock)
    client = _app_client(backend, ctx)

    # /members?full=1：成分股 real_pct 叠加实时，amv_pct 保持 EOD 不动
    mem = client.get("/api/p/sector/members/881101.TI?full=1&period=1").json()
    assert mem["real_pct_live"] is True
    assert mem["real_pct_date"] == "2026-10-06"
    by_stk = {r["stock_code"]: r for r in mem["rows"]}
    assert by_stk["300308"]["real_pct"] == 4.95
    assert by_stk["300308"]["amv_pct"] == 11.11
    assert by_stk["300308"]["diverge"] == round(11.11 - 4.95, 2)
    assert by_stk["300502"]["real_pct"] == 1.05

    # /contrib：板块 px_pct 与 Top 贡献股 px_pct 叠加实时，amv_pct 不动
    ct = client.get("/api/p/sector/contrib?code=881101.TI&period=1").json()
    assert ct["ok"] is True
    assert ct["px_pct_live"] is True
    assert ct["px_pct"] == 2.40
    top_map = {t["code"]: t for t in ct["top"]}
    assert top_map["300308"]["px_pct"] == 4.95
    assert top_map["300308"]["amv_pct"] == 11.11

    # /mainline：sectors/by_code/leaders/core_mids 全量叠加，且不原地污染 ml_doc
    ml = client.get("/api/p/sector/mainline").json()
    assert ml["live_pct_applied"] is True
    assert ml["live_phase"] == "intraday"
    assert ml["meta"]["live_pct_applied"] is True
    assert ml["meta"]["live_asof"] == "2026-10-06 14:30:00"
    assert ml["sectors"][0]["pct"] == 3.00
    assert ml["by_code"]["999001.TI"]["pct"] == 3.00
    assert ml["sectors"][0]["leaders"][0]["pct"] == 4.95
    assert ml["sectors"][0]["core_mids"][0]["pct"] == 1.05
    assert ml_doc["sectors"][0]["pct"] == -0.50

    # 固化后 /mainline 原样透传 EOD
    clock.today8 = "20261005"
    clock.phase = "post_close"
    ml_eod = client.get("/api/p/sector/mainline").json()
    assert "live_pct_applied" not in ml_eod
    assert ml_eod["sectors"][0]["pct"] == -0.50


def test_track_idx_cache_freezes_after_1501(backend, monkeypatch: pytest.MonkeyPatch) -> None:
    day = dt.date(2026, 10, 6)
    prev = dt.date(2026, 10, 5)
    minutes, dailies = {}, {}
    for code in backend.IDX_CODES:
        glb = ("sh" if code.endswith(".SH") else "sz") + code[:6]
        minutes[glb] = [_Bar(day, "09:31", 101.0), _Bar(day, "15:00", 103.0)]
        dailies[glb] = [_Bar(prev, "15:00", 100.0)]
    q = _FakeQuotes({}, {}, minutes=minutes, dailies=dailies)
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    ctx = _FakeCtx({}, quotes=q, clock=clock)

    t_now = [1000.0]
    monkeypatch.setattr(time, "time", lambda: t_now[0])

    # 1) 盘中 14:55 拉一次 → 未冻结；过 70s (>60s) 应重拉
    backend.idx_series_map(ctx, "20261006", now_dt=dt.datetime(2026, 10, 6, 14, 55))
    assert len(q.minute_calls) == 6
    t_now[0] += 70.0

    # 2) 收盘后 15:05 最后一轮拉齐 → 冻结 12h
    clock.phase = "post_close"
    backend.idx_series_map(ctx, "20261006", now_dt=dt.datetime(2026, 10, 6, 15, 5))
    assert len(q.minute_calls) == 12

    # 3) 整晚推进 4 小时（14400s >> 60s）再调用 → 0 新增 eltdx RPC！
    t_now[0] += 14400.0
    out = backend.idx_series_map(ctx, "20261006", now_dt=dt.datetime(2026, 10, 6, 19, 5))
    assert len(q.minute_calls) == 12
    assert out["000001.SH"][-1] == ("15:00", 3.0)


def test_board_flow_cache_keeps_pure_eod_all_across_intraday_to_preopen(backend, tmp_path: Path) -> None:
    """回归：_FLOW_CACHE 底表不得被盘中实时 ALL 污染；切回 pre_open 后 1d/3d 必须返回纯 EOD ALL。"""
    dbs = _make_dbs(tmp_path)
    snap, indices, track = _live_fixture()
    bars_880008 = [
        _Bar(dt.date(2026, 10, 1), "15:00", 1180.0),
        _Bar(dt.date(2026, 10, 2), "15:00", 1200.0),
        _Bar(dt.date(2026, 10, 3), "15:00", 1205.0),
        _Bar(dt.date(2026, 10, 4), "15:00", 1210.0),
        _Bar(dt.date(2026, 10, 5), "15:00", 1215.0),
    ]
    q = _FakeQuotes(snap, indices, dailies={"sh880008": bars_880008})
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    ctx = _FakeCtx(dbs, panels={"amv_live_sector_track": track}, quotes=q, clock=clock)
    client = _app_client(backend, ctx)

    # 盘中先打 period=1（叠加实时）与 period=3（多日累计，不叠加 1 日实时）
    b1_live = client.get("/api/p/sector/board_flow?period=1").json()
    b3_live = client.get("/api/p/sector/board_flow?period=3").json()
    assert b1_live["real_pct_live"] is True and b1_live["real_pct"]["ALL"] == 1.85
    assert "real_pct_live" not in b3_live
    assert b3_live["real_pct"]["ALL"] == round((1215.0 / 1200.0 - 1.0) * 100, 2)

    # 不清 _FLOW_CACHE，切到 pre_open（关闭实时叠加）：必须从干净底表返回纯 EOD 880008 涨跌
    clock.phase = "pre_open"
    b1_eod = client.get("/api/p/sector/board_flow?period=1").json()
    b3_eod = client.get("/api/p/sector/board_flow?period=3").json()
    assert "real_pct_live" not in b1_eod
    assert "real_pct_live" not in b3_eod
    assert b1_eod["real_pct"]["ALL"] == round((1215.0 / 1210.0 - 1.0) * 100, 2)
    assert b3_eod["real_pct"]["ALL"] == round((1215.0 / 1200.0 - 1.0) * 100, 2)


def test_multiday_period_windows_not_overwritten_by_1d_live(backend, tmp_path: Path) -> None:
    """多日累计窗口（period=5 / win=5）严禁被 1 日实时涨幅覆写，且 amv_pct 不动。"""
    dbs = _make_dbs(tmp_path)
    # 补 2026-10-01 kline/stock_amv 供 period=5 计算 5 日区间真实涨跌
    conn_p = sqlite3.connect(str(dbs["track_pool.db"]))
    conn_p.executemany("INSERT OR IGNORE INTO kline VALUES(?,?,?)", [
        ("300308.SZ", "20261001", 80.0), ("300502.SZ", "20261001", 40.0),
    ])
    conn_p.commit()
    conn_p.close()
    conn_a = sqlite3.connect(str(dbs["amv_board.db"]))
    conn_a.executemany("INSERT OR IGNORE INTO stock_amv VALUES(?,?,?)", [
        ("2026-10-01", "300308", 8e8), ("2026-10-01", "300502", 3.5e8),
    ])
    conn_a.executemany("INSERT OR IGNORE INTO stock_state VALUES(?,?,?,?)", [
        ("2026-10-01", "300308", 1e7, 1.2e7), ("2026-10-01", "300502", 5e6, 6e6),
    ])
    conn_a.commit()
    conn_a.close()

    snap, indices, track = _live_fixture()
    q = _FakeQuotes(snap, indices)
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    ctx = _FakeCtx(dbs, panels={"amv_live_sector_track": track}, quotes=q, clock=clock)
    client = _app_client(backend, ctx)

    # 881101.TI 5 日 EOD：close 100 -> 104 (+4.0%), amv 1.0e10 -> 1.4e10 (+40.0%)
    bf5 = client.get("/api/p/sector/board_flow?period=5&level=L2").json()
    assert "real_pct_live" not in bf5
    assert bf5["real_pct"]["881101.TI"] == 4.0
    assert bf5["amv_pct"]["881101.TI"] == 40.0

    rk5 = client.get("/api/p/sector/rank?level=L2&period=5").json()
    assert "real_pct_live" not in rk5
    row5 = next(r for r in rk5["rows"] if r["code"] == "881101.TI")
    assert row5["real_pct"] == 4.0 and row5["amv_pct"] == 40.0

    sr5 = client.get("/api/p/sector/series?code=881101.TI&days=5&period=5").json()
    assert "real_pct_live" not in sr5
    assert sr5["real_pct"] == 4.0 and sr5["amv_pct"] == 40.0

    mem5 = client.get("/api/p/sector/members/881101.TI?full=1&period=5").json()
    assert "real_pct_live" not in mem5
    s300308 = next(r for r in mem5["rows"] if r["stock_code"] == "300308")
    # 80 -> 101 (+26.25%)，绝不能被当日 1 日实时 4.95% 覆盖
    assert s300308["real_pct"] == 26.25 and s300308["amv_pct"] == 25.0

    ct5 = client.get("/api/p/sector/contrib?code=881101.TI&period=5").json()
    assert ct5["ok"] is True and "px_pct_live" not in ct5
    assert ct5["px_pct"] == 4.0

    card5 = client.get("/api/p/sector/card?codes=881101.TI&level=L2&days=5&win=5").json()
    assert card5["881101.TI"]["real_pct"] == 4.0 and card5["881101.TI"]["amv_pct"] == 40.0


