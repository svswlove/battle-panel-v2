# -*- coding: utf-8 -*-
"""paper 条件单持久化、新建、撤单与逐轮触发评估 Mixin。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.plugins.paper import state

_TS_CODE_SUFFIXES = (".SH", ".SZ", ".BJ")
COND_TYPES: Dict[str, Dict[str, Any]] = {
    "stop_loss":       {"side": "sell", "mode": "le",          "label": "止损卖出"},
    "take_profit":     {"side": "sell", "mode": "ge",          "label": "止盈卖出"},
    "trailing_sell":   {"side": "sell", "mode": "trail",       "label": "回落卖出"},
    "rebound_buy":     {"side": "buy",  "mode": "rebound",     "label": "反弹买入"},
    "breakout_buy":    {"side": "buy",  "mode": "ge",          "label": "突破买入"},
    "time_order":      {"side": None,   "mode": "time",        "label": "定时委托"},
    "breakeven_stop":  {"side": "sell", "mode": "breakeven",   "label": "保本止损"},
    "ma5_break":       {"side": "sell", "mode": "ma5",         "label": "破五日线卖出"},
    "signal_buy":      {"side": "buy",  "mode": "signal",      "label": "信号买入"},
    "ma_pullback_buy": {"side": "buy",  "mode": "ma_pullback", "label": "回踩均线买入"},
    "key_k_break":     {"side": "buy",  "mode": "key_k",       "label": "关键K低吸"},
}
COND_ACTIVE, SINGLE_ORDER_CAP_RATIO, MIN_LOT = "ACTIVE", 0.10, 100
SIGNAL_NAMES = {"BREAKOUT", "PULLBACK", "VWAP_RECLAIM", "HOOK_TURN", "WEAK_TO_STRONG"}
COND_TERMINAL = ("TRIGGERED", "CANCELLED", "EXPIRED", "FAILED")


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def to_ts_code(code) -> Optional[str]:
    if not code:
        return None
    c = str(code).strip()
    if len(c) == 9 and c[:6].isdigit() and c[6:] in _TS_CODE_SUFFIXES:
        return c
    if len(c) == 6 and c.isdigit():
        if c[:3] == "920" or c[0] in ("4", "8"):
            return c + ".BJ"
        if c[0] in ("6", "5", "9"):
            return c + ".SH"
        if c[0] in ("0", "1", "2", "3"):
            return c + ".SZ"
    return None


class PaperOrderError(Exception):
    """业务拒绝（HTTP 层转 4xx）。"""
    def __init__(self, message: str, code: str = "invalid", status: int = 422):
        super().__init__(message)
        self.code, self.status = code, status


ManualOrderError = PaperOrderError


def _req(ok: Any, msg: str, code: str = "invalid", status: int = 422) -> None:
    if not ok:
        raise PaperOrderError(msg, code, status)


def _price_tick(code: str) -> float:
    return 0.001 if str(code or "")[:6].startswith(("5", "1")) else 0.01


def _round_tick(price: float, code: str) -> float:
    t = _price_tick(code)
    return round(round(float(price) / t) * t, 4 if t < 0.01 else 3)


def _f(v) -> Optional[float]:
    try:
        return f if (f := float(v)) == f and abs(f) != float("inf") else None
    except (TypeError, ValueError):
        return None


def _today8() -> str:
    return time.strftime("%Y%m%d")


def _days_left(vu: str) -> Optional[int]:
    if len(vu) != 8:
        return None
    try:
        return (datetime.strptime(vu, "%Y%m%d") - datetime.strptime(_today8(), "%Y%m%d")).days
    except ValueError:
        return None


def _eval_price_trigger(c: Dict[str, Any], spec: Dict[str, Any], trigger: Dict[str, Any],
                        q: Dict[str, Any], last: float, now_hm: str) -> Tuple[bool, bool]:
    changed, hit, mode = False, False, spec["mode"]
    t_price, atr = _f(trigger.get("price")), _f(q.get("atr14"))
    buf = (_f(c.get("buffer_atr")) or 0.0) * (atr or 0.0)
    if mode == "le" and t_price and t_price > 0:
        hit = (last <= t_price - buf) if (buf and now_hm < "14:55") else (last <= t_price)
    elif mode == "ge":
        hit = bool(t_price and t_price > 0 and last >= t_price + buf)
    elif mode == "breakeven" and (entry := _f(c.get("entry"))) and atr:
        if not c.get("armed") and (last - entry) >= 1.5 * atr:
            c["armed"], changed = True, True
        hit = bool(c.get("armed")) and last <= entry
    elif mode == "ma5" and (ma5 := _f(q.get("ma5"))):
        hit = (last < ma5) if now_hm >= "14:57" else (bool(atr) and last < ma5 - buf)
    elif mode in ("ma_pullback", "key_k"):
        k1, k2, t1, t2 = ("white", "yellow", "white", "yellow") if mode == "ma_pullback" else ("ek_close", "ek_open", "upper", "lower")
        a, b = _f(q.get(k1)), _f(q.get(k2))
        tgt, tol = str(trigger.get("target") or "auto"), (_f(trigger.get("tol")) or 0.005)
        line = a if tgt == t1 else (b if tgt == t2 else None)
        if tgt == "auto":
            line = ((a if last >= a * (1 - tol) else b) if (a and b and a > b) else None) if mode == "ma_pullback" else (a if (a and last >= a * (1 - tol)) else (b or a))
        hit = bool(line and line > 0 and last <= line * (1 + tol))
    elif mode in ("trail", "rebound"):
        key, is_trail = ("peak", True) if mode == "trail" else ("trough", False)
        ext = _f(c.get(key))
        if ext is None or (last > ext if is_trail else last < ext):
            ext, changed, c[key] = last, True, last
        pct, amt = _f(trigger.get("pct")), _f(trigger.get("amount"))
        if pct and pct > 0:
            hit = (last <= ext * (1 - pct / 100.0)) if is_trail else (last >= ext * (1 + pct / 100.0))
        elif amt and amt > 0:
            hit = (last <= ext - amt) if is_trail else (last >= ext + amt)
    return hit, changed


class _CondOrdersMixin:
    """PaperOrderService 的条件单存储、管理与评估方法集。"""

    def _check_kill_switch(self, action: str) -> None:
        ks = state.read_json(self.kill_switch_path, {}) or {}
        if isinstance(ks, dict) and ks.get("active"):
            raise PaperOrderError(f"引擎急停中（{ks.get('reason') or '急停未解除'}），禁止{action}", "killed", 409)

    @staticmethod
    def _parse_qty(qty: Any, side_u: str) -> int:
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise PaperOrderError(f"非法数量：{qty!r}", "invalid")
        _req(qty_i > 0, "数量必须大于 0")
        _req(side_u != "BUY" or qty_i % MIN_LOT == 0, f"买入数量必须是 {MIN_LOT} 股整数倍（当前 {qty_i}）")
        return qty_i

    @staticmethod
    def _parse_otype(order_type: Any, default: str = "limit") -> str:
        otype = str(order_type or default).lower()
        _req(otype in ("limit", "market"), f"非法委托方式：{order_type!r}")
        return otype

    def _load_cond(self) -> Dict[str, Any]:
        doc = state.read_json(self.cond_path, None)
        return doc if isinstance(doc, dict) and isinstance(doc.get("orders"), list) else {"version": 1, "meta": {}, "orders": []}

    def _save_cond(self, doc: Dict[str, Any]) -> None:
        doc.setdefault("meta", {})["updated_at"] = now_str()
        state.atomic_write_json(self.cond_path, doc, audit_event="cond.save", detail=f"orders={len(doc.get('orders') or [])}")

    def list_conditions(self, code: Optional[str] = None, status: Optional[str] = None) -> List[Dict[str, Any]]:
        target, out = (to_ts_code(code) if code else None), []
        for c in self._load_cond().get("orders") or []:
            if not isinstance(c, dict) or (target and str(c.get("code")) != target) or (status and str(c.get("status")) != status):
                continue
            vu = str(c.get("valid_until") or "")
            if (dl := _days_left(vu)) is not None:
                c["days_left"] = dl
                if vu != str(c.get("_days_key") or ""):
                    c["expiring"] = bool(c.get("long_term") and dl <= 3)
            out.append(c)
        return sorted(out, key=lambda c: str(c.get("created_at") or ""), reverse=True)

    def mark_expiring_notified(self, cond_id: str) -> None:
        with state.locked(self.cond_path):
            doc = self._load_cond()
            for c in doc.get("orders") or []:
                if isinstance(c, dict) and c.get("cond_id") == cond_id:
                    c["expiring"] = c["expiring_notified"] = True
                    break
            self._save_cond(doc)

    def add_condition(self, code: str, ctype: str, qty: int, trigger_price: Optional[float] = None,
                      pct: Optional[float] = None, amount: Optional[float] = None, order_type: str = "market",
                      limit_price: Optional[float] = None, side: Optional[str] = None, at: Optional[str] = None,
                      valid_until: Optional[str] = None, group: Optional[str] = None, confirm_count: int = 1,
                      buffer_atr: Optional[float] = None, signal: Optional[str] = None, target: Optional[str] = None,
                      tol: Optional[float] = None, quote: Optional[Dict[str, Any]] = None, name: str = "", note: str = "") -> Dict[str, Any]:
        self._check_kill_switch("新增条件单")
        _req(ts_code := to_ts_code(code), f"非法证券代码：{code!r}")
        _req(spec := COND_TYPES.get(ctype), f"未知条件单类型：{ctype!r}")
        _req((side_u := (side or spec["side"] or "").upper()) in ("BUY", "SELL"), "定时委托必须指定方向（buy/sell）")
        qty_i, avail = self._parse_qty(qty, side_u), 0
        if side_u == "SELL":
            avail, held = self.available_qty(ts_code), int((self.position(ts_code) or {}).get("qty") or 0)
            _req(qty_i <= held, f"数量超过持仓：持仓 {held} 股，本次 {qty_i} 股", "no_position")

        mode, trig, entry0, buf0 = spec["mode"], {"price": None, "pct": None, "amount": None, "at": None}, None, _f(buffer_atr)
        if mode in ("breakeven", "ma5"):
            if mode == "breakeven":
                _req(entry0 := _f((self.position(ts_code) or {}).get("cost_price")), "保本止损需要已有持仓成本", "no_position")
            buf0 = 0.3 if buf0 is None else buf0
        elif mode == "signal":
            _req(str(signal or "").strip().upper() in SIGNAL_NAMES, f"未知信号：{signal!r}（可选 {'/'.join(sorted(SIGNAL_NAMES))}）")
        elif mode in ("ma_pullback", "key_k"):
            trig["target"], trig["tol"] = self._validate_target_tol(mode, target, tol)
        elif mode in ("le", "ge"):
            _req((p := _f(trigger_price)) and p > 0, "这类条件单必须填写触发价")
            trig["price"] = _round_tick(p, ts_code)
        elif mode in ("trail", "rebound"):
            pc, am = _f(pct), _f(amount)
            _req((pc and pc > 0) or (am and am > 0), "回落/反弹条件必须填比例（%）或金额（元）其中之一")
            trig["pct"], trig["amount"] = (round(pc, 3) if pc and pc > 0 else None), (round(am, 3) if am and am > 0 else None)
        elif mode == "time":
            hm = str(at or "").strip()
            _req(len(hm) == 5 and hm[2] == ":" and hm.replace(":", "").isdigit(), "定时委托需要 HH:MM 格式的时间")
            trig["at"] = hm

        otype, lp, last = self._parse_otype(order_type, "market"), _f(limit_price), _f((quote or {}).get("last"))
        lp = lp if (lp is not None and lp > 0) else None
        if last and trig["price"] is not None:
            _req(not (mode == "le" and trig["price"] >= last), f"止损/下破触发价必须低于现价（现价 {last:.2f}，填的是 {trig['price']:.2f}）")
            _req(not (mode == "ge" and trig["price"] <= last), f"止盈/上破触发价必须高于现价（现价 {last:.2f}，填的是 {trig['price']:.2f}）")
        rec = {
            "cond_id": None, "code": ts_code, "name": name or "", "type": ctype, "label": spec["label"], "side": side_u, "qty": qty_i,
            "trigger": trig, "order_type": otype, "limit_price": _round_tick(lp, ts_code) if lp else None,
            "valid_until": ("".join(ch for ch in str(valid_until or "") if ch.isdigit())[:8] or _today8()),
            "group": group or None, "status": COND_ACTIVE, "t1_locked": bool(side_u == "SELL" and qty_i > avail), "entry": entry0,
            "signal": (str(signal or "").strip().upper() if mode == "signal" else None),
            "buffer_atr": (buf0 if mode in ("breakeven", "ma5", "le", "ge") else None), "armed": False,
            "confirm_count": max(1, min(10, int(confirm_count or 1))), "hits": 0,
            "peak": last if (mode in ("trail", "rebound") and last) else None,
            "trough": last if (mode in ("trail", "rebound") and last) else None,
            "order_id": None, "reason": None, "long_term": False, "expiring_notified": False,
            "created_at": now_str(), "triggered_at": None, "note": note or "",
        }
        with state.locked(self.cond_path):
            doc = self._load_cond()
            days = _days_left(rec["valid_until"]) or 0
            rec.update(long_term=days >= 10, days_left=days, expiring=bool(days >= 10 and days <= 3))
            if ctype in ("stop_loss", "take_profit"):
                for old in doc["orders"]:
                    if isinstance(old, dict) and old.get("code") == ts_code and old.get("type") == ctype and str(old.get("status")) == COND_ACTIVE:
                        old.update(status="CANCELLED", reason="replaced_by_new_line", closed_at=now_str())
            rec["cond_id"] = self._next_cond_id(doc)
            doc["orders"].append(rec)
            self._save_cond(doc)
        return rec

    def cancel_condition(self, cond_id: str) -> Dict[str, Any]:
        _req(cid := str(cond_id or "").strip(), "缺少条件单号")
        with state.locked(self.cond_path):
            doc = self._load_cond()
            hit = next((c for c in doc["orders"] if isinstance(c, dict) and c.get("cond_id") == cid), None)
            _req(hit is not None, f"条件单不存在：{cid}", "invalid", 404)
            _req(str(hit.get("status")) == COND_ACTIVE, f"条件单已是终态（{hit.get('status')}），不能撤", "invalid", 409)
            hit.update(status="CANCELLED", reason="manual_cancel", closed_at=now_str())
            self._save_cond(doc)
        return hit

    def _next_cond_id(self, doc: Optional[Dict[str, Any]] = None) -> str:
        stamp = time.strftime("%Y%m%d")
        doc = doc if isinstance(doc, dict) else self._load_cond()
        seq = max((int(cid[-4:]) for c in (doc.get("orders") or [])
                   if (cid := str((c or {}).get("cond_id") or "")).startswith("CO" + stamp) and cid[-4:].isdigit()), default=0)
        return f"CO{stamp}{seq + 1:04d}"

    def evaluate(self, quotes: Dict[str, Dict[str, Any]], now_hm: Optional[str] = None, force: bool = False) -> Dict[str, Any]:
        now_hm, today = now_hm or time.strftime("%H:%M"), _today8()
        if not force and not self._session_ok():
            return {"triggered": [], "cancelled": [], "expired": [], "skipped": "closed"}
        trig_out, expired_out, cancelled_out, changed = [], [], [], False
        with state.locked(self.cond_path):
            doc = self._load_cond()
            orders = doc.get("orders") or []
            for c in orders:
                if not isinstance(c, dict) or str(c.get("status")) != COND_ACTIVE:
                    continue
                if str(c.get("valid_until") or today) < today:
                    c.update(status="EXPIRED", reason="valid_until_passed", closed_at=now_str())
                    expired_out.append(c)
                    changed = True
                    continue
                if not (spec := COND_TYPES.get(str(c.get("type")))):
                    continue
                side_u = str(c.get("side") or spec["side"]).upper()
                if side_u == "SELL":
                    t1 = int(c.get("qty") or 0) > self.available_qty(c["code"])
                    if bool(c.get("t1_locked")) != t1:
                        c["t1_locked"], changed = t1, True
                    if not t1 and c.get("blocked") == "t1":
                        c.pop("blocked", None)
                        changed = True
                q, trigger = quotes.get(str(c.get("code"))) or {}, c.get("trigger") or {}
                last = _f(q.get("last"))
                if q.get("fresh") is False and not force:
                    continue
                if spec["mode"] == "time":
                    hit = now_hm >= str(trigger.get("at") or "99:99")
                elif not (last and last > 0):
                    continue
                elif spec["mode"] == "signal":
                    prov = getattr(self, "signal_provider", None)
                    hit = bool(prov and prov(str(c.get("code")), str(c.get("signal") or "")))
                else:
                    hit, chg = _eval_price_trigger(c, spec, trigger, q, last, now_hm)
                    changed = changed or chg
                if not hit:
                    if int(c.get("hits") or 0):
                        c["hits"], changed = 0, True
                    continue
                if (want := int(c.get("confirm_count") or 1)) > 1:
                    c["hits"], changed = int(c.get("hits") or 0) + 1, True
                    if c["hits"] < want:
                        continue
                if spec["mode"] == "time" and not last:
                    continue
                qty_eff = int(c.get("qty") or 0)
                if side_u == "SELL":
                    if (av := self.available_qty(c["code"])) <= 0:
                        if c.get("blocked") != "t1":
                            c["blocked"], c["hits"], changed = "t1", 0, True
                        continue
                    qty_eff = min(qty_eff, av)
                if c.get("blocked") == "t1":
                    c.pop("blocked", None)
                    changed = True
                px, otype = c.get("limit_price"), str(c.get("order_type") or "market")
                if otype == "limit" and not px:
                    px, otype = last, "market"
                try:
                    res = self.place(c["code"], side_u, qty_eff, price=px, order_type=otype, quote=q, source="conditional",
                                     name=str(c.get("name") or ""), note=f"条件单 {c.get('cond_id')} 触发",
                                     meta={"idem_key": f"COND:{c.get('cond_id')}"}, allow_off_hours=force)
                    ord_rec = res.get("order") or {}
                    c.update(status="TRIGGERED", triggered_qty=qty_eff, order_id=ord_rec.get("paper_order_id"),
                             triggered_at=now_str(), trigger_price=last)
                    if qty_eff < int(c.get("qty") or 0):
                        c["reason"] = f"T+1 部分可卖：按可卖量 {qty_eff} 股成交（原单 {int(c.get('qty') or 0)} 股）"
                    if ord_rec.get("filled_price"):
                        c["fill_price"], c["slippage"] = ord_rec["filled_price"], round(float(ord_rec["filled_price"]) - float(last), 4)
                    trig_out.append(c)
                    if grp := c.get("group"):
                        for sib in orders:
                            if sib is not c and isinstance(sib, dict) and sib.get("group") == grp and str(sib.get("status")) == COND_ACTIVE:
                                sib.update(status="CANCELLED", reason="oco_sibling", closed_at=now_str())
                                cancelled_out.append(sib)
                except PaperOrderError as e:
                    c.update(status="FAILED", reason=f"{e.code}: {e}", closed_at=now_str())
                    trig_out.append(c)
                changed = True
            if changed:
                self._save_cond(doc)
        return {"triggered": trig_out, "cancelled": cancelled_out, "expired": expired_out}
