# -*- coding: utf-8 -*-
"""Unified Formal Invariants, Proofs & Counterexample Hunter Test Suite (10 Domains).

Companion formal catalog: docs/INVARIANTS.md.
Confirmed-open production bugs discovered by the counterexample hunter are marked
with `@pytest.mark.xfail(strict=True, reason="CE #<id>: ...")`.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from app.tests import inv_accounting, inv_bus_security, inv_microstructure, inv_numerical, inv_pit_blind, inv_round2
from themes.tools import validate_theme as vt

PANEL_V2_ROOT = Path(__file__).resolve().parents[2]
THEME_PACKS_DIR = PANEL_V2_ROOT / "themes" / "packs"


# ============================================================ Domain 1: Financial Accounting & Ledger Conservation


def test_domain1_sim_ledger_stateful_fuzz() -> None:
    stats = inv_accounting.run_sim_ledger_fuzz(seed=20261216, steps=150)
    assert stats["buys"] > 0 and stats["rolls"] > 0


def test_domain1_paper_ledger_conservation_fuzz() -> None:
    inv_accounting.run_paper_ledger_conservation_fuzz(seed=20261217, steps=40)


def test_domain1_ce1_paper_market_buy_negative_cash() -> None:
    inv_accounting.check_counterexample_paper_market_buy_overdraft()


def test_domain1_ce2_paper_cancel_retry_market_desync() -> None:
    inv_accounting.check_counterexample_paper_cancel_retry_market_desync()


def test_domain1_ce3_paper_t1_injected_clock_bypass() -> None:
    inv_accounting.check_counterexample_paper_t1_injected_clock_bypass()


# ============================================================ Domain 2: A-Share Microstructure & Pricing Algebra


def test_domain2_round_price_idempotence_and_monotonicity() -> None:
    inv_microstructure.check_round_price_idempotence_and_monotonicity()


def test_domain2_limit_prices_all_boards_and_symmetry() -> None:
    inv_microstructure.check_limit_prices_all_boards()


def test_domain2_price_cage_2pct_bounds() -> None:
    inv_microstructure.check_price_cage_bounds()


def test_domain2_order_book_vwap_convex_hull_and_conservation() -> None:
    inv_microstructure.check_order_book_vwap_and_conservation()


def test_domain2_fee_algebra_and_etf_zero_stamp_duty() -> None:
    inv_microstructure.check_fee_algebra()


# ============================================================ Domain 3: Causal / PIT Non-Interference & Blind Isolation


def test_domain3_pit_non_interference_all_15_veiled_tables() -> None:
    checked = inv_pit_blind.check_pit_non_interference_all_tables()
    assert checked >= 15


def test_domain3_sim_context_and_cache_scope_isolation() -> None:
    inv_pit_blind.check_sim_context_and_cache_scope_isolation()


def test_domain3_blind_mode_bijection_and_zero_leakage() -> None:
    inv_pit_blind.check_blind_mode_bijection_and_zero_leakage()


# ============================================================ Domain 4: Numerical & Statistical Invariants


def test_domain4_amv_contrib_exact_conservation_and_telescoping() -> None:
    inv_numerical.check_amv_contrib_conservation()


def test_domain4_panel_scores_permutation_tie_and_bounds() -> None:
    inv_numerical.check_panel_scores_invariants()


def test_domain4_ce4_panel_scores_nan_poisoning() -> None:
    inv_numerical.check_counterexample_panel_scores_nan_poisoning()


def test_domain4_amv_regime_state_consistency() -> None:
    inv_numerical.check_amv_regime_invariants()


def test_domain4_daxiao_and_kline_indicators_bounds() -> None:
    inv_numerical.check_daxiao_and_kline_indicators()


# ============================================================ Domain 5: Plugin Bus DAG & Sandbox Security Invariants


def test_domain5_plugin_bus_dag_randomized_fuzz() -> None:
    inv_bus_security.check_plugin_dag_fuzz()


def test_domain5_path_traversal_containment() -> None:
    inv_bus_security.check_path_traversal_containment()


def test_domain5_ce5_review_svg_paper_xss_and_nul() -> None:
    inv_bus_security.check_counterexample_review_svg_paper_xss_and_nul()


def test_domain5_scrub_recursive_secret_redaction() -> None:
    inv_bus_security.check_scrub_recursive_completeness()


# ============================================================ Domain 6: Theme System Invariants


def test_domain6_official_theme_packs_wcag_aa_and_ashare_semantics() -> None:
    """Every official theme pack in themes/packs/ satisfies WCAG AA >= 4.5:1 & A-share red-up / green-down."""
    pack_dirs = [p for p in sorted(THEME_PACKS_DIR.iterdir()) if p.is_dir() and not p.name.startswith(("_", "."))]
    assert len(pack_dirs) >= 4, f"Expected >= 4 official theme packs, got {[p.name for p in pack_dirs]}"

    for pack_dir in pack_dirs:
        rep = vt.validate_pack_dir(pack_dir, allow_builtin_id=True, strict=True, check_node=False)
        assert rep["ok"] is True, f"Theme pack {pack_dir.name} failed strict validation: {rep['errors']} / {rep['warnings']}"
        assert rep["contrast"]["fg_card"] >= 4.5, f"{pack_dir.name} fg_card contrast < 4.5"
        assert rep["contrast"]["fg_bg"] >= 4.5, f"{pack_dir.name} fg_bg contrast < 4.5"

        # Independent direct verification of effective --up (red) and --down (green)
        raw = json.loads((pack_dir / "theme.json").read_text(encoding="utf-8"))
        manifest, _ = vt.normalize_manifest(raw)
        effective = vt.derive_tokens_from_colors(
            str(manifest.get("base") or "dark"),
            manifest.get("colors") if isinstance(manifest.get("colors"), dict) else None,
        )
        up_rgb = vt._parse_hex(effective["--up"])
        dn_rgb = vt._parse_hex(effective["--down"])
        assert up_rgb is not None and up_rgb[0] > up_rgb[1] + 35 and up_rgb[0] > up_rgb[2] + 35
        assert dn_rgb is not None and dn_rgb[1] > dn_rgb[0] + 15
        assert effective.get("--card-blur", "none").strip().lower() == "none"


def test_domain6_contrast_ratio_algebra_and_pick_on_color() -> None:
    """Algebraic invariants on WCAG contrast_ratio: symmetry, reflexivity (1.0), bounds [1, 21], optimal _pick_on_color."""
    rng = random.Random(601)
    assert abs(vt.contrast_ratio("#000000", "#ffffff") - 21.0) < 1e-6
    for _ in range(300):
        c1 = f"#{rng.randint(0, 0xFFFFFF):06x}"
        c2 = f"#{rng.randint(0, 0xFFFFFF):06x}"
        assert abs(vt.contrast_ratio(c1, c1) - 1.0) < 1e-9
        r12 = vt.contrast_ratio(c1, c2)
        r21 = vt.contrast_ratio(c2, c1)
        assert abs(r12 - r21) < 1e-12
        assert 1.0 - 1e-9 <= r12 <= 21.0 + 1e-9
        on_c = vt._pick_on_color(c1)
        assert on_c in ("#0b111c", "#ffffff")
        assert vt.contrast_ratio(c1, on_c) >= 4.0


# ============================================================ Domain 7: Sim Replay / Dojo PIT & Corporate Actions


def test_domain7_timestamp_and_daily_watermark_boundaries() -> None:
    inv_round2.check_domain7_timestamp_watermark_boundaries()


def test_domain7_corp_action_conservation_and_idempotence_fuzz() -> None:
    inv_round2.check_domain7_corp_action_conservation_fuzz()


def test_domain7_dojo_blind_kline_intraday_view_zero_leak() -> None:
    inv_round2.check_domain7_dojo_blind_kline_intraday_view_zero_leak()


def test_domain7_ce6_dojo_blind_pending_order_id_date_leak() -> None:
    inv_round2.check_domain7_ce6_dojo_blind_pending_order_id_date_leak()


# ============================================================ Domain 8: Pluggable Quotes/Feed Security & Symbol Algebra


def test_domain8_hist_allowed_methods_whitelist_fuzz() -> None:
    inv_round2.check_domain8_hist_allowed_methods_whitelist_fuzz()


def test_domain8_global_symbol_algebra_valid_cases() -> None:
    inv_round2.check_domain8_global_symbol_algebra_valid_cases()


def test_domain8_ce7_quotes_normalize_unvalidated_prefix() -> None:
    inv_round2.check_domain8_ce7_quotes_normalize_unvalidated_prefix()


def test_domain8_replay_fail_closed_all_facades() -> None:
    inv_round2.check_domain8_replay_fail_closed_all_facades()


# ============================================================ Domain 9: Core HTTP Security & Control-Plane Isolation


def test_domain9_csrf_origin_and_sim_blocked_paths() -> None:
    inv_round2.check_domain9_csrf_origin_and_sim_blocked_paths()


def test_domain9_ce8_csrf_schemeless_null_referer_bypass() -> None:
    inv_round2.check_domain9_ce8_csrf_schemeless_null_referer_bypass()


def test_domain9_ce9_plugin_asset_intra_plugin_traversal() -> None:
    inv_round2.check_domain9_ce9_plugin_asset_intra_plugin_traversal()


def test_domain9_ce10_themes_write_missing_replay_guard() -> None:
    inv_round2.check_domain9_ce10_themes_write_missing_replay_guard()


# ============================================================ Domain 10: Domain Plugin Numerical & XSS Robustness


def test_domain10_valid_numerical_and_news_cleaning() -> None:
    inv_round2.check_domain10_valid_numerical_and_news_cleaning()


def test_domain10_ce11_numerical_nan_inf_zero_crashes() -> None:
    inv_round2.check_domain10_ce11_numerical_nan_inf_zero_crashes()


def test_domain10_ce12_xss_sanitizer_bypasses() -> None:
    inv_round2.check_domain10_ce12_xss_sanitizer_bypasses()
