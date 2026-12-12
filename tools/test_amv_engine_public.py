# -*- coding: utf-8 -*-
"""AMV v9 开源引擎、全 A 日线构建器与每日更新链的端到端测试。"""
from __future__ import annotations

import ast
import datetime as dt
import json
import math
import sqlite3
import types
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from tools.amv.core import (
    ENGINE_TAG,
    H,
    INIT_RATIO,
    P,
    is_bj,
    is_hs_a,
    run_v9_recursion,
    step_one_day_scalar,
)
from tools.amv.exports import (
    export_all_a_880008,
    export_amv_breadth,
    export_amv_regime,
    export_position_cap,
)
from tools.amv.store import build_amv_db
from tools.amv_engine import main as amv_engine_main
from tools.amv_engine import run_amv_pipeline
from tools.daily_update import main as daily_update_main
from tools.data_sources.build_kline import (
    build_kline_db,
    full_code_to_ts_code,
)

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- helpers
def _make_synth_workspace(tmp_path: Path, n_days: int = 30) -> Tuple[Path, Path, List[str]]:
    """构造最小自洽的 ths_board.db + track_pool.db（含沪深 L2 + 1 只北交所股票）。"""
    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    data_dir.mkdir(parents=True, exist_ok=True)
    panel_dir.mkdir(parents=True, exist_ok=True)

    # 1. ths_board.db：2 个 L2 板块（BK01 含 600001/000001/920001，BK02 含 600002/300001）+ 1 个概念
    ths_db = data_dir / "ths_board.db"
    con = sqlite3.connect(str(ths_db))
    try:
        con.executescript(
            """
            CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT NOT NULL, sw_level INTEGER);
            CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock));
            CREATE TABLE concept (code TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE concept_member (concept_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (concept_code, stock));
            """
        )
        con.executemany(
            "INSERT INTO board(code, name, sw_level) VALUES(?,?,?)",
            [("881001", "半导体", 2), ("881002", "银行", 2)],
        )
        con.executemany(
            "INSERT INTO board_member(board_code, stock) VALUES(?,?)",
            [
                ("881001", "600001"),
                ("881001", "000001"),
                ("881001", "920001"),  # 北交所：应进 stock_amv，不进板块/大盘求和
                ("881002", "600002"),
                ("881002", "300001"),
            ],
        )
        con.execute("INSERT INTO concept(code, name) VALUES('885001', '算力概念')")
        con.executemany(
            "INSERT INTO concept_member(concept_code, stock) VALUES(?,?)",
            [("885001", "600001"), ("885001", "300001")],
        )
        con.commit()
    finally:
        con.close()

    # 2. track_pool.db：n_days 交易日不复权日线 + float_anchor
    start = dt.date(2026, 1, 5)
    dates_iso: List[str] = []
    cur_d = start
    while len(dates_iso) < n_days:
        if cur_d.weekday() < 5:
            dates_iso.append(cur_d.strftime("%Y-%m-%d"))
        cur_d += dt.timedelta(days=1)

    stocks_meta = [
        ("600001.SH", "600001", 20.0, 1.0e8, 0.015),
        ("000001.SZ", "000001", 12.0, 2.0e8, 0.010),
        ("600002.SH", "600002", 8.0, 3.0e8, 0.008),
        ("300001.SZ", "300001", 35.0, 0.8e8, 0.025),
        ("920001.BJ", "920001", 15.0, 0.5e8, 0.040),
    ]

    track_db = data_dir / "track_pool.db"
    con = sqlite3.connect(str(track_db))
    try:
        con.executescript(
            """
            CREATE TABLE kline (
              ts_code TEXT NOT NULL, trade_date TEXT NOT NULL,
              open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL,
              PRIMARY KEY (ts_code, trade_date)
            );
            CREATE TABLE float_anchor (
              code TEXT PRIMARY KEY, float_shares REAL NOT NULL,
              total_shares REAL, free_float_shares REAL, updated_at TEXT
            );
            """
        )
        k_rows = []
        for idx, d_iso in enumerate(dates_iso):
            d8 = d_iso.replace("-", "")
            for ts_code, _c6, base_c, sh, base_tr in stocks_meta:
                # 制造先缓跌后放量上涨的走势，确保触发双轨确认
                drift = -0.004 * idx if idx < 12 else (0.025 * (idx - 11))
                close = round(base_c * (1.0 + drift), 4)
                tr = base_tr * (1.0 + 0.3 * math.sin(idx * 0.5))
                vol_shares = round(sh * tr, 2)
                k_rows.append((ts_code, d8, close, close * 1.01, close * 0.99, close, vol_shares, close * vol_shares))
        con.executemany(
            "INSERT INTO kline(ts_code,trade_date,open,high,low,close,vol,amount) VALUES(?,?,?,?,?,?,?,?)",
            k_rows,
        )
        con.executemany(
            "INSERT INTO float_anchor(code,float_shares,total_shares,free_float_shares,updated_at) VALUES(?,?,?,?,?)",
            [(c6, sh, sh * 1.2, sh * 0.9, "2026-02-20T15:00:00+08:00") for (_ts, c6, _c, sh, _tr) in stocks_meta],
        )
        con.commit()
    finally:
        con.close()

    return data_dir, panel_dir, dates_iso


# ---------------------------------------------------------------- 1. 核心公式精确性
def test_v9_scalar_formula_exact_parity() -> None:
    sh = 1.0e8
    close1, vol1 = 10.0, 2.0e6  # tr = 2%
    al1, ps1, c1 = step_one_day_scalar(None, None, close1, vol1, sh)

    decay = 0.5 ** (1.0 / H)
    exp_al1 = min(max(INIT_RATIO * sh * decay + (vol1 / sh) ** P * (sh - INIT_RATIO * sh), 0.0), sh)
    assert al1 is not None and abs(al1 - exp_al1) < 1e-9
    assert ps1 == sh
    assert c1 is not None and abs(c1 - close1 * exp_al1) < 1e-6

    # 第 2 日停牌冻结：alive / prev_sh 不变，contrib = None
    al2, ps2, c2 = step_one_day_scalar(al1, ps1, 0.0, 0.0, sh)
    assert al2 == al1
    assert ps2 == ps1
    assert c2 is None

    # 第 3 日超高换手（tr = 150% > 1.0）有界裁剪：alive <= sh
    al3, ps3, c3 = step_one_day_scalar(al2, ps2, 12.0, 1.5e8, sh)
    assert al3 is not None and 0.0 <= al3 <= sh
    assert ps3 == sh
    assert c3 is not None and abs(c3 - 12.0 * al3) < 1e-6


def test_bj_exclusion_and_l2_share_sum() -> None:
    assert is_bj("920001") and is_bj("430001") and is_bj("830001") and is_bj("870001")
    assert not is_bj("600001") and is_hs_a("600001") and is_hs_a("300001")

    res = run_v9_recursion(
        dates=["2026-01-05", "2026-01-06"],
        stocks=["600001", "600002", "920001"],
        kline_by_date={
            "2026-01-05": {"600001": (10.0, 1e6), "600002": (20.0, 2e6), "920001": (50.0, 5e6)},
            "2026-01-06": {"600001": (10.5, 1.2e6), "600002": (19.5, 1.8e6), "920001": (55.0, 6e6)},
        },
        float_shares={"600001": 1e8, "600002": 1e8, "920001": 1e8},
        boards={"L2": {"881001": ("甲", ["600001", "920001"]), "881002": ("乙", ["600002"])}},
    )
    # 920001 保留在 stock_amv 中
    bj_rows = [r for r in res["stock_amv"] if r[1] == "920001"]
    assert len(bj_rows) == 2 and all(r[2] is not None and r[2] > 0 for r in bj_rows)

    # 920001 不计入 daily_total 和 sector_daily
    stock_day1 = {r[1]: r[2] for r in res["stock_amv"] if r[0] == "2026-01-05"}
    total_day1 = dict(res["daily_total"])["2026-01-05"]
    assert abs(total_day1 - (stock_day1["600001"] + stock_day1["600002"])) < 1e-6

    # L2 share 之和恒等于 1.0
    l2_day2 = [r for r in res["sector_daily"] if r[0] == "2026-01-06" and r[1] == "L2"]
    assert abs(sum(r[5] for r in l2_day2) - 1.0) < 1e-12
    # stock_top 中绝不出现北交所（tuple: date, sector_code, stock_code, stock_name, amt, contrib, rank）
    assert all(r[2] != "920001" for r in res["stock_top"])


# ---------------------------------------------------------------- 2. 增量续算与全量完全一致
def test_incremental_matches_full_exactly(tmp_path: Path) -> None:
    data_dir, panel_dir, dates = _make_synth_workspace(tmp_path, n_days=28)
    split_day = dates[21]  # 前 22 天冷启，后 6 天增量续算

    # 路径 A：先跑到 split_day，再增量续算到末尾
    res1 = build_amv_db(data_dir, panel_dir, full=True, asof=split_day, log=lambda _m: None)
    assert res1["mode"] == "full" and res1["latest_date"] == split_day

    res2 = build_amv_db(data_dir, panel_dir, full=False, log=lambda _m: None)
    assert res2["mode"] == "incremental" and res2["latest_date"] == dates[-1]
    assert res2["dates_processed"] == len(dates) - 22

    # 读出增量版全部结果
    con = sqlite3.connect(str(data_dir / "amv_board.db"))
    try:
        inc_total = dict(con.execute("SELECT date, total FROM daily_total").fetchall())
        inc_sector = {
            (r[0], r[1], r[2]): r[4:]
            for r in con.execute("SELECT date,level,code,name,amv,share,rank,d1,d5,d20 FROM sector_daily")
        }
        inc_stock = {
            (r[0], r[1]): r[2]
            for r in con.execute("SELECT date, stock, amv FROM stock_amv")
        }
        inc_flow = {
            (r[0], r[1]): r[2]
            for r in con.execute("SELECT date, board_code, close FROM board_flow")
        }
    finally:
        con.close()

    # 路径 B：在另一目录一次性全量跑完 28 天
    full_dir = tmp_path / "full_copy"
    data_dir_b, panel_dir_b, _ = _make_synth_workspace(full_dir, n_days=28)
    build_amv_db(data_dir_b, panel_dir_b, full=True, log=lambda _m: None)

    con_b = sqlite3.connect(str(data_dir_b / "amv_board.db"))
    try:
        full_total = dict(con_b.execute("SELECT date, total FROM daily_total").fetchall())
        full_sector = {
            (r[0], r[1], r[2]): r[4:]
            for r in con_b.execute("SELECT date,level,code,name,amv,share,rank,d1,d5,d20 FROM sector_daily")
        }
        full_stock = {
            (r[0], r[1]): r[2]
            for r in con_b.execute("SELECT date, stock, amv FROM stock_amv")
        }
        full_flow = {
            (r[0], r[1]): r[2]
            for r in con_b.execute("SELECT date, board_code, close FROM board_flow")
        }
    finally:
        con_b.close()

    assert set(inc_total.keys()) == set(full_total.keys())
    for d in full_total:
        assert abs(inc_total[d] - full_total[d]) < 1e-6

    assert set(inc_sector.keys()) == set(full_sector.keys())
    for k, f_vals in full_sector.items():
        i_vals = inc_sector[k]
        # amv, share, rank, d1, d5, d20
        assert abs(i_vals[0] - f_vals[0]) < 1e-6
        assert abs(i_vals[1] - f_vals[1]) < 1e-12
        assert i_vals[2] == f_vals[2]
        for idx in (3, 4, 5):
            if f_vals[idx] is None:
                assert i_vals[idx] is None
            else:
                assert i_vals[idx] is not None and abs(i_vals[idx] - f_vals[idx]) < 1e-12

    for k, fv in full_stock.items():
        assert abs(inc_stock[k] - fv) < 1e-6

    for k, fc in full_flow.items():
        assert abs(inc_flow[k] - fc) < 1e-4


# ---------------------------------------------------------------- 3. 端到端流水线 + amv 插件口径识别
def test_amv_engine_e2e_and_plugin_caliber(tmp_path: Path) -> None:
    data_dir, panel_dir, dates = _make_synth_workspace(tmp_path, n_days=30)

    # 提供本地 index_880008_series.json 验证 all_a_latest 离线可导出
    series_880008 = [
        {"date": d, "close": round(1000.0 + i * 5.0, 2), "amount": 1.2e12}
        for i, d in enumerate(dates)
    ]
    (panel_dir / "index_880008_series.json").write_text(
        json.dumps({"series": series_880008}, ensure_ascii=False), encoding="utf-8"
    )

    rc = amv_engine_main([
        "--data-dir", str(data_dir),
        "--panel-dir", str(panel_dir),
        "--total-asset", "1000000",
    ])
    assert rc == 0

    for fname in (
        "sector_temp_latest.json",
        "amv_regime_latest.json",
        "amv_breadth_latest.json",
        "position_cap_latest.json",
        "all_a_latest.json",
    ):
        p = panel_dir / fname
        assert p.is_file(), f"缺少产物 {fname}"

    regime = json.loads((panel_dir / "amv_regime_latest.json").read_text(encoding="utf-8"))
    assert regime["date"] == dates[-1]
    assert regime["state"] in ("多", "空")
    assert regime["amv"] > 0 and regime["ma10"] > 0

    breadth = json.loads((panel_dir / "amv_breadth_latest.json").read_text(encoding="utf-8"))
    assert breadth["date"] == dates[-1]
    assert breadth["market"]["valid"] == 4  # 4 只沪深 A（剔除 920001）
    assert 0.0 <= breadth["market"]["ratio"] <= 1.0

    cap = json.loads((panel_dir / "position_cap_latest.json").read_text(encoding="utf-8"))
    assert cap["trade_date"] == dates[-1]
    assert 0.0 <= cap["final_pct"] <= 100.0
    assert cap["cap_amount"] == round(1000000.0 * cap["final_pct"] / 100.0, 2)

    all_a = json.loads((panel_dir / "all_a_latest.json").read_text(encoding="utf-8"))
    assert all_a["code"] == "880008" and all_a["date"] == dates[-1] and all_a["state"] == "多"

    # 验证 app/plugins/amv/backend.py::build_caliber 识别为真实 AMV v9 口径（is_amv=True, message=None）
    from app.plugins.amv import backend as amv_backend

    amv_db = data_dir / "amv_board.db"

    class _FakeCtx:
        def db_read(self, name: str):
            assert name == "amv_board.db"
            return sqlite3.connect(f"file:{amv_db.as_posix()}?mode=ro", uri=True)

    cal = amv_backend.build_caliber(_FakeCtx())
    assert cal["ok"] is True
    assert cal["is_amv"] is True
    assert cal["message"] is None
    assert "v9" in str(cal["engine"]).lower()

    daily = amv_backend.build_daily(_FakeCtx(), days=30)
    assert daily["days"] == 30 and daily["dates"][-1] == dates[-1]

    # 验证 sector 插件直接读取生成的 amv_board.db（sector_meta / board_flow / stock_top / daily_total）零 SQL 报错
    from app.plugins.sector import backend as sector_backend

    import importlib

    class _FakeSectorCtx:
        def db_read(self, name: str):
            p = data_dir / name
            con = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            return con

        def lib(self, name: str):
            return importlib.import_module("app.lib." + name)

    man = sector_backend.build_manifest(_FakeSectorCtx())
    assert man and man.get("latest") == dates[-1]
    tree = sector_backend.build_tree(_FakeSectorCtx())
    assert tree
    rank = sector_backend.build_rank(_FakeSectorCtx(), date=dates[-1], level="L2", period=1)
    assert rank and len(rank.get("rows") or []) == 2
    bf = sector_backend.build_board_flow(_FakeSectorCtx(), date=dates[-1], period=1, level="L2")
    assert bf and bf.get("date") == dates[-1]


# ---------------------------------------------------------------- 4. 生产库防误覆盖护栏
def test_production_db_full_guard(tmp_path: Path) -> None:
    data_dir, panel_dir, _dates = _make_synth_workspace(tmp_path, n_days=15)
    amv_db = data_dir / "amv_board.db"
    con = sqlite3.connect(str(amv_db))
    try:
        con.execute("CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT)")
        con.execute("INSERT INTO store_meta(key, value) VALUES('init_date', '2006-01-04')")
        con.execute("INSERT INTO store_meta(key, value) VALUES('engine', 'v9 私有生产库')")
        con.commit()
    finally:
        con.close()

    with pytest.raises(RuntimeError, match="拒绝执行 --full"):
        build_amv_db(data_dir, panel_dir, full=True, force_full=False, log=lambda _m: None)

    # 显式 --force-full 允许重建
    res = build_amv_db(data_dir, panel_dir, full=True, force_full=True, log=lambda _m: None)
    assert res["ok"] is True and res["mode"] == "full"


# ---------------------------------------------------------------- 5. build_kline 单元测试（mock eltdx）
def test_build_kline_mocked_eltdx_units_and_sentiment_safe(tmp_path: Path) -> None:
    assert full_code_to_ts_code("sh600000") == "600000.SH"
    assert full_code_to_ts_code("sz000001") == "000001.SZ"
    assert full_code_to_ts_code("bj920001") == "920001.BJ"

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    track_db = data_dir / "track_pool.db"

    # 预先写入一条 sentiment 记录，确认 build_kline 绝不触碰它
    con = sqlite3.connect(str(track_db))
    try:
        con.execute("CREATE TABLE sentiment (trade_date TEXT, ts TEXT, zt_total INTEGER)")
        con.execute("INSERT INTO sentiment VALUES('20260201', 'close', 88)")
        con.commit()
    finally:
        con.close()

    class _FakeBar:
        def __init__(self, d: dt.date, close: float, lots: float, amt: float):
            self.time = dt.datetime(d.year, d.month, d.day, 15, 0)
            self.open = close
            self.high = close * 1.02
            self.low = close * 0.98
            self.close = close
            self.volume_lots = lots
            self.amount = amt

    class _FakeClient:
        class codes:
            @staticmethod
            def latest_stock_list():
                return [
                    types.SimpleNamespace(category="a_share", code="600000", name="浦发银行", full_code="sh600000"),
                    types.SimpleNamespace(category="a_share", code="920001", name="北交样例", full_code="bj920001"),
                ]

        class bars:
            @staticmethod
            def get(full_codes, period="day", count=15):
                d = dt.date(2026, 2, 2)
                return {
                    fc: types.SimpleNamespace(bars=[_FakeBar(d, 10.5, 1234.0, 1295700.0)])
                    for fc in full_codes
                }

        class helpers:
            @staticmethod
            def daily_share_capital():
                return types.SimpleNamespace(
                    rows=[
                        types.SimpleNamespace(
                            full_code="sh600000",
                            circulating_shares=29352176600.0,
                            free_float_shares=15000000000.0,
                            total_shares=29352176600.0,
                        ),
                        types.SimpleNamespace(
                            full_code="bj920001",
                            circulating_shares=50000000.0,
                            free_float_shares=40000000.0,
                            total_shares=80000000.0,
                        ),
                    ]
                )

        def close(self) -> None:
            pass

    res = build_kline_db(
        data_dir,
        days=5,
        client_factory=_FakeClient,
        log=lambda _m: None,
    )
    assert res["ok"] is True
    assert res["bars_written"] == 2
    assert res["float_written"] == 2

    con = sqlite3.connect(str(track_db))
    try:
        rows = dict(con.execute("SELECT ts_code, vol FROM kline WHERE trade_date='20260202'").fetchall())
        assert rows["600000.SH"] == pytest.approx(123400.0)  # 1234 手 * 100 = 123400 股
        assert rows["920001.BJ"] == pytest.approx(123400.0)
        anchors = dict(con.execute("SELECT code, float_shares FROM float_anchor").fetchall())
        assert anchors["600000"] == pytest.approx(29352176600.0)
        assert anchors["920001"] == pytest.approx(50000000.0)
        # sentiment 完好无损
        senti = con.execute("SELECT zt_total FROM sentiment WHERE trade_date='20260201'").fetchone()
        assert senti == (88,)
    finally:
        con.close()


# ---------------------------------------------------------------- 6. daily_update --dry-run
def test_daily_update_dry_run_empty_dir(tmp_path: Path) -> None:
    data_dir = tmp_path / "empty_data"
    rc = daily_update_main([
        "--data-dir", str(data_dir),
        "--board-source", "eltdx",
        "--skip", "sector",
        "--with-daxiao",
        "--with-mainline",
        "--dry-run",
    ])
    assert rc == 0
    assert not data_dir.exists()


# ---------------------------------------------------------------- 7. 纯标准库导入卫生检查
def test_pure_stdlib_top_level_imports() -> None:
    targets = [
        ROOT / "tools" / "amv" / "__init__.py",
        ROOT / "tools" / "amv" / "core.py",
        ROOT / "tools" / "amv" / "store.py",
        ROOT / "tools" / "amv" / "exports.py",
        ROOT / "tools" / "amv_engine.py",
        ROOT / "tools" / "data_sources" / "build_kline.py",
        ROOT / "tools" / "daily_update.py",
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
