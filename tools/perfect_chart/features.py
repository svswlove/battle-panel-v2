# -*- coding: utf-8 -*-
"""
perfect_chart_features.py — 纯量价「完美图」多策略特征与 Zg 指标唯一算子库

职责:
  1. 为训练打包脚本与线上推理引擎（tools/perfect_chart_engine.py）提供完全同源的纯量价因果特征计算，
     杜绝训练/推理口径漂移。
  2. 计算 16 通道 × 60 日因果序列张量（供 1D 多尺度编码器 Tower 1）与 48 维显式 Zg 几何美学
     与排雷特征（供表格塔 Tower 2 与五维可解释美学雷达）。
  3. 计算 5 套独立策略尺子（B1 / B2 / B3 / BRICK / NEEDLE）的因果结构门禁、子定式标签、
     B1←B2 回溯定位、B2→B3 延伸定位及砖型图共振标记。

设计初心:
  - 红线 1（完美图 ≠ 必涨）：本模块只处理历史纯量价结构，严禁任何未来价格/收益输入。
  - 红线 2（分策略多把尺子）：5 套策略门禁与子评分完全独立，不共用一把全局尺子。
  - 红线 3（缩放量锚定上一交易日）：所有单日放量/缩量严格以 V[t] / V[t-1]（及对数逐日量变
    ln(V[t]/V[t-1])）、连缩链与波段阳量峰值比为口径，全链路零 5 日均量比率。
  - 物理截断零泄漏：所有递推指标、N 型波段与关键 K 回溯严格只使用 <= t 行情，
    物理截断 > t 行情后在 t 处误差恒为 0.0。

数据源与口径:
  - 输入：单只股票按交易日升序排列的前复权 OHLC + 成交量数组（来自 track_pool.db）。
  - 预热期：建议至少 120 个交易日（黄线/大哥线需 MA114 完整收敛），输出窗口 L=60。

上下游调用关系:
  - 上游：track_pool.db（前复权日线）。
  - 下游：tools/perfect_chart/model.py、tools/perfect_chart_engine.py、panel-v2 perfect_chart 单元测试。
"""
from __future__ import annotations

import json
import math
import os
from datetime import date as _date
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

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

STRATEGIES = ("B1", "B2", "B3", "BRICK", "NEEDLE")

SEQ_CHANNEL_NAMES: Tuple[str, ...] = (
    "rel_log_c",
    "body_ret",
    "day_ret",
    "upper_wick_atr",
    "lower_wick_atr",
    "range_atr",
    "dlog_vol_1d",
    "signed_dlog_vol_1d",
    "vol_to_peak20",
    "dist_white",
    "dist_yellow",
    "wy_spread",
    "kdj_j_norm",
    "brick_norm",
    "brick_delta",
    "rsl_gap",
)

GEO_FEATURE_NAMES: Tuple[str, ...] = (
    # Dim 1: Trend & White/Yellow Dual-Line Structure (10)
    "white_gt_yellow",
    "white_slope_5d",
    "yellow_slope_10d",
    "wy_pinch_pct",
    "lin20_angle_deg",
    "lin20_r2",
    "dist_60d_low_pct",
    "above_yellow_days_20d",
    "higher_high_20d",
    "higher_low_20d",
    # Dim 2: N-Structure, Box Consolidation & Key-K (12)
    "n_wave_a_ret",
    "n_wave_b_retrace_ratio",
    "n_low_hold_margin",
    "days_since_key_k",
    "hold_above_key_k_open",
    "hold_above_key_k_low",
    "box15_width_pct",
    "box15_breakout_ratio",
    "b1_zone_exists_prev8d",
    "b1_retro_best_offset",
    "b2_exists_prev3d",
    "b3_hold_b2_mid_ratio",
    # Dim 3: Day-over-Day Volume Breath & Red-Fat Green-Thin (10, strictly V[t]/V[t-1])
    "r_vol_1d",
    "r_vol_prev1d",
    "consec_vol_shrink_days",
    "vol_ratio_to_up_peak20",
    "red_green_vol_ratio_20d",
    "red_green_body_ratio_20d",
    "pullback_avg_dlog_vol",
    "b2_vol_jump_vs_prev",
    "b3_vol_shrink_vs_prev",
    "b3_vol_to_b2_vol",
    # Dim 4: Candle Cleanness, Brick Momentum & Single-Needle Precision (8)
    "body_to_range_t",
    "close_pos_in_bar_t",
    "brick_is_first_red",
    "brick_red_to_prev_green_ratio",
    "brick_prev_green_run_days",
    "rsl_short_3",
    "rsl_long_21",
    "needle_lower_wick_recover",
    # Dim 5: Dirty Structure & Distribution Traps (8, higher = dirtier)
    "centipede_wick_density_15d",
    "dead_fish_flag_20d",
    "yin_34_peak_vol_5d",
    "s1_big_green_hat_20d",
    "double_top_heavy_yin_20d",
    "green_fat_red_thin_20d",
    "sym_falling_knife_flag",
    "pit_rim_volume_kill_10d",
)

DIRTY_FEATURE_INDICES: Tuple[int, ...] = tuple(range(40, 48))

MACRO_FEATURE_NAMES: Tuple[str, ...] = (
    # Block A: Macro Position & 120-250d Box / Altitude (7: m0..m6)
    "pos_in_250d_range",
    "dist_250d_low_log",
    "dist_250d_high_pct",
    "box120_width_pct",
    "box120_breakout_ratio",
    "ma250_dist_pct",
    "ma250_slope_10d",
    # Block B: Causal Weekly Zg Dual-Line, N-Wave & Active-Day Pace Volume (9: m7..m15)
    "wk_white_gt_yellow",
    "wk_wy_spread_pct",
    "wk_white_slope_3w",
    "wk_yellow_slope_4w",
    "wk_close_to_white_pct",
    "wk_kdj_j_norm",
    "wk_n_retrace_16w",
    "wk_dlog_vol_norm",
    "wk_red_green_vol_12w",
    # Block C: Relative Strength vs 880008 All-A Index (6: m16..m21)
    "rs_ret_20d",
    "rs_ret_60d",
    "rs_ret_120d",
    "rs_above_ema20_pct",
    "rs_pos_60d",
    "rs_down_mkt_resil_10d",
)


def _norm_ymd8(d: object) -> str:
    s = str(d).strip().replace("-", "").replace("/", "")
    return s[:8]


def load_all_a_close_map(json_path: Optional[Path] = None) -> Dict[str, float]:
    """Read-only cached loader for authoritative 880008 All-A index daily close map {YYYYMMDD: close}."""
    p = Path(json_path) if json_path is not None else DEFAULT_INDEX_880008_PATH
    if not p.is_file():
        return {}
    st = p.stat()
    key = str(p.resolve())
    sig = (st.st_mtime_ns, st.st_size)
    cached = _ALL_A_CLOSE_CACHE.get(key)
    if cached is not None and cached[0] == sig:
        return cached[1]
    raw = json.loads(p.read_text(encoding="utf-8"))
    rows = raw.get("series") if isinstance(raw, dict) else raw
    out: Dict[str, float] = {}
    if isinstance(rows, list):
        for r in rows:
            if not isinstance(r, dict):
                continue
            dt = _norm_ymd8(r.get("date", ""))
            cl = r.get("close")
            if len(dt) == 8 and cl is not None:
                val = float(cl)
                if math.isfinite(val) and val > EPS:
                    out[dt] = val
    _ALL_A_CLOSE_CACHE[key] = (sig, out)
    return out


def align_market_close_causal(dates: Sequence[object], mkt_map: Dict[str, float]) -> np.ndarray:
    """Align 880008 close to stock trading dates causally (strictly <= date_i forward-fill, zero lookahead)."""
    n = len(dates)
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0 or not mkt_map:
        return out
    sorted_keys = sorted(mkt_map.keys())
    k_len = len(sorted_keys)
    ptr = 0
    last_val = math.nan
    for i, raw_d in enumerate(dates):
        ymd = _norm_ymd8(raw_d)
        v = mkt_map.get(ymd)
        if v is not None:
            last_val = v
            out[i] = v
            continue
        while ptr < k_len and sorted_keys[ptr] <= ymd:
            last_val = mkt_map[sorted_keys[ptr]]
            ptr += 1
        if math.isfinite(last_val):
            out[i] = last_val
    return out


_ISO_WEEK_CACHE: Dict[str, Tuple[int, int]] = {}


def _iso_week_key(raw_d: object) -> Tuple[int, int]:
    ymd = _norm_ymd8(raw_d)
    hit = _ISO_WEEK_CACHE.get(ymd)
    if hit is not None:
        return hit
    y = int(ymd[0:4])
    m = int(ymd[4:6])
    d = int(ymd[6:8])
    iso = _date(y, m, d).isocalendar()
    val = (int(iso[0]), int(iso[1]))
    _ISO_WEEK_CACHE[ymd] = val
    return val


def _clip_s(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def _compute_causal_macro_weekly_rs(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    day_ret: np.ndarray,
    dates: Sequence[object],
    mkt_c: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute exact zero-lookahead 22-dim macro + weekly Zg + RS matrix (N, 22) in O(N).

    Streaming tentative-step weekly aggregation guarantees IEEE-754 bit-for-bit identical output
    when arrays are physically truncated at [:t+1] (max_abs_diff == 0.0).
    """
    n = len(c)
    mat = np.zeros((n, 22), dtype=np.float32)
    valid_mask = np.zeros(n, dtype=bool)
    if n == 0:
        return mat, valid_mask

    # --- Block A: Vectorized Daily 120-250d Macro Position & Box (m0..m6) ---
    ma250 = _rolling_mean(c, 250)
    hhv250 = _rolling_max(h, 250)
    llv250 = _rolling_min(l, 250)
    hhv120 = _rolling_max(h, 120)
    llv120 = _rolling_min(l, 120)

    c_safe = np.maximum(c, EPS)
    lo250 = np.maximum(llv250, EPS)
    span250 = np.maximum(hhv250 - lo250, EPS)
    mat[:, 0] = np.clip((c_safe - lo250) / span250, 0.0, 1.0)
    mat[:, 1] = np.clip(np.log(c_safe / lo250), 0.0, 2.0)
    mat[:, 2] = np.clip((c_safe / np.maximum(hhv250, EPS) - 1.0) * 100.0, -60.0, 0.0)
    mat[:120, 3] = 50.0
    if n > 120:
        hi120p = hhv120[119 : n - 1]
        lo120p = np.maximum(llv120[119 : n - 1], EPS)
        mat[120:, 3] = np.clip((hi120p / lo120p - 1.0) * 100.0, 0.0, 150.0)
        mat[120:, 4] = np.clip((c_safe[120:] - hi120p) / np.maximum(hi120p - lo120p, EPS), -1.5, 1.5)
    ma_ok = np.isfinite(ma250) & (ma250 > EPS)
    if np.any(ma_ok):
        mat[ma_ok, 5] = np.clip((c_safe[ma_ok] / ma250[ma_ok] - 1.0) * 100.0, -50.0, 120.0)
    if n > 10:
        ma_cur = ma250[10:]
        ma_p10 = ma250[:-10]
        slp_ok = np.isfinite(ma_cur) & (ma_cur > EPS) & np.isfinite(ma_p10) & (ma_p10 > EPS)
        if np.any(slp_ok):
            idx_slp = np.where(slp_ok)[0] + 10
            mat[idx_slp, 6] = np.clip((ma250[idx_slp] / ma250[idx_slp - 10] - 1.0) * 100.0, -10.0, 20.0)

    # --- Block B: Exact O(N) Causal Weekly Zg Dual-Line, N-Wave & Pace Volume (m7..m15) ---
    alpha_w = 2.0 / 11.0
    one_m_w = 1.0 - alpha_w

    fin_o: List[float] = []
    fin_h: List[float] = []
    fin_l: List[float] = []
    fin_c: List[float] = []
    fin_vrate: List[float] = []
    fin_white: List[float] = []
    fin_yellow: List[float] = []
    fin_c_csum: List[float] = [0.0]

    fin_ema1 = 0.0
    fin_ema2 = 0.0
    fin_k = 50.0
    fin_d = 50.0

    cur_key: Optional[Tuple[int, int]] = None
    rw_o = 0.0
    rw_h = 0.0
    rw_l = 0.0
    rw_c = 0.0
    rw_vsum = 0.0
    rw_nact = 0

    def _tentative_week_metrics(
        w_done: int,
        ro: float,
        rh: float,
        rl: float,
        rc: float,
        rvrate: float,
    ) -> Tuple[float, float, float, float, float, float, float, float, float, float, float, float, float, float, bool]:
        if w_done == 0:
            e1 = rc
            e2 = rc
        else:
            e1 = alpha_w * rc + one_m_w * fin_ema1
            e2 = alpha_w * e1 + one_m_w * fin_ema2
        ww = e2

        if w_done >= 47:
            wy = (fin_c_csum[w_done] - fin_c_csum[w_done - 47] + rc) / 48.0
            has_wy = True
        else:
            wy = ww
            has_wy = False

        k_start = 0 if w_done < 8 else w_done - 8
        lo9 = rl
        hi9 = rh
        for j in range(k_start, w_done):
            lj = fin_l[j]
            hj = fin_h[j]
            if lj < lo9:
                lo9 = lj
            if hj > hi9:
                hi9 = hj
        sp9 = hi9 - lo9
        rsv_w = (rc - lo9) / sp9 * 100.0 if sp9 > EPS else 50.0
        kk = (2.0 * fin_k + rsv_w) / 3.0
        dd = (2.0 * fin_d + kk) / 3.0
        jj = 3.0 * kk - 2.0 * dd

        m7 = 1.0 if ww > wy else 0.0
        wy_s = wy if wy > EPS else EPS
        m8 = _clip_s((ww - wy) / wy_s * 100.0, -35.0, 50.0)
        if w_done >= 3:
            w_p3 = fin_white[w_done - 3]
            if w_p3 < EPS:
                w_p3 = EPS
            m9 = _clip_s((ww / w_p3 - 1.0) * 100.0, -25.0, 30.0)
        else:
            m9 = 0.0
        if has_wy and w_done >= 51:
            y_p4 = fin_yellow[w_done - 4]
            m10 = _clip_s((wy / y_p4 - 1.0) * 100.0, -15.0, 25.0) if (math.isfinite(y_p4) and y_p4 > EPS) else 0.0
        else:
            m10 = 0.0
        ww_s = ww if ww > EPS else EPS
        m11 = _clip_s((rc / ww_s - 1.0) * 100.0, -30.0, 45.0)
        m12 = _clip_s(jj / 100.0, -0.3, 1.3)

        if w_done >= 2:
            ns = 0 if w_done < 16 else w_done - 16
            pk_idx = ns
            pk_val = fin_h[ns]
            for j in range(ns + 1, w_done):
                hj = fin_h[j]
                if hj > pk_val:
                    pk_val = hj
                    pk_idx = j
            tr_val = fin_l[ns]
            for j in range(ns + 1, pk_idx + 1):
                lj = fin_l[j]
                if lj < tr_val:
                    tr_val = lj
            if tr_val < EPS:
                tr_val = EPS
            if pk_val > tr_val * 1.08:
                pull_val = rl
                for j in range(pk_idx, w_done):
                    lj = fin_l[j]
                    if lj < pull_val:
                        pull_val = lj
                denom_n = pk_val - tr_val
                if denom_n < EPS:
                    denom_n = EPS
                m13 = _clip_s((pk_val - pull_val) / denom_n, 0.0, 1.5)
            else:
                m13 = 1.0
        else:
            m13 = 1.0

        if w_done >= 1 and rvrate > EPS and fin_vrate[w_done - 1] > EPS:
            m14 = _clip_s(math.log(rvrate / fin_vrate[w_done - 1]), -2.5, 2.5)
        else:
            m14 = 0.0

        rs12 = 0 if w_done < 11 else w_done - 11
        red_sum, red_cnt = 0.0, 0
        grn_sum, grn_cnt = 0.0, 0
        for j in range(rs12, w_done):
            cj = fin_c[j]
            oj = fin_o[j]
            if cj > oj:
                red_sum += fin_vrate[j]
                red_cnt += 1
            elif cj < oj:
                grn_sum += fin_vrate[j]
                grn_cnt += 1
        if rc > ro:
            red_sum += rvrate
            red_cnt += 1
        elif rc < ro:
            grn_sum += rvrate
            grn_cnt += 1
        if red_cnt > 0 and grn_cnt > 0:
            g_avg = grn_sum / grn_cnt
            m15 = _clip_s((red_sum / red_cnt) / g_avg, 0.2, 5.0) if g_avg > EPS else 1.5
        elif grn_cnt == 0 and red_cnt > 0:
            m15 = 1.5
        elif red_cnt == 0 and grn_cnt > 0:
            m15 = 0.5
        else:
            m15 = 1.0

        return e1, e2, wy, kk, dd, m7, m8, m9, m10, m11, m12, m13, m14, m15, has_wy

    o_l = o.tolist()
    h_l = h.tolist()
    l_l = l.tolist()
    c_l = c.tolist()
    v_l = v.tolist()
    ma_ok_l = ma_ok.tolist()

    for i in range(n):
        wk = _iso_week_key(dates[i])
        oi = o_l[i]
        hi = h_l[i]
        li = l_l[i]
        ci = c_l[i]
        vi = v_l[i]

        if cur_key is None:
            cur_key = wk
            rw_o, rw_h, rw_l, rw_c = oi, hi, li, ci
            rw_vsum = vi if vi > EPS else 0.0
            rw_nact = 1 if vi > EPS else 0
        elif wk != cur_key:
            prev_vrate = rw_vsum / rw_nact if rw_nact > 0 else 0.0
            e1_f, e2_f, wy_f, k_f, d_f, *_rest = _tentative_week_metrics(
                len(fin_c), rw_o, rw_h, rw_l, rw_c, prev_vrate
            )
            fin_o.append(rw_o)
            fin_h.append(rw_h)
            fin_l.append(rw_l)
            fin_c.append(rw_c)
            fin_vrate.append(prev_vrate)
            fin_white.append(e2_f)
            fin_yellow.append(wy_f if _rest[-1] else math.nan)
            fin_c_csum.append(fin_c_csum[-1] + rw_c)
            fin_ema1 = e1_f
            fin_ema2 = e2_f
            fin_k = k_f
            fin_d = d_f

            cur_key = wk
            rw_o, rw_h, rw_l, rw_c = oi, hi, li, ci
            rw_vsum = vi if vi > EPS else 0.0
            rw_nact = 1 if vi > EPS else 0
        else:
            if hi > rw_h:
                rw_h = hi
            if li < rw_l:
                rw_l = li
            rw_c = ci
            if vi > EPS:
                rw_vsum += vi
                rw_nact += 1

        cur_vrate = rw_vsum / rw_nact if rw_nact > 0 else 0.0
        _, _, _, _, _, m7, m8, m9, m10, m11, m12, m13, m14, m15, has_wy = _tentative_week_metrics(
            len(fin_c), rw_o, rw_h, rw_l, rw_c, cur_vrate
        )
        mat[i, 7] = m7
        mat[i, 8] = m8
        mat[i, 9] = m9
        mat[i, 10] = m10
        mat[i, 11] = m11
        mat[i, 12] = m12
        mat[i, 13] = m13
        mat[i, 14] = m14
        mat[i, 15] = m15
        if i >= MACRO_WARMUP_DAYS - 1 and ma_ok_l[i] and has_wy:
            valid_mask[i] = True

    # --- Block C: Vectorized Relative Strength vs 880008 All-A Index (m16..m21) ---
    if mkt_c is not None and len(mkt_c) == n and np.any(np.isfinite(mkt_c) & (mkt_c > EPS)):
        m_arr = _causal_ffill_positive(mkt_c, fallback=1.0)
        rs = np.log(c_safe / np.maximum(m_arr, EPS))
        rs_ema20 = _ema_tdx(rs, 20)
        rs_min60 = _rolling_min(rs, 60)
        rs_max60 = _rolling_max(rs, 60)
        prev_m = np.empty(n, dtype=np.float64)
        prev_m[0] = m_arr[0]
        if n > 1:
            prev_m[1:] = m_arr[:-1]
        mkt_ret = (m_arr - prev_m) / np.maximum(prev_m, EPS)

        idx_a = np.arange(n)
        mat[:, 16] = np.clip((rs - rs[np.maximum(0, idx_a - 20)]) * 100.0, -50.0, 80.0)
        mat[:, 17] = np.clip((rs - rs[np.maximum(0, idx_a - 60)]) * 100.0, -60.0, 120.0)
        mat[:, 18] = np.clip((rs - rs[np.maximum(0, idx_a - 120)]) * 100.0, -80.0, 160.0)
        mat[:, 19] = np.clip((rs - rs_ema20) * 100.0, -30.0, 40.0)
        mat[:, 20] = np.clip((rs - rs_min60) / np.maximum(rs_max60 - rs_min60, 1e-4), 0.0, 1.0)

        # Vectorized trailing-10d down-market resilience (m21)
        is_dn = mkt_ret <= -0.005
        is_dn[0] = False
        rel_dn = np.where(is_dn, (day_ret - mkt_ret) * 100.0, 0.0)
        cs_val = np.cumsum(np.insert(rel_dn, 0, 0.0))
        cs_cnt = np.cumsum(np.insert(is_dn.astype(np.int32), 0, 0))
        lo10 = np.maximum(1, idx_a - 9)
        hi10 = idx_a + 1
        cnt10 = cs_cnt[hi10] - cs_cnt[lo10]
        val10 = cs_val[hi10] - cs_val[lo10]
        mat[:, 21] = np.where(cnt10 > 0, np.clip(val10 / np.maximum(cnt10, 1), -15.0, 20.0), 0.0)
    else:
        mat[:, 20] = 0.5

    return mat, valid_mask


# ---------------------------------------------------------------------------
# Causal primitive rolling / recursive helpers (zero lookahead)
# ---------------------------------------------------------------------------


def _rolling_mean(arr: np.ndarray, window: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < window or window <= 0:
        return out
    csum = np.cumsum(np.insert(arr.astype(np.float64), 0, 0.0))
    out[window - 1 :] = (csum[window:] - csum[:-window]) / float(window)
    return out


def _rolling_max(arr: np.ndarray, window: int) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    n = len(a)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    out = np.empty(n, dtype=np.float64)
    pre = min(n, window - 1)
    if pre > 0:
        out[:pre] = np.maximum.accumulate(a[:pre])
    if n >= window:
        from numpy.lib.stride_tricks import sliding_window_view
        out[window - 1 :] = sliding_window_view(a, window).max(axis=-1)
    return out


def _rolling_min(arr: np.ndarray, window: int) -> np.ndarray:
    a = np.asarray(arr, dtype=np.float64)
    n = len(a)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    out = np.empty(n, dtype=np.float64)
    pre = min(n, window - 1)
    if pre > 0:
        out[:pre] = np.minimum.accumulate(a[:pre])
    if n >= window:
        from numpy.lib.stride_tricks import sliding_window_view
        out[window - 1 :] = sliding_window_view(a, window).min(axis=-1)
    return out


def _ema_tdx(arr: np.ndarray, span: int) -> np.ndarray:
    """TDX EMA(X, N): Y[0]=X[0], Y[t] = (2*X[t] + (N-1)*Y[t-1]) / (N+1)."""
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    one_m = 1.0 - alpha
    v = float(arr[0])
    out[0] = v
    for i in range(1, n):
        v = alpha * float(arr[i]) + one_m * v
        out[i] = v
    return out


def _sma_tdx(arr: np.ndarray, n_period: int, m_weight: int = 1) -> np.ndarray:
    """TDX SMA(X, N, M): Y[t] = (M*X[t] + (N-M)*Y[t-1]) / N."""
    n = len(arr)
    out = np.empty(n, dtype=np.float64)
    if n == 0:
        return out
    a = float(m_weight) / float(n_period)
    b = 1.0 - a
    v = float(arr[0])
    out[0] = v
    for i in range(1, n):
        x = float(arr[i])
        if np.isnan(x):
            out[i] = v
        else:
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


def compute_zg_series(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    *,
    dates: Optional[Sequence[object]] = None,
    mkt_c: Optional[np.ndarray] = None,
) -> Dict[str, np.ndarray]:
    """Compute all core Zg pure price-volume indicator series causally.

    When `dates` is provided (optional `mkt_c` aligned to 880008 All-A index), also computes the
    22-dim causal macro + weekly Zg + relative-strength matrix (`macro_mat`, `has_macro_mask`).
    """
    c = _causal_ffill_positive(c, 1.0)
    o = _causal_ffill_positive(o, float(c[0]) if len(c) > 0 else 1.0)
    h = np.maximum(_causal_ffill_positive(h, float(c[0]) if len(c) > 0 else 1.0), np.maximum(o, c))
    l = np.minimum(_causal_ffill_positive(l, float(c[0]) if len(c) > 0 else 1.0), np.minimum(o, c))
    v = np.maximum(np.nan_to_num(np.asarray(v, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0), 0.0)
    n = len(c)

    # White line: EMA(EMA(C, 10), 10)
    white = _ema_tdx(_ema_tdx(c, 10), 10)

    # Yellow / DaGe line: (MA14 + MA28 + MA57 + MA114) / 4
    ma14 = _rolling_mean(c, 14)
    ma28 = _rolling_mean(c, 28)
    ma57 = _rolling_mean(c, 57)
    ma114 = _rolling_mean(c, 114)
    yellow = 0.25 * (ma14 + ma28 + ma57 + ma114)

    # Previous close & day-over-day return
    prev_c = np.empty(n, dtype=np.float64)
    prev_c[0] = c[0] if n > 0 else 1.0
    if n > 1:
        prev_c[1:] = c[:-1]
    prev_c_safe = np.maximum(prev_c, EPS)
    day_ret = (c - prev_c) / prev_c_safe
    body_ret = (c - o) / prev_c_safe

    # True range & ATR14
    tr = np.maximum(h - l, np.maximum(np.abs(h - prev_c), np.abs(l - prev_c)))
    atr14 = _sma_tdx(tr, 14, 1)
    atr14_safe = np.maximum(atr14, np.maximum(c * 0.005, EPS))

    # Day-over-day volume ratio V[t] / V[t-1] (strictly NO 5-day avg volume!)
    prev_v = np.empty(n, dtype=np.float64)
    prev_v[0] = v[0] if n > 0 else 1.0
    if n > 1:
        prev_v[1:] = v[:-1]
    r_vol_1d = np.where((v > EPS) & (prev_v > EPS), v / np.maximum(prev_v, EPS), 1.0)
    r_vol_1d = np.clip(r_vol_1d, 0.05, 20.0)
    dlog_vol_1d = np.clip(np.log(np.maximum(r_vol_1d, EPS)), -2.5, 2.5)

    # Peak up-bar volume over trailing 20 trading days
    up_v = np.where((c >= o) | (day_ret > 0.0), v, 0.0)
    peak_up_v20 = _rolling_max(up_v, 20)
    peak_all_v20 = _rolling_max(v, 20)
    denom_peak = np.where(peak_up_v20 > EPS, peak_up_v20, np.maximum(peak_all_v20, EPS))
    vol_to_peak20 = np.clip(v / denom_peak, 0.0, 3.0)

    # KDJ(9, 3, 3)
    llv9 = _rolling_min(l, 9)
    hhv9 = _rolling_max(h, 9)
    span9 = hhv9 - llv9
    rsv = np.where(span9 > EPS, (c - llv9) / np.maximum(span9, EPS) * 100.0, 50.0)
    kdj_k = np.empty(n, dtype=np.float64)
    kdj_d = np.empty(n, dtype=np.float64)
    k_val, d_val = 50.0, 50.0
    for i in range(n):
        k_val = (2.0 * k_val + float(rsv[i])) / 3.0
        d_val = (2.0 * d_val + k_val) / 3.0
        kdj_k[i] = k_val
        kdj_d[i] = d_val
    kdj_j = 3.0 * kdj_k - 2.0 * kdj_d

    # Brick Chart (v2026 exact formula, fixing 0 >= 0 bug)
    hhv4 = _rolling_max(h, 4)
    llv4 = _rolling_min(l, 4)
    span4 = hhv4 - llv4
    var1a = np.where(span4 > EPS, (hhv4 - c) / np.maximum(span4, EPS) * 100.0 - 90.0, -40.0)
    var2a = _sma_tdx(var1a, 4, 1) + 100.0
    var3a = np.where(span4 > EPS, (c - llv4) / np.maximum(span4, EPS) * 100.0, 50.0)
    var4a = _sma_tdx(var3a, 6, 1)
    var5a = _sma_tdx(var4a, 6, 1) + 100.0
    var6a = var5a - var2a
    brick = np.where(var6a > 4.0, var6a - 4.0, 0.0)

    prev_brick = np.empty(n, dtype=np.float64)
    prev_brick[0] = brick[0] if n > 0 else 0.0
    if n > 1:
        prev_brick[1:] = brick[:-1]
    brick_delta = brick - prev_brick
    # Red brick strictly requires brick > prev_brick AND brick > 0!
    brick_is_red = (brick > prev_brick + 1e-6) & (brick > 1e-6)
    brick_is_green = (brick < prev_brick - 1e-6) | ((brick <= 1e-6) & (prev_brick > 1e-6))

    # Single Needle RSL (strictly HHV(CLOSE, N) per workspace formula)
    llv3_l = _rolling_min(l, 3)
    hhv3_c = _rolling_max(c, 3)
    s3 = hhv3_c - llv3_l
    rsl_short = np.where(s3 > EPS, (c - llv3_l) / np.maximum(s3, EPS) * 100.0, 50.0)

    llv21_l = _rolling_min(l, 21)
    hhv21_c = _rolling_max(c, 21)
    s21 = hhv21_c - llv21_l
    rsl_long = np.where(s21 > EPS, (c - llv21_l) / np.maximum(s21, EPS) * 100.0, 50.0)

    # Bar anatomy (correct upper/lower shadow definitions using max(O,C) and min(O,C))
    body_top = np.maximum(o, c)
    body_bot = np.minimum(o, c)
    upper_wick = np.maximum(h - body_top, 0.0)
    lower_wick = np.maximum(body_bot - l, 0.0)
    bar_range = np.maximum(h - l, EPS)
    body_abs = np.abs(c - o)

    # Basic causal B1-candidate & B2-candidate bar flags (for chain lookback features)
    amp_pct = (h - l) / prev_c_safe * 100.0
    flat_bar = (h - l) <= EPS
    close_pos = np.where(
        flat_bar,
        np.where(day_ret > 1e-5, 1.0, np.where(day_ret < -1e-5, 0.0, 0.5)),
        np.clip((c - l) / bar_range, 0.0, 1.0),
    )
    is_bull_trend = np.isfinite(yellow) & (white >= yellow * 0.985) & (c >= yellow * 0.96)
    b1_raw_bar = (
        is_bull_trend
        & (kdj_j <= 28.0)
        & (np.abs(day_ret) <= 0.032)
        & (amp_pct <= 7.5)
        & ((r_vol_1d <= 0.95) | (vol_to_peak20 <= 0.45))
    )
    b2_raw_bar = (
        np.isfinite(yellow)
        & ((white >= yellow * 0.985) | (c >= yellow * 0.99))
        & (day_ret >= 0.036)
        & (c > o)
        & (r_vol_1d >= 1.22)
        & (close_pos >= 0.58)
        & (kdj_j <= 92.0)
    )

    out: Dict[str, np.ndarray] = {
        "o": o,
        "h": h,
        "l": l,
        "c": c,
        "v": v,
        "prev_c": prev_c,
        "day_ret": day_ret,
        "body_ret": body_ret,
        "atr14": atr14_safe,
        "white": white,
        "yellow": yellow,
        "r_vol_1d": r_vol_1d,
        "dlog_vol_1d": dlog_vol_1d,
        "vol_to_peak20": vol_to_peak20,
        "kdj_j": kdj_j,
        "brick": brick,
        "prev_brick": prev_brick,
        "brick_delta": brick_delta,
        "brick_is_red": brick_is_red,
        "brick_is_green": brick_is_green,
        "rsl_short": rsl_short,
        "rsl_long": rsl_long,
        "upper_wick": upper_wick,
        "lower_wick": lower_wick,
        "bar_range": bar_range,
        "body_abs": body_abs,
        "amp_pct": amp_pct,
        "close_pos": close_pos,
        "b1_raw_bar": b1_raw_bar,
        "b2_raw_bar": b2_raw_bar,
    }
    if dates is not None:
        macro_mat, has_macro_mask = _compute_causal_macro_weekly_rs(
            o, h, l, c, v, day_ret, dates, mkt_c=mkt_c
        )
        out["macro_mat"] = macro_mat
        out["has_macro_mask"] = has_macro_mask
    return out


def _linreg_20d(close_seg: np.ndarray) -> Tuple[float, float]:
    """20-day normalized linear slope angle (deg) and R^2, matching Zg 45-deg channel."""
    m = len(close_seg)
    if m < 10 or close_seg[0] <= EPS:
        return 0.0, 0.0
    y = close_seg / float(close_seg[0]) * 100.0
    x = np.arange(m, dtype=np.float64)
    xm = x.mean()
    ym = y.mean()
    dx = x - xm
    dy = y - ym
    ss_xx = float(np.dot(dx, dx))
    ss_yy = float(np.dot(dy, dy))
    if ss_xx <= EPS or ss_yy <= EPS:
        return 0.0, 0.0
    slope = float(np.dot(dx, dy)) / ss_xx
    y_hat = ym + slope * dx
    ss_res = float(np.sum((y - y_hat) ** 2))
    r2 = float(np.clip(1.0 - ss_res / ss_yy, 0.0, 1.0))
    # Map daily percentage slope (~0.5%..2.5%/day) to intuitive visual chart degrees
    angle_deg = float(math.degrees(math.atan(slope * 0.95)))
    return angle_deg, r2


def extract_window_and_geo(
    ser: Dict[str, np.ndarray],
    idx: int,
    seq_len: int = SEQ_LEN,
) -> Tuple[np.ndarray, np.ndarray, Dict[str, object]]:
    """Extract causal (16, seq_len) float32 tensor, (48,) float32 geo vector, and metadata at bar `idx`.

    Strictly uses only bars [0 .. idx]. Caller must ensure idx >= seq_len and yellow[idx] is finite.
    """
    if idx < seq_len - 1:
        raise ValueError(f"idx={idx} < seq_len-1={seq_len - 1}")
    s0 = idx - seq_len + 1
    s1 = idx + 1

    o = ser["o"]
    h = ser["h"]
    l = ser["l"]
    c = ser["c"]
    v = ser["v"]
    white = ser["white"]
    yellow = ser["yellow"]
    atr14 = ser["atr14"]
    day_ret = ser["day_ret"]
    body_ret = ser["body_ret"]
    r_vol_1d = ser["r_vol_1d"]
    dlog_vol_1d = ser["dlog_vol_1d"]
    vol_to_peak20 = ser["vol_to_peak20"]
    kdj_j = ser["kdj_j"]
    brick = ser["brick"]
    brick_delta = ser["brick_delta"]
    brick_is_red = ser["brick_is_red"]
    brick_is_green = ser["brick_is_green"]
    rsl_short = ser["rsl_short"]
    rsl_long = ser["rsl_long"]
    upper_wick = ser["upper_wick"]
    lower_wick = ser["lower_wick"]
    bar_range = ser["bar_range"]
    body_abs = ser["body_abs"]
    close_pos = ser["close_pos"]
    b1_raw_bar = ser["b1_raw_bar"]
    b2_raw_bar = ser["b2_raw_bar"]

    c_t = max(float(c[idx]), EPS)
    w_t = max(float(white[idx]), EPS)
    y_t = float(yellow[idx]) if np.isfinite(yellow[idx]) and yellow[idx] > EPS else w_t

    # --- 16-channel causal sequence tensor ---
    sl_c = c[s0:s1]
    sl_o = o[s0:s1]
    sl_atr = atr14[s0:s1]
    sl_w = np.maximum(white[s0:s1], EPS)
    sl_y = np.where(np.isfinite(yellow[s0:s1]) & (yellow[s0:s1] > EPS), yellow[s0:s1], sl_w)
    sign_body = np.where(sl_c >= sl_o, 1.0, -1.0)

    seq = np.empty((16, seq_len), dtype=np.float32)
    seq[0] = np.clip(np.log(np.maximum(sl_c, EPS) / c_t), -0.8, 0.8)
    seq[1] = np.clip(body_ret[s0:s1], -0.22, 0.22) * 5.0
    seq[2] = np.clip(day_ret[s0:s1], -0.22, 0.22) * 5.0
    seq[3] = np.clip(upper_wick[s0:s1] / sl_atr, 0.0, 4.0)
    seq[4] = np.clip(lower_wick[s0:s1] / sl_atr, 0.0, 4.0)
    seq[5] = np.clip(bar_range[s0:s1] / sl_atr, 0.0, 5.0)
    seq[6] = dlog_vol_1d[s0:s1]
    seq[7] = sign_body * dlog_vol_1d[s0:s1]
    seq[8] = vol_to_peak20[s0:s1]
    seq[9] = np.clip((sl_c - sl_w) / sl_w, -0.35, 0.50) * 5.0
    seq[10] = np.clip((sl_c - sl_y) / sl_y, -0.40, 0.70) * 3.0
    seq[11] = np.clip((sl_w - sl_y) / sl_y, -0.35, 0.50) * 5.0
    seq[12] = np.clip(kdj_j[s0:s1] / 100.0, -0.3, 1.3)
    seq[13] = np.clip(brick[s0:s1] / 50.0, 0.0, 3.0)
    seq[14] = np.clip(brick_delta[s0:s1] / 25.0, -2.5, 2.5)
    seq[15] = np.clip((rsl_long[s0:s1] - rsl_short[s0:s1]) / 100.0, -1.2, 1.2)

    # --- 48 explicit Zg geometric aesthetics & dirty-structure features ---
    geo = np.zeros(48, dtype=np.float32)

    # Dim 1: Trend & White/Yellow Dual-Line (0..9)
    white_gt_yellow = 1.0 if w_t > y_t else 0.0
    w_prev5 = max(float(white[max(0, idx - 5)]), EPS)
    y_prev10 = float(yellow[max(0, idx - 10)])
    y_prev10 = y_prev10 if (np.isfinite(y_prev10) and y_prev10 > EPS) else y_t
    white_slope_5d = float(np.clip((w_t / w_prev5 - 1.0) * 100.0, -25.0, 25.0))
    yellow_slope_10d = float(np.clip((y_t / y_prev10 - 1.0) * 100.0, -25.0, 25.0))
    wy_pinch_pct = float(np.clip((w_t - y_t) / y_t * 100.0, -30.0, 45.0))
    lin20_angle_deg, lin20_r2 = _linreg_20d(c[max(0, idx - 19) : idx + 1])
    llv60 = max(float(np.min(l[max(0, idx - 59) : idx + 1])), EPS)
    dist_60d_low_pct = float(np.clip((c_t / llv60 - 1.0) * 100.0, 0.0, 250.0))
    y_win20 = yellow[max(0, idx - 19) : idx + 1]
    c_win20 = c[max(0, idx - 19) : idx + 1]
    above_yellow_days_20d = float(np.mean(c_win20 >= np.where(np.isfinite(y_win20), y_win20, 0.0)))
    hhv_recent20 = float(np.max(h[max(0, idx - 19) : idx + 1]))
    hhv_prev20 = float(np.max(h[max(0, idx - 39) : max(1, idx - 19)]))
    llv_recent20 = float(np.min(l[max(0, idx - 19) : idx + 1]))
    llv_prev20 = float(np.min(l[max(0, idx - 39) : max(1, idx - 19)]))
    higher_high_20d = float(np.clip((hhv_recent20 / max(hhv_prev20, EPS) - 1.0) * 100.0, -30.0, 60.0))
    higher_low_20d = float(np.clip((llv_recent20 / max(llv_prev20, EPS) - 1.0) * 100.0, -30.0, 60.0))

    geo[0] = white_gt_yellow
    geo[1] = white_slope_5d
    geo[2] = yellow_slope_10d
    geo[3] = wy_pinch_pct
    geo[4] = lin20_angle_deg
    geo[5] = lin20_r2
    geo[6] = dist_60d_low_pct
    geo[7] = above_yellow_days_20d
    geo[8] = higher_high_20d
    geo[9] = higher_low_20d

    # Dim 2: N-Structure, Box Consolidation & Key-K (10..21)
    # Causal Wave-A (low in [idx-45..idx-6] -> peak in [low_pos+1..idx-1]) and Wave-B pullback to idx
    n_start = max(0, idx - 45)
    h_sub = h[n_start : idx + 1]
    l_sub = l[n_start : idx + 1]
    # Find causal Wave-A peak strictly before today (at least 1 bar before idx)
    if len(h_sub) >= 6:
        peak_rel = int(np.argmax(h_sub[:-1]))
        peak_val = float(h_sub[peak_rel])
        trough_rel = int(np.argmin(l_sub[: peak_rel + 1])) if peak_rel > 0 else 0
        trough_val = max(float(l_sub[trough_rel]), EPS)
        wave_a_ret = float(np.clip((peak_val / trough_val - 1.0) * 100.0, 0.0, 150.0))
        if peak_val > trough_val * 1.03:
            pull_low = float(np.min(l_sub[peak_rel:]))
            retrace = (peak_val - pull_low) / max(peak_val - trough_val, EPS)
            n_wave_b_retrace = float(np.clip(retrace, 0.0, 1.5))
            n_low_hold_margin = float(np.clip((pull_low / trough_val - 1.0) * 100.0, -25.0, 60.0))
        else:
            n_wave_b_retrace = 1.0
            n_low_hold_margin = 0.0
    else:
        wave_a_ret = 0.0
        n_wave_b_retrace = 1.0
        n_low_hold_margin = 0.0

    # Key-K / Bottom Violent-K within trailing 25 trading days (excluding today for pullback hold)
    kk_look_start = max(1, idx - 25)
    kk_idx = -1
    for j in range(idx - 1, kk_look_start - 1, -1):
        if day_ret[j] >= 0.05 and c[j] > o[j] and r_vol_1d[j] >= 1.45 and close_pos[j] >= 0.60:
            kk_idx = j
            break
    if kk_idx >= 0:
        days_since_key_k = float(idx - kk_idx)
        hold_above_kk_open = float(np.clip((c_t / max(float(o[kk_idx]), EPS) - 1.0) * 100.0, -25.0, 40.0))
        hold_above_kk_low = float(np.clip((float(l[idx]) / max(float(l[kk_idx]), EPS) - 1.0) * 100.0, -25.0, 40.0))
    else:
        days_since_key_k = 30.0
        hold_above_kk_open = -10.0
        hold_above_kk_low = -10.0

    # 15-day box tightness (prior 15 bars [idx-15..idx-1]) & today breakout ratio
    b_s = max(0, idx - 15)
    b_e = idx
    if b_e > b_s + 3:
        box_hi = float(np.max(h[b_s:b_e]))
        box_lo = max(float(np.min(l[b_s:b_e])), EPS)
        box15_width_pct = float(np.clip((box_hi / box_lo - 1.0) * 100.0, 0.0, 80.0))
        box15_breakout_ratio = float(np.clip((c_t - box_hi) / max(box_hi - box_lo, EPS), -1.5, 2.0))
    else:
        box15_width_pct = 30.0
        box15_breakout_ratio = 0.0

    # B1 candidate zone in previous 1..8 bars & retrospective best B1 anchor offset (for B2!)
    best_b1_offset = 0
    best_b1_score_local = -1e9
    b1_zone_cnt = 0
    for off in range(1, min(9, idx + 1)):
        j = idx - off
        if b1_raw_bar[j]:
            b1_zone_cnt += 1
            # Prefer extreme day-over-day shrink + low J + small body near white/yellow
            loc_sc = (
                -1.2 * float(dlog_vol_1d[j])
                - 1.0 * float(vol_to_peak20[j])
                - 0.015 * float(kdj_j[j])
                - 0.5 * abs(float(day_ret[j])) * 100.0
            )
            if loc_sc > best_b1_score_local:
                best_b1_score_local = loc_sc
                best_b1_offset = off
    b1_zone_exists_prev8d = 1.0 if b1_zone_cnt > 0 else 0.0

    # B2 anchor in previous 1..3 bars (for B3 extension!)
    anchor_b2_offset = 0
    for off in range(1, min(4, idx + 1)):
        j = idx - off
        if b2_raw_bar[j]:
            anchor_b2_offset = off
            break
    b2_exists_prev3d = 1.0 if anchor_b2_offset > 0 else 0.0
    if anchor_b2_offset > 0:
        j_b2 = idx - anchor_b2_offset
        b2_mid = 0.5 * (float(o[j_b2]) + float(c[j_b2]))
        b2_body = max(float(c[j_b2]) - float(o[j_b2]), EPS)
        b3_hold_b2_mid_ratio = float(np.clip((c_t - b2_mid) / b2_body, -2.0, 2.0))
        b3_vol_to_b2 = float(np.clip(float(v[idx]) / max(float(v[j_b2]), EPS), 0.05, 3.0))
    else:
        b3_hold_b2_mid_ratio = -2.0
        b3_vol_to_b2 = 2.0

    geo[10] = wave_a_ret
    geo[11] = n_wave_b_retrace
    geo[12] = n_low_hold_margin
    geo[13] = days_since_key_k
    geo[14] = hold_above_kk_open
    geo[15] = hold_above_kk_low
    geo[16] = box15_width_pct
    geo[17] = box15_breakout_ratio
    geo[18] = b1_zone_exists_prev8d
    geo[19] = float(best_b1_offset)
    geo[20] = b2_exists_prev3d
    geo[21] = b3_hold_b2_mid_ratio

    # Dim 3: Day-over-Day Volume Breath & Red-Fat Green-Thin (22..31, strictly V[t]/V[t-1])
    rv_t = float(r_vol_1d[idx])
    rv_prev = float(r_vol_1d[idx - 1]) if idx >= 1 else 1.0
    consec_shrink = 0
    for k in range(idx, max(0, idx - 8), -1):
        if v[k] < v[k - 1]:
            consec_shrink += 1
        else:
            break
    v2p_t = float(vol_to_peak20[idx])

    w20_s = max(0, idx - 19)
    w20_c = c[w20_s : idx + 1]
    w20_o = o[w20_s : idx + 1]
    w20_v = v[w20_s : idx + 1]
    w20_b = np.abs(w20_c - w20_o) / np.maximum(ser["prev_c"][w20_s : idx + 1], EPS)
    is_red20 = w20_c > w20_o
    is_grn20 = w20_c < w20_o
    red_v_avg = float(np.mean(w20_v[is_red20])) if np.any(is_red20) else 0.0
    grn_v_avg = float(np.mean(w20_v[is_grn20])) if np.any(is_grn20) else 0.0
    red_green_vol_ratio = float(np.clip(red_v_avg / max(grn_v_avg, EPS), 0.2, 5.0)) if grn_v_avg > EPS else 1.5
    red_b_avg = float(np.mean(w20_b[is_red20])) if np.any(is_red20) else 0.0
    grn_b_avg = float(np.mean(w20_b[is_grn20])) if np.any(is_grn20) else 0.0
    red_green_body_ratio = float(np.clip(red_b_avg / max(grn_b_avg, EPS), 0.2, 5.0)) if grn_b_avg > EPS else 1.5

    # Average day-over-day log volume change on recent down/pullback days (last 10 bars)
    w10_s = max(1, idx - 9)
    dn_mask10 = day_ret[w10_s : idx + 1] <= 0.002
    pb_dlog_v = float(np.mean(dlog_vol_1d[w10_s : idx + 1][dn_mask10])) if np.any(dn_mask10) else 0.0

    geo[22] = rv_t
    geo[23] = rv_prev
    geo[24] = float(consec_shrink)
    geo[25] = v2p_t
    geo[26] = red_green_vol_ratio
    geo[27] = red_green_body_ratio
    geo[28] = pb_dlog_v
    geo[29] = rv_t if (day_ret[idx] >= 0.03 and c[idx] > o[idx]) else 0.0
    geo[30] = rv_t if anchor_b2_offset > 0 else 2.0
    geo[31] = b3_vol_to_b2

    # Dim 4: Candle Cleanness, Brick Momentum & Single-Needle Precision (32..39)
    body_to_range_t = float(np.clip(body_abs[idx] / bar_range[idx], 0.0, 1.0))
    close_pos_t = float(close_pos[idx])

    # Brick green-to-red flip & prev green run length / ratio
    is_red_t = bool(brick_is_red[idx])
    was_grn_prev = bool(brick_is_green[idx - 1]) if idx >= 1 else False
    brick_first_red = 1.0 if (is_red_t and (was_grn_prev or brick[idx - 1] <= 1e-6)) else 0.0
    prev_grn_run = 0
    prev_grn_max_drop = 0.0
    if idx >= 1:
        k = idx - 1
        while k >= 1 and (brick_is_green[k] or brick[k] <= 1e-6) and prev_grn_run < 15:
            prev_grn_run += 1
            prev_grn_max_drop = max(prev_grn_max_drop, float(max(brick[k - 1] - brick[k], 0.0)))
            k -= 1
    if is_red_t and prev_grn_max_drop > 1e-3:
        brick_red_to_prev_grn = float(np.clip(float(brick_delta[idx]) / prev_grn_max_drop, 0.0, 4.0))
    elif is_red_t and brick_first_red > 0.5:
        brick_red_to_prev_grn = float(np.clip(float(brick[idx]) / 12.0, 0.0, 4.0))
    else:
        brick_red_to_prev_grn = 0.0

    rsl_s_t = float(rsl_short[idx])
    rsl_l_t = float(rsl_long[idx])
    needle_lw_rec = float(np.clip(lower_wick[idx] / bar_range[idx], 0.0, 1.0)) if float(l[idx]) <= w_t * 1.03 else 0.0

    geo[32] = body_to_range_t
    geo[33] = close_pos_t
    geo[34] = brick_first_red
    geo[35] = brick_red_to_prev_grn
    geo[36] = float(prev_grn_run)
    geo[37] = rsl_s_t
    geo[38] = rsl_l_t
    geo[39] = needle_lw_rec

    # Dim 5: Dirty Structure & Distribution Traps (40..47, higher = uglier/more dangerous)
    w15_s = max(0, idx - 14)
    w15_wick = (upper_wick[w15_s : idx + 1] + lower_wick[w15_s : idx + 1]) / bar_range[w15_s : idx + 1]
    w15_up_wick = upper_wick[w15_s : idx + 1] / bar_range[w15_s : idx + 1]
    centipede_density = float(np.mean((w15_wick >= 0.65) | (w15_up_wick >= 0.48)))

    w20_hi = float(np.max(h[w20_s : idx + 1]))
    w20_lo = max(float(np.min(l[w20_s : idx + 1])), EPS)
    w20_amp = (w20_hi / w20_lo - 1.0) * 100.0
    dead_fish_flag = 1.0 if (w20_amp < 7.0 and np.mean(np.abs(day_ret[w20_s : idx + 1])) < 0.008) else 0.0

    # 3/4 Yin volume in last 5 bars
    w5_s = max(0, idx - 4)
    yin_34_5d = float(
        np.any(
            (c[w5_s : idx + 1] < o[w5_s : idx + 1])
            & (day_ret[w5_s : idx + 1] <= -0.015)
            & (vol_to_peak20[w5_s : idx + 1] >= 0.75)
        )
    )

    # S1 Big Green Hat / Distribution Spike within 20d (high position + V[k]/V[k-1] >= 1.35 + heavy down or long upper shadow)
    s1_flag = 0.0
    heavy_yin_cnt = 0
    for k in range(w20_s, idx + 1):
        llv_k = max(float(np.min(l[max(0, k - 40) : k + 1])), EPS)
        high_pos = (float(h[k]) / llv_k - 1.0) >= 0.25
        heavy_yin = (
            (c[k] < o[k])
            and (day_ret[k] <= -0.04 or body_ret[k] <= -0.045)
            and (r_vol_1d[k] >= 1.35 or vol_to_peak20[k] >= 0.90)
        )
        tall_hat = (
            (upper_wick[k] / bar_range[k] >= 0.52)
            and (bar_range[k] / max(float(ser["prev_c"][k]), EPS) >= 0.065)
            and (r_vol_1d[k] >= 1.45)
            and (c[k] <= o[k] * 1.01)
        )
        if high_pos and (heavy_yin or tall_hat):
            s1_flag = 1.0
        if heavy_yin:
            heavy_yin_cnt += 1
    double_top_heavy_yin = 1.0 if heavy_yin_cnt >= 2 else 0.0
    green_fat_red_thin = 1.0 if (red_green_vol_ratio < 0.85 and red_green_body_ratio < 0.90) else 0.0

    # Symmetric falling knife: 3+ down bars in last 5d, close below white & yellow, slope negative
    dn5_cnt = int(np.sum(day_ret[w5_s : idx + 1] < -0.01))
    sym_knife = 1.0 if (dn5_cnt >= 3 and c_t < w_t * 0.97 and c_t < y_t * 0.97 and white_slope_5d < -1.0) else 0.0

    # Pit-rim volume kill in last 10 bars
    pit_kill = 0.0
    if kk_idx >= 0:
        w10_k = max(kk_idx + 1, idx - 9)
        for k in range(w10_k, idx + 1):
            if c[k] < l[kk_idx] * 0.99 and r_vol_1d[k] >= 1.25 and c[k] < o[k]:
                pit_kill = 1.0
                break
    if n_low_hold_margin < -2.0 and day_ret[idx] < -0.02 and rv_t >= 1.2:
        pit_kill = 1.0

    geo[40] = centipede_density
    geo[41] = dead_fish_flag
    geo[42] = yin_34_5d
    geo[43] = s1_flag
    geo[44] = double_top_heavy_yin
    geo[45] = green_fat_red_thin
    geo[46] = sym_knife
    geo[47] = pit_kill

    # Optional 22-dim causal macro + weekly Zg + RS context (attached when dates provided & warmed up)
    macro_vec: Optional[np.ndarray] = None
    has_macro = False
    if "macro_mat" in ser and "has_macro_mask" in ser:
        if idx < len(ser["has_macro_mask"]) and bool(ser["has_macro_mask"][idx]):
            macro_vec = ser["macro_mat"][idx].astype(np.float32, copy=True)
            has_macro = True

    # Strategy structural gates & interpretable metadata
    gates, brick_sub_style, resonance_tags, dirty_flags = evaluate_strategy_gates(
        ser, geo, idx, macro=macro_vec
    )
    dims_5d = compute_5d_aesthetics(geo)

    meta = {
        "gates": gates,
        "brick_sub_style": brick_sub_style,
        "resonance_tags": resonance_tags,
        "dirty_flags": dirty_flags,
        "dims_5d": dims_5d,
        "confirmed_b1_offset": best_b1_offset if gates["B2"] else 0,
        "anchor_b2_offset": anchor_b2_offset if gates["B3"] else 0,
        "r_vol_1d": rv_t,
        "macro": macro_vec,
        "has_macro": has_macro,
    }
    return seq, geo, meta


def extract_window_geo_macro(
    ser: Dict[str, np.ndarray],
    idx: int,
    seq_len: int = SEQ_LEN,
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
        macro[13] = 1.0
        macro[15] = 1.0
        macro[20] = 0.5
    return seq, geo, macro, meta


def evaluate_strategy_gates(
    ser: Dict[str, np.ndarray],
    geo: np.ndarray,
    idx: int,
    macro: Optional[np.ndarray] = None,
) -> Tuple[Dict[str, bool], str, List[str], List[str]]:
    """Independent structural gates for each of the 5 strategy rulers + resonance tags."""
    c_t = float(ser["c"][idx])
    o_t = float(ser["o"][idx])
    day_r = float(ser["day_ret"][idx])
    amp = float(ser["amp_pct"][idx])
    rv = float(ser["r_vol_1d"][idx])
    v2p = float(ser["vol_to_peak20"][idx])
    j_t = float(ser["kdj_j"][idx])
    w_t = float(ser["white"][idx])
    y_t = float(ser["yellow"][idx]) if np.isfinite(ser["yellow"][idx]) else w_t
    close_pos = float(ser["close_pos"][idx])
    brick_red = bool(ser["brick_is_red"][idx])
    brick_first_red = geo[34] > 0.5
    brick_ratio = float(geo[35])
    rsl_s = float(geo[37])
    rsl_l = float(geo[38])

    white_gt_yellow = geo[0] > 0.5
    lin_ang = float(geo[4])
    lin_r2 = float(geo[5])
    dist_60l = float(geo[6])
    box_w = float(geo[16])
    n_ret = float(geo[10])
    n_retrace = float(geo[11])
    b1_prev8 = geo[18] > 0.5
    b2_prev3 = geo[20] > 0.5
    b3_mid = float(geo[21])
    b3_v2b2 = float(geo[31])

    # 1. B1 Perfect Candidate Zone Gate (strictly <= t causal)
    gate_b1 = (
        (white_gt_yellow or (c_t >= y_t * 0.98))
        and (c_t >= y_t * 0.96)
        and (j_t <= 32.0)
        and (-0.038 <= day_r <= 0.032)
        and (amp <= 7.8)
        and ((rv <= 0.95) or (rv <= 1.02 and v2p <= 0.35))
        and (geo[43] < 0.5)  # no S1 big green hat
        and (geo[46] < 0.5)  # not falling knife
    )

    # 2. B2 Confirmation Bullish Bar Gate (day-over-day expansion V[t]/V[t-1] >= 1.22 + bull trend)
    gate_b2 = (
        ((day_r >= 0.036) or (b1_prev8 and day_r >= 0.032))
        and (c_t > o_t)
        and (rv >= 1.22)
        and (close_pos >= 0.58)
        and (j_t <= 85.0)
        and (white_gt_yellow or (c_t >= y_t * 0.99 and geo[1] >= -0.5))
        and (c_t >= w_t * 0.99)
        and (b1_prev8 or (geo[13] <= 20.0) or (box_w <= 18.0))
    )

    # 3. B3 Extension Small Shrinking-Volume Candle after B2
    gate_b3 = (
        b2_prev3
        and white_gt_yellow
        and (rv <= 0.92)
        and (b3_v2b2 <= 0.85)
        and (amp <= 5.5)
        and (abs(day_r) <= 0.030)
        and (abs(float(ser["body_ret"][idx])) <= 0.030)
        and (b3_mid >= -0.35)
    )

    # 4. Brick Chart 3 Canonical Patterns Gate (strict green->red / small-brick big-red, bull trend, non-overbought)
    prev_brick_val = float(ser["brick"][idx - 1]) if idx >= 1 else 0.0
    brick_small_to_big = (prev_brick_val <= 15.0) and (float(ser["brick_delta"][idx]) >= 8.0)
    gate_brick = (
        brick_red
        and (brick_first_red or (geo[36] >= 1.0 and brick_ratio >= 0.60) or brick_small_to_big)
        and (white_gt_yellow or (c_t >= y_t * 0.99 and geo[1] > -0.5))
        and (j_t <= 88.0)
        and (c_t >= y_t * 0.98)
        and (day_r >= -0.005)
    )
    brick_sub_style = ""
    if gate_brick:
        if box_w <= 15.0 and geo[17] >= -0.15:
            brick_sub_style = "横盘起跳砖"
        elif n_ret >= 12.0 and (0.20 <= n_retrace <= 0.85):
            brick_sub_style = "N型起跳砖"
        elif white_gt_yellow and geo[7] >= 0.70:
            brick_sub_style = "波段延续反包砖"
        else:
            brick_sub_style = "绿转红起跳砖"

    # 5. Single Needle (Main Uptrend Pullback) Gate (admits intraday lower-wick recovery, blocks panic dumps)
    lw_ratio = float(np.clip(ser["lower_wick"][idx] / ser["bar_range"][idx], 0.0, 1.0))
    gate_needle = (
        white_gt_yellow
        and (rsl_l >= 72.0)
        and ((rsl_s <= 40.0) or (rsl_s <= 68.0 and lw_ratio >= 0.35 and float(ser["l"][idx]) <= w_t * 1.06))
        and (rv <= 1.35)
        and (day_r >= -0.055)
        and (lin_ang >= 10.0)
        and (lin_r2 >= 0.35)
        and (dist_60l <= 115.0)
        and (c_t >= y_t * 0.99)
        and (geo[43] < 0.5 and geo[44] < 0.5)
    )

    # V2 Macro / Weekly / RS Causal Guards (active ONLY when 22-dim macro is available)
    if macro is not None and len(macro) >= 22:
        m_dist250_log = float(macro[1])
        m_box120_w = float(macro[3])
        m_box120_brk = float(macro[4])
        m_wk_bull = float(macro[7]) > 0.5
        m_wk_wy_sp = float(macro[8])
        m_wk_w_slp = float(macro[9])
        m_wk_c2w = float(macro[11])
        m_wk_j = float(macro[12])
        m_wk_dlogv = float(macro[14])
        m_wk_rg = float(macro[15])
        m_rs20 = float(macro[16])
        m_rs60 = float(macro[17])
        m_rs_pos60 = float(macro[20])

        # Climax-Top Veto for B1 / BRICK (blocks >3x off 1y low + weekly J overheated + stretched spread)
        climax_top = (m_dist250_log > 1.10) and (m_wk_j > 0.95) and (m_wk_wy_sp > 35.0)
        if climax_top:
            gate_b1 = False
            gate_brick = False

        # B3 Weak-Market Relay Filter
        if gate_b3:
            if not ((m_rs20 >= -3.0 or m_wk_bull) and (m_wk_rg >= 0.75)):
                gate_b3 = False

        # NEEDLE Causal Macro/RS/Key-K Surgery
        if gate_needle:
            rs_leader = (m_rs20 > 0.0) or (m_rs60 >= 5.0 and m_rs_pos60 >= 0.55)
            spine_hold = ((geo[13] <= 25.0) and (geo[14] >= -1.0)) or (m_wk_bull and m_wk_c2w >= -3.0)
            alt_ok = (m_dist250_log <= 1.25) and (m_wk_wy_sp <= 40.0)
            if not (rs_leader and spine_hold and alt_ok):
                gate_needle = False

    gates = {
        "B1": bool(gate_b1),
        "B2": bool(gate_b2),
        "B3": bool(gate_b3),
        "BRICK": bool(gate_brick),
        "NEEDLE": bool(gate_needle),
    }

    # Explicit Resonance Layer (Brick can resonate with either B1 or B2, plus B1->B2 / B2->B3 chains)
    resonance_tags: List[str] = []
    if gate_b1 and (gate_brick or (geo[36] >= 2 and float(ser["brick"][idx]) <= 5.0)):
        resonance_tags.append("B1×砖型图共振")
    if gate_b2 and gate_brick:
        resonance_tags.append("B2×砖型图共振")
    if gate_b3 and brick_red and (j_t <= 88.0):
        resonance_tags.append("B3×红砖延续")
    if gate_b2 and b1_prev8:
        resonance_tags.append("B1→B2确认链")
    if gate_b3 and b2_prev3:
        resonance_tags.append("B2→B3中继链")
    if macro is not None and len(macro) >= 22:
        if float(macro[3]) <= 35.0 and float(macro[4]) >= -0.05 and float(macro[1]) <= 0.55:
            resonance_tags.append("低位120日箱体突破")
        if float(macro[7]) > 0.5 and float(macro[9]) > 0.0 and float(macro[15]) >= 1.05:
            resonance_tags.append("周线双线共振")
        if float(macro[7]) > 0.5 and float(macro[12]) <= 0.35 and float(macro[14]) <= 0.0:
            resonance_tags.append("周线B1底共振")
        if float(macro[17]) >= 8.0 and float(macro[20]) >= 0.70:
            resonance_tags.append("强RS领涨共振")

    # Dirty / Trap human-readable flags
    dirty_flags: List[str] = []
    if geo[40] >= 0.45:
        dirty_flags.append("蜈蚣毛刺")
    if geo[41] >= 0.5:
        dirty_flags.append("死鱼盘")
    if geo[42] >= 0.5:
        dirty_flags.append("3/4阴量")
    if geo[43] >= 0.5:
        dirty_flags.append("S1大绿帽冷却")
    if geo[44] >= 0.5:
        dirty_flags.append("双头巨阴")
    if geo[45] >= 0.5:
        dirty_flags.append("绿肥红瘦")
    if geo[46] >= 0.5:
        dirty_flags.append("对称下跌飞刀")
    if geo[47] >= 0.5:
        dirty_flags.append("放量破坑沿")
    if macro is not None and len(macro) >= 22:
        if float(macro[1]) > 0.95 and float(macro[15]) < 0.85:
            dirty_flags.append("高位周线钝化")

    return gates, brick_sub_style, resonance_tags, dirty_flags


def compute_5d_aesthetics(geo: np.ndarray) -> Dict[str, float]:
    """Compute interpretable 0..100 5-dimension pure price-volume aesthetic breakdown."""
    # 1. 趋势双线
    d1 = 45.0
    d1 += 20.0 if geo[0] > 0.5 else -15.0
    d1 += float(np.clip(geo[1] * 2.5, -15.0, 15.0))
    d1 += float(np.clip(geo[5] * 20.0, 0.0, 20.0))
    d1 -= 15.0 if geo[6] > 95.0 else 0.0

    # 2. N型与关键位
    d2 = 40.0
    if geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72:
        d2 += 25.0
    if geo[12] >= 0.0:
        d2 += float(np.clip(geo[12] * 1.2, 0.0, 15.0))
    else:
        d2 -= 20.0
    if geo[13] <= 20.0 and geo[15] >= -1.0:
        d2 += 15.0
    if geo[16] <= 14.0:
        d2 += 10.0

    # 3. 逐日量能呼吸 (strictly V[t]/V[t-1] & red-fat green-thin)
    d3 = 45.0
    d3 += float(np.clip((geo[26] - 1.0) * 28.0, -25.0, 30.0))
    d3 += float(np.clip((geo[27] - 1.0) * 18.0, -15.0, 20.0))
    d3 += float(np.clip(-geo[28] * 18.0, -15.0, 15.0))

    # 4. K线干净度
    d4 = 50.0
    d4 += float(np.clip(geo[33] * 20.0, 0.0, 20.0))
    d4 += 15.0 if geo[34] > 0.5 else 0.0
    d4 -= float(np.clip(geo[40] * 60.0, 0.0, 40.0))

    # 5. 无出货瑕疵
    d5 = 100.0
    d5 -= 30.0 * float(geo[43])
    d5 -= 20.0 * float(geo[42])
    d5 -= 20.0 * float(geo[44])
    d5 -= 18.0 * float(geo[45])
    d5 -= 25.0 * float(geo[46])
    d5 -= 25.0 * float(geo[47])
    d5 -= 15.0 * float(geo[41])
    d5 -= float(np.clip(geo[40] * 30.0, 0.0, 20.0))

    return {
        "趋势双线": round(float(np.clip(d1, 0.0, 100.0)), 1),
        "N型关键位": round(float(np.clip(d2, 0.0, 100.0)), 1),
        "逐日量能呼吸": round(float(np.clip(d3, 0.0, 100.0)), 1),
        "K线干净度": round(float(np.clip(d4, 0.0, 100.0)), 1),
        "无出货瑕疵": round(float(np.clip(d5, 0.0, 100.0)), 1),
    }


def strategy_rule_prior_score(
    ser: Dict[str, np.ndarray],
    geo: np.ndarray,
    idx: int,
    strategy: str,
    macro: Optional[np.ndarray] = None,
) -> float:
    """Pure price-volume strategy-specific structural prior score in [0, 100].

    Used for: (a) Stage B MIL bag soft-prior alignment, (b) Stage D rule baseline ablation,
    and (c) fallback interpretability. Strictly strategy-specific (5 different rulers!).
    """
    rv = float(ser["r_vol_1d"][idx])
    v2p = float(ser["vol_to_peak20"][idx])
    day_r = float(ser["day_ret"][idx])
    amp = float(ser["amp_pct"][idx])
    j_t = float(ser["kdj_j"][idx])
    close_pos = float(ser["close_pos"][idx])
    dirty_pen = (
        28.0 * float(geo[43])
        + 22.0 * float(geo[47])
        + 20.0 * float(geo[46])
        + 16.0 * float(geo[44])
        + 14.0 * float(geo[42])
        + 12.0 * float(geo[45])
        + 15.0 * float(geo[41])
        + float(np.clip(geo[40] * 30.0, 0.0, 20.0))
    )

    if strategy == "B1":
        sc = 25.0
        sc += 18.0 if geo[0] > 0.5 else 0.0
        sc += float(np.clip((1.0 - rv) * 35.0, -15.0, 20.0))  # rewards V[t] < V[t-1]
        sc += float(np.clip((0.55 - v2p) * 35.0, -10.0, 18.0))  # rewards 1/3..1/6 peak shrink
        sc += float(np.clip((25.0 - j_t) * 0.7, -15.0, 18.0))
        sc += 10.0 if (-0.022 <= day_r <= 0.020 and amp <= 5.5) else 0.0
        sc += 10.0 if (geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.72 and geo[12] >= 0.0) else 0.0
        sc += 8.0 if (geo[13] <= 20.0 and geo[15] >= -1.0) else 0.0
        sc += float(np.clip((geo[26] - 1.0) * 12.0, -10.0, 10.0))
        return float(np.clip(sc - dirty_pen, 0.0, 100.0))

    if strategy == "B2":
        sc = 20.0
        sc += 15.0 if geo[18] > 0.5 else 0.0  # follows B1 zone
        sc += float(np.clip((rv - 1.0) * 24.0, -20.0, 26.0))  # rewards V[t]/V[t-1] expansion
        sc += float(np.clip(day_r * 350.0, -20.0, 24.0))
        sc += float(np.clip((close_pos - 0.5) * 32.0, -15.0, 16.0))
        sc += 10.0 if (j_t <= 65.0) else -10.0
        sc += 8.0 if geo[0] > 0.5 else 0.0
        sc += 8.0 if geo[34] > 0.5 else 0.0  # brick resonance bonus
        return float(np.clip(sc - dirty_pen, 0.0, 100.0))

    if strategy == "B3":
        if geo[20] < 0.5:
            return 0.0
        sc = 30.0
        sc += float(np.clip((1.0 - rv) * 45.0, -20.0, 22.0))  # day-over-day shrink after B2
        sc += float(np.clip((0.85 - geo[31]) * 40.0, -15.0, 20.0))  # shrink vs B2 vol
        sc += 15.0 if (amp <= 4.5 and abs(float(ser["body_ret"][idx])) <= 0.025) else -10.0
        sc += float(np.clip((geo[21] + 0.2) * 22.0, -18.0, 18.0))  # hold above B2 mid
        sc += 8.0 if geo[0] > 0.5 else 0.0
        return float(np.clip(sc - dirty_pen, 0.0, 100.0))

    if strategy == "BRICK":
        if not bool(ser["brick_is_red"][idx]):
            return 0.0
        sc = 25.0
        sc += 22.0 if geo[34] > 0.5 else 8.0  # green-to-red flip
        sc += float(np.clip(geo[35] * 22.0, 0.0, 22.0))  # >= 2/3 green bar reversal
        sc += 12.0 if geo[0] > 0.5 else 0.0
        if geo[16] <= 14.0:
            sc += 14.0  # tight box jump
        elif geo[10] >= 12.0 and 0.25 <= geo[11] <= 0.78:
            sc += 14.0  # N-type jump
        sc += float(np.clip((geo[26] - 1.0) * 14.0, -10.0, 12.0))
        return float(np.clip(sc - dirty_pen, 0.0, 100.0))

    if strategy == "NEEDLE":
        sc = 15.0
        sc += 18.0 if geo[0] > 0.5 else -15.0
        sc += 22.0 if (15.0 <= geo[4] <= 55.0 and geo[5] >= 0.50) else (10.0 if (geo[4] >= 10.0 and geo[5] >= 0.35) else -10.0)
        sc += 18.0 if geo[38] >= 80.0 else 0.0
        sc += 18.0 if geo[37] <= 30.0 else (8.0 if geo[37] <= 40.0 else -10.0)
        sc += float(np.clip((1.15 - rv) * 22.0, -12.0, 14.0))  # washout not exploding volume
        sc += 10.0 if geo[39] >= 0.30 else 0.0  # lower shadow recovery
        sc -= 25.0 if geo[6] > 100.0 else 0.0
        if macro is not None and len(macro) >= 22:
            if geo[14] >= 2.0 and geo[13] <= 25.0:
                sc += 8.0
            if float(macro[17]) > 0.0:
                sc += float(np.clip(float(macro[17]) * 0.25, 0.0, 8.0))
            if float(macro[21]) > 0.0:
                sc += float(np.clip(float(macro[21]) * 1.2, 0.0, 5.0))
            if float(macro[1]) > 1.0 and float(macro[12]) > 0.95:
                sc -= 18.0
        return float(np.clip(sc - dirty_pen, 0.0, 100.0))

    raise ValueError(f"Unknown strategy: {strategy}")
