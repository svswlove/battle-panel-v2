# -*- coding: utf-8 -*-
"""paper 买卖点（/api/trades）时间与载荷纯函数视图。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence

from app.shared.values import is_finite as finite

TRADES_DAYS_MIN, TRADES_DAYS_MAX, TRADES_VERSION = 1, 365, "v1-20260917"


def num(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        return f if finite(f := float(value)) else default
    except (TypeError, ValueError):
        return default


_num = num


def trade_hhmm(raw: Any) -> Optional[str]:
    if raw is None or not (s := str(raw).strip()):
        return None
    if m := re.search(r"(\d{1,2}):(\d{2})", s):
        h, mi = int(m.group(1)), int(m.group(2))
    elif len(d := re.sub(r"\D", "", s)) == 4:
        h, mi = int(d[:2]), int(d[2:])
    else:
        return None
    return "%02d:%02d" % (h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None


def trade_date8(raw: Any, fallback: Optional[str] = None) -> Optional[str]:
    s = str(raw or "")
    if m := re.search(r"(\d{4})-?(\d{2})-?(\d{2})", s):
        return f"{m.group(1)}{m.group(2)}{m.group(3)}"
    d = re.sub(r"\D", "", s)
    return d[:8] if len(d) >= 8 else fallback


def paper_date8(trade: Dict[str, Any], today8: str) -> str:
    return next((d for k in ("matched_bar", "closed_at", "created_at") if (d := trade_date8(trade.get(k)))), today8)


def valid_cost(value: Any) -> Optional[float]:
    return value if (value is not None and (f := num(value, None)) is not None and float(f) > 0) else None


def _same_code(raw: Any, target: str) -> bool:
    r, t = str(raw or "").strip().upper(), str(target or "").strip().upper()
    return bool(r and t) and (r == t or r.split(".", 1)[0] == t.split(".", 1)[0])


def build_trades_payload(
    code: str, days: int, paper_trades: Sequence[Dict[str, Any]], today8: str,
    cost_paper: Optional[float] = None, cost_live: Optional[float] = None,
    real_trades: Sequence[Dict[str, Any]] = (),
) -> Dict[str, Any]:
    days, code_u, points = max(TRADES_DAYS_MIN, min(TRADES_DAYS_MAX, int(days))), str(code or "").upper(), []
    for tr in paper_trades or []:
        if (not isinstance(tr, dict) or str(tr.get("ts_code") or "").upper() != code_u
                or str(tr.get("status") or "").upper() != "FILLED" or (side := str(tr.get("side") or "").upper()) not in ("BUY", "SELL")):
            continue
        t_hm = trade_hhmm(tr.get("matched_bar")) or trade_hhmm(tr.get("closed_at")) or trade_hhmm(tr.get("created_at"))
        amt = round(num(tr.get("filled_amount"), 0.0) or 0.0, 2) if tr.get("filled_amount") is not None else None
        points.append({"mode": "paper", "side": side, "date": paper_date8(tr, today8), "t": t_hm,
                       "price": round(num(tr.get("filled_price"), 0.0) or 0.0, 3), "qty": int(tr.get("filled_qty") or tr.get("qty") or 0),
                       "amount": amt, "name": str(tr.get("name") or ""), "id": tr.get("paper_order_id")})
    for tr in real_trades or []:
        if not isinstance(tr, dict):
            continue
        raw_code = tr.get("ts_code") or tr.get("code") or tr.get("code6")
        if ((raw_code and not _same_code(raw_code, code)) or (side := str(tr.get("side") or "").strip().upper()) not in ("BUY", "SELL")
                or not (d8 := trade_date8(tr.get("date") or tr.get("trade_date")))):
            continue
        price, qty, raw_amt = round(num(tr.get("price"), 0.0) or 0.0, 3), int(num(tr.get("qty"), 0.0) or 0), tr.get("amount")
        amt = round(num(raw_amt, 0.0) or 0.0, 2) if raw_amt is not None else (round(price * qty, 2) if price > 0 and qty > 0 else None)
        points.append({"mode": "real", "side": side, "date": d8, "t": trade_hhmm(tr.get("time") or tr.get("t")),
                       "price": price, "qty": qty, "amount": amt, "name": str(tr.get("name") or ""), "id": tr.get("trade_id") or tr.get("id")})
    lo = (datetime.strptime(today8, "%Y%m%d") - timedelta(days=days)).strftime("%Y%m%d")
    points = sorted((p for p in points if lo <= (p.get("date") or "") <= today8), key=lambda p: ((p.get("date") or ""), (p.get("t") or "")))
    return {"version": f"trades-{TRADES_VERSION}", "code": code, "days": days, "points": points, "count": len(points),
            "cost": {"paper": None if cost_paper is None else round(num(cost_paper), 3),
                     "live": None if cost_live is None else round(num(cost_live), 3)}}
