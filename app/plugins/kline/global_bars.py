# -*- coding: utf-8 -*-
"""kline 外盘指数原生 K 线、分时、盘口与 sparks 子模块（只读，经 ctx.quotes 扩展通道）。"""
from __future__ import annotations

import re, threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
MAX_PLUGIN_LIMIT, _BEFORE_MAX_PAGES, _PAGE_DEFAULT_SIZE = 500, 4, 240
_SPEC_ROWS = (
    ("^IXIC", 12, "A_IXIC", "纳斯达克", ()), ("^GSPC", 12, "A_SPX", "标普500", ()), ("^DJI", 12, "A_DJI", "道琼斯", ()),
    ("^N225", 12, "NK0Y", "日经225", ("C_NQJP",)), ("^KS11", 12, "D_NQKR", "韩国KOSPI", ()), ("NQ=F", 12, "A_NDX", "纳指期货", ()),
    ("^HSI", 27, "HSI", "恒生指数", ()), ("A_IXIC", 12, "A_IXIC", "纳斯达克", ()), ("A_SPX", 12, "A_SPX", "标普500", ()),
    ("A_DJI", 12, "A_DJI", "道琼斯", ()), ("A_NDX", 12, "A_NDX", "纳斯达克100", ()), ("NK0Y", 12, "NK0Y", "日经225", ("C_NQJP",)),
    ("C_NQJP", 12, "C_NQJP", "日经225", ()), ("D_NQKR", 12, "D_NQKR", "韩国KOSPI", ()), ("A_SOX", 12, "A_SOX", "费城半导体", ()),
    ("A_HXC", 12, "A_HXC", "纳斯达克金龙中国", ()), ("CNY0", 12, "CNY0", "富时中国A50", ()), ("B_DAX", 12, "B_DAX", "德国DAX", ()),
    ("HSI", 27, "HSI", "恒生指数", ()), ("HZ5017", 27, "HZ5017", "恒生科技指数", ()),
)
_FALLBACK_SPECS = {c: {"code": c, "market": m, "ex_code": ex, "fallbacks": fb, "name": nm, "decimals": 2, "kind": "外盘", "is_stock": False} for c, m, ex, nm, fb in _SPEC_ROWS}
_US_RE, _HK_RE, _HK_DAYTIME_MARKETS = re.compile(r"^(?:([A-Z0-9._-]{1,10})\.US|US:([A-Z0-9._-]{1,10}))$"), re.compile(r"^(\d{4,5})\.HK$"), (31, 48, 27)
_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_MEMO_LOCK, _MEMO_MAX = threading.Lock(), 192
_TTL_KLINE_S, _TTL_KLINE_PAGED_S, _TTL_INTRADAY_S, _TTL_INTRADAY_HIST_S, _TTL_QUOTE5_S = 15.0, 60.0, 12.0, 60.0, 12.0

def clear_global_cache() -> None:
    with _MEMO_LOCK:
        _MEMO.clear()

def _fallback_resolve_global(cleaned: str) -> Optional[Dict[str, Any]]:
    u = str(cleaned or "").strip().upper()
    if u in _FALLBACK_SPECS:
        return dict(_FALLBACK_SPECS[u])
    if (m_us := _US_RE.match(u)) and not (tk := m_us.group(1) or m_us.group(2)).startswith(".") and any(ch.isalnum() for ch in tk):
        return {"code": f"{tk}.US", "market": 74, "ex_code": tk, "fallbacks": (), "name": tk, "decimals": 2, "kind": "美股", "is_stock": True}
    if m_hk := _HK_RE.match(u):
        ex = m_hk.group(1).zfill(5)
        return {"code": f"{ex}.HK", "market": 48 if ex.startswith("08") else 31, "ex_code": ex, "fallbacks": (), "name": ex, "decimals": 3, "kind": "港股", "is_stock": True}
    return None

def resolve_global(ctx: Any, ts_code: Any) -> Optional[Dict[str, Any]]:
    s = str(ts_code or "").strip()
    if "%" in s:
        for old, new in (("%5E", "^"), ("%5e", "^"), ("%3D", "="), ("%3d", "="), ("%3A", ":"), ("%3a", ":")):
            s = s.replace(old, new)
    if not (cleaned := s.strip()):
        return None
    if isinstance(spec := _C._safe_call(getattr(ctx, "quotes", None), "resolve_global_index", cleaned), dict) and spec.get("code"):
        return dict(spec)
    return _fallback_resolve_global(cleaned)

def is_global_kline_code(ctx: Any, ts_code: Any) -> bool:
    return resolve_global(ctx, ts_code) is not None
def _require_global(ctx: Any, ts_code: Any) -> Tuple[Dict[str, Any], str, str, str]:
    if (spec := resolve_global(ctx, ts_code)) is None:
        raise HTTPException(status_code=400, detail="非法外盘代码：%r" % (ts_code,))
    code = str(spec["code"])
    return spec, code, str(spec.get("ex_code") or code), str(spec.get("name") or code)
def _shift_day8(day8: str, delta_days: int) -> str:
    try:
        return (datetime.strptime(day8, "%Y%m%d") + timedelta(days=delta_days)).strftime("%Y%m%d")
    except ValueError:
        return day8

def _global_notice(code: str, ex_code: str, spec: Optional[Dict[str, Any]] = None) -> str:
    c, ex, sp = str(code or "").strip().upper(), str(ex_code or "").strip(), spec or {}
    mkt, kind = int(sp.get("market") or 0), str(sp.get("kind") or "")
    if kind == "美股" or mkt == 74 or c.endswith(".US"):
        return f"eltdx 美股行情 · {ex or c.removesuffix('.US')}"
    if kind == "港股" or mkt in (31, 48) or c.endswith(".HK"):
        return f"eltdx 港股行情 · {ex or c.removesuffix('.HK')}"
    return f"eltdx 扩展行情 · 纳斯达克100({ex or 'A_NDX'})" if c == "NQ=F" else f"eltdx 扩展行情 · {ex or c}"

def _clean_bars(raw_bars: Any, *, intraday: bool = False) -> List[Dict[str, Any]]:
    if not isinstance(raw_bars, list):
        return []
    out, idx_map = [], {}
    for it in raw_bars:
        if not isinstance(it, dict) or len(_C._d8(t := str(it.get("t") or "").strip())) < 8 or (rec := _C._ohlcv(it, t)) is None:
            continue
        if t in idx_map:
            out[idx_map[t]] = rec
        else:
            idx_map[t] = len(out)
            out.append(rec)
    return out if intraday else sorted(out, key=lambda b: b["t"])

def _merge_and_align_pages(pages: List[List[Dict[str, Any]]], *, intraday: bool, market: Optional[int] = None) -> List[Dict[str, Any]]:
    if (not intraday) or (market in _HK_DAYTIME_MARKETS):
        uniq = {b["t"]: b for page in reversed(pages) for b in page}
        return [uniq[k] for k in sorted(uniq)]
    by_day, day_seen = {}, {}
    for page in reversed(pages):
        for b in page:
            t, d8 = b["t"], b["t"][:8]
            grp, smap = by_day.setdefault(d8, []), day_seen.setdefault(d8, {})
            if t in smap:
                grp[smap[t]] = b
            else:
                smap[t] = len(grp)
                grp.append(b)
    pre_midnight, wrap_pos = False, {}
    for d8, grp in by_day.items():
        w_idx = next((i for i in range(1, len(grp)) if grp[i]["t"][9:14] and grp[i - 1]["t"][9:14] and grp[i]["t"][9:14] < grp[i - 1]["t"][9:14]), None)
        wrap_pos[d8] = w_idx
        if market != 74 and w_idx is not None and grp[-1]["t"][9:14] >= "08:00":
            pre_midnight = True
    has_overnight = (market == 74) or ((not pre_midnight) and any(w is not None for w in wrap_pos.values()))
    aligned: Dict[str, Dict[str, Any]] = {}
    for d8 in sorted(by_day):
        grp, w_idx = by_day[d8], wrap_pos[d8]
        if w_idx is None and has_overnight and grp and len(grp[-1]["t"]) >= 14 and grp[-1]["t"][9:14] < "08:00":
            w_idx = 0
        for i, b in enumerate(grp):
            t_adj = b["t"]
            if w_idx is not None and len(t_adj) >= 14:
                delta = -1 if (pre_midnight and i < w_idx) else (1 if ((not pre_midnight) and i >= w_idx) else 0)
                if delta:
                    t_adj = f"{_shift_day8(d8, delta)} {t_adj[9:14]}"
            aligned[t_adj] = {**b, "t": t_adj}
    return [aligned[k] for k in sorted(aligned)]

def _fetch_ex_kline_bars(ctx: Any, code: str, period: str, *, need: int, before8: Optional[str] = None, spec: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], str, str, Optional[float], bool]:
    fn = getattr(getattr(ctx, "quotes", None), "global_ex_kline", None)
    used_ex, used_name = str((spec or {}).get("ex_code") or code), str((spec or {}).get("name") or code)
    raw_mkt = (spec or {}).get("market")
    mkt, used_float_sh = (int(raw_mkt) if isinstance(raw_mkt, (int, float)) and int(raw_mkt) > 0 else None), None
    if not callable(fn):
        return [], used_ex, used_name, None, False
    intraday, pages, seen_raw, any_ok, start, want = period not in ("d", "w"), [], set(), False, 0, max(1, int(need))
    page_size = _PAGE_DEFAULT_SIZE if need <= _PAGE_DEFAULT_SIZE + _C.YELLOW_WARMUP + 1 else max(_PAGE_DEFAULT_SIZE, min(400, int(need)))
    for page_idx in range(_BEFORE_MAX_PAGES):
        try:
            res = fn(code, period=period, count=(page_size if before8 else (want if page_idx == 0 else max(_PAGE_DEFAULT_SIZE, want - len(seen_raw)))), start=(page_idx * page_size if before8 else start))
        except Exception:  # noqa: BLE001
            break
        if not isinstance(res, dict):
            break
        used_ex, used_name = (str(res["ex_code"]) if res.get("ex_code") else used_ex), (str(res["name"]) if res.get("name") else used_name)
        if used_float_sh is None and (fsh := _C._f(res.get("float_shares"))) is not None and fsh > 0.0:
            used_float_sh = float(fsh)
        any_ok = any_ok or bool(res.get("ok"))
        if not (page_bars := _clean_bars(res.get("bars"), intraday=intraday)):
            break
        prev_seen = len(seen_raw)
        seen_raw.update(b["t"] for b in page_bars)
        if len(seen_raw) == prev_seen:
            break
        pages.append(page_bars)
        if before8:
            aligned_now = _merge_and_align_pages(pages, intraday=intraday, market=mkt)
            if sum(1 for b in aligned_now if b["t"][:8] < before8) >= need:
                return aligned_now, used_ex, used_name, used_float_sh, any_ok
        else:
            if len(seen_raw) >= want:
                break
            start += len(page_bars)
    return _merge_and_align_pages(pages, intraday=intraday, market=mkt), used_ex, used_name, used_float_sh, any_ok

def _yw_pair(ctx: Any, all_bars: List[Dict[str, Any]], lim: int) -> Tuple[List[Dict[str, Any]], List[Any], List[Any]]:
    cut, yw = _C._trim_yw(ctx, all_bars, lim, bool(all_bars))
    if yw is None and cut:
        yw = _C._yellow_white(ctx, [float(b["c"]) for b in cut])
    return (cut, list(yw[0]), list(yw[1])) if yw is not None else (cut, [None] * len(cut), [None] * len(cut))

def build_global_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = _C.KLINE_LIMIT_DEFAULT, before: Optional[str] = None, refresh: bool = False, include_chips_meta: bool = False, *, owner: Any = None, payload_fn: Any = None) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    if (p := str(period or "d").strip().lower()) not in _C.KLINE_PERIODS:
        raise HTTPException(status_code=400, detail="非法 period：%r（需 d|w|m1|m5|m15|m30|m60）" % (period,))
    lim = _C._clamp_int(limit, getattr(owner, "KLINE_LIMIT_MIN", _C.KLINE_LIMIT_MIN), getattr(owner, "KLINE_LIMIT_MAX", _C.KLINE_LIMIT_MAX), "limit")
    before8, pfn = _C._opt_d8(before, "before", strict=True), (payload_fn or load_sibling_module(__file__, __package__ or "", "kline", "daily")._kline_payload)
    if _C._is_sim_replay(ctx):
        payload = pfn(ctx, code, p, [], True, "sim:sealed", has_more=False, next_before=None, include_paging=bool(before8), boards=_C._EMPTY_BOARDS, amv_map={}, float_sh=None, mf=None, include_chips_meta=False, owner=owner)
        return {**payload, "global_index": True, "index": not bool(spec.get("is_stock")), "name": name, "ex_code": ex_code, "adj": "raw", "sim_sealed": True, "notice": "时光机回放态已封存外盘 K 线（防未来剧透）"}
    q, memo_key = getattr(ctx, "quotes", None), ("kline", id(ctx), id(getattr(ctx, "quotes", None)), code, p, lim, before8 or "")
    if not refresh and (hit := _C._ttl_get(_MEMO, _MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit
    warm = _C.YELLOW_WARMUP if p in ("d", "w") else 0
    all_bars, used_ex, used_name, used_float_sh, _ = _fetch_ex_kline_bars(ctx, code, p, need=lim + warm + (1 if before8 else 0), before8=before8, spec=spec)
    bars = [b for b in all_bars if str(b["t"])[:8] < before8] if before8 else all_bars
    has_more = bool(before8 and len(bars) > lim)
    bars, yw_out = _C._trim_yw(ctx, bars, lim, warm)
    payload = pfn(ctx, code, p, bars, (not bars), ("eltdx:ex" if bars else "eltdx:ex:empty"), has_more=has_more, next_before=(str(bars[0]["t"])[:8] if bars else None) if before8 else None, include_paging=bool(before8), yw=yw_out, boards=_C._EMPTY_BOARDS, amv_map={}, float_sh=(used_float_sh if (used_float_sh and used_float_sh > 0.0) else None), mf=None, include_chips_meta=False, refresh=refresh, owner=owner)
    payload.update(global_index=True, index=not bool(spec.get("is_stock")), name=used_name, ex_code=used_ex, adj="raw", notice=_global_notice(code, used_ex, spec))
    if bars:
        _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, memo_key, ctx, q, payload, _TTL_KLINE_PAGED_S if before8 else _TTL_KLINE_S)
    return payload

def build_global_bars_plugin(ctx: Any, ts_code: str, limit: int = 120, adjust: str = "qfq") -> Dict[str, Any]:
    if adjust not in ("qfq", "raw"):
        raise HTTPException(status_code=400, detail="adjust 只支持 qfq/raw")
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    dec, lim = int(spec.get("decimals") or 2), max(1, min(MAX_PLUGIN_LIMIT, int(limit)))
    if _C._is_sim_replay(ctx):
        return {"code": code, "name": name, "ex_code": ex_code, "global_index": True, "period": "d", "adjust": adjust, "stale": True, "sim_sealed": True, "warnings": ["时光机回放态已封存外盘日线"], "bars": [], "intraday": False, "source": "sim:sealed", "last_bar_date": None, "notice": "时光机回放态已封存外盘 K 线（防未来剧透）"}
    q, memo_key = getattr(ctx, "quotes", None), ("bars_pl", id(ctx), id(getattr(ctx, "quotes", None)), code, lim, adjust)
    if (hit := _C._ttl_get(_MEMO, _MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit
    all_bars, used_ex, used_name, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=lim + _C.YELLOW_WARMUP, spec=spec)
    cut, y_sl, w_sl = _yw_pair(ctx, all_bars, lim)
    out_bars = [{"date": str(b["t"])[:8], "open": _C._r(b.get("o"), dec), "high": _C._r(b.get("h"), dec), "low": _C._r(b.get("l"), dec), "close": _C._r(b.get("c"), dec), "volume": _C._f(b.get("v")) or 0.0, "amount": _C._f(b.get("amount")) or 0.0, "yellow": _C._r(y_sl[i], 3), "white": _C._r(w_sl[i], 3)} for i, b in enumerate(cut)]
    payload = {"code": code, "name": used_name, "ex_code": used_ex, "global_index": True, "period": "d", "adjust": adjust, "stale": not out_bars, "warnings": [], "bars": out_bars, "intraday": False, "source": "eltdx:ex" if out_bars else "eltdx:ex:empty", "last_bar_date": out_bars[-1]["date"] if out_bars else None, "notice": _global_notice(code, used_ex, spec)}
    if out_bars:
        _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, memo_key, ctx, q, payload, _TTL_KLINE_S)
    return payload

def build_global_bg(ctx: Any, ts_code: str, limit: int = 120) -> Dict[str, Any]:
    spec = resolve_global(ctx, ts_code) or {}
    code = str(spec.get("code") or ts_code)
    return {"code": code, "name": str(spec.get("name") or code), "global_index": True, "n": 0, "dates": [], "states": [], "covered": 0, "notice": "外盘指数无 A 股 AMV 四态背景带"}

def _norm_intraday_points(raw_pts: Any, raw_slots: Any) -> Tuple[List[str], List[Dict[str, Any]]]:
    pts, derived_slots, cum_vol = [], [], 0.0
    for it in (raw_pts if isinstance(raw_pts, list) else []):
        if not isinstance(it, dict):
            continue
        hm, c = str(it.get("t") or "").strip()[:5], _C._f(it.get("close") if "close" in it else it.get("price"))
        if len(hm) != 5 or hm[2] != ":" or c is None or c <= 0.0:
            continue
        vol, amt, avg = _C._f(it.get("volume")), _C._f(it.get("amount")), _C._f(it.get("avg"))
        v_val, a_val, rc = (float(vol) if (vol is not None and vol >= 0.0) else 0.0), (float(amt) if (amt is not None and amt >= 0.0) else 0.0), round(float(c), 3)
        cum_vol += v_val
        pts.append({"t": hm, "open": _C._r(it.get("open"), 3) or rc, "high": _C._r(it.get("high"), 3) or rc, "low": _C._r(it.get("low"), 3) or rc, "close": rc, "avg": None if (avg is None or avg <= 0.0) else round(float(avg), 3), "volume": round(v_val, 2), "amount": round(a_val, 2), "cum_volume": round(cum_vol, 2)})
        derived_slots.append(hm)
    src = (list(raw_slots) + derived_slots) if (isinstance(raw_slots, list) and raw_slots) else derived_slots
    return list(dict.fromkeys(hm for s in src if len(hm := str(s or "").strip()[:5]) == 5 and hm[2] == ":")), pts

def build_global_intraday(ctx: Any, ts_code: str, date: Optional[str] = None, *, plugin_mode: bool = False, refresh: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    want, today8 = (_C._opt_d8(date, "date") or ""), _C._sim_now(ctx).strftime("%Y%m%d")
    if _C._is_sim_replay(ctx):
        return {"version": "intraday-" + _C.INTRADAY_VERSION, "code": code, "name": name, "ex_code": ex_code, "global_index": True, "ok": False, "stale": True, "sim_sealed": True, "reason": "sim_sealed", "date": want or today8, "adj": "raw", "vol_unit": "股", "source": "sim:sealed", "prev_close": None, "pre_close": None, "last": None, "pct": None, "session": _C._session_obj([]), "auction": [], "points": [], "count": 0, "date_fallback": False, "notice": "时光机回放态已封存外盘分时（防未来剧透）"}
    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday", id(ctx), id(q), code, want, bool(plugin_mode))
    if not refresh and (hit := _C._ttl_get(_MEMO, _MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit
    raw = got if isinstance(got := _C._safe_call(q, "global_ex_intraday", code, query_date=(want or None)), dict) else {}
    used_ex, used_name = str(raw.get("ex_code") or ex_code), str(raw.get("name") or name)
    slots, points = _norm_intraday_points(raw.get("points"), raw.get("slots"))
    res_date, prev_close = _C._d8(raw.get("date") or want), _C._f(raw.get("prev_close"))
    if prev_close is None and points and res_date:
        bars_d, _, _, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=20, spec=spec)
        prev_close = next((round(float(b["c"]), 3) for b in reversed(bars_d) if str(b["t"])[:8] < res_date), None)
    prev_close = prev_close if (prev_close is not None and prev_close > 0.0) else None
    last_px = _C._f(raw.get("last_price"))
    last_px = points[-1]["close"] if ((last_px is None or last_px <= 0.0) and points) else last_px
    pc_out, last_out = _C._r(prev_close, 3), _C._r(last_px, 3)
    payload: Dict[str, Any] = {"version": "intraday-" + _C.INTRADAY_VERSION, "code": code, "name": used_name, "ex_code": used_ex, "global_index": True, "ok": bool(points), "date": res_date or want or today8, "adj": "raw", "stale": not points, "vol_unit": "股", "source": "eltdx:ex" if points else "eltdx:ex:empty", "prev_close": pc_out, "pre_close": pc_out, "last": last_out, "pct": round((last_out / pc_out - 1.0) * 100.0, 4) if (last_out is not None and pc_out) else None, "session": _C._session_obj(slots), "auction": [], "points": points, "count": len(points), "date_fallback": bool(not want and res_date and res_date != today8), "notice": _global_notice(code, used_ex, spec)}
    if not points:
        payload["reason"] = "外盘行情源暂无该日分时数据（可能休市或未收录）"
    else:
        _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, memo_key, ctx, q, payload, _TTL_INTRADAY_HIST_S if want else _TTL_INTRADAY_S)
    return payload

def build_global_intraday_multi(ctx: Any, ts_code: str, days: Any = _C.INTRADAY_MULTI_DEFAULT_DAYS, end: Optional[str] = None, before: Optional[str] = None, after: Optional[str] = None, *, plugin_mode: bool = False, refresh: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    n = _C._clamp_int(days, 1, _C.INTRADAY_MULTI_MAX_DAYS, "days", default=_C.INTRADAY_MULTI_DEFAULT_DAYS)
    end8, before8, after8, today8 = _C._opt_d8(end, "end"), _C._opt_d8(before, "before"), _C._opt_d8(after, "after"), _C._sim_now(ctx).strftime("%Y%m%d")

    def _empty(source: str, reason: str, notice: str, *, sim_sealed: bool = False) -> Dict[str, Any]:
        return {"version": "intraday-multi-" + _C.INTRADAY_VERSION, "code": code, "name": name, "ex_code": ex_code, "global_index": True, "ok": False, "stale": True, "reason": reason, "start": end8 or today8, "end": end8 or today8, "before": before8, "after": after8, "adj": "raw", "vol_unit": "股", "date_fallback": False, "source": source, "more": False, "session": _C._session_obj([]), "days": [], "count": 0, "notice": notice, **({"sim_sealed": True} if sim_sealed else {})}

    if _C._is_sim_replay(ctx):
        return _empty("sim:sealed", "sim_sealed", "时光机回放态已封存外盘多日分时（防未来剧透）", sim_sealed=True)
    q = getattr(ctx, "quotes", None)
    memo_key = ("intraday_multi", id(ctx), id(q), code, n, end8 or "", before8 or "", after8 or "")
    if not refresh and (hit := _C._ttl_get(_MEMO, _MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit
    if not callable(getattr(q, "global_ex_intraday", None)):
        return _empty("none", "eltdx 扩展分时通道不可用", _global_notice(code, ex_code, spec))

    daily_bars, used_ex, used_name, _, _ = _fetch_ex_kline_bars(ctx, code, "d", need=max(120, n + 10), spec=spec)
    close_by_day = {str(b["t"])[:8]: float(b["c"]) for b in daily_bars}
    ordered_days = sorted(close_by_day)
    target_days = _C._date_window(ordered_days, n, end8, before8, after8)
    blocks, seen_dates, best_slots, last_close = [], set(), [], None
    query_list: List[Optional[str]] = list(target_days) if target_days else [None]
    for idx, d8 in enumerate(query_list):
        raw = _C._safe_call(q, "global_ex_intraday", code, query_date=d8)
        if d8 and (not isinstance(raw, dict) or not raw.get("points")) and idx == len(query_list) - 1 and not (end8 or before8 or after8):
            raw = _C._safe_call(q, "global_ex_intraday", code, query_date=None)
        if not isinstance(raw, dict):
            continue
        used_ex, used_name = (str(raw["ex_code"]) if raw.get("ex_code") else used_ex), (str(raw["name"]) if raw.get("name") else used_name)
        slots, pts = _norm_intraday_points(raw.get("points"), raw.get("slots"))
        if not pts or (b_date := (_C._d8(raw.get("date") or d8 or today8) or (d8 or today8))) in seen_dates:
            continue
        seen_dates.add(b_date)
        if len(slots) >= len(best_slots):
            best_slots = slots
        pc = _C._f(raw.get("prev_close"))
        if (pc is None or pc <= 0.0) and d8:
            prev_ds = [x for x in ordered_days if x < b_date]
            pc = close_by_day[prev_ds[-1]] if prev_ds else last_close
        blocks.append({"date": b_date, "source": "eltdx:ex", "prev_close": round(float(pc), 3) if (pc is not None and pc > 0.0) else None, "points": pts, "count": len(pts)})
        last_close = pts[-1]["close"]

    blocks.sort(key=lambda x: x["date"])
    payload: Dict[str, Any] = {"version": "intraday-multi-" + _C.INTRADAY_VERSION, "code": code, "name": used_name, "ex_code": used_ex, "global_index": True, "ok": bool(blocks), "start": blocks[0]["date"] if blocks else (end8 or today8), "end": blocks[-1]["date"] if blocks else (end8 or today8), "before": before8, "after": after8, "adj": "raw", "stale": not blocks, "vol_unit": "股", "date_fallback": bool(not end8 and blocks and blocks[-1]["date"] != today8), "source": "eltdx:ex" if blocks else "eltdx:ex:empty", "more": len(target_days) >= n and len(ordered_days) > len(target_days), "session": _C._session_obj(best_slots), "days": blocks, "count": sum(int(b["count"]) for b in blocks), "notice": _global_notice(code, used_ex, spec)}
    if blocks:
        _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, memo_key, ctx, q, payload, _TTL_INTRADAY_S)
    return payload

def build_global_quote5(ctx: Any, ts_code: str, *, include_ok: bool = False) -> Dict[str, Any]:
    spec, code, ex_code, name = _require_global(ctx, ts_code)
    dec = int(spec.get("decimals") or 2)
    base: Dict[str, Any] = {"code": code, "name": name, "ex_code": ex_code, "global_index": True, "price": None, "last": None, "pre_close": None, "open": None, "high": None, "low": None, "change": None, "change_pct": None, "limit_up": None, "limit_down": None, "quote_time": None, "asks": [], "bids": [], "stats": dict.fromkeys(("now_vol", "total_vol", "outer", "inner", "turnover", "vol_ratio"), None), "ticks": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:ex"}
    if _C._is_sim_replay(ctx):
        return {**base, "source": "sim:sealed", "sim_sealed": True, **({"ok": False} if include_ok else {})}
    q, memo_key = getattr(ctx, "quotes", None), ("quote5", id(ctx), id(getattr(ctx, "quotes", None)), code, bool(include_ok))
    if (hit := _C._ttl_get(_MEMO, _MEMO_LOCK, memo_key, ctx, q)) is not None:
        return hit
    item = None
    if isinstance(qmap := _C._safe_call(q, "global_ex_quote", [code]), dict):
        cand = qmap.get(code) or qmap.get(ex_code) or (next(iter(qmap.values()), None) if len(qmap) == 1 else None)
        item = cand if isinstance(cand, dict) else None
    if item is not None:
        for k in ("name", "ex_code", "source"):
            if item.get(k):
                base[k] = str(item[k])
        for k in ("price", "open", "high", "low"):
            if (v := _C._f(item.get(k))) is not None and v > 0.0:
                base[k] = round(v, dec)
        base["last"] = base["price"]
        if (pre := _C._f(item.get("prev_close") if "prev_close" in item else item.get("pre_close"))) is not None and pre > 0.0:
            base["pre_close"] = round(pre, dec)
        pct = _C._f(item.get("change_pct"))
        if base["last"] is not None and base["pre_close"]:
            ch = base["last"] - base["pre_close"]
            base.update(change=round(ch, dec), change_pct=round(pct, 3) if pct is not None else round(ch / base["pre_close"] * 100.0, 3))
        elif pct is not None:
            base["change_pct"] = round(pct, 3)
        if item.get("asof"):
            base["asof"] = base["quote_time"] = str(item["asof"])
    if include_ok:
        base["ok"] = base["last"] is not None
    if base["last"] is not None:
        _C._ttl_put(_MEMO, _MEMO_LOCK, _MEMO_MAX, memo_key, ctx, q, base, _TTL_QUOTE5_S)
    return base

def build_global_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None, *, plugin_mode: bool = False) -> Dict[str, Any]:
    spec, digits = (resolve_global(ctx, ts_code) or {}), "".join(ch for ch in str(until or "") if ch.isdigit())
    extra = {"ok": False, "until": f"{digits[:2]}:{digits[2:4]}" if len(digits) >= 4 else None} if plugin_mode else {}
    return {"code": str(spec.get("code") or ts_code), "global_index": True, "buckets": [], "max_v": 0, "total_v": 0, "pre_close": None, "limit_up": None, "limit_down": None, "asof": _C._sim_now_str(ctx), "source": "eltdx:ex:none", **extra}

def build_global_volume_ticks(ctx: Any, ts_code: str, *, plugin_mode: bool = False) -> Dict[str, Any]:
    spec = resolve_global(ctx, ts_code) or {}
    return {"code": str(spec.get("code") or ts_code), "global_index": True, "pre_close": None, "limit_up": None, "limit_down": None, "rows": [], "asof": _C._sim_now_str(ctx), "source": "eltdx:ex:none"}

def build_global_sparks_entry(ctx: Any, code: str, tail: int, limit: int, want_ohlcv: bool) -> Optional[Dict[str, Any]]:
    if _C._is_sim_replay(ctx) or (spec := resolve_global(ctx, code)) is None:
        return None
    lim = max(8, min(1000, int(limit or 160)))
    tl = max(2, min(lim, int(tail or 45)))
    all_bars, _, _, _, _ = _fetch_ex_kline_bars(ctx, str(spec["code"]), "d", need=lim + _C.YELLOW_WARMUP, spec=spec)
    if not all_bars:
        return None
    cut, yellow, white = _yw_pair(ctx, all_bars, lim)
    bars = cut[-tl:]
    n = len(bars)
    item: Dict[str, Any] = {"t": str(bars[-1]["t"])[:8] if bars else None, "c": [round(float(b["c"]), 3) for b in bars], "y": [_C._r(v, 3) for v in yellow[-tl:]], "w": [_C._r(v, 3) for v in white[-tl:]], "a": [None] * n, "m": [None] * n, "aw": [None] * n}
    if want_ohlcv:
        item.update({k: [round(float(b[k]), 3) for b in bars] for k in ("o", "h", "l")}, v=[round(float(b.get("v") or 0.0), 3) for b in bars])
    return item
