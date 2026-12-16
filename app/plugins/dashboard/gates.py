# -*- coding: utf-8 -*-
"""dashboard 持仓口径、三道门与实盘持仓快照构建器。"""
from __future__ import annotations

import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay
from app.shared.holdings import (
    paper_holdings_view as _paper_holdings_view, quote_of as _quote_of, quotes_for as _quotes_for,
    resolve_holdings as _resolve_holdings, stop_distance_state as _stop_distance_state,
    trade_mode as _trade_mode, worst_severity as _worst,
)
from app.shared.panel_io import name_index as _name_index, name_of as _name_of, read_panel as _panel, read_panel_or_404 as _panel_or_404
from app.shared.values import is_finite as _finite, now_str as _now, parse_ts as _parse_ts

GATES_VERSION = "v1-20260914"
GATE_EMOTION_LIMIT_UP_RED, GATE_EMOTION_LIMIT_DOWN_RED = 30, 25
GATE_EMOTION_LIMIT_UP_GREEN, GATE_EMOTION_LIMIT_DOWN_GREEN = 70, 15
GATE_APPROACH_PCT, GATE_DATA_STALE_SECONDS = 1.0, 900
ALERT_PNL_STOP_YELLOW_PCT, ALERT_PNL_STOP_RED_PCT, ALERT_FUTURE_TOLERANCE_SECONDS = 10.0, 5.0, 60


def _sim_call(ctx: Any, *names: str) -> Any:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    for n in (names if sim is not None else ()):
        fn = getattr(sim, n, None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                pass
    return None


def _sim_context(ctx: Any = None) -> Any:
    cur = _sim_call(ctx, "current", "get_sim_context")
    return cur if cur is not None else _core_get_sim_context()


def _is_sim_replay(ctx: Any = None) -> bool:
    val = _sim_call(ctx, "is_replay")
    return bool(val) if val is not None else bool(_core_is_replay())


def _sim_now(ctx: Any = None) -> datetime:
    if not _is_sim_replay(ctx):
        return datetime.now()
    dt = _sim_call(ctx, "effective_now")
    if isinstance(dt, datetime):
        return dt
    sc = _sim_context(ctx)
    d8 = str(getattr(sc, "as_of_date", "") or "").replace("-", "")[:8]
    hms = str(getattr(sc, "as_of_time", "") or "15:00:00")
    hms = f"{hms}:00" if len(hms) == 5 else hms
    if len(d8) == 8 and d8.isdigit():
        try:
            return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except ValueError:
            pass
    return datetime.now()


def _sim_now_str(ctx: Any = None) -> str:
    return _sim_now(ctx).strftime("%Y-%m-%d %H:%M:%S") if _is_sim_replay(ctx) else _now()


def build_replay_dashboard(ctx: Any) -> Dict[str, Any]:
    regime_doc, cap_doc, now_dt = _panel(ctx, "amv_regime_latest") or {}, _panel(ctx, "position_cap_latest") or {}, _sim_now(ctx)
    env = {k: v for k, v in (
        ("market_regime", regime_doc.get("state") or regime_doc.get("regime") or cap_doc.get("regime") or ""),
        ("position_cap_pct", cap_doc.get("final_pct") if cap_doc.get("final_pct") is not None else cap_doc.get("position_cap_pct")),
        ("env_coefficient", regime_doc.get("env_coefficient") if regime_doc.get("env_coefficient") is not None else cap_doc.get("env_coefficient")),
    ) if v not in (None, "")}
    return {
        "ok": True, "sim_replay": True, "sim_sealed": True,
        "meta": {"producer": "sim:replay", "generated_at": now_dt.strftime("%Y-%m-%d %H:%M:%S"), "source": "sim_replay", "trade_date": now_dt.strftime("%Y-%m-%d")},
        "engine": {"state": "ARMED", "mode": "REPLAY", "kill_switch": {"active": False, "triggered_at": None, "reason": None}, "battle_plan_signed": False},
        "watchdog": {"present": False, "overall": "OK", "alerts_today": 0},
        "environment": env, "position_cap": cap_doc if isinstance(cap_doc, dict) else {},
        "regime": regime_doc if isinstance(regime_doc, dict) else {},
        "risk_locks": {"kill_switch_off": True, "single_order_cap_ok": True},
        "account": {}, "positions": [], "orders_today": [], "alerts": [],
    }


def _holdings_view_rows(pairs: Sequence[Any], quotes: Dict[str, Dict[str, Any]], name_index: Dict[str, str]) -> tuple:
    rows, mv_total = [], 0.0
    for code, p in pairs:
        qty = int(p.get("qty") or 0)
        avail = int(p["available_qty"]) if p.get("available_qty") is not None else qty
        cost = float(p.get("cost_price") or 0)
        q = _quote_of(quotes, code)
        live = _finite(q.get("price")) and float(q.get("price") or 0) > 0
        last = float(q["price"]) if live else cost
        mv = round(qty * last, 2)
        prev = q.get("prev_close")
        has_prev = live and _finite(prev) and float(prev) > 0
        mv_total += mv
        rows.append({
            "ts_code": code, "name": _name_of(p.get("name"), code, name_index), "qty": qty, "available_qty": avail,
            "cost_price": round(cost, 3), "last_price": round(last, 3),
            "price_source": q.get("source") if live else "cost_fallback", "quote_asof": q.get("asof") if live else None,
            "pnl_amount": round((last - cost) * qty, 2), "pnl_pct": round((last / cost - 1) * 100, 4) if cost else 0.0,
            "day_pnl_amount": round((last - float(prev)) * qty, 2) if has_prev else None,
            "day_pnl_pct": round((last / float(prev) - 1) * 100, 4) if has_prev else None,
            "market_value": mv, "weight_pct": None,
            "opened_at": p.get("opened_at") or p.get("created_at") or p.get("open_date"),
        })
    for r in rows:
        r["weight_pct"] = round(r["market_value"] / mv_total * 100, 2) if mv_total > 0 else None
    return rows, {"market_value": round(mv_total, 2)}


def _data_stale(asof: Any, now_dt: Optional[datetime] = None) -> bool:
    ts = _parse_ts(asof)
    if ts is None:
        return True
    age = ((now_dt or datetime.now()) - ts).total_seconds()
    return age > GATE_DATA_STALE_SECONDS or age < -ALERT_FUTURE_TOLERANCE_SECONDS


def _emotion_gate(limit_up: Any, limit_down: Any) -> Dict[str, Any]:
    if not (_finite(limit_up) and _finite(limit_down)):
        return {"state": "UNKNOWN", "reason": "intraday.json market_breadth 无涨停/跌停数（快照未产出），不编造"}
    lu, ld = int(limit_up), int(limit_down)
    if lu < GATE_EMOTION_LIMIT_UP_RED or ld > GATE_EMOTION_LIMIT_DOWN_RED:
        return {"state": "RED", "reason": f"退潮加速：涨停 {lu}<{GATE_EMOTION_LIMIT_UP_RED} 或 跌停 {ld}>{GATE_EMOTION_LIMIT_DOWN_RED}"}
    if lu >= GATE_EMOTION_LIMIT_UP_GREEN and ld <= GATE_EMOTION_LIMIT_DOWN_GREEN:
        return {"state": "GREEN", "reason": f"涨停 {lu}≥{GATE_EMOTION_LIMIT_UP_GREEN} 且跌停 {ld}≤{GATE_EMOTION_LIMIT_DOWN_GREEN}（企稳/强势）"}
    return {"state": "YELLOW", "reason": f"涨停 {lu}、跌停 {ld} 均未达红/绿档（介于退潮加速与企稳之间）"}


def _holding_gate_item(price: Optional[float], exit_watch: Any) -> tuple:
    if not (isinstance(exit_watch, dict) and exit_watch.get("active")):
        return None, []
    raw = exit_watch.get("trigger_levels") or []
    stops = [lv for lv in raw if lv.get("level_type") == "STOP_LOSS" and lv.get("armed") and _finite(lv.get("price"))]
    if not stops:
        return None, []
    levels = [{"level_type": lv.get("level_type"), "price": lv.get("price"), "armed": bool(lv.get("armed")), "note": lv.get("note")} for lv in raw]
    stop = min(float(lv["price"]) for lv in stops)
    if not _finite(price) or float(price) <= 0:
        return "UNKNOWN", levels
    p = float(price)
    return ("RED" if p <= stop else ("YELLOW" if (p - stop) / stop * 100.0 <= GATE_APPROACH_PCT else "GREEN")), levels


def _selection_source(ctx: Any) -> Dict[str, Any]:
    rows, asof = [], ""
    try:
        conn = ctx.db_read("buy_signal.db")
    except Exception:  # noqa: BLE001
        return {"date": "", "asof": "", "codes": []}
    try:
        rows = list(conn.execute("SELECT stock, daily_date, daily_sigs, weekly_date, weekly_sigs FROM stock_signal"))
        for _s, _n, db_file in conn.execute("PRAGMA database_list"):
            if db_file:
                asof = datetime.fromtimestamp(os.path.getmtime(db_file)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass

    best = max((d for _s, dd, _ds, wd, _ws in rows for d in (str(dd or ""), str(wd or ""))), default="")
    hits: Dict[str, Dict[str, Any]] = {}
    for stock, dd, ds, wd, ws in rows:
        daily = [x.strip() for x in str(ds or "").split(",") if x.strip()]
        weekly = [x.strip() for x in str(ws or "").split(",") if x.strip()]
        if (not daily and not weekly) or (str(dd or "") != best and str(wd or "") != best):
            continue
        rec = hits.setdefault(str(stock), {"ts_code": str(stock), "name": str(stock), "badges": []})
        for tag in (daily if str(dd or "") == best else []) + (weekly if str(wd or "") == best else []):
            if tag not in rec["badges"]:
                rec["badges"].append(tag)
    if hits:
        idx = _name_index(ctx)
        for code, rec in hits.items():
            rec["name"] = _name_of(None, code, idx)
    return {"date": best, "asof": asof, "codes": list(hits.values())}


def build_gates(ctx: Any, quotes_fn=None) -> Dict[str, Any]:
    replay = _is_sim_replay(ctx)
    now_dt = _sim_now(ctx) if replay else None
    quotes_fn = quotes_fn or (lambda codes: _quotes_for(ctx, codes))
    positions, intraday = _panel(ctx, "positions"), _panel(ctx, "intraday") or {}
    view = _paper_holdings_view(ctx, positions) if replay else _resolve_holdings(ctx, positions)

    breadth = intraday.get("market_breadth") or {}
    g1_asof = breadth.get("asof")
    g1 = {**_emotion_gate(breadth.get("limit_up"), breadth.get("limit_down")), "data_asof": g1_asof, "data_stale": _data_stale(g1_asof, now_dt=now_dt)}

    holdings = view.get("items") or []
    need = [h.get("ts_code") for h in holdings if isinstance(h.get("exit_watch"), dict) and h["exit_watch"].get("active") and h.get("ts_code")]
    quotes = quotes_fn(need) if need else {}
    items, tri = [], []
    for h in holdings:
        q = _quote_of(quotes, h.get("ts_code"))
        price = float(q["price"]) if _finite(q.get("price")) else None
        state, levels = _holding_gate_item(price, h.get("exit_watch") or {})
        if state is None:
            continue
        tri.append(state)
        stop = min((float(lv["price"]) for lv in levels if lv["level_type"] == "STOP_LOSS" and lv["armed"]), default=None)
        items.append({
            "ts_code": h.get("ts_code"), "name": h.get("name"), "price": price,
            "price_source": q.get("source") if price is not None else None, "stop_price": stop,
            "distance_pct": round((price - stop) / stop * 100.0, 3) if price is not None and stop else None,
            "state": state, "trigger_levels": levels,
        })

    g2_asof, g2_basis = view.get("source_updated_at"), "updated_at"
    g2_stale = _data_stale(g2_asof, now_dt=now_dt)
    if view.get("trade_mode") == "paper" and view.get("source_trade_date"):
        g2_stale, g2_basis = str(view["source_trade_date"]).replace("-", "") != (now_dt or datetime.now()).strftime("%Y%m%d"), "trade_date"
    g2 = {
        "state": _worst(tri), "items": items, "data_asof": g2_asof, "data_stale": g2_stale, "data_basis": g2_basis,
        "trade_mode": view.get("trade_mode"), "holdings_source": view.get("source"),
        "holdings_stale": view.get("stale"), "labels_available": view.get("labels_available"),
    }

    sel = _selection_source(ctx)
    sel_date, sel_codes, g3_asof = str(sel.get("date") or ""), sel.get("codes") or [], sel.get("asof")
    today8 = (now_dt or datetime.now()).strftime("%Y%m%d")
    if not sel_date or sel_date != today8:
        reason = f"selection 当日产物未产出（库内最新 {sel_date}）" if sel_date else "selection 当日产物未产出（无信号库可读）"
        g3 = {"state": "UNKNOWN", "reason": reason, "pool_size": 0, "signals": [], "data_asof": g3_asof, "data_stale": True}
    else:
        g3 = {
            "state": "YELLOW" if sel_codes else "GREEN",
            "reason": f"当日选股命中 {len(sel_codes)} 只" if sel_codes else "当日选股无命中",
            "pool_size": len(sel_codes), "signals": sel_codes, "data_asof": g3_asof, "data_stale": _data_stale(g3_asof, now_dt=now_dt),
        }

    out: Dict[str, Any] = {
        "version": GATES_VERSION, "updated_at": _sim_now_str(ctx) if replay else _now(),
        "gate1": {**g1, "name": "情绪门"}, "gate2": {**g2, "name": "持仓门"}, "gate3": {**g3, "name": "选股门"},
    }
    if replay:
        out["sim_replay"] = True
        cap_doc = _panel(ctx, "position_cap_latest") or {}
        if isinstance(cap_doc, dict) and cap_doc.get("final_pct") is not None:
            out["position_cap_pct"] = cap_doc.get("final_pct")
    return out


def build_real_positions(ctx: Any, quotes_fn=None) -> Dict[str, Any]:
    if _is_sim_replay(ctx):
        data = _panel(ctx, "real_positions")
        if data is None:
            return {"positions": [], "positions_list": [], "market_value_total": 0.0, "sim_replay": True, "sim_sealed": True}
    else:
        data = _panel_or_404(ctx, "real_positions")
    quotes_fn = quotes_fn or (lambda codes: _quotes_for(ctx, codes))
    out, raw = dict(data), [p for p in (data.get("positions") or []) if isinstance(p, dict)]
    if raw:
        pairs = [(p.get("code"), {"name": p.get("name"), "qty": p.get("qty"), "available_qty": p.get("available_qty"),
                                  "cost_price": p.get("cost_price"), "opened_at": p.get("opened_at") or p.get("open_date")}) for p in raw]
        rows, agg = _holdings_view_rows(pairs, quotes_fn([p.get("code") for p in raw]), _name_index(ctx))
        out["positions_list"], out["market_value_total"] = rows, agg["market_value"]
    else:
        out["positions_list"] = []
    return out
