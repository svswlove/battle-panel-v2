# -*- coding: utf-8 -*-
"""app/plugins/sim/matching.py · A 股写实撮合、T+1/除权滚动、条件单与纪律审计引擎。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import threading
import uuid
from typing import Any, Callable

from app.plugins.sim._helpers import append_equity_point, norm_date8, pending_rem as _pending_rem, promote_queued_t1_conds
from app.plugins.sim.replay_calendar import is_replay_finished
from app.plugins.sim.store import DEFAULT_CONFIG, now_str
from app.shared import ashare_matching as _am
from app.shared.ashare_matching import calc_limit_prices, can_cancel_order, check_price_cage, is_bar_in_trading_session, is_etf, is_trading_session, normalize_ts_code, price_decimals, price_limit_ratio, round_price, tick_size

_TZ_SH = _am.TZ_SH
__all__ = ["apply_fill_to_state", "audit_discipline", "build_spot_bar_from_pack", "calc_fees", "calc_limit_prices", "calc_pending_buy_fees", "can_cancel_order", "check_price_cage", "compute_available_qty", "compute_equity", "ensure_live_date_rolled", "evaluate_cond_orders", "execute_order", "is_bar_in_trading_session", "is_etf", "is_trading_session", "live_can_cancel_status", "live_session_status", "match_order", "normalize_ts_code", "now_beijing", "price_decimals", "price_limit_ratio", "roll_to_date", "round_price", "sync_frozen_fields", "sync_position_fields", "tick_size", "universe_lock"]

_UNIVERSE_LOCKS_META = threading.Lock()
_UNIVERSE_LOCKS: dict[str, threading.RLock] = {}
_ZERO_FEES: dict[str, float] = {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "total": 0.0}

def universe_lock(uid: str) -> threading.RLock:
    """按宇宙 uid 返回可重入互斥锁，串行化读改写事务。"""
    key = str(uid or "").strip() or "_default"
    with _UNIVERSE_LOCKS_META:
        if (lk := _UNIVERSE_LOCKS.get(key)) is None:
            lk = _UNIVERSE_LOCKS[key] = threading.RLock()
        return lk

def _cfg(config: dict[str, Any] | None = None, state: dict[str, Any] | None = None) -> dict[str, Any]:
    out = dict(DEFAULT_CONFIG)
    if isinstance(state, dict) and isinstance(state.get("config"), dict):
        out.update(state["config"])
    if isinstance(config, dict):
        out.update(config)
    return out

def calc_fees(side: str, amount: float, ts_code: str, config: dict[str, Any] | None = None) -> dict[str, float]:
    cfg = _cfg(config)
    return _am.calc_fees(side, amount, ts_code, commission_rate=float(cfg.get("commission_rate", 0.0001)), min_commission=float(cfg.get("min_commission", 0.0)), transfer_fee_rate=float(cfg.get("transfer_fee_rate", 0.00001)), stamp_duty_rate=float(cfg.get("stamp_duty_rate", 0.0005)))

def now_beijing() -> _dt.datetime:
    return _am.now_beijing()

def _make_trading_day_checker(ctx: Any = None) -> Callable[[_dt.date], bool]:
    def _check_day(d: _dt.date) -> bool:
        if d.weekday() >= 5:
            return False
        if ctx is not None and callable(fn := getattr(getattr(ctx, "trade_clock", None), "is_trading_day", None)):
            with contextlib.suppress(Exception):
                return bool(fn(d))
        if ctx is not None and callable(call_fn := getattr(getattr(ctx, "quotes", None), "call", None)):
            with contextlib.suppress(Exception):
                if (res := call_fn("workdays.is_workday", d)) is not None:
                    return bool(res)
        return True
    return _check_day

def _cur_hms_d8(now: _dt.datetime | None) -> tuple[str, str]:
    cur = now if isinstance(now, _dt.datetime) else now_beijing()
    return cur.strftime("%H:%M:%S"), cur.strftime("%Y%m%d")

def live_session_status(ctx: Any = None, *, now: _dt.datetime | None = None) -> tuple[bool, str]:
    hms, d8 = _cur_hms_d8(now)
    return is_trading_session(hms, d8, trading_day_checker=_make_trading_day_checker(ctx))

def live_can_cancel_status(ctx: Any = None, *, now: _dt.datetime | None = None, ts_code: str = "") -> tuple[bool, str]:
    hms, d8 = _cur_hms_d8(now)
    return can_cancel_order(hms, d8, ts_code=ts_code, trading_day_checker=_make_trading_day_checker(ctx))

def calc_pending_buy_fees(state: dict[str, Any] | None, *, exclude_order_id: str | None = None, config: dict[str, Any] | None = None) -> float:
    if not isinstance(state, dict):
        return 0.0
    cfg, ex_id = _cfg(config, state), str(exclude_order_id or "").strip()
    return round(sum(calc_fees("BUY", rem * px, normalize_ts_code(str(po.get("ts_code") or "")), cfg)["total"] for po in (state.get("pending_orders") or []) if isinstance(po, dict) and str(po.get("side") or "").upper() == "BUY" and (not ex_id or str(po.get("order_id") or "").strip() != ex_id) and (rem := _pending_rem(po)) > 0 and (px := float(po.get("price") or po.get("limit_price") or 0.0)) > 0), 2)

def sync_frozen_fields(state: dict[str, Any]) -> None:
    pend = [po for po in (state.get("pending_orders") or []) if isinstance(po, dict)]
    state["frozen_cash"] = round(sum(float(po.get("price") or po.get("limit_price") or 0.0) * _pending_rem(po) for po in pend if str(po.get("side") or "").upper() == "BUY"), 2)
    state["frozen_fee"] = calc_pending_buy_fees(state)
    d8 = str(state.get("trade_date") or "")
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict):
            continue
        norm_c = normalize_ts_code(str(code))
        pos["frozen_qty"] = sum(_pending_rem(po) for po in pend if str(po.get("side") or "").upper() == "SELL" and normalize_ts_code(str(po.get("ts_code") or "")) == norm_c)
        if d8:
            pos["available_qty"] = compute_available_qty(pos, d8, norm_c, state=state)

def build_spot_bar_from_pack(pack: dict[str, Any], hms: str, *, prev_close: float | None = None, ts_code: str = "", name: str = "") -> dict[str, Any] | None:
    if not isinstance(pack, dict):
        return None
    intra, as_of_d8 = pack.get("intraday_bars") or [], norm_date8(pack.get("as_of_date"))
    fb_bar = pack["bars"][-1] if (pack.get("bars") and isinstance(pack["bars"][-1], dict) and (not as_of_d8 or norm_date8(pack["bars"][-1].get("trade_date")) == as_of_d8)) else None
    today_bar = pack.get("today_bar") if isinstance(pack.get("today_bar"), dict) else fb_bar
    code, nm = normalize_ts_code(str(ts_code or pack.get("ts_code") or pack.get("code") or "")), str(name or pack.get("name") or "")
    ref_bar = intra[-1] if (intra and isinstance(intra[-1], dict)) else (today_bar if isinstance(today_bar, dict) else None)
    if ref_bar is None:
        return None
    spot_px = float(ref_bar.get("raw_close") or ref_bar.get("close") or pack.get("last_price") or 0.0)
    if spot_px <= 0:
        return None
    pc = prev_close if (prev_close is not None and float(prev_close) > 0) else pack.get("prev_close")
    lim_up, lim_dn = calc_limit_prices(float(pc), code, nm) if (pc is not None and float(pc) > 0) else (None, None)
    eps, sealed_up, sealed_dn = tick_size(code) * 0.5, False, False
    if ref_bar:
        ro, rh, rl, rc = (float(ref_bar.get(f"raw_{k}") if ref_bar.get(f"raw_{k}") is not None else ref_bar.get(k, spot_px)) for k in ("open", "high", "low", "close"))
        flat = abs(ro - rh) <= eps and abs(rh - rl) <= eps and abs(rl - rc) <= eps
        sealed_up = bool(lim_up is not None and ((spot_px >= lim_up - eps and rl >= lim_up - eps) or (flat and rc >= lim_up - eps)))
        sealed_dn = bool(lim_dn is not None and ((spot_px <= lim_dn + eps and rh <= lim_dn + eps) or (flat and rc <= lim_dn + eps)))
    sec = _am.parse_hms_seconds(hms)
    hhmm = ((sec // 3600) * 100 + ((sec % 3600) // 60)) if sec is not None else 0
    spot_bar: dict[str, Any] = {
        "trade_date": ref_bar.get("trade_date") if ref_bar else None, "hhmm": hhmm,
        "time": f"{hhmm // 100:02d}:{hhmm % 100:02d}" if hhmm > 0 else str(hms or "")[:5],
        "open": spot_px, "high": spot_px, "low": spot_px, "close": spot_px,
        "raw_open": spot_px, "raw_high": spot_px, "raw_low": spot_px, "raw_close": spot_px,
        "amount": float(ref_bar.get("amount") or 0.0) if ref_bar else 0.0,
        "is_spot": True, "sealed_up": sealed_up, "sealed_down": sealed_dn,
    }
    if ref_bar:
        if ref_bar.get("volume_shares") is not None:
            spot_bar["volume_shares"] = float(ref_bar["volume_shares"])
        elif ref_bar.get("vol_lots") is not None:
            vl = float(ref_bar["vol_lots"])
            spot_bar["vol_lots"], spot_bar["volume"] = vl, vl * 100.0
        elif ref_bar.get("volume") is not None:
            spot_bar["volume"] = float(ref_bar["volume"])
        elif ref_bar.get("vol") is not None:
            spot_bar["vol"] = float(ref_bar["vol"])
    return spot_bar

# ------------------------------------------------------------ T+1 / T+0 与持仓滚动

def _resolve_t_plus_zero(state: dict[str, Any] | None = None, *, t_plus_zero: bool | None = None, config: dict[str, Any] | None = None) -> bool:
    if t_plus_zero is not None:
        return bool(t_plus_zero)
    if isinstance(state, dict):
        meta = state.get("meta")
        for src in (state.get("rules"), meta.get("dojo") if isinstance(meta, dict) else None, state.get("config")):
            if isinstance(src, dict) and "t_plus_zero" in src:
                return bool(src["t_plus_zero"])
    return bool(config["t_plus_zero"]) if (isinstance(config, dict) and "t_plus_zero" in config) else False

def compute_available_qty(position: dict[str, Any] | None, current_trade_date: str, ts_code: str = "", *, t_plus_zero: bool | None = None, state: dict[str, Any] | None = None) -> int:
    if not isinstance(position, dict):
        return 0
    code = str(ts_code or position.get("ts_code") or "")
    is_t0, frozen = is_etf(code) or _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero), max(0, int(position.get("frozen_qty") or 0))
    if isinstance(lots := position.get("lots"), list) and lots:
        cur_d = str(current_trade_date or "")
        return max(0, sum(max(0, int(lot.get("qty") or 0)) for lot in lots if isinstance(lot, dict) and (is_t0 or lot.get("locked") is False or str(lot.get("buy_date") or "") < cur_d)) - frozen)
    total = max(0, int(position.get("qty") or 0))
    return max(0, (total if is_t0 else min(total, int(position.get("available_qty") or 0))) - frozen)

def _lot_cost_price(lot: dict[str, Any]) -> float:
    return float((lot.get("cost") if lot.get("cost_price") is None else lot.get("cost_price")) or 0.0)

def sync_position_fields(position: dict[str, Any], current_trade_date: str, mark_price: float | None = None, *, t_plus_zero: bool | None = None, state: dict[str, Any] | None = None) -> dict[str, Any]:
    code, cur_d = str(position.get("ts_code") or ""), str(current_trade_date or "")
    t0, etf_flag = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero), is_etf(code)
    lots = [lot for lot in (position.get("lots") or []) if isinstance(lot, dict) and int(lot.get("qty") or 0) > 0]
    for lot in lots:
        if lot.get("cost_price") is None and lot.get("cost") is not None:
            lot["cost_price"] = round(float(lot.get("cost") or 0.0), 4)
        if t0 or etf_flag or (lot.get("locked") is True and str(lot.get("buy_date") or "") < cur_d):
            lot["locked"] = False
    position["lots"] = lots
    qty = position["qty"] = sum(int(lot["qty"]) for lot in lots)
    position["avg_cost"] = round(sum(int(lot["qty"]) * _lot_cost_price(lot) for lot in lots) / qty, 4) if qty > 0 else 0.0
    if mark_price is not None and float(mark_price) > 0:
        mp = float(mark_price)
        position["last_price"] = round(mp, 4)
        position["high_since_entry"] = round(max(float(position.get("high_since_entry") or 0.0), mp), 4)
    position["market_value"] = round(qty * float(position.get("last_price") or position.get("avg_cost") or 0.0), 2)
    position["available_qty"] = compute_available_qty(position, current_trade_date, code, t_plus_zero=t0, state=state)
    return position

def compute_equity(state: dict[str, Any], mark_prices: dict[str, float] | None = None) -> dict[str, float]:
    cash, prices = float(state.get("cash") or 0.0), mark_prices or {}
    mv = sum(qty * (float(p) if ((p := prices.get(code)) is not None and float(p) > 0) else float(pos.get("last_price") or pos.get("avg_cost") or 0.0)) for code, pos in (state.get("positions") or {}).items() if isinstance(pos, dict) and (qty := int(pos.get("qty") or 0)) > 0)
    equity = round(cash + mv, 2)
    return {"cash": round(cash, 2), "market_value": round(mv, 2), "equity": equity, "position_ratio": round(mv / equity, 4) if equity > 0 else 0.0}

def _normalize_corp_actions(corp_actions: dict[str, Any] | list[dict[str, Any]] | None, prev_date: str, new_date: str) -> list[dict[str, Any]]:
    if not corp_actions:
        return []
    raw_list: list[dict[str, Any]] = (
        [{"ts_code": code, **item} for code, val in corp_actions.items() for item in (val if isinstance(val, list) else ([val] if isinstance(val, dict) else [])) if isinstance(item, dict)]
        if isinstance(corp_actions, dict) else [dict(item) for item in corp_actions if isinstance(item, dict)]
    )
    out = [
        {"ts_code": normalize_ts_code(str(item.get("ts_code") or "")), "event_date": ed, "m": float(1.0 if item.get("m") is None else item["m"]), "c": float(0.0 if item.get("c") is None else item["c"])}
        for item in raw_list
        if (ed := str(item.get("event_date") or item.get("ex_date") or new_date).replace("-", "")[:8]) and not ((prev_date and ed <= prev_date) or ed > new_date)
    ]
    out.sort(key=lambda r: (r["event_date"], r["ts_code"]))
    return out

def roll_to_date(
    state: dict[str, Any], new_trade_date: str,
    corp_actions: dict[str, Any] | list[dict[str, Any]] | None = None,
    mark_prices: dict[str, float] | None = None, *, t_plus_zero: bool | None = None,
) -> dict[str, Any]:
    """跨交易日推进：释放过期挂单、解锁 T+1（或保持 T+0）、结算除权分红送转。"""
    new_d8 = norm_date8(new_trade_date)
    if len(new_d8) != 8:
        raise ValueError(f"非法目标交易日: {new_trade_date!r}")
    prev_d8 = norm_date8(state.get("trade_date"))
    expired_orders: list[str] = []
    if new_d8 > prev_d8:
        remaining = []
        for o in (state.get("pending_orders") or []):
            if not isinstance(o, dict):
                continue
            if str(o.get("tif") or "DAY").upper() == "DAY":
                expired_orders.append(str(o.get("order_id") or ""))
            else:
                remaining.append(o)
        state["pending_orders"] = remaining
        sync_frozen_fields(state)
    state["trade_date"], state["sim_time"] = new_d8, "09:30:00"
    meta = state.get("meta") if isinstance(state.get("meta"), dict) else state.setdefault("meta", {})
    applied_set, applied_events = set(meta.get("applied_corp_actions") or []), []
    positions = state.setdefault("positions", {})
    for ca in _normalize_corp_actions(corp_actions, prev_d8, new_d8):
        code, key = ca["ts_code"], f"{ca['ts_code']}:{ca['event_date']}"
        pos = positions.get(code)
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0 or key in applied_set:
            continue
        m, c, old_qty = (ca["m"] if ca["m"] > 0 else 1.0), max(0.0, ca["c"]), int(pos.get("qty") or 0)
        cash_div = round(old_qty * c, 2)
        if cash_div > 0:
            state["cash"] = round(float(state.get("cash") or 0.0) + cash_div, 2)
        new_lots = []
        for lot in (pos.get("lots") or []):
            if not isinstance(lot, dict) or int(lot.get("qty") or 0) <= 0:
                continue
            upd = {**lot, "qty": int(int(lot["qty"]) * m + 1e-9), "cost_price": round((_lot_cost_price(lot) - c) / m, 4)}
            if upd.get("stop_loss_1r") is not None:
                upd["stop_loss_1r"] = round(max(0.001, (float(upd["stop_loss_1r"]) - c) / m), 4)
            if upd["qty"] > 0:
                new_lots.append(upd)
        pos["lots"] = new_lots
        for fld in ("stop_loss_1r", "last_price"):
            if pos.get(fld) is not None:
                pos[fld] = round(max(0.001, (float(pos[fld]) - c) / m), 4)
        applied_set.add(key)
        applied_events.append({"ts_code": code, "event_date": ca["event_date"], "m": m, "c": c, "old_qty": old_qty, "new_qty": sum(x["qty"] for x in new_lots), "cash_dividend": cash_div})
    meta["applied_corp_actions"] = sorted(applied_set)
    unlocked_codes, t0, prices = [], _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero), mark_prices or {}
    for code, pos in list(positions.items()):
        if not isinstance(pos, dict):
            continue
        prev_avail = int(pos.get("available_qty") or 0)
        sync_position_fields(pos, new_d8, mark_price=prices.get(code), t_plus_zero=t0, state=state)
        if int(pos.get("available_qty") or 0) > prev_avail:
            unlocked_codes.append(code)
        if int(pos.get("qty") or 0) <= 0:
            positions.pop(code, None)
    promoted_conds = promote_queued_t1_conds(state, new_d8, compute_available_qty, ts_hms=str(state.get("sim_time") or "09:30:00"))
    eq = compute_equity(state, prices)
    if mark_prices:
        append_equity_point(state, new_d8, state["sim_time"], eq, replace_same_date=True)
    return {"prev_date": prev_d8, "new_date": new_d8, "unlocked_codes": unlocked_codes, "promoted_conds": promoted_conds, "corp_actions_applied": applied_events, "expired_orders": expired_orders, "equity": eq["equity"]}

def ensure_live_date_rolled(state: dict[str, Any], d8: str, hms: str) -> dict[str, Any] | None:
    """实时模拟盘跨日滚动：d8 > state['trade_date'] 时自动滚日。"""
    cur_d8, prev_d8 = norm_date8(d8), norm_date8(state.get("trade_date"))
    if len(cur_d8) == 8 and cur_d8 > prev_d8:
        info = roll_to_date(state, cur_d8)
        if hms:
            state["sim_time"] = str(hms)
        return info
    return None

def expire_intraday_day_orders(state: dict[str, Any], d8: str, hms: str) -> list[dict[str, Any]]:
    """当日收盘后（>= 15:00:30）清理收盘前挂出且未成交的 DAY 挂单，立即释放冻结仓位与现金（保留 15:00 后预埋的隔夜限价单）。"""
    cur_d8 = norm_date8(d8) or norm_date8(state.get("trade_date"))
    sec = _am.parse_hms_seconds(hms)
    if len(cur_d8) != 8 or sec is None or sec < 15 * 3600 + 30:
        return []
    expired, keep = [], []
    for o in (state.get("pending_orders") or []):
        if not isinstance(o, dict):
            continue
        o_d8 = norm_date8(o.get("trade_date")) or cur_d8
        ca = str(o.get("created_at") or "").strip()
        ca_hms = ca.split(" ", 1)[1].strip() if " " in ca else ""
        ca_sec = _am.parse_hms_seconds(ca_hms) if ca_hms else 0
        placed_before_close = (o_d8 < cur_d8) or (o_d8 == cur_d8 and (ca_sec is None or ca_sec <= 15 * 3600))
        if str(o.get("tif") or "DAY").upper() == "DAY" and placed_before_close:
            expired.append({**o, "status": "EXPIRED", "expired_at": f"{cur_d8[:4]}-{cur_d8[4:6]}-{cur_d8[6:8]} {hms[:8]}"})
        else:
            keep.append(o)
    if not expired:
        return []
    state["pending_orders"] = keep
    sync_frozen_fields(state)
    return expired

# ------------------------------------------------------------ 确定性写实撮合（委托 ashare_matching）

def _outcome(status: str, code: str, reason: str, order: dict[str, Any]) -> dict[str, Any]:
    return {"status": status, "code": code, "reason": reason, "filled_qty": 0, "filled_price": 0.0, "remaining_qty": int(order.get("qty") or 0), "amount": 0.0, "fees": dict(_ZERO_FEES), "slippage_bps": 0.0}

def match_order(
    order: dict[str, Any], *, state: dict[str, Any] | None = None, quote5: dict[str, Any] | None = None,
    bar: dict[str, Any] | None = None, prev_close: float | None = None, config: dict[str, Any] | None = None,
    t_plus_zero: bool | None = None, as_of_time: str | None = None, as_of_date: str | None = None,
    enforce_session: bool = False, session_ok: bool | None = None, session_reason: str = "", allow_off_hours: bool = False,
) -> dict[str, Any]:
    """确定性写实撮合（实时五档 quote5 / 历史 bar 双模式，核心规则全委托 ashare_matching）。"""
    cfg, t0 = _cfg(config, state), _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero, config=config)
    if is_replay_finished(state):
        return _outcome("REJECTED", "CAMPAIGN_FINISHED", "该回放战役已完赛/停止（只读封存），禁止继续委托下单", order)
    side = str(order.get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return _outcome("REJECTED", "INVALID_SIDE", f"非法买卖方向: {side!r}", order)
    ts_code, name, otype, qty = normalize_ts_code(str(order.get("ts_code") or "")), str(order.get("name") or ""), str(order.get("order_type") or "limit").lower(), int(order.get("qty") or 0)
    if otype not in ("limit", "market", "auction"):
        return _outcome("REJECTED", "INVALID_ORDER_TYPE", f"非法委托方式: {otype!r}", order)
    if qty <= 0:
        return _outcome("REJECTED", "INVALID_QTY", "委托股数必须大于 0", order)
    trade_date = str(as_of_date or order.get("trade_date") or (state.get("trade_date") if state else "") or "")
    avail_qty: int | None = None
    if state is not None and side == "SELL":
        avail_qty = compute_available_qty((state.get("positions") or {}).get(ts_code), trade_date, ts_code, t_plus_zero=t0, state=state)
        if qty > avail_qty:
            return _outcome("REJECTED", "INSUFFICIENT_T1_AVAILABLE", f"可用可卖不足（申请 {qty} > 可卖 {avail_qty}，T+1 锁定中）", order)
    odd_clear = False
    if side == "BUY" and (qty < 100 or qty % 100 != 0):
        return _outcome("REJECTED", "INVALID_LOT_SIZE", "买入数量必须是 100 股整数倍", order)
    if side == "SELL" and qty % 100 != 0:
        if (avail_qty is not None and qty == avail_qty) or (avail_qty is None and bool(order.get("allow_odd_lot_sell", False))):
            odd_clear = True
        else:
            return _outcome("REJECTED", "INVALID_LOT_SIZE", "卖出非 100 整数倍仅允许零股全清", order)
    pc = prev_close if prev_close is not None else ((quote5.get("prev_close") or quote5.get("pre_close")) if isinstance(quote5, dict) else (bar.get("prev_close") if isinstance(bar, dict) else None))
    limit_up, limit_down = calc_limit_prices(float(pc), ts_code, name) if (pc is not None and float(pc) > 0) else (None, None)
    eps, limit_price = tick_size(ts_code) * 0.5, float(order.get("price") or order.get("limit_price") or 0.0)
    if otype == "limit":
        if limit_price <= 0:
            return _outcome("REJECTED", "INVALID_PRICE", "限价单必须指定正委托价", order)
        limit_price = round_price(limit_price, ts_code)
        if limit_up is not None and limit_price > limit_up + eps:
            return _outcome("REJECTED", "PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 超过涨停价 {limit_up}", order)
        if limit_down is not None and limit_price < limit_down - eps:
            return _outcome("REJECTED", "PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 低于跌停价 {limit_down}", order)
    slip_bps = float(cfg.get("slippage_bps", 5.0) if order.get("slippage_bps") is None else order["slippage_bps"])
    exclude_oid = str(order.get("order_id") or "").strip() or None

    def _check_cash(est_px: float, fill_q: int) -> dict[str, Any] | None:
        if state is None or side != "BUY":
            return None
        avail_cash = float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0) - calc_pending_buy_fees(state, exclude_order_id=exclude_oid, config=cfg)
        est_amt = round(fill_q * est_px, 2)
        need = est_amt + calc_fees("BUY", est_amt, ts_code, cfg)["total"]
        return _outcome("REJECTED", "INSUFFICIENT_CASH", f"可用资金不足（需 {need:.2f} > 可用 {max(0.0, avail_cash):.2f}）", order) if need > avail_cash + 1e-6 else None
    if (not allow_off_hours) and (session_ok is not None or enforce_session or as_of_time is not None):
        in_sess, sess_msg = (
            (bool(session_ok), session_reason or ("交易时段" if session_ok else "非交易时段"))
            if session_ok is not None
            else is_trading_session(as_of_time or (state.get("sim_time") if isinstance(state, dict) else None), trade_date, allow_call_auction=(otype == "auction"))
        )
        if not in_sess:
            if isinstance(state, dict) and state.get("mode") == "tm_campaign" and "非交易日" in sess_msg:
                return _outcome("REJECTED", "NON_TRADING_DAY", f"当前回放日 {trade_date} 处于{sess_msg}，严禁按昨收假盘口撮合或挂单", order)
            if otype in ("market", "auction"):
                return _outcome("REJECTED", "OFF_HOURS_MARKET_REJECTED", f"当前处于{sess_msg}，非交易时段禁止市价单（无对手盘），请改用限价挂单或开盘后再试", order)
            return _check_cash(limit_price, qty) or _outcome("PENDING", "OFF_HOURS_PENDING", f"当前处于{sess_msg}，限价委托已挂单（等待进入交易时段后按盘口撮合）", order)
    pending_mode, lp_arg = bool(order.get("_pending_recheck", False)), (limit_price if otype == "limit" else None)
    if isinstance(quote5, dict):
        raw_res, default_reason = _am.match_order_book(side, qty, order_type=otype, limit_price=lp_arg, quote=quote5, ts_code=ts_code, slippage_bps=slip_bps if otype in ("market", "auction") else 0.0, limit_up=limit_up, limit_down=limit_down, allow_stale=allow_off_hours, allow_odd_lot=odd_clear, strict_price_cage=bool(cfg.get("strict_price_cage", True)), is_call_auction=(otype == "auction"), pending_mode=pending_mode), "quote5"
    elif isinstance(bar, dict):
        raw_res, default_reason = _am.match_historical_bar(side, qty, order_type=otype, limit_price=lp_arg, bar=bar, ts_code=ts_code, slippage_bps=slip_bps if otype in ("market", "auction") else 0.0, max_vol_ratio=float(cfg.get("max_vol_ratio", 0.25)), limit_up=limit_up, limit_down=limit_down, allow_odd_lot=odd_clear, strict_limit_fill=bool(cfg.get("strict_limit_fill", False)), strict_price_cage=bool(cfg.get("strict_price_cage", True)) and bool(bar.get("is_spot", False)) and (not pending_mode), is_call_auction=(otype == "auction"), market_price_mode=str(order.get("market_price_mode") or "close"), default_volume_unit="shares"), "bar"
    elif isinstance(state, dict) and state.get("mode") == "tm_campaign" and otype == "limit" and (session_ok or enforce_session):
        return _check_cash(limit_price, qty) or _outcome("PENDING", "NO_TODAY_QUOTE_PENDING", f"{ts_code} 当前时段暂无有效当日成交行情（仅昨收占位），限价委托已挂单等待有效交易时段", order)
    else:
        return _outcome("REJECTED", "NO_MARKET_DATA", "缺少当日有效 quote5 或 bar 行情输入（严禁按昨收假撮合）", order)
    b_status = str(raw_res.get("status") or "REJECTED")
    if b_status == "REJECTED":
        return _outcome("REJECTED", str(raw_res.get("code") or "REJECTED"), str(raw_res.get("reason") or "委托被拒"), order)
    if b_status == "PENDING":
        return (_check_cash(limit_price, qty) if (otype == "limit" and side == "BUY") else None) or _outcome("PENDING", str(raw_res.get("code") or "PENDING"), str(raw_res.get("reason") or "挂单等待"), order)
    fill_q, fill_px = int(raw_res.get("filled_qty") or 0), float(raw_res.get("filled_price") or 0.0)
    if (err := _check_cash(fill_px, fill_q)) is not None:
        return err
    px = round_price(fill_px, ts_code)
    amt, status = round(fill_q * px, 2), ("FILLED" if fill_q >= qty else "PARTIAL")
    return {"status": status, "code": status, "reason": str(raw_res.get("reason") or default_reason), "filled_qty": fill_q, "filled_price": px, "remaining_qty": max(0, qty - fill_q), "amount": amt, "fees": calc_fees(side, amt, ts_code, cfg), "slippage_bps": round(float(raw_res.get("slippage_bps") or 0.0), 2)}

def apply_fill_to_state(state: dict[str, Any], order: dict[str, Any], match_result: dict[str, Any], *, t_plus_zero: bool | None = None) -> dict[str, Any]:
    """将已成交结果原子应用到 state 账本（FIFO 扣减 lots），返回不可变 execution 记录。"""
    status, fill_qty = str(match_result.get("status") or ""), int(match_result.get("filled_qty") or 0)
    if status not in ("FILLED", "PARTIAL") or fill_qty <= 0:
        raise ValueError(f"非成交状态无法入账: {status}")
    t0, side = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero), str(order.get("side") or "").upper()
    ts_code, name = normalize_ts_code(str(order.get("ts_code") or "")), str(order.get("name") or "")
    trade_date = str(order.get("trade_date") or state.get("trade_date") or "")
    px, amt, fees = float(match_result["filled_price"]), float(match_result["amount"]), match_result.get("fees") or {}
    total_fee, stop_loss = float(fees.get("total") or 0.0), order.get("stop_loss_1r")
    positions, realized_out, cost_basis_out, realized_pct_out = state.setdefault("positions", {}), None, None, None
    if side == "BUY":
        state["cash"] = round(float(state.get("cash") or 0.0) - amt - total_fee, 2)
        if not isinstance(pos := positions.get(ts_code), dict):
            pos = positions[ts_code] = {"ts_code": ts_code, "name": name, "qty": 0, "available_qty": 0, "frozen_qty": 0, "avg_cost": 0.0, "last_price": px, "market_value": 0.0, "stop_loss_1r": stop_loss, "high_since_entry": px, "lots": []}
        if name and not pos.get("name"):
            pos["name"] = name
        if stop_loss is not None:
            pos["stop_loss_1r"] = float(stop_loss)
        pos.setdefault("lots", []).append({"buy_date": trade_date, "qty": fill_qty, "cost_price": round((amt + total_fee) / fill_qty, 4), "locked": not (t0 or is_etf(ts_code)), "stop_loss_1r": float(stop_loss) if stop_loss is not None else None})
        sync_position_fields(pos, trade_date, mark_price=px, t_plus_zero=t0, state=state)
    else:
        if not isinstance(pos := positions.get(ts_code), dict):
            raise ValueError(f"无持仓可卖: {ts_code}")
        state["cash"] = round(float(state.get("cash") or 0.0) + amt - total_fee, 2)
        rem, cost_closed, new_lots, etf_flag = fill_qty, 0.0, [], is_etf(ts_code)
        for lot in (pos.get("lots") or []):
            if not isinstance(lot, dict) or (l_qty := int(lot.get("qty") or 0)) <= 0:
                continue
            if rem > 0 and (etf_flag or t0 or lot.get("locked") is False or str(lot.get("buy_date") or "") < trade_date):
                take = min(l_qty, rem)
                cost_closed += take * _lot_cost_price(lot)
                rem -= take
                if l_qty > take:
                    new_lots.append({**lot, "qty": l_qty - take})
            else:
                new_lots.append(dict(lot))
        pos["lots"] = new_lots
        realized_out, cost_basis_out = round((amt - total_fee) - cost_closed, 2), round(cost_closed, 2)
        realized_pct_out = round((realized_out / cost_closed) * 100.0, 2) if cost_closed > 0 else 0.0
        state["realized_pnl"] = round(float(state.get("realized_pnl") or 0.0) + realized_out, 2)
        sync_position_fields(pos, trade_date, mark_price=px, t_plus_zero=t0, state=state)
        rem_pos_qty = int(pos.get("qty") or 0)
        if rem_pos_qty <= 0:
            positions.pop(ts_code, None)
        td_d8 = norm_date8(trade_date)
        sim_close_ts = _resolve_sim_close_ts(state, td_d8, fallback_ts=str(order.get("ts") or "") or None)
        for co in (state.get("cond_orders") or []):
            if not isinstance(co, dict) or str(co.get("status") or "ACTIVE").upper() not in ("ACTIVE", "QUEUED_T1"):
                continue
            if normalize_ts_code(str(co.get("ts_code") or co.get("code") or "")) != ts_code or str(co.get("side") or "SELL").upper() != "SELL":
                continue
            if rem_pos_qty <= 0:
                co["status"], co["closed_at"], co["cancel_reason"] = "CANCELLED", sim_close_ts, "position_closed"
            elif (c_qty := int(co.get("qty") or 0)) > rem_pos_qty:
                co.setdefault("orig_qty", c_qty)
                co["qty"], co["adjusted_at"], co["adjust_reason"] = rem_pos_qty, sim_close_ts, "position_reduced"
    return {
        "exec_id": f"ex_{uuid.uuid4().hex[:12]}", "order_id": str(order.get("order_id") or f"ord_{uuid.uuid4().hex[:10]}"),
        "ts": str(order.get("ts") or now_str()), "trade_date": trade_date, "ts_code": ts_code,
        "name": name or (positions.get(ts_code, {}).get("name", "")), "side": side, "qty": fill_qty,
        "price": px, "amount": amt, "fee": total_fee, "realized_pnl": realized_out, "cost_basis": cost_basis_out,
        "realized_pnl_pct": realized_pct_out, "stamp_duty": float(fees.get("stamp_duty") or 0.0),
        "commission": float(fees.get("commission") or 0.0), "transfer_fee": float(fees.get("transfer_fee") or 0.0),
        "slippage_bps": float(match_result.get("slippage_bps") or 0.0),
        "tag": str(order.get("tag") or order.get("logic_tag") or ""), "logic_tag": str(order.get("logic_tag") or order.get("tag") or ""),
        "mood_tag": str(order.get("mood_tag") or ""), "stop_loss_1r": float(stop_loss) if stop_loss is not None else None,
        "discipline_flags": list(order.get("discipline_flags") or []), "reason": str(match_result.get("reason") or ""),
        **({"source": str(order["source"])} if order.get("source") else {}), **({"cond_id": str(order["cond_id"])} if order.get("cond_id") else {}), **({"playbook_id": str(order["playbook_id"])} if order.get("playbook_id") else {}),
    }

def execute_order(state: dict[str, Any], order: dict[str, Any], **kwargs: Any) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    res = match_order(order, state=state, **kwargs)
    return (apply_fill_to_state(state, order, res, t_plus_zero=kwargs.get("t_plus_zero")), res) if (res["status"] in ("FILLED", "PARTIAL") and res["filled_qty"] > 0) else (None, res)

# ------------------------------------------------------------ 条件单评估 & 纪律审计官

def _resolve_sim_close_ts(state: dict[str, Any] | None, td_d8: str, *, fallback_ts: str | None = None) -> str:
    """回放态统一返回仿真时间戳，非回放态返回当前系统时间。"""
    if fallback_ts:
        return fallback_ts
    if isinstance(state, dict) and len(td_d8) == 8 and str(state.get("mode") or "live_paper") != "live_paper":
        return f"{td_d8[:4]}-{td_d8[4:6]}-{td_d8[6:8]} {str(state.get('sim_time') or '15:00:00')}"
    return now_str()


def evaluate_cond_orders(
    cond_orders: list[dict[str, Any]], market_by_code: dict[str, dict[str, Any]], *,
    state: dict[str, Any] | None = None, t_plus_zero: bool | None = None,
) -> list[dict[str, Any]]:
    """评估活跃条件单（stop_loss / take_profit / trailing_sell / breakout_buy / ma5_break）。"""
    triggered: list[dict[str, Any]] = []
    trade_date = str(state.get("trade_date") or "") if isinstance(state, dict) else ""
    td_d8, t0 = norm_date8(trade_date), _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)
    for cond in cond_orders:
        if not isinstance(cond, dict) or str(cond.get("status") or "ACTIVE").upper() != "ACTIVE":
            continue
        if (vu_raw := cond.get("valid_until")) and len(td_d8) == 8 and (vu_d8 := norm_date8(vu_raw)) and vu_d8 < td_d8:
            cond["status"] = "EXPIRED"
            cond.setdefault("closed_at", _resolve_sim_close_ts(state, td_d8))
            continue
        code = normalize_ts_code(str(cond.get("ts_code") or ""))
        snap = market_by_code.get(code) or market_by_code.get(str(cond.get("ts_code") or ""))
        if not isinstance(snap, dict) or (last_px := float(snap.get("close") or snap.get("last") or snap.get("price") or 0.0)) <= 0:
            continue
        hi_px, lo_px = float(snap.get("high") or last_px), float(snap.get("low") or last_px)
        ctype, trig_px = str(cond.get("type") or "").lower(), float(cond.get("trigger_price") or 0.0)
        fired, fire_price, trig_line, detail, side = False, last_px, None, "", str(cond.get("side") or "").upper()
        if ctype == "stop_loss":
            side = "SELL"
            if trig_px > 0 and lo_px <= trig_px + 1e-9:
                fired, fire_price, trig_line, detail = True, min(last_px, trig_px), trig_px, f"触发止损 {lo_px:.3f} <= {trig_px:.3f}"
        elif ctype in ("take_profit", "breakout_buy"):
            side = "SELL" if ctype == "take_profit" else "BUY"
            if trig_px > 0 and hi_px >= trig_px - 1e-9:
                fired, fire_price, trig_line, detail = True, max(last_px, trig_px), trig_px, f"{'触发止盈' if ctype == 'take_profit' else '突破买入触发'} {hi_px:.3f} >= {trig_px:.3f}"
        elif ctype == "trailing_sell":
            side = "SELL"
            trail_pct, prev_peak = float(cond.get("trail_pct") or 0.0), float(cond.get("peak_price") or 0.0)
            if trail_pct > 0 and prev_peak > 0 and lo_px <= (prev_stop := prev_peak * (1.0 - trail_pct / 100.0)) + 1e-9:
                fired, fire_price, trig_line, detail = True, min(last_px, prev_stop), prev_stop, f"移动止盈回撤触发：前峰值 {prev_peak:.3f}，止盈线 {prev_stop:.3f}"
            peak = max(prev_peak, hi_px)
            cond["peak_price"] = round(peak, 4)
            if trail_pct > 0 and peak > 0:
                stop_line = peak * (1.0 - trail_pct / 100.0)
                cond["stop_line"] = round(stop_line, 4)
                if not fired and last_px <= stop_line + 1e-9:
                    fired, fire_price, trig_line, detail = True, min(last_px, stop_line), stop_line, f"移动止盈回撤触发：峰值 {peak:.3f}，止盈线 {stop_line:.3f}"
        elif ctype == "ma5_break":
            side = "SELL"
            ma5 = snap.get("ma5") if snap.get("ma5") is not None else cond.get("ma5")
            if ma5 is not None and float(ma5) > 0 and last_px < float(ma5) - 1e-9:
                fired, fire_price, trig_line, detail = True, last_px, float(ma5), f"跌破 MA5 触发 {last_px:.3f} < {float(ma5):.3f}"
        if not fired:
            continue
        if trig_line is not None:
            cond["triggered_threshold"] = round(float(trig_line), 4)
        t1_blocked = side == "SELL" and isinstance(state, dict) and compute_available_qty((state.get("positions") or {}).get(code), trade_date, code, t_plus_zero=t0, state=state) <= 0
        c_otype, c_lp_raw = str(cond.get("order_type") or "market").strip().lower(), cond.get("limit_price")
        triggered.append({
            "cond_id": str(cond.get("cond_id") or cond.get("id") or ""), "ts_code": code, "type": ctype, "side": side,
            "qty": int(cond.get("qty") or 0), "order_type": c_otype if c_otype in ("limit", "market") else "market",
            "limit_price": round_price(float(c_lp_raw), code) if (c_lp_raw is not None and float(c_lp_raw) > 0) else None,
            "trigger_price": round_price(fire_price, code), "trigger_line": round(float(trig_line), 4) if trig_line is not None else None,
            "detail": detail, "t1_blocked": t1_blocked, "cond": copy.deepcopy(cond),
        })
    return triggered

def audit_discipline(
    order: dict[str, Any], state: dict[str, Any], env_snapshot: dict[str, Any] | None = None, *,
    quote_or_bar: dict[str, Any] | None = None, config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """下单纪律审计官：检查 RED_GATE / OVER_CAP / CHASING_HIGH / OVER_CONCENTRATED。"""
    cfg, env = _cfg(config, state), env_snapshot if isinstance(env_snapshot, dict) else {}
    cooldown_sec = int(cfg.get("cooldown_sec", 3))
    if str(order.get("side") or "BUY").upper() != "BUY":
        return {"flags": [], "flag_codes": [], "requires_cooldown": False, "cooldown_sec": cooldown_sec, "severity": "ok", "is_compliant": True}
    flags, ts_code, qty = [], normalize_ts_code(str(order.get("ts_code") or "")), int(order.get("qty") or 0)
    px = float(order.get("price") or order.get("limit_price") or 0.0) or (float(quote_or_bar.get("close") or quote_or_bar.get("last") or quote_or_bar.get("price") or 0.0) if isinstance(quote_or_bar, dict) else 0.0)
    order_val, eq_info = max(0.0, qty * px), compute_equity(state)
    equity = eq_info["equity"] if eq_info["equity"] > 0 else float(state.get("initial_cash") or 1.0)
    gates = env.get("gates") if isinstance(env.get("gates"), dict) else {}
    is_arena = bool(((state.get("meta") or {}).get("arena_agent_id")) or cfg.get("autonomous_position_sizing"))
    cap_pct = env.get("position_cap_pct") if env.get("position_cap_pct") is not None else (env["position_cap"].get("final_pct") if isinstance(env.get("position_cap"), dict) else None)
    reg_obj, sent_obj = env.get("regime"), (env.get("sentiment") if isinstance(env.get("sentiment"), dict) else {})
    reg_state = reg_obj.get("state") if isinstance(reg_obj, dict) else reg_obj
    sent_stage, sent_score = sent_obj.get("stage"), sent_obj.get("score")
    gate_st = str(env.get("gate_status") or gates.get("emotion") or "").lower() or "unknown"
    cap_zero = cap_pct is not None and float(cap_pct) <= 0
    bear_ice = reg_state == "空" and sent_stage in ("退潮", "冰点")
    is_red = gate_st == "red" or str(gates.get("emotion") or "").lower() == "red" or cap_zero
    gate_details = {
        "gate_status": "red" if is_red else gate_st,
        "amv_regime": reg_state, "sentiment_stage": sent_stage, "sentiment_score": sent_score,
        "position_cap_pct": cap_pct, "trend_baseline_ref_pct": cap_pct, "arena_blocking": not is_arena,
        "red_triggers": [k for k, v in (("position_cap_zero", cap_zero), ("bear_and_ebb_or_ice", bear_ice)) if v] or (["env_gate_red"] if is_red else []),
        "rule": (
            "客观市场气象遥测（竞技场零拦截、零扣分）：trend_baseline_ref_pct 为面板右侧趋势基准参考值（非席位仓位上限），右侧趋势派可顺向控仓，冰点转折/左侧潜伏/动量突破等流派可自主逆向或突破利用"
            if is_arena else
            "position_cap_pct<=0 或 (amv_regime=='空' 且 sentiment_stage∈{'退潮','冰点'}) 时触发 RED_GATE 红灯禁开新仓；当 cap_pct>0 且情绪进入分歧/修复/发酵时自动转黄/绿灯放行"
        ),
    }
    if (not is_arena) and is_red:
        snap_txt = f"（当前 AMV={reg_state or '—'}、情绪={sent_stage or '—'}{f'/{sent_score}' if sent_score is not None else ''}、仓位上限={cap_pct if cap_pct is not None else '—'}%）"
        flags.append({"code": "RED_GATE", "label": "红灯硬干", "detail": f"当前情绪/仓位三道门处于红灯禁开仓状态{snap_txt}，强行开新仓属严重违纪", "severity": "violation"})
    if (not is_arena) and cap_pct is not None and float(cap_pct) > 0 and equity > 0 and (proj_ratio := (eq_info["market_value"] + order_val) / equity * 100.0) > float(cap_pct) + 1e-6:
        flags.append({"code": "OVER_CAP", "label": "超仓红线", "detail": f"成交后总仓位约 {proj_ratio:.1f}% > AMV 上限 {float(cap_pct):.0f}%", "severity": "violation"})
    chasing_th, day_pct = float(cfg.get("chasing_pct_threshold", 7.0)), order.get("change_pct")
    if day_pct is None and isinstance(quote_or_bar, dict):
        if quote_or_bar.get("pct") is not None:
            day_pct = float(quote_or_bar["pct"])
        elif quote_or_bar.get("change_pct") is not None:
            day_pct = float(quote_or_bar["change_pct"])
        elif (pc := float(quote_or_bar.get("prev_close") or 0.0)) > 0 and (cur := float(quote_or_bar.get("close") or quote_or_bar.get("last") or px or 0.0)) > 0:
            day_pct = (cur / pc - 1.0) * 100.0
    if (not is_arena) and day_pct is not None and float(day_pct) > chasing_th and not (bool(order.get("in_plan", False)) or str(order.get("logic_tag") or "") in ("计划打板", "计划突破")):
        flags.append({"code": "CHASING_HIGH", "label": "情绪追高", "detail": f"当日涨幅 {float(day_pct):.2f}% > {chasing_th:.1f}% 且未标注计划内打板/突破", "severity": "warn"})
    max_single = float(cfg.get("max_single_pos_pct", 0.35))
    existing_mv = float(ep.get("market_value") or 0.0) if isinstance(ep := (state.get("positions") or {}).get(ts_code), dict) else 0.0
    if (not is_arena) and (proj_single := (existing_mv + order_val) / equity if equity > 0 else 0.0) > max_single + 1e-6:
        flags.append({"code": "OVER_CONCENTRATED", "label": "单票重仓", "detail": f"成交后单票占比约 {proj_single * 100:.1f}% > 红线 {max_single * 100:.0f}%", "severity": "violation"})
    has_viol = any(f["severity"] == "violation" for f in flags)
    return {"flags": flags, "flag_codes": [f["code"] for f in flags], "gate_details": gate_details, "requires_cooldown": has_viol, "cooldown_sec": cooldown_sec, "severity": "violation" if has_viol else ("warn" if flags else "ok"), "is_compliant": not has_viol}
