# -*- coding: utf-8 -*-
"""paper 条件单持久化、新建、撤单与逐轮触发评估 Mixin。"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.plugins.paper import state

_TS_CODE_SUFFIXES = (".SH", ".SZ", ".BJ")

COND_TYPES: Dict[str, Dict[str, str]] = {
    "stop_loss":     {"side": "sell", "mode": "le",        "label": "止损卖出"},
    "take_profit":   {"side": "sell", "mode": "ge",        "label": "止盈卖出"},
    "trailing_sell": {"side": "sell", "mode": "trail",     "label": "回落卖出"},
    "rebound_buy":   {"side": "buy",  "mode": "rebound",   "label": "反弹买入"},
    "breakout_buy":  {"side": "buy",  "mode": "ge",        "label": "突破买入"},
    "time_order":    {"side": None,   "mode": "time",      "label": "定时委托"},
    "breakeven_stop": {"side": "sell", "mode": "breakeven", "label": "保本止损"},
    "ma5_break":      {"side": "sell", "mode": "ma5",       "label": "破五日线卖出"},
    "signal_buy":     {"side": "buy",  "mode": "signal",    "label": "信号买入"},
    "ma_pullback_buy": {"side": "buy", "mode": "ma_pullback", "label": "回踩均线买入"},
    "key_k_break":     {"side": "buy", "mode": "key_k",      "label": "关键K低吸"},
}
COND_ACTIVE = "ACTIVE"
SIGNAL_NAMES = {"BREAKOUT", "PULLBACK", "VWAP_RECLAIM", "HOOK_TURN", "WEAK_TO_STRONG"}
COND_TERMINAL = ("TRIGGERED", "CANCELLED", "EXPIRED", "FAILED")
SINGLE_ORDER_CAP_RATIO = 0.10
MIN_LOT = 100


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def to_ts_code(code) -> Optional[str]:
    if not code:
        return None
    c = str(code).strip()
    if len(c) == 9 and c[:6].isdigit() and c[6:] in _TS_CODE_SUFFIXES:
        return c
    if len(c) == 6 and c.isdigit():
        if c[:3] == "920":
            return c + ".BJ"
        if c[0] in ("6", "5", "9"):
            return c + ".SH"
        if c[0] in ("0", "1", "2", "3"):
            return c + ".SZ"
        if c[0] in ("4", "8"):
            return c + ".BJ"
    return None


class PaperOrderError(Exception):
    """业务拒绝（HTTP 层转 4xx）。"""

    def __init__(self, message: str, code: str = "invalid", status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


ManualOrderError = PaperOrderError


def _price_tick(code: str) -> float:
    return 0.001 if str(code or "")[:6].startswith(("5", "1")) else 0.01


def _round_tick(price: float, code: str) -> float:
    t = _price_tick(code)
    return round(round(float(price) / t) * t, 4 if t < 0.01 else 3)


def _f(v) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def _today8() -> str:
    return time.strftime("%Y%m%d")


def _eval_price_trigger(c: Dict[str, Any], spec: Dict[str, Any], trigger: Dict[str, Any],
                        q: Dict[str, Any], last: float, now_hm: str) -> Tuple[bool, bool]:
    """根据行情与触发规则评估价格/均线条件，返回 (hit, changed)。"""
    changed = False
    hit = False
    mode = spec["mode"]
    t_price = _f(trigger.get("price"))
    _atr = _f(q.get("atr14"))
    _buf = (_f(c.get("buffer_atr")) or 0.0) * (_atr or 0.0)
    if mode == "le":
        if t_price is not None and t_price > 0:
            hit = (last <= t_price - _buf) if (_buf and now_hm < "14:55") else (last <= t_price)
    elif mode == "ge":
        hit = t_price is not None and t_price > 0 and last >= t_price + _buf
    elif mode == "breakeven":
        _entry = _f(c.get("entry"))
        if _entry and _atr:
            if not c.get("armed") and (last - _entry) >= 1.5 * _atr:
                c["armed"] = True
                changed = True
            hit = bool(c.get("armed")) and last <= _entry
    elif mode == "ma5":
        _ma5 = _f(q.get("ma5"))
        if _ma5:
            hit = (last < _ma5) if now_hm >= "14:57" else (bool(_atr) and last < _ma5 - _buf)
    elif mode == "ma_pullback":
        _w, _y = _f(q.get("white")), _f(q.get("yellow"))
        _t, _tol = str(trigger.get("target") or "auto"), (_f(trigger.get("tol")) or 0.005)
        line = _w if _t == "white" else (_y if _t == "yellow" else None)
        if _t == "auto" and _w and _y and _w > _y:
            line = _w if last >= _w * (1 - _tol) else _y
        if line and line > 0:
            hit = last <= line * (1 + _tol)
    elif mode == "key_k":
        _up, _dn = _f(q.get("ek_close")), _f(q.get("ek_open"))
        _t, _tol = str(trigger.get("target") or "auto"), (_f(trigger.get("tol")) or 0.005)
        line = _up if _t == "upper" else (_dn if _t == "lower" else None)
        if _t == "auto":
            line = _up if (_up and last >= _up * (1 - _tol)) else (_dn or _up)
        if line and line > 0:
            hit = last <= line * (1 + _tol)
    elif mode == "trail":
        peak = _f(c.get("peak"))
        if peak is None or last > peak:
            peak = last
            c["peak"] = peak
            changed = True
        pct, amt = _f(trigger.get("pct")), _f(trigger.get("amount"))
        if pct and pct > 0:
            hit = last <= peak * (1 - pct / 100.0)
        elif amt and amt > 0:
            hit = last <= peak - amt
    elif mode == "rebound":
        trough = _f(c.get("trough"))
        if trough is None or last < trough:
            trough = last
            c["trough"] = trough
            changed = True
        pct, amt = _f(trigger.get("pct")), _f(trigger.get("amount"))
        if pct and pct > 0:
            hit = last >= trough * (1 + pct / 100.0)
        elif amt and amt > 0:
            hit = last >= trough + amt
    return hit, changed


class _CondOrdersMixin:
    """PaperOrderService 的条件单存储、管理与评估方法集。"""

    def _load_cond(self) -> Dict[str, Any]:
        doc = state.read_json(self.cond_path, None)
        if not isinstance(doc, dict) or not isinstance(doc.get("orders"), list):
            doc = {"version": 1, "meta": {}, "orders": []}
        return doc

    def _save_cond(self, doc: Dict[str, Any]) -> None:
        doc.setdefault("meta", {})["updated_at"] = now_str()
        state.atomic_write_json(self.cond_path, doc, audit_event="cond.save",
                                detail="orders=%d" % len(doc.get("orders") or []))

    def list_conditions(self, code: Optional[str] = None,
                        status: Optional[str] = None) -> List[Dict[str, Any]]:
        out = []
        for c in self._load_cond().get("orders") or []:
            if not isinstance(c, dict):
                continue
            if code and str(c.get("code")) != to_ts_code(code):
                continue
            if status and str(c.get("status")) != status:
                continue
            try:
                _vu = str(c.get("valid_until") or "")
                if len(_vu) == 8:
                    c["days_left"] = (datetime.strptime(_vu, "%Y%m%d")
                                      - datetime.strptime(_today8(), "%Y%m%d")).days
                    if _vu != str(c.get("_days_key") or ""):
                        c["expiring"] = bool(c.get("long_term") and c["days_left"] <= 3)
            except ValueError:
                pass
            out.append(c)
        out.sort(key=lambda c: str(c.get("created_at") or ""), reverse=True)
        return out

    def mark_expiring_notified(self, cond_id: str) -> None:
        with state.locked(self.cond_path):
            doc = self._load_cond()
            for c in doc.get("orders") or []:
                if isinstance(c, dict) and c.get("cond_id") == cond_id:
                    c["expiring"] = True
                    c["expiring_notified"] = True
                    break
            self._save_cond(doc)

    def add_condition(self, code: str, ctype: str, qty: int,
                      trigger_price: Optional[float] = None,
                      pct: Optional[float] = None, amount: Optional[float] = None,
                      order_type: str = "market", limit_price: Optional[float] = None,
                      side: Optional[str] = None, at: Optional[str] = None,
                      valid_until: Optional[str] = None, group: Optional[str] = None,
                      confirm_count: int = 1, buffer_atr: Optional[float] = None,
                      signal: Optional[str] = None, target: Optional[str] = None,
                      tol: Optional[float] = None, quote: Optional[Dict[str, Any]] = None,
                      name: str = "", note: str = "") -> Dict[str, Any]:
        ks = state.read_json(self.kill_switch_path, {}) or {}
        if isinstance(ks, dict) and ks.get("active"):
            raise PaperOrderError(
                f"引擎急停中（{ks.get('reason') or '急停未解除'}），禁止新增条件单", "killed", 409)
        ts_code = to_ts_code(code)
        if not ts_code:
            raise PaperOrderError(f"非法证券代码：{code!r}", "invalid")
        spec = COND_TYPES.get(ctype)
        if not spec:
            raise PaperOrderError(f"未知条件单类型：{ctype!r}", "invalid")
        side_u = (side or spec["side"] or "").upper()
        if side_u not in ("BUY", "SELL"):
            raise PaperOrderError("定时委托必须指定方向（buy/sell）", "invalid")
        try:
            qty_i = int(qty)
        except (TypeError, ValueError):
            raise PaperOrderError(f"非法数量：{qty!r}", "invalid")
        if qty_i <= 0:
            raise PaperOrderError("数量必须大于 0", "invalid")
        if side_u == "BUY" and qty_i % MIN_LOT != 0:
            raise PaperOrderError(f"买入数量必须是 {MIN_LOT} 股整数倍", "invalid")
        avail = 0
        if side_u == "SELL":
            avail = self.available_qty(ts_code)
            held = int((self.position(ts_code) or {}).get("qty") or 0)
            if qty_i > held:
                raise PaperOrderError(f"数量超过持仓：持仓 {held} 股，本次 {qty_i} 股", "no_position")

        trig = {"price": None, "pct": None, "amount": None, "at": None}
        entry0 = None
        buf0 = _f(buffer_atr)
        if spec["mode"] in ("breakeven", "ma5"):
            if spec["mode"] == "breakeven":
                entry0 = _f((self.position(ts_code) or {}).get("cost_price"))
                if not entry0:
                    raise PaperOrderError("保本止损需要已有持仓成本", "no_position")
            buf0 = _f(buffer_atr)
            if buf0 is None:
                buf0 = 0.3
        elif spec["mode"] == "signal":
            sig0 = str(signal or "").strip().upper()
            if sig0 not in SIGNAL_NAMES:
                raise PaperOrderError(f"未知信号：{signal!r}（可选 {'/'.join(sorted(SIGNAL_NAMES))}）", "invalid")
        elif spec["mode"] in ("ma_pullback", "key_k"):
            t = str(target or "auto").strip().lower()
            allowed = (("auto", "yellow", "white") if spec["mode"] == "ma_pullback"
                       else ("auto", "upper", "lower"))
            if t not in allowed:
                raise PaperOrderError("目标位可选 %s" % "/".join(allowed), "invalid")
            trig["target"] = t
            tl = _f(tol if tol is not None else 0.005)
            if tl is None or tl <= 0 or tl > 0.05:
                raise PaperOrderError("容差需在 0–5% 之间（默认 0.5%）", "invalid")
            trig["tol"] = round(tl, 4)
        elif spec["mode"] in ("le", "ge"):
            p = _f(trigger_price)
            if not p or p <= 0:
                raise PaperOrderError("这类条件单必须填写触发价", "invalid")
            trig["price"] = _round_tick(p, ts_code)
        elif spec["mode"] in ("trail", "rebound"):
            pc, am = _f(pct), _f(amount)
            if (not pc or pc <= 0) and (not am or am <= 0):
                raise PaperOrderError("回落/反弹条件必须填比例（%）或金额（元）其中之一", "invalid")
            trig["pct"] = round(pc, 3) if pc and pc > 0 else None
            trig["amount"] = round(am, 3) if am and am > 0 else None
        elif spec["mode"] == "time":
            hm = str(at or "").strip()
            if not (len(hm) == 5 and hm[2] == ":" and hm.replace(":", "").isdigit()):
                raise PaperOrderError("定时委托需要 HH:MM 格式的时间", "invalid")
            trig["at"] = hm

        otype = str(order_type or "market").lower()
        if otype not in ("limit", "market"):
            raise PaperOrderError(f"非法委托方式：{order_type!r}", "invalid")
        lp = _f(limit_price)
        if lp is not None and lp <= 0:
            lp = None
        q = quote or {}
        last = _f(q.get("last"))
        if last and trig["price"] is not None:
            if spec["mode"] == "le" and trig["price"] >= last:
                raise PaperOrderError(
                    f"止损/下破触发价必须低于现价（现价 {last:.2f}，填的是 {trig['price']:.2f}）", "invalid")
            if spec["mode"] == "ge" and trig["price"] <= last:
                raise PaperOrderError(
                    f"止盈/上破触发价必须高于现价（现价 {last:.2f}，填的是 {trig['price']:.2f}）", "invalid")
        rec = {
            "cond_id": None, "code": ts_code, "name": name or "", "type": ctype,
            "label": spec["label"], "side": side_u, "qty": qty_i, "trigger": trig,
            "order_type": otype, "limit_price": _round_tick(lp, ts_code) if lp else None,
            "valid_until": ("".join(ch for ch in str(valid_until or "") if ch.isdigit())[:8] or _today8()),
            "group": group or None, "status": COND_ACTIVE,
            "t1_locked": bool(side_u == "SELL" and qty_i > avail),
            "entry": entry0,
            "signal": (str(signal or "").strip().upper() if spec["mode"] == "signal" else None),
            "buffer_atr": (buf0 if spec["mode"] in ("breakeven", "ma5", "le", "ge") else None),
            "armed": False, "confirm_count": max(1, min(10, int(confirm_count or 1))),
            "hits": 0,
            "peak": last if (spec["mode"] in ("trail", "rebound") and last) else None,
            "trough": last if (spec["mode"] in ("trail", "rebound") and last) else None,
            "order_id": None, "reason": None, "long_term": False, "expiring_notified": False,
            "created_at": now_str(), "triggered_at": None, "note": note or "",
        }
        with state.locked(self.cond_path):
            doc = self._load_cond()
            try:
                _days = (datetime.strptime(rec["valid_until"], "%Y%m%d")
                         - datetime.strptime(_today8(), "%Y%m%d")).days
            except ValueError:
                _days = 0
            rec["long_term"] = bool(_days >= 10)
            rec["days_left"] = _days
            rec["expiring"] = bool(rec["long_term"] and _days <= 3)
            if ctype in ("stop_loss", "take_profit"):
                for old in doc["orders"]:
                    if (isinstance(old, dict) and old.get("code") == ts_code
                            and old.get("type") == ctype and str(old.get("status")) == COND_ACTIVE):
                        old["status"] = "CANCELLED"
                        old["reason"] = "replaced_by_new_line"
                        old["closed_at"] = now_str()
            rec["cond_id"] = self._next_cond_id(doc)
            doc["orders"].append(rec)
            self._save_cond(doc)
        return rec

    def cancel_condition(self, cond_id: str) -> Dict[str, Any]:
        cid = str(cond_id or "").strip()
        if not cid:
            raise PaperOrderError("缺少条件单号", "invalid")
        with state.locked(self.cond_path):
            doc = self._load_cond()
            hit = next((c for c in doc["orders"] if isinstance(c, dict) and c.get("cond_id") == cid), None)
            if hit is None:
                raise PaperOrderError(f"条件单不存在：{cid}", "invalid", 404)
            if str(hit.get("status")) != COND_ACTIVE:
                raise PaperOrderError(f"条件单已是终态（{hit.get('status')}），不能撤", "invalid", 409)
            hit["status"] = "CANCELLED"
            hit["reason"] = "manual_cancel"
            hit["closed_at"] = now_str()
            self._save_cond(doc)
        return hit

    def _next_cond_id(self, doc: Optional[Dict[str, Any]] = None) -> str:
        stamp = time.strftime("%Y%m%d")
        doc = doc if isinstance(doc, dict) else self._load_cond()
        seq = 0
        for c in doc.get("orders") or []:
            cid = str((c or {}).get("cond_id") or "")
            if cid.startswith("CO" + stamp):
                try:
                    seq = max(seq, int(cid[-4:]))
                except ValueError:
                    pass
        return f"CO{stamp}{seq + 1:04d}"

    def evaluate(self, quotes: Dict[str, Dict[str, Any]], now_hm: Optional[str] = None,
                 force: bool = False) -> Dict[str, Any]:
        now_hm = now_hm or time.strftime("%H:%M")
        today = _today8()
        if not force and not self._session_ok():
            return {"triggered": [], "cancelled": [], "expired": [], "skipped": "closed"}
        trig_out, expired_out, cancelled_out = [], [], []
        changed = False
        with state.locked(self.cond_path):
            doc = self._load_cond()
            orders = doc.get("orders") or []
            for c in orders:
                if not isinstance(c, dict) or str(c.get("status")) != COND_ACTIVE:
                    continue
                if str(c.get("valid_until") or today) < today:
                    c["status"] = "EXPIRED"
                    c["reason"] = "valid_until_passed"
                    c["closed_at"] = now_str()
                    expired_out.append(c)
                    changed = True
                    continue
                spec = COND_TYPES.get(str(c.get("type")))
                if not spec:
                    continue
                if str(c.get("side") or spec["side"]).upper() == "SELL":
                    _t1 = bool(int(c.get("qty") or 0) > self.available_qty(c["code"]))
                    if bool(c.get("t1_locked")) != _t1:
                        c["t1_locked"] = _t1
                        changed = True
                    if not _t1 and c.get("blocked") == "t1":
                        c.pop("blocked", None)
                        changed = True
                q = quotes.get(str(c.get("code"))) or {}
                last = _f(q.get("last"))
                if q.get("fresh") is False and not force:
                    continue
                trigger = c.get("trigger") or {}
                hit = False
                if spec["mode"] == "time":
                    hit = now_hm >= str(trigger.get("at") or "99:99")
                elif not (last and last > 0):
                    continue
                elif spec["mode"] == "signal":
                    _prov = getattr(self, "signal_provider", None)
                    hit = bool(_prov) and bool(_prov(str(c.get("code")), str(c.get("signal") or "")))
                else:
                    hit, chg = _eval_price_trigger(c, spec, trigger, q, last, now_hm)
                    changed = changed or chg
                if not hit:
                    if int(c.get("hits") or 0):
                        c["hits"] = 0
                        changed = True
                    continue
                want = int(c.get("confirm_count") or 1)
                if want > 1:
                    c["hits"] = int(c.get("hits") or 0) + 1
                    changed = True
                    if c["hits"] < want:
                        continue
                if spec["mode"] == "time" and not last:
                    continue
                _qty_eff = int(c.get("qty") or 0)
                if str(c.get("side") or spec["side"]).upper() == "SELL":
                    _av = self.available_qty(c["code"])
                    if _av <= 0:
                        if c.get("blocked") != "t1":
                            c["blocked"] = "t1"
                            c["hits"] = 0
                            changed = True
                        continue
                    if _av < _qty_eff:
                        _qty_eff = _av
                if c.get("blocked") == "t1":
                    c.pop("blocked", None)
                    changed = True
                px = c.get("limit_price")
                otype = str(c.get("order_type") or "market")
                if otype == "limit" and not px:
                    px = last
                    otype = "market"
                try:
                    res = self.place(
                        c["code"], str(c.get("side") or spec["side"]), _qty_eff,
                        price=px, order_type=otype, quote=q, source="conditional",
                        name=str(c.get("name") or ""), note=f"条件单 {c.get('cond_id')} 触发",
                        meta={"idem_key": f"COND:{c.get('cond_id')}"}, allow_off_hours=force,
                    )
                    c["status"] = "TRIGGERED"
                    c["triggered_qty"] = _qty_eff
                    if _qty_eff < int(c.get("qty") or 0):
                        c["reason"] = "T+1 部分可卖：按可卖量 %d 股成交（原单 %d 股）" % (_qty_eff, int(c.get("qty") or 0))
                    c["order_id"] = (res.get("order") or {}).get("paper_order_id")
                    c["triggered_at"] = now_str()
                    c["trigger_price"] = last
                    _ord = res.get("order") or {}
                    if _ord.get("filled_price"):
                        c["fill_price"] = _ord.get("filled_price")
                        c["slippage"] = round(float(_ord["filled_price"]) - float(last), 4)
                    trig_out.append(c)
                    grp = c.get("group")
                    if grp:
                        for sib in orders:
                            if sib is c or not isinstance(sib, dict):
                                continue
                            if sib.get("group") == grp and str(sib.get("status")) == COND_ACTIVE:
                                sib["status"] = "CANCELLED"
                                sib["reason"] = "oco_sibling"
                                sib["closed_at"] = now_str()
                                cancelled_out.append(sib)
                except PaperOrderError as e:
                    c["status"] = "FAILED"
                    c["reason"] = f"{e.code}: {e}"
                    c["closed_at"] = now_str()
                    trig_out.append(c)
                changed = True
            if changed:
                self._save_cond(doc)
        return {"triggered": trig_out, "cancelled": cancelled_out, "expired": expired_out}
