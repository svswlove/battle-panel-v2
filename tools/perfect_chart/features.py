# -*- coding: utf-8 -*-
"""纯量价「完美图」多策略因果特征与 Zg 指标算子库（零未来函数、分策略解耦、V[t]/V[t-1] 锚定）。"""
from __future__ import annotations

import json
import math
import os
from datetime import date as _date
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

SEQ_LEN = 60
MIN_WARMUP = 120
MACRO_WARMUP_DAYS = 260
EPS = 1e-8

def _default_index_880008_path() -> Path:
    if os.environ.get("PANEL_V2_OUT_DIR"):
        return Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() / "thermometer" / "index_880008_series.json"
    if os.environ.get("PANEL_V2_DATA_DIR"):
        return Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() / "panel_v2" / "thermometer" / "index_880008_series.json"
    ws = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else Path(__file__).resolve().parents[2]
    return ws / "data" / "panel_v2" / "thermometer" / "index_880008_series.json"

DEFAULT_INDEX_880008_PATH = _default_index_880008_path()
_ALL_A_CLOSE_CACHE: Dict[str, Tuple[Tuple[int, int], Dict[str, float]]] = {}
_ISO_WEEK_CACHE: Dict[str, Tuple[int, int]] = {}

STRATEGIES = ("B1", "B2", "B3", "BRICK", "NEEDLE")

SEQ_CHANNEL_NAMES: Tuple[str, ...] = (
    "rel_log_c", "body_ret", "day_ret", "upper_wick_atr", "lower_wick_atr", "range_atr",
    "dlog_vol_1d", "signed_dlog_vol_1d", "vol_to_peak20", "dist_white", "dist_yellow",
    "wy_spread", "kdj_j_norm", "brick_norm", "brick_delta", "rsl_gap",
)

GEO_FEATURE_NAMES: Tuple[str, ...] = (
    # Dim 1: Trend & White/Yellow Dual-Line (0..9)
    "white_gt_yellow", "white_slope_5d", "yellow_slope_10d", "wy_pinch_pct", "lin20_angle_deg",
    "lin20_r2", "dist_60d_low_pct", "above_yellow_days_20d", "higher_high_20d", "higher_low_20d",
    # Dim 2: N-Structure, Box Consolidation & Key-K (10..21)
    "n_wave_a_ret", "n_wave_b_retrace_ratio", "n_low_hold_margin", "days_since_key_k",
    "hold_above_key_k_open", "hold_above_key_k_low", "box15_width_pct", "box15_breakout_ratio",
    "b1_zone_exists_prev8d", "b1_retro_best_offset", "b2_exists_prev3d", "b3_hold_b2_mid_ratio",
    # Dim 3: Day-over-Day Volume Breath & Red-Fat Green-Thin (22..31, strictly V[t]/V[t-1])
    "r_vol_1d", "r_vol_prev1d", "consec_vol_shrink_days", "vol_ratio_to_up_peak20",
    "red_green_vol_ratio_20d", "red_green_body_ratio_20d", "pullback_avg_dlog_vol",
    "b2_vol_jump_vs_prev", "b3_vol_shrink_vs_prev", "b3_vol_to_b2_vol",
    # Dim 4: Candle Cleanness, Brick Momentum & Single-Needle Precision (32..39)
    "body_to_range_t", "close_pos_in_bar_t", "brick_is_first_red", "brick_red_to_prev_green_ratio",
    "brick_prev_green_run_days", "rsl_short_3", "rsl_long_21", "needle_lower_wick_recover",
    # Dim 5: Dirty Structure & Distribution Traps (40..47)
    "centipede_wick_density_15d", "dead_fish_flag_20d", "yin_34_peak_vol_5d", "s1_big_green_hat_20d",
    "double_top_heavy_yin_20d", "green_fat_red_thin_20d", "sym_falling_knife_flag", "pit_rim_volume_kill_10d",
)

DIRTY_FEATURE_INDICES: Tuple[int, ...] = tuple(range(40, 48))

MACRO_FEATURE_NAMES: Tuple[str, ...] = (
    # Block A: Macro Position & 120-250d Box / Altitude (0..6)
    "pos_in_250d_range", "dist_250d_low_log", "dist_250d_high_pct", "box120_width_pct",
    "box120_breakout_ratio", "ma250_dist_pct", "ma250_slope_10d",
    # Block B: Causal Weekly Zg Dual-Line, N-Wave & Active-Day Pace Volume (7..15)
    "wk_white_gt_yellow", "wk_wy_spread_pct", "wk_white_slope_3w", "wk_yellow_slope_4w",
    "wk_close_to_white_pct", "wk_kdj_j_norm", "wk_n_retrace_16w", "wk_dlog_vol_norm", "wk_red_green_vol_12w",
    # Block C: Relative Strength vs 880008 All-A Index (16..21)
    "rs_ret_20d", "rs_ret_60d", "rs_ret_120d", "rs_above_ema20_pct", "rs_pos_60d", "rs_down_mkt_resil_10d",
)

def _norm_ymd8(d: object) -> str:
    return str(d).strip().replace("-", "").replace("/", "")[:8]

def _clip_s(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)

def _shift1(arr: np.ndarray, default: float = 0.0) -> np.ndarray:
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n > 0:
        out[0] = arr[0]
        if n > 1:
            out[1:] = arr[:-1]
    elif default:
        pass
    return out

def load_all_a_close_map(json_path: Optional[Path] = None) -> Dict[str, float]:
    """Read-only cached loader for 880008 All-A index daily close map {YYYYMMDD: close}."""
    p = Path(json_path) if json_path is not None else DEFAULT_INDEX_880008_PATH
    if not p.is_file():
        return {}
    st, key = p.stat(), str(p.resolve())
    sig = (st.st_mtime_ns, st.st_size)
    cached = _ALL_A_CLOSE_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        return cached[1]
    raw = json.loads(p.read_text(encoding="utf-8"))
    rows = raw.get("series") if isinstance(raw, dict) else raw
    out: Dict[str, float] = {}
    if isinstance(rows, list):
        for r in rows:
            if isinstance(r, dict):
                dt, cl = _norm_ymd8(r.get("date", "")), r.get("close")
                if len(dt) == 8 and cl is not None:
                    val = float(cl)
                    if math.isfinite(val) and val > EPS:
                        out[dt] = val
    _ALL_A_CLOSE_CACHE[key] = (sig, out)
    return out

def align_market_close_causal(dates: Sequence[object], mkt_map: Dict[str, float]) -> np.ndarray:
    """Align 880008 close to stock trading dates causally (<= date_i forward-fill, zero lookahead)."""
    n = len(dates)
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0 or not mkt_map:
        return out
    sorted_keys, ptr, last_val = sorted(mkt_map.keys()), 0, math.nan
    k_len = len(sorted_keys)
    for i, raw_d in enumerate(dates):
        ymd = _norm_ymd8(raw_d)
        v = mkt_map.get(ymd)
        if v is not None:
            last_val = out[i] = v
            continue
        while ptr < k_len and sorted_keys[ptr] <= ymd:
            last_val = mkt_map[sorted_keys[ptr]]
            ptr += 1
        if math.isfinite(last_val):
            out[i] = last_val
    return out

def _iso_week_key(raw_d: object) -> Tuple[int, int]:
    ymd = _norm_ymd8(raw_d)
    hit = _ISO_WEEK_CACHE.get(ymd)
    if hit is not None:
        return hit
    iso = _date(int(ymd[0:4]), int(ymd[4:6]), int(ymd[6:8])).isocalendar()
    val = (int(iso[0]), int(iso[1]))
    _ISO_WEEK_CACHE[ymd] = val
    return val

def _rolling_mean(arr: np.ndarray, window: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < window or window <= 0:
        return out
    csum = np.cumsum(np.insert(arr.astype(np.float64), 0, 0.0))
    out[window - 1 :] = (csum[window:] - csum[:-window]) / float(window)
    return out

def _rolling_ext(arr: np.ndarray, window: int, is_max: bool) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    n = len(a)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    out = np.empty(n, dtype=np.float64)
    pre = min(n, window - 1)
    if pre > 0:
        out[:pre] = (np.maximum if is_max else np.minimum).accumulate(a[:pre])
    if n >= window:
        wv = sliding_window_view(a, window)
        out[window - 1 :] = wv.max(axis=-1) if is_max else wv.min(axis=-1)
    return out

def _rolling_max(arr: np.ndarray, window: int) -> np.ndarray:
    return _rolling_ext(arr, window, True)

def _rolling_min(arr: np.ndarray, window: int) -> np.ndarray:
    return _rolling_ext(arr, window, False)

def _ema_tdx(arr: np.ndarray, span: int) -> np.ndarray:
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    one_m = 1.0 - alpha
    v = out[0] = float(arr[0])
    for i in range(1, n):
        v = alpha * float(arr[i]) + one_m * v
        out[i] = v
    return out

def _sma_tdx(arr: np.ndarray, n_period: int, m_weight: int = 1) -> np.ndarray:
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    a = float(m_weight) / float(n_period)
    b = 1.0 - a
    v = out[0] = float(arr[0])
    for i in range(1, n):
        x = float(arr[i])
        if not np.isnan(x):
            v = a * x + b * v
        out[i] = v
    return out

def _causal_ffill_positive(arr: np.ndarray, fallback: float = 1.0) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64).copy()
    last = fallback
    for i in range(len(a)):
        val = a[i]
        if np.isfinite(val) and val > EPS:
            last = float(val)
        else:
            a[i] = last
    return a

def _compute_causal_macro_weekly_rs(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray,
    day_ret: np.ndarray, dates: Sequence[object], mkt_c: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute zero-lookahead 22-dim macro + weekly Zg + RS matrix (N, 22) in O(N)."""
    n = len(c)
    mat = np.zeros((n, 22), dtype=np.float32)
    valid_mask = np.zeros(n, dtype=bool)
    if n == 0:
        return mat, valid_mask
    # Block A: Daily 120-250d Macro Position & Box (m0..m6)
    ma250 = _rolling_mean(c, 250)
    hhv250, llv250 = _rolling_max(h, 250), _rolling_min(l, 250)
    hhv120, llv120 = _rolling_max(h, 120), _rolling_min(l, 120)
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
    if n > 10:
        slp_ok = ma_ok[10:] & ma_ok[:-10]
        if np.any(slp_ok):
            idx_slp = np.where(slp_ok)[0] + 10
            mat[idx_slp, 6] = np.clip((ma250[idx_slp] / ma250[idx_slp - 10] - 1.0) * 100.0, -10.0, 20.0)
    # Block B: O(N) Causal Weekly Zg Dual-Line, N-Wave & Active-Day Pace Volume (m7..m15)
    alpha_w, one_m_w = 2.0 / 11.0, 9.0 / 11.0
    fin_o: List[float] = []
    fin_h: List[float] = []
    fin_l: List[float] = []
    fin_c: List[float] = []
    fin_vrate: List[float] = []
    fin_white: List[float] = []
    fin_yellow: List[float] = []
    fin_c_csum: List[float] = [0.0]
    fin_ema1 = fin_ema2 = 0.0
    fin_k = fin_d = 50.0
    cur_key: Optional[Tuple[int, int]] = None
    rw_o = rw_h = rw_l = rw_c = rw_vsum = 0.0
    rw_nact = 0
    def _tentative_week(w_done: int, ro: float, rh: float, rl: float, rc: float, rvrate: float):
        if w_done == 0:
            e1 = e2 = rc
        else:
            e1 = alpha_w * rc + one_m_w * fin_ema1
            e2 = alpha_w * e1 + one_m_w * fin_ema2
        ww = e2
        has_wy = w_done >= 47
        wy = (fin_c_csum[w_done] - fin_c_csum[w_done - 47] + rc) / 48.0 if has_wy else ww
        ks = max(0, w_done - 8)
        lo9 = min(rl, min(fin_l[ks:w_done])) if w_done > ks else rl
        hi9 = max(rh, max(fin_h[ks:w_done])) if w_done > ks else rh
        sp9 = hi9 - lo9
        rsv_w = (rc - lo9) / sp9 * 100.0 if sp9 > EPS else 50.0
        kk = (2.0 * fin_k + rsv_w) / 3.0
        dd = (2.0 * fin_d + kk) / 3.0
        jj = 3.0 * kk - 2.0 * dd
        m7 = 1.0 if ww > wy else 0.0
        m8 = _clip_s((ww - wy) / max(wy, EPS) * 100.0, -35.0, 50.0)
        m9 = _clip_s((ww / max(fin_white[w_done - 3], EPS) - 1.0) * 100.0, -25.0, 30.0) if w_done >= 3 else 0.0
        if has_wy and w_done >= 51:
            y_p4 = fin_yellow[w_done - 4]
            m10 = _clip_s((wy / y_p4 - 1.0) * 100.0, -15.0, 25.0) if (math.isfinite(y_p4) and y_p4 > EPS) else 0.0
        else:
            m10 = 0.0
        m11 = _clip_s((rc / max(ww, EPS) - 1.0) * 100.0, -30.0, 45.0)
        m12 = _clip_s(jj / 100.0, -0.3, 1.3)
        m13 = 1.0
        if w_done >= 2:
            ns = max(0, w_done - 16)
            pk_idx, pk_val = ns, fin_h[ns]
            for j in range(ns + 1, w_done):
                if fin_h[j] > pk_val:
                    pk_val, pk_idx = fin_h[j], j
            tr_val = max(min(fin_l[ns : pk_idx + 1]), EPS)
            if pk_val > tr_val * 1.08:
                pull_val = min(rl, min(fin_l[pk_idx:w_done]))
                m13 = _clip_s((pk_val - pull_val) / max(pk_val - tr_val, EPS), 0.0, 1.5)
        m14 = _clip_s(math.log(rvrate / fin_vrate[w_done - 1]), -2.5, 2.5) if (w_done >= 1 and rvrate > EPS and fin_vrate[w_done - 1] > EPS) else 0.0
        red_sum = grn_sum = 0.0
        red_cnt = grn_cnt = 0
        for j in range(max(0, w_done - 11), w_done):
            if fin_c[j] > fin_o[j]:
                red_sum += fin_vrate[j]; red_cnt += 1
            elif fin_c[j] < fin_o[j]:
                grn_sum += fin_vrate[j]; grn_cnt += 1
        if rc > ro:
            red_sum += rvrate; red_cnt += 1
        elif rc < ro:
            grn_sum += rvrate; grn_cnt += 1
        if red_cnt > 0 and grn_cnt > 0:
            g_avg = grn_sum / grn_cnt
            m15 = _clip_s((red_sum / red_cnt) / g_avg, 0.2, 5.0) if g_avg > EPS else 1.5
        else:
            m15 = 1.5 if red_cnt > 0 else (0.5 if grn_cnt > 0 else 1.0)
        return e1, e2, wy, kk, dd, (m7, m8, m9, m10, m11, m12, m13, m14, m15), has_wy
    o_l, h_l, l_l, c_l, v_l, ma_ok_l = o.tolist(), h.tolist(), l.tolist(), c.tolist(), v.tolist(), ma_ok.tolist()
    for i in range(n):
        wk, oi, hi, li, ci, vi = _iso_week_key(dates[i]), o_l[i], h_l[i], l_l[i], c_l[i], v_l[i]
        if cur_key is None or wk != cur_key:
            if cur_key is not None:
                prev_vrate = rw_vsum / rw_nact if rw_nact > 0 else 0.0
                e1_f, e2_f, wy_f, k_f, d_f, _, has_wy_f = _tentative_week(len(fin_c), rw_o, rw_h, rw_l, rw_c, prev_vrate)
                fin_o.append(rw_o); fin_h.append(rw_h); fin_l.append(rw_l); fin_c.append(rw_c)
                fin_vrate.append(prev_vrate); fin_white.append(e2_f)
                fin_yellow.append(wy_f if has_wy_f else math.nan)
                fin_c_csum.append(fin_c_csum[-1] + rw_c)
                fin_ema1, fin_ema2, fin_k, fin_d = e1_f, e2_f, k_f, d_f
            cur_key = wk
            rw_o, rw_h, rw_l, rw_c = oi, hi, li, ci
            rw_vsum, rw_nact = (vi, 1) if vi > EPS else (0.0, 0)
        else:
            if hi > rw_h:
                rw_h = hi
            if li < rw_l:
                rw_l = li
            rw_c = ci
            if vi > EPS:
                rw_vsum += vi; rw_nact += 1
        cur_vrate = rw_vsum / rw_nact if rw_nact > 0 else 0.0
        _, _, _, _, _, m_wk, has_wy = _tentative_week(len(fin_c), rw_o, rw_h, rw_l, rw_c, cur_vrate)
        mat[i, 7:16] = m_wk
        if i >= MACRO_WARMUP_DAYS - 1 and ma_ok_l[i] and has_wy:
            valid_mask[i] = True
    # Block C: Relative Strength vs 880008 All-A Index (m16..m21)
    if mkt_c is not None and len(mkt_c) == n and np.any(np.isfinite(mkt_c) & (mkt_c > EPS)):
        m_arr = _causal_ffill_positive(mkt_c, fallback=1.0)
        rs = np.log(c_safe / np.maximum(m_arr, EPS))
        rs_ema20, rs_min60, rs_max60 = _ema_tdx(rs, 20), _rolling_min(rs, 60), _rolling_max(rs, 60)
        prev_m = _shift1(m_arr)
        mkt_ret = (m_arr - prev_m) / np.maximum(prev_m, EPS)
        idx_a = np.arange(n)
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
    h = np.maximum(_causal_ffill_positive(h, c0), np.maximum(o, c))
    l = np.minimum(_causal_ffill_positive(l, c0), np.minimum(o, c))
    v = np.maximum(np.nan_to_num(np.asarray(v, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0), 0.0)
    n = len(c)
    white = _ema_tdx(_ema_tdx(c, 10), 10)
    yellow = 0.25 * (_rolling_mean(c, 14) + _rolling_mean(c, 28) + _rolling_mean(c, 57) + _rolling_mean(c, 114))
    prev_c = _shift1(c)
    prev_c_safe = np.maximum(prev_c, EPS)
    day_ret = (c - prev_c) / prev_c_safe
    body_ret = (c - o) / prev_c_safe
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    atr14_safe = np.maximum(_sma_tdx(tr, 14, 1), np.maximum(c * 0.005, EPS))
    # Day-over-day volume ratio V[t] / V[t-1] (strictly zero 5-day avg volume!)
    prev_v = _shift1(v)
    r_vol_1d = np.clip(np.where((v > EPS) & (prev_v > EPS), v / np.maximum(prev_v, EPS), 1.0), 0.05, 20.0)
    dlog_vol_1d = np.clip(np.log(np.maximum(r_vol_1d, EPS)), -2.5, 2.5)
    peak_up_v20 = _rolling_max(np.where((c >= o) | (day_ret > 0.0), v, 0.0), 20)
    denom_peak = np.where(peak_up_v20 > EPS, peak_up_v20, np.maximum(_rolling_max(v, 20), EPS))
    vol_to_peak20 = np.clip(v / denom_peak, 0.0, 3.0)
    # KDJ(9, 3, 3)
    llv9, hhv9 = _rolling_min(l, 9), _rolling_max(h, 9)
    span9 = hhv9 - llv9
    rsv = np.where(span9 > EPS, (c - llv9) / np.maximum(span9, EPS) * 100.0, 50.0)
    kdj_k, kdj_d = np.empty(n, dtype=np.float64), np.empty(n, dtype=np.float64)
    k_val = d_val = 50.0
    for i in range(n):
        k_val = (2.0 * k_val + float(rsv[i])) / 3.0
        d_val = (2.0 * d_val + k_val) / 3.0
        kdj_k[i], kdj_d[i] = k_val, d_val
    kdj_j = 3.0 * kdj_k - 2.0 * kdj_d
    # Brick Chart (v2026)
    hhv4, llv4 = _rolling_max(h, 4), _rolling_min(l, 4)
    span4 = hhv4 - llv4
    var2a = _sma_tdx(np.where(span4 > EPS, (hhv4 - c) / np.maximum(span4, EPS) * 100.0 - 90.0, -40.0), 4, 1) + 100.0
    var5a = _sma_tdx(_sma_tdx(np.where(span4 > EPS, (c - llv4) / np.maximum(span4, EPS) * 100.0, 50.0), 6, 1), 6, 1) + 100.0
    brick = np.where(var5a - var2a > 4.0, var5a - var2a - 4.0, 0.0)
    prev_brick = _shift1(brick)
    brick_delta = brick - prev_brick
    brick_is_red = (brick > prev_brick + 1e-6) & (brick > 1e-6)
    brick_is_green = (brick < prev_brick - 1e-6) | ((brick <= 1e-6) & (prev_brick > 1e-6))
    # Single Needle RSL
    llv3_l, hhv3_c = _rolling_min(l, 3), _rolling_max(c, 3)
    rsl_short = np.where(hhv3_c - llv3_l > EPS, (c - llv3_l) / np.maximum(hhv3_c - llv3_l, EPS) * 100.0, 50.0)
    llv21_l, hhv21_c = _rolling_min(l, 21), _rolling_max(c, 21)
    rsl_long = np.where(hhv21_c - llv21_l > EPS, (c - llv21_l) / np.maximum(hhv21_c - llv21_l, EPS) * 100.0, 50.0)
    upper_wick = np.maximum(h - np.maximum(o, c), 0.0)
    lower_wick = np.maximum(np.minimum(o, c) - l, 0.0)
    bar_range = np.maximum(h - l, EPS)
    body_abs = np.abs(c - o)
    amp_pct = (h - l) / prev_c_safe * 100.0
    close_pos = np.where(
        (h - l) <= EPS,
        np.where(day_ret > 1e-5, 1.0, np.where(day_ret < -1e-5, 0.0, 0.5)),
        np.clip((c - l) / bar_range, 0.0, 1.0),
    )
    b1_raw_bar = (
        np.isfinite(yellow) & (white >= yellow * 0.985) & (c >= yellow * 0.96)
        & (kdj_j <= 28.0) & (np.abs(day_ret) <= 0.032) & (amp_pct <= 7.5)
        & ((r_vol_1d <= 0.95) | (vol_to_peak20 <= 0.45))
    )
    b2_raw_bar = (
        np.isfinite(yellow) & ((white >= yellow * 0.985) | (c >= yellow * 0.99))
        & (day_ret >= 0.036) & (c > o) & (r_vol_1d >= 1.22) & (close_pos >= 0.58) & (kdj_j <= 92.0)
    )
    out: Dict[str, np.ndarray] = {
        "o": o, "h": h, "l": l, "c": c, "v": v, "prev_c": prev_c, "day_ret": day_ret, "body_ret": body_ret,
        "atr14": atr14_safe, "white": white, "yellow": yellow, "r_vol_1d": r_vol_1d, "dlog_vol_1d": dlog_vol_1d,
        "vol_to_peak20": vol_to_peak20, "kdj_j": kdj_j, "brick": brick, "prev_brick": prev_brick,
        "brick_delta": brick_delta, "brick_is_red": brick_is_red, "brick_is_green": brick_is_green,
        "rsl_short": rsl_short, "rsl_long": rsl_long, "upper_wick": upper_wick, "lower_wick": lower_wick,
        "bar_range": bar_range, "body_abs": body_abs, "amp_pct": amp_pct, "close_pos": close_pos,
        "b1_raw_bar": b1_raw_bar, "b2_raw_bar": b2_raw_bar,
    }
    if dates is not None:
        out["macro_mat"], out["has_macro_mask"] = _compute_causal_macro_weekly_rs(o, h, l, c, v, day_ret, dates, mkt_c=mkt_c)
    return out

def _linreg_20d(close_seg: np.ndarray) -> Tuple[float, float]:
    m = len(close_seg)
    if m < 10 or close_seg[0] <= EPS:
        return 0.0, 0.0
    y = close_seg / float(close_seg[0]) * 100.0
    x = np.arange(m, dtype=np.float64)
    dx, dy = x - x.mean(), y - y.mean()
    ss_xx, ss_yy = float(np.dot(dx, dx)), float(np.dot(dy, dy))
    if ss_xx <= EPS or ss_yy <= EPS:
        return 0.0, 0.0
    slope = float(np.dot(dx, dy)) / ss_xx
    r2 = float(np.clip(1.0 - float(np.sum((y - (y.mean() + slope * dx)) ** 2)) / ss_yy, 0.0, 1.0))
    return float(math.degrees(math.atan(slope * 0.95))), r2

def extract_window_and_geo(
    ser: Dict[str, np.ndarray], idx: int, seq_len: int = SEQ_LEN,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, object]]:
    """Extract causal (16, seq_len) float32 tensor, (48,) float32 geo vector, and metadata at `idx`."""
    if idx < seq_len - 1:
        raise ValueError(f"idx={idx} < seq_len-1={seq_len - 1}")
    s0, s1 = idx - seq_len + 1, idx + 1
    o, h, l, c, v = ser["o"], ser["h"], ser["l"], ser["c"], ser["v"]
    white, yellow, atr14 = ser["white"], ser["yellow"], ser["atr14"]
    day_ret, body_ret = ser["day_ret"], ser["body_ret"]
    r_vol_1d, dlog_vol_1d, vol_to_peak20 = ser["r_vol_1d"], ser["dlog_vol_1d"], ser["vol_to_peak20"]
    kdj_j, brick, brick_delta = ser["kdj_j"], ser["brick"], ser["brick_delta"]
    brick_is_red, brick_is_green = ser["brick_is_red"], ser["brick_is_green"]
    rsl_short, rsl_long = ser["rsl_short"], ser["rsl_long"]
    upper_wick, lower_wick, bar_range = ser["upper_wick"], ser["lower_wick"], ser["bar_range"]
    body_abs, close_pos = ser["body_abs"], ser["close_pos"]
    b1_raw_bar, b2_raw_bar = ser["b1_raw_bar"], ser["b2_raw_bar"]
    c_t, w_t = max(float(c[idx]), EPS), max(float(white[idx]), EPS)
    y_t = float(yellow[idx]) if np.isfinite(yellow[idx]) and yellow[idx] > EPS else w_t
    # 16-channel causal sequence tensor
    sl_c, sl_o, sl_atr = c[s0:s1], o[s0:s1], atr14[s0:s1]
    sl_w = np.maximum(white[s0:s1], EPS)
    sl_y = np.where(np.isfinite(yellow[s0:s1]) & (yellow[s0:s1] > EPS), yellow[s0:s1], sl_w)
    seq = np.empty((16, seq_len), dtype=np.float32)
    seq[0] = np.clip(np.log(np.maximum(sl_c, EPS) / c_t), -0.8, 0.8)
    seq[1] = np.clip(body_ret[s0:s1], -0.22, 0.22) * 5.0
    seq[2] = np.clip(day_ret[s0:s1], -0.22, 0.22) * 5.0
    seq[3] = np.clip(upper_wick[s0:s1] / sl_atr, 0.0, 4.0)
    seq[4] = np.clip(lower_wick[s0:s1] / sl_atr, 0.0, 4.0)
    seq[5] = np.clip(bar_range[s0:s1] / sl_atr, 0.0, 5.0)
    seq[6] = dlog_vol_1d[s0:s1]
    seq[7] = np.where(sl_c >= sl_o, 1.0, -1.0) * dlog_vol_1d[s0:s1]
    seq[8] = vol_to_peak20[s0:s1]
    seq[9] = np.clip((sl_c - sl_w) / sl_w, -0.35, 0.50) * 5.0
    seq[10] = np.clip((sl_c - sl_y) / sl_y, -0.40, 0.70) * 3.0
    seq[11] = np.clip((sl_w - sl_y) / sl_y, -0.35, 0.50) * 5.0
    seq[12] = np.clip(kdj_j[s0:s1] / 100.0, -0.3, 1.3)
    seq[13] = np.clip(brick[s0:s1] / 50.0, 0.0, 3.0)
    seq[14] = np.clip(brick_delta[s0:s1] / 25.0, -2.5, 2.5)
    seq[15] = np.clip((rsl_long[s0:s1] - rsl_short[s0:s1]) / 100.0, -1.2, 1.2)
    geo = np.zeros(48, dtype=np.float32)
    # Dim 1: Trend & White/Yellow Dual-Line (0..9)
    w_p5 = max(float(white[max(0, idx - 5)]), EPS)
    y_p10 = float(yellow[max(0, idx - 10)])
    y_p10 = y_p10 if (np.isfinite(y_p10) and y_p10 > EPS) else y_t
    white_slope_5d = _clip_s((w_t / w_p5 - 1.0) * 100.0, -25.0, 25.0)
    lin20_ang, lin20_r2 = _linreg_20d(c[max(0, idx - 19) : s1])
    w20_s = max(0, idx - 19)
    y_w20 = yellow[w20_s:s1]
    prev20_s, prev20_e = max(0, idx - 39), max(1, idx - 19)
    geo[0:10] = (
        1.0 if w_t > y_t else 0.0,
        white_slope_5d,
        _clip_s((y_t / y_p10 - 1.0) * 100.0, -25.0, 25.0),
        _clip_s((w_t - y_t) / y_t * 100.0, -30.0, 45.0),
        lin20_ang,
        lin20_r2,
        _clip_s((c_t / max(float(np.min(l[max(0, idx - 59) : s1])), EPS) - 1.0) * 100.0, 0.0, 250.0),
        float(np.mean(c[w20_s:s1] >= np.where(np.isfinite(y_w20), y_w20, 0.0))),
        _clip_s((float(np.max(h[w20_s:s1])) / max(float(np.max(h[prev20_s:prev20_e])), EPS) - 1.0) * 100.0, -30.0, 60.0),
        _clip_s((float(np.min(l[w20_s:s1])) / max(float(np.min(l[prev20_s:prev20_e])), EPS) - 1.0) * 100.0, -30.0, 60.0),
    )
    # Dim 2: N-Structure, Box Consolidation & Key-K (10..21)
    n_start = max(0, idx - 45)
    h_sub, l_sub = h[n_start:s1], l[n_start:s1]
    wave_a_ret, n_wave_b_retrace, n_low_hold_margin = 0.0, 1.0, 0.0
    if len(h_sub) >= 6:
        pk_rel = int(np.argmax(h_sub[:-1]))
        pk_val = float(h_sub[pk_rel])
        tr_val = max(float(l_sub[int(np.argmin(l_sub[: pk_rel + 1])) if pk_rel > 0 else 0]), EPS)
        wave_a_ret = _clip_s((pk_val / tr_val - 1.0) * 100.0, 0.0, 150.0)
        if pk_val > tr_val * 1.03:
            pull_low = float(np.min(l_sub[pk_rel:]))
            n_wave_b_retrace = _clip_s((pk_val - pull_low) / max(pk_val - tr_val, EPS), 0.0, 1.5)
            n_low_hold_margin = _clip_s((pull_low / tr_val - 1.0) * 100.0, -25.0, 60.0)
    kk_idx = next(
        (j for j in range(idx - 1, max(1, idx - 25) - 1, -1)
         if day_ret[j] >= 0.05 and c[j] > o[j] and r_vol_1d[j] >= 1.45 and close_pos[j] >= 0.60),
        -1,
    )
    if kk_idx >= 0:
        days_since_kk = float(idx - kk_idx)
        hold_kk_open = _clip_s((c_t / max(float(o[kk_idx]), EPS) - 1.0) * 100.0, -25.0, 40.0)
        hold_kk_low = _clip_s((float(l[idx]) / max(float(l[kk_idx]), EPS) - 1.0) * 100.0, -25.0, 40.0)
    else:
        days_since_kk, hold_kk_open, hold_kk_low = 30.0, -10.0, -10.0
    b_s = max(0, idx - 15)
    if idx > b_s + 3:
        box_hi, box_lo = float(np.max(h[b_s:idx])), max(float(np.min(l[b_s:idx])), EPS)
        box15_w = _clip_s((box_hi / box_lo - 1.0) * 100.0, 0.0, 80.0)
        box15_brk = _clip_s((c_t - box_hi) / max(box_hi - box_lo, EPS), -1.5, 2.0)
    else:
        box15_w, box15_brk = 30.0, 0.0
    best_b1_offset, best_b1_sc, b1_zone_cnt = 0, -1e9, 0
    for off in range(1, min(9, s1)):
        j = idx - off
        if b1_raw_bar[j]:
            b1_zone_cnt += 1
            loc_sc = -1.2 * float(dlog_vol_1d[j]) - 1.0 * float(vol_to_peak20[j]) - 0.015 * float(kdj_j[j]) - 0.5 * abs(float(day_ret[j])) * 100.0
            if loc_sc > best_b1_sc:
                best_b1_sc, best_b1_offset = loc_sc, off
    anchor_b2_offset = next((off for off in range(1, min(4, s1)) if b2_raw_bar[idx - off]), 0)
    if anchor_b2_offset > 0:
        j_b2 = idx - anchor_b2_offset
        b2_mid = 0.5 * (float(o[j_b2]) + float(c[j_b2]))
        b3_hold_mid = _clip_s((c_t - b2_mid) / max(float(c[j_b2]) - float(o[j_b2]), EPS), -2.0, 2.0)
        b3_vol_to_b2 = _clip_s(float(v[idx]) / max(float(v[j_b2]), EPS), 0.05, 3.0)
    else:
        b3_hold_mid, b3_vol_to_b2 = -2.0, 2.0
    geo[10:22] = (
        wave_a_ret, n_wave_b_retrace, n_low_hold_margin, days_since_kk, hold_kk_open, hold_kk_low,
        box15_w, box15_brk, 1.0 if b1_zone_cnt > 0 else 0.0, float(best_b1_offset),
        1.0 if anchor_b2_offset > 0 else 0.0, b3_hold_mid,
    )
    # Dim 3: Day-over-Day Volume Breath & Red-Fat Green-Thin (22..31)
    rv_t = float(r_vol_1d[idx])
    rv_prev = float(r_vol_1d[idx - 1]) if idx >= 1 else 1.0
    consec_shrink = 0
    for k in range(idx, max(0, idx - 8), -1):
        if v[k] < v[k - 1]:
            consec_shrink += 1
        else:
            break
    w20_c, w20_o, w20_v = c[w20_s:s1], o[w20_s:s1], v[w20_s:s1]
    w20_b = np.abs(w20_c - w20_o) / np.maximum(ser["prev_c"][w20_s:s1], EPS)
    is_red20, is_grn20 = w20_c > w20_o, w20_c < w20_o
    red_v = float(np.mean(w20_v[is_red20])) if np.any(is_red20) else 0.0
    grn_v = float(np.mean(w20_v[is_grn20])) if np.any(is_grn20) else 0.0
    rg_vol = _clip_s(red_v / max(grn_v, EPS), 0.2, 5.0) if grn_v > EPS else 1.5
    red_b = float(np.mean(w20_b[is_red20])) if np.any(is_red20) else 0.0
    grn_b = float(np.mean(w20_b[is_grn20])) if np.any(is_grn20) else 0.0
    rg_body = _clip_s(red_b / max(grn_b, EPS), 0.2, 5.0) if grn_b > EPS else 1.5
    w10_s = max(1, idx - 9)
    dn_m10 = day_ret[w10_s:s1] <= 0.002
    pb_dlog_v = float(np.mean(dlog_vol_1d[w10_s:s1][dn_m10])) if np.any(dn_m10) else 0.0
    geo[22:32] = (
        rv_t, rv_prev, float(consec_shrink), float(vol_to_peak20[idx]), rg_vol, rg_body, pb_dlog_v,
        rv_t if (day_ret[idx] >= 0.03 and c[idx] > o[idx]) else 0.0,
        rv_t if anchor_b2_offset > 0 else 2.0, b3_vol_to_b2,
    )
    # Dim 4: Candle Cleanness, Brick Momentum & Single-Needle Precision (32..39)
    is_red_t = bool(brick_is_red[idx])
    was_grn_prev = bool(brick_is_green[idx - 1]) if idx >= 1 else False
    brick_first_red = 1.0 if (is_red_t and (was_grn_prev or brick[idx - 1] <= 1e-6)) else 0.0
    prev_grn_run, prev_grn_max_drop = 0, 0.0
    k = idx - 1
    while k >= 1 and (brick_is_green[k] or brick[k] <= 1e-6) and prev_grn_run < 15:
        prev_grn_run += 1
        prev_grn_max_drop = max(prev_grn_max_drop, float(max(brick[k - 1] - brick[k], 0.0)))
        k -= 1
    if is_red_t and prev_grn_max_drop > 1e-3:
        brick_r2g = _clip_s(float(brick_delta[idx]) / prev_grn_max_drop, 0.0, 4.0)
    elif is_red_t and brick_first_red > 0.5:
        brick_r2g = _clip_s(float(brick[idx]) / 12.0, 0.0, 4.0)
    else:
        brick_r2g = 0.0
    geo[32:40] = (
        _clip_s(float(body_abs[idx] / bar_range[idx]), 0.0, 1.0),
        float(close_pos[idx]),
        brick_first_red,
        brick_r2g,
        float(prev_grn_run),
        float(rsl_short[idx]),
        float(rsl_long[idx]),
        _clip_s(float(lower_wick[idx] / bar_range[idx]), 0.0, 1.0) if float(l[idx]) <= w_t * 1.03 else 0.0,
    )
    # Dim 5: Dirty Structure & Distribution Traps (40..47)
    w15_s, w5_s = max(0, idx - 14), max(0, idx - 4)
    w15_rng = bar_range[w15_s:s1]
    centipede = float(np.mean((((upper_wick[w15_s:s1] + lower_wick[w15_s:s1]) / w15_rng) >= 0.65) | ((upper_wick[w15_s:s1] / w15_rng) >= 0.48)))
    w20_amp = (float(np.max(h[w20_s:s1])) / max(float(np.min(l[w20_s:s1])), EPS) - 1.0) * 100.0
    dead_fish = 1.0 if (w20_amp < 7.0 and float(np.mean(np.abs(day_ret[w20_s:s1]))) < 0.008) else 0.0
    yin_34_5d = float(np.any((c[w5_s:s1] < o[w5_s:s1]) & (day_ret[w5_s:s1] <= -0.015) & (vol_to_peak20[w5_s:s1] >= 0.75)))
    s1_flag, heavy_yin_cnt = 0.0, 0
    prev_c_arr = ser["prev_c"]
    for k in range(w20_s, s1):
        high_pos = (float(h[k]) / max(float(np.min(l[max(0, k - 40) : k + 1])), EPS) - 1.0) >= 0.25
        heavy_yin = (c[k] < o[k]) and (day_ret[k] <= -0.04 or body_ret[k] <= -0.045) and (r_vol_1d[k] >= 1.35 or vol_to_peak20[k] >= 0.90)
        tall_hat = (upper_wick[k] / bar_range[k] >= 0.52) and (bar_range[k] / max(float(prev_c_arr[k]), EPS) >= 0.065) and (r_vol_1d[k] >= 1.45) and (c[k] <= o[k] * 1.01)
        if high_pos and (heavy_yin or tall_hat):
            s1_flag = 1.0
        if heavy_yin:
            heavy_yin_cnt += 1
    dn5_cnt = int(np.sum(day_ret[w5_s:s1] < -0.01))
    sym_knife = 1.0 if (dn5_cnt >= 3 and c_t < w_t * 0.97 and c_t < y_t * 0.97 and white_slope_5d < -1.0) else 0.0
    pit_kill = 1.0 if (
        (kk_idx >= 0 and any(c[k] < l[kk_idx] * 0.99 and r_vol_1d[k] >= 1.25 and c[k] < o[k] for k in range(max(kk_idx + 1, idx - 9), s1)))
        or (n_low_hold_margin < -2.0 and day_ret[idx] < -0.02 and rv_t >= 1.2)
    ) else 0.0
    geo[40:48] = (
        centipede, dead_fish, yin_34_5d, s1_flag, 1.0 if heavy_yin_cnt >= 2 else 0.0,
        1.0 if (rg_vol < 0.85 and rg_body < 0.90) else 0.0, sym_knife, pit_kill,
    )
    macro_vec: Optional[np.ndarray] = None
    has_macro = False
    if "macro_mat" in ser and "has_macro_mask" in ser and idx < len(ser["has_macro_mask"]) and bool(ser["has_macro_mask"][idx]):
        macro_vec = ser["macro_mat"][idx].astype(np.float32, copy=True)
        has_macro = True
    gates, brick_sub_style, resonance_tags, dirty_flags = evaluate_strategy_gates(ser, geo, idx, macro=macro_vec)
    meta = {
        "gates": gates, "brick_sub_style": brick_sub_style, "resonance_tags": resonance_tags,
        "dirty_flags": dirty_flags, "dims_5d": compute_5d_aesthetics(geo),
        "confirmed_b1_offset": best_b1_offset if gates["B2"] else 0,
        "anchor_b2_offset": anchor_b2_offset if gates["B3"] else 0,
        "r_vol_1d": rv_t, "macro": macro_vec, "has_macro": has_macro,
    }
    return seq, geo, meta

def extract_window_geo_macro(
    ser: Dict[str, np.ndarray], idx: int, seq_len: int = SEQ_LEN,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, object]]:
    """V2 explicit extractor returning (seq(16,60), geo(48,), macro(22,), meta)."""
    seq, geo, meta = extract_window_and_geo(ser, idx, seq_len=seq_len)
    m = meta.get("macro")
    if isinstance(m, np.ndarray) and m.shape == (22,):
        macro = m
    elif "macro_mat" in ser and idx < len(ser["macro_mat"]):
        macro = ser["macro_mat"][idx].astype(np.float32, copy=True)
    else:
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
    c_t, o_t = float(ser["c"][idx]), float(ser["o"][idx])
    day_r, amp = float(ser["day_ret"][idx]), float(ser["amp_pct"][idx])
    rv, v2p, j_t = float(ser["r_vol_1d"][idx]), float(ser["vol_to_peak20"][idx]), float(ser["kdj_j"][idx])
    w_t = float(ser["white"][idx])
    y_t = float(ser["yellow"][idx]) if np.isfinite(ser["yellow"][idx]) else w_t
    close_pos, brick_red = float(ser["close_pos"][idx]), bool(ser["brick_is_red"][idx])
    white_gt_yellow = geo[0] > 0.5
    b1_prev8, b2_prev3 = geo[18] > 0.5, geo[20] > 0.5
    gate_b1 = (
        (white_gt_yellow or c_t >= y_t * 0.98) and c_t >= y_t * 0.96 and j_t <= 32.0
        and -0.038 <= day_r <= 0.032 and amp <= 7.8
        and (rv <= 0.95 or (rv <= 1.02 and v2p <= 0.35)) and geo[43] < 0.5 and geo[46] < 0.5
    )
    gate_b2 = (
        (day_r >= 0.036 or (b1_prev8 and day_r >= 0.032)) and c_t > o_t and rv >= 1.22 and close_pos >= 0.58
        and j_t <= 85.0 and (white_gt_yellow or (c_t >= y_t * 0.99 and geo[1] >= -0.5)) and c_t >= w_t * 0.99
        and (b1_prev8 or geo[13] <= 20.0 or float(geo[16]) <= 18.0)
    )
    gate_b3 = (
        b2_prev3 and white_gt_yellow and rv <= 0.92 and float(geo[31]) <= 0.85 and amp <= 5.5
        and abs(day_r) <= 0.030 and abs(float(ser["body_ret"][idx])) <= 0.030 and float(geo[21]) >= -0.35
    )
    prev_brick_val = float(ser["brick"][idx - 1]) if idx >= 1 else 0.0
    brick_s2b = prev_brick_val <= 15.0 and float(ser["brick_delta"][idx]) >= 8.0
    gate_brick = (
        brick_red and (geo[34] > 0.5 or (geo[36] >= 1.0 and float(geo[35]) >= 0.60) or brick_s2b)
        and (white_gt_yellow or (c_t >= y_t * 0.99 and geo[1] > -0.5)) and j_t <= 88.0
        and c_t >= y_t * 0.98 and day_r >= -0.005
    )
    brick_sub_style = ""
    if gate_brick:
        if float(geo[16]) <= 15.0 and geo[17] >= -0.15:
            brick_sub_style = "横盘起跳砖"
        elif float(geo[10]) >= 12.0 and 0.20 <= float(geo[11]) <= 0.85:
            brick_sub_style = "N型起跳砖"
        elif white_gt_yellow and geo[7] >= 0.70:
            brick_sub_style = "波段延续反包砖"
        else:
            brick_sub_style = "绿转红起跳砖"
    lw_ratio = _clip_s(float(ser["lower_wick"][idx] / ser["bar_range"][idx]), 0.0, 1.0)
    rsl_s, rsl_l = float(geo[37]), float(geo[38])
    gate_needle = (
        white_gt_yellow and rsl_l >= 72.0
        and (rsl_s <= 40.0 or (rsl_s <= 68.0 and lw_ratio >= 0.35 and float(ser["l"][idx]) <= w_t * 1.06))
        and rv <= 1.35 and day_r >= -0.055 and float(geo[4]) >= 10.0 and float(geo[5]) >= 0.35
        and float(geo[6]) <= 115.0 and c_t >= y_t * 0.99 and geo[43] < 0.5 and geo[44] < 0.5
    )
    has_m = macro is not None and len(macro) >= 22
    if has_m:
        m = [float(x) for x in macro[:22]]
        m_wk_bull = m[7] > 0.5
        if m[1] > 1.10 and m[12] > 0.95 and m[8] > 35.0:
            gate_b1 = gate_brick = False
        if gate_b3 and not ((m[16] >= -3.0 or m_wk_bull) and m[15] >= 0.75):
            gate_b3 = False
        if gate_needle:
            rs_leader = m[16] > 0.0 or (m[17] >= 5.0 and m[20] >= 0.55)
            spine_hold = (geo[13] <= 25.0 and geo[14] >= -1.0) or (m_wk_bull and m[11] >= -3.0)
            if not (rs_leader and spine_hold and m[1] <= 1.25 and m[8] <= 40.0):
                gate_needle = False
    gates = {"B1": bool(gate_b1), "B2": bool(gate_b2), "B3": bool(gate_b3), "BRICK": bool(gate_brick), "NEEDLE": bool(gate_needle)}
    res_tags: List[str] = []
    if gate_b1 and (gate_brick or (geo[36] >= 2 and float(ser["brick"][idx]) <= 5.0)):
        res_tags.append("B1×砖型图共振")
    if gate_b2 and gate_brick:
        res_tags.append("B2×砖型图共振")
    if gate_b3 and brick_red and j_t <= 88.0:
        res_tags.append("B3×红砖延续")
    if gate_b2 and b1_prev8:
        res_tags.append("B1→B2确认链")
    if gate_b3 and b2_prev3:
        res_tags.append("B2→B3中继链")
    if has_m:
        if m[3] <= 35.0 and m[4] >= -0.05 and m[1] <= 0.55:
            res_tags.append("低位120日箱体突破")
        if m[7] > 0.5 and m[9] > 0.0 and m[15] >= 1.05:
            res_tags.append("周线双线共振")
        if m[7] > 0.5 and m[12] <= 0.35 and m[14] <= 0.0:
            res_tags.append("周线B1底共振")
        if m[17] >= 8.0 and m[20] >= 0.70:
            res_tags.append("强RS领涨共振")
    dirty_flags = [label for gi, thr, label in _DIRTY_FLAG_RULES if geo[gi] >= thr]
    if has_m and m[1] > 0.95 and m[15] < 0.85:
        dirty_flags.append("高位周线钝化")
    return gates, brick_sub_style, res_tags, dirty_flags

def _dirty_pen(geo: np.ndarray, weights: Tuple[Tuple[int, float], ...]) -> float:
    return sum(w * float(geo[i]) for i, w in weights) + _clip_s(float(geo[40]) * 30.0, 0.0, 20.0)

def compute_5d_aesthetics(geo: np.ndarray) -> Dict[str, float]:
    """Compute interpretable 0..100 5-dimension pure price-volume aesthetic breakdown."""
    d1 = 45.0 + (20.0 if geo[0] > 0.5 else -15.0) + _clip_s(float(geo[1]) * 2.5, -15.0, 15.0) + _clip_s(float(geo[5]) * 20.0, 0.0, 20.0) - (15.0 if geo[6] > 95.0 else 0.0)
    d2 = (
        40.0 + (25.0 if (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72) else 0.0)
        + (_clip_s(float(geo[12]) * 1.2, 0.0, 15.0) if geo[12] >= 0.0 else -20.0)
        + (15.0 if (geo[13] <= 20.0 and geo[15] >= -1.0) else 0.0)
        + (10.0 if geo[16] <= 14.0 else 0.0)
    )
    d3 = 45.0 + _clip_s((float(geo[26]) - 1.0) * 28.0, -25.0, 30.0) + _clip_s((float(geo[27]) - 1.0) * 18.0, -15.0, 20.0) + _clip_s(-float(geo[28]) * 18.0, -15.0, 15.0)
    d4 = 50.0 + _clip_s(float(geo[33]) * 20.0, 0.0, 20.0) + (15.0 if geo[34] > 0.5 else 0.0) - _clip_s(float(geo[40]) * 60.0, 0.0, 40.0)
    d5 = 100.0 - _dirty_pen(geo, ((43, 30.0), (42, 20.0), (44, 20.0), (45, 18.0), (46, 25.0), (47, 25.0), (41, 15.0)))
    return {
        k: round(_clip_s(v, 0.0, 100.0), 1)
        for k, v in (("趋势双线", d1), ("N型关键位", d2), ("逐日量能呼吸", d3), ("K线干净度", d4), ("无出货瑕疵", d5))
    }

def strategy_rule_prior_score(
    ser: Dict[str, np.ndarray], geo: np.ndarray, idx: int, strategy: str, macro: Optional[np.ndarray] = None,
) -> float:
    """Pure price-volume strategy-specific structural prior score in [0, 100]."""
    rv, v2p = float(ser["r_vol_1d"][idx]), float(ser["vol_to_peak20"][idx])
    day_r, amp = float(ser["day_ret"][idx]), float(ser["amp_pct"][idx])
    j_t, close_pos = float(ser["kdj_j"][idx]), float(ser["close_pos"][idx])
    pen = _dirty_pen(geo, ((43, 28.0), (47, 22.0), (46, 20.0), (44, 16.0), (42, 14.0), (45, 12.0), (41, 15.0)))
    if strategy == "B1":
        sc = (
            25.0 + (18.0 if geo[0] > 0.5 else 0.0)
            + _clip_s((1.0 - rv) * 35.0, -15.0, 20.0) + _clip_s((0.55 - v2p) * 35.0, -10.0, 18.0)
            + _clip_s((25.0 - j_t) * 0.7, -15.0, 18.0)
            + (10.0 if (-0.022 <= day_r <= 0.020 and amp <= 5.5) else 0.0)
            + (10.0 if (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72 and geo[12] >= 0.0) else 0.0)
            + (8.0 if (geo[13] <= 20.0 and geo[15] >= -1.0) else 0.0)
            + _clip_s((float(geo[26]) - 1.0) * 12.0, -10.0, 10.0)
        )
    elif strategy == "B2":
        sc = (
            20.0 + (15.0 if geo[18] > 0.5 else 0.0)
            + _clip_s((rv - 1.0) * 24.0, -20.0, 26.0) + _clip_s(day_r * 350.0, -20.0, 24.0)
            + _clip_s((close_pos - 0.5) * 32.0, -15.0, 16.0)
            + (10.0 if j_t <= 65.0 else -10.0) + (8.0 if geo[0] > 0.5 else 0.0) + (8.0 if geo[34] > 0.5 else 0.0)
        )
    elif strategy == "B3":
        if geo[20] < 0.5:
            return 0.0
        sc = (
            30.0 + _clip_s((1.0 - rv) * 45.0, -20.0, 22.0) + _clip_s((0.85 - float(geo[31])) * 40.0, -15.0, 20.0)
            + (15.0 if (amp <= 4.5 and abs(float(ser["body_ret"][idx])) <= 0.025) else -10.0)
            + _clip_s((float(geo[21]) + 0.2) * 22.0, -18.0, 18.0) + (8.0 if geo[0] > 0.5 else 0.0)
        )
    elif strategy == "BRICK":
        if not bool(ser["brick_is_red"][idx]):
            return 0.0
        sc = (
            25.0 + (22.0 if geo[34] > 0.5 else 8.0) + _clip_s(float(geo[35]) * 22.0, 0.0, 22.0)
            + (12.0 if geo[0] > 0.5 else 0.0)
            + (14.0 if (geo[16] <= 14.0 or (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.78)) else 0.0)
            + _clip_s((float(geo[26]) - 1.0) * 14.0, -10.0, 12.0)
        )
    elif strategy == "NEEDLE":
        sc = (
            15.0 + (18.0 if geo[0] > 0.5 else -15.0)
            + (22.0 if (15.0 <= geo[4] <= 55.0 and geo[5] >= 0.50) else (10.0 if (geo[4] >= 10.0 and geo[5] >= 0.35) else -10.0))
            + (18.0 if geo[38] >= 80.0 else 0.0)
            + (18.0 if geo[37] <= 30.0 else (8.0 if geo[37] <= 40.0 else -10.0))
            + _clip_s((1.15 - rv) * 22.0, -12.0, 14.0)
            + (10.0 if geo[39] >= 0.30 else 0.0) - (25.0 if geo[6] > 100.0 else 0.0)
        )
        if macro is not None and len(macro) >= 22:
            if geo[14] >= 2.0 and geo[13] <= 25.0:
                sc += 8.0
            if float(macro[17]) > 0.0:
                sc += _clip_s(float(macro[17]) * 0.25, 0.0, 8.0)
            if float(macro[21]) > 0.0:
                sc += _clip_s(float(macro[21]) * 1.2, 0.0, 5.0)
            if float(macro[1]) > 1.0 and float(macro[12]) > 0.95:
                sc -= 18.0
    else:
        raise ValueError(f"Unknown strategy: {strategy}")
    return _clip_s(sc - pen, 0.0, 100.0)
