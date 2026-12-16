# -*- coding: utf-8 -*-
"""kline 知行主力持仓（紫线 · L2 60 日主动净流比）只读后端模块。"""
from __future__ import annotations

import threading
from typing import Any, Dict, List, Optional, Tuple
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_IX = load_sibling_module(__file__, __package__ or "", "kline", "index_bars")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")

TIANYAN_RECORDS_MIN, TIANYAN_RECORDS_MAX, TIANYAN_WINDOW = 700, 1400, 60
_TY_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_TY_MEMO_LOCK, _TY_MEMO_MAX = threading.Lock(), 128
_TY_TTL_INTRADAY_S, _TY_TTL_POSTCLOSE_S = 30.0, 1800.0

def _empty_payload(code: str, reason: str, cah_source: str = "unsupported") -> Dict[str, Any]:
    return {
        "code": code, "available": False, "reason": reason, "window": TIANYAN_WINDOW,
        "dates": [], "values": [], "daily_ratio": [], "cah_source": cah_source,
        "intraday_patched": False, "intraday_dates": [], "asof_date": None,
    }

def _round_list(arr: Any, nd: int) -> List[Optional[float]]:
    return [None if v is None else round(float(v), nd) for v in arr] if isinstance(arr, (list, tuple)) else []

def _sim_cutoff8(ctx: Any) -> str:
    sim_ctx = _C._sim_context(ctx)
    raw = getattr(sim_ctx, "daily_watermark", None) or getattr(sim_ctx, "as_of_date", None) or ""
    d8 = "".join(ch for ch in str(raw) if ch.isdigit())[:8]
    return d8 if len(d8) == 8 else ""

def build_tianyan(ctx: Any, ts_code: str, records: int = TIANYAN_RECORDS_MIN, refresh: bool = False) -> Dict[str, Any]:
    raw = str(ts_code or "").strip().upper()
    if not raw or _GB.is_global_kline_code(ctx, raw) or _IX.is_index_kline_code(raw):
        return _empty_payload(raw, "unsupported")
    code = _C._to_ts(ctx, raw)
    if not code or code.endswith(".BJ") or _LD._is_index_like(code) or _C._is_broad_index(ctx, code):
        return _empty_payload(code or raw, "unsupported")

    try:
        rec_n = max(TIANYAN_RECORDS_MIN, min(TIANYAN_RECORDS_MAX, int(records)))
    except (TypeError, ValueError):
        rec_n = TIANYAN_RECORDS_MIN

    q = getattr(ctx, "quotes", None)
    in_replay = _C._is_sim_replay(ctx)
    postclose = _C._is_postclose(ctx) and (not in_replay)
    day_tag = _C._cache_date8(ctx) if postclose else ""
    memo_key = (id(ctx), id(q), code, rec_n, _C._sim_scope(ctx, "daily"), day_tag)
    if not refresh and (hit := _D._memo_get(_TY_MEMO, _TY_MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit

    try:
        lib = ctx.lib("zhixing_tianyan")
    except Exception as exc:  # noqa: BLE001
        return _empty_payload(code, f"lib_unavailable:{type(exc).__name__}", cah_source="none")

    def _fetch_intraday(mkt: str, code6: str) -> List[Any]:
        if in_replay or q is None or not callable(caller := getattr(q, "call", None)):
            return []
        try:
            return list(getattr(caller("money_flow.daily", f"{mkt}{code6}"), "records", ()) or ())
        except Exception:  # noqa: BLE001
            return []

    kwargs: Dict[str, Any] = {"window": TIANYAN_WINDOW, "variant": "orig", "records": rec_n, "include_intraday": not in_replay, "fetch_intraday_fn": _fetch_intraday}
    if postclose and day_tag:
        kwargs["expected8"] = day_tag
    try:
        raw_out = lib.build_main_position(code, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _empty_payload(code, f"fetch_failed:{type(exc).__name__}", cah_source="none")
    if not isinstance(raw_out, dict):
        return _empty_payload(code, "invalid_lib_output", cah_source="none")

    dates = [str(d)[:8] for d in (raw_out.get("dates") or [])]
    values, ratios = _round_list(raw_out.get("values"), 4), _round_list(raw_out.get("daily_ratio"), 6)
    n = min(len(dates), len(values), len(ratios))
    dates, values, ratios = dates[:n], values[:n], ratios[:n]
    intraday_dates = [str(d)[:8] for d in (raw_out.get("intraday_dates") or [])]
    intraday_patched = bool(raw_out.get("intraday_patched"))

    if in_replay:
        if cutoff8 := _sim_cutoff8(ctx):
            keep = [i for i, d in enumerate(dates) if d <= cutoff8]
            dates, values, ratios = [dates[i] for i in keep], [values[i] for i in keep], [ratios[i] for i in keep]
        intraday_patched, intraday_dates = False, []

    cah_src = str(raw_out.get("cah_source") or "none")
    available = any(v is not None for v in values)
    payload: Dict[str, Any] = {
        "code": code, "available": available, "reason": "" if available else f"no_l2({cah_src})",
        "window": int(raw_out.get("window") or TIANYAN_WINDOW), "dates": dates, "values": values,
        "daily_ratio": ratios, "cah_source": cah_src, "intraday_patched": intraday_patched,
        "intraday_dates": intraday_dates, "asof_date": dates[-1] if dates else None,
    }
    if available:
        ttl = _TY_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _TY_TTL_INTRADAY_S
        _D._memo_put(_TY_MEMO, _TY_MEMO_LOCK, _TY_MEMO_MAX, memo_key, ctx, q, payload, ttl)
    return payload
