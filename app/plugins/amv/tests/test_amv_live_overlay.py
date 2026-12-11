# -*- coding: utf-8 -*-
"""amv 插件实时叠加与盘后过渡期守门测试（/research 16:40 防回退 + /all_a 880008 实时叠加）。"""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parents[1]
ROOT = PLUGIN_DIR.parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.amv import backend  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_rs_cache():
    backend._RS_CACHE.clear()
    yield
    backend._RS_CACHE.clear()


class _FakeClock:
    def __init__(self, *, today8: str = "20261006", phase: str = "post_close",
                 postclose: bool = True, has_should_overlay: bool = True):
        self.today8 = today8
        self.phase = phase
        self.postclose_flag = postclose
        self._has_should_overlay = has_should_overlay

    def postclose(self) -> bool:
        return self.postclose_flag

    def market_phase(self, now=None) -> str:
        return self.phase

    def expected_data_date8(self) -> str:
        return self.today8

    def status(self, now=None) -> Dict[str, Any]:
        return {"today": self.today8, "market_phase": self.phase, "postclose": self.postclose_flag}

    def __getattribute__(self, name: str):
        if name == "should_overlay_live" and not object.__getattribute__(self, "_has_should_overlay"):
            raise AttributeError(name)
        return object.__getattribute__(self, name)

    def should_overlay_live(self, solidified_date: Any, now=None):
        if self.phase in ("non_trading", "pre_open"):
            return False, self.phase
        sol8 = str(solidified_date or "").replace("-", "")[:8]
        if sol8 and sol8 >= self.today8:
            return False, "post_close_solidified"
        if self.phase == "intraday":
            return True, "intraday"
        return True, "post_close_transition"


class _FakeAmvLive:
    def __init__(self, snap: Optional[Dict[str, Any]]):
        self.snap = snap
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return self.snap

    def last_error(self):
        return None


class _FakeQuotes:
    def __init__(self, indices: Dict[str, Dict[str, Any]]):
        self.indices = indices
        self.calls = 0

    def live_indices(self, *, allow_fetch=True, wait_s=0.0, **kw):
        self.calls += 1
        return self.indices


class _FakeCtx:
    def __init__(self, *, dbs: Optional[Dict[str, Path]] = None, panels: Optional[Dict[str, Any]] = None,
                 clock: Optional[_FakeClock] = None, amv_live: Any = None, quotes: Any = None):
        self.dbs = dbs or {}
        self.panels = panels or {}
        self.jsons = {"stock_names": {"names": {"300308": "中际旭创", "300502": "新易盛"}}}
        self.clock = clock
        self._amv_live = amv_live
        self._quotes = quotes
        self.cache_docs: Dict[str, Any] = {}
        self.cache_writes: List[str] = []
        self._libs: Dict[str, Any] = {}

    @property
    def trade_clock(self):
        return self.clock

    @property
    def amv_live(self):
        return self._amv_live

    @property
    def quotes(self):
        return self._quotes

    def panel_json(self, name: str):
        if name not in self.panels:
            raise FileNotFoundError(name)
        return self.panels[name]

    def json_read(self, name: str):
        if name not in self.jsons:
            raise FileNotFoundError(name)
        return self.jsons[name]

    def db_read(self, name: str):
        p = self.dbs.get(name)
        if p is None or not Path(p).exists():
            raise FileNotFoundError(name)
        conn = sqlite3.connect(f"file:{str(p).replace(chr(92), '/')}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def cache_read(self, name: str):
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
        spec = importlib.util.spec_from_file_location(f"_amv_live_test_lib_{name}", path)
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


def _make_research_dbs(tmp_path: Path, dates: List[str]) -> Dict[str, Path]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    amv = tmp_path / "amv_board.db"
    c = sqlite3.connect(str(amv))
    c.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    c.execute("CREATE TABLE stock_amv(date TEXT, stock TEXT, amv REAL, PRIMARY KEY(date,stock))")
    c.execute("CREATE TABLE stock_state(date TEXT, stock TEXT, alive REAL, sh REAL, PRIMARY KEY(date,stock))")
    for i, d in enumerate(dates):
        v1 = (1.0 + i * 0.05) * 1e9
        v2 = (0.5 + i * 0.02) * 1e9
        c.execute("INSERT INTO daily_total VALUES(?,?)", (d, v1 + v2))
        c.execute("INSERT INTO stock_amv VALUES(?,?,?)", (d, "300308", v1))
        c.execute("INSERT INTO stock_amv VALUES(?,?,?)", (d, "300502", v2))
        c.execute("INSERT INTO stock_state VALUES(?,?,?,?)", (d, "300308", 1e7, 1.2e7))
        c.execute("INSERT INTO stock_state VALUES(?,?,?,?)", (d, "300502", 5e6, 6e6))
    c.commit()
    c.close()

    ths = tmp_path / "ths_board.db"
    c2 = sqlite3.connect(str(ths))
    c2.execute("CREATE TABLE board(code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER)")
    c2.execute("INSERT INTO board VALUES('881101.TI','通信设备',2)")
    c2.execute("CREATE TABLE board_member(board_code TEXT, stock TEXT, PRIMARY KEY(board_code,stock))")
    c2.executemany("INSERT INTO board_member VALUES(?,?)", [("881101.TI", "300308"), ("881101.TI", "300502")])
    c2.commit()
    c2.close()
    return {"amv_board.db": amv, "ths_board.db": ths}


def _client(ctx):
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/amv")
    return TestClient(app)


def test_research_keeps_live_past_1640_when_db_behind_and_switches_when_solidified(tmp_path: Path) -> None:
    dbs = _make_research_dbs(tmp_path / "t1", ["2026-10-03", "2026-10-04", "2026-10-05"])
    snap = {
        "date": "2026-10-06",
        "asof": "15:00:35",
        "all_amv": 1.75e9,
        "stocks": {
            "300308": (1.20e9, 1e7, 1.2e7),
            "300502": (0.55e9, 5e6, 6e6),
        },
    }
    amv_live = _FakeAmvLive(snap)
    # 模拟 16:50（postclose=True）但 amv_board.db 最新日仍停在 2026-10-05（链滞后）
    clock = _FakeClock(today8="20261006", phase="post_close", postclose=True)
    ctx = _FakeCtx(dbs=dbs, clock=clock, amv_live=amv_live)

    body = _client(ctx).get("/api/p/amv/research?level=L2&live=1").json()
    assert body["ok"] is True
    assert body["live_mode"] is True
    assert body["live_date"] == "2026-10-06"
    assert body["asof"] == "15:00:35"
    assert amv_live.calls == 1
    assert ctx.cache_writes == []

    # 一旦 amv_board.db 落盘今日 2026-10-06，立切收盘固化，不再调 amv_live.snapshot()
    backend._RS_CACHE.clear()
    dbs2 = _make_research_dbs(tmp_path / "t2", ["2026-10-04", "2026-10-05", "2026-10-06"])
    amv_live2 = _FakeAmvLive(snap)
    ctx2 = _FakeCtx(dbs=dbs2, clock=clock, amv_live=amv_live2)
    body2 = _client(ctx2).get("/api/p/amv/research?level=L2&live=1").json()
    assert body2["ok"] is True
    assert body2["live_mode"] is False
    assert body2["asof"] == "2026-10-06"
    assert amv_live2.calls == 0


def test_research_legacy_clock_expected_date_guard(tmp_path: Path) -> None:
    """无 should_overlay_live 的旧时钟，只要 expected_data_date8 > DB d1，16:40 后仍不回退 T-1。"""
    dbs = _make_research_dbs(tmp_path, ["2026-10-03", "2026-10-04", "2026-10-05"])
    snap = {
        "date": "2026-10-06",
        "asof": "15:00:35",
        "all_amv": 1.75e9,
        "stocks": {"300308": (1.20e9, 1e7, 1.2e7), "300502": (0.55e9, 5e6, 6e6)},
    }
    clock = _FakeClock(today8="20261006", phase="post_close", postclose=True, has_should_overlay=False)
    amv_live = _FakeAmvLive(snap)
    ctx = _FakeCtx(dbs=dbs, clock=clock, amv_live=amv_live)

    body = _client(ctx).get("/api/p/amv/research?level=L2&live=1").json()
    assert body["live_mode"] is True and body["live_date"] == "2026-10-06"


ALL_A_EOD = {
    "code": "880008", "name": "全A", "date": "20261005", "close": 1323.78,
    "prev_close": 1360.21, "pct": -2.68, "high": 1362.17, "low": 1323.78,
    "up_count": 535, "down_count": 4999, "spark": [["20261004", 1350.0]],
    "ma5": 1300.0, "ma10": 1350.0, "ma20": 1250.0, "dist5_pct": 1.83,
}


def test_all_a_overlays_880008_and_880005_and_switches_off_when_solidified() -> None:
    indices = {
        "880008.SH": {
            "code": "880008.SH", "price": 1365.0, "last": 1365.0, "pre_close": 1323.78,
            "open": 1330.0, "high": 1370.5, "low": 1325.0, "pct": 3.11,
            "asof": "2026-10-06 14:45:00",
        },
        "880005.SH": {
            "code": "880005.SH", "price": 4120.0, "last": 4120.0, "open": 980.0,
            "asof": "2026-10-06 14:45:00",
        },
    }
    clock = _FakeClock(today8="20261006", phase="intraday", postclose=False)
    eod_copy = dict(ALL_A_EOD)
    ctx = _FakeCtx(panels={"all_a_latest": eod_copy}, clock=clock, quotes=_FakeQuotes(indices))

    body = _client(ctx).get("/api/p/amv/all_a").json()
    assert body["date"] == "20261006"
    assert body["close"] == 1365.0
    assert body["pct"] == 3.11
    assert body["prev_close"] == 1323.78
    assert body["open"] == 1330.0
    assert body["high"] == 1370.5
    assert body["low"] == 1325.0
    assert body["live_phase"] == "intraday"
    assert body["live_asof"] == "2026-10-06 14:45:00"
    assert body["dist5_pct"] == round((1365.0 / 1300.0 - 1.0) * 100.0, 2)
    assert body["dist10_pct"] == round((1365.0 / 1350.0 - 1.0) * 100.0, 2)
    assert body["dist20_pct"] == round((1365.0 / 1250.0 - 1.0) * 100.0, 2)
    assert body["up_count"] == 4120
    assert body["down_count"] == 980
    # 原对象绝不被原地修改
    assert eod_copy["date"] == "20261005" and eod_copy["close"] == 1323.78

    # 盘后过渡期继续叠加
    clock.phase = "post_close"
    body_trans = _client(ctx).get("/api/p/amv/all_a").json()
    assert body_trans["live_phase"] == "post_close_transition" and body_trans["pct"] == 3.11

    # 固化后原样透传
    clock.today8 = "20261005"
    assert _client(ctx).get("/api/p/amv/all_a").json() == ALL_A_EOD

    # 过期实时行情（昨天的 asof）不得覆盖
    clock.today8 = "20261006"
    stale_q = _FakeQuotes({"880008.SH": dict(indices["880008.SH"], asof="2026-10-05 15:00:00")})
    ctx_stale = _FakeCtx(panels={"all_a_latest": dict(ALL_A_EOD)}, clock=clock, quotes=stale_q)
    assert _client(ctx_stale).get("/api/p/amv/all_a").json() == ALL_A_EOD


def test_amv_manifest_timeout_ms_raised() -> None:
    doc = json.loads((PLUGIN_DIR / "plugin.json").read_text(encoding="utf-8"))
    assert doc["backend"]["timeout_ms"] >= 8000
