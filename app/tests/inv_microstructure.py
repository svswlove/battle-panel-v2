# -*- coding: utf-8 -*-
"""Domain 2: A-Share Microstructure & Pricing Algebra formal checks & fuzzers.

Covers app/shared/ashare_matching.py:
  - round_price idempotence & monotonicity
  - calc_limit_prices bounds, tick-alignment & symmetry across Main 10%, ChiNext/STAR 20%, BSE 30%, ST 5%, ETF
  - check_price_cage 2% / 10-tick bounds
  - match_order_book 5-level VWAP convex-hull & fill-qty conservation
  - calc_fees non-negativity, monotonicity, additivity, ETF zero stamp duty
"""
from __future__ import annotations

import random

from app.shared import ashare_matching as am

BOARD_CASES: tuple[tuple[str, str, float, float], ...] = (
    ("600519.SH", "贵州茅台", 0.10, 0.01),
    ("000001.SZ", "平安银行", 0.10, 0.01),
    ("600000.SH", "*ST测试", 0.05, 0.01),
    ("000002.SZ", "退市示例", 0.05, 0.01),
    ("300750.SZ", "宁德时代", 0.20, 0.01),
    ("688981.SH", "中芯国际", 0.20, 0.01),
    ("830799.BJ", "艾融软件", 0.30, 0.01),
    ("920001.BJ", "北交新码", 0.30, 0.01),
    ("510300.SH", "沪深300ETF", 0.10, 0.001),
    ("588000.SH", "科创50ETF", 0.20, 0.001),
    ("159915.SZ", "创业板ETF", 0.10, 0.001),
)


def check_round_price_idempotence_and_monotonicity(seed: int = 101, n_samples: int = 2000) -> None:
    rng = random.Random(seed)
    for code in ("000001.SZ", "510300.SH", "830799.BJ"):
        # Boundary half-tick tests (ROUND_HALF_UP)
        tick = am.tick_size(code)
        dec = am.price_decimals(code)
        assert am.round_price(tick * 1.5, code) == round(tick * 2, dec)
        assert am.round_price(tick * 2.5, code) == round(tick * 3, dec)

        vals = [rng.uniform(0.001, 5000.0) for _ in range(n_samples)]
        vals.sort()
        prev_r = -1.0
        for v in vals:
            r1 = am.round_price(v, code)
            r2 = am.round_price(r1, code)
            assert r1 == r2, f"round_price not idempotent: {v} -> {r1} -> {r2}"
            assert r1 >= prev_r - 1e-12, f"round_price not monotonic: {r1} < {prev_r}"
            prev_r = r1


def check_limit_prices_all_boards(seed: int = 102, n_samples: int = 300) -> None:
    rng = random.Random(seed)
    for code, name, expected_ratio, expected_tick in BOARD_CASES:
        assert am.price_limit_ratio(code, name) == expected_ratio, f"ratio mismatch for {code} {name}"
        assert am.tick_size(code) == expected_tick, f"tick mismatch for {code}"

        test_prices = [expected_tick, expected_tick * 5, 1.0, 2.345, 9.99, 10.0, 10.01, 100.0]
        test_prices.extend(rng.uniform(expected_tick * 2, 1000.0) for _ in range(n_samples))
        for raw_pc in test_prices:
            pc = am.round_price(raw_pc, code)
            if pc <= 0:
                continue
            up, dn = am.calc_limit_prices(pc, code, name)
            # Tick alignment
            assert up == am.round_price(up, code)
            assert dn == am.round_price(dn, code)
            # Ordering & floor
            assert dn >= expected_tick - 1e-12
            assert dn <= pc <= up, f"Limit ordering failed for {code} pc={pc}: dn={dn}, up={up}"
            # Symmetry bound: |(up - pc) - (pc - dn)| <= 1 tick (when dn > expected_tick floor)
            if dn > expected_tick + 1e-12:
                assert abs((up - pc) - (pc - dn)) <= expected_tick + 1e-9, (
                    f"Limit asymmetry > 1 tick for {code} pc={pc}: up={up}, dn={dn}"
                )


def check_price_cage_bounds(seed: int = 103, n_samples: int = 500) -> None:
    rng = random.Random(seed)
    for _ in range(n_samples):
        code = rng.choice(["000001.SZ", "300750.SZ", "510300.SH", "830799.BJ"])
        tick = am.tick_size(code)
        base = am.round_price(rng.uniform(tick * 20, 500.0), code)
        q = {"last": base, "asks": [{"price": base, "vol": 10}], "bids": [{"price": base, "vol": 10}]}

        buy_upper = am.round_price(max(base * 1.02, base + 10.0 * tick), code)
        ok_at, _ = am.check_price_cage("BUY", buy_upper, quote=q, ts_code=code)
        ok_above, _ = am.check_price_cage("BUY", am.round_price(buy_upper + tick, code), quote=q, ts_code=code)
        assert ok_at is True, f"BUY at upper cage {buy_upper} rejected (base={base})"
        assert ok_above is False, f"BUY above upper cage {buy_upper + tick} accepted (base={base})"

        sell_lower = max(tick, am.round_price(min(base * 0.98, base - 10.0 * tick), code))
        ok_at_s, _ = am.check_price_cage("SELL", sell_lower, quote=q, ts_code=code)
        assert ok_at_s is True, f"SELL at lower cage {sell_lower} rejected (base={base})"
        if sell_lower > tick + 1e-9:
            ok_below_s, _ = am.check_price_cage("SELL", am.round_price(sell_lower - tick, code), quote=q, ts_code=code)
            assert ok_below_s is False, f"SELL below lower cage {sell_lower - tick} accepted (base={base})"

        # Call auction exempts 2% cage
        ok_auc, _ = am.check_price_cage("BUY", buy_upper + 50 * tick, quote=q, ts_code=code, is_call_auction=True)
        assert ok_auc is True


def check_order_book_vwap_and_conservation(seed: int = 104, n_samples: int = 600) -> None:
    rng = random.Random(seed)
    for _ in range(n_samples):
        code = rng.choice(["000001.SZ", "300750.SZ", "688981.SH", "830799.BJ", "510300.SH"])
        tick = am.tick_size(code)
        base = am.round_price(rng.uniform(1.0, 300.0), code)
        asks = [{"price": am.round_price(base + i * tick, code), "vol": rng.randint(1, 30)} for i in range(5)]
        bids = [{"price": am.round_price(max(tick, base - (i + 1) * tick), code), "vol": rng.randint(1, 30)} for i in range(5)]
        q = {"last": base, "asks": asks, "bids": bids, "fresh": True}
        side = rng.choice(["BUY", "SELL"])
        otype = rng.choice(["market", "limit"])
        qty = rng.randint(1, 80) * 100
        lp = am.round_price(base + (2 * tick if side == "BUY" else -2 * tick), code) if otype == "limit" else None
        slip = rng.choice([0.0, 5.0, 10.0])

        res = am.match_order_book(
            side, qty, order_type=otype, limit_price=lp, quote=q, ts_code=code, slippage_bps=slip
        )
        assert res["filled_qty"] >= 0
        assert res["remaining_qty"] >= 0
        assert res["filled_qty"] + res["remaining_qty"] == qty
        consumed = res["levels_consumed"]
        assert sum(lv["qty"] for lv in consumed) == res["filled_qty"]

        if res["status"] in ("FILLED", "PARTIAL"):
            assert res["filled_qty"] > 0
            eff_prices = [lv["price"] for lv in consumed]
            # VWAP convex hull invariant
            assert min(eff_prices) - 1e-9 <= res["filled_price"] <= max(eff_prices) + 1e-9, (
                f"VWAP {res['filled_price']} outside convex hull [{min(eff_prices)}, {max(eff_prices)}]"
            )
            # Limit price respect
            if otype == "limit" and lp is not None:
                if side == "BUY":
                    assert res["filled_price"] <= lp + 1e-9
                else:
                    assert res["filled_price"] >= lp - 1e-9


def check_fee_algebra(seed: int = 105, n_samples: int = 500) -> None:
    rng = random.Random(seed)
    for code in ("000001.SZ", "600519.SH", "510300.SH", "159915.SZ", "588000.SH"):
        for side in ("BUY", "SELL"):
            # Zero and negative amounts -> zero fees
            assert am.calc_fees(side, 0.0, code)["total"] == 0.0
            assert am.calc_fees(side, -100.0, code)["total"] == 0.0

            amounts = sorted(rng.uniform(1.0, 5_000_000.0) for _ in range(n_samples))
            prev_total = -1.0
            for amt in amounts:
                f = am.calc_fees(side, amt, code)
                assert f["commission"] >= 0.0
                assert f["transfer_fee"] >= 0.0
                assert f["stamp_duty"] >= 0.0
                assert abs(f["total"] - round(f["commission"] + f["transfer_fee"] + f["stamp_duty"], 2)) <= 1e-9
                assert f["total"] >= prev_total - 1e-9, f"Fee not monotonic: {f['total']} < {prev_total}"
                prev_total = f["total"]
                # ETF and BUY stamp duty must be identically zero
                if side == "BUY" or am.is_etf(code):
                    assert f["stamp_duty"] == 0.0, f"Unexpected stamp_duty for {code} {side}: {f}"
                elif amt >= 100.0:
                    assert f["stamp_duty"] > 0.0
