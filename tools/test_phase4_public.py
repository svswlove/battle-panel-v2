# -*- coding: utf-8 -*-
"""Phase 4 公开能力单测：0AMV 主线雷达 v3 完整开源版、社区公开选股替代引擎、一键前台启动器与纯标准库卫生。"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Dict, List, Tuple

import pytest

from tools.amv.store import build_amv_db
from tools.mainline import contract as ml_contract
from tools.mainline_v3 import _validate_out_path, run_mainline_v3
from tools.selection_engine import (
    DISCLAIMER,
    build_selection_snapshot,
    evaluate_stock_signals,
)
from tools.start_panel import (
    is_cn_trading_window,
    main as start_panel_main,
    refresh_light_snapshots,
    should_trigger_daily,
)

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- 1. 0AMV 主线雷达 v3 完整开源版
def test_mainline_v3_guard_and_engine(tmp_path: Path) -> None:
    # P0 护栏：严禁覆盖 amv_mainline_latest.json
    with pytest.raises(ValueError, match="amv_mainline_latest.json"):
        _validate_out_path(str(tmp_path / "amv_mainline_latest.json"), tmp_path)

    has_np_pd = bool(importlib.util.find_spec("numpy") and importlib.util.find_spec("pandas"))
    if not has_np_pd:
        with pytest.raises(RuntimeError, match="numpy"):
            run_mainline_v3(tmp_path, out_path=tmp_path / "v3.json", no_write=True)
        return

    # 构造 40 天合成库验证完整 v3 引擎运行与契约校验
    from tools.test_amv_engine_public import _make_synth_workspace

    data_dir, panel_dir, _dates = _make_synth_workspace(tmp_path, n_days=40)
    build_amv_db(data_dir, panel_dir, full=True, log=lambda _m: None)
    out_file = panel_dir / "amv_mainline_v3_latest.json"

    doc = run_mainline_v3(data_dir, out_path=out_file, lookback=35, no_write=False)
    assert out_file.is_file()
    errs = ml_contract.validate_v3_payload(doc)
    assert errs == [], f"v3 契约校验失败：{errs}"
    assert doc["meta"]["document_type"] == "amv_mainline_v3"
    assert len(doc["by_code"]) >= 2


# ---------------------------------------------------------------- 2. 社区公开替代选股公式 & selection 插件消费
def test_selection_engine_community_formulas_and_plugin(tmp_path: Path) -> None:
    # 构造 130 根满足 白线 > 黄线 的多头序列，并在末日制造缩量超卖 B1 + 长下影单针
    start = dt.date(2025, 6, 2)
    dates8: List[str] = []
    cur = start
    while len(dates8) < 130:
        if cur.weekday() < 5:
            dates8.append(cur.strftime("%Y%m%d"))
        cur += dt.timedelta(days=1)

    bars_b1: List[Tuple[str, float, float, float, float, float]] = []
    p = 10.0
    for i, d8 in enumerate(dates8):
        if i < 123:
            p = round(p * 1.003, 4)
            bars_b1.append((d8, p * 0.995, p * 1.01, p * 0.99, p, 2.0e6))
        elif i < 129:
            # 连续温和回落压低 KDJ.J
            p = round(p * 0.985, 4)
            bars_b1.append((d8, p * 1.005, p * 1.01, p * 0.99, p, 1.8e6))
        else:
            # 末日缩量小阴，触发社区公开 B1
            p = round(p * 0.992, 4)
            bars_b1.append((d8, p * 1.002, p * 1.005, p * 0.995, p, 0.9e6))

    ev = evaluate_stock_signals(bars_b1)
    assert ev is not None
    assert "B1" in ev["sigs"]
    assert ev["j"] <= 12.0
    assert ev["zg_clean"] is True

    # 端到端写库 + build_selection_snapshot + selection 插件读取
    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    data_dir.mkdir(parents=True, exist_ok=True)
    panel_dir.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(str(data_dir / "track_pool.db"))
    try:
        con.executescript(
            """
            CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL);
            CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL);
            """
        )
        con.executemany(
            "INSERT INTO kline VALUES(?,?,?,?,?,?,?,?)",
            [("600001.SH", d8, o, h, l, c, v, c * v) for (d8, o, h, l, c, v) in bars_b1],
        )
        con.execute("INSERT INTO float_anchor VALUES('600001', 100000000.0)")
        con.commit()
    finally:
        con.close()

    doc = build_selection_snapshot(data_dir, panel_dir, log=lambda _m: None)
    assert (panel_dir / "selection_latest.json").is_file()
    assert doc["meta"]["formula_tier"] == "community_public"
    assert doc["meta"]["disclaimer"] == DISCLAIMER
    assert doc["stats"]["hits"] >= 1

    # 验证 selection 插件正常读取
    from app.plugins.selection import etf as sel_etf

    class _FakeSelCtx:
        def panel_json(self, name: str):
            p_file = panel_dir / f"{name}.json"
            if not p_file.is_file():
                raise FileNotFoundError(name)
            return json.loads(p_file.read_text(encoding="utf-8"))

        def db_read(self, name: str):
            raise FileNotFoundError(name)

    res = sel_etf.build_selection(_FakeSelCtx())
    assert res["date"] == doc["date"]
    assert res["stats"]["hits"] >= 1

    # 确认源码绝不引用私有 buy_signal
    src_text = (ROOT / "tools" / "selection_engine.py").read_text(encoding="utf-8")
    assert "buy_signal" not in src_text


# ---------------------------------------------------------------- 3. 一键开箱启动器 start_panel.py
def test_start_panel_dry_run_and_schedule_logic(tmp_path: Path) -> None:
    tz = dt.timezone(dt.timedelta(hours=8))
    assert is_cn_trading_window(dt.datetime(2026, 2, 16, 10, 0, tzinfo=tz)) is True
    assert is_cn_trading_window(dt.datetime(2026, 2, 16, 16, 0, tzinfo=tz)) is False
    assert is_cn_trading_window(dt.datetime(2026, 2, 15, 10, 0, tzinfo=tz)) is False  # 周日

    t_post = dt.datetime(2026, 2, 16, 16, 20, tzinfo=tz)
    assert should_trigger_daily(t_post, "16:15", "") is True
    assert should_trigger_daily(t_post, "16:15", "2026-02-16") is False  # 当日已跑去重
    assert should_trigger_daily(dt.datetime(2026, 2, 16, 15, 30, tzinfo=tz), "16:15", "") is False

    # --dry-run 不写盘、退出码 0
    demo_dir = tmp_path / "dry_demo"
    assert start_panel_main(["--demo", "--demo-dir", str(demo_dir), "--dry-run"]) == 0
    assert not demo_dir.exists()
    assert start_panel_main(["--ws", str(tmp_path), "--dry-run"]) == 0

    # refresh_light_snapshots 写出三份轻量快照
    panel_dir = tmp_path / "panel"
    refresh_light_snapshots(panel_dir, mode="live", now=t_post)
    for fn in ("dashboard.json", "alert_todo.json", "ops_status.json"):
        assert (panel_dir / fn).is_file()


# ---------------------------------------------------------------- 4. 纯标准库顶层导入卫生
def test_phase4_pure_stdlib_top_level_imports() -> None:
    targets = [
        ROOT / "tools" / "mainline_v3.py",
        ROOT / "tools" / "selection_engine.py",
        ROOT / "tools" / "start_panel.py",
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
