# -*- coding: utf-8 -*-
"""app/plugins/paper/orders.py · 纸面手工下单与条件单服务（paper-only）。"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.plugins.paper import broker as broker_mod
from app.plugins.paper import cond_orders as _cond_mod
from app.plugins.paper import state
from app.shared import ashare_matching

_TZ_SH = timezone(timedelta(hours=8))
_ETF_PREFIXES = ("51", "56", "58", "159")
_is_limit_up_sealed = ashare_matching.is_limit_up_sealed
_is_limit_down_sealed = ashare_matching.is_limit_down_sealed

COND_ACTIVE, COND_TERMINAL, COND_TYPES = _cond_mod.COND_ACTIVE, _cond_mod.COND_TERMINAL, _cond_mod.COND_TYPES
MIN_LOT, SIGNAL_NAMES, SINGLE_ORDER_CAP_RATIO = _cond_mod.MIN_LOT, _cond_mod.SIGNAL_NAMES, _cond_mod.SINGLE_ORDER_CAP_RATIO
PaperOrderError, ManualOrderError = _cond_mod.PaperOrderError, _cond_mod.ManualOrderError
now_str, to_ts_code = _cond_mod.now_str, _cond_mod.to_ts_code
_price_tick, _round_tick, _f, _today8 = _cond_mod._price_tick, _cond_mod._round_tick, _cond_mod._f, _cond_mod._today8
_CondOrdersMixin = _cond_mod._CondOrdersMixin

__all__ = [
    "COND_ACTIVE", "COND_TERMINAL", "COND_TYPES", "MIN_LOT", "ManualOrderError", "PaperOrderError",
    "PaperOrderService", "SIGNAL_NAMES", "SINGLE_ORDER_CAP_RATIO", "manual_locked", "mark_manual_lock",
    "now_str", "to_ts_code",
]

MANUAL_LOCK_FILE: Optional[str] = None


def _now_beijing() -> datetime:
    return datetime.now(_TZ_SH).replace(tzinfo=None)


def _is_etf(code: str) -> bool:
    return str(code or "").strip().upper().split(".", 1)[0].startswith(_ETF_PREFIXES)


def _manual_lock_path(path: Optional[Any] = None):
    return path or MANUAL_LOCK_FILE or state.get_paths().manual_lock


def manual_locked(code: str, day: Optional[str] = None, path: Optional[Any] = None) -> bool:
    doc = state.read_json(_manual_lock_path(path), {}) or {}
    return str((doc.get(str(code)) or {}).get("date") or "") == (day or _today8())


def mark_manual_lock(code: str, order_id: str = "", path: Optional[Any] = None) -> None:
    p, code_s, today = _manual_lock_path(path), str(code), _today8()
    doc0 = state.read_json(p, None)
    if isinstance(doc0, dict) and isinstance(cur := doc0.get(code_s), dict) and str(cur.get("date") or "") == today:
        return
    with state.locked(p):
        doc = state.read_json(p, {}) or {}
        if isinstance(cur := doc.get(code_s), dict) and str(cur.get("date") or "") == today:
            return
        doc[code_s] = {"date": today, "ts": now_str(), "order_id": str(order_id or "")}
        state.atomic_write_json(p, doc, audit_event="manual_lock.mark", detail=f"{code} {order_id}")


def _default_session_ok() -> bool:
    now = _now_beijing()
    hm = now.hour * 60 + now.minute
    return now.weekday() < 5 and ((570 <= hm < 690) or (780 <= hm < 900))


def _extract_hms(raw: Any) -> Optional[str]:
    s = str(raw or "").strip()
    if len(s) >= 19 and s[13:14] == ":" and s[16:17] == ":":
        return s[11:19]
    if len(s) >= 8 and s[2:3] == ":" and s[5:6] == ":":
        return s[:8]
    return (s[:5] + ":00") if (len(s) >= 5 and s[2:3] == ":") else None


def _normalize_match_ts(raw_qt: Any, today_iso: str, floor_hms: str = "09:30:00") -> str:
    hms = _extract_hms(raw_qt) or now_str()[11:19]
    return f"{today_iso} {max(hms, floor_hms) if floor_hms else hms}"


class PaperOrderService(_CondOrdersMixin):
    """手工委托 + 条件单（paper-only）。"""

    def __init__(self, broker=None, state_dir: Optional[Any] = None, cond_path: Optional[Any] = None,
                 account_path: Optional[Any] = None, trades_path: Optional[Any] = None,
                 engine_state_path: Optional[Any] = None, session_ok=None,
                 kill_switch_path: Optional[Any] = None, freeze_path: Optional[Any] = None):
        self._paths = state.get_paths(state_dir)
        self.state_dir = str(self._paths.root)
        self.broker = broker if broker is not None else broker_mod.PaperBroker(state_dir=state_dir)
        self.cond_path = str(cond_path or self._paths.conditions)
        self.account_path = str(account_path or getattr(self.broker, "paper_account_path", None) or self._paths.account)
        self.trades_path = str(trades_path or getattr(self.broker, "paper_trades_path", None) or self._paths.trades)
        self.engine_state_path = str(engine_state_path or self._paths.engine_state)
        self.kill_switch_path = str(kill_switch_path or self._paths.kill_switch)
        self.freeze_path = str(freeze_path or self._paths.freeze)
        self.manual_lock_path = str(self._paths.manual_lock)
        self._session_ok = session_ok or _default_session_ok
        self.signal_provider = None
        self._place_lock = threading.Lock()

    def trade_mode(self) -> str:
        return "paper"

    def live_order_enabled(self) -> bool:
        return False

    def account(self) -> Dict[str, Any]:
        acct = state.read_json(self.account_path, None)
        if not isinstance(acct, dict) or "cash" not in acct:
            try:
                acct = self.broker.load_account()
            except Exception:  # noqa: BLE001
                acct = {}
        return acct or {}

    def cash(self) -> float:
        return float(self.account().get("cash") or 0.0)

    def position(self, code: str) -> Dict[str, Any]:
        return (self.account().get("positions") or {}).get(code) or {}

    def _today8_broker(self) -> str:
        now_fn = getattr(self.broker, "_now_str", None)
        if callable(now_fn):
            s = str(now_fn() or "")[:10].replace("-", "")
            if len(s) == 8 and s.isdigit():
                return s
        return _today8()

    def bought_today(self, code: str) -> int:
        day = self._today8_broker()
        return sum(
            int(r.get("filled_qty") or 0) for r in self._trades()
            if isinstance(r, dict) and str(r.get("ts_code") or "") == code
            and str(r.get("side") or "").upper() == "BUY"
            and str(r.get("status") or "") in ("FILLED", "PARTIAL")
            and str(r.get("created_at") or "")[:10].replace("-", "") == day
        )

    def _t1_lock_for(self, code: str, pos: Dict[str, Any]) -> int:
        if _is_etf(code):
            return 0
        return int(pos.get("today_bought") or 0) if "today_bought" in pos else self.bought_today(code)

    def available_qty(self, code: str) -> int:
        pos = self.position(code)
        qty = int((pos or {}).get("qty") or 0)
        return max(0, qty - self._t1_lock_for(code, pos) - self.frozen_qty(code))

    def _load_freeze(self) -> Dict[str, Any]:
        doc = state.read_json(self.freeze_path, {}) or {}
        frozen = doc.get("frozen") if isinstance(doc, dict) else None
        return frozen if isinstance(frozen, dict) else {}

    def _save_freeze(self, frozen: Dict[str, Any]) -> None:
        state.atomic_write_json(
            self.freeze_path, {"version": 1, "frozen": frozen, "updated_at": now_str()},
            audit_event="freeze.save", detail=f"frozen={len(frozen)}",
        )

    def frozen_cash(self) -> float:
        return round(sum(
            float(e.get("price") or 0) * int(e.get("remaining_qty") or 0)
            for e in self._load_freeze().values() if isinstance(e, dict) and e.get("kind") == "cash"
        ), 2)

    def frozen_fee(self) -> float:
        total = 0.0
        for e in self._load_freeze().values():
            if isinstance(e, dict) and e.get("kind") == "cash":
                amt = float(e.get("price") or 0) * int(e.get("remaining_qty") or 0)
                if amt > 0:
                    total += broker_mod.calc_fee(amt, "BUY", ts_code=str(e.get("code") or ""))
        return round(total, 2)

    def frozen_qty(self, code: str) -> int:
        return sum(
            int(e.get("remaining_qty") or 0) for e in self._load_freeze().values()
            if isinstance(e, dict) and e.get("kind") == "qty" and e.get("code") == code
        )

    def available_cash(self) -> float:
        return round(max(0.0, self.cash() - self.frozen_cash()), 2)

    def _sync_freeze(self, rec: Dict[str, Any]) -> None:
        oid = str(rec.get("paper_order_id") or rec.get("order_id") or "")
        if not oid:
            return
        qty, remain = int(rec.get("qty") or 0), max(0, int(rec.get("qty") or 0) - int(rec.get("filled_qty") or 0))
        need = str(rec.get("status") or "") in ("REPORTED", "PARTIAL") and remain > 0
        if not need and oid not in self._load_freeze():
            return
        with state.locked(self.freeze_path):
            frozen = self._load_freeze()
            if need:
                entry = {"order_id": oid, "code": rec.get("ts_code"),
                         "kind": "cash" if str(rec.get("side")).upper() == "BUY" else "qty",
                         "price": float(rec.get("limit_price") or 0), "qty": qty, "remaining_qty": remain}
                if frozen.get(oid) == entry:
                    return
                frozen[oid] = entry
            else:
                if oid not in frozen:
                    return
                frozen.pop(oid, None)
            self._save_freeze(frozen)

    def _trades(self) -> List[Dict[str, Any]]:
        try:
            return self.broker.load_trades() or []
        except Exception:  # noqa: BLE001
            return []

    def _maybe_expire_stale(self) -> None:
        today = self._today8_broker()
        if getattr(self, "_expire_day", None) == today:
            return
        self._expire_day = today
        for r in self._trades():
            if not isinstance(r, dict) or str(r.get("status")) not in ("REPORTED", "PARTIAL"):
                continue
            if str(r.get("source")) not in ("manual", "conditional"):
                continue
            d8 = str(r.get("created_at") or "")[:10].replace("-", "")
            if not d8 or d8 >= today:
                continue
            oid = r.get("paper_order_id")
            try:
                self.broker.cancel(oid)
                self._sync_freeze(self.broker.get_trade(oid) or r)
            except Exception:  # noqa: BLE001
                continue

    def list_orders(self, day: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        self._maybe_expire_stale()
        d8 = day or self._today8_broker()
        out = [r for r in self._trades() if isinstance(r, dict) and str(r.get("created_at") or "")[:10].replace("-", "") == d8]
        out.sort(key=lambda r: str(r.get("created_at") or ""), reverse=True)
        return out[:max(1, int(limit))]

    def place(self, code: str, side: str, qty: int, price: Optional[float] = None,
              order_type: str = "limit", quote: Optional[Dict[str, Any]] = None,
              source: str = "manual", name: str = "", note: str = "",
              meta: Optional[Dict[str, Any]] = None, allow_off_hours: bool = False) -> Dict[str, Any]:
        ts_code = to_ts_code(code)
        if not ts_code:
            raise PaperOrderError(f"非法证券代码：{code!r}", "invalid")
        ks = state.read_json(self.kill_switch_path, {}) or {}
        if isinstance(ks, dict) and ks.get("active"):
            raise PaperOrderError(f"引擎急停中（{ks.get('reason') or '急停未解除'}），禁止下单", "killed", 409)
        side_u = str(side or "").upper()
        if side_u not in ("BUY", "SELL"):
            raise PaperOrderError(f"非法方向：{side!r}（buy/sell）", "invalid")
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise PaperOrderError(f"非法数量：{qty!r}", "invalid")
        if qty_i <= 0:
            raise PaperOrderError("数量必须大于 0", "invalid")
        if side_u == "BUY" and qty_i % MIN_LOT != 0:
            raise PaperOrderError(f"买入数量必须是 {MIN_LOT} 股整数倍（当前 {qty_i}）", "invalid")
        otype = str(order_type or "limit").lower()
        if otype not in ("limit", "market"):
            raise PaperOrderError(f"非法委托方式：{order_type!r}", "invalid")
        if otype == "market" and not allow_off_hours and not self._session_ok():
            raise PaperOrderError("非交易时段不能下市价单（没有对手盘），请用限价挂单", "closed", 409)

        q = quote or {}
        last = _f(q.get("last"))
        if not last or last <= 0:
            raise PaperOrderError("没有可用实时价（行情不可达），已拒绝", "no_quote", 503)
        limit_up, limit_down, px = _f(q.get("limit_up")), _f(q.get("limit_down")), _f(price)
        if otype == "limit":
            if not px or px <= 0:
                raise PaperOrderError("限价单必须填写价格", "invalid")
            px = _round_tick(px, ts_code)
            if limit_up and px > limit_up + 1e-9:
                raise PaperOrderError(f"价格 {px:.2f} 高于涨停价 {limit_up:.2f}", "invalid")
            if limit_down and px < limit_down - 1e-9:
                raise PaperOrderError(f"价格 {px:.2f} 低于跌停价 {limit_down:.2f}", "invalid")
        else:
            px = _round_tick(last, ts_code)
        in_session = bool(allow_off_hours or self._session_ok())
        if otype == "limit" and in_session and q.get("fresh") is not False:
            self._check_price_cage(side_u, px, q, code=ts_code)

        warnings: List[str] = []
        amount = round(qty_i * px, 2)
        with self._place_lock:
            acct_pre, frozen_pre = self.account(), self._load_freeze()
            cash_pre = float(acct_pre.get("cash") or 0.0)
            cash, pending_fees = 0.0, 0.0
            if side_u == "BUY":
                need = round(amount + broker_mod.calc_fee(amount, "BUY", ts_code=ts_code), 2)
                f_cash = f_fee = 0.0
                for e in frozen_pre.values():
                    if isinstance(e, dict) and e.get("kind") == "cash":
                        amt_e = float(e.get("price") or 0) * int(e.get("remaining_qty") or 0)
                        f_cash += amt_e
                        if amt_e > 0:
                            f_fee += broker_mod.calc_fee(amt_e, "BUY", ts_code=str(e.get("code") or ""))
                pending_fees, cash = round(f_fee, 2), round(max(0.0, cash_pre - round(f_cash, 2)), 2)
                if need + pending_fees > cash + 1e-6:
                    raise PaperOrderError(
                        f"可用资金不足：需 ¥{need:,.2f}（含费用），可用 ¥{max(0.0, cash - pending_fees):,.2f}（含挂单冻结与预估费）", "no_cash")
            else:
                pos_pre = (acct_pre.get("positions") or {}).get(ts_code) or {}
                qty_held = int(pos_pre.get("qty") or 0)
                f_qty = sum(int(e.get("remaining_qty") or 0) for e in frozen_pre.values()
                            if isinstance(e, dict) and e.get("kind") == "qty" and e.get("code") == ts_code)
                avail = max(0, qty_held - self._t1_lock_for(ts_code, pos_pre) - f_qty)
                if qty_i > avail:
                    raise PaperOrderError(f"可卖数量不足：可卖 {avail} 股（持仓 {qty_held} 股，当日买入不可卖），本次 {qty_i} 股", "no_position")
                if qty_i % MIN_LOT != 0 and qty_i != avail:
                    raise PaperOrderError(f"卖出非 {MIN_LOT} 股整数倍仅允许零股全清（可卖 {avail} 股，本次 {qty_i} 股）", "invalid")

            total_asset = self._total_asset(acct_pre)
            if total_asset > 0 and amount > total_asset * SINGLE_ORDER_CAP_RATIO + 1e-6:
                warnings.append(f"单笔 ¥{amount:,.0f} 超过纸面总资产 {int(SINGLE_ORDER_CAP_RATIO * 100)}%（¥{total_asset * SINGLE_ORDER_CAP_RATIO:,.0f}），手工单已放行")

            bar = None
            if in_session:
                book_res = ashare_matching.match_order_book(
                    side_u, qty_i, order_type=otype, limit_price=(px if otype == "limit" else None),
                    quote=q, ts_code=ts_code, slippage_bps=0.0, limit_up=limit_up, limit_down=limit_down,
                    allow_stale=allow_off_hours, allow_odd_lot=(side_u == "SELL" and qty_i % MIN_LOT != 0),
                    strict_price_cage=False, pending_mode=False,
                )
                b_status, b_code = str(book_res.get("status") or ""), str(book_res.get("code") or "")
                if otype == "market" and b_status not in ("FILLED", "PARTIAL"):
                    err_map = {
                        "QUOTE_STALE": ("当前行情非实时盘口，禁止市价单成交", "stale_quote"),
                        "LIMIT_UP_SEALED": ("涨停封板无卖盘，禁止市价买入", "limit_up_sealed"),
                        "LIMIT_DOWN_SEALED": ("跌停封板无买盘，禁止市价卖出", "limit_down_sealed"),
                        "NO_LIQUIDITY": (book_res.get("reason") or "对手盘口无可用流动性，市价单拒单", "no_liquidity"),
                    }
                    if b_code in err_map:
                        raise PaperOrderError(err_map[b_code][0], err_map[b_code][1], 409)
                if b_status in ("FILLED", "PARTIAL") and int(book_res.get("filled_qty") or 0) > 0:
                    fpx, fqty = float(book_res["filled_price"]), int(book_res["filled_qty"])
                    if side_u == "BUY":
                        exec_amt = round(fqty * fpx, 2)
                        exec_need = round(exec_amt + broker_mod.calc_fee(exec_amt, "BUY", ts_code=ts_code), 2)
                        if exec_need + pending_fees > cash + 1e-6:
                            raise PaperOrderError(
                                f"可用资金不足：实际成交需 ¥{exec_need:,.2f}（含费用），可用 ¥{max(0.0, cash - pending_fees):,.2f}（含挂单冻结与预估费）", "no_cash")
                    bar = {"ts": now_str(), "open": fpx, "high": fpx, "low": fpx, "close": fpx,
                           "volume_shares": fqty, "volume": fqty / 100.0}

            info = {**(meta or {})}
            info.setdefault("name", name)
            info.setdefault("note", note)
            rec = self.broker.order(ts_code, qty_i, px, side=side_u.lower(), order_type=otype, bar=bar,
                                    kind="BUY" if side_u == "BUY" else "SELL", source=source, **info)
            rec.setdefault("paper_order_id", rec.get("order_id"))
            if rec.get("status") == "REJECTED":
                reason = rec.get("reject_reason") or (rec.get("record") or {}).get("reject_reason") or "未知原因"
                raise PaperOrderError(f"委托被拒：{reason}", "rejected", 409)
            try:
                mark_manual_lock(ts_code, rec.get("paper_order_id") or "", path=self.manual_lock_path)
            except Exception:  # noqa: BLE001
                pass
            self._sync_freeze(rec.get("record") or rec)

            st = str(rec.get("status") or "")
            if st == "PARTIAL":
                warnings.append(f"部分成交 {rec.get('filled_qty')} 股，余量继续挂单（盘口深度不足）")
            elif st == "FILLED":
                if (rec.get("simulation") or {}).get("partial"):
                    warnings.append(f"部分成交 {rec.get('filled_qty')} 股（当分钟流动性不足，纸面模拟）")
            elif not in_session:
                warnings.append(f"已挂单：当前非连续竞价时段，开盘后按开盘价/盘口规则撮合（限价 {px:.2f}），期间可随时撤单")
            else:
                warnings.append(f"已挂单：买一/卖一真正打到 {px:.2f} 才成交，期间可随时撤单")
            return {"order": rec, "warnings": warnings, "account": self._account_view()}

    def _check_price_cage(self, side_u: str, px: float, quote: Dict[str, Any], code: str = "") -> None:
        ok, reason = ashare_matching.check_price_cage(side_u, px, quote=quote or {}, ts_code=code, strict=True, is_call_auction=False)
        if not ok:
            raise PaperOrderError(f"超价格笼子：{reason}", "price_cage")

    def cancel_order(self, order_id: str, *, ignore_cancel_lock: bool = False) -> Dict[str, Any]:
        oid = str(order_id or "").strip()
        if not oid:
            raise PaperOrderError("缺少委托号", "invalid")
        if not ignore_cancel_lock:
            now_bj = _now_beijing()
            can_cxl, cxl_reason = ashare_matching.can_cancel_order(now_bj, now_bj.date())
            if not can_cxl:
                raise PaperOrderError(cxl_reason, "cancel_locked", 409)
        with self._place_lock:
            rec = self.broker.get_trade(oid)
            if rec is None:
                raise PaperOrderError(f"委托不存在：{oid}", "invalid", 404)
            if str(rec.get("status") or "") in ("FILLED", "CANCELLED", "REJECTED"):
                raise PaperOrderError(f"该委托已是终态（{rec.get('status')}），不能撤", "invalid", 409)
            if not self.broker.cancel(oid):
                raise PaperOrderError("撤单失败（可能刚成交），请刷新后重试", "invalid", 409)
            self._sync_freeze(self.broker.get_trade(oid) or {"paper_order_id": oid, "status": "CANCELLED"})
            return {"order_id": oid, "status": "CANCELLED"}

    def _resolve_preopen_fill(self, rec: Dict[str, Any], side_u: str, limit_px: float,
                              quote: Dict[str, Any], today8: str) -> Tuple[Optional[float], Optional[str]]:
        if int(rec.get("filled_qty") or 0) > 0:
            return None, None
        created = str(rec.get("created_at") or "")
        created_hms = _extract_hms(created)
        open_px = _f(quote.get("open"))
        if created[:10].replace("-", "") != today8 or not created_hms or created_hms >= "09:30:00" or not open_px or open_px <= 0:
            return None, None
        qt_hms = _extract_hms(quote.get("quote_time"))
        if quote.get("fresh") is False and not (qt_hms and "09:25:00" <= qt_hms < "15:00:00"):
            return None, None
        if (side_u == "BUY" and _is_limit_up_sealed(quote)) or (side_u == "SELL" and _is_limit_down_sealed(quote)):
            return None, None
        is_mkt = str(rec.get("order_type") or "").lower() == "market"
        if not (is_mkt or (open_px <= limit_px + 1e-9 if side_u == "BUY" else open_px >= limit_px - 1e-9)):
            return None, None
        return open_px, f"{today8[:4]}-{today8[4:6]}-{today8[6:8]} {'09:25:00' if created_hms < '09:25:00' else '09:30:00'}"

    def match_pending(self, quotes: Dict[str, Dict[str, Any]],
                      only_sources: Tuple[str, ...] = ("manual", "conditional")) -> List[Dict[str, Any]]:
        if not self._session_ok():
            return []
        with self._place_lock:
            self._maybe_expire_stale()
            today8 = self._today8_broker()
            today_iso = f"{today8[:4]}-{today8[4:6]}-{today8[6:8]}"
            filled = []
            for r in self._trades():
                if not isinstance(r, dict) or str(r.get("status") or "") not in ("REPORTED", "PARTIAL"):
                    continue
                if only_sources and str(r.get("source") or "") not in only_sources:
                    continue
                code, q = str(r.get("ts_code") or ""), quotes.get(str(r.get("ts_code") or "")) or {}
                is_mkt = str(r.get("order_type") or "limit").lower() == "market"
                lp = _f(r.get("limit_price")) or 0.0
                rem_qty = max(0, int(r.get("qty") or 0) - int(r.get("filled_qty") or 0))
                if (not is_mkt and lp <= 0) or rem_qty <= 0:
                    continue
                side = str(r.get("side") or "").upper()
                px, bar_ts = self._resolve_preopen_fill(r, side, lp, q, today8)
                note, book_fill_qty = "open_auction_match", rem_qty
                if px is None:
                    last = _f(q.get("last"))
                    if not last or last <= 0:
                        continue
                    book_res = ashare_matching.match_order_book(
                        side, rem_qty, order_type=("market" if is_mkt else "limit"), limit_price=(None if is_mkt else lp),
                        quote=q, ts_code=code, slippage_bps=0.0, limit_up=_f(q.get("limit_up")), limit_down=_f(q.get("limit_down")),
                        allow_stale=False, allow_odd_lot=(side == "SELL" and rem_qty % MIN_LOT != 0),
                        strict_price_cage=False, pending_mode=True,
                    )
                    if book_res.get("status") not in ("FILLED", "PARTIAL"):
                        continue
                    book_fill_qty, px = min(rem_qty, int(book_res.get("filled_qty") or 0)), _f(book_res.get("filled_price"))
                    if book_fill_qty <= 0 or not px or px <= 0:
                        continue
                    bar_ts, note = _normalize_match_ts(q.get("quote_time"), today_iso, floor_hms="09:30:00"), "manual_match"

                fill_px_r = _round_tick(px, code)
                if side == "BUY":
                    fill_qty = book_fill_qty
                    need_cash = round(fill_qty * fill_px_r + broker_mod.calc_fee(fill_qty * fill_px_r, "BUY", ts_code=code), 2)
                    if need_cash > self.cash() + 1e-6:
                        continue
                else:
                    pos = self.position(code) or {}
                    held = int(pos.get("qty") or 0)
                    if held <= 0:
                        continue
                    today_bought = int(pos.get("today_bought") or 0) if "today_bought" in pos else self.bought_today(code)
                    cur_oid = str(r.get("paper_order_id") or "")
                    other_frozen = sum(
                        int(e.get("remaining_qty") or 0) for oid_k, e in self._load_freeze().items()
                        if isinstance(e, dict) and e.get("kind") == "qty" and str(e.get("code") or "") == code
                        and str(oid_k) != cur_oid and str(e.get("order_id") or "") != cur_oid
                    )
                    t1_unlocked = max(0, held - (0 if ashare_matching.is_etf(code) else today_bought) - other_frozen)
                    fill_qty = min(rem_qty, book_fill_qty, t1_unlocked)
                    if fill_qty <= 0:
                        continue
                try:
                    res = self.broker.reconcile_fill(
                        r.get("paper_order_id"), filled_qty=fill_qty, filled_price=fill_px_r,
                        matched_bar_ts=bar_ts, note=note, enforce_t1=(side == "SELL"),
                    )
                    if res.get("changed"):
                        self._sync_freeze(self.broker.get_trade(r.get("paper_order_id")) or r)
                        filled.append(res)
                except Exception:  # noqa: BLE001
                    continue
            return filled

    def _validate_target_tol(self, mode: str, target: Any, tol: Any) -> Tuple[str, float]:
        t = str(target or "auto").strip().lower()
        allowed = ("auto", "yellow", "white") if mode == "ma_pullback" else ("auto", "upper", "lower")
        if t not in allowed:
            raise PaperOrderError(f"目标位可选 {'/'.join(allowed)}", "invalid")
        tl = _f(tol if tol is not None else 0.005)
        if tl is None or tl <= 0 or tl > 0.05:
            raise PaperOrderError("容差需在 0–5% 之间（默认 0.5%）", "invalid")
        return t, round(tl, 4)

    def _total_asset(self, acct: Optional[Dict[str, Any]] = None) -> float:
        a = acct if acct is not None else self.account()
        mv = 0.0
        for p in (a.get("positions") or {}).values():
            try:
                mv += float(p.get("qty") or 0) * float(p.get("cost_price") or 0)
            except (TypeError, ValueError):
                continue
        return round(float(a.get("cash") or 0.0) + mv, 2)

    def _account_view(self) -> Dict[str, Any]:
        acct, frozen = self.account(), self._load_freeze()
        cash, f_cash, f_qty_by_code = float(acct.get("cash") or 0.0), 0.0, {}
        for e in frozen.values():
            if not isinstance(e, dict):
                continue
            if e.get("kind") == "cash":
                f_cash += float(e.get("price") or 0) * int(e.get("remaining_qty") or 0)
            elif e.get("kind") == "qty":
                ck = str(e.get("code") or "")
                f_qty_by_code[ck] = f_qty_by_code.get(ck, 0) + int(e.get("remaining_qty") or 0)
        f_cash = round(f_cash, 2)
        pos, trades_cache, today8 = {}, None, self._today8_broker()
        for code, p in (acct.get("positions") or {}).items():
            row = dict(p) if isinstance(p, dict) else {}
            qty = int(row.get("qty") or 0)
            if _is_etf(code):
                t1_lock = 0
            elif "today_bought" in row:
                t1_lock = int(row.get("today_bought") or 0)
            else:
                if trades_cache is None:
                    trades_cache = self._trades()
                t1_lock = sum(
                    int(r.get("filled_qty") or 0) for r in trades_cache
                    if isinstance(r, dict) and str(r.get("ts_code") or "") == code
                    and str(r.get("side") or "").upper() == "BUY"
                    and str(r.get("status") or "") in ("FILLED", "PARTIAL")
                    and str(r.get("created_at") or "")[:10].replace("-", "") == today8
                )
            row["available_qty"] = max(0, qty - t1_lock - f_qty_by_code.get(code, 0))
            pos[code] = row
        return {"available_cash": round(max(0.0, cash - f_cash), 2), "total_asset": self._total_asset(acct),
                "frozen_cash": f_cash, "positions": pos, "updated_at": acct.get("updated_at") or now_str()}

    def account_view(self) -> Dict[str, Any]:
        return self._account_view()

    def wanted_codes(self) -> List[str]:
        codes = set()
        for code, p in (self.account().get("positions") or {}).items():
            try:
                if int((p or {}).get("qty") or 0) > 0:
                    codes.add(str(code))
            except (TypeError, ValueError):
                continue
        codes.update(str(c["code"]) for c in (self._load_cond().get("orders") or [])
                     if isinstance(c, dict) and str(c.get("status")) == COND_ACTIVE and c.get("code"))
        codes.update(str(r["ts_code"]) for r in self._trades()
                     if isinstance(r, dict) and str(r.get("status")) in ("REPORTED", "PARTIAL") and r.get("ts_code"))
        return sorted(codes)
