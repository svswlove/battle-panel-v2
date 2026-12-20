# -*- coding: utf-8 -*-
"""kline F10 简述组装与轻量估值端点逻辑。"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Dict, Optional, Tuple
from app.core.contract import get_hook as _get_hook
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_F10_SKELETON = {
    "code": None, "asof": None, "source": None, "sector": None, "ipo_date": None, "is_new": None, "total_mcap": None, "float_mcap": None, "pe_ttm": None, "pe_pct": None, "pb_mrq": None, "pb_pct": None,
    "holders": None, "holder_report": None, "main_net_today": None, "main_ratio_today": None, "main_net_5d": None, "gd_plans": [],
    "north": {"date": None, "ratio": None, "chg_pct": None}, "eps_forecast": {"year": None, "eps": None, "org_count": None},
    "perf": {"years": [], "revenue": [], "net": [], "yoy_rev": [], "yoy_net": []}, "rzrq": [],
    "perf_q": {"periods": [], "count": None, "years": {str(y): {"sum": None, "count": None} for y in range(datetime.now().year, 2019, -1)}}, "gdhs": {"periods": [], "count": None},
}

def _f10_date_str(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    s = str(v)[:10]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d := _C._d8(s)) == 8 else (s or None)

def _f10_b1(ctx: Any, glb: str) -> Dict[str, Any]:
    out: Dict[str, Any] = dict.fromkeys(("main_net_today", "main_ratio_today", "main_net_5d", "holders", "holder_report", "ipo_date"), None)
    q = _C._qs(ctx)
    if callable(flow_fn := getattr(q, "f10_b1_flow", None)):
        out.update(flow_fn(glb) or {})
    elif recs := list(getattr(q.call("money_flow.daily", glb), "records", None) or ()):
        out.update(main_net_today=_C._r(getattr(recs[0], "main_net", None), 2), main_ratio_today=_C._r(getattr(recs[0], "main_ratio", None), 4))
        if five := [v for r in recs[:5] if (v := _C._f(getattr(r, "main_net", None))) is not None]:
            out["main_net_5d"] = round(sum(five), 2)
    if callable(fb_fn := getattr(q, "f10_b1_finance", None)):
        fin = fb_fn(glb) or {}
        if fin.get("holders") is not None:
            out["holders"] = int(fin["holders"])
        out.update(holder_report=fin.get("holder_report"), ipo_date=fin.get("ipo_date"))
    elif fbrecs := list(getattr(q.call("corporate.finance_batch", [glb]), "records", None) or ()):
        r0 = fbrecs[0]
        if (hd := _C._f(getattr(r0, "gu_dong_ren_shu_raw_float", None))) is not None:
            out["holders"] = int(round(hd))
        out.update(holder_report=_f10_date_str(getattr(r0, "updated_date", None)), ipo_date=_f10_date_str(getattr(r0, "ipo_date", None)))
    return out

def _f10_dispatch(ctx: Any, glb: str, q_attr: str, hook_name: str, *, force: bool = False) -> Tuple[Any, Optional[str]]:
    q = _C._qs(ctx)
    fn, hook = getattr(q, q_attr, None), _get_hook(hook_name)
    has_transport = callable(getattr(q, "f10_call", None)) or callable(getattr(q, "_f10_call", None))
    if not callable(fn) and not (callable(hook) and has_transport):
        return None, "facade_missing"
    try:
        if callable(fn):
            return (fn(glb, force=force) if force else fn(glb)), None
        return (hook(ctx, glb, force=force) if force else hook(ctx, glb)), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"

def _f10_b2(ctx: Any, glb: str, force: bool = False) -> Dict[str, Any]:
    empty: Dict[str, Any] = {"val": {}, "plans": [], "north": None, "forecast": None, "sector": None, "perf": None, "rzrq": [], "perf_q": None, "gdhs": None, "source": None, "errors": [], "fetched_at": None}
    res, err = _f10_dispatch(ctx, glb, "f10_brief", "kline.f10_brief", force=force)
    if err:
        return {**empty, "errors": [err]}
    if not isinstance(res, dict):
        return {**empty, "errors": ["bad_payload"]}
    return {**{k: res.get(k, v) for k, v in empty.items() if k != "errors"}, "errors": list(res.get("errors") or [])}

def build_f10_brief(ctx: Any, ts_code: str, force: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {**copy.deepcopy(_F10_SKELETON), "code": str(spec.get("code") or ts_code), "name": str(spec.get("name") or ""), "global_index": True, "asof": _C._now_str(), "source": "global_index(no stock fundamentals)"}
    code = _C._req_ts(ctx, ts_code)
    if _C._is_broad_index(ctx, code):
        return {**copy.deepcopy(_F10_SKELETON), "code": code, "asof": _C._now_str(), "source": "broad_index(no stock fundamentals)"}
    glb = _C._glb(ctx, code)
    postclose = _C._is_postclose(ctx) and (not _C._is_sim_replay(ctx))
    cache_d8 = _C._cache_date8(ctx) if postclose else ""
    cache_name = f"f10_brief_{glb}_{cache_d8}" if (postclose and cache_d8) else ""
    if cache_name and not force:
        if (cached := _C._disk_read(ctx, cache_name, 1, cache_d8)) and cached.get("code") == code:
            return copy.deepcopy(cached)
    b1, b2 = _f10_b1(ctx, glb), _f10_b2(ctx, glb, force=force)
    val = b2.get("val") or {}
    out: Dict[str, Any] = {
        **copy.deepcopy(_F10_SKELETON), "code": code, "asof": _C._now_str(), "fetched_at": b2.get("fetched_at"), "source": "eltdx:f10(200191)+eltdx:socket(0x0ffc)", "sector": b2.get("sector"),
        **{k: b1.get(k) for k in ("ipo_date", "holders", "holder_report", "main_net_today", "main_ratio_today", "main_net_5d")},
        **{k: _C._f(val.get(k)) for k in ("total_mcap", "float_mcap", "pe_ttm", "pe_pct", "pb_mrq", "pb_pct")},
        "gd_plans": b2.get("plans") or [], "north": b2.get("north"), "eps_forecast": b2.get("forecast"), "perf": b2.get("perf"), "rzrq": b2.get("rzrq") or [], "perf_q": b2.get("perf_q"), "gdhs": b2.get("gdhs"),
    }
    if b2.get("errors"):
        out["source"] += "(B2部分降级:%s)" % ",".join(str(e) for e in b2["errors"])
    if out["ipo_date"]:
        try:
            out["is_new"] = (datetime.now().date() - datetime.strptime(out["ipo_date"], "%Y-%m-%d").date()).days <= 365
        except ValueError:
            out["is_new"] = None
    b1_ok = any(b1.get(k) is not None for k in ("ipo_date", "holders", "main_net_today"))
    if cache_name and not b2.get("errors") and b1_ok:
        _C._disk_write(ctx, cache_name, 1, cache_d8, out)
    return out

def build_f10_quick(ctx: Any, ts_code: str) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {"ok": True, "code": str(spec.get("code") or ts_code), "global_index": True, "val": {}, "fetched_at": None}
    code = _C._req_ts(ctx, ts_code)
    out: Dict[str, Any] = {"ok": True, "code": code, "val": {}, "fetched_at": None}
    if not _C._is_broad_index(ctx, code):
        res, _ = _f10_dispatch(ctx, _C._glb(ctx, code), "f10_valuation_only", "kline.f10_valuation_only")
        if isinstance(res, dict):
            out.update(val=dict(res.get("val") or {}), fetched_at=res.get("fetched_at"))
    return out
