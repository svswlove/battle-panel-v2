# -*- coding: utf-8 -*-
r"""tools/mainline_v3.py · 0AMV 主线雷达 v3 完整开源引擎（Track 1 / Track 2 / Track 3 因果实现）

职责
----
基于只读本地库（`amv_board.db` / `ths_board.db` / `track_pool.db` + 可选 `stock_names.json`），
以纯 NumPy / Pandas 因果算法每日产出 `amv_mainline_v3_latest.json`，专供 `panel-v2` `sector` 插件消费：
  - Track 1：Layer 1A Ex-TopK 反寄生 + Layer 1B 核心驱动股归因竞争 + Layer 1C 两级连续相似度主题聚类（`macro_themes`）。
  - Track 2：同层级独立稀缺定级 + `mkt_state3` 大盘三态自适应收口 + 五段严格因果生命周期状态机与 4 因子拥挤预警。
  - Track 3：60 日市场中性 `ew20 >= 0.40` 价格联动纯化 + U40 主龙与 `<40亿` 微盘显式分流 + `M5` 容量趋势中军 + 描述性梯队健康度。

依赖与隔离
----------
  - 模块 import 期纯 Python 标准库；运行计算时延迟导入 `numpy` / `pandas`（安装：`pip install -r requirements-full.txt`）。
  - 所有 SQLite 连接严格 `mode=ro` 只读；绝不覆盖 `amv_mainline_latest.json`（v2 隔离）。

用法
----
  python tools/mainline_v3.py --data-dir D:\mydata --out D:\mydata\panel\amv_mainline_v3_latest.json
  python tools/mainline_v3.py --asof 2026-12-10 --no-write
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

np: Any = None
pd: Any = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_DATA_DIR") or (WS / "data"))
AMV_DB = DATA_DIR_DEFAULT / "amv_board.db"
THS_DB = DATA_DIR_DEFAULT / "ths_board.db"
TRACK_DB = DATA_DIR_DEFAULT / "track_pool.db"
NAMES_JSON = DATA_DIR_DEFAULT / "stock_names.json"
DEFAULT_OUT = DATA_DIR_DEFAULT / "panel" / "amv_mainline_v3_latest.json"
FORBIDDEN_OUT_NAME = "amv_mainline_latest.json"

_NON_THEME_CONCEPT_KEYWORDS = (
    "融资融券", "转融券", "沪股通", "深股通", "陆股通", "富时罗素", "MSCI", "标普道琼斯",
    "含可转债", "可转债", "ST板块", "风险警示", "昨日涨停", "昨日连板", "昨日触板",
    "同花顺漂亮", "百元股", "破净股", "高股息", "参股新三板", "新股", "次新股",
    "地方国企", "央企国企", "股权转让", "举牌", "回购", "增持", "减持", "业绩预增",
    "证金持股", "汇金持股", "社保重仓", "QFII", "北向重仓",
)


def _ensure_np_pd() -> None:
    global np, pd
    if np is not None and pd is not None:
        return
    try:
        import numpy as _np  # noqa: PLC0415
        import pandas as _pd  # noqa: PLC0415
    except ImportError as exc:
        raise RuntimeError(
            "0AMV 主线雷达 v3 完整版需要 numpy 与 pandas，请先安装：pip install -r requirements-full.txt"
        ) from exc
    np = _np
    pd = _pd


def _in_warning_scope(code: str, name: str) -> bool:
    nm = str(name or "")
    return not any(kw in nm for kw in _NON_THEME_CONCEPT_KEYWORDS)


def _is_custom_code(code: str) -> bool:
    return str(code or "").startswith("999")


def _load_track_panel_df(track_db: Path, start_ymd: str, end_ymd: str, codes: List[str]):
    """纯只读 SQLite 装载个股 OHLCV + 流通股本（替代私有 track_data.get_panel）。"""
    c_tp = _ro_conn(track_db)
    try:
        cols = {r[1] for r in c_tp.execute("PRAGMA table_info(kline)")}
        has_amt = "amount" in cols
        has_high = "high" in cols
        has_low = "low" in cols
        amt_expr = "amount" if has_amt else "(close * vol)"
        high_expr = "high" if has_high else "close"
        low_expr = "low" if has_low else "close"

        frames = []
        chunk = 400
        for i in range(0, len(codes), chunk):
            batch = codes[i:i + chunk]
            if not batch:
                continue
            ph = ",".join("?" * len(batch))
            df_c = pd.read_sql(
                f"SELECT ts_code, trade_date, close, {high_expr} AS high, {low_expr} AS low, {amt_expr} AS amount "
                f"FROM kline WHERE trade_date>=? AND trade_date<=? AND ts_code IN ({ph})",
                c_tp,
                params=(start_ymd, end_ymd, *batch),
            )
            if len(df_c):
                frames.append(df_c)
        if not frames:
            return pd.DataFrame(columns=["ts_code", "trade_date", "close", "close_raw", "high", "low", "amount", "float_shares"])
        df = pd.concat(frames, ignore_index=True)
        df["close_raw"] = df["close"].astype(float)

        # 若库内有 float_anchor 则映射流通股本（股）
        tbls = {r[0] for r in c_tp.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        fmap: Dict[str, float] = {}
        if "float_anchor" in tbls:
            fa_cols = {r[1] for r in c_tp.execute("PRAGMA table_info(float_anchor)")}
            code_col = "ts_code" if "ts_code" in fa_cols else ("code" if "code" in fa_cols else "")
            if code_col and "float_shares" in fa_cols:
                for c, sh in c_tp.execute(f"SELECT {code_col}, float_shares FROM float_anchor"):
                    if sh is not None and float(sh) > 0:
                        fmap[str(c).split(".")[0].zfill(6)] = float(sh)
        df["float_shares"] = df["ts_code"].str[:6].map(fmap).astype(float)
        return df
    finally:
        c_tp.close()

UNMAP_CODES = ("BK9999",)

GRADE_ID_TO_NAME = {0: "D", 1: "C", 2: "B", 3: "A", 4: "S"}
GRADE_NAME_TO_ID = {v: k for k, v in GRADE_ID_TO_NAME.items()}

LIFECYCLE_ID_TO_NAME = {
    0: "NON",
    1: "EMERGING",
    2: "MAIN_UP",
    3: "BENIGN_PULLBACK",
    4: "CROWDED_WARN",
    5: "TRUE_BROKEN",
}
LIFECYCLE_ID_TO_CN = {
    0: "休整观察",
    1: "起势萌芽",
    2: "主升发酵",
    3: "良性回调",
    4: "高位拥挤预警",
    5: "真退潮",
}
CTYPE_ID_TO_NAME = {0: "none", 1: "true_broken", 2: "passive_faded"}

ECH_NONE, ECH_LONE, ECH_MID, ECH_FULL = 0, 1, 2, 3
ECH_ID_TO_CN = {0: "无梯队", 1: "孤龙独舞", 2: "中军带队", 3: "梯队齐涨"}

# ==============================================================================
# FROZEN INTEGRATED PARAMETERS (Red-Team 6/6 Verified Production Config)
# ==============================================================================
INTEGRATED_FROZEN_CFG: Dict[str, Any] = {
    "version": "ml_v3.1_prod",
    "v31_patch": "20261215-h1-h3-h5-h7-h8",
    "track1": {
        "l1a": {
            "name": "L1A_Balanced",
            "rb_min": 0.45,
            "r5_min": 0.0,
            "t3_cap_c": 0.42,
            "t3_cap_l": 0.62,
            "t3_l_min_nv": 10,
            "u40_min_c": 6,
            "l23_soft_penalty_pts": 3.0,
        },
        "l1b": {
            "name": "L1B_Balanced",
            "pr_max": 0.85,
            "pur_max": 0.12,
            "eff_max": 0.75,
            "l1a_fail_damping": 0.35,
        },
        "l1c": {
            "name": "L1C_Balanced",
            "tau_l1": 0.45,
            "tau_l2": 0.32,
            "sim_weights": {"w1": 0.40, "w2": 0.25, "w3": 0.20, "w4": 0.15},
            "regime_caps": {"多": 8, "转换_amv多": 5, "转换_amv空": 3, "空": 3},
        },
    },
    "track2": {
        "version": "ml_v3_t2_frozen_c17",
        "score_weights": {
            "rel_d5": 0.15,
            "resid_5d": 0.10,
            "ex_ret_10d": 0.15,
            "zt_ratio_5d": 0.10,
            "ex_topK_rel_breadth_5d": 0.20,
            "clv_ratio_5d_stk": 0.15,
            "ws_5d": 0.15,
        },
        "tier_score_thresholds": {
            "S_bull": 86.0,
            "S_trans": 88.0,
            "S_bear": 90.0,
            "A_bull": 75.0,
            "A_trans": 79.0,
            "A_bear": 83.0,
        },
        "u40_concept_min": 5,
        "u40_l23_min": 4,
        "l23_zt_shrink_m": 10.0,
        "zombie_b_score_floor": 40.0,
        "zombie_b_amv_neg_floor": 45.0,
        "em": {
            "em_ex3_min": 0.3,
            "em_ex5_min": 0.3,
            "em_rb_min": 0.50,
            "em_ig_ex3": 0.3,
            "em_ig_rb1": 0.52,
            "em_ig_vr": 1.15,
            "rk_ws_em_min": 0.25,
            "em_p250_max": 0.76,
            "em_bias_max": 5.0,
            "em_max_days": 3,
        },
        "est": {"est_ex5_min": 0.5, "est_rb_min": 0.52, "rk_ws_est_min": 0.15},
        "pb": {"pb_vr520_max": 1.02, "pb_vr120_max": 1.00, "pb_p250_max": 0.76, "rk_ws_pb_min": 0.35},
        "crowd": {
            "w1": 0.42,
            "w2": 0.22,
            "w3": 0.16,
            "w4": 0.20,
            "crowd_thr": 55.0,
            "calm_floor": 0.25,
        },
        "exit": {
            "exit_dd_sev": -9.0,
            "brk_p250_min": 0.75,
            "brk_bias_min": 5.0,
            "brk_vr_min": 1.15,
            "cool_days": 5,
            "cool_days_sys": 2,
            "sys_mkt_ret_th": -1.5,
        },
    },
    "track3": {
        "link_ew20_min": 0.40,
        "role_redline_veto": True,
        "mid_mode": "M5_calm_dilutefree",
        "mid_bias_cap": 20.0,
        "mid_ret15_cap": 45.0,
        "mid_mc_cap": 1,
        "ech_weights": {"w_l": 0.20, "w_m": 0.30, "w_b": 0.25, "w_a": 0.25},
        "ech_thresholds": {"br_full": 0.45, "eh_full": 55.0, "br_mid": 0.40, "act_mid": 0.40},
    },
}


def log(msg: str) -> None:
    print(f"[ml-v3-proto {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _ro_conn(path: Path | str) -> sqlite3.Connection:
    uri = "file:%s?mode=ro" % str(path).replace("\\", "/")
    return sqlite3.connect(uri, uri=True)


def _f(v: Any, nd: int = 2) -> Optional[float]:
    if v is None:
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fv):
        return None
    return round(fv, nd)


def _load_stock_names_file() -> Dict[str, str]:
    out: Dict[str, str] = {}
    if NAMES_JSON.is_file():
        try:
            raw = json.loads(NAMES_JSON.read_text(encoding="utf-8"))
            for k, v in (raw.get("names") or {}).items():
                if v:
                    out[str(k)] = str(v)
        except Exception:
            pass
    return out


# ==============================================================================
# Pure NumPy / Pandas 3.0 Causal Array Helpers
# ==============================================================================
def _ref_k(x: np.ndarray, k: int, fill: Any = math.nan) -> np.ndarray:
    if k <= 0:
        return x.copy()
    out = np.full_like(x, fill)
    if k < x.shape[0]:
        out[k:] = x[:-k]
    return out


def _rolling_mean_2d(x: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    T, M = x.shape
    out = np.full((T, M), np.nan, dtype=np.float64)
    if T == 0:
        return out
    fin = np.isfinite(x)
    xv = np.where(fin, x, 0.0)
    cs = np.zeros((T + 1, M), dtype=np.float64)
    cc = np.zeros((T + 1, M), dtype=np.int32)
    np.cumsum(xv, axis=0, out=cs[1:])
    np.cumsum(fin.astype(np.int32), axis=0, out=cc[1:])
    k = min(w - 1, T)
    if k > 0:
        with np.errstate(divide="ignore", invalid="ignore"):
            out[:k] = np.where(cc[1 : k + 1] >= min_p, cs[1 : k + 1] / np.maximum(cc[1 : k + 1], 1), np.nan)
    if T >= w:
        sw = cs[w:] - cs[:-w]
        cw = cc[w:] - cc[:-w]
        with np.errstate(divide="ignore", invalid="ignore"):
            out[w - 1 :] = np.where(cw >= min_p, sw / np.maximum(cw, 1), np.nan)
    return out


def _rolling_sum_2d(x: np.ndarray, w: int, min_p: int = 1) -> np.ndarray:
    T, M = x.shape
    out = np.full((T, M), np.nan, dtype=np.float64)
    if T == 0:
        return out
    fin = np.isfinite(x)
    xv = np.where(fin, x, 0.0)
    cs = np.zeros((T + 1, M), dtype=np.float64)
    cc = np.zeros((T + 1, M), dtype=np.int32)
    np.cumsum(xv, axis=0, out=cs[1:])
    np.cumsum(fin.astype(np.int32), axis=0, out=cc[1:])
    k = min(w - 1, T)
    if k > 0:
        out[:k] = np.where(cc[1 : k + 1] >= min_p, cs[1 : k + 1], np.nan)
    if T >= w:
        out[w - 1 :] = np.where((cc[w:] - cc[:-w]) >= min_p, cs[w:] - cs[:-w], np.nan)
    return out


def _rolling_max_2d(x: np.ndarray, w: int) -> np.ndarray:
    T, M = x.shape
    out = np.full((T, M), np.nan, dtype=np.float64)
    if T == 0:
        return out
    xf = np.where(np.isfinite(x), x, -np.inf)
    k = min(w - 1, T)
    if k > 0:
        acc = np.maximum.accumulate(xf[:k], axis=0)
        out[:k] = np.where(np.isfinite(acc), acc, np.nan)
    if T >= w:
        win = np.lib.stride_tricks.sliding_window_view(xf, w, axis=0)
        mx = win.max(axis=2)
        out[w - 1 :] = np.where(np.isfinite(mx), mx, np.nan)
    return out


def _count_bool_2d(cond: np.ndarray, w: int) -> np.ndarray:
    ci = cond.astype(np.int32)
    cs = np.zeros((ci.shape[0] + 1, ci.shape[1]), dtype=np.int32)
    np.cumsum(ci, axis=0, out=cs[1:])
    out = np.empty_like(ci)
    k = min(w, ci.shape[0])
    out[:k] = cs[1 : k + 1]
    if ci.shape[0] > w:
        out[w:] = cs[w + 1 :] - cs[1 : ci.shape[0] - w + 1]
    return out


def _streak_true_2d(cond: np.ndarray) -> np.ndarray:
    T, M = cond.shape
    out = np.zeros((T, M), dtype=np.int16)
    cur = np.zeros(M, dtype=np.int16)
    for t in range(T):
        cur = np.where(cond[t], cur + 1, 0)
        out[t] = cur
    return out


def _causal_roll_pct_2d(x: np.ndarray, window: int = 250, min_periods: int = 60) -> np.ndarray:
    D, S = x.shape
    out = np.full((D, S), np.nan, dtype=np.float64)
    for t in range(D):
        lo = max(0, t - window + 1)
        win = x[lo : t + 1]
        cur = x[t]
        fin = np.isfinite(win)
        cnt = fin.sum(axis=0)
        le = (win <= cur[None, :]) & fin
        lt = (win < cur[None, :]) & fin
        ok = (cnt >= min_periods) & np.isfinite(cur)
        out[t] = np.where(ok, 0.5 * (le.sum(axis=0) + lt.sum(axis=0)) / np.maximum(cnt, 1), np.nan)
    return out


def _rank_pct_by_level_pit(
    mat: np.ndarray,
    sec_levels: np.ndarray,
    present_mask: np.ndarray,
    custom_999_mask: np.ndarray,
) -> np.ndarray:
    """PIT-safe same-level cross-sectional percentile rank (non-999 reference distribution)."""
    D, S = mat.shape
    out = np.full((D, S), np.nan, dtype=np.float64)
    for lv in np.unique(sec_levels):
        cols = np.where(sec_levels == lv)[0]
        ref_cols = cols[~custom_999_mask[cols]]
        c999_cols = cols[custom_999_mask[cols]]
        sub_ref = mat[:, ref_cols].astype(np.float64)
        vm_ref = present_mask[:, ref_cols] & np.isfinite(sub_ref)
        df_ref = pd.DataFrame(np.where(vm_ref, sub_ref, np.nan))
        out[:, ref_cols] = df_ref.rank(axis=1, method="average", pct=True).to_numpy(dtype=np.float64)
        if len(c999_cols) > 0:
            sub_999 = mat[:, c999_cols].astype(np.float64)
            vm_999 = present_mask[:, c999_cols] & np.isfinite(sub_999)
            for t in range(D):
                rv = sub_ref[t][vm_ref[t]]
                if len(rv) == 0:
                    continue
                rv.sort()
                n_r = float(len(rv))
                for k_i, j in enumerate(c999_cols):
                    if not vm_999[t, k_i]:
                        continue
                    v = sub_999[t, k_i]
                    lt = np.searchsorted(rv, v, side="left")
                    le = np.searchsorted(rv, v, side="right")
                    out[t, j] = (0.5 * (lt + le) + 0.5) / (n_r + 1.0)
    return out


def _market_neutral_excess(R: np.ndarray, mkt: np.ndarray) -> np.ndarray:
    valid = np.isfinite(R) & np.isfinite(mkt[:, None])
    cnt = valid.sum(axis=0)
    M = R.shape[1]
    rm = np.divide(np.where(valid, R, 0.0).sum(axis=0), cnt, out=np.zeros(M), where=cnt > 0)
    mm = np.divide(np.where(valid, mkt[:, None], 0.0).sum(axis=0), cnt, out=np.zeros(M), where=cnt > 0)
    rc = np.where(valid, R - rm[None, :], 0.0)
    mc = np.where(valid, mkt[:, None] - mm[None, :], 0.0)
    cov = np.sum(rc * mc, axis=0)
    vm = np.sum(mc * mc, axis=0)
    beta = np.divide(cov, vm, out=np.ones(M), where=(vm > 1e-10) & (cnt >= 15))
    beta = np.clip(beta, 0.0, 2.5)
    return (R - beta[None, :] * mkt[:, None]).astype(np.float32)


def _unweighted_corr_sym(X: np.ndarray, min_obs: int = 10) -> np.ndarray:
    vx = np.isfinite(X)
    cx = vx.sum(axis=0)
    M = X.shape[1]
    mx = np.divide(np.where(vx, X, 0.0).sum(axis=0), cx, out=np.zeros(M), where=cx > 0)
    Xc = np.where(vx, X - mx[None, :], 0.0)
    nx = np.sqrt(np.sum(Xc * Xc, axis=0))
    den = np.outer(nx, nx)
    corr = np.divide(Xc.T @ Xc, den, out=np.zeros((M, M), dtype=np.float64), where=den > 1e-12)
    np.clip(corr, -1.0, 1.0, out=corr)
    corr[cx < min_obs, :] = 0.0
    corr[:, cx < min_obs] = 0.0
    np.fill_diagonal(corr, 1.0)
    return corr.astype(np.float32)


def _ew_corr_rect(X: np.ndarray, Y: np.ndarray, halflife: float = 10.0, min_obs: int = 10) -> np.ndarray:
    T, N1 = X.shape
    N2 = Y.shape[1]
    lam = math.log(2.0) / halflife
    w = np.exp(-lam * np.arange(T - 1, -1, -1, dtype=np.float64))
    w /= w.sum()
    sw = np.sqrt(w)[:, None]
    vx = np.isfinite(X)
    vy = np.isfinite(Y)
    wx = (w[:, None] * vx).sum(axis=0)
    wy = (w[:, None] * vy).sum(axis=0)
    mx = np.divide((np.where(vx, X, 0.0) * w[:, None]).sum(axis=0), wx, out=np.zeros(N1), where=wx > 1e-9)
    my = np.divide((np.where(vy, Y, 0.0) * w[:, None]).sum(axis=0), wy, out=np.zeros(N2), where=wy > 1e-9)
    Xc = np.where(vx, X - mx[None, :], 0.0) * sw
    Yc = np.where(vy, Y - my[None, :], 0.0) * sw
    nx = np.sqrt(np.sum(Xc * Xc, axis=0))
    ny = np.sqrt(np.sum(Yc * Yc, axis=0))
    den = np.outer(nx, ny)
    corr = np.divide(Xc.T @ Yc, den, out=np.zeros((N1, N2), dtype=np.float64), where=den > 1e-12)
    np.clip(corr, -1.0, 1.0, out=corr)
    corr[vx.sum(axis=0) < min_obs, :] = 0.0
    corr[:, vy.sum(axis=0) < min_obs] = 0.0
    return corr.astype(np.float32)


def _cosine_sim_cols(M: np.ndarray) -> np.ndarray:
    norms = np.sqrt(np.sum(M * M, axis=0))
    den = np.outer(norms, norms)
    sim = np.divide(M.T @ M, den, out=np.zeros((M.shape[1], M.shape[1]), dtype=np.float32), where=den > 1e-12)
    np.clip(sim, 0.0, 1.0, out=sim)
    np.fill_diagonal(sim, 1.0)
    return sim


def _avg_linkage_clusters(sim: np.ndarray, threshold: float) -> List[List[int]]:
    n = sim.shape[0]
    clusters: List[List[int]] = [[i] for i in range(n)]
    if n <= 1:
        return clusters
    active = list(range(n))
    sizes = {i: 1 for i in range(n)}
    smat = sim.astype(np.float64).copy()
    np.fill_diagonal(smat, -1.0)
    while len(active) > 1:
        sub = smat[np.ix_(active, active)]
        flat = int(np.argmax(sub))
        k = len(active)
        r, c = divmod(flat, k)
        if sub[r, c] < threshold:
            break
        ci, cj = active[r], active[c]
        if ci > cj:
            ci, cj = cj, ci
        si, sj = sizes[ci], sizes[cj]
        for ck in active:
            if ck == ci or ck == cj:
                continue
            ns = (si * smat[ci, ck] + sj * smat[cj, ck]) / (si + sj)
            smat[ci, ck] = ns
            smat[ck, ci] = ns
        smat[ci, ci] = -1.0
        clusters[ci].extend(clusters[cj])
        clusters[cj] = []
        sizes[ci] = si + sj
        active.remove(cj)
    return [clusters[i] for i in active]


# ==============================================================================
# Standalone Read-Only DB Loader (--asof --lookback) -> Unified Tensor Dict
# ==============================================================================
def _is_hs_a_ts(ts_code: str, bj_scope_mod: Any) -> bool:
    parts = ts_code.split(".")
    if len(parts) != 2:
        return False
    code6, mkt = parts
    if not bj_scope_mod.is_hs_a(code6):
        return False
    if mkt == "SH":
        return code6.startswith(("60", "68"))
    if mkt == "SZ":
        return code6.startswith(("00", "30"))
    return False


def _compute_ws_1d_matrix(ret_1d: np.ndarray, mcap_prev: np.ndarray, sec_mem_indices: List[np.ndarray]) -> np.ndarray:
    D = ret_1d.shape[0]
    S = len(sec_mem_indices)
    ws_1d = np.full((D, S), np.nan, dtype=np.float32)
    for j, idxs in enumerate(sec_mem_indices):
        if len(idxs) < 5:
            continue
        r = ret_1d[:, idxs].astype(np.float64)
        mc = mcap_prev[:, idxs].astype(np.float64)
        ok = np.isfinite(r) & np.isfinite(mc) & (mc > 0.0)
        for t in range(D):
            m = ok[t]
            n = int(m.sum())
            if n < 5:
                continue
            rv = r[t, m]
            mv = mc[t, m]
            k_top = max(1, int(round(n * 0.10)))
            k_bot = max(1, int(round(n * 0.40)))
            ord_m = np.argsort(mv)
            ws_1d[t, j] = float(rv[ord_m[-k_top:]].mean() - rv[ord_m[:k_bot]].mean())
    return ws_1d


def _compute_ex_topk_on_window(
    valid_bar: np.ndarray,
    u40: np.ndarray,
    ret_1d: np.ndarray,
    ret_5d: np.ndarray,
    beat_med: np.ndarray,
    above_ma20: np.ndarray,
    valid_ma20: np.ndarray,
    sec_mem_indices: List[np.ndarray],
) -> Dict[str, np.ndarray]:
    """Strictly causal Ex-TopK metrics needed by Track 1/2/3 on the loaded window."""
    D = ret_1d.shape[0]
    S = len(sec_mem_indices)
    ex_ret_1d = np.full((D, S), np.nan, dtype=np.float32)
    ex_ret_5d = np.full((D, S), np.nan, dtype=np.float32)
    ex_beat_med = np.full((D, S), np.nan, dtype=np.float32)
    ex_abv20 = np.full((D, S), np.nan, dtype=np.float32)
    t3_ret_share = np.full((D, S), np.nan, dtype=np.float32)
    u40_ex_ret_5d = np.full((D, S), np.nan, dtype=np.float32)

    def _k_drop(n: int) -> int:
        if n >= 15:
            return 3
        if n >= 8:
            return 2
        if n >= 4:
            return 1
        return 0

    for j, idxs in enumerate(sec_mem_indices):
        if len(idxs) == 0:
            continue
        vb = valid_bar[:, idxs]
        u4 = u40[:, idxs] & vb
        r1 = ret_1d[:, idxs].astype(np.float64)
        r5 = ret_5d[:, idxs].astype(np.float64)
        bm = beat_med[:, idxs]
        ab = above_ma20[:, idxs]
        vma = valid_ma20[:, idxs]

        for t in range(D):
            m1 = vb[t] & np.isfinite(r1[t])
            n1 = int(m1.sum())
            if n1 > 0:
                k1 = _k_drop(n1)
                v1 = r1[t, m1]
                bm1 = bm[t, m1]
                if k1 > 0 and n1 > k1:
                    keep = np.argsort(v1)[: n1 - k1]
                    ex_ret_1d[t, j] = float(v1[keep].mean())
                    ex_beat_med[t, j] = float(bm1[keep].mean())
                else:
                    ex_ret_1d[t, j] = float(v1.mean())
                    ex_beat_med[t, j] = float(bm1.mean())

            m5 = vb[t] & np.isfinite(r5[t])
            n5 = int(m5.sum())
            if n5 > 0:
                k5 = _k_drop(n5)
                v5 = r5[t, m5]
                pos = np.maximum(v5, 0.0)
                tot_pos = float(pos.sum())
                if tot_pos > 1e-9:
                    k3 = min(3, n5)
                    top3 = np.sort(pos)[-k3:].sum()
                    t3_ret_share[t, j] = float(np.clip(top3 / tot_pos, 0.0, 1.0))
                else:
                    t3_ret_share[t, j] = np.nan
                if k5 > 0 and n5 > k5:
                    ord5 = np.argsort(v5)
                    keep5 = ord5[: n5 - k5]
                    ex_ret_5d[t, j] = float(v5[keep5].mean())
                    vma_m = vma[t, m5][keep5]
                    ab_m = ab[t, m5][keep5]
                    if vma_m.any():
                        ex_abv20[t, j] = float(ab_m[vma_m].mean())
                else:
                    ex_ret_5d[t, j] = float(v5.mean())
                    vma_m = vma[t, m5]
                    ab_m = ab[t, m5]
                    if vma_m.any():
                        ex_abv20[t, j] = float(ab_m[vma_m].mean())

            mu = u4[t] & np.isfinite(r5[t])
            nu = int(mu.sum())
            if nu > 0:
                ku = _k_drop(nu)
                vu = r5[t, mu]
                if ku > 0 and nu > ku:
                    u40_ex_ret_5d[t, j] = float(np.sort(vu)[: nu - ku].mean())
                else:
                    u40_ex_ret_5d[t, j] = float(vu.mean())

    ex_rb5 = _rolling_mean_2d(ex_beat_med.astype(np.float64), 5, 1).astype(np.float32)
    return {
        "ex_topK_ret_1d": ex_ret_1d,
        "ex_topK_ret_5d": ex_ret_5d,
        "ex_topK_beat_med": ex_beat_med,
        "ex_topK_rel_breadth_5d": ex_rb5,
        "ex_topK_above_ma20": ex_abv20,
        "top3_ret_contrib_share": t3_ret_share,
        "u40_ex_topK_ret_5d": u40_ex_ret_5d,
    }


def load_panel_from_readonly_dbs(asof: Optional[str], lookback_days: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Standalone read-only DB loader (zero private helper dependency, zero board_flow.close)."""
    _ensure_np_pd()
    from app.lib import amv_regime  # noqa: PLC0415
    from tools.amv import core as bj_scope  # noqa: PLC0415

    t0 = time.time()
    c_amv = _ro_conn(AMV_DB)
    c_ths = _ro_conn(THS_DB)
    c_tp = _ro_conn(TRACK_DB)
    try:
        amv_dates = [r[0] for r in c_amv.execute("SELECT date FROM daily_total ORDER BY date").fetchall()]
        tp_max_ymd = c_tp.execute("SELECT MAX(trade_date) FROM kline").fetchone()[0]
    finally:
        c_tp.close()

    tp_max_iso = f"{tp_max_ymd[:4]}-{tp_max_ymd[4:6]}-{tp_max_ymd[6:8]}"
    avail = [d for d in amv_dates if d <= tp_max_iso]
    if asof:
        norm = f"{asof[:4]}-{asof[4:6]}-{asof[6:8]}" if len(asof) == 8 and "-" not in asof else asof
        avail = [d for d in avail if d <= norm]
    if not avail:
        c_amv.close()
        c_ths.close()
        raise RuntimeError(f"No valid common trade date <= {asof or tp_max_iso}")

    end_iso = avail[-1]
    # Need >=250 trading days for exact 250d rolling sec_amt_share percentile + 30d MA20/ret15 warmup
    eff_grid_days = max(lookback_days, 255)
    grid_dates = avail[-eff_grid_days:]
    grid_start_iso = grid_dates[0]
    stk_pull_start_iso = avail[max(0, len(avail) - eff_grid_days - 35)]
    D_all = len(grid_dates)
    d_idx = {d: i for i, d in enumerate(grid_dates)}
    log(f"DB window: asof={end_iso}, grid={grid_start_iso}..{end_iso} ({D_all}d), stk_warmup={stk_pull_start_iso}")

    try:
        meta_rows = []
        for lv, code, name, l1, is_unmap, ex in c_amv.execute(
            "SELECT level, code, name, l1, is_unmap, exclude FROM sector_meta "
            "WHERE level IN ('L2','L3','CONCEPT') ORDER BY level, ord"
        ):
            if is_unmap or ex or code in UNMAP_CODES:
                continue
            if lv == "CONCEPT" and not _in_warning_scope(code, name):
                continue
            meta_rows.append((str(lv), str(code), str(name), str(l1 or "")))
        S_sec = len(meta_rows)
        sec_levels = np.array([r[0] for r in meta_rows], dtype="<U8")
        sec_codes = np.array([r[1] for r in meta_rows], dtype="<U16")
        sec_names = np.array([r[2] for r in meta_rows], dtype="<U32")
        sec_l1 = np.array([r[3] for r in meta_rows], dtype="<U16")
        is_custom_999 = np.array([bool(_is_custom_code(c)) for c in sec_codes], dtype=bool)
        sec_idx = {str(c): i for i, c in enumerate(sec_codes)}
        code_set = set(sec_idx.keys())

        # Market AMV regime (full daily_total history for exact dual-track state!)
        dt_all = pd.read_sql("SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date", c_amv, params=(end_iso,))
        mkt_reg = amv_regime.compute_regime(dt_all["date"].tolist(), dt_all["total"].tolist(), reading="A", mode="dual")
        dt_all = dt_all.assign(
            mkt_amv_state=mkt_reg["state"],
            mkt_amv_ma10=mkt_reg["ma"],
            mkt_amv_pct=[p * 100.0 if p is not None else np.nan for p in mkt_reg["pct"]],
            mkt_amv_mark=[m or "" for m in mkt_reg["mark"]],
            T_amv_pct_5d=(dt_all["total"] / dt_all["total"].shift(5) - 1.0) * 100.0,
        )
        is_trans = (
            (dt_all["mkt_amv_mark"] != "")
            | ((dt_all["mkt_amv_state"] == "多") & (dt_all["total"] < dt_all["mkt_amv_ma10"]))
            | ((dt_all["mkt_amv_state"] == "空") & (dt_all["total"] > dt_all["mkt_amv_ma10"]))
            | dt_all["mkt_amv_state"].isna()
        )
        dt_all = dt_all.assign(mkt_state3=np.where(is_trans, "转换", dt_all["mkt_amv_state"].fillna("转换")))
        dt_grid = dt_all[dt_all["date"].isin(d_idx)].sort_values("date").reset_index(drop=True)
        assert len(dt_grid) == D_all

        mkt_amv_state = dt_grid["mkt_amv_state"].fillna("").to_numpy(dtype="<U2")
        mkt_state3 = dt_grid["mkt_state3"].to_numpy(dtype="<U2")
        T_amv_pct_5d = dt_grid["T_amv_pct_5d"].to_numpy(dtype=np.float64)
        last_dt = dt_grid.iloc[-1]
        mkt_info = {
            "state": str(last_dt["mkt_amv_state"] or ""),
            "asof": str(last_dt["date"]),
            "amv": _f(float(last_dt["total"]) / 1e8, 1),
            "ma10": _f(float(last_dt["mkt_amv_ma10"]) / 1e8, 1) if pd.notna(last_dt["mkt_amv_ma10"]) else None,
            "pct": _f(last_dt["mkt_amv_pct"], 2),
        }

        # Sector daily AMV (with 35d extra warmup for exact amv_regime)
        sd_pull = pd.read_sql(
            "SELECT date, level, code, amv, share, d1, d5, d20 FROM sector_daily "
            "WHERE level IN ('L2','L3','CONCEPT') AND date>=? AND date<=? ORDER BY level, code, date",
            c_amv,
            params=(stk_pull_start_iso, end_iso),
        )
        sd_pull = sd_pull[sd_pull["code"].isin(code_set)]

        # board_flow (strictly pct, flow_calc, amt, flow_main — NEVER close!)
        bf_pull = pd.read_sql(
            "SELECT date, board_code as code, pct, flow_calc, amt, flow_main FROM board_flow "
            "WHERE date>=? AND date<=?",
            c_amv,
            params=(grid_start_iso, end_iso),
        )

        # Sector members & primary L2
        members_dict: Dict[str, List[str]] = defaultdict(list)
        for bc, st in c_ths.execute("SELECT board_code, stock FROM board_member"):
            st_s = str(st)
            if bc in code_set and bj_scope.is_hs_a(st_s):
                members_dict[str(bc)].append(st_s)
        ths_tables = {r[0] for r in c_ths.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "concept_member" in ths_tables:
            for cc, st in c_ths.execute("SELECT concept_code, stock FROM concept_member"):
                st_s = str(st)
                if cc in code_set and bj_scope.is_hs_a(st_s):
                    members_dict[str(cc)].append(st_s)

        l2_primary: Dict[str, Tuple[str, str]] = {}
        for st, bc, nm in c_ths.execute(
            "SELECT m.stock, b.code, b.name FROM board_member m "
            "JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 ORDER BY m.stock"
        ):
            if str(st) not in l2_primary:
                l2_primary[str(st)] = (str(bc), str(nm))

        st_stocks = (
            {str(r[0]) for r in c_ths.execute("SELECT stock FROM concept_member WHERE concept_code='885699.TI'")}
            if "concept_member" in ths_tables else set()
        )
        name_map = _load_stock_names_file()
        for sc, nm in c_amv.execute(
            "SELECT stock_code, MAX(stock_name) FROM stock_top WHERE stock_name IS NOT NULL GROUP BY stock_code"
        ).fetchall():
            if sc and nm and str(sc) not in name_map:
                name_map[str(sc)] = str(nm)

        # stock_amv for recent window
        samv_df = pd.read_sql(
            "SELECT date, stock, amv as stock_amv FROM stock_amv WHERE date>=? AND date<=?",
            c_amv,
            params=(stk_pull_start_iso, end_iso),
        )
    finally:
        c_amv.close()
        c_ths.close()

    # Stock OHLCV + PIT float_shares strictly via track_data.get_panel
    w_ymd = stk_pull_start_iso.replace("-", "")
    e_ymd = end_iso.replace("-", "")
    c_tp = _ro_conn(TRACK_DB)
    try:
        all_ts = [
            r[0]
            for r in c_tp.execute(
                "SELECT DISTINCT ts_code FROM kline WHERE trade_date>=? AND trade_date<=?",
                (w_ymd, e_ymd),
            )
        ]
    finally:
        c_tp.close()
    hs_ts = sorted([tc for tc in all_ts if _is_hs_a_ts(tc, bj_scope)])
    df_stk = _load_track_panel_df(TRACK_DB, w_ymd, e_ymd, hs_ts)
    df_stk = df_stk.assign(
        date=df_stk["trade_date"].str[:4] + "-" + df_stk["trade_date"].str[4:6] + "-" + df_stk["trade_date"].str[6:8],
        stock=df_stk["ts_code"].str[:6],
    )
    stocks = np.array(sorted(df_stk["stock"].unique().tolist()), dtype="<U6")
    N_stk = len(stocks)
    s_idx = {str(st): i for i, st in enumerate(stocks)}
    is_st = np.array([str(st) in st_stocks for st in stocks], dtype=bool)
    is_20cm = np.array([str(st).startswith(("30", "68")) for st in stocks], dtype=bool)

    # Pull-window date grid for exact stock rolling indicators
    pull_dates = sorted(df_stk["date"].unique().tolist())
    pd_idx = {d: i for i, d in enumerate(pull_dates)}
    D_pull = len(pull_dates)
    di_s = df_stk["date"].map(pd_idx).to_numpy(dtype=np.int32)
    si_s = df_stk["stock"].map(s_idx).to_numpy(dtype=np.int32)

    close_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    high_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    low_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    amt_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    fmc_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    close_p[di_s, si_s] = df_stk["close"].to_numpy(dtype=np.float64)
    high_p[di_s, si_s] = df_stk["high"].to_numpy(dtype=np.float64)
    low_p[di_s, si_s] = df_stk["low"].to_numpy(dtype=np.float64)
    amt_p[di_s, si_s] = df_stk["amount"].to_numpy(dtype=np.float64)
    fmc_p[di_s, si_s] = (df_stk["close_raw"] * df_stk["float_shares"]).to_numpy(dtype=np.float64)

    # Compute exact stock indicators on pull grid then slice to grid_dates
    def _ret_h(mat: np.ndarray, h: int) -> np.ndarray:
        prev = _ref_k(mat, h)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(np.isfinite(mat) & np.isfinite(prev) & (prev > 0.0), (mat / prev - 1.0) * 100.0, np.nan)

    ret1_p = _ret_h(close_p, 1)
    ret5_p = _ret_h(close_p, 5)
    ret10_p = _ret_h(close_p, 10)
    ret15_p = _ret_h(close_p, 15)
    ma20_p = _rolling_mean_2d(close_p, 20, 20)
    ma20p5_p = _ref_k(ma20_p, 5)
    amt5_p = _rolling_mean_2d(amt_p, 5, 3)
    amt20_p = _rolling_mean_2d(amt_p, 20, 10)
    mcap_prev_p = _ref_k(fmc_p, 1)
    hl_p = high_p - low_p
    with np.errstate(divide="ignore", invalid="ignore"):
        clv_raw_p = np.where(hl_p > 1e-8, (2.0 * close_p - high_p - low_p) / hl_p, np.sign(np.nan_to_num(ret1_p, nan=0.0)))
    clv_amt_p = np.clip(clv_raw_p, -1.0, 1.0) * np.nan_to_num(amt_p, nan=0.0)

    lim_th = np.where(is_20cm, 19.5, 9.8)[None, :]
    is_zt_p = (~is_st[None, :]) & np.isfinite(close_p) & np.isfinite(high_p) & (close_p >= high_p - 1e-6) & (ret1_p >= lim_th)
    # H3 实证排雷红线（跌停锁死 | 近3日炸板 | 短期A杀），用于龙头/中军角色纯化
    is_dt_p = (~is_st[None, :]) & np.isfinite(close_p) & np.isfinite(low_p) & (close_p <= low_p + 1e-6) & (ret1_p <= -lim_th)
    c_prev_p = _ref_k(close_p, 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        rh_p = np.where(np.isfinite(c_prev_p) & (c_prev_p > 0.0), (high_p / c_prev_p - 1.0) * 100.0, np.nan)
    is_zb_p = (~is_st[None, :]) & np.isfinite(rh_p) & np.isfinite(ret1_p) & (rh_p >= lim_th) & (ret1_p < lim_th - 1.5)
    zb3_p = is_zb_p | _ref_k(is_zb_p, 1, False) | _ref_k(is_zb_p, 2, False)
    hh20_stk_p = _rolling_max_2d(high_p, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        akill_stk_p = np.isfinite(hh20_stk_p) & (hh20_stk_p > 0.0) & ((close_p / hh20_stk_p - 1.0) <= -0.20) & np.isfinite(ret5_p) & (ret5_p <= -10.0)
    role_redline_p = is_dt_p | zb3_p | akill_stk_p
    zt15_p = _count_bool_2d(is_zt_p, 15).astype(np.int16)
    consec_p = _streak_true_2d(is_zt_p)
    mc15_p = _rolling_max_2d(consec_p.astype(np.float64), 15)
    mc15_p = np.where(np.isfinite(mc15_p), mc15_p, 0).astype(np.int16)

    # first_zt_age_15d
    fage_p = np.full((D_pull, N_stk), -1, dtype=np.int16)
    for k in range(14, -1, -1):
        shifted = _ref_k(is_zt_p, k, False)
        fage_p = np.where(shifted & (fage_p < 0), k, fage_p)
    # Wait: first_zt_age_15d is age of OLDEST zt in last 15 days -> iterating k=14 down to 0 sets oldest! Exact match!

    # stock_amv on pull grid
    samv_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    samv_df = samv_df[samv_df["stock"].isin(s_idx) & samv_df["date"].isin(pd_idx)]
    if len(samv_df) > 0:
        samv_p[samv_df["date"].map(pd_idx).to_numpy(dtype=np.int32), samv_df["stock"].map(s_idx).to_numpy(dtype=np.int32)] = (
            samv_df["stock_amv"].to_numpy(dtype=np.float64)
        )
    samv_ma10_p = _rolling_mean_2d(samv_p, 10, 10)
    amv_multi_p = np.isfinite(samv_p) & np.isfinite(samv_ma10_p) & (samv_p >= samv_ma10_p)
    samv2_p = _ref_k(samv_p, 2)
    samv5_p = _ref_k(samv_p, 5)

    # Map pull_dates -> grid_dates
    g_rows = np.array([pd_idx[d] for d in grid_dates], dtype=np.int32)
    close = close_p[g_rows].astype(np.float32)
    amount = amt_p[g_rows].astype(np.float32)
    mcap_prev = mcap_prev_p[g_rows].astype(np.float32)
    u40 = (~is_st[None, :]) & np.isfinite(mcap_prev) & (mcap_prev >= 4e9)
    ret_1d = ret1_p[g_rows].astype(np.float32)
    ret_5d = ret5_p[g_rows].astype(np.float32)
    ret_10d = ret10_p[g_rows].astype(np.float32)
    ret_15d = ret15_p[g_rows].astype(np.float32)
    ma20 = ma20_p[g_rows].astype(np.float32)
    ma20_prev5 = ma20p5_p[g_rows].astype(np.float32)
    above_ma20 = np.isfinite(close) & np.isfinite(ma20) & (close > ma20)
    amt_5d = amt5_p[g_rows].astype(np.float32)
    amt_20d = amt20_p[g_rows].astype(np.float32)
    clv_amt = clv_amt_p[g_rows].astype(np.float32)
    is_zt = is_zt_p[g_rows]
    role_redline = role_redline_p[g_rows]
    zt_15d = zt15_p[g_rows]
    max_consec_15d = mc15_p[g_rows]
    first_zt_age_15d = fage_p[g_rows]
    stock_amv = samv_p[g_rows].astype(np.float32)
    amv_multi = amv_multi_p[g_rows]
    samv_2 = samv2_p[g_rows].astype(np.float32)
    samv_5 = samv5_p[g_rows].astype(np.float32)

    valid_bar = np.isfinite(close) & (close > 0.0)
    amt0 = np.where(valid_bar & np.isfinite(amount), amount.astype(np.float64), 0.0)
    mkt_amt_total = amt0.sum(axis=1)
    u40_r1 = np.where(valid_bar & u40 & np.isfinite(ret_1d), ret_1d.astype(np.float64), np.nan)
    mkt_ret_ew_u40 = np.nanmean(u40_r1, axis=1).astype(np.float32)
    mkt_med_ret = np.nanmedian(np.where(valid_bar & np.isfinite(ret_1d), ret_1d.astype(np.float64), np.nan), axis=1).astype(np.float32)

    # Membership matrix (N_stk, S_sec)
    Mem = np.zeros((N_stk, S_sec), dtype=np.uint8)
    sec_mem_indices: List[np.ndarray] = []
    for j, code in enumerate(sec_codes):
        idxs = sorted({s_idx[st] for st in members_dict.get(str(code), []) if st in s_idx})
        arr = np.array(idxs, dtype=np.int32)
        sec_mem_indices.append(arr)
        if len(arr):
            Mem[arr, j] = 1
    Mem64 = Mem.astype(np.float64)
    n_mem_static = Mem.sum(axis=0).astype(np.int32)
    l2_primary_idx = np.full(N_stk, -1, dtype=np.int16)
    for i, st in enumerate(stocks):
        pair = l2_primary.get(str(st))
        if pair and pair[0] in sec_idx:
            l2_primary_idx[i] = sec_idx[pair[0]]

    # Sector AMV tensors
    present = np.zeros((D_all, S_sec), dtype=bool)
    sec_amv = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    sec_share = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    sec_d1 = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    sec_d5 = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    sec_d20 = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    amv_state_code = np.zeros((D_all, S_sec), dtype=np.int8)
    amv_ma10 = np.full((D_all, S_sec), np.nan, dtype=np.float32)
    amv_pct = np.full((D_all, S_sec), np.nan, dtype=np.float32)

    for (lv, code), grp in sd_pull.groupby(["level", "code"], sort=False):
        j = sec_idx.get(str(code))
        if j is None or str(sec_levels[j]) != str(lv):
            continue
        dd = grp["date"].tolist()
        aa = grp["amv"].to_numpy(dtype=np.float64)
        sh = grp["share"].to_numpy(dtype=np.float64)
        d1a = grp["d1"].to_numpy(dtype=np.float64)
        d5a = grp["d5"].to_numpy(dtype=np.float64)
        d20a = grp["d20"].to_numpy(dtype=np.float64)
        reg = amv_regime.compute_regime(dd, aa.tolist())
        for idx_r, dt_s in enumerate(dd):
            ti = d_idx.get(dt_s)
            if ti is None:
                continue
            present[ti, j] = True
            sec_amv[ti, j] = aa[idx_r]
            sec_share[ti, j] = sh[idx_r]
            sec_d1[ti, j] = d1a[idx_r]
            sec_d5[ti, j] = d5a[idx_r]
            sec_d20[ti, j] = d20a[idx_r]
            st_v = reg["state"][idx_r]
            amv_state_code[ti, j] = 1 if st_v == "多" else (-1 if st_v == "空" else 0)
            if reg["ma"][idx_r] is not None:
                amv_ma10[ti, j] = float(reg["ma"][idx_r])
            if reg["pct"][idx_r] is not None:
                amv_pct[ti, j] = float(reg["pct"][idx_r]) * 100.0

    # board_flow pct/flow_calc/amt/flow_main (NEVER close!)
    all_bf = bf_pull[bf_pull["code"] == "ALL"]
    all_pct_64 = np.full(D_all, np.nan, dtype=np.float64)
    for r in all_bf.itertuples(index=False):
        ti = d_idx.get(str(r.date))
        if ti is not None and pd.notna(r.pct):
            all_pct_64[ti] = float(r.pct)
    # Causal float-mcap weighted fallback for any missing ALL.pct
    w_mcap = np.where(valid_bar & np.isfinite(mcap_prev) & (mcap_prev > 0.0) & np.isfinite(ret_1d), mcap_prev.astype(np.float64), 0.0)
    w_ret = w_mcap * np.where(np.isfinite(ret_1d), ret_1d.astype(np.float64), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        calc_all_pct = np.where(w_mcap.sum(axis=1) > 0.0, w_ret.sum(axis=1) / w_mcap.sum(axis=1), 0.0)
    all_pct = np.where(np.isfinite(all_pct_64), all_pct_64, calc_all_pct).astype(np.float32)
    all_idx = np.cumprod(1.0 + all_pct.astype(np.float64) / 100.0)

    db_pct = np.full((D_all, S_sec), np.nan, dtype=np.float64)
    db_fc = np.full((D_all, S_sec), np.nan, dtype=np.float64)
    db_amt = np.full((D_all, S_sec), np.nan, dtype=np.float64)
    db_fmain = np.full((D_all, S_sec), np.nan, dtype=np.float64)
    bf_sec = bf_pull[bf_pull["code"].isin(code_set)]
    bf_di = bf_sec["date"].map(d_idx)
    bf_ok = bf_di.notna().to_numpy()
    if bf_ok.any():
        bd = bf_di[bf_ok].to_numpy(dtype=np.int32)
        bc = bf_sec.loc[bf_ok, "code"].map(sec_idx).to_numpy(dtype=np.int32)
        db_pct[bd, bc] = bf_sec.loc[bf_ok, "pct"].to_numpy(dtype=np.float64)
        db_fc[bd, bc] = bf_sec.loc[bf_ok, "flow_calc"].to_numpy(dtype=np.float64)
        db_amt[bd, bc] = bf_sec.loc[bf_ok, "amt"].to_numpy(dtype=np.float64)
        db_fmain[bd, bc] = bf_sec.loc[bf_ok, "flow_main"].to_numpy(dtype=np.float64)

    sec_w_den = w_mcap @ Mem64
    with np.errstate(divide="ignore", invalid="ignore"):
        calc_sec_pct = np.where(sec_w_den > 0.0, (w_ret @ Mem64) / sec_w_den, np.nan)
    sec_pct = np.where(present & np.isfinite(db_pct), db_pct, np.where(present, calc_sec_pct, np.nan)).astype(np.float32)

    pct_for_cum = np.where(present & np.isfinite(sec_pct), sec_pct.astype(np.float64), 0.0)
    idx_close_64 = np.where(present, np.cumprod(1.0 + pct_for_cum / 100.0, axis=0), np.nan)
    idx_ma5_64 = _rolling_mean_2d(idx_close_64, 5, 5)
    idx_ma10_64 = _rolling_mean_2d(idx_close_64, 10, 10)
    idx_ma20_64 = _rolling_mean_2d(idx_close_64, 20, 20)
    dd_20h_64 = (idx_close_64 / _rolling_max_2d(idx_close_64, 20) - 1.0) * 100.0

    def _sret(h: int) -> np.ndarray:
        prev = _ref_k(idx_close_64, h)
        with np.errstate(divide="ignore", invalid="ignore"):
            return np.where(np.isfinite(idx_close_64) & np.isfinite(prev) & (prev > 0.0), (idx_close_64 / prev - 1.0) * 100.0, np.nan)

    def _aret(h: int) -> np.ndarray:
        out_a = np.full(D_all, np.nan, dtype=np.float64)
        if D_all > h:
            out_a[h:] = (all_idx[h:] / all_idx[:-h] - 1.0) * 100.0
        return out_a

    sec_ret_3d_64 = _sret(3)
    sec_ret_5d_64 = _sret(5)
    sec_ret_10d_64 = _sret(10)
    ex_ret_3d_64 = sec_ret_3d_64 - _aret(3)[:, None]
    ex_ret_5d_64 = sec_ret_5d_64 - _aret(5)[:, None]
    ex_ret_10d_64 = sec_ret_10d_64 - _aret(10)[:, None]

    share_64 = sec_share.astype(np.float64)
    d5_64 = sec_d5.astype(np.float64)
    share_5_64 = _ref_k(share_64, 5)
    rel_d5_64 = np.where(np.isfinite(d5_64) & np.isfinite(share_5_64), (d5_64 / np.maximum(share_5_64, 1e-8)) * 100.0, np.nan)
    resid_5d_64 = rel_d5_64 - sec_ret_5d_64 + T_amv_pct_5d[:, None]

    clv0 = np.where(valid_bar & np.isfinite(clv_amt), clv_amt.astype(np.float64), 0.0)
    sec_amt_stk_64 = amt0 @ Mem64
    sec_clv_stk_64 = clv0 @ Mem64
    with np.errstate(divide="ignore", invalid="ignore"):
        sec_amt_share_64 = np.where(mkt_amt_total[:, None] > 0.0, sec_amt_stk_64 / mkt_amt_total[:, None], np.nan)
        clv_ratio_5d_stk_64 = np.where(
            _rolling_sum_2d(sec_amt_stk_64, 5, 1) > 0.0,
            _rolling_sum_2d(sec_clv_stk_64, 5, 1) / _rolling_sum_2d(sec_amt_stk_64, 5, 1),
            np.nan,
        )
        flow_ratio_5d_bf_64 = np.where(
            _rolling_sum_2d(db_amt, 5, 1) > 0.0,
            _rolling_sum_2d(db_fc, 5, 1) / _rolling_sum_2d(db_amt, 5, 1),
            np.nan,
        )

    n_valid_mem = (valid_bar.astype(np.float64) @ Mem64).astype(np.int32)
    u40_n_valid = ((u40 & valid_bar).astype(np.float64) @ Mem64).astype(np.int32)
    sec_val_safe = np.maximum(n_valid_mem.astype(np.float64), 1.0)
    zt_cnt = (is_zt.astype(np.float64) @ Mem64).astype(np.int16)
    zt_cnt_5d = _rolling_sum_2d(zt_cnt.astype(np.float64), 5, 1).astype(np.int16)
    amv_breadth = np.where(present, (amv_multi.astype(np.float64) @ Mem64) / sec_val_safe, np.nan).astype(np.float32)

    beat_med = valid_bar & np.isfinite(ret_1d) & (ret_1d > mkt_med_ret[:, None])
    rel_breadth_64 = (beat_med.astype(np.float64) @ Mem64) / sec_val_safe
    rel_breadth_5d_64 = _rolling_mean_2d(rel_breadth_64, 5, 1)
    ws_1d = _compute_ws_1d_matrix(ret_1d, mcap_prev, sec_mem_indices)
    ws_5d_64 = _rolling_mean_2d(ws_1d.astype(np.float64), 5, 1)

    valid_ma20 = valid_bar & np.isfinite(ma20)
    ex_dict = _compute_ex_topk_on_window(
        valid_bar, u40, ret_1d, ret_5d, beat_med, above_ma20, valid_ma20, sec_mem_indices
    )

    panel: Dict[str, Any] = {
        "dates": np.array(grid_dates, dtype="<U10"),
        "stocks": stocks,
        "is_st": is_st,
        "l2_primary_idx": l2_primary_idx,
        "close": close,
        "amount": amount,
        "mcap_prev": mcap_prev,
        "u40": u40,
        "ret_1d": ret_1d,
        "ret_5d": ret_5d,
        "ret_10d": ret_10d,
        "ret_15d": ret_15d,
        "ma20": ma20,
        "ma20_prev5": ma20_prev5,
        "above_ma20": above_ma20,
        "amt_5d": amt_5d,
        "amt_20d": amt_20d,
        "role_redline": role_redline,
        "zt_15d": zt_15d,
        "max_consec_15d": max_consec_15d,
        "first_zt_age_15d": first_zt_age_15d,
        "stock_amv": stock_amv,
        "amv_multi": amv_multi,
        "samv_2": samv_2,
        "samv_5": samv_5,
        "mkt_amv_state": mkt_amv_state,
        "mkt_state3": mkt_state3,
        "mkt_ret_ew_u40": mkt_ret_ew_u40,
        "all_pct": all_pct,
        "all_idx": all_idx,
        "sec_codes": sec_codes,
        "sec_levels": sec_levels,
        "sec_names": sec_names,
        "sec_l1": sec_l1,
        "is_custom_999": is_custom_999,
        "n_mem_static": n_mem_static,
        "Mem": Mem,
        "present": present,
        "amv": sec_amv,
        "d5": sec_d5,
        "d20": sec_d20,
        "amv_state_code": amv_state_code,
        "amv_ma10": amv_ma10,
        "amv_pct": amv_pct,
        "pct": sec_pct,
        "idx_close": idx_close_64.astype(np.float32),
        "idx_ma5": idx_ma5_64.astype(np.float32),
        "idx_ma10": idx_ma10_64.astype(np.float32),
        "idx_ma20": idx_ma20_64.astype(np.float32),
        "dd_20h": dd_20h_64.astype(np.float32),
        "sec_ret_3d": sec_ret_3d_64.astype(np.float32),
        "sec_ret_5d": sec_ret_5d_64.astype(np.float32),
        "sec_ret_10d": sec_ret_10d_64.astype(np.float32),
        "ex_ret_3d": ex_ret_3d_64.astype(np.float32),
        "ex_ret_5d": ex_ret_5d_64.astype(np.float32),
        "ex_ret_10d": ex_ret_10d_64.astype(np.float32),
        "rel_d5": rel_d5_64.astype(np.float32),
        "resid_5d": resid_5d_64.astype(np.float32),
        "sec_amt_stk": sec_amt_stk_64.astype(np.float32),
        "sec_clv_stk": sec_clv_stk_64.astype(np.float32),
        "sec_amt_share": sec_amt_share_64.astype(np.float32),
        "clv_ratio_5d_stk": clv_ratio_5d_stk_64.astype(np.float32),
        "flow_ratio_5d_bf": flow_ratio_5d_bf_64.astype(np.float32),
        "flow_main_db": db_fmain.astype(np.float32),
        "n_valid_mem": n_valid_mem,
        "u40_n_valid": u40_n_valid,
        "zt_cnt": zt_cnt,
        "zt_cnt_5d": zt_cnt_5d,
        "amv_breadth": amv_breadth,
        "rel_breadth_5d": rel_breadth_5d_64.astype(np.float32),
        "ws_5d": ws_5d_64.astype(np.float32),
        **ex_dict,
    }
    extra = {"mkt_info": mkt_info, "name_map": name_map, "l2_primary": l2_primary, "end_iso": end_iso}
    log(f"Loaded read-only DB panel (D={D_all}, N={N_stk}, S={S_sec}) in {time.time() - t0:.1f}s")
    return panel, extra


# ==============================================================================
# Core Integrated Engine: Track 1 (1A/1B/1C) + Track 2 (Dual-Axis) + Track 3 (Roles/Echelon)
# ==============================================================================
def compute_track1_l1a_and_track2_v3(panel: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, np.ndarray]:
    """Run strictly causal Track 1 L1A + Track 2 Dual-Axis State Machine across all days."""
    present = panel["present"]
    D, S = present.shape
    levels = panel["sec_levels"]
    is999 = panel["is_custom_999"]
    mkt3 = panel["mkt_state3"]
    n_mem = panel["n_mem_static"].astype(np.float64)
    n_val = np.maximum(panel["n_valid_mem"].astype(np.float64), 1.0)
    u40_n = panel["u40_n_valid"].astype(np.int32)

    close = panel["idx_close"].astype(np.float64)
    ma5 = panel["idx_ma5"].astype(np.float64)
    ma10 = panel["idx_ma10"].astype(np.float64)
    ma20 = panel["idx_ma20"].astype(np.float64)
    dd20 = panel["dd_20h"].astype(np.float64)
    pct = panel["pct"].astype(np.float64)
    all_pct = panel["all_pct"].astype(np.float64)
    ex1 = pct - all_pct[:, None]

    sec_r3 = panel["sec_ret_3d"].astype(np.float64)
    sec_r5 = panel["sec_ret_5d"].astype(np.float64)
    sec_r10 = panel["sec_ret_10d"].astype(np.float64)
    ex3 = panel["ex_ret_3d"].astype(np.float64)
    ex5 = panel["ex_ret_5d"].astype(np.float64)
    ex10 = panel["ex_ret_10d"].astype(np.float64)
    all_r5 = sec_r5 - ex5

    amv = panel["amv"].astype(np.float64)
    amv_ma10 = panel["amv_ma10"].astype(np.float64)
    amv_pct = panel["amv_pct"].astype(np.float64)
    amv_st = panel["amv_state_code"]
    d5 = panel["d5"].astype(np.float64)
    rel_d5 = panel["rel_d5"].astype(np.float64)
    resid_5d = panel["resid_5d"].astype(np.float64)

    clv5 = panel["clv_ratio_5d_stk"].astype(np.float64)
    sec_amt = panel["sec_amt_stk"].astype(np.float64)
    clv1 = np.where(sec_amt > 0.0, panel["sec_clv_stk"].astype(np.float64) / sec_amt, np.nan)
    ex_rb5 = panel["ex_topK_rel_breadth_5d"].astype(np.float64)
    ex_rb1 = panel["ex_topK_beat_med"].astype(np.float64)
    ex_abv20 = panel["ex_topK_above_ma20"].astype(np.float64)
    ex_r1 = panel["ex_topK_ret_1d"].astype(np.float64)
    ex_r5 = panel["ex_topK_ret_5d"].astype(np.float64)
    u40_ex_r5 = panel["u40_ex_topK_ret_5d"].astype(np.float64)
    t3_share = panel["top3_ret_contrib_share"].astype(np.float64)
    ex_topK_ex5 = ex_r5 - all_r5
    ws5 = panel["ws_5d"].astype(np.float64)
    # --- Track 1 Layer 1A (L1A_Balanced) ---
    l1a_c = cfg["track1"]["l1a"]
    is_c = (levels == "CONCEPT")[None, :]
    shrink_m = float(cfg["track2"].get("l23_zt_shrink_m", 10.0))
    zt_den = np.where(is_c, 5.0 * n_val, 5.0 * (n_val + shrink_m))
    zt_ratio_5d = panel["zt_cnt_5d"].astype(np.float64) / zt_den
    r5_eff = np.where(
        is_c & np.isfinite(u40_ex_r5) & (u40_n >= 4),
        u40_ex_r5 - all_r5,
        ex_r5 - all_r5,
    )
    t3_ok_c = np.nan_to_num(t3_share, nan=1.0) <= float(l1a_c["t3_cap_c"])
    t3_ok_l = (panel["n_valid_mem"] < int(l1a_c["t3_l_min_nv"])) | (np.nan_to_num(t3_share, nan=1.0) <= float(l1a_c["t3_cap_l"]))
    ex_topK_pass = (
        (np.nan_to_num(ex_rb5, nan=0.0) >= float(l1a_c["rb_min"]))
        & (np.nan_to_num(r5_eff, nan=-99.0) > float(l1a_c["r5_min"]))
        & np.where(is_c, t3_ok_c, t3_ok_l)
        & ((~is_c) | (u40_n >= int(l1a_c["u40_min_c"])))
    )
    # Wave 2 rule: CONCEPT hard-blocks parasite S/A; SW L2/L3 soft-weights only (no hard-kill of narrow industries)
    l1a_parasite_concept = is_c & (~ex_topK_pass)
    l23_soft_pen = np.where((~is_c) & (~ex_topK_pass), float(l1a_c["l23_soft_penalty_pts"]), 0.0)

    # --- Track 2 Dual-Axis Features & State Machine ---
    amt_ma5 = _rolling_mean_2d(sec_amt, 5, 3)
    amt_ma20 = _rolling_mean_2d(sec_amt, 20, 10)
    amt_ma20_prev = _ref_k(amt_ma20, 1)
    vr_1_20 = np.where(amt_ma20 > 0.0, sec_amt / amt_ma20, np.nan)
    vr_1_20p = np.where(amt_ma20_prev > 0.0, sec_amt / amt_ma20_prev, np.nan)
    vr_3_20 = np.where(amt_ma20 > 0.0, _rolling_mean_2d(sec_amt, 3, 2) / amt_ma20, np.nan)
    vr_5_20 = np.where(amt_ma20 > 0.0, amt_ma5 / amt_ma20, np.nan)
    vr_5_20_max5 = _rolling_max_2d(vr_5_20, 5)
    amt_sh_p250 = _causal_roll_pct_2d(panel["sec_amt_share"].astype(np.float64), window=250, min_periods=60)
    amt_sh_p250_max10 = _rolling_max_2d(amt_sh_p250, 10)
    bias20 = (close / np.maximum(ma20, 1e-9) - 1.0) * 100.0
    bias20_max10 = _rolling_max_2d(bias20, 10)
    rb_delta3 = ex_rb5 - _ref_k(ex_rb5, 3)

    amv_below = present & np.isfinite(amv) & np.isfinite(amv_ma10) & (amv < amv_ma10)
    d5_neg = present & np.isfinite(d5) & (d5 < 0.0)
    consec_amv_below = _streak_true_2d(amv_below)
    consec_d5_neg = _streak_true_2d(d5_neg)
    consec_abv20 = _streak_true_2d(present & (close > ma20))
    beat_mkt = present & np.isfinite(ex1) & (ex1 > 0.0)
    beat2 = np.zeros_like(beat_mkt)
    beat2[1:] = beat_mkt[1:] & beat_mkt[:-1]
    beat3 = _count_bool_2d(ex1 > 0.0, 3) >= 2

    min_req_mem = np.maximum(3, np.round(0.20 * n_mem).astype(np.int32))[None, :]
    hyg = present & (panel["n_valid_mem"] >= min_req_mem) & (np.abs(np.nan_to_num(pct, nan=0.0)) <= 21.5)

    def _f05(r: np.ndarray) -> np.ndarray:
        return np.where(np.isfinite(r), r, 0.5)

    t2 = cfg["track2"]
    sw = t2["score_weights"]
    rk_reld5 = _f05(_rank_pct_by_level_pit(rel_d5, levels, present, is999))
    rk_resid = _f05(_rank_pct_by_level_pit(resid_5d, levels, present, is999))
    rk_ex10 = _f05(_rank_pct_by_level_pit(ex10, levels, present, is999))
    rk_ztr5 = _f05(_rank_pct_by_level_pit(zt_ratio_5d, levels, present, is999))
    rk_exrb5 = _f05(_rank_pct_by_level_pit(ex_rb5, levels, present, is999))
    rk_clv5 = _f05(_rank_pct_by_level_pit(clv5, levels, present, is999))
    rk_ws5 = _f05(_rank_pct_by_level_pit(ws5, levels, present, is999))

    score = 100.0 * (
        sw["rel_d5"] * rk_reld5
        + sw["resid_5d"] * rk_resid
        + sw["ex_ret_10d"] * rk_ex10
        + sw["zt_ratio_5d"] * rk_ztr5
        + sw["ex_topK_rel_breadth_5d"] * rk_exrb5
        + sw["clv_ratio_5d_stk"] * rk_clv5
        + sw["ws_5d"] * rk_ws5
    ) - l23_soft_pen
    score = np.where(present, np.clip(score, 0.0, 100.0), np.nan)

    c1_amt = np.clip((np.nan_to_num(amt_sh_p250, nan=0.5) - 0.45) / 0.50, 0.0, 1.0) * 100.0
    c2_bias = np.clip((np.nan_to_num(bias20, nan=0.0) - 1.5) / 8.5, 0.0, 1.0) * 100.0
    v_heat = np.clip((np.nan_to_num(vr_3_20, nan=1.0) - 1.00) / 0.80, 0.0, 1.0)
    br_roll = np.clip((-np.nan_to_num(rb_delta3, nan=0.0)) / 0.10, 0.0, 1.0)
    clv_weak = np.clip((-np.nan_to_num(clv1, nan=0.0)) / 0.25, 0.0, 1.0)
    stag = np.clip((0.5 - np.nan_to_num(ex1, nan=0.0)) / 3.0, 0.0, 1.0)
    c4_div = 100.0 * (0.45 * v_heat + 0.55 * v_heat * (0.40 * br_roll + 0.35 * clv_weak + 0.25 * stag))

    em_c = t2["em"]
    est_c = t2["est"]
    pb_c = t2["pb"]
    cr_c = t2["crowd"]
    ex_c = t2["exit"]

    em_steady = (
        beat3
        & (ex3 > em_c["em_ex3_min"])
        & (ex5 > em_c["em_ex5_min"])
        & (close > ma5)
        & (close > ma10)
        & ((amv > amv_ma10) | (amv_pct >= 2.0) | (rel_d5 > 0.0))
        & (clv5 > 0.0)
        & (ex_rb5 >= em_c["em_rb_min"])
        & (ex_topK_ex5 > 0.0)
        & (rk_ws5 >= em_c["rk_ws_em_min"])
    )
    em_ignite = (
        beat2
        & (ex3 > em_c["em_ig_ex3"])
        & (close > ma5)
        & (close > ma10)
        & ((amv > amv_ma10) | (amv_pct >= 1.5) | (rel_d5 > 0.0))
        & ((ex_rb1 >= em_c["em_ig_rb1"]) | (ex_rb5 >= em_c["em_rb_min"]))
        & (ex_r1 > all_pct[:, None])
        & ((np.nan_to_num(clv1, nan=0.0) > 0.0) | (clv5 > 0.0))
        & (np.nan_to_num(vr_1_20p, nan=0.0) >= em_c["em_ig_vr"])
        & (rk_ws5 >= em_c["rk_ws_em_min"])
    )
    em_sig = (
        hyg
        & (em_steady | em_ignite)
        & (np.nan_to_num(amt_sh_p250, nan=0.5) < em_c["em_p250_max"])
        & (np.nan_to_num(bias20, nan=0.0) < em_c["em_bias_max"])
    )
    est_sig = (
        hyg
        & (amv_st == 1)
        & (rel_d5 > 0.0)
        & (resid_5d > 0.0)
        & (ex5 > est_c["est_ex5_min"])
        & (close > ma10)
        & (close > ma20)
        & (ex_rb5 >= est_c["est_rb_min"])
        & (ex_topK_ex5 > 0.0)
        & (clv5 > 0.0)
        & (rk_ws5 >= est_c["rk_ws_est_min"])
    )
    pb_ok = (
        ((close < ma5) | (sec_r3 < 0.0) | (dd20 <= -2.0))
        & (close >= ma20)
        & (rk_ws5 >= pb_c["rk_ws_pb_min"])
        & (np.nan_to_num(vr_5_20, nan=1.0) <= pb_c["pb_vr520_max"])
        & (np.nan_to_num(vr_1_20, nan=1.0) <= pb_c["pb_vr120_max"])
        & (np.nan_to_num(amt_sh_p250, nan=0.5) < pb_c["pb_p250_max"])
    )

    e1 = (amv_st == -1) & (consec_amv_below >= 2)
    e2 = close < ma20
    e3 = dd20 <= ex_c["exit_dd_sev"]
    e4 = (consec_d5_neg >= 4) & (resid_5d < 0.0) & (clv5 < 0.0)
    sev_brk = present & (e1 | e3)
    mld_brk = present & (~(e1 | e3)) & (e2 | e4)
    was_elev = (
        (np.nan_to_num(amt_sh_p250_max10, nan=0.0) >= ex_c["brk_p250_min"])
        | (np.nan_to_num(bias20_max10, nan=0.0) >= ex_c["brk_bias_min"])
    )
    is_dist = (
        ((np.nan_to_num(vr_5_20_max5, nan=0.0) >= ex_c["brk_vr_min"]) & ((clv5 < 0.0) | (resid_5d < 0.0)))
        | ((np.nan_to_num(vr_3_20, nan=0.0) >= ex_c["brk_vr_min"] + 0.10) & ((clv1 < 0.0) | (clv5 < 0.0)))
        | ((dd20 <= -10.0) & (clv5 < 0.0) & (np.nan_to_num(amt_sh_p250_max10, nan=0.0) >= 0.70))
    )
    true_brk_cond = was_elev & is_dist

    w1, w2, w3, w4 = cr_c["w1"], cr_c["w2"], cr_c["w3"], cr_c["w4"]
    calm_floor = cr_c["calm_floor"]
    crowd_thr = float(cr_c["crowd_thr"])
    cool_days = int(ex_c["cool_days"])
    cool_days_sys = int(ex_c.get("cool_days_sys", cool_days))
    sys_mkt_ret_th = ex_c.get("sys_mkt_ret_th", None)
    mkt_u40 = panel.get("mkt_ret_ew_u40", None)
    if sys_mkt_ret_th is not None and mkt_u40 is not None:
        mkt_u40_f64 = np.asarray(mkt_u40, dtype=np.float64)
        sys_crash_day = np.isfinite(mkt_u40_f64) & (mkt_u40_f64 <= float(sys_mkt_ret_th))
    else:
        sys_crash_day = np.zeros(D, dtype=bool)
    em_max_days = int(em_c["em_max_days"])

    lc_id = np.zeros((D, S), dtype=np.int8)
    crowd_sc = np.full((D, S), np.nan, dtype=np.float32)
    crowd_w_arr = np.zeros((D, S), dtype=bool)
    c_type = np.zeros((D, S), dtype=np.int8)
    exit_day0 = np.zeros((D, S), dtype=bool)
    days_in = np.zeros((D, S), dtype=np.int16)
    cool_arr = np.zeros((D, S), dtype=np.int16)

    for j in range(S):
        in_pool = False
        cool_rem = 0
        pf_rem = 0
        in_cnt = 0
        mild_streak = 0
        from_em = False
        was_crowded_recent = 0
        for t in range(D):
            if not present[t, j]:
                continue
            run_d = (in_cnt + 1) if in_pool else int(consec_abv20[t, j])
            c3_raw = min(max((run_d - 2.0) / 14.0, 0.0), 1.0) * 100.0
            c1v = c1_amt[t, j]
            c3 = c3_raw * (calm_floor + (1.0 - calm_floor) * c1v / 100.0)
            cs = w1 * c1v + w2 * c2_bias[t, j] + w3 * c3 + w4 * c4_div[t, j]
            crowd_sc[t, j] = cs
            is_cw = cs >= crowd_thr

            if not in_pool:
                if cool_rem > 0:
                    lc_id[t, j] = 5
                    c_type[t, j] = 1
                    cool_arr[t, j] = cool_rem
                    cool_rem -= 1
                    continue
                if em_sig[t, j]:
                    in_pool = True
                    pf_rem = 0
                    in_cnt = 1
                    mild_streak = 0
                    from_em = True
                    was_crowded_recent = 1 if is_cw else 0
                    days_in[t, j] = in_cnt
                    if is_cw:
                        lc_id[t, j] = 4
                        crowd_w_arr[t, j] = True
                    else:
                        lc_id[t, j] = 1
                elif est_sig[t, j]:
                    in_pool = True
                    pf_rem = 0
                    in_cnt = 1
                    mild_streak = 0
                    from_em = False
                    was_crowded_recent = 1 if is_cw else 0
                    days_in[t, j] = in_cnt
                    if is_cw:
                        lc_id[t, j] = 4
                        crowd_w_arr[t, j] = True
                    else:
                        lc_id[t, j] = 2
                else:
                    lc_id[t, j] = 0
                    if pf_rem > 0:
                        c_type[t, j] = 2
                        pf_rem -= 1
            else:
                if is_cw:
                    was_crowded_recent = 5
                elif was_crowded_recent > 0:
                    was_crowded_recent -= 1
                do_exit = False
                if sev_brk[t, j]:
                    do_exit = True
                elif mld_brk[t, j]:
                    mild_streak += 1
                    if mild_streak >= 2:
                        do_exit = True
                else:
                    mild_streak = 0

                if do_exit:
                    in_pool = False
                    in_cnt = 0
                    mild_streak = 0
                    from_em = False
                    is_tb = bool(true_brk_cond[t, j]) or (was_crowded_recent > 0 and bool(is_dist[t, j]))
                    was_crowded_recent = 0
                    if is_tb:
                        cd = cool_days_sys if bool(sys_crash_day[t]) else cool_days
                        lc_id[t, j] = 5
                        c_type[t, j] = 1
                        exit_day0[t, j] = True
                        cool_arr[t, j] = cd
                        cool_rem = max(cd - 1, 0)
                    else:
                        lc_id[t, j] = 0
                        c_type[t, j] = 2
                        cool_arr[t, j] = 0
                        pf_rem = max(cool_days - 1, 0)
                else:
                    in_cnt += 1
                    days_in[t, j] = in_cnt
                    if is_cw:
                        lc_id[t, j] = 4
                        crowd_w_arr[t, j] = True
                    elif pb_ok[t, j] and (in_cnt >= 2):
                        lc_id[t, j] = 3
                    elif from_em and (in_cnt <= em_max_days) and (not est_sig[t, j]):
                        lc_id[t, j] = 1
                    else:
                        from_em = False
                        lc_id[t, j] = 2

    # Axis-1 Grade Assignment (+ Track 1 L1A CONCEPT hard-cap on S/A)
    tt = t2["tier_score_thresholds"]
    u40_floor = np.where(levels == "CONCEPT", t2["u40_concept_min"], t2["u40_l23_min"])[None, :]
    is_bull = (mkt3 == "多")[:, None]
    is_trans = (mkt3 == "转换")[:, None]
    is_bear = (mkt3 == "空")[:, None]

    abs_S = (
        (is_bull & (ex5 > 0.5) & (ex_rb5 >= 0.52) & (ex_topK_ex5 > 0.0) & (clv5 > 0.0) & (close > ma10) & (u40_n >= u40_floor))
        | (is_trans & (sec_r5 > 0.0) & (ex5 > 1.5) & (ex_rb5 >= 0.55) & (ex_topK_ex5 > 0.0) & (clv5 > 0.02) & (close > ma10) & (close > ma20) & (u40_n >= u40_floor))
        | (is_bear & (sec_r5 > 1.5) & (sec_r10 > 0.0) & (ex5 > 3.0) & (ex10 > 3.0) & (ex_rb5 >= 0.58) & (ex_r5 > 0.0) & (ex_abv20 >= 0.45) & (clv5 > 0.05) & (close > ma10) & (close > ma20) & (u40_n >= u40_floor))
    )
    abs_A = (
        (is_bull & (ex5 > 0.0) & (ex_rb5 >= 0.50) & (ex_topK_ex5 > 0.0) & (u40_n >= u40_floor))
        | (is_trans & (ex5 > 0.5) & (ex_rb5 >= 0.52) & (ex_topK_ex5 > 0.0) & (close > ma10) & (u40_n >= u40_floor))
        | (is_bear & (sec_r5 > 0.5) & (ex5 > 2.0) & (ex_rb5 >= 0.55) & (ex_r5 > 0.0) & (clv5 > 0.02) & (close > ma20) & (u40_n >= u40_floor))
    )
    thr_S = np.where(is_bull, tt["S_bull"], np.where(is_trans, tt["S_trans"], tt["S_bear"]))
    thr_A = np.where(is_bull, tt["A_bull"], np.where(is_trans, tt["A_trans"], tt["A_bear"]))

    is_active = (lc_id >= 1) & (lc_id <= 4)
    grade = np.zeros((D, S), dtype=np.int8)
    grade[lc_id == 5] = 1
    # CONCEPT L1A parasite strictly forbidden from S/A (capped at B if active)
    allow_sa = ~l1a_parasite_concept
    cond_s = is_active & allow_sa & abs_S & (score >= thr_S)
    cond_a = is_active & allow_sa & (~cond_s) & abs_A & (score >= thr_A)
    cond_b = is_active & (~cond_s) & (~cond_a)
    grade[cond_b] = 2
    grade[cond_a] = 3
    grade[cond_s] = 4

    z_thr = float(t2.get("zombie_b_score_floor", 40.0))
    z_neg = float(t2.get("zombie_b_amv_neg_floor", 45.0))
    if z_thr > 0.0:
        low_sc = np.isfinite(score) & (score < z_thr)
        low_sc_prev = np.vstack([np.zeros((1, S), dtype=bool), low_sc[:-1]])
        zombie_b = (grade == 2) & ((low_sc & low_sc_prev) | ((amv_st == -1) & (ex5 < 0.0) & np.isfinite(score) & (score < z_neg)))
        grade = np.where(zombie_b, 0, grade)
        lc_id = np.where(zombie_b, 0, lc_id)
        crowd_w_arr = np.where(zombie_b, False, crowd_w_arr)

    # H7 实证只读观测：板块指数 250 日因果前高压力距离（不改打分，供良性回调/看盘排压参考）
    sr250_d_over = np.full((D, S), 0.50, dtype=np.float32)
    for t_sr in range(60, D):
        s0_sr = max(0, t_sr - 250)
        sl_sr = close[s0_sr : max(s0_sr + 1, t_sr - 2)]
        with np.errstate(all="ignore"):
            h250_sr = np.nanmax(sl_sr, axis=0)
        cur_sr = close[t_sr]
        ov_sr = np.where(np.isfinite(cur_sr) & (cur_sr > 0.0) & np.isfinite(h250_sr) & (h250_sr > cur_sr * 1.005), (h250_sr - cur_sr) / cur_sr, 0.50)
        sr250_d_over[t_sr] = ov_sr.astype(np.float32)

    return {
        "v3_grade_id": grade,
        "v3_lifecycle_id": lc_id,
        "v3_score": score.astype(np.float32),
        "crowd_score": crowd_sc,
        "crowd_warn": crowd_w_arr,
        "c_type": c_type,
        "exit_day0": exit_day0,
        "v3_days_in": days_in,
        "v3_cool": cool_arr,
        "ex_topK_pass": ex_topK_pass,
        "l1a_parasite_concept": l1a_parasite_concept,
        "sr250_d_overhead": sr250_d_over,
    }


def compute_day_track3_roles(
    t: int,
    panel: Dict[str, Any],
    cfg: Dict[str, Any],
    sec_mem_indices: List[np.ndarray],
) -> Dict[str, Any]:
    """Compute exact Track 3 (L2_ew40 + M5_calm_dilutefree + E1_balanced) for a single day t."""
    t3 = cfg["track3"]
    Mem = panel["Mem"]
    N_stk, S_sec = Mem.shape
    present_t = panel["present"][t]
    is_st = panel["is_st"]

    # Strictly causal 60d market-neutral excess linkage (ew20 halflife=10)
    s0 = max(0, t - 59)
    s1 = t + 1
    mkt = panel["mkt_ret_ew_u40"][s0:s1].astype(np.float64)
    R_stk = panel["ret_1d"][s0:s1].astype(np.float64)
    R_sec = panel["pct"][s0:s1].astype(np.float64)
    E_stk = _market_neutral_excess(R_stk, mkt)
    E_sec = _market_neutral_excess(R_sec, mkt)

    # 20d halflife=10 ew_corr on all (stock, sector) edges (fast matrix multiply)
    ew20_mat = _ew_corr_rect(E_stk[-20:], E_sec[-20:], halflife=10.0, min_obs=10)

    c_t = panel["close"][t].astype(np.float64)
    m20_t = panel["ma20"][t].astype(np.float64)
    m20p5_t = panel["ma20_prev5"][t].astype(np.float64)
    ab20_t = panel["above_ma20"][t]
    r1_t = panel["ret_1d"][t].astype(np.float64)
    r5_t = panel["ret_5d"][t].astype(np.float64)
    r10_t = panel["ret_10d"][t].astype(np.float64)
    r15_t = panel["ret_15d"][t].astype(np.float64)
    bias20_t = np.where(np.isfinite(m20_t) & (m20_t > 0.0), (c_t / m20_t - 1.0) * 100.0, np.nan)
    u40_t = panel["u40"][t]
    mcap_t = panel["mcap_prev"][t].astype(np.float64)
    amt5_t = panel["amt_5d"][t].astype(np.float64)
    if "amt_20d" in panel:
        amt20_t = panel["amt_20d"][t].astype(np.float64)
    else:
        lo20 = max(0, t - 19)
        with np.errstate(all="ignore"):
            amt20_t = np.nanmean(panel["amount"][lo20 : t + 1].astype(np.float64), axis=0)
    zt15_t = panel["zt_15d"][t]
    mc15_t = panel["max_consec_15d"][t]
    fage_t = panel["first_zt_age_15d"][t]
    samv_t = panel["stock_amv"][t].astype(np.float64)
    samv2_t = panel["samv_2"][t].astype(np.float64)
    samv5_t = panel["samv_5"][t].astype(np.float64)
    amvm_t = panel["amv_multi"][t]

    sec_amv0 = panel["amv"][t].astype(np.float64)
    sec_amv2 = panel["amv"][t - 2].astype(np.float64) if t >= 2 else np.full(S_sec, np.nan)
    sec_amv5 = panel["amv"][t - 5].astype(np.float64) if t >= 5 else np.full(S_sec, np.nan)
    lo5 = max(0, t - 4)
    lo20 = max(0, t - 19)
    sec_amt5 = np.nanmean(panel["sec_amt_stk"][lo5 : t + 1].astype(np.float64), axis=0)
    sec_amt20 = np.nanmean(panel["sec_amt_stk"][lo20 : t + 1].astype(np.float64), axis=0)
    ex_br_s = panel["ex_topK_rel_breadth_5d"][t].astype(np.float64)

    all_idx = panel["all_idx"].astype(np.float64)
    mkt_ret5 = float((all_idx[t] / all_idx[t - 5] - 1.0) * 100.0) if (t >= 5 and all_idx[t - 5] > 0) else 0.0

    ew_min = float(t3["link_ew20_min"])
    bias_cap = float(t3["mid_bias_cap"])
    ret15_cap = float(t3["mid_ret15_cap"])
    mc_cap = int(t3["mid_mc_cap"])
    ew = t3["ech_weights"]
    et = t3["ech_thresholds"]

    leaders_by_sec: List[List[Dict[str, Any]]] = [[] for _ in range(S_sec)]
    mids_by_sec: List[List[Dict[str, Any]]] = [[] for _ in range(S_sec)]
    ech_health = np.full(S_sec, np.nan, dtype=np.float32)
    ech_label = np.zeros(S_sec, dtype=np.int8)
    nl_u40_act = np.full(S_sec, np.nan, dtype=np.float32)
    n_lead_u40 = np.zeros(S_sec, dtype=np.int16)
    n_lead_mic = np.zeros(S_sec, dtype=np.int16)
    n_mids = np.zeros(S_sec, dtype=np.int16)

    for j in range(S_sec):
        if not present_t[j]:
            continue
        mems = sec_mem_indices[j]
        if len(mems) == 0:
            continue
        valid_m = (~is_st[mems]) & np.isfinite(c_t[mems])
        if t3.get("role_redline_veto", True) and "role_redline" in panel:
            rr_m = panel["role_redline"][t, mems]
            valid_m = valid_m & (~rr_m)
        v_idx = mems[valid_m]
        nv = len(v_idx)
        if nv == 0:
            continue

        ew_v = ew20_mat[v_idx, j]
        pass_link = ew_v >= ew_min

        # 1. Leaders (TIER1_UP_LEADER)
        r15_v = np.nan_to_num(r15_t[v_idx], nan=-999.0)
        ret_cut = float(np.percentile(r15_v, 80)) if nv >= 5 else 5.0
        zt15_v = zt15_t[v_idx]
        mc15_v = mc15_t[v_idx]
        fage_v = fage_t[v_idx]

        cand_l = ((zt15_v >= 2) | (mc15_v >= 2) | ((zt15_v >= 1) & (r15_v >= ret_cut))) & pass_link & (r15_v > 0.0)
        l_pos = np.flatnonzero(cand_l)
        leader_set = set()
        if len(l_pos) > 0:
            cap_l = max(3, min(5, int(nv * 0.15)))
            l_order = sorted(
                l_pos.tolist(),
                key=lambda k: (int(mc15_v[k]), int(zt15_v[k]), int(fage_v[k]), float(r15_v[k])),
                reverse=True,
            )[:cap_l]
            for k in l_order:
                gi = int(v_idx[k])
                leader_set.add(gi)
                is_u40_i = bool(u40_t[gi])
                rw_i = (float(samv_t[gi] / sec_amv0[j]) * 100.0) if (np.isfinite(samv_t[gi]) and sec_amv0[j] > 0) else None
                leaders_by_sec[j].append({
                    "stock_idx": gi,
                    "streak": int(mc15_v[k]),
                    "zt_15d": int(zt15_v[k]),
                    "ret_15d": _f(r15_v[k], 1),
                    "pct": _f(r1_t[gi], 2),
                    "leader_ew20": _f(float(ew_v[k]), 2),
                    "is_micro_cap": not is_u40_i,
                    "rel_w_pct": _f(rw_i, 2),
                })

        # 2. Capacity Trend Mid-Caps (TIER2_WEIGHT_LEADER, M5_calm_dilutefree)
        with np.errstate(all="ignore"):
            w0_amv = np.where((sec_amv0[j] > 0) & np.isfinite(samv_t[v_idx]), samv_t[v_idx] / sec_amv0[j], np.nan)
            w2_amv = np.where((sec_amv2[j] > 0) & np.isfinite(samv2_t[v_idx]), samv2_t[v_idx] / sec_amv2[j], np.nan)
            w5_amv = np.where((sec_amv5[j] > 0) & np.isfinite(samv5_t[v_idx]), samv5_t[v_idx] / sec_amv5[j], np.nan)
            w0_amt = np.where((sec_amt5[j] > 0) & np.isfinite(amt5_t[v_idx]), amt5_t[v_idx] / sec_amt5[j], np.nan)
            w20_amt = np.where((sec_amt20[j] > 0) & np.isfinite(amt20_t[v_idx]), amt20_t[v_idx] / sec_amt20[j], np.nan)

        w_hyb = np.where(np.isfinite(w0_amv), w0_amv, w0_amt)
        tk30 = max(5, int(nv * 0.30))
        ord_w = np.argsort(-np.where(np.isfinite(w_hyb), w_hyb, -1e30))
        in_top_w = np.zeros(nv, dtype=bool)
        in_top_w[ord_w[: min(tk30, nv)]] = np.isfinite(w_hyb[ord_w[: min(tk30, nv)]])

        has_amv = np.isfinite(w0_amv) & np.isfinite(w5_amv)
        amt_exp = np.isfinite(amt20_t[v_idx]) & (amt20_t[v_idx] > 0.0) & (amt5_t[v_idx] >= amt20_t[v_idx] * 1.05)
        amt_sh_ok = np.isfinite(w0_amt) & np.isfinite(w20_amt) & ((w0_amt >= w20_amt * 0.95) | (amt5_t[v_idx] >= amt20_t[v_idx] * 1.20))
        amt_rise_5y = amt_exp & amt_sh_ok
        w_rise_amv = (w0_amv > w2_amv) & (w0_amv > w5_amv)
        own_amv_rise = amvm_t[v_idx] & np.isfinite(samv5_t[v_idx]) & (samv_t[v_idx] > samv5_t[v_idx]) & amt_exp
        cap_rise = np.where(has_amv, w_rise_amv | own_amv_rise, amt_rise_5y)

        mc_v = mcap_t[v_idx]
        am_v = amt5_t[v_idx]
        p55_mc = float(np.nanpercentile(mc_v, 55)) if np.isfinite(mc_v).any() else 8e9
        p60_am = float(np.nanpercentile(am_v, 60)) if np.isfinite(am_v).any() else 3e8
        mcap_th = max(4e9, min(8e9, p55_mc))
        amt_th = max(1e8, min(3e8, p60_am))

        not_lead = np.array([int(g) not in leader_set for g in v_idx], dtype=bool)
        smooth_trend = (
            u40_t[v_idx]
            & (c_t[v_idx] > m20_t[v_idx])
            & (m20_t[v_idx] >= m20p5_t[v_idx])
            & (r10_t[v_idx] > -3.0)
            & (bias20_t[v_idx] <= bias_cap)
            & (r15_v <= ret15_cap)
            & (mc15_v <= mc_cap)
            & (mc_v >= mcap_th)
            & (am_v >= amt_th)
        )
        cand_m = pass_link & in_top_w & cap_rise & smooth_trend & not_lead
        m_pos = np.flatnonzero(cand_m)
        if len(m_pos) > 0:
            cap_m = max(3, min(6, int(nv * 0.15)))
            m_order = sorted(
                m_pos.tolist(),
                key=lambda k: float(np.nan_to_num(w_hyb[k], nan=0.0)) * (0.5 + max(float(ew_v[k]), 0.0)),
                reverse=True,
            )[:cap_m]
            for k in m_order:
                gi = int(v_idx[k])
                mids_by_sec[j].append({
                    "stock_idx": gi,
                    "rel_w_pct": _f(float(w_hyb[k]) * 100.0, 2),
                    "ret_15d": _f(r15_v[k], 1),
                    "pct": _f(r1_t[gi], 2),
                    "leader_ew20": _f(float(ew_v[k]), 2),
                    "bias_ma20": _f(bias20_t[gi], 1),
                })

        # 3. Echelon Health (E1_balanced)
        nlu = sum(1 for x in leaders_by_sec[j] if not x["is_micro_cap"])
        nlm = sum(1 for x in leaders_by_sec[j] if x["is_micro_cap"])
        nl = nlu + nlm
        nm = len(mids_by_sec[j])
        n_lead_u40[j] = nlu
        n_lead_mic[j] = nlm
        n_mids[j] = nm

        nl_u40_m = u40_t[v_idx] & not_lead
        cnt_nlu = int(nl_u40_m.sum())
        if cnt_nlu > 0:
            ok_nlu = nl_u40_m & ab20_t[v_idx] & (np.nan_to_num(r5_t[v_idx], nan=-999.0) > mkt_ret5 - 2.0)
            act_r = float(ok_nlu.sum()) / float(cnt_nlu)
        else:
            act_r = float("nan")
        nl_u40_act[j] = act_r

        ex_br_j = float(ex_br_s[j]) if np.isfinite(ex_br_s[j]) else 0.0
        act_c = act_r if np.isfinite(act_r) else 0.0
        c_lead = min(max((nlu + 0.4 * nlm) / 2.0, 0.0), 1.0)
        c_mid = min(max(nm / 2.0, 0.0), 1.0)
        c_exbr = min(max((ex_br_j - 0.25) / 0.50, 0.0), 1.0)
        c_act = min(max((act_c - 0.20) / 0.60, 0.0), 1.0)
        eh = 100.0 * (ew["w_l"] * c_lead + ew["w_m"] * c_mid + ew["w_b"] * c_exbr + ew["w_a"] * c_act)
        ech_health[j] = eh

        if nl >= 1 and nm >= 1 and ex_br_j >= et["br_full"] and eh >= et["eh_full"]:
            ech_label[j] = ECH_FULL
        elif nm >= 1 and (ex_br_j >= et["br_mid"] or act_c >= et["act_mid"]):
            ech_label[j] = ECH_MID
        elif nl >= 1:
            ech_label[j] = ECH_LONE
        else:
            ech_label[j] = ECH_NONE

    return {
        "ew20_mat": ew20_mat,
        "leaders_by_sec": leaders_by_sec,
        "mids_by_sec": mids_by_sec,
        "ech_health": ech_health,
        "ech_label": ech_label,
        "nl_u40_act": nl_u40_act,
        "n_lead_u40": n_lead_u40,
        "n_lead_mic": n_lead_mic,
        "n_mids": n_mids,
    }


def _clean_name_root(nm: str) -> str:
    for suf in ("概念股", "概念", "板块"):
        if nm.endswith(suf) and len(nm) > len(suf) + 1:
            return nm[: -len(suf)]
    return nm


def compute_day_track1_l1b_and_l1c(
    t: int,
    panel: Dict[str, Any],
    v3_base: Dict[str, np.ndarray],
    t3_day: Dict[str, Any],
    cfg: Dict[str, Any],
    sec_scope_mask: np.ndarray,
    sec_mems_nonst: List[np.ndarray],
    stk_l1_oh: np.ndarray,
    sec_l1_id: np.ndarray,
    name_map: Dict[str, str],
) -> Dict[str, Any]:
    """Run Track 1 Layer 1B (Driver Attribution) + Layer 1C (Two-Level Clustering) integrated with Track 2 & 3."""
    present_t = panel["present"][t]
    levels = panel["sec_levels"]
    sec_codes = panel["sec_codes"]
    sec_names = panel["sec_names"]
    Mem = panel["Mem"]
    u40_t = panel["u40"][t]
    l2_pidx = panel["l2_primary_idx"]
    stocks = panel["stocks"]
    N_stk, S_sec = Mem.shape
    K_L1 = stk_l1_oh.shape[1]

    v3_g = v3_base["v3_grade_id"][t].copy()
    v3_lc = v3_base["v3_lifecycle_id"][t]
    v3_sc = v3_base["v3_score"][t]
    v3_cw = v3_base["crowd_warn"][t]
    v3_cr = v3_base["crowd_score"][t]
    ex_topK_pass_t = v3_base["ex_topK_pass"][t]
    l1a_para_c = v3_base["l1a_parasite_concept"][t]

    ex_rb5_t = panel["ex_topK_rel_breadth_5d"][t]
    sec_r5_t = panel["sec_ret_5d"][t]
    ex_r5_t = panel["ex_ret_5d"][t]
    n_valid_t = panel["n_valid_mem"][t]
    mkt2 = str(panel["mkt_amv_state"][t])
    mkt3 = str(panel["mkt_state3"][t])

    def _extract_drivers(sec_idxs: np.ndarray) -> List[np.ndarray]:
        r5_t = panel["ret_5d"][t]
        r15_t = panel["ret_15d"][t]
        zt_t = panel["zt_15d"][t]
        out_d: List[np.ndarray] = []
        for j in sec_idxs:
            m = sec_mems_nonst[int(j)]
            if len(m) == 0:
                out_d.append(np.empty(0, dtype=np.int32))
                continue
            r5m, r15m, ztm = r5_t[m], r15_t[m], zt_t[m]
            f5, f15 = np.isfinite(r5m), np.isfinite(r15m)
            sel = (ztm >= 2) & (f5 | f15)
            n5 = int(f5.sum())
            if n5 > 0:
                k5 = min(3, n5)
                sel[np.argpartition(np.where(f5, r5m, -1e9), -k5)[-k5:]] = True
            n15 = int(f15.sum())
            if n15 > 0:
                k15 = min(3, n15)
                sel[np.argpartition(np.where(f15, r15m, -1e9), -k15)[-k15:]] = True
            out_d.append(m[sel])
        return out_d

    # ---- Layer 1B: Driver Attribution Competition across active CONCEPTs ----
    l1b_c = cfg["track1"]["l1b"]
    sab_c = np.where(present_t & sec_scope_mask & (levels == "CONCEPT") & (v3_lc >= 1) & (v3_lc <= 4))[0]
    attr_purity = np.full(S_sec, np.nan, dtype=np.float32)
    attr_eff = np.full(S_sec, np.nan, dtype=np.float32)
    attr_parent = np.full(S_sec, -1, dtype=np.int16)
    driver_parasite = np.zeros(S_sec, dtype=bool)
    folded_children: Dict[int, List[int]] = defaultdict(list)

    t0_w = max(0, t - 59)
    mkt_w = panel["all_pct"][t0_w : t + 1].astype(np.float64)

    if len(sab_c) > 0:
        c_drvs = _extract_drivers(sab_c)
        D_sab = np.zeros((N_stk, len(sab_c)), dtype=np.float32)
        for loc, dr in enumerate(c_drvs):
            if len(dr):
                D_sab[dr, loc] = 1.0
        all_drv = np.where(D_sab.sum(axis=1) > 0)[0]
        if len(all_drv) > 0:
            E_stk = _market_neutral_excess(panel["ret_1d"][t0_w : t + 1, all_drv].astype(np.float64), mkt_w)
            E_sec = _market_neutral_excess(panel["pct"][t0_w : t + 1, sab_c].astype(np.float64), mkt_w)
            cm = _ew_corr_rect(E_stk[-20:], E_sec[-20:], halflife=10.0, min_obs=10)
            nv_c = np.maximum(n_valid_t[sab_c].astype(np.float32), 12.0)
            pur_c = np.sqrt(16.0 / np.maximum(nv_c, 16.0))
            br_c = np.clip(np.nan_to_num(ex_rb5_t[sab_c], nan=0.40), 0.05, 1.0)
            p1a_c = np.where(ex_topK_pass_t[sab_c], 1.0, float(l1b_c["l1a_fail_damping"])).astype(np.float32)
            mem_sub = Mem[np.ix_(all_drv, sab_c)].astype(np.float32)
            raw_w = mem_sub * (pur_c * br_c * p1a_c)[None, :] * np.clip(cm, 0.02, 1.0)
            rs = raw_w.sum(axis=1, keepdims=True)
            W = np.divide(raw_w, rs, out=np.zeros_like(raw_w), where=rs > 1e-12)
            drv_pos = {int(s): i for i, s in enumerate(all_drv)}
            for loc, j in enumerate(sab_c):
                dr = c_drvs[loc]
                nd = len(dr)
                if nd == 0:
                    continue
                di = np.array([drv_pos[int(s)] for s in dr], dtype=np.int32)
                ws = W[di, :]
                own_eff = float(ws[:, loc].sum())
                pur_val = own_eff / nd
                spill = ws.sum(axis=0).copy()
                spill[loc] = -1.0
                bp = int(np.argmax(spill))
                if spill[bp] > 0.0:
                    p_sec = int(sab_c[bp])
                    pr = own_eff / max(float(spill[bp]), 1e-6)
                else:
                    p_sec = -1
                    pr = 99.0
                attr_purity[j] = pur_val
                attr_eff[j] = own_eff
                attr_parent[j] = p_sec
                if pr < float(l1b_c["pr_max"]) and pur_val < float(l1b_c["pur_max"]) and own_eff < float(l1b_c["eff_max"]):
                    driver_parasite[j] = True
                    if p_sec >= 0:
                        folded_children[p_sec].append(int(j))

    # Final integrated CONCEPT parasite flag -> hard-cap S/A to B!
    is_parasite = l1a_para_c | driver_parasite
    v3_g[(levels == "CONCEPT") & is_parasite & (v3_g >= 3)] = 2

    # ---- Layer 1C: Two-Level Continuous Average-Linkage Clustering ----
    # Candidate pool for macro themes: non-parasite v3 S/A + high-conviction EMERGING/MAIN_UP/PB B-tier when active
    l1c_c = cfg["track1"]["l1c"]
    sw = l1c_c["sim_weights"]
    w1, w2, w3, w4 = sw["w1"], sw["w2"], sw["w3"], sw["w4"]

    # Primary: v3 S/A (non-parasite for CONCEPT; all SW L2/L3 allowed with soft penalty already applied)
    is_clean = ~((levels == "CONCEPT") & is_parasite)
    sa_clean = present_t & sec_scope_mask & (v3_g >= 3) & is_clean
    # Supplement with strong active B-tier (score >= 70 & ex_rb5 >= 0.50 & ex_ret_5d > 0) so Track 1 clustering
    # captures clean supporting concepts/L3s around scarce Track 2 S/A anchors!
    if mkt3 == "多":
        b_sup = present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 70.0) & (np.nan_to_num(ex_rb5_t, nan=0.0) >= 0.50) & (np.nan_to_num(ex_r5_t, nan=-99.0) > 0.0)
        act_mask = sa_clean | b_sup
    elif mkt3 == "转换":
        b_sup = present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 74.0) & (np.nan_to_num(ex_rb5_t, nan=0.0) >= 0.50) & (np.nan_to_num(ex_r5_t, nan=-99.0) > 0.5)
        act_mask = (sa_clean & (np.nan_to_num(ex_rb5_t, nan=0.0) >= 0.48) & (np.nan_to_num(ex_r5_t, nan=-99.0) > 0.0)) | b_sup
    else:  # 空
        b_sup = present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 78.0) & (np.nan_to_num(ex_rb5_t, nan=0.0) >= 0.52) & (np.nan_to_num(ex_r5_t, nan=-99.0) > 1.5) & (np.nan_to_num(sec_r5_t, nan=-99.0) > 0.0)
        act_mask = (sa_clean & (np.nan_to_num(ex_rb5_t, nan=0.0) >= 0.50) & (np.nan_to_num(ex_r5_t, nan=-99.0) > 0.0)) | b_sup

    act_c = np.where(act_mask & (levels == "CONCEPT"))[0]
    act_l = np.where(act_mask & (levels != "CONCEPT"))[0]

    # Level 1: Fine Concept Sub-Clusters (backward-compatible `concept_clusters` + `concept_to_cluster`)
    l1_cls_local: List[List[int]] = []
    concept_clusters_out: List[Dict[str, Any]] = []
    concept_to_cluster_out: Dict[str, str] = {}
    if len(act_c) > 0:
        E_c = _market_neutral_excess(panel["pct"][t0_w : t + 1, act_c].astype(np.float64), mkt_w)
        corr_c = np.clip(_unweighted_corr_sym(E_c[-20:], min_obs=10), 0.0, 1.0)
        dc_l = _extract_drivers(act_c)
        D_c = np.zeros((N_stk, len(act_c)), dtype=np.float32)
        for loc, dr in enumerate(dc_l):
            if len(dr):
                D_c[dr, loc] = 1.0
        U_c = (Mem[:, act_c] * u40_t[:, None]).astype(np.float32)
        rl1 = stk_l1_oh.T @ U_c
        P_c = np.divide(rl1, rl1.sum(axis=0, keepdims=True), out=np.zeros_like(rl1), where=rl1.sum(axis=0, keepdims=True) > 0)
        sim_c = w1 * corr_c + w2 * _cosine_sim_cols(D_c) + w3 * _cosine_sim_cols(U_c) + w4 * (P_c.T @ P_c)
        l1_cls_local = _avg_linkage_clusters(sim_c, threshold=float(l1c_c["tau_l1"]))

        for grp in l1_cls_local:
            gs = act_c[grp]
            sub_sim = sim_c[np.ix_(grp, grp)]
            best_loc = max(
                range(len(grp)),
                key=lambda p: float(v3_sc[gs[p]])
                * (0.75 + 0.25 * float(sub_sim[p].mean()))
                * (1.0 + 0.12 * math.sqrt(16.0 / max(float(n_valid_t[gs[p]]), 16.0))),
            )
            rep = int(gs[best_loc])
            cid = f"CL_{sec_codes[rep]}"
            rep_g = GRADE_ID_TO_NAME[int(v3_g[rep])]
            rep_lc = int(v3_lc[rep])
            rep_bk = "pullback" if rep_lc == 3 else ("watch" if rep_g == "B" else "accel")
            sorted_gs = sorted(gs.tolist(), key=lambda jj: float(v3_sc[jj]), reverse=True)
            for jj in sorted_gs:
                concept_to_cluster_out[str(sec_codes[jj])] = cid
            concept_clusters_out.append({
                "cluster_id": cid,
                "rep_code": str(sec_codes[rep]),
                "rep_name": str(sec_names[rep]),
                "rep_grade": rep_g,
                "rep_badge_key": rep_bk,
                "rep_score": _f(float(v3_sc[rep]), 1),
                "max_score": _f(float(np.max(v3_sc[gs])), 1),
                "rep_pct": _f(float(panel["pct"][t, rep]), 2),
                "cluster_size": int(len(gs)),
                "member_codes": [str(sec_codes[jj]) for jj in sorted_gs],
                "members": [
                    {
                        "code": str(sec_codes[jj]),
                        "name": str(sec_names[jj]),
                        "grade": GRADE_ID_TO_NAME[int(v3_g[jj])],
                        "badge_key": "pullback" if int(v3_lc[jj]) == 3 else ("watch" if int(v3_g[jj]) == 2 else "accel"),
                        "mainline_score": _f(float(v3_sc[jj]), 1),
                        "pct": _f(float(panel["pct"][t, jj]), 2),
                        "lifecycle_stage": LIFECYCLE_ID_TO_NAME[int(v3_lc[jj])],
                        "crowd_score": _f(float(v3_cr[jj]), 1),
                    }
                    for jj in sorted_gs
                ],
                "macro_theme_id": "",
                "macro_theme_name": "",
            })

    # Level 2: Unified Macro Themes (L2 + L3 + Level-1 Concept Clusters)
    n_l1 = len(l1_cls_local)
    n_ind = len(act_l)
    M2 = n_l1 + n_ind
    macro_themes_out: List[Dict[str, Any]] = []
    sec_to_theme: Dict[int, Tuple[str, str]] = {}

    if M2 > 0:
        R_l2 = np.full((t - t0_w + 1, M2), np.nan, dtype=np.float32)
        D_l2 = np.zeros((N_stk, M2), dtype=np.float32)
        U_l2 = np.zeros((N_stk, M2), dtype=np.float32)
        P_l2 = np.zeros((K_L1, M2), dtype=np.float32)
        item_secs: List[np.ndarray] = []
        item_cids: List[Optional[str]] = []

        for k, grp in enumerate(l1_cls_local):
            gs = act_c[grp]
            item_secs.append(gs)
            item_cids.append(concept_clusters_out[k]["cluster_id"])
            R_l2[:, k] = np.nanmean(panel["pct"][t0_w : t + 1, gs], axis=1)
            D_l2[:, k] = D_c[:, grp].mean(axis=1)
            U_l2[:, k] = U_c[:, grp].mean(axis=1)
            ps = P_c[:, grp].mean(axis=1)
            if ps.sum() > 0:
                P_l2[:, k] = ps / ps.sum()

        if n_ind > 0:
            di_l = _extract_drivers(act_l)
            U_ind = (Mem[:, act_l] * u40_t[:, None]).astype(np.float32)
            for m_i, j in enumerate(act_l):
                k = n_l1 + m_i
                item_secs.append(np.array([int(j)], dtype=np.int32))
                item_cids.append(None)
                R_l2[:, k] = panel["pct"][t0_w : t + 1, j]
                if len(di_l[m_i]):
                    D_l2[di_l[m_i], k] = 1.0
                U_l2[:, k] = U_ind[:, m_i]
                if sec_l1_id[j] >= 0:
                    P_l2[sec_l1_id[j], k] = 1.0

        E_l2 = _market_neutral_excess(R_l2.astype(np.float64), mkt_w)
        corr_l2 = np.clip(_unweighted_corr_sym(E_l2[-20:], min_obs=10), 0.0, 1.0)
        sim_l2 = w1 * corr_l2 + w2 * _cosine_sim_cols(D_l2) + w3 * _cosine_sim_cols(U_l2) + w4 * (P_l2.T @ P_l2)
        if n_l1 > 0 and n_ind > 0:
            mem_bin_l2 = np.zeros((N_stk, M2), dtype=np.float32)
            for k_m, secs_m in enumerate(item_secs):
                mem_bin_l2[:, k_m] = (Mem[:, secs_m].sum(axis=1) > 0).astype(np.float32)
            shared_cnt = mem_bin_l2.T @ mem_bin_l2
            for a_i in range(n_l1):
                for b_i in range(n_l1, M2):
                    if shared_cnt[a_i, b_i] < 1.0:
                        sim_l2[a_i, b_i] = 0.0
                        sim_l2[b_i, a_i] = 0.0
        m_cls = _avg_linkage_clusters(sim_l2, threshold=float(l1c_c["tau_l2"]))

        qual_raw: List[Tuple[float, np.ndarray, List[int]]] = []
        for g in m_cls:
            secs = np.concatenate([item_secs[ii] for ii in g])
            n_sec = int(len(secs))
            n_s = int((v3_g[secs] == 4).sum())
            n_sa = int((v3_g[secs] >= 3).sum())
            has_ind = bool(np.any(levels[secs] != "CONCEPT"))
            sc_sorted = np.sort(v3_sc[secs])[::-1]
            max_sc = float(sc_sorted[0])
            top3_sc = float(sc_sorted[:3].mean())
            m_rb = float(np.nanmean(ex_rb5_t[secs]))
            top3_idx = secs[np.argsort(v3_sc[secs])[::-1][:3]]
            m_r5 = float(np.nanmean(sec_r5_t[top3_idx]))
            m_ex5 = float(np.nanmean(ex_r5_t[top3_idx]))
            # Track 1 frozen theme score formula + Track 3 echelon support
            t_score = 0.65 * top3_sc + 25.0 * m_rb + 3.0 * math.log1p(n_sec) + (4.0 if has_ind else 0.0) + (2.5 if n_s >= 1 else 0.0)

            if mkt3 == "多":
                ok = (n_sa >= 1 and n_sec >= 2) or (n_s >= 1 and max_sc >= 86.0) or (n_sec >= 3 and max_sc >= 74.0)
            elif mkt3 == "转换":
                if mkt2 == "空":
                    ok = ((n_s >= 1) or (n_sa >= 2 and has_ind)) and (m_ex5 > 0.5)
                else:
                    ok = ((n_sa >= 1) or (n_sec >= 3 and has_ind)) and (m_ex5 > 0.0)
            else:  # 空
                ok = ((n_s >= 1) or (n_sa >= 2 and max_sc >= 83.0)) and (m_ex5 > 0.5) and (m_r5 > -1.0)

            if ok:
                qual_raw.append((t_score, secs, g))

        qual_raw.sort(key=lambda x: x[0], reverse=True)
        caps = l1c_c["regime_caps"]
        cap = caps["多"] if mkt3 == "多" else (caps["空"] if mkt3 == "空" else (caps["转换_amv空"] if mkt2 == "空" else caps["转换_amv多"]))
        qual_raw = qual_raw[:cap]

        ew = cfg["track3"]["ech_weights"]
        et = cfg["track3"]["ech_thresholds"]

        for rank, (t_score, secs, g) in enumerate(qual_raw, 1):
            sim_w = None
            if len(secs) > 1:
                E_w = _market_neutral_excess(panel["pct"][t0_w : t + 1, secs].astype(np.float64), mkt_w)
                sim_w = np.clip(_unweighted_corr_sym(E_w[-20:], min_obs=10), 0.0, 1.0)

            # Theme Name: central pure mother concept + mapped core L2
            c_pos = [idx for idx, j in enumerate(secs) if levels[j] == "CONCEPT"]
            l2_secs = [int(j) for j in secs if levels[j] == "L2"]
            l3_secs = [int(j) for j in secs if levels[j] == "L3"]

            mother_c = ""
            if c_pos:
                focused = [p for p in c_pos if n_valid_t[secs[p]] <= 220] or c_pos
                best_p = max(
                    focused,
                    key=lambda p: float(v3_sc[secs[p]])
                    * (0.75 + 0.25 * (float(sim_w[p].mean()) if sim_w is not None else 1.0))
                    * (1.0 + 0.12 * math.sqrt(16.0 / max(float(n_valid_t[secs[p]]), 16.0)) + 0.08 * min(float(attr_purity[secs[p]]) if np.isfinite(attr_purity[secs[p]]) else 0.15, 0.6)),
                )
                mother_c = str(sec_names[secs[best_p]])

            core_l2 = ""
            if l2_secs:
                core_l2 = str(sec_names[max(l2_secs, key=lambda j: float(v3_sc[j]))])
            elif l3_secs:
                best_l3 = max(l3_secs, key=lambda j: float(v3_sc[j]))
                m_u40 = np.where((Mem[:, best_l3] > 0) & u40_t)[0]
                votes = l2_pidx[m_u40]
                votes = votes[votes >= 0]
                if len(votes):
                    vv, cc = np.unique(votes, return_counts=True)
                    core_l2 = str(sec_names[vv[int(np.argmax(cc))]])
                else:
                    core_l2 = str(sec_names[best_l3])
            elif c_pos:
                u_mask = np.any(Mem[:, secs[c_pos]] > 0, axis=1) & u40_t
                votes = l2_pidx[u_mask]
                votes = votes[votes >= 0]
                if len(votes):
                    vv, cc = np.unique(votes, return_counts=True)
                    bi = int(np.argmax(cc))
                    if cc[bi] / len(votes) >= 0.25:
                        core_l2 = str(sec_names[vv[bi]])

            mc_r = _clean_name_root(mother_c) if mother_c else ""
            l2_r = _clean_name_root(core_l2) if core_l2 else ""
            if mc_r and l2_r:
                if mc_r in l2_r or l2_r in mc_r:
                    other_l2 = [
                        str(sec_names[j])
                        for j in sorted(l2_secs, key=lambda jj: float(v3_sc[jj]), reverse=True)
                        if _clean_name_root(str(sec_names[j])) not in (mc_r, l2_r) and l2_r not in str(sec_names[j])
                    ]
                    tname = f"{l2_r}·{other_l2[0]}" if other_l2 else (l2_r if len(l2_r) >= len(mc_r) else mc_r)
                else:
                    tname = f"{mc_r}·{l2_r}"
            else:
                tname = mc_r or l2_r or str(sec_names[secs[0]])

            tid = f"TH_{rank:02d}"
            for jj in secs:
                sec_to_theme[int(jj)] = (tid, tname)
            for ii in g:
                cid_i = item_cids[ii]
                if cid_i is not None:
                    concept_clusters_out[ii]["macro_theme_id"] = tid
                    concept_clusters_out[ii]["macro_theme_name"] = tname

            # Theme-level Dual-Axis Lifecycle & Crowding
            top3_idx = secs[np.argsort(v3_sc[secs])[::-1][:3]]
            theme_grade = GRADE_ID_TO_NAME[int(np.max(v3_g[secs]))]
            theme_crowd_sc = float(np.nanmean(v3_cr[top3_idx]))
            theme_crowd_warn = bool(theme_crowd_sc >= float(cfg["track2"]["crowd"]["crowd_thr"]))
            lc_vals = v3_lc[secs]
            lc_counts = {LIFECYCLE_ID_TO_NAME[k]: int((lc_vals == k).sum()) for k in [1, 2, 3, 4]}
            top3_lcs = v3_lc[top3_idx]
            if theme_crowd_warn or int((top3_lcs == 4).sum()) >= 2:
                th_lc_id = 4
                theme_crowd_warn = True
            elif int((top3_lcs == 3).sum()) >= 2 or (lc_counts["BENIGN_PULLBACK"] > 0 and lc_counts["BENIGN_PULLBACK"] >= lc_counts["MAIN_UP"]):
                th_lc_id = 3
            elif int((top3_lcs == 1).sum()) >= 2 or (lc_counts["EMERGING"] > lc_counts["MAIN_UP"] and lc_counts["EMERGING"] >= 1):
                th_lc_id = 1
            else:
                th_lc_id = 2

            # Theme-level Unified Track-3 Purified Leaders (U40 vs <40亿 micro-cap) & Core Mids + Echelon Health
            u40_lead_map: Dict[int, Dict[str, Any]] = {}
            mic_lead_map: Dict[int, Dict[str, Any]] = {}
            mid_map: Dict[int, Dict[str, Any]] = {}
            for jj in secs:
                jj_i = int(jj)
                snm = str(sec_names[jj_i])
                for ld in t3_day["leaders_by_sec"][jj_i]:
                    si = ld["stock_idx"]
                    target_m = mic_lead_map if ld["is_micro_cap"] else u40_lead_map
                    ew_val = ld["leader_ew20"] or 0.0
                    if si not in target_m or ew_val > (target_m[si]["leader_ew20"] or 0.0):
                        c6 = str(stocks[si])
                        target_m[si] = {
                            "code6": c6,
                            "name": name_map.get(c6, c6),
                            "streak": ld["streak"],
                            "zt_15d": ld["zt_15d"],
                            "ret_15d": ld["ret_15d"],
                            "pct": ld["pct"],
                            "leader_ew20": ld["leader_ew20"],
                            "is_micro_cap": ld["is_micro_cap"],
                            "from_sector": snm,
                        }
                for md in t3_day["mids_by_sec"][jj_i]:
                    si = md["stock_idx"]
                    if si in u40_lead_map or si in mic_lead_map:
                        continue
                    sc_m = (md["rel_w_pct"] or 0.0) * (0.5 + max(md["leader_ew20"] or 0.0, 0.0))
                    if si not in mid_map or sc_m > mid_map[si]["_rank_sc"]:
                        c6 = str(stocks[si])
                        mid_map[si] = {
                            "code6": c6,
                            "name": name_map.get(c6, c6),
                            "rel_w_pct": md["rel_w_pct"],
                            "ret_15d": md["ret_15d"],
                            "pct": md["pct"],
                            "leader_ew20": md["leader_ew20"],
                            "bias_ma20": md["bias_ma20"],
                            "from_sector": snm,
                            "_rank_sc": sc_m,
                        }

            u40_leaders = sorted(u40_lead_map.values(), key=lambda x: (x["streak"], x["zt_15d"], x["ret_15d"] or -999), reverse=True)
            mic_leaders = sorted(mic_lead_map.values(), key=lambda x: (x["streak"], x["zt_15d"], x["ret_15d"] or -999), reverse=True)
            core_mids_sorted = sorted(mid_map.values(), key=lambda x: x["_rank_sc"], reverse=True)
            for item in core_mids_sorted:
                item.pop("_rank_sc", None)

            nlu_th = len(u40_leaders)
            nlm_th = len(mic_leaders)
            nl_th = nlu_th + nlm_th
            nm_th = len(core_mids_sorted)
            mean_exbr = float(np.nanmean(ex_rb5_t[secs])) if np.isfinite(ex_rb5_t[secs]).any() else 0.0
            mean_act = float(np.nanmean(t3_day["nl_u40_act"][secs])) if np.isfinite(t3_day["nl_u40_act"][secs]).any() else 0.0
            c_lead = min(max((nlu_th + 0.4 * nlm_th) / 2.0, 0.0), 1.0)
            c_mid = min(max(nm_th / 2.0, 0.0), 1.0)
            c_exbr = min(max((mean_exbr - 0.25) / 0.50, 0.0), 1.0)
            c_act = min(max((mean_act - 0.20) / 0.60, 0.0), 1.0)
            th_eh = 100.0 * (ew["w_l"] * c_lead + ew["w_m"] * c_mid + ew["w_b"] * c_exbr + ew["w_a"] * c_act)
            if nl_th >= 1 and nm_th >= 1 and mean_exbr >= et["br_full"] and th_eh >= et["eh_full"]:
                th_ech_id = ECH_FULL
            elif nm_th >= 1 and (mean_exbr >= et["br_mid"] or mean_act >= et["act_mid"]):
                th_ech_id = ECH_MID
            elif nl_th >= 1:
                th_ech_id = ECH_LONE
            else:
                th_ech_id = ECH_NONE

            # Collect folded parasite sub-concepts mapped to concepts inside this theme
            folded_list = []
            seen_f = set()
            for jj in secs:
                for ch in folded_children.get(int(jj), []):
                    if ch not in seen_f and ch not in set(secs.tolist()):
                        seen_f.add(ch)
                        folded_list.append(str(sec_names[ch]))

            def _sec_list_fmt(lv_name: str) -> List[Dict[str, Any]]:
                arr = sorted([int(x) for x in secs if levels[x] == lv_name], key=lambda jj: float(v3_sc[jj]), reverse=True)
                return [
                    {
                        "code": str(sec_codes[jj]),
                        "name": str(sec_names[jj]),
                        "grade": GRADE_ID_TO_NAME[int(v3_g[jj])],
                        "score": _f(float(v3_sc[jj]), 1),
                        "pct": _f(float(panel["pct"][t, jj]), 2),
                        "lifecycle": LIFECYCLE_ID_TO_NAME[int(v3_lc[jj])],
                        "crowd_score": _f(float(v3_cr[jj]), 1),
                        "ex_topK_breadth": _f(float(ex_rb5_t[jj]), 3),
                        "ex_ret_5d": _f(float(ex_r5_t[jj]), 2),
                    }
                    for jj in arr
                ]

            macro_themes_out.append({
                "theme_id": tid,
                "rank": rank,
                "theme_name": tname,
                "mother_concept": mother_c,
                "core_l2": core_l2,
                "theme_grade": theme_grade,
                "theme_score": _f(t_score, 1),
                "theme_pct": _f(float(np.nanmean(panel["pct"][t, top3_idx])), 2),
                "lifecycle_stage": LIFECYCLE_ID_TO_NAME[th_lc_id],
                "lifecycle_cn": LIFECYCLE_ID_TO_CN[th_lc_id],
                "lifecycle_counts": lc_counts,
                "crowd_score": _f(theme_crowd_sc, 1),
                "crowd_warn": theme_crowd_warn,
                "echelon_health": _f(th_eh, 1),
                "echelon_label": ECH_ID_TO_CN[th_ech_id],
                "ex_topK_breadth": _f(mean_exbr, 3),
                "top3_ret_5d": _f(float(np.nanmean(sec_r5_t[top3_idx])), 2),
                "top3_ex_ret_5d": _f(float(np.nanmean(ex_r5_t[top3_idx])), 2),
                "n_sectors": int(len(secs)),
                "l2_sectors": _sec_list_fmt("L2"),
                "l3_sectors": _sec_list_fmt("L3")[:10],
                "core_concepts": _sec_list_fmt("CONCEPT")[:12],
                "folded_parasite_concepts": folded_list[:12],
                "u40_leaders": u40_leaders[:6],
                "micro_cap_leaders": mic_leaders[:4],
                "core_mids": core_mids_sorted[:6],
            })

    concept_clusters_out.sort(key=lambda x: x["max_score"] or -1.0, reverse=True)
    return {
        "v3_grade_final": v3_g,
        "is_parasite": is_parasite,
        "driver_parasite": driver_parasite,
        "attr_purity": attr_purity,
        "attr_eff": attr_eff,
        "attr_parent": attr_parent,
        "concept_clusters": concept_clusters_out,
        "concept_to_cluster": concept_to_cluster_out,
        "macro_themes": macro_themes_out,
        "sec_to_theme": sec_to_theme,
        "n_parasite_blocked_concepts": int((present_t & sec_scope_mask & (levels == "CONCEPT") & is_parasite & (v3_lc >= 1) & (v3_lc <= 4)).sum()),
    }


# ==============================================================================
# Build 100% Backward-Compatible Snapshot JSON (Mode 1: --asof --lookback --out)
# ==============================================================================
def _badge_for_v3(
    grade: str,
    lc_id: int,
    cool: int,
    days_in: int,
    crowd_sc: float,
    exit_day0: Optional[bool] = None,
) -> Tuple[str, str, str, str]:
    """Return (label, badge_key, legacy_state, reason) preserving full v2 badge compatibility."""
    if grade == "C" or lc_id == 5:
        if exit_day0 is not None:
            is_day0 = bool(exit_day0)
        else:
            ex_c = INTEGRATED_FROZEN_CFG["track2"]["exit"]
            is_day0 = cool in (int(ex_c["cool_days"]), int(ex_c.get("cool_days_sys", ex_c["cool_days"])))
        leg = "BROKEN_EXIT" if is_day0 else "NON_MAINLINE"
        rs = f"高位放量派发真退潮（精准C级，避坑冷却剩{cool}日）"
        return "走坏", "broken", leg, rs
    if grade in ("S", "A"):
        if lc_id == 4:
            return "拥挤", "accel", "ACCELERATING", f"{grade}级主线高位拥挤预警（拥挤分{crowd_sc:.0f}，在池{days_in}日，切忌追高）"
        if lc_id == 3:
            return "回调", "pullback", "BENIGN_PULLBACK", f"{grade}级主线缩量良性回调（在池{days_in}日，MA20与中军完好）"
        if lc_id == 1:
            return "起势", "accel", "ESTABLISHED", f"{grade}级左端独立起势萌芽（在池{days_in}日，低拥挤扩散启动）"
        return "主升", "accel", "ACCELERATING", f"{grade}级主线健康发酵（在池{days_in}日，去头广度与资金共振）"
    if grade == "B":
        lc_cn = LIFECYCLE_ID_TO_CN[lc_id]
        leg = "ESTABLISHED" if lc_id == 1 else ("BENIGN_PULLBACK" if lc_id == 3 else "ACCELERATING")
        return "观察", "watch", leg, f"B级活跃主线（{lc_cn}，在池{days_in}日）"
    return "", "", "NON_MAINLINE", ""


def build_v3_snapshot_json(
    panel: Dict[str, Any],
    extra: Dict[str, Any],
    v3_base: Dict[str, np.ndarray],
    t3_day: Dict[str, Any],
    t1_day: Dict[str, Any],
) -> Dict[str, Any]:
    t = len(panel["dates"]) - 1
    end_iso = extra["end_iso"]
    name_map = extra["name_map"]
    l2_primary = extra["l2_primary"]
    mkt_info = extra["mkt_info"]

    present_t = panel["present"][t]
    levels = panel["sec_levels"]
    sec_codes = panel["sec_codes"]
    sec_names = panel["sec_names"]
    sec_l1 = panel["sec_l1"]
    stocks = panel["stocks"]
    is_st = panel["is_st"]
    u40_t = panel["u40"][t]
    c_t = panel["close"][t]
    m20_t = panel["ma20"][t]
    amvm_t = panel["amv_multi"][t]
    Mem = panel["Mem"]
    N_stk, S_sec = Mem.shape

    v3_g = t1_day["v3_grade_final"]
    v3_lc = v3_base["v3_lifecycle_id"][t]
    v3_sc = v3_base["v3_score"][t]
    v3_cr = v3_base["crowd_score"][t]
    v3_cw = v3_base["crowd_warn"][t]
    v3_ct = v3_base["c_type"][t]
    v3_di = v3_base["v3_days_in"][t]
    v3_cl = v3_base["v3_cool"][t]
    v3_ed0 = v3_base["exit_day0"][t]
    ex_pass_t = v3_base["ex_topK_pass"][t]
    is_para_t = t1_day["is_parasite"]
    attr_pur_t = t1_day["attr_purity"]
    attr_par_t = t1_day["attr_parent"]
    sec_to_theme = t1_day["sec_to_theme"]

    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    by_level = {lv: {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0} for lv in ("L2", "L3", "CONCEPT")}
    lc_counts = {LIFECYCLE_ID_TO_NAME[k]: 0 for k in range(6)}
    lc_counts["PASSIVE_FADED_D"] = 0

    by_code: Dict[str, Dict[str, Any]] = {}
    sectors_list: List[Dict[str, Any]] = []
    sector_roles: Dict[str, Dict[str, Dict[str, Any]]] = {}

    # Track per-stock best assignment for backward-compatible `stock_summary`
    tier_rank = {"TIER1_UP_LEADER": 4, "TIER2_WEIGHT_LEADER": 3, "TIER3_FOLLOWER_ACTIVE": 2, "TIER3_WEAK_LAGGARD": 1}
    best_gr_num = np.zeros(N_stk, dtype=np.int8)
    best_sc = np.full(N_stk, -1.0, dtype=np.float32)
    best_code = [""] * N_stk
    best_name = [""] * N_stk
    best_lv = [""] * N_stk
    best_st = ["NON_MAINLINE"] * N_stk
    best_lb = [""] * N_stk
    best_bk = [""] * N_stk
    best_lc = ["NON"] * N_stk
    best_cw = np.zeros(N_stk, dtype=bool)
    best_tid = [""] * N_stk
    best_tnm = [""] * N_stk
    best_tier = [
        "TIER3_FOLLOWER_ACTIVE" if ((not is_st[i]) and ((np.isfinite(c_t[i]) and np.isfinite(m20_t[i]) and c_t[i] > m20_t[i]) or bool(amvm_t[i]))) else "TIER3_WEAK_LAGGARD"
        for i in range(N_stk)
    ]
    best_role_sec = [""] * N_stk
    best_role_sec_nm = [""] * N_stk
    best_role_reason = [""] * N_stk
    is_sa_leader = np.zeros(N_stk, dtype=bool)
    is_core_mid = np.zeros(N_stk, dtype=bool)
    broken_c_map: Dict[int, List[str]] = defaultdict(list)

    order_secs = sorted(
        [j for j in range(S_sec) if present_t[j]],
        key=lambda j: (-int(v3_g[j]), -float(np.nan_to_num(v3_sc[j], nan=-1.0)), str(sec_codes[j])),
    )

    for j in order_secs:
        sc_code = str(sec_codes[j])
        sc_name = str(sec_names[j])
        sc_lv = str(levels[j])
        g_num = int(v3_g[j])
        sc_grade = GRADE_ID_TO_NAME[g_num]
        lc_id_j = int(v3_lc[j])
        ct_j = int(v3_ct[j])
        cool_j = int(v3_cl[j])
        days_j = int(v3_di[j])
        sc_score = float(v3_sc[j]) if np.isfinite(v3_sc[j]) else 0.0
        cw_sc = float(v3_cr[j]) if np.isfinite(v3_cr[j]) else 0.0
        lbl, bkey, leg_state, reason = _badge_for_v3(
            sc_grade, lc_id_j, cool_j, days_j, cw_sc, exit_day0=bool(v3_ed0[j])
        )

        counts[sc_grade] += 1
        if sc_lv in by_level:
            by_level[sc_lv][sc_grade] += 1
        lc_counts[LIFECYCLE_ID_TO_NAME[lc_id_j]] += 1
        if ct_j == 2:
            lc_counts["PASSIVE_FADED_D"] += 1

        amv_sc_code = int(panel["amv_state_code"][t, j])
        amv_st_str = "多" if amv_sc_code == 1 else ("空" if amv_sc_code == -1 else "")
        d5_v = panel["d5"][t, j]
        d20_v = panel["d20"][t, j]
        fr5_v = panel["flow_ratio_5d_bf"][t, j]
        fmain_v = panel["flow_main_db"][t, j] if "flow_main_db" in panel else np.nan
        par_idx = int(attr_par_t[j])
        th_tid, th_tnm = sec_to_theme.get(j, ("", ""))

        sec_info = {
            # ---- Exact v2 backward-compatible keys (28 keys) ----
            "code": sc_code,
            "name": sc_name,
            "level": sc_lv,
            "l1": str(sec_l1[j]),
            "grade": sc_grade,
            "state": leg_state,
            "label": lbl,
            "badge_key": bkey,
            "reason": reason,
            "mainline_score": _f(sc_score, 1),
            "pct": _f(panel["pct"][t, j], 2),
            "amv_state": amv_st_str,
            "d5_pp": _f(float(d5_v) * 100.0, 3) if np.isfinite(d5_v) else None,
            "d20_pp": _f(float(d20_v) * 100.0, 3) if np.isfinite(d20_v) else None,
            "resid_5d": _f(panel["resid_5d"][t, j], 2),
            "ex_ret_5d": _f(panel["ex_ret_5d"][t, j], 2),
            "ex_ret_10d": _f(panel["ex_ret_10d"][t, j], 2),
            "dd_20h": _f(panel["dd_20h"][t, j], 2),
            "flow_ratio_5d": _f(float(fr5_v) * 100.0, 2) if np.isfinite(fr5_v) else None,
            "flow_main_wan": _f(fmain_v, 1),
            "zt_cnt": int(panel["zt_cnt"][t, j]),
            "zt_cnt_5d": int(panel["zt_cnt_5d"][t, j]),
            "amv_breadth": _f(panel["amv_breadth"][t, j], 3),
            "rel_breadth_5d": _f(panel["rel_breadth_5d"][t, j], 3),
            "ws_5d": _f(panel["ws_5d"][t, j], 2),
            "days_in_pool": days_j,
            "cooldown_left": cool_j,
            "n_members": int(panel["n_valid_mem"][t, j]),
            # ---- Additive v3 Dual-Axis / Anti-Parasite / Echelon keys ----
            "lifecycle_stage": LIFECYCLE_ID_TO_NAME[lc_id_j],
            "lifecycle_cn": LIFECYCLE_ID_TO_CN[lc_id_j],
            "crowd_score": _f(cw_sc, 1),
            "crowd_warn": bool(v3_cw[j]),
            "is_parasite": bool(is_para_t[j]),
            "ex_topK_pass": bool(ex_pass_t[j]),
            "ex_topK_breadth": _f(panel["ex_topK_rel_breadth_5d"][t, j], 3),
            "attr_purity": _f(attr_pur_t[j], 3),
            "folded_into_code": str(sec_codes[par_idx]) if (bool(t1_day["driver_parasite"][j]) and par_idx >= 0) else "",
            "c_type": ct_j,
            "c_type_name": CTYPE_ID_TO_NAME[ct_j],
            "echelon_health": _f(t3_day["ech_health"][j], 1),
            "echelon_label": ECH_ID_TO_CN[int(t3_day["ech_label"][j])],
            "macro_theme_id": th_tid,
            "macro_theme_name": th_tnm,
            "sr250_d_overhead": _f(float(v3_base["sr250_d_overhead"][t, j]), 4) if "sr250_d_overhead" in v3_base else None,
            "sr250_near_ceiling": bool(float(v3_base["sr250_d_overhead"][t, j]) < 0.05) if "sr250_d_overhead" in v3_base else False,
        }
        prev_by = by_code.get(sc_code)
        if prev_by is None or g_num > GRADE_NAME_TO_ID.get(prev_by["grade"], 0):
            by_code[sc_code] = sec_info

        # Build sector_roles, leaders, core_mids from Track 3 purified results
        roles_this_sec: Dict[str, Dict[str, Any]] = {}
        t1_items: List[Dict[str, Any]] = []
        t2_items: List[Dict[str, Any]] = []
        lead_lookup = {x["stock_idx"]: x for x in t3_day["leaders_by_sec"][j]}
        mid_lookup = {x["stock_idx"]: x for x in t3_day["mids_by_sec"][j]}

        for ld in t3_day["leaders_by_sec"][j]:
            si = ld["stock_idx"]
            c6 = str(stocks[si])
            nm = name_map.get(c6, c6)
            tag = "微盘警示龙(<40亿)" if ld["is_micro_cap"] else "U40情绪主龙"
            rs = f"{tag}（15日{ld['zt_15d']}涨停·{ld['streak']}板，联动ew20={ld['leader_ew20']}）"
            t1_items.append({
                "code6": c6,
                "name": nm,
                "streak": ld["streak"],
                "zt_15d": ld["zt_15d"],
                "ret_15d": ld["ret_15d"],
                "pct": ld["pct"],
                "leader_ew20": ld["leader_ew20"],
                "is_micro_cap": ld["is_micro_cap"],
            })
            roles_this_sec[c6] = {
                "tier": "TIER1_UP_LEADER",
                "label": "龙头(微)" if ld["is_micro_cap"] else "龙头",
                "key": "leader",
                "reason": rs,
                "streak_15d": ld["streak"],
                "zt_15d": ld["zt_15d"],
                "rel_w_pct": ld["rel_w_pct"],
                "leader_ew20": ld["leader_ew20"],
                "is_micro_cap": ld["is_micro_cap"],
            }
            if g_num >= 3 and (not ld["is_micro_cap"]):
                is_sa_leader[si] = True

        for md in t3_day["mids_by_sec"][j]:
            si = md["stock_idx"]
            c6 = str(stocks[si])
            nm = name_map.get(c6, c6)
            rs = f"U40容量趋势中军（占比{md['rel_w_pct'] or 0:.2f}%升势，联动ew20={md['leader_ew20']}，MA20乖离{md['bias_ma20']}%）"
            t2_items.append({
                "code6": c6,
                "name": nm,
                "rel_w_pct": md["rel_w_pct"],
                "ret_15d": md["ret_15d"],
                "pct": md["pct"],
                "leader_ew20": md["leader_ew20"],
                "bias_ma20": md["bias_ma20"],
            })
            roles_this_sec[c6] = {
                "tier": "TIER2_WEIGHT_LEADER",
                "label": "中军",
                "key": "core",
                "reason": rs,
                "streak_15d": 0,
                "zt_15d": 0,
                "rel_w_pct": md["rel_w_pct"],
                "leader_ew20": md["leader_ew20"],
                "is_micro_cap": False,
            }
            is_core_mid[si] = True

        if roles_this_sec:
            sector_roles[sc_code] = roles_this_sec

        # Update stock_summary best assignment across all member stocks of sector j
        mem_idxs = np.flatnonzero(Mem[:, j] > 0)
        for si in mem_idxs.tolist():
            if sc_grade == "C" and sc_name not in broken_c_map[si]:
                broken_c_map[si].append(sc_name)
            if si in lead_lookup:
                t_lbl = "TIER1_UP_LEADER"
                r_rs = roles_this_sec[str(stocks[si])]["reason"]
            elif si in mid_lookup:
                t_lbl = "TIER2_WEIGHT_LEADER"
                r_rs = roles_this_sec[str(stocks[si])]["reason"]
            elif (not is_st[si]) and ((np.isfinite(c_t[si]) and np.isfinite(m20_t[si]) and c_t[si] > m20_t[si]) or bool(amvm_t[si])):
                t_lbl = "TIER3_FOLLOWER_ACTIVE"
                r_rs = ""
            else:
                t_lbl = "TIER3_WEAK_LAGGARD"
                r_rs = "弱势掉队（跌破MA20且AMV非多头）"

            # Only non-parasite sectors can grant S/A best_ml_grade; C/B/D behave naturally
            eff_g = g_num
            cur_g = int(best_gr_num[si])
            better = False
            if eff_g > cur_g:
                better = True
            elif eff_g == cur_g:
                tr_n = tier_rank[t_lbl]
                tr_o = tier_rank[best_tier[si]]
                if tr_n > tr_o or (tr_n == tr_o and sc_score > best_sc[si]):
                    better = True
            if better:
                best_gr_num[si] = eff_g
                best_sc[si] = sc_score
                best_code[si] = sc_code
                best_name[si] = sc_name
                best_lv[si] = sc_lv
                best_st[si] = leg_state
                best_lb[si] = lbl
                best_bk[si] = bkey
                best_lc[si] = LIFECYCLE_ID_TO_NAME[lc_id_j]
                best_cw[si] = bool(v3_cw[j])
                best_tid[si] = th_tid
                best_tnm[si] = th_tnm
                best_tier[si] = t_lbl
                best_role_sec[si] = sc_code
                best_role_sec_nm[si] = sc_name
                best_role_reason[si] = r_rs

        if sc_grade in ("S", "A", "B", "C"):
            sec_entry = dict(sec_info)
            sec_entry.update({
                "n_tier1": len(t1_items),
                "n_tier2": len(t2_items),
                "n_tier1_u40": int(t3_day["n_lead_u40"][j]),
                "n_tier1_micro": int(t3_day["n_lead_mic"][j]),
                "leaders": t1_items[:8],
                "core_mids": t2_items[:8],
            })
            sectors_list.append(sec_entry)

    role_meta = {
        "TIER1_UP_LEADER": ("龙头", "leader"),
        "TIER2_WEIGHT_LEADER": ("中军", "core"),
        "TIER3_FOLLOWER_ACTIVE": ("", "follower"),
        "TIER3_WEAK_LAGGARD": ("弱", "weak"),
    }
    stock_summary: Dict[str, Dict[str, Any]] = {}
    for si in range(N_stk):
        c6 = str(stocks[si])
        b_grade = GRADE_ID_TO_NAME[int(best_gr_num[si])]
        b_tier = best_tier[si]
        r_lb, r_key = role_meta[b_tier]
        p_code, p_name = l2_primary.get(c6, ("", ""))
        p_sec = by_code.get(p_code) if p_code else None
        brk_names = broken_c_map.get(si, [])
        stock_summary[c6] = {
            # ---- Exact v2 backward-compatible 24 keys ----
            "best_role": b_tier,
            "role_label": r_lb,
            "role_key": r_key,
            "role_sector_code": best_role_sec[si] or p_code,
            "role_sector_name": best_role_sec_nm[si] or p_name,
            "role_reason": best_role_reason[si],
            "is_sa_leader": bool(is_sa_leader[si]),
            "is_core_mid": bool(is_core_mid[si]),
            "primary_sector_code": p_code,
            "primary_sector_name": p_name,
            "primary_grade": p_sec["grade"] if p_sec else "D",
            "primary_state": p_sec["state"] if p_sec else "NON_MAINLINE",
            "primary_label": p_sec["label"] if p_sec else "",
            "primary_key": p_sec["badge_key"] if p_sec else "",
            "best_ml_code": best_code[si] or p_code,
            "best_ml_name": best_name[si] or p_name,
            "best_ml_level": best_lv[si] or ("L2" if p_code else ""),
            "best_ml_grade": b_grade,
            "best_ml_state": best_st[si],
            "best_ml_label": best_lb[si],
            "best_ml_key": best_bk[si],
            "best_ml_score": _f(float(best_sc[si]), 1) if best_sc[si] >= 0 else None,
            "any_broken_c": bool(brk_names),
            "broken_c_names": brk_names[:4],
            # ---- Additive v3 keys ----
            "lifecycle_stage": best_lc[si],
            "crowd_warn": bool(best_cw[si]),
            "is_micro_cap": not bool(u40_t[si]),
            "macro_theme_id": best_tid[si],
            "macro_theme_name": best_tnm[si],
        }

    doc = {
        "meta": {
            "schema_version": "1.0.0",
            "document_type": "amv_mainline_v3",
            "v3_engine_version": INTEGRATED_FROZEN_CFG["version"],
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "asof": end_iso,
            "amv_regime": mkt_info,
            "mkt_state3": str(panel["mkt_state3"][t]),
            "counts": {**counts, "total": sum(counts.values())},
            "by_level_counts": by_level,
            "lifecycle_counts": lc_counts,
            "macro_theme_count": len(t1_day["macro_themes"]),
            "parasite_blocked_concepts": t1_day["n_parasite_blocked_concepts"],
            "caliber": (
                "0AMV 主线雷达 v3（Track1 反寄生+驱动股归因竞争+两级连续相似度主题聚合 / "
                "Track2 同层级独立稀缺定级+五段因果生命周期+4因子拥挤灯+精准5日冷却C级 / "
                "Track3 ew20>=0.40价格联动纯化U40主龙与M5容量趋势中军+描述性梯队健康度）"
            ),
            "concept_cluster_stats": {
                "method": "L1C_Continuous_AvgLinkage_v3",
                "n_concepts": int(sum(c["cluster_size"] for c in t1_day["concept_clusters"])),
                "n_clusters": len(t1_day["concept_clusters"]),
                "n_macro_themes": len(t1_day["macro_themes"]),
                "n_parasite_blocked": t1_day["n_parasite_blocked_concepts"],
            },
        },
        "macro_themes": t1_day["macro_themes"],
        "sectors": sectors_list,
        "by_code": by_code,
        "sector_roles": sector_roles,
        "stock_summary": stock_summary,
        "concept_clusters": t1_day["concept_clusters"],
        "concept_to_cluster": t1_day["concept_to_cluster"],
    }
    return doc



def _prep_l1_and_members(panel: Dict[str, Any]) -> Tuple[List[np.ndarray], List[np.ndarray], np.ndarray, np.ndarray]:
    Mem = panel["Mem"]
    is_st = panel["is_st"]
    N_stk, S_sec = Mem.shape
    sec_mem_indices = [np.flatnonzero(Mem[:, j] > 0).astype(np.int32) for j in range(S_sec)]
    sec_mems_nonst = [m[~is_st[m]] for m in sec_mem_indices]

    sec_l1 = panel["sec_l1"]
    l1_list = sorted({str(x) for x in sec_l1 if str(x) and str(x) != "题材"})
    l1_map = {nm: i for i, nm in enumerate(l1_list)}
    sec_l1_id = np.array([l1_map.get(str(x), -1) for x in sec_l1], dtype=np.int16)
    stk_l1_oh = np.zeros((N_stk, max(len(l1_list), 1)), dtype=np.float32)
    l2_pidx = panel["l2_primary_idx"]
    for i in range(N_stk):
        j2 = int(l2_pidx[i])
        if j2 >= 0 and sec_l1_id[j2] >= 0:
            stk_l1_oh[i, sec_l1_id[j2]] = 1.0
    return sec_mem_indices, sec_mems_nonst, stk_l1_oh, sec_l1_id


def _validate_out_path(raw_out: Optional[str], data_dir: Path) -> Path:
    out_path = Path(raw_out).expanduser().resolve() if raw_out else (data_dir / "panel" / "amv_mainline_v3_latest.json").resolve()
    if out_path.name.lower() == FORBIDDEN_OUT_NAME.lower():
        raise ValueError("P0 物理隔离禁止覆盖 amv_mainline_latest.json")
    return out_path


def run_mainline_v3(
    data_dir: Path,
    *,
    out_path: Optional[Path] = None,
    asof: Optional[str] = None,
    lookback: int = 180,
    no_write: bool = False,
) -> Dict[str, Any]:
    """程序化入口：针对指定 `--data-dir` 运行完整 0AMV 主线雷达 v3。"""
    global AMV_DB, THS_DB, TRACK_DB, NAMES_JSON, DEFAULT_OUT
    _ensure_np_pd()
    ddir = Path(data_dir).expanduser().resolve()
    target = _validate_out_path(str(out_path) if out_path else None, ddir)

    AMV_DB = ddir / "amv_board.db"
    THS_DB = ddir / "ths_board.db"
    TRACK_DB = ddir / "track_pool.db"
    NAMES_JSON = ddir / "stock_names.json"
    DEFAULT_OUT = target

    panel, extra = load_panel_from_readonly_dbs(asof, lookback)
    sec_mem_indices, sec_mems_nonst, stk_l1_oh, sec_l1_id = _prep_l1_and_members(panel)
    t = len(panel["dates"]) - 1

    v3_base = compute_track1_l1a_and_track2_v3(panel, INTEGRATED_FROZEN_CFG)
    t3_day = compute_day_track3_roles(t, panel, INTEGRATED_FROZEN_CFG, sec_mem_indices)
    all_scope = np.ones(len(panel["sec_codes"]), dtype=bool)
    t1_day = compute_day_track1_l1b_and_l1c(
        t, panel, v3_base, t3_day, INTEGRATED_FROZEN_CFG, all_scope, sec_mems_nonst, stk_l1_oh, sec_l1_id, extra["name_map"]
    )
    doc = build_v3_snapshot_json(panel, extra, v3_base, t3_day, t1_day)

    if not no_write:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
        try:
            tmp_path.write_text(
                json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False),
                encoding="utf-8",
            )
            os.replace(tmp_path, target)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    return doc


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="0AMV 主线雷达 v3 完整开源引擎")
    parser.add_argument("--data-dir", type=str, default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    parser.add_argument("--asof", "--date", dest="asof", type=str, default=None, help="目标交易日 YYYY-MM-DD")
    parser.add_argument("--lookback", type=int, default=180, help="回溯交易日数（默认 180）")
    parser.add_argument("--out", type=str, default=None, help="输出快照路径（默认 <data-dir>/panel/amv_mainline_v3_latest.json）")
    parser.add_argument("--no-write", "--dry-run", dest="no_write", action="store_true", help="仅试算并打印摘要，不落盘")
    args = parser.parse_args(argv)

    t0 = time.time()
    ddir = Path(args.data_dir).expanduser().resolve()
    try:
        target = _validate_out_path(args.out, ddir)
        doc = run_mainline_v3(
            ddir,
            out_path=target,
            asof=args.asof,
            lookback=args.lookback,
            no_write=args.no_write,
        )
    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {type(exc).__name__}: {exc}")
        return 1

    elapsed = time.time() - t0
    size_kb = (target.stat().st_size / 1024) if (not args.no_write and target.is_file()) else 0.0
    log(
        f"Done ({'no-write' if args.no_write else str(target)}, {size_kb:.1f} KB) in {elapsed:.1f}s | "
        f"asof={doc['meta']['asof']} mkt3={doc['meta']['mkt_state3']} counts={doc['meta']['counts']} "
        f"L1_clusters={len(doc['concept_clusters'])} macro_themes={len(doc['macro_themes'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
