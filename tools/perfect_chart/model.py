# -*- coding: utf-8 -*-
"""
perfect_chart_model.py — 纯量价「完美图」双塔多原型纯 NumPy 轻量推理器与历史金标孪生检索器

职责:
  1. 加载在 GPU 上经四阶段训练导出的纯 NumPy + 纯 JSON 决策树
     轻量模型包（tools/perfect_chart/model_v1/），在本地轻薄本 CPU 上
     零 torch / 零 lightgbm 依赖实现全市场 5,300+ 只股票 < 5 秒批量推理。
  2. 为 5 套独立策略尺子（B1 / B2 / B3 / BRICK / NEEDLE）分别输出：
     - 策略专属 0~100 校准分与 S/A/B/C/D 评级；
     - 命中的策略子原型中文标签（如「横盘箱体起跳砖」「标准放量确认B2」）；
     - Top-3 最相似历史主人手工完美图孪生案例（64 维策略嵌入余弦相似度）。

设计初心:
  - 推理侧前向算子（MultiScalePriceVolumeEncoder + StrategyRulerHead + LightGBM 树遍历）
    与云端 PyTorch/LightGBM 数学完全等价，同时彻底摆脱本地重型 ML 依赖。
  - 红线 2（分策略多把尺子）：5 套策略头与 5 套 Bagging-PU 树集成严格分离，绝不混用。

数据源与口径:
  - 输入：来自 perfect_chart_features.py 的 (N, 16, 60) float32 因果序列张量与 (N, 48) float32
    几何美学特征矩阵。
  - 模型包：encoder_and_heads_np.npz + lgbm_trees.json + calibration_and_twins.json。

上下游调用关系:
  - 上游：tools/perfect_chart/features.py、tools/perfect_chart/model_v1/。
  - 下游：tools/perfect_chart_engine.py、panel-v2 perfect_chart 单元测试。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    from tools.perfect_chart.features import STRATEGIES
except ImportError:
    from .features import STRATEGIES

SUB_PROTOTYPE_LABELS: Dict[str, List[str]] = {
    "B1": ["白线缩量回踩B1", "黄线坑底地量B1", "横盘末端十字星B1", "关键K支撑缩量B1"],
    "B2": ["标准放量确认B2", "双枪加速B2", "重炮突破B2", "坑底暴力反包B2"],
    "B3": ["贴上沿缩量十字星B3", "B2中位缩量小阴B3", "缩量搓揉中继B3"],
    "BRICK": ["N型结构起跳砖", "横盘箱体起跳砖", "波段延续反包砖"],
    "NEEDLE": ["45°主升缩量阴洗单针", "白线下影收回单针", "双线多头急洗单针"],
}


# ---------------------------------------------------------------------------
# Pure-NumPy neural & GBDT forward operators (exact match to PyTorch + LightGBM)
# ---------------------------------------------------------------------------


def _erf_approx(x: np.ndarray) -> np.ndarray:
    """Vectorized Abramowitz & Stegun 7.1.26 erf approximation (max err < 1.5e-7)."""
    sign = np.sign(x)
    ax = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * ax)
    poly = t * (
        0.254829592
        + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429)))
    )
    return sign * (1.0 - poly * np.exp(-ax * ax))


def _gelu(x: np.ndarray, high_precision: bool = False) -> np.ndarray:
    if high_precision:
        x64 = x.astype(np.float64, copy=False)
        return 0.5 * x64 * (1.0 + _erf_approx(x64 * (1.0 / math.sqrt(2.0))))
    return 0.5 * x * (1.0 + _erf_approx(x * (1.0 / math.sqrt(2.0))))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    xc = np.clip(x, -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-xc))


def _logit(p: np.ndarray) -> np.ndarray:
    pc = np.clip(p, 1e-6, 1.0 - 1e-6)
    return np.log(pc / (1.0 - pc))


def derive_trajectory_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """16-dim causal 3-phase trajectory & digested-pit vs fresh-trap features (zero MA5_VOL, zero future return)."""
    s = np.nan_to_num(np.asarray(seqs, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    g = np.nan_to_num(np.asarray(geos, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    n = s.shape[0]
    if n == 0:
        return np.zeros((0, 16), dtype=np.float32)

    eps = np.float32(1e-4)
    body = s[:, 1, :]
    uwick = s[:, 3, :]
    rng = s[:, 5, :]
    dvol = s[:, 6, :]
    sdvol = s[:, 7, :]
    v2p = s[:, 8, :]
    dw = s[:, 9, :]
    dy = s[:, 10, :]
    wys = s[:, 11, :]
    kdj = s[:, 12, :]
    brk = s[:, 13, :]
    bdel = s[:, 14, :]
    rslg = s[:, 15, :]

    rng_m0 = rng[:, 0:40].mean(axis=1)
    rng_m1 = rng[:, 40:55].mean(axis=1)
    rng_m2 = rng[:, 55:60].mean(axis=1)
    f0 = np.clip(rng_m1 / (rng_m0 + eps), 0.0, 5.0)
    f1 = np.clip(rng[:, 40:55].std(axis=1) / (rng[:, 0:40].std(axis=1) + eps), 0.0, 5.0)
    f2 = np.clip(rng_m2 / (rng_m1 + eps), 0.0, 5.0)
    f3 = np.clip(dvol[:, 40:55].sum(axis=1), -6.0, 6.0)
    f4 = np.clip(dvol[:, 55:60].mean(axis=1) - dvol[:, 40:55].mean(axis=1), -3.0, 3.0)
    f5 = np.clip(
        (wys[:, 55:60].mean(axis=1) - wys[:, 40:55].mean(axis=1))
        - (wys[:, 40:55].mean(axis=1) - wys[:, 0:40].mean(axis=1)),
        -4.0,
        4.0,
    )
    f6 = np.clip((bdel[:, 59] - bdel[:, 55:59].min(axis=1)) * (brk[:, 59] + 0.25), -5.0, 5.0)
    f7 = np.clip(
        (rslg[:, 59] - rslg[:, 40:55].mean(axis=1)) - 0.5 * (kdj[:, 59] - kdj[:, 50:59].min(axis=1)),
        -3.0,
        3.0,
    )

    neg_body = np.maximum(-body, 0.0)
    pos_dvol = np.maximum(dvol, 0.0)
    shock = neg_body * (0.5 + v2p + pos_dvol)
    wick_rej = uwick * (0.5 + v2p)

    f8 = np.clip(shock[:, 40:55].max(axis=1), 0.0, 6.0)
    no_hard_trap = np.clip(1.0 - g[:, 43], 0.0, 1.0) * np.clip(1.0 - g[:, 44], 0.0, 1.0)
    hold_wy = np.clip(dw[:, 55:60].mean(axis=1) + 0.25, 0.0, 1.0) * np.clip(dy[:, 55:60].mean(axis=1) + 0.30, 0.0, 1.0)
    dry_rec = np.clip(0.65 - v2p[:, 55:60].mean(axis=1), 0.0, 0.65)
    f9 = np.clip(np.minimum(f8, 2.5) * dry_rec * hold_wy * no_hard_trap, 0.0, 2.0)

    f10 = np.clip(shock[:, 55:60].max(axis=1), 0.0, 6.0)
    f11 = np.clip(wick_rej[:, 55:60].mean(axis=1), 0.0, 6.0)
    f12 = np.clip(np.maximum(-sdvol[:, 55:60], 0.0).mean(axis=1), 0.0, 4.0)

    f13 = np.clip(sdvol[:, 40:55].mean(axis=1) - sdvol[:, 0:40].mean(axis=1), -3.0, 3.0)
    f14 = np.clip((np.maximum(-dw[:, 55:60], 0.0) + 1.5 * np.maximum(-dy[:, 55:60], 0.0)).mean(axis=1), 0.0, 5.0)
    f15 = np.clip(uwick[:, 55:60].mean(axis=1) * (1.0 + g[:, 40] + g[:, 43] + g[:, 47]), 0.0, 10.0)

    return np.stack([f0, f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15], axis=1).astype(np.float32)


TRAJ8_V2_INDICES: Tuple[int, ...] = (2, 4, 5, 6, 7, 10, 12, 14)


def derive_trajectory_v2_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """Pruned 8-dim non-collinear trajectory block for V2 (drops redundant dims overlapping geo/elas)."""
    t16 = derive_trajectory_features(seqs, geos)
    if len(t16) == 0:
        return np.zeros((0, 8), dtype=np.float32)
    return t16[:, TRAJ8_V2_INDICES].astype(np.float32, copy=True)


def derive_elasticity_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """8-dim ATR/volatility self-normalized elasticity & exhaustion-guard features (zero MA5_VOL, zero future return)."""
    s = np.nan_to_num(np.asarray(seqs, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    g = np.nan_to_num(np.asarray(geos, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    n = s.shape[0]
    if n == 0:
        return np.zeros((0, 8), dtype=np.float32)

    r_log = np.diff(s[:, 0, :], axis=1)  # (N, 59) daily log-returns
    sigma20 = r_log[:, 39:59].std(axis=1)
    bar_atr = (np.abs(s[:, 1, 59]) / 5.0) / (np.maximum(g[:, 32], 0.15) * np.maximum(s[:, 5, 59], 0.25))
    valid_bar = (g[:, 32] >= 0.25) & (s[:, 5, 59] >= 0.40)
    atr_pct = np.clip(np.where(valid_bar, 0.7 * 1.45 * sigma20 + 0.3 * bar_atr, 1.45 * sigma20), 0.012, 0.12)

    e0 = np.clip((s[:, 1, 59] / 5.0) / atr_pct, -4.0, 5.0)
    e1 = np.clip((g[:, 16] / 100.0) / (atr_pct * math.sqrt(15.0)), 0.0, 6.0)
    e2 = np.clip((s[:, 0, 45:59].max(axis=1) - s[:, 0, 59]) / atr_pct, 0.0, 8.0)
    e3 = np.clip(r_log[:, 49:59].std(axis=1) / (r_log[:, 19:49].std(axis=1) + 1e-4), 0.2, 3.0)
    e4 = np.clip((g[:, 6] / 100.0) / (atr_pct * 4.0), 0.0, 8.0)
    e5 = np.clip((np.maximum(s[:, 9, 59] / 5.0, 0.0) + 0.5 * np.maximum(s[:, 10, 59] / 3.0, 0.0)) / atr_pct, 0.0, 8.0)
    e6 = np.clip(
        np.maximum(s[:, 0, 59] - s[:, 0, 54], 0.0)
        / (atr_pct * 2.2)
        * (0.5 + 0.5 * np.maximum(s[:, 5, 59] - 1.5, 0.0))
        * (0.5 + 0.5 * np.maximum(s[:, 6, 59], 0.0)),
        0.0,
        8.0,
    )
    e7 = np.clip(
        np.maximum(s[:, 10, 54:59].max(axis=1) / 3.0, 0.0)
        / atr_pct
        * np.maximum(s[:, 5, 56:60].max(axis=1) - 1.2, 0.0)
        * (0.5 + np.maximum(-s[:, 7, 56:60], 0.0).mean(axis=1)),
        0.0,
        10.0,
    )
    return np.stack([e0, e1, e2, e3, e4, e5, e6, e7], axis=1).astype(np.float32)


def derive_spectral_path_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """8-dim causal Haar-wavelet, Kaufman-ER & volume-entropy features (zero MA5_VOL, zero future return)."""
    s = np.nan_to_num(np.asarray(seqs, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    n = s.shape[0]
    if n == 0:
        return np.zeros((0, 8), dtype=np.float32)

    eps4 = np.float32(1e-4)
    eps6 = np.float32(1e-6)
    inv_sqrt2 = np.float32(0.70710677)
    c = s[:, 0, :]
    r = np.diff(c, axis=1)
    dv = s[:, 6, :]
    sdv = s[:, 7, :]
    v2p = s[:, 8, :]

    x1 = c[:, 28:60].reshape(n, 16, 2)
    a1 = (x1[:, :, 0] + x1[:, :, 1]) * inv_sqrt2
    d1 = (x1[:, :, 1] - x1[:, :, 0]) * inv_sqrt2
    x2 = a1.reshape(n, 8, 2)
    a2 = (x2[:, :, 0] + x2[:, :, 1]) * inv_sqrt2
    d2 = (x2[:, :, 1] - x2[:, :, 0]) * inv_sqrt2
    x3 = a2.reshape(n, 4, 2)
    d3 = (x3[:, :, 1] - x3[:, :, 0]) * inv_sqrt2

    e1 = (d1 * d1).mean(axis=1)
    e2 = (d2 * d2).mean(axis=1)
    e3 = (d3 * d3).mean(axis=1)
    e_tot = e1 + e2 + e3 + eps6

    p0 = np.clip(np.log((e1 + eps6) / (e3 + eps6)), -4.0, 4.0)
    p1 = np.clip((d1[:, 12:16] ** 2).mean(axis=1) / e_tot, 0.0, 2.5)

    path20 = np.abs(r[:, 39:59]).sum(axis=1) + eps4
    path40 = np.abs(r[:, 19:59]).sum(axis=1) + eps4
    p2 = np.clip(np.abs(c[:, 59] - c[:, 39]) / path20, 0.0, 1.0)
    p3 = np.clip(np.abs(c[:, 59] - c[:, 19]) / path40, 0.0, 1.0)
    p4 = np.clip((path40 - np.maximum(c[:, 59] - c[:, 19], 0.0)) / path40, 0.0, 1.0)

    w_v = np.maximum(v2p[:, 40:60], eps4)
    q = w_v / w_v.sum(axis=1, keepdims=True)
    p5 = np.clip(-(q * np.log(q)).sum(axis=1) / np.float32(math.log(20.0)), 0.0, 1.0)

    wt = np.float32(0.25) + v2p[:, 40:60]
    pos_imp = (np.maximum(sdv[:, 40:60], 0.0) * wt).sum(axis=1)
    neg_imp = (np.maximum(-sdv[:, 40:60], 0.0) * wt).sum(axis=1)
    p6 = np.clip((pos_imp - neg_imp) / (pos_imp + neg_imp + eps4), -1.0, 1.0)

    e_vol = (dv[:, 40:60] * (np.float32(0.5) + v2p[:, 40:60])) ** 2
    p7 = np.clip((e_vol * (sdv[:, 40:60] < 0.0)).sum(axis=1) / (e_vol.sum(axis=1) + eps4), 0.0, 1.0)

    return np.stack([p0, p1, p2, p3, p4, p5, p6, p7], axis=1).astype(np.float32)


def compute_ood_coherence(z_np: np.ndarray, twin_embs: np.ndarray) -> np.ndarray:
    """Spherical vMF-Energy + Top-3 Twin Coherence OOD Guard (zero extra weight files)."""
    n = len(z_np)
    if n == 0 or len(twin_embs) == 0:
        return np.zeros(n, dtype=np.float64)
    t_cos = z_np.astype(np.float64) @ twin_embs.astype(np.float64).T
    k = min(3, twin_embs.shape[0])
    top_k = np.partition(t_cos, -k, axis=-1)[:, -k:]
    c_max = t_cos.max(axis=-1, keepdims=True)
    vmf_e = 0.15 * np.log(np.mean(np.exp((t_cos - c_max) / 0.15), axis=-1)) + c_max.squeeze(-1)
    return 0.60 * top_k.mean(axis=-1) + 0.40 * vmf_e - 0.25 * top_k.std(axis=-1)


def compute_fresh_and_digested(seqs: np.ndarray, geos: np.ndarray, include_full_traps: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Causal decomposition of fresh unrepaired distribution trap vs digested golden-pit washout."""
    s = np.nan_to_num(np.asarray(seqs, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    g = np.nan_to_num(np.asarray(geos, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    heavy_yin = (s[:, 1, :] <= -0.175) & ((s[:, 6, :] >= 0.30) | (s[:, 8, :] >= 0.80))
    tall_hat = (
        ((s[:, 3, :] / np.maximum(s[:, 5, :], 0.1)) >= 0.50)
        & (s[:, 5, :] >= 1.8)
        & (s[:, 6, :] >= 0.37)
        & (s[:, 1, :] <= 0.05)
    )
    trauma = heavy_yin | tall_hat
    old_trauma = trauma[:, 40:55].any(axis=1)
    fresh_trauma = trauma[:, 55:60].any(axis=1)
    vol_dry = (s[:, 8, 55:59].mean(axis=1) <= 0.50) | ((s[:, 6, 55:60] < 0.0).sum(axis=1) >= 3)
    price_stab = (s[:, 0, 55:60].std(axis=1) <= 0.035) & (s[:, 10, 55:60].min(axis=1) >= -0.12)
    floor_held = ((g[:, 15] >= -2.0) | (g[:, 12] >= 0.0)) & (s[:, 10, 59] >= -0.09)
    is_digested_pit = (old_trauma & (~fresh_trauma) & vol_dry & price_stab & floor_held).astype(np.float32)

    repaired_today = (s[:, 1, 59] >= 0.18) & (s[:, 6, 59] >= 0.20) & (s[:, 0, 55:59].max(axis=1) <= 0.0)
    unrepaired_fresh = (fresh_trauma & (~repaired_today)).astype(np.float32)
    floor_broken = ((s[:, 10, 59] < -0.15) & (s[:, 9, 59] < -0.25)).astype(np.float32)

    fresh_trap_pen = (
        0.30 * unrepaired_fresh
        + 0.25 * g[:, 46]
        + 0.25 * g[:, 47]
        + 0.12 * g[:, 41]
        + 0.08 * floor_broken * (1.0 - is_digested_pit)
    )
    if include_full_traps:
        fresh_trap_pen = (
            fresh_trap_pen
            + 0.25 * g[:, 43] * (1.0 - 0.65 * is_digested_pit)
            + 0.20 * g[:, 44] * (1.0 - 0.50 * is_digested_pit)
            + 0.15 * g[:, 45]
            + 0.40 * np.clip(g[:, 40] - 0.45, 0.0, 0.55)
        )
    return fresh_trap_pen.astype(np.float32), is_digested_pit


def _softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    xm = x - np.max(x, axis=axis, keepdims=True)
    e = np.exp(xm)
    return e / np.maximum(np.sum(e, axis=axis, keepdims=True), 1e-12)


def _group_norm(
    x: np.ndarray,
    w: np.ndarray,
    b: np.ndarray,
    num_groups: int = 8,
    eps: float = 1e-5,
    high_precision: bool = False,
) -> np.ndarray:
    n, c, l = x.shape
    if high_precision:
        xg = x.astype(np.float64, copy=False).reshape(n, num_groups, c // num_groups, l)
        mean = xg.mean(axis=(2, 3), keepdims=True)
        var = xg.var(axis=(2, 3), keepdims=True)
        xn = (xg - mean) / np.sqrt(var + eps)
        xn = xn.reshape(n, c, l)
        return (xn * w.astype(np.float64)[None, :, None] + b.astype(np.float64)[None, :, None]).astype(np.float32)
    xg = x.reshape(n, num_groups, c // num_groups, l)
    mean = xg.mean(axis=(2, 3), keepdims=True)
    var = xg.var(axis=(2, 3), keepdims=True)
    xn = (xg - mean) / np.sqrt(var + eps)
    xn = xn.reshape(n, c, l)
    return xn * w[None, :, None] + b[None, :, None]


def _layer_norm(
    x: np.ndarray,
    w: np.ndarray,
    b: np.ndarray,
    eps: float = 1e-5,
    high_precision: bool = False,
) -> np.ndarray:
    if high_precision:
        x64 = x.astype(np.float64, copy=False)
        mean = x64.mean(axis=-1, keepdims=True)
        var = x64.var(axis=-1, keepdims=True)
        return (x64 - mean) / np.sqrt(var + eps) * w.astype(np.float64)[None, :] + b.astype(np.float64)[None, :]
    mean = x.mean(axis=-1, keepdims=True)
    var = x.var(axis=-1, keepdims=True)
    return (x - mean) / np.sqrt(var + eps) * w[None, :] + b[None, :]


def _linear(x: np.ndarray, w: np.ndarray, b: np.ndarray, high_precision: bool = False) -> np.ndarray:
    if high_precision:
        return x.astype(np.float64, copy=False) @ w.astype(np.float64, copy=False).T + b.astype(np.float64, copy=False)[None, :]
    return x @ w.T + b[None, :]


def _conv1d(x: np.ndarray, w: np.ndarray, b: np.ndarray, padding: int = 0, dilation: int = 1) -> np.ndarray:
    """Fast BLAS-backed 1D convolution over (N, C_in, L) with (C_out, C_in, K)."""
    n, c_in, l_in = x.shape
    c_out, _, k = w.shape
    if k == 1 and padding == 0 and dilation == 1:
        # (N, C_in, L) -> (N, L, C_in) @ (C_in, C_out) -> (N, C_out, L)
        w2 = w[:, :, 0]  # (C_out, C_in)
        out = np.einsum("ncl,oc->nol", x, w2, optimize=True) + b[None, :, None]
        return out

    if padding > 0:
        xp = np.pad(x, ((0, 0), (0, 0), (padding, padding)), mode="constant")
    else:
        xp = x
    eff_k = (k - 1) * dilation + 1
    l_out = xp.shape[2] - eff_k + 1

    # Gather dilated slices: (N, C_in, K, L_out) -> (N * L_out, C_in * K)
    cols = np.empty((n, c_in, k, l_out), dtype=np.float32)
    for ki in range(k):
        off = ki * dilation
        cols[:, :, ki, :] = xp[:, :, off : off + l_out]
    # Reshape to (N, C_in * K, L_out) -> matmul with (C_out, C_in * K)
    cols_2d = cols.transpose(0, 3, 1, 2).reshape(n * l_out, c_in * k)
    w_2d = w.reshape(c_out, c_in * k)
    out = (cols_2d @ w_2d.T).reshape(n, l_out, c_out).transpose(0, 2, 1) + b[None, :, None]
    return out


def _eval_lgbm_tree(node: Any, X: np.ndarray, idx: np.ndarray, out: np.ndarray) -> None:
    if len(idx) == 0:
        return
    if isinstance(node, (int, float)):
        out[idx] += float(node)
        return
    if isinstance(node, list):
        go_left = X[idx, int(node[0])] <= float(node[1])
        _eval_lgbm_tree(node[2], X, idx[go_left], out)
        _eval_lgbm_tree(node[3], X, idx[~go_left], out)
        return
    if "leaf_value" in node:
        out[idx] += float(node["leaf_value"])
        return
    feat = int(node["split_feature"])
    thr = float(node["threshold"])
    vals = X[idx, feat]
    go_left = vals <= thr
    _eval_lgbm_tree(node["left_child"], X, idx[go_left], out)
    _eval_lgbm_tree(node["right_child"], X, idx[~go_left], out)


def _predict_lgbm_bag(trees_per_bag: List[List[Any]], X: np.ndarray) -> np.ndarray:
    """Predict average probability across a Bagging-PU LightGBM ensemble in pure NumPy."""
    n = len(X)
    if n == 0:
        return np.zeros(0, dtype=np.float32)
    idx_all = np.arange(n, dtype=np.int32)
    bag_probs = []
    for tree_list in trees_per_bag:
        raw = np.zeros(n, dtype=np.float64)
        for tinfo in tree_list:
            root = tinfo["tree_structure"] if isinstance(tinfo, dict) and "tree_structure" in tinfo else tinfo
            _eval_lgbm_tree(root, X, idx_all, raw)
        bag_probs.append(_sigmoid(raw))
    return np.mean(bag_probs, axis=0).astype(np.float32)


def score_to_grade(score: float, cutoffs: Optional[Dict[str, float]] = None) -> str:
    c = cutoffs or {"S": 85.0, "A": 75.0, "B": 65.0, "C": 50.0}
    if score >= c["S"]:
        return "S"
    if score >= c["A"]:
        return "A"
    if score >= c["B"]:
        return "B"
    if score >= c["C"]:
        return "C"
    return "D"


class PerfectChartModelBundle:
    """Loaded Dual-Tower (Pure-NumPy 1D Multi-Proto + Pure-JSON Bagging-PU Trees) + Twin Bank."""

    def __init__(self, model_dir: Path):
        self.model_dir = Path(model_dir)
        npz_path = self.model_dir / "encoder_and_heads_np.npz"
        tree_path = self.model_dir / "lgbm_trees.json"
        cal_path = self.model_dir / "calibration_and_twins.json"
        if not (npz_path.is_file() and tree_path.is_file() and cal_path.is_file()):
            raise FileNotFoundError(f"Incomplete model package under {self.model_dir}")

        self.calib = json.loads(cal_path.read_text(encoding="utf-8"))
        self.version = str(self.calib.get("version", "pc_v1"))
        self.trained_on_gpu = str(self.calib.get("trained_on_gpu", "unknown"))
        self.sub_labels: Dict[str, List[str]] = self.calib.get("sub_prototype_labels", SUB_PROTOTYPE_LABELS)

        # V2 schema / context metadata (100% backward-compatible defaults for v1..v6 checkpoints)
        self.schema_version = int(self.calib.get("schema_version", 1))
        self.t1_arch = str(self.calib.get("t1_arch", "seq_only_v1"))
        self.ctx_dim = int(self.calib.get("ctx_dim", 0))
        self.ctx_embed_dim = int(self.calib.get("ctx_embed_dim", 32 if self.t1_arch == "dual_ctx_concat_v2" else 0))
        self.ctx_clip = float(self.calib.get("ctx_clip", 5.0))
        self.ctx_mean = (
            np.asarray(self.calib["ctx_mean"], dtype=np.float64)
            if "ctx_mean" in self.calib and self.calib["ctx_mean"] is not None
            else np.zeros(self.ctx_dim, dtype=np.float64)
        )
        self.ctx_std = (
            np.maximum(np.asarray(self.calib["ctx_std"], dtype=np.float64), 1e-6)
            if "ctx_std" in self.calib and self.calib["ctx_std"] is not None
            else np.ones(self.ctx_dim, dtype=np.float64)
        )
        self.t2_feature_blocks: Optional[List[str]] = self.calib.get("t2_feature_blocks")
        self.t2_expected_dim = int(self.calib.get("t2_expected_dim", 0))
        self.high_precision = self.schema_version >= 2
        self.requires_ctx = (
            self.t1_arch == "dual_ctx_concat_v2"
            or (self.t2_feature_blocks is not None and "ctx" in self.t2_feature_blocks)
        )

        raw_w = np.load(npz_path, allow_pickle=False)
        self.w: Dict[str, np.ndarray] = {k: raw_w[k].astype(np.float32) for k in raw_w.files}
        self.trees: Dict[str, List[List[Dict[str, Any]]]] = json.loads(tree_path.read_text(encoding="utf-8"))

        # Pre-pack twin embedding matrices for fast cosine lookup
        self.twin_embs: Dict[str, np.ndarray] = {}
        self.twin_meta: Dict[str, List[Dict[str, Any]]] = {}
        bank = self.calib.get("twins_bank", {})
        for s in STRATEGIES:
            items = bank.get(s, [])
            if items:
                mat = np.asarray([it["emb"] for it in items], dtype=np.float32)
                norms = np.maximum(np.linalg.norm(mat, axis=1, keepdims=True), 1e-8)
                self.twin_embs[s] = mat / norms
                self.twin_meta[s] = [
                    {
                        "code6": it["code6"],
                        "name": it["name"],
                        "anchor_date": it["anchor_date"],
                        "sub_prototype": it.get("sub_prototype", ""),
                        "note": it.get("note", ""),
                    }
                    for it in items
                ]
            else:
                self.twin_embs[s] = np.zeros((0, 64), dtype=np.float32)
                self.twin_meta[s] = []

    def _encode_batch(self, x: np.ndarray) -> np.ndarray:
        w = self.w
        hp = self.high_precision
        h = np.concatenate(
            [
                _conv1d(x, w["encoder.b1.weight"], w["encoder.b1.bias"], padding=0, dilation=1),
                _conv1d(x, w["encoder.b3.weight"], w["encoder.b3.bias"], padding=1, dilation=1),
                _conv1d(x, w["encoder.b5.weight"], w["encoder.b5.bias"], padding=2, dilation=1),
                _conv1d(x, w["encoder.bd2.weight"], w["encoder.bd2.bias"], padding=4, dilation=2),
                _conv1d(x, w["encoder.bd4.weight"], w["encoder.bd4.bias"], padding=8, dilation=4),
                _conv1d(x, w["encoder.bd8.weight"], w["encoder.bd8.bias"], padding=16, dilation=8),
            ],
            axis=1,
        )
        h = _gelu(_group_norm(h, w["encoder.stem_gn.weight"], w["encoder.stem_gn.bias"], num_groups=8, high_precision=hp), high_precision=hp)
        if hp:
            h = h.astype(np.float32)

        dilations = (1, 2, 4, 1)
        for bi, dil in enumerate(dilations):
            p = f"encoder.blocks.{bi}."
            r = _gelu(
                _group_norm(
                    _conv1d(h, w[p + "conv1.weight"], w[p + "conv1.bias"], padding=dil, dilation=dil),
                    w[p + "gn1.weight"],
                    w[p + "gn1.bias"],
                    8,
                    high_precision=hp,
                ),
                high_precision=hp,
            )
            if hp:
                r = r.astype(np.float32)
            r = _group_norm(_conv1d(r, w[p + "conv2.weight"], w[p + "conv2.bias"], padding=1, dilation=1), w[p + "gn2.weight"], w[p + "gn2.bias"], 8, high_precision=hp)
            se = r.mean(axis=-1, keepdims=True)
            se = _gelu(_conv1d(se, w[p + "se.1.weight"], w[p + "se.1.bias"], padding=0, dilation=1), high_precision=hp)
            if hp:
                se = se.astype(np.float32)
            se = _sigmoid(_conv1d(se, w[p + "se.3.weight"], w[p + "se.3.bias"], padding=0, dilation=1))
            h = _gelu(h + r * se, high_precision=hp)
            if hp:
                h = h.astype(np.float32)

        h_last = h[:, :, -1]
        h_rec = h[:, :, -12:]
        a = np.tanh(_conv1d(h_rec, w["encoder.attn_pool.0.weight"], w["encoder.attn_pool.0.bias"], 0, 1))
        a = _softmax(_conv1d(a, w["encoder.attn_pool.2.weight"], w["encoder.attn_pool.2.bias"], 0, 1), axis=-1)
        h_attn = (h_rec * a).sum(axis=-1)
        h_glob = h.mean(axis=-1)
        feat = np.concatenate([h_last, h_attn, h_glob], axis=-1)

        out = _linear(feat, w["encoder.out_proj.0.weight"], w["encoder.out_proj.0.bias"], high_precision=hp)
        out = _gelu(_layer_norm(out, w["encoder.out_proj.1.weight"], w["encoder.out_proj.1.bias"], high_precision=hp), high_precision=hp)
        out = _linear(out, w["encoder.out_proj.3.weight"], w["encoder.out_proj.3.bias"], high_precision=hp)
        return out if hp else out.astype(np.float32)

    def _encode_ctx(self, ctx: np.ndarray) -> np.ndarray:
        """Encode 22-dim macro/weekly/RS context into 32-dim embedding for dual_ctx_concat_v2."""
        w = self.w
        hp = self.high_precision
        c64 = np.nan_to_num(np.asarray(ctx, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        cn = np.clip((c64 - self.ctx_mean[None, :]) / self.ctx_std[None, :], -self.ctx_clip, self.ctx_clip)
        if not hp:
            cn = cn.astype(np.float32)
        h = _linear(cn, w["ctx_proj.0.weight"], w["ctx_proj.0.bias"], high_precision=hp)
        h = _gelu(_layer_norm(h, w["ctx_proj.1.weight"], w["ctx_proj.1.bias"], high_precision=hp), high_precision=hp)
        h = _linear(h, w["ctx_proj.3.weight"], w["ctx_proj.3.bias"], high_precision=hp)
        return h

    def _head_forward(self, h: np.ndarray, strategy: str, temp_t1: float = 1.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        w = self.w
        hp = self.high_precision
        p = f"heads.{strategy}."
        z = _linear(h, w[p + "proj.0.weight"], w[p + "proj.0.bias"], high_precision=hp)
        z = _gelu(_layer_norm(z, w[p + "proj.1.weight"], w[p + "proj.1.bias"], high_precision=hp), high_precision=hp)
        z = _linear(z, w[p + "proj.3.weight"], w[p + "proj.3.bias"], high_precision=hp)
        z = z / np.maximum(np.linalg.norm(z, axis=-1, keepdims=True), 1e-8)

        protos = w[p + "prototypes"].astype(np.float64) if hp else w[p + "prototypes"]
        protos = protos / np.maximum(np.linalg.norm(protos, axis=-1, keepdims=True), 1e-8)
        sims = z @ protos.T
        logit = _linear(np.concatenate([z, sims], axis=-1), w[p + "pu_head.weight"], w[p + "pu_head.bias"], high_precision=hp).squeeze(-1)
        return z, sims, _sigmoid(logit / max(float(temp_t1), 1e-3)), logit

    def _assemble_t2_input(
        self,
        seqs_f32: np.ndarray,
        geos_f32: np.ndarray,
        ctx_f32: Optional[np.ndarray],
    ) -> np.ndarray:
        if len(seqs_f32) == 0:
            dim = self.t2_expected_dim if self.t2_expected_dim > 0 else geos_f32.shape[1]
            return np.zeros((0, dim), dtype=np.float32)
        if self.t2_feature_blocks:
            parts: List[np.ndarray] = []
            for blk in self.t2_feature_blocks:
                if blk == "geo48":
                    parts.append(geos_f32)
                elif blk == "traj16":
                    parts.append(derive_trajectory_features(seqs_f32, geos_f32))
                elif blk == "traj8_v2":
                    parts.append(derive_trajectory_v2_features(seqs_f32, geos_f32))
                elif blk == "elas8":
                    parts.append(derive_elasticity_features(seqs_f32, geos_f32))
                elif blk == "spec8":
                    parts.append(derive_spectral_path_features(seqs_f32, geos_f32))
                elif blk == "ctx":
                    if ctx_f32 is None or ctx_f32.shape[1] != self.ctx_dim:
                        raise ValueError(f"Model {self.version} requires ctx of shape (N, {self.ctx_dim})")
                    parts.append(ctx_f32)
                else:
                    raise ValueError(f"Unknown t2_feature_block: {blk}")
            t2_in = np.concatenate(parts, axis=1)
            if self.t2_expected_dim > 0 and t2_in.shape[1] != self.t2_expected_dim:
                raise ValueError(f"T2 dim mismatch: got {t2_in.shape[1]}, expected {self.t2_expected_dim}")
            return t2_in

        use_traj = bool(self.calib.get("use_trajectory_features", False))
        use_elas = bool(self.calib.get("use_elasticity_features", False))
        use_spec = bool(self.calib.get("use_spectral_path_features", False))
        t2_parts = [geos_f32]
        if use_traj:
            t2_parts.append(derive_trajectory_features(seqs_f32, geos_f32))
        if use_elas:
            t2_parts.append(derive_elasticity_features(seqs_f32, geos_f32))
        if use_spec:
            t2_parts.append(derive_spectral_path_features(seqs_f32, geos_f32))
        return np.concatenate(t2_parts, axis=1) if len(t2_parts) > 1 else geos_f32

    def predict_batch(
        self,
        seqs: np.ndarray,
        geos: np.ndarray,
        ctx: Optional[np.ndarray] = None,
        batch_size: int = 512,
        top_k_twins: int = 3,
    ) -> Dict[str, Dict[str, Any]]:
        """Run all 5 independent strategy rulers on (N, 16, 60) + (N, 48) [+ optional (N, ctx_dim)] in pure NumPy."""
        n = len(seqs)
        seqs_f32 = np.nan_to_num(np.asarray(seqs, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        geos_f32 = np.nan_to_num(np.asarray(geos, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
        ctx_f32: Optional[np.ndarray] = None
        if self.requires_ctx:
            if ctx is None:
                raise ValueError(f"Model {self.version} ({self.t1_arch}) requires non-None ctx of shape (N, {self.ctx_dim})")
            ctx_arr = np.nan_to_num(np.asarray(ctx, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)
            if ctx_arr.ndim != 2 or ctx_arr.shape != (n, self.ctx_dim):
                raise ValueError(f"Invalid ctx shape {ctx_arr.shape}; expected ({n}, {self.ctx_dim})")
            ctx_f32 = ctx_arr

        h_list = []
        for s0 in range(0, n, batch_size):
            h_list.append(self._encode_batch(seqs_f32[s0 : s0 + batch_size]))
        h_dtype = np.float64 if self.high_precision else np.float32
        h_all = np.concatenate(h_list, axis=0) if h_list else np.zeros((0, 128), dtype=h_dtype)
        if self.t1_arch == "dual_ctx_concat_v2" and n > 0:
            assert ctx_f32 is not None
            c_emb = self._encode_ctx(ctx_f32)
            h_all = np.concatenate([h_all, c_emb], axis=-1)

        use_full_traps = bool(self.calib.get("use_full_fresh_traps", False))
        if n > 0:
            t2_in = self._assemble_t2_input(seqs_f32, geos_f32, ctx_f32)
            if self.high_precision:
                t2_in = t2_in.astype(np.float64)
            fresh_pen, dig_pit = compute_fresh_and_digested(seqs_f32, geos_f32, include_full_traps=use_full_traps)
        else:
            t2_in = geos_f32
            fresh_pen, dig_pit = np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.float32)

        dirty_pen = (
            0.28 * geos_f32[:, 43]
            + 0.22 * geos_f32[:, 47]
            + 0.18 * geos_f32[:, 46]
            + 0.14 * geos_f32[:, 42]
            + 0.12 * geos_f32[:, 44]
            + 0.10 * geos_f32[:, 45]
            + 0.12 * geos_f32[:, 41]
            + np.clip(geos_f32[:, 40] * 0.25, 0.0, 0.18)
        )

        out: Dict[str, Dict[str, Any]] = {}
        for sname in STRATEGIES:
            if n == 0:
                out[sname] = {"scores": np.zeros(0, dtype=np.float32), "proto_idx": np.zeros(0, dtype=np.int32), "twins": []}
                continue
            cal = self.calib["calibration"][sname]
            temp_t1 = float(cal.get("temp_t1", 1.0))
            temp_t2 = float(cal.get("temp_t2", 1.0))
            z_np, sims_np, p1_np, logit1_np = self._head_forward(h_all, sname, temp_t1=temp_t1)
            p2_raw = _predict_lgbm_bag(self.trees[sname], t2_in)

            if "meta_weights" in cal:
                mw = np.asarray(cal["meta_weights"], dtype=np.float64)
                mb = float(cal.get("meta_bias", 0.0))
                z0 = np.clip(logit1_np.astype(np.float64) / max(temp_t1, 1e-3), -6.0, 6.0)
                z1 = np.clip(_logit(p2_raw.astype(np.float64)) / max(temp_t2, 1e-3), -6.0, 6.0)
                s_part = np.partition(sims_np.astype(np.float64), -2, axis=-1)[:, -2:]
                s_top1 = s_part[:, 1]
                s_margin = s_part[:, 1] - s_part[:, 0]
                cols = [
                    z0,
                    z1,
                    s_top1,
                    s_margin,
                    np.minimum(z0, z1),
                    fresh_pen.astype(np.float64),
                    dig_pit.astype(np.float64),
                ]
                if len(mw) >= 8:
                    ood_raw = compute_ood_coherence(z_np, self.twin_embs[sname])
                    ood_mu = float(cal.get("ood_mu", 0.0))
                    ood_sd = max(float(cal.get("ood_sd", 1.0)), 1e-4)
                    cols.append(np.clip((ood_raw - ood_mu) / ood_sd, -4.0, 4.0))
                raw_sc = np.column_stack(cols) @ mw + mb
            else:
                p2_np = _sigmoid(_logit(p2_raw) / max(temp_t2, 1e-3)).astype(np.float32) if abs(temp_t2 - 1.0) > 1e-6 else p2_raw
                a1 = float(cal.get("alpha_t1", 0.45))
                a2 = float(cal.get("alpha_t2", 0.55))
                t1_sc = 0.5 * np.clip((sims_np.max(axis=-1) + 0.2) / 1.2, 0.0, 1.0) + 0.5 * p1_np
                raw_sc = a1 * t1_sc + a2 * p2_np - dirty_pen

            if "knots_x" in cal and "knots_y" in cal:
                kx = np.asarray(cal["knots_x"], dtype=np.float64)
                ky = np.asarray(cal["knots_y"], dtype=np.float64)
                score100 = np.clip(np.interp(raw_sc.astype(np.float64), kx, ky), 0.0, 100.0).astype(np.float32)
            else:
                lo = float(cal["lo_anchor"])
                hi = float(cal["hi_anchor"])
                x = (raw_sc - lo) / max(hi - lo, 1e-4)
                score100 = np.clip(30.0 + 58.0 * x, 0.0, 100.0).astype(np.float32)
            proto_idx = np.argmax(sims_np, axis=-1).astype(np.int32)

            t_mat = self.twin_embs[sname]
            t_meta = self.twin_meta[sname]
            twins_all: List[List[Dict[str, Any]]] = []
            if len(t_mat) > 0:
                cos_mat = z_np @ t_mat.T
                k_eff = min(top_k_twins, len(t_mat))
                top_idx = np.argpartition(-cos_mat, kth=k_eff - 1, axis=1)[:, :k_eff]
                for i in range(n):
                    cand = top_idx[i]
                    cand = cand[np.argsort(-cos_mat[i, cand])]
                    row_twins = []
                    for ci in cand:
                        m = t_meta[int(ci)]
                        row_twins.append({
                            "code6": m["code6"],
                            "name": m["name"],
                            "anchor_date": m["anchor_date"],
                            "sub_prototype": m["sub_prototype"],
                            "sim": round(float(cos_mat[i, int(ci)]), 3),
                        })
                    twins_all.append(row_twins)
            else:
                twins_all = [[] for _ in range(n)]

            out[sname] = {
                "scores": score100,
                "proto_idx": proto_idx,
                "twins": twins_all,
            }
        return out
