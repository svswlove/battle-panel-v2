# -*- coding: utf-8 -*-
"""alert / dashboard 共用的实时行情取价与持仓口径纯解析。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from app.shared.live_overlay import lookup_quote
from app.shared.panel_io import name_index, name_of, read_panel, read_state
from app.shared.values import is_finite, now_str, parse_ts

STATE_ENGINE = "engine_state"
STATE_ORDER = {"RED": 3, "YELLOW": 2, "GREEN": 1, "UNKNOWN": 0}
LABEL_STALE_TRADING_DAYS = 1
ALERT_PNL_STOP_YELLOW_PCT = 10.0
ALERT_PNL_STOP_RED_PCT = 5.0


def worst_severity(states: Sequence[str]) -> str:
    return max(states, key=lambda s: STATE_ORDER.get(s, 0)) if states else "UNKNOWN"


def prev_close(quote: Dict[str, Any]) -> Optional[float]:
    price, chg = quote.get("price"), quote.get("change_pct")
    if not is_finite(price) or not is_finite(chg) or (1 + float(chg) / 100.0) == 0:
        return None
    return round(float(price) / (1 + float(chg) / 100.0), 4)


def _watchlist_quotes_fresh(ctx: Any, asof: Any) -> bool:
    tc = getattr(ctx, "trade_clock", None)
    phase_fn, exp_fn, norm_fn = (getattr(tc, n, None) if tc is not None else None
                                 for n in ("market_phase", "expected_data_date8", "normalize_date8"))
    if not (callable(phase_fn) and callable(exp_fn) and callable(norm_fn)):
        return True
    try:
        asof8 = norm_fn(asof)
        if not asof8:
            return False
        if str(phase_fn()) in ("intraday", "post_close"):
            return asof8 >= datetime.now().strftime("%Y%m%d")
        expected8 = str(exp_fn() or "")
        return bool(expected8) and asof8 >= expected8
    except Exception:  # noqa: BLE001
        return True


def _record_quote_item(out: Dict[str, Dict[str, Any]], code_str: str, item: Dict[str, Any]) -> None:
    out[code_str] = item
    c6 = code_str.split(".")[0]
    if len(c6) == 8 and c6[:2].lower() in ("sh", "sz", "bj"):
        c6 = c6[2:]
    if c6:
        out[c6] = item


def _snapshot_item(rec: Any, *, open_positive: bool = True) -> Optional[Dict[str, Any]]:
    try:
        price = float(getattr(rec, "last_price", 0) or 0)
        pre = float(getattr(rec, "pre_close_price", 0) or getattr(rec, "last_close_price", 0) or 0)
        open_px = float(getattr(rec, "open_price", 0) or 0)
    except (TypeError, ValueError):
        return None
    if not is_finite(price) or price <= 0:
        return None
    pre_ok = is_finite(pre) and pre > 0
    open_val = (open_px if (is_finite(open_px) and open_px > 0) else None) if open_positive else (open_px if is_finite(open_px) else None)
    return {
        "price": round(price, 3),
        "change_pct": round((price - pre) / pre * 100, 4) if pre_ok else None,
        "open": open_val,
        "prev_close": round(pre, 3) if pre_ok else None,
        "asof": now_str(),
        "source": "eltdx:snapshot",
    }


def _misses(raw_codes: List[str], out: Dict[str, Any]) -> List[str]:
    return [c for c in raw_codes if c not in out and c.split(".")[0] not in out]


def quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    """批量实时价（只读）：优先 LiveQuoteHub，再回退当日 watchlist_quotes，兼容旧 mock。"""
    out: Dict[str, Dict[str, Any]] = {}
    raw_codes = [str(c).strip() for c in (codes or []) if c and str(c).strip()]
    if not raw_codes:
        return out
    try:
        qf = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        qf = None
    has_live_hub = qf is not None and callable(getattr(qf, "live_quotes_map", None))

    if has_live_hub:
        live_map: Dict[str, Dict[str, Any]] = {}
        try:
            live_map = qf.live_quotes_map(raw_codes, include_etf=True, wait_s=1.0) or {}
        except TypeError:
            try:
                live_map = qf.live_quotes_map(raw_codes, include_etf=True) or {}
            except Exception:  # noqa: BLE001
                live_map = {}
        except Exception:  # noqa: BLE001
            live_map = {}
        if not live_map:
            tc = getattr(ctx, "trade_clock", None)
            exp_fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
            if callable(exp_fn):
                try:
                    exp8 = exp_fn()
                    if exp8:
                        live_map = qf.live_quotes_map(raw_codes, include_etf=True, allow_fetch=False, for_date=str(exp8)) or {}
                except Exception:  # noqa: BLE001
                    live_map = {}
        for c_str in raw_codes:
            rec = lookup_quote(live_map, c_str)
            if not isinstance(rec, dict) or not is_finite(rec.get("price")) or float(rec["price"]) <= 0:
                continue
            price = float(rec["price"])
            chg = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
            pre_raw = rec.get("pre_close")
            pre_val = round(float(pre_raw), 3) if is_finite(pre_raw) and float(pre_raw) > 0 else prev_close({"price": price, "change_pct": chg})
            open_raw = rec.get("open")
            _record_quote_item(out, c_str, {
                "price": round(price, 3),
                "change_pct": round(float(chg), 4) if is_finite(chg) else None,
                "open": float(open_raw) if is_finite(open_raw) else None,
                "prev_close": pre_val,
                "asof": rec.get("asof") or now_str(),
                "source": rec.get("source") or "eltdx:live_hub",
            })

    misses = _misses(raw_codes, out)
    if misses:
        want = set(misses) | {c.split(".")[0] for c in misses}
        wq = read_panel(ctx, "watchlist_quotes") or {}
        asof = wq.get("asof")
        if wq and _watchlist_quotes_fresh(ctx, asof):
            for code, rec in (wq.get("quotes") or {}).items():
                c_str = str(code)
                if not isinstance(rec, dict) or (c_str not in want and c_str.split(".")[0] not in want) or not is_finite(rec.get("price")):
                    continue
                pre_raw = rec.get("pre_close")
                pre_val = round(float(pre_raw), 4) if is_finite(pre_raw) and float(pre_raw) > 0 else prev_close(rec)
                _record_quote_item(out, c_str, {
                    "price": float(rec["price"]), "change_pct": rec.get("change_pct"),
                    "open": rec.get("open"), "prev_close": pre_val, "asof": asof, "source": "watchlist_quotes",
                })

    misses = _misses(raw_codes, out)
    if misses and qf is not None and not has_live_hub:
        norm_fn, call_fn = getattr(qf, "normalize", None), getattr(qf, "call", None)
        if callable(call_fn) and callable(norm_fn):
            pairs = [(c, norm_fn(c)) for c in misses]
            glbs = [g for _, g in pairs if g]
            by_glb = {g: c for c, g in pairs if g}
            for i in range(0, len(glbs), 80):
                try:
                    res = call_fn("quotes.get_snapshots", glbs[i:i + 80], on_missing="skip")
                except Exception:  # noqa: BLE001
                    res = None
                recs = list(res) if isinstance(res, (list, tuple)) else list(getattr(res, "records", None) or getattr(res, "snapshots", None) or ())
                for rec in recs:
                    orig = by_glb.get(str(getattr(rec, "full_code", "") or "").lower())
                    item = _snapshot_item(rec, open_positive=True) if orig else None
                    if orig and item:
                        _record_quote_item(out, orig, item)
        misses = _misses(raw_codes, out)
        depth_fn = getattr(qf, "depth", None)
        if misses and callable(depth_fn) and callable(norm_fn):
            for code in misses:
                try:
                    glb = norm_fn(code)
                    rec = depth_fn(glb) if glb else None
                except Exception:  # noqa: BLE001
                    rec = None
                item = _snapshot_item(rec, open_positive=False) if rec is not None else None
                if item:
                    _record_quote_item(out, code, item)
    return out


def quote_of(quotes: Dict[str, Dict[str, Any]], code: Any) -> Dict[str, Any]:
    key = str(code or "")
    return quotes.get(key) or quotes.get(key.split(".")[0]) or {}


def label_stale(positions: Optional[Dict[str, Any]], stale_days: int = LABEL_STALE_TRADING_DAYS) -> Dict[str, Any]:
    """positions.json 时效标注；空 holdings 不算陈旧（state=empty）。"""
    if not positions:
        return {"state": "missing", "age_seconds": None, "updated_at": None}
    ts = parse_ts(positions.get("updated_at")) or parse_ts((positions.get("meta") or {}).get("generated_at"))
    if ts is None:
        return {"state": "unknown", "age_seconds": None, "updated_at": None}
    age_s = (datetime.now() - ts).total_seconds()
    age_days = age_s / 86400.0
    base = {"age_seconds": int(age_s), "age_days": round(age_days, 2), "updated_at": ts.strftime("%Y-%m-%d %H:%M:%S")}
    if not (positions.get("holdings") or []):
        return {"state": "empty", **base, "note": "标签源无持仓（holdings 为空）→ 无预案标签可陈旧"}
    return {"state": "stale" if age_days >= stale_days else "fresh", **base}


def trade_mode(ctx: Any, state_engine: str = STATE_ENGINE) -> str:
    mode = str((read_state(ctx, state_engine) or {}).get("trade_mode") or "")
    return mode if mode in ("live", "paper") else "live"


def _attach_position_labels(items: List[Dict[str, Any]], positions: Optional[Dict[str, Any]], names: Dict[str, str]) -> bool:
    labels = {
        str(h["ts_code"]): {"plan": h.get("plan"), "exit_watch": h.get("exit_watch"), "name": h.get("name")}
        for h in ((positions or {}).get("holdings") or [])
        if h.get("ts_code")
    }
    for item in items:
        label = labels.get(item["ts_code"])
        if label:
            item["plan"], item["exit_watch"] = label.get("plan"), label.get("exit_watch")
            item["name"] = item.get("name") or label.get("name")
        item["name"] = name_of(item.get("name"), item["ts_code"], names)
    return bool(labels)


def _holding_item(code: str, row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ts_code": code, "name": row.get("name"), "qty": int(row.get("qty") or 0),
        "cost_price": float(row.get("cost_price") or 0), "plan": None, "exit_watch": None,
    }


def paper_holdings_view(ctx: Any, positions: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """纸面模式持仓权威源（复用 ctx.paper）。"""
    names = name_index(ctx)
    doc: Dict[str, Any] = {}
    trade_date: Optional[str] = None
    missing = True
    try:
        svc = ctx.paper
        acct = svc.account_view()
        if isinstance(acct, dict):
            doc, missing = acct, False
        raw_acct = svc.account()
        if isinstance(raw_acct, dict):
            trade_date = raw_acct.get("trade_date")
            doc.setdefault("updated_at", raw_acct.get("updated_at"))
    except Exception:  # noqa: BLE001
        doc = {}
    raw = doc.get("positions") or {}
    pairs = raw.items() if isinstance(raw, dict) else (
        ((p.get("ts_code") or p.get("code"), p) for p in raw if isinstance(p, dict)) if isinstance(raw, list) else ()
    )
    items = [
        _holding_item(str(code), payload)
        for code, payload in pairs
        if code and isinstance(payload, dict) and is_finite(payload.get("qty")) and float(payload.get("qty") or 0) > 0
    ]
    return {
        "trade_mode": "paper", "source": "paper_account.json", "source_file": "paper_account",
        "source_updated_at": doc.get("updated_at"), "source_trade_date": trade_date,
        "source_missing": missing, "items": items,
        "labels_available": _attach_position_labels(items, positions, names),
        "stale": label_stale(positions),
    }


def resolve_holdings(ctx: Any, positions: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """按 trade_mode 统一解析模拟/实盘持仓并与 positions.json 标签关联。"""
    names = name_index(ctx)
    mode = trade_mode(ctx)
    if mode == "paper":
        return paper_holdings_view(ctx, positions)
    rp = read_panel(ctx, "real_positions")
    src_doc = rp or {}
    items = [
        _holding_item(str(row.get("code")), row)
        for row in (src_doc.get("positions") or [])
        if isinstance(row, dict) and row.get("code") and is_finite(row.get("qty")) and float(row.get("qty") or 0) > 0
    ]
    return {
        "trade_mode": mode, "source": "real_positions.json", "source_file": "real_positions",
        "source_updated_at": src_doc.get("updated_at"), "source_trade_date": src_doc.get("trade_date"),
        "source_missing": rp is None, "items": items,
        "labels_available": _attach_position_labels(items, positions, names),
        "stale": label_stale(positions),
    }


def stop_distance_state(price: Any, stop_price: Any, red_pct: float = ALERT_PNL_STOP_RED_PCT,
                        yellow_pct: float = ALERT_PNL_STOP_YELLOW_PCT) -> str:
    if not is_finite(price) or not is_finite(stop_price) or float(stop_price) <= 0 or float(price) <= 0:
        return "UNKNOWN"
    dist = (float(price) - float(stop_price)) / float(stop_price) * 100.0
    return "RED" if dist < red_pct else ("YELLOW" if dist < yellow_pct else "GREEN")
