# -*- coding: utf-8 -*-
"""纯量价「完美图」特征与三大红线守门单元测试。

覆盖：
  1. 物理截断零泄漏测试（断言 16 通道与 48 几何特征 max_abs_diff == 0.0）；
  2. 红线 3 静态 AST 守门（严禁 MA5_VOL / 5日均量比率）+ 动态合成测试（昨量极大、前4日极小）；
  3. 红线 2 分策略多把尺子解耦与脏图毁图单调掉分测试。
"""
from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
PC_PKG_DIR = ROOT / "tools" / "perfect_chart"
PC_ENGINE_PATH = ROOT / "tools" / "perfect_chart_engine.py"

from tools.perfect_chart.features import (  # noqa: E402
    MACRO_FEATURE_NAMES,
    MACRO_WARMUP_DAYS,
    MIN_WARMUP,
    STRATEGIES,
    compute_zg_series,
    evaluate_strategy_gates,
    extract_window_and_geo,
    extract_window_geo_macro,
    strategy_rule_prior_score,
)
from tools.perfect_chart.model import PerfectChartModelBundle  # noqa: E402


def _synth_uptrend(n: int = 220, seed: int = 7):
    rng = np.random.default_rng(seed)
    c = np.zeros(n, dtype=np.float64)
    c[0] = 10.0
    for i in range(1, n):
        c[i] = c[i - 1] * (1.0 + 0.0025 + rng.normal(0.0, 0.010))
    o = c * (1.0 + rng.normal(0.0, 0.004, size=n))
    h = np.maximum(o, c) * (1.0 + np.abs(rng.normal(0.006, 0.004, size=n)))
    l = np.minimum(o, c) * (1.0 - np.abs(rng.normal(0.006, 0.004, size=n)))
    v = np.full(n, 1_000_000.0, dtype=np.float64) * (1.0 + rng.uniform(-0.15, 0.15, size=n))
    return o, h, l, c, v


def test_causal_physical_truncation_zero_leakage():
    o, h, l, c, v = _synth_uptrend(240, seed=42)
    ser_full = compute_zg_series(o, h, l, c, v)
    for cut in (135, 160, 185, 210, 230):
        seq_f, geo_f, _ = extract_window_and_geo(ser_full, cut)
        ser_t = compute_zg_series(o[: cut + 1], h[: cut + 1], l[: cut + 1], c[: cut + 1], v[: cut + 1])
        seq_t, geo_t, _ = extract_window_and_geo(ser_t, cut)
        assert float(np.max(np.abs(seq_f - seq_t))) == 0.0
        assert float(np.max(np.abs(geo_f - geo_t))) == 0.0


def test_red_line_3_no_ma5_vol_in_ast():
    """AST-based static guard (excluding docstrings per 编程规范 §4.8): zero MA5_VOL usage."""
    forbidden = ("ma5_vol", "vol_ma5", "v_ma5", "vr5", "v_prev5")
    targets = (
        PC_PKG_DIR / "features.py",
        PC_PKG_DIR / "model.py",
        PC_ENGINE_PATH,
    )
    for fpath in targets:
        src = fpath.read_text(encoding="utf-8-sig")
        tree = ast.parse(src, filename=fpath.name)
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                assert node.id.lower() not in forbidden, f"Forbidden MA5_VOL identifier {node.id} in {fpath.name}"
            elif isinstance(node, ast.Attribute):
                assert node.attr.lower() not in forbidden, f"Forbidden MA5_VOL attr {node.attr} in {fpath.name}"


def test_red_line_3_day_over_day_volume_anchor():
    """Yesterday huge volume (10M), prior 4 days tiny (1M), today 5M -> MUST be shrinking (0.5x), NOT expanding!"""
    o, h, l, c, v = _synth_uptrend(180, seed=11)
    v[-6:-2] = 1_000_000.0
    v[-2] = 10_000_000.0
    v[-1] = 5_000_000.0
    ser = compute_zg_series(o, h, l, c, v)
    seq, geo, meta = extract_window_and_geo(ser, len(c) - 1)
    # r_vol_1d MUST equal V[t] / V[t-1] = 0.50 (shrinking!)
    assert abs(meta["r_vol_1d"] - 0.50) < 1e-6
    assert abs(float(geo[22]) - 0.50) < 1e-5
    assert float(seq[6, -1]) < 0.0  # dlog_vol_1d < 0


def test_red_line_2_strategy_rulers_and_dirty_penalty():
    """Verify B1/B2/B3 rulers distinguish shrinking vs expanding bars and penalize ugly traps."""
    o, h, l, c, v = _synth_uptrend(200, seed=99)
    # Construct Wave-A Key-K at -10, shrinking B1 pullback to -3, clean B2 at -2, shrinking B3 at -1
    base = c[-12]
    o[-10], c[-10], h[-10], l[-10], v[-10] = base, base * 1.08, base * 1.085, base * 0.995, 3_500_000.0
    for k, mult, vol_k in [(-9, 1.07, 2_200_000), (-8, 1.06, 1_800_000), (-7, 1.05, 1_400_000),
                           (-6, 1.045, 1_100_000), (-5, 1.04, 900_000), (-4, 1.038, 700_000)]:
        o[k], c[k], h[k], l[k], v[k] = base * (mult + 0.005), base * mult, base * (mult + 0.01), base * (mult - 0.005), float(vol_k)
    # B1 day (-3): extreme shrinking doji
    o[-3], c[-3], h[-3], l[-3], v[-3] = base * 1.035, base * 1.036, base * 1.042, base * 1.030, 500_000.0
    # B2 day (-2): clean volume-expansion bullish bar
    o[-2], c[-2], h[-2], l[-2], v[-2] = base * 1.038, base * 1.105, base * 1.110, base * 1.035, 1_800_000.0
    # B3 day (-1): shrinking-volume small candle holding upper half of B2
    o[-1], c[-1], h[-1], l[-1], v[-1] = base * 1.102, base * 1.108, base * 1.118, base * 1.095, 950_000.0

    ser = compute_zg_series(o, h, l, c, v)
    _, geo_b1, _ = extract_window_and_geo(ser, len(c) - 3)
    _, geo_b2, meta_b2 = extract_window_and_geo(ser, len(c) - 2)
    _, geo_b3, meta_b3 = extract_window_and_geo(ser, len(c) - 1)

    sc_b1_on_b1 = strategy_rule_prior_score(ser, geo_b1, len(c) - 3, "B1")
    sc_b2_on_b1 = strategy_rule_prior_score(ser, geo_b1, len(c) - 3, "B2")
    sc_b2_on_b2 = strategy_rule_prior_score(ser, geo_b2, len(c) - 2, "B2")
    sc_b3_on_b3 = strategy_rule_prior_score(ser, geo_b3, len(c) - 1, "B3")
    sc_b3_on_b1 = strategy_rule_prior_score(ser, geo_b1, len(c) - 3, "B3")

    assert sc_b1_on_b1 > sc_b2_on_b1 + 20.0
    assert sc_b2_on_b2 > 65.0
    assert meta_b2["gates"]["B2"] is True
    assert meta_b3["gates"]["B3"] is True
    assert sc_b3_on_b3 > 65.0
    assert sc_b3_on_b1 == 0.0  # B3 MUST be 0 when no B2 exists in prev 1..3 bars!

    # Inject S1 heavy bearish volume spike -> score MUST drop sharply
    geo_dirty = geo_b1.copy()
    geo_dirty[43] = 1.0
    geo_dirty[42] = 1.0
    sc_b1_dirty = strategy_rule_prior_score(ser, geo_dirty, len(c) - 3, "B1")
    assert sc_b1_on_b1 - sc_b1_dirty >= 35.0


def test_real_model_e2e_inference_and_edge_cases():
    """Verify Round 2 Pure-NumPy model loads, scores finite [0,100], resists NaN/zero-vol, and drops on dirty traps."""
    model_dir = PC_PKG_DIR / "model_v1"
    assert (model_dir / "encoder_and_heads_np.npz").is_file()
    bundle = PerfectChartModelBundle(model_dir)
    assert bundle.version.startswith(("pc_v2", "pc_v3", "pc_v4", "pc_v5", "pc_v20"))

    o, h, l, c, v = _synth_uptrend(200, seed=123)
    # Edge case: zero-volume halt bar MUST NOT masquerade as shrinking r_vol_1d=0.05
    v[-5] = 0.0
    ser = compute_zg_series(o, h, l, c, v)
    assert abs(float(ser["r_vol_1d"][-5]) - 1.0) < 1e-6

    seq, geo, _ = extract_window_and_geo(ser, len(c) - 1)
    geo_dirty = geo.copy()
    geo_dirty[43] = 1.0  # S1 big green hat
    geo_dirty[46] = 1.0  # symmetric falling knife
    geo_dirty[47] = 1.0  # pit kill
    seqs_b = np.stack([seq, seq], axis=0)
    geos_b = np.stack([geo, geo_dirty], axis=0)
    preds = bundle.predict_batch(seqs_b, geos_b, batch_size=2, top_k_twins=3)
    for s in STRATEGIES:
        sc = preds[s]["scores"]
        assert sc.shape == (2,)
        assert np.isfinite(sc).all()
        assert 0.0 <= float(sc[0]) <= 100.0
        assert float(sc[0]) >= float(sc[1]), f"{s} failed monotonicity: {sc}"


def _synth_trading_dates_with_holidays(n: int = 330):
    """Generate realistic Mon-Fri trading calendar with embedded 2-day and 3-day holiday weeks."""
    from datetime import date, timedelta

    dates = []
    d = date(2024, 1, 2)
    while len(dates) < n:
        if d.weekday() < 5:
            # Skip a 3-day holiday block (leaving a 2-day trading week) around May 1 & Oct 1
            if not ((d.month == 5 and d.day in (1, 2, 3)) or (d.month == 10 and d.day in (1, 2, 3))):
                dates.append(d.strftime("%Y%m%d"))
        d += timedelta(days=1)
    return dates


def test_v2_macro_weekly_rs_physical_truncation_zero_leakage():
    """Physical truncation at Mon/Wed/Fri & post-holiday Tuesday MUST yield exact 0.0 diff on 22-dim macro."""
    n = 330
    o, h, l, c, v = _synth_uptrend(n, seed=77)
    dates = _synth_trading_dates_with_holidays(n)
    rng = np.random.default_rng(88)
    mkt_c = np.zeros(n, dtype=np.float64)
    mkt_c[0] = 1000.0
    for i in range(1, n):
        mkt_c[i] = mkt_c[i - 1] * (1.0 + 0.0008 + rng.normal(0.0, 0.011))

    assert len(MACRO_FEATURE_NAMES) == 22
    ser_full = compute_zg_series(o, h, l, c, v, dates=dates, mkt_c=mkt_c)
    for cut in (260, 271, 285, 302, 325):
        seq_f, geo_f, mac_f, meta_f = extract_window_geo_macro(ser_full, cut)
        assert meta_f["has_macro"] is True
        assert mac_f.shape == (22,) and np.isfinite(mac_f).all()
        ser_t = compute_zg_series(
            o[: cut + 1],
            h[: cut + 1],
            l[: cut + 1],
            c[: cut + 1],
            v[: cut + 1],
            dates=dates[: cut + 1],
            mkt_c=mkt_c[: cut + 1],
        )
        seq_t, geo_t, mac_t, meta_t = extract_window_geo_macro(ser_t, cut)
        assert float(np.max(np.abs(seq_f - seq_t))) == 0.0
        assert float(np.max(np.abs(geo_f - geo_t))) == 0.0
        assert float(np.max(np.abs(mac_f - mac_t))) == 0.0
        assert meta_f["gates"] == meta_t["gates"]


def test_v2_partial_week_volume_pace_invariance():
    """Active-day pace normalization eliminates Monday 0.2x fake shrinkage & holiday distortion (zero MA5_VOL)."""
    from datetime import date, timedelta

    # Build 55 full 5-day weeks + a 2-day holiday week + a 1-day Monday (steady 1M vol) + halted Monday (0 vol)
    dates = []
    d = date(2024, 1, 1)  # Monday
    for wk in range(55):
        for wd in range(5):
            dates.append((d + timedelta(days=wk * 7 + wd)).strftime("%Y%m%d"))
    # Week 55: 2-day holiday week (Mon, Tue only)
    w55_mon = d + timedelta(days=55 * 7)
    dates.append(w55_mon.strftime("%Y%m%d"))
    dates.append((w55_mon + timedelta(days=1)).strftime("%Y%m%d"))
    # Week 56: Monday only
    w56_mon = d + timedelta(days=56 * 7)
    dates.append(w56_mon.strftime("%Y%m%d"))
    # Week 57: halted Monday (0 vol)
    w57_mon = d + timedelta(days=57 * 7)
    dates.append(w57_mon.strftime("%Y%m%d"))

    n = len(dates)
    o, h, l, c, _ = _synth_uptrend(n, seed=5)
    v = np.full(n, 1_000_000.0, dtype=np.float64)
    v[-1] = 0.0  # halted Monday

    ser = compute_zg_series(o, h, l, c, v, dates=dates)
    # 2-day holiday week Tuesday (idx = n - 3) vs prior 5-day week -> pace ratio == 1.0 -> log == 0.0
    _, _, mac_hol, _ = extract_window_geo_macro(ser, n - 3)
    assert abs(float(mac_hol[14])) < 1e-6, f"Holiday week distorted vol pace: {mac_hol[14]}"
    # 1-day Monday (idx = n - 2) vs prior 2-day holiday week -> pace ratio == 1.0 -> log == 0.0
    _, _, mac_mon, _ = extract_window_geo_macro(ser, n - 2)
    assert abs(float(mac_mon[14])) < 1e-6, f"Monday distorted vol pace: {mac_mon[14]}"
    # Halted Monday (idx = n - 1, vol == 0) -> neutral 0.0 (not -2.5 fake shrink)
    _, _, mac_halt, _ = extract_window_geo_macro(ser, n - 1)
    assert abs(float(mac_halt[14])) < 1e-6, f"Halted Monday fake shrink: {mac_halt[14]}"


def test_v2_needle_macro_rs_guard_and_dual_ctx_model(tmp_path):
    """Verify NEEDLE macro RS guard vetoes weak laggards & V2 Pure-NumPy dual_ctx_concat_v2 runs cleanly."""
    import json

    n = 300
    o, h, l, c, v = _synth_uptrend(n, seed=21)
    dates = _synth_trading_dates_with_holidays(n)
    ser = compute_zg_series(o, h, l, c, v, dates=dates)
    idx = n - 1
    _, geo, _ = extract_window_and_geo(ser, idx)
    # Force base daily NEEDLE conditions true
    geo_n = geo.copy()
    geo_n[0] = 1.0
    geo_n[4] = 35.0
    geo_n[5] = 0.70
    geo_n[6] = 25.0
    geo_n[13] = 8.0
    geo_n[14] = 3.5
    geo_n[37] = 20.0
    geo_n[38] = 85.0
    geo_n[43] = 0.0
    geo_n[44] = 0.0
    ser_n = dict(ser)
    ser_n["r_vol_1d"] = ser["r_vol_1d"].copy()
    ser_n["r_vol_1d"][idx] = 0.80
    ser_n["day_ret"] = ser["day_ret"].copy()
    ser_n["day_ret"][idx] = -0.01

    # Strong RS + Key-K support + moderate altitude -> passes NEEDLE
    mac_good = np.zeros(22, dtype=np.float32)
    mac_good[1] = 0.35
    mac_good[7] = 1.0
    mac_good[8] = 12.0
    mac_good[11] = 2.0
    mac_good[15] = 1.3
    mac_good[16] = 6.0
    mac_good[17] = 15.0
    mac_good[20] = 0.80
    gates_good, _, tags_good, _ = evaluate_strategy_gates(ser_n, geo_n, idx, macro=mac_good)
    assert gates_good["NEEDLE"] is True
    assert "强RS领涨共振" in tags_good

    # Weak RS laggard -> vetoed by NEEDLE RS leader floor
    mac_weak = mac_good.copy()
    mac_weak[16] = -6.0
    mac_weak[17] = -12.0
    mac_weak[20] = 0.20
    gates_weak, _, _, _ = evaluate_strategy_gates(ser_n, geo_n, idx, macro=mac_weak)
    assert gates_weak["NEEDLE"] is False

    # Synthetic V2 Pure-NumPy dual_ctx_concat_v2 bundle smoke test
    rng = np.random.default_rng(123)
    w = {}
    for nm, k in [("b1", 1), ("b3", 3), ("b5", 5), ("bd2", 5), ("bd4", 5), ("bd8", 5)]:
        w[f"encoder.{nm}.weight"] = rng.normal(0, 0.05, (24, 16, k)).astype(np.float32)
        w[f"encoder.{nm}.bias"] = np.zeros(24, dtype=np.float32)
    w["encoder.stem_gn.weight"] = np.ones(144, dtype=np.float32)
    w["encoder.stem_gn.bias"] = np.zeros(144, dtype=np.float32)
    for bi in range(4):
        p = f"encoder.blocks.{bi}."
        w[p + "conv1.weight"] = rng.normal(0, 0.05, (144, 144, 3)).astype(np.float32)
        w[p + "conv1.bias"] = np.zeros(144, dtype=np.float32)
        w[p + "gn1.weight"] = np.ones(144, dtype=np.float32)
        w[p + "gn1.bias"] = np.zeros(144, dtype=np.float32)
        w[p + "conv2.weight"] = rng.normal(0, 0.05, (144, 144, 3)).astype(np.float32)
        w[p + "conv2.bias"] = np.zeros(144, dtype=np.float32)
        w[p + "gn2.weight"] = np.ones(144, dtype=np.float32)
        w[p + "gn2.bias"] = np.zeros(144, dtype=np.float32)
        w[p + "se.1.weight"] = rng.normal(0, 0.05, (36, 144, 1)).astype(np.float32)
        w[p + "se.1.bias"] = np.zeros(36, dtype=np.float32)
        w[p + "se.3.weight"] = rng.normal(0, 0.05, (144, 36, 1)).astype(np.float32)
        w[p + "se.3.bias"] = np.zeros(144, dtype=np.float32)
    w["encoder.attn_pool.0.weight"] = rng.normal(0, 0.05, (32, 144, 1)).astype(np.float32)
    w["encoder.attn_pool.0.bias"] = np.zeros(32, dtype=np.float32)
    w["encoder.attn_pool.2.weight"] = rng.normal(0, 0.05, (1, 32, 1)).astype(np.float32)
    w["encoder.attn_pool.2.bias"] = np.zeros(1, dtype=np.float32)
    w["encoder.out_proj.0.weight"] = rng.normal(0, 0.05, (128, 432)).astype(np.float32)
    w["encoder.out_proj.0.bias"] = np.zeros(128, dtype=np.float32)
    w["encoder.out_proj.1.weight"] = np.ones(128, dtype=np.float32)
    w["encoder.out_proj.1.bias"] = np.zeros(128, dtype=np.float32)
    w["encoder.out_proj.3.weight"] = rng.normal(0, 0.05, (128, 128)).astype(np.float32)
    w["encoder.out_proj.3.bias"] = np.zeros(128, dtype=np.float32)
    w["ctx_proj.0.weight"] = rng.normal(0, 0.05, (32, 22)).astype(np.float32)
    w["ctx_proj.0.bias"] = np.zeros(32, dtype=np.float32)
    w["ctx_proj.1.weight"] = np.ones(32, dtype=np.float32)
    w["ctx_proj.1.bias"] = np.zeros(32, dtype=np.float32)
    w["ctx_proj.3.weight"] = rng.normal(0, 0.05, (32, 32)).astype(np.float32)
    w["ctx_proj.3.bias"] = np.zeros(32, dtype=np.float32)
    trees = {}
    calib_map = {}
    for s in STRATEGIES:
        p = f"heads.{s}."
        w[p + "proj.0.weight"] = rng.normal(0, 0.05, (128, 160)).astype(np.float32)
        w[p + "proj.0.bias"] = np.zeros(128, dtype=np.float32)
        w[p + "proj.1.weight"] = np.ones(128, dtype=np.float32)
        w[p + "proj.1.bias"] = np.zeros(128, dtype=np.float32)
        w[p + "proj.3.weight"] = rng.normal(0, 0.05, (64, 128)).astype(np.float32)
        w[p + "proj.3.bias"] = np.zeros(64, dtype=np.float32)
        w[p + "prototypes"] = rng.normal(0, 0.5, (3, 64)).astype(np.float32)
        w[p + "pu_head.weight"] = rng.normal(0, 0.05, (1, 67)).astype(np.float32)
        w[p + "pu_head.bias"] = np.zeros(1, dtype=np.float32)
        trees[s] = [[[0, 0.5, -0.2, 0.4]]]
        calib_map[s] = {
            "temp_t1": 1.0,
            "temp_t2": 1.0,
            "meta_weights": [0.4, 0.4, 0.2, 0.0, 0.1, -2.0, 0.0, 0.1],
            "meta_bias": 0.0,
            "ood_mu": 0.0,
            "ood_sd": 1.0,
            "knots_x": [-2.0, -1.0, 0.0, 1.0, 2.0, 3.0, 4.0],
            "knots_y": [8.0, 30.0, 50.0, 65.0, 75.0, 85.0, 99.0],
        }
    np.savez(tmp_path / "encoder_and_heads_np.npz", **w)
    (tmp_path / "lgbm_trees.json").write_text(json.dumps(trees), encoding="utf-8")
    (tmp_path / "calibration_and_twins.json").write_text(
        json.dumps(
            {
                "version": "pc_v20_smoke",
                "schema_version": 2,
                "t1_arch": "dual_ctx_concat_v2",
                "ctx_dim": 22,
                "ctx_embed_dim": 32,
                "ctx_mean": [0.0] * 22,
                "ctx_std": [1.0] * 22,
                "ctx_clip": 5.0,
                "t2_feature_blocks": ["geo48", "traj8_v2", "elas8", "ctx"],
                "t2_expected_dim": 86,
                "calibration": calib_map,
                "twins_bank": {s: [] for s in STRATEGIES},
            }
        ),
        encoding="utf-8",
    )
    b_v2 = PerfectChartModelBundle(tmp_path)
    seq_s, geo_s, mac_s, _ = extract_window_geo_macro(ser, idx)
    res = b_v2.predict_batch(seq_s[None], geo_s[None], ctx=mac_s[None], batch_size=2)
    for s in STRATEGIES:
        assert res[s]["scores"].shape == (1,) and np.isfinite(res[s]["scores"]).all()


def test_portable_engine_with_bundled_model_and_sqlite(tmp_path):
    """End-to-end portable SQLite engine smoke test with bundled open-source model_v1 weights."""
    import json
    import sqlite3
    from datetime import date, timedelta
    from tools.perfect_chart_engine import DEFAULT_MODEL_DIR, run_engine

    # 1. Bundled model_v1 loads cleanly with zero PyTorch/LightGBM dependencies
    bundle = PerfectChartModelBundle(DEFAULT_MODEL_DIR)
    assert bundle.version
    assert all(s in bundle.sub_labels for s in STRATEGIES)

    # 2. Build portable track_pool.db (no factor table + float_anchor) & stock_names.json
    ddir = tmp_path / "data"
    ddir.mkdir(parents=True, exist_ok=True)
    out_dir = ddir / "panel_v2" / "perfect_chart"
    db = ddir / "track_pool.db"
    con = sqlite3.connect(str(db))
    try:
        con.execute(
            "CREATE TABLE kline ("
            "ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, "
            "open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, "
            "PRIMARY KEY (ts_code, trade_date))"
        )
        con.execute("CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL)")
        n = 180
        d0 = date(2025, 1, 2)
        dates = []
        cur = d0
        while len(dates) < n:
            if cur.weekday() < 5:
                dates.append(cur.strftime("%Y%m%d"))
            cur += timedelta(days=1)
        rows = []
        for seed, ts in ((7, "600366.SH"), (13, "300308.SZ")):
            o, h, l, c, v = _synth_uptrend(n, seed=seed)
            for i in range(n):
                rows.append((ts, dates[i], float(o[i]), float(h[i]), float(l[i]), float(c[i]), float(v[i]), float(c[i] * v[i])))
        con.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?)", rows)
        con.executemany("INSERT INTO float_anchor VALUES (?,?)", [("600366.SH", 8e8), ("300308.SZ", 1.1e9)])
        con.commit()
    finally:
        con.close()
    (ddir / "stock_names.json").write_text(
        json.dumps({"600366": "测试标的A", "300308": "测试标的B"}, ensure_ascii=False),
        encoding="utf-8",
    )

    # 3. Run portable engine end-to-end and verify atomic latest.json output
    payload = run_engine(data_dir=ddir, out_dir=out_dir, write_snapshot=True)
    assert payload["meta"]["universe_scored"] == 2
    assert (out_dir / "latest.json").is_file()
    saved = json.loads((out_dir / "latest.json").read_text(encoding="utf-8"))
    assert len(saved["rows"]) == 2
    for r in saved["rows"]:
        assert 0.0 <= float(r["best_score"]) <= 100.0
        assert r["float_mv_yi"] is not None and r["float_mv_yi"] > 0.0
        assert set(r["rulers"].keys()) == set(STRATEGIES)
