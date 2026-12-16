# -*- coding: utf-8 -*-
"""Unified Formal Invariants, Proofs & Counterexample Hunter Test Suite (6 Domains).

Companion formal catalog: docs/INVARIANTS.md.
Confirmed-open production bugs discovered by the counterexample hunter are marked
with `@pytest.mark.xfail(strict=True, reason="COUNTEREXAMPLE #<id>: ...")`.
"""
from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from app.tests import inv_accounting, inv_bus_security, inv_microstructure, inv_numerical, inv_pit_blind
from themes.tools import validate_theme as vt

PANEL_V2_ROOT = Path(__file__).resolve().parents[2]
THEME_PACKS_DIR = PANEL_V2_ROOT / "themes" / "packs"


# ============================================================ Domain 1: Financial Accounting & Ledger Conservation


def test_domain1_sim_ledger_stateful_fuzz() -> None:
    stats = inv_accounting.run_sim_ledger_fuzz(seed=20261216, steps=150)
    assert stats["buys"] > 0 and stats["rolls"] > 0


def test_domain1_paper_ledger_conservation_fuzz() -> None:
    inv_accounting.run_paper_ledger_conservation_fuzz(seed=20261217, steps=40)


@pytest.mark.xfail(
    strict=True,
    reason="COUNTEREXAMPLE #1: PaperOrderService.place() market BUY checks cash against last instead of filled_price(ask1..5), causing cash < 0",
)
def test_domain1_ce1_paper_market_buy_negative_cash() -> None:
    inv_accounting.check_counterexample_paper_market_buy_overdraft()


@pytest.mark.xfail(
    strict=True,
    reason="COUNTEREXAMPLE #2: PaperBroker.cancel(retry_market=True, bar=...) sets status='CANCELLED' before _bookkeeping_locked, desyncing trades vs account",
)
def test_domain1_ce2_paper_cancel_retry_market_desync() -> None:
    inv_accounting.check_counterexample_paper_cancel_retry_market_desync()


@pytest.mark.xfail(
    strict=True,
    reason="COUNTEREXAMPLE #3: PaperOrderService.available_qty() uses wall-clock _today8() instead of broker.clock()/pos.today_bought, bypassing T+1 under injected clock",
)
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


@pytest.mark.xfail(
    strict=True,
    reason="COUNTEREXAMPLE #4: panel_scores.score_map/rank_trail fail to filter float('nan'), ranking NaN stock #1 with score 100.0",
)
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


@pytest.mark.xfail(
    strict=True,
    reason="COUNTEREXAMPLE #5: review._safe_svg_path accepts NUL byte and review._inline_svg_paper embeds unsanitized <script> tags",
)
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
