# -*- coding: utf-8 -*-
"""kline F10 简述组装与轻量估值端点逻辑。"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Dict, Optional
from fastapi import HTTPException
from app.core.contract import get_hook as _get_hook
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_f, _qs, _glb, _to_ts, _now_str, _is_broad_index = _C._f, _C._qs, _C._glb, _C._to_ts, _C._now_str, _C._is_broad_index

_F10_SKELETON = {
    "code": None, "asof": None, "source": None, "sector": None, "ipo_date": None, "is_new": None,
    "total_mcap": None, "float_mcap": None, "pe_ttm": None, "pe_pct": None, "pb_mrq": None, "pb_pct": None,
    "holders": None, "holder_report": None, "main_net_today": None, "main_ratio_today": None, "main_net_5d": None,
    "gd_plans": [], "north": {"date": None, "ratio": None, "chg_pct": None},
    "eps_forecast": {"year": None, "eps": None, "org_count": None},
    "perf": {"years": [], "revenue": [], "net": [], "yoy_rev": [], "yoy_net": []}, "rzrq": [],
    "perf_q": {"periods": [], "count": None, "years": {str(y): {"sum": None, "count": None} for y in range(2026, 2019, -1)}},
    "gdhs": {"periods": [], "count": None},
}

def _f10_date_str(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    d = "".join(ch for ch in str(v)[:10] if ch.isdigit())
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else (str(v)[:10] or None)

def _f10_b1(ctx: Any, glb: str) -> Dict[str, Any]:
    out: Dict[str, Any] = dict.fromkeys(("main_net_today", "main_ratio_today", "main_net_5d", "holders", "holder_report", "ipo_date"), None)
    q = _qs(ctx)
    if callable(flow_fn := getattr(q, "f10_b1_flow", None)):
        out.update(flow_fn(glb) or {})
    elif recs := list(getattr(q.call("money_flow.daily", glb), "records", None) or ()):
        if (mn := _f(getattr(recs[0], "main_net", None))) is not None:
            out["main_net_today"] = round(mn, 2)
        if (mr := _f(getattr(recs[0], "main_ratio", None))) is not None:
            out["main_ratio_today"] = round(mr, 4)
        if five := [v for r in recs[:5] if (v := _f(getattr(r, "main_net", None))) is not None]:
            out["main_net_5d"] = round(sum(five), 2)

    if callable(fb_fn := getattr(q, "f10_b1_finance", None)):
        fin = fb_fn(glb) or {}
        if fin.get("holders") is not None:
            out["holders"] = int(fin["holders"])
        out.update(holder_report=fin.get("holder_report"), ipo_date=fin.get("ipo_date"))
    elif fbrecs := list(getattr(q.call("corporate.finance_batch", [glb]), "records", None) or ()):
        r0 = fbrecs[0]
        if (hd := _f(getattr(r0, "gu_dong_ren_shu_raw_float", None))) is not None:
            out["holders"] = int(round(hd))
        out.update(holder_report=_f10_date_str(getattr(r0, "updated_date", None)), ipo_date=_f10_date_str(getattr(r0, "ipo_date", None)))
    return out

def _f10_b2(ctx: Any, glb: str, force: bool = False) -> Dict[str, Any]:
    empty: Dict[str, Any] = {"val": {}, "plans": [], "north": None, "forecast": None, "sector": None, "perf": None, "rzrq": [], "perf_q": None, "gdhs": None, "source": None, "errors": [], "fetched_at": None}
    q = _qs(ctx)
    fn, hook = getattr(q, "f10_brief", None), _get_hook("kline.f10_brief")
    has_transport = callable(getattr(q, "f10_call", None)) or callable(getattr(q, "_f10_call", None))
    if not callable(fn) and not (callable(hook) and has_transport):
        return {**empty, "errors": ["facade_missing"]}
    try:
        res = (fn(glb, force=force) if force else fn(glb)) if callable(fn) else hook(ctx, glb, force=force)
    except Exception as exc:  # noqa: BLE001
        return {**empty, "errors": [f"{type(exc).__name__}: {exc}"]}
    if not isinstance(res, dict):
        return {**empty, "errors": ["bad_payload"]}
    return {**{k: res.get(k, v) for k, v in empty.items() if k != "errors"}, "errors": list(res.get("errors") or [])}

def build_f10_brief(ctx: Any, ts_code: str, force: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {**copy.deepcopy(_F10_SKELETON), "code": str(spec.get("code") or ts_code), "name": str(spec.get("name") or ""), "global_index": True, "asof": _now_str(), "source": "global_index(no stock fundamentals)"}
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    if _is_broad_index(ctx, code):
        return {**copy.deepcopy(_F10_SKELETON), "code": code, "asof": _now_str(), "source": "broad_index(no stock fundamentals)"}
    glb = _glb(ctx, code)
    b1, b2 = _f10_b1(ctx, glb), _f10_b2(ctx, glb, force=force)
    val = b2.get("val") or {}
    out: Dict[str, Any] = copy.deepcopy(_F10_SKELETON)
    out.update({
        "code": code, "asof": _now_str(), "fetched_at": b2.get("fetched_at"),
        "source": "eltdx:f10(200191)+eltdx:socket(0x0ffc)",
        **{k: b1.get(k) for k in ("ipo_date", "holders", "holder_report", "main_net_today", "main_ratio_today", "main_net_5d")},
        "sector": b2.get("sector"),
        **{k: _f(val.get(k)) for k in ("total_mcap", "float_mcap", "pe_ttm", "pe_pct", "pb_mrq", "pb_pct")},
        "gd_plans": b2.get("plans") or [], "north": b2.get("north"), "eps_forecast": b2.get("forecast"),
        "perf": b2.get("perf"), "rzrq": b2.get("rzrq") or [], "perf_q": b2.get("perf_q"), "gdhs": b2.get("gdhs"),
    })
    if b2.get("errors"):
        out["source"] += "(B2部分降级:%s)" % ",".join(str(e) for e in b2["errors"])
    if out["ipo_date"]:
        try:
            out["is_new"] = (datetime.now().date() - datetime.strptime(out["ipo_date"], "%Y-%m-%d").date()).days <= 365
        except ValueError:
            out["is_new"] = None
    return out

def build_f10_quick(ctx: Any, ts_code: str) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {"ok": True, "code": str(spec.get("code") or ts_code), "global_index": True, "val": {}, "fetched_at": None}
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    out: Dict[str, Any] = {"ok": True, "code": code, "val": {}, "fetched_at": None}
    if _is_broad_index(ctx, code):
        return out
    glb = _glb(ctx, code)
    try:
        fn, hook = getattr(ctx.quotes, "f10_valuation_only", None), _get_hook("kline.f10_valuation_only")
        has_transport = callable(getattr(ctx.quotes, "f10_call", None)) or callable(getattr(ctx.quotes, "_f10_call", None))
        res = fn(glb) if callable(fn) else (hook(ctx, glb) if (callable(hook) and has_transport) else None)
        if isinstance(res, dict):
            out.update(val=dict(res.get("val") or {}), fetched_at=res.get("fetched_at"))
    except Exception:  # noqa: BLE001
        pass
    return out
