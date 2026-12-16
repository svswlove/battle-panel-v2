# -*- coding: utf-8 -*-
"""kline 五档盘口、筹码峰与逐笔压缩模块（plugin 与 root 路径共用）。"""
from __future__ import annotations

import copy
import threading
from typing import Any, Dict, Iterator, List, Optional, Tuple
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_I = load_sibling_module(__file__, __package__ or "", "kline", "intraday")
_Q5_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_Q5_MEMO_LOCK, _Q5_MEMO_MAX, _Q5_POSTCLOSE_TTL_S = threading.Lock(), 128, 1800.0

def _fmt_hhmmss(raw: Any) -> Optional[str]:
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    hh, rem = divmod(v, 10000)
    mm, ss = divmod(rem, 100)
    return "%02d:%02d:%02d" % (hh, mm, ss) if (v > 0 and hh <= 23 and mm <= 59 and ss <= 59) else None
def _elapsed_minutes(hm: str) -> Optional[int]:
    try:
        t = int(hm[0:2]) * 60 + int(hm[3:5])
    except (TypeError, ValueError, IndexError):
        return None
    return 0 if t < 570 else max(1, min(t - 570, 120) + (min(t - 780, 120) if t >= 780 else 0))
def _ticks(ctx: Any, glb: str) -> List[Any]:
    return list(_C._safe_call(_C._qs(ctx), "today_ticks", glb) or [])

def _iter_trade_ticks(ticks: List[Any]) -> Iterator[Tuple[str, float, int]]:
    for tk in ticks:
        if getattr(tk, "event_kind", "trade") != "trade":
            continue
        price = _C._f(getattr(tk, "price", None))
        try:
            vol = int(getattr(tk, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price is not None and price > 0 and vol > 0:
            yield str(getattr(tk, "time_label", "") or ""), price, vol

def _recent_ticks(ticks: List[Any], count: int) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for tk in ticks[-count:][::-1]:
        if (price := _C._f(getattr(tk, "price", None))) is None:
            continue
        try:
            rows.append({"t": str(getattr(tk, "time_label", "") or ""), "price": round(price, 3), "vol": int(getattr(tk, "volume", 0) or 0), "side": str(getattr(tk, "side", "") or ""), "n": int(getattr(tk, "order_count", 0) or 0)})
        except (TypeError, ValueError):
            continue
    return rows

def _limits(aux: Dict[str, Any]) -> Dict[str, Any]:
    return {"limit_up": round(float(aux["limit_up"]), 3) if aux.get("limit_up") else None, "limit_down": round(float(aux["limit_down"]), 3) if aux.get("limit_down") else None}
def _pre_close_limit(ctx: Any, glb: str, aux: Dict[str, Any]) -> Dict[str, Any]:
    rec = _C._safe_call(_C._qs(ctx), "depth", glb)
    pre = _C._f(getattr(rec, "last_close_price", None)) if rec is not None else None
    return {"pre_close": round(pre, 3) if pre else None, **_limits(aux)}
def _resolve_code_and_glb(ctx: Any, ts_code: str, *, plugin_mode: bool) -> Tuple[str, str]:
    code = ts_code if plugin_mode else _C._req_ts(ctx, ts_code)
    return code, _C._glb(ctx, code)

def build_quote5(ctx: Any, ts_code: str, *, include_ok: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_quote5(ctx, ts_code, include_ok=include_ok)
    code, glb = _resolve_code_and_glb(ctx, ts_code, plugin_mode=include_ok)
    q, postclose = _C._qs(ctx), _C._is_postclose(ctx) and (not _C._is_sim_replay(ctx))
    cache_d8, mode_tag = _C._cache_date8(ctx), ("p" if include_ok else "r")
    memo_key = (id(ctx), id(q), mode_tag, glb, cache_d8, _C._sim_scope(ctx, "stream"))
    cache_name = f"quote5_{mode_tag}_{glb}_{cache_d8}" if postclose else ""
    if postclose:
        if (hit_mem := _C._ttl_get(_Q5_MEMO, _Q5_MEMO_LOCK, memo_key, ctx, q)) is not None:
            return hit_mem
        if (cached := _C._disk_read(ctx, cache_name, 1, cache_d8)) and cached.get("last") is not None and (cached.get("asks") or cached.get("bids")):
            _C._ttl_put(_Q5_MEMO, _Q5_MEMO_LOCK, _Q5_MEMO_MAX, memo_key, ctx, q, cached, _Q5_POSTCLOSE_TTL_S)
            return copy.deepcopy(cached)

    aux, rec = (q.stock_aux(glb) or {}), q.depth(glb)
    out: Dict[str, Any] = {
        "code": code, "last": None, "pre_close": None, "change": None, "change_pct": None, "high": None, "low": None,
        **_limits(aux), "quote_time": None, "asks": [], "bids": [],
        "stats": dict.fromkeys(("now_vol", "total_vol", "outer", "inner", "turnover", "vol_ratio"), None),
        "ticks": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:depth(0x0547)+ticks(0x0fc5)",
    }
    if include_ok:
        out["ok"] = rec is not None
    if rec is None:
        return out
    for field, attr in (("last", "last_price"), ("pre_close", "last_close_price"), ("high", "high_price"), ("low", "low_price")):
        if (val := _C._f(getattr(rec, attr, None))) and val > 0:
            out[field] = round(val, 3)
    if out["last"] is not None and out["pre_close"]:
        ch = out["last"] - out["pre_close"]
        out.update(change=round(ch, 3), change_pct=round(ch / out["pre_close"] * 100, 3))
    out["quote_time"] = _fmt_hhmmss(getattr(rec, "update_time_raw", None))
    for side, levels in (("bids", getattr(rec, "buy_levels", ()) or ()), ("asks", getattr(rec, "sell_levels", ()) or ())):
        for lv in list(levels)[:_C.QUOTE5_MAX_LEVELS]:
            if (price := _C._f(getattr(lv, "price", None))) is None or price <= 0:
                continue
            try:
                vol = int(getattr(lv, "volume", 0) or 0)
            except (TypeError, ValueError):
                vol = 0
            out[side].append({"price": round(price, 3), "vol": vol})
    try:
        total, now_vol = int(getattr(rec, "total_hand", 0) or 0), int(getattr(rec, "current_hand", 0) or 0)
        outer, inner = int(getattr(rec, "outer_disc", 0) or 0), int(getattr(rec, "inside_dish", 0) or 0)
    except (TypeError, ValueError):
        total = now_vol = outer = inner = 0
    st = out["stats"]
    st.update(total_vol=total or None, now_vol=now_vol or None, outer=outer or None, inner=inner or None)
    if aux.get("circ") and total:
        st["turnover"] = round(total * 10000.0 / float(aux["circ"]), 2)
    if (avg5 := aux.get("avg5")) and float(avg5) > 0 and total and (em := _elapsed_minutes(out["quote_time"] or "")):
        st["vol_ratio"] = round((total / float(em)) / (float(avg5) / 240.0), 3)
    out["ticks"] = _recent_ticks(list(q.today_ticks(glb) if include_ok else _ticks(ctx, glb)), _C.QUOTE5_TICKS)
    if postclose and cache_name and out["last"] is not None and (out["asks"] or out["bids"]):
        _C._ttl_put(_Q5_MEMO, _Q5_MEMO_LOCK, _Q5_MEMO_MAX, memo_key, ctx, q, out, _Q5_POSTCLOSE_TTL_S)
        _C._disk_write(ctx, cache_name, 1, cache_d8, out)
    return out

def build_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None, *, plugin_mode: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_volume_profile(ctx, ts_code, until=until, plugin_mode=plugin_mode)
    code, glb = _resolve_code_and_glb(ctx, ts_code, plugin_mode=plugin_mode)
    q, digits = _C._qs(ctx), "".join(ch for ch in str(until or "") if ch.isdigit())
    hm = f"{digits[:2]}:{digits[2:4]}" if len(digits) >= 4 else None
    buckets, total = {}, 0
    for tl, price, vol in _iter_trade_ticks(q.today_ticks(glb) if plugin_mode else _ticks(ctx, glb)):
        if not hm or tl <= hm:
            p = round(price, 3)
            buckets[p], total = buckets.get(p, 0) + vol, total + vol
    rows, aux = [{"p": p, "v": v} for p, v in sorted(buckets.items())], (q.stock_aux(glb) or {})
    extra = {"ok": bool(rows), "pre_close": _I._intraday_prev_close(ctx, glb), "until": hm, **_limits(aux)} if plugin_mode else _pre_close_limit(ctx, glb, aux)
    return {"code": code, "buckets": rows, "max_v": max((r["v"] for r in rows), default=0), "total_v": total, "asof": _C._sim_now_str(ctx), "source": "eltdx:ticks(0x0fc5)", **extra}

def build_volume_ticks(ctx: Any, ts_code: str, *, plugin_mode: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_volume_ticks(ctx, ts_code, plugin_mode=plugin_mode)
    glb = _C._glb(ctx, ts_code) if plugin_mode else _C._glb(ctx, _C._req_ts(ctx, ts_code))
    code = _C._glb_to_ts(glb) if plugin_mode else _C._req_ts(ctx, ts_code)
    aux = _C._safe_call(_C._qs(ctx), "stock_aux", glb) or {}
    idx = {hhmm: i for i, hhmm in enumerate(_C._slots())}
    for pre in ("09:25", "09:26", "09:27", "09:28", "09:29"):
        idx.setdefault(pre, 0)
    idx.setdefault("13:00", idx.get("13:01", 121))
    rows: Dict[Tuple[int, int], int] = {}
    for tl, price, v in _iter_trade_ticks(_ticks(ctx, glb)):
        if (i := idx.get(tl)) is not None and (pm := int(round(price * 1000))) > 0:
            rows[(i, pm)] = rows.get((i, pm), 0) + v
    return {"code": code, **_pre_close_limit(ctx, glb, aux), "rows": [[i, pm, v] for (i, pm), v in sorted(rows.items())], "asof": _C._sim_now_str(ctx), "source": "eltdx:ticks(0x0fc5)"}
