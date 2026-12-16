# -*- coding: utf-8 -*-
"""Domain 3: Causal / Point-in-Time (PIT) Non-Interference & Blind Isolation checks.

Covers:
  - app/core/sim_clock.py::apply_sqlite_time_veil across ALL 15+ veiled tables in CONTRACT.md §4.13
    (automated differential oracle: mutate rows strictly after daily_watermark / stream_ts -> bit-identical query outputs)
  - SimContext / daily_watermark / stream_ts / cache_scope isolation
  - app/plugins/sim/dojo.py blind-mode alias/synthetic-date bijection & zero-leakage invariant
"""
from __future__ import annotations

import json
import random
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from app.core import sim_clock as sc
from app.plugins.sim import dojo as sim_dojo
from app.plugins.sim.store import SimStore

# Complete manifest of all 15+ veiled tables in docs/CONTRACT.md §4.13:
#   track_pool.db (9): kline, factor, sentiment, signal, float_shares_events, fundamental,
#                      fundamental_extra, trades, corp_action
#   amv_board.db  (7): daily_total, sector_daily, board_flow, stock_amv, stock_top, stock_flow, stock_state
#   ths_index.db  (1): index_daily
#   news.db       (2): news_raw, news_group
#   buy_signal.db (2): stock_signal, etf_signal  (blocked with WHERE 1=0)
# Total: 21 concrete tables across 5 databases (covering all 15 named categories in CONTRACT §4.13).


def _build_synthetic_db(db_name: str, *, mutate_future: bool) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    fut_val = 9999.99 if mutate_future else 123.45
    fut_tag = "MUTATED_FUTURE" if mutate_future else "ORIG_FUTURE"

    if db_name == "track_pool.db":
        for tbl in ("kline", "factor", "sentiment", "signal", "fundamental_extra", "trades"):
            conn.execute(f"CREATE TABLE {tbl} (ts_code TEXT, trade_date TEXT, val REAL, tag TEXT)")
            conn.execute(f"INSERT INTO {tbl} VALUES ('000001.SZ', '20260104', 10.0, 'PAST')")
            conn.execute(f"INSERT INTO {tbl} VALUES ('000001.SZ', '20260105', 20.0, 'AT_WM')")
            conn.execute(f"INSERT INTO {tbl} VALUES ('000001.SZ', '20260106', ?, ?)", (fut_val, fut_tag))
            if mutate_future:
                conn.execute(f"INSERT INTO {tbl} VALUES ('000001.SZ', '20260109', 8888.0, 'EXTRA_FUTURE')")

        conn.execute("CREATE TABLE float_shares_events (ts_code TEXT, eff_date TEXT, val REAL, tag TEXT)")
        conn.execute("INSERT INTO float_shares_events VALUES ('000001.SZ', '20260105', 100.0, 'AT_WM')")
        conn.execute("INSERT INTO float_shares_events VALUES ('000001.SZ', '20260106', ?, ?)", (fut_val, fut_tag))

        conn.execute("CREATE TABLE corp_action (ts_code TEXT, event_date INTEGER, m REAL, c REAL)")
        conn.execute("INSERT INTO corp_action VALUES ('000001.SZ', 20260105, 1.0, 0.2)")
        conn.execute("INSERT INTO corp_action VALUES ('000001.SZ', 20260106, ?, 0.5)", (fut_val,))

        conn.execute("CREATE TABLE fundamental (ts_code TEXT, report_date TEXT, announce_time TEXT, val REAL)")
        # Announced on time -> visible
        conn.execute("INSERT INTO fundamental VALUES ('000001.SZ', '20251231', '20260105', 50.0)")
        # Announced after watermark even though report_date <= watermark -> MUST be veiled!
        conn.execute("INSERT INTO fundamental VALUES ('000001.SZ', '20251231', '20260106', ?)", (fut_val,))
        # Empty announce_time falls back to report_date
        conn.execute("INSERT INTO fundamental VALUES ('000002.SZ', '20260105', '', 60.0)")
        conn.execute("INSERT INTO fundamental VALUES ('000002.SZ', '20260106', '', ?)", (fut_val,))

    elif db_name == "amv_board.db":
        for tbl in ("daily_total", "sector_daily", "board_flow", "stock_amv", "stock_top", "stock_flow", "stock_state"):
            conn.execute(f"CREATE TABLE {tbl} (date TEXT, code TEXT, val REAL, tag TEXT)")
            conn.execute(f"INSERT INTO {tbl} VALUES ('2026-01-04', 'S1', 1.0, 'PAST')")
            conn.execute(f"INSERT INTO {tbl} VALUES ('2026-01-05', 'S1', 2.0, 'AT_WM')")
            conn.execute(f"INSERT INTO {tbl} VALUES ('2026-01-06', 'S1', ?, ?)", (fut_val, fut_tag))

    elif db_name == "ths_index.db":
        conn.execute("CREATE TABLE index_daily (code TEXT, date TEXT, close REAL, tag TEXT)")
        conn.execute("INSERT INTO index_daily VALUES ('881101.TI', '20260105', 1000.0, 'AT_WM')")
        conn.execute("INSERT INTO index_daily VALUES ('881101.TI', '20260106', ?, ?)", (fut_val, fut_tag))

    elif db_name == "news.db":
        # 2026-01-05 10:30:00 CST = 1767580200
        ts_at = sc._compute_stream_ts("20260105", "10:30:00")
        conn.execute("CREATE TABLE news_raw (id INTEGER, source_ts INTEGER, title TEXT)")
        conn.execute("INSERT INTO news_raw VALUES (1, ?, 'PAST_NEWS')", (ts_at - 60,))
        conn.execute("INSERT INTO news_raw VALUES (2, ?, 'AT_TS_NEWS')", (ts_at,))
        conn.execute("INSERT INTO news_raw VALUES (3, ?, ?)", (ts_at + 1, fut_tag))

        conn.execute("CREATE TABLE news_group (id INTEGER, first_source_ts INTEGER, summary TEXT)")
        conn.execute("INSERT INTO news_group VALUES (1, ?, 'AT_TS_GRP')", (ts_at,))
        conn.execute("INSERT INTO news_group VALUES (2, ?, ?)", (ts_at + 1, fut_tag))

    elif db_name == "buy_signal.db":
        for tbl in ("stock_signal", "etf_signal"):
            conn.execute(f"CREATE TABLE {tbl} (code TEXT, trade_date TEXT, score REAL)")
            conn.execute(f"INSERT INTO {tbl} VALUES ('000001.SZ', '20260105', ?)", (fut_val,))

    return conn


def check_pit_non_interference_all_tables() -> int:
    """Differential non-interference oracle across all 5 DBs / 21 veiled tables."""
    ctx = sc.SimContext(
        mode="replay",
        session_id="pit_oracle",
        as_of_date="20260105",
        as_of_time="10:30:00",
        daily_watermark="20260105",
        stream_ts=sc._compute_stream_ts("20260105", "10:30:00"),
    )
    db_tables: dict[str, list[str]] = {
        "track_pool.db": [
            "kline", "factor", "sentiment", "signal", "float_shares_events",
            "fundamental", "fundamental_extra", "trades", "corp_action",
        ],
        "amv_board.db": [
            "daily_total", "sector_daily", "board_flow",
            "stock_amv", "stock_top", "stock_flow", "stock_state",
        ],
        "ths_index.db": ["index_daily"],
        "news.db": ["news_raw", "news_group"],
        "buy_signal.db": ["stock_signal", "etf_signal"],
    }
    checked = 0
    for db_name, tables in db_tables.items():
        c1 = _build_synthetic_db(db_name, mutate_future=False)
        c2 = _build_synthetic_db(db_name, mutate_future=True)
        try:
            n1 = sc.apply_sqlite_time_veil(c1, db_name, ctx)
            n2 = sc.apply_sqlite_time_veil(c2, db_name, ctx)
            assert n1 == len(tables) and n2 == len(tables), f"Veil count mismatch on {db_name}: {n1}/{n2} vs {len(tables)}"
            for tbl in tables:
                r1 = c1.execute(f'SELECT * FROM "{tbl}"').fetchall()
                r2 = c2.execute(f'SELECT * FROM "{tbl}"').fetchall()
                assert r1 == r2, f"PIT Non-Interference VIOLATED on {db_name}.{tbl}: {r1} != {r2}"
                if db_name == "buy_signal.db":
                    assert r1 == [], f"buy_signal.db.{tbl} must be empty in replay mode"
                else:
                    assert len(r1) >= 1, f"{db_name}.{tbl} unexpectedly empty for past rows"
                checked += 1
        finally:
            c1.close()
            c2.close()
    return checked


def check_sim_context_and_cache_scope_isolation() -> None:
    """Verify SimContext defaults, ContextVar scoping, and live vs replay cache_scope disjointness."""
    assert sc.is_replay() is False
    assert sc.daily_watermark() == ""
    assert sc.stream_ts() == 0
    assert sc.cache_scope() == "live"
    assert sc.is_revealed() is True

    ctx_r1 = sc.SimContext(mode="replay", session_id="s1", as_of_date="20260105", as_of_time="10:30:00", reveal=False)
    ctx_r2 = sc.SimContext(mode="replay", session_id="s1", as_of_date="20260105", as_of_time="10:30:00", reveal=True)
    with sc.use_sim_context(ctx_r1):
        assert sc.is_replay() is True
        assert sc.is_revealed() is False
        k_stream_1 = sc.cache_scope("stream")
        k_daily_1 = sc.cache_scope("daily")
        assert k_stream_1 != "live" and k_daily_1 != "live"
        with sc.use_sim_context(ctx_r2):
            assert sc.is_revealed() is True
            assert sc.cache_scope("stream") != k_stream_1
            assert sc.cache_scope("daily") != k_daily_1
        assert sc.is_revealed() is False
    assert sc.is_replay() is False


def check_blind_mode_bijection_and_zero_leakage() -> None:
    """Verify synthetic date bijection and zero real code/name/date/sector leakage in blind dojo view."""
    # 1. Synthetic date bijection over 500 trading day indices
    seen_str: set[str] = set()
    seen_d8: set[str] = set()
    prev_d8 = ""
    for i in range(500):
        s_iso = sim_dojo._synth_day_str(i)
        s_d8 = sim_dojo._synth_day8(i)
        assert s_iso not in seen_str, f"Non-injective _synth_day_str at {i}"
        assert s_d8 not in seen_d8, f"Non-injective _synth_day8 at {i}"
        assert s_d8 > prev_d8, f"Non-monotonic _synth_day8 at {i}"
        seen_str.add(s_iso)
        seen_d8.add(s_d8)
        prev_d8 = s_d8

    # 2. Zero leakage in blind multi-stock dojo view
    class _StubMD:
        def build_env_snapshot(self, d8: str, hms: str, is_live: bool = False) -> dict[str, Any]:
            return {
                "trade_date": d8,
                "gate_status": "green",
                "mainline_sectors": [{"code": "881166.TI", "name": "军工装备"}],
                "sentiment": {"stage": "修复", "zt_total": 55},
            }

    with tempfile.TemporaryDirectory() as td:
        store = SimStore(base_dir=Path(td))
        st = store.create_universe("盲考测试", mode="dojo_run", initial_cash=100000.0, trade_date="20250918")
        st["meta"]["dojo"] = {
            "blind": True,
            "revealed": False,
            "multi_stock": True,
            "scenario": "mainline_seat",
            "scenario_name": "主线多票卡位训练",
            "start_date": "20250918",
            "sector_code": "881166.TI",
            "sector_name": "军工装备",
            "stepped": False,
            "day_index": 0,
            "total_days": 5,
            "candidates": [
                {
                    "candidate_id": "cand_1",
                    "alias": "代号-A101",
                    "ts_code": "600519.SH",
                    "name": "贵州茅台",
                    "sector_rank": 1,
                    "day_pct": 5.2,
                    "prev_5d_pct": 12.1,
                    "prev_20d_pct": 22.0,
                    "vol_ratio": 1.8,
                    "chip_tightness": 0.85,
                    "mini_bars": [],
                    "forward_5d_pct": 18.5,
                    "future_bars": [{"day_index": 1, "day_label": "D+1", "o": 1, "h": 2, "l": 1, "c": 2, "trade_date": "20250919", "raw_close": 1600.0}],
                    "anchor_raw_close": 1500.0,
                    "forward_end_raw_close": 1777.5,
                }
            ],
        }
        view = sim_dojo.build_dojo_view(st, store, _StubMD())  # type: ignore[arg-type]
        blob = json.dumps(view, ensure_ascii=False)
        for secret in ("600519", "贵州茅台", "20250918", "2025-09-18", "20250919", "军工装备", "881166"):
            assert secret not in blob, f"Blind-mode LEAKAGE detected: {secret!r} found in view!"
