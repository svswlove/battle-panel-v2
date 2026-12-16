# -*- coding: utf-8 -*-
"""K 线 F10 基本面 B2 段解析与按日缓存。"""
from __future__ import annotations

import contextlib, math, re, threading, time
from collections import OrderedDict
from datetime import datetime, timedelta
from typing import Any, Optional
from app.core.contract import is_replay as _is_replay

F10_BUDGET, F10_TTL, F10_FAIL_STREAK, F10_SKIP_TTL = 12.0, 86400.0, 2, 120.0

class _Cache:
    def __init__(self, keep: int = 64) -> None:
        self.keep = keep
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Any, ttl: float) -> Any:
        now = time.monotonic()
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            if now - hit[0] > ttl:
                self._data.pop(key, None)
                return None
            self._data.move_to_end(key)
            return hit[1]

    def put(self, key: Any, val: Any) -> None:
        with self._lock:
            self._data[key] = (time.monotonic(), val)
            self._data.move_to_end(key)
            while len(self._data) > self.keep:
                self._data.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

_f10_cache = _Cache(keep=64)
_F10_STATE_LOCK = threading.Lock()
_f10_state: dict[str, Any] = {"fail_streak": 0, "skip_until": 0.0}

def reset() -> None:
    _f10_cache.clear()
    with _F10_STATE_LOCK:
        _f10_state.update(fail_streak=0, skip_until=0.0)

def _in_replay(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    return bool(sim.is_replay()) if (sim is not None and callable(getattr(sim, "is_replay", None))) else bool(_is_replay())

def _today_str(ctx: Any = None) -> str:
    fn = getattr(getattr(ctx, "trade_clock", None), "expected_data_date8", None) if ctx is not None else None
    if callable(fn):
        try:
            v = str(fn() or "").replace("-", "")[:8]
            if len(v) == 8 and v.isdigit():
                return v
        except Exception:  # noqa: BLE001
            pass
    now = datetime.now()
    return (now - timedelta(days=1) if now.hour < 8 else now).strftime("%Y%m%d")

def _b2_cache_name(glb: str) -> str:
    return f"f10_b2_{re.sub(r'[^A-Za-z0-9_.-]', '_', str(glb or '').strip()) or '_'}"[:64]

def clear_b2_cache(ctx: Any, glb: str) -> None:
    if callable(writer := getattr(ctx, "cache_write", None)):
        try:
            writer(_b2_cache_name(glb), {"glb": glb, "trade_date": "", "saved_at": "", "payload": {}})
        except Exception:  # noqa: BLE001
            pass

def _f10_b2_load(ctx: Any, glb: str) -> Optional[dict]:
    if not callable(reader := getattr(ctx, "cache_read", None)):
        return None
    try:
        doc = reader(_b2_cache_name(glb))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or str(doc.get("trade_date") or "") != _today_str(ctx):
        return None
    payload = doc.get("payload")
    if not isinstance(payload, dict):
        return None
    return payload if payload.get("fetched_at") else {**payload, "fetched_at": doc.get("saved_at")}

def _f10_b2_save(ctx: Any, glb: str, payload: dict) -> None:
    if callable(writer := getattr(ctx, "cache_write", None)):
        try:
            writer(_b2_cache_name(glb), {"glb": glb, "trade_date": _today_str(ctx), "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "payload": payload})
        except Exception:  # noqa: BLE001
            pass

def _finite(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))

def _f10_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if _finite(f) else None

def _f10_date(v: Any) -> str | None:
    if v is None or v == "":
        return None
    s = str(v)[:10]
    d = "".join(ch for ch in s if ch.isdigit())
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else (s or None)

def _f10_year(v: Any) -> int | None:
    d = "".join(ch for ch in str(v or "") if ch.isdigit())
    return int(d[:4]) if len(d) >= 4 else None

def _f10_rows(resp: Any) -> list[dict[str, Any]]:
    return list(getattr(resp, "rows", None) or ())

def _f10_tables(resp: Any) -> list[Any]:
    return list(getattr(resp, "result_sets", None) or ())

def _f10_parse_valuation(resp: Any) -> dict[str, Any]:
    cols = (("pe_ttm", "PETTM"), ("pe_pct", "PEBFW"), ("pb_mrq", "PBMRQ"), ("pb_pct", "PBBFW"), ("float_mcap", "AVGMVM"), ("total_mcap", "ALIQMV"))
    tables = _f10_tables(resp)
    row = tables[1].rows[0] if (len(tables) >= 2 and getattr(tables[1], "rows", None)) else {}
    return {k: _f10_float(row.get(c)) if row else None for k, c in cols}

def _f10_parse_plans(resp: Any, keep: int = 2) -> list[dict[str, Any]]:
    out = [
        {"date": d, "dir": str(r.get("N002") or "") or None, "who": str(r.get("N003") or "") or None, "role": str(r.get("N004") or "") or None, "status": str(r.get("N011") or "") or None}
        for r in _f10_rows(resp) if (d := _f10_date(r.get("N001")))
    ]
    out.sort(key=lambda x: x["date"], reverse=True)
    return out[:keep]

def _f10_parse_north(resp: Any) -> dict[str, Any] | None:
    rows = _f10_rows(resp)
    return {"date": _f10_date(rows[0].get("N001")), "ratio": _f10_float(rows[0].get("N002")), "chg_pct": _f10_float(rows[0].get("N005"))} if rows else None

def _f10_parse_forecast(resp: Any) -> dict[str, Any] | None:
    tables = _f10_tables(resp)
    eps = next((v for col in ("T036", "T037", "T038") if (v := _f10_float(tables[1].rows[0].get(col))) is not None), None) if (len(tables) > 1 and tables[1].rows) else None
    org = _f10_float(tables[4].rows[0].get("t023")) if (len(tables) > 4 and tables[4].rows) else None
    year = _f10_year(tables[4].rows[0].get("rq")) if (len(tables) > 4 and tables[4].rows) else None
    return None if (eps is None and org is None) else {"year": year, "eps": eps, "org_count": int(org) if org is not None else None}

def _f10_parse_sector(resp: Any) -> str | None:
    rows = _f10_rows(resp)
    return str(rows[0]["N012"]) if (rows and rows[0].get("N012")) else None

def _f10_parse_rzrq(resp: Any, keep: int = 8) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in _f10_rows(resp)[:keep]:
        d8 = "".join(ch for ch in str(r.get("N001") or "") if ch.isdigit())[:8]
        if len(d8) == 8:
            out.append({"date": f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}", "rz_net_buy": _f10_float(r.get("N002")), "rz_balance": _f10_float(r.get("N003")), "rz_vol": _f10_float(r.get("N004")), "rq_balance": _f10_float(r.get("N005"))})
    return out

def _yoy_series(vals: list[Any]) -> list[Any]:
    return [None if (i == 0 or vals[i - 1] in (None, 0) or vals[i] is None) else round((vals[i] - vals[i - 1]) / abs(vals[i - 1]) * 100, 2) for i in range(len(vals))]

def _f10_parse_perf(resp: Any) -> dict[str, Any] | None:
    tables = _f10_tables(resp)
    by_y: dict[int, tuple[Any, Any]] = {}
    if len(tables) > 2:
        for r in tables[2].rows:
            if (y := _f10_year(r.get("T002"))) is not None:
                rev = _f10_float(r.get("T012"))
                rev = _f10_float(r.get("T003")) if rev is None else rev
                net = _f10_float(r.get("T018"))
                by_y[y] = (round(rev / 1e4, 4) if rev is not None else None, round(net / 1e4, 4) if net is not None else None)
    if len(tables) > 1 and tables[0].rows and tables[1].rows and (base_y := _f10_year(tables[0].rows[0].get("nyear"))) is not None:
        row = tables[1].rows[0]
        for off, (rk, nk) in enumerate((("T021", "T033"), ("T022", "T034"), ("T023", "T035"))):
            if (y := base_y + off) not in by_y:
                rev, net = _f10_float(row.get(rk)), _f10_float(row.get(nk))
                by_y[y] = (round(rev / 1e4, 4) if rev is not None else None, round(net / 1e4, 4) if net is not None else None)
    years = sorted(by_y)
    revenue, net = [by_y[y][0] for y in years], [by_y[y][1] for y in years]
    if not any(v is not None for v in net + revenue):
        return None
    return {"years": years, "revenue": revenue, "net": net, "yoy_rev": _yoy_series(revenue), "yoy_net": _yoy_series(net)}

def _f10_parse_perf_q(resp: Any, keep: int = 12, agg_keep: int = 24) -> dict[str, Any] | None:
    tables = _f10_tables(resp)
    if not tables or not getattr(tables[0], "rows", None):
        return None
    out: list[dict[str, Any]] = []
    for r in tables[0].rows:
        rq = _f10_date(r.get("T002"))
        d = "".join(ch for ch in (rq or "") if ch.isdigit())
        if len(d) != 8:
            continue
        net = _f10_float(r.get("jyr"))
        out.append({
            "rq": rq, "year": int(d[:4]), "q": (int(d[4:6]) + 2) // 3,
            "net": round(net / 1e8, 4) if net is not None else None,
            "yoy_net": _f10_float(r.get("jlrtbzzl")), "rev_yoy": _f10_float(r.get("yysrtb")),
            "eps": _f10_float(r.get("mgsy")), "gross": _f10_float(r.get("xsmll")),
        })
    if not out:
        return None
    out.sort(key=lambda x: x["rq"], reverse=True)
    years: dict[str, dict[str, Any]] = {}
    for item in out[:agg_keep]:
        if item["net"] is not None:
            yk = str(item["year"])
            slot = years.setdefault(yk, {"sum": 0.0, "count": 0})
            slot["sum"], slot["count"] = round(slot["sum"] + float(item["net"]), 2), slot["count"] + 1
    out = out[:keep]
    return {"periods": out, "count": len(out), "years": years} if any(x["net"] is not None for x in out) else None

def _f10_parse_gdhs(resp: Any, keep: int = 12) -> dict[str, Any] | None:
    out: list[dict[str, Any]] = []
    for r in _f10_rows(resp):
        rq, holders = _f10_date(r.get("T002")), _f10_float(r.get("T003"))
        if rq and len("".join(ch for ch in rq if ch.isdigit())) == 8 and holders is not None and holders > 0:
            out.append({"rq": rq, "holders": int(round(holders)), "avg_hold": _f10_float(r.get("T004")), "chg_pct": _f10_float(r.get("T005")), "avg_chg_pct": _f10_float(r.get("T006")), "close": _f10_float(r.get("T007"))})
    if not out:
        return None
    out.sort(key=lambda x: x["rq"], reverse=True)
    return {"periods": out[:keep], "count": len(out[:keep])}

def _quote_transport(ctx: Any) -> tuple[Any, Any]:
    q = getattr(ctx, "quotes", None)
    return (None, None) if q is None else (getattr(q, "f10_no_proxy", None) or getattr(q, "_f10_no_proxy", None), getattr(q, "f10_call", None) or getattr(q, "_f10_call", None))

def _step_valuation(ctx: Any, key: str) -> dict[str, Any]:
    no_proxy, call_fn = _quote_transport(ctx)
    if not callable(call_fn):
        return {}
    with (no_proxy() if callable(no_proxy) else contextlib.nullcontext()):
        try:
            val = _f10_parse_valuation(call_fn("valuation", key, req_id="200191"))
            return val if (val and any(v is not None for v in val.values())) else {}
        except Exception:  # noqa: BLE001
            return {}

def f10_valuation_only(ctx: Any, glb: str) -> dict[str, Any]:
    key = str(glb or "")
    if not key:
        return {}
    if _in_replay(ctx):
        return {"val": {}, "fetched_at": None, "sim_sealed": True}
    if (disk := _f10_b2_load(ctx, key)) is not None:
        return {"val": disk.get("val") or {}, "fetched_at": disk.get("fetched_at")}
    return {"val": _step_valuation(ctx, key) or {}, "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

def f10_brief(ctx: Any, glb: str, force: bool = False) -> dict[str, Any]:
    key = str(glb or "")
    empty = {"val": {}, "plans": [], "north": None, "forecast": None, "sector": None, "perf": None, "rzrq": [], "perf_q": None, "gdhs": None, "source": "eltdx:f10(200191)", "errors": [], "fetched_at": None}
    if not key:
        return {**empty, "errors": ["bad_code"]}
    if _in_replay(ctx):
        return {**empty, "errors": ["sim_sealed"]}
    if not force and (hit := _f10_cache.get(key, F10_TTL)) is not None:
        return dict(hit)
    if not force and (disk := _f10_b2_load(ctx, key)) is not None:
        out_d = {**empty, **disk, "errors": list(disk.get("errors") or []), "fetched_at": disk.get("fetched_at")}
        _f10_cache.put(key, dict(out_d))
        return out_d
    with _F10_STATE_LOCK:
        skip_until = float(_f10_state.get("skip_until") or 0.0)
    if time.monotonic() < skip_until:
        return {**empty, "errors": ["circuit_open"]}

    no_proxy, call_fn = _quote_transport(ctx)
    if not callable(call_fn):
        return {**empty, "errors": ["F10Client_unavailable"], "fetched_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}

    code6, out, errors, deadline = (key[-6:] if key[:2] in ("sh", "sz", "bj") else key[:6]), dict(empty), [], time.monotonic() + F10_BUDGET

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
        if plans := _step("plans", lambda: _f10_parse_plans(call_fn("shareholder_change_plans", key))):
            out["plans"] = plans
        if north := _step("north", lambda: _f10_parse_north(call_fn("northbound_holding", key, section="bszj"))):
            out["north"] = north
        if (fc := _step("forecast", lambda: call_fn("profit_forecast", key))) is not None:
            out["forecast"] = _f10_parse_forecast(fc)
            out["perf"] = _step("perf", lambda: _f10_parse_perf(fc))
        if rzrq := _step("rzrq", lambda: _f10_parse_rzrq(call_fn("stock_score", key, section="rzrq"))):
            out["rzrq"] = rzrq
        out["perf_q"] = _step("perf_q", lambda: _f10_parse_perf_q(call_fn("call", "CWServ.tdxf10_gg_cwfx", params=[code6, "zyzb", ""])))
        out["gdhs"] = _step("gdhs", lambda: _f10_parse_gdhs(call_fn("call", "CWServ.tdxf10_gg_gdyj", params=[code6, "gdrs", "", "", "1", "1", "40"])))
        out["sector"] = _step("sector", lambda: _f10_parse_sector(call_fn("stock_score", key)))

    out.update(errors=errors, fetched_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    if any(out[k] for k in ("val", "plans", "north", "forecast", "sector", "perf", "rzrq", "perf_q", "gdhs")):
        with _F10_STATE_LOCK:
            _f10_state["fail_streak"] = 0
        _f10_cache.put(key, dict(out))
        _f10_b2_save(ctx, key, dict(out))
    else:
        with _F10_STATE_LOCK:
            _f10_state["fail_streak"] = int(_f10_state.get("fail_streak") or 0) + 1
            if _f10_state["fail_streak"] >= F10_FAIL_STREAK:
                _f10_state["skip_until"] = time.monotonic() + F10_SKIP_TTL
    return out
