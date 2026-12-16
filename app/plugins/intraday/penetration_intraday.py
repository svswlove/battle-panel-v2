# -*- coding: utf-8 -*-
"""多指数龙队穿透率 · 盘中分时追踪只读视图装配（严格零 arch_guard R1–R6 违规）。"""
from __future__ import annotations

import datetime as dt
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.plugin_kit import load_sibling_module

_PV = load_sibling_module(__file__, __package__ or "", "intraday", "penetration_view")

SESSION_SLOTS: Tuple[str, ...] = tuple(
    f"{h:02d}:{m:02d}"
    for h, m0, m1 in ((9, 31, 59), (10, 0, 59), (11, 0, 30), (13, 1, 59), (14, 0, 59), (15, 0, 0))
    for m in range(m0, m1 + 1)
)
SLOT_INDEX: Dict[str, int] = {t: i for i, t in enumerate(SESSION_SLOTS)}


def _build_u_curve_weights() -> Tuple[float, ...]:
    raw = [
        (0.22 / 30.0 if m <= 600 else 0.32 / 90.0 if m <= 690 else 0.30 / 90.0 if m <= 870 else 0.16 / 30.0)
        for m in (int(t[:2]) * 60 + int(t[3:5]) for t in SESSION_SLOTS)
    ]
    s = sum(raw) or 1.0
    return tuple(w / s for w in raw)


U_CURVE_WEIGHTS: Tuple[float, ...] = _build_u_curve_weights()

CORE_INDEX_DEFS: Tuple[Dict[str, Any], ...] = (
    {"id": "000300.SH", "glb": "sh000300", "name": "沪深300", "short_name": "沪深300",
     "index_code": "000300.SH", "style": "大盘蓝筹", "default_etfs": (
         ("510300", "510300.SH", "沪深300ETF华泰柏", 72.87),
         ("159919", "159919.SZ", "沪深300ETF嘉实", 24.53),
         ("510310", "510310.SH", "沪深300ETF易方达", 24.05),
         ("510330", "510330.SH", "沪深300ETF华夏", 20.56))},
    {"id": "000016.SH", "glb": "sh000016", "name": "上证50", "short_name": "上证50",
     "index_code": "000016.SH", "style": "大盘蓝筹", "default_etfs": (
         ("510050", "510050.SH", "上证50ETF华夏", 36.20),
         ("510100", "510100.SH", "上证50ETF易方达", 1.68))},
    {"id": "000905.SH", "glb": "sh000905", "name": "中证500", "short_name": "中证500",
     "index_code": "000905.SH", "style": "中盘500", "default_etfs": (
         ("510500", "510500.SH", "中证500ETF南方", 51.45),
         ("159922", "159922.SZ", "中证500ETF嘉实", 7.64),
         ("512500", "512500.SH", "中证500ETF华夏", 4.61))},
    {"id": "000852.SH", "glb": "sh000852", "name": "中证1000", "short_name": "中证1000",
     "index_code": "000852.SH", "style": "小盘1000", "default_etfs": (
         ("512100", "512100.SH", "中证1000ETF南方", 66.21),
         ("159845", "159845.SZ", "中证1000ETF华夏", 21.34),
         ("560010", "560010.SH", "中证1000ETF广发", 18.32),
         ("159629", "159629.SZ", "中证1000ETF富国", 5.30))},
    {"id": "000688.SH", "glb": "sh000688", "name": "科创50", "short_name": "科创50",
     "index_code": "000688.SH", "style": "双创成长", "default_etfs": (
         ("588000", "588000.SH", "科创50ETF华夏", 112.04),
         ("588080", "588080.SH", "科创50ETF易方达", 57.60),
         ("588050", "588050.SH", "科创50ETF工银", 5.35))},
    {"id": "399006.SZ", "glb": "sz399006", "name": "创业板指", "short_name": "创业板",
     "index_code": "399006.SZ", "style": "双创成长", "default_etfs": (
         ("159915", "159915.SZ", "创业板ETF易方达", 135.48),
         ("159952", "159952.SZ", "创业板ETF广发", 20.44),
         ("159977", "159977.SZ", "创业板ETF天弘", 5.12))},
)

ALL_A_DEF: Dict[str, Any] = {
    "id": "all_a", "glb": "sh880008", "name": "全A龙队宽基", "short_name": "全A",
    "index_code": "880008.SH", "style": "四象限汇总",
}
STYLE_ORDER: Tuple[str, ...] = ("大盘蓝筹", "中盘500", "小盘1000", "双创成长")
DEFAULT_ORDER: Tuple[str, ...] = ("all_a",) + tuple(d["id"] for d in CORE_INDEX_DEFS)

_BASELINE_CACHE: Dict[str, Any] = {}
_RESP_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_RESP_CACHE_MAX = 64
_LIVE_TTL_S = 20.0
_POST_TTL_S = 180.0


def clear_cache() -> None:
    """清空进程内分时基线与响应缓存（供单测隔离使用）。"""
    _BASELINE_CACHE.clear()
    _RESP_CACHE.clear()


def _ts_to_glb(ts_code: str) -> str:
    s = str(ts_code or "").strip().upper()
    if "." in s:
        c, ex = s.split(".", 1)
        return f"{ex.lower()}{c}"
    if s.startswith(("SH", "SZ")):
        return s.lower()
    return ("sh" if s.startswith(("5", "6", "9", "000")) else "sz") + s


def _norm_d8(raw: Any) -> str:
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return digits[:8] if len(digits) >= 8 else ""


def _d8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 else ""


def _extract_bar(b: Any) -> Optional[Tuple[str, str, float, float, Optional[float]]]:
    """统一归一化 minute_bars 对象与 minute_bars_history 字典 → (date8, hhmm, close, amt_yuan, prev_close)。"""
    if b is None:
        return None
    if isinstance(b, dict):
        t_raw = str(b.get("t") or "").strip()
        parts = t_raw.split()
        if len(parts) >= 2:
            d8, hhmm = _norm_d8(parts[0]), parts[1][:5]
        elif len(t_raw) == 5 and t_raw[2] == ":":
            d8, hhmm = "", t_raw
        else:
            return None
        try:
            close = float(b.get("c") if b.get("c") is not None else b.get("close") or 0.0)
            amt = float(b.get("amount") or 0.0)
        except (TypeError, ValueError):
            return None
        try:
            pc_raw = b.get("pc")
            pc = float(pc_raw) if (pc_raw is not None and float(pc_raw) > 0) else None
        except (TypeError, ValueError):
            pc = None
        return (d8, hhmm, close, max(0.0, amt), pc) if (close > 0 and hhmm in SLOT_INDEX) else None

    t_obj = getattr(b, "time", None)
    if not hasattr(t_obj, "strftime"):
        return None
    hhmm = t_obj.strftime("%H:%M")
    if hhmm not in SLOT_INDEX:
        return None
    try:
        close = float(getattr(b, "close", 0.0) or 0.0)
        amt = float(getattr(b, "amount", 0.0) or 0.0)
    except (TypeError, ValueError):
        return None
    return (t_obj.strftime("%Y%m%d"), hhmm, close, max(0.0, amt), None) if close > 0 else None


def _resolve_baskets(ctx: Any) -> Tuple[List[Dict[str, Any]], str]:
    """从 dragon_penetration_latest.json::volume_baselines 解析 6 核心指数汇金 ETF 篮子。"""
    vb_by_id: Dict[str, Dict[str, Any]] = {}
    try:
        doc = _PV.load_artifact(ctx)
        if isinstance(doc, dict):
            for idx_b in (doc.get("volume_baselines") or {}).get("indices") or []:
                if isinstance(idx_b, dict) and idx_b.get("id"):
                    vb_by_id[str(idx_b["id"])] = idx_b
    except Exception:  # noqa: BLE001
        pass

    baskets: List[Dict[str, Any]] = []
    sig_parts: List[str] = []
    for cdef in CORE_INDEX_DEFS:
        idx_id = cdef["id"]
        etfs: List[Dict[str, Any]] = []
        vb = vb_by_id.get(idx_id)
        if vb and isinstance(vb.get("etfs"), list):
            for e in vb["etfs"]:
                if isinstance(e, dict) and e.get("huijin_core") and e.get("code") and e.get("ts_code"):
                    ts_code = str(e["ts_code"])
                    etfs.append({
                        "code": str(e["code"]), "ts_code": ts_code, "glb": _ts_to_glb(ts_code),
                        "name": str(e.get("name") or e["code"]), "avg20_yi": max(0.1, float(e.get("avg20_yi") or 1.0)),
                    })
        if not etfs:
            etfs = [
                {"code": c6, "ts_code": tsc, "glb": _ts_to_glb(tsc), "name": nm, "avg20_yi": float(a20)}
                for c6, tsc, nm, a20 in cdef["default_etfs"]
            ]
        sig_parts.append(idx_id + ":" + ",".join(e["code"] for e in etfs))
        baskets.append({k: cdef[k] for k in ("id", "glb", "name", "short_name", "index_code", "style")} | {"etfs": etfs})
    return baskets, "|".join(sig_parts)


def _u_curve_min_map(avg20_yi: float) -> Dict[str, float]:
    return {t: avg20_yi * U_CURVE_WEIGHTS[i] for i, t in enumerate(SESSION_SLOTS)}


def _is_postclose_now(ctx: Any) -> bool:
    fn = getattr(getattr(ctx, "trade_clock", None), "postclose", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            pass
    now = dt.datetime.now()
    mins = now.hour * 60 + now.minute
    return now.weekday() >= 5 or mins < 565 or mins >= 901


def _unique_etfs(baskets: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out, seen = [], set()
    for b in baskets:
        for e in b["etfs"]:
            if e["glb"] not in seen:
                seen.add(e["glb"])
                out.append(e)
    return out


def _collect_bar_map(
    rows: Any, *, filter_d8: str = "", cutoff_hhmm: str = "",
) -> Tuple[Dict[str, Tuple[float, float]], Optional[float]]:
    m: Dict[str, Tuple[float, float]] = {}
    pc: Optional[float] = None
    for row in rows or ():
        ex = _extract_bar(row)
        if not ex:
            continue
        if filter_d8 and ex[0] and ex[0] != filter_d8:
            continue
        if cutoff_hhmm and ex[1] > cutoff_hhmm:
            continue
        m[ex[1]] = (ex[2], ex[3] / 1e8)
        if ex[4] is not None:
            pc = ex[4]
    return m, pc


def _last_close(rows: Any) -> Optional[float]:
    for row in reversed(rows or ()):
        ex = _extract_bar(row)
        if ex:
            return ex[2]
    return None


def _fetch_live_data(
    quotes: Any, baskets: List[Dict[str, Any]], basket_sig: str,
) -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], str]:
    """拉取最新交易日分钟线 + 5 日同分基线（带按日基线缓存）。"""
    idx_glbs = [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets]
    etf_defs = _unique_etfs(baskets)
    mb_fn, mbd_fn = getattr(quotes, "minute_bars", None), getattr(quotes, "minute_bars_days", None)
    if not callable(mb_fn) and not callable(mbd_fn):
        return "", {}, {}, {}, "u_curve_avg20"

    probe_rows = mb_fn("sh000300") if callable(mb_fn) else []
    latest_d8 = ""
    for row in probe_rows or ():
        ex = _extract_bar(row)
        if ex and ex[0]:
            latest_d8 = ex[0]
    if not latest_d8 and callable(mbd_fn):
        probe_days = mbd_fn("sh000300", days=2) or {}
        if probe_days:
            latest_d8 = sorted(probe_days.keys())[-1]
    if not latest_d8:
        return "", {}, {}, {}, "u_curve_avg20"

    cache_key = f"{latest_d8}|{basket_sig}"
    cached_base = _BASELINE_CACHE.get(cache_key)
    bars_by_glb: Dict[str, Dict[str, Tuple[float, float]]] = {}
    prev_close: Dict[str, float] = {}
    base_min: Dict[str, Dict[str, float]] = {}
    has_5d = False

    def _fill_single(glb: str) -> None:
        rows = probe_rows if (glb == "sh000300" and probe_rows) else (mb_fn(glb) if callable(mb_fn) else [])
        m, pc = _collect_bar_map(rows, filter_d8=latest_d8)
        if m:
            bars_by_glb[glb] = m
        if pc is not None and glb not in prev_close:
            prev_close[glb] = pc

    if cached_base is not None:
        prev_close, base_min, has_5d = dict(cached_base["prev_close"]), cached_base["base_min"], bool(cached_base["has_5d"])
        for glb in idx_glbs + [e["glb"] for e in etf_defs]:
            _fill_single(glb)
    else:
        if callable(mbd_fn):
            etf_by_glb = {e["glb"]: e for e in etf_defs}
            for glb in idx_glbs + [e["glb"] for e in etf_defs]:
                is_etf = glb in etf_by_glb
                dmap = mbd_fn(glb, days=6 if is_etf else 2) or {}
                m, pc = _collect_bar_map(dmap.get(latest_d8))
                if m:
                    bars_by_glb[glb] = m
                if pc is not None:
                    prev_close[glb] = pc
                prior = sorted(d for d in dmap if d < latest_d8)[-5:]
                if prior:
                    lc = _last_close(dmap[prior[-1]])
                    if lc is not None:
                        prev_close[glb] = lc
                if is_etf:
                    if prior:
                        has_5d = True
                        slot_sums: Dict[str, float] = {}
                        for pd8 in prior:
                            for row in dmap[pd8] or ():
                                ex = _extract_bar(row)
                                if ex:
                                    slot_sums[ex[1]] = slot_sums.get(ex[1], 0.0) + (ex[3] / 1e8)
                        n_days = float(len(prior))
                        base_min[glb] = {t: slot_sums.get(t, 0.0) / n_days for t in SESSION_SLOTS}
                    else:
                        base_min[glb] = _u_curve_min_map(etf_by_glb[glb]["avg20_yi"])

        if callable(mb_fn):
            for glb in idx_glbs + [e["glb"] for e in etf_defs]:
                if glb not in bars_by_glb:
                    _fill_single(glb)
            for e in etf_defs:
                base_min.setdefault(e["glb"], _u_curve_min_map(e["avg20_yi"]))

        _BASELINE_CACHE.clear()
        _BASELINE_CACHE[cache_key] = {
            "ts": time.time(), "prev_close": dict(prev_close), "base_min": base_min, "has_5d": has_5d,
        }

    for glb, m in bars_by_glb.items():
        if glb not in prev_close and m:
            prev_close[glb] = m[min(m)][0]
    return latest_d8, bars_by_glb, prev_close, base_min, ("5d_same_min" if has_5d else "u_curve_avg20")


def _fetch_history_data(
    quotes: Any, baskets: List[Dict[str, Any]], target_d8: str, cutoff_hhmm: str = "",
) -> Tuple[str, Dict[str, Dict[str, Tuple[float, float]]], Dict[str, float], Dict[str, Dict[str, float]], str]:
    """拉取指定历史日/回放日分钟线（严格按 cutoff_hhmm 截断防前视泄露）。"""
    mh_fn = getattr(quotes, "minute_bars_history", None)
    if not callable(mh_fn) or not target_d8:
        return target_d8, {}, {}, {}, "u_curve_avg20"

    etf_defs = _unique_etfs(baskets)
    bars_by_glb: Dict[str, Dict[str, Tuple[float, float]]] = {}
    prev_close: Dict[str, float] = {}
    for glb in [ALL_A_DEF["glb"]] + [b["glb"] for b in baskets] + [e["glb"] for e in etf_defs]:
        try:
            rows = mh_fn(glb, target_d8) or []
        except Exception:  # noqa: BLE001
            rows = []
        m, pc = _collect_bar_map(rows, cutoff_hhmm=cutoff_hhmm)
        if m:
            bars_by_glb[glb] = m
            prev_close[glb] = pc if pc is not None else m[min(m)][0]
    base_min = {e["glb"]: _u_curve_min_map(e["avg20_yi"]) for e in etf_defs}
    return target_d8, bars_by_glb, prev_close, base_min, "u_curve_avg20"


def _classify_event_tag(hhmm: str, idx_pct: Optional[float]) -> str:
    if hhmm >= "14:30":
        return "尾盘抢筹"
    if idx_pct is not None and idx_pct <= -0.30:
        return "急跌护盘"
    return "放量拉升" if (idx_pct is not None and idx_pct >= 0.40) else "突击放量"


def _make_index_entry(
    meta_def: Dict[str, Any], etf_rows: List[Dict[str, Any]], out_bars: List[Dict[str, Any]],
    *, amt_yi: float, base_yi: float, avg20_yi: float,
    peak_t: str, peak_amt: float, peak_ratio: float, surge_2x: int,
) -> Dict[str, Any]:
    last_bar = out_bars[-1] if out_bars else {}
    cum_ratio = (amt_yi / base_yi) if base_yi > 1e-6 else None
    return {
        "id": meta_def["id"], "name": meta_def["name"], "short_name": meta_def["short_name"],
        "index_code": meta_def["index_code"], "style": meta_def["style"],
        "etf_count": len(etf_rows), "etfs": etf_rows,
        "summary": {
            "amt_yi": round(amt_yi, 2), "base_cum_yi": round(base_yi, 2), "avg20_yi": round(avg20_yi, 2),
            "cum_ratio": round(cum_ratio, 2) if cum_ratio is not None else None,
            "idx_pct": last_bar.get("i"), "basket_pct": last_bar.get("e"), "prem_bp": last_bar.get("p"),
            "peak_min_t": peak_t, "peak_min_amt_yi": round(peak_amt, 2),
            "peak_min_ratio": round(peak_ratio, 2), "surge_bars_2x": surge_2x,
        },
        "bars": out_bars,
    }


def _unavail(reason: str) -> Dict[str, Any]:
    return {"ok": True, "available": False, "schema": 1, "reason": reason}


def build_penetration_intraday_response(
    ctx: Any, *, date: str = "", force: bool = False, sim_replay: bool = False,
    watermark8: str = "", as_of_date: str = "", as_of_time: str = "",
) -> Dict[str, Any]:
    """装配 GET /api/p/intraday/penetration-intraday 响应（零写盘、缺行情降级不 500）。"""
    quotes = getattr(ctx, "quotes", None)
    if quotes is None:
        return _unavail("盘中行情通道未就绪（ctx.quotes 不可用）")

    req_d8 = _norm_d8(date)
    wm_d8 = _norm_d8(as_of_date) or _norm_d8(watermark8)
    cutoff_hhmm = str(as_of_time or "15:00:00")[:5] if sim_replay else ""
    is_postclose = _is_postclose_now(ctx)

    resp_key = f"{req_d8}|{int(bool(sim_replay))}|{wm_d8}|{cutoff_hhmm}"
    now_ts = time.time()
    ttl = _POST_TTL_S if (is_postclose or sim_replay or req_d8) else _LIVE_TTL_S
    if not force and resp_key in _RESP_CACHE:
        ts_old, doc_old = _RESP_CACHE[resp_key]
        if (now_ts - ts_old) < ttl:
            return doc_old

    baskets, basket_sig = _resolve_baskets(ctx)
    use_history = bool(sim_replay) or (bool(req_d8) and req_d8 != dt.datetime.now().strftime("%Y%m%d"))
    target_d8 = (wm_d8 or req_d8) if sim_replay else req_d8

    if use_history:
        trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_history_data(quotes, baskets, target_d8, cutoff_hhmm=cutoff_hhmm)
    else:
        trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_live_data(quotes, baskets, basket_sig)
        if req_d8 and trade_d8 and req_d8 != trade_d8:
            trade_d8, bars_by_glb, prev_close, base_min, baseline_src = _fetch_history_data(quotes, baskets, req_d8)

    if not bars_by_glb:
        return _unavail(
            f"当前回放时刻（{cutoff_hhmm}）尚未开盘，09:31 起自动追踪宽基 ETF 放量脉冲"
            if (sim_replay and cutoff_hhmm and cutoff_hhmm < "09:31")
            else f"未获取到 {trade_d8 or '当日'} 的宽基 ETF 盘中分钟线数据"
        )

    max_slot_idx = max((SLOT_INDEX.get(hhmm, -1) for m in bars_by_glb.values() for hhmm in m), default=-1)
    if max_slot_idx < 0:
        return _unavail("盘中交易时段（09:31–15:00）暂无有效分钟线")

    times = list(SESSION_SLOTS[: max_slot_idx + 1])
    n_bars, asof = len(times), times[-1]
    indices_out: Dict[str, Any] = {}
    timeline_raw: List[Dict[str, Any]] = []
    style_agg = {s: {"amt_yi": 0.0, "base_yi": 0.0, "w_pct_num": 0.0, "w_pct_den": 0.0} for s in STYLE_ORDER}
    all_amt, all_base = [0.0] * n_bars, [0.0] * n_bars
    all_etf_w_num, all_etf_w_den = [0.0] * n_bars, [0.0] * n_bars
    all_etfs_rows: List[Dict[str, Any]] = []
    all_avg20 = 0.0

    for b in baskets:
        idx_id, idx_glb, etf_list = b["id"], b["glb"], b["etfs"]
        idx_bars, idx_pc = bars_by_glb.get(idx_glb) or {}, prev_close.get(idx_glb) or 0.0
        last_idx_c: Optional[float] = idx_pc if idx_pc > 0 else None
        last_etf_c = {e["glb"]: (prev_close.get(e["glb"]) if (prev_close.get(e["glb"]) or 0.0) > 0 else None) for e in etf_list}
        etf_cum_amt = {e["glb"]: 0.0 for e in etf_list}
        etf_cum_base = {e["glb"]: 0.0 for e in etf_list}

        out_bars: List[Dict[str, Any]] = []
        cum_amt_idx = cum_base_idx = peak_amt = peak_ratio = 0.0
        peak_t, surge_2x = "", 0

        for k, hhmm in enumerate(times):
            ib = idx_bars.get(hhmm)
            if ib is not None:
                last_idx_c = ib[0]
            idx_pct_k = ((last_idx_c / idx_pc - 1.0) * 100.0) if (idx_pc > 0 and last_idx_c is not None) else None
            min_amt = min_base = w_num = w_den = 0.0
            lead_e: Optional[Tuple[float, str, str]] = None

            for e in etf_list:
                eglb = e["glb"]
                eb = (bars_by_glb.get(eglb) or {}).get(hhmm)
                if eb is not None:
                    last_etf_c[eglb], amt_e = eb[0], eb[1]
                else:
                    amt_e = 0.0
                base_e = (base_min.get(eglb) or {}).get(hhmm, e["avg20_yi"] * U_CURVE_WEIGHTS[k])
                min_amt += amt_e
                min_base += base_e
                etf_cum_amt[eglb] += amt_e
                etf_cum_base[eglb] += base_e
                if lead_e is None or amt_e > lead_e[0]:
                    lead_e = (amt_e, e["code"], e["name"])
                epc, ec = prev_close.get(eglb) or 0.0, last_etf_c[eglb]
                if epc > 0 and ec is not None:
                    w = e["avg20_yi"]
                    w_num += (ec / epc - 1.0) * 100.0 * w
                    w_den += w

            basket_pct_k = (w_num / w_den) if w_den > 0 else None
            prem_bp_k = ((basket_pct_k - idx_pct_k) * 100.0) if (basket_pct_k is not None and idx_pct_k is not None) else None
            cum_amt_idx += min_amt
            cum_base_idx += min_base
            all_amt[k] += min_amt
            all_base[k] += min_base
            if basket_pct_k is not None and w_den > 0:
                all_etf_w_num[k] += basket_pct_k * w_den
                all_etf_w_den[k] += w_den

            ratio_k = (min_amt / min_base) if min_base > 1e-6 else 0.0
            if min_amt >= 0.25 and ratio_k >= 2.0:
                surge_2x += 1
            if min_amt > peak_amt:
                peak_amt, peak_t, peak_ratio = min_amt, hhmm, ratio_k
            if min_amt >= 0.45 and ratio_k >= 1.8 and lead_e is not None:
                timeline_raw.append({
                    "t": hhmm, "index_id": idx_id, "short_name": b["short_name"],
                    "amt_yi": round(min_amt, 2), "base_yi": round(min_base, 2), "ratio": round(ratio_k, 2),
                    "idx_pct": round(idx_pct_k, 2) if idx_pct_k is not None else None,
                    "prem_bp": round(prem_bp_k, 1) if prem_bp_k is not None else None,
                    "tag": _classify_event_tag(hhmm, idx_pct_k), "lead_code": lead_e[1], "lead_name": lead_e[2],
                })
            out_bars.append({
                "a": round(min_amt, 3), "b": round(min_base, 3),
                "i": round(idx_pct_k, 2) if idx_pct_k is not None else None,
                "e": round(basket_pct_k, 2) if basket_pct_k is not None else None,
                "p": round(prem_bp_k, 1) if prem_bp_k is not None else None,
            })

        last_bar = out_bars[-1] if out_bars else {}
        idx_avg20 = sum(e["avg20_yi"] for e in etf_list)
        all_avg20 += idx_avg20
        etf_rows: List[Dict[str, Any]] = []
        for e in etf_list:
            eglb = e["glb"]
            epc, ec, ipct = prev_close.get(eglb) or 0.0, last_etf_c[eglb], last_bar.get("i")
            epct = round((ec / epc - 1.0) * 100.0, 2) if (epc > 0 and ec is not None) else None
            row_e = {
                "code": e["code"], "ts_code": e["ts_code"], "name": e["name"], "index_name": b["short_name"],
                "amt_yi": round(etf_cum_amt[eglb], 2), "base_cum_yi": round(etf_cum_base[eglb], 2),
                "avg20_yi": round(e["avg20_yi"], 2),
                "ratio": round(etf_cum_amt[eglb] / etf_cum_base[eglb], 2) if etf_cum_base[eglb] > 1e-6 else None,
                "pct": epct,
                "prem_bp": round((epct - ipct) * 100.0, 1) if (epct is not None and ipct is not None) else None,
            }
            etf_rows.append(row_e)
            all_etfs_rows.append(row_e)
        etf_rows.sort(key=lambda r: r["amt_yi"], reverse=True)

        sb = style_agg.get(b["style"])
        if sb is not None:
            sb["amt_yi"] += cum_amt_idx
            sb["base_yi"] += cum_base_idx
            if last_bar.get("i") is not None and cum_amt_idx > 0:
                sb["w_pct_num"] += float(last_bar["i"]) * cum_amt_idx
                sb["w_pct_den"] += cum_amt_idx

        indices_out[idx_id] = _make_index_entry(
            b, etf_rows, out_bars, amt_yi=cum_amt_idx, base_yi=cum_base_idx, avg20_yi=idx_avg20,
            peak_t=peak_t, peak_amt=peak_amt, peak_ratio=peak_ratio, surge_2x=surge_2x,
        )

    all_idx_bars, all_idx_pc = bars_by_glb.get(ALL_A_DEF["glb"]) or {}, prev_close.get(ALL_A_DEF["glb"]) or 0.0
    last_all_c: Optional[float] = all_idx_pc if all_idx_pc > 0 else None
    all_bars_out: List[Dict[str, Any]] = []
    all_peak_t, all_peak_amt, all_peak_ratio, all_surge_2x = "", 0.0, 0.0, 0
    for k, hhmm in enumerate(times):
        ab = all_idx_bars.get(hhmm)
        if ab is not None:
            last_all_c = ab[0]
        apct = ((last_all_c / all_idx_pc - 1.0) * 100.0) if (all_idx_pc > 0 and last_all_c is not None) else None
        epct = (all_etf_w_num[k] / all_etf_w_den[k]) if all_etf_w_den[k] > 0 else None
        aprem = ((epct - apct) * 100.0) if (epct is not None and apct is not None) else None
        ratio_k = (all_amt[k] / all_base[k]) if all_base[k] > 1e-6 else 0.0
        if all_amt[k] >= 1.5 and ratio_k >= 2.0:
            all_surge_2x += 1
        if all_amt[k] > all_peak_amt:
            all_peak_amt, all_peak_t, all_peak_ratio = all_amt[k], hhmm, ratio_k
        all_bars_out.append({
            "a": round(all_amt[k], 3), "b": round(all_base[k], 3),
            "i": round(apct, 2) if apct is not None else None,
            "e": round(epct, 2) if epct is not None else None,
            "p": round(aprem, 1) if aprem is not None else None,
        })

    all_tot_amt, all_tot_base = sum(all_amt), sum(all_base)
    all_etfs_rows.sort(key=lambda r: r["amt_yi"], reverse=True)
    indices_out["all_a"] = _make_index_entry(
        ALL_A_DEF, all_etfs_rows, all_bars_out, amt_yi=all_tot_amt, base_yi=all_tot_base, avg20_yi=all_avg20,
        peak_t=all_peak_t, peak_amt=all_peak_amt, peak_ratio=all_peak_ratio, surge_2x=all_surge_2x,
    )

    quadrants = [
        {
            "name": st_name, "amt_yi": round(sb["amt_yi"], 2),
            "share_pct": round((sb["amt_yi"] / all_tot_amt * 100.0) if all_tot_amt > 1e-6 else 0.0, 1),
            "cum_ratio": round(sb["amt_yi"] / sb["base_yi"], 2) if sb["base_yi"] > 1e-6 else None,
            "idx_pct": round(sb["w_pct_num"] / sb["w_pct_den"], 2) if sb["w_pct_den"] > 1e-6 else None,
        }
        for st_name in STYLE_ORDER for sb in (style_agg[st_name],)
    ]

    timeline_raw.sort(key=lambda x: (x["t"], x["ratio"], x["amt_yi"]), reverse=True)
    is_live_session = (not sim_replay) and (not use_history) and (not is_postclose) and (asof < "15:00")
    resp = {
        "ok": True, "available": True, "schema": 1,
        "meta": {
            "date": _d8_to_iso(trade_d8) or trade_d8, "asof": asof,
            "is_live": is_live_session, "is_postclose": (not is_live_session) and (not sim_replay),
            "sim_replay": bool(sim_replay), "baseline_source": baseline_src,
            "bars_count": n_bars, "total_slots": len(SESSION_SLOTS),
            "note": (
                "盘中 1 分钟宽基龙头 ETF 成交脉冲 + 相对溢价追踪（官方份额于盘后 21:45–22:50 更新）"
                if not sim_replay else f"回放态分时截断至 {asof}（严格零前视）"
            ),
        },
        "times": times, "order": list(DEFAULT_ORDER), "indices": indices_out,
        "quadrants": quadrants, "timeline": timeline_raw[:20],
    }
    if resp_key not in _RESP_CACHE and len(_RESP_CACHE) >= _RESP_CACHE_MAX:
        _RESP_CACHE.pop(min(_RESP_CACHE.items(), key=lambda kv: kv[1][0])[0], None)
    _RESP_CACHE[resp_key] = (now_ts, resp)
    return resp
