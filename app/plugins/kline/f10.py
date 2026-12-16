# -*- coding: utf-8 -*-
"""K 线 F10 基本面 B2 段解析与按日缓存。"""
from __future__ import annotations

import contextlib, re, threading, time
from datetime import datetime, timedelta
from typing import Any, Optional
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
F10_BUDGET, F10_TTL, F10_FAIL_STREAK, F10_SKIP_TTL = 12.0, 86400.0, 2, 120.0
_f10_cache: dict[Any, Any] = {}
_F10_LOCK = threading.Lock()
_f10_state: dict[str, Any] = {"fail_streak": 0, "skip_until": 0.0}
_F10_EMPTY = {"val": {}, "plans": [], "north": None, "forecast": None, "sector": None, "perf": None, "rzrq": [], "perf_q": None, "gdhs": None, "source": "eltdx:f10(200191)", "errors": [], "fetched_at": None}

def reset() -> None:
    with _F10_LOCK:
        _f10_cache.clear()
        _f10_state.update(fail_streak=0, skip_until=0.0)

def _today_str(ctx: Any = None) -> str:
    if len(v := _C._d8(_C._safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8"))) == 8:
        return v
    now = datetime.now()
    return (now - timedelta(days=1) if now.hour < 8 else now).strftime("%Y%m%d")
def _b2_cache_name(glb: str) -> str:
    return f"f10_b2_{re.sub(r'[^A-Za-z0-9_.-]', '_', str(glb or '').strip()) or '_'}"[:64]
def clear_b2_cache(ctx: Any, glb: str) -> None:
    _C._safe_call(ctx, "cache_write", _b2_cache_name(glb), {"glb": glb, "trade_date": "", "saved_at": "", "payload": {}})
def _f10_b2_save(ctx: Any, glb: str, payload: dict) -> None:
    _C._safe_call(ctx, "cache_write", _b2_cache_name(glb), {"glb": glb, "trade_date": _today_str(ctx), "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "payload": payload})
def _f10_b2_load(ctx: Any, glb: str) -> Optional[dict]:
    doc = _C._safe_call(ctx, "cache_read", _b2_cache_name(glb))
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != _today_str(ctx) or not isinstance(payload := doc.get("payload"), dict):
        return None
    return payload if payload.get("fetched_at") else {**payload, "fetched_at": doc.get("saved_at")}
def _f10_date(v: Any) -> str | None:
    if v is None or v == "":
        return None
    s = str(v)[:10]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d := _C._d8(s)) == 8 else (s or None)
def _f10_year(v: Any) -> int | None:
    return int(d[:4]) if len(d := "".join(ch for ch in str(v or "") if ch.isdigit())) >= 4 else None

def _f10_parse_valuation(resp: Any) -> dict[str, Any]:
    cols = (("pe_ttm", "PETTM"), ("pe_pct", "PEBFW"), ("pb_mrq", "PBMRQ"), ("pb_pct", "PBBFW"), ("float_mcap", "AVGMVM"), ("total_mcap", "ALIQMV"))
    tables = list(getattr(resp, "result_sets", None) or ())
    row = tables[1].rows[0] if (len(tables) >= 2 and getattr(tables[1], "rows", None)) else {}
    return {k: _C._f(row.get(c)) if row else None for k, c in cols}

def _f10_parse_plans(resp: Any, keep: int = 2) -> list[dict[str, Any]]:
    return sorted(({"date": d, "dir": str(r.get("N002") or "") or None, "who": str(r.get("N003") or "") or None, "role": str(r.get("N004") or "") or None, "status": str(r.get("N011") or "") or None} for r in list(getattr(resp, "rows", None) or ()) if (d := _f10_date(r.get("N001")))), key=lambda x: x["date"], reverse=True)[:keep]
def _f10_parse_north(resp: Any) -> dict[str, Any] | None:
    rows = list(getattr(resp, "rows", None) or ())
    return {"date": _f10_date(rows[0].get("N001")), "ratio": _C._f(rows[0].get("N002")), "chg_pct": _C._f(rows[0].get("N005"))} if rows else None
def _f10_parse_sector(resp: Any) -> str | None:
    rows = list(getattr(resp, "rows", None) or ())
    return str(rows[0]["N012"]) if (rows and rows[0].get("N012")) else None
def _f10_parse_rzrq(resp: Any, keep: int = 8) -> list[dict[str, Any]]:
    return [{"date": f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}", "rz_net_buy": _C._f(r.get("N002")), "rz_balance": _C._f(r.get("N003")), "rz_vol": _C._f(r.get("N004")), "rq_balance": _C._f(r.get("N005"))} for r in list(getattr(resp, "rows", None) or ())[:keep] if len(d8 := _C._d8(r.get("N001"))) == 8]
def _yoy_series(vals: list[Any]) -> list[Any]:
    return [None if (i == 0 or vals[i - 1] in (None, 0) or vals[i] is None) else round((vals[i] - vals[i - 1]) / abs(vals[i - 1]) * 100, 2) for i in range(len(vals))]
def _f10_parse_forecast(resp: Any) -> dict[str, Any] | None:
    tables = list(getattr(resp, "result_sets", None) or ())
    eps = next((v for col in ("T036", "T037", "T038") if (v := _C._f(tables[1].rows[0].get(col))) is not None), None) if (len(tables) > 1 and tables[1].rows) else None
    org = _C._f(tables[4].rows[0].get("t023")) if (len(tables) > 4 and tables[4].rows) else None
    year = _f10_year(tables[4].rows[0].get("rq")) if (len(tables) > 4 and tables[4].rows) else None
    return None if (eps is None and org is None) else {"year": year, "eps": eps, "org_count": int(org) if org is not None else None}

def _f10_parse_perf(resp: Any) -> dict[str, Any] | None:
    tables, by_y = list(getattr(resp, "result_sets", None) or ()), {}
    if len(tables) > 2:
        for r in tables[2].rows:
            if (y := _f10_year(r.get("T002"))) is not None:
                rev = _C._f(r.get("T012")) if _C._f(r.get("T012")) is not None else _C._f(r.get("T003"))
                net = _C._f(r.get("T018"))
                by_y[y] = (round(rev / 1e4, 4) if rev is not None else None, round(net / 1e4, 4) if net is not None else None)
    if len(tables) > 1 and tables[0].rows and tables[1].rows and (base_y := _f10_year(tables[0].rows[0].get("nyear"))) is not None:
        row = tables[1].rows[0]
        for off, (rk, nk) in enumerate((("T021", "T033"), ("T022", "T034"), ("T023", "T035"))):
            if (y := base_y + off) not in by_y:
                rev, net = _C._f(row.get(rk)), _C._f(row.get(nk))
                by_y[y] = (round(rev / 1e4, 4) if rev is not None else None, round(net / 1e4, 4) if net is not None else None)
    years = sorted(by_y)
    revenue, net = [by_y[y][0] for y in years], [by_y[y][1] for y in years]
    return {"years": years, "revenue": revenue, "net": net, "yoy_rev": _yoy_series(revenue), "yoy_net": _yoy_series(net)} if any(v is not None for v in net + revenue) else None

def _f10_parse_perf_q(resp: Any, keep: int = 12, agg_keep: int = 24) -> dict[str, Any] | None:
    tables = list(getattr(resp, "result_sets", None) or ())
    if not tables or not getattr(tables[0], "rows", None):
        return None
    out = sorted(({"rq": rq, "year": int(d[:4]), "q": (int(d[4:6]) + 2) // 3, "net": round(net / 1e8, 4) if (net := _C._f(r.get("jyr"))) is not None else None, "yoy_net": _C._f(r.get("jlrtbzzl")), "rev_yoy": _C._f(r.get("yysrtb")), "eps": _C._f(r.get("mgsy")), "gross": _C._f(r.get("xsmll"))} for r in tables[0].rows if len(d := _C._d8(rq := _f10_date(r.get("T002")))) == 8), key=lambda x: x["rq"], reverse=True)
    if not out:
        return None
    years: dict[str, dict[str, Any]] = {}
    for item in out[:agg_keep]:
        if item["net"] is not None:
            slot = years.setdefault(str(item["year"]), {"sum": 0.0, "count": 0})
            slot["sum"], slot["count"] = round(slot["sum"] + float(item["net"]), 2), slot["count"] + 1
    out = out[:keep]
    return {"periods": out, "count": len(out), "years": years} if any(x["net"] is not None for x in out) else None

def _f10_parse_gdhs(resp: Any, keep: int = 12) -> dict[str, Any] | None:
    out = sorted(({"rq": rq, "holders": int(round(h)), "avg_hold": _C._f(r.get("T004")), "chg_pct": _C._f(r.get("T005")), "avg_chg_pct": _C._f(r.get("T006")), "close": _C._f(r.get("T007"))} for r in list(getattr(resp, "rows", None) or ()) if (rq := _f10_date(r.get("T002"))) and len(_C._d8(rq)) == 8 and (h := _C._f(r.get("T003"))) is not None and h > 0), key=lambda x: x["rq"], reverse=True)
    return {"periods": out[:keep], "count": len(out[:keep])} if out else None

def _quote_transport(ctx: Any) -> tuple[Any, Any]:
    q = getattr(ctx, "quotes", None)
    return (None, None) if q is None else (getattr(q, "f10_no_proxy", None) or getattr(q, "_f10_no_proxy", None), getattr(q, "f10_call", None) or getattr(q, "_f10_call", None))

def f10_valuation_only(ctx: Any, glb: str) -> dict[str, Any]:
    if not (key := str(glb or "")):
        return {}
    if _C._is_sim_replay(ctx):
        return {"val": {}, "fetched_at": None, "sim_sealed": True}
    if (disk := _f10_b2_load(ctx, key)) is not None:
        return {"val": disk.get("val") or {}, "fetched_at": disk.get("fetched_at")}
    no_proxy, call_fn = _quote_transport(ctx)
    val: dict[str, Any] = {}
    if callable(call_fn):
        with (no_proxy() if callable(no_proxy) else contextlib.nullcontext()):
            try:
                if (parsed := _f10_parse_valuation(call_fn("valuation", key, req_id="200191"))) and any(v is not None for v in parsed.values()):
                    val = parsed
            except Exception:  # noqa: BLE001
                pass
    return {"val": val, "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

def f10_brief(ctx: Any, glb: str, force: bool = False) -> dict[str, Any]:
    if not (key := str(glb or "")):
        return {**_F10_EMPTY, "errors": ["bad_code"]}
    if _C._is_sim_replay(ctx):
        return {**_F10_EMPTY, "errors": ["sim_sealed"]}
    if not force and (hit := _C._ttl_get(_f10_cache, _F10_LOCK, key, None, None, deepcopy=False)) is not None:
        return dict(hit)
    if not force and (disk := _f10_b2_load(ctx, key)) is not None:
        out_d = {**_F10_EMPTY, **disk, "errors": list(disk.get("errors") or []), "fetched_at": disk.get("fetched_at")}
        _C._ttl_put(_f10_cache, _F10_LOCK, 64, key, None, None, dict(out_d), F10_TTL, deepcopy=False)
        return out_d
    with _F10_LOCK:
        if time.monotonic() < float(_f10_state.get("skip_until") or 0.0):
            return {**_F10_EMPTY, "errors": ["circuit_open"]}
    no_proxy, call_fn = _quote_transport(ctx)
    if not callable(call_fn):
        return {**_F10_EMPTY, "errors": ["F10Client_unavailable"], "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    code6, out, errors, deadline = (key[-6:] if key[:2] in ("sh", "sz", "bj") else key[:6]), dict(_F10_EMPTY), [], time.monotonic() + F10_BUDGET

    def _step(name: str, fn: Any) -> Any:
        if time.monotonic() > deadline:
            if "budget_exhausted" not in errors:
                errors.append("budget_exhausted")
            return None
        try:
            return fn()
        except Exception:  # noqa: BLE001
            errors.append(name)
            return None

    with (no_proxy() if callable(no_proxy) else contextlib.nullcontext()):
        if (val := _step("valuation", lambda: _f10_parse_valuation(call_fn("valuation", key, req_id="200191")))) and any(v is not None for v in val.values()):
            out["val"] = val
        for field, fn in (("plans", lambda: _f10_parse_plans(call_fn("shareholder_change_plans", key))), ("north", lambda: _f10_parse_north(call_fn("northbound_holding", key, section="bszj"))), ("rzrq", lambda: _f10_parse_rzrq(call_fn("stock_score", key, section="rzrq")))):
            if res := _step(field, fn):
                out[field] = res
        if (fc := _step("forecast", lambda: call_fn("profit_forecast", key))) is not None:
            out["forecast"], out["perf"] = _f10_parse_forecast(fc), _step("perf", lambda: _f10_parse_perf(fc))
        out["perf_q"] = _step("perf_q", lambda: _f10_parse_perf_q(call_fn("call", "CWServ.tdxf10_gg_cwfx", params=[code6, "zyzb", ""])))
        out["gdhs"] = _step("gdhs", lambda: _f10_parse_gdhs(call_fn("call", "CWServ.tdxf10_gg_gdyj", params=[code6, "gdrs", "", "", "1", "1", "40"])))
        out["sector"] = _step("sector", lambda: _f10_parse_sector(call_fn("stock_score", key)))

    out.update(errors=errors, fetched_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if any(out[k] for k in ("val", "plans", "north", "forecast", "sector", "perf", "rzrq", "perf_q", "gdhs")):
        with _F10_LOCK:
            _f10_state["fail_streak"] = 0
        _C._ttl_put(_f10_cache, _F10_LOCK, 64, key, None, None, dict(out), F10_TTL, deepcopy=False)
        _f10_b2_save(ctx, key, dict(out))
    else:
        with _F10_LOCK:
            _f10_state["fail_streak"] = int(_f10_state.get("fail_streak") or 0) + 1
            if _f10_state["fail_streak"] >= F10_FAIL_STREAK:
                _f10_state["skip_until"] = time.monotonic() + F10_SKIP_TTL
    return out
