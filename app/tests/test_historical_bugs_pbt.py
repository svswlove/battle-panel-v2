# -*- coding: utf-8 -*-
"""Historical Bugs -> Property-Based Tests (Mission 3).

Runs deterministic, zero-external-dependency property-based tests covering all
75 historical `fix` commits in `git log --grep=fix -i` (zero `create_app()` calls,
fast <10s execution), plus 100% traceability verification against
`docs/BUG_TO_PBT_MAP.md`.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.tests import (
    _prop,
    pbt_matching_paper,
    pbt_numeric_chart,
    pbt_quotes_feed,
    pbt_replay_pit,
    pbt_security_contracts,
)

ROOT = Path(__file__).resolve().parents[2]
MAP_DOC = ROOT / "docs" / "BUG_TO_PBT_MAP.md"


# ---- 0. Micro-framework self-properties ----


def test_pbt_framework_determinism_and_shrinking() -> None:
    """_prop.py produces identical streams for identical seeds and shrinks counterexamples."""
    gen = _prop.tuples(_prop.integers(0, 500), _prop.lists(_prop.integers(-50, 50), 0, 8))
    s1: list = []
    s2: list = []
    _prop.check_property("det_check", gen, lambda x: s1.append(x), trials=40, seed=12345)
    _prop.check_property("det_check", gen, lambda x: s2.append(x), trials=40, seed=12345)
    assert s1 == s2

    with pytest.raises(AssertionError) as exc_info:
        _prop.check_property(
            "shrink_check",
            _prop.integers(0, 1000),
            lambda n: n < 10,
            trials=80,
            seed=42,
        )
    msg = str(exc_info.value)
    assert "minimal counterexample: 10" in msg, f"expected shrunk counterexample 10, got:\n{msg}"


# ---- 1. Matching / Paper / Sim ----


def test_pbt_zero_volume_bar_fallback() -> None:
    pbt_matching_paper.prop_zero_volume_bar_fallback()


def test_pbt_etf_fee_and_stamp_duty_invariant() -> None:
    pbt_matching_paper.prop_etf_fee_and_stamp_duty_invariant()


def test_pbt_five_level_vwap_matching_bounds() -> None:
    pbt_matching_paper.prop_five_level_vwap_matching_bounds()


def test_pbt_cancel_lock_window_invariant() -> None:
    pbt_matching_paper.prop_cancel_lock_window_invariant()


def test_pbt_limit_board_sealed_detection() -> None:
    pbt_matching_paper.prop_limit_board_sealed_detection()


def test_pbt_pre_open_auction_matching_and_intraday_pnl() -> None:
    pbt_matching_paper.prop_pre_open_auction_matching_and_intraday_pnl()


def test_pbt_cond_target_tol_validator_and_preopen_marker() -> None:
    pbt_matching_paper.prop_cond_target_tol_validator_and_preopen_marker()


# ---- 2. Replay / PIT / Blind / Sim Shell ----


def test_pbt_blind_synth_dates_and_alias_non_leakage() -> None:
    pbt_replay_pit.prop_blind_synth_dates_and_alias_non_leakage()


def test_pbt_replay_preload_budget_and_cancellation() -> None:
    pbt_replay_pit.prop_replay_preload_budget_and_cancellation()


def test_pbt_sim_gz_json_reader_roundtrip() -> None:
    pbt_replay_pit.prop_sim_gz_json_reader_roundtrip()


def test_pbt_sim_shell_universe_header_and_teardown_contracts() -> None:
    pbt_replay_pit.prop_sim_shell_universe_header_and_teardown_contracts()


# ---- 3. Quotes / Feed / Live Collector / AMV Live ----


def test_pbt_quotes_normalize_idempotent_and_today_str() -> None:
    pbt_quotes_feed.prop_quotes_normalize_idempotent_and_today_str()


def test_pbt_live_collector_snapshot_mapping_and_bars_extraction() -> None:
    pbt_quotes_feed.prop_live_collector_snapshot_mapping_and_bars_extraction()


def test_pbt_global_us_hk_resolution_invariant() -> None:
    pbt_quotes_feed.prop_global_us_hk_resolution_invariant()


def test_pbt_local_daily_topup_and_amvlive_ttl_fallback() -> None:
    pbt_quotes_feed.prop_local_daily_topup_and_amvlive_ttl_fallback()


# ---- 4. Numerical / Scoring / Charting / Schema ----


def test_pbt_daxiao_spline_outlier_clamping() -> None:
    pbt_numeric_chart.prop_daxiao_spline_outlier_clamping()


def test_pbt_panel_scores_average_rank_ties_and_weight_norm() -> None:
    pbt_numeric_chart.prop_panel_scores_average_rank_ties_and_weight_norm()


def test_pbt_stock_dna_cs_pct_rank_bounds() -> None:
    pbt_numeric_chart.prop_stock_dna_cs_pct_rank_bounds()


def test_pbt_kline_intraday_avg_price_axis_clamp() -> None:
    pbt_numeric_chart.prop_kline_intraday_avg_price_axis_clamp()


def test_pbt_panic_calc_volume_dim_and_intraday_contracts() -> None:
    pbt_numeric_chart.prop_panic_calc_volume_dim_and_intraday_contracts()


def test_pbt_selection_filters_and_sector_ma10_contracts() -> None:
    pbt_numeric_chart.prop_selection_filters_and_sector_ma10_contracts()


def test_pbt_amv_board_schema_healing_idempotent() -> None:
    pbt_numeric_chart.prop_amv_board_schema_healing_idempotent()


# ---- 5. Security / Frontend Contracts / Consistency / Ops & CI Hygiene ----


def test_pbt_review_and_concept_html_xss_sanitization() -> None:
    pbt_security_contracts.prop_review_and_concept_html_xss_sanitization()


def test_pbt_review_svg_path_containment() -> None:
    pbt_security_contracts.prop_review_svg_path_containment()


def test_pbt_check_panel_consistency_c1_c2_invariants() -> None:
    pbt_security_contracts.prop_check_panel_consistency_c1_c2_invariants()


def test_pbt_frontend_esm_style_theme_and_dom_contracts() -> None:
    pbt_security_contracts.prop_frontend_esm_style_theme_and_dom_contracts()


def test_pbt_ops_portable_ci_and_optional_dep_hygiene() -> None:
    pbt_security_contracts.prop_ops_portable_ci_and_optional_dep_hygiene()


# ---- 6. 100% Traceability Gate against docs/BUG_TO_PBT_MAP.md ----


def _find_git() -> str | None:
    for cand in (
        os.environ.get("GIT_EXE"),
        shutil.which("git"),
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files\HanaAgent\resources\git\cmd\git.exe",
    ):
        if cand and Path(cand).is_file():
            return cand
    return None


def test_pbt_bug_map_100_percent_traceability() -> None:
    """Every commit matched by `git log --grep=fix -i` is mapped in docs/BUG_TO_PBT_MAP.md
    and every referenced test function exists in this module."""
    assert MAP_DOC.is_file(), f"missing {MAP_DOC}"
    doc_text = MAP_DOC.read_text(encoding="utf-8")

    # Parse markdown table rows: | `sha` | YYYY-MM-DD | ... | `test_pbt_...` |
    mapped_shas: dict[str, str] = {}
    for line in doc_text.splitlines():
        m = re.match(r"^\|\s*`([0-9a-f]{7})`\s*\|\s*\d{4}-\d{2}-\d{2}\s*\|.*\|\s*`(test_pbt_[a-z0-9_]+)`\s*\|$", line)
        if m:
            mapped_shas[m.group(1)] = m.group(2)

    assert len(mapped_shas) >= 75, f"expected >= 75 mapped commits, found {len(mapped_shas)}"

    # Every referenced test function must actually exist and be callable here
    g = globals()
    missing_fns = sorted({fn for fn in mapped_shas.values() if not callable(g.get(fn))})
    assert not missing_fns, f"BUG_TO_PBT_MAP references missing test functions: {missing_fns}"

    # Verify against live git log when git is available (skips gracefully in shallow tarball)
    git_exe = _find_git()
    if git_exe and (ROOT / ".git").exists():
        proc = subprocess.run(
            [git_exe, "-C", str(ROOT), "log", "--grep=fix", "-i", "--format=%h %s"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        non_fix_meta = re.compile(r"^(?:test|docs|chore|ci|style|refactor|perf)(?:\([^)]*\))?:", re.I)
        live_shas: list[str] = []
        for raw in proc.stdout.splitlines():
            parts = raw.strip().split(" ", 1)
            if not parts or not parts[0]:
                continue
            sha, subj = parts[0], (parts[1] if len(parts) > 1 else "")
            if non_fix_meta.match(subj):
                continue
            live_shas.append(sha)
        unmapped = [s for s in live_shas if s not in mapped_shas]
        assert not unmapped, f"unmapped historical fix commits ({len(unmapped)}): {unmapped[:10]}"
