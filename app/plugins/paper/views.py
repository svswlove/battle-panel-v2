# -*- coding: utf-8 -*-
"""paper 插件纯装配层：账户 / 账本 / 买卖点三个视图（零 IO / 零 core 依赖）。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite as finite, now_str as _now_str

_tv = load_sibling_module(__file__, __package__ or "", "paper", "trades_view")
TRADES_DAYS_MIN, TRADES_DAYS_MAX, TRADES_VERSION = _tv.TRADES_DAYS_MIN, _tv.TRADES_DAYS_MAX, _tv.TRADES_VERSION
trade_hhmm, trade_date8, paper_date8, valid_cost, build_trades_payload = (
    _tv.trade_hhmm, _tv.trade_date8, _tv.paper_date8, _tv.valid_cost, _tv.build_trades_payload,
)

HIST_MAX, ACTIVE_MAX, SINGLE_ORDER_CAP_RATIO, EXPIRING_DAYS = 50, 20, 0.10, 3
STATUS_CN: Dict[str, str] = {
    "REPORTED": "挂单", "PARTIAL": "部成", "FILLED": "已成", "CANCELLED": "已撤",
    "REJECTED": "已拒", "TRIGGERED": "已触发", "EXPIRED": "已过期", "FAILED": "触发失败",
}


def num(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if finite(f) else default


def name_or_code(raw_name: Any, code: Any) -> str:
    s = str(raw_name or "").strip()
    return str(code or "") if (not s or "?" in s or "\ufffd" in s) else s


def resolve_name(raw_name: Any, code: Any, names: Optional[Dict[str, str]]) -> str:
    if explicit := name_or_code(raw_name, ""):
        return explicit
    table, cs = names or {}, str(code or "")
    hit = table.get(cs) or table.get(cs.split(".")[0])
    return str(hit) if hit else cs


def resolve_name_table_first(raw_name: Any, code: Any, names: Optional[Dict[str, str]]) -> str:
    table, cs = names or {}, str(code or "")
    hit = table.get(cs) or table.get(cs.split(".")[0])
    return str(hit) if hit else name_or_code(raw_name, code)


def quote_records(raw_quotes: Optional[Dict[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for code, q in (raw_quotes or {}).items():
        if not isinstance(q, dict):
            continue
        price = num(q.get("last"), None)  # type: ignore[arg-type]
        if price is None or float(price) <= 0:
            continue
        prev = num(q.get("pre_close"), None)  # type: ignore[arg-type]
        out[str(code)] = {
            "price": float(price), "prev_close": float(prev) if (prev is not None and float(prev) > 0) else None,
            "source": str(q.get("src") or "quote"), "asof": q.get("quote_time"),
        }
    return out


def _aggregate_today_trades(
    trades_all: Optional[Sequence[Dict[str, Any]]], today8: str,
) -> Tuple[Dict[str, int], Dict[str, float], Dict[str, int], Dict[str, float]]:
    bq: Dict[str, int] = {}
    bc: Dict[str, float] = {}
    sq: Dict[str, int] = {}
    sn: Dict[str, float] = {}
    for t in trades_all or []:
        if not isinstance(t, dict) or str(t.get("status") or "") not in ("FILLED", "PARTIAL"):
            continue
        if str(t.get("created_at") or "")[:10].replace("-", "") != today8 or not (code := str(t.get("ts_code") or "")):
            continue
        fq = int(t.get("filled_qty") or 0)
        if fq <= 0:
            continue
        fp, fee = num(t.get("filled_price")) or 0.0, num(t.get("fee")) or 0.0
        if str(t.get("side") or "").upper() == "BUY":
            bq[code] = bq.get(code, 0) + fq
            if fp > 0:
                bc[code] = bc.get(code, 0.0) + fq * fp + fee
        else:
            sq[code] = sq.get(code, 0) + fq
            if fp > 0:
                sn[code] = sn.get(code, 0.0) + fq * fp - fee
    return bq, bc, sq, sn


def _calc_position_day_pnl(
    qty: int, cost: float, price: float, has_live: bool, prev_close: Any,
    b_qty: int, b_cost: float, s_qty: int, s_net: float, *, pos_today_bought: int = 0, pct_digits: int = 2,
) -> Tuple[Optional[float], Optional[float]]:
    if not has_live or qty <= 0:
        return None, None
    if b_qty == 0 and b_cost == 0.0 and pos_today_bought >= qty and s_qty == 0:
        b_qty, b_cost = qty, cost * qty
    prev_qty = max(0, qty - b_qty + s_qty)
    if prev_qty == 0 and s_qty == 0:
        return round((price - cost) * qty, 2), (round((price / cost - 1) * 100, pct_digits) if cost > 0 else 0.0)
    if prev_qty == 0 and s_qty > 0:
        base = b_cost if b_cost > 0 else (cost * (qty + s_qty))
        day_amt = round(qty * price + s_net - base, 2)
        return day_amt, (round(day_amt / base * 100, pct_digits) if base > 0 else None)
    if not (finite(prev_close) and float(prev_close) > 0):
        return None, None
    prev_f = float(prev_close)
    if b_qty == 0 and s_qty == 0:
        return round((price - prev_f) * qty, 2), round((price / prev_f - 1) * 100, pct_digits)
    base = prev_qty * prev_f + (b_cost if b_cost > 0 else b_qty * cost)
    day_amt = round((qty * price + s_net) - base, 2)
    return day_amt, (round(day_amt / base * 100, pct_digits) if base > 0 else None)


def _trade_fill_hms(trade: Dict[str, Any]) -> str:
    mb = str(trade.get("matched_bar") or "").strip()
    if len(mb) >= 19 and mb[13:14] == ":" and mb[16:17] == ":":
        return mb[11:19]
    if len(mb) == 8 and mb[2:3] == ":" and mb[5:6] == ":":
        return mb
    return str(trade.get("created_at") or "")[11:]


def build_holdings_view(
    positions: Iterable[Tuple[str, Dict[str, Any]]], quotes: Optional[Dict[str, Dict[str, Any]]],
    names: Optional[Dict[str, str]], *, trades_all: Optional[Sequence[Dict[str, Any]]] = None, today8: Optional[str] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    rows, mv_total, qmap = [], 0.0, quotes or {}
    d8 = today8 or _now_str()[:10].replace("-", "")
    bq, bc, sq, sn = _aggregate_today_trades(trades_all, d8)
    for code, p in positions:
        p = p if isinstance(p, dict) else {}
        qty = int(p.get("qty") or 0)
        avail = int(p["available_qty"]) if p.get("available_qty") is not None else qty
        cost = num(p.get("cost_price"))
        q = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
        has_live = finite(q.get("price")) and float(q.get("price")) > 0
        last = float(q["price"]) if has_live else cost
        mv, pnl_amt = round(qty * last, 2), round((last - cost) * qty, 2)
        day_amt, day_pct = _calc_position_day_pnl(
            qty, cost, last, has_live, q.get("prev_close"), bq.get(code, 0), bc.get(code, 0.0),
            sq.get(code, 0), sn.get(code, 0.0), pos_today_bought=int(p.get("today_bought") or 0), pct_digits=4,
        )
        mv_total += mv
        rows.append({
            "ts_code": code, "name": resolve_name(p.get("name"), code, names), "qty": qty, "available_qty": avail,
            "cost_price": round(cost, 3), "last_price": round(last, 3),
            "price_source": q.get("source") if has_live else "cost_fallback",
            "quote_asof": q.get("asof") if has_live else None, "pnl_amount": pnl_amt,
            "pnl_pct": round((last / cost - 1) * 100, 4) if cost else 0.0,
            "day_pnl_amount": day_amt, "day_pnl_pct": day_pct, "market_value": mv, "weight_pct": None,
            "opened_at": p.get("opened_at") or p.get("created_at") or p.get("open_date"),
        })
    for r in rows:
        r["weight_pct"] = round(r["market_value"] / mv_total * 100, 2) if mv_total > 0 else None
    return rows, {"market_value": round(mv_total, 2)}


def build_paper_account(
    acct: Dict[str, Any], positions: Iterable[Tuple[str, Dict[str, Any]]],
    quotes: Optional[Dict[str, Dict[str, Any]]], names: Optional[Dict[str, str]],
    now: Optional[str] = None, *, trades_all: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    today8 = (now or _now_str())[:10].replace("-", "")
    rows, agg = build_holdings_view(positions, quotes, names, trades_all=trades_all, today8=today8)
    cash = num(acct.get("cash"))
    total = round(cash + agg["market_value"], 2)
    return {
        **acct,
        "account": {
            "total_asset": total, "available_cash": round(cash, 2), "market_value": round(agg["market_value"], 2),
            "frozen_cash": 0.0, "unrealized_pnl": round(sum(r["pnl_amount"] for r in rows), 2),
            "single_order_cap": round(total * SINGLE_ORDER_CAP_RATIO, 2),
            "cash_reserve_pct": round(cash / total * 100, 1) if total else 0.0,
            "updated_at": acct.get("updated_at") or now or _now_str(),
        },
        "positions_list": rows,
    }


def conds_expiring(conditions: Sequence[Dict[str, Any]], names: Optional[Dict[str, str]],
                   threshold: int = EXPIRING_DAYS) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for c in conditions or []:
        if not isinstance(c, dict) or str(c.get("status") or "") != "ACTIVE" or c.get("days_left") is None:
            continue
        try:
            days = int(c["days_left"])
        except (TypeError, ValueError):
            continue
        if days <= threshold:
            out.append({
                "cond_id": c.get("cond_id"), "code": c.get("code"),
                "name": resolve_name_table_first(c.get("name"), c.get("code"), names),
                "type": c.get("type"), "label": c.get("label"), "days_left": days,
                "long_term": bool(c.get("long_term")), "trigger": (c.get("trigger") or {}).get("price"),
            })
    out.sort(key=lambda x: x["days_left"])
    return out


def book_extras(orders: Sequence[Dict[str, Any]], conditions: Sequence[Dict[str, Any]],
                names: Optional[Dict[str, str]], today8: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"active": [], "history": [], "hist_max": HIST_MAX, "hist_total": 0}
    try:
        for o in orders or []:
            if not isinstance(o, dict):
                continue
            code, raw = o.get("ts_code") or o.get("code") or "", str(o.get("status") or "")
            t = str(o.get("created_at") or o.get("time") or "")
            rec = {
                "kind": "order", "id": o.get("paper_order_id") or o.get("order_id") or "",
                "time": t[11:19] if len(t) >= 19 else t, "code": code,
                "name": resolve_name_table_first(o.get("name"), code, names), "side": str(o.get("side") or "").upper(),
                "price": num(o.get("limit_price") or o.get("filled_price"), None),  # type: ignore[arg-type]
                "qty": int(o.get("qty") or 0), "filled": int(o.get("filled_qty") or 0),
                "status": STATUS_CN.get(raw, raw), "raw_status": raw,
            }
            (out["active"] if raw in ("REPORTED", "PARTIAL") else out["history"]).append(rec)
        for c in conditions or []:
            if not isinstance(c, dict):
                continue
            raw, tri = str(c.get("status") or ""), c.get("trigger") or {}
            t = str(c.get("created_at") or c.get("closed_at") or "")
            rec = {
                "kind": "cond", "id": c.get("cond_id"), "time": t[11:19] if len(t) >= 19 else t,
                "code": c.get("code"), "name": resolve_name_table_first(c.get("name"), c.get("code"), names),
                "label": c.get("label") or c.get("type"),
                "price": num(tri.get("price") or tri.get("pct") or tri.get("at"), None),  # type: ignore[arg-type]
                "qty": int(c.get("qty") or 0),
                "status": ("监控中" + ("·T+1" if c.get("t1_locked") else "")) if raw == "ACTIVE" else STATUS_CN.get(raw, raw),
                "raw_status": raw, "days_left": c.get("days_left"), "expiring": bool(c.get("expiring")),
            }
            if raw == "ACTIVE":
                out["active"].append(rec)
            elif str(c.get("closed_at") or c.get("created_at") or "")[:10].replace("-", "") == today8:
                out["history"].append(rec)
        out["history"].sort(key=lambda x: x["time"], reverse=True)
        out["hist_total"] = len(out["history"])
        out["history"], out["active"] = out["history"][:HIST_MAX], out["active"][:ACTIVE_MAX]
    except Exception:  # noqa: BLE001
        pass
    return out


def build_ledger(
    acct: Dict[str, Any], trades_all: Sequence[Dict[str, Any]], conditions: Sequence[Dict[str, Any]],
    orders: Sequence[Dict[str, Any]], quotes: Optional[Dict[str, Dict[str, Any]]], names: Optional[Dict[str, str]],
    frozen_cash: float = 0.0, frozen_by_code: Optional[Dict[str, int]] = None, now: Optional[str] = None,
) -> Dict[str, Any]:
    today8, qmap, frozen_map = (now or _now_str())[:10].replace("-", ""), quotes or {}, frozen_by_code or {}
    _nm = lambda c, fb="": (names or {}).get(str(c or "")) or (names or {}).get(str(c or "").split(".")[0]) or str(fb or "") or str(c or "")
    bought, bought_cost, sold, sold_net = _aggregate_today_trades(trades_all, today8)

    cash, rows, mv_total, pnl_total, day_total, held_codes = num(acct.get("cash")), [], 0.0, 0.0, 0.0, set()
    for code, p in (acct.get("positions") or {}).items():
        p = p if isinstance(p, dict) else {}
        qty = int(p.get("qty") or 0)
        if qty <= 0:
            continue
        held_codes.add(code)
        cost = num(p.get("cost_price"))
        q = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
        has_live = finite(q.get("price")) and float(q.get("price")) > 0
        price = float(q["price"]) if has_live else cost
        avail = max(0, qty - int(bought.get(code, 0)))
        if p.get("today_bought") is not None:
            avail = min(avail, max(0, qty - int(p.get("today_bought") or 0)))
        avail = max(0, avail - int(frozen_map.get(code, 0)))
        mv, pnl = round(qty * price, 2), round((price - cost) * qty, 2)
        day, day_pct = _calc_position_day_pnl(
            qty, cost, price, has_live, q.get("prev_close"), int(bought.get(code, 0)), bought_cost.get(code, 0.0),
            int(sold.get(code, 0)), sold_net.get(code, 0.0), pos_today_bought=int(p.get("today_bought") or 0), pct_digits=2,
        )
        mv_total += mv
        pnl_total += pnl
        day_total += day or 0.0
        rows.append({
            "code": code, "name": _nm(code, p.get("name") or ""), "qty": qty, "available_qty": max(0, avail),
            "frozen_qty": int(frozen_map.get(code, 0)), "cost_price": round(cost, 4), "price": round(price, 3),
            "price_source": q.get("source") or ("cost_fallback" if not q else "quote"), "pnl": pnl,
            "pnl_pct": round((price / cost - 1) * 100, 2) if cost else 0.0, "day_pnl": day, "day_pnl_pct": day_pct,
            "market_value": mv, "weight_pct": None, "bought_today": int(bought.get(code, 0)),
            "sold_today": int(sold.get(code, 0)), "mode": "paper",
        })
    for code, s_q in sold.items():
        if code in held_codes or s_q <= 0:
            continue
        b_q, b_c, s_n = int(bought.get(code, 0)), bought_cost.get(code, 0.0), sold_net.get(code, 0.0)
        prev_closed = max(0, s_q - b_q)
        if prev_closed == 0:
            if b_c > 0:
                day_total += round(s_n - b_c, 2)
        else:
            qc = qmap.get(code) or qmap.get(str(code).split(".")[0]) or {}
            if (prev_c := num(qc.get("prev_close")) or 0.0) > 0:
                day_total += round(s_n - (prev_closed * prev_c + b_c), 2)
    for r in rows:
        r["weight_pct"] = round(r["market_value"] / mv_total * 100, 2) if mv_total > 0 else None

    trades = sorted(
        [{"time": _trade_fill_hms(t), "code": t.get("ts_code"), "name": _nm(t.get("ts_code"), t.get("name") or ""),
          "side": t.get("side"), "price": (px := num(t.get("filled_price"))), "qty": (q_i := int(t.get("filled_qty") or 0)),
          "amount": round(px * q_i, 2), "fee": num(t.get("fee")), "mode": "paper"}
         for t in (trades_all or [])
         if isinstance(t, dict) and str(t.get("status")) in ("FILLED", "PARTIAL")
         and str(t.get("created_at") or "")[:10].replace("-", "") == today8],
        key=lambda x: x["time"], reverse=True,
    )
    total = round(cash + mv_total, 2)
    return {
        "ok": True, "mode": "paper", "asof": now or _now_str(),
        "account": {
            "total_asset": total, "cash": round(cash, 2),
            "available_cash": round(max(0.0, cash - num(frozen_cash)), 2),
            "frozen_cash": round(num(frozen_cash), 2), "market_value": round(mv_total, 2),
            "position_pnl": round(pnl_total, 2),
            "position_pnl_pct": round(pnl_total / (total - pnl_total) * 100, 2) if total - pnl_total else 0.0,
            "day_pnl": round(day_total, 2),
            "day_pnl_pct": round(day_total / (total - day_total) * 100, 2) if total - day_total else 0.0,
            "cash_ratio": round(cash / total * 100, 2) if total else 0.0,
        },
        "positions": rows, "trades": trades,
        "conds_expiring": conds_expiring(conditions, names),
        "book": book_extras(orders, conditions, names, today8),
    }
