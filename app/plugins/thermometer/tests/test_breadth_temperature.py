# -*- coding: utf-8 -*-
"""thermometer 根路径兼容路由（/breadth_880.json 与 /temperature_latest.json）测试（批 4 由 compat_sector 迁入）。"""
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
BACKEND_PY = PLUGIN_DIR / "root_routes.py"
MANIFEST = PLUGIN_DIR / "plugin.json"
PLUGIN_ID = "thermometer"

PROJECT_ROOT = PLUGIN_DIR.parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

EXPECTED_PATHS = {"/breadth_880.json", "/temperature_latest.json"}


@pytest.fixture(scope="session")
def backend():
    spec = importlib.util.spec_from_file_location("thermometer_root_routes_under_test", BACKEND_PY)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod.register = mod.register_root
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
    app.include_router(backend.register_root(ctx), prefix="/api")
    return TestClient(app)


def test_manifest_temperature_and_quotes() -> None:
    from app.core import paths as core_paths

    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["id"] == PLUGIN_ID == PLUGIN_DIR.name
    assert data["backend"].get("mount", "plugin") == "plugin"
    assert data["backend"]["root_entry"] == "register_root"
    assert data["data"]["json"] == []
    assert "temperature_latest" not in core_paths.READABLE_JSON
    assert data["data"]["quotes"] is True


def test_routes_are_root_relative(backend, ctx: FakeCtx) -> None:
    paths = {r.path for r in backend.register_root(ctx).routes}
    assert paths == EXPECTED_PATHS


def test_all_breadth_and_temp_endpoints_200(client: TestClient) -> None:
    for path in sorted(EXPECTED_PATHS):
        resp = client.get("/api" + path)
        assert resp.status_code == 200, (path, resp.status_code, resp.text)


def test_temperature_fallback_is_old_shape(client: TestClient) -> None:
    """拿不到数据 → 旧端同构骨架（非 404、非空对象）。

    01 验收：原实现回 404 判未实现。改为骨架后，前端能正常渲染、结构比对能过。
    """
    body = client.get("/api/temperature_latest.json").json()
    assert isinstance(body, dict) and body, "必须是同构骨架而非 404 / 空对象"
    # 旧端 42 行样本的全部顶层键
    for key in ("date", "computed_at", "regime", "valuation_source", "dims_valid",
                "temperature_raw_sum", "dimensions", "temperature", "band",
                "cap_raw", "cap_effective", "cap_label", "note",
                "regime_note", "single_stock_cap"):
        assert key in body, "缺顶层键: %s" % key
    assert set(body["dimensions"]) == {"valuation", "volume", "trend", "sentiment"}
    assert set(body["dimensions"]["valuation"]) == {"pe", "percentile", "score"}
    assert set(body["dimensions"]["volume"]) == {"amount_now_yi", "amount_20d_yi",
                                                 "ratio", "score"}
    assert set(body["dimensions"]["trend"]) == {"close", "ma20", "ma20_prev",
                                                "dist_pct", "score"}
    assert set(body["dimensions"]["sentiment"]) == {"up", "down", "ratio", "score"}
    # 值一律 None：不编造数字
    assert body["temperature"] is None and body["band"] is None


def test_temperature_passthrough_when_available(backend, tmp_path: Path) -> None:
    """批 2a：temperature_latest 已摘除读分支，即使磁盘残留旧文件也固定返同构空骨架。"""
    doc = {"date": "2026-10-23", "temperature": 65, "band": "高温",
           "dimensions": {"valuation": {"pe": 16.15, "percentile": 44.63, "score": 12}},
           "single_stock_cap": "15%"}
    ctx = FakeCtx({"amv_board.db": _make_amv_db(tmp_path / "amv" / "amv_board.db")},
                  jsons={"temperature_latest": doc})
    app = FastAPI()
    app.include_router(backend.register(ctx), prefix="/api")
    body = TestClient(app).get("/api/temperature_latest.json").json()
    assert body["temperature"] is None and body["band"] is None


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
    body = client.get("/api/breadth_880.json").json()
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
    app.include_router(backend.register(ctx), prefix="/api")
    body = TestClient(app).get("/api/breadth_880.json").json()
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
    app.include_router(backend.register(ctx), prefix="/api")
    body = TestClient(app).get("/api/breadth_880.json").json()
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
    app.include_router(backend.register(ctx), prefix="/api")
    prev = TestClient(app).get("/api/breadth_880.json").json()["prev"]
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
    app.include_router(backend.register(ctx), prefix="/api")
    prev = TestClient(app).get("/api/breadth_880.json").json()["prev"]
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
    app.include_router(backend.register(ctx), prefix="/api")
    body = TestClient(app).get("/api/breadth_880.json").json()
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
    app.include_router(backend.register(ctx), prefix="/api")
    prev = TestClient(app).get("/api/breadth_880.json").json()["prev"]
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
    app.include_router(backend.register(ctx), prefix="/api")
    return ctx, TestClient(app)


def _valid_snaps() -> "_FakeQuotes":
    return _FakeQuotes({"sh880005": _SnapPage(_Snap(3000, 1800, 4900, 8.8e11)),
                        "sh880006": _SnapPage(_Snap(45, 3, 50, 1.0))})


def test_breadth_880_postclose_writes_and_hits(backend, tmp_path: Path) -> None:
    """盘后算完落盘；下次（哪怕行情源已不可达）直接返回缓存，不重拉。"""
    today8 = _today8()
    q = _valid_snaps()
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, today8), q)
    first = client.get("/api/breadth_880.json").json()
    assert first["today"]["up"] == 3000

    doc = ctx.cache_docs["breadth_880"]
    assert doc["date"] == today8, "数据日必须写进 payload"
    assert doc["today"]["up"] == 3000 and doc["prev"] == first["prev"]
    assert ctx.cache_writes == ["breadth_880"]

    def _boom(*a, **k):
        raise AssertionError("命中落盘缓存时不应再拉快照")

    q.call = _boom
    assert client.get("/api/breadth_880.json").json() == first


def test_breadth_880_no_write_without_counts(backend, tmp_path: Path) -> None:
    """铁律 1/2：涨跌家数全 null（源不可达/降级）→ 不落盘。"""
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(True, _today8()), _FakeQuotes({}))
    body = client.get("/api/breadth_880.json").json()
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
    body = client.get("/api/breadth_880.json").json()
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
    assert client.get("/api/breadth_880.json").json()["today"]["up"] == 3000


def test_breadth_880_no_disk_io_intraday(backend, tmp_path: Path) -> None:
    """非盘后：不读不写盘。"""
    ctx, client = _breadth_ctx(backend, tmp_path, _Clock(False, _today8()), _valid_snaps())
    assert client.get("/api/breadth_880.json").json()["today"]["up"] == 3000
    assert ctx.cache_reads == [] and ctx.cache_writes == [] and ctx.cache_docs == {}



def test_real_core_mounts_thermometer_root_routes_at_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
        assert client.get("/api/breadth_880.json").status_code == 200
        temp = client.get("/api/temperature_latest.json")
        assert temp.status_code == 200 and temp.json()["temperature"] is None
        assert client.get("/api/p/%s/breadth_880.json" % PLUGIN_ID).status_code == 404

