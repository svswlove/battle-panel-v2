# -*- coding: utf-8 -*-
"""公开版 v6 个股打分引擎与 Stock-DNA R3 契约测试（纯本地合成便携库，零外部依赖）。"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCORE_V6 = ROOT / "tools" / "stock_score_engine.py"
DNA_CORE = ROOT / "tools" / "score" / "stock_dna_core.py"
SCORE_CFG = ROOT / "tools" / "score" / "stock_score_config.json"


def test_public_score_v6_files_have_zero_private_paths() -> None:
    assert SCORE_V6.is_file()
    assert DNA_CORE.is_file()
    assert SCORE_CFG.is_file()
    for p in (SCORE_V6, DNA_CORE, SCORE_CFG):
        txt = p.read_text(encoding="utf-8")
        for bad in ("65442", "夏天-activity", "new_tdx"):
            assert bad not in txt, f"{p.name} 不得包含私有路径字样: {bad}"


def test_public_score_v6_runs_on_portable_schema_without_factor_table(tmp_path: Path) -> None:
    pytest.importorskip("numpy")
    pytest.importorskip("pandas")

    data_dir = tmp_path / "data"
    panel_dir = data_dir / "panel"
    out_dir = data_dir / "panel_v2" / "score"
    panel_dir.mkdir(parents=True, exist_ok=True)

    # 生成 80 个交易日与 35 只沪深 A 股（满足 MIN_XS=30 与 MIN_BARS=60）
    days: list[str] = []
    d = date(2026, 6, 1)
    while len(days) < 80:
        if d.weekday() < 5:
            days.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    asof_iso = f"{days[-1][:4]}-{days[-1][4:6]}-{days[-1][6:8]}"
    codes6 = ["000001"] + [f"600{i:03d}" for i in range(1, 35)]

    # 1) ths_board.db
    c_ths = sqlite3.connect(str(data_dir / "ths_board.db"))
    c_ths.execute("CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER)")
    c_ths.execute("CREATE TABLE board_member (board_code TEXT, stock TEXT)")
    c_ths.execute("INSERT INTO board VALUES ('881101.TI', '半导体', 2)")
    c_ths.execute("INSERT INTO board VALUES ('881102.TI', '软件服务', 2)")
    for idx, c6 in enumerate(codes6):
        b = "881101.TI" if idx % 2 == 0 else "881102.TI"
        c_ths.execute("INSERT INTO board_member VALUES (?, ?)", (b, c6))
    c_ths.commit()
    c_ths.close()

    # 2) track_pool.db（严格模拟便携 build_kline.py 结构：无 factor 表，float_anchor 使用 code 列）
    c_tr = sqlite3.connect(str(data_dir / "track_pool.db"))
    c_tr.execute(
        "CREATE TABLE kline (ts_code TEXT, trade_date TEXT, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY(ts_code, trade_date))"
    )
    c_tr.execute("CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL)")
    c_tr.execute("CREATE TABLE float_shares_events (code TEXT, ex_date TEXT, float_shares REAL)")
    k_rows = []
    for idx, c6 in enumerate(codes6):
        ts = f"{c6}.SZ" if c6.startswith(("00", "30")) else f"{c6}.SH"
        c_tr.execute("INSERT INTO float_anchor VALUES (?, ?)", (c6, 8e8 + idx * 5e7))
        px = 10.0 + idx * 0.4
        for j, d8 in enumerate(days):
            px = max(2.0, px * (1.0 + (0.004 if (j + idx) % 3 != 0 else -0.002)))
            k_rows.append((ts, d8, px * 0.99, px * 1.02, px * 0.98, px, 2e6 + j * 1e4, px * 2e6))
    c_tr.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", k_rows)
    c_tr.commit()
    c_tr.close()

    # 3) amv_board.db
    c_amv = sqlite3.connect(str(data_dir / "amv_board.db"))
    c_amv.execute("CREATE TABLE daily_total (date TEXT PRIMARY KEY, total_amv REAL)")
    c_amv.execute("CREATE TABLE stock_amv (date TEXT, stock TEXT, amv REAL)")
    c_amv.execute("CREATE TABLE board_flow (board_code TEXT, date TEXT, pct REAL)")
    for j, d8 in enumerate(days[-25:]):
        iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        c_amv.execute("INSERT INTO daily_total VALUES (?, ?)", (iso, 1e12))
        c_amv.execute("INSERT INTO board_flow VALUES (?, ?, ?)", ("881101.TI", iso, 0.5))
        c_amv.execute("INSERT INTO board_flow VALUES (?, ?, ?)", ("881102.TI", iso, -0.2))
        c_amv.execute("INSERT INTO board_flow VALUES (?, ?, ?)", ("ALL", iso, 0.1))
        for idx, c6 in enumerate(codes6):
            c_amv.execute("INSERT INTO stock_amv VALUES (?, ?, ?)", (iso, c6, 1e9 * (1.0 + 0.005 * j + idx * 0.01)))
    c_amv.commit()
    c_amv.close()

    # 4) panel/amv_mainline_v3_latest.json
    (panel_dir / "amv_mainline_v3_latest.json").write_text(
        json.dumps({
            "meta": {"asof": asof_iso, "amv_regime": {"state": "BULL"}},
            "by_code": {
                "881101.TI": {"mainline_score": 82.0, "grade": "S", "state": "ACCEL", "days_in_pool": 5},
                "881102.TI": {"mainline_score": 45.0, "grade": "B", "state": "WATCH", "days_in_pool": 2},
            },
            "stock_summary": {
                c6: {
                    "primary_grade": "S" if i % 2 == 0 else "B",
                    "best_ml_code": "881101.TI" if i % 2 == 0 else "881102.TI",
                    "best_ml_grade": "S" if i % 2 == 0 else "B",
                    "best_ml_state": "ACCEL" if i % 2 == 0 else "WATCH",
                }
                for i, c6 in enumerate(codes6)
            },
        }),
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable, str(SCORE_V6),
            "--data-dir", str(data_dir),
            "--panel-dir", str(panel_dir),
            "--out", str(out_dir),
            "--asof", asof_iso,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"stock_score_engine.py failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"

    latest = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert latest["meta"]["v6"]["enabled"] is True
    assert latest["meta"]["asof"] == asof_iso
    rows = latest["rows"]
    assert len(rows) == len(codes6)
    scored = [r for r in rows if r.get("score") is not None]
    assert len(scored) >= 30
    assert any(r.get("mcap_yi") is not None for r in scored), "便携库无 float_shares_events 时须回落 float_anchor 算出市值"
    assert isinstance(scored[0].get("strat_scores"), dict) and "B1" in scored[0]["strat_scores"]
    assert (out_dir / "dna_events_latest.json").is_file()
