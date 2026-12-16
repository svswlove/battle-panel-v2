# -*- coding: utf-8 -*-
"""纯量价「完美图」双塔多原型纯 NumPy 轻量推理器与历史金标孪生检索器。"""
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
TRAJ8_V2_INDICES: Tuple[int, ...] = (2, 4, 5, 6, 7, 10, 12, 14)


def _clean_f32(arr: np.ndarray) -> np.ndarray:
    return np.nan_to_num(np.asarray(arr, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def _erf_approx(x: np.ndarray) -> np.ndarray:
    ax = np.abs(x)
    t = 1.0 / (1.0 + 0.3275911 * ax)
    poly = t * (0.254829592 + t * (-0.284496736 + t * (1.421413741 + t * (-1.453152027 + t * 1.061405429))))
    return np.sign(x) * (1.0 - poly * np.exp(-ax * ax))


def _gelu(x: np.ndarray, high_precision: bool = False) -> np.ndarray:
    xv = x.astype(np.float64, copy=False) if high_precision else x
    return 0.5 * xv * (1.0 + _erf_approx(xv * (1.0 / math.sqrt(2.0))))


def _sigmoid(x: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40.0, 40.0)))


def _logit(p: np.ndarray) -> np.ndarray:
    pc = np.clip(p, 1e-6, 1.0 - 1e-6)
    return np.log(pc / (1.0 - pc))


def _softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    e = np.exp(x - np.max(x, axis=axis, keepdims=True))
    return e / np.maximum(np.sum(e, axis=axis, keepdims=True), 1e-12)


def _group_norm(x: np.ndarray, w: np.ndarray, b: np.ndarray, num_groups: int = 8, eps: float = 1e-5, high_precision: bool = False) -> np.ndarray:
    n, c, l = x.shape
    xv = x.astype(np.float64, copy=False) if high_precision else x
    xg = xv.reshape(n, num_groups, c // num_groups, l)
    xn = ((xg - xg.mean(axis=(2, 3), keepdims=True)) / np.sqrt(xg.var(axis=(2, 3), keepdims=True) + eps)).reshape(n, c, l)
    wv = w.astype(np.float64) if high_precision else w
    bv = b.astype(np.float64) if high_precision else b
    out = xn * wv[None, :, None] + bv[None, :, None]
    return out.astype(np.float32) if high_precision else out


def _layer_norm(x: np.ndarray, w: np.ndarray, b: np.ndarray, eps: float = 1e-5, high_precision: bool = False) -> np.ndarray:
    xv = x.astype(np.float64, copy=False) if high_precision else x
    wv = w.astype(np.float64) if high_precision else w
    bv = b.astype(np.float64) if high_precision else b
    return (xv - xv.mean(axis=-1, keepdims=True)) / np.sqrt(xv.var(axis=-1, keepdims=True) + eps) * wv[None, :] + bv[None, :]


def _linear(x: np.ndarray, w: np.ndarray, b: np.ndarray, high_precision: bool = False) -> np.ndarray:
    if high_precision:
        return x.astype(np.float64, copy=False) @ w.astype(np.float64, copy=False).T + b.astype(np.float64, copy=False)[None, :]
    return x @ w.T + b[None, :]


def _conv1d(x: np.ndarray, w: np.ndarray, b: np.ndarray, padding: int = 0, dilation: int = 1) -> np.ndarray:
    n, c_in, _ = x.shape
    c_out, _, k = w.shape
    if k == 1 and padding == 0 and dilation == 1:
        return np.einsum("ncl,oc->nol", x, w[:, :, 0], optimize=True) + b[None, :, None]
    xp = np.pad(x, ((0, 0), (0, 0), (padding, padding)), mode="constant") if padding > 0 else x
    l_out = xp.shape[2] - ((k - 1) * dilation + 1) + 1
    cols = np.empty((n, c_in, k, l_out), dtype=np.float32)
    for ki in range(k):
        off = ki * dilation
        cols[:, :, ki, :] = xp[:, :, off : off + l_out]
    cols_2d = cols.transpose(0, 3, 1, 2).reshape(n * l_out, c_in * k)
    return (cols_2d @ w.reshape(c_out, c_in * k).T).reshape(n, l_out, c_out).transpose(0, 2, 1) + b[None, :, None]


def _mlp_ln_gelu(x: np.ndarray, w: Dict[str, np.ndarray], prefix: str, hp: bool) -> np.ndarray:
    h = _linear(x, w[f"{prefix}0.weight"], w[f"{prefix}0.bias"], high_precision=hp)
    h = _gelu(_layer_norm(h, w[f"{prefix}1.weight"], w[f"{prefix}1.bias"], high_precision=hp), high_precision=hp)
    return _linear(h, w[f"{prefix}3.weight"], w[f"{prefix}3.bias"], high_precision=hp)


def derive_trajectory_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """16-dim causal 3-phase trajectory & digested-pit vs fresh-trap features."""
    s, g = _clean_f32(seqs), _clean_f32(geos)
    if s.shape[0] == 0:
        return np.zeros((0, 16), dtype=np.float32)
    eps = np.float32(1e-4)
    body, uwick, rng = s[:, 1, :], s[:, 3, :], s[:, 5, :]
    dvol, sdvol, v2p = s[:, 6, :], s[:, 7, :], s[:, 8, :]
    dw, dy, wys, kdj, brk, bdel, rslg = s[:, 9, :], s[:, 10, :], s[:, 11, :], s[:, 12, :], s[:, 13, :], s[:, 14, :], s[:, 15, :]

    rng_m0, rng_m1, rng_m2 = rng[:, 0:40].mean(1), rng[:, 40:55].mean(1), rng[:, 55:60].mean(1)
    shock = np.maximum(-body, 0.0) * (0.5 + v2p + np.maximum(dvol, 0.0))
    f8 = np.clip(shock[:, 40:55].max(1), 0.0, 6.0)
    no_hard_trap = np.clip(1.0 - g[:, 43], 0.0, 1.0) * np.clip(1.0 - g[:, 44], 0.0, 1.0)
    hold_wy = np.clip(dw[:, 55:60].mean(1) + 0.25, 0.0, 1.0) * np.clip(dy[:, 55:60].mean(1) + 0.30, 0.0, 1.0)
    dry_rec = np.clip(0.65 - v2p[:, 55:60].mean(1), 0.0, 0.65)
    return np.stack([
        np.clip(rng_m1 / (rng_m0 + eps), 0.0, 5.0),
        np.clip(rng[:, 40:55].std(1) / (rng[:, 0:40].std(1) + eps), 0.0, 5.0),
        np.clip(rng_m2 / (rng_m1 + eps), 0.0, 5.0),
        np.clip(dvol[:, 40:55].sum(1), -6.0, 6.0),
        np.clip(dvol[:, 55:60].mean(1) - dvol[:, 40:55].mean(1), -3.0, 3.0),
        np.clip((wys[:, 55:60].mean(1) - wys[:, 40:55].mean(1)) - (wys[:, 40:55].mean(1) - wys[:, 0:40].mean(1)), -4.0, 4.0),
        np.clip((bdel[:, 59] - bdel[:, 55:59].min(1)) * (brk[:, 59] + 0.25), -5.0, 5.0),
        np.clip((rslg[:, 59] - rslg[:, 40:55].mean(1)) - 0.5 * (kdj[:, 59] - kdj[:, 50:59].min(1)), -3.0, 3.0),
        f8,
        np.clip(np.minimum(f8, 2.5) * dry_rec * hold_wy * no_hard_trap, 0.0, 2.0),
        np.clip(shock[:, 55:60].max(1), 0.0, 6.0),
        np.clip((uwick * (0.5 + v2p))[:, 55:60].mean(1), 0.0, 6.0),
        np.clip(np.maximum(-sdvol[:, 55:60], 0.0).mean(1), 0.0, 4.0),
        np.clip(sdvol[:, 40:55].mean(1) - sdvol[:, 0:40].mean(1), -3.0, 3.0),
        np.clip((np.maximum(-dw[:, 55:60], 0.0) + 1.5 * np.maximum(-dy[:, 55:60], 0.0)).mean(1), 0.0, 5.0),
        np.clip(uwick[:, 55:60].mean(1) * (1.0 + g[:, 40] + g[:, 43] + g[:, 47]), 0.0, 10.0),
    ], axis=1).astype(np.float32)


def derive_trajectory_v2_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    t16 = derive_trajectory_features(seqs, geos)
    return np.zeros((0, 8), dtype=np.float32) if len(t16) == 0 else t16[:, TRAJ8_V2_INDICES].astype(np.float32, copy=True)


def derive_elasticity_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """8-dim ATR/volatility self-normalized elasticity & exhaustion-guard features."""
    s, g = _clean_f32(seqs), _clean_f32(geos)
    if s.shape[0] == 0:
        return np.zeros((0, 8), dtype=np.float32)
    r_log = np.diff(s[:, 0, :], axis=1)
    sigma20 = r_log[:, 39:59].std(1)
    bar_atr = (np.abs(s[:, 1, 59]) / 5.0) / (np.maximum(g[:, 32], 0.15) * np.maximum(s[:, 5, 59], 0.25))
    valid_bar = (g[:, 32] >= 0.25) & (s[:, 5, 59] >= 0.40)
    atr_pct = np.clip(np.where(valid_bar, 0.7 * 1.45 * sigma20 + 0.3 * bar_atr, 1.45 * sigma20), 0.012, 0.12)
    return np.stack([
        np.clip((s[:, 1, 59] / 5.0) / atr_pct, -4.0, 5.0),
        np.clip((g[:, 16] / 100.0) / (atr_pct * math.sqrt(15.0)), 0.0, 6.0),
        np.clip((s[:, 0, 45:59].max(1) - s[:, 0, 59]) / atr_pct, 0.0, 8.0),
        np.clip(r_log[:, 49:59].std(1) / (r_log[:, 19:49].std(1) + 1e-4), 0.2, 3.0),
        np.clip((g[:, 6] / 100.0) / (atr_pct * 4.0), 0.0, 8.0),
        np.clip((np.maximum(s[:, 9, 59] / 5.0, 0.0) + 0.5 * np.maximum(s[:, 10, 59] / 3.0, 0.0)) / atr_pct, 0.0, 8.0),
        np.clip(np.maximum(s[:, 0, 59] - s[:, 0, 54], 0.0) / (atr_pct * 2.2) * (0.5 + 0.5 * np.maximum(s[:, 5, 59] - 1.5, 0.0)) * (0.5 + 0.5 * np.maximum(s[:, 6, 59], 0.0)), 0.0, 8.0),
        np.clip(np.maximum(s[:, 10, 54:59].max(1) / 3.0, 0.0) / atr_pct * np.maximum(s[:, 5, 56:60].max(1) - 1.2, 0.0) * (0.5 + np.maximum(-s[:, 7, 56:60], 0.0).mean(1)), 0.0, 10.0),
    ], axis=1).astype(np.float32)


def derive_spectral_path_features(seqs: np.ndarray, geos: np.ndarray) -> np.ndarray:
    """8-dim causal Haar-wavelet, Kaufman-ER & volume-entropy features."""
    s = _clean_f32(seqs)
    n = s.shape[0]
    if n == 0:
        return np.zeros((0, 8), dtype=np.float32)
    eps4, eps6, inv_s2 = np.float32(1e-4), np.float32(1e-6), np.float32(0.70710677)
    c, dv, sdv, v2p = s[:, 0, :], s[:, 6, :], s[:, 7, :], s[:, 8, :]
    r = np.diff(c, axis=1)
    x1 = c[:, 28:60].reshape(n, 16, 2)
    a1, d1 = (x1[:, :, 0] + x1[:, :, 1]) * inv_s2, (x1[:, :, 1] - x1[:, :, 0]) * inv_s2
    x2 = a1.reshape(n, 8, 2)
    a2, d2 = (x2[:, :, 0] + x2[:, :, 1]) * inv_s2, (x2[:, :, 1] - x2[:, :, 0]) * inv_s2
    x3 = a2.reshape(n, 4, 2)
    d3 = (x3[:, :, 1] - x3[:, :, 0]) * inv_s2
    e1, e2, e3 = (d1 * d1).mean(1), (d2 * d2).mean(1), (d3 * d3).mean(1)
    path20, path40 = np.abs(r[:, 39:59]).sum(1) + eps4, np.abs(r[:, 19:59]).sum(1) + eps4
    w_v = np.maximum(v2p[:, 40:60], eps4)
    q = w_v / w_v.sum(1, keepdims=True)
    wt = np.float32(0.25) + v2p[:, 40:60]
    pos_imp, neg_imp = (np.maximum(sdv[:, 40:60], 0.0) * wt).sum(1), (np.maximum(-sdv[:, 40:60], 0.0) * wt).sum(1)
    e_vol = (dv[:, 40:60] * (np.float32(0.5) + v2p[:, 40:60])) ** 2
    return np.stack([
        np.clip(np.log((e1 + eps6) / (e3 + eps6)), -4.0, 4.0),
        np.clip((d1[:, 12:16] ** 2).mean(1) / (e1 + e2 + e3 + eps6), 0.0, 2.5),
        np.clip(np.abs(c[:, 59] - c[:, 39]) / path20, 0.0, 1.0),
        np.clip(np.abs(c[:, 59] - c[:, 19]) / path40, 0.0, 1.0),
        np.clip((path40 - np.maximum(c[:, 59] - c[:, 19], 0.0)) / path40, 0.0, 1.0),
        np.clip(-(q * np.log(q)).sum(1) / np.float32(math.log(20.0)), 0.0, 1.0),
        np.clip((pos_imp - neg_imp) / (pos_imp + neg_imp + eps4), -1.0, 1.0),
        np.clip((e_vol * (sdv[:, 40:60] < 0.0)).sum(1) / (e_vol.sum(1) + eps4), 0.0, 1.0),
    ], axis=1).astype(np.float32)


def compute_ood_coherence(z_np: np.ndarray, twin_embs: np.ndarray) -> np.ndarray:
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
    s, g = _clean_f32(seqs), _clean_f32(geos)
    heavy_yin = (s[:, 1, :] <= -0.175) & ((s[:, 6, :] >= 0.30) | (s[:, 8, :] >= 0.80))
    tall_hat = ((s[:, 3, :] / np.maximum(s[:, 5, :], 0.1)) >= 0.50) & (s[:, 5, :] >= 1.8) & (s[:, 6, :] >= 0.37) & (s[:, 1, :] <= 0.05)
    trauma = heavy_yin | tall_hat
    old_t, fresh_t = trauma[:, 40:55].any(1), trauma[:, 55:60].any(1)
    vol_dry = (s[:, 8, 55:59].mean(1) <= 0.50) | ((s[:, 6, 55:60] < 0.0).sum(1) >= 3)
    price_stab = (s[:, 0, 55:60].std(1) <= 0.035) & (s[:, 10, 55:60].min(1) >= -0.12)
    floor_held = ((g[:, 15] >= -2.0) | (g[:, 12] >= 0.0)) & (s[:, 10, 59] >= -0.09)
    is_dig = (old_t & (~fresh_t) & vol_dry & price_stab & floor_held).astype(np.float32)

    repaired = (s[:, 1, 59] >= 0.18) & (s[:, 6, 59] >= 0.20) & (s[:, 0, 55:59].max(1) <= 0.0)
    unrep = (fresh_t & (~repaired)).astype(np.float32)
    floor_brk = ((s[:, 10, 59] < -0.15) & (s[:, 9, 59] < -0.25)).astype(np.float32)
    pen = 0.30 * unrep + 0.25 * g[:, 46] + 0.25 * g[:, 47] + 0.12 * g[:, 41] + 0.08 * floor_brk * (1.0 - is_dig)
    if include_full_traps:
        pen = pen + 0.25 * g[:, 43] * (1.0 - 0.65 * is_dig) + 0.20 * g[:, 44] * (1.0 - 0.50 * is_dig) + 0.15 * g[:, 45] + 0.40 * np.clip(g[:, 40] - 0.45, 0.0, 0.55)
    return pen.astype(np.float32), is_dig


def _eval_lgbm_tree(node: Any, X: np.ndarray, idx: np.ndarray, out: np.ndarray) -> None:
    if len(idx) == 0:
        return
    if isinstance(node, (int, float)):
        out[idx] += float(node)
        return
    if isinstance(node, list):
        go_l = X[idx, int(node[0])] <= float(node[1])
        _eval_lgbm_tree(node[2], X, idx[go_l], out)
        _eval_lgbm_tree(node[3], X, idx[~go_l], out)
        return
    if "leaf_value" in node:
        out[idx] += float(node["leaf_value"])
        return
    go_l = X[idx, int(node["split_feature"])] <= float(node["threshold"])
    _eval_lgbm_tree(node["left_child"], X, idx[go_l], out)
    _eval_lgbm_tree(node["right_child"], X, idx[~go_l], out)


def _predict_lgbm_bag(trees_per_bag: List[List[Any]], X: np.ndarray) -> np.ndarray:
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
    for g in ("S", "A", "B", "C"):
        if score >= c[g]:
            return g
    return "D"


_STEM_SPECS = (("b1", 0, 1), ("b3", 1, 1), ("b5", 2, 1), ("bd2", 4, 2), ("bd4", 8, 4), ("bd8", 16, 8))


class PerfectChartModelBundle:
    """Loaded Dual-Tower (Pure-NumPy 1D Multi-Proto + Pure-JSON Bagging-PU Trees) + Twin Bank."""

    def __init__(self, model_dir: Path):
        self.model_dir = Path(model_dir)
        npz_path, tree_path, cal_path = (
            self.model_dir / "encoder_and_heads_np.npz",
            self.model_dir / "lgbm_trees.json",
            self.model_dir / "calibration_and_twins.json",
        )
        if not (npz_path.is_file() and tree_path.is_file() and cal_path.is_file()):
            raise FileNotFoundError(f"Incomplete model package under {self.model_dir}")

        self.calib = json.loads(cal_path.read_text(encoding="utf-8"))
        self.version = str(self.calib.get("version", "pc_v1"))
        self.trained_on_gpu = str(self.calib.get("trained_on_gpu", "unknown"))
        self.sub_labels: Dict[str, List[str]] = self.calib.get("sub_prototype_labels", SUB_PROTOTYPE_LABELS)
        self.schema_version = int(self.calib.get("schema_version", 1))
        self.t1_arch = str(self.calib.get("t1_arch", "seq_only_v1"))
        self.ctx_dim = int(self.calib.get("ctx_dim", 0))
        self.ctx_embed_dim = int(self.calib.get("ctx_embed_dim", 32 if self.t1_arch == "dual_ctx_concat_v2" else 0))
        self.ctx_clip = float(self.calib.get("ctx_clip", 5.0))
        cm, cs = self.calib.get("ctx_mean"), self.calib.get("ctx_std")
        self.ctx_mean = np.asarray(cm, dtype=np.float64) if cm is not None else np.zeros(self.ctx_dim, dtype=np.float64)
        self.ctx_std = np.maximum(np.asarray(cs, dtype=np.float64), 1e-6) if cs is not None else np.ones(self.ctx_dim, dtype=np.float64)
        self.t2_feature_blocks: Optional[List[str]] = self.calib.get("t2_feature_blocks")
        self.t2_expected_dim = int(self.calib.get("t2_expected_dim", 0))
        self.high_precision = self.schema_version >= 2
        self.requires_ctx = self.t1_arch == "dual_ctx_concat_v2" or (self.t2_feature_blocks is not None and "ctx" in self.t2_feature_blocks)

        raw_w = np.load(npz_path, allow_pickle=False)
        self.w: Dict[str, np.ndarray] = {k: raw_w[k].astype(np.float32) for k in raw_w.files}
        self.trees: Dict[str, List[List[Dict[str, Any]]]] = json.loads(tree_path.read_text(encoding="utf-8"))

        self.twin_embs: Dict[str, np.ndarray] = {}
        self.twin_meta: Dict[str, List[Dict[str, Any]]] = {}
        bank = self.calib.get("twins_bank", {})
        for s in STRATEGIES:
            items = bank.get(s, [])
            if items:
                mat = np.asarray([it["emb"] for it in items], dtype=np.float32)
                self.twin_embs[s] = mat / np.maximum(np.linalg.norm(mat, axis=1, keepdims=True), 1e-8)
                self.twin_meta[s] = [
                    {"code6": it["code6"], "name": it["name"], "anchor_date": it["anchor_date"],
                     "sub_prototype": it.get("sub_prototype", ""), "note": it.get("note", "")}
                    for it in items
                ]
            else:
                self.twin_embs[s], self.twin_meta[s] = np.zeros((0, 64), dtype=np.float32), []

    def _encode_batch(self, x: np.ndarray) -> np.ndarray:
        w, hp = self.w, self.high_precision
        h = np.concatenate([_conv1d(x, w[f"encoder.{nm}.weight"], w[f"encoder.{nm}.bias"], padding=pad, dilation=dil) for nm, pad, dil in _STEM_SPECS], axis=1)
        h = _gelu(_group_norm(h, w["encoder.stem_gn.weight"], w["encoder.stem_gn.bias"], 8, high_precision=hp), high_precision=hp)
        if hp:
            h = h.astype(np.float32)
        for bi, dil in enumerate((1, 2, 4, 1)):
            p = f"encoder.blocks.{bi}."
            r = _gelu(_group_norm(_conv1d(h, w[p + "conv1.weight"], w[p + "conv1.bias"], dil, dil), w[p + "gn1.weight"], w[p + "gn1.bias"], 8, high_precision=hp), high_precision=hp)
            if hp:
                r = r.astype(np.float32)
            r = _group_norm(_conv1d(r, w[p + "conv2.weight"], w[p + "conv2.bias"], 1, 1), w[p + "gn2.weight"], w[p + "gn2.bias"], 8, high_precision=hp)
            se = _gelu(_conv1d(r.mean(axis=-1, keepdims=True), w[p + "se.1.weight"], w[p + "se.1.bias"]), high_precision=hp)
            if hp:
                se = se.astype(np.float32)
            se = _sigmoid(_conv1d(se, w[p + "se.3.weight"], w[p + "se.3.bias"]))
            h = _gelu(h + r * se, high_precision=hp)
            if hp:
                h = h.astype(np.float32)
        h_rec = h[:, :, -12:]
        a = np.tanh(_conv1d(h_rec, w["encoder.attn_pool.0.weight"], w["encoder.attn_pool.0.bias"]))
        a = _softmax(_conv1d(a, w["encoder.attn_pool.2.weight"], w["encoder.attn_pool.2.bias"]), axis=-1)
        feat = np.concatenate([h[:, :, -1], (h_rec * a).sum(axis=-1), h.mean(axis=-1)], axis=-1)
        out = _mlp_ln_gelu(feat, w, "encoder.out_proj.", hp)
        return out if hp else out.astype(np.float32)

    def _encode_ctx(self, ctx: np.ndarray) -> np.ndarray:
        c64 = np.nan_to_num(np.asarray(ctx, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        cn = np.clip((c64 - self.ctx_mean[None, :]) / self.ctx_std[None, :], -self.ctx_clip, self.ctx_clip)
        return _mlp_ln_gelu(cn if self.high_precision else cn.astype(np.float32), self.w, "ctx_proj.", self.high_precision)

    def _head_forward(self, h: np.ndarray, strategy: str, temp_t1: float = 1.0) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        w, hp, p = self.w, self.high_precision, f"heads.{strategy}."
        z = _mlp_ln_gelu(h, w, p + "proj.", hp)
        z = z / np.maximum(np.linalg.norm(z, axis=-1, keepdims=True), 1e-8)
        protos = w[p + "prototypes"].astype(np.float64) if hp else w[p + "prototypes"]
        protos = protos / np.maximum(np.linalg.norm(protos, axis=-1, keepdims=True), 1e-8)
        sims = z @ protos.T
        logit = _linear(np.concatenate([z, sims], axis=-1), w[p + "pu_head.weight"], w[p + "pu_head.bias"], high_precision=hp).squeeze(-1)
        return z, sims, _sigmoid(logit / max(float(temp_t1), 1e-3)), logit

    def _assemble_t2_input(self, seqs_f32: np.ndarray, geos_f32: np.ndarray, ctx_f32: Optional[np.ndarray]) -> np.ndarray:
        if len(seqs_f32) == 0:
            return np.zeros((0, self.t2_expected_dim if self.t2_expected_dim > 0 else geos_f32.shape[1]), dtype=np.float32)
        builders = {
            "geo48": lambda: geos_f32,
            "traj16": lambda: derive_trajectory_features(seqs_f32, geos_f32),
            "traj8_v2": lambda: derive_trajectory_v2_features(seqs_f32, geos_f32),
            "elas8": lambda: derive_elasticity_features(seqs_f32, geos_f32),
            "spec8": lambda: derive_spectral_path_features(seqs_f32, geos_f32),
        }
        if self.t2_feature_blocks:
            parts: List[np.ndarray] = []
            for blk in self.t2_feature_blocks:
                if blk == "ctx":
                    if ctx_f32 is None or ctx_f32.shape[1] != self.ctx_dim:
                        raise ValueError(f"Model {self.version} requires ctx of shape (N, {self.ctx_dim})")
                    parts.append(ctx_f32)
                elif blk in builders:
                    parts.append(builders[blk]())
                else:
                    raise ValueError(f"Unknown t2_feature_block: {blk}")
            t2_in = np.concatenate(parts, axis=1)
            if self.t2_expected_dim > 0 and t2_in.shape[1] != self.t2_expected_dim:
                raise ValueError(f"T2 dim mismatch: got {t2_in.shape[1]}, expected {self.t2_expected_dim}")
            return t2_in
        t2_parts = [geos_f32]
        for flag, key in (("use_trajectory_features", "traj16"), ("use_elasticity_features", "elas8"), ("use_spectral_path_features", "spec8")):
            if self.calib.get(flag):
                t2_parts.append(builders[key]())
        return np.concatenate(t2_parts, axis=1) if len(t2_parts) > 1 else geos_f32

    def predict_batch(
        self, seqs: np.ndarray, geos: np.ndarray, ctx: Optional[np.ndarray] = None,
        batch_size: int = 512, top_k_twins: int = 3,
    ) -> Dict[str, Dict[str, Any]]:
        """Run all 5 independent strategy rulers on (N, 16, 60) + (N, 48) [+ optional (N, ctx_dim)]."""
        n = len(seqs)
        seqs_f32, geos_f32 = _clean_f32(seqs), _clean_f32(geos)
        ctx_f32: Optional[np.ndarray] = None
        if self.requires_ctx:
            if ctx is None:
                raise ValueError(f"Model {self.version} ({self.t1_arch}) requires non-None ctx of shape (N, {self.ctx_dim})")
            ctx_f32 = _clean_f32(ctx)
            if ctx_f32.ndim != 2 or ctx_f32.shape != (n, self.ctx_dim):
                raise ValueError(f"Invalid ctx shape {ctx_f32.shape}; expected ({n}, {self.ctx_dim})")

        h_list = [self._encode_batch(seqs_f32[s0 : s0 + batch_size]) for s0 in range(0, n, batch_size)]
        h_all = np.concatenate(h_list, axis=0) if h_list else np.zeros((0, 128), dtype=np.float64 if self.high_precision else np.float32)
        if self.t1_arch == "dual_ctx_concat_v2" and n > 0:
            assert ctx_f32 is not None
            h_all = np.concatenate([h_all, self._encode_ctx(ctx_f32)], axis=-1)

        if n > 0:
            t2_in = self._assemble_t2_input(seqs_f32, geos_f32, ctx_f32)
            if self.high_precision:
                t2_in = t2_in.astype(np.float64)
            fresh_pen, dig_pit = compute_fresh_and_digested(seqs_f32, geos_f32, include_full_traps=bool(self.calib.get("use_full_fresh_traps", False)))
        else:
            t2_in = geos_f32
            fresh_pen = dig_pit = np.zeros(0, dtype=np.float32)

        dirty_pen = (
            0.28 * geos_f32[:, 43] + 0.22 * geos_f32[:, 47] + 0.18 * geos_f32[:, 46] + 0.14 * geos_f32[:, 42]
            + 0.12 * geos_f32[:, 44] + 0.10 * geos_f32[:, 45] + 0.12 * geos_f32[:, 41] + np.clip(geos_f32[:, 40] * 0.25, 0.0, 0.18)
        )

        out: Dict[str, Dict[str, Any]] = {}
        for sname in STRATEGIES:
            if n == 0:
                out[sname] = {"scores": np.zeros(0, dtype=np.float32), "proto_idx": np.zeros(0, dtype=np.int32), "twins": []}
                continue
            cal = self.calib["calibration"][sname]
            temp_t1, temp_t2 = float(cal.get("temp_t1", 1.0)), float(cal.get("temp_t2", 1.0))
            z_np, sims_np, p1_np, logit1_np = self._head_forward(h_all, sname, temp_t1=temp_t1)
            p2_raw = _predict_lgbm_bag(self.trees[sname], t2_in)

            if "meta_weights" in cal:
                mw, mb = np.asarray(cal["meta_weights"], dtype=np.float64), float(cal.get("meta_bias", 0.0))
                z0 = np.clip(logit1_np.astype(np.float64) / max(temp_t1, 1e-3), -6.0, 6.0)
                z1 = np.clip(_logit(p2_raw.astype(np.float64)) / max(temp_t2, 1e-3), -6.0, 6.0)
                s_part = np.partition(sims_np.astype(np.float64), -2, axis=-1)[:, -2:]
                cols = [z0, z1, s_part[:, 1], s_part[:, 1] - s_part[:, 0], np.minimum(z0, z1), fresh_pen.astype(np.float64), dig_pit.astype(np.float64)]
                if len(mw) >= 8:
                    ood_raw = compute_ood_coherence(z_np, self.twin_embs[sname])
                    cols.append(np.clip((ood_raw - float(cal.get("ood_mu", 0.0))) / max(float(cal.get("ood_sd", 1.0)), 1e-4), -4.0, 4.0))
                raw_sc = np.column_stack(cols) @ mw + mb
            else:
                p2_np = _sigmoid(_logit(p2_raw) / max(temp_t2, 1e-3)).astype(np.float32) if abs(temp_t2 - 1.0) > 1e-6 else p2_raw
                t1_sc = 0.5 * np.clip((sims_np.max(axis=-1) + 0.2) / 1.2, 0.0, 1.0) + 0.5 * p1_np
                raw_sc = float(cal.get("alpha_t1", 0.45)) * t1_sc + float(cal.get("alpha_t2", 0.55)) * p2_np - dirty_pen

            if "knots_x" in cal and "knots_y" in cal:
                score100 = np.clip(np.interp(raw_sc.astype(np.float64), np.asarray(cal["knots_x"], dtype=np.float64), np.asarray(cal["knots_y"], dtype=np.float64)), 0.0, 100.0).astype(np.float32)
            else:
                lo, hi = float(cal["lo_anchor"]), float(cal["hi_anchor"])
                score100 = np.clip(30.0 + 58.0 * (raw_sc - lo) / max(hi - lo, 1e-4), 0.0, 100.0).astype(np.float32)

            t_mat, t_meta = self.twin_embs[sname], self.twin_meta[sname]
            if len(t_mat) > 0:
                cos_mat = z_np @ t_mat.T
                k_eff = min(top_k_twins, len(t_mat))
                top_idx = np.argpartition(-cos_mat, kth=k_eff - 1, axis=1)[:, :k_eff]
                twins_all = [
                    [
                        {k: t_meta[int(ci)][k] for k in ("code6", "name", "anchor_date", "sub_prototype")} | {"sim": round(float(cos_mat[i, int(ci)]), 3)}
                        for ci in top_idx[i][np.argsort(-cos_mat[i, top_idx[i]])]
                    ]
                    for i in range(n)
                ]
            else:
                twins_all = [[] for _ in range(n)]
            out[sname] = {"scores": score100, "proto_idx": np.argmax(sims_np, axis=-1).astype(np.int32), "twins": twins_all}
        return out
