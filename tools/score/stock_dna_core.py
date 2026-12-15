# -*- coding: utf-8 -*-
"""stock_dna_core.py — Pure-NumPy Strictly-Causal Stock-DNA R3 Engine.

Zero DB / file / network / threading / pandas imports.
Ported verbatim from scripts/sandbox/20261212_dna_adv_stage0_residual.py and
20261212_dna_stage0_panel.py with IS-frozen scalers (20261212_dna_adv_meta.json).

Strictly causal: every output at bar t uses ONLY bars [0..t]. Forward outcomes
(A-kill, fake breakout, volume-surge top) are placed at realization date r = s + 5
before rolling summation over [t-W+1..t].
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

DNA_VER = "r3_v1"

R1_FEATS: Tuple[str, ...] = (
    "idio_fade_rate_250",
    "idio_fade_giveback_250",
    "idio_a_kill_rate_250",
    "idio_vol_top_rate_250",
    "idio_fake_brk20_rate_250",
    "idio_t_friction_250",
    "idio_fake_yin_rate_250",
    "dna_sector_decouple_120",
)

# Frozen In-Sample (<=2024) robust scalers from 20261212_dna_adv_meta.json
R1_SCALER_IS: Dict[str, Dict[str, float]] = {
    "idio_fade_rate_250": {"med": 0.117021, "scale": 0.055497, "clip": 3.0},
    "idio_fade_giveback_250": {"med": 0.005928, "scale": 0.003778, "clip": 3.0},
    "idio_a_kill_rate_250": {"med": 0.242857, "scale": 0.103493, "clip": 3.0},
    "idio_vol_top_rate_250": {"med": 0.590909, "scale": 0.138994, "clip": 3.0},
    "idio_fake_brk20_rate_250": {"med": 0.291667, "scale": 0.123550, "clip": 3.0},
    "idio_t_friction_250": {"med": -0.009675, "scale": 0.206422, "clip": 3.0},
    "idio_fake_yin_rate_250": {"med": 0.030568, "scale": 0.023722, "clip": 3.0},
    "dna_sector_decouple_120": {"med": 0.557617, "scale": 0.222064, "clip": 3.0},
}


# ---------------------------------------------------------------------------
# Strictly-Causal Pure-NumPy Rolling Primitives
# ---------------------------------------------------------------------------

def _shift(a: np.ndarray, k: int = 1, fill: float = np.nan) -> np.ndarray:
    out = np.full_like(a, fill)
    if k > 0 and k < a.shape[0]:
        out[k:] = a[:-k]
    return out


def _shift_bool(a: np.ndarray, k: int = 1) -> np.ndarray:
    out = np.zeros_like(a, dtype=bool)
    if k > 0 and k < a.shape[0]:
        out[k:] = a[:-k]
    return out


def _nanmean_axis1(a: np.ndarray) -> np.ndarray:
    """Warning-free nanmean along axis=1 returning float32 (T,)."""
    fin = np.isfinite(a)
    cnt = np.sum(fin, axis=1)
    s = np.sum(np.where(fin, a, 0.0), axis=1, dtype=np.float64)
    out = np.full(a.shape[0], np.nan, dtype=np.float32)
    ok = cnt > 0
    out[ok] = (s[ok] / cnt[ok]).astype(np.float32)
    return out


def _roll_sum_cnt(a: np.ndarray, w: int) -> Tuple[np.ndarray, np.ndarray]:
    fin = np.isfinite(a)
    val = np.where(fin, a, 0.0).astype(np.float64)
    cs = np.cumsum(val, axis=0)
    cc = np.cumsum(fin.astype(np.int32), axis=0)
    rs = cs.copy()
    rc = cc.copy()
    if w < a.shape[0]:
        rs[w:] = cs[w:] - cs[:-w]
        rc[w:] = cc[w:] - cc[:-w]
    return rs, rc


def _roll_mean(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    rs, rc = _roll_sum_cnt(a, w)
    out = np.full(a.shape, np.nan, dtype=np.float32)
    ok = rc >= min_p
    out[ok] = (rs[ok] / rc[ok]).astype(np.float32)
    return out


def _roll_sum_bool(b: np.ndarray, w: int) -> np.ndarray:
    cs = np.cumsum(b.astype(np.int32), axis=0)
    rs = cs.copy()
    if w < b.shape[0]:
        rs[w:] = cs[w:] - cs[:-w]
    return rs


def _roll_max_2d(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    """Pure-NumPy strictly-causal 2D rolling max along axis=0 (matches pandas rolling.max)."""
    T, S = a.shape
    if T == 0:
        return np.empty((0, S), dtype=np.float32)
    fin = np.isfinite(a)
    cnt = _roll_sum_bool(fin, w)
    safe = np.where(fin, a, -np.inf).astype(np.float32)
    out = np.full((T, S), np.nan, dtype=np.float32)
    w_eff = min(w, T)
    if w_eff > 1:
        out[: w_eff - 1] = np.maximum.accumulate(safe[: w_eff - 1], axis=0)
    if T >= w_eff:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w_eff, axis=0)
        out[w_eff - 1 :] = np.max(sw, axis=2)
    out = np.where((cnt >= min_p) & np.isfinite(out), out, np.nan).astype(np.float32)
    return out


def _roll_min_2d(a: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    """Pure-NumPy strictly-causal 2D rolling min along axis=0 (matches pandas rolling.min)."""
    T, S = a.shape
    if T == 0:
        return np.empty((0, S), dtype=np.float32)
    fin = np.isfinite(a)
    cnt = _roll_sum_bool(fin, w)
    safe = np.where(fin, a, np.inf).astype(np.float32)
    out = np.full((T, S), np.nan, dtype=np.float32)
    w_eff = min(w, T)
    if w_eff > 1:
        out[: w_eff - 1] = np.minimum.accumulate(safe[: w_eff - 1], axis=0)
    if T >= w_eff:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w_eff, axis=0)
        out[w_eff - 1 :] = np.min(sw, axis=2)
    out = np.where((cnt >= min_p) & np.isfinite(out), out, np.nan).astype(np.float32)
    return out


def _roll_r2_2factor(
    y: np.ndarray, x1: np.ndarray, x2: np.ndarray, w: int, min_p: int = 25
) -> np.ndarray:
    """Strictly-causal rolling R^2 of y ~ 1 + x1 + x2 via vectorized cumulative sums."""
    ok = np.isfinite(y) & np.isfinite(x1) & np.isfinite(x2)
    yf = np.where(ok, y, 0.0).astype(np.float64)
    a1 = np.where(ok, x1, 0.0).astype(np.float64)
    a2 = np.where(ok, x2, 0.0).astype(np.float64)
    n = _roll_sum_bool(ok, w).astype(np.float64)

    def _rsum(arr: np.ndarray) -> np.ndarray:
        cs = np.cumsum(arr, axis=0)
        rs = cs.copy()
        if w < arr.shape[0]:
            rs[w:] = cs[w:] - cs[:-w]
        return rs

    sy = _rsum(yf)
    s1 = _rsum(a1)
    s2 = _rsum(a2)
    syy = _rsum(yf * yf)
    s11 = _rsum(a1 * a1)
    s22 = _rsum(a2 * a2)
    s12 = _rsum(a1 * a2)
    s1y = _rsum(a1 * yf)
    s2y = _rsum(a2 * yf)

    out = np.full(y.shape, np.nan, dtype=np.float32)
    valid = n >= min_p
    nv = n[valid]
    vyy = np.maximum(syy[valid] - sy[valid] ** 2 / nv, 0.0)
    v11 = np.maximum(s11[valid] - s1[valid] ** 2 / nv, 0.0)
    v22 = np.maximum(s22[valid] - s2[valid] ** 2 / nv, 0.0)
    v12 = s12[valid] - s1[valid] * s2[valid] / nv
    v1y = s1y[valid] - s1[valid] * sy[valid] / nv
    v2y = s2y[valid] - s2[valid] * sy[valid] / nv

    det = v11 * v22 - v12 * v12
    good = (vyy > 1e-12) & (det > 1e-16)
    b1 = np.where(good, (v22 * v1y - v12 * v2y) / np.maximum(det, 1e-16), 0.0)
    b2 = np.where(good, (-v12 * v1y + v11 * v2y) / np.maximum(det, 1e-16), 0.0)
    r2 = np.where(good, (b1 * v1y + b2 * v2y) / np.maximum(vyy, 1e-12), np.nan)
    fb = (~good) & (vyy > 1e-12) & (v11 > 1e-12)
    r2 = np.where(fb, (v1y ** 2) / np.maximum(v11 * vyy, 1e-12), r2)
    out[valid] = np.clip(r2, 0.0, 1.0).astype(np.float32)
    return out


def _loo_l2_mean(
    arr: np.ndarray,
    l2_id: np.ndarray,
    fallback_1d: np.ndarray,
    min_board: int = 3,
    min_loo: int = 2,
) -> np.ndarray:
    """Strictly-causal leave-one-out L2 peer cross-sectional mean per day (<= t)."""
    T, S = arr.shape
    out = np.broadcast_to(fallback_1d[:, None], (T, S)).astype(np.float32).copy()
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols) < min_board:
            continue
        sub = arr[:, cols]
        fin = np.isfinite(sub)
        s_sum = np.sum(np.where(fin, sub, 0.0), axis=1, keepdims=True, dtype=np.float64)
        s_cnt = np.sum(fin, axis=1, keepdims=True)
        loo_cnt = s_cnt - fin.astype(np.int32)
        loo_sum = s_sum - np.where(fin, sub, 0.0)
        ok = loo_cnt >= min_loo
        out[:, cols] = np.where(
            ok, loo_sum / np.maximum(loo_cnt, 1), fallback_1d[:, None]
        ).astype(np.float32)
    return out


def _cs_pct_rank_1d(arr: np.ndarray, mask: np.ndarray, avg_ties: bool = False) -> np.ndarray:
    """1D cross-sectional percentile rank (0..1) over mask."""
    S = arr.shape[0]
    out = np.full(S, np.nan, dtype=np.float32)
    m = mask & np.isfinite(arr)
    n = int(m.sum())
    if n < 2:
        return out
    x = arr[m].astype(np.float64)
    order = np.argsort(x, kind="mergesort")
    if not avg_ties:
        ranks = np.empty(n, dtype=np.float32)
        ranks[order] = (np.arange(n, dtype=np.float32) + 0.5) / float(n)
    else:
        xs = x[order]
        ranks_sorted = np.empty(n, dtype=np.float64)
        i = 0
        while i < n:
            j = i + 1
            while j < n and xs[j] == xs[i]:
                j += 1
            avg_r = 0.5 * (i + j - 1)
            ranks_sorted[i:j] = (avg_r + 0.5) / float(n)
            i = j
        ranks = np.empty(n, dtype=np.float32)
        ranks[order] = ranks_sorted.astype(np.float32)
    out[m] = ranks
    return out


def _within_l2_pct_rank_1d(
    arr: np.ndarray, mask: np.ndarray, l2_id: np.ndarray, fallback_pct: np.ndarray
) -> np.ndarray:
    """1D cross-sectional percentile rank strictly inside each stock's L2 board (fallback when <5 peers)."""
    out = fallback_pct.copy()
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols) < 5:
            continue
        sub_a = arr[cols]
        sub_m = mask[cols] & np.isfinite(sub_a)
        n = int(sub_m.sum())
        if n < 5:
            continue
        x = sub_a[sub_m]
        order = np.argsort(x, kind="mergesort")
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
    if not np.isfinite(fv):
        return None
    return round(fv, nd)


def compute_sec_vol_pct_last(
    ret1_clip: np.ndarray,
    l2_id: np.ndarray,
    mkt_ret1: np.ndarray,
    valid_stocks: np.ndarray,
    vol_win: int = 60,
    min_p: int = 20,
) -> np.ndarray:
    """L2 sector 60d rolling realized volatility cross-sectional pct rank at latest bar."""
    T, S = ret1_clip.shape
    t0 = max(0, T - vol_win)
    w_mkt = mkt_ret1[t0:T]
    mkt_fin = w_mkt[np.isfinite(w_mkt)]
    mkt_vol = float(np.std(mkt_fin, ddof=0)) if len(mkt_fin) >= min_p else np.nan

    sec_vol = np.full(S, mkt_vol, dtype=np.float32)
    for b in np.unique(l2_id[l2_id >= 0]):
        cols = np.flatnonzero(l2_id == b)
        if len(cols) == 0:
            continue
        sub_r = ret1_clip[t0:T, cols]
        sec_r = _nanmean_axis1(sub_r)
        fin = sec_r[np.isfinite(sec_r)]
        if len(fin) >= min_p:
            sec_vol[cols] = float(np.std(fin, ddof=0))
    return _cs_pct_rank_1d(sec_vol, valid_stocks, avg_ties=True)


# ---------------------------------------------------------------------------
# Main Strictly-Causal Entrypoint
# ---------------------------------------------------------------------------

def compute_dna_r3(
    O: np.ndarray,
    H: np.ndarray,
    L: np.ndarray,
    C: np.ndarray,
    V: np.ndarray,
    l2_id: np.ndarray,
    dates: Sequence[Any],
    codes: Sequence[str],
    valid_stocks: Optional[np.ndarray] = None,
    min_bars: int = 60,
    event_lookback: int = 260,
) -> Dict[str, Any]:
    """Compute strictly-causal Stock-DNA R3 summary, last-260d events, and daily mkt_ctx.

    Parameters
    ----------
    O, H, L, C, V : np.ndarray of shape (T, S)
        Strictly date-ascending qfq OHLCV panels.
    l2_id : np.ndarray of shape (S,)
        Integer L2 board id per stock (-1 for unmapped).
    dates : Sequence of length T
        Trading dates (YYYYMMDD or YYYY-MM-DD).
    codes : Sequence of length S
        6-digit stock codes.
    valid_stocks : Optional[np.ndarray] of shape (S,) bool
        Eligibility mask for cross-sectional ranking & output (default: valid_bar_count >= min_bars).
    min_bars : int
        Minimum valid bars required for a stock to receive a finite DNA score (default 60).
    event_lookback : int
        Trailing trading days to include in `events` and `mkt_ctx` (default 260).

    Returns
    -------
    dict with keys:
      - "summary": Dict[code6, Dict[str, Any]]
      - "events": Dict[code6, List[Dict[str, Any]]]
      - "mkt_ctx": Dict[str, List[Any]]
      - "ver": "r3_v1"
    """
    O = np.asarray(O, dtype=np.float32)
    H = np.asarray(H, dtype=np.float32)
    L = np.asarray(L, dtype=np.float32)
    C = np.asarray(C, dtype=np.float32)
    V = np.asarray(V, dtype=np.float32)
    l2_id = np.asarray(l2_id, dtype=np.int32)
    T, S = C.shape

    if T == 0 or S == 0:
        return {
            "summary": {},
            "events": {},
            "mkt_ctx": {
                "dates": [],
                "mkt_ret1": [],
                "mkt_ret5": [],
                "mkt_gb": [],
                "mkt_fade_share": [],
                "mkt_fy_share": [],
            },
            "ver": DNA_VER,
        }

    valid_bar = np.isfinite(C) & (C > 0.0)
    bar_counts = np.sum(valid_bar, axis=0)
    if valid_stocks is None:
        v_mask = bar_counts >= int(min_bars)
    else:
        v_mask = np.asarray(valid_stocks, dtype=bool) & (bar_counts >= int(min_bars))

    prev_C = _shift(C, 1, np.nan)
    ret1 = np.where((prev_C > 1e-6) & np.isfinite(C), C / prev_C - 1.0, np.nan).astype(np.float32)
    ret1_clip = np.clip(ret1, -0.22, 0.22)

    # Daily market & LOO L2 returns
    mkt_ret1 = _nanmean_axis1(ret1_clip)
    mkt_ret_2d = np.broadcast_to(mkt_ret1[:, None], (T, S))
    # For dna_sector_decouple_120 (matches stage0_panel.py: min_board=2, min_loo=1)
    l2_ret1_dec = _loo_l2_mean(ret1_clip, l2_id, mkt_ret1, min_board=2, min_loo=1)

    # 5d cumulative returns ending at realization date r (strictly <= r)
    c_m5 = _shift(C, 5, np.nan)
    ret5_at_r = np.where((c_m5 > 1e-6) & np.isfinite(C), C / c_m5 - 1.0, np.nan).astype(np.float32)
    ret5_clip = np.clip(ret5_at_r, -0.45, 0.65)
    mkt_ret5_at_r = _nanmean_axis1(ret5_clip)
    l2_ret5_at_r = _loo_l2_mean(ret5_clip, l2_id, mkt_ret5_at_r, min_board=3, min_loo=2)

    # Intraday spike, fade, giveback, fake-yin, T-friction
    ref_base = np.maximum(O, prev_C)
    hl = np.maximum(H - L, 1e-6)
    spike_day = (
        np.isfinite(H) & np.isfinite(ref_base) & (ref_base > 1e-6) & ((H / ref_base - 1.0) >= 0.025)
    )
    raw_fade_day = spike_day & (((H - C) / hl) >= 0.55)
    raw_gb_all = np.where(
        valid_bar & (prev_C > 1e-6),
        np.clip((H - C) / np.maximum(prev_C, 1e-6), 0.0, 0.30),
        np.nan,
    ).astype(np.float32)
    raw_fake_yin = (
        np.isfinite(O) & np.isfinite(C) & (prev_C > 1e-6) & (O > prev_C * 1.01) & (C < O * 0.99)
    )
    raw_t_fric = np.where(
        valid_bar & np.isfinite(H) & np.isfinite(L) & np.isfinite(O) & (prev_C > 1e-6),
        np.clip((H - L) / (np.abs(C - O) + 0.005 * prev_C), 0.0, 10.0),
        np.nan,
    ).astype(np.float32)

    # LOO L2 & Market contemporaneous intraday stats
    mkt_gb_day = _nanmean_axis1(raw_gb_all)
    l2_gb_day = _loo_l2_mean(raw_gb_all, l2_id, mkt_gb_day, min_board=3, min_loo=2)

    fade_f = np.where(valid_bar, raw_fade_day.astype(np.float32), np.nan)
    mkt_fade_share = _nanmean_axis1(fade_f)
    l2_fade_share = _loo_l2_mean(fade_f, l2_id, mkt_fade_share, min_board=3, min_loo=2)

    fy_f = np.where(valid_bar, raw_fake_yin.astype(np.float32), np.nan)
    mkt_fy_share = _nanmean_axis1(fy_f)
    l2_fy_share = _loo_l2_mean(fy_f, l2_id, mkt_fy_share, min_board=3, min_loo=2)

    mkt_tfric_day = _nanmean_axis1(raw_t_fric)
    l2_tfric_day = _loo_l2_mean(raw_t_fric, l2_id, mkt_tfric_day, min_board=3, min_loo=2)

    # 1. Idiosyncratic Fade Giveback & Fade Rate
    peer_gb = np.maximum(l2_gb_day, mkt_gb_day[:, None])
    ex_gb_on_spike = np.where(spike_day, np.maximum(raw_gb_all - peer_gb, 0.0), np.nan).astype(
        np.float32
    )
    idio_fade_day = (
        raw_fade_day
        & ((raw_gb_all - peer_gb) >= 0.015)
        & (l2_fade_share < 0.45)
        & (mkt_fade_share[:, None] < 0.40)
    )

    # 2. Idiosyncratic Fake-Yin
    idio_fake_yin = raw_fake_yin & (l2_fy_share < 0.35) & (mkt_fy_share[:, None] < 0.30)

    # 3. Idiosyncratic T-Friction
    ex_t_fric = (raw_t_fric - l2_tfric_day).astype(np.float32)

    # 4. Idiosyncratic A-Kill (realization r = s + 5)
    c_m2 = _shift(C, 2, np.nan)
    ret2 = np.where((c_m2 > 1e-6) & np.isfinite(C), C / c_m2 - 1.0, np.nan)
    impulse_s = np.isfinite(ret1) & ((ret1 >= 0.05) | (np.isfinite(ret2) & (ret2 >= 0.08)))
    min_c_last5 = _roll_min_2d(C, 5, min_p=3)
    O_s = _shift(O, 5, np.nan)
    C_s = _shift(C, 5, np.nan)
    prevC_s = _shift(prev_C, 5, np.nan)
    imp_r = _shift_bool(impulse_s, 5)
    imp_gain = np.maximum(C_s - prevC_s, 1e-6)
    raw_akill_r = (
        imp_r
        & np.isfinite(C)
        & np.isfinite(O_s)
        & ((min_c_last5 <= O_s) | ((C_s - C) / imp_gain >= 0.70))
    )
    # 2026-12-15 Exp5 深度回测修复（DNA_FIX_08）：
    #   1) 超额跌幅 <= -8% 即使大盘/板块走弱也强制记独立A杀，禁一刀切免责；
    #   2) victim_akill_r 必须大盘(<= -3%)或板块(<= -4%)真大跌才免责，禁把绿盘/无大跌归咎大盘；
    #   3) 免责事件移出 imp_cnt_250 分母（imp_eval_250），防止免责反向拉高健康分。
    base_non_crash = (l2_ret5_at_r > -0.04) & (mkt_ret5_at_r[:, None] > -0.03)
    ex_ret5_at_r = ret5_at_r - l2_ret5_at_r
    idio_akill_r = (
        raw_akill_r
        & np.isfinite(ret5_at_r)
        & np.isfinite(l2_ret5_at_r)
        & (
            ((ex_ret5_at_r <= -0.04) & base_non_crash)
            | (ex_ret5_at_r <= -0.08)
        )
    )
    victim_akill_r = (
        raw_akill_r
        & (~idio_akill_r)
        & ((l2_ret5_at_r <= -0.04) | (mkt_ret5_at_r[:, None] <= -0.03))
    )

    # 5. Idiosyncratic 20d Fake Breakout (realization r = s + 5)
    hhv20_prev = _shift(_roll_max_2d(H, 20, min_p=12), 1, np.nan)
    brk20_s = (
        np.isfinite(C)
        & np.isfinite(hhv20_prev)
        & (C > hhv20_prev)
        & (_shift(C, 1, np.nan) <= _shift(hhv20_prev, 1, np.nan))
    )
    brk_r = _shift_bool(brk20_s, 5)
    hhv_at_s = _shift(hhv20_prev, 5, np.nan)
    raw_fbrk_r = brk_r & np.isfinite(C) & np.isfinite(hhv_at_s) & (C < hhv_at_s)
    idio_fbrk_r = (
        raw_fbrk_r
        & np.isfinite(ret5_at_r)
        & np.isfinite(l2_ret5_at_r)
        & ((ret5_at_r - l2_ret5_at_r) <= -0.03)
        & (l2_ret5_at_r > -0.04)
    )

    # 6. Idiosyncratic Volume-Surge Top Rate (realization r = s + 5)
    vm20_prev = _shift(_roll_mean(V, 20, min_p=12), 1, np.nan)
    vol_surge_s = (
        np.isfinite(V)
        & np.isfinite(vm20_prev)
        & (vm20_prev > 0.0)
        & (V >= 2.0 * vm20_prev)
        & (ret1 > 0.0)
    )
    vs_r = _shift_bool(vol_surge_s, 5)
    idio_vtop_r = (
        vs_r & np.isfinite(ret5_at_r) & np.isfinite(l2_ret5_at_r) & ((ret5_at_r - l2_ret5_at_r) < 0.0)
    )

    # 7. Sector + Market Decouple (1 - R^2 over 120d)
    r2_120 = _roll_r2_2factor(ret1_clip, mkt_ret_2d, l2_ret1_dec, 120, min_p=40)
    decouple_120_last = (1.0 - r2_120[-1]).astype(np.float32)

    # Latest-bar (T-1) 250d & 120d rolling features
    last = T - 1
    sp_cnt_250 = _roll_sum_bool(spike_day, 250)[last].astype(np.float32)
    ifd_cnt_250 = _roll_sum_bool(idio_fade_day, 250)[last].astype(np.float32)
    vb_cnt_250 = np.maximum(_roll_sum_bool(valid_bar, 250)[last].astype(np.float32), 1.0)
    ify_cnt_250 = _roll_sum_bool(idio_fake_yin, 250)[last].astype(np.float32)
    imp_eval_250 = _roll_sum_bool(imp_r & (~victim_akill_r), 250)[last].astype(np.float32)
    iak_cnt_250 = _roll_sum_bool(idio_akill_r, 250)[last].astype(np.float32)
    brk_cnt_250 = _roll_sum_bool(brk_r, 250)[last].astype(np.float32)
    ifb_cnt_250 = _roll_sum_bool(idio_fbrk_r, 250)[last].astype(np.float32)
    vs_cnt_250 = _roll_sum_bool(vs_r, 250)[last].astype(np.float32)
    ivt_cnt_250 = _roll_sum_bool(idio_vtop_r, 250)[last].astype(np.float32)

    feats_last: Dict[str, np.ndarray] = {
        "idio_fade_rate_250": ((ifd_cnt_250 + 1.5) / (sp_cnt_250 + 3.0)).astype(np.float32),
        "idio_fade_giveback_250": _roll_mean(ex_gb_on_spike, 250, min_p=5)[last],
        "idio_a_kill_rate_250": ((iak_cnt_250 + 1.5) / (imp_eval_250 + 3.0)).astype(np.float32),
        "idio_vol_top_rate_250": ((ivt_cnt_250 + 1.5) / (vs_cnt_250 + 3.0)).astype(np.float32),
        "idio_fake_brk20_rate_250": ((ifb_cnt_250 + 1.5) / (brk_cnt_250 + 3.0)).astype(np.float32),
        "idio_t_friction_250": _roll_mean(ex_t_fric, 250, min_p=20)[last],
        "idio_fake_yin_rate_250": (ify_cnt_250 / vb_cnt_250).astype(np.float32),
        "dna_sector_decouple_120": decouple_120_last,
    }

    # 120d drift alarm & counts
    imp_cnt_120 = _roll_sum_bool(imp_r, 120)[last]
    iak_cnt_120 = _roll_sum_bool(idio_akill_r, 120)[last]
    vic_cnt_120 = _roll_sum_bool(victim_akill_r, 120)[last]
    ifb_cnt_250_i = _roll_sum_bool(idio_fbrk_r, 250)[last]

    # IS-frozen equal-weight clipped z-score average -> r1_tox
    r1_tox = np.zeros(S, dtype=np.float32)
    w_eq = 1.0 / float(len(R1_FEATS))
    for fn in R1_FEATS:
        arr = feats_last[fn]
        sc = R1_SCALER_IS[fn]
        med = float(sc["med"])
        scale = float(sc["scale"])
        clip_v = float(sc["clip"])
        z = np.where(np.isfinite(arr), np.clip((arr - med) / scale, -clip_v, clip_v), 0.0)
        r1_tox += (w_eq * z).astype(np.float32)
    r1_tox = np.where(v_mask, r1_tox, np.nan).astype(np.float32)

    r1_pct = _cs_pct_rank_1d(r1_tox, v_mask, avg_ties=False)
    r2_pct = _within_l2_pct_rank_1d(r1_tox, v_mask, l2_id, r1_pct)
    r3_hybrid = (0.5 * r1_pct + 0.5 * r2_pct).astype(np.float32)
    sec_vol_pct = compute_sec_vol_pct_last(ret1_clip, l2_id, mkt_ret1, v_mask, vol_win=60, min_p=20)

    # Build per-stock latest summary
    summary: Dict[str, Dict[str, Any]] = {}
    for s_idx, c6 in enumerate(codes):
        c6_s = str(c6)
        ok_s = bool(v_mask[s_idx]) and bool(np.isfinite(r3_hybrid[s_idx]))
        imp120 = int(imp_cnt_120[s_idx])
        iak120 = int(iak_cnt_120[s_idx])
        vic120 = int(vic_cnt_120[s_idx])
        ifb250 = int(ifb_cnt_250_i[s_idx])
        drift_alarm = bool(ok_s and iak120 >= 2 and (float(iak120) / float(max(imp120, 1)) >= 0.50))

        if ok_s:
            r3_v = round(float(r3_hybrid[s_idx]), 4)
            r1_v = _safe_round(r1_pct[s_idx], 4)
            r2_v = _safe_round(r2_pct[s_idx], 4)
            r3_sc = round((1.0 - r3_v) * 100.0, 1)
            if r3_v >= 0.90:
                badge = "独立恶庄高危"
            elif r3_v >= 0.80:
                badge = "恶庄警惕"
            else:
                badge = ""
        else:
            r3_v = None
            r1_v = None
            r2_v = None
            r3_sc = None
            badge = ""

        sv_v = _safe_round(sec_vol_pct[s_idx], 4) if ok_s else None
        sv_badge = "高波板块" if (sv_v is not None and sv_v >= 0.80) else ""

        summary[c6_s] = {
            "dna_r3_tox": r3_v,
            "dna_r1_pct": r1_v,
            "dna_r2_pct": r2_v,
            "dna_r3_score": r3_sc,
            "dna_badge": badge,
            "sec_vol_pct": sv_v,
            "sec_vol_badge": sv_badge,
            "dna_idio_akill_120": iak120 if ok_s else 0,
            "dna_victim_akill_120": vic120 if ok_s else 0,
            "dna_idio_fbrk_250": ifb250 if ok_s else 0,
            "dna_drift_alarm": drift_alarm,
            "dna_ver": DNA_VER,
        }

    # Trailing event_lookback (260) trading days: mkt_ctx + per-stock R1 event-stripped events
    t_ev0 = max(0, T - int(event_lookback))
    dates_ymd = [_norm_ymd(d) for d in dates[t_ev0:T]]
    mkt_ctx: Dict[str, List[Any]] = {
        "dates": dates_ymd,
        "mkt_ret1": [_safe_round(x, 4) for x in mkt_ret1[t_ev0:T]],
        "mkt_ret5": [_safe_round(x, 4) for x in mkt_ret5_at_r[t_ev0:T]],
        "mkt_gb": [_safe_round(x, 4) for x in mkt_gb_day[t_ev0:T]],
        "mkt_fade_share": [_safe_round(x, 4) for x in mkt_fade_share[t_ev0:T]],
        "mkt_fy_share": [_safe_round(x, 4) for x in mkt_fy_share[t_ev0:T]],
    }

    events: Dict[str, List[Dict[str, Any]]] = {}
    ak_sub = idio_akill_r[t_ev0:T]
    fb_sub = idio_fbrk_r[t_ev0:T]
    any_ev = ak_sub | fb_sub
    nz_t, nz_s = np.nonzero(any_ev)
    for k_i in range(len(nz_t)):
        ti_rel = int(nz_t[k_i])
        si = int(nz_s[k_i])
        ti_abs = t_ev0 + ti_rel
        c6_s = str(codes[si])
        d_s = dates_ymd[ti_rel]
        r5_v = _safe_round(float(ret5_at_r[ti_abs, si]) * 100.0, 1)
        l2_r5_v = _safe_round(float(l2_ret5_at_r[ti_abs, si]) * 100.0, 1)
        lst = events.setdefault(c6_s, [])
        if ak_sub[ti_rel, si]:
            lst.append({"d": d_s, "t": "akill", "r5": r5_v, "l2_r5": l2_r5_v})
        if fb_sub[ti_rel, si]:
            lst.append({"d": d_s, "t": "fbrk", "r5": r5_v, "l2_r5": l2_r5_v})

    return {
        "summary": summary,
        "events": events,
        "mkt_ctx": mkt_ctx,
        "ver": DNA_VER,
    }
