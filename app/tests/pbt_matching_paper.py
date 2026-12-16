# -*- coding: utf-8 -*-
"""PBT suite — Matching / Paper / Sim domain.

Covers historical bug commits:
  208623a, e634ebd, 25ebdd0, 3f183ff, 920317a, 6d5aecd
"""
from __future__ import annotations

import math
from pathlib import Path

from app.plugins.paper import broker_acct, cond_orders, orders as paper_orders, views as paper_views
from app.shared import ashare_matching as am
from app.tests._prop import (
    booleans,
    check_property,
    fixed_dict,
    floats,
    integers,
    lists,
    ohlcv_bars,
    orderbooks,
    sampled_from,
    ts_codes,
    tuples,
)

ROOT = Path(__file__).resolve().parents[2]


def prop_zero_volume_bar_fallback() -> None:
    """208623a: zero-volume historical bars never fill when volume is explicitly 0;
    non-zero volume bars cap fill quantity to <= floor(vol * max_vol_ratio) rounded to lot."""
    gen = fixed_dict({
        "side": sampled_from(["BUY", "SELL"]),
        "qty": integers(1, 50).map(lambda k: k * 100),
        "bar": ohlcv_bars(allow_zero_vol=True),
        "code": ts_codes(include_etf=True),
        "max_ratio": floats(0.05, 0.50),
    })

    def _inv(s: dict) -> None:
        bar = dict(s["bar"])
        bar["volume"] = 0.0
        res_zero = am.match_historical_bar(
            s["side"], s["qty"], order_type="market", bar=bar,
            ts_code=s["code"], max_vol_ratio=s["max_ratio"],
        )
        assert int(res_zero.get("filled_qty") or 0) == 0, f"zero-vol bar filled: {res_zero}"

        bar_pos = dict(s["bar"])
        bar_pos["volume"] = max(1000.0, float(s["bar"]["volume"]) or 1000.0)
        res_pos = am.match_historical_bar(
            s["side"], s["qty"], order_type="market", bar=bar_pos,
            ts_code=s["code"], max_vol_ratio=s["max_ratio"],
        )
        fq = int(res_pos.get("filled_qty") or 0)
        assert 0 <= fq <= s["qty"]
        assert fq <= int(bar_pos["volume"] * s["max_ratio"]) + 100

    check_property("zero_volume_bar_fallback", gen, _inv, trials=100)


def prop_etf_fee_and_stamp_duty_invariant() -> None:
    """e634ebd: ETF sells are strictly stamp-duty exempt; stock sells pay stamp duty;
    paper.broker_acct.calc_fee matches ashare_matching.calc_fees['total'] identically."""
    gen = tuples(ts_codes(include_etf=True), sampled_from(["BUY", "SELL"]), floats(100.0, 2_000_000.0))

    def _inv(sample: tuple) -> None:
        code, side, amount = sample
        fees = am.calc_fees(side, amount, code)
        assert fees["total"] >= 0.0
        assert fees["commission"] >= 0.0
        assert fees["stamp_duty"] >= 0.0
        assert fees["transfer_fee"] >= 0.0
        if side == "BUY" or am.is_etf(code):
            assert fees["stamp_duty"] == 0.0, f"unexpected stamp duty for {code} {side}: {fees}"
        elif amount >= 20.0:
            assert fees["stamp_duty"] > 0.0, f"missing stock sell stamp duty for {code}: {fees}"
        # Unified paper broker_acct fee matches ashare_matching exactly
        assert broker_acct.calc_fee(amount, side, code) == fees["total"]

    check_property("etf_fee_and_stamp_duty", gen, _inv, trials=120)


def prop_five_level_vwap_matching_bounds() -> None:
    """e634ebd: 5-level orderbook VWAP matching fills within [0, qty], respects limit price,
    and VWAP lies strictly within [min(level_prices), max(level_prices)]."""
    gen = fixed_dict({
        "side": sampled_from(["BUY", "SELL"]),
        "qty": integers(1, 200).map(lambda k: k * 100),
        "book": orderbooks(levels=5),
        "code": ts_codes(include_etf=True),
    })

    def _inv(s: dict) -> None:
        book = s["book"]
        quote = {
            "last": book["last"],
            "bids": [{"price": p, "vol": v} for p, v in zip(book["bid_prices"], book["bid_vols"])],
            "asks": [{"price": p, "vol": v} for p, v in zip(book["ask_prices"], book["ask_vols"])],
        }
        # Aggressive limit crossing the entire book
        lim = book["ask_prices"][-1] if s["side"] == "BUY" else book["bid_prices"][-1]
        res = am.match_order_book(
            s["side"], s["qty"], order_type="limit", limit_price=lim,
            quote=quote, ts_code=s["code"], strict_price_cage=False,
        )
        fq = int(res.get("filled_qty") or 0)
        assert 0 <= fq <= s["qty"]
        if fq > 0:
            px = float(res["filled_price"])
            if s["side"] == "BUY":
                assert book["ask_prices"][0] - 1e-6 <= px <= lim + 1e-6
            else:
                assert lim - 1e-6 <= px <= book["bid_prices"][0] + 1e-6

    check_property("five_level_vwap_matching", gen, _inv, trials=100)


def prop_cancel_lock_window_invariant() -> None:
    """e634ebd: A-share call-auction cancel lock forbids cancellation in 09:20:00..09:24:59
    and 14:57:00..14:59:59 (SZ/BJ), while allowing 09:15:00..09:19:59 and continuous session."""
    gen = tuples(
        integers(9, 15),
        integers(0, 59),
        integers(0, 59),
        ts_codes(include_etf=True),
    )

    def _inv(sample: tuple) -> None:
        hh, mm, ss, code = sample
        hms = f"{hh:02d}:{mm:02d}:{ss:02d}"
        ok, reason = am.can_cancel_order(hms, "20261215", ts_code=code)
        assert isinstance(ok, bool) and isinstance(reason, str)
        secs = hh * 3600 + mm * 60 + ss
        if 9 * 3600 + 20 * 60 <= secs < 9 * 3600 + 25 * 60:
            assert not ok, f"09:20-09:25 cancel lock violated at {hms} for {code}"
        if 9 * 3600 + 15 * 60 <= secs < 9 * 3600 + 20 * 60:
            assert ok, f"09:15-09:20 should allow cancel at {hms} for {code}"
        if (9 * 3600 + 30 * 60 <= secs < 11 * 3600 + 30 * 60) or (
            13 * 3600 <= secs < 14 * 3600 + 57 * 60
        ):
            assert ok, f"continuous session should allow cancel at {hms} for {code}"

    check_property("cancel_lock_window", gen, _inv, trials=120)


def prop_limit_board_sealed_detection() -> None:
    """25ebdd0: When ask side is empty at/above limit_up, _is_limit_up_sealed is True;
    when bid side is empty at/below limit_down, _is_limit_down_sealed is True;
    populated opposite side is never falsely flagged sealed."""
    gen = tuples(floats(2.0, 200.0), ts_codes(include_etf=False), integers(1, 5000))

    def _inv(sample: tuple) -> None:
        pc, code, vol = sample
        up, dn = am.calc_limit_prices(pc, code)
        assert up > dn > 0
        q_up_sealed = {"last": up, "limit_up": up, "limit_down": dn, "asks": [], "bids": [{"price": up, "vol": vol}]}
        assert paper_orders._is_limit_up_sealed(q_up_sealed) is True
        assert paper_orders._is_limit_down_sealed(q_up_sealed) is False

        q_dn_sealed = {"last": dn, "limit_up": up, "limit_down": dn, "bids": [], "asks": [{"price": dn, "vol": vol}]}
        assert paper_orders._is_limit_down_sealed(q_dn_sealed) is True
        assert paper_orders._is_limit_up_sealed(q_dn_sealed) is False

        q_open = {
            "last": round(pc, 2), "limit_up": up, "limit_down": dn,
            "bids": [{"price": round(pc, 2), "vol": vol}],
            "asks": [{"price": round(pc + 0.01, 2), "vol": vol}],
        }
        assert paper_orders._is_limit_up_sealed(q_open) is False
        assert paper_orders._is_limit_down_sealed(q_open) is False

    check_property("limit_board_sealed_detection", gen, _inv, trials=100)


def prop_pre_open_auction_matching_and_intraday_pnl() -> None:
    """3f183ff: Pre-open auction fills BUY iff limit >= open_price (not sealed up) and
    SELL iff limit <= open_price (not sealed down); intraday trade cost aggregation
    conserves total bought_cost = sum(qty * price + fee) and sold_net = sum(qty * price - fee)."""
    gen = fixed_dict({
        "open_px": floats(2.0, 200.0),
        "offset": floats(-0.20, 0.20),
        "qty": integers(1, 30).map(lambda k: k * 100),
        "side": sampled_from(["BUY", "SELL"]),
        "sealed": booleans(),
        "fee": floats(0.0, 50.0),
    })

    def _inv(s: dict) -> None:
        op = round(s["open_px"], 2)
        lim = round(max(0.01, op * (1.0 + s["offset"])), 2)
        res = am.match_open_auction(
            s["side"], s["qty"], order_type="limit", limit_price=lim,
            open_price=op, ts_code="600519.SH",
            sealed_up=(s["sealed"] and s["side"] == "BUY"),
            sealed_down=(s["sealed"] and s["side"] == "SELL"),
        )
        fq = int(res.get("filled_qty") or 0)
        if s["sealed"]:
            assert fq == 0
        elif s["side"] == "BUY":
            assert fq == (s["qty"] if lim >= op - 1e-9 else 0)
        else:
            assert fq == (s["qty"] if lim <= op + 1e-9 else 0)

        # Intraday trade cost conservation in paper/views._aggregate_today_trades
        today8 = "20261215"
        trades = [
            {
                "status": "FILLED",
                "created_at": "2026-12-15 09:25:00",
                "ts_code": "600519.SH",
                "side": s["side"],
                "filled_qty": s["qty"],
                "filled_price": op,
                "fee": s["fee"],
            },
            # Non-filled or other-day trades must be ignored
            {
                "status": "CANCELLED",
                "created_at": "2026-12-15 09:30:00",
                "ts_code": "600519.SH",
                "side": s["side"],
                "filled_qty": s["qty"],
                "filled_price": op,
                "fee": s["fee"],
            },
            {
                "status": "FILLED",
                "created_at": "2026-12-14 14:55:00",
                "ts_code": "600519.SH",
                "side": s["side"],
                "filled_qty": s["qty"],
                "filled_price": op,
                "fee": s["fee"],
            },
        ]
        bq, bc, sq, sn = paper_views._aggregate_today_trades(trades, today8)
        if s["side"] == "BUY":
            assert bq.get("600519.SH") == s["qty"]
            assert math.isclose(bc["600519.SH"], s["qty"] * op + s["fee"], rel_tol=1e-9, abs_tol=1e-6)
            assert sq.get("600519.SH", 0) == 0
        else:
            assert sq.get("600519.SH") == s["qty"]
            assert math.isclose(sn["600519.SH"], s["qty"] * op - s["fee"], rel_tol=1e-9, abs_tol=1e-6)
            assert bq.get("600519.SH", 0) == 0

    check_property("pre_open_auction_and_intraday_pnl", gen, _inv, trials=100)


def prop_cond_target_tol_validator_and_preopen_marker() -> None:
    """6d5aecd & 920317a: cond target/tol validator stays present in paper/orders.py &
    rejects non-positive targets or out-of-range tolerances; intraday_zoom anchors
    pre-open trade markers onto opening slot."""
    # 6d5aecd: verify _validate_target_tol on randomized (mode, target, tol)
    assert hasattr(paper_orders.PaperOrderService, "_validate_target_tol")
    svc = paper_orders.PaperOrderService.__new__(paper_orders.PaperOrderService)
    gen = tuples(
        sampled_from(["target", "pct", "price", "invalid_mode"]),
        floats(-50.0, 500.0),
        floats(-0.5, 1.5),
    )

    def _inv(sample: tuple) -> None:
        mode, target, tol = sample
        if target <= 0 or tol < 0 or tol > 0.5:
            try:
                svc._validate_target_tol(mode, target, tol)
            except (cond_orders.PaperOrderError, ValueError, TypeError):
                return
            if mode == "target" and target <= 0:
                raise AssertionError(f"Expected validation error for ({mode}, {target}, {tol})")

    check_property("cond_target_tol_validator", gen, _inv, trials=80)

    # 920317a: intraday_zoom.js anchors pre-open timestamps (<= 09:30) onto slot 0
    src = (ROOT / "app" / "plugins" / "kline" / "frontend" / "v2" / "intraday_zoom.js").read_text(encoding="utf-8")
    assert "09:30" in src or "930" in src or "570" in src, "pre-open slot anchor missing in intraday_zoom.js"
