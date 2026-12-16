# -*- coding: utf-8 -*-
"""Domain 4: Numerical & Statistical Invariants helpers & fuzzers.

Covers:
  - amv_contrib: exact 5-factor conservation (sum == delta_amv) & multi-day telescoping
  - panel_scores: permutation invariance, tie fairness, [0, 100] boundedness, NaN counterexample
  - amv_regime: stock_state vs stock_state_series equivalence & dual-track regime invariants
  - daxiao/calc: [0, 100] boundedness, monotonicity, missing-data None propagation
  - indicators (kline): EMA / MA / yellow-white lines boundedness, convexity, NaN/Inf-freedom
"""
from __future__ import annotations

import math
import random
import sqlite3
import sys

_sys_path_before = list(sys.path)
from app.lib import amv_contrib, amv_regime, indicators, panel_scores
sys.path[:] = _sys_path_before
from app.plugins.daxiao import calc as dx


def check_amv_contrib_conservation(seed: int = 401, n_samples: int = 1000) -> None:
    """Exact 5-factor conservation: sum(parts(x0,x1,a0,sh0,a1,sh1)) == x1 - x0, plus multi-day telescoping."""
    rng = random.Random(seed)
    # 1. Single-stock exact conservation across all branches (normal, IPO, suspended, missing alive/sh)
    for _ in range(n_samples):
        branch = rng.choice(["normal", "ipo", "susp", "both_zero", "no_alive", "no_sh"])
        if branch == "ipo":
            x0, x1 = 0.0, rng.uniform(1.0, 1e9)
            a0, sh0, a1, sh1 = None, None, rng.uniform(1e5, 1e8), rng.uniform(1e5, 1e8)
        elif branch == "susp":
            x0, x1 = rng.uniform(1.0, 1e9), 0.0
            a0, sh0, a1, sh1 = rng.uniform(1e5, 1e8), rng.uniform(1e5, 1e8), None, None
        elif branch == "both_zero":
            x0, x1, a0, sh0, a1, sh1 = 0.0, 0.0, None, None, None, None
        elif branch == "no_alive":
            x0, x1 = rng.uniform(1.0, 1e9), rng.uniform(1.0, 1e9)
            a0, sh0, a1, sh1 = None, rng.uniform(1e5, 1e8), None, rng.uniform(1e5, 1e8)
        elif branch == "no_sh":
            x0, x1 = rng.uniform(1.0, 1e9), rng.uniform(1.0, 1e9)
            a0, sh0, a1, sh1 = rng.uniform(1e5, 1e8), None, rng.uniform(1e5, 1e8), None
        else:
            x0, x1 = rng.uniform(1.0, 1e9), rng.uniform(1.0, 1e9)
            a0, sh0 = rng.uniform(1e5, 1e8), rng.uniform(1e5, 1e8)
            a1, sh1 = rng.uniform(1e5, 1e8), rng.uniform(1e5, 1e8)

        p = amv_contrib.parts(x0, x1, a0, sh0, a1, sh1)
        assert len(p) == 5
        assert all(math.isfinite(v) for v in p)
        s = sum(p)
        delta = x1 - x0
        tol = max(1e-6, abs(delta) * 1e-11, (abs(x0) + abs(x1)) * 1e-11)
        assert abs(s - delta) <= tol, f"5-factor conservation failed: sum={s} != delta={delta} (branch={branch})"

    # 2. Multi-day board_parts telescoping: cover == total (permille)
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute("CREATE TABLE daily_total (date TEXT, total REAL)")
        conn.execute("CREATE TABLE stock_amv (date TEXT, stock TEXT, amv REAL)")
        conn.execute("CREATE TABLE stock_state (date TEXT, stock TEXT, alive REAL, sh REAL)")
        dates = [f"2026-01-{d:02d}" for d in range(1, 7)]
        stocks = [f"S{i:03d}" for i in range(15)]
        for d in dates:
            t_val = rng.uniform(5e11, 8e11)
            conn.execute("INSERT INTO daily_total VALUES (?, ?)", (d, t_val))
            for st in stocks:
                amv_v = 0.0 if rng.random() < 0.1 else rng.uniform(1e7, 1e9)
                conn.execute("INSERT INTO stock_amv VALUES (?, ?, ?)", (d, st, amv_v))
                conn.execute("INSERT INTO stock_state VALUES (?, ?, ?, ?)", (d, st, rng.uniform(1e6, 1e8), rng.uniform(1e7, 1e9)))
        res = amv_contrib.board_parts(conn, stocks, dates[0], dates[-1], ex_bj=False)
        assert res is not None
        assert abs(res["cover"] - res["total"]) <= 1e-9, f"Telescoping failed: cover={res['cover']} != total={res['total']}"
    finally:
        conn.close()


def check_panel_scores_invariants(seed: int = 402, trials: int = 50) -> None:
    """Permutation invariance, tie fairness, and [0, 100] boundedness in panel_scores."""
    rng = random.Random(seed)
    dates = [f"2026-01-{d:02d}" for d in range(25, 0, -1)]  # descending
    totals = {d: rng.uniform(1e10, 2e10) for d in dates}

    for _ in range(trials):
        stocks = [f"STK{i:03d}" for i in range(25)]
        # Inject exact ties (stocks 0,1,2 share identical trajectory)
        base_traj = {d: rng.uniform(1e6, 1e8) for d in dates}
        amv_a: dict[str, dict[str, float]] = {}
        for d in dates:
            row = {}
            for i, s in enumerate(stocks):
                row[s] = base_traj[d] if i < 3 else rng.uniform(1e6, 1e8)
            amv_a[d] = row

        # Permuted dict insertion order
        amv_b: dict[str, dict[str, float]] = {}
        for d in dates:
            items = list(amv_a[d].items())
            rng.shuffle(items)
            amv_b[d] = dict(items)

        sm_a = panel_scores.score_map(dates, amv_a, totals)
        sm_b = panel_scores.score_map(dates, amv_b, totals)
        assert set(sm_a.keys()) == set(sm_b.keys()) == set(stocks)

        # Tie fairness: tied stocks must receive IDENTICAL scores
        assert sm_a["STK000"]["score"] == sm_a["STK001"]["score"] == sm_a["STK002"]["score"]

        # Permutation invariance on scores + [0, 100] boundedness + NaN/Inf-freedom
        for s in stocks:
            sc_a = sm_a[s]["score"]
            sc_b = sm_b[s]["score"]
            assert math.isfinite(sc_a) and 0.0 <= sc_a <= 100.0, f"Score out of [0,100]: {sc_a}"
            assert sc_a == sc_b, f"Permutation changed score for {s}: {sc_a} != {sc_b}"

        # rank_trail permutation invariance (codes order should not alter sec_rank)
        perm_codes = list(stocks)
        rng.shuffle(perm_codes)
        rt_a = panel_scores.rank_trail(dates, amv_a, totals, stocks, period=3, days=5)
        rt_b = panel_scores.rank_trail(dates, amv_b, totals, perm_codes, period=3, days=5)
        for s in stocks:
            assert rt_a[s] == rt_b[s], f"rank_trail not permutation-invariant for {s}"


def check_counterexample_panel_scores_nan_poisoning() -> None:
    """COUNTEREXAMPLE #4: NaN AMV in panel_scores.score_map / rank_trail gets ranked #1 with score 100.0."""
    dates = ["2026-01-02", "2026-01-01"]
    totals = {"2026-01-02": 1000.0, "2026-01-01": 1000.0}
    amv = {
        "2026-01-02": {f"S{i}": (float("nan") if i == 0 else 10.0 + i) for i in range(12)},
        "2026-01-01": {f"S{i}": 10.0 for i in range(12)},
    }
    sm = panel_scores.score_map(dates, amv, totals, weights=((1, 1.0),), min_samples=10)
    assert "S0" not in sm, (
        f"COUNTEREXAMPLE #4: NaN stock S0 was not filtered out and received {sm.get('S0')}"
    )


def check_amv_regime_invariants(seed: int = 403, trials: int = 40) -> None:
    """stock_state(vals) == stock_state_series(vals)[-1] (including None gaps) & regime state validity."""
    rng = random.Random(seed)
    valid_4 = {None, "多", "偏多", "空", "偏空"}
    valid_2 = {None, "多", "空"}

    for _ in range(trials):
        n = rng.randint(15, 60)
        vals = [None if rng.random() < 0.1 else rng.uniform(50.0, 500.0) for _ in range(n)]
        s_last = amv_regime.stock_state(vals)
        series = amv_regime.stock_state_series(vals)
        assert len(series) == n
        assert all(x in valid_4 for x in series)
        # Last non-None entry of series must equal stock_state(vals)
        non_none_idx = [i for i, v in enumerate(vals) if v is not None]
        expected_last = series[non_none_idx[-1]] if non_none_idx else None
        assert s_last == expected_last, f"stock_state ({s_last}) != stock_state_series last valid ({expected_last})"

        # Dual-track compute_regime on positive finite sequence
        dates = [f"2026-01-{i + 1:02d}" for i in range(30)]
        amv_seq = [rng.uniform(100.0, 200.0) for _ in range(30)]
        res = amv_regime.compute_regime(dates, amv_seq)
        assert len(res["state"]) == 30
        assert all(x in valid_2 for x in res["state"])
        for sw in res["switches"]:
            assert res["state"][sw["i"]] == sw["dir"]
            assert sw["delay_any"] >= 0 and sw["delay_track"] >= 0


def check_daxiao_and_kline_indicators(seed: int = 404, n_samples: int = 300) -> None:
    """Boundedness [0, 100], monotonicity, and NaN/Inf-freedom for daxiao & kline indicators."""
    rng = random.Random(seed)
    for _ in range(n_samples):
        pe = rng.uniform(0.0, 100.0)
        pb = rng.uniform(0.0, 100.0)
        emo = rng.choice(list(dx.EMO_MAP.values()))
        cap = rng.choice(list(dx.CAP_MAP.values()))

        t = dx.temp_of(pe, emo, cap)
        assert t is not None and math.isfinite(t) and 0.0 <= t <= 100.0
        vs = dx.valuation_score(pe, pb)
        assert vs is not None and math.isfinite(vs) and 0.0 <= vs <= 100.0
        lp = dx.lowpoint_score(rng.uniform(-20.0, 200.0))
        assert lp is not None and math.isfinite(lp) and 0.0 <= lp <= 100.0
        st = dx.stability_score(rng.uniform(-80.0, 80.0), rng.uniform(0.0, 250.0))
        assert st is not None and math.isfinite(st) and 0.0 <= st <= 100.0
        rs = dx.roe_score(rng.uniform(-30.0, 60.0), rng.uniform(-30.0, 60.0), rng.uniform(0.0, 25.0), bank=rng.choice([True, False]))
        assert rs is not None and math.isfinite(rs) and 0.0 <= rs <= 100.0
        ps = dx.profit_score(rng.uniform(-10.0, 70.0), rng.uniform(-5.0, 15.0), rng.uniform(0.0, 25.0), bank=rng.choice([True, False]))
        assert ps is not None and math.isfinite(ps) and 0.0 <= ps <= 100.0
        ms = dx.margin_score(rng.uniform(-80.0, 150.0), rng.uniform(-80.0, 150.0), rng.uniform(-80.0, 150.0), rng.uniform(-15.0, 20.0))
        assert ms is not None and math.isfinite(ms) and 0.0 <= ms <= 100.0

    # Missing-input None propagation
    assert dx.temp_of(None, 50.0, 50.0) is None
    assert dx.valuation_score(None, 50.0) is None
    assert dx.weighted_total({"valuation": None}) is None

    # kline indicators: yellow_white_lines convex hull & exact warmup
    closes = [rng.uniform(5.0, 150.0) for _ in range(150)]
    yellow, white = indicators.yellow_white_lines(closes)
    assert len(yellow) == len(white) == len(closes)
    c_min, c_max = min(closes), max(closes)
    for i, w in enumerate(white):
        assert math.isfinite(w) and c_min - 1e-9 <= w <= c_max + 1e-9
        if i < 113:
            assert yellow[i] is None
        else:
            y = yellow[i]
            assert y is not None and math.isfinite(y) and c_min - 1e-9 <= y <= c_max + 1e-9
    # Constant sequence fixed point
    const = [42.5] * 120
    yc, wc = indicators.yellow_white_lines(const)
    assert all(abs(v - 42.5) <= 1e-9 for v in wc)
    assert all(abs(v - 42.5) <= 1e-9 for v in yc[113:])
