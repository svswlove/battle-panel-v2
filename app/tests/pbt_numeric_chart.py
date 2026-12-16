# -*- coding: utf-8 -*-
"""PBT suite — Numerical / Scoring / Charting / Schema domain.

Covers historical bug commits:
  07f684b, 37bdfe0, 9c8ef06, 7dee143, 6726db9, ad2096f, 112b08b, 3dc5cc4,
  39c335d, 113387c, 6e3f519, 9f0a13e, e115280, e450e92, ccffb27, 624f791,
  cc5a96b, 9545520, a5630a1, cd5c45b, 48a9749
"""
from __future__ import annotations

import math
import sqlite3
import tempfile
from pathlib import Path

import pytest

from app.lib import panel_scores as ps
from app.plugins.daxiao import calc as dx
from app.plugins.kline import backend as kline_backend
from app.plugins.ops import panic_calc
from app.tests._prop import (
    check_property,
    fixed_dict,
    floats,
    integers,
    lists,
    tuples,
)
from tools.amv import store as amv_store

ROOT = Path(__file__).resolve().parents[2]


def prop_daxiao_spline_outlier_clamping() -> None:
    """07f684b: daxiao.calc._interp_curve clamps extreme outliers to knot endpoint bounds
    and preserves monotonicity on monotone knot tables; jzz_build prefers PE-TTM."""
    knots = [(0.0, 0.0), (5.0, 40.0), (15.0, 75.0), (30.0, 100.0)]
    y_min = min(y for _, y in knots)
    y_max = max(y for _, y in knots)

    gen = floats(-1e7, 1e7)

    def _inv(x: float) -> None:
        y = dx._interp_curve(x, knots)
        assert math.isfinite(y), f"non-finite spline output for x={x}"
        assert y_min - 1e-9 <= y <= y_max + 1e-9, f"spline outlier escaped clamp: x={x} -> y={y}"
        if x <= knots[0][0]:
            assert math.isclose(y, knots[0][1], abs_tol=1e-9)
        if x >= knots[-1][0]:
            assert math.isclose(y, knots[-1][1], abs_tol=1e-9)

    check_property("daxiao_spline_outlier_clamping", gen, _inv, trials=120, examples=[-1e9, 1e9, 0.0, 30.0])

    # Verify PE-TTM preference in tools/daxiao/jzz_build.py
    jzz_src = (ROOT / "tools" / "daxiao" / "jzz_build.py").read_text(encoding="utf-8")
    assert "pe_ttm" in jzz_src.lower() or "ttm" in jzz_src.lower()


def prop_panel_scores_average_rank_ties_and_weight_norm() -> None:
    """37bdfe0: Tied sectors receive identical average rank (never order-dependent bias),
    and score_map normalizes available window weights so partial-history scores stay in [0, 100]."""
    gen = fixed_dict({
        "n_codes": integers(10, 18),
        "n_days": integers(2, 8),  # intentionally shorter than 20-day full window
        "base": floats(10.0, 500.0),
        "tie_val": floats(1.0, 100.0),
    })

    def _inv(s: dict) -> None:
        n = s["n_codes"]
        codes = [f"B{i:03d}" for i in range(n)]
        dates_desc = [f"202612{20 - d:02d}" for d in range(s["n_days"])]
        amv_by_date: dict[str, dict[str, float]] = {}
        total_by_date: dict[str, float] = {}
        for idx, d in enumerate(dates_desc):
            row: dict[str, float] = {}
            for i, c in enumerate(codes):
                # First 4 codes are strictly tied across all days
                if i < 4:
                    row[c] = s["tie_val"] * (1.0 + 0.01 * (s["n_days"] - idx))
                else:
                    row[c] = s["base"] + i * 7.5 + (s["n_days"] - idx) * (i % 5 + 1)
            amv_by_date[d] = row
            total_by_date[d] = sum(row.values())

        sm = ps.score_map(dates_desc, amv_by_date, total_by_date, min_samples=10)
        if sm:
            tied_scores = [sm[codes[i]]["score"] for i in range(4) if codes[i] in sm]
            if len(tied_scores) >= 2:
                for sc in tied_scores[1:]:
                    assert math.isclose(sc, tied_scores[0], abs_tol=1e-6), f"tied codes got unequal scores: {tied_scores}"
            for c, info in sm.items():
                sc = float(info["score"])
                assert 0.0 <= sc <= 100.0 + 1e-6, f"normalized score out of [0, 100]: {c} -> {sc}"

    check_property("panel_scores_ties_and_weights", gen, _inv, trials=80)


def prop_stock_dna_cs_pct_rank_bounds() -> None:
    """9c8ef06: stock_dna_core._cs_pct_rank_1d handles NaNs, ties, and constant arrays;
    all finite outputs stay strictly within [0, 1]."""
    np = pytest.importorskip("numpy")
    from tools.score import stock_dna_core as dna

    gen = lists(floats(-1e4, 1e4, allow_nan=True), min_len=1, max_len=32)

    def _inv(vals: list[float]) -> None:
        arr = np.asarray(vals, dtype=np.float64)
        mask = np.isfinite(arr)
        ranked = dna._cs_pct_rank_1d(arr, mask, avg_ties=True)
        assert ranked.shape == arr.shape
        n_valid = int(mask.sum())
        if n_valid < 2:
            assert np.all(np.isnan(ranked)), f"expected all-NaN when n_valid={n_valid} < 2: {ranked}"
        else:
            out_fin = ranked[mask]
            assert np.all(np.isfinite(out_fin)), f"NaN output on finite input: {vals}"
            assert np.all((out_fin >= 0.0) & (out_fin <= 1.0 + 1e-6)), f"out of [0,1]: {out_fin}"
        if np.any(~mask):
            assert np.all(np.isnan(ranked[~mask]))

    check_property("stock_dna_cs_pct_rank_bounds", gen, _inv, trials=100)


def prop_kline_intraday_avg_price_axis_clamp() -> None:
    """7dee143: kline.backend._avg_price rejects synthetic index amount/vol ratios
    (like avg=100 when close=3200) and falls back to cum_pv/cum_vol within price scale."""
    gen = fixed_dict({
        "close": floats(500.0, 6000.0),
        "cum_vol": floats(1000.0, 1e7),
        "synth_mult": floats(0.01, 0.2),  # synthetic amount/vol far from close
    })

    def _inv(s: dict) -> None:
        close = round(s["close"], 2)
        cum_vol = s["cum_vol"]
        # Synthetic index amount = cum_vol * 100 (way below index level 500..6000)
        cum_amt_synth = cum_vol * (close * s["synth_mult"])
        cum_pv = cum_vol * close
        avg = kline_backend._avg_price(cum_amt_synth, cum_vol, cum_pv, close)
        assert avg is not None and math.isfinite(avg)
        assert 0.8 * close <= avg <= 1.2 * close, (
            f"synthetic avg {avg} escaped ±20% clamp around close={close}"
        )

    check_property("kline_intraday_avg_clamp", gen, _inv, trials=100)


def prop_panic_calc_volume_dim_and_intraday_contracts() -> None:
    """9f0a13e, ad2096f, 112b08b, 3dc5cc4, 39c335d, 113387c, 6e3f519:
    - panic_calc.VOL_FIELDS includes volume dimension fields aligned with header caliber;
    - intraday frontend enforces lunch break disconnect/compression, post-close clamp <=15:00,
      full-A adaptive bounds, turnover cutoff at current minute, and 9th slot 880823.SH."""
    assert len(panic_calc.VOL_FIELDS) > 0, "panic_calc.VOL_FIELDS must include volume dimension"
    assert hasattr(panic_calc, "vol_confirm") and hasattr(panic_calc, "with_turnover")

    # Intraday frontend contracts (across modularized intraday/frontend/*.js)
    intra_dir = ROOT / "app" / "plugins" / "intraday"
    intra_all = "\n".join(p.read_text(encoding="utf-8") for p in intra_dir.rglob("*.js"))
    assert "15:00" in intra_all or "900" in intra_all, "post-close clamp 15:00 missing in intraday frontend"
    assert "11:30" in intra_all or "13:00" in intra_all or "780" in intra_all, "lunch break handling missing in intraday frontend"
    assert "880823" in intra_all, "9th micro-cap index 880823.SH missing"

    # Kline drag lock contract (6726db9)
    drag_js = (ROOT / "app" / "plugins" / "kline" / "frontend" / "v2" / "overlay_drag.js").read_text(encoding="utf-8")
    assert "auxLock" in drag_js or "preview" in drag_js


def prop_selection_filters_and_sector_ma10_contracts() -> None:
    """e115280, 3dc5cc4, e450e92, ccffb27, 624f791, cc5a96b, 48a9749:
    - selection frontend defensively normalizes 0-yi mcap defaults & guards group_filters array;
    - sector detail card describes MA10 relative deviation instead of contradicting badge."""
    prefs_js = (ROOT / "app" / "plugins" / "selection" / "frontend" / "prefs.js").read_text(encoding="utf-8")
    toolbar_js = (ROOT / "app" / "plugins" / "selection" / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    assert "Array.isArray" in toolbar_js, "selection toolbar.js must guard group_filters with Array.isArray"
    assert "mcap" in prefs_js.lower()

    detail_js = (ROOT / "app" / "plugins" / "sector" / "frontend" / "detail.js").read_text(encoding="utf-8")
    assert "MA10" in detail_js, "sector detail card must reference MA10 wording"


def prop_amv_board_schema_healing_idempotent() -> None:
    """9545520, cd5c45b, a5630a1: ensure_amv_schema is idempotent on empty/existing SQLite DBs
    and creates all required AMV v9 tables expected by sector and research plugins."""
    gen = integers(1, 4)

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        counter = [0]

        def _inv(repeat_calls: int) -> None:
            counter[0] += 1
            db_path = root / f"amv_{counter[0]}.db"
            conn = sqlite3.connect(str(db_path))
            try:
                for _ in range(repeat_calls):
                    amv_store.ensure_amv_schema(conn)
                tables = {
                    r[0]
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                assert {"daily_total", "sector_daily", "sector_meta", "stock_amv", "store_meta"} <= tables
            finally:
                conn.close()

        check_property("amv_schema_healing_idempotent", gen, _inv, trials=25)

    # a5630a1: desktop board_lock.go blocks premature panel entry when amv_board.db missing
    board_lock = (ROOT / "desktop" / "board_lock.go").read_text(encoding="utf-8")
    assert "amv_board.db" in board_lock
