# -*- coding: utf-8 -*-
"""kline 外盘指数原生 K 线、分时、盘口与 sparks 子模块（只读，经 ctx.quotes 扩展通道）。"""
from __future__ import annotations

import re, threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_f, _r, _yellow_white = _C._f, _C._r, _C._yellow_white
KLINE_PERIODS, KLINE_LIMIT_DEFAULT, KLINE_LIMIT_MIN, KLINE_LIMIT_MAX = _C.KLINE_PERIODS, _C.KLINE_LIMIT_DEFAULT, _C.KLINE_LIMIT_MIN, _C.KLINE_LIMIT_MAX
YELLOW_WARMUP, INTRADAY_VERSION, INTRADAY_MULTI_DEFAULT_DAYS, INTRADAY_MULTI_MAX_DAYS = _C.YELLOW_WARMUP, _C.INTRADAY_VERSION, _C.INTRADAY_MULTI_DEFAULT_DAYS, _C.INTRADAY_MULTI_MAX_DAYS
MAX_PLUGIN_LIMIT, _BEFORE_MAX_PAGES, _PAGE_DEFAULT_SIZE = 500, 4, 240
_EMPTY_BOARDS: Dict[str, Any] = {k: [] for k in ("industry", "concepts", "industry_detail", "concept_detail", "industry3", "industry3_detail")}

_SPEC_ROWS = (
    ("^IXIC", 12, "A_IXIC", "纳斯达克", ()), ("^GSPC", 12, "A_SPX", "标普500", ()), ("^DJI", 12, "A_DJI", "道琼斯", ()),
    ("^N225", 12, "NK0Y", "日经225", ("C_NQJP",)), ("^KS11", 12, "D_NQKR", "韩国KOSPI", ()), ("NQ=F", 12, "A_NDX", "纳指期货", ()),
    ("^HSI", 27, "HSI", "恒生指数", ()), ("A_IXIC", 12, "A_IXIC", "纳斯达克", ()), ("A_SPX", 12, "A_SPX", "标普500", ()),
    ("A_DJI", 12, "A_DJI", "道琼斯", ()), ("A_NDX", 12, "A_NDX", "纳斯达克100", ()), ("NK0Y", 12, "NK0Y", "日经225", ("C_NQJP",)),
    ("C_NQJP", 12, "C_NQJP", "日经225", ()), ("D_NQKR", 12, "D_NQKR", "韩国KOSPI", ()), ("A_SOX", 12, "A_SOX", "费城半导体", ()),
    ("A_HXC", 12, "A_HXC", "纳斯达克金龙中国", ()), ("CNY0", 12, "CNY0", "富时中国A50", ()), ("B_DAX", 12, "B_DAX", "德国DAX", ()),
    ("HSI", 27, "HSI", "恒生指数", ()), ("HZ5017", 27, "HZ5017", "恒生科技指数", ()),
)
_FALLBACK_SPECS: Dict[str, Dict[str, Any]] = {
    c: {"code": c, "market": m, "ex_code": ex, "fallbacks": fb, "name": nm, "decimals": 2, "kind": "外盘", "is_stock": False}
    for c, m, ex, nm, fb in _SPEC_ROWS
}

_US_RE, _HK_RE, _HK_DAYTIME_MARKETS = re.compile(r"^(?:([A-Z0-9._-]{1,10})\.US|US:([A-Z0-9._-]{1,10}))$"), re.compile(r"^(\d{4,5})\.HK$"), (31, 48, 27)
_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_MEMO_LOCK, _MEMO_MAX = threading.Lock(), 192
_TTL_KLINE_S, _TTL_KLINE_PAGED_S, _TTL_INTRADAY_S, _TTL_INTRADAY_HIST_S, _TTL_QUOTE5_S = 15.0, 60.0, 12.0, 60.0, 12.0

def _memo_get(key: Tuple[Any, ...], ctx: Any, q: Any) -> Optional[Dict[str, Any]]: return _C._ttl_get(_MEMO, _MEMO_LOCK, key, ctx, q)
def _memo_put(key: Tuple[Any, ...], ctx: Any, q: Any, payload: Dict[str, Any], ttl: float) -> None: _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, key, ctx, q, payload, ttl)
def clear_global_cache() -> None:
    with _MEMO_LOCK: _MEMO.clear()

def _unquote_basic(raw: Any) -> str:
    s = str(raw or "").strip()
    if "%" in s:
        for old, new in (("%5E", "^"), ("%5e", "^"), ("%3D", "="), ("%3d", "="), ("%3A", ":"), ("%3a", ":")):
            s = s.replace(old, new)
    return s.strip()

def _fallback_resolve_global(cleaned: str) -> Optional[Dict[str, Any]]:
    u = cleaned.strip().upper()
    if not u: return None
    if u in _FALLBACK_SPECS: return dict(_FALLBACK_SPECS[u])
    if (m_us := _US_RE.match(u)) and not (tk := m_us.group(1) or m_us.group(2)).startswith(".") and any(ch.isalnum() for ch in tk):
        return {"code": f"{tk}.US", "market": 74, "ex_code": tk, "fallbacks": (), "name": tk, "decimals": 2, "kind": "美股", "is_stock": True}
    if m_hk := _HK_RE.match(u):
        ex = m_hk.group(1).zfill(5)
        return {"code": f"{ex}.HK", "market": 48 if ex.startswith("08") else 31, "ex_code": ex, "fallbacks": (), "name": ex, "decimals": 3, "kind": "港股", "is_stock": True}
    return None

def resolve_global(ctx: Any, ts_code: Any) -> Optional[Dict[str, Any]]:
    if not (cleaned := _unquote_basic(ts_code)): return None
    if ctx is not None and callable(fn := getattr(getattr(ctx, "quotes", None), "resolve_global_index", None)):
        try:
            if isinstance(spec := fn(cleaned), dict) and spec.get("code"): return dict(spec)
        except Exception:  # noqa: BLE001
            pass
    return _fallback_resolve_global(cleaned)

def is_global_kline_code(ctx: Any, ts_code: Any) -> bool: return resolve_global(ctx, ts_code) is not None

def _require_global(ctx: Any, ts_code: Any) -> Tuple[Dict[str, Any], str, str, str]:
    spec = resolve_global(ctx, ts_code)
    if spec is None: raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    return spec, code, str(spec.get("ex_code") or code), str(spec.get("name") or code)

def _global_notice(code: str, ex_code: str, spec: Optional[Dict[str, Any]] = None) -> str:
    c, ex, sp = str(code or "").strip().upper(), str(ex_code or "").strip(), spec or {}
    mkt, kind = int(sp.get("market") or 0), str(sp.get("kind") or "")
    if kind == "美股" or mkt == 74 or c.endswith(".US"): return f"eltdx 美股行情 · {ex or (c[:-3] if c.endswith('.US') else c)}"
    if kind == "港股" or mkt in (31, 48) or c.endswith(".HK"): return f"eltdx 港股行情 · {ex or (c[:-3] if c.endswith('.HK') else c)}"
    if c == "NQ=F": return f"eltdx 扩展行情 · 纳斯达克100({ex or 'A_NDX'})"
    return f"eltdx 扩展行情 · {ex or c}"

def _shift_day8(day8: str, delta_days: int) -> str:
    try: return (datetime.strptime(day8, "%Y%m%d") + timedelta(days=delta_days)).strftime("%Y%m%d")
    except ValueError: return day8

def _digits8(v: Any) -> str: return "".join(ch for ch in str(v or "") if ch.isdigit())[:8]
def _session_obj(slots: List[str]) -> Dict[str, Any]: return {"start": slots[0] if slots else "", "end": slots[-1] if slots else "", "slots": slots, "slot_count": len(slots)}

def _parse_opt_date8(v: Optional[str], field: str, *, strict_cal: bool = False) -> Optional[str]:
    if not str(v or "").strip(): return None
    s = _digits8(v)
    if len(s) != 8: raise HTTPException(status_code=400, detail="非法 %s：%r（需 YYYYMMDD）" % (field, v))
    if strict_cal:
        try: datetime.strptime(s, "%Y%m%d")
        except ValueError: raise HTTPException(status_code=400, detail="非法 %s：%r（需 YYYYMMDD）" % (field, v))
    return s

def _clean_bars(raw_bars: Any, *, intraday: bool = False) -> List[Dict[str, Any]]:
    if not isinstance(raw_bars, list): return []
    out: List[Dict[str, Any]] = []
    idx_map: Dict[str, int] = {}
    for it in raw_bars:
        if not isinstance(it, dict) or len(_digits8(t := str(it.get("t") or "").strip())) < 8: continue
        o, h, l, c = _f(it.get("o")), _f(it.get("h")), _f(it.get("l")), _f(it.get("c"))
        if None in (o, h, l, c) or min(o, h, l, c) <= 0.0: continue  # type: ignore[type-var]
        v, amt = _f(it.get("v")), _f(it.get("amount"))
        rec = {"t": t, "o": float(o), "h": float(h), "l": float(l), "c": float(c), "v": float(v) if (v is not None and v >= 0.0) else 0.0, "amount": float(amt) if (amt is not None and amt >= 0.0) else 0.0}
        if t in idx_map: out[idx_map[t]] = rec
        else: idx_map[t] = len(out); out.append(rec)
    if not intraday: out.sort(key=lambda b: b["t"])
    return out

def _merge_and_align_pages(pages: List[List[Dict[str, Any]]], *, intraday: bool, market: Optional[int] = None) -> List[Dict[str, Any]]:
    if (not intraday) or (market in _HK_DAYTIME_MARKETS):
        uniq = {b["t"]: b for page in reversed(pages) for b in page}
        return [uniq[k] for k in sorted(uniq)]
    by_day: Dict[str, List[Dict[str, Any]]] = {}
    day_seen: Dict[str, Dict[str, int]] = {}
    for page in reversed(pages):
        for b in page:
            t, d8 = b["t"], b["t"][:8]
            grp, smap = by_day.setdefault(d8, []), day_seen.setdefault(d8, {})
            if t in smap: grp[smap[t]] = b
            else: smap[t] = len(grp); grp.append(b)
    pre_midnight_prev_day, wrap_pos = False, {}
    for d8, grp in by_day.items():
        w_idx = next((i for i in range(1, len(grp)) if grp[i]["t"][9:14] and grp[i - 1]["t"][9:14] and grp[i]["t"][9:14] < grp[i - 1]["t"][9:14]), None)
        wrap_pos[d8] = w_idx
        if market != 74 and w_idx is not None and grp[-1]["t"][9:14] >= "08:00": pre_midnight_prev_day = True
    has_overnight_next = (market == 74) or ((not pre_midnight_prev_day) and any(w is not None for w in wrap_pos.values()))
    aligned: Dict[str, Dict[str, Any]] = {}
    for d8 in sorted(by_day):
        grp, w_idx = by_day[d8], wrap_pos[d8]
        if w_idx is None and has_overnight_next and grp and len(grp[-1]["t"]) >= 14 and grp[-1]["t"][9:14] < "08:00": w_idx = 0
        for i, b in enumerate(grp):
            t_adj = b["t"]
            if w_idx is not None and len(t_adj) >= 14:
                hm = t_adj[9:14]
                if pre_midnight_prev_day and i < w_idx: t_adj = f"{_shift_day8(d8, -1)} {hm}"
                elif (not pre_midnight_prev_day) and i >= w_idx: t_adj = f"{_shift_day8(d8, 1)} {hm}"
            aligned[t_adj] = {**b, "t": t_adj}
    return [aligned[k] for k in sorted(aligned)]

def _fetch_ex_kline_bars(ctx: Any, code: str, period: str, *, need: int, before8: Optional[str] = None, spec: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], str, str, Optional[float], bool]:
    fn = getattr(getattr(ctx, "quotes", None), "global_ex_kline", None)
    used_ex, used_name = str((spec or {}).get("ex_code") or code), str((spec or {}).get("name") or code)
    raw_mkt = (spec or {}).get("market")
    mkt = int(raw_mkt) if isinstance(raw_mkt, (int, float)) and int(raw_mkt) > 0 else None
    used_float_sh: Optional[float] = None
    if not callable(fn): return [], used_ex, used_name, None, False
    intraday, pages, seen_raw, any_ok, start, want = period not in ("d", "w"), [], set(), False, 0, max(1, int(need))
    page_size = _PAGE_DEFAULT_SIZE if need <= _PAGE_DEFAULT_SIZE + YELLOW_WARMUP + 1 else max(_PAGE_DEFAULT_SIZE, min(400, int(need)))
    for page_idx in range(_BEFORE_MAX_PAGES):
        try: res = fn(code, period=period, count=(page_size if before8 else (want if page_idx == 0 else max(_PAGE_DEFAULT_SIZE, want - len(seen_raw)))), start=(page_idx * page_size if before8 else start))
        except Exception: break  # noqa: BLE001
        if not isinstance(res, dict): break
        used_ex, used_name = (str(res["ex_code"]) if res.get("ex_code") else used_ex), (str(res["name"]) if res.get("name") else used_name)
        if (fsh := _f(res.get("float_shares"))) is not None and fsh > 0.0 and used_float_sh is None: used_float_sh = float(fsh)
        any_ok = any_ok or bool(res.get("ok"))
        if not (page_bars := _clean_bars(res.get("bars"), intraday=intraday)): break
        prev_seen = len(seen_raw); seen_raw.update(b["t"] for b in page_bars)
        if len(seen_raw) == prev_seen: break
        pages.append(page_bars)
        if before8:
            aligned_now = _merge_and_align_pages(pages, intraday=intraday, market=mkt)
            if sum(1 for b in aligned_now if b["t"][:8] < before8) >= need: return aligned_now, used_ex, used_name, used_float_sh, any_ok
        else:
            if len(seen_raw) >= want: break
            start += len(page_bars)
    return _merge_and_align_pages(pages, intraday=intraday, market=mkt), used_ex, used_name, used_float_sh, any_ok

def _default_payload_fn() -> Any: return load_sibling_module(__file__, __package__ or "", "kline", "daily")._kline_payload

def build_global_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = KLINE_LIMIT_DEFAULT, before: Optional[str] = None,
                       refresh: bool = False, include_chips_meta: bool = False, *, owner: Any = None, payload_fn: Any = None) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    p = str(period or "d").strip().lower()
    if p not in KLINE_PERIODS: raise HTTPException(status_code=400, detail="非法 period：%r（需 d|w|m1|m5|m15|m30|m60）" % (period,))
    try: lim = max(int(getattr(owner, "KLINE_LIMIT_MIN", KLINE_LIMIT_MIN)), min(int(getattr(owner, "KLINE_LIMIT_MAX", KLINE_LIMIT_MAX)), int(limit)))
    except (TypeError, ValueError): raise HTTPException(status_code=400, detail="非法 limit：%r（需整数）" % (limit,))
    before8, pfn = _parse_opt_date8(before, "before", strict_cal=True), (payload_fn or _default_payload_fn())
    if _C._is_sim_replay(ctx):
        payload = pfn(ctx, code, p, [], True, "sim:sealed", has_more=False, next_before=None, include_paging=bool(before8), boards=_EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None, include_chips_meta=False, owner=owner)
        payload.update(global_index=True, index=not bool(spec.get("is_stock")), name=name, ex_code=ex_code, adj="raw", sim_sealed=True, notice="时光机回放态已封存外盘 K 线（防未来剧透）")
        return payload
    q, memo_key = getattr(ctx, "quotes", None), ("kline", id(ctx), id(getattr(ctx, "quotes", None)), code, p, lim, before8 or "")
    if not refresh and (hit := _memo_get(memo_key, ctx, q)) is not None: return hit
    warm = YELLOW_WARMUP if p in ("d", "w") else 0
    all_bars, used_ex, used_name, used_float_sh, _ = _fetch_ex_kline_bars(ctx, code, p, need=lim + warm + (1 if before8 else 0), before8=before8, spec=spec)
    bars = [b for b in all_bars if str(b["t"])[:8] < before8] if before8 else all_bars
    has_more, yw_out = bool(before8 and len(bars) > lim), None
    if warm and len(bars) > lim and (full := _yellow_white(ctx, [float(b["c"]) for b in bars])) is not None:
        yw_out = (list(full[0][-lim:]), list(full[1][-lim:]))
    bars = bars[-lim:] if len(bars) > lim else bars
    payload = pfn(ctx, code, p, bars, (not bars), ("eltdx:ex" if bars else "eltdx:ex:empty"), has_more=has_more,
                  next_before=(str(bars[0]["t"])[:8] if bars else None) if before8 else None, include_paging=bool(before8),
                  yw=yw_out, boards=_EMPTY_BOARDS, amv_map={}, float_sh=(used_float_sh if (used_float_sh and used_float_sh > 0.0) else None),
                  mf=None, include_chips_meta=False, refresh=refresh, owner=owner)
    payload.update(global_index=True, index=not bool(spec.get("is_stock")), name=used_name, ex_code=used_ex, adj="raw", notice=_global_notice(code, used_ex, spec))
    if bars: _memo_put(memo_key, ctx, q, payload, _TTL_KLINE_PAGED_S if before8 else _TTL_KLINE_S)
    return payload

def build_global_bars_plugin(ctx: Any, ts_code: str, limit: int = 120, adjust: str = "qfq") -> Dict[str, Any]:
    if adjust not in ("qfq", "raw"): raise HTTPException(status_code=400, detail="adjust 只支持 qfq/raw")
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    dec, lim = int(spec.get("decimals") or 2), max(1, min(MAX_PLUGIN_LIMIT, int(limit)))
    if _C._is_sim_replay(ctx):
        return {"code": code, "name": name, "ex_code": ex_code, "global_index": True, "period": "d", "adjust": adjust, "stale": True, "sim_sealed": True, "warnings": ["时光机回放态已封存外盘日线"], "bars": [], "intraday": False, "source": "sim:sealed", "last_bar_date": None, "notice": "时光机回放态已封存外盘 K 线（防未来剧透）"}
    q, memo_key = getattr(ctx, "quotes", None), ("bars_pl", id(ctx), id(getattr(ctx, "quotes", None)), code, lim, adjust)
    if (hit := _memo_get(memo_key, ctx, q)) is not None: return hit
    all_bars, used_ex, used_name, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=lim + YELLOW_WARMUP, spec=spec)
    yw, cut = (_yellow_white(ctx, [float(b["c"]) for b in all_bars]) if all_bars else None), (all_bars[-lim:] if len(all_bars) > lim else all_bars)
    y_sl, w_sl = (list(yw[0][-len(cut):]), list(yw[1][-len(cut):])) if yw is not None else ([None] * len(cut), [None] * len(cut))
    out_bars = [{"date": str(b["t"])[:8], "open": _r(b.get("o"), dec), "high": _r(b.get("h"), dec), "low": _r(b.get("l"), dec), "close": _r(b.get("c"), dec), "volume": _f(b.get("v")) or 0.0, "amount": _f(b.get("amount")) or 0.0, "yellow": None if y_sl[i] is None else round(float(y_sl[i]), 3), "white": None if w_sl[i] is None else round(float(w_sl[i]), 3)} for i, b in enumerate(cut)]
    payload = {"code": code, "name": used_name, "ex_code": used_ex, "global_index": True, "period": "d", "adjust": adjust, "stale": not out_bars, "warnings": [], "bars": out_bars, "intraday": False, "source": "eltdx:ex" if out_bars else "eltdx:ex:empty", "last_bar_date": out_bars[-1]["date"] if out_bars else None, "notice": _global_notice(code, used_ex, spec)}
    if out_bars: _memo_put(memo_key, ctx, q, payload, _TTL_KLINE_S)
    return payload

def build_global_bg(ctx: Any, ts_code: str, limit: int = 120) -> Dict[str, Any]:
    spec = resolve_global(ctx, ts_code) or {}
    code = str(spec.get("code") or ts_code)
    return {"code": code, "name": str(spec.get("name") or code), "global_index": True, "n": 0, "dates": [], "states": [], "covered": 0, "notice": "外盘指数无 A 股 AMV 四态背景带"}

def _norm_intraday_points(raw_pts: Any, raw_slots: Any) -> Tuple[List[str], List[Dict[str, Any]]]:
    pts, derived_slots, seen_derived, cum_vol = [], [], set(), 0.0
    for it in (raw_pts if isinstance(raw_pts, list) else []):
        if not isinstance(it, dict): continue
        hm, c = str(it.get("t") or "").strip()[:5], _f(it.get("close") if "close" in it else it.get("price"))
        if len(hm) != 5 or hm[2] != ":" or c is None or c <= 0.0: continue
        o, hi, lo, avg, vol, amt = _f(it.get("open")), _f(it.get("high")), _f(it.get("low")), _f(it.get("avg")), _f(it.get("volume")), _f(it.get("amount"))
        v_val, a_val, rc = (float(vol) if (vol is not None and vol >= 0.0) else 0.0), (float(amt) if (amt is not None and amt >= 0.0) else 0.0), round(float(c), 3)
        cum_vol += v_val
        pts.append({"t": hm, "open": rc if o is None else round(float(o), 3), "high": rc if hi is None else round(float(hi), 3), "low": rc if lo is None else round(float(lo), 3), "close": rc, "avg": None if (avg is None or avg <= 0.0) else round(float(avg), 3), "volume": round(v_val, 2), "amount": round(a_val, 2), "cum_volume": round(cum_vol, 2)})
        if hm not in seen_derived: seen_derived.add(hm); derived_slots.append(hm)
    if isinstance(raw_slots, list) and raw_slots:
        slots, seen_s = [], set()
        for s in list(raw_slots) + derived_slots:
            hm = str(s or "").strip()[:5]
            if len(hm) == 5 and hm[2] == ":" and hm not in seen_s: seen_s.add(hm); slots.append(hm)
        return slots, pts
    return derived_slots, pts

def _prior_daily_close(ctx: Any, code: str, day8: str, spec: Dict[str, Any]) -> Optional[float]:
    if not day8: return None
    bars, _, _, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=20, spec=spec)
    return next((round(float(b["c"]), 3) for b in reversed(bars) if str(b["t"])[:8] < day8), None)

def build_global_intraday(ctx: Any, ts_code: str, date: Optional[str] = None, *, plugin_mode: bool = False, refresh: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    want, today8 = (_parse_opt_date8(date, "date") or ""), _C._sim_now(ctx).strftime("%Y%m%d")
    if _C._is_sim_replay(ctx):
        return {"version": "intraday-" + INTRADAY_VERSION, "code": code, "name": name, "ex_code": ex_code, "global_index": True, "ok": False, "stale": True, "sim_sealed": True, "reason": "sim_sealed", "date": want or today8, "adj": "raw", "vol_unit": "股", "source": "sim:sealed", "prev_close": None, "pre_close": None, "last": None, "pct": None, "session": _session_obj([]), "auction": [], "points": [], "count": 0, "date_fallback": False, "notice": "时光机回放态已封存外盘分时（防未来剧透）"}
    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday", id(ctx), id(q), code, want, bool(plugin_mode))
    if not refresh and (hit := _memo_get(memo_key, ctx, q)) is not None: return hit
    raw: Dict[str, Any] = {}
    if callable(fn := getattr(q, "global_ex_intraday", None)):
        try:
            if isinstance(got := fn(code, query_date=(want or None)), dict): raw = got
        except Exception: pass  # noqa: BLE001
    used_ex, used_name = str(raw.get("ex_code") or ex_code), str(raw.get("name") or name)
    slots, points = _norm_intraday_points(raw.get("points"), raw.get("slots"))
    res_date, prev_close = _digits8(raw.get("date") or want), _f(raw.get("prev_close"))
    if prev_close is None and points and res_date: prev_close = _prior_daily_close(ctx, code, res_date, spec)
    if prev_close is not None and prev_close <= 0.0: prev_close = None
    last_px = _f(raw.get("last_price"))
    if (last_px is None or last_px <= 0.0) and points: last_px = points[-1]["close"]
    pc_out, last_out = (None if prev_close is None else round(float(prev_close), 3)), (None if last_px is None else round(float(last_px), 3))
    payload: Dict[str, Any] = {
        "version": "intraday-" + INTRADAY_VERSION, "code": code, "name": used_name, "ex_code": used_ex,
        "global_index": True, "ok": bool(points), "date": res_date or want or today8, "adj": "raw",
        "stale": not points, "vol_unit": "股", "source": "eltdx:ex" if points else "eltdx:ex:empty",
        "prev_close": pc_out, "pre_close": pc_out, "last": last_out,
        "pct": round((last_out / pc_out - 1.0) * 100.0, 4) if (last_out is not None and pc_out) else None,
        "session": _session_obj(slots), "auction": [], "points": points, "count": len(points),
        "date_fallback": bool(not want and res_date and res_date != today8), "notice": _global_notice(code, used_ex, spec),
    }
    if not points: payload["reason"] = "外盘行情源暂无该日分时数据（可能休市或未收录）"
    else: _memo_put(memo_key, ctx, q, payload, _TTL_INTRADAY_HIST_S if want else _TTL_INTRADAY_S)
    return payload

def _select_date_window(available: List[str], days: int, end8: Optional[str], before8: Optional[str], after8: Optional[str]) -> List[str]:
    ds = sorted(set(available))
    return [d for d in ds if d < before8][-days:] if before8 else ([d for d in ds if d > after8][:days] if after8 else ([d for d in ds if d <= end8][-days:] if end8 else ds[-days:]))

def build_global_intraday_multi(ctx: Any, ts_code: str, days: Any = INTRADAY_MULTI_DEFAULT_DAYS, end: Optional[str] = None,
                                before: Optional[str] = None, after: Optional[str] = None, *, plugin_mode: bool = False, refresh: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    try: n = max(1, min(INTRADAY_MULTI_MAX_DAYS, INTRADAY_MULTI_DEFAULT_DAYS if days in (None, "") else int(days)))
    except (TypeError, ValueError): raise HTTPException(status_code=400, detail="非法 days：%r（需整数）" % (days,))
    end8, before8, after8, today8 = _parse_opt_date8(end, "end"), _parse_opt_date8(before, "before"), _parse_opt_date8(after, "after"), _C._sim_now(ctx).strftime("%Y%m%d")

    def _empty_multi(source: str, reason: str, notice: str, *, sim_sealed: bool = False) -> Dict[str, Any]:
        out: Dict[str, Any] = {"version": "intraday-multi-" + INTRADAY_VERSION, "code": code, "name": name, "ex_code": ex_code, "global_index": True, "ok": False, "stale": True, "reason": reason, "start": end8 or today8, "end": end8 or today8, "before": before8, "after": after8, "adj": "raw", "vol_unit": "股", "date_fallback": False, "source": source, "more": False, "session": _session_obj([]), "days": [], "count": 0, "notice": notice}
        if sim_sealed: out["sim_sealed"] = True
        return out

    if _C._is_sim_replay(ctx): return _empty_multi("sim:sealed", "sim_sealed", "时光机回放态已封存外盘多日分时（防未来剧透）", sim_sealed=True)
    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday_multi", id(ctx), id(q), code, n, end8 or "", before8 or "", after8 or "")
    if not refresh and (hit := _memo_get(memo_key, ctx, q)) is not None: return hit
    if not callable(fn_intra := getattr(q, "global_ex_intraday", None)): return _empty_multi("none", "eltdx 扩展分时通道不可用", _global_notice(code, ex_code, spec))

    daily_bars, used_ex, used_name, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=max(120, n + 10), spec=spec)
    close_by_day = {str(b["t"])[:8]: float(b["c"]) for b in daily_bars}
    ordered_days = sorted(close_by_day)
    target_days = _select_date_window(ordered_days, n, end8, before8, after8)
    blocks, seen_dates, best_slots, last_close = [], set(), [], None
    query_list: List[Optional[str]] = list(target_days) if target_days else [None]
    for idx, d8 in enumerate(query_list):
        try: raw = fn_intra(code, query_date=d8)
        except Exception: raw = None  # noqa: BLE001
        if d8 and (not isinstance(raw, dict) or not raw.get("points")) and idx == len(query_list) - 1 and not (end8 or before8 or after8):
            try: raw = fn_intra(code, query_date=None)
            except Exception: raw = None  # noqa: BLE001
        if not isinstance(raw, dict): continue
        used_ex, used_name = (str(raw["ex_code"]) if raw.get("ex_code") else used_ex), (str(raw["name"]) if raw.get("name") else used_name)
        slots, pts = _norm_intraday_points(raw.get("points"), raw.get("slots"))
        if not pts or (b_date := (_digits8(raw.get("date") or d8 or today8) or (d8 or today8))) in seen_dates: continue
        seen_dates.add(b_date)
        if len(slots) >= len(best_slots): best_slots = slots
        pc = _f(raw.get("prev_close"))
        if (pc is None or pc <= 0.0) and d8:
            prev_ds = [x for x in ordered_days if x < b_date]
            pc = close_by_day[prev_ds[-1]] if prev_ds else last_close
        blocks.append({"date": b_date, "source": "eltdx:ex", "prev_close": round(float(pc), 3) if (pc is not None and pc > 0.0) else None, "points": pts, "count": len(pts)})
        last_close = pts[-1]["close"]

    blocks.sort(key=lambda x: x["date"])
    payload: Dict[str, Any] = {
        "version": "intraday-multi-" + INTRADAY_VERSION, "code": code, "name": used_name, "ex_code": used_ex, "global_index": True, "ok": bool(blocks),
        "start": blocks[0]["date"] if blocks else (end8 or today8), "end": blocks[-1]["date"] if blocks else (end8 or today8),
        "before": before8, "after": after8, "adj": "raw", "stale": not blocks, "vol_unit": "股",
        "date_fallback": bool(not end8 and blocks and blocks[-1]["date"] != today8), "source": "eltdx:ex" if blocks else "eltdx:ex:empty",
        "more": len(target_days) >= n and len(ordered_days) > len(target_days), "session": _session_obj(best_slots),
        "days": blocks, "count": sum(int(b["count"]) for b in blocks), "notice": _global_notice(code, used_ex, spec),
    }
    if blocks: _memo_put(memo_key, ctx, q, payload, _TTL_INTRADAY_S)
    return payload

def build_global_quote5(ctx: Any, ts_code: str, *, include_ok: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    dec = int(spec.get("decimals") or 2)
    base: Dict[str, Any] = {
        "code": code, "name": name, "ex_code": ex_code, "global_index": True, "price": None, "last": None, "pre_close": None,
        "open": None, "high": None, "low": None, "change": None, "change_pct": None, "limit_up": None, "limit_down": None,
        "quote_time": None, "asks": [], "bids": [], "stats": dict.fromkeys(("now_vol", "total_vol", "outer", "inner", "turnover", "vol_ratio"), None),
        "ticks": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:ex",
    }
    if _C._is_sim_replay(ctx):
        base.update(source="sim:sealed", sim_sealed=True, **({"ok": False} if include_ok else {}))
        return base
    q, memo_key = getattr(ctx, "quotes", None), ("quote5", id(ctx), id(getattr(ctx, "quotes", None)), code, bool(include_ok))
    if (hit := _memo_get(memo_key, ctx, q)) is not None: return hit
    item: Optional[Dict[str, Any]] = None
    if callable(fn := getattr(q, "global_ex_quote", None)):
        try:
            if isinstance(qmap := fn([code]), dict) and isinstance(cand := (qmap.get(code) or qmap.get(ex_code) or (next(iter(qmap.values()), None) if len(qmap) == 1 else None)), dict):
                item = cand
        except Exception: pass  # noqa: BLE001
    if item is not None:
        for k in ("name", "ex_code", "source"):
            if item.get(k): base[k] = str(item[k])
        if (price := _f(item.get("price"))) is not None and price > 0.0: base["price"] = base["last"] = round(price, dec)
        if (pre := _f(item.get("prev_close") if "prev_close" in item else item.get("pre_close"))) is not None and pre > 0.0: base["pre_close"] = round(pre, dec)
        for k in ("open", "high", "low"):
            if (v := _f(item.get(k))) is not None and v > 0.0: base[k] = round(v, dec)
        pct = _f(item.get("change_pct"))
        if base["last"] is not None and base["pre_close"]:
            ch = base["last"] - base["pre_close"]
            base.update(change=round(ch, dec), change_pct=round(pct, 3) if pct is not None else round(ch / base["pre_close"] * 100.0, 3))
        elif pct is not None: base["change_pct"] = round(pct, 3)
        if item.get("asof"): base["asof"] = base["quote_time"] = str(item["asof"])
    if include_ok: base["ok"] = base["last"] is not None
    if base["last"] is not None: _memo_put(memo_key, ctx, q, base, _TTL_QUOTE5_S)
    return base

def build_global_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None, *, plugin_mode: bool = False) -> Dict[str, Any]:
    spec, digits = (resolve_global(ctx, ts_code) or {}), "".join(ch for ch in str(until or "") if ch.isdigit())
    out: Dict[str, Any] = {"code": str(spec.get("code") or ts_code), "global_index": True, "buckets": [], "max_v": 0, "total_v": 0, "pre_close": None, "limit_up": None, "limit_down": None, "asof": _C._sim_now_str(ctx), "source": "eltdx:ex:none"}
    if plugin_mode: out.update(ok=False, until=f"{digits[:2]}:{digits[2:4]}" if len(digits) >= 4 else None)
    return out

def build_global_volume_ticks(ctx: Any, ts_code: str, *, plugin_mode: bool = False) -> Dict[str, Any]:
    spec = resolve_global(ctx, ts_code) or {}
    return {"code": str(spec.get("code") or ts_code), "global_index": True, "pre_close": None, "limit_up": None, "limit_down": None, "rows": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:ex:none"}

def build_global_sparks_entry(ctx: Any, code: str, tail: int, limit: int, want_ohlcv: bool) -> Optional[Dict[str, Any]]:
    if _C._is_sim_replay(ctx) or (spec := resolve_global(ctx, code)) is None: return None
    lim, tl = max(8, min(1000, int(limit or 160))), max(2, min(max(8, min(1000, int(limit or 160))), int(tail or 45)))
    all_bars, _, _, _, _ = _fetch_ex_kline_bars(ctx, str(spec["code"]), "d", need=lim + YELLOW_WARMUP, spec=spec)
    if not all_bars: return None
    cut, yw = (all_bars[-lim:] if len(all_bars) > lim else all_bars), _yellow_white(ctx, [float(b["c"]) for b in all_bars])
    yellow, white = (list(yw[0][-len(cut):]), list(yw[1][-len(cut):])) if yw is not None else ([None] * len(cut), [None] * len(cut))
    bars, n = cut[-tl:], len(cut[-tl:])
    item: Dict[str, Any] = {"t": str(bars[-1]["t"])[:8] if bars else None, "c": [round(float(b["c"]), 3) for b in bars], "y": [None if v is None else round(float(v), 3) for v in yellow[-tl:]], "w": [None if v is None else round(float(v), 3) for v in white[-tl:]], "a": [None] * n, "m": [None] * n, "aw": [None] * n}
    if want_ohlcv:
        for k in ("o", "h", "l"): item[k] = [round(float(b[k]), 3) for b in bars]
        item["v"] = [round(float(b.get("v") or 0.0), 3) for b in bars]
    return item
