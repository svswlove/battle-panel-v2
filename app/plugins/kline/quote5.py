# -*- coding: utf-8 -*-
"""kline 五档盘口、筹码峰与逐笔压缩模块（plugin 与 root 路径共用）。"""
from __future__ import annotations

import copy
import threading
import time
import weakref
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_I = load_sibling_module(__file__, __package__ or "", "kline", "intraday")
_f = _C._f
_qs = _C._qs
_glb = _C._glb
_to_ts = _C._to_ts
_glb_to_ts = _C._glb_to_ts
_now_str = _C._now_str
_slots = _C._slots
QUOTE5_MAX_LEVELS = _C.QUOTE5_MAX_LEVELS
QUOTE5_TICKS = _C.QUOTE5_TICKS

_Q5_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_Q5_MEMO_LOCK = threading.Lock()
_Q5_MEMO_MAX = 128
_Q5_POSTCLOSE_TTL_S = 1800.0


def _weak(obj: Any) -> Any:
    if obj is None:
        return None
    try:
        return weakref.ref(obj)
    except TypeError:
        return None


def _same_obj(ref: Any, obj: Any) -> bool:
    return ref is None or ref() is obj


def _q5_memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]:
    now_mono = time.monotonic()
    with _Q5_MEMO_LOCK:
        hit = _Q5_MEMO.get(key)
        if hit is not None:
            if now_mono < hit[0] and _same_obj(hit[2], ctx) and _same_obj(hit[3], q):
                return copy.deepcopy(hit[4])
            _Q5_MEMO.pop(key, None)
    return None


def _q5_memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any]) -> None:
    ts_now = time.monotonic()
    snap = copy.deepcopy(payload)
    with _Q5_MEMO_LOCK:
        if key not in _Q5_MEMO and len(_Q5_MEMO) >= _Q5_MEMO_MAX:
            expired = [
                k for k, v in _Q5_MEMO.items()
                if ts_now >= v[0]
                or (v[2] is not None and v[2]() is None)
                or (v[3] is not None and v[3]() is None)
            ]
            for k in expired:
                _Q5_MEMO.pop(k, None)
            if len(_Q5_MEMO) >= _Q5_MEMO_MAX:
                oldest = min(_Q5_MEMO, key=lambda k: _Q5_MEMO[k][1])
                _Q5_MEMO.pop(oldest, None)
        _Q5_MEMO[key] = (ts_now + _Q5_POSTCLOSE_TTL_S, ts_now, _weak(ctx), _weak(q), snap)


def _fmt_hhmmss(raw: Any) -> Optional[str]:
    """eltdx `update_time_raw` → `'HH:MM:SS'`；非法 → None。"""
    try:
        v = int(raw)
    except (TypeError, ValueError):
        return None
    if v <= 0:
        return None
    hh, rem = divmod(v, 10000)
    mm, ss = divmod(rem, 100)
    if hh > 23 or mm > 59 or ss > 59:
        return None
    return "%02d:%02d:%02d" % (hh, mm, ss)


def _elapsed_minutes(hm: str) -> Optional[int]:
    """`'HH:MM'` → 当日已开市分钟数（午休不计；9:30 前=0，收盘封顶 240）。"""
    try:
        hh, mm = int(hm[0:2]), int(hm[3:5])
    except (TypeError, ValueError, IndexError):
        return None
    t = hh * 60 + mm
    if t < 9 * 60 + 30:
        return 0
    m = min(t - (9 * 60 + 30), 120)
    if t >= 13 * 60:
        m += min(t - 13 * 60, 120)
    return max(1, m)


def _ticks(ctx: Any, glb: str) -> List[Any]:
    q = _qs(ctx)
    try:
        return list(q.today_ticks(glb))
    except Exception:  # noqa: BLE001
        return []


def _recent_ticks(ticks: List[Any], count: int) -> List[Dict[str, Any]]:
    """最近成交（新→旧）：`{t, price, vol, side, n}`。"""
    rows: List[Dict[str, Any]] = []
    for tk in ticks[-count:][::-1]:
        price = _f(getattr(tk, "price", None))
        if price is None:
            continue
        try:
            rows.append({
                "t": str(getattr(tk, "time_label", "") or ""),
                "price": round(price, 3),
                "vol": int(getattr(tk, "volume", 0) or 0),
                "side": str(getattr(tk, "side", "") or ""),
                "n": int(getattr(tk, "order_count", 0) or 0),
            })
        except (TypeError, ValueError):
            continue
    return rows


def _pre_close_limit(ctx: Any, glb: str, aux: Dict[str, Any]) -> Dict[str, Any]:
    pre = None
    try:
        rec = _qs(ctx).depth(glb)
        if rec is not None:
            pre = _f(getattr(rec, "last_close_price", None))
    except Exception:  # noqa: BLE001
        pre = None
    return {
        "pre_close": round(pre, 3) if pre else None,
        "limit_up": round(float(aux["limit_up"]), 3) if aux.get("limit_up") else None,
        "limit_down": round(float(aux["limit_down"]), 3) if aux.get("limit_down") else None,
    }


def _resolve_code_and_glb(ctx: Any, ts_code: str, *, plugin_mode: bool) -> Tuple[str, str]:
    if plugin_mode:
        glb = _glb(ctx, ts_code)
        return ts_code, glb
    code = _to_ts(ctx, ts_code)
    if not code:
        raise HTTPException(status_code=400,
                            detail="非法 ts_code：%r（需 6 位代码.SH/SZ/BJ）" % (ts_code,))
    return code, _glb(ctx, code)


def build_quote5(ctx: Any, ts_code: str, *, include_ok: bool = False) -> Dict[str, Any]:
    """五档盘口（plugin 版含 `ok` 字段，root 版不含 `ok` 字段）。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_quote5(ctx, ts_code, include_ok=include_ok)
    code, glb = _resolve_code_and_glb(ctx, ts_code, plugin_mode=include_ok)
    q = _qs(ctx)
    in_replay = _C._is_sim_replay(ctx)
    sim_scope = _C._sim_scope(ctx, "stream")
    postclose = _C._is_postclose(ctx) and (not in_replay)
    cache_d8 = _C._cache_date8(ctx)
    mode_tag = "p" if include_ok else "r"
    memo_key = (id(ctx), id(q), mode_tag, glb, cache_d8, sim_scope)
    cache_name = "quote5_%s_%s_%s" % (mode_tag, glb, cache_d8) if postclose else ""
    if postclose:
        hit_mem = _q5_memo_get(memo_key, ctx, q)
        if hit_mem is not None:
            return hit_mem
        try:
            hit_disk = ctx.cache_read(cache_name)
        except Exception:  # noqa: BLE001
            hit_disk = None
        if isinstance(hit_disk, dict) and hit_disk.get("v") == 1 and hit_disk.get("date8") == cache_d8:
            cached = hit_disk.get("payload")
            if (isinstance(cached, dict) and cached.get("last") is not None
                    and bool(cached.get("asks") or cached.get("bids"))):
                _q5_memo_put(memo_key, ctx, q, cached)
                return copy.deepcopy(cached)
    aux = q.stock_aux(glb) or {}
    rec = q.depth(glb)
    out: Dict[str, Any] = {
        "code": code, "last": None, "pre_close": None, "change": None,
        "change_pct": None, "high": None, "low": None,
        "limit_up": round(float(aux["limit_up"]), 3) if aux.get("limit_up") else None,
        "limit_down": round(float(aux["limit_down"]), 3) if aux.get("limit_down") else None,
        "quote_time": None, "asks": [], "bids": [],
        "stats": {"now_vol": None, "total_vol": None, "outer": None, "inner": None,
                  "turnover": None, "vol_ratio": None},
        "ticks": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:depth(0x0547)+ticks(0x0fc5)",
    }
    if include_ok:
        out["ok"] = rec is not None
    if rec is None:
        return out

    for field, attr in (("last", "last_price"), ("pre_close", "last_close_price"),
                        ("high", "high_price"), ("low", "low_price")):
        val = _f(getattr(rec, attr, None))
        if val and val > 0:
            out[field] = round(val, 3)
    if out["last"] is not None and out["pre_close"]:
        ch = out["last"] - out["pre_close"]
        out["change"] = round(ch, 3)
        out["change_pct"] = round(ch / out["pre_close"] * 100, 3)
    out["quote_time"] = _fmt_hhmmss(getattr(rec, "update_time_raw", None))

    for side, levels in (("bids", getattr(rec, "buy_levels", ()) or ()),
                         ("asks", getattr(rec, "sell_levels", ()) or ())):
        for lv in list(levels)[:QUOTE5_MAX_LEVELS]:
            price = _f(getattr(lv, "price", None))
            if price is None or price <= 0:
                continue
            try:
                vol = int(getattr(lv, "volume", 0) or 0)
            except (TypeError, ValueError):
                vol = 0
            out[side].append({"price": round(price, 3), "vol": vol})

    try:
        total = int(getattr(rec, "total_hand", 0) or 0)
        now_vol = int(getattr(rec, "current_hand", 0) or 0)
        outer = int(getattr(rec, "outer_disc", 0) or 0)
        inner = int(getattr(rec, "inside_dish", 0) or 0)
    except (TypeError, ValueError):
        total = now_vol = outer = inner = 0
    st = out["stats"]
    st["total_vol"] = total or None
    st["now_vol"] = now_vol or None
    st["outer"] = outer or None
    st["inner"] = inner or None
    circ = aux.get("circ")
    if circ and total:
        st["turnover"] = round(total * 10000.0 / float(circ), 2)
    avg5 = aux.get("avg5")
    em = _elapsed_minutes(out["quote_time"] or "")
    if avg5 and float(avg5) > 0 and total and em:
        st["vol_ratio"] = round((total / float(em)) / (float(avg5) / 240.0), 3)

    raw_ticks = q.today_ticks(glb) if include_ok else _ticks(ctx, glb)
    out["ticks"] = _recent_ticks(list(raw_ticks), QUOTE5_TICKS)
    if postclose and cache_name and out["last"] is not None and (out["asks"] or out["bids"]):
        _q5_memo_put(memo_key, ctx, q, out)
        try:
            ctx.cache_write(cache_name, {"v": 1, "date8": cache_d8, "payload": out})
        except Exception:  # noqa: BLE001
            pass
    return out


def build_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None,
                         *, plugin_mode: bool = False) -> Dict[str, Any]:
    """价位成交量分布（筹码峰）：只计真实成交，同价合并，升序。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_volume_profile(ctx, ts_code, until=until, plugin_mode=plugin_mode)
    code, glb = _resolve_code_and_glb(ctx, ts_code, plugin_mode=plugin_mode)
    q = _qs(ctx)
    hm: Optional[str] = None
    if until:
        digits = "".join(ch for ch in str(until) if ch.isdigit())
        if len(digits) >= 4:
            hm = "%s:%s" % (digits[0:2], digits[2:4])

    ticks = q.today_ticks(glb) if plugin_mode else _ticks(ctx, glb)
    buckets: Dict[float, int] = {}
    total = 0
    for tk in ticks:
        if getattr(tk, "event_kind", "trade") != "trade":
            continue
        if hm and str(getattr(tk, "time_label", "") or "") > hm:
            continue
        price = _f(getattr(tk, "price", None))
        try:
            vol = int(getattr(tk, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price is None or price <= 0 or vol <= 0:
            continue
        p = round(price, 3)
        buckets[p] = buckets.get(p, 0) + vol
        total += vol

    rows = [{"p": p, "v": v} for p, v in sorted(buckets.items())]
    aux = q.stock_aux(glb) or {}
    if plugin_mode:
        pre_close = _I._intraday_prev_close(ctx, glb)
        return {
            "code": code, "ok": bool(rows), "buckets": rows,
            "max_v": max((r["v"] for r in rows), default=0), "total_v": total,
            "pre_close": pre_close,
            "limit_up": round(float(aux["limit_up"]), 3) if aux.get("limit_up") else None,
            "limit_down": round(float(aux["limit_down"]), 3) if aux.get("limit_down") else None,
            "until": hm, "asof": _C._sim_now_str(ctx), "source": "eltdx:ticks(0x0fc5)",
        }
    auxd = _pre_close_limit(ctx, glb, aux)
    return {
        "code": code, "buckets": rows,
        "max_v": max((r["v"] for r in rows), default=0), "total_v": total,
        "pre_close": auxd["pre_close"], "limit_up": auxd["limit_up"],
        "limit_down": auxd["limit_down"], "asof": _C._sim_now_str(ctx),
        "source": "eltdx:ticks(0x0fc5)",
    }


def build_volume_ticks(ctx: Any, ts_code: str, *, plugin_mode: bool = False) -> Dict[str, Any]:
    """逐笔压缩：`rows=[[minute_idx, price_milli, vol]]`。"""
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_volume_ticks(ctx, ts_code, plugin_mode=plugin_mode)
    if plugin_mode:
        glb = _glb(ctx, ts_code)
        code = _glb_to_ts(glb)
    else:
        code, glb = _resolve_code_and_glb(ctx, ts_code, plugin_mode=False)
    q = _qs(ctx)
    try:
        aux = q.stock_aux(glb) or {}
    except Exception:  # noqa: BLE001
        aux = {}
    auxd = _pre_close_limit(ctx, glb, aux)
    out: Dict[str, Any] = {
        "code": code, "pre_close": auxd["pre_close"],
        "limit_up": auxd["limit_up"], "limit_down": auxd["limit_down"],
        "rows": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:ticks(0x0fc5)",
    }
    slots = _slots()
    idx = {hhmm: i for i, hhmm in enumerate(slots)}
    for _pre in ("09:25", "09:26", "09:27", "09:28", "09:29"):
        idx.setdefault(_pre, 0)
    idx.setdefault("13:00", idx.get("13:01", 121))
    rows: Dict[Tuple[int, int], int] = {}
    for tk in _ticks(ctx, glb):
        if getattr(tk, "event_kind", "trade") != "trade":
            continue
        i = idx.get(str(getattr(tk, "time_label", "") or ""))
        if i is None:
            continue
        price = _f(getattr(tk, "price", None))
        try:
            v = int(getattr(tk, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price is None or price <= 0 or v <= 0:
            continue
        pm = int(round(price * 1000))
        if pm <= 0:
            continue
        rows[(i, pm)] = rows.get((i, pm), 0) + v
    out["rows"] = [[i, pm, v] for (i, pm), v in sorted(rows.items())]
    return out
