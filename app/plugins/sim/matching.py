# -*- coding: utf-8 -*-
"""app/plugins/sim/matching.py · A 股写实撮合、T+1/除权滚动、条件单与纪律审计引擎。

纯内存计算，零文件 IO、零数据库直连、零外部网络请求。
"""
from __future__ import annotations

import copy
import math
import threading
import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from app.plugins.sim.store import DEFAULT_CONFIG, now_str

__all__ = [
    "apply_fill_to_state",
    "audit_discipline",
    "calc_fees",
    "calc_limit_prices",
    "compute_available_qty",
    "compute_equity",
    "evaluate_cond_orders",
    "execute_order",
    "is_etf",
    "match_order",
    "normalize_ts_code",
    "price_decimals",
    "price_limit_ratio",
    "roll_to_date",
    "round_price",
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

_ETF_PREFIXES: tuple[str, ...] = ("51", "56", "58", "159")
_CHINEXT_STAR_PREFIXES: tuple[str, ...] = ("300", "301", "688", "689")
_BJ_PREFIXES: tuple[str, ...] = ("8", "4", "920")


def _split_code(ts_code: str) -> tuple[str, str]:
    raw = str(ts_code or "").strip().upper()
    if "." in raw:
        body, _, sfx = raw.partition(".")
        return body.strip(), sfx.strip()
    return raw, ""


def normalize_ts_code(code: str) -> str:
    """将 6 位代码或带后缀代码规范化为 XXXXXX.SH/.SZ/.BJ。"""
    body, sfx = _split_code(code)
    if sfx in ("SH", "SZ", "BJ"):
        return f"{body}.{sfx}"
    if len(body) == 6 and body.isdigit():
        if body.startswith(("6", "5", "9")):
            if body.startswith("920"):
                return f"{body}.BJ"
            return f"{body}.SH"
        if body.startswith(("0", "1", "2", "3")):
            return f"{body}.SZ"
        if body.startswith(("4", "8")):
            return f"{body}.BJ"
    return f"{body}.{sfx}" if sfx else body


def is_etf(ts_code: str) -> bool:
    """识别场内 ETF（51/56/58/159 开头 → T+0 且免印花税）。"""
    body, _ = _split_code(ts_code)
    return body.startswith(_ETF_PREFIXES)


def price_decimals(ts_code: str) -> int:
    """价格精度：ETF 3 位（厘），股票 2 位（分）。"""
    return 3 if is_etf(ts_code) else 2


def tick_size(ts_code: str) -> float:
    """最小变动价位：ETF 0.001，股票 0.01。"""
    return 0.001 if is_etf(ts_code) else 0.01


def round_price(value: float, ts_code: str = "", *, decimals: int | None = None) -> float:
    """A 股四舍五入（ROUND_HALF_UP，避免银行家舍入误差）。"""
    dec = price_decimals(ts_code) if decimals is None else int(decimals)
    q = Decimal("1") if dec <= 0 else Decimal("0." + "0" * (dec - 1) + "1")
    return float(Decimal(str(float(value))).quantize(q, rounding=ROUND_HALF_UP))


def price_limit_ratio(ts_code: str, name: str = "") -> float:
    """A 股涨跌停幅度：北交所 30%，创/科 20%，ST/退市 5%，主板 10%。"""
    body, sfx = _split_code(ts_code)
    if sfx == "BJ" or body.startswith(_BJ_PREFIXES):
        return 0.30
    if body.startswith(_CHINEXT_STAR_PREFIXES) or body.startswith("588"):
        return 0.20
    uname = str(name or "").upper()
    if "ST" in uname or "退" in uname:
        return 0.05
    return 0.10


def calc_limit_prices(prev_close: float, ts_code: str, name: str = "") -> tuple[float, float]:
    """按昨收与板块规则精确计算 (涨停价, 跌停价)。"""
    pc = float(prev_close)
    if pc <= 0:
        raise ValueError("prev_close 必须大于 0")
    ratio = price_limit_ratio(ts_code, name)
    dec = price_decimals(ts_code)
    up = round_price(pc * (1.0 + ratio), ts_code, decimals=dec)
    dn = round_price(pc * (1.0 - ratio), ts_code, decimals=dec)
    return up, max(tick_size(ts_code), dn)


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
    """精确核算佣金、过户费与印花税（ETF 印花税恒为 0）。"""
    cfg = _cfg(config)
    amt = max(0.0, float(amount))
    side_u = str(side or "").upper()
    comm_rate = float(cfg.get("commission_rate", 0.0001))
    min_comm = float(cfg.get("min_commission", 0.0))
    transfer_rate = float(cfg.get("transfer_fee_rate", 0.00001))
    stamp_rate = float(cfg.get("stamp_duty_rate", 0.0005))

    commission = round(max(min_comm, amt * comm_rate), 2) if amt > 0 else 0.0
    transfer_fee = round(amt * transfer_rate, 2) if amt > 0 else 0.0
    if side_u == "SELL" and not is_etf(ts_code):
        stamp_duty = round(amt * stamp_rate, 2) if amt > 0 else 0.0
    else:
        stamp_duty = 0.0
    total = round(commission + transfer_fee + stamp_duty, 2)
    return {
        "commission": commission,
        "stamp_duty": stamp_duty,
        "transfer_fee": transfer_fee,
        "total": total,
    }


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
        state["frozen_cash"] = 0.0
        for pos in (state.get("positions") or {}).values():
            if isinstance(pos, dict):
                pos["frozen_qty"] = 0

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


# ------------------------------------------------------------ 确定性写实撮合


def _bar_volume_shares(bar: dict[str, Any]) -> float:
    if bar.get("volume_shares") is not None:
        return max(0.0, float(bar["volume_shares"]))
    if bar.get("vol_lots") is not None:
        return max(0.0, float(bar["vol_lots"]) * 100.0)
    if bar.get("volume") is not None:
        return max(0.0, float(bar["volume"]))
    if bar.get("vol") is not None:
        return max(0.0, float(bar["vol"]))
    return 0.0


def _vol_cap_qty(qty: int, bar_shares: float, max_vol_ratio: float, *, allow_odd: bool = False) -> int:
    if bar_shares <= 0 or max_vol_ratio <= 0:
        return qty
    raw_cap = bar_shares * max_vol_ratio
    if allow_odd and qty < 100:
        return qty if raw_cap >= qty else 0
    cap_lots = int(math.floor(raw_cap / 100.0)) * 100
    if cap_lots <= 0:
        return 0
    return min(qty, cap_lots)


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
) -> dict[str, Any]:
    """确定性写实撮合（同时支持实时五档 quote5 与历史 bar 两种模式，及 T+0 规则）。"""
    cfg = _cfg(config, state)
    t0 = _resolve_t_plus_zero(state, t_plus_zero=t_plus_zero, config=config)
    side = str(order.get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return _reject("INVALID_SIDE", f"非法买卖方向: {side!r}", order)

    ts_code = normalize_ts_code(str(order.get("ts_code") or ""))
    name = str(order.get("name") or "")
    otype = str(order.get("order_type") or "limit").lower()
    qty = int(order.get("qty") or 0)
    if qty <= 0:
        return _reject("INVALID_QTY", "委托股数必须大于 0", order)

    trade_date = str(order.get("trade_date") or (state.get("trade_date") if state else "") or "")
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
        if limit_up is not None and limit_price > limit_up + eps:
            return _reject("PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 超过涨停价 {limit_up}", order)
        if limit_down is not None and limit_price < limit_down - eps:
            return _reject("PRICE_OUT_OF_LIMIT", f"委托价 {limit_price} 低于跌停价 {limit_down}", order)

    slip_bps = float(order.get("slippage_bps") if order.get("slippage_bps") is not None else cfg.get("slippage_bps", 5.0))
    max_vol_ratio = float(cfg.get("max_vol_ratio", 0.25))

    def _check_cash(est_px: float, fill_q: int) -> dict[str, Any] | None:
        if state is None or side != "BUY":
            return None
        avail_cash = float(state.get("cash") or 0.0) - float(state.get("frozen_cash") or 0.0)
        est_amt = fill_q * est_px
        est_fee = calc_fees("BUY", est_amt, ts_code, cfg)["total"]
        if est_amt + est_fee > avail_cash + 1e-6:
            return _reject(
                "INSUFFICIENT_CASH",
                f"可用资金不足（需 {est_amt + est_fee:.2f} > 可用 {avail_cash:.2f}）",
                order,
            )
        return None

    # ---- 模式 A：实时五档盘口撮合 ----
    if isinstance(quote5, dict):
        last = float(quote5.get("last") or quote5.get("price") or 0.0)
        ask1_p = float(quote5.get("ask1_p") or quote5.get("ask1") or quote5.get("a1_p") or last)
        ask1_v = float(quote5.get("ask1_v") if quote5.get("ask1_v") is not None else (
            quote5.get("ask1_vol") if quote5.get("ask1_vol") is not None else quote5.get("a1_v", 1e9)
        ))
        bid1_p = float(quote5.get("bid1_p") or quote5.get("bid1") or quote5.get("b1_p") or last)
        bid1_v = float(quote5.get("bid1_v") if quote5.get("bid1_v") is not None else (
            quote5.get("bid1_vol") if quote5.get("bid1_vol") is not None else quote5.get("b1_v", 1e9)
        ))

        if side == "BUY" and limit_up is not None and ask1_v <= 0 and max(last, bid1_p) >= limit_up - eps:
            return _reject("LIMIT_UP_SEALED", f"卖一量为 0 且已封涨停 ({limit_up})，禁止买入", order)
        if side == "SELL" and limit_down is not None and bid1_v <= 0 and min(p for p in (last, ask1_p) if p > 0) <= limit_down + eps:
            return _reject("LIMIT_DOWN_SEALED", f"买一量为 0 且已封跌停 ({limit_down})，无法卖出", order)

        if otype in ("market", "auction"):
            base = ask1_p if side == "BUY" else bid1_p
            if base <= 0:
                base = last
            if base <= 0:
                return _reject("NO_QUOTE", "缺少有效盘口价", order)
            adj = base * (1.0 + slip_bps / 10000.0) if side == "BUY" else base * (1.0 - slip_bps / 10000.0)
            if limit_up is not None:
                adj = min(limit_up, adj)
            if limit_down is not None:
                adj = max(limit_down, adj)
            err = _check_cash(round_price(adj, ts_code), qty)
            if err is not None:
                return err
            return _make_fill(side, ts_code, qty, qty, adj, slip_bps, "quote5_market", cfg)

        # 限价单
        if side == "BUY":
            ref = ask1_p if ask1_p > 0 else last
            if ref <= 0 or limit_price < ref - 1e-9:
                return _pending("LIMIT_NOT_CROSSED", f"买限价 {limit_price} < 卖一价 {ref}", order)
            fill_px = min(limit_price, ref)
            err = _check_cash(round_price(fill_px, ts_code), qty)
            if err is not None:
                return err
            return _make_fill(side, ts_code, qty, qty, fill_px, 0.0, "quote5_limit_buy", cfg)
        ref = bid1_p if bid1_p > 0 else last
        if ref <= 0 or limit_price > ref + 1e-9:
            return _pending("LIMIT_NOT_CROSSED", f"卖限价 {limit_price} > 买一价 {ref}", order)
        fill_px = max(limit_price, ref)
        return _make_fill(side, ts_code, qty, qty, fill_px, 0.0, "quote5_limit_sell", cfg)

    # ---- 模式 B：历史 Bar 确定性撮合 ----
    if not isinstance(bar, dict):
        return _reject("NO_MARKET_DATA", "缺少 quote5 或 bar 行情输入", order)

    o = float(bar.get("raw_open") if bar.get("raw_open") is not None else bar.get("open", 0.0))
    h = float(bar.get("raw_high") if bar.get("raw_high") is not None else bar.get("high", 0.0))
    l = float(bar.get("raw_low") if bar.get("raw_low") is not None else bar.get("low", 0.0))
    c = float(bar.get("raw_close") if bar.get("raw_close") is not None else bar.get("close", 0.0))
    if min(o, h, l, c) <= 0:
        return _reject("INVALID_BAR", "无效历史 K 线 OHLC", order)

    bar_shares = _bar_volume_shares(bar)

    # 一字涨停 / 一字跌停严格拒单
    one_word_up = (
        limit_up is not None
        and abs(o - h) <= eps
        and abs(h - l) <= eps
        and abs(l - c) <= eps
        and c >= limit_up - eps
    )
    one_word_dn = (
        limit_down is not None
        and abs(o - h) <= eps
        and abs(h - l) <= eps
        and abs(l - c) <= eps
        and c <= limit_down + eps
    )
    if side == "BUY" and one_word_up:
        return _reject("ONE_WORD_LIMIT_UP", f"一字涨停板 ({limit_up}) 严格拒单", order)
    if side == "SELL" and one_word_dn:
        return _reject("ONE_WORD_LIMIT_DOWN", f"一字跌停板 ({limit_down}) 严格拒单", order)

    # 非一字但整根 Bar 封死涨停/跌停 → 挂单排队
    if side == "BUY" and limit_up is not None and l >= limit_up - eps:
        return _pending("LIMIT_UP_SEALED_QUEUE", f"整根 Bar 封死涨停 ({limit_up})，排队等待开板", order)
    if side == "SELL" and limit_down is not None and h <= limit_down + eps:
        return _pending("LIMIT_DOWN_SEALED_QUEUE", f"整根 Bar 封死跌停 ({limit_down})，排队等待撬板", order)

    if otype == "auction":
        base_px = o
        used_slip = 0.0
        reason = "bar_open_auction"
    elif otype == "market":
        use_open = str(order.get("market_price_mode") or "close").lower() == "open"
        base = o if use_open else c
        base_px = base * (1.0 + slip_bps / 10000.0) if side == "BUY" else base * (1.0 - slip_bps / 10000.0)
        if limit_up is not None:
            base_px = min(limit_up, base_px)
        if limit_down is not None:
            base_px = max(limit_down, base_px)
        used_slip = slip_bps
        reason = "bar_market_open" if use_open else "bar_market_close"
    else:
        # 普通限价单（不给占便宜）
        if side == "BUY":
            if l > limit_price + 1e-9:
                return _pending("LIMIT_NOT_CROSSED", f"Bar 最低价 {l} 未触及买限价 {limit_price}", order)
            base = min(limit_price, o) if o <= limit_price else limit_price
            base_px = min(limit_price, base * (1.0 + slip_bps / 10000.0))
            if limit_up is not None:
                base_px = min(limit_up, base_px)
            used_slip = slip_bps if base_px > base else 0.0
            reason = "bar_limit_buy"
        else:
            if h < limit_price - 1e-9:
                return _pending("LIMIT_NOT_CROSSED", f"Bar 最高价 {h} 未触及卖限价 {limit_price}", order)
            base = max(limit_price, o) if o >= limit_price else limit_price
            base_px = max(limit_price, base * (1.0 - slip_bps / 10000.0))
            if limit_down is not None:
                base_px = max(limit_down, base_px)
            used_slip = slip_bps if base_px < base else 0.0
            reason = "bar_limit_sell"

    fill_qty = _vol_cap_qty(qty, bar_shares, max_vol_ratio, allow_odd=odd_clear)
    if fill_qty <= 0:
        return _pending("VOLUME_CAP_ZERO", "单 Bar 流动性占比上限不足一手，挂单等待", order)

    px = round_price(base_px, ts_code)
    err = _check_cash(px, fill_qty)
    if err is not None:
        return err
    return _make_fill(side, ts_code, qty, fill_qty, px, used_slip, reason, cfg)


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

        triggered.append({
            "cond_id": str(cond.get("cond_id") or cond.get("id") or ""),
            "ts_code": code,
            "type": ctype,
            "side": side,
            "qty": int(cond.get("qty") or 0),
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
