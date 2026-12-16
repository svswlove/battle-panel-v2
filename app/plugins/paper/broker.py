# -*- coding: utf-8 -*-
"""纸面下单路由（paper-only）：OHLC 撮合、费用、幂等终闸、保护单与跨进程账本锁。"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional

from app.plugins.paper import broker_acct as _acct_mod
from app.plugins.paper import state
from app.shared import ashare_matching

calc_fee = _acct_mod.calc_fee
is_non_equity_collateral = _acct_mod.is_non_equity_collateral
COMMISSION_RATE = _acct_mod.COMMISSION_RATE
MIN_COMMISSION = _acct_mod.MIN_COMMISSION
STAMP_RATE = _acct_mod.STAMP_RATE
TRANSFER_RATE = _acct_mod.TRANSFER_RATE
NON_EQUITY_COLLATERAL_CODES = _acct_mod.NON_EQUITY_COLLATERAL_CODES
NON_EQUITY_COLLATERAL_PREFIXES = _acct_mod.NON_EQUITY_COLLATERAL_PREFIXES
_BrokerAcctMixin = _acct_mod._BrokerAcctMixin

__all__ = [
    "ACTIVE_ORDER_STATUSES", "COMMISSION_RATE", "DEFAULT_ORDER_PREFIX", "INITIAL_CASH",
    "KIND_ORDER_PREFIX", "MIN_COMMISSION", "PaperBroker", "STAMP_RATE",
    "TRANSFER_RATE", "calc_fee", "is_non_equity_collateral",
]

INITIAL_CASH = state.INITIAL_CASH
LEDGER_LOCK_TIMEOUT_S = 10.0
ACTIVE_ORDER_STATUSES = ("REPORTED", "PARTIAL")
KIND_ORDER_PREFIX = {"STOP": "PS", "TAKE_PROFIT": "PT"}
DEFAULT_ORDER_PREFIX = "PP"
_PROTECTED_SOURCES = ("manual_protect", "auto_backfill")
INTENTIONAL_NO_ANCHOR: Dict[str, str] = {
    "159583.SZ": "主人 2026-09-02 裁定：静默持有，不管；破 1.583 仅记录不催（存心无锚，非缺口）",
}


def _no_fill(rule: str, reason: Optional[str] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "fill": False, "partial": False, "fill_qty": 0,
        "fill_price": None, "rule": rule, "fake_fill": False,
    }
    if reason:
        out["reason"] = reason
    return out


def _reject_res(order_id: str, record: Dict[str, Any], rule: str) -> Dict[str, Any]:
    return {
        "order_id": order_id, "status": record["status"],
        "filled_qty": 0, "filled_price": None,
        "simulation": _no_fill(rule), "record": record, "rejected": True,
    }


@contextmanager
def _noop_context():
    yield


class PaperBroker(_BrokerAcctMixin):
    """纸面券商：路径/时钟/价源/名称/告警皆可注入，绝不连柜台。"""

    def __init__(self, state_dir: Optional[Any] = None,
                 paper_trades_path: Optional[Any] = None,
                 paper_account_path: Optional[Any] = None,
                 initial_cash: float = INITIAL_CASH,
                 clock: Optional[Callable[[], float]] = None,
                 partial_ratio_override: Optional[float] = None,
                 seq_start: int = 1,
                 close_price_provider: Optional[Callable[[List[str], str], Dict[str, float]]] = None,
                 name_resolver: Optional[Callable[[str], str]] = None,
                 alert_sink: Optional[Callable[[str, str, str, str], None]] = None):
        self._paths = state.get_paths(state_dir)
        self.state_dir = str(self._paths.root)
        if paper_trades_path:
            self.paper_trades_path = str(paper_trades_path)
            self.paper_account_path = str(
                paper_account_path or os.path.join(os.path.dirname(self.paper_trades_path), state.ACCOUNT_NAME))
        else:
            self.paper_trades_path = str(self._paths.trades)
            self.paper_account_path = str(paper_account_path or self._paths.account)
        self.initial_cash = float(initial_cash)
        self.clock = clock or time.time
        self.partial_ratio_override = partial_ratio_override
        self.close_price_provider = close_price_provider or (lambda codes, day: {})
        self.name_resolver = name_resolver or (lambda code: "")
        self.alert_sink = alert_sink
        self._seq = seq_start
        self._seqs: Dict[str, int] = {}
        self._seq_seeded: Dict[str, bool] = {}

    def order(self, code: str, volume: int, price: float, side: str = "buy",
              order_type: str = "limit", bar: Optional[Dict[str, Any]] = None,
              **meta) -> Dict[str, Any]:
        kind = str(meta.get("kind") or "BUY")
        side_u = side.upper()
        raw_bs = meta.get("batch_seq")
        record = {
            "paper_order_id": None, "signal_id": meta.get("signal_id"),
            "ts_code": code, "name": meta.get("name", ""), "side": side_u,
            "order_type": order_type, "limit_price": round(float(price), 3),
            "qty": int(volume), "filled_qty": 0, "filled_price": None,
            "status": "REPORTED", "kind": meta.get("kind", "BUY"),
            "channel": meta.get("channel", "A"), "source": meta.get("source", ""),
            "is_stop": bool(meta.get("is_stop")), "pre_hung": bool(meta.get("pre_hung")),
            "batch_seq": (int(raw_bs) if raw_bs is not None else None),
            "idem_key": meta.get("idem_key"), "trigger_time": meta.get("trigger_time"),
            "matched_bar": None, "simulation": None, "reject_reason": None,
            "pnl": None, "closed_at": None, "partial_ratio": meta.get("partial_ratio"),
            "created_at": self._now_str(),
        }
        with self._ledger_lock(self.paper_trades_path):
            trades = self.load_trades()
            order_id = self._next_order_id(kind, trades=trades)
            record["paper_order_id"] = order_id
            if not record["name"]:
                try:
                    record["name"] = str(self.name_resolver(code) or "")
                except Exception:
                    record["name"] = ""
            sim = self._simulate(record, bar)
            record["simulation"] = sim
            if sim["fill"]:
                record.update(status=("PARTIAL" if sim["partial"] else "FILLED"),
                              filled_qty=sim["fill_qty"], filled_price=round(sim["fill_price"], 3),
                              matched_bar=(bar or {}).get("ts"))
            else:
                record["status"] = "REPORTED"

            dup = self._find_duplicate_active(record, trades=trades)
            if dup is not None:
                record["status"] = "REJECTED"
                record["reject_reason"] = f"duplicate_active_order: {dup.get('paper_order_id')}（同票同向同价活跃单已存在，后入挂起）"
                self._upsert_trade_locked(record, trades=trades)
                self._alert("warn", "ORDER_REJECTED", f"重复单挂起：{record['ts_code']}",
                            f"新单 {order_id} 与活跃单 {dup.get('paper_order_id')} 同票同向同价"
                            f"（{record['ts_code']} {side_u} @{record['limit_price']}），已挂起不入撮合")
                return _reject_res(order_id, record, "duplicate_active")

            if record.get("idem_key"):
                dup_fill = self._find_duplicate_filled_today(record, trades=trades)
                if dup_fill is not None:
                    record["status"] = "REJECTED"
                    record["reject_reason"] = f"duplicate_filled_today: {dup_fill.get('paper_order_id')}（同票同通道当日已成交，幂等终闸）"
                    self._upsert_trade_locked(record, trades=trades)
                    self._alert("warn", "ORDER_REJECTED", f"幂等终闸拒单：{record['ts_code']}",
                                f"新单 {order_id} 与当日成交 {dup_fill.get('paper_order_id')} 同票同通道"
                                f"（idem_key={record['idem_key']}），已拒绝不入撮合不入账（P4 幂等终闸）")
                    return _reject_res(order_id, record, "duplicate_filled_today")

            if not self._check_protected_overwrite(record, trades):
                record.update(status="REJECTED", reject_reason="protected_order_overwrite_denied")
                return _reject_res(order_id, record, "protected_overwrite_denied")

            for i, t in enumerate(trades):
                if t.get("paper_order_id") == order_id:
                    trades[i] = record
                    break
            else:
                trades.append(record)
            self._bookkeeping_locked(record, bar, persist_trade=False, trades=trades)
            self._upsert_trade_locked(record, trades=trades, skip_protected_check=True)
        return {
            "order_id": order_id, "status": record["status"],
            "filled_qty": record["filled_qty"], "filled_price": record["filled_price"],
            "simulation": sim, "record": record,
        }

    def _simulate(self, record: Dict[str, Any], bar: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if bar is None:
            return _no_fill("no_bar")
        qty, price = record["qty"], record["limit_price"]
        o, h, l = float(bar["open"]), float(bar["high"]), float(bar["low"])
        side, otype = record["side"], record["order_type"]
        if otype == "market":
            fillable, fill_price, rule = True, o, "market_open"
        elif side == "BUY":
            fillable, fill_price, rule = (l <= price), (o if o <= price else price), "buy_low_le_price"
        else:
            fillable, fill_price, rule = (h >= price), (o if o >= price else price), "sell_high_ge_price"
        if not fillable:
            return _no_fill(rule, f"当分钟{'low' if side == 'BUY' else 'high'}未触及限价")

        ratio = record.get("partial_ratio")
        if ratio is None:
            ratio = self.partial_ratio_override
        if ratio is not None and 0 < ratio < 1:
            fill_qty = qty if qty < 100 else min(qty, max(100, int(qty * ratio)))
            partial = fill_qty < qty
        else:
            bar_shares, volume_explicit = ashare_matching.bar_volume_shares(bar, default_volume_unit="hands")
            if volume_explicit and bar_shares <= 0:
                return _no_fill("suspended_zero_volume", "零成交量/停牌K线禁止成交")
            if not volume_explicit or bar_shares >= qty:
                fill_qty, partial = qty, False
            else:
                fill_qty, partial = int(bar_shares), True
        return {
            "fill": True, "partial": partial, "fill_qty": int(fill_qty),
            "fill_price": round(fill_price, 3), "rule": rule, "fake_fill": False,
        }

    def cancel(self, order_id: str, order: Optional[Dict[str, Any]] = None,
               retry_market: bool = False, bar: Optional[Dict[str, Any]] = None) -> bool:
        with self._ledger_lock(self.paper_account_path):
            trades = self.load_trades()
            rec = next((t for t in trades if t.get("paper_order_id") == order_id), None)
            if rec is None or rec.get("status") == "FILLED":
                return False
            if retry_market and bar is not None:
                px = round(float(bar["open"]), 3)
                rec.update(
                    filled_qty=rec["qty"], filled_price=px, status="FILLED",
                    closed_at=self._now_str(),
                    simulation={"fill": True, "partial": False, "fill_qty": rec["qty"],
                                "fill_price": px, "rule": "market_retry", "fake_fill": False},
                )
                self._bookkeeping_locked(rec, bar, persist_trade=False, trades=trades)
            else:
                rec.update(status="CANCELLED", closed_at=self._now_str())
            self._upsert_trade_locked(rec, trades=trades)
            return True

    def query_align(self, order_id: str) -> Dict[str, Any]:
        rec = self.get_trade(order_id)
        if rec is None:
            return {"status": "REPORTED", "filled_qty": 0, "filled_price": None, "reject_reason": "查无此单"}
        return {
            "status": rec["status"], "filled_qty": rec["filled_qty"],
            "filled_price": rec["filled_price"], "reject_reason": rec.get("reject_reason"),
        }

    def _next_order_id(self, kind: str = "BUY", trades: Optional[List[Dict[str, Any]]] = None) -> str:
        stamp = time.strftime("%Y%m%d", time.localtime(self.clock()))
        prefix = KIND_ORDER_PREFIX.get(kind, DEFAULT_ORDER_PREFIX)
        base = max(
            self._seqs.get(prefix, 0),
            self._max_seq_on_disk(prefix, trades=trades),
            self._seq if prefix == DEFAULT_ORDER_PREFIX else 0,
        )
        self._seqs[prefix] = base + 1
        self._seq_seeded[prefix] = True
        if prefix == DEFAULT_ORDER_PREFIX:
            self._seq = self._seqs[prefix]
        return f"{prefix}{stamp}-{self._seqs[prefix]:04d}"

    def _max_seq_on_disk(self, prefix: str, trades: Optional[List[Dict[str, Any]]] = None) -> int:
        plen, dash_pos, best = len(prefix), len(prefix) + 8, 0
        for t in (self.load_trades() if trades is None else trades):
            oid = t.get("paper_order_id")
            if (isinstance(oid, str) and len(oid) > dash_pos + 1 and oid.startswith(prefix)
                    and oid[dash_pos] == "-" and oid[plen:dash_pos].isdigit()
                    and oid[dash_pos + 1:].isdigit()):
                best = max(best, int(oid[dash_pos + 1:]))
        return best

    def _find_duplicate_active(self, record: Dict[str, Any],
                               trades: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
        rec_oid, rec_code, rec_side, rec_px = (
            record.get("paper_order_id"), record.get("ts_code"),
            record.get("side"), float(record.get("limit_price")),
        )
        for t in (self.load_trades() if trades is None else trades):
            if (t.get("status") in ACTIVE_ORDER_STATUSES and t.get("paper_order_id") != rec_oid
                    and t.get("ts_code") == rec_code and t.get("side") == rec_side
                    and t.get("limit_price") is not None and float(t["limit_price"]) == rec_px):
                return t
        return None

    def _find_duplicate_filled_today(self, record: Dict[str, Any],
                                     trades: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
        today, rec_oid, rec_ik = self._now_str()[:10], record.get("paper_order_id"), record.get("idem_key")
        for t in (self.load_trades() if trades is None else trades):
            if (t.get("idem_key") == rec_ik and t.get("paper_order_id") != rec_oid
                    and t.get("status") in ("FILLED", "PARTIAL")
                    and str(t.get("created_at") or "")[:10] == today):
                return t
        return None

    @staticmethod
    def _is_protected(trade: Dict[str, Any]) -> bool:
        return bool(trade.get("is_stop")) or str(trade.get("source") or "") in _PROTECTED_SOURCES

    def _alert(self, level: str, event: str, title: str, body: str) -> None:
        try:
            state.audit("alert.%s.%s" % (str(level or "info"), str(event or "")),
                        "%s · %s" % (title, body),
                        root=os.path.dirname(self.paper_account_path) or None)
        except Exception:
            pass
        if self.alert_sink is not None:
            try:
                self.alert_sink(level, event, title, body)
            except Exception:
                pass

    def _now_str(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.clock()))

    def load_trades(self) -> List[Dict[str, Any]]:
        doc = state.read_json(self.paper_trades_path, None)
        trades = doc.get("trades") if isinstance(doc, dict) else None
        return trades if isinstance(trades, list) else []

    def get_trade(self, order_id: str) -> Optional[Dict[str, Any]]:
        return next((t for t in self.load_trades() if t.get("paper_order_id") == order_id), None)

    @contextmanager
    def _ledger_lock(self, target_path: Optional[str] = None):
        anchor = str(self.paper_account_path or target_path or self.paper_trades_path)
        entered = False
        try:
            with state.locked(anchor, timeout_s=LEDGER_LOCK_TIMEOUT_S):
                entered = True
                yield
        except state.FileLockTimeout:
            if entered:
                raise
            self._alert("warn", "LEDGER_LOCK_TIMEOUT",
                        f"账本锁超时 fail-open：anchor={os.path.basename(anchor)} wait={LEDGER_LOCK_TIMEOUT_S:.0f}s",
                        "降级直通，并发写方可能丢更新（下轮重试）")
            yield

    def _upsert_trade(self, record: Dict[str, Any]) -> bool:
        with self._ledger_lock(self.paper_trades_path):
            return self._upsert_trade_locked(record)

    def _check_protected_overwrite(self, record: Dict[str, Any], trades: List[Dict[str, Any]]) -> bool:
        oid = record["paper_order_id"]
        for t in trades:
            if t.get("paper_order_id") != oid:
                continue
            if self._is_protected(t) and (
                t.get("side") != record.get("side")
                or float(t.get("limit_price") or 0) != float(record.get("limit_price") or 0)
                or int(t.get("qty") or 0) != int(record.get("qty") or 0)
                or t.get("kind") != record.get("kind")
            ):
                self._alert("error", "ORDER_REJECTED",
                            f"保护单覆盖拒绝：{t.get('paper_order_id')}（{t.get('ts_code')}）",
                            f"保护单（kind={t.get('kind')} source={t.get('source') or '-'} "
                            f"{t.get('side')} @{t.get('limit_price')} ×{t.get('qty')}）拒绝被改写为 "
                            f"（kind={record.get('kind')} {record.get('side')} "
                            f"@{record.get('limit_price')} ×{record.get('qty')}），原单保留")
                return False
            break
        return True

    def _upsert_trade_locked(self, record: Dict[str, Any],
                             trades: Optional[List[Dict[str, Any]]] = None, *,
                             skip_protected_check: bool = False) -> bool:
        if trades is None:
            trades = self.load_trades()
        if not skip_protected_check and not self._check_protected_overwrite(record, trades):
            return False
        oid = record["paper_order_id"]
        for i, t in enumerate(trades):
            if t.get("paper_order_id") == oid:
                trades[i] = record
                break
        else:
            trades.append(record)
        doc = {"schema_version": "1.0.0", "updated_at": self._now_str(), "trades": trades}
        state.atomic_write_json(self.paper_trades_path, doc, audit_event="trades.upsert",
                                detail="%s %s %s" % (oid, record.get("status"), record.get("ts_code")))
        return True
