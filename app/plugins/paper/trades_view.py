# -*- coding: utf-8 -*-
"""paper 买卖点（/api/trades）时间与载荷纯函数视图。"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence

from app.shared.values import is_finite as finite

TRADES_DAYS_MIN, TRADES_DAYS_MAX = 1, 365
TRADES_VERSION = "v1-20260917"


def _num(value: Any, default: Optional[float] = 0.0) -> Optional[float]:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return f if finite(f) else default


def trade_hhmm(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        return "%02d:%02d" % (h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None
    d = re.sub(r"\D", "", s)
    if len(d) == 4:
        h, mi = int(d[:2]), int(d[2:])
        return "%02d:%02d" % (h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None
    return None


def trade_date8(raw: Any, fallback: Optional[str] = None) -> Optional[str]:
    s = str(raw or "")
    m = re.search(r"(\d{4})-?(\d{2})-?(\d{2})", s)
    if m:
        return "%s%s%s" % (m.group(1), m.group(2), m.group(3))
    d = re.sub(r"\D", "", s)
    if len(d) >= 8:
        return d[:8]
    return fallback


def paper_date8(trade: Dict[str, Any], today8: str) -> str:
    for key in ("matched_bar", "closed_at", "created_at"):
        d = trade_date8(trade.get(key))
        if d:
            return d
    return today8


def valid_cost(value: Any) -> Optional[float]:
    if value is None:
        return None
    f = _num(value, None)
    if f is None or float(f) <= 0:
        return None
    return value


def _same_code(raw: Any, target: str) -> bool:
    r = str(raw or "").strip().upper()
    t = str(target or "").strip().upper()
    if not r or not t:
        return False
    return r == t or r.split(".", 1)[0] == t.split(".", 1)[0]


def build_trades_payload(
    code: str,
    days: int,
    paper_trades: Sequence[Dict[str, Any]],
    today8: str,
    cost_paper: Optional[float] = None,
    cost_live: Optional[float] = None,
    real_trades: Sequence[Dict[str, Any]] = (),
) -> Dict[str, Any]:
    days = max(TRADES_DAYS_MIN, min(TRADES_DAYS_MAX, int(days)))
    points: List[Dict[str, Any]] = []
    for tr in paper_trades or []:
        if not isinstance(tr, dict):
            continue
        if str(tr.get("ts_code") or "").upper() != str(code or "").upper():
            continue
        if str(tr.get("status") or "").upper() != "FILLED":
            continue
        side = str(tr.get("side") or "").upper()
        if side not in ("BUY", "SELL"):
            continue
        points.append({
            "mode": "paper", "side": side,
            "date": paper_date8(tr, today8),
            "t": (trade_hhmm(tr.get("matched_bar"))
                  or trade_hhmm(tr.get("closed_at"))
                  or trade_hhmm(tr.get("created_at"))),
            "price": round(_num(tr.get("filled_price"), 0.0) or 0.0, 3),
            "qty": int(tr.get("filled_qty") or tr.get("qty") or 0),
            "amount": (round(_num(tr.get("filled_amount"), 0.0) or 0.0, 2)
                       if tr.get("filled_amount") is not None else None),
            "name": str(tr.get("name") or ""),
            "id": tr.get("paper_order_id"),
        })
    for tr in real_trades or []:
        if not isinstance(tr, dict):
            continue
        raw_code = tr.get("ts_code") or tr.get("code") or tr.get("code6")
        if raw_code and not _same_code(raw_code, code):
            continue
        side = str(tr.get("side") or "").strip().upper()
        if side not in ("BUY", "SELL"):
            continue
        d8 = trade_date8(tr.get("date") or tr.get("trade_date"))
        if not d8:
            continue
        price = round(_num(tr.get("price"), 0.0) or 0.0, 3)
        qty = int(_num(tr.get("qty"), 0.0) or 0)
        raw_amt = tr.get("amount")
        amount = (round(_num(raw_amt, 0.0) or 0.0, 2)
                  if raw_amt is not None
                  else (round(price * qty, 2) if price > 0 and qty > 0 else None))
        points.append({
            "mode": "real", "side": side,
            "date": d8,
            "t": trade_hhmm(tr.get("time") or tr.get("t")),
            "price": price,
            "qty": qty,
            "amount": amount,
            "name": str(tr.get("name") or ""),
            "id": tr.get("trade_id") or tr.get("id"),
        })
    lo = (datetime.strptime(today8, "%Y%m%d") - timedelta(days=days)).strftime("%Y%m%d")
    points = [p for p in points if lo <= (p.get("date") or "") <= today8]
    points.sort(key=lambda p: ((p.get("date") or ""), (p.get("t") or "")))
    return {
        "version": "trades-%s" % TRADES_VERSION,
        "code": code, "days": days,
        "points": points, "count": len(points),
        "cost": {
            "paper": (None if cost_paper is None else round(_num(cost_paper), 3)),
            "live": (None if cost_live is None else round(_num(cost_live), 3)),
        },
    }
