# -*- coding: utf-8 -*-
"""多指数龙队穿透率 · 盘中分时追踪只读视图装配（严格零 arch_guard R1–R6 违规）。"""
from __future__ import annotations

import datetime as dt
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_PV = load_sibling_module(__file__, __package__ or "", "intraday", "penetration_view")

SESSION_SLOTS: Tuple[str, ...] = tuple(
    f"{h:02d}:{m:02d}" for h, m0, m1 in ((9, 31, 59), (10, 0, 59), (11, 0, 30), (13, 1, 59), (14, 0, 59), (15, 0, 0)) for m in range(m0, m1 + 1)
)
SLOT_INDEX: Dict[str, int] = {t: i for i, t in enumerate(SESSION_SLOTS)}
MIDDAY_LAST_IDX: int = SLOT_INDEX["11:30"]
ETF_SURGE_MIN_AMT_YI: float = 0.25
ETF_SURGE_MIN_RATIO: float = 3.5
ETF_SURGE_MERGE_GAP: int = 3

def _build_u_curve_weights() -> Tuple[float, ...]:
    raw = [(0.22 / 30.0 if m <= 600 else 0.32 / 90.0 if m <= 690 else 0.30 / 90.0 if m <= 870 else 0.16 / 30.0) for m in (int(t[:2]) * 60 + int(t[3:5]) for t in SESSION_SLOTS)]
    s = sum(raw) or 1.0
    return tuple(w / s for w in raw)

U_CURVE_WEIGHTS: Tuple[float, ...] = _build_u_curve_weights()
_CORE_RAW = (
    ("000300.SH", "sh000300", "沪深300", "沪深300", "大盘蓝筹", (("510300", "510300.SH", "沪深300ETF华泰柏", 72.87), ("159919", "159919.SZ", "沪深300ETF嘉实", 24.53), ("510310", "510310.SH", "沪深300ETF易方达", 24.05), ("510330", "510330.SH", "沪深300ETF华夏", 20.56))),
    ("000016.SH", "sh000016", "上证50", "上证50", "大盘蓝筹", (("510050", "510050.SH", "上证50ETF华夏", 36.20), ("510100", "510100.SH", "上证50ETF易方达", 1.68))),
    ("000905.SH", "sh000905", "中证500", "中证500", "中盘500", (("510500", "510500.SH", "中证500ETF南方", 51.45), ("159922", "159922.SZ", "中证500ETF嘉实", 7.64), ("512500", "512500.SH", "中证500ETF华夏", 4.61))),
    ("000852.SH", "sh000852", "中证1000", "中证1000", "小盘1000", (("512100", "512100.SH", "中证1000ETF南方", 66.21), ("159845", "159845.SZ", "中证1000ETF华夏", 21.34), ("560010", "560010.SH", "中证1000ETF广发", 18.32), ("159629", "159629.SZ", "中证1000ETF富国", 5.30))),
    ("000688.SH", "sh000688", "科创50", "科创50", "双创成长", (("588000", "588000.SH", "科创50ETF华夏", 112.04), ("588080", "588080.SH", "科创50ETF易方达", 57.60), ("588050", "588050.SH", "科创50ETF工银", 5.35))),
    ("399006.SZ", "sz399006", "创业板指", "创业板", "双创成长", (("159915", "159915.SZ", "创业板ETF易方达", 135.48), ("159952", "159952.SZ", "创业板ETF广发", 20.44), ("159977", "159977.SZ", "创业板ETF天弘", 5.12))),
)
CORE_INDEX_DEFS: Tuple[Dict[str, Any], ...] = tuple({"id": cid, "glb": glb, "name": nm, "short_name": snm, "index_code": cid, "style": st, "default_etfs": etfs} for cid, glb, nm, snm, st, etfs in _CORE_RAW)
ALL_A_DEF: Dict[str, Any] = {"id": "all_a", "glb": "sh880008", "name": "全A龙队宽基", "short_name": "全A", "index_code": "880008.SH", "style": "四象限汇总"}
STYLE_ORDER: Tuple[str, ...] = ("大盘蓝筹", "中盘500", "小盘1000", "双创成长")
DEFAULT_ORDER: Tuple[str, ...] = ("all_a",) + tuple(d["id"] for d in CORE_INDEX_DEFS)

_BASELINE_CACHE: Dict[str, Any] = {}
_RESP_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_RESP_CACHE_MAX, _LIVE_TTL_S, _POST_TTL_S = 64, 20.0, 180.0
_FORCE_MIN_INTERVAL_S, _WAIT_INFLIGHT_S = 5.0, 14.0
_RESP_LOCK = threading.Lock()
_INFLIGHT: Dict[str, threading.Event] = {}

def clear_cache() -> None:
    with _RESP_LOCK:
        _BASELINE_CACHE.clear(); _RESP_CACHE.clear(); _INFLIGHT.clear()
def _norm_d8(raw: Any) -> str: d = "".join(ch for ch in str(raw or "") if ch.isdigit()); return d[:8] if len(d) >= 8 else ""
def _d8_to_iso(d8: str) -> str: return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""
def _u_curve_min_map(avg20_yi: float) -> Dict[str, float]: return {t: avg20_yi * U_CURVE_WEIGHTS[i] for i, t in enumerate(SESSION_SLOTS)}
def _unavail(reason: str, pen_rank: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    out: Dict[str, Any] = {"ok": True, "available": False, "schema": 1, "reason": reason}
    if pen_rank is not None: out["pen_rank"] = pen_rank
    return out

def _ts_to_glb(ts_code: str) -> str:
    s = str(ts_code or "").strip().upper()
    if "." in s:
        c, ex = s.split(".", 1)
        return f"{ex.lower()}{c}"
    return s.lower() if s.startswith(("SH", "SZ")) else (("sh" if s.startswith(("5", "6", "9", "000")) else "sz") + s)

def _extract_bar(b: Any) -> Optional[Tuple[str, str, float, float, Optional[float]]]:
    if b is None: return None
    if isinstance(b, dict):
        t_raw = str(b.get("t") or "").strip()
        parts = t_raw.split()
        if len(parts) >= 2: d8, hhmm = _norm_d8(parts[0]), parts[1][:5]
        elif len(t_raw) == 5 and t_raw[2] == ":": d8, hhmm = "", t_raw
        else: return None
        try: close, amt = float(b.get("c") if b.get("c") is not None else b.get("close") or 0.0), float(b.get("amount") or 0.0)
        except (TypeError, ValueError): return None
        pc_raw = b.get("pc")
        try: pc = float(pc_raw) if (pc_raw is not None and float(pc_raw) > 0) else None
        except (TypeError, ValueError): pc = None
        return (d8, hhmm, close, max(0.0, amt), pc) if (close > 0 and hhmm in SLOT_INDEX) else None
    t_obj = getattr(b, "time", None)
    if not hasattr(t_obj, "strftime") or (hhmm := t_obj.strftime("%H:%M")) not in SLOT_INDEX: return None
    try: close, amt = float(getattr(b, "close", 0.0) or 0.0), float(getattr(b, "amount", 0.0) or 0.0)
    except (TypeError, ValueError): return None
    return (t_obj.strftime("%Y%m%d"), hhmm, close, max(0.0, amt), None) if close > 0 else None

def _load_artifact_safe(ctx: Any) -> Optional[Dict[str, Any]]:
    try:
        doc = _PV.load_artifact(ctx)
        return doc if isinstance(doc, dict) else None
    except Exception:  # noqa: BLE001
        return None

def _resolve_baskets(ctx: Any, doc: Optional[Dict[str, Any]] = None, *, pit_cutoff_d8: str = "") -> Tuple[List[Dict[str, Any]], str]:
    src_doc = doc if doc is not None else _load_artifact_safe(ctx)
    art_asof = _norm_d8(((src_doc or {}).get("meta") or {}).get("as_of"))
    seal_future_avg20 = bool(pit_cutoff_d8 and art_asof and pit_cutoff_d8 < art_asof)
    vb_by_id = {} if seal_future_avg20 else {str(x["id"]): x for x in (((src_doc or {}).get("volume_baselines") or {}).get("indices") or []) if isinstance(x, dict) and x.get("id")}
    baskets, sig_parts = [], []
    for cdef in CORE_INDEX_DEFS:
        idx_id, vb = cdef["id"], vb_by_id.get(cdef["id"])
        etfs = [
            {"code": str(e["code"]), "ts_code": str(e["ts_code"]), "glb": _ts_to_glb(str(e["ts_code"])), "name": str(e.get("name") or e["code"]), "avg20_yi": max(0.1, float(e.get("avg20_yi") or 1.0))}
            for e in ((vb.get("etfs") if vb and isinstance(vb.get("etfs"), list) else []) or [])
            if isinstance(e, dict) and e.get("huijin_core") and e.get("code") and e.get("ts_code")
        ] or [{"code": c6, "ts_code": tsc, "glb": _ts_to_glb(tsc), "name": nm, "avg20_yi": float(a20)} for c6, tsc, nm, a20 in cdef["default_etfs"]]
        sig_parts.append(idx_id + ":" + ",".join(e["code"] for e in etfs))
        baskets.append({k: cdef[k] for k in ("id", "glb", "name", "short_name", "index_code", "style")} | {"etfs": etfs})
    return baskets, "|".join(sig_parts)

def _build_pen_rank_and_cal(doc: Optional[Dict[str, Any]], *, cutoff_d8: str = "", anchor_d8: str = "", strict_before: bool = False) -> Tuple[Dict[str, Any], str]:
    """装配纯粹汇金核心宽基（全A + 6大核心）的穿透率与3年历史分位速览，并推导上一交易日（严格零前视）。"""
    if not isinstance(doc, dict):
        return {"available": False, "as_of": "", "items": []}, ""
    cutoff_iso = _d8_to_iso(cutoff_d8) if cutoff_d8 else ""
    anchor_iso = _d8_to_iso(anchor_d8) if anchor_d8 else ""
    indices_map = doc.get("indices") or {}
    cal_ser = (indices_map.get("000300.SH") or indices_map.get("all_a") or {}).get("series") or []
    cal_dates = sorted({str(pt.get("d") or "") for pt in cal_ser if isinstance(pt, dict) and pt.get("d")})
    prev_d8 = ""
    if anchor_iso and cal_dates:
        prior_cal = [d for d in cal_dates if d < anchor_iso]
        if prior_cal: prev_d8 = _norm_d8(prior_cal[-1])
    items, latest_asof = [], ""
    for idx_id in DEFAULT_ORDER:
        it = indices_map.get(idx_id)
        if not isinstance(it, dict): continue
        ser = it.get("series") or []
        if cutoff_iso:
            ser = [pt for pt in ser if isinstance(pt, dict) and (str(pt.get("d") or "") < cutoff_iso if strict_before else str(pt.get("d") or "") <= cutoff_iso)]
        orig_lt = it.get("latest") or {}
        lt = dict(orig_lt) if (ser and not cutoff_iso and orig_lt.get("date") == ser[-1].get("d")) else (
            dict(orig_lt) if (ser and cutoff_iso and orig_lt.get("date") == ser[-1].get("d")) else _PV._recompute_latest(ser, str(it.get("precision_grade") or "A"))
        )
        if not lt: continue
        d_str = str(lt.get("date") or "")
        if d_str > latest_asof: latest_asof = d_str
        items.append({
            "id": idx_id,
            "name": str(it.get("name") or idx_id),
            "short_name": "全A宽基" if idx_id == "all_a" else str(it.get("short_name") or it.get("name") or idx_id),
            "index_code": str(it.get("index_code") or ("880008.SH" if idx_id == "all_a" else idx_id)),
            "precision_grade": str(it.get("precision_grade") or "A"),
            "pen_pct": lt.get("pen_pct"),
            "pctile_3y": lt.get("pctile_3y"),
            "chg_1d_pp": lt.get("chg_1d_pp"),
            "aum_yi": lt.get("aum_yi"),
            "index_close": lt.get("index_close"),
            "date": d_str,
        })
    as_of = latest_asof or (str((doc.get("meta") or {}).get("as_of") or "") if not cutoff_iso else "")
    return {"available": bool(items), "as_of": as_of, "items": items}, prev_d8

def _is_postclose_now(ctx: Any) -> bool:
    fn = getattr(getattr(ctx, "trade_clock", None), "postclose", None)
    try:
        if callable(fn): return bool(fn())
    except Exception: pass  # noqa: BLE001
    now = dt.datetime.now()
    mins = now.hour * 60 + now.minute
    return now.weekday() >= 5 or mins < 565 or mins >= 901

def _unique_etfs(baskets: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for b in baskets:
        for e in b["etfs"]:
            if e["glb"] not in seen: seen.add(e["glb"]); out.append(e)
    return out

def _collect_bar_map(rows: Any, *, filter_d8: str = "", cutoff_hhmm: str = "") -> Tuple[Dict[str, Tuple[float, float]], Optional[float]]:
    m, pc = {}, None
    for row in rows or ():
        ex = _extract_bar(row)
        if not ex or (filter_d8 and ex[0] and ex[0] != filter_d8) or (cutoff_hhmm and ex[1] > cutoff_hhmm): continue
        m[ex[1]] = (ex[2], ex[3] / 1e8)
        if ex[4] is not None: pc = ex[4]
    return m, pc

def _fetch_live_data(quotes: Any, baskets: List[Dict[str, Any]], basket_sig: str) -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], str, str]:
    idx_glbs, etf_defs = [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets], _unique_etfs(baskets)
    all_glbs = idx_glbs + [e["glb"] for e in etf_defs]
    mb_fn, mbd_fn = getattr(quotes, "minute_bars", None), getattr(quotes, "minute_bars_days", None)
    if not callable(mb_fn) and not callable(mbd_fn): return "", {}, {}, {}, {}, "", "u_curve_avg20"
    probe_rows = mb_fn("sh000300") if callable(mb_fn) else []
    latest_d8 = next((ex[0] for row in reversed(probe_rows or ()) if (ex := _extract_bar(row)) and ex[0]), "")
    if not latest_d8 and callable(mbd_fn):
        probe_days = mbd_fn("sh000300", days=2) or {}
        latest_d8 = sorted(probe_days.keys())[-1] if probe_days else ""
    if not latest_d8: return "", {}, {}, {}, {}, "", "u_curve_avg20"

    cache_key, cached_base = f"{latest_d8}|{basket_sig}", _BASELINE_CACHE.get(f"{latest_d8}|{basket_sig}")
    bars_by_glb, prev_close, base_min, prev_day_min, prev_d8, has_5d = {}, {}, {}, {}, "", False
    def _fill_single(glb: str) -> None:
        m, pc = _collect_bar_map(probe_rows if (glb == "sh000300" and probe_rows) else (mb_fn(glb) if callable(mb_fn) else []), filter_d8=latest_d8)
        if m: bars_by_glb[glb] = m
        if pc is not None and glb not in prev_close: prev_close[glb] = pc

    if cached_base is not None:
        prev_close = dict(cached_base["prev_close"])
        base_min, prev_day_min = cached_base["base_min"], cached_base.get("prev_day_min") or {}
        prev_d8, has_5d = str(cached_base.get("prev_d8") or ""), bool(cached_base["has_5d"])
        for glb in all_glbs: _fill_single(glb)
    else:
        if callable(mbd_fn):
            etf_by_glb = {e["glb"]: e for e in etf_defs}
            for glb in all_glbs:
                is_etf = glb in etf_by_glb
                dmap = mbd_fn(glb, days=6 if is_etf else 2) or {}
                m, pc = _collect_bar_map(dmap.get(latest_d8))
                if m: bars_by_glb[glb] = m
                if pc is not None: prev_close[glb] = pc
                prior = sorted(d for d in dmap if d < latest_d8)[-5:]
                if prior:
                    if not prev_d8 or prior[-1] > prev_d8: prev_d8 = prior[-1]
                    if (lc := next((ex[2] for row in reversed(dmap[prior[-1]] or ()) if (ex := _extract_bar(row))), None)) is not None:
                        prev_close[glb] = lc
                if is_etf:
                    if prior:
                        has_5d = True
                        slot_sums: Dict[str, float] = {}
                        p_last_d8 = prior[-1]
                        p_last_map: Dict[str, float] = {}
                        for pd8 in prior:
                            for row in dmap[pd8] or ():
                                if (ex := _extract_bar(row)):
                                    amt_y = ex[3] / 1e8
                                    slot_sums[ex[1]] = slot_sums.get(ex[1], 0.0) + amt_y
                                    if pd8 == p_last_d8: p_last_map[ex[1]] = amt_y
                        base_min[glb] = {t: slot_sums.get(t, 0.0) / float(len(prior)) for t in SESSION_SLOTS}
                        if p_last_map: prev_day_min[glb] = p_last_map
                    else:
                        base_min[glb] = _u_curve_min_map(etf_by_glb[glb]["avg20_yi"])
        if callable(mb_fn):
            for glb in all_glbs:
                if glb not in bars_by_glb: _fill_single(glb)
            for e in etf_defs: base_min.setdefault(e["glb"], _u_curve_min_map(e["avg20_yi"]))
        _BASELINE_CACHE.clear()
        _BASELINE_CACHE[cache_key] = {"ts": time.time(), "prev_close": dict(prev_close), "base_min": base_min, "prev_day_min": prev_day_min, "prev_d8": prev_d8, "has_5d": has_5d}
    for glb, m in bars_by_glb.items():
        if glb not in prev_close and m: prev_close[glb] = m[min(m)][0]
    return latest_d8, bars_by_glb, prev_close, base_min, prev_day_min, prev_d8, ("5d_same_min" if has_5d else "u_curve_avg20")

def _pit_daily_avg20(quotes: Any, glb: str, target_d8: str) -> Optional[float]:
    db_fn = getattr(quotes, "daily_bars", None)
    if not callable(db_fn) or not target_d8: return None
    try: rows = db_fn(glb, 30) or []
    except TypeError:
        try: rows = db_fn(glb, count=30) or []
        except Exception: return None  # noqa: BLE001
    except Exception: return None  # noqa: BLE001
    amts: List[float] = []
    for r in rows:
        d_raw = r.get("date") or r.get("time") if isinstance(r, dict) else getattr(r, "date", None) or getattr(r, "time", None)
        d8 = d_raw.strftime("%Y%m%d") if hasattr(d_raw, "strftime") else _norm_d8(d_raw)
        if not d8 or d8 >= target_d8: continue
        a_raw = r.get("amount") if isinstance(r, dict) else getattr(r, "amount", None)
        try: a_yi = float(a_raw or 0.0) / 1e8
        except (TypeError, ValueError): a_yi = 0.0
        if a_yi > 0: amts.append(a_yi)
    return max(0.1, sum(amts[-20:]) / len(amts[-20:])) if amts else None

def _fetch_history_data(quotes: Any, baskets: List[Dict[str, Any]], target_d8: str, cutoff_hhmm: str = "") -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], Dict[str, Dict[str, float]], str, str]:
    mh_fn = getattr(quotes, "minute_bars_history", None)
    if not callable(mh_fn) or not target_d8: return target_d8, {}, {}, {}, {}, "", "u_curve_avg20"
    etf_defs, bars_by_glb, prev_close = _unique_etfs(baskets), {}, {}
    for e in etf_defs:
        if (pit_a20 := _pit_daily_avg20(quotes, e["glb"], target_d8)) is not None:
            e["avg20_yi"] = pit_a20
    for glb in [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets] + [e["glb"] for e in etf_defs]:
        try: rows = mh_fn(glb, target_d8) or []
        except Exception: rows = []  # noqa: BLE001
        m, pc = _collect_bar_map(rows, cutoff_hhmm=cutoff_hhmm)
        if m: bars_by_glb[glb], prev_close[glb] = m, (pc if pc is not None else m[min(m)][0])
    return target_d8, bars_by_glb, prev_close, {e["glb"]: _u_curve_min_map(e["avg20_yi"]) for e in etf_defs}, {}, "", "u_curve_avg20"

def _classify_event_tag(hhmm: str, idx_pct: Optional[float]) -> str:
    return "尾盘放量" if hhmm >= "14:30" else ("弱势放量" if (idx_pct is not None and idx_pct <= -0.30) else ("强势放量" if (idx_pct is not None and idx_pct >= 0.40) else "脉冲放量"))

def _bar_dict(amt: float, base: float, idx_pct: Optional[float], etf_pct: Optional[float], prem_bp: Optional[float]) -> Dict[str, Any]:
    return {"a": round(amt, 3), "b": round(base, 3), "i": round(idx_pct, 2) if idx_pct is not None else None, "e": round(etf_pct, 2) if etf_pct is not None else None, "p": round(prem_bp, 1) if prem_bp is not None else None}

def _build_etf_surge_segments(times: Sequence[str], m_amt: Sequence[float], m_base: Sequence[float], m_prem_bp: Sequence[Optional[float]], avg20_yi: float = 10.0) -> List[Dict[str, Any]]:
    hits: List[Tuple[int, float, float, bool]] = []
    base_floor = max(0.02, min(0.12, avg20_yi / 240.0 * 0.35))
    thr_amt = max(ETF_SURGE_MIN_AMT_YI, min(0.75, avg20_yi * 0.01))
    for k, amt in enumerate(m_amt):
        base = max(m_base[k], base_floor)
        ratio = (amt / base) if base > 1e-6 else 0.0
        if amt >= thr_amt and ratio >= ETF_SURGE_MIN_RATIO:
            prem = m_prem_bp[k]
            is_prot = (prem is not None and prem > 0.0) or times[k] >= "14:30"
            hits.append((k, amt, ratio, is_prot))
    if not hits: return []
    segs: List[Dict[str, Any]] = []
    s_i, e_i, sum_a, pk_r, prot = hits[0][0], hits[0][0], hits[0][1], hits[0][2], hits[0][3]
    for k, amt, ratio, is_prot in hits[1:]:
        same_half = (e_i <= MIDDAY_LAST_IDX and k <= MIDDAY_LAST_IDX) or (e_i > MIDDAY_LAST_IDX and k > MIDDAY_LAST_IDX)
        if same_half and (k - e_i) <= (ETF_SURGE_MERGE_GAP + 1):
            for mid in range(e_i + 1, k): sum_a += m_amt[mid]
            e_i, sum_a, pk_r, prot = k, sum_a + amt, max(pk_r, ratio), (prot or is_prot)
        else:
            segs.append({"s": s_i, "e": e_i, "t0": times[s_i], "t1": times[e_i], "amt_yi": round(sum_a, 3), "peak_r": round(pk_r, 2), "protect": prot})
            s_i, e_i, sum_a, pk_r, prot = k, k, amt, ratio, is_prot
    segs.append({"s": s_i, "e": e_i, "t0": times[s_i], "t1": times[e_i], "amt_yi": round(sum_a, 3), "peak_r": round(pk_r, 2), "protect": prot})
    return segs

def _make_index_entry(meta_def: Dict[str, Any], etf_rows: List[Dict[str, Any]], out_bars: List[Dict[str, Any]], *, amt_yi: float, base_yi: float, avg20_yi: float, peak_t: str, peak_amt: float, peak_ratio: float, surge_2x: int, prev_yi: Optional[float] = None) -> Dict[str, Any]:
    last_bar, cum_ratio = (out_bars[-1] if out_bars else {}), ((amt_yi / base_yi) if base_yi > 1e-6 else None)
    prev_diff = round((amt_yi / prev_yi - 1.0) * 100.0, 2) if (prev_yi is not None and prev_yi > 1e-6) else None
    return {
        "id": meta_def["id"], "name": meta_def["name"], "short_name": meta_def["short_name"], "index_code": meta_def["index_code"],
        "style": meta_def["style"], "etf_count": len(etf_rows), "etfs": etf_rows, "bars": out_bars,
        "summary": {
            "amt_yi": round(amt_yi, 2), "base_cum_yi": round(base_yi, 2), "avg20_yi": round(avg20_yi, 2),
            "prev_same_time_yi": round(prev_yi, 2) if prev_yi is not None else None, "prev_diff_pct": prev_diff,
            "cum_ratio": round(cum_ratio, 2) if cum_ratio is not None else None,
            "idx_pct": last_bar.get("i"), "basket_pct": last_bar.get("e"), "prem_bp": last_bar.get("p"),
            "peak_min_t": peak_t, "peak_min_amt_yi": round(peak_amt, 2), "peak_min_ratio": round(peak_ratio, 2), "surge_bars_2x": surge_2x,
        },
    }

def build_penetration_intraday_response(ctx: Any, *, date: str = "", force: bool = False, sim_replay: bool = False, watermark8: str = "", as_of_date: str = "", as_of_time: str = "") -> Dict[str, Any]:
    """装配 GET /api/p/intraday/penetration-intraday 响应（零写盘、缺行情降级不 500）。"""
    art_doc = _load_artifact_safe(ctx)
    req_d8 = _norm_d8(date)
    wm_only_d8 = _norm_d8(watermark8)
    replay_d8 = _norm_d8(as_of_date) or wm_only_d8
    if sim_replay and replay_d8:
        eff_req_d8 = req_d8 if (req_d8 and req_d8 < replay_d8) else replay_d8
        cutoff_hhmm = "" if (req_d8 and req_d8 < replay_d8) else str(as_of_time or "15:00:00")[:5]
        pen_cutoff_d8 = min(eff_req_d8, wm_only_d8) if wm_only_d8 else eff_req_d8
        pen_strict_before = bool(cutoff_hhmm and cutoff_hhmm < "15:00" and (not wm_only_d8 or pen_cutoff_d8 >= eff_req_d8))
        anchor_hint_d8 = replay_d8
    else:
        eff_req_d8, cutoff_hhmm = req_d8, ""
        pen_cutoff_d8, pen_strict_before, anchor_hint_d8 = req_d8, False, ""

    if (quotes := getattr(ctx, "quotes", None)) is None:
        pr, _ = _build_pen_rank_and_cal(art_doc, cutoff_d8=pen_cutoff_d8, anchor_d8=anchor_hint_d8, strict_before=pen_strict_before)
        return _unavail("盘中行情通道未就绪（ctx.quotes 不可用）", pen_rank=pr)

    is_postclose, now_ts = _is_postclose_now(ctx), time.time()
    resp_key, ttl = f"{eff_req_d8}|{int(bool(sim_replay))}|{replay_d8}|{wm_only_d8}|{cutoff_hhmm}", (_POST_TTL_S if (is_postclose or sim_replay or eff_req_d8) else _LIVE_TTL_S)
    stale_doc: Optional[Dict[str, Any]] = None
    with _RESP_LOCK:
        cached = _RESP_CACHE.get(resp_key)
        if cached is not None:
            age = now_ts - cached[0]
            if age < ttl and (not force or age < _FORCE_MIN_INTERVAL_S):
                return cached[1]
            stale_doc = cached[1]
        wait_ev = _INFLIGHT.get(resp_key)
        if wait_ev is None:
            leader_ev = threading.Event()
            _INFLIGHT[resp_key] = leader_ev
        else:
            leader_ev = None
    if wait_ev is not None:
        if stale_doc is not None: return stale_doc
        wait_ev.wait(timeout=_WAIT_INFLIGHT_S)
        with _RESP_LOCK: hit = _RESP_CACHE.get(resp_key)
        return hit[1] if hit is not None else _unavail("盘中追踪数据正在刷新中，请稍候重试")

    try:
        baskets, basket_sig = _resolve_baskets(ctx, doc=art_doc, pit_cutoff_d8=eff_req_d8 if (sim_replay or eff_req_d8) else "")
        use_history = bool(sim_replay) or (bool(eff_req_d8) and eff_req_d8 != dt.datetime.now().strftime("%Y%m%d"))
        if use_history:
            trade_d8, bars_by_glb, prev_close, base_min, prev_day_min, live_prev_d8, baseline_src = _fetch_history_data(quotes, baskets, eff_req_d8, cutoff_hhmm=cutoff_hhmm)
        else:
            trade_d8, bars_by_glb, prev_close, base_min, prev_day_min, live_prev_d8, baseline_src = _fetch_live_data(quotes, baskets, basket_sig)
            if eff_req_d8 and trade_d8 and eff_req_d8 != trade_d8:
                baskets, _ = _resolve_baskets(ctx, doc=art_doc, pit_cutoff_d8=eff_req_d8)
                trade_d8, bars_by_glb, prev_close, base_min, prev_day_min, live_prev_d8, baseline_src = _fetch_history_data(quotes, baskets, eff_req_d8)

        anchor_d8 = replay_d8 if (sim_replay and replay_d8) else (live_prev_d8 and not eff_req_d8 and trade_d8 or trade_d8 or eff_req_d8)
        if not sim_replay and eff_req_d8:
            try:
                probe_live = getattr(quotes, "minute_bars", None)
                if callable(probe_live):
                    ld8 = next((ex[0] for r in reversed(probe_live("sh000300") or ()) if (ex := _extract_bar(r)) and ex[0]), "")
                    if ld8 and ld8 >= eff_req_d8: anchor_d8 = ld8
            except Exception: pass  # noqa: BLE001
        pen_rank, cal_prev_d8 = _build_pen_rank_and_cal(art_doc, cutoff_d8=pen_cutoff_d8 or trade_d8, anchor_d8=anchor_d8 or trade_d8, strict_before=pen_strict_before)
        prev_d8 = live_prev_d8 or cal_prev_d8

        if not bars_by_glb:
            if stale_doc is not None: return stale_doc
            msg = f"当前回放时刻（{cutoff_hhmm}）尚未开盘，09:31 起自动追踪宽基 ETF 放量脉冲" if (sim_replay and cutoff_hhmm and cutoff_hhmm < "09:31") else f"未获取到 {trade_d8 or '当日'} 的宽基 ETF 盘中分钟线数据"
            return _unavail(msg, pen_rank=pen_rank)

        if (max_slot_idx := max((SLOT_INDEX.get(hhmm, -1) for m in bars_by_glb.values() for hhmm in m), default=-1)) < 0:
            return stale_doc if stale_doc is not None else _unavail("盘中交易时段（09:31–15:00）暂无有效分钟线", pen_rank=pen_rank)

        times = list(SESSION_SLOTS[: max_slot_idx + 1])
        n_bars, asof = len(times), times[-1]
        has_prev_day = bool(prev_day_min)
        indices_out, timeline_raw, all_etfs_rows, all_avg20 = {}, [], [], 0.0
        style_agg = {s: {"amt_yi": 0.0, "base_yi": 0.0, "w_pct_num": 0.0, "w_pct_den": 0.0} for s in STYLE_ORDER}
        all_amt, all_base, all_etf_w_num, all_etf_w_den = [0.0] * n_bars, [0.0] * n_bars, [0.0] * n_bars, [0.0] * n_bars
        all_prev_tot, total_surge_amt_yi, surge_etf_count, surge_seg_count = 0.0, 0.0, 0, 0
        slot_pulse: Dict[int, Dict[str, Any]] = {}

        for b in baskets:
            idx_id, idx_glb, etf_list = b["id"], b["glb"], b["etfs"]
            idx_bars, idx_pc = bars_by_glb.get(idx_glb) or {}, prev_close.get(idx_glb) or 0.0
            last_idx_c: Optional[float] = idx_pc if idx_pc > 0 else None
            last_etf_c = {e["glb"]: (prev_close.get(e["glb"]) if (prev_close.get(e["glb"]) or 0.0) > 0 else None) for e in etf_list}
            etf_cum_amt = {e["glb"]: 0.0 for e in etf_list}
            etf_cum_base = {e["glb"]: 0.0 for e in etf_list}
            etf_cum_prev = {e["glb"]: 0.0 for e in etf_list}
            etf_m_pct: Dict[str, List[Optional[float]]] = {e["glb"]: [] for e in etf_list}
            etf_m_amt: Dict[str, List[float]] = {e["glb"]: [] for e in etf_list}
            etf_m_base: Dict[str, List[float]] = {e["glb"]: [] for e in etf_list}
            etf_m_prem: Dict[str, List[Optional[float]]] = {e["glb"]: [] for e in etf_list}
            etf_peak_r = {e["glb"]: 0.0 for e in etf_list}
            etf_peak_t = {e["glb"]: "" for e in etf_list}
            out_bars, cum_amt_idx, cum_base_idx, cum_prev_idx, peak_amt, peak_ratio, peak_t, surge_2x = [], 0.0, 0.0, 0.0, 0.0, 0.0, "", 0

            for k, hhmm in enumerate(times):
                if (ib := idx_bars.get(hhmm)) is not None: last_idx_c = ib[0]
                idx_pct_k = ((last_idx_c / idx_pc - 1.0) * 100.0) if (idx_pc > 0 and last_idx_c is not None) else None
                min_amt = min_base = w_num = w_den = 0.0
                lead_e: Optional[Tuple[float, str, str]] = None
                for e in etf_list:
                    eglb = e["glb"]
                    if (eb := (bars_by_glb.get(eglb) or {}).get(hhmm)) is not None: last_etf_c[eglb], amt_e = eb[0], eb[1]
                    else: amt_e = 0.0
                    base_e = (base_min.get(eglb) or {}).get(hhmm, e["avg20_yi"] * U_CURVE_WEIGHTS[k])
                    prev_e = (prev_day_min.get(eglb) or {}).get(hhmm, 0.0) if has_prev_day else 0.0
                    min_amt += amt_e; min_base += base_e; cum_prev_idx += prev_e
                    etf_cum_amt[eglb] += amt_e; etf_cum_base[eglb] += base_e; etf_cum_prev[eglb] += prev_e
                    if lead_e is None or amt_e > lead_e[0]: lead_e = (amt_e, e["code"], e["name"])
                    epc, ec = prev_close.get(eglb) or 0.0, last_etf_c[eglb]
                    epct_k = ((ec / epc - 1.0) * 100.0) if (epc > 0 and ec is not None) else None
                    if epct_k is not None: w_num += epct_k * e["avg20_yi"]; w_den += e["avg20_yi"]
                    eprem_k = ((epct_k - idx_pct_k) * 100.0) if (epct_k is not None and idx_pct_k is not None) else None
                    etf_m_pct[eglb].append(round(epct_k, 2) if epct_k is not None else None)
                    etf_m_amt[eglb].append(round(amt_e, 4))
                    etf_m_base[eglb].append(round(base_e, 4))
                    etf_m_prem[eglb].append(round(eprem_k, 1) if eprem_k is not None else None)
                    eratio_k = (amt_e / max(base_e, max(0.02, min(0.12, e["avg20_yi"] / 240.0 * 0.35)))) if base_e > 1e-6 else 0.0
                    if amt_e >= 0.05 and eratio_k > etf_peak_r[eglb]:
                        etf_peak_r[eglb], etf_peak_t[eglb] = eratio_k, hhmm
                basket_pct_k = (w_num / w_den) if w_den > 0 else None
                prem_bp_k = ((basket_pct_k - idx_pct_k) * 100.0) if (basket_pct_k is not None and idx_pct_k is not None) else None
                cum_amt_idx += min_amt; cum_base_idx += min_base; all_amt[k] += min_amt; all_base[k] += min_base
                if basket_pct_k is not None and w_den > 0: all_etf_w_num[k] += basket_pct_k * w_den; all_etf_w_den[k] += w_den
                ratio_k = (min_amt / min_base) if min_base > 1e-6 else 0.0
                if min_amt >= 0.25 and ratio_k >= 2.0: surge_2x += 1
                if min_amt > peak_amt: peak_amt, peak_t, peak_ratio = min_amt, hhmm, ratio_k
                if min_amt >= 0.45 and ratio_k >= 1.8 and lead_e is not None:
                    timeline_raw.append({"t": hhmm, "index_id": idx_id, "short_name": b["short_name"], "amt_yi": round(min_amt, 2), "base_yi": round(min_base, 2), "ratio": round(ratio_k, 2), "idx_pct": round(idx_pct_k, 2) if idx_pct_k is not None else None, "prem_bp": round(prem_bp_k, 1) if prem_bp_k is not None else None, "tag": _classify_event_tag(hhmm, idx_pct_k), "lead_code": lead_e[1], "lead_name": lead_e[2]})
                out_bars.append(_bar_dict(min_amt, min_base, idx_pct_k, basket_pct_k, prem_bp_k))

            last_bar, idx_avg20 = (out_bars[-1] if out_bars else {}), sum(e["avg20_yi"] for e in etf_list)
            all_avg20 += idx_avg20
            all_prev_tot += cum_prev_idx
            etf_rows = []
            for e in etf_list:
                eglb, ipct, epc, ec = e["glb"], last_bar.get("i"), prev_close.get(e["glb"]) or 0.0, last_etf_c[e["glb"]]
                epct = round((ec / epc - 1.0) * 100.0, 2) if (epc > 0 and ec is not None) else None
                m_a, m_b, m_p, m_pr = etf_m_amt[eglb], etf_m_base[eglb], etf_m_pct[eglb], etf_m_prem[eglb]
                segs = _build_etf_surge_segments(times, m_a, m_b, m_pr, avg20_yi=e["avg20_yi"])
                seg_amt_sum = sum(sg["amt_yi"] for sg in segs)
                if segs:
                    surge_etf_count += 1
                    surge_seg_count += len(segs)
                    total_surge_amt_yi += seg_amt_sum
                    for sg in segs:
                        mid_s = (sg["s"] + sg["e"]) // 2
                        cur_p = slot_pulse.get(mid_s)
                        if cur_p is None or sg["peak_r"] > cur_p["ratio"]:
                            slot_pulse[mid_s] = {"slot": mid_s, "t": times[mid_s], "etf_code": e["code"], "ts_code": e["ts_code"], "index_id": idx_id, "ratio": sg["peak_r"], "amt_yi": round((cur_p["amt_yi"] if cur_p else 0.0) + sg["amt_yi"], 2), "protect": bool(sg["protect"] or (cur_p and cur_p["protect"]))}
                        else:
                            cur_p["amt_yi"] = round(cur_p["amt_yi"] + sg["amt_yi"], 2)
                            cur_p["protect"] = bool(cur_p["protect"] or sg["protect"])
                last_a = m_a[-1] if m_a else 0.0
                last_b = m_b[-1] if m_b else 0.0
                last_r = round(last_a / last_b, 2) if last_b > 1e-6 else None
                row_base = {
                    "code": e["code"], "ts_code": e["ts_code"], "name": e["name"], "index_id": idx_id, "index_name": b["short_name"],
                    "price": round(ec, 3) if ec is not None else None, "prev_close": round(epc, 3) if epc > 0 else None,
                    "amt_yi": round(etf_cum_amt[eglb], 2), "base_cum_yi": round(etf_cum_base[eglb], 2),
                    "prev_same_time_yi": round(etf_cum_prev[eglb], 2) if has_prev_day else None,
                    "avg20_yi": round(e["avg20_yi"], 2),
                    "ratio": round(etf_cum_amt[eglb] / etf_cum_base[eglb], 2) if etf_cum_base[eglb] > 1e-6 else None,
                    "pct": epct, "prem_bp": round((epct - ipct) * 100.0, 1) if (epct is not None and ipct is not None) else None,
                    "last_min_amt_yi": last_a, "last_min_ratio": last_r,
                    "peak_ratio": round(etf_peak_r[eglb], 2), "peak_t": etf_peak_t[eglb],
                    "surge_count": len(segs), "surge_amt_yi": round(seg_amt_sum, 2), "surge_segments": segs,
                }
                etf_rows.append(row_base | {"m_pct": m_p, "m_amt": m_a, "m_base": m_b})
                all_etfs_rows.append(row_base)
            etf_rows.sort(key=lambda r: r["amt_yi"], reverse=True)
            if (sb := style_agg.get(b["style"])) is not None:
                sb["amt_yi"] += cum_amt_idx; sb["base_yi"] += cum_base_idx
                if last_bar.get("i") is not None and cum_amt_idx > 0: sb["w_pct_num"] += float(last_bar["i"]) * cum_amt_idx; sb["w_pct_den"] += cum_amt_idx
            indices_out[idx_id] = _make_index_entry(b, etf_rows, out_bars, amt_yi=cum_amt_idx, base_yi=cum_base_idx, avg20_yi=idx_avg20, peak_t=peak_t, peak_amt=peak_amt, peak_ratio=peak_ratio, surge_2x=surge_2x, prev_yi=cum_prev_idx if has_prev_day else None)

        all_idx_bars, all_idx_pc = bars_by_glb.get(ALL_A_DEF["glb"]) or {}, prev_close.get(ALL_A_DEF["glb"]) or 0.0
        last_all_c: Optional[float] = all_idx_pc if all_idx_pc > 0 else None
        all_bars_out, all_peak_t, all_peak_amt, all_peak_ratio, all_surge_2x = [], "", 0.0, 0.0, 0
        for k, hhmm in enumerate(times):
            if (ab := all_idx_bars.get(hhmm)) is not None: last_all_c = ab[0]
            apct = ((last_all_c / all_idx_pc - 1.0) * 100.0) if (all_idx_pc > 0 and last_all_c is not None) else None
            epct = (all_etf_w_num[k] / all_etf_w_den[k]) if all_etf_w_den[k] > 0 else None
            ratio_k = (all_amt[k] / all_base[k]) if all_base[k] > 1e-6 else 0.0
            if all_amt[k] >= 1.5 and ratio_k >= 2.0: all_surge_2x += 1
            if all_amt[k] > all_peak_amt: all_peak_amt, all_peak_t, all_peak_ratio = all_amt[k], hhmm, ratio_k
            all_bars_out.append(_bar_dict(all_amt[k], all_base[k], apct, epct, ((epct - apct) * 100.0) if (epct is not None and apct is not None) else None))

        all_tot_amt, all_tot_base = sum(all_amt), sum(all_base)
        all_etfs_rows.sort(key=lambda r: r["amt_yi"], reverse=True)
        indices_out["all_a"] = _make_index_entry(ALL_A_DEF, all_etfs_rows, all_bars_out, amt_yi=all_tot_amt, base_yi=all_tot_base, avg20_yi=all_avg20, peak_t=all_peak_t, peak_amt=all_peak_amt, peak_ratio=all_peak_ratio, surge_2x=all_surge_2x, prev_yi=all_prev_tot if has_prev_day else None)
        quadrants = [{"name": s, "amt_yi": round(sb["amt_yi"], 2), "share_pct": round((sb["amt_yi"] / all_tot_amt * 100.0) if all_tot_amt > 1e-6 else 0.0, 1), "cum_ratio": round(sb["amt_yi"] / sb["base_yi"], 2) if sb["base_yi"] > 1e-6 else None, "idx_pct": round(sb["w_pct_num"] / sb["w_pct_den"], 2) if sb["w_pct_den"] > 1e-6 else None} for s in STYLE_ORDER for sb in (style_agg[s],)]
        timeline_raw.sort(key=lambda x: (x["t"], x["ratio"], x["amt_yi"]), reverse=True)
        is_live_session = (not sim_replay) and (not use_history) and (not is_postclose) and (asof < "15:00")
        prev_diff_pct = round((all_tot_amt / all_prev_tot - 1.0) * 100.0, 2) if (has_prev_day and all_prev_tot > 1e-6) else None
        clustered_nodes: List[Dict[str, Any]] = []
        for nd in sorted(slot_pulse.values(), key=lambda x: (x["amt_yi"] * 2.0 + x["ratio"]), reverse=True):
            hit_c = next((c for c in clustered_nodes if abs(int(c["slot"]) - int(nd["slot"])) <= 6), None)
            if hit_c is not None:
                hit_c["amt_yi"] = round(hit_c["amt_yi"] + nd["amt_yi"], 2)
                hit_c["protect"] = bool(hit_c["protect"] or nd["protect"])
            elif len(clustered_nodes) < 16:
                clustered_nodes.append(dict(nd))
        clustered_nodes.sort(key=lambda x: x["slot"])
        resp = {
            "ok": True, "available": True, "schema": 1, "times": times, "order": list(DEFAULT_ORDER), "indices": indices_out,
            "quadrants": quadrants, "timeline": timeline_raw[:20], "pen_rank": pen_rank,
            "pulse_nodes": clustered_nodes,
            "meta": {
                "date": _d8_to_iso(trade_d8) or trade_d8,
                "anchor_date": _d8_to_iso(anchor_d8) or _d8_to_iso(trade_d8) or trade_d8,
                "prev_date": _d8_to_iso(prev_d8) if prev_d8 else "",
                "asof": asof, "is_live": is_live_session, "is_postclose": (not is_live_session) and (not sim_replay),
                "sim_replay": bool(sim_replay), "baseline_source": baseline_src, "bars_count": n_bars, "total_slots": len(SESSION_SLOTS),
                "total_amt_yi": round(all_tot_amt, 2), "base_cum_yi": round(all_tot_base, 2),
                "prev_same_time_yi": round(all_prev_tot, 2) if has_prev_day else None, "prev_diff_pct": prev_diff_pct,
                "surge_total_amt_yi": round(total_surge_amt_yi, 2), "surge_etf_count": surge_etf_count, "surge_segment_count": surge_seg_count,
                "note": "盘中 1 分钟宽基龙头 ETF 成交脉冲 + 相对溢价追踪（官方份额于盘后 21:45–22:50 更新）" if not sim_replay else f"回放态分时截断至 {asof}（严格零前视）",
            },
        }
        with _RESP_LOCK:
            if resp_key not in _RESP_CACHE and len(_RESP_CACHE) >= _RESP_CACHE_MAX:
                _RESP_CACHE.pop(min(_RESP_CACHE.items(), key=lambda kv: kv[1][0])[0], None)
            _RESP_CACHE[resp_key] = (time.time(), resp)
        return resp
    except Exception:  # noqa: BLE001
        if stale_doc is not None: return stale_doc
        raise
    finally:
        with _RESP_LOCK:
            if _INFLIGHT.get(resp_key) is leader_ev:
                _INFLIGHT.pop(resp_key, None)
            leader_ev.set()
