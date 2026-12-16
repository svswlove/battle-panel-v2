# -*- coding: utf-8 -*-
"""Domain 1: Financial Accounting & Ledger Conservation helpers & stateful fuzzers.

Covers:
  - app/plugins/sim/matching.py (stateful fuzzer: buy/sell/partial/cancel/roll_day/dividend/split/cond_order)
  - app/plugins/paper/broker.py & app/plugins/paper/orders.py (stateful fuzzer + counterexample reproducers)
"""
from __future__ import annotations

import random
import tempfile
from typing import Any

from app.plugins.paper.broker import PaperBroker
from app.plugins.paper.orders import PaperOrderService
from app.plugins.sim import matching as sm
from app.plugins.sim.store import default_universe_state
from app.shared import ashare_matching as am


def _sim_cost_basis(state: dict[str, Any]) -> float:
    total = 0.0
    for pos in (state.get("positions") or {}).values():
        if not isinstance(pos, dict):
            continue
        for lot in pos.get("lots") or []:
            if isinstance(lot, dict) and int(lot.get("qty") or 0) > 0:
                total += int(lot["qty"]) * float(lot.get("cost_price") or 0.0)
    return total


def _assert_sim_invariants(state: dict[str, Any], *, tol: float = 1.5) -> None:
    """Verify all accounting & sellability invariants on a sim universe state."""
    cash = float(state["cash"])
    frozen_cash = float(state.get("frozen_cash") or 0.0)
    init_cash = float(state["initial_cash"])
    realized = float(state.get("realized_pnl") or 0.0)
    trade_date = str(state.get("trade_date") or "")

    assert cash >= -1e-6, f"Negative cash: {cash}"
    assert frozen_cash >= -1e-6, f"Negative frozen_cash: {frozen_cash}"
    assert frozen_cash <= cash + 1e-6, f"frozen_cash ({frozen_cash}) > cash ({cash})"

    cost_basis = _sim_cost_basis(state)
    # In sim/matching.py: buy fees are capitalized into lot.cost_price, sell fees are
    # deducted from realized_pnl, so exact conservation is:
    #   cash + sum(lot.qty * lot.cost_price) == initial_cash + realized_pnl
    lhs = cash + cost_basis
    rhs = init_cash + realized
    assert abs(lhs - rhs) <= tol, (
        f"Ledger conservation breached: cash({cash:.2f}) + cost_basis({cost_basis:.2f}) = {lhs:.2f} "
        f"!= initial_cash({init_cash:.2f}) + realized_pnl({realized:.2f}) = {rhs:.2f} "
        f"(diff={lhs - rhs:.4f})"
    )

    for code, pos in (state.get("positions") or {}).items():
        qty = int(pos.get("qty") or 0)
        avail = int(pos.get("available_qty") or 0)
        frozen_q = int(pos.get("frozen_qty") or 0)
        lots_qty = sum(int(l.get("qty") or 0) for l in (pos.get("lots") or []))
        assert qty > 0, f"Zero/negative position not cleaned: {code} qty={qty}"
        assert qty == lots_qty, f"Position qty ({qty}) != sum(lots) ({lots_qty}) for {code}"
        assert 0 <= avail <= qty, f"Sellable qty out of bounds: {avail} not in [0, {qty}] for {code}"
        assert 0 <= frozen_q <= qty, f"Frozen qty out of bounds: {frozen_q} not in [0, {qty}] for {code}"
        assert avail + frozen_q <= qty, f"avail({avail}) + frozen({frozen_q}) > qty({qty}) for {code}"

        # T+1 vs ETF T+0 sellability check
        if am.is_etf(code):
            assert avail == qty - frozen_q, f"ETF {code} should be T+0: avail={avail}, qty={qty}, frozen={frozen_q}"
        else:
            unlocked = sum(
                int(l["qty"])
                for l in (pos.get("lots") or [])
                if (l.get("locked") is False or str(l.get("buy_date") or "") < trade_date)
            )
            assert avail == max(0, unlocked - frozen_q), (
                f"Stock {code} T+1 mismatch: avail={avail}, unlocked={unlocked}, frozen={frozen_q}"
            )


def run_sim_ledger_fuzz(seed: int = 20261216, steps: int = 120) -> dict[str, int]:
    """Stateful fuzzer over sim/matching.py covering buy/sell/partial/cancel/roll_day/dividend/split/cond_order."""
    rng = random.Random(seed)
    day_num = 5
    cur_date = f"202601{day_num:02d}"
    st = default_universe_state(
        "inv_fuzz_u1",
        "InvariantFuzz",
        mode="tm_campaign",
        initial_cash=500000.0,
        trade_date=cur_date,
    )
    codes = ["000001.SZ", "600519.SH", "300750.SZ", "510300.SH", "159915.SZ"]
    prices = {c: (4.0 if am.is_etf(c) else 20.0) for c in codes}
    stats = {"buys": 0, "sells": 0, "partials": 0, "cancels": 0, "rolls": 0, "corp_actions": 0, "cond_triggers": 0}

    for step in range(steps):
        # Random walk prices
        for c in codes:
            step_pct = rng.uniform(-0.04, 0.04)
            prices[c] = am.round_price(max(0.5, prices[c] * (1.0 + step_pct)), c)

        action = rng.choices(
            ["buy", "sell", "pending_buy", "cancel_pending", "roll_day", "cond_eval"],
            weights=[28, 24, 14, 12, 12, 10],
            k=1,
        )[0]

        if action == "buy":
            c = rng.choice(codes)
            p = prices[c]
            qty = rng.randint(1, 10) * 100
            # Occasionally force partial fill via small bar volume
            vol_shares = qty * 2 if rng.random() < 0.35 else qty * 20
            bar = {"open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume_shares": vol_shares}
            ex, res = sm.execute_order(
                st,
                {"ts_code": c, "side": "BUY", "qty": qty, "order_type": "market"},
                bar=bar,
            )
            if ex is not None:
                stats["buys"] += 1
                if res["status"] == "PARTIAL":
                    stats["partials"] += 1
            sm.sync_frozen_fields(st)

        elif action == "sell":
            held = list((st.get("positions") or {}).keys())
            if held:
                c = rng.choice(held)
                pos = st["positions"][c]
                avail = sm.compute_available_qty(pos, cur_date, c, state=st)
                p = prices[c]
                bar = {"open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume_shares": 1000000}
                if avail >= 100:
                    qty = (rng.randint(1, avail // 100)) * 100
                elif avail > 0:
                    qty = avail  # odd-lot full clear
                else:
                    # Also test T+1 rejection when avail == 0
                    qty = 100
                ex, res = sm.execute_order(
                    st,
                    {"ts_code": c, "side": "SELL", "qty": qty, "order_type": "market"},
                    bar=bar,
                )
                if avail == 0:
                    assert ex is None and res["code"] == "INSUFFICIENT_T1_AVAILABLE"
                elif ex is not None:
                    stats["sells"] += 1
                sm.sync_frozen_fields(st)

        elif action == "pending_buy":
            c = rng.choice(codes)
            p = prices[c]
            limit_p = am.round_price(p * 0.96, c)
            qty = rng.randint(1, 5) * 100
            bar = {"open": p, "high": p * 1.01, "low": p * 0.99, "close": p, "volume_shares": 100000}
            ord_doc = {
                "order_id": f"po_{step}",
                "ts_code": c,
                "side": "BUY",
                "qty": qty,
                "filled_qty": 0,
                "price": limit_p,
                "order_type": "limit",
                "tif": "DAY",
            }
            res = sm.match_order(ord_doc, state=st, bar=bar)
            if res["status"] == "PENDING":
                st["pending_orders"].append(ord_doc)
                sm.sync_frozen_fields(st)

        elif action == "cancel_pending":
            if st["pending_orders"]:
                st["pending_orders"].pop(0)
                sm.sync_frozen_fields(st)
                stats["cancels"] += 1
                if not st["pending_orders"]:
                    assert st["frozen_cash"] == 0.0, f"Ghost frozen_cash after cancel: {st['frozen_cash']}"
                    assert all(int(p.get("frozen_qty") or 0) == 0 for p in st["positions"].values())

        elif action == "roll_day":
            day_num += 1
            # Use valid calendar dates across months
            m_idx = 1 + (day_num - 1) // 28
            d_idx = 1 + (day_num - 1) % 28
            cur_date = f"2026{m_idx:02d}{d_idx:02d}"
            cas = []
            held = list((st.get("positions") or {}).keys())
            if held and rng.random() < 0.4:
                c = rng.choice(held)
                # Integer-preserving split (1.0 or 2.0) + cash dividend
                m_fac = rng.choice([1.0, 2.0])
                c_div = rng.choice([0.0, 0.2, 0.5])
                cas.append({"ts_code": c, "event_date": cur_date, "m": m_fac, "c": c_div})
                stats["corp_actions"] += 1
            sm.roll_to_date(st, cur_date, corp_actions=cas, mark_prices=prices)
            stats["rolls"] += 1
            # Zero ghost freezes after DAY order expiration on roll_day
            assert st["pending_orders"] == []
            assert st["frozen_cash"] == 0.0

        elif action == "cond_eval":
            held = list((st.get("positions") or {}).keys())
            if held:
                c = rng.choice(held)
                p = prices[c]
                conds = [{
                    "cond_id": f"co_{step}",
                    "ts_code": c,
                    "type": "stop_loss",
                    "side": "SELL",
                    "qty": 100,
                    "trigger_price": am.round_price(p * 1.05, c),
                    "status": "ACTIVE",
                }]
                trig = sm.evaluate_cond_orders(
                    conds,
                    {c: {"open": p, "high": p, "low": p, "close": p}},
                    state=st,
                )
                if trig:
                    stats["cond_triggers"] += 1
                    t0_item = trig[0]
                    avail = sm.compute_available_qty(st["positions"][c], cur_date, c, state=st)
                    assert t0_item["t1_blocked"] == (avail <= 0)

        _assert_sim_invariants(st)

    # Final cleanup: expire remaining pending orders and verify zero ghost freezes
    st["pending_orders"] = []
    sm.sync_frozen_fields(st)
    assert st["frozen_cash"] == 0.0
    assert all(int(p.get("frozen_qty") or 0) == 0 for p in st["positions"].values())
    _assert_sim_invariants(st)
    return stats


def run_paper_ledger_conservation_fuzz(seed: int = 20261217, steps: int = 40) -> None:
    """Stateful fuzzer over PaperOrderService + PaperBroker (limit/cancel/match_pending/ETF T+0)."""
    rng = random.Random(seed)
    with tempfile.TemporaryDirectory() as td:
        broker = PaperBroker(state_dir=td, initial_cash=200000.0)
        svc = PaperOrderService(broker=broker, state_dir=td, session_ok=lambda: True)
        codes = ["510300.SH", "159915.SZ", "000001.SZ"]
        prices = {"510300.SH": 4.0, "159915.SZ": 2.5, "000001.SZ": 12.0}
        pending_ids: list[str] = []

        for _ in range(steps):
            for c in codes:
                prices[c] = am.round_price(max(0.5, prices[c] * (1.0 + rng.uniform(-0.015, 0.015))), c)
            c = rng.choice(codes)
            p = prices[c]
            t = am.tick_size(c)
            q = {
                "last": p,
                "asks": [{"price": am.round_price(p, c), "vol": 50}],
                "bids": [{"price": am.round_price(max(t, p - t), c), "vol": 50}],
                "fresh": True,
            }
            act = rng.choice(["buy_fill", "buy_pend", "sell_etf", "cancel", "match"])
            if act == "buy_fill":
                try:
                    svc.place(c, "buy", 100, price=p, order_type="limit", quote=q)
                except Exception:
                    pass
            elif act == "buy_pend":
                lp = am.round_price(p * 0.985, c)
                try:
                    res = svc.place(c, "buy", 100, price=lp, order_type="limit", quote=q)
                    oid = res["order"]["paper_order_id"]
                    if res["order"]["status"] in ("REPORTED", "PARTIAL"):
                        pending_ids.append(oid)
                except Exception:
                    pass
            elif act == "sell_etf":
                etf = rng.choice(["510300.SH", "159915.SZ"])
                avail = svc.available_qty(etf)
                if avail >= 100:
                    ep = prices[etf]
                    et = am.tick_size(etf)
                    eq = {
                        "last": ep,
                        "asks": [{"price": am.round_price(ep + et, etf), "vol": 50}],
                        "bids": [{"price": am.round_price(ep, etf), "vol": 50}],
                        "fresh": True,
                    }
                    try:
                        svc.place(etf, "sell", 100, price=ep, order_type="limit", quote=eq)
                    except Exception:
                        pass
            elif act == "cancel" and pending_ids:
                oid = pending_ids.pop(0)
                try:
                    svc.cancel_order(oid, ignore_cancel_lock=True)
                except Exception:
                    pass
            elif act == "match":
                qmap = {
                    code: {
                        "last": prices[code],
                        "asks": [{"price": am.round_price(prices[code] * 0.98, code), "vol": 50}],
                        "bids": [{"price": am.round_price(prices[code], code), "vol": 50}],
                        "fresh": True,
                    }
                    for code in codes
                }
                svc.match_pending(qmap)

            acct = broker.load_account()
            cash = float(acct["cash"])
            init_cash = float(acct["initial_cash"])
            realized = float(acct["realized_pnl"])
            cb = sum(
                int(pos["qty"]) * float(pos["cost_price"])
                for pos in (acct.get("positions") or {}).values()
            )
            assert cash >= -1e-6, f"Paper cash negative: {cash}"
            assert svc.frozen_cash() >= 0.0
            assert abs((cash + cb) - (init_cash + realized)) <= 1.0, (
                f"Paper conservation drift: cash={cash}, cb={cb}, init={init_cash}, realized={realized}"
            )

        # Cancel all remaining pending orders -> zero ghost freezes
        for r in broker.load_trades():
            if r.get("status") in ("REPORTED", "PARTIAL"):
                svc.cancel_order(r["paper_order_id"], ignore_cancel_lock=True)
        assert svc.frozen_cash() == 0.0, f"Ghost frozen_cash: {svc.frozen_cash()}"
        for c in codes:
            assert svc.frozen_qty(c) == 0, f"Ghost frozen_qty for {c}: {svc.frozen_qty(c)}"


def check_counterexample_paper_market_buy_overdraft() -> None:
    """COUNTEREXAMPLE #1: PaperOrderService.place() market BUY with ask1 > last breaches cash >= 0."""
    with tempfile.TemporaryDirectory() as td:
        b = PaperBroker(state_dir=td, initial_cash=1005.0)
        svc = PaperOrderService(broker=b, state_dir=td, session_ok=lambda: True)
        q = {
            "last": 10.0,
            "asks": [{"price": 10.20, "vol": 10}],
            "bids": [{"price": 9.99, "vol": 10}],
            "fresh": True,
        }
        try:
            svc.place("000001.SZ", "buy", 100, order_type="market", quote=q)
        except Exception:
            pass
        acct = b.load_account()
        assert acct["cash"] >= 0.0, (
            f"COUNTEREXAMPLE #1: cash went negative ({acct['cash']}) after market BUY when ask1(10.20) > last(10.00)"
        )


def check_counterexample_paper_cancel_retry_market_desync() -> None:
    """COUNTEREXAMPLE #2: PaperBroker.cancel(retry_market=True, bar=...) writes filled_qty without updating account."""
    with tempfile.TemporaryDirectory() as td:
        b = PaperBroker(state_dir=td, initial_cash=10000.0)
        r = b.order("000001.SZ", 100, 10.0, side="buy", order_type="limit", bar=None)
        oid = r["order_id"]
        ok = b.cancel(oid, retry_market=True, bar={"open": 10.5, "high": 10.6, "low": 10.4, "close": 10.5})
        assert ok is True
        tr = b.get_trade(oid)
        acct = b.load_account()
        # Invariant: if trade log records filled_qty > 0, account positions must reflect it (and vice versa).
        trade_filled = int(tr.get("filled_qty") or 0)
        pos_qty = int(((acct.get("positions") or {}).get("000001.SZ") or {}).get("qty") or 0)
        assert trade_filled == pos_qty, (
            f"COUNTEREXAMPLE #2: trade log has filled_qty={trade_filled} (status={tr['status']}), "
            f"but account position qty={pos_qty} (cash={acct['cash']})"
        )


def check_counterexample_paper_t1_injected_clock_bypass() -> None:
    """COUNTEREXAMPLE #3: PaperOrderService.available_qty ignores broker.clock() / pos.today_bought, bypassing T+1."""
    with tempfile.TemporaryDirectory() as td:
        # Injected historical clock (2025-01-05 10:30:00)
        b = PaperBroker(state_dir=td, initial_cash=100000.0, clock=lambda: 1736044200.0)
        svc = PaperOrderService(broker=b, state_dir=td, session_ok=lambda: True)
        q = {
            "last": 10.0,
            "asks": [{"price": 10.0, "vol": 100}],
            "bids": [{"price": 9.99, "vol": 100}],
            "fresh": True,
        }
        svc.place("000001.SZ", "buy", 100, order_type="limit", price=10.0, quote=q)
        avail = svc.available_qty("000001.SZ")
        assert avail == 0, (
            f"COUNTEREXAMPLE #3: non-ETF bought on T+0 has svc.available_qty={avail} (expected 0 under T+1)"
        )
