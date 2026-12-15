# -*- coding: utf-8 -*-
"""kline 知行主力持仓（紫线 · L2 60 日主动净流比）只读后端模块。

数据口径唯一源：`ctx.lib("zhixing_tianyan")`（`夏天-activity/工具/zhixing_tianyan.py`），
组合 7709 `.cah` 长历史 + `ctx.quotes.call("money_flow.daily", glb)` 盘中当日无缝拼接。
回放态（`sim_replay`）严禁触碰实盘盘中接口，并按回放水位线严格截断未来日期。
"""
from __future__ import annotations

import copy
import threading
import time
import weakref
from typing import Any, Dict, List, Optional, Tuple

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_IX = load_sibling_module(__file__, __package__ or "", "kline", "index_bars")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")

TIANYAN_RECORDS_MIN = 700
TIANYAN_RECORDS_MAX = 1400
TIANYAN_WINDOW = 60

_TY_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_TY_MEMO_LOCK = threading.Lock()
_TY_MEMO_MAX = 128
_TY_TTL_INTRADAY_S = 30.0
_TY_TTL_POSTCLOSE_S = 1800.0


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_m = time.monotonic()
    with _TY_MEMO_LOCK:
        hit = _TY_MEMO.get(key)
        if hit is not None:
            if now_m < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _TY_MEMO.pop(key, None)
    return None


def _memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    if not payload.get("available"):
        return
    ttl = _TY_TTL_POSTCLOSE_S if _C._is_postclose(ctx) else _TY_TTL_INTRADAY_S
    now_m = time.monotonic()
    snap = copy.deepcopy(payload)
    with _TY_MEMO_LOCK:
        if key not in _TY_MEMO and len(_TY_MEMO) >= _TY_MEMO_MAX:
            expired = [
                k for k, v in _TY_MEMO.items()
                if now_m >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _TY_MEMO.pop(k, None)
            if len(_TY_MEMO) >= _TY_MEMO_MAX:
                oldest = min(_TY_MEMO, key=lambda k: _TY_MEMO[k][1])
                _TY_MEMO.pop(oldest, None)
        _TY_MEMO[key] = (now_m + ttl, now_m, _weak(ctx), _weak(q), snap)


def _empty_payload(code: str, reason: str, cah_source: str = "unsupported") -> Dict[str, Any]:
    return {
        "code": code,
        "available": False,
        "reason": reason,
        "window": TIANYAN_WINDOW,
        "dates": [],
        "values": [],
        "daily_ratio": [],
        "cah_source": cah_source,
        "intraday_patched": False,
        "intraday_dates": [],
        "asof_date": None,
    }


def _round_list(arr: Any, nd: int) -> List[Optional[float]]:
    if not isinstance(arr, (list, tuple)):
        return []
    out: List[Optional[float]] = []
    for v in arr:
        out.append(None if v is None else round(float(v), nd))
    return out


def _sim_cutoff8(ctx: Any) -> str:
    sim_ctx = _C._sim_context(ctx)
    raw = getattr(sim_ctx, "daily_watermark", None) or getattr(sim_ctx, "as_of_date", None) or ""
    d8 = "".join(ch for ch in str(raw) if ch.isdigit())[:8]
    return d8 if len(d8) == 8 else ""


def build_tianyan(
    ctx: Any,
    ts_code: str,
    records: int = TIANYAN_RECORDS_MIN,
    refresh: bool = False,
) -> Dict[str, Any]:
    """返回沪深个股/ETF 的知行主力持仓（L2 紫线）时间序列；不支持标的返回 available=False。"""
    raw = str(ts_code or "").strip().upper()
    if not raw or _GB.is_global_kline_code(ctx, raw) or _IX.is_index_kline_code(raw):
        return _empty_payload(raw, "unsupported")
    code = _C._to_ts(ctx, raw)
    if not code or code.endswith(".BJ") or _LD._is_index_like(code) or _C._is_broad_index(ctx, code):
        return _empty_payload(code or raw, "unsupported")

    try:
        rec_n = int(records)
    except (TypeError, ValueError):
        rec_n = TIANYAN_RECORDS_MIN
    rec_n = max(TIANYAN_RECORDS_MIN, min(TIANYAN_RECORDS_MAX, rec_n))

    q = getattr(ctx, "quotes", None)
    in_replay = _C._is_sim_replay(ctx)
    postclose = _C._is_postclose(ctx) and (not in_replay)
    day_tag = _C._cache_date8(ctx) if postclose else ""
    sim_scope = _C._sim_scope(ctx, "daily")
    memo_key = (id(ctx), id(q), code, rec_n, sim_scope, day_tag)
    if not refresh:
        hit = _memo_get(memo_key, ctx, q)
        if hit is not None:
            return hit

    try:
        lib = ctx.lib("zhixing_tianyan")
    except Exception as exc:  # noqa: BLE001
        return _empty_payload(code, f"lib_unavailable:{type(exc).__name__}", cah_source="none")

    def _fetch_intraday(mkt: str, code6: str) -> List[Any]:
        if in_replay or q is None:
            return []
        caller = getattr(q, "call", None)
        if not callable(caller):
            return []
        try:
            blk = caller("money_flow.daily", f"{mkt}{code6}")
            return list(getattr(blk, "records", ()) or ())
        except Exception:  # noqa: BLE001
            return []

    kwargs: Dict[str, Any] = {
        "window": TIANYAN_WINDOW,
        "variant": "orig",
        "records": rec_n,
        "include_intraday": not in_replay,
        "fetch_intraday_fn": _fetch_intraday,
    }
    if postclose and day_tag:
        kwargs["expected8"] = day_tag

    try:
        raw_out = lib.build_main_position(code, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return _empty_payload(code, f"fetch_failed:{type(exc).__name__}", cah_source="none")

    if not isinstance(raw_out, dict):
        return _empty_payload(code, "invalid_lib_output", cah_source="none")

    dates = [str(d)[:8] for d in (raw_out.get("dates") or [])]
    values = _round_list(raw_out.get("values"), 4)
    ratios = _round_list(raw_out.get("daily_ratio"), 6)
    n = min(len(dates), len(values), len(ratios))
    dates, values, ratios = dates[:n], values[:n], ratios[:n]
    intraday_dates = [str(d)[:8] for d in (raw_out.get("intraday_dates") or [])]
    intraday_patched = bool(raw_out.get("intraday_patched"))

    if in_replay:
        cutoff8 = _sim_cutoff8(ctx)
        if cutoff8:
            keep = [i for i, d in enumerate(dates) if d <= cutoff8]
            dates = [dates[i] for i in keep]
            values = [values[i] for i in keep]
            ratios = [ratios[i] for i in keep]
        intraday_patched = False
        intraday_dates = []

    cah_src = str(raw_out.get("cah_source") or "none")
    available = any(v is not None for v in values)
    payload: Dict[str, Any] = {
        "code": code,
        "available": available,
        "reason": "" if available else f"no_l2({cah_src})",
        "window": int(raw_out.get("window") or TIANYAN_WINDOW),
        "dates": dates,
        "values": values,
        "daily_ratio": ratios,
        "cah_source": cah_src,
        "intraday_patched": intraday_patched,
        "intraday_dates": intraday_dates,
        "asof_date": dates[-1] if dates else None,
    }
    _memo_put(memo_key, ctx, q, payload)
    return payload
