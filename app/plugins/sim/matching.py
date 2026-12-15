# -*- coding: utf-8 -*-
"""app/plugins/sim/matching.py · A 股写实撮合、T+1/除权滚动、条件单与纪律审计引擎。

纯内存计算，零文件 IO、零数据库直连、零外部网络请求。
"""
from __future__ import annotations

import copy
import datetime as _dt
import threading
import uuid
from typing import Any, Callable

from app.plugins.sim.store import DEFAULT_CONFIG, now_str
from app.shared import ashare_matching as _am
from app.shared.ashare_matching import (
    calc_limit_prices,
    can_cancel_order,
    check_price_cage,
    is_bar_in_trading_session,
    is_etf,
    is_trading_session,
    normalize_ts_code,
    price_decimals,
    price_limit_ratio,
    round_price,
    tick_size,
)

_TZ_SH = _am.TZ_SH

__all__ = [
    "apply_fill_to_state",
    "audit_discipline",
    "build_spot_bar_from_pack",
    "calc_fees",
    "calc_limit_prices",
    "calc_pending_buy_fees",
    "can_cancel_order",
    "check_price_cage",
    "compute_available_qty",
    "compute_equity",
    "ensure_live_date_rolled",
    "evaluate_cond_orders",
    "execute_order",
    "is_bar_in_trading_session",
    "is_etf",
    "is_trading_session",
    "live_can_cancel_status",
    "live_session_status",
    "match_order",
    "normalize_ts_code",
    "now_beijing",
    "price_decimals",
    "price_limit_ratio",
    "roll_to_date",
    "round_price",
    "sync_frozen_fields",
    "sync_position_fields",
    "tick_size",
    "universe_lock",
]

_UNIVERSE_LOCKS_META = threading.Lock()
_UNIVERSE_LOCKS: dict[str, threading.RLock] = {}


def universe_lock(uid: str) -> threading.RLock:
    """返回按宇宙 uid 粒度的可重入互斥锁，串行化「读 state -> 撮合/步进 -> 落盘」完整读改写事务，防止并发丢更新。"""
    key = str(uid or "").strip() or "_default"
    with _UNIVERSE_LOCKS_META:
        lk = _UNIVERSE_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _UNIVERSE_LOCKS[key] = lk
        return lk

def _cfg(config: dict[str, Any] | None = None, state: dict[str, Any] | None = None) -> dict[str, Any]:
    out = dict(DEFAULT_CONFIG)
    if isinstance(state, dict) and isinstance(state.get("config"), dict):
        out.update(state["config"])
    if isinstance(config, dict):
        out.update(config)
    return out


def calc_fees(
    side: str,
    amount: float,
    ts_code: str,
    config: dict[str, Any] | None = None,
) -> dict[str, float]:
    """精确核算佣金、过户费与印花税（委托统一内核 ashare_matching.calc_fees，ETF 印花税恒为 0）。"""
    cfg = _cfg(config)
    return _am.calc_fees(
        side,
        amount,
        ts_code,
        commission_rate=float(cfg.get("commission_rate", 0.0001)),
        min_commission=float(cfg.get("min_commission", 0.0)),
        transfer_fee_rate=float(cfg.get("transfer_fee_rate", 0.00001)),
        stamp_duty_rate=float(cfg.get("stamp_duty_rate", 0.0005)),
    )


def now_beijing() -> _dt.datetime:
    """返回当前北京时间（Asia/Shanghai, UTC+8）；单测可 monkeypatch 本函数控制时钟。"""
    return _am.now_beijing()


def _make_trading_day_checker(ctx: Any = None) -> Callable[[_dt.date], bool]:
    def _check_day(d: _dt.date) -> bool:
        if d.weekday() >= 5:
            return False
        tc = getattr(ctx, "trade_clock", None) if ctx is not None else None
        if tc is not None and callable(getattr(tc, "is_trading_day", None)):
            try:
                return bool(tc.is_trading_day(d))
            except Exception:  # noqa: BLE001
                pass
        quotes = getattr(ctx, "quotes", None) if ctx is not None else None
        call_fn = getattr(quotes, "call", None) if quotes is not None else None
        if callable(call_fn):
            try:
                res = call_fn("workdays.is_workday", d)
                if res is not None:
                    return bool(res)
            except Exception:  # noqa: BLE001
                pass
        return d.weekday() < 5

    return _check_day


def live_session_status(
    ctx: Any = None,
    *,
    now: _dt.datetime | None = None,
) -> tuple[bool, str]:
    """实盘态北京时间与交易日历硬门禁判定（先判周末与时段，再问 trade_clock / workdays）。"""
    cur = now if isinstance(now, _dt.datetime) else now_beijing()
    hms = cur.strftime("%H:%M:%S")
    d8 = cur.strftime("%Y%m%d")
    return is_trading_session(hms, d8, trading_day_checker=_make_trading_day_checker(ctx))


def live_can_cancel_status(
    ctx: Any = None,
    *,
    now: _dt.datetime | None = None,
    ts_code: str = "",
) -> tuple[bool, str]:
    """实盘态撤单锁判定（09:20–09:25 与 14:57–15:00 不可撤）。"""
    cur = now if isinstance(now, _dt.datetime) else now_beijing()
    hms = cur.strftime("%H:%M:%S")
    d8 = cur.strftime("%Y%m%d")
    return can_cancel_order(
        hms,
        d8,
        ts_code=ts_code,
        trading_day_checker=_make_trading_day_checker(ctx),
    )


def calc_pending_buy_fees(
    state: dict[str, Any] | None,
    *,
    exclude_order_id: str | None = None,
    config: dict[str, Any] | None = None,
) -> float:
    """汇总当前所有未成交买单的预估费用（用于严格防穿仓，确保现金恒非负）。"""
    if not isinstance(state, dict):
        return 0.0
    cfg = _cfg(config, state)
    ex_id = str(exclude_order_id or "").strip()
    total = 0.0
    for po in (state.get("pending_orders") or []):
        if not isinstance(po, dict):
            continue
        if str(po.get("side") or "").upper() != "BUY":
            continue
        if ex_id and str(po.get("order_id") or "").strip() == ex_id:
            continue
        rem = max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
        px = float(po.get("price") or po.get("limit_price") or 0.0)
        if rem > 0 and px > 0:
            code = normalize_ts_code(str(po.get("ts_code") or ""))
            total += calc_fees("BUY", rem * px, code, cfg)["total"]
    return round(total, 2)


def sync_frozen_fields(state: dict[str, Any]) -> None:
    """根据 pending_orders 原子重算 frozen_cash / frozen_fee 与各持仓 frozen_qty / available_qty。"""
    pend = [po for po in (state.get("pending_orders") or []) if isinstance(po, dict)]
    state["frozen_cash"] = round(
        sum(
            float(po.get("price") or po.get("limit_price") or 0.0)
            * max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in pend
            if str(po.get("side") or "").upper() == "BUY"
        ),
        2,
    )
    state["frozen_fee"] = calc_pending_buy_fees(state)
    d8 = str(state.get("trade_date") or "")
    for code, pos in (state.get("positions") or {}).items():
        if not isinstance(pos, dict):
            continue
        norm_c = normalize_ts_code(str(code))
        pos["frozen_qty"] = sum(
            max(0, int(po.get("qty") or 0) - int(po.get("filled_qty") or 0))
            for po in pend
            if str(po.get("side") or "").upper() == "SELL"
            and normalize_ts_code(str(po.get("ts_code") or "")) == norm_c
        )
        if d8:
            pos["available_qty"] = compute_available_qty(pos, d8, norm_c, state=state)


def build_spot_bar_from_pack(
    pack: dict[str, Any],
    hms: str,
    *,
    prev_close: float | None = None,
    ts_code: str = "",
    name: str = "",
) -> dict[str, Any] | None:
    """为回放态「当前时刻即时下单」构造严格锚定现价的瞬时 Bar（严禁使用历史累计 today_bar 或当前分钟早先高低点倒流撮合）。"""
    if not isinstance(pack, dict):
        return None
    intra_bars = pack.get("intraday_bars") or []
    today_bar = pack.get("today_bar") or (pack["bars"][-1] if pack.get("bars") else None)
    code = normalize_ts_code(str(ts_code or pack.get("ts_code") or pack.get("code") or ""))
    nm = str(name or pack.get("name") or "")

    ref_bar: dict[str, Any] | None = None
    if intra_bars and isinstance(intra_bars[-1], dict):
        ref_bar = intra_bars[-1]
    elif isinstance(today_bar, dict):
        ref_bar = today_bar

    spot_px = float(pack.get("last_price") or 0.0)
    if spot_px <= 0 and isinstance(ref_bar, dict):
        spot_px = float(ref_bar.get("raw_close") or ref_bar.get("close") or 0.0)
    if spot_px <= 0:
        return None

    pc = prev_close if (prev_close is not None and float(prev_close) > 0) else pack.get("prev_close")
    limit_up: float | None = None
    limit_down: float | None = None
    if pc is not None and float(pc) > 0:
        limit_up, limit_down = calc_limit_prices(float(pc), code, nm)
    eps = tick_size(code) * 0.5

    sealed_up = False
    sealed_down = False
    if isinstance(ref_bar, dict):
        ro = float(ref_bar.get("raw_open") if ref_bar.get("raw_open") is not None else ref_bar.get("open", spot_px))
        rh = float(ref_bar.get("raw_high") if ref_bar.get("raw_high") is not None else ref_bar.get("high", spot_px))
        rl = float(ref_bar.get("raw_low") if ref_bar.get("raw_low") is not None else ref_bar.get("low", spot_px))
        rc = float(ref_bar.get("raw_close") if ref_bar.get("raw_close") is not None else ref_bar.get("close", spot_px))
        if limit_up is not None and spot_px >= limit_up - eps and rl >= limit_up - eps:
            sealed_up = True
        if limit_down is not None and spot_px <= limit_down + eps and rh <= limit_down + eps:
            sealed_down = True
        if limit_up is not None and abs(ro - rh) <= eps and abs(rh - rl) <= eps and abs(rl - rc) <= eps and rc >= limit_up - eps:
            sealed_up = True
        if limit_down is not None and abs(ro - rh) <= eps and abs(rh - rl) <= eps and abs(rl - rc) <= eps and rc <= limit_down + eps:
            sealed_down = True

    sec = _am.parse_hms_seconds(hms)
    hhmm = ((sec // 3600) * 100 + ((sec % 3600) // 60)) if sec is not None else 0
    hhmm_str = f"{hhmm // 100:02d}:{hhmm % 100:02d}" if hhmm > 0 else str(hms or "")[:5]
    spot_bar: dict[str, Any] = {
        "trade_date": (ref_bar or {}).get("trade_date") if isinstance(ref_bar, dict) else None,
        "hhmm": hhmm,
        "time": hhmm_str,
        "open": spot_px,
        "high": spot_px,
        "low": spot_px,
        "close": spot_px,
        "raw_open": spot_px,
        "raw_high": spot_px,
        "raw_low": spot_px,
        "raw_close": spot_px,
        "amount": float((ref_bar or {}).get("amount") or 0.0) if isinstance(ref_bar, dict) else 0.0,
        "is_spot": True,
        "sealed_up": sealed_up,
        "sealed_down": sealed_down,
    }
    if isinstance(ref_bar, dict):
        if ref_bar.get("volume_shares") is not None:
            spot_bar["volume_shares"] = float(ref_bar["volume_shares"])
        elif ref_bar.get("vol_lots") is not None:
            vl = float(ref_bar["vol_lots"])
            spot_bar["vol_lots"] = vl
            spot_bar["volume"] = vl * 100.0
        elif ref_bar.get("volume") is not None:
            spot_bar["volume"] = float(ref_bar["volume"])
        elif ref_bar.get("vol") is not None:
            spot_bar["vol"] = float(ref_bar["vol"])
    return spot_bar


# ------------------------------------------------------------ T+1 / T+0 与持仓滚动


def _resolve_t_plus_zero(
    state: dict[str, Any] | None = None,
    *,
    t_plus_zero: bool | None = None,
    config: dict[str, Any] | None = None,
) -> bool:
    """解析账户是否启用 T+0 规则（显式参数 > state['rules']['t_plus_zero'] > dojo/config）。"""
    if t_plus_zero is not None:
        return bool(t_plus_zero)
    if isinstance(state, dict):
        rules = state.get("rules")
        if isinstance(rules, dict) and "t_plus_zero" in rules:
            return bool(rules["t_plus_zero"])
        meta = state.get("meta")
        if isinstance(meta, dict):
            dojo_m = meta.get("dojo")
            if isinstance(dojo_m, dict) and "t_plus_zero" in dojo_m:
                return bool(dojo_m["t_plus_zero"])
        scfg = state.get("config")
        if isinstance(scfg, dict) and "t_plus_zero" in scfg:
            return bool(scfg["t_plus_zero"])
    if isinstance(config, dict) and "t_plus_zero" in config:
        return bool(config["t_plus_zero"])
    return False


def compute_available_qty(
    position: dict[str, Any] | None,
    current_trade_date: str,
    ts_code: str = "",
    *,
    t_plus_zero: bool | None = None,
    state: dict[str, Any] | None = None,
) -> int:
    """按交易日计算可用可卖股数（ETF 或 t_plus_zero=True 恒为 T+0 全部可卖）。"""
    if not isinstance(position, dict):
        return 0
    code = str(ts_code or position.get("ts_code") or "")
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)
    frozen = max(0, int(position.get("frozen_qty") or 0))
    lots = position.get("lots")
    if isinstance(lots, list) and lots:
        if is_etf(code) or t0:
            unlocked = sum(max(0, int(lot.get("qty") or 0)) for lot in lots if isinstance(lot, dict))
        else:
            cur_d = str(current_trade_date or "")
            unlocked = sum(
                max(0, int(lot.get("qty") or 0))
                for lot in lots
                if isinstance(lot, dict)
                and (lot.get("locked") is False or str(lot.get("buy_date") or "") < cur_d)
            )
        return max(0, unlocked - frozen)
    total = max(0, int(position.get("qty") or 0))
    if is_etf(code) or t0:
        return max(0, total - frozen)
    return max(0, min(total, int(position.get("available_qty") or 0)) - frozen)


def _lot_cost_price(lot: dict[str, Any]) -> float:
    raw = lot.get("cost_price")
    if raw is None:
        raw = lot.get("cost")
    return float(raw or 0.0)


def sync_position_fields(
    position: dict[str, Any],
    current_trade_date: str,
    mark_price: float | None = None,
    *,
    t_plus_zero: bool | None = None,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """根据 lots 同步持仓总量、可用量、加权成本与市值（支持 T+0 规则）。"""
    code = str(position.get("ts_code") or "")
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)
    cur_d = str(current_trade_date or "")
    lots = [lot for lot in (position.get("lots") or []) if isinstance(lot, dict) and int(lot.get("qty") or 0) > 0]
    for lot in lots:
        if lot.get("cost_price") is None and lot.get("cost") is not None:
            lot["cost_price"] = round(float(lot.get("cost") or 0.0), 4)
        if t0 or is_etf(code):
            lot["locked"] = False
        elif lot.get("locked") is True and str(lot.get("buy_date") or "") < cur_d:
            lot["locked"] = False
    position["lots"] = lots
    qty = sum(int(lot["qty"]) for lot in lots)
    position["qty"] = qty
    if qty > 0:
        cost_sum = sum(int(lot["qty"]) * _lot_cost_price(lot) for lot in lots)
        position["avg_cost"] = round(cost_sum / qty, 4)
    else:
        position["avg_cost"] = 0.0
    if mark_price is not None and float(mark_price) > 0:
        mp = float(mark_price)
        position["last_price"] = round(mp, 4)
        prev_hi = float(position.get("high_since_entry") or 0.0)
        position["high_since_entry"] = round(max(prev_hi, mp), 4)
    last_p = float(position.get("last_price") or position.get("avg_cost") or 0.0)
    position["market_value"] = round(qty * last_p, 2)
    position["available_qty"] = compute_available_qty(
        position, current_trade_date, code, t_plus_zero=t0, state=state
    )
    return position


def compute_equity(state: dict[str, Any], mark_prices: dict[str, float] | None = None) -> dict[str, float]:
    """计算账户总资产、现金、持仓市值与仓位占比。"""
    cash = float(state.get("cash") or 0.0)
    mv = 0.0
    positions = state.get("positions") or {}
    prices = mark_prices or {}
    for code, pos in positions.items():
        if not isinstance(pos, dict):
            continue
        qty = int(pos.get("qty") or 0)
        if qty <= 0:
            continue
        p = prices.get(code)
        px = float(p) if (p is not None and float(p) > 0) else float(pos.get("last_price") or pos.get("avg_cost") or 0.0)
        mv += qty * px
    equity = round(cash + mv, 2)
    pos_ratio = round(mv / equity, 4) if equity > 0 else 0.0
    return {
        "cash": round(cash, 2),
        "market_value": round(mv, 2),
        "equity": equity,
        "position_ratio": pos_ratio,
    }


def _normalize_corp_actions(
    corp_actions: dict[str, Any] | list[dict[str, Any]] | None,
    prev_date: str,
    new_date: str,
) -> list[dict[str, Any]]:
    if not corp_actions:
        return []
    raw_list: list[dict[str, Any]] = []
    if isinstance(corp_actions, dict):
        for code, val in corp_actions.items():
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, dict):
                        row = dict(item)
                        row.setdefault("ts_code", code)
                        raw_list.append(row)
            elif isinstance(val, dict):
                row = dict(val)
                row.setdefault("ts_code", code)
                raw_list.append(row)
    elif isinstance(corp_actions, list):
        for item in corp_actions:
            if isinstance(item, dict):
                raw_list.append(dict(item))
    out: list[dict[str, Any]] = []
    for item in raw_list:
        code = normalize_ts_code(str(item.get("ts_code") or ""))
        ed = str(item.get("event_date") or item.get("ex_date") or new_date).replace("-", "")[:8]
        if prev_date and ed <= prev_date:
            continue
        if ed > new_date:
            continue
        out.append({
            "ts_code": code,
            "event_date": ed,
            "m": float(item.get("m") if item.get("m") is not None else 1.0),
            "c": float(item.get("c") if item.get("c") is not None else 0.0),
        })
    out.sort(key=lambda r: (r["event_date"], r["ts_code"]))
    return out


def roll_to_date(
    state: dict[str, Any],
    new_trade_date: str,
    corp_actions: dict[str, Any] | list[dict[str, Any]] | None = None,
    mark_prices: dict[str, float] | None = None,
    *,
    t_plus_zero: bool | None = None,
) -> dict[str, Any]:
    """跨交易日推进：释放过期挂单、按交易日解锁 T+1（或保持 T+0）、结算除权分红送转。"""
    new_d8 = str(new_trade_date or "").replace("-", "")[:8]
    if len(new_d8) != 8 or not new_d8.isdigit():
        raise ValueError(f"非法目标交易日: {new_trade_date!r}")
    prev_d8 = str(state.get("trade_date") or "").replace("-", "")[:8]

    expired_orders: list[str] = []
    if new_d8 > prev_d8:
        remaining_pending: list[dict[str, Any]] = []
        for ord_item in (state.get("pending_orders") or []):
            if not isinstance(ord_item, dict):
                continue
            if str(ord_item.get("tif") or "DAY").upper() == "DAY":
                expired_orders.append(str(ord_item.get("order_id") or ""))
                continue
            remaining_pending.append(ord_item)
        state["pending_orders"] = remaining_pending
        sync_frozen_fields(state)

    state["trade_date"] = new_d8
    state["sim_time"] = "09:30:00"

    meta = state.setdefault("meta", {})
    if not isinstance(meta, dict):
        meta = {}
        state["meta"] = meta
    applied_set = set(meta.get("applied_corp_actions") or [])
    applied_events: list[dict[str, Any]] = []

    positions = state.setdefault("positions", {})
    for ca in _normalize_corp_actions(corp_actions, prev_d8, new_d8):
        code = ca["ts_code"]
        pos = positions.get(code)
        if not isinstance(pos, dict) or int(pos.get("qty") or 0) <= 0:
            continue
        key = f"{code}:{ca['event_date']}"
        if key in applied_set:
            continue
        m = ca["m"] if ca["m"] > 0 else 1.0
        c = max(0.0, ca["c"])
        old_qty = int(pos.get("qty") or 0)
        cash_div = round(old_qty * c, 2)
        if cash_div > 0:
            state["cash"] = round(float(state.get("cash") or 0.0) + cash_div, 2)
        new_lots: list[dict[str, Any]] = []
        for lot in (pos.get("lots") or []):
            if not isinstance(lot, dict):
                continue
            l_qty = int(lot.get("qty") or 0)
            if l_qty <= 0:
                continue
            upd_lot = dict(lot)
            upd_lot["qty"] = int(l_qty * m + 1e-9)
            upd_lot["cost_price"] = round((_lot_cost_price(lot) - c) / m, 4)
            if upd_lot.get("stop_loss_1r") is not None:
                upd_lot["stop_loss_1r"] = round(max(0.001, (float(upd_lot["stop_loss_1r"]) - c) / m), 4)
            if upd_lot["qty"] > 0:
                new_lots.append(upd_lot)
        pos["lots"] = new_lots
        if pos.get("stop_loss_1r") is not None:
            pos["stop_loss_1r"] = round(max(0.001, (float(pos["stop_loss_1r"]) - c) / m), 4)
        if pos.get("last_price") is not None:
            pos["last_price"] = round(max(0.001, (float(pos["last_price"]) - c) / m), 4)
        applied_set.add(key)
        applied_events.append({
            "ts_code": code,
            "event_date": ca["event_date"],
            "m": m,
            "c": c,
            "old_qty": old_qty,
            "new_qty": sum(x["qty"] for x in new_lots),
            "cash_dividend": cash_div,
        })

    meta["applied_corp_actions"] = sorted(applied_set)

    unlocked_codes: list[str] = []
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)
    prices = mark_prices or {}
    for code, pos in list(positions.items()):
        if not isinstance(pos, dict):
            continue
        prev_avail = int(pos.get("available_qty") or 0)
        sync_position_fields(pos, new_d8, mark_price=prices.get(code), t_plus_zero=t0, state=state)
        if int(pos.get("available_qty") or 0) > prev_avail:
            unlocked_codes.append(code)
        if int(pos.get("qty") or 0) <= 0:
            positions.pop(code, None)

    eq = compute_equity(state, prices)
    if mark_prices:
        init_cash = float(state.get("initial_cash") or 1.0)
        ret_pct = round((eq["equity"] / init_cash - 1.0) * 100.0, 2) if init_cash > 0 else 0.0
        curve = state.setdefault("equity_curve", [])
        pt = {
            "date": new_d8,
            "time": state["sim_time"],
            "equity": eq["equity"],
            "cash": eq["cash"],
            "market_value": eq["market_value"],
            "return_pct": ret_pct,
        }
        if curve and isinstance(curve[-1], dict) and curve[-1].get("date") == new_d8:
            curve[-1] = pt
        else:
            curve.append(pt)

    return {
        "prev_date": prev_d8,
        "new_date": new_d8,
        "unlocked_codes": unlocked_codes,
        "corp_actions_applied": applied_events,
        "expired_orders": expired_orders,
        "equity": eq["equity"],
    }


def ensure_live_date_rolled(
    state: dict[str, Any],
    d8: str,
    hms: str,
) -> dict[str, Any] | None:
    """实时模拟盘跨日滚动：当 d8 > state['trade_date'] 时调用 roll_to_date 作废昨日 DAY 挂单、解冻并解锁 T+1。"""
    cur_d8 = str(d8 or "").replace("-", "")[:8]
    prev_d8 = str(state.get("trade_date") or "").replace("-", "")[:8]
    if len(cur_d8) == 8 and cur_d8.isdigit() and cur_d8 > prev_d8:
        info = roll_to_date(state, cur_d8)
        if hms:
            state["sim_time"] = str(hms)
        return info
    return None


# ------------------------------------------------------------ 确定性写实撮合（委托 ashare_matching）


def _reject(code: str, reason: str, order: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "REJECTED",
        "code": code,
        "reason": reason,
        "filled_qty": 0,
        "filled_price": 0.0,
        "remaining_qty": int(order.get("qty") or 0),
        "amount": 0.0,
        "fees": {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "total": 0.0},
        "slippage_bps": 0.0,
    }


def _pending(code: str, reason: str, order: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "PENDING",
        "code": code,
        "reason": reason,
        "filled_qty": 0,
        "filled_price": 0.0,
        "remaining_qty": int(order.get("qty") or 0),
        "amount": 0.0,
        "fees": {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "total": 0.0},
        "slippage_bps": 0.0,
    }


def _make_fill(
    side: str,
    ts_code: str,
    req_qty: int,
    fill_qty: int,
    fill_price: float,
    slippage_bps: float,
    reason: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    px = round_price(fill_price, ts_code)
    amt = round(fill_qty * px, 2)
    fees = calc_fees(side, amt, ts_code, cfg)
    status = "FILLED" if fill_qty >= req_qty else "PARTIAL"
    return {
        "status": status,
        "code": status,
        "reason": reason,
        "filled_qty": int(fill_qty),
        "filled_price": px,
        "remaining_qty": max(0, int(req_qty) - int(fill_qty)),
        "amount": amt,
        "fees": fees,
        "slippage_bps": round(float(slippage_bps), 2),
    }


def match_order(
    order: dict[str, Any],
    *,
    state: dict[str, Any] | None = None,
    quote5: dict[str, Any] | None = None,
    bar: dict[str, Any] | None = None,
    prev_close: float | None = None,
    config: dict[str, Any] | None = None,
    t_plus_zero: bool | None = None,
    as_of_time: str | None = None,
    as_of_date: str | None = None,
    enforce_session: bool = False,
    session_ok: bool | None = None,
    session_reason: str = "",
    allow_off_hours: bool = False,
) -> dict[str, Any]:
    """确定性写实撮合（同时支持实时五档 quote5 与历史 bar 两种模式、交易时段硬门禁、价格优先及 T+0 规则）。"""
    cfg = _cfg(config, state)
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero, config=config)
    side = str(order.get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return _reject("INVALID_SIDE", f"非法买卖方向: {side!r}", order)

    ts_code = normalize_ts_code(str(order.get("ts_code") or ""))
    name = str(order.get("name") or "")
    otype = str(order.get("order_type") or "limit").lower()
    if otype not in ("limit", "market", "auction"):
        return _reject("INVALID_ORDER_TYPE", f"非法委托方式: {otype!r}", order)
    qty = int(order.get("qty") or 0)
    if qty <= 0:
        return _reject("INVALID_QTY", "委托股数必须大于 0", order)

    trade_date = str(as_of_date or order.get("trade_date") or (state.get("trade_date") if state else "") or "")
    avail_qty: int | None = None
    if state is not None and side == "SELL":
        pos = (state.get("positions") or {}).get(ts_code)
        avail_qty = compute_available_qty(pos, trade_date, ts_code, t_plus_zero=t0, state=state)
        if qty > avail_qty:
            return _reject(
                "INSUFFICIENT_T1_AVAILABLE",
                f"可用可卖不足（申请 {qty} > 可卖 {avail_qty}，T+1 锁定中）",
                order,
            )

    # 整手校验：买必须 100 整数倍；卖允许零股全清
    odd_clear = False
    if side == "BUY":
        if qty < 100 or qty % 100 != 0:
            return _reject("INVALID_LOT_SIZE", "买入数量必须是 100 股整数倍", order)
    else:
        if qty % 100 != 0:
            if avail_qty is not None and qty == avail_qty:
                odd_clear = True
            elif avail_qty is None and bool(order.get("allow_odd_lot_sell", False)):
                odd_clear = True
            else:
                return _reject("INVALID_LOT_SIZE", "卖出非 100 整数倍仅允许零股全清", order)

    pc = prev_close
    if pc is None and isinstance(quote5, dict):
        pc = quote5.get("prev_close") or quote5.get("pre_close")
    if pc is None and isinstance(bar, dict):
        pc = bar.get("prev_close")
    limit_up: float | None = None
    limit_down: float | None = None
    if pc is not None and float(pc) > 0:
        limit_up, limit_down = calc_limit_prices(float(pc), ts_code, name)

    tick = tick_size(ts_code)
    eps = tick * 0.5
    limit_price = float(order.get("price") or order.get("limit_price") or 0.0)
    if otype == "limit":
        if limit_price <= 0:
            return _reject("INVALID_PRICE", "限价单必须指定正委托价", order)
        limit_price = round_price(limit_price, ts_code)
        if limit_up is not None and limit_price > limit_up + eps:
            return _reject("PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 超过涨停价 {limit_up}", order)
        if limit_down is not None and limit_price < limit_down - eps:
            return _reject("PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 低于跌停价 {limit_down}", order)

    slip_bps = float(order.get("slippage_bps") if order.get("slippage_bps") is not None else cfg.get("slippage_bps", 5.0))
    max_vol_ratio = float(cfg.get("max_vol_ratio", 0.25))
    exclude_oid = str(order.get("order_id") or "").strip() or None

    def _check_cash(est_px: float, fill_q: int) -> dict[str, Any] | None:
        if state is None or side != "BUY":
            return None
        pending_fees = calc_pending_buy_fees(state, exclude_order_id=exclude_oid, config=cfg)
        avail_cash = float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0) - pending_fees
        est_amt = round(fill_q * est_px, 2)
        est_fee = calc_fees("BUY", est_amt, ts_code, cfg)["total"]
        if est_amt + est_fee > avail_cash + 1e-6:
            return _reject(
                "INSUFFICIENT_CASH",
                f"可用资金不足（需 {est_amt + est_fee:.2f} > 可用 {max(0.0, avail_cash):.2f}）",
                order,
            )
        return None

    # ---- 交易时段硬门禁（非交易时段严禁立刻成交：市价单拒单、限价单冻结挂单等待开盘撮合） ----
    check_sess = (not allow_off_hours) and (
        session_ok is not None or enforce_session or as_of_time is not None
    )
    if check_sess:
        if session_ok is not None:
            in_sess = bool(session_ok)
            sess_msg = session_reason or ("交易时段" if in_sess else "非交易时段")
        else:
            eff_hms = as_of_time or (state.get("sim_time") if isinstance(state, dict) else None)
            in_sess, sess_msg = is_trading_session(
                eff_hms,
                trade_date,
                allow_call_auction=(otype == "auction"),
            )
        if not in_sess:
            if otype in ("market", "auction"):
                return _reject(
                    "OFF_HOURS_MARKET_REJECTED",
                    f"当前处于{sess_msg}，非交易时段禁止市价单（无对手盘），请改用限价挂单或开盘后再试",
                    order,
                )
            err = _check_cash(limit_price, qty)
            if err is not None:
                return err
            return _pending(
                "OFF_HOURS_PENDING",
                f"当前处于{sess_msg}，限价委托已挂单（等待进入交易时段后按盘口撮合）",
                order,
            )

    # ---- 模式 A：实时五档盘口撮合（委托 ashare_matching.match_order_book） ----
    if isinstance(quote5, dict):
        strict_cage = bool(cfg.get("strict_price_cage", True))
        pending_mode = bool(order.get("_pending_recheck", False))
        book_res = _am.match_order_book(
            side,
            qty,
            order_type=otype,
            limit_price=limit_price if otype == "limit" else None,
            quote=quote5,
            ts_code=ts_code,
            slippage_bps=slip_bps if otype in ("market", "auction") else 0.0,
            limit_up=limit_up,
            limit_down=limit_down,
            allow_stale=allow_off_hours,
            allow_odd_lot=odd_clear,
            strict_price_cage=strict_cage,
            is_call_auction=(otype == "auction"),
            pending_mode=pending_mode,
        )
        b_status = str(book_res.get("status") or "REJECTED")
        if b_status == "REJECTED":
            return _reject(str(book_res.get("code") or "REJECTED"), str(book_res.get("reason") or "委托被拒"), order)
        if b_status == "PENDING":
            if otype == "limit" and side == "BUY":
                err = _check_cash(limit_price, qty)
                if err is not None:
                    return err
            return _pending(str(book_res.get("code") or "PENDING"), str(book_res.get("reason") or "挂单等待"), order)

        fill_q = int(book_res.get("filled_qty") or 0)
        fill_px = float(book_res.get("filled_price") or 0.0)
        err = _check_cash(fill_px, fill_q)
        if err is not None:
            return err
        return _make_fill(
            side,
            ts_code,
            qty,
            fill_q,
            fill_px,
            float(book_res.get("slippage_bps") or 0.0),
            str(book_res.get("reason") or "quote5"),
            cfg,
        )

    # ---- 模式 B：历史 Bar 确定性撮合（委托 ashare_matching.match_historical_bar） ----
    if not isinstance(bar, dict):
        return _reject("NO_MARKET_DATA", "缺少 quote5 或 bar 行情输入", order)

    is_spot = bool(bar.get("is_spot", False))
    pending_mode = bool(order.get("_pending_recheck", False))
    strict_cage = bool(cfg.get("strict_price_cage", True)) and is_spot and (not pending_mode)
    strict_lim_fill = bool(cfg.get("strict_limit_fill", False))
    bar_res = _am.match_historical_bar(
        side,
        qty,
        order_type=otype,
        limit_price=limit_price if otype == "limit" else None,
        bar=bar,
        ts_code=ts_code,
        slippage_bps=slip_bps,
        max_vol_ratio=max_vol_ratio,
        limit_up=limit_up,
        limit_down=limit_down,
        allow_odd_lot=odd_clear,
        strict_limit_fill=strict_lim_fill,
        strict_price_cage=strict_cage,
        is_call_auction=(otype == "auction"),
        market_price_mode=str(order.get("market_price_mode") or "close"),
        default_volume_unit="shares",
    )
    b_status = str(bar_res.get("status") or "REJECTED")
    if b_status == "REJECTED":
        return _reject(str(bar_res.get("code") or "REJECTED"), str(bar_res.get("reason") or "委托被拒"), order)
    if b_status == "PENDING":
        if otype == "limit" and side == "BUY":
            err = _check_cash(limit_price, qty)
            if err is not None:
                return err
        return _pending(str(bar_res.get("code") or "PENDING"), str(bar_res.get("reason") or "挂单等待"), order)

    fill_q = int(bar_res.get("filled_qty") or 0)
    fill_px = float(bar_res.get("filled_price") or 0.0)
    err = _check_cash(fill_px, fill_q)
    if err is not None:
        return err
    return _make_fill(
        side,
        ts_code,
        qty,
        fill_q,
        fill_px,
        float(bar_res.get("slippage_bps") or 0.0),
        str(bar_res.get("reason") or "bar"),
        cfg,
    )


def apply_fill_to_state(
    state: dict[str, Any],
    order: dict[str, Any],
    match_result: dict[str, Any],
    *,
    t_plus_zero: bool | None = None,
) -> dict[str, Any]:
    """将已成交结果原子应用到 state 账本（FIFO 扣减 lots，支持 T+0），并返回不可变 execution 记录。"""
    status = str(match_result.get("status") or "")
    fill_qty = int(match_result.get("filled_qty") or 0)
    if status not in ("FILLED", "PARTIAL") or fill_qty <= 0:
        raise ValueError(f"非成交状态无法入账: {status}")

    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)
    side = str(order.get("side") or "").upper()
    ts_code = normalize_ts_code(str(order.get("ts_code") or ""))
    name = str(order.get("name") or "")
    trade_date = str(order.get("trade_date") or state.get("trade_date") or "")
    px = float(match_result["filled_price"])
    amt = float(match_result["amount"])
    fees = match_result.get("fees") or {}
    total_fee = float(fees.get("total") or 0.0)
    stop_loss = order.get("stop_loss_1r")

    positions = state.setdefault("positions", {})
    if side == "BUY":
        state["cash"] = round(float(state.get("cash") or 0.0) - amt - total_fee, 2)
        pos = positions.get(ts_code)
        if not isinstance(pos, dict):
            pos = {
                "ts_code": ts_code,
                "name": name,
                "qty": 0,
                "available_qty": 0,
                "frozen_qty": 0,
                "avg_cost": 0.0,
                "last_price": px,
                "market_value": 0.0,
                "stop_loss_1r": stop_loss,
                "high_since_entry": px,
                "lots": [],
            }
            positions[ts_code] = pos
        if name and not pos.get("name"):
            pos["name"] = name
        if stop_loss is not None:
            pos["stop_loss_1r"] = float(stop_loss)
        unit_cost = round((amt + total_fee) / fill_qty, 4)
        lot_locked = False if (t0 or is_etf(ts_code)) else True
        pos.setdefault("lots", []).append({
            "buy_date": trade_date,
            "qty": fill_qty,
            "cost_price": unit_cost,
            "locked": lot_locked,
            "stop_loss_1r": float(stop_loss) if stop_loss is not None else None,
        })
        sync_position_fields(pos, trade_date, mark_price=px, t_plus_zero=t0, state=state)
        realized_out: float | None = None
        cost_basis_out: float | None = None
        realized_pct_out: float | None = None
    else:
        pos = positions.get(ts_code)
        if not isinstance(pos, dict):
            raise ValueError(f"无持仓可卖: {ts_code}")
        state["cash"] = round(float(state.get("cash") or 0.0) + amt - total_fee, 2)
        rem = fill_qty
        cost_closed = 0.0
        new_lots: list[dict[str, Any]] = []
        etf_flag = is_etf(ts_code)
        for lot in (pos.get("lots") or []):
            if not isinstance(lot, dict):
                continue
            l_qty = int(lot.get("qty") or 0)
            if l_qty <= 0:
                continue
            unlocked = etf_flag or t0 or (lot.get("locked") is False) or (str(lot.get("buy_date") or "") < trade_date)
            if rem > 0 and unlocked:
                take = min(l_qty, rem)
                cost_closed += take * _lot_cost_price(lot)
                rem -= take
                left = l_qty - take
                if left > 0:
                    kept = dict(lot)
                    kept["qty"] = left
                    new_lots.append(kept)
            else:
                new_lots.append(dict(lot))
        pos["lots"] = new_lots
        realized = round((amt - total_fee) - cost_closed, 2)
        realized_out = realized
        cost_basis_out = round(cost_closed, 2)
        realized_pct_out = round((realized / cost_closed) * 100.0, 2) if cost_closed > 0 else 0.0
        state["realized_pnl"] = round(float(state.get("realized_pnl") or 0.0) + realized, 2)
        sync_position_fields(pos, trade_date, mark_price=px, t_plus_zero=t0, state=state)
        if int(pos.get("qty") or 0) <= 0:
            positions.pop(ts_code, None)

    return {
        "exec_id": f"ex_{uuid.uuid4().hex[:12]}",
        "order_id": str(order.get("order_id") or f"ord_{uuid.uuid4().hex[:10]}"),
        "ts": str(order.get("ts") or now_str()),
        "trade_date": trade_date,
        "ts_code": ts_code,
        "name": name or (positions.get(ts_code, {}).get("name", "")),
        "side": side,
        "qty": fill_qty,
        "price": px,
        "amount": amt,
        "fee": total_fee,
        "realized_pnl": realized_out,
        "cost_basis": cost_basis_out,
        "realized_pnl_pct": realized_pct_out,
        "stamp_duty": float(fees.get("stamp_duty") or 0.0),
        "commission": float(fees.get("commission") or 0.0),
        "transfer_fee": float(fees.get("transfer_fee") or 0.0),
        "slippage_bps": float(match_result.get("slippage_bps") or 0.0),
        "tag": str(order.get("tag") or order.get("logic_tag") or ""),
        "logic_tag": str(order.get("logic_tag") or order.get("tag") or ""),
        "mood_tag": str(order.get("mood_tag") or ""),
        "stop_loss_1r": float(stop_loss) if stop_loss is not None else None,
        "discipline_flags": list(order.get("discipline_flags") or []),
        "reason": str(match_result.get("reason") or ""),
    }


def execute_order(
    state: dict[str, Any],
    order: dict[str, Any],
    *,
    quote5: dict[str, Any] | None = None,
    bar: dict[str, Any] | None = None,
    prev_close: float | None = None,
    config: dict[str, Any] | None = None,
    t_plus_zero: bool | None = None,
    as_of_time: str | None = None,
    as_of_date: str | None = None,
    enforce_session: bool = False,
    session_ok: bool | None = None,
    session_reason: str = "",
    allow_off_hours: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """一站式撮合并落入账本 state（成交返回 (execution, match_result)，否则 (None, match_result)）。"""
    res = match_order(
        order,
        state=state,
        quote5=quote5,
        bar=bar,
        prev_close=prev_close,
        config=config,
        t_plus_zero=t_plus_zero,
        as_of_time=as_of_time,
        as_of_date=as_of_date,
        enforce_session=enforce_session,
        session_ok=session_ok,
        session_reason=session_reason,
        allow_off_hours=allow_off_hours,
    )
    if res["status"] in ("FILLED", "PARTIAL") and res["filled_qty"] > 0:
        execution = apply_fill_to_state(state, order, res, t_plus_zero=t_plus_zero)
        return execution, res
    return None, res


# ------------------------------------------------------------ 条件单评估（实时/回放同构）


def evaluate_cond_orders(
    cond_orders: list[dict[str, Any]],
    market_by_code: dict[str, dict[str, Any]],
    *,
    state: dict[str, Any] | None = None,
    t_plus_zero: bool | None = None,
) -> list[dict[str, Any]]:
    """评估活跃条件单（支持 stop_loss / take_profit / trailing_sell / breakout_buy / ma5_break）。

    market_by_code[ts_code] 可提供实时 quote（price/last）或历史 bar（open/high/low/close），及可选 ma5。
    """
    triggered: list[dict[str, Any]] = []
    trade_date = str(state.get("trade_date") or "") if isinstance(state, dict) else ""
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero)

    for cond in cond_orders:
        if not isinstance(cond, dict):
            continue
        if str(cond.get("status") or "ACTIVE").upper() != "ACTIVE":
            continue
        vu_raw = cond.get("valid_until")
        if vu_raw and trade_date:
            vu_d8 = "".join(ch for ch in str(vu_raw) if ch.isdigit())[:8]
            td_d8 = "".join(ch for ch in str(trade_date) if ch.isdigit())[:8]
            if len(vu_d8) == 8 and len(td_d8) == 8 and vu_d8 < td_d8:
                cond["status"] = "EXPIRED"
                cond.setdefault("closed_at", now_str())
                continue
        code = normalize_ts_code(str(cond.get("ts_code") or ""))
        snap = market_by_code.get(code) or market_by_code.get(str(cond.get("ts_code") or ""))
        if not isinstance(snap, dict):
            continue

        last_px = float(snap.get("close") or snap.get("last") or snap.get("price") or 0.0)
        hi_px = float(snap.get("high") or last_px)
        lo_px = float(snap.get("low") or last_px)
        if last_px <= 0:
            continue

        ctype = str(cond.get("type") or "").lower()
        trig_px = float(cond.get("trigger_price") or 0.0)
        fired = False
        fire_price = last_px
        detail = ""
        side = str(cond.get("side") or "").upper()

        if ctype == "stop_loss":
            side = "SELL"
            if trig_px > 0 and lo_px <= trig_px + 1e-9:
                fired = True
                fire_price = min(last_px, trig_px)
                detail = f"触发止损 {lo_px:.3f} <= {trig_px:.3f}"
        elif ctype == "take_profit":
            side = "SELL"
            if trig_px > 0 and hi_px >= trig_px - 1e-9:
                fired = True
                fire_price = max(last_px, trig_px)
                detail = f"触发止盈 {hi_px:.3f} >= {trig_px:.3f}"
        elif ctype == "trailing_sell":
            side = "SELL"
            trail_pct = float(cond.get("trail_pct") or 0.0)
            prev_peak = float(cond.get("peak_price") or 0.0)
            if trail_pct > 0 and prev_peak > 0:
                prev_stop = prev_peak * (1.0 - trail_pct / 100.0)
                if lo_px <= prev_stop + 1e-9:
                    fired = True
                    fire_price = min(last_px, prev_stop)
                    detail = f"移动止盈回撤触发：前峰值 {prev_peak:.3f}，止盈线 {prev_stop:.3f}"
            peak = max(prev_peak, hi_px)
            cond["peak_price"] = round(peak, 4)
            if trail_pct > 0 and peak > 0:
                stop_line = peak * (1.0 - trail_pct / 100.0)
                cond["stop_line"] = round(stop_line, 4)
                if not fired and last_px <= stop_line + 1e-9:
                    fired = True
                    fire_price = min(last_px, stop_line)
                    detail = f"移动止盈回撤触发：峰值 {peak:.3f}，止盈线 {stop_line:.3f}"
        elif ctype == "breakout_buy":
            side = "BUY"
            if trig_px > 0 and hi_px >= trig_px - 1e-9:
                fired = True
                fire_price = max(last_px, trig_px)
                detail = f"突破买入触发 {hi_px:.3f} >= {trig_px:.3f}"
        elif ctype == "ma5_break":
            side = "SELL"
            ma5 = snap.get("ma5") if snap.get("ma5") is not None else cond.get("ma5")
            if ma5 is not None and float(ma5) > 0 and last_px < float(ma5) - 1e-9:
                fired = True
                fire_price = last_px
                detail = f"跌破 MA5 触发 {last_px:.3f} < {float(ma5):.3f}"

        if not fired:
            continue

        t1_blocked = False
        if side == "SELL" and isinstance(state, dict):
            pos = (state.get("positions") or {}).get(code)
            avail = compute_available_qty(pos, trade_date, code, t_plus_zero=t0, state=state)
            if avail <= 0:
                t1_blocked = True

        c_otype = str(cond.get("order_type") or "market").strip().lower()
        if c_otype not in ("limit", "market"):
            c_otype = "market"
        c_lp_raw = cond.get("limit_price")
        c_lp = round_price(float(c_lp_raw), code) if (c_lp_raw is not None and float(c_lp_raw) > 0) else None

        triggered.append({
            "cond_id": str(cond.get("cond_id") or cond.get("id") or ""),
            "ts_code": code,
            "type": ctype,
            "side": side,
            "qty": int(cond.get("qty") or 0),
            "order_type": c_otype,
            "limit_price": c_lp,
            "trigger_price": round_price(fire_price, code),
            "detail": detail,
            "t1_blocked": t1_blocked,
            "cond": copy.deepcopy(cond),
        })
    return triggered


# ------------------------------------------------------------ 纪律审计官


def audit_discipline(
    order: dict[str, Any],
    state: dict[str, Any],
    env_snapshot: dict[str, Any] | None = None,
    *,
    quote_or_bar: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """下单纪律审计官：检查 RED_GATE / OVER_CAP / CHASING_HIGH / OVER_CONCENTRATED（止损改为事后拖动设置）。"""
    cfg = _cfg(config, state)
    env = env_snapshot if isinstance(env_snapshot, dict) else {}
    side = str(order.get("side") or "BUY").upper()
    cooldown_sec = int(cfg.get("cooldown_sec", 3))

    if side != "BUY":
        return {
            "flags": [],
            "flag_codes": [],
            "requires_cooldown": False,
            "cooldown_sec": cooldown_sec,
            "severity": "ok",
            "is_compliant": True,
        }

    flags: list[dict[str, Any]] = []
    ts_code = normalize_ts_code(str(order.get("ts_code") or ""))
    qty = int(order.get("qty") or 0)
    px = float(order.get("price") or order.get("limit_price") or 0.0)
    if px <= 0 and isinstance(quote_or_bar, dict):
        px = float(quote_or_bar.get("close") or quote_or_bar.get("last") or quote_or_bar.get("price") or 0.0)
    order_val = max(0.0, qty * px)

    eq_info = compute_equity(state)
    equity = eq_info["equity"] if eq_info["equity"] > 0 else float(state.get("initial_cash") or 1.0)

    # 1. RED_GATE：情绪/三道门红灯强行开仓
    gate_status = str(env.get("gate_status") or "").lower()
    gates = env.get("gates") if isinstance(env.get("gates"), dict) else {}
    cap_pct = env.get("position_cap_pct")
    if cap_pct is None and isinstance(env.get("position_cap"), dict):
        cap_pct = env["position_cap"].get("final_pct")
    if (
        gate_status == "red"
        or str(gates.get("emotion") or "").lower() == "red"
        or (cap_pct is not None and float(cap_pct) <= 0)
    ):
        flags.append({
            "code": "RED_GATE",
            "label": "红灯硬干",
            "detail": "当前情绪/仓位三道门处于红灯禁开仓状态，强行开新仓属严重违纪",
            "severity": "violation",
        })

    # 2. OVER_CAP：买入后总仓位超过 AMV position_cap 红线
    if cap_pct is not None and float(cap_pct) > 0 and equity > 0:
        proj_ratio = (eq_info["market_value"] + order_val) / equity * 100.0
        if proj_ratio > float(cap_pct) + 1e-6:
            flags.append({
                "code": "OVER_CAP",
                "label": "超仓红线",
                "detail": f"成交后总仓位约 {proj_ratio:.1f}% > AMV 上限 {float(cap_pct):.0f}%",
                "severity": "violation",
            })

    # 3. CHASING_HIGH：当日涨幅 > 7% 且非计划追高
    chasing_th = float(cfg.get("chasing_pct_threshold", 7.0))
    day_pct = order.get("change_pct")
    if day_pct is None and isinstance(quote_or_bar, dict):
        if quote_or_bar.get("pct") is not None:
            day_pct = float(quote_or_bar["pct"])
        elif quote_or_bar.get("change_pct") is not None:
            day_pct = float(quote_or_bar["change_pct"])
        else:
            pc = float(quote_or_bar.get("prev_close") or 0.0)
            cur = float(quote_or_bar.get("close") or quote_or_bar.get("last") or px or 0.0)
            if pc > 0 and cur > 0:
                day_pct = (cur / pc - 1.0) * 100.0
    in_plan = bool(order.get("in_plan", False)) or str(order.get("logic_tag") or "") in ("计划打板", "计划突破")
    if day_pct is not None and float(day_pct) > chasing_th and not in_plan:
        flags.append({
            "code": "CHASING_HIGH",
            "label": "情绪追高",
            "detail": f"当日涨幅 {float(day_pct):.2f}% > {chasing_th:.1f}% 且未标注计划内打板/突破",
            "severity": "warn",
        })

    # 5. OVER_CONCENTRATED：单票仓位 > 35%
    max_single = float(cfg.get("max_single_pos_pct", 0.35))
    existing_pos = (state.get("positions") or {}).get(ts_code)
    existing_mv = float(existing_pos.get("market_value") or 0.0) if isinstance(existing_pos, dict) else 0.0
    proj_single = (existing_mv + order_val) / equity if equity > 0 else 0.0
    if proj_single > max_single + 1e-6:
        flags.append({
            "code": "OVER_CONCENTRATED",
            "label": "单票重仓",
            "detail": f"成交后单票占比约 {proj_single * 100:.1f}% > 红线 {max_single * 100:.0f}%",
            "severity": "violation",
        })

    has_violation = any(f["severity"] == "violation" for f in flags)
    severity = "violation" if has_violation else ("warn" if flags else "ok")
    return {
        "flags": flags,
        "flag_codes": [f["code"] for f in flags],
        "requires_cooldown": has_violation,
        "cooldown_sec": cooldown_sec,
        "severity": severity,
        "is_compliant": not has_violation,
    }
