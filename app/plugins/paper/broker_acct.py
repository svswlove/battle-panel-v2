# -*- coding: utf-8 -*-
"""paper_broker 账户记账、日终估值与保护单辅助 Mixin。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.plugins.paper import state
from app.shared import ashare_matching

COMMISSION_RATE = 0.0001
MIN_COMMISSION = 0.0
STAMP_RATE = 0.0005
TRANSFER_RATE = 0.00001

NON_EQUITY_COLLATERAL_CODES = ("888880.SH", "131990.SZ")
NON_EQUITY_COLLATERAL_PREFIXES = ("204", "1318")


def calc_fee(amount: float, side: str, ts_code: str = "") -> float:
    """单笔交易费用（元，四舍五入到分；委托 ashare_matching.calc_fees，ETF 卖出免印花税）。"""
    return ashare_matching.calc_fees(
        side,
        amount,
        ts_code,
        commission_rate=COMMISSION_RATE,
        min_commission=MIN_COMMISSION,
        transfer_fee_rate=TRANSFER_RATE,
        stamp_duty_rate=STAMP_RATE,
    )["total"]


def is_non_equity_collateral(code: str) -> bool:
    """非权益抵押位判据（逆回购/标准券类工具）。"""
    c = str(code or "").upper()
    if not c:
        return False
    if c in NON_EQUITY_COLLATERAL_CODES:
        return True
    return c.split(".", 1)[0].startswith(NON_EQUITY_COLLATERAL_PREFIXES)


class _BrokerAcctMixin:
    """PaperBroker 的独立账本、成交记账、对账补记与日终重估方法集。"""

    def _roll_day(self, acct: Dict[str, Any]) -> bool:
        today = self._now_str()[:10]
        if acct.get("trade_date") == today:
            return False
        for p in (acct.get("positions") or {}).values():
            if not isinstance(p, dict):
                continue
            p["today_bought"] = 0
            p["available_qty"] = int(p.get("qty") or 0)
        acct["trade_date"] = today
        return True

    def roll_day(self, date: Optional[str] = None) -> None:
        with self._ledger_lock(self.paper_account_path):
            acct = self._load_account()
            for p in (acct.get("positions") or {}).values():
                if isinstance(p, dict):
                    p["today_bought"] = 0
                    p["available_qty"] = int(p.get("qty") or 0)
            acct["trade_date"] = self._now_str()[:10]
            self._save_account(acct)

    def _load_account(self) -> Dict[str, Any]:
        doc = state.read_json(self.paper_account_path, None)
        acct = doc if isinstance(doc, dict) and "cash" in doc else None
        if acct is None:
            acct = {
                "initial_cash": self.initial_cash, "cash": self.initial_cash,
                "positions": {}, "realized_pnl": 0.0,
                "equity_curve": [{"date": self._now_str()[:10], "total": self.initial_cash}],
                "stats": {"win_rate": 0.0, "closed_trades": 0, "wins": 0},
                "updated_at": self._now_str(),
            }
        self._roll_day(acct)
        return acct

    def _save_account(self, acct: Dict[str, Any], trades: Optional[List[Dict[str, Any]]] = None) -> None:
        acct["stats"] = self._win_stats(trades=trades)
        state.atomic_write_json(
            self.paper_account_path, acct, audit_event="account.save",
            detail="cash=%.2f positions=%d"
                   % (float(acct.get("cash") or 0), len(acct.get("positions") or {})),
        )

    def _bookkeeping(self, record: Dict[str, Any], bar: Optional[Dict[str, Any]] = None) -> None:
        with self._ledger_lock(self.paper_account_path):
            return self._bookkeeping_locked(record, bar)

    @staticmethod
    def _same_day_marks(acct: Dict[str, Any], day: str) -> Optional[Dict[str, float]]:
        for c in reversed(acct.get("equity_curve") or []):
            if not isinstance(c, dict) or c.get("date") != day:
                continue
            marks = c.get("marks")
            if c.get("mtm_source") == "close" and isinstance(marks, dict) and marks:
                return marks
            return None
        return None

    def _marked_equity(self, acct: Dict[str, Any], day: str,
                       closes: Optional[Dict[str, float]] = None,
                       prev_marks: Optional[Dict[str, float]] = None) -> Tuple[float, Dict[str, Any]]:
        cash = float(acct.get("cash") or 0)
        held = {str(c): p for c, p in (acct.get("positions") or {}).items()
                if isinstance(p, dict) and int(p.get("qty") or 0) > 0}
        if not held:
            return round(cash, 2), {"mtm": True, "mtm_source": "close", "missing": [], "marks": {}}
        if closes is None:
            provider = self.close_price_provider or (lambda codes, day_: {})
            try:
                raw = provider(list(held.keys()), day) or {}
                raw = dict(raw) if hasattr(raw, "items") else {}
            except Exception:  # noqa: BLE001
                raw = {}
            closes = {}
            for k, v in raw.items():
                try:
                    if float(v) > 0:
                        closes[str(k)] = float(v)
                except (TypeError, ValueError):
                    continue
        missing: List[str] = []
        marks: Dict[str, float] = {}
        mv = 0.0
        for code, pos in held.items():
            px = closes.get(code)
            if px is None and prev_marks:
                try:
                    cand = float(prev_marks.get(code) or 0)
                except (TypeError, ValueError):
                    cand = 0.0
                if cand > 0:
                    px = cand
            if px is None:
                px = float(pos.get("cost_price") or 0)
                missing.append(code)
            else:
                marks[code] = float(px)
            mv += int(pos.get("qty") or 0) * float(px)
        missing.sort()
        meta: Dict[str, Any] = {
            "mtm": True,
            "mtm_source": "close" if not missing else "cost_fallback",
            "missing": missing, "marks": marks,
        }
        if missing:
            meta["mtm_note"] = "收盘价缺失持仓按成本价口径估值（停牌/数据缺失）"
        return round(cash + mv, 2), meta

    def _bookkeeping_locked(
        self,
        record: Dict[str, Any],
        bar: Optional[Dict[str, Any]] = None,
        *,
        persist_trade: bool = True,
        trades: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        if record.get("status") not in ("FILLED", "PARTIAL"):
            return
        qty = int(record.get("filled_qty") or 0)
        price = float(record.get("filled_price") or 0)
        if qty <= 0 or price <= 0:
            return
        acct = self._load_account()
        acct.setdefault("positions", {})
        code = record["ts_code"]
        if record["side"] == "BUY":
            amt = round(qty * price, 2)
            fee = calc_fee(amt, "BUY", ts_code=code)
            record["fee"] = fee
            if persist_trade and record.get("paper_order_id"):
                self._upsert_trade_locked(record)
            acct["cash"] = round(float(acct.get("cash", self.initial_cash)) - amt - fee, 2)
            pos = acct["positions"].setdefault(code, {"qty": 0, "cost_price": 0.0})
            new_qty = int(pos.get("qty", 0)) + qty
            if new_qty:
                pos["cost_price"] = round(
                    (float(pos.get("cost_price", 0)) * int(pos.get("qty", 0)) + amt + fee) / new_qty, 4)
            pos["qty"] = new_qty
            is_etf_code = ashare_matching.is_etf(code)
            pos["today_bought"] = 0 if is_etf_code else (int(pos.get("today_bought") or 0) + qty)
            pos["available_qty"] = max(0, new_qty - int(pos["today_bought"]))
        else:
            pos = acct["positions"].get(code)
            pos_qty = int(pos.get("qty", 0)) if pos else 0
            _today_bought = int((pos or {}).get("today_bought") or 0)
            sell_qty = min(qty, pos_qty)
            if sell_qty > 0:
                amt = round(sell_qty * price, 2)
                fee = calc_fee(amt, "SELL", ts_code=code)
                record["fee"] = fee
                acct["cash"] = round(float(acct.get("cash", self.initial_cash)) + amt - fee, 2)
                pnl = round((price - float(pos.get("cost_price", 0))) * sell_qty - fee, 2)
                acct["realized_pnl"] = round(float(acct.get("realized_pnl", 0.0)) + pnl, 2)
                pos["qty"] = pos_qty - sell_qty
                pos["available_qty"] = max(0, pos["qty"] - _today_bought)
                if pos["qty"] <= 0:
                    acct["positions"].pop(code, None)
                if record.get("pnl") is None:
                    record["pnl"] = pnl
                if persist_trade and record.get("paper_order_id"):
                    self._upsert_trade_locked(record)
        total, meta = self._marked_equity(
            acct, self._now_str()[:10], prev_marks=self._same_day_marks(acct, self._now_str()[:10]))
        acct["equity_curve"] = self._append_curve(
            acct.get("equity_curve") or [], self._now_str()[:10], total, meta=meta)
        acct["updated_at"] = self._now_str()
        self._save_account(acct, trades=trades)

    def reconcile_fill(self, order_id: str, filled_qty: Optional[int] = None,
                       filled_price: Optional[float] = None,
                       matched_bar_ts: Optional[str] = None,
                       note: str = "",
                       enforce_t1: bool = False) -> Dict[str, Any]:
        with self._ledger_lock(self.paper_account_path):
            rec = self.get_trade(order_id)
            if rec is None:
                raise ValueError(f"纸面单不存在：{order_id}")
            if rec.get("status") not in ("REPORTED", "PARTIAL"):
                return {"changed": False, "status": rec.get("status"), "reason": "终态，不重复补账"}
            prev_qty = int(rec.get("filled_qty") or 0)
            prev_px = float(rec.get("filled_price") or 0.0)
            remaining = int(rec.get("qty") or 0) - prev_qty
            qty = int(remaining) if filled_qty is None else min(int(filled_qty), remaining)
            if rec.get("side") == "SELL":
                pos = (self._load_account().get("positions") or {}).get(rec["ts_code"]) or {}
                held = int(pos.get("qty") or 0)
                if enforce_t1:
                    today_bought = int(pos.get("today_bought") or 0)
                    avail_t1 = max(
                        0,
                        held - (0 if ashare_matching.is_etf(rec["ts_code"]) else today_bought),
                    )
                    if avail_t1 <= 0:
                        return {
                            "changed": False,
                            "status": rec.get("status"),
                            "reason": "T+1 锁定不可卖",
                        }
                    qty = min(qty, avail_t1)
                elif held > 0:
                    qty = min(qty, held)
            price = float(filled_price or rec.get("limit_price") or 0)
            if qty <= 0 or price <= 0:
                raise ValueError(f"非法补账参数：qty={qty} price={price}")
            pseudo_bar = {"ts": matched_bar_ts, "open": price, "high": price,
                          "low": price, "close": price, "volume": 1.0}
            new_total = prev_qty + qty
            vwap = round((prev_qty * prev_px + qty * price) / new_total, 4) if (prev_qty > 0 and prev_px > 0) else round(price, 3)
            new_status = "FILLED" if new_total >= int(rec.get("qty") or 0) else "PARTIAL"
            rec["filled_qty"] = new_total
            rec["filled_price"] = vwap
            rec["matched_bar"] = matched_bar_ts
            rec["simulation"] = {"fill": True, "partial": (new_status == "PARTIAL"), "fill_qty": qty,
                                 "fill_price": round(price, 3), "rule": "reconcile_fill",
                                 "fake_fill": False, "note": note[:200]}
            rec["status"] = new_status
            book_rec = dict(rec)
            book_rec["filled_qty"] = qty
            book_rec["filled_price"] = round(price, 3)
            book_rec["pnl"] = None
            self._bookkeeping_locked(book_rec, pseudo_bar, persist_trade=False)
            rec["fee"] = round(float(rec.get("fee") or 0.0) + float(book_rec.get("fee") or 0.0), 4)
            if book_rec.get("pnl") is not None:
                rec["pnl"] = round(float(rec.get("pnl") or 0.0) + float(book_rec["pnl"]), 2)
            self._upsert_trade_locked(rec)
            return {"changed": True, "order_id": order_id, "status": rec["status"],
                    "filled_qty": rec["filled_qty"], "filled_price": rec["filled_price"]}

    @staticmethod
    def _append_curve(curve: List[Dict[str, Any]], date: str, total: float,
                      meta: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        out = [c for c in curve if c.get("date") != date]
        entry = {"date": date, "total": total}
        if meta:
            entry.update(meta)
        out.append(entry)
        return sorted(out, key=lambda c: c["date"])[-120:]

    def _win_stats(self, trades: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        sells = [t for t in (self.load_trades() if trades is None else trades)
                 if t.get("side") == "SELL" and t.get("pnl") is not None]
        wins = sum(1 for t in sells if float(t.get("pnl") or 0) > 0)
        return {"win_rate": round(wins / len(sells) * 100, 1) if sells else 0.0,
                "closed_trades": len(sells), "wins": wins}

    def load_account(self) -> Dict[str, Any]:
        return self._load_account()

    def mark_to_market(self, close_prices: Optional[Dict[str, float]] = None,
                       date: Optional[str] = None) -> Dict[str, Any]:
        with self._ledger_lock(self.paper_account_path):
            return self._mark_to_market_locked(close_prices, date)

    def _mark_to_market_locked(self, close_prices, date):
        acct = self._load_account()
        day = date or self._now_str()[:10]
        if close_prices is None:
            total, meta = self._marked_equity(acct, day, prev_marks=self._same_day_marks(acct, day))
        else:
            total, meta = self._marked_equity(acct, day, closes=close_prices)
        acct["equity_curve"] = self._append_curve(acct.get("equity_curve") or [], day, total, meta=meta)
        acct["updated_at"] = self._now_str()
        self._save_account(acct)
        return {"date": day, "total": total, "mtm_source": meta["mtm_source"], "missing": meta["missing"]}

    def stop_sell_order(self, code: str, volume: int, buy1_price: float, **meta) -> Dict[str, Any]:
        meta.setdefault("kind", "STOP")
        meta.setdefault("is_stop", True)
        return self.order(code, volume, buy1_price, side="sell", order_type="limit", **meta)

    def take_profit_sell_order(self, code: str, volume: int, tp_price: float, **meta) -> Dict[str, Any]:
        meta.setdefault("kind", "TAKE_PROFIT")
        meta.setdefault("is_stop", True)
        return self.order(code, volume, tp_price, side="sell", order_type="limit", **meta)
