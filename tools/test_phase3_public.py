# -*- coding: utf-8 -*-
"""Phase 3 公开能力端到端测试：HCL 构建器、开源盘中采集器、全零 500/503 DEMO 验收与纯标准库卫生。"""
from __future__ import annotations

import ast
import datetime as dt
import json
import math
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from tools.amv.store import build_amv_db
from tools.data_sources.build_hcl import build_hcl_file, compute_hcl_payload
from tools.live_collector import collect_once, trading_phase_and_frac

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 1. HCL 精确公式 & amv 插件消费
def test_hcl_formula_and_amv_plugin(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    # 构造 100 天 × 6 个板块的合成收盘序列（满足 90 日滚动窗口）
    start = dt.date(2025, 1, 2)
    dates8: List[str] = []
    cur = start
    while len(dates8) < 100:
        if cur.weekday() < 5:
            dates8.append(cur.strftime("%Y%m%d"))
        cur += dt.timedelta(days=1)

    # 写入 amv_board.db::board_flow 验证 db 离线源
    amv_db = data_dir / "amv_board.db"
    con = sqlite3.connect(str(amv_db))
    try:
        con.executescript(
            """
            CREATE TABLE sector_meta (level TEXT, code TEXT, name TEXT, l1 TEXT, exclude INTEGER, is_unmap INTEGER, level_num INTEGER, ord INTEGER);
            CREATE TABLE board_flow (date TEXT, board_code TEXT, close REAL, pct REAL);
            """
        )
        drifts = [0.001, 0.002, -0.001, 0.003, 0.0, -0.002]
        prices_ref: Dict[str, Dict[str, float]] = {}
        for i, drift in enumerate(drifts):
            bcode = f"88100{i + 1}"
            con.execute("INSERT INTO sector_meta VALUES('L2', ?, ?, 'L1', 0, 0, 2, ?)", (bcode, f"板块{i}", i))
            prices_ref[bcode] = {}
            c = 1000.0
            for d8 in dates8:
                c *= (1.0 + drift)
                prices_ref[bcode][d8] = c
                d_iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
                con.execute("INSERT INTO board_flow VALUES(?,?,?,?)", (d_iso, bcode, c, drift * 100.0))
        con.commit()
    finally:
        con.close()

    doc = build_hcl_file(data_dir, source_mode="db", min_boards=4)
    assert (data_dir / "hcl_latest.json").is_file()
    assert doc["date"] == dates8[-1]
    assert doc["source"] == "db:amv_board.board_flow"
    assert doc["history_len"] == 10  # 100 - 90

    # 手算末日 90 日区间收益横截面标准差 * 400
    d_cur, d_ref = dates8[-1], dates8[-91]
    rets = [pm[d_cur] / pm[d_ref] - 1.0 for pm in prices_ref.values()]
    mean = sum(rets) / len(rets)
    exp_hcl = round(math.sqrt(sum((x - mean) ** 2 for x in rets) / len(rets)) * 400.0, 2)
    assert doc["hcl_raw"] == pytest.approx(exp_hcl, abs=0.02)

    # 验证 app/plugins/amv/backend.py::build_hcl 正常消费
    from app.plugins.amv import backend as amv_backend

    class _FakeCtx:
        def json_read(self, name: str):
            assert name == "hcl_latest"
            return json.loads((data_dir / "hcl_latest.json").read_text(encoding="utf-8"))

    res = amv_backend.build_hcl(_FakeCtx())
    assert res["ok"] is True
    assert res["hcl_raw"] == doc["hcl_raw"]


# ---------------------------------------------------------------- 2. 开源盘中实时采集器
def test_live_collector_outputs_and_plugin_readers(tmp_path: Path) -> None:
    # 复用 amv_engine 测试的合成库
    from tools.test_amv_engine_public import _make_synth_workspace

    data_dir, panel_dir, dates = _make_synth_workspace(tmp_path, n_days=15)
    build_amv_db(data_dir, panel_dir, full=True, log=lambda _m: None)

    # 写一份 watchlist.json 和一份既有 intraday.json（含 signals，验证不被抹掉）
    (panel_dir / "watchlist.json").write_text(
        json.dumps({"meta": {}, "groups": [], "items": [{"kind": "stock", "code": "600001.SH", "name": "示例1"}]},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    (panel_dir / "intraday.json").write_text(
        json.dumps({"signals": [{"signal_id": "keep_me_1"}]}, ensure_ascii=False),
        encoding="utf-8",
    )

    def _mock_provider(_extra):
        stocks = {
            "600001": {"code": "600001", "price": 22.0, "pre_close": 21.0, "vol_shares": 2.5e6, "amount": 5.5e7},
            "000001": {"code": "000001", "price": 12.6, "pre_close": 12.5, "vol_shares": 3.0e6, "amount": 3.8e7},
            "600002": {"code": "600002", "price": 8.2, "pre_close": 8.4, "vol_shares": 2.0e6, "amount": 1.6e7},
            "300001": {"code": "300001", "price": 37.5, "pre_close": 36.0, "vol_shares": 1.8e6, "amount": 6.7e7},
        }
        indices = {
            "000001.SH": {"ts_code": "000001.SH", "name": "上证指数", "price": 3350.0, "change_pct": 0.65, "amount": 5e11, "vol_shares": 3e10},
        }
        return stocks, indices

    t1 = dt.datetime(2026, 2, 16, 10, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    t2 = dt.datetime(2026, 2, 16, 10, 35, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    phase, frac = trading_phase_and_frac(t1)
    assert phase == "MORNING" and 0.2 < frac < 0.3

    r1 = collect_once(data_dir, panel_dir, now=t1, snapshot_provider=_mock_provider, log=lambda _m: None)
    r2 = collect_once(data_dir, panel_dir, now=t2, snapshot_provider=_mock_provider, log=lambda _m: None)
    assert r1["ok"] and r2["ok"]

    for fname in ("amv_live.json", "amv_live_sector_track.json", "intraday.json", "watchlist_quotes.json"):
        assert (panel_dir / fname).is_file()

    track = json.loads((panel_dir / "amv_live_sector_track.json").read_text(encoding="utf-8"))
    assert len(track["dates"]["20260216"]) == 2

    intra = json.loads((panel_dir / "intraday.json").read_text(encoding="utf-8"))
    assert intra["signals"] == [{"signal_id": "keep_me_1"}]
    assert intra["market_breadth"]["advance"] == 3
    assert intra["market_breadth"]["decline"] == 1

    wq = json.loads((panel_dir / "watchlist_quotes.json").read_text(encoding="utf-8"))
    assert "600001.SH" in wq["quotes"] and wq["quotes"]["600001.SH"]["price"] == pytest.approx(22.0)

    # 验证 app/plugins/intraday/backend.py::build_summary 正常消费 amv_live_sector_track
    from app.plugins.intraday import backend as intra_backend

    summary = intra_backend.build_summary(track, date="20260216", top=5)
    assert summary["ok"] is True
    assert summary["date"] == "20260216"
    assert summary["snaps"] == 2
    assert len(summary["leaders"]) > 0


def test_live_collector_eltdx_model_pagination_and_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：eltdx 分页拉取 >80 只沪深A股、保留 exchange 避免沪指误判、解析 pre_close_price/total_hand 与 880006 涨跌停。"""
    import types
    from tools import live_collector as lc

    class _FakeRec:
        def __init__(self, exchange: str, code: str, last_price: float, pre_close_price: float,
                     open_price: float, total_hand: float, amount: float) -> None:
            self.exchange = exchange
            self.code = code
            self.last_price = last_price
            self.pre_close_price = pre_close_price
            self.open_price = open_price
            self.total_hand = total_hand
            self.amount = amount

    class _FakePage:
        def __init__(self, records) -> None:
            self.records = records

    all_recs = [
        _FakeRec("sz", f"{i:06d}", 10.2, 10.0, 10.1, 1234.0, 1.25e7)
        for i in range(1, 96)  # 95 > 80，强制跨两页
    ]
    snap_recs = [
        _FakeRec("sh", "000001", 3633.75, 3629.10, 3630.06, 4.0e8, 5.2e11),
        _FakeRec("sh", "880008", 1258.53, 1252.20, 1260.36, 8.2e8, 1.1e12),
        _FakeRec("sz", "399106", 2047.00, 2037.67, 2050.63, 4.5e8, 5.8e11),
        _FakeRec("sh", "880006", 48.0, 61.0, 16.0, 0.0, 0.0),
    ]
    page_calls: list[tuple[int, int]] = []

    class _FakeQuotes:
        def list_by_category(self, category: str, *, sort_by: str = "代码", start: int = 0,
                             count: int = 80, ascending: bool = True):
            page_calls.append((start, count))
            return _FakePage(all_recs[start:start + count])

        def get_snapshots(self, codes, on_missing: str = "skip"):
            return snap_recs

    class _FakeClient:
        def __init__(self, timeout: int = 15) -> None:
            self.quotes = _FakeQuotes()

        def close(self) -> None:
            pass

    monkeypatch.setitem(sys.modules, "eltdx", types.SimpleNamespace(Client=_FakeClient))

    stocks, idx_map = lc.fetch_eltdx_snapshots()
    assert page_calls == [(0, 80), (80, 80)]
    assert len(stocks) == 95
    assert stocks["000001"]["ts_code"] == "000001.SZ"
    assert stocks["000001"]["change_pct"] == pytest.approx(2.0, abs=1e-4)
    assert stocks["000001"]["vol_shares"] == pytest.approx(123400.0)
    # 沪市指数保留 .SH，不被误判为 000001.SZ / 880008.BJ
    assert "000001.SH" in idx_map and idx_map["000001.SH"]["change_pct"] == pytest.approx(0.1281, abs=1e-3)
    assert "880008.SH" in idx_map and idx_map["880008.SH"]["change_pct"] == pytest.approx(0.5055, abs=1e-3)
    assert idx_map["__breadth_880006__"] == {"limit_up": 48, "limit_down": 16}
    assert idx_map["__sz_turnover__"] == pytest.approx(5.8e11)

    # collect_once 透传涨跌停数与沪深两市总成交额
    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    t_now = dt.datetime(2026, 12, 14, 13, 30, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    res = lc.collect_once(data_dir, panel_dir, now=t_now, snapshot_provider=lambda _wl: (stocks, idx_map), log=lambda _m: None)
    assert res["ok"] is True
    intra = json.loads((panel_dir / "intraday.json").read_text(encoding="utf-8"))
    assert intra["market_breadth"]["limit_up"] == 48
    assert intra["market_breadth"]["limit_down"] == 16
    assert intra["market_turnover"]["total_amount"] == pytest.approx(1.1e12)
    amv_live = json.loads((panel_dir / "amv_live.json").read_text(encoding="utf-8"))
    assert amv_live["breadth"]["limit_up"] == 48 and amv_live["breadth"]["limit_down"] == 16

    # 验证 panic_intraday.json 与 5m 成交额对比回填及脏点清理
    idx_with_extras = dict(idx_map)
    idx_with_extras["__panic_points__"] = [
        {"t": "09:31", "up": 4100, "down": 900, "limit_down": 8, "limit_up": 18, "median_pct": 0.75},
        {"t": "10:00", "up": 3800, "down": 1200, "limit_down": 10, "limit_up": 32, "median_pct": 0.45},
    ]
    idx_with_extras["__turnover_5m__"] = {
        "series_today": [{"t": "09:35", "a": 2.0e11}, {"t": "13:30", "a": 1.1e12}],
        "series_prev": [{"t": "09:35", "a": 1.8e11}, {"t": "13:30", "a": 1.0e12}, {"t": "15:00", "a": 1.5e12}],
    }
    # 写入一条异常脏点（all=-97.8）验证会被自动清理
    (panel_dir / "amv_live_sector_track.json").write_text(
        json.dumps({"dates": {"20261214": [{"ts": "2026-12-14 09:31:00", "all": -97.8, "boards": {}}]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    lc.collect_once(data_dir, panel_dir, now=t_now, snapshot_provider=lambda _wl: (stocks, idx_with_extras), log=lambda _m: None)
    panic_doc = json.loads((panel_dir / "panic_intraday.json").read_text(encoding="utf-8"))
    assert panic_doc["date"] == "20261214"
    assert [p["t"] for p in panic_doc["points"]] == ["09:31", "10:00"]
    intra2 = json.loads((panel_dir / "intraday.json").read_text(encoding="utf-8"))
    mt2 = intra2["market_turnover"]
    assert mt2["prev_same_time_amount"] == pytest.approx(1.0e12)
    assert mt2["prev_same_time_diff_pct"] == pytest.approx(10.0, abs=1e-3)
    assert mt2["forecast_full_day_amount"] == pytest.approx(1.65e12)
    track2 = json.loads((panel_dir / "amv_live_sector_track.json").read_text(encoding="utf-8"))
    assert all(abs(float(s.get("all") or 0.0)) <= 35.0 for s in track2["dates"]["20261214"])


# ---------------------------------------------------------------- 3. seed_demo 零 500 / 零 503 烟雾审计
def test_seed_demo_zero_500_zero_503(tmp_path: Path) -> None:
    demo_ws = tmp_path / "demo_ws"
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "seed_demo.py"), "--out", str(demo_ws)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert r.returncode == 0, f"seed_demo 失败:\n{r.stdout}\n{r.stderr}"

    # 在独立子进程中按真实独立部署环境变量启动面板并遍历所有非外网 GET 端点（零进程内缓存串扰）
    probe_code = """
import json, sys
from pathlib import Path
from fastapi.testclient import TestClient

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
from app.core import quotes as _core_quotes
_core_quotes._client = lambda: None
_core_quotes._hist_client = lambda: None
# quotes_tdx was extracted into a provider plugin with its own client: stub it too so the offline DEMO probe never dials eltdx in CI (5s plugin timeout => 504)
try:
    from app.plugins.quotes_tdx import client as _qtdx_client
    _qtdx_client._client = lambda: None
    _qtdx_client._hist_client = lambda: None
except Exception:
    pass
from app.core.main import create_app

app = create_app(plugins_dir=root / "app" / "plugins", web_dir=root / "app" / "web")
spec = app.openapi()
get_paths = sorted(p for p, ops in spec["paths"].items() if "get" in ops)

skip_sub = (
    "global-indices", "news/feed", "news/poll", "kline", "f10", "ticks", "minute",
    "live_quotes", "sector_intraday", "breadth_880", "ops/log", "search", "spark",
    "card", "asset", "static", "files", "download", "quote", "calendar",
    "sector_amv", "sector_kline",
)

bad = []
ok_count = 0
with TestClient(app) as client:
    for path in get_paths:
        if not path.startswith("/api") or "{" in path:
            continue
        if any(k in path for k in skip_sub):
            continue
        params = spec["paths"][path]["get"].get("parameters", [])
        if any(p.get("required") for p in params):
            continue
        resp = client.get(path)
        if resp.status_code >= 400:
            bad.append([resp.status_code, path, resp.text[:160]])
        else:
            ok_count += 1

print(json.dumps({"ok_count": ok_count, "bad": bad}, ensure_ascii=False))
"""
    env = os.environ.copy()
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PANEL_V2_WS": str(demo_ws),
        "PANEL_V2_DATA_DIR": str(demo_ws / "data"),
        "PANEL_V2_OUT_DIR": str(demo_ws / "data" / "panel_v2"),
        "PANEL_V2_PAPER_DIR": str(demo_ws / "data" / "panel_v2" / "paper"),
        "PANEL_V2_NOTIFY_DISABLE": "1",
        "PANEL_V2_PREWARM": "0",
        "PANEL_V2_NEWS_SCHEDULER": "0",
        "PANEL_V2_LIVE_QUOTES": "0",
    })
    p = subprocess.run(
        [sys.executable, "-c", probe_code, str(ROOT)],
        env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert p.returncode == 0, f"DEMO 探针异常退出:\n{p.stdout}\n{p.stderr}"
    lines = [ln.strip() for ln in p.stdout.splitlines() if ln.strip().startswith("{")]
    assert lines, f"探针无 JSON 输出:\n{p.stdout}\n{p.stderr}"
    report = json.loads(lines[-1])
    assert report["ok_count"] >= 80
    bad = report["bad"]
    assert not bad, "DEMO 模式下存在非 200 端点:\n" + "\n".join(f"  [{c}] {u} -> {d}" for c, u, d in bad)


# ---------------------------------------------------------------- 4. 纯标准库导入卫生
def test_phase3_pure_stdlib_imports() -> None:
    targets = [
        ROOT / "tools" / "data_sources" / "build_hcl.py",
        ROOT / "tools" / "live_collector.py",
        ROOT / "tools" / "seed_demo.py",
    ]
    forbidden = {"numpy", "pandas", "eltdx"}
    for path in targets:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden, f"{path.name} 顶层导入了 {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden, f"{path.name} 顶层导入了 {node.module}"


def test_selection_engine_demo_filters_default_unlimited() -> None:
    from tools import selection_engine

    recs = [{"code": "881001", "name": "示例板块", "state": "主升"}]
    book = {"881001": [{"ticker": f"60000{i}", "name": f"示例股{i}"} for i in range(6)]}
    doc = selection_engine.build_demo_selection_payload("2026-12-14", recs, book)
    assert doc["filters"] == {"mcap_min": None, "mcap_max": None}


def test_live_collector_clamps_postclose_track_ts_to_1500(tmp_path: Path) -> None:
    import datetime as dt
    from tools import live_collector

    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    panel_dir.mkdir(parents=True)

    def _fake_provider(_extra):
        return (
            {"000001": {"code": "000001", "price": 10.5, "pre_close": 10.0, "amount": 1e8, "vol_shares": 1e7}},
            {},
        )

    live_collector.collect_once(
        data_dir, panel_dir,
        now=dt.datetime(2026, 12, 14, 16, 15, 0),
        snapshot_provider=_fake_provider,
        log=lambda _m: None,
    )
    track = json.loads((panel_dir / "amv_live_sector_track.json").read_text(encoding="utf-8"))
    snaps = track["dates"]["20261214"]
    assert snaps and snaps[-1]["ts"] == "2026-12-14 15:00:00"
