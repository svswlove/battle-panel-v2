# -*- coding: utf-8 -*-
"""Phase 4 公开能力单测：0AMV 主线雷达 v3 完整开源版、社区公开选股替代引擎、一键前台启动器与纯标准库卫生。"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from tools.amv.store import build_amv_db
from tools.mainline import contract as ml_contract
from tools.mainline_v3 import _validate_out_path, run_mainline_v3
from tools.selection_engine import (
    DISCLAIMER,
    build_selection_snapshot,
    compute_brick_series,
    evaluate_stock_signals,
)
from tools import selection_public_core as pub_core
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


# ---------------------------------------------------------------- 2. 公用版经典规则选股引擎 & selection 插件消费
def test_selection_engine_community_formulas_and_plugin(tmp_path: Path) -> None:
    # 构造 150 根满足公用版经典 B1 的多头序列（缩量回踩、J<16、阳线转强）
    start = dt.date(2025, 5, 1)
    dates8: List[str] = []
    cur = start
    while len(dates8) < 150:
        if cur.weekday() < 5:
            dates8.append(cur.strftime("%Y%m%d"))
        cur += dt.timedelta(days=1)

    bars_b1: List[Tuple[str, float, float, float, float, float]] = []
    p = 10.0
    for i, d8 in enumerate(dates8):
        if i < 130:
            p = round(p * 1.0035, 4)
            bars_b1.append((d8, p * 0.992, p * 1.022, p * 0.985, p, 8.0e6))
        elif i < 142:
            # 放量温和推高，使近 20 日 ATR/振幅与换手均通过非死鱼门
            p = round(p * 1.012, 4)
            bars_b1.append((d8, p * 0.988, p * 1.028, p * 0.982, p, 10.0e6))
        elif i < 149:
            # 缩量温和回踩压低 J，无砸盘长阴
            p = round(p * 0.986, 4)
            bars_b1.append((d8, p * 1.006, p * 1.018, p * 0.986, p, 4.5e6))
        else:
            # 末日缩量小阳转强，触发 v7 B1_Y（且 B1 三形态严格互斥）
            p = round(p * 1.005, 4)
            bars_b1.append((d8, p * 0.994, p * 1.012, p * 0.990, p, 3.8e6))

    ev = evaluate_stock_signals(bars_b1, code="600001.SH", float_shares=500_000_000.0)
    assert ev is not None
    b1_hits = [s for s in ev["sigs"] if s in ("B1_Y", "B1_W", "TOP_RES", "B1_Q")]
    assert len(b1_hits) == 1, f"B1 四形态须严格互斥且命中 1 项，实际：{ev['sigs']}"
    assert ev["j"] is not None and ev["j"] < 16.0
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
        con.execute("INSERT INTO float_anchor VALUES('600001', 500000000.0)")
        con.commit()
    finally:
        con.close()

    doc = build_selection_snapshot(data_dir, panel_dir, log=lambda _m: None)
    assert (panel_dir / "selection_latest.json").is_file()
    assert doc["meta"]["formula_tier"] == "public_classic"
    assert doc["meta"]["disclaimer"] == DISCLAIMER
    assert doc["stats"]["hits"] >= 1

    # 验证 --slot public_classic 独立落盘到 out_dir/selection/slot_public_classic.json，不碰 selection_latest.json
    out_dir = tmp_path / "panel_v2"
    doc_pub = build_selection_snapshot(data_dir, panel_dir, out_dir=out_dir, slot="public_classic", log=lambda _m: None)
    assert (out_dir / "selection" / "slot_public_classic.json").is_file()
    assert doc_pub["meta"]["slot_id"] == "public_classic"
    assert doc_pub["stats"]["hits"] >= 1

    # 验证自定义 Python 插槽：写入 formulas/my_custom.py 并通过 --slot my_custom 运行
    fdir = out_dir / "selection" / "formulas"
    fdir.mkdir(parents=True, exist_ok=True)
    (fdir / "my_custom.py").write_text(
        'SLOT_META = {"name": "测试自定义", "desc": "单测公式", "groups": [("自定义组", ("CUST_BUY",))], "sig_meta": {"CUST_BUY": ("自", "y", "测试命中")}}\n'
        'def evaluate(bars, ctx):\n'
        '    return {"sigs": ["CUST_BUY"], "hint": "单测触发"} if len(bars) >= 30 else []\n',
        encoding="utf-8",
    )
    doc_cust = build_selection_snapshot(data_dir, panel_dir, out_dir=out_dir, slot="my_custom", log=lambda _m: None)
    assert (out_dir / "selection" / "slot_my_custom.json").is_file()
    assert doc_cust["meta"]["formula_tier"] == "custom_python:my_custom"
    assert doc_cust["meta"]["slot_name"] == "测试自定义"
    assert doc_cust["stats"]["hits"] == 1
    assert doc_cust["groups"][0]["key"] == "自定义组"
    assert doc_cust["groups"][0]["rows"][0]["sig"] == "CUST_BUY"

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

    # 确认公开源码绝不引用私有外部模块名
    for rel in ("selection_engine.py", "selection_public_core.py"):
        src_text = (ROOT / "tools" / rel).read_text(encoding="utf-8")
        assert "buy_signal" not in src_text
        assert "perfect_chart" not in src_text


def test_selection_public_brick_matches_frontend_no_green_brick() -> None:
    """回归锁：砖形图使用标准 VAR1A..VAR6A 公式，杜绝绿砖误选，且 B1/单针/砖形图严格同日互斥。"""
    # 1. 手算验证 SMA(4,1) 与标准砖型图单调性
    got_sma = pub_core.SMA([10.0, 20.0, 30.0, 40.0], 4, 1)
    assert [round(x, 6) for x in got_sma] == [10.0, 12.5, 16.875, 22.65625]

    # 2. 复现「连跌弱反抽」场景（旧 MA3 代理会误判翻红，标准砖型图仍为绿砖，绝不触发 ZHU_P）
    n = 140
    start = dt.date(2025, 6, 2)
    dates8: List[str] = []
    cur = start
    while len(dates8) < n:
        if cur.weekday() < 5:
            dates8.append(cur.strftime("%Y%m%d"))
        cur += dt.timedelta(days=1)

    bars_green: List[Tuple[str, float, float, float, float, float]] = []
    p = 12.0
    for i, d8 in enumerate(dates8):
        if i < n - 6:
            p = round(p * 1.004, 4)
            bars_green.append((d8, p * 0.995, p * 1.015, p * 0.99, p, 2.0e6))
        else:
            # 末 6 日阶梯下行（模拟 300721 / 002638 / 300613 绿砖下行段）
            drops = [0.985, 0.975, 0.965, 0.965, 0.960, 0.995]
            p = round(p * drops[i - (n - 6)], 4)
            bars_green.append((d8, p * 1.005, p * 1.015, p * 0.985, p, 1.5e6))

    hs = [b[2] for b in bars_green]
    ls = [b[3] for b in bars_green]
    cs = [b[4] for b in bars_green]
    bk = compute_brick_series(hs, ls, cs)
    assert bk[-1] < bk[-2], f"末日应为绿砖，实际 bk[-2]={bk[-2]:.2f}, bk[-1]={bk[-1]:.2f}"
    ev_g = evaluate_stock_signals(bars_green, code="300721.SZ", float_shares=200_000_000.0)
    assert ev_g is None or not any(s in ev_g["sigs"] for s in ("ZHU_P", "ZHU_O", "ZHU_W"))

    # 3. 随机序列验证同日去重（B1<=1、单针<=1、砖形图<=1）与全三档砖形图 0 绿砖
    import random
    rnd = random.Random(7)
    o, h, l, c, v = [], [], [], [], []
    px = 10.0
    for i in range(180):
        px *= (1.0 + rnd.uniform(-0.03, 0.035) + 0.002 * ((i % 21) - 10) / 10.0)
        op = px * (1.0 + rnd.uniform(-0.01, 0.01))
        cl = px
        hi = max(op, cl) * (1.0 + rnd.uniform(0.002, 0.018))
        lo = min(op, cl) * (1.0 - rnd.uniform(0.002, 0.018))
        o.append(op); h.append(hi); l.append(lo); c.append(cl); v.append(1e6 * (1.0 + rnd.random()))
    B = pub_core.base_vars(o, h, l, c, v)
    zhu = pub_core.compute_brick(o, h, l, c, v, B)
    for i in range(4, len(c)):
        if zhu["ZHU_P"][i] or zhu["ZHU_O"][i] or zhu["ZHU_W"][i]:
            assert zhu["BRICK"][i] > zhu["BRICK"][i - 1], "砖形图任何一档触发时必为真红砖"
    sigs, _ns, _nl, _B = pub_core.eval_stock_last(o, h, l, c, v, [100.0] * len(c))
    assert sum(1 for k in ("B1_Y", "B1_W", "TOP_RES", "B1_Q") if k in sigs) <= 1
    assert sum(1 for k in ("A_GOLD", "B_WHITE") if k in sigs) <= 1
    assert sum(1 for k in ("ZHU_P", "ZHU_O", "ZHU_W") if k in sigs) <= 1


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
        ROOT / "tools" / "selection_public_core.py",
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


# ---------------------------------------------------------------- 3.5 selection_engine --live 漏快照跳过（2026-12-19 修）
def test_selection_engine_live_skips_missing_snapshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--live 下实时快照缺失的标的一律 continue 跳过，绝不拿昨收 bars 冒充今日信号；meta 记录 live_skipped。"""
    from tools import selection_engine as se

    data_dir, panel_dir = tmp_path / "data", tmp_path / "data" / "panel"
    panel_dir.mkdir(parents=True, exist_ok=True)
    dates8: List[str] = []
    cur, back = dt.date(2026, 12, 18), 0
    while len(dates8) < 30:
        d = cur - dt.timedelta(days=back)
        if d.weekday() < 5:
            dates8.append(d.strftime("%Y%m%d"))
        back += 1
    dates8.reverse()
    con = sqlite3.connect(str(data_dir / "track_pool.db"))
    try:
        con.executescript(
            """
            CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL);
            CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL);
            """
        )
        for ts in ("600001.SH", "600002.SH"):
            con.executemany("INSERT INTO kline VALUES(?,?,?,?,?,?,?,?)", [(ts, d8, 9.9, 10.1, 9.8, 10.0, 1e6, 1e7) for d8 in dates8])
            con.execute("INSERT INTO float_anchor VALUES(?, 500000000.0)", (ts.split(".")[0],))
        con.commit()
    finally:
        con.close()

    seen_eval: List[str] = []

    def _fake_eval(bars, *, code="", **kw):
        seen_eval.append(code)
        closes = [float(b[4]) for b in bars]
        return se._pack_eval_result(
            dates=[str(b[0]) for b in bars], highs=[float(b[2]) for b in bars], lows=[float(b[3]) for b in bars],
            closes=closes, closes_raw=closes, vols=[float(b[5]) for b in bars], sigs=["B1_Y"],
            nd_short=50.0, nd_long=80.0, st_now=9.0, j_now=20.0, sig_to_group=se._SIG_TO_GROUP,
        )

    live_map: Dict[str, Tuple[Any, ...]] = {}
    monkeypatch.setattr(se, "today_d8", lambda: "20261219")
    monkeypatch.setattr(se, "_fetch_live_bars_map", lambda codes, log=print: dict(live_map))
    monkeypatch.setattr(se, "evaluate_stock_signals", _fake_eval)

    # 1) 只有 600001 有实时快照 → 600002 必须跳过，不得拿昨收 bars 产出今日信号
    live_map.clear()
    live_map["600001.SH"] = ("20261219", 9.9, 10.3, 9.8, 10.2, 2e6, 10.2)
    seen_eval.clear()
    doc = build_selection_snapshot(data_dir, panel_dir, live=True, log=lambda _m: None)
    assert doc["meta"]["mode"] == "intraday"
    assert doc["meta"]["live_skipped"] == 1
    assert seen_eval == ["600001.SH"]
    assert doc["stats"]["hits"] == 1
    dumped = json.dumps(doc, ensure_ascii=False)
    assert "600002.SH" not in dumped, "漏快照标的不得混入任何分组/行"
    assert "600001.SH" in dumped

    # 2) 全池无实时快照 → 全部跳过，hits=0，日志明确提示（不静默回落昨收）
    live_map.clear()
    seen_eval.clear()
    logs: List[str] = []
    doc2 = build_selection_snapshot(data_dir, panel_dir, live=True, log=logs.append)
    assert doc2["meta"]["live_skipped"] == 2
    assert seen_eval == []
    assert doc2["stats"]["hits"] == 0
    assert all(len(g.get("rows") or []) == 0 for g in doc2["groups"])
    assert any("实时快照缺失" in m for m in logs)
