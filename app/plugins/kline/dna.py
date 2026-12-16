# -*- coding: utf-8 -*-
"""kline 个股 Stock-DNA 体检模块（`/api/p/kline/dna/{ts_code}`）。"""
from __future__ import annotations

import math, statistics, threading, types
from typing import Any, Dict, List, Optional, Tuple
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")

_SCORE_CACHE_TTL_S, _SCORE_CACHE_MAX, _DAILY_FETCH_LIMIT = 60.0, 64, 280
_SCORE_CACHE_LOCK = threading.Lock()
_SCORE_CACHE: Dict[Tuple[int, str], Tuple[float, Any, Any]] = {}
_LOCAL_OWNER = types.SimpleNamespace(LOCAL_DAILY_ON=True, LOCAL_DAILY_DB=_C.LOCAL_DAILY_DB)
_NON_ASHARE_REASON = "仅支持 A 股个股 DNA 体检"
_ASHARE_PFX = {"SH": ("60", "68"), "SZ": ("00", "30"), "BJ": ("4", "8", "92")}

def _opt_float(val: Any, ndigits: Optional[int] = None) -> Optional[float]:
    if val is None or isinstance(val, bool): return None
    try: fv = float(val)
    except (TypeError, ValueError): return None
    return (round(fv, ndigits) if ndigits is not None else fv) if math.isfinite(fv) else None

def _fmt_date8(raw: Any) -> str: return s[:8] if len(s := "".join(ch for ch in str(raw or "") if ch.isdigit())) >= 8 else ""
def _fmt_date_dash(raw: Any) -> str: return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if (s := _fmt_date8(raw)) else str(raw or "").strip()

def _normalize_a_share(ts_code: str) -> Optional[Tuple[str, str, str]]:
    raw = str(ts_code or "").strip().upper()
    if not raw or raw == "ALL" or raw.endswith((".TI", ".CSI")): return None
    code6 = sfx = ""
    if "." in raw:
        body, _, tail = raw.partition(".")
        if len(body) == 6 and body.isdigit() and tail in _ASHARE_PFX: code6, sfx = body, tail
    elif len(raw) == 8 and raw[:2] in _ASHARE_PFX and raw[2:].isdigit(): sfx, code6 = raw[:2], raw[2:]
    elif len(raw) == 6 and raw.isdigit(): code6, sfx = raw, next((k for k, pfx in _ASHARE_PFX.items() if raw.startswith(pfx)), "")
    if not (code6 and sfx and code6.startswith(_ASHARE_PFX[sfx])): return None
    canon = f"{code6}.{sfx}"
    return None if (_LD._is_index_like(canon) or _LD._is_fund_like(canon)) else (canon, code6, f"{sfx.lower()}{code6}")

def _cache_get(ctx: Any, key_name: str) -> Tuple[bool, Any]:
    hit = _C._ttl_get(_SCORE_CACHE, _SCORE_CACHE_LOCK, (id(ctx), key_name), ctx, deepcopy=False)
    return (True, hit[0]) if hit is not None else (False, None)

def _cache_put(ctx: Any, key_name: str, value: Any) -> None: _C._ttl_put(_SCORE_CACHE, _SCORE_CACHE_LOCK, _SCORE_CACHE_MAX, (id(ctx), key_name), ctx, None, (value,), _SCORE_CACHE_TTL_S, deepcopy=False)
def clear_dna_cache() -> None:
    with _SCORE_CACHE_LOCK: _SCORE_CACHE.clear()

def _read_score_doc(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    if not callable(reader := getattr(ctx, "output_read", None)): return None
    try: return doc if isinstance(doc := reader("score", name), dict) else None
    except Exception: return None  # noqa: BLE001

def _read_score_latest_index(ctx: Any) -> Optional[Dict[str, Any]]:
    found, cached = _cache_get(ctx, "score_latest_idx")
    if found: return cached
    doc = _read_score_doc(ctx, "latest")
    if doc is None:
        if callable(getattr(ctx, "output_read", None)): _cache_put(ctx, "score_latest_idx", None)
        return None
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    idx = {"asof": meta.get("asof"), "rows": {str(r.get("code6") or "").strip(): r for r in (doc.get("rows") or []) if isinstance(r, dict) and str(r.get("code6") or "").strip()}}
    _cache_put(ctx, "score_latest_idx", idx)
    return idx

def _read_dna_events_doc(ctx: Any) -> Optional[Dict[str, Any]]:
    found, cached = _cache_get(ctx, "score_dna_events")
    if found: return cached
    out = _read_score_doc(ctx, "dna_events_latest")
    if callable(getattr(ctx, "output_read", None)): _cache_put(ctx, "score_dna_events", out)
    return out

def _load_daily_qfq_bars(ctx: Any, canon_ts: str, want: int = _DAILY_FETCH_LIMIT) -> List[Dict[str, Any]]:
    try:
        if bars := _LD._local_daily_bars(ctx, canon_ts, want, owner=_LOCAL_OWNER): return bars
    except Exception: pass  # noqa: BLE001
    try: res = _D.build_bars(ctx, canon_ts, want, "qfq")
    except Exception: return []  # noqa: BLE001
    raw_bars = res.get("bars") if isinstance(res, dict) else None
    if not isinstance(raw_bars, list): return []
    out: List[Dict[str, Any]] = []
    for b in raw_bars:
        if not isinstance(b, dict): continue
        d8 = _fmt_date8(b.get("date") or b.get("t"))
        o, h, l, c = (_opt_float(b[k] if k in b else b.get(k[0])) for k in ("open", "high", "low", "close"))
        if d8 and None not in (o, h, l, c): out.append({"t": d8, "o": o, "h": h, "l": l, "c": c, "v": _opt_float(b["volume"] if "volume" in b else b.get("v")) or 0.0})
    out.sort(key=lambda x: x["t"])
    return out

def _compute_box250(bars: List[Dict[str, Any]]) -> Optional[Dict[str, float]]:
    if not bars: return None
    win = bars[-250:]
    low, high, close = min(float(b["l"]) for b in win), max(float(b["h"]) for b in win), float(win[-1]["c"])
    return {"low": round(low, 3), "high": round(high, 3), "close": round(close, 3), "amp_pct": round((high / low - 1.0) * 100.0, 2) if low > 1e-6 else 0.0, "pos_pct": round(max(0.0, min(100.0, (close - low) / (high - low) * 100.0)), 1) if (high - low) > 1e-6 else 50.0}

def _compute_impulses(bars: List[Dict[str, Any]], max_items: int = 5) -> List[Dict[str, Any]]:
    n, found = len(bars), []
    for i in range(1, n):
        prev_c, o, c = float(bars[i - 1]["c"]), float(bars[i]["o"]), float(bars[i]["c"])
        if prev_c <= 1e-6 or (ret1 := (c / prev_c - 1.0) * 100.0) < 5.0 or c <= o: continue
        fwd = lambda step: round((float(bars[i + step]["c"]) / c - 1.0) * 100.0, 2) if (i + step < n and c > 1e-6) else None
        min_nxt_c = min((float(x["c"]) for x in bars[i + 1:min(i + 6, n)]), default=None)
        akill = (min_nxt_c is not None and min_nxt_c <= o) or (i + 5 < n and (c - prev_c) > 1e-6 and (c - float(bars[i + 5]["c"])) / (c - prev_c) >= 0.70)
        found.append({"d": _fmt_date8(bars[i]["t"]), "ret1": round(ret1, 2), "t1": fwd(1), "t3": fwd(3), "t5": fwd(5), "akill": akill})
    return list(reversed(found[-max_items:]))

def _normalize_cached_markers(raw_events: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_events, list): return []
    out = [{"d": d8, "t": t, "label": "独立A杀" if t == "akill" else "20日假突破", "r5": _opt_float(ev.get("r5"), 2) or 0.0, "l2_r5": _opt_float(ev.get("l2_r5"), 2) or 0.0} for ev in raw_events if isinstance(ev, dict) and (t := str(ev.get("t") or "").strip().lower()) in ("akill", "fbrk") and (d8 := _fmt_date8(ev.get("d")))]
    out.sort(key=lambda x: (x["d"], x["t"]))
    return out

def _mkt_ret_map(events_doc: Optional[Dict[str, Any]], field: str) -> Dict[str, float]:
    ctx_map = events_doc.get("mkt_ctx") if isinstance(events_doc, dict) else None
    dates, vals = (ctx_map.get("dates"), ctx_map.get(field)) if isinstance(ctx_map, dict) else (None, None)
    if not isinstance(dates, list) or not isinstance(vals, list): return {}
    return {d8: (fv / 100.0 if abs(fv) > 1.0 else fv) for d, v in zip(dates, vals) if (d8 := _fmt_date8(d)) and (fv := _opt_float(v)) is not None}

def _mkt_ret1_map(events_doc: Optional[Dict[str, Any]]) -> Dict[str, float]: return _mkt_ret_map(events_doc, "mkt_ret1")
def _mkt_ret5_map(events_doc: Optional[Dict[str, Any]]) -> Dict[str, float]: return _mkt_ret_map(events_doc, "mkt_ret5")

def _load_sector_close_map(ctx: Any, sector_code: str, limit: int = 320) -> Dict[str, float]:
    if not (sec_u := str(sector_code or "").strip().upper()): return {}
    found, cached = _cache_get(ctx, f"sec_c:{sec_u}")
    if found and isinstance(cached, dict): return cached
    out: Dict[str, float] = {}
    try:
        with _C._db_conn(ctx, _C.INDEX_DB) as conn:
            out = {d8: cv for r in _C._rows(conn, "SELECT date, c FROM index_daily WHERE code=? AND c IS NOT NULL ORDER BY date DESC LIMIT ?", [sec_u, int(limit)]) if (d8 := _fmt_date8(r[0])) and (cv := _opt_float(r[1])) is not None and cv > 1e-6}
    except Exception: out = {}  # noqa: BLE001
    _cache_put(ctx, f"sec_c:{sec_u}", out)
    return out

def _build_window_curve(bars: List[Dict[str, Any]], s_idx: int, r_idx: int, sector_closes: Dict[str, float], mkt_ret1_map: Dict[str, float]) -> Dict[str, Any]:
    w0, w1, b_idx = max(0, s_idx - 2), min(len(bars) - 1, r_idx + 2), max(0, s_idx - 1)
    base_c, dates = float(bars[b_idx]["c"]), [_fmt_date8(bars[k]["t"]) for k in range(w0, w1 + 1)]
    stock_curve = [round((float(bars[k]["c"]) / base_c - 1.0) * 100.0, 2) if base_c > 1e-6 else None for k in range(w0, w1 + 1)]
    sec_base = sector_closes.get(_fmt_date8(bars[b_idx]["t"]))
    sec_curve = [round((sector_closes[d8] / sec_base - 1.0) * 100.0, 2) if d8 in sector_closes else None for d8 in dates] if (sec_base and sec_base > 1e-6) else []
    mkt_curve: List[Optional[float]] = []
    m_len, base_rel = len(dates), b_idx - w0
    if sum(1 for d8 in dates if d8 in mkt_ret1_map) >= max(2, (m_len + 1) // 2):
        lvl: List[Optional[float]] = [None] * m_len
        lvl[base_rel] = cur = 1.0
        for pos in range(base_rel + 1, m_len):
            if (r1 := mkt_ret1_map.get(dates[pos])) is not None: cur *= (1.0 + r1); lvl[pos] = cur
        cur = 1.0
        for pos in range(base_rel - 1, -1, -1):
            if (r1_n := mkt_ret1_map.get(dates[pos + 1])) is not None and (1.0 + r1_n) > 1e-6: cur /= (1.0 + r1_n); lvl[pos] = cur
        mkt_curve = [round((v - 1.0) * 100.0, 2) if v is not None else None for v in lvl]
    return {"dates": dates, "t0_i": s_idx - w0, "t5_i": r_idx - w0, "base_i": base_rel, "stock": stock_curve, "sector": sec_curve, "market": mkt_curve}

def _enrich_markers_with_evidence(markers: List[Dict[str, Any]], bars: List[Dict[str, Any]], sector_closes: Dict[str, float],
                                  mkt_ret1_map: Dict[str, float], mkt_ret5_map: Dict[str, float], sector_name: str) -> List[Dict[str, Any]]:
    by_day, sec_label, enriched = {_fmt_date8(b["t"]): i for i, b in enumerate(bars)}, (str(sector_name or "").strip() or "板块"), []
    for m in markers:
        item = dict(m)
        d8, mr5 = _fmt_date8(item.get("d")), mkt_ret5_map.get(_fmt_date8(item.get("d")))
        item.update(excess_r5=round(float(item.get("r5") or 0.0) - float(item.get("l2_r5") or 0.0), 2), mkt_r5=round(mr5 * 100.0, 2) if mr5 is not None else None, sector_name=sec_label)
        if (r_idx := by_day.get(d8)) is not None and r_idx >= 5:
            s_idx = r_idx - 5
            b_s, b_r = bars[s_idx], bars[r_idx]
            o_s, c_s, c_r, prev_c_s = float(b_s["o"]), float(b_s["c"]), float(b_r["c"]), (float(bars[s_idx - 1]["c"]) if s_idx >= 1 else 0.0)
            item.update(s_d=_fmt_date8(b_s["t"]), s_close=round(c_s, 3), r_close=round(c_r, 3))
            if s_idx >= 1 and prev_c_s > 1e-6: item["s_ret1"] = round((c_s / prev_c_s - 1.0) * 100.0, 2)
            if item.get("t") == "akill":
                min_c5, c_sm2 = min(float(bars[k]["c"]) for k in range(s_idx + 1, r_idx + 1)), (float(bars[s_idx - 2]["c"]) if s_idx >= 2 else 0.0)
                imp_gain = next((c_s - ref for ref in (prev_c_s, c_sm2, o_s) if ref > 1e-6 and (c_s - ref) > 0.005 * c_s), 0.0)
                item.update(ref_price=round(o_s, 3), ref_label="起爆开盘", breach_open=bool(min_c5 <= o_s), giveback_pct=round(max(-200.0, min(500.0, (c_s - c_r) / imp_gain * 100.0)), 1) if imp_gain > 0.0 else None)
            elif item.get("t") == "fbrk" and s_idx > 0:
                hhv20 = max(float(bars[k]["h"]) for k in range(max(0, s_idx - 20), s_idx))
                item.update(ref_price=round(hhv20, 3), ref_label="20日前高")
                if hhv20 > 1e-6: item["below_ref_pct"] = round((c_r / hhv20 - 1.0) * 100.0, 2)
            item["curve"] = _build_window_curve(bars, s_idx, r_idx, sector_closes, mkt_ret1_map)
        enriched.append(item)
    return enriched

def _ols_r2_2factor(y: List[float], x1: List[float], x2: Optional[List[float]]) -> float:
    n = len(y)
    if n < 10: return 0.0
    my, m1 = sum(y) / n, sum(x1) / n
    vyy, v11, v1y = sum((yi - my) ** 2 for yi in y), sum((a - m1) ** 2 for a in x1), sum((a - m1) * (yi - my) for a, yi in zip(x1, y))
    if vyy <= 1e-12: return 0.0
    if x2 is not None and len(x2) == n:
        m2 = sum(x2) / n
        v22, v12, v2y = sum((b - m2) ** 2 for b in x2), sum((a - m1) * (b - m2) for a, b in zip(x1, x2)), sum((b - m2) * (yi - my) for b, yi in zip(x2, y))
        if (det := v11 * v22 - v12 * v12) > 1e-16:
            return max(0.0, min(1.0, (((v22 * v1y - v12 * v2y) / det) * v1y + ((-v12 * v1y + v11 * v2y) / det) * v2y) / vyy))
    return max(0.0, min(1.0, (v1y * v1y) / (v11 * vyy))) if v11 > 1e-12 else 0.0

def _pearson(a: List[float], b: List[float]) -> Optional[float]:
    n = len(a)
    if n < 15 or len(b) != n: return None
    ma, mb = sum(a) / n, sum(b) / n
    va, vb = sum((x - ma) ** 2 for x in a), sum((y - mb) ** 2 for y in b)
    return None if (va <= 1e-12 or vb <= 1e-12) else max(-1.0, min(1.0, sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)))

def _compute_divergence(bars: List[Dict[str, Any]], sector_closes: Dict[str, float], mkt_ret1_map: Dict[str, float], sector_name: str) -> Dict[str, Any]:
    if len(bars) < 35: return {"available": False}
    win, sec_dates = bars[-121:], sorted(sector_closes)
    sec_ret1 = {sec_dates[i]: max(-0.22, min(0.22, sector_closes[sec_dates[i]] / sector_closes[sec_dates[i - 1]] - 1.0)) for i in range(1, len(sec_dates)) if sector_closes[sec_dates[i - 1]] > 1e-6}
    ys, ms, ss, sec_pairs, weird_dump, weird_spike, strong_resist, has_sec = [], [], [], [], 0, 0, 0, False
    for i in range(1, len(win)):
        if (prev_c := float(win[i - 1]["c"])) <= 1e-6: continue
        o, h, l, c = float(win[i]["o"]), float(win[i]["h"]), float(win[i]["l"]), float(win[i]["c"])
        d8, r1 = _fmt_date8(win[i]["t"]), max(-0.22, min(0.22, c / prev_c - 1.0))
        mr1, sr1 = mkt_ret1_map.get(d8), sec_ret1.get(d8)
        if mr1 is None and sr1 is None: continue
        ys.append(r1); ms.append(mr1 if mr1 is not None else sr1)  # type: ignore[arg-type]
        if sr1 is not None:
            has_sec = True; sec_pairs.append((r1, sr1))
            if mr1 is not None: ss.append(sr1)
        peer_r, base, hl = (sr1 if sr1 is not None else mr1), max(o, prev_c), max(h - l, 1e-6)
        spike_pct, fade_ratio = ((h / base - 1.0) if base > 1e-6 else 0.0), (h - c) / hl
        if peer_r >= 0.012 and (r1 <= -0.01 or (r1 <= 0.0 and spike_pct >= 0.02 and fade_ratio >= 0.60)): weird_dump += 1  # type: ignore[operator]
        elif peer_r <= -0.008 and (mr1 is None or mr1 <= -0.005) and spike_pct >= 0.03 and fade_ratio >= 0.60: weird_spike += 1  # type: ignore[operator]
        elif peer_r <= -0.012 and r1 >= 0.005 and fade_ratio < 0.55: strong_resist += 1  # type: ignore[operator]
    if len(ys) < 30: return {"available": False}
    decouple_pct = round((1.0 - _ols_r2_2factor(ys, ms, ss if (has_sec and len(ss) == len(ys)) else None)) * 100.0, 1)
    pv = _pearson([p[0] for p in sec_pairs[-60:]], [p[1] for p in sec_pairs[-60:]]) if len(sec_pairs) >= 15 else None
    weird_days = weird_dump + weird_spike
    tag, level = ("独行怪庄", "bad") if (decouple_pct >= 80.0 and weird_days >= 6) else (("爱唱反调", "warn") if (decouple_pct >= 75.0 or weird_days >= 5) else (("硬核抗揍", "good") if (strong_resist >= 6 and weird_days <= 2) else ("规矩跟班", "mut")))
    return {"available": True, "sector_name": (str(sector_name or "").strip() if has_sec else "") or "大盘", "n_days": len(ys), "decouple_pct": decouple_pct, "corr_sector": round(pv, 2) if pv is not None else None, "weird_dump_120": weird_dump, "weird_spike_120": weird_spike, "weird_days_120": weird_days, "strong_resist_120": strong_resist, "tag": tag, "level": level}

def _compute_local_r1_fallback(bars: List[Dict[str, Any]], mkt_ret5_by_date: Dict[str, float]) -> Tuple[List[Dict[str, Any]], int, int, int, bool]:
    n = len(bars)
    if n < 6: return [], 0, 0, 0, False
    markers, idio_akill_120, victim_akill_120, imp_120, idio_fbrk_250 = [], 0, 0, 0, 0
    w120, w250, w260 = max(0, n - 120), max(0, n - 250), max(0, n - 260)
    for r in range(5, n):
        s = r - 5
        c_s, c_r = float(bars[s]["c"]), float(bars[r]["c"])
        if c_s <= 1e-6: continue
        ret5, d_r = c_r / c_s - 1.0, _fmt_date8(bars[r]["t"])
        mkt_r5, prev_c_s, c_sm2 = mkt_ret5_by_date.get(d_r, 0.0), (float(bars[s - 1]["c"]) if s >= 1 else 0.0), (float(bars[s - 2]["c"]) if s >= 2 else 0.0)
        if (s >= 1 and prev_c_s > 1e-6 and (c_s / prev_c_s - 1.0) >= 0.05) or (s >= 2 and c_sm2 > 1e-6 and (c_s / c_sm2 - 1.0) >= 0.08):
            if r >= w120: imp_120 += 1
            o_s, min_c5 = float(bars[s]["o"]), min(float(bars[k]["c"]) for k in range(s + 1, r + 1))
            imp_gain = max(c_s - prev_c_s, 1e-6) if prev_c_s > 1e-6 else max(c_s - o_s, 1e-6)
            if (min_c5 <= o_s) or ((c_s - c_r) / imp_gain >= 0.70):
                if ((ret5 - mkt_r5) <= -0.04) and (mkt_r5 > -0.03):
                    if r >= w120: idio_akill_120 += 1
                    if r >= w260: markers.append({"d": d_r, "t": "akill", "label": "独立A杀", "r5": round(ret5 * 100.0, 2), "l2_r5": round(mkt_r5 * 100.0, 2)})
                elif r >= w120: victim_akill_120 += 1
        if s >= 13:
            hhv_s, hhv_sm1 = max(float(bars[k]["h"]) for k in range(max(0, s - 20), s)), max(float(bars[k]["h"]) for k in range(max(0, s - 21), s - 1))
            if (c_s > hhv_s) and (float(bars[s - 1]["c"]) <= hhv_sm1) and c_r < hhv_s and ((ret5 - mkt_r5) <= -0.03) and (mkt_r5 > -0.04):
                if r >= w250: idio_fbrk_250 += 1
                if r >= w260: markers.append({"d": d_r, "t": "fbrk", "label": "20日假突破", "r5": round(ret5 * 100.0, 2), "l2_r5": round(mkt_r5 * 100.0, 2)})
    markers.sort(key=lambda x: (x["d"], x["t"]))
    return markers, idio_akill_120, victim_akill_120, idio_fbrk_250, bool(idio_akill_120 >= 2 and (idio_akill_120 / max(imp_120, 1)) >= 0.50)

def _build_verdict(level: str, r3_score: Optional[float], idio_akill_120: int, victim_akill_120: int, idio_fbrk_250: int, drift_alarm: bool, sec_vol_badge: str, has_bars: bool) -> str:
    sc = f"{r3_score:.0f}/100" if r3_score is not None else "--"
    if level == "bad": return f"独立恶庄高危（健康分 {sc}）：近半年独立A杀 {idio_akill_120} 次，{'且近半年触发恶庄漂移预警，' if drift_alarm else ''}拉升后极易反手闷杀，建议回避。"
    if level == "warn": return f"恶庄警惕（健康分 {sc}）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，追高需严控节奏。"
    if level == "mid": return f"股性一般（健康分 {sc}）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，虽未触及恶庄红线，仍需留意洗盘与回撤波动。"
    if level == "clean":
        if drift_alarm: return f"历史基因尚可（{sc}），但近半年独立A杀 {idio_akill_120} 次触发漂移预警，警惕近期变脸。"
        if idio_akill_120 == 0:
            if sec_vol_badge: return f"个股股性干净（健康分 {sc}），所属高波板块波动属行业属性，非个股恶庄。"
            if victim_akill_120 > 0: return f"股性干净（健康分 {sc}），近半年 {victim_akill_120} 次回撤系大盘/板块连累已免责。"
            return f"股性相对干净（健康分 {sc}），近半年未见独立A杀记录。"
        if sec_vol_badge: return f"总体股性正常（健康分 {sc}），近半年有 {idio_akill_120} 次独立A杀、{idio_fbrk_250} 次20日假突破；高波板块波动属行业属性。"
        return f"总体股性正常（健康分 {sc}），近半年有 {idio_akill_120} 次独立A杀、{idio_fbrk_250} 次20日假突破，未达恶庄高危线但追高仍需留心。"
    if not has_bars: return "未入打分库且暂无足够日线数据，暂无法完成股性体检。"
    if idio_akill_120 >= 2: return f"未入打分库（本地体检）：近半年检测到 {idio_akill_120} 次独立A杀，短线追高需谨慎。"
    return f"未入打分库（本地体检）：近半年独立A杀 {idio_akill_120} 次、20日假突破 {idio_fbrk_250} 次，暂未见明显恶庄痕迹。"

def _m5_empty(requested: bool, status: str, note: str) -> Dict[str, Any]:
    return {"requested": requested, "available": False, "status": status, "n_bars": 0, "n_days": 0, "spike_fade_rate": None, "down_vol_share": None, "disguised_flag": False, "note": note}

def _compute_m5_check(ctx: Any, glb: str, r3_tox: Optional[float], include_5m: bool) -> Dict[str, Any]:
    if not include_5m: return _m5_empty(False, "not_requested", "未请求5分钟深检（按需触发）")
    unavail = _m5_empty(True, "unavailable", "5分钟行情源暂不可用（离线或无分钟线数据）")
    if getattr(ctx, "quotes", None) is None: return unavail
    try: raw_items = _LD._fetch_page(ctx, glb, "5m", 0, 720, "qfq")
    except Exception: return unavail  # noqa: BLE001
    if not raw_items: return unavail
    m5_bars: List[Dict[str, Any]] = []
    for it in raw_items:
        if isinstance(it, dict):
            t, o, h, l, c = str(it.get("t") or ""), _opt_float(it.get("o")), _opt_float(it.get("h")), _opt_float(it.get("l")), _opt_float(it.get("c"))
            if t and None not in (o, h, l, c): m5_bars.append({"t": t, "o": o, "h": h, "l": l, "c": c, "v": _opt_float(it.get("v")) or 0.0})
        elif (parsed := _C._bar_dict(it, True)) is not None: m5_bars.append(parsed)
    if len(m5_bars) < 5: return unavail
    m5_bars.sort(key=lambda b: b["t"])
    spike_cnt = fade_cnt = 0
    for i, b in enumerate(m5_bars):
        o, h, l, c = float(b["o"]), float(b["h"]), float(b["l"]), float(b["c"])
        base, hl = max(o, float(m5_bars[i - 1]["c"]) if i > 0 else o), h - l
        if base > 1e-6 and hl > 1e-6 and (h / base - 1.0) >= 0.006:
            spike_cnt += 1; fade_cnt += int((h - c) / hl >= 0.55)
    spike_fade_rate = round(fade_cnt / spike_cnt, 4) if spike_cnt > 0 else 0.0
    pos_vols = [float(b["v"]) for b in m5_bars if float(b["v"]) > 0]
    med_vol = statistics.median(pos_vols) if pos_vols else 0.0
    hv_bars = [(i, b) for i, b in enumerate(m5_bars) if med_vol > 0 and float(b["v"]) >= 1.5 * med_vol]
    if len(hv_bars) < 5: hv_bars = [(i, b) for i, b in enumerate(m5_bars) if float(b["v"]) > 0]
    total_hv = sum(float(b["v"]) for _, b in hv_bars)
    down_hv = sum(float(b["v"]) for i, b in hv_bars if float(b["c"]) < float(b["o"]) or (float(b["c"]) == float(b["o"]) and float(b["c"]) < (float(m5_bars[i - 1]["c"]) if i > 0 else float(b["o"]))))
    down_vol_share = round(down_hv / total_hv, 4) if total_hv > 0 else 0.0
    m5_toxic = 0.5 * spike_fade_rate + 0.5 * down_vol_share
    disguised_flag = bool(r3_tox is not None and r3_tox < 0.70 and m5_toxic >= 0.75)
    note = "警惕笑面虎（伪装恶庄）：日线看似温和，但5分钟高频冲高回落与放量砸盘特征显著。" if disguised_flag else ("5分钟微结构偏燥，日内冲高回落或放量阴线占比较高，注意盘中承接。" if m5_toxic >= 0.65 else "5分钟微结构正常，未见明显日内伪装出货特征。")
    return {"requested": True, "available": True, "status": "ok", "n_bars": len(m5_bars), "n_days": len({str(b["t"])[:8] for b in m5_bars if len(str(b["t"])) >= 8}), "spike_fade_rate": spike_fade_rate, "down_vol_share": down_vol_share, "disguised_flag": disguised_flag, "note": note}

def build_dna(ctx: Any, ts_code: str, include_5m: bool = False) -> Dict[str, Any]:
    if _GB.is_global_kline_code(ctx, ts_code):
        spec = _GB.resolve_global(ctx, ts_code) or {}
        return {"ok": True, "available": False, "global_index": True, "code": str(spec.get("code") or ts_code), "reason": _NON_ASHARE_REASON}
    if (norm := _normalize_a_share(ts_code)) is None:
        return {"ok": True, "available": False, "code": ts_code, "reason": _NON_ASHARE_REASON}
    canon_ts, code6, glb = norm
    if _C._is_sim_replay(ctx):
        return {"ok": True, "available": False, "sim_sealed": True, "code": canon_ts, "reason": "回放态已封存现态 Stock-DNA（防未来函数剧透）"}
    score_idx, events_doc = _read_score_latest_index(ctx), _read_dna_events_doc(ctx)
    row, bars = (score_idx["rows"].get(code6) if isinstance(score_idx, dict) else None), _load_daily_qfq_bars(ctx, canon_ts, want=_DAILY_FETCH_LIMIT)
    in_score = isinstance(row, dict)
    asof = _fmt_date_dash(score_idx["asof"]) if (in_score and score_idx and score_idx.get("asof")) else (_fmt_date_dash(bars[-1]["t"]) if bars else "")
    cached_events_map = events_doc.get("events") if isinstance(events_doc, dict) and isinstance(events_doc.get("events"), dict) else {}
    mkt_ret1_map, mkt_ret5_map = _mkt_ret1_map(events_doc), _mkt_ret5_map(events_doc)
    sector_code, sector_name = (str(row.get("sector_code") or "").strip().upper(), str(row.get("sector_name") or "").strip()) if in_score else ("", "")
    sector_closes = _load_sector_close_map(ctx, sector_code) if sector_code else {}
    if in_score:
        r3_tox, r3_score = _opt_float(row.get("dna_r3_tox"), 4), _opt_float(row.get("dna_r3_score"), 1)
        if r3_score is None and r3_tox is not None: r3_score = round((1.0 - r3_tox) * 100.0, 1)
        r1_pct, r2_pct, sec_vol_pct = _opt_float(row.get("dna_r1_pct"), 4), _opt_float(row.get("dna_r2_pct"), 4), _opt_float(row.get("sec_vol_pct"), 4)
        level = "na" if r3_tox is None else ("bad" if r3_tox >= 0.90 else "warn" if r3_tox >= 0.80 else "mid" if r3_tox >= 0.50 else "clean")
        sec_vol_badge = str(row.get("sec_vol_badge") or ("高波板块" if (sec_vol_pct is not None and sec_vol_pct >= 0.80) else ""))
        idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm = int(row.get("dna_idio_akill_120") or 0), int(row.get("dna_victim_akill_120") or 0), int(row.get("dna_idio_fbrk_250") or 0), bool(row.get("dna_drift_alarm"))
        badge = {"bad": "吃人屠夫", "warn": "恶庄警惕", "mid": "股性一般", "clean": "偶有抽风" if idio_akill_120 > 0 else "清白良民"}.get(level, "")
        markers = _normalize_cached_markers(cached_events_map.get(code6)) if code6 in cached_events_map else _compute_local_r1_fallback(bars, mkt_ret5_map)[0]
    else:
        r3_tox = r3_score = r1_pct = r2_pct = sec_vol_pct = None
        badge, level, sec_vol_badge = "", "na", ""
        fb_markers, idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm = _compute_local_r1_fallback(bars, mkt_ret5_map)
        markers = _normalize_cached_markers(cached_events_map.get(code6)) if code6 in cached_events_map else fb_markers
    return {
        "ok": True, "available": True, "code": canon_ts, "code6": code6, "asof": asof, "source": "score_cache+local_daily" if in_score else "local_daily_only",
        "summary": {
            "r3_tox": r3_tox, "r3_score": r3_score, "r1_pct": r1_pct, "r2_pct": r2_pct, "badge": badge, "level": level,
            "sec_vol_pct": sec_vol_pct, "sec_vol_badge": sec_vol_badge, "sector_code": sector_code, "sector_name": sector_name,
            "idio_akill_120": idio_akill_120, "victim_akill_120": victim_akill_120, "idio_fbrk_250": idio_fbrk_250, "drift_alarm": drift_alarm,
            "verdict": _build_verdict(level, r3_score, idio_akill_120, victim_akill_120, idio_fbrk_250, drift_alarm, sec_vol_badge, bool(bars)),
        },
        "divergence": _compute_divergence(bars, sector_closes, mkt_ret1_map, sector_name),
        "markers": _enrich_markers_with_evidence(markers, bars, sector_closes, mkt_ret1_map, mkt_ret5_map, sector_name),
        "box250": _compute_box250(bars), "impulses": _compute_impulses(bars, max_items=5),
        "m5": _compute_m5_check(ctx, glb, r3_tox, include_5m=bool(include_5m)),
    }
