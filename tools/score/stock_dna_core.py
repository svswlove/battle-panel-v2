# -*- coding: utf-8 -*-
"""stock_dna_core.py — Pure-NumPy Strictly-Causal Stock-DNA R3 Engine."""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

DNA_VER = "r3_v1"
R1_FEATS: Tuple[str, ...] = (
    "idio_fade_rate_250", "idio_fade_giveback_250", "idio_a_kill_rate_250", "idio_vol_top_rate_250",
    "idio_fake_brk20_rate_250", "idio_t_friction_250", "idio_fake_yin_rate_250", "dna_sector_decouple_120",
)
R1_SCALER_IS: Dict[str, Dict[str, float]] = {
    k: {"med": md, "scale": sc, "clip": 3.0} for k, md, sc in (
        ("idio_fade_rate_250", 0.117021, 0.055497), ("idio_fade_giveback_250", 0.005928, 0.003778),
        ("idio_a_kill_rate_250", 0.242857, 0.103493), ("idio_vol_top_rate_250", 0.590909, 0.138994),
        ("idio_fake_brk20_rate_250", 0.291667, 0.123550), ("idio_t_friction_250", -0.009675, 0.206422),
        ("idio_fake_yin_rate_250", 0.030568, 0.023722), ("dna_sector_decouple_120", 0.557617, 0.222064),
    )
}


def _shift(a: np.ndarray, k: int = 1, fill: float = np.nan) -> np.ndarray:
    out = np.full_like(a, fill)
    if 0 < k < a.shape[0]:
        out[k:] = a[:-k]
    return out


def _shift_bool(a: np.ndarray, k: int = 1) -> np.ndarray:
    out = np.zeros_like(a, dtype=bool)
    if 0 < k < a.shape[0]:
        out[k:] = a[:-k]
    return out


def _nanmean_axis1(a: np.ndarray) -> np.ndarray:
    fin = np.isfinite(a)
    cnt = np.sum(fin, axis=1)
    s = np.sum(np.where(fin, a, 0.0), axis=1, dtype=np.float64)
    out = np.full(a.shape[0], np.nan, dtype=np.float32)
    ok = cnt > 0
    out[ok] = (s[ok] / cnt[ok]).astype(np.float32)
    return out


def _roll_sum_arr(a: np.ndarray, w: int) -> np.ndarray:
    cs = np.cumsum(a, axis=0)
    rs = cs.copy()
    if w < a.shape[0]:
        rs[w:] = cs[w:] - cs[:-w]
    return rs


def _roll_sum_cnt(a: np.ndarray, w: int) -> Tuple[np.ndarray, np.ndarray]:
    fin = np.isfinite(a)
    return _roll_sum_arr(np.where(fin, a, 0.0).astype(np.float64), w), _roll_sum_arr(fin.astype(np.int32), w)


def _roll_mean(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    rs, rc = _roll_sum_cnt(a, w)
    out = np.full(a.shape, np.nan, dtype=np.float32)
    ok = rc >= min_p
    out[ok] = (rs[ok] / rc[ok]).astype(np.float32)
    return out


def _roll_sum_bool(b: np.ndarray, w: int) -> np.ndarray:
    return _roll_sum_arr(b.astype(np.int32), w)


def _roll_extrema_2d(a: np.ndarray, w: int, is_max: bool, min_p: int = 1) -> np.ndarray:
    T, S = a.shape
    if T == 0:
        return np.empty((0, S), dtype=np.float32)
    fin = np.isfinite(a)
    cnt = _roll_sum_bool(fin, w)
    safe = np.where(fin, a, -np.inf if is_max else np.inf).astype(np.float32)
    out = np.full((T, S), np.nan, dtype=np.float32)
    w_eff = min(w, T)
    if w_eff > 1:
        out[: w_eff - 1] = (np.maximum if is_max else np.minimum).accumulate(safe[: w_eff - 1], axis=0)
    if T >= w_eff:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w_eff, axis=0)
        out[w_eff - 1 :] = np.max(sw, axis=2) if is_max else np.min(sw, axis=2)
    return np.where((cnt >= min_p) & np.isfinite(out), out, np.nan).astype(np.float32)


def _roll_max_2d(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    return _roll_extrema_2d(a, w, True, min_p)


def _roll_min_2d(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    return _roll_extrema_2d(a, w, False, min_p)


def _roll_r2_2factor(y: np.ndarray, x1: np.ndarray, x2: np.ndarray, w: int, min_p: int = 25) -> np.ndarray:
    ok = np.isfinite(y) & np.isfinite(x1) & np.isfinite(x2)
    yf, a1, a2 = (np.where(ok, arr, 0.0).astype(np.float64) for arr in (y, x1, x2))
    n = _roll_sum_bool(ok, w).astype(np.float64)
    sy, s1, s2 = _roll_sum_arr(yf, w), _roll_sum_arr(a1, w), _roll_sum_arr(a2, w)
    syy, s11, s22 = _roll_sum_arr(yf * yf, w), _roll_sum_arr(a1 * a1, w), _roll_sum_arr(a2 * a2, w)
    s12, s1y, s2y = _roll_sum_arr(a1 * a2, w), _roll_sum_arr(a1 * yf, w), _roll_sum_arr(a2 * yf, w)

    out = np.full(y.shape, np.nan, dtype=np.float32)
    valid = n >= min_p
    nv = n[valid]
    vyy = np.maximum(syy[valid] - sy[valid] ** 2 / nv, 0.0)
    v11 = np.maximum(s11[valid] - s1[valid] ** 2 / nv, 0.0)
    v22 = np.maximum(s22[valid] - s2[valid] ** 2 / nv, 0.0)
    v12, v1y, v2y = s12[valid] - s1[valid] * s2[valid] / nv, s1y[valid] - s1[valid] * sy[valid] / nv, s2y[valid] - s2[valid] * sy[valid] / nv
    det = v11 * v22 - v12 * v12
    good = (vyy > 1e-12) & (det > 1e-16)
    b1 = np.where(good, (v22 * v1y - v12 * v2y) / np.maximum(det, 1e-16), 0.0)
    b2 = np.where(good, (-v12 * v1y + v11 * v2y) / np.maximum(det, 1e-16), 0.0)
    r2 = np.where(good, (b1 * v1y + b2 * v2y) / np.maximum(vyy, 1e-12), np.nan)
    r2 = np.where((~good) & (vyy > 1e-12) & (v11 > 1e-12), (v1y ** 2) / np.maximum(v11 * vyy, 1e-12), r2)
    out[valid] = np.clip(r2, 0.0, 1.0).astype(np.float32)
    return out


def _loo_l2_mean(arr: np.ndarray, l2_id: np.ndarray, fallback_1d: np.ndarray, min_board: int = 3, min_loo: int = 2) -> np.ndarray:
    T, S = arr.shape
    out = np.broadcast_to(fallback_1d[:, None], (T, S)).astype(np.float32).copy()
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols) < min_board:
            continue
        sub = arr[:, cols]
        fin = np.isfinite(sub)
        sub_z = np.where(fin, sub, 0.0)
        loo_cnt = np.sum(fin, axis=1, keepdims=True) - fin.astype(np.int32)
        loo_sum = np.sum(sub_z, axis=1, keepdims=True, dtype=np.float64) - sub_z
        out[:, cols] = np.where(loo_cnt >= min_loo, loo_sum / np.maximum(loo_cnt, 1), fallback_1d[:, None]).astype(np.float32)
    return out


def _cs_pct_rank_1d(arr: np.ndarray, mask: np.ndarray, avg_ties: bool = False) -> np.ndarray:
    out = np.full(arr.shape[0], np.nan, dtype=np.float32)
    m = mask & np.isfinite(arr)
    n = int(m.sum())
    if n < 2:
        return out
    x = arr[m].astype(np.float64)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(n, dtype=np.float32)
    if not avg_ties:
        ranks[order] = (np.arange(n, dtype=np.float32) + 0.5) / float(n)
    else:
        xs, ranks_sorted, i = x[order], np.empty(n, dtype=np.float64), 0
        while i < n:
            j = i + 1
            while j < n and xs[j] == xs[i]:
                j += 1
            ranks_sorted[i:j] = (0.5 * (i + j - 1) + 0.5) / float(n)
            i = j
        ranks[order] = ranks_sorted.astype(np.float32)
    out[m] = ranks
    return out


def _within_l2_pct_rank_1d(arr: np.ndarray, mask: np.ndarray, l2_id: np.ndarray, fallback_pct: np.ndarray) -> np.ndarray:
    out = fallback_pct.copy()
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols) < 5:
            continue
        sub_m = mask[cols] & np.isfinite(arr[cols])
        n = int(sub_m.sum())
        if n >= 5:
            order = np.argsort(arr[cols][sub_m], kind="mergesort")
            ranks = np.empty(n, dtype=np.float32)
            ranks[order] = (np.arange(n, dtype=np.float32) + 0.5) / float(n)
            out[cols[sub_m]] = ranks
    return out


def _norm_ymd(d: Any) -> str:
    s = str(d or "").strip().replace("-", "")
    return s[:8] if len(s) >= 8 else s


def _safe_round(val: Any, nd: int) -> Optional[float]:
    if val is None:
        return None
    fv = float(val)
    return round(fv, nd) if np.isfinite(fv) else None


def compute_sec_vol_pct_last(ret1_clip: np.ndarray, l2_id: np.ndarray, mkt_ret1: np.ndarray, valid_stocks: np.ndarray, vol_win: int = 60, min_p: int = 20) -> np.ndarray:
    T, S = ret1_clip.shape
    t0 = max(0, T - vol_win)
    mkt_fin = mkt_ret1[t0:T][np.isfinite(mkt_ret1[t0:T])]
    sec_vol = np.full(S, float(np.std(mkt_fin, ddof=0)) if len(mkt_fin) >= min_p else np.nan, dtype=np.float32)
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols):
            sec_r = _nanmean_axis1(ret1_clip[t0:T, cols])
            fin = sec_r[np.isfinite(sec_r)]
            if len(fin) >= min_p:
                sec_vol[cols] = float(np.std(fin, ddof=0))
    return _cs_pct_rank_1d(sec_vol, valid_stocks, avg_ties=True)


def compute_dna_r3(
    O: np.ndarray, H: np.ndarray, L: np.ndarray, C: np.ndarray, V: np.ndarray, l2_id: np.ndarray,
    dates: Sequence[Any], codes: Sequence[str], valid_stocks: Optional[np.ndarray] = None,
    min_bars: int = 60, event_lookback: int = 260,
) -> Dict[str, Any]:
    O, H, L, C, V = (np.asarray(x, dtype=np.float32) for x in (O, H, L, C, V))
    l2_id = np.asarray(l2_id, dtype=np.int32)
    T, S = C.shape
    if T == 0 or S == 0:
        return {"summary": {}, "events": {}, "mkt_ctx": {"dates": [], "mkt_ret1": [], "mkt_ret5": [], "mkt_gb": [], "mkt_fade_share": [], "mkt_fy_share": []}, "ver": DNA_VER}

    valid_bar = np.isfinite(C) & (C > 0.0)
    bar_counts = np.sum(valid_bar, axis=0)
    v_mask = (bar_counts >= int(min_bars)) if valid_stocks is None else (np.asarray(valid_stocks, dtype=bool) & (bar_counts >= int(min_bars)))
    prev_C, c_m5 = _shift(C, 1, np.nan), _shift(C, 5, np.nan)
    ret1 = np.where((prev_C > 1e-6) & np.isfinite(C), C / prev_C - 1.0, np.nan).astype(np.float32)
    ret1_clip = np.clip(ret1, -0.22, 0.22)
    mkt_ret1 = _nanmean_axis1(ret1_clip)
    l2_ret1_dec = _loo_l2_mean(ret1_clip, l2_id, mkt_ret1, min_board=2, min_loo=1)
    ret5_at_r = np.where((c_m5 > 1e-6) & np.isfinite(C), C / c_m5 - 1.0, np.nan).astype(np.float32)
    ret5_clip = np.clip(ret5_at_r, -0.45, 0.65)
    mkt_ret5_at_r = _nanmean_axis1(ret5_clip)
    l2_ret5_at_r = _loo_l2_mean(ret5_clip, l2_id, mkt_ret5_at_r, min_board=3, min_loo=2)
    ref_base = np.maximum(O, prev_C)
    spike_day = np.isfinite(H) & np.isfinite(ref_base) & (ref_base > 1e-6) & ((H / ref_base - 1.0) >= 0.025)
    raw_fade_day = spike_day & (((H - C) / np.maximum(H - L, 1e-6)) >= 0.55)
    raw_gb_all = np.where(valid_bar & (prev_C > 1e-6), np.clip((H - C) / np.maximum(prev_C, 1e-6), 0.0, 0.30), np.nan).astype(np.float32)
    raw_fake_yin = np.isfinite(O) & np.isfinite(C) & (prev_C > 1e-6) & (O > prev_C * 1.01) & (C < O * 0.99)
    raw_t_fric = np.where(valid_bar & np.isfinite(H) & np.isfinite(L) & np.isfinite(O) & (prev_C > 1e-6), np.clip((H - L) / (np.abs(C - O) + 0.005 * prev_C), 0.0, 10.0), np.nan).astype(np.float32)
    mkt_gb_day = _nanmean_axis1(raw_gb_all)
    l2_gb_day = _loo_l2_mean(raw_gb_all, l2_id, mkt_gb_day, min_board=3, min_loo=2)
    fade_f, fy_f = np.where(valid_bar, raw_fade_day.astype(np.float32), np.nan), np.where(valid_bar, raw_fake_yin.astype(np.float32), np.nan)
    mkt_fade_share, mkt_fy_share = _nanmean_axis1(fade_f), _nanmean_axis1(fy_f)
    l2_fade_share, l2_fy_share = _loo_l2_mean(fade_f, l2_id, mkt_fade_share, min_board=3, min_loo=2), _loo_l2_mean(fy_f, l2_id, mkt_fy_share, min_board=3, min_loo=2)
    l2_tfric_day = _loo_l2_mean(raw_t_fric, l2_id, _nanmean_axis1(raw_t_fric), min_board=3, min_loo=2)
    peer_gb = np.maximum(l2_gb_day, mkt_gb_day[:, None])
    ex_gb_on_spike = np.where(spike_day, np.maximum(raw_gb_all - peer_gb, 0.0), np.nan).astype(np.float32)
    idio_fade_day = raw_fade_day & ((raw_gb_all - peer_gb) >= 0.015) & (l2_fade_share < 0.45) & (mkt_fade_share[:, None] < 0.40)
    idio_fake_yin = raw_fake_yin & (l2_fy_share < 0.35) & (mkt_fy_share[:, None] < 0.30)
    ex_t_fric = (raw_t_fric - l2_tfric_day).astype(np.float32)
    c_m2 = _shift(C, 2, np.nan)
    ret2 = np.where((c_m2 > 1e-6) & np.isfinite(C), C / c_m2 - 1.0, np.nan)
    imp_r = _shift_bool(np.isfinite(ret1) & ((ret1 >= 0.05) | (np.isfinite(ret2) & (ret2 >= 0.08))), 5)
    O_s, C_s, prevC_s = _shift(O, 5, np.nan), _shift(C, 5, np.nan), _shift(prev_C, 5, np.nan)
    raw_akill_r = imp_r & np.isfinite(C) & np.isfinite(O_s) & ((_roll_min_2d(C, 5, min_p=3) <= O_s) | ((C_s - C) / np.maximum(C_s - prevC_s, 1e-6) >= 0.70))
    ex_ret5_at_r = ret5_at_r - l2_ret5_at_r
    idio_akill_r = raw_akill_r & np.isfinite(ret5_at_r) & np.isfinite(l2_ret5_at_r) & (((ex_ret5_at_r <= -0.04) & (l2_ret5_at_r > -0.04) & (mkt_ret5_at_r[:, None] > -0.03)) | (ex_ret5_at_r <= -0.08))
    victim_akill_r = raw_akill_r & (~idio_akill_r) & ((l2_ret5_at_r <= -0.04) | (mkt_ret5_at_r[:, None] <= -0.03))
    hhv20_prev = _shift(_roll_max_2d(H, 20, min_p=12), 1, np.nan)
    brk_r = _shift_bool(np.isfinite(C) & np.isfinite(hhv20_prev) & (C > hhv20_prev) & (_shift(C, 1, np.nan) <= _shift(hhv20_prev, 1, np.nan)), 5)
    hhv_at_s = _shift(hhv20_prev, 5, np.nan)
    idio_fbrk_r = brk_r & np.isfinite(C) & np.isfinite(hhv_at_s) & (C < hhv_at_s) & np.isfinite(ret5_at_r) & np.isfinite(l2_ret5_at_r) & (ex_ret5_at_r <= -0.03) & (l2_ret5_at_r > -0.04)
    vm20_prev = _shift(_roll_mean(V, 20, min_p=12), 1, np.nan)
    vs_r = _shift_bool(np.isfinite(V) & np.isfinite(vm20_prev) & (vm20_prev > 0.0) & (V >= 2.0 * vm20_prev) & (ret1 > 0.0), 5)
    idio_vtop_r = vs_r & np.isfinite(ret5_at_r) & np.isfinite(l2_ret5_at_r) & (ex_ret5_at_r < 0.0)
    r2_120 = _roll_r2_2factor(ret1_clip, np.broadcast_to(mkt_ret1[:, None], (T, S)), l2_ret1_dec, 120, min_p=40)
    last = T - 1
    def _cnt(b: np.ndarray, w: int) -> np.ndarray:
        return _roll_sum_bool(b, w)[last]

    feats_last: Dict[str, np.ndarray] = {
        "idio_fade_rate_250": ((_cnt(idio_fade_day, 250).astype(np.float32) + 1.5) / (_cnt(spike_day, 250).astype(np.float32) + 3.0)).astype(np.float32),
        "idio_fade_giveback_250": _roll_mean(ex_gb_on_spike, 250, min_p=5)[last],
        "idio_a_kill_rate_250": ((_cnt(idio_akill_r, 250).astype(np.float32) + 1.5) / (_cnt(imp_r & (~victim_akill_r), 250).astype(np.float32) + 3.0)).astype(np.float32),
        "idio_vol_top_rate_250": ((_cnt(idio_vtop_r, 250).astype(np.float32) + 1.5) / (_cnt(vs_r, 250).astype(np.float32) + 3.0)).astype(np.float32),
        "idio_fake_brk20_rate_250": ((_cnt(idio_fbrk_r, 250).astype(np.float32) + 1.5) / (_cnt(brk_r, 250).astype(np.float32) + 3.0)).astype(np.float32),
        "idio_t_friction_250": _roll_mean(ex_t_fric, 250, min_p=20)[last],
        "idio_fake_yin_rate_250": (_cnt(idio_fake_yin, 250).astype(np.float32) / np.maximum(_cnt(valid_bar, 250).astype(np.float32), 1.0)).astype(np.float32),
        "dna_sector_decouple_120": (1.0 - r2_120[last]).astype(np.float32),
    }

    imp_cnt_120, iak_cnt_120, vic_cnt_120, ifb_cnt_250_i = _cnt(imp_r, 120), _cnt(idio_akill_r, 120), _cnt(victim_akill_r, 120), _cnt(idio_fbrk_r, 250)
    r1_tox = np.zeros(S, dtype=np.float32)
    w_eq = 1.0 / float(len(R1_FEATS))
    for fn in R1_FEATS:
        arr, sc = feats_last[fn], R1_SCALER_IS[fn]
        r1_tox += (w_eq * np.where(np.isfinite(arr), np.clip((arr - sc["med"]) / sc["scale"], -sc["clip"], sc["clip"]), 0.0)).astype(np.float32)
    r1_tox = np.where(v_mask, r1_tox, np.nan).astype(np.float32)

    r1_pct = _cs_pct_rank_1d(r1_tox, v_mask, avg_ties=False)
    r2_pct = _within_l2_pct_rank_1d(r1_tox, v_mask, l2_id, r1_pct)
    r3_hybrid = (0.5 * r1_pct + 0.5 * r2_pct).astype(np.float32)
    sec_vol_pct = compute_sec_vol_pct_last(ret1_clip, l2_id, mkt_ret1, v_mask, vol_win=60, min_p=20)

    summary: Dict[str, Dict[str, Any]] = {}
    for s_idx, c6 in enumerate(codes):
        ok_s = bool(v_mask[s_idx]) and bool(np.isfinite(r3_hybrid[s_idx]))
        imp120, iak120, vic120, ifb250 = int(imp_cnt_120[s_idx]), int(iak_cnt_120[s_idx]), int(vic_cnt_120[s_idx]), int(ifb_cnt_250_i[s_idx])
        r3_v = round(float(r3_hybrid[s_idx]), 4) if ok_s else None
        sv_v = _safe_round(sec_vol_pct[s_idx], 4) if ok_s else None
        summary[str(c6)] = {
            "dna_r3_tox": r3_v, "dna_r1_pct": _safe_round(r1_pct[s_idx], 4) if ok_s else None,
            "dna_r2_pct": _safe_round(r2_pct[s_idx], 4) if ok_s else None,
            "dna_r3_score": round((1.0 - r3_v) * 100.0, 1) if r3_v is not None else None,
            "dna_badge": ("独立恶庄高危" if r3_v >= 0.90 else ("恶庄警惕" if r3_v >= 0.80 else "")) if r3_v is not None else "",
            "sec_vol_pct": sv_v, "sec_vol_badge": "高波板块" if (sv_v is not None and sv_v >= 0.80) else "",
            "dna_idio_akill_120": iak120 if ok_s else 0, "dna_victim_akill_120": vic120 if ok_s else 0,
            "dna_idio_fbrk_250": ifb250 if ok_s else 0,
            "dna_drift_alarm": bool(ok_s and iak120 >= 2 and (float(iak120) / float(max(imp120, 1)) >= 0.50)),
            "dna_ver": DNA_VER,
        }

    t_ev0 = max(0, T - int(event_lookback))
    dates_ymd = [_norm_ymd(d) for d in dates[t_ev0:T]]
    mkt_ctx = {
        "dates": dates_ymd, "mkt_ret1": [_safe_round(x, 4) for x in mkt_ret1[t_ev0:T]],
        "mkt_ret5": [_safe_round(x, 4) for x in mkt_ret5_at_r[t_ev0:T]], "mkt_gb": [_safe_round(x, 4) for x in mkt_gb_day[t_ev0:T]],
        "mkt_fade_share": [_safe_round(x, 4) for x in mkt_fade_share[t_ev0:T]], "mkt_fy_share": [_safe_round(x, 4) for x in mkt_fy_share[t_ev0:T]],
    }
    events: Dict[str, List[Dict[str, Any]]] = {}
    ak_sub, fb_sub = idio_akill_r[t_ev0:T], idio_fbrk_r[t_ev0:T]
    for ti_rel, si in zip(*np.nonzero(ak_sub | fb_sub)):
        ti_rel_i, si_i = int(ti_rel), int(si)
        ti_abs = t_ev0 + ti_rel_i
        r5_v, l2_r5_v = _safe_round(float(ret5_at_r[ti_abs, si_i]) * 100.0, 1), _safe_round(float(l2_ret5_at_r[ti_abs, si_i]) * 100.0, 1)
        lst = events.setdefault(str(codes[si_i]), [])
        if ak_sub[ti_rel_i, si_i]:
            lst.append({"d": dates_ymd[ti_rel_i], "t": "akill", "r5": r5_v, "l2_r5": l2_r5_v})
        if fb_sub[ti_rel_i, si_i]:
            lst.append({"d": dates_ymd[ti_rel_i], "t": "fbrk", "r5": r5_v, "l2_r5": l2_r5_v})
    return {"summary": summary, "events": events, "mkt_ctx": mkt_ctx, "ver": DNA_VER}
