# -*- coding: utf-8 -*-
"""纯量价「完美图」多策略因果特征与 Zg 指标算子库（零未来函数、分策略解耦、V[t]/V[t-1] 锚定）。"""
from __future__ import annotations

import math
import os
from bisect import bisect_right
from datetime import date as _date
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

try:
    from tools._common import clamp as _clip_s, default_data_dir, norm_d8, read_json
except ImportError:
    from .._common import clamp as _clip_s, default_data_dir, norm_d8, read_json

SEQ_LEN, MIN_WARMUP, MACRO_WARMUP_DAYS, EPS = 60, 120, 260, 1e-8
DEFAULT_INDEX_880008_PATH = (
    (Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else default_data_dir() / "panel_v2")
    / "thermometer" / "index_880008_series.json"
)
_ALL_A_CLOSE_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, float]]] = {}

STRATEGIES = ("B1", "B2", "B3", "BRICK", "NEEDLE")
SEQ_CHANNEL_NAMES: Tuple[str, ...] = (
    "rel_log_c", "body_ret", "day_ret", "upper_wick_atr", "lower_wick_atr", "range_atr", "dlog_vol_1d", "signed_dlog_vol_1d",
    "vol_to_peak20", "dist_white", "dist_yellow", "wy_spread", "kdj_j_norm", "brick_norm", "brick_delta", "rsl_gap",
)
GEO_FEATURE_NAMES: Tuple[str, ...] = (
    "white_gt_yellow", "white_slope_5d", "yellow_slope_10d", "wy_pinch_pct", "lin20_angle_deg", "lin20_r2", "dist_60d_low_pct",
    "above_yellow_days_20d", "higher_high_20d", "higher_low_20d", "n_wave_a_ret", "n_wave_b_retrace_ratio", "n_low_hold_margin",
    "days_since_key_k", "hold_above_key_k_open", "hold_above_key_k_low", "box15_width_pct", "box15_breakout_ratio",
    "b1_zone_exists_prev8d", "b1_retro_best_offset", "b2_exists_prev3d", "b3_hold_b2_mid_ratio", "r_vol_1d", "r_vol_prev1d",
    "consec_vol_shrink_days", "vol_ratio_to_up_peak20", "red_green_vol_ratio_20d", "red_green_body_ratio_20d",
    "pullback_avg_dlog_vol", "b2_vol_jump_vs_prev", "b3_vol_shrink_vs_prev", "b3_vol_to_b2_vol", "body_to_range_t",
    "close_pos_in_bar_t", "brick_is_first_red", "brick_red_to_prev_green_ratio", "brick_prev_green_run_days", "rsl_short_3",
    "rsl_long_21", "needle_lower_wick_recover", "centipede_wick_density_15d", "dead_fish_flag_20d", "yin_34_peak_vol_5d",
    "s1_big_green_hat_20d", "double_top_heavy_yin_20d", "green_fat_red_thin_20d", "sym_falling_knife_flag", "pit_rim_volume_kill_10d",
)
DIRTY_FEATURE_INDICES: Tuple[int, ...] = tuple(range(40, 48))
MACRO_FEATURE_NAMES: Tuple[str, ...] = (
    "pos_in_250d_range", "dist_250d_low_log", "dist_250d_high_pct", "box120_width_pct", "box120_breakout_ratio", "ma250_dist_pct",
    "ma250_slope_10d", "wk_white_gt_yellow", "wk_wy_spread_pct", "wk_white_slope_3w", "wk_yellow_slope_4w", "wk_close_to_white_pct",
    "wk_kdj_j_norm", "wk_n_retrace_16w", "wk_dlog_vol_norm", "wk_red_green_vol_12w", "rs_ret_20d", "rs_ret_60d", "rs_ret_120d",
    "rs_above_ema20_pct", "rs_pos_60d", "rs_down_mkt_resil_10d",
)

def _pct(a: float, b: float, lo: float, hi: float) -> float:
    return _clip_s((a / max(b, EPS) - 1.0) * 100.0, lo, hi)

def _shift1(arr: np.ndarray) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    return np.concatenate((a[:1], a[:-1])) if len(a) > 1 else a.copy()

def _safe_pct_pos(num: np.ndarray, span: np.ndarray, default: float = 50.0) -> np.ndarray:
    return np.where(span > EPS, num / np.maximum(span, EPS) * 100.0, default)

def load_all_a_close_map(json_path: Optional[Path] = None) -> Dict[str, float]:
    """Read-only cached loader for 880008 All-A index daily close map {YYYYMMDD: close}."""
    p = Path(json_path) if json_path is not None else DEFAULT_INDEX_880008_PATH
    if not p.is_file():
        return {}
    st, key = p.stat(), str(p.resolve())
    sig = (st.st_mtime_ns, st.st_size)
    if key in _ALL_A_CLOSE_CACHE and _ALL_A_CLOSE_CACHE[key][0] == sig:
        return _ALL_A_CLOSE_CACHE[key][1]
    raw = read_json(p)
    rows = raw.get("series") if isinstance(raw, dict) else raw
    out = {
        dt: val for r in (rows if isinstance(rows, list) else ())
        if isinstance(r, dict) and r.get("close") is not None
        and (dt := norm_d8(r.get("date", ""))) and math.isfinite(val := float(r["close"])) and val > EPS
    }
    _ALL_A_CLOSE_CACHE[key] = (sig, out)
    return out

def align_market_close_causal(dates: Sequence[object], mkt_map: Dict[str, float]) -> np.ndarray:
    """Align 880008 close to stock trading dates causally (<= date_i forward-fill, zero lookahead)."""
    out = np.full(len(dates), np.nan, dtype=np.float64)
    if dates and mkt_map:
        keys = sorted(mkt_map)
        vals = [mkt_map[k] for k in keys]
        for i, raw_d in enumerate(dates):
            if (pos := bisect_right(keys, norm_d8(raw_d)) - 1) >= 0:
                out[i] = vals[pos]
    return out

@lru_cache(maxsize=None)
def _iso_week_key(ymd: str) -> Tuple[int, int]:
    iso = _date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8])).isocalendar()
    return int(iso[0]), int(iso[1])

def _rolling_mean(arr: np.ndarray, window: int) -> np.ndarray:
    out = np.full(len(arr), np.nan, dtype=np.float64)
    if len(arr) >= window > 0:
        csum = np.cumsum(np.insert(arr.astype(np.float64), 0, 0.0))
        out[window - 1 :] = (csum[window:] - csum[:-window]) / float(window)
    return out

def _rolling_ext(arr: np.ndarray, window: int, is_max: bool) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    n, out = len(a), np.empty(len(a), dtype=np.float64)
    if (pre := min(n, window - 1)) > 0:
        out[:pre] = (np.maximum if is_max else np.minimum).accumulate(a[:pre])
    if n >= window:
        wv = sliding_window_view(a, window)
        out[window - 1 :] = wv.max(axis=-1) if is_max else wv.min(axis=-1)
    return out

def _iir_smooth(arr: np.ndarray, alpha: float, *, skip_nan: bool = False, init: Optional[float] = None) -> np.ndarray:
    n, out = len(arr), np.empty(len(arr), dtype=np.float64)
    if n == 0:
        return out
    one_m = 1.0 - alpha
    v, start = (init, 0) if init is not None else (float(arr[0]), 1)
    if init is None:
        out[0] = v
    for i in range(start, n):
        if not (skip_nan and math.isnan(x := float(arr[i]))):
            v = alpha * float(arr[i]) + one_m * v
        out[i] = v
    return out

def _causal_ffill_positive(arr: np.ndarray, fallback: float = 1.0) -> np.ndarray:
    a, last = np.asarray(arr, dtype=np.float64).copy(), fallback
    for i, val in enumerate(a):
        last = float(val) if (np.isfinite(val) and val > EPS) else last
        a[i] = last
    return a

def _compute_causal_macro_weekly_rs(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray,
    day_ret: np.ndarray, dates: Sequence[object], mkt_c: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute zero-lookahead 22-dim macro + weekly Zg + RS matrix (N, 22) in O(N)."""
    n = len(c)
    mat, valid_mask = np.zeros((n, 22), dtype=np.float32), np.zeros(n, dtype=bool)
    if n == 0:
        return mat, valid_mask
    # Block A: Daily 120-250d Macro Position & Box (m0..m6)
    ma250, hhv250, llv250 = _rolling_mean(c, 250), _rolling_ext(h, 250, True), _rolling_ext(l, 250, False)
    hhv120, llv120 = _rolling_ext(h, 120, True), _rolling_ext(l, 120, False)
    c_safe, lo250 = np.maximum(c, EPS), np.maximum(llv250, EPS)
    mat[:, 0] = np.clip((c_safe - lo250) / np.maximum(hhv250 - lo250, EPS), 0.0, 1.0)
    mat[:, 1] = np.clip(np.log(c_safe / lo250), 0.0, 2.0)
    mat[:, 2] = np.clip((c_safe / np.maximum(hhv250, EPS) - 1.0) * 100.0, -60.0, 0.0)
    mat[:120, 3] = 50.0
    if n > 120:
        hi120p, lo120p = hhv120[119 : n - 1], np.maximum(llv120[119 : n - 1], EPS)
        mat[120:, 3] = np.clip((hi120p / lo120p - 1.0) * 100.0, 0.0, 150.0)
        mat[120:, 4] = np.clip((c_safe[120:] - hi120p) / np.maximum(hi120p - lo120p, EPS), -1.5, 1.5)
    ma_ok = np.isfinite(ma250) & (ma250 > EPS)
    if np.any(ma_ok):
        mat[ma_ok, 5] = np.clip((c_safe[ma_ok] / ma250[ma_ok] - 1.0) * 100.0, -50.0, 120.0)
    if n > 10 and np.any(slp_ok := ma_ok[10:] & ma_ok[:-10]):
        idx_slp = np.where(slp_ok)[0] + 10
        mat[idx_slp, 6] = np.clip((ma250[idx_slp] / ma250[idx_slp - 10] - 1.0) * 100.0, -10.0, 20.0)
    # Block B: O(N) Causal Weekly Zg Dual-Line, N-Wave & Active-Day Pace Volume (m7..m15)
    alpha_w, one_m_w = 2.0 / 11.0, 9.0 / 11.0
    fin_o, fin_h, fin_l, fin_c, fin_vr, fin_w, fin_y = ([] for _ in range(7))
    fin_csum, cur_key = [0.0], None
    fin_e1 = fin_e2 = e1 = e2 = wy = rw_o = rw_h = rw_l = rw_c = rw_vsum = cur_vr = 0.0
    fin_k = fin_d = kk = dd = 50.0
    rw_nact, has_wy = 0, False
    for i, (oi, hi, li, ci, vi, m_ok) in enumerate(zip(o.tolist(), h.tolist(), l.tolist(), c.tolist(), v.tolist(), ma_ok.tolist())):
        wk = _iso_week_key(norm_d8(dates[i]))
        if cur_key is None or wk != cur_key:
            if cur_key is not None:
                for lst, val in zip((fin_o, fin_h, fin_l, fin_c, fin_vr, fin_w, fin_y), (rw_o, rw_h, rw_l, rw_c, cur_vr, e2, wy if has_wy else math.nan)):
                    lst.append(val)
                fin_csum.append(fin_csum[-1] + rw_c)
                fin_e1, fin_e2, fin_k, fin_d = e1, e2, kk, dd
            cur_key, rw_o, rw_h, rw_l, rw_c = wk, oi, hi, li, ci
            rw_vsum, rw_nact = (vi, 1) if vi > EPS else (0.0, 0)
        else:
            rw_h, rw_l, rw_c = max(rw_h, hi), min(rw_l, li), ci
            if vi > EPS:
                rw_vsum, rw_nact = rw_vsum + vi, rw_nact + 1
        cur_vr, wd = (rw_vsum / rw_nact if rw_nact > 0 else 0.0), len(fin_c)
        e1 = rw_c if wd == 0 else alpha_w * rw_c + one_m_w * fin_e1
        e2 = rw_c if wd == 0 else alpha_w * e1 + one_m_w * fin_e2
        has_wy = wd >= 47
        wy = (fin_csum[wd] - fin_csum[wd - 47] + rw_c) / 48.0 if has_wy else e2
        ks = max(0, wd - 8)
        lo9, hi9 = (min(rw_l, min(fin_l[ks:wd])), max(rw_h, max(fin_h[ks:wd]))) if wd > ks else (rw_l, rw_h)
        rsv_w = (rw_c - lo9) / (hi9 - lo9) * 100.0 if (hi9 - lo9) > EPS else 50.0
        kk = (2.0 * fin_k + rsv_w) / 3.0
        dd = (2.0 * fin_d + kk) / 3.0
        y_p4 = fin_y[wd - 4] if (has_wy and wd >= 51) else math.nan
        m13 = 1.0
        if wd >= 2:
            ns = max(0, wd - 16)
            pk_i = max(range(ns, wd), key=fin_h.__getitem__)
            pk_v, tr_v = fin_h[pk_i], max(min(fin_l[ns : pk_i + 1]), EPS)
            if pk_v > tr_v * 1.08:
                m13 = _clip_s((pk_v - min(rw_l, min(fin_l[pk_i:wd]))) / max(pk_v - tr_v, EPS), 0.0, 1.5)
        m14 = _clip_s(math.log(cur_vr / fin_vr[wd - 1]), -2.5, 2.5) if (wd >= 1 and cur_vr > EPS and fin_vr[wd - 1] > EPS) else 0.0
        ws = max(0, wd - 11)
        rv_s = [fin_vr[j] for j in range(ws, wd) if fin_c[j] > fin_o[j]] + ([cur_vr] if rw_c > rw_o else [])
        gv_s = [fin_vr[j] for j in range(ws, wd) if fin_c[j] < fin_o[j]] + ([cur_vr] if rw_c < rw_o else [])
        g_avg = sum(gv_s) / len(gv_s) if gv_s else 0.0
        m15 = _clip_s((sum(rv_s) / len(rv_s)) / g_avg, 0.2, 5.0) if (rv_s and g_avg > EPS) else (1.5 if rv_s else (0.5 if gv_s else 1.0))
        mat[i, 7:16] = (
            1.0 if e2 > wy else 0.0, _pct(e2, wy, -35.0, 50.0), _pct(e2, fin_w[wd - 3], -25.0, 30.0) if wd >= 3 else 0.0,
            _pct(wy, y_p4, -15.0, 25.0) if (math.isfinite(y_p4) and y_p4 > EPS) else 0.0,
            _pct(rw_c, e2, -30.0, 45.0), _clip_s((3.0 * kk - 2.0 * dd) / 100.0, -0.3, 1.3), m13, m14, m15,
        )
        valid_mask[i] = i >= MACRO_WARMUP_DAYS - 1 and m_ok and has_wy
    # Block C: Relative Strength vs 880008 All-A Index (m16..m21)
    if mkt_c is not None and len(mkt_c) == n and np.any(np.isfinite(mkt_c) & (mkt_c > EPS)):
        m_arr = _causal_ffill_positive(mkt_c, fallback=1.0)
        rs = np.log(c_safe / np.maximum(m_arr, EPS))
        rs_ema20, rs_min60, rs_max60 = _iir_smooth(rs, 2.0 / 21.0), _rolling_ext(rs, 60, False), _rolling_ext(rs, 60, True)
        prev_m, idx_a = _shift1(m_arr), np.arange(n)
        mkt_ret = (m_arr - prev_m) / np.maximum(prev_m, EPS)
        for col, lag, lo, hi in ((16, 20, -50.0, 80.0), (17, 60, -60.0, 120.0), (18, 120, -80.0, 160.0)):
            mat[:, col] = np.clip((rs - rs[np.maximum(0, idx_a - lag)]) * 100.0, lo, hi)
        mat[:, 19] = np.clip((rs - rs_ema20) * 100.0, -30.0, 40.0)
        mat[:, 20] = np.clip((rs - rs_min60) / np.maximum(rs_max60 - rs_min60, 1e-4), 0.0, 1.0)
        is_dn = mkt_ret <= -0.005
        is_dn[0] = False
        cs_val = np.cumsum(np.insert(np.where(is_dn, (day_ret - mkt_ret) * 100.0, 0.0), 0, 0.0))
        cs_cnt = np.cumsum(np.insert(is_dn.astype(np.int32), 0, 0))
        lo10, hi10 = np.maximum(1, idx_a - 9), idx_a + 1
        cnt10 = cs_cnt[hi10] - cs_cnt[lo10]
        mat[:, 21] = np.where(cnt10 > 0, np.clip((cs_val[hi10] - cs_val[lo10]) / np.maximum(cnt10, 1), -15.0, 20.0), 0.0)
    else:
        mat[:, 20] = 0.5
    return mat, valid_mask

def compute_zg_series(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray,
    *, dates: Optional[Sequence[object]] = None, mkt_c: Optional[np.ndarray] = None,
) -> Dict[str, np.ndarray]:
    """Compute core Zg pure price-volume indicator series causally (+ optional 22-dim macro)."""
    c = _causal_ffill_positive(c, 1.0)
    c0 = float(c[0]) if len(c) > 0 else 1.0
    o = _causal_ffill_positive(o, c0)
    h, l = np.maximum(_causal_ffill_positive(h, c0), np.maximum(o, c)), np.minimum(_causal_ffill_positive(l, c0), np.minimum(o, c))
    v = np.maximum(np.nan_to_num(np.asarray(v, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0), 0.0)
    white = _iir_smooth(_iir_smooth(c, 2.0 / 11.0), 2.0 / 11.0)
    yellow = 0.25 * sum(_rolling_mean(c, w) for w in (14, 28, 57, 114))
    prev_c, prev_v = _shift1(c), _shift1(v)
    prev_c_safe = np.maximum(prev_c, EPS)
    day_ret, body_ret = (c - prev_c) / prev_c_safe, (c - o) / prev_c_safe
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    atr14 = np.maximum(_iir_smooth(tr, 1.0 / 14.0, skip_nan=True), np.maximum(c * 0.005, EPS))
    r_vol_1d = np.clip(np.where((v > EPS) & (prev_v > EPS), v / np.maximum(prev_v, EPS), 1.0), 0.05, 20.0)
    dlog_vol_1d = np.clip(np.log(np.maximum(r_vol_1d, EPS)), -2.5, 2.5)
    peak_up_v20 = _rolling_ext(np.where((c >= o) | (day_ret > 0.0), v, 0.0), 20, True)
    vol_to_peak20 = np.clip(v / np.where(peak_up_v20 > EPS, peak_up_v20, np.maximum(_rolling_ext(v, 20, True), EPS)), 0.0, 3.0)
    llv9, hhv9 = _rolling_ext(l, 9, False), _rolling_ext(h, 9, True)
    kdj_k = _iir_smooth(_safe_pct_pos(c - llv9, hhv9 - llv9), 1.0 / 3.0, init=50.0)
    kdj_j = 3.0 * kdj_k - 2.0 * _iir_smooth(kdj_k, 1.0 / 3.0, init=50.0)
    hhv4, llv4 = _rolling_ext(h, 4, True), _rolling_ext(l, 4, False)
    var2a = _iir_smooth(_safe_pct_pos(hhv4 - c, hhv4 - llv4) - 90.0, 0.25, skip_nan=True) + 100.0
    var5a = _iir_smooth(_iir_smooth(_safe_pct_pos(c - llv4, hhv4 - llv4), 1.0 / 6.0, skip_nan=True), 1.0 / 6.0, skip_nan=True) + 100.0
    brick = np.where(var5a - var2a > 4.0, var5a - var2a - 4.0, 0.0)
    prev_brick = _shift1(brick)
    brick_delta = brick - prev_brick
    brick_is_red = (brick > prev_brick + 1e-6) & (brick > 1e-6)
    brick_is_green = (brick < prev_brick - 1e-6) | ((brick <= 1e-6) & (prev_brick > 1e-6))
    rsl_short = _safe_pct_pos(c - _rolling_ext(l, 3, False), _rolling_ext(c, 3, True) - _rolling_ext(l, 3, False))
    rsl_long = _safe_pct_pos(c - _rolling_ext(l, 21, False), _rolling_ext(c, 21, True) - _rolling_ext(l, 21, False))
    upper_wick, lower_wick = np.maximum(h - np.maximum(o, c), 0.0), np.maximum(np.minimum(o, c) - l, 0.0)
    bar_range, body_abs, amp_pct = np.maximum(h - l, EPS), np.abs(c - o), (h - l) / prev_c_safe * 100.0
    close_pos = np.where((h - l) <= EPS, np.where(day_ret > 1e-5, 1.0, np.where(day_ret < -1e-5, 0.0, 0.5)), np.clip((c - l) / bar_range, 0.0, 1.0))
    b1_raw_bar = np.isfinite(yellow) & (white >= yellow * 0.985) & (c >= yellow * 0.96) & (kdj_j <= 28.0) & (np.abs(day_ret) <= 0.032) & (amp_pct <= 7.5) & ((r_vol_1d <= 0.95) | (vol_to_peak20 <= 0.45))
    b2_raw_bar = np.isfinite(yellow) & ((white >= yellow * 0.985) | (c >= yellow * 0.99)) & (day_ret >= 0.036) & (c > o) & (r_vol_1d >= 1.22) & (close_pos >= 0.58) & (kdj_j <= 92.0)
    out: Dict[str, np.ndarray] = {
        "o": o, "h": h, "l": l, "c": c, "v": v, "prev_c": prev_c, "day_ret": day_ret, "body_ret": body_ret, "atr14": atr14,
        "white": white, "yellow": yellow, "r_vol_1d": r_vol_1d, "dlog_vol_1d": dlog_vol_1d, "vol_to_peak20": vol_to_peak20,
        "kdj_j": kdj_j, "brick": brick, "prev_brick": prev_brick, "brick_delta": brick_delta, "brick_is_red": brick_is_red,
        "brick_is_green": brick_is_green, "rsl_short": rsl_short, "rsl_long": rsl_long, "upper_wick": upper_wick, "lower_wick": lower_wick,
        "bar_range": bar_range, "body_abs": body_abs, "amp_pct": amp_pct, "close_pos": close_pos, "b1_raw_bar": b1_raw_bar, "b2_raw_bar": b2_raw_bar,
    }
    if dates is not None:
        out["macro_mat"], out["has_macro_mask"] = _compute_causal_macro_weekly_rs(o, h, l, c, v, day_ret, dates, mkt_c=mkt_c)
    return out

def _linreg_20d(close_seg: np.ndarray) -> Tuple[float, float]:
    if len(close_seg) < 10 or close_seg[0] <= EPS:
        return 0.0, 0.0
    y, x = close_seg / float(close_seg[0]) * 100.0, np.arange(len(close_seg), dtype=np.float64)
    dx, dy = x - x.mean(), y - y.mean()
    ss_xx, ss_yy = float(np.dot(dx, dx)), float(np.dot(dy, dy))
    if ss_xx <= EPS or ss_yy <= EPS:
        return 0.0, 0.0
    slope = float(np.dot(dx, dy)) / ss_xx
    return float(math.degrees(math.atan(slope * 0.95))), float(np.clip(1.0 - float(np.sum((y - (y.mean() + slope * dx)) ** 2)) / ss_yy, 0.0, 1.0))

def _rg_ratio(vals: np.ndarray, is_red: np.ndarray, is_grn: np.ndarray) -> float:
    rv = float(np.mean(vals[is_red])) if np.any(is_red) else 0.0
    gv = float(np.mean(vals[is_grn])) if np.any(is_grn) else 0.0
    return _clip_s(rv / max(gv, EPS), 0.2, 5.0) if gv > EPS else 1.5

def extract_window_and_geo(
    ser: Dict[str, np.ndarray], idx: int, seq_len: int = SEQ_LEN,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, object]]:
    """Extract causal (16, seq_len) float32 tensor, (48,) float32 geo vector, and metadata at `idx`."""
    if idx < seq_len - 1:
        raise ValueError(f"idx={idx} < seq_len-1={seq_len - 1}")
    s0, s1 = idx - seq_len + 1, idx + 1
    o, h, l, c, v = ser["o"], ser["h"], ser["l"], ser["c"], ser["v"]
    white, yellow, day_ret, body_ret = ser["white"], ser["yellow"], ser["day_ret"], ser["body_ret"]
    r_vol_1d, dlog_vol_1d, vol_to_peak20 = ser["r_vol_1d"], ser["dlog_vol_1d"], ser["vol_to_peak20"]
    kdj_j, brick, upper_wick, lower_wick, bar_range = ser["kdj_j"], ser["brick"], ser["upper_wick"], ser["lower_wick"], ser["bar_range"]
    c_t, w_t = max(float(c[idx]), EPS), max(float(white[idx]), EPS)
    y_t = float(yellow[idx]) if np.isfinite(yellow[idx]) and yellow[idx] > EPS else w_t
    sl_c, sl_o, sl_atr, sl_w = c[s0:s1], o[s0:s1], ser["atr14"][s0:s1], np.maximum(white[s0:s1], EPS)
    sl_y = np.where(np.isfinite(yellow[s0:s1]) & (yellow[s0:s1] > EPS), yellow[s0:s1], sl_w)
    seq = np.stack([
        np.clip(np.log(np.maximum(sl_c, EPS) / c_t), -0.8, 0.8), np.clip(body_ret[s0:s1], -0.22, 0.22) * 5.0,
        np.clip(day_ret[s0:s1], -0.22, 0.22) * 5.0, np.clip(upper_wick[s0:s1] / sl_atr, 0.0, 4.0),
        np.clip(lower_wick[s0:s1] / sl_atr, 0.0, 4.0), np.clip(bar_range[s0:s1] / sl_atr, 0.0, 5.0),
        dlog_vol_1d[s0:s1], np.where(sl_c >= sl_o, 1.0, -1.0) * dlog_vol_1d[s0:s1], vol_to_peak20[s0:s1],
        np.clip((sl_c - sl_w) / sl_w, -0.35, 0.50) * 5.0, np.clip((sl_c - sl_y) / sl_y, -0.40, 0.70) * 3.0,
        np.clip((sl_w - sl_y) / sl_y, -0.35, 0.50) * 5.0, np.clip(kdj_j[s0:s1] / 100.0, -0.3, 1.3),
        np.clip(brick[s0:s1] / 50.0, 0.0, 3.0), np.clip(ser["brick_delta"][s0:s1] / 25.0, -2.5, 2.5),
        np.clip((ser["rsl_long"][s0:s1] - ser["rsl_short"][s0:s1]) / 100.0, -1.2, 1.2),
    ]).astype(np.float32)

    geo = np.zeros(48, dtype=np.float32)
    # Dim 1: Trend & White/Yellow Dual-Line (0..9)
    y_p10 = float(yellow[max(0, idx - 10)])
    y_p10 = y_p10 if (np.isfinite(y_p10) and y_p10 > EPS) else y_t
    white_slope_5d = _pct(w_t, float(white[max(0, idx - 5)]), -25.0, 25.0)
    w20_s, prev20_s, prev20_e = max(0, idx - 19), max(0, idx - 39), max(1, idx - 19)
    lin20_ang, lin20_r2 = _linreg_20d(c[w20_s:s1])
    y_w20 = yellow[w20_s:s1]
    geo[0:10] = (
        1.0 if w_t > y_t else 0.0, white_slope_5d, _pct(y_t, y_p10, -25.0, 25.0), _pct(w_t, y_t, -30.0, 45.0),
        lin20_ang, lin20_r2, _pct(c_t, float(np.min(l[max(0, idx - 59) : s1])), 0.0, 250.0),
        float(np.mean(c[w20_s:s1] >= np.where(np.isfinite(y_w20), y_w20, 0.0))),
        _pct(float(np.max(h[w20_s:s1])), float(np.max(h[prev20_s:prev20_e])), -30.0, 60.0),
        _pct(float(np.min(l[w20_s:s1])), float(np.min(l[prev20_s:prev20_e])), -30.0, 60.0),
    )
    # Dim 2: N-Structure, Box Consolidation & Key-K (10..21)
    h_sub, l_sub = h[max(0, idx - 45) : s1], l[max(0, idx - 45) : s1]
    wave_a_ret, n_wave_b_retrace, n_low_hold_margin = 0.0, 1.0, 0.0
    if len(h_sub) >= 6:
        pk_rel = int(np.argmax(h_sub[:-1]))
        pk_val, tr_val = float(h_sub[pk_rel]), max(float(np.min(l_sub[: pk_rel + 1])), EPS)
        wave_a_ret = _pct(pk_val, tr_val, 0.0, 150.0)
        if pk_val > tr_val * 1.03:
            pull_low = float(np.min(l_sub[pk_rel:]))
            n_wave_b_retrace = _clip_s((pk_val - pull_low) / max(pk_val - tr_val, EPS), 0.0, 1.5)
            n_low_hold_margin = _pct(pull_low, tr_val, -25.0, 60.0)
    kk_idx = next((j for j in range(idx - 1, max(1, idx - 25) - 1, -1) if day_ret[j] >= 0.05 and c[j] > o[j] and r_vol_1d[j] >= 1.45 and ser["close_pos"][j] >= 0.60), -1)
    days_since_kk, hold_kk_open, hold_kk_low = (
        (float(idx - kk_idx), _pct(c_t, float(o[kk_idx]), -25.0, 40.0), _pct(float(l[idx]), float(l[kk_idx]), -25.0, 40.0))
        if kk_idx >= 0 else (30.0, -10.0, -10.0)
    )
    b_s = max(0, idx - 15)
    box_hi, box_lo = (float(np.max(h[b_s:idx])), max(float(np.min(l[b_s:idx])), EPS)) if idx > b_s + 3 else (0.0, 1.0)
    box15_w, box15_brk = (_pct(box_hi, box_lo, 0.0, 80.0), _clip_s((c_t - box_hi) / max(box_hi - box_lo, EPS), -1.5, 2.0)) if idx > b_s + 3 else (30.0, 0.0)
    b1_cands = [
        (-1.2 * float(dlog_vol_1d[idx - off]) - float(vol_to_peak20[idx - off]) - 0.015 * float(kdj_j[idx - off]) - 50.0 * abs(float(day_ret[idx - off])), off)
        for off in range(1, min(9, s1)) if ser["b1_raw_bar"][idx - off]
    ]
    best_b1_offset = max(b1_cands, key=lambda t: (t[0], -t[1]))[1] if b1_cands else 0
    anchor_b2_offset = next((off for off in range(1, min(4, s1)) if ser["b2_raw_bar"][idx - off]), 0)
    j_b2 = idx - anchor_b2_offset
    b3_hold_mid, b3_vol_to_b2 = (
        (_clip_s((c_t - 0.5 * (float(o[j_b2]) + float(c[j_b2]))) / max(float(c[j_b2]) - float(o[j_b2]), EPS), -2.0, 2.0),
         _clip_s(float(v[idx]) / max(float(v[j_b2]), EPS), 0.05, 3.0))
        if anchor_b2_offset > 0 else (-2.0, 2.0)
    )
    geo[10:22] = (
        wave_a_ret, n_wave_b_retrace, n_low_hold_margin, days_since_kk, hold_kk_open, hold_kk_low,
        box15_w, box15_brk, 1.0 if b1_cands else 0.0, float(best_b1_offset), 1.0 if anchor_b2_offset > 0 else 0.0, b3_hold_mid,
    )
    # Dim 3: Day-over-Day Volume Breath & Red-Fat Green-Thin (22..31)
    rv_t, rv_prev = float(r_vol_1d[idx]), (float(r_vol_1d[idx - 1]) if idx >= 1 else 1.0)
    lim_s = min(8, idx)
    consec_shrink = next((d for d in range(lim_s) if v[idx - d] >= v[idx - d - 1]), lim_s)
    w20_c, w20_o = c[w20_s:s1], o[w20_s:s1]
    is_red20, is_grn20 = w20_c > w20_o, w20_c < w20_o
    rg_vol = _rg_ratio(v[w20_s:s1], is_red20, is_grn20)
    rg_body = _rg_ratio(np.abs(w20_c - w20_o) / np.maximum(ser["prev_c"][w20_s:s1], EPS), is_red20, is_grn20)
    w10_s = max(1, idx - 9)
    dn_m10 = day_ret[w10_s:s1] <= 0.002
    pb_dlog_v = float(np.mean(dlog_vol_1d[w10_s:s1][dn_m10])) if np.any(dn_m10) else 0.0
    geo[22:32] = (
        rv_t, rv_prev, float(consec_shrink), float(vol_to_peak20[idx]), rg_vol, rg_body, pb_dlog_v,
        rv_t if (day_ret[idx] >= 0.03 and c[idx] > o[idx]) else 0.0, rv_t if anchor_b2_offset > 0 else 2.0, b3_vol_to_b2,
    )
    # Dim 4: Candle Cleanness, Brick Momentum & Single-Needle Precision (32..39)
    is_red_t, brick_is_green = bool(ser["brick_is_red"][idx]), ser["brick_is_green"]
    brick_first_red = 1.0 if (is_red_t and ((bool(brick_is_green[idx - 1]) if idx >= 1 else False) or brick[idx - 1] <= 1e-6)) else 0.0
    prev_grn_run, prev_grn_max_drop, k = 0, 0.0, idx - 1
    while k >= 1 and (brick_is_green[k] or brick[k] <= 1e-6) and prev_grn_run < 15:
        prev_grn_run, prev_grn_max_drop, k = prev_grn_run + 1, max(prev_grn_max_drop, float(max(brick[k - 1] - brick[k], 0.0))), k - 1
    brick_r2g = (
        _clip_s(float(ser["brick_delta"][idx]) / prev_grn_max_drop, 0.0, 4.0) if (is_red_t and prev_grn_max_drop > 1e-3)
        else (_clip_s(float(brick[idx]) / 12.0, 0.0, 4.0) if (is_red_t and brick_first_red > 0.5) else 0.0)
    )
    geo[32:40] = (
        _clip_s(float(ser["body_abs"][idx] / bar_range[idx]), 0.0, 1.0), float(ser["close_pos"][idx]),
        brick_first_red, brick_r2g, float(prev_grn_run), float(ser["rsl_short"][idx]), float(ser["rsl_long"][idx]),
        _clip_s(float(lower_wick[idx] / bar_range[idx]), 0.0, 1.0) if float(l[idx]) <= w_t * 1.03 else 0.0,
    )
    # Dim 5: Dirty Structure & Distribution Traps (40..47)
    w15_s, w5_s = max(0, idx - 14), max(0, idx - 4)
    w15_rng = bar_range[w15_s:s1]
    centipede = float(np.mean((((upper_wick[w15_s:s1] + lower_wick[w15_s:s1]) / w15_rng) >= 0.65) | ((upper_wick[w15_s:s1] / w15_rng) >= 0.48)))
    w20_amp = (float(np.max(h[w20_s:s1])) / max(float(np.min(l[w20_s:s1])), EPS) - 1.0) * 100.0
    dead_fish = 1.0 if (w20_amp < 7.0 and float(np.mean(np.abs(day_ret[w20_s:s1]))) < 0.008) else 0.0
    yin_34_5d = float(np.any((c[w5_s:s1] < o[w5_s:s1]) & (day_ret[w5_s:s1] <= -0.015) & (vol_to_peak20[w5_s:s1] >= 0.75)))
    l_min40 = np.fromiter((float(np.min(l[max(0, k - 40) : k + 1])) for k in range(w20_s, s1)), dtype=np.float64, count=s1 - w20_s)
    high_pos = (h[w20_s:s1] / np.maximum(l_min40, EPS) - 1.0) >= 0.25
    heavy_yin = (w20_c < w20_o) & ((day_ret[w20_s:s1] <= -0.04) | (body_ret[w20_s:s1] <= -0.045)) & ((r_vol_1d[w20_s:s1] >= 1.35) | (vol_to_peak20[w20_s:s1] >= 0.90))
    tall_hat = (upper_wick[w20_s:s1] / bar_range[w20_s:s1] >= 0.52) & (bar_range[w20_s:s1] / np.maximum(ser["prev_c"][w20_s:s1], EPS) >= 0.065) & (r_vol_1d[w20_s:s1] >= 1.45) & (w20_c <= w20_o * 1.01)
    sym_knife = 1.0 if (int(np.sum(day_ret[w5_s:s1] < -0.01)) >= 3 and c_t < w_t * 0.97 and c_t < y_t * 0.97 and white_slope_5d < -1.0) else 0.0
    pit_kill = 1.0 if ((kk_idx >= 0 and any(c[k] < l[kk_idx] * 0.99 and r_vol_1d[k] >= 1.25 and c[k] < o[k] for k in range(max(kk_idx + 1, idx - 9), s1))) or (n_low_hold_margin < -2.0 and day_ret[idx] < -0.02 and rv_t >= 1.2)) else 0.0
    geo[40:48] = (centipede, dead_fish, yin_34_5d, float(np.any(high_pos & (heavy_yin | tall_hat))), 1.0 if int(np.sum(heavy_yin)) >= 2 else 0.0, 1.0 if (rg_vol < 0.85 and rg_body < 0.90) else 0.0, sym_knife, pit_kill)
    has_macro = "macro_mat" in ser and "has_macro_mask" in ser and idx < len(ser["has_macro_mask"]) and bool(ser["has_macro_mask"][idx])
    macro_vec = ser["macro_mat"][idx].astype(np.float32, copy=True) if has_macro else None
    gates, brick_sub_style, resonance_tags, dirty_flags = evaluate_strategy_gates(ser, geo, idx, macro=macro_vec)
    meta = {
        "gates": gates, "brick_sub_style": brick_sub_style, "resonance_tags": resonance_tags, "dirty_flags": dirty_flags,
        "dims_5d": compute_5d_aesthetics(geo), "confirmed_b1_offset": best_b1_offset if gates["B2"] else 0,
        "anchor_b2_offset": anchor_b2_offset if gates["B3"] else 0, "r_vol_1d": rv_t, "macro": macro_vec, "has_macro": has_macro,
    }
    return seq, geo, meta

def extract_window_geo_macro(ser: Dict[str, np.ndarray], idx: int, seq_len: int = SEQ_LEN) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, object]]:
    """V2 explicit extractor returning (seq(16,60), geo(48,), macro(22,), meta)."""
    seq, geo, meta = extract_window_and_geo(ser, idx, seq_len=seq_len)
    m = meta.get("macro")
    if isinstance(m, np.ndarray) and m.shape == (22,):
        return seq, geo, m, meta
    if "macro_mat" in ser and idx < len(ser["macro_mat"]):
        return seq, geo, ser["macro_mat"][idx].astype(np.float32, copy=True), meta
    macro = np.zeros(22, dtype=np.float32)
    macro[13], macro[15], macro[20] = 1.0, 1.0, 0.5
    return seq, geo, macro, meta

_DIRTY_FLAG_RULES: Tuple[Tuple[int, float, str], ...] = (
    (40, 0.45, "蜈蚣毛刺"), (41, 0.5, "死鱼盘"), (42, 0.5, "3/4阴量"), (43, 0.5, "S1大绿帽冷却"),
    (44, 0.5, "双头巨阴"), (45, 0.5, "绿肥红瘦"), (46, 0.5, "对称下跌飞刀"), (47, 0.5, "放量破坑沿"),
)

def evaluate_strategy_gates(
    ser: Dict[str, np.ndarray], geo: np.ndarray, idx: int, macro: Optional[np.ndarray] = None,
) -> Tuple[Dict[str, bool], str, List[str], List[str]]:
    """Independent structural gates for the 5 strategy rulers + resonance/dirty tags."""
    c_t, o_t, day_r, amp = float(ser["c"][idx]), float(ser["o"][idx]), float(ser["day_ret"][idx]), float(ser["amp_pct"][idx])
    rv, v2p, j_t, w_t = float(ser["r_vol_1d"][idx]), float(ser["vol_to_peak20"][idx]), float(ser["kdj_j"][idx]), float(ser["white"][idx])
    y_t = float(ser["yellow"][idx]) if np.isfinite(ser["yellow"][idx]) else w_t
    close_pos, brick_red = float(ser["close_pos"][idx]), bool(ser["brick_is_red"][idx])
    w_gt_y, b1_prev8, b2_prev3 = geo[0] > 0.5, geo[18] > 0.5, geo[20] > 0.5
    gate_b1 = (w_gt_y or c_t >= y_t * 0.98) and c_t >= y_t * 0.96 and j_t <= 32.0 and -0.038 <= day_r <= 0.032 and amp <= 7.8 and (rv <= 0.95 or (rv <= 1.02 and v2p <= 0.35)) and geo[43] < 0.5 and geo[46] < 0.5
    gate_b2 = (day_r >= 0.036 or (b1_prev8 and day_r >= 0.032)) and c_t > o_t and rv >= 1.22 and close_pos >= 0.58 and j_t <= 85.0 and (w_gt_y or (c_t >= y_t * 0.99 and geo[1] >= -0.5)) and c_t >= w_t * 0.99 and (b1_prev8 or geo[13] <= 20.0 or float(geo[16]) <= 18.0)
    gate_b3 = b2_prev3 and w_gt_y and rv <= 0.92 and float(geo[31]) <= 0.85 and amp <= 5.5 and abs(day_r) <= 0.030 and abs(float(ser["body_ret"][idx])) <= 0.030 and float(geo[21]) >= -0.35
    brick_s2b = (float(ser["brick"][idx - 1]) if idx >= 1 else 0.0) <= 15.0 and float(ser["brick_delta"][idx]) >= 8.0
    gate_brick = brick_red and (geo[34] > 0.5 or (geo[36] >= 1.0 and float(geo[35]) >= 0.60) or brick_s2b) and (w_gt_y or (c_t >= y_t * 0.99 and geo[1] > -0.5)) and j_t <= 88.0 and c_t >= y_t * 0.98 and day_r >= -0.005
    brick_sub_style = next(
        (lbl for cond, lbl in (
            (float(geo[16]) <= 15.0 and geo[17] >= -0.15, "横盘起跳砖"),
            (float(geo[10]) >= 12.0 and 0.20 <= float(geo[11]) <= 0.85, "N型起跳砖"),
            (w_gt_y and geo[7] >= 0.70, "波段延续反包砖"),
        ) if cond), "绿转红起跳砖",
    ) if gate_brick else ""
    lw_ratio = _clip_s(float(ser["lower_wick"][idx] / ser["bar_range"][idx]), 0.0, 1.0)
    rsl_s, rsl_l = float(geo[37]), float(geo[38])
    gate_needle = w_gt_y and rsl_l >= 72.0 and (rsl_s <= 40.0 or (rsl_s <= 68.0 and lw_ratio >= 0.35 and float(ser["l"][idx]) <= w_t * 1.06)) and rv <= 1.35 and day_r >= -0.055 and float(geo[4]) >= 10.0 and float(geo[5]) >= 0.35 and float(geo[6]) <= 115.0 and c_t >= y_t * 0.99 and geo[43] < 0.5 and geo[44] < 0.5
    has_m = macro is not None and len(macro) >= 22
    m = [float(x) for x in macro[:22]] if has_m else []
    if has_m:
        m_wk_bull = m[7] > 0.5
        if m[1] > 1.10 and m[12] > 0.95 and m[8] > 35.0:
            gate_b1 = gate_brick = False
        if gate_b3 and not ((m[16] >= -3.0 or m_wk_bull) and m[15] >= 0.75):
            gate_b3 = False
        if gate_needle and not ((m[16] > 0.0 or (m[17] >= 5.0 and m[20] >= 0.55)) and ((geo[13] <= 25.0 and geo[14] >= -1.0) or (m_wk_bull and m[11] >= -3.0)) and m[1] <= 1.25 and m[8] <= 40.0):
            gate_needle = False
    gates = {"B1": bool(gate_b1), "B2": bool(gate_b2), "B3": bool(gate_b3), "BRICK": bool(gate_brick), "NEEDLE": bool(gate_needle)}
    res_rules = [
        (gate_b1 and (gate_brick or (geo[36] >= 2 and float(ser["brick"][idx]) <= 5.0)), "B1×砖型图共振"),
        (gate_b2 and gate_brick, "B2×砖型图共振"), (gate_b3 and brick_red and j_t <= 88.0, "B3×红砖延续"),
        (gate_b2 and b1_prev8, "B1→B2确认链"), (gate_b3 and b2_prev3, "B2→B3中继链"),
    ] + ([
        (m[3] <= 35.0 and m[4] >= -0.05 and m[1] <= 0.55, "低位120日箱体突破"),
        (m[7] > 0.5 and m[9] > 0.0 and m[15] >= 1.05, "周线双线共振"),
        (m[7] > 0.5 and m[12] <= 0.35 and m[14] <= 0.0, "周线B1底共振"),
        (m[17] >= 8.0 and m[20] >= 0.70, "强RS领涨共振"),
    ] if has_m else [])
    dirty_flags = [lbl for gi, thr, lbl in _DIRTY_FLAG_RULES if geo[gi] >= thr] + (["高位周线钝化"] if (has_m and m[1] > 0.95 and m[15] < 0.85) else [])
    return gates, brick_sub_style, [lbl for cond, lbl in res_rules if cond], dirty_flags

def _dirty_pen(geo: np.ndarray, weights: Tuple[Tuple[int, float], ...]) -> float:
    return sum(w * float(geo[i]) for i, w in weights) + _clip_s(float(geo[40]) * 30.0, 0.0, 20.0)

def compute_5d_aesthetics(geo: np.ndarray) -> Dict[str, float]:
    """Compute interpretable 0..100 5-dimension pure price-volume aesthetic breakdown."""
    d1 = 45.0 + (20.0 if geo[0] > 0.5 else -15.0) + _clip_s(float(geo[1]) * 2.5, -15.0, 15.0) + _clip_s(float(geo[5]) * 20.0, 0.0, 20.0) - (15.0 if geo[6] > 95.0 else 0.0)
    d2 = 40.0 + (25.0 if (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72) else 0.0) + (_clip_s(float(geo[12]) * 1.2, 0.0, 15.0) if geo[12] >= 0.0 else -20.0) + (15.0 if (geo[13] <= 20.0 and geo[15] >= -1.0) else 0.0) + (10.0 if geo[16] <= 14.0 else 0.0)
    d3 = 45.0 + _clip_s((float(geo[26]) - 1.0) * 28.0, -25.0, 30.0) + _clip_s((float(geo[27]) - 1.0) * 18.0, -15.0, 20.0) + _clip_s(-float(geo[28]) * 18.0, -15.0, 15.0)
    d4 = 50.0 + _clip_s(float(geo[33]) * 20.0, 0.0, 20.0) + (15.0 if geo[34] > 0.5 else 0.0) - _clip_s(float(geo[40]) * 60.0, 0.0, 40.0)
    d5 = 100.0 - _dirty_pen(geo, ((43, 30.0), (42, 20.0), (44, 20.0), (45, 18.0), (46, 25.0), (47, 25.0), (41, 15.0)))
    return {k: round(_clip_s(v, 0.0, 100.0), 1) for k, v in (("趋势双线", d1), ("N型关键位", d2), ("逐日量能呼吸", d3), ("K线干净度", d4), ("无出货瑕疵", d5))}

def strategy_rule_prior_score(
    ser: Dict[str, np.ndarray], geo: np.ndarray, idx: int, strategy: str, macro: Optional[np.ndarray] = None,
) -> float:
    """Pure price-volume strategy-specific structural prior score in [0, 100]."""
    rv, v2p, day_r, amp = float(ser["r_vol_1d"][idx]), float(ser["vol_to_peak20"][idx]), float(ser["day_ret"][idx]), float(ser["amp_pct"][idx])
    j_t, close_pos = float(ser["kdj_j"][idx]), float(ser["close_pos"][idx])
    pen = _dirty_pen(geo, ((43, 28.0), (47, 22.0), (46, 20.0), (44, 16.0), (42, 14.0), (45, 12.0), (41, 15.0)))
    if strategy == "B1":
        sc = (
            25.0 + (18.0 if geo[0] > 0.5 else 0.0) + _clip_s((1.0 - rv) * 35.0, -15.0, 20.0) + _clip_s((0.55 - v2p) * 35.0, -10.0, 18.0)
            + _clip_s((25.0 - j_t) * 0.7, -15.0, 18.0) + (10.0 if (-0.022 <= day_r <= 0.020 and amp <= 5.5) else 0.0)
            + (10.0 if (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72 and geo[12] >= 0.0) else 0.0)
            + (8.0 if (geo[13] <= 20.0 and geo[15] >= -1.0) else 0.0) + _clip_s((float(geo[26]) - 1.0) * 12.0, -10.0, 10.0)
        )
    elif strategy == "B2":
        sc = 20.0 + (15.0 if geo[18] > 0.5 else 0.0) + _clip_s((rv - 1.0) * 24.0, -20.0, 26.0) + _clip_s(day_r * 350.0, -20.0, 24.0) + _clip_s((close_pos - 0.5) * 32.0, -15.0, 16.0) + (10.0 if j_t <= 65.0 else -10.0) + (8.0 if geo[0] > 0.5 else 0.0) + (8.0 if geo[34] > 0.5 else 0.0)
    elif strategy == "B3":
        if geo[20] < 0.5:
            return 0.0
        sc = 30.0 + _clip_s((1.0 - rv) * 45.0, -20.0, 22.0) + _clip_s((0.85 - float(geo[31])) * 40.0, -15.0, 20.0) + (15.0 if (amp <= 4.5 and abs(float(ser["body_ret"][idx])) <= 0.025) else -10.0) + _clip_s((float(geo[21]) + 0.2) * 22.0, -18.0, 18.0) + (8.0 if geo[0] > 0.5 else 0.0)
    elif strategy == "BRICK":
        if not bool(ser["brick_is_red"][idx]):
            return 0.0
        sc = 25.0 + (22.0 if geo[34] > 0.5 else 8.0) + _clip_s(float(geo[35]) * 22.0, 0.0, 22.0) + (12.0 if geo[0] > 0.5 else 0.0) + (14.0 if (geo[16] <= 14.0 or (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.78)) else 0.0) + _clip_s((float(geo[26]) - 1.0) * 14.0, -10.0, 12.0)
    elif strategy == "NEEDLE":
        sc = 15.0 + (18.0 if geo[0] > 0.5 else -15.0) + (18.0 if geo[38] >= 80.0 else 0.0) + (22.0 if (15.0 <= geo[4] <= 55.0 and geo[5] >= 0.50) else (10.0 if (geo[4] >= 10.0 and geo[5] >= 0.35) else -10.0)) + (18.0 if geo[37] <= 30.0 else (8.0 if geo[37] <= 40.0 else -10.0)) + _clip_s((1.15 - rv) * 22.0, -12.0, 14.0) + (10.0 if geo[39] >= 0.30 else 0.0) - (25.0 if geo[6] > 100.0 else 0.0)
        if macro is not None and len(macro) >= 22:
            sc += (8.0 if (geo[14] >= 2.0 and geo[13] <= 25.0) else 0.0) - (18.0 if (float(macro[1]) > 1.0 and float(macro[12]) > 0.95) else 0.0)
            sc += (_clip_s(float(macro[17]) * 0.25, 0.0, 8.0) if float(macro[17]) > 0.0 else 0.0) + (_clip_s(float(macro[21]) * 1.2, 0.0, 5.0) if float(macro[21]) > 0.0 else 0.0)
    else:
        raise ValueError(f"Unknown strategy: {strategy}")
    return _clip_s(sc - pen, 0.0, 100.0)
