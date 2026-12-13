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
_f = _C._f
_qs = _C._qs
_glb = _C._glb
_to_ts = _C._to_ts
_now_str = _C._now_str
_is_broad_index = _C._is_broad_index

_F10_SKELETON = {
    "code": None, "asof": None, "source": None, "sector": None,
    "ipo_date": None, "is_new": None, "total_mcap": None, "float_mcap": None,
    "pe_ttm": None, "pe_pct": None, "pb_mrq": None, "pb_pct": None,
    "holders": None, "holder_report": None,
    "main_net_today": None, "main_ratio_today": None, "main_net_5d": None,
    "gd_plans": [],
    "north": {"date": None, "ratio": None, "chg_pct": None},
    "eps_forecast": {"year": None, "eps": None, "org_count": None},
    "perf": {"years": [], "revenue": [], "net": [], "yoy_rev": [], "yoy_net": []},
    "rzrq": [],
    "perf_q": {
        "periods": [], "count": None,
        "years": {str(y): {"sum": None, "count": None} for y in range(2026, 2019, -1)},
    },
    "gdhs": {"periods": [], "count": None},
}


def _f10_date_str(v: Any) -> Optional[str]:
    if v is None or v == "":
        return None
    d = "".join(ch for ch in str(v)[:10] if ch.isdigit())
    return "%s-%s-%s" % (d[:4], d[4:6], d[6:8]) if len(d) == 8 else (str(v)[:10] or None)


def _f10_b1(ctx: Any, glb: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "main_net_today": None, "main_ratio_today": None,
        "main_net_5d": None, "holders": None, "holder_report": None, "ipo_date": None,
    }
    q = _qs(ctx)
    flow_fn = getattr(q, "f10_b1_flow", None)
    if callable(flow_fn):
        out.update(flow_fn(glb) or {})
    else:
        mf = q.call("money_flow.daily", glb)
        recs = list(getattr(mf, "records", None) or ())
        if recs:
            mn, mr = _f(getattr(recs[0], "main_net", None)), _f(getattr(recs[0], "main_ratio", None))
            if mn is not None:
                out["main_net_today"] = round(mn, 2)
            if mr is not None:
                out["main_ratio_today"] = round(mr, 4)
            five = [v for v in (_f(getattr(r, "main_net", None)) for r in recs[:5]) if v is not None]
            if five:
                out["main_net_5d"] = round(sum(five), 2)

    fb_fn = getattr(q, "f10_b1_finance", None)
    if callable(fb_fn):
        fin = fb_fn(glb) or {}
        if fin.get("holders") is not None:
            out["holders"] = int(fin["holders"])
        out["holder_report"] = fin.get("holder_report")
        out["ipo_date"] = fin.get("ipo_date")
    else:
        fb = q.call("corporate.finance_batch", [glb])
        fbrecs = list(getattr(fb, "records", None) or ())
        if fbrecs:
            r0 = fbrecs[0]
            hd = _f(getattr(r0, "gu_dong_ren_shu_raw_float", None))
            if hd is not None:
                out["holders"] = int(round(hd))
            out["holder_report"] = _f10_date_str(getattr(r0, "updated_date", None))
            out["ipo_date"] = _f10_date_str(getattr(r0, "ipo_date", None))
    return out


def _f10_b2(ctx: Any, glb: str, force: bool = False) -> Dict[str, Any]:
    empty: Dict[str, Any] = {
        "val": {}, "plans": [], "north": None, "forecast": None,
        "sector": None, "perf": None, "rzrq": [], "perf_q": None,
        "gdhs": None, "source": None, "errors": [], "fetched_at": None,
    }
    q = _qs(ctx)
    fn = getattr(q, "f10_brief", None)
    hook = _get_hook("kline.f10_brief")
    has_transport = callable(getattr(q, "f10_call", None)) or callable(getattr(q, "_f10_call", None))
    if not callable(fn) and not (callable(hook) and has_transport):
        empty["errors"] = ["facade_missing"]
        return empty
    try:
        res = (fn(glb, force=force) if force else fn(glb)) if callable(fn) else hook(ctx, glb, force=force)
    except Exception as exc:  # noqa: BLE001
        empty["errors"] = ["%s: %s" % (type(exc).__name__, exc)]
        return empty
    if not isinstance(res, dict):
        empty["errors"] = ["bad_payload"]
        return empty
    out = dict(empty)
    out.update({k: res.get(k, v) for k, v in empty.items() if k != "errors"})
    out["errors"] = list(res.get("errors") or [])
    return out


def build_f10_brief(ctx: Any, ts_code: str, force: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        out = copy.deepcopy(_F10_SKELETON)
        out.update({
            "code": str(spec.get("code") or ts_code),
            "name": str(spec.get("name") or ""),
            "global_index": True,
            "asof": _now_str(),
            "source": "global_index(no stock fundamentals)",
        })
        return out
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400, detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    if _is_broad_index(ctx, code):
        out = copy.deepcopy(_F10_SKELETON)
        out.update({"code": code, "asof": _now_str(), "source": "broad_index(no stock fundamentals)"})
        return out
    glb = _glb(ctx, code)
    b1 = _f10_b1(ctx, glb)
    b2 = _f10_b2(ctx, glb, force=force)
    val = b2.get("val") or {}
    out: Dict[str, Any] = copy.deepcopy(_F10_SKELETON)
    out.update({
        "code": code, "asof": _now_str(), "fetched_at": b2.get("fetched_at"),
        "source": "eltdx:f10(200191)+eltdx:socket(0x0ffc)",
        "ipo_date": b1.get("ipo_date"), "holders": b1.get("holders"),
        "holder_report": b1.get("holder_report"),
        "main_net_today": b1.get("main_net_today"),
        "main_ratio_today": b1.get("main_ratio_today"),
        "main_net_5d": b1.get("main_net_5d"),
        "sector": b2.get("sector"),
        "total_mcap": _f(val.get("total_mcap")), "float_mcap": _f(val.get("float_mcap")),
        "pe_ttm": _f(val.get("pe_ttm")), "pe_pct": _f(val.get("pe_pct")),
        "pb_mrq": _f(val.get("pb_mrq")), "pb_pct": _f(val.get("pb_pct")),
        "gd_plans": b2.get("plans") or [], "north": b2.get("north"),
        "eps_forecast": b2.get("forecast"), "perf": b2.get("perf"),
        "rzrq": b2.get("rzrq") or [], "perf_q": b2.get("perf_q"), "gdhs": b2.get("gdhs"),
    })
    if b2.get("errors"):
        out["source"] = out["source"] + "(B2部分降级:%s)" % ",".join(str(e) for e in b2["errors"])
    ipo = out["ipo_date"]
    if ipo:
        try:
            d = datetime.strptime(ipo, "%Y-%m-%d").date()
            out["is_new"] = (datetime.now().date() - d).days <= 365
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
    if _is_broad_index(ctx, code):
        return {"ok": True, "code": code, "val": {}, "fetched_at": None}
    glb = _glb(ctx, code)
    out: Dict[str, Any] = {"ok": True, "code": code, "val": {}, "fetched_at": None}
    try:
        fn = getattr(ctx.quotes, "f10_valuation_only", None)
        hook = _get_hook("kline.f10_valuation_only")
        has_transport = callable(getattr(ctx.quotes, "f10_call", None)) or callable(getattr(ctx.quotes, "_f10_call", None))
        if callable(fn):
            res = fn(glb)
        elif callable(hook) and has_transport:
            res = hook(ctx, glb)
        else:
            return out
        if isinstance(res, dict):
            out["val"] = dict(res.get("val") or {})
            out["fetched_at"] = res.get("fetched_at")
    except Exception:  # noqa: BLE001
        pass
    return out
