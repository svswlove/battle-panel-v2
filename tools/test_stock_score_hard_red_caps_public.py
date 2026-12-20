# -*- coding: utf-8 -*-
"""2026-12-19 个股打分引擎漏风口修复回归（panel-v2 同步版，纯内存合成）。

与生产同口径：
1. 主分硬红灯（cap649/c/d）与独立恶庄高危（dna_r3_tox>=0.90）穿透封顶全部 6 个 strat_scores，
   恶庄高危同时把 score_in_sector_v5 打成硬排雷红灯并让 strat_tags 首位带「独立恶庄高危」；
2. 蜈蚣图已换 2026-12-19 C_tight 真插针高频锯齿口径（低波天然豁免）；低波死鱼仍保留 69.9 软压。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

_spec = importlib.util.spec_from_file_location("_pv2_stock_score_engine", str(TOOLS / "stock_score_engine.py"))
E = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(E)

SIX_KEYS = {"B1", "B2", "BRICK", "B3", "NEEDLE", "F14_LEFT"}


def _clean_high_feats():
    return {
        "v5_base": 96.0,
        "f02_wave_stage": 2,
        "f02_wave_gain_pct": 18.0,
        "f04_break_quality": 2.0,
        "f05_overhang_turn": 8.0,
        "f06_ignite_dist_mid": 3.0,
        "f07_stop_sweet": True,
        "f09_breath_ratio": 1.35,
        "f10_down_clv_10d": 0.60,
        "f11_bear_exhaust": 0.70,
        "f18_sec_beat_resilience": 1.2,
        "ml_is_sa": True,
        "mcap_tier": E.MCAP_TIER_LARGE_CORE,
        "not_doubled_60d": True,
        "ret_20d": 12.0,
        "rs_in_sec_rank": 0.78,
        "p02_s1_cool_20d": False,
        "p02_s4_double_top_yin": False,
        "p02_hard_red": False,
        "is_dead_fish": False,
        "is_centipede": False,
    }


def test_strat_scores_schema_and_hard_red_caps():
    cfg = E.load_config()
    base = E.compute_v5_row_scores(_clean_high_feats(), cfg)
    assert set(base) == {"strat_scores", "strat_tags", "score_in_sector_v5", "sector_pinch", "sector_tags", "v5_quick_tags"}
    assert set(base["strat_scores"]) == SIX_KEYS
    assert min(base["strat_scores"].values()) > 64.9

    r_649 = E.compute_v5_row_scores(dict(_clean_high_feats(), cap649_hit=True), cfg)
    assert all(v <= 64.9 for v in r_649["strat_scores"].values())

    r_c = E.compute_v5_row_scores(dict(_clean_high_feats(), c_cap_hit=True), cfg)
    assert all(v <= 64.9 for v in r_c["strat_scores"].values())

    r_d = E.compute_v5_row_scores(dict(_clean_high_feats(), d_cap_hit=True), cfg)
    assert all(v <= 49.9 for v in r_d["strat_scores"].values())


def test_dna_tox_hard_red_everywhere_and_threshold_guard():
    cfg = E.load_config()
    base = E.compute_v5_row_scores(_clean_high_feats(), cfg)

    assert E.compute_v5_row_scores(dict(_clean_high_feats(), dna_r3_tox=0.8999), cfg) == base

    r_tox = E.compute_v5_row_scores(dict(_clean_high_feats(), dna_r3_tox=0.90), cfg)
    assert all(v <= 64.9 for v in r_tox["strat_scores"].values())
    assert r_tox["sector_pinch"] == "red"
    assert r_tox["score_in_sector_v5"] <= 39.9
    assert "独立恶庄高危" in r_tox["sector_tags"]
    for sk, tags in r_tox["strat_tags"].items():
        assert tags[0] == "独立恶庄高危", sk
        assert len(tags) <= 2, sk

    r_both = E.compute_v5_row_scores(dict(_clean_high_feats(), dna_r3_tox=0.95, d_cap_hit=True), cfg)
    assert all(v <= 49.9 for v in r_both["strat_scores"].values())


def test_low_vol_dead_fish_not_centipede_and_keeps_699_cap():
    cfg = E.load_config()
    res = E.compute_v5_row_scores(dict(_clean_high_feats(), is_dead_fish=True, is_centipede=False), cfg)
    assert all(v <= 69.9 for v in res["strat_scores"].values())
    assert res["strat_scores"]["B1"] == 69.9

    res_cent = E.compute_v5_row_scores(dict(_clean_high_feats(), is_centipede=True), cfg)
    assert all(v <= 64.9 for v in res_cent["strat_scores"].values())


def _feature_series(kind: str):
    n = 120
    if kind == "lowvol":
        o, h, l, c = np.full(n, 9.99), np.full(n, 10.05), np.full(n, 9.95), np.full(n, 10.0)
        v = np.full(n, 1_000_000.0)
        for k in range(100, n):
            base = 10.0 + (0.01 if k % 2 == 0 else -0.01)
            o[k], c[k], h[k], l[k] = base, base + 0.02, base + 0.12, base - 0.12
            v[k] = 8_000_000.0 if k % 3 == 0 else 800_000.0
    else:
        o, h, l, c = np.full(n, 10.0), np.full(n, 10.05), np.full(n, 9.95), np.full(n, 10.0)
        v = np.full(n, 1_000_000.0)
        for k in range(110, n):
            o[k], c[k], h[k], l[k], v[k] = 10.0, 10.01, 10.28, 9.80, 2_000_000.0
    fsh = np.full(n, 100_000_000.0)
    return o, h, l, c, v, fsh


def test_is_centipede_c_tight_and_lowvol_exempt():
    o, h, l, c, v, fsh = _feature_series("lowvol")
    rec_df = E.compute_single_stock_v6_features(o, h, l, c, v, fsh=fsh, code6="600001")
    assert rec_df["is_dead_fish"] is True
    assert rec_df["centipede_score"] == 0
    assert rec_df["is_centipede"] is False

    o2, h2, l2, c2, v2, fsh2 = _feature_series("pin")
    rec_pin = E.compute_single_stock_v6_features(o2, h2, l2, c2, v2, fsh=fsh2, code6="600001")
    assert rec_pin["centipede_score"] == 100
    assert rec_pin["is_centipede"] is True
