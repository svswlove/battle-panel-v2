# -*- coding: utf-8 -*-
"""thermometer 涨跌家数接口（/api/p/thermometer/breadth_880）测试（根兼容路由已收口至插件内挂载）。"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

PLUGIN_DIR = Path(__file__).resolve().parents[1]
BACKEND_PY = PLUGIN_DIR / "backend.py"
MANIFEST = PLUGIN_DIR / "plugin.json"
PLUGIN_ID = "thermometer"

PROJECT_ROOT = PLUGIN_DIR.parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

EXPECTED_PATHS = {"/meta", "/dims", "/breadth_880"}


@pytest.fixture(scope="session")
def backend():
    spec = importlib.util.spec_from_file_location("thermometer_backend_under_test", BACKEND_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod

class FakeCtx:
    """伪造 PluginContext：db_read 返回只读连接；lib 加载真实口径库；panel_json / json_read 走注入字典。

    `cache_read` / `cache_write`（2026-11-07 盘后落盘）用**内存字典**实现，形状照 core
    `PluginContext`：读不到抛 FileNotFoundError，读回副本，写只接受 dict。
    """

    def __init__(self, dbs: Dict[str, Path] | None = None,
                 panels: Dict[str, Any] | None = None,
                 quotes: Any = None,
                 jsons: Dict[str, Any] | None = None,
                 clock: Any = None):
        self.dbs = dbs or {}
        self.panels = panels or {}
        self.jsons = jsons or {}
        self._quotes = quotes
        self._libs: Dict[str, Any] = {}
        self.clock = clock
        self.cache_docs: Dict[str, Any] = {}
        self.cache_reads: list = []
        self.cache_writes: list = []

    @property
    def trade_clock(self) -> Any:
        """未注入时钟 → 当作“非盘后”（与 core 门面缺失时的降级同向）。"""
        if self.clock is None:
            raise AttributeError("trade_clock 未注入")
        return self.clock

    def cache_read(self, name: str) -> Any:
        self.cache_reads.append(name)
        if name not in self.cache_docs:
            raise FileNotFoundError("cache not written: %s" % name)
        return json.loads(json.dumps(self.cache_docs[name]))

    def cache_write(self, name: str, payload: Dict[str, Any]) -> Path:
        if not isinstance(payload, dict):
            raise ValueError("payload 必须是 dict")
        self.cache_docs[name] = json.loads(json.dumps(payload))
        self.cache_writes.append(name)
        return Path(name + ".json")      # 声明返回值，测试不读它

    def db_read(self, name: str) -> sqlite3.Connection:
        p = self.dbs.get(name)
        if p is None or not Path(p).exists():
            raise FileNotFoundError("db not available: %s" % name)
        conn = sqlite3.connect("file:%s?mode=ro" % str(p).replace("\\", "/"), uri=True)
        conn.row_factory = sqlite3.Row
        return conn

    def panel_json(self, name: str) -> Any:
        if name not in self.panels:
            raise FileNotFoundError("panel json not available: %s" % name)
        return self.panels[name]

    def json_read(self, name: str) -> Any:
        """白名单生产 JSON（非 data/panel）：未声明/缺文件 → FileNotFoundError（插件降级）。"""
        if name not in self.jsons:
            raise FileNotFoundError("json not available: %s" % name)
        return self.jsons[name]

    def lib(self, name: str) -> Any:
        if name in self._libs:
            return self._libs[name]
        from app.core import paths as core_paths
        from app.core.contract import find_forbidden_lib_usage
        path = core_paths.lib_path(name)
        if path is None or not path.is_file():
            raise FileNotFoundError("lib not available: %s" % name)
        assert find_forbidden_lib_usage(path.read_text(encoding="utf-8")) == [], \
            "口径库必须无 import 期副作用"
        spec = importlib.util.spec_from_file_location("_test_lib_compat_%s" % name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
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

    @property
    def quotes(self) -> Any:
        if self._quotes is None:
            raise PermissionError("quotes 未注入")
        return self._quotes


def _make_amv_db(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute("CREATE TABLE daily_total(date TEXT PRIMARY KEY, total REAL NOT NULL)")
    conn.execute("INSERT INTO daily_total VALUES('2026-10-01', 1e11)")
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def ctx() -> FakeCtx:
    return FakeCtx()


@pytest.fixture()
def client(backend, ctx: FakeCtx) -> TestClient:
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    return TestClient(app)


def test_manifest_temperature_and_quotes() -> None:
    from app.core import paths as core_paths

    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["id"] == PLUGIN_ID == PLUGIN_DIR.name
    assert data["backend"].get("mount", "plugin") == "plugin"
    assert "root_entry" not in data["backend"]
    assert data["data"]["json"] == []
    assert "temperature_latest" not in core_paths.READABLE_JSON
    assert data["data"]["quotes"] is True


def test_routes_are_plugin_relative(backend, ctx: FakeCtx) -> None:
    paths = {r.path for r in backend.register(ctx).routes}
    assert EXPECTED_PATHS <= paths


def test_breadth_endpoint_200(client: TestClient) -> None:
    resp = client.get("/api/p/thermometer/breadth_880")
    assert resp.status_code == 200, (resp.status_code, resp.text)


# ---------------------------------------------------------------- breadth_880

class _Snap:
    def __init__(self, last, open_, high, amount):
        self.last_price, self.open_price = last, open_
        self.high_price, self.amount = high, amount


class _SnapPage:
    def __init__(self, *snaps):
        self.snapshots = list(snaps)


class _FakeQuotes:
    """行情源门面替身：`call()` 打快照，`daily_bars()` 打日线（缺省 → 空表）。"""

    def __init__(self, mapping, bars=None):
        self._mapping = mapping
        self._bars = bars or {}

    def call(self, fn_name, *args, **kwargs):
        assert fn_name == "quotes.get_snapshots"
        code = args[0][0]
        return self._mapping.get(code)

    def daily_bars(self, glb, count=8, adjust=None):
        return list(self._bars.get(glb, ()))


class _Bar:
    def __init__(self, date8, open_, high, close, amount):
        self.time = dt.datetime.strptime(str(date8), "%Y%m%d")
        self.open, self.high, self.close, self.amount = open_, high, close, amount


def test_breadth_880_structure(client: TestClient) -> None:
    """today 8 键 / prev 7 键（旧端 prev 没有 total），不可达一律 null。"""
    body = client.get("/api/p/thermometer/breadth_880").json()
    assert set(body) == {"today", "prev"}
    assert set(body["today"]) == {"date", "up", "down", "flat", "limit_up",
                                  "limit_down", "total", "amount"}
    assert set(body["prev"]) == {"date", "up", "down", "flat", "limit_up",
                                 "limit_down", "amount"}
    assert body["today"]["up"] is None and body["prev"]["up"] is None


def test_breadth_880_computes_flat_from_total(backend, tmp_path: Path) -> None:
    """平 = 总数 − 涨 − 跌；880006 给涨停/跌停。走 ctx.quotes，不自连。"""
    q = _FakeQuotes({"sh880005": _SnapPage(_Snap(3000, 1800, 4900, 8.8e11)),
                     "sh880006": _SnapPage(_Snap(45, 3, 50, 1.0))})
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    body = TestClient(app).get("/api/p/thermometer/breadth_880").json()
    assert body["today"]["up"] == 3000
    assert body["today"]["down"] == 1800
    assert body["today"]["total"] == 4900
    assert body["today"]["flat"] == 100
    assert body["today"]["limit_up"] == 45
    assert body["today"]["limit_down"] == 3
    assert body["today"]["amount"] == 8.8e11


def test_breadth_880_degrades_when_quotes_missing(backend, tmp_path: Path) -> None:
    """行情源返回 None / 无 quotes → 全 null，不抛。"""
    q = _FakeQuotes({})
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    body = TestClient(app).get("/api/p/thermometer/breadth_880").json()
    assert body["today"]["up"] is None and body["today"]["limit_up"] is None
    assert body["prev"] == {"date": None, "up": None, "down": None, "flat": None,
                            "limit_up": None, "limit_down": None, "amount": None}


def _bars(offsets):
    """按「距今日 N 天」造 880005/880006 日线；家数值与旧端 .day 同语义（已 /100）。"""
    today = dt.date.today()
    out = {}
    for name, rows in offsets.items():
        out[name] = [_Bar((today - dt.timedelta(days=off)).strftime("%Y%m%d"), *vals)
                     for off, vals in rows]
    return out


def test_breadth_880_prev_from_daily_bars(backend, tmp_path: Path) -> None:
    """prev ← 880005/880006 昨日日线（旧端读 vipdoc .day，新版走 ctx.quotes.daily_bars）。

    880005: up=close / down=open / total=high；880006: limit_up=close / limit_down=open；
    平 = total − up − down；当日那根不能被当成「昨日」。
    """
    q = _FakeQuotes({}, bars=_bars({
        "sh880005": [(0, (909.0, 5577.0, 4526.0, 1.97e12)),      # 当日（不算昨日）
                     (1, (4999.0, 5577.0, 535.0, 1.5418e12))],  # 昨日
        "sh880006": [(0, (7.0, 85.0, 84.0, 1.97e12)),
                     (1, (55.0, 58.0, 33.0, 1.5418e12))],
    }))
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    prev = TestClient(app).get("/api/p/thermometer/breadth_880").json()["prev"]
    yday = (dt.date.today() - dt.timedelta(days=1)).strftime("%Y%m%d")
    assert prev["date"] == yday
    assert prev["up"] == 535 and prev["down"] == 4999
    assert prev["flat"] == 43              # 5577 − 535 − 4999
    assert prev["limit_up"] == 33 and prev["limit_down"] == 55
    assert prev["amount"] == 1.5418e12


def test_breadth_880_prev_null_when_stale(backend, tmp_path: Path) -> None:
    """末根距今 > 30 自然日（客户端停旧）→ 不冒充昨日，prev 全 null。"""
    q = _FakeQuotes({}, bars=_bars({
        "sh880005": [(200, (100.0, 5000.0, 3000.0, 1.0))],
        "sh880006": [(200, (10.0, 60.0, 50.0, 1.0))],
    }))
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    prev = TestClient(app).get("/api/p/thermometer/breadth_880").json()["prev"]
    assert prev["up"] is None and prev["limit_up"] is None and prev["date"] is None


def test_breadth_880_prev_skips_snapshot_trade_day(backend, tmp_path: Path) -> None:
    """非交易日窗口：末根 = 快照代表的交易日（周五），prev 必须给更早那根（周四）。

    审计 R124 P1 场景：周末远端日线已含最近交易日 bar，快照同源返回该日收盘 →
    旧实现用「自然日 today」当锚，末根 `< today` 成立被当成昨日，prev 与 today 全等。
    锚改成日线末根日期后，末根被跳过，prev 落到真实上一交易日。
    """
    q = _FakeQuotes({}, bars=_bars({
        "sh880005": [(1, (909.0, 5577.0, 4526.0, 1.97e12)),      # 周五（= 快照 today）
                     (4, (4999.0, 5577.0, 535.0, 1.5418e12))],  # 周四（真昨日）
        "sh880006": [(1, (7.0, 85.0, 84.0, 1.97e12)),
                     (4, (55.0, 58.0, 33.0, 1.5418e12))],
    }))
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    body = TestClient(app).get("/api/p/thermometer/breadth_880").json()
    prev = body["prev"]
    thursday = (dt.date.today() - dt.timedelta(days=4)).strftime("%Y%m%d")
    assert prev["date"] == thursday, "prev 必须是快照交易日的上一交易日：%s" % prev
    assert prev["up"] == 535 and prev["down"] == 4999
    assert prev["flat"] == 43
    assert prev["limit_up"] == 33 and prev["limit_down"] == 55
    # 关键回归：prev 不得与快照 today 同值（周末塌缩的直接症状）
    assert prev["up"] != body["today"]["up"] or prev["limit_up"] != body["today"]["limit_up"]


def test_breadth_880_prev_null_when_only_snapshot_bar(backend, tmp_path: Path) -> None:
    """日线只有一根（= 快照交易日）→ 没有更早的交易日，prev 全 null（不拿 today 冒充）。"""
    q = _FakeQuotes({}, bars=_bars({
        "sh880005": [(1, (909.0, 5577.0, 4526.0, 1.97e12))],
        "sh880006": [(1, (7.0, 85.0, 84.0, 1.97e12))],
    }))
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")}, quotes=q)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    prev = TestClient(app).get("/api/p/thermometer/breadth_880").json()["prev"]
    assert prev == {"date": None, "up": None, "down": None, "flat": None,
                    "limit_up": None, "limit_down": None, "amount": None}


# ------------------------------------------------ breadth_880 盘后落盘（2026-11-07）
#
# 主人：收盘后的数据已经固定，重启面板不该把两块快照 + 两条日线重新拉一遍。
# 铁律：空/降级不写｜失败不写｜数据日 ≠ 应有交易日当 miss。


class _Clock:
    """`ctx.trade_clock` 替身：盘后开关与应有数据日都由测试指定（不依赖真实钟点）。"""

    def __init__(self, postclose: bool, expected8: str = ""):
        self._pc, self._exp = postclose, expected8

    def postclose(self) -> bool:
        return self._pc

    def expected_data_date8(self) -> str:
        return self._exp


def _today8() -> str:
    return dt.date.today().strftime("%Y%m%d")


def _breadth_ctx(backend, tmp_path: Path, clock: _Clock, quotes: Any) -> tuple:
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")},
                  quotes=quotes, clock=clock)
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api/p/thermometer")
    return ctx, TestClient(app)


def _valid_snaps() -> "_FakeQuotes":
    return _FakeQuotes({"sh880005": _SnapPage(_Snap(3000, 1800, 4900, 8.8e11)),
                        "sh880006": _SnapPage(_Snap(45, 3, 50, 1.0))})


def test_breadth_880_postclose_writes_and_hits(backend, tmp_path: Path) -> None:
    """盘后算完落盘；下次（哪怕行情源已不可达）直接返回缓存，不重拉。"""
    today8 = _today8()
    q = _valid_snaps()
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, today8), q)
    first = client.get("/api/p/thermometer/breadth_880").json()
    assert first["today"]["up"] == 3000

    doc = ctx.cache_docs["breadth_880"]
    assert doc["date"] == today8, "数据日必须写进 payload"
    assert doc["today"]["up"] == 3000 and doc["prev"] == first["prev"]
    assert ctx.cache_writes == ["breadth_880"]

    def _boom(*a, **k):
        raise AssertionError("命中落盘缓存时不应再拉快照")

    q.call = _boom
    assert client.get("/api/p/thermometer/breadth_880").json() == first


def test_breadth_880_no_write_without_counts(backend, tmp_path: Path) -> None:
    """铁律 1/2：涨跌家数全 null（源不可达/降级）→ 不落盘。"""
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, _today8()), _FakeQuotes({}))
    body = client.get("/api/p/thermometer/breadth_880").json()
    assert body["today"]["up"] is None
    assert ctx.cache_writes == [] and ctx.cache_docs == {}


def test_breadth_880_no_hit_when_date_differs(backend, tmp_path: Path) -> None:
    """铁律 3：缓存数据日 ≠ 应有交易日 → 当 miss（不得把昨天的家数当今天）。"""
    today8 = _today8()
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, today8), _valid_snaps())
    ctx.cache_docs["breadth_880"] = {
        "date": "20200101",
        "today": {"date": "20200101", "up": 9999, "down": 1, "flat": 0,
                  "limit_up": 1, "limit_down": 1, "total": 10000, "amount": 1.0},
        "prev": {"date": "20191231", "up": 1, "down": 1, "flat": 0,
                 "limit_up": 1, "limit_down": 1, "amount": 1.0},
    }
    body = client.get("/api/p/thermometer/breadth_880").json()
    assert body["today"]["up"] == 3000, "数据日不符时必须现算"
    assert ctx.cache_docs["breadth_880"]["date"] == today8, "现算后应改写成本日"


def test_breadth_880_no_hit_when_counts_missing(backend, tmp_path: Path) -> None:
    """数据日对得上但关键字段空（半成品）→ 不命中，必须现算。"""
    today8 = _today8()
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, today8), _valid_snaps())
    ctx.cache_docs["breadth_880"] = {
        "date": today8,
        "today": {"date": today8, "up": None, "down": None, "flat": None,
                  "limit_up": None, "limit_down": None, "total": None, "amount": None},
        "prev": {"date": None, "up": None, "down": None, "flat": None,
                 "limit_up": None, "limit_down": None, "amount": None},
    }
    assert client.get("/api/p/thermometer/breadth_880").json()["today"]["up"] == 3000


def test_breadth_880_no_disk_io_intraday(backend, tmp_path: Path) -> None:
    """非盘后：不读不写盘。"""
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(False, _today8()), _valid_snaps())
    assert client.get("/api/p/thermometer/breadth_880").json()["today"]["up"] == 3000
    assert ctx.cache_reads == [] and ctx.cache_writes == [] and ctx.cache_docs == {}



def test_real_core_mounts_thermometer_at_plugin_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil
    from app.core import paths as core_paths
    from app.core import quotes as core_quotes
    from app.core.main import create_app

    plugins = tmp_path / "plugins"
    (plugins / PLUGIN_ID).mkdir(parents=True)
    for p in list(PLUGIN_DIR.glob("*.py")) + [PLUGIN_DIR / "plugin.json"]:
        shutil.copy2(p, plugins / PLUGIN_ID / p.name)

    data = tmp_path / "data"
    monkeypatch.setattr(core_paths, "READABLE_DB", {"track_pool.db": data / "track_pool.db"})
    monkeypatch.setattr(core_paths, "OUT_DIR", tmp_path / "panel_v2")
    monkeypatch.setattr(core_paths, "READABLE_JSON", {})
    monkeypatch.setattr(core_quotes, "call", lambda *a, **k: None)
    web = tmp_path / "web"
    web.mkdir()
    (web / "shell.html").write_text("<!doctype html><title>t</title>", encoding="utf-8")

    with TestClient(create_app(plugins_dir=plugins, web_dir=web)) as client:
        assert client.get("/api/health").json()["ok"] is True
        assert client.get("/_plugins/health").json()["ok"] is True
        assert client.get("/api/p/%s/breadth_880" % PLUGIN_ID).status_code == 200
        assert client.get("/api/breadth_880.json").status_code == 404
        assert client.get("/api/temperature_latest.json").status_code == 404


def test_breadth_880_uses_live_indices_dedups_daily_bars_and_mem_caches(
    backend, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """统一 live_indices 优先 + 去重 sh880005 双查 + 盘中 15s 内存 TTL + 15:01+ 内存定格（零盘中写盘）。"""
    from app.plugins.thermometer import breadth as breadth_mod

    breadth_mod.reset_breadth_cache()

    class _HubClock(_Clock):
        def __init__(self, in_sess: bool):
            super().__init__(postclose=False, expected8="20261210")
            self._in_sess = in_sess

        def in_continuous_session(self, _now=None) -> bool:
            return self._in_sess

    class _CountingHubQuotes:
        def __init__(self):
            self.live_idx_calls = 0
            self.raw_snap_calls = 0
            self.daily_calls = []

        def live_indices(self, *, wait_s: float = 0.0, **_kw):
            self.live_idx_calls += 1
            return {
                "880005.SH": {"code": "880005.SH", "price": 3200.0, "last": 3200.0,
                              "open": 1700.0, "high": 5000.0, "amount": 1.25e12},
                "880006.SH": {"code": "880006.SH", "price": 68.0, "last": 68.0,
                              "open": 5.0, "high": 70.0, "amount": 0.0},
            }

        def call(self, *_a, **_k):
            self.raw_snap_calls += 1
            raise AssertionError("live_indices 命中时不应再直调 quotes.get_snapshots")

        def daily_bars(self, glb: str, count: int = 6):
            self.daily_calls.append(glb)
            return list(_bars({
                "sh880005": [(0, (1700.0, 5000.0, 3200.0, 1.25e12)),
                             (1, (2600.0, 5000.0, 2300.0, 1.10e12))],
                "sh880006": [(0, (5.0, 70.0, 68.0, 0.0)),
                             (1, (12.0, 50.0, 40.0, 0.0))],
            }).get(glb, ()))

    # 1) 盘中 10:30：首次拉取 live_indices 1 次、sh880005 日线 1 次（去重双查）、零 raw get_snapshots
    fake_mono = [1000.0]
    fake_now = [dt.datetime(2026, 12, 10, 10, 30, 0)]
    monkeypatch.setattr(breadth_mod, "_now_mono", lambda: fake_mono[0])
    monkeypatch.setattr(breadth_mod, "_now_dt", lambda: fake_now[0])

    q = _CountingHubQuotes()
    clk = _HubClock(in_sess=True)
    ctx, client = _breadth_ctx(backend, tmp_path, clk, q)

    b1 = client.get("/api/p/thermometer/breadth_880").json()
    assert set(b1) == {"today", "prev"}
    assert set(b1["today"]) == {"date", "up", "down", "flat", "limit_up", "limit_down", "total", "amount"}
    assert set(b1["prev"]) == {"date", "up", "down", "flat", "limit_up", "limit_down", "amount"}
    assert b1["today"]["up"] == 3200 and b1["today"]["flat"] == 100 and b1["today"]["limit_up"] == 68
    assert q.live_idx_calls == 1
    assert q.raw_snap_calls == 0
    assert q.daily_calls.count("sh880005") == 1, f"sh880005 日线应去重只查一次，实际: {q.daily_calls}"
    assert ctx.cache_reads == [] and ctx.cache_writes == [], "盘中零磁盘 IO"

    # 5 秒后在 15s TTL 内：命中内存缓存，0 新增 RPC
    fake_mono[0] = 1005.0
    b2 = client.get("/api/p/thermometer/breadth_880").json()
    assert b2 == b1
    assert q.live_idx_calls == 1
    assert q.daily_calls.count("sh880005") == 1

    # 20 秒后超 15s TTL：刷新 1 次
    fake_mono[0] = 1020.0
    b3 = client.get("/api/p/thermometer/breadth_880").json()
    assert b3 == b1
    assert q.live_idx_calls == 2
    assert q.daily_calls.count("sh880005") == 2

    # 2) 收盘 15:05（postclose 仍为 False，15:01+ 内存定格）：拉 1 次后即使过 30 分钟仍 0 RPC 且 0 盘中磁盘 IO
    clk._in_sess = False
    fake_now[0] = dt.datetime(2026, 12, 10, 15, 5, 0)
    fake_mono[0] = 2000.0
    client.get("/api/p/thermometer/breadth_880").json()
    calls_at_close = q.live_idx_calls

    fake_now[0] = dt.datetime(2026, 12, 10, 15, 35, 0)
    fake_mono[0] = 3800.0
    b_later = client.get("/api/p/thermometer/breadth_880").json()
    assert b_later["today"]["up"] == 3200
    assert q.live_idx_calls == calls_at_close, "15:01+ 内存定格后当日不应重复打 eltdx"
    assert ctx.cache_reads == [] and ctx.cache_writes == []
    breadth_mod.reset_breadth_cache()

