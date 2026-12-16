# -*- coding: utf-8 -*-
r"""tools/mainline_v3.py · 0AMV 主线雷达 v3 完整开源引擎（Track 1 / Track 2 / Track 3 因果实现）。"""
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
UNMAP_CODES = ("BK9999",)

_NON_THEME_CONCEPT_KEYWORDS = (
    "融资融券", "转融券", "沪股通", "深股通", "陆股通", "富时罗素", "MSCI", "标普道琼斯",
    "含可转债", "可转债", "ST板块", "风险警示", "昨日涨停", "昨日连板", "昨日触板",
    "同花顺漂亮", "百元股", "破净股", "高股息", "参股新三板", "新股", "次新股",
    "地方国企", "央企国企", "股权转让", "举牌", "回购", "增持", "减持", "业绩预增",
    "证金持股", "汇金持股", "社保重仓", "QFII", "北向重仓",
)

GRADE_ID_TO_NAME = {0: "D", 1: "C", 2: "B", 3: "A", 4: "S"}
GRADE_NAME_TO_ID = {v: k for k, v in GRADE_ID_TO_NAME.items()}
LIFECYCLE_ID_TO_NAME = {0: "NON", 1: "EMERGING", 2: "MAIN_UP", 3: "BENIGN_PULLBACK", 4: "CROWDED_WARN", 5: "TRUE_BROKEN"}
LIFECYCLE_ID_TO_CN = {0: "休整观察", 1: "起势萌芽", 2: "主升发酵", 3: "良性回调", 4: "高位拥挤预警", 5: "真退潮"}
CTYPE_ID_TO_NAME = {0: "none", 1: "true_broken", 2: "passive_faded"}
ECH_NONE, ECH_LONE, ECH_MID, ECH_FULL = 0, 1, 2, 3
ECH_ID_TO_CN = {0: "无梯队", 1: "孤龙独舞", 2: "中军带队", 3: "梯队齐涨"}

INTEGRATED_FROZEN_CFG: Dict[str, Any] = {
    "version": "ml_v3.1_prod",
    "v31_patch": "20261215-h1-h3-h5-h7-h8",
    "track1": {
        "l1a": {"name": "L1A_Balanced", "rb_min": 0.45, "r5_min": 0.0, "t3_cap_c": 0.42, "t3_cap_l": 0.62, "t3_l_min_nv": 10, "u40_min_c": 6, "l23_soft_penalty_pts": 3.0},
        "l1b": {"name": "L1B_Balanced", "pr_max": 0.85, "pur_max": 0.12, "eff_max": 0.75, "l1a_fail_damping": 0.35},
        "l1c": {"name": "L1C_Balanced", "tau_l1": 0.45, "tau_l2": 0.32, "sim_weights": {"w1": 0.40, "w2": 0.25, "w3": 0.20, "w4": 0.15}, "regime_caps": {"多": 8, "转换_amv多": 5, "转换_amv空": 3, "空": 3}},
    },
    "track2": {
        "version": "ml_v3_t2_frozen_c17",
        "score_weights": {"rel_d5": 0.15, "resid_5d": 0.10, "ex_ret_10d": 0.15, "zt_ratio_5d": 0.10, "ex_topK_rel_breadth_5d": 0.20, "clv_ratio_5d_stk": 0.15, "ws_5d": 0.15},
        "tier_score_thresholds": {"S_bull": 86.0, "S_trans": 88.0, "S_bear": 90.0, "A_bull": 75.0, "A_trans": 79.0, "A_bear": 83.0},
        "u40_concept_min": 5, "u40_l23_min": 4, "l23_zt_shrink_m": 10.0, "zombie_b_score_floor": 40.0, "zombie_b_amv_neg_floor": 45.0,
        "em": {"em_ex3_min": 0.3, "em_ex5_min": 0.3, "em_rb_min": 0.50, "em_ig_ex3": 0.3, "em_ig_rb1": 0.52, "em_ig_vr": 1.15, "rk_ws_em_min": 0.25, "em_p250_max": 0.76, "em_bias_max": 5.0, "em_max_days": 3},
        "est": {"est_ex5_min": 0.5, "est_rb_min": 0.52, "rk_ws_est_min": 0.15},
        "pb": {"pb_vr520_max": 1.02, "pb_vr120_max": 1.00, "pb_p250_max": 0.76, "rk_ws_pb_min": 0.35},
        "crowd": {"w1": 0.42, "w2": 0.22, "w3": 0.16, "w4": 0.20, "crowd_thr": 55.0, "calm_floor": 0.25},
        "exit": {"exit_dd_sev": -9.0, "brk_p250_min": 0.75, "brk_bias_min": 5.0, "brk_vr_min": 1.15, "cool_days": 5, "cool_days_sys": 2, "sys_mkt_ret_th": -1.5},
    },
    "track3": {
        "link_ew20_min": 0.40, "role_redline_veto": True, "mid_mode": "M5_calm_dilutefree",
        "mid_bias_cap": 20.0, "mid_ret15_cap": 45.0, "mid_mc_cap": 1,
        "ech_weights": {"w_l": 0.20, "w_m": 0.30, "w_b": 0.25, "w_a": 0.25},
        "ech_thresholds": {"br_full": 0.45, "eh_full": 55.0, "br_mid": 0.40, "act_mid": 0.40},
    },
}

def _ensure_np_pd() -> None:
    global np, pd
    if np is not None and pd is not None:
        return
    try:
        import numpy as _np  # noqa: PLC0415
        import pandas as _pd  # noqa: PLC0415
    except ImportError as exc:
        raise RuntimeError("0AMV 主线雷达 v3 完整版需要 numpy 与 pandas，请先安装：pip install -r requirements-full.txt") from exc
    np, pd = _np, _pd

def log(msg: str) -> None:
    print(f"[ml-v3-proto {time.strftime('%H:%M:%S')}] {msg}", flush=True)

def _ro_conn(path: Path | str) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)

def _f(v: Any, nd: int = 2) -> Optional[float]:
    if v is None:
        return None
    try:
        fv = float(v)
    except (TypeError, ValueError):
        return None
    return round(fv, nd) if math.isfinite(fv) else None

def _in_warning_scope(code: str, name: str) -> bool:
    return not any(kw in str(name or "") for kw in _NON_THEME_CONCEPT_KEYWORDS)

def _is_custom_code(code: str) -> bool:
    return str(code or "").startswith("999")

def _load_stock_names_file() -> Dict[str, str]:
    if NAMES_JSON.is_file():
        try:
            raw = json.loads(NAMES_JSON.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in (raw.get("names") or {}).items() if v}
        except Exception:
            pass
    return {}

def _load_track_panel_df(track_db: Path, start_ymd: str, end_ymd: str, codes: List[str]):
    """纯只读 SQLite 装载个股 OHLCV + 流通股本。"""
    c_tp = _ro_conn(track_db)
    try:
        cols = {r[1] for r in c_tp.execute("PRAGMA table_info(kline)")}
        amt_expr = "amount" if "amount" in cols else "(close * vol)"
        high_expr, low_expr = ("high" if "high" in cols else "close"), ("low" if "low" in cols else "close")
        frames = []
        for i in range(0, len(codes), 400):
            batch = codes[i : i + 400]
            if batch:
                df_c = pd.read_sql(
                    f"SELECT ts_code, trade_date, close, {high_expr} AS high, {low_expr} AS low, {amt_expr} AS amount "
                    f"FROM kline WHERE trade_date>=? AND trade_date<=? AND ts_code IN ({','.join('?' * len(batch))})",
                    c_tp, params=(start_ymd, end_ymd, *batch),
                )
                if len(df_c):
                    frames.append(df_c)
        if not frames:
            return pd.DataFrame(columns=["ts_code", "trade_date", "close", "close_raw", "high", "low", "amount", "float_shares"])
        df = pd.concat(frames, ignore_index=True)
        df["close_raw"] = df["close"].astype(float)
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

# Causal Array Helpers
def _ref_k(x: Any, k: int, fill: Any = math.nan) -> Any:
    if k <= 0:
        return x.copy()
    out = np.full_like(x, fill)
    if k < x.shape[0]:
        out[k:] = x[:-k]
    return out

def _ret_h(mat: Any, h: int) -> Any:
    prev = _ref_k(mat, h)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(np.isfinite(mat) & np.isfinite(prev) & (prev > 0.0), (mat / prev - 1.0) * 100.0, np.nan)

def _rolling_agg_2d(x: Any, w: int, min_p: int = 1, mean: bool = True) -> Any:
    T, M = x.shape
    out = np.full((T, M), np.nan, dtype=np.float64)
    if T == 0:
        return out
    fin = np.isfinite(x)
    cs = np.zeros((T + 1, M), dtype=np.float64)
    cc = np.zeros((T + 1, M), dtype=np.int32)
    np.cumsum(np.where(fin, x, 0.0), axis=0, out=cs[1:])
    np.cumsum(fin.astype(np.int32), axis=0, out=cc[1:])
    k = min(w - 1, T)
    with np.errstate(divide="ignore", invalid="ignore"):
        if k > 0:
            s0, c0 = cs[1 : k + 1], cc[1 : k + 1]
            out[:k] = np.where(c0 >= min_p, s0 / np.maximum(c0, 1) if mean else s0, np.nan)
        if T >= w:
            sw, cw = cs[w:] - cs[:-w], cc[w:] - cc[:-w]
            out[w - 1 :] = np.where(cw >= min_p, sw / np.maximum(cw, 1) if mean else sw, np.nan)
    return out

def _rolling_mean_2d(x: Any, w: int, min_p: int = 1) -> Any:
    return _rolling_agg_2d(x, w, min_p, mean=True)

def _rolling_sum_2d(x: Any, w: int, min_p: int = 1) -> Any:
    return _rolling_agg_2d(x, w, min_p, mean=False)

def _rolling_max_2d(x: Any, w: int) -> Any:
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
        mx = np.lib.stride_tricks.sliding_window_view(xf, w, axis=0).max(axis=2)
        out[w - 1 :] = np.where(np.isfinite(mx), mx, np.nan)
    return out

def _count_bool_2d(cond: Any, w: int) -> Any:
    ci = cond.astype(np.int32)
    cs = np.zeros((ci.shape[0] + 1, ci.shape[1]), dtype=np.int32)
    np.cumsum(ci, axis=0, out=cs[1:])
    out = np.empty_like(ci)
    k = min(w, ci.shape[0])
    out[:k] = cs[1 : k + 1]
    if ci.shape[0] > w:
        out[w:] = cs[w + 1 :] - cs[1 : ci.shape[0] - w + 1]
    return out

def _streak_true_2d(cond: Any) -> Any:
    T, M = cond.shape
    out, cur = np.zeros((T, M), dtype=np.int16), np.zeros(M, dtype=np.int16)
    for t in range(T):
        cur = np.where(cond[t], cur + 1, 0)
        out[t] = cur
    return out

def _causal_roll_pct_2d(x: Any, window: int = 250, min_periods: int = 60) -> Any:
    D, S = x.shape
    out = np.full((D, S), np.nan, dtype=np.float64)
    for t in range(D):
        win, cur = x[max(0, t - window + 1) : t + 1], x[t]
        fin = np.isfinite(win)
        cnt = fin.sum(axis=0)
        ok = (cnt >= min_periods) & np.isfinite(cur)
        out[t] = np.where(ok, 0.5 * (((win <= cur[None, :]) & fin).sum(axis=0) + ((win < cur[None, :]) & fin).sum(axis=0)) / np.maximum(cnt, 1), np.nan)
    return out

def _rank_pct_by_level_pit(mat: Any, sec_levels: Any, present_mask: Any, custom_999_mask: Any) -> Any:
    D, S = mat.shape
    out = np.full((D, S), np.nan, dtype=np.float64)
    for lv in np.unique(sec_levels):
        cols = np.where(sec_levels == lv)[0]
        ref_cols, c999_cols = cols[~custom_999_mask[cols]], cols[custom_999_mask[cols]]
        sub_ref = mat[:, ref_cols].astype(np.float64)
        vm_ref = present_mask[:, ref_cols] & np.isfinite(sub_ref)
        out[:, ref_cols] = pd.DataFrame(np.where(vm_ref, sub_ref, np.nan)).rank(axis=1, method="average", pct=True).to_numpy(dtype=np.float64)
        if len(c999_cols):
            sub_999 = mat[:, c999_cols].astype(np.float64)
            vm_999 = present_mask[:, c999_cols] & np.isfinite(sub_999)
            for t in range(D):
                rv = np.sort(sub_ref[t][vm_ref[t]])
                if not len(rv):
                    continue
                n_r = float(len(rv))
                for k_i, j in enumerate(c999_cols):
                    if vm_999[t, k_i]:
                        v = sub_999[t, k_i]
                        out[t, j] = (0.5 * (np.searchsorted(rv, v, "left") + np.searchsorted(rv, v, "right")) + 0.5) / (n_r + 1.0)
    return out

def _market_neutral_excess(R: Any, mkt: Any) -> Any:
    valid = np.isfinite(R) & np.isfinite(mkt[:, None])
    cnt, M = valid.sum(axis=0), R.shape[1]
    rm = np.divide(np.where(valid, R, 0.0).sum(axis=0), cnt, out=np.zeros(M), where=cnt > 0)
    mm = np.divide(np.where(valid, mkt[:, None], 0.0).sum(axis=0), cnt, out=np.zeros(M), where=cnt > 0)
    rc, mc = np.where(valid, R - rm[None, :], 0.0), np.where(valid, mkt[:, None] - mm[None, :], 0.0)
    vm = np.sum(mc * mc, axis=0)
    beta = np.clip(np.divide(np.sum(rc * mc, axis=0), vm, out=np.ones(M), where=(vm > 1e-10) & (cnt >= 15)), 0.0, 2.5)
    return (R - beta[None, :] * mkt[:, None]).astype(np.float32)

def _unweighted_corr_sym(X: Any, min_obs: int = 10) -> Any:
    vx, M = np.isfinite(X), X.shape[1]
    cx = vx.sum(axis=0)
    mx = np.divide(np.where(vx, X, 0.0).sum(axis=0), cx, out=np.zeros(M), where=cx > 0)
    Xc = np.where(vx, X - mx[None, :], 0.0)
    nx = np.sqrt(np.sum(Xc * Xc, axis=0))
    den = np.outer(nx, nx)
    corr = np.clip(np.divide(Xc.T @ Xc, den, out=np.zeros((M, M), dtype=np.float64), where=den > 1e-12), -1.0, 1.0)
    corr[cx < min_obs, :] = corr[:, cx < min_obs] = 0.0
    np.fill_diagonal(corr, 1.0)
    return corr.astype(np.float32)

def _ew_corr_rect(X: Any, Y: Any, halflife: float = 10.0, min_obs: int = 10) -> Any:
    T, N1, N2 = X.shape[0], X.shape[1], Y.shape[1]
    w = np.exp(-(math.log(2.0) / halflife) * np.arange(T - 1, -1, -1, dtype=np.float64))
    w /= w.sum()
    sw = np.sqrt(w)[:, None]
    vx, vy = np.isfinite(X), np.isfinite(Y)
    wx, wy = (w[:, None] * vx).sum(axis=0), (w[:, None] * vy).sum(axis=0)
    mx = np.divide((np.where(vx, X, 0.0) * w[:, None]).sum(axis=0), wx, out=np.zeros(N1), where=wx > 1e-9)
    my = np.divide((np.where(vy, Y, 0.0) * w[:, None]).sum(axis=0), wy, out=np.zeros(N2), where=wy > 1e-9)
    Xc, Yc = np.where(vx, X - mx[None, :], 0.0) * sw, np.where(vy, Y - my[None, :], 0.0) * sw
    den = np.outer(np.sqrt(np.sum(Xc * Xc, axis=0)), np.sqrt(np.sum(Yc * Yc, axis=0)))
    corr = np.clip(np.divide(Xc.T @ Yc, den, out=np.zeros((N1, N2), dtype=np.float64), where=den > 1e-12), -1.0, 1.0)
    corr[vx.sum(axis=0) < min_obs, :] = 0.0
    corr[:, vy.sum(axis=0) < min_obs] = 0.0
    return corr.astype(np.float32)

def _cosine_sim_cols(M: Any) -> Any:
    norms = np.sqrt(np.sum(M * M, axis=0))
    den = np.outer(norms, norms)
    sim = np.clip(np.divide(M.T @ M, den, out=np.zeros((M.shape[1], M.shape[1]), dtype=np.float32), where=den > 1e-12), 0.0, 1.0)
    np.fill_diagonal(sim, 1.0)
    return sim

def _avg_linkage_clusters(sim: Any, threshold: float) -> List[List[int]]:
    n = sim.shape[0]
    clusters = [[i] for i in range(n)]
    if n <= 1:
        return clusters
    active, sizes, smat = list(range(n)), {i: 1 for i in range(n)}, sim.astype(np.float64).copy()
    np.fill_diagonal(smat, -1.0)
    while len(active) > 1:
        sub = smat[np.ix_(active, active)]
        r, c = divmod(int(np.argmax(sub)), len(active))
        if sub[r, c] < threshold:
            break
        ci, cj = (active[r], active[c]) if active[r] < active[c] else (active[c], active[r])
        si, sj = sizes[ci], sizes[cj]
        for ck in active:
            if ck not in (ci, cj):
                smat[ci, ck] = smat[ck, ci] = (si * smat[ci, ck] + sj * smat[cj, ck]) / (si + sj)
        smat[ci, ci] = -1.0
        clusters[ci].extend(clusters[cj])
        clusters[cj] = []
        sizes[ci] = si + sj
        active.remove(cj)
    return [clusters[i] for i in active]

def _echelon_score_and_label(nlu: int, nlm: int, nm: int, ex_br: float, act_c: float, ew: Dict[str, float], et: Dict[str, float]) -> Tuple[float, int]:
    eh = 100.0 * (
        ew["w_l"] * min(max((nlu + 0.4 * nlm) / 2.0, 0.0), 1.0)
        + ew["w_m"] * min(max(nm / 2.0, 0.0), 1.0)
        + ew["w_b"] * min(max((ex_br - 0.25) / 0.50, 0.0), 1.0)
        + ew["w_a"] * min(max((act_c - 0.20) / 0.60, 0.0), 1.0)
    )
    nl = nlu + nlm
    if nl >= 1 and nm >= 1 and ex_br >= et["br_full"] and eh >= et["eh_full"]:
        return eh, ECH_FULL
    if nm >= 1 and (ex_br >= et["br_mid"] or act_c >= et["act_mid"]):
        return eh, ECH_MID
    return eh, (ECH_LONE if nl >= 1 else ECH_NONE)

def _is_hs_a_ts(ts_code: str, bj_scope_mod: Any) -> bool:
    parts = ts_code.split(".")
    if len(parts) != 2 or not bj_scope_mod.is_hs_a(parts[0]):
        return False
    return (parts[1] == "SH" and parts[0].startswith(("60", "68"))) or (parts[1] == "SZ" and parts[0].startswith(("00", "30")))

def _compute_ws_1d_matrix(ret_1d: Any, mcap_prev: Any, sec_mem_indices: List[Any]) -> Any:
    D, S = ret_1d.shape[0], len(sec_mem_indices)
    ws_1d = np.full((D, S), np.nan, dtype=np.float32)
    for j, idxs in enumerate(sec_mem_indices):
        if len(idxs) < 5:
            continue
        r, mc = ret_1d[:, idxs].astype(np.float64), mcap_prev[:, idxs].astype(np.float64)
        ok = np.isfinite(r) & np.isfinite(mc) & (mc > 0.0)
        for t in range(D):
            m = ok[t]
            n = int(m.sum())
            if n >= 5:
                rv, ord_m = r[t, m], np.argsort(mc[t, m])
                ws_1d[t, j] = float(rv[ord_m[-max(1, int(round(n * 0.10))):]].mean() - rv[ord_m[:max(1, int(round(n * 0.40)))]].mean())
    return ws_1d

def _compute_ex_topk_on_window(valid_bar, u40, ret_1d, ret_5d, beat_med, above_ma20, valid_ma20, sec_mem_indices: List[Any]) -> Dict[str, Any]:
    D, S = ret_1d.shape[0], len(sec_mem_indices)
    ex_ret_1d, ex_ret_5d, ex_beat_med, ex_abv20, t3_share, u40_ex5 = (np.full((D, S), np.nan, dtype=np.float32) for _ in range(6))
    def _k_drop(n: int) -> int:
        return 3 if n >= 15 else (2 if n >= 8 else (1 if n >= 4 else 0))
    for j, idxs in enumerate(sec_mem_indices):
        if not len(idxs):
            continue
        vb, u4 = valid_bar[:, idxs], u40[:, idxs] & valid_bar[:, idxs]
        r1, r5 = ret_1d[:, idxs].astype(np.float64), ret_5d[:, idxs].astype(np.float64)
        bm, ab, vma = beat_med[:, idxs], above_ma20[:, idxs], valid_ma20[:, idxs]
        for t in range(D):
            m1 = vb[t] & np.isfinite(r1[t])
            if (n1 := int(m1.sum())) > 0:
                k1, v1, bm1 = _k_drop(n1), r1[t, m1], bm[t, m1]
                keep = np.argsort(v1)[: n1 - k1] if (0 < k1 < n1) else slice(None)
                ex_ret_1d[t, j], ex_beat_med[t, j] = float(v1[keep].mean()), float(bm1[keep].mean())
            m5 = vb[t] & np.isfinite(r5[t])
            if (n5 := int(m5.sum())) > 0:
                k5, v5 = _k_drop(n5), r5[t, m5]
                pos = np.maximum(v5, 0.0)
                if (tot_pos := float(pos.sum())) > 1e-9:
                    t3_share[t, j] = float(np.clip(np.sort(pos)[-min(3, n5):].sum() / tot_pos, 0.0, 1.0))
                keep5 = np.argsort(v5)[: n5 - k5] if (0 < k5 < n5) else slice(None)
                ex_ret_5d[t, j] = float(v5[keep5].mean())
                vma_m, ab_m = vma[t, m5][keep5], ab[t, m5][keep5]
                if vma_m.any():
                    ex_abv20[t, j] = float(ab_m[vma_m].mean())
            mu = u4[t] & np.isfinite(r5[t])
            if (nu := int(mu.sum())) > 0:
                ku, vu = _k_drop(nu), r5[t, mu]
                u40_ex5[t, j] = float((np.sort(vu)[: nu - ku] if (0 < ku < nu) else vu).mean())
    return {
        "ex_topK_ret_1d": ex_ret_1d, "ex_topK_ret_5d": ex_ret_5d, "ex_topK_beat_med": ex_beat_med,
        "ex_topK_rel_breadth_5d": _rolling_mean_2d(ex_beat_med.astype(np.float64), 5, 1).astype(np.float32),
        "ex_topK_above_ma20": ex_abv20, "top3_ret_contrib_share": t3_share, "u40_ex_topK_ret_5d": u40_ex5,
    }

def load_panel_from_readonly_dbs(asof: Optional[str], lookback_days: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Standalone read-only DB loader (zero board_flow.close)."""
    _ensure_np_pd()
    from app.lib import amv_regime  # noqa: PLC0415
    from tools.amv import core as bj_scope  # noqa: PLC0415
    t0 = time.time()
    c_amv, c_ths, c_tp = _ro_conn(AMV_DB), _ro_conn(THS_DB), _ro_conn(TRACK_DB)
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
        c_amv.close(); c_ths.close()
        raise RuntimeError(f"No valid common trade date <= {asof or tp_max_iso}")
    end_iso, eff_grid = avail[-1], max(lookback_days, 255)
    grid_dates = avail[-eff_grid:]
    grid_start_iso, stk_pull_start_iso = grid_dates[0], avail[max(0, len(avail) - eff_grid - 35)]
    D_all, d_idx = len(grid_dates), {d: i for i, d in enumerate(grid_dates)}
    log(f"DB window: asof={end_iso}, grid={grid_start_iso}..{end_iso} ({D_all}d), stk_warmup={stk_pull_start_iso}")
    try:
        meta_rows = [
            (str(lv), str(code), str(name), str(l1 or ""))
            for lv, code, name, l1, is_unmap, ex in c_amv.execute("SELECT level, code, name, l1, is_unmap, exclude FROM sector_meta WHERE level IN ('L2','L3','CONCEPT') ORDER BY level, ord")
            if not (is_unmap or ex or code in UNMAP_CODES or (lv == "CONCEPT" and not _in_warning_scope(code, name)))
        ]
        S_sec = len(meta_rows)
        sec_levels = np.array([r[0] for r in meta_rows], dtype="<U8")
        sec_codes = np.array([r[1] for r in meta_rows], dtype="<U16")
        sec_names = np.array([r[2] for r in meta_rows], dtype="<U32")
        sec_l1 = np.array([r[3] for r in meta_rows], dtype="<U16")
        is_custom_999 = np.array([bool(_is_custom_code(c)) for c in sec_codes], dtype=bool)
        sec_idx = {str(c): i for i, c in enumerate(sec_codes)}
        code_set = set(sec_idx)
        dt_all = pd.read_sql("SELECT date, total FROM daily_total WHERE date <= ? ORDER BY date", c_amv, params=(end_iso,))
        mkt_reg = amv_regime.compute_regime(dt_all["date"].tolist(), dt_all["total"].tolist(), reading="A", mode="dual")
        dt_all = dt_all.assign(
            mkt_amv_state=mkt_reg["state"], mkt_amv_ma10=mkt_reg["ma"],
            mkt_amv_pct=[p * 100.0 if p is not None else np.nan for p in mkt_reg["pct"]],
            mkt_amv_mark=[m or "" for m in mkt_reg["mark"]],
            T_amv_pct_5d=(dt_all["total"] / dt_all["total"].shift(5) - 1.0) * 100.0,
        )
        is_trans = (dt_all["mkt_amv_mark"] != "") | ((dt_all["mkt_amv_state"] == "多") & (dt_all["total"] < dt_all["mkt_amv_ma10"])) | ((dt_all["mkt_amv_state"] == "空") & (dt_all["total"] > dt_all["mkt_amv_ma10"])) | dt_all["mkt_amv_state"].isna()
        dt_grid = dt_all.assign(mkt_state3=np.where(is_trans, "转换", dt_all["mkt_amv_state"].fillna("转换")))
        dt_grid = dt_grid[dt_grid["date"].isin(d_idx)].sort_values("date").reset_index(drop=True)
        assert len(dt_grid) == D_all
        mkt_amv_state, mkt_state3 = dt_grid["mkt_amv_state"].fillna("").to_numpy(dtype="<U2"), dt_grid["mkt_state3"].to_numpy(dtype="<U2")
        T_amv_pct_5d = dt_grid["T_amv_pct_5d"].to_numpy(dtype=np.float64)
        last_dt = dt_grid.iloc[-1]
        mkt_info = {
            "state": str(last_dt["mkt_amv_state"] or ""), "asof": str(last_dt["date"]),
            "amv": _f(float(last_dt["total"]) / 1e8, 1),
            "ma10": _f(float(last_dt["mkt_amv_ma10"]) / 1e8, 1) if pd.notna(last_dt["mkt_amv_ma10"]) else None,
            "pct": _f(last_dt["mkt_amv_pct"], 2),
        }
        sd_pull = pd.read_sql("SELECT date, level, code, amv, share, d1, d5, d20 FROM sector_daily WHERE level IN ('L2','L3','CONCEPT') AND date>=? AND date<=? ORDER BY level, code, date", c_amv, params=(stk_pull_start_iso, end_iso))
        sd_pull = sd_pull[sd_pull["code"].isin(code_set)]
        bf_pull = pd.read_sql("SELECT date, board_code as code, pct, flow_calc, amt, flow_main FROM board_flow WHERE date>=? AND date<=?", c_amv, params=(grid_start_iso, end_iso))
        members_dict: Dict[str, List[str]] = defaultdict(list)
        ths_tables = {r[0] for r in c_ths.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for sql in ["SELECT board_code, stock FROM board_member"] + (["SELECT concept_code, stock FROM concept_member"] if "concept_member" in ths_tables else []):
            for bc, st in c_ths.execute(sql):
                if bc in code_set and bj_scope.is_hs_a(str(st)):
                    members_dict[str(bc)].append(str(st))
        l2_primary: Dict[str, Tuple[str, str]] = {}
        for st, bc, nm in c_ths.execute("SELECT m.stock, b.code, b.name FROM board_member m JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 ORDER BY m.stock"):
            l2_primary.setdefault(str(st), (str(bc), str(nm)))
        st_stocks = {str(r[0]) for r in c_ths.execute("SELECT stock FROM concept_member WHERE concept_code='885699.TI'")} if "concept_member" in ths_tables else set()
        name_map = _load_stock_names_file()
        for sc, nm in c_amv.execute("SELECT stock_code, MAX(stock_name) FROM stock_top WHERE stock_name IS NOT NULL GROUP BY stock_code").fetchall():
            if sc and nm:
                name_map.setdefault(str(sc), str(nm))
        samv_df = pd.read_sql("SELECT date, stock, amv as stock_amv FROM stock_amv WHERE date>=? AND date<=?", c_amv, params=(stk_pull_start_iso, end_iso))
    finally:
        c_amv.close(); c_ths.close()
    w_ymd, e_ymd = stk_pull_start_iso.replace("-", ""), end_iso.replace("-", "")
    c_tp = _ro_conn(TRACK_DB)
    try:
        hs_ts = sorted(r[0] for r in c_tp.execute("SELECT DISTINCT ts_code FROM kline WHERE trade_date>=? AND trade_date<=?", (w_ymd, e_ymd)) if _is_hs_a_ts(r[0], bj_scope))
    finally:
        c_tp.close()
    df_stk = _load_track_panel_df(TRACK_DB, w_ymd, e_ymd, hs_ts)
    df_stk = df_stk.assign(date=df_stk["trade_date"].str[:4] + "-" + df_stk["trade_date"].str[4:6] + "-" + df_stk["trade_date"].str[6:8], stock=df_stk["ts_code"].str[:6])
    stocks = np.array(sorted(df_stk["stock"].unique().tolist()), dtype="<U6")
    N_stk, s_idx = len(stocks), {str(st): i for i, st in enumerate(stocks)}
    is_st = np.array([str(st) in st_stocks for st in stocks], dtype=bool)
    is_20cm = np.array([str(st).startswith(("30", "68")) for st in stocks], dtype=bool)
    pull_dates = sorted(df_stk["date"].unique().tolist())
    pd_idx, D_pull = {d: i for i, d in enumerate(pull_dates)}, len(pull_dates)
    di_s, si_s = df_stk["date"].map(pd_idx).to_numpy(dtype=np.int32), df_stk["stock"].map(s_idx).to_numpy(dtype=np.int32)
    close_p, high_p, low_p, amt_p, fmc_p = (np.full((D_pull, N_stk), np.nan, dtype=np.float64) for _ in range(5))
    close_p[di_s, si_s], high_p[di_s, si_s], low_p[di_s, si_s], amt_p[di_s, si_s] = (df_stk[c].to_numpy(dtype=np.float64) for c in ("close", "high", "low", "amount"))
    fmc_p[di_s, si_s] = (df_stk["close_raw"] * df_stk["float_shares"]).to_numpy(dtype=np.float64)
    ret1_p, ret5_p, ret10_p, ret15_p = (_ret_h(close_p, h) for h in (1, 5, 10, 15))
    ma20_p = _rolling_mean_2d(close_p, 20, 20)
    ma20p5_p, mcap_prev_p, c_prev_p = _ref_k(ma20_p, 5), _ref_k(fmc_p, 1), _ref_k(close_p, 1)
    amt5_p, amt20_p = _rolling_mean_2d(amt_p, 5, 3), _rolling_mean_2d(amt_p, 20, 10)
    hl_p = high_p - low_p
    with np.errstate(divide="ignore", invalid="ignore"):
        clv_amt_p = np.clip(np.where(hl_p > 1e-8, (2.0 * close_p - high_p - low_p) / hl_p, np.sign(np.nan_to_num(ret1_p, nan=0.0))), -1.0, 1.0) * np.nan_to_num(amt_p, nan=0.0)
        rh_p = np.where(np.isfinite(c_prev_p) & (c_prev_p > 0.0), (high_p / c_prev_p - 1.0) * 100.0, np.nan)
        hh20_stk_p = _rolling_max_2d(high_p, 20)
        akill_stk_p = np.isfinite(hh20_stk_p) & (hh20_stk_p > 0.0) & ((close_p / hh20_stk_p - 1.0) <= -0.20) & np.isfinite(ret5_p) & (ret5_p <= -10.0)
    lim_th = np.where(is_20cm, 19.5, 9.8)[None, :]
    is_zt_p = (~is_st[None, :]) & np.isfinite(close_p) & np.isfinite(high_p) & (close_p >= high_p - 1e-6) & (ret1_p >= lim_th)
    is_dt_p = (~is_st[None, :]) & np.isfinite(close_p) & np.isfinite(low_p) & (close_p <= low_p + 1e-6) & (ret1_p <= -lim_th)
    is_zb_p = (~is_st[None, :]) & np.isfinite(rh_p) & np.isfinite(ret1_p) & (rh_p >= lim_th) & (ret1_p < lim_th - 1.5)
    role_redline_p = is_dt_p | is_zb_p | _ref_k(is_zb_p, 1, False) | _ref_k(is_zb_p, 2, False) | akill_stk_p
    zt15_p = _count_bool_2d(is_zt_p, 15).astype(np.int16)
    mc15_p = _rolling_max_2d(_streak_true_2d(is_zt_p).astype(np.float64), 15)
    mc15_p = np.where(np.isfinite(mc15_p), mc15_p, 0).astype(np.int16)
    fage_p = np.full((D_pull, N_stk), -1, dtype=np.int16)
    for k in range(14, -1, -1):
        fage_p = np.where(_ref_k(is_zt_p, k, False) & (fage_p < 0), k, fage_p)
    samv_p = np.full((D_pull, N_stk), np.nan, dtype=np.float64)
    samv_df = samv_df[samv_df["stock"].isin(s_idx) & samv_df["date"].isin(pd_idx)]
    if len(samv_df):
        samv_p[samv_df["date"].map(pd_idx).to_numpy(dtype=np.int32), samv_df["stock"].map(s_idx).to_numpy(dtype=np.int32)] = samv_df["stock_amv"].to_numpy(dtype=np.float64)
    samv_ma10_p = _rolling_mean_2d(samv_p, 10, 10)
    amv_multi_p = np.isfinite(samv_p) & np.isfinite(samv_ma10_p) & (samv_p >= samv_ma10_p)
    g_rows = np.array([pd_idx[d] for d in grid_dates], dtype=np.int32)
    close, amount, mcap_prev = close_p[g_rows].astype(np.float32), amt_p[g_rows].astype(np.float32), mcap_prev_p[g_rows].astype(np.float32)
    u40 = (~is_st[None, :]) & np.isfinite(mcap_prev) & (mcap_prev >= 4e9)
    ret_1d, ret_5d, ret_10d, ret_15d = (a[g_rows].astype(np.float32) for a in (ret1_p, ret5_p, ret10_p, ret15_p))
    ma20, ma20_prev5, amt_5d, amt_20d, clv_amt = (a[g_rows].astype(np.float32) for a in (ma20_p, ma20p5_p, amt5_p, amt20_p, clv_amt_p))
    above_ma20 = np.isfinite(close) & np.isfinite(ma20) & (close > ma20)
    is_zt, role_redline, zt_15d, max_consec_15d, first_zt_age_15d = is_zt_p[g_rows], role_redline_p[g_rows], zt15_p[g_rows], mc15_p[g_rows], fage_p[g_rows]
    stock_amv, amv_multi, samv_2, samv_5 = samv_p[g_rows].astype(np.float32), amv_multi_p[g_rows], _ref_k(samv_p, 2)[g_rows].astype(np.float32), _ref_k(samv_p, 5)[g_rows].astype(np.float32)
    valid_bar = np.isfinite(close) & (close > 0.0)
    amt0 = np.where(valid_bar & np.isfinite(amount), amount.astype(np.float64), 0.0)
    mkt_amt_total = amt0.sum(axis=1)
    mkt_ret_ew_u40 = np.nanmean(np.where(valid_bar & u40 & np.isfinite(ret_1d), ret_1d.astype(np.float64), np.nan), axis=1).astype(np.float32)
    mkt_med_ret = np.nanmedian(np.where(valid_bar & np.isfinite(ret_1d), ret_1d.astype(np.float64), np.nan), axis=1).astype(np.float32)
    Mem = np.zeros((N_stk, S_sec), dtype=np.uint8)
    sec_mem_indices: List[Any] = []
    for j, code in enumerate(sec_codes):
        arr = np.array(sorted({s_idx[st] for st in members_dict.get(str(code), []) if st in s_idx}), dtype=np.int32)
        sec_mem_indices.append(arr)
        if len(arr):
            Mem[arr, j] = 1
    Mem64 = Mem.astype(np.float64)
    l2_primary_idx = np.array([sec_idx[pair[0]] if ((pair := l2_primary.get(str(st))) and pair[0] in sec_idx) else -1 for st in stocks], dtype=np.int16)
    present = np.zeros((D_all, S_sec), dtype=bool)
    sec_amv, sec_share, sec_d1, sec_d5, sec_d20, amv_ma10, amv_pct = (np.full((D_all, S_sec), np.nan, dtype=np.float32) for _ in range(7))
    amv_state_code = np.zeros((D_all, S_sec), dtype=np.int8)
    for (lv, code), grp in sd_pull.groupby(["level", "code"], sort=False):
        j = sec_idx.get(str(code))
        if j is None or str(sec_levels[j]) != str(lv):
            continue
        dd = grp["date"].tolist()
        aa, sh, d1a, d5a, d20a = (grp[c].to_numpy(dtype=np.float64) for c in ("amv", "share", "d1", "d5", "d20"))
        reg = amv_regime.compute_regime(dd, aa.tolist())
        for idx_r, dt_s in enumerate(dd):
            if (ti := d_idx.get(dt_s)) is None:
                continue
            present[ti, j] = True
            sec_amv[ti, j], sec_share[ti, j], sec_d1[ti, j], sec_d5[ti, j], sec_d20[ti, j] = aa[idx_r], sh[idx_r], d1a[idx_r], d5a[idx_r], d20a[idx_r]
            st_v = reg["state"][idx_r]
            amv_state_code[ti, j] = 1 if st_v == "多" else (-1 if st_v == "空" else 0)
            if reg["ma"][idx_r] is not None:
                amv_ma10[ti, j] = float(reg["ma"][idx_r])
            if reg["pct"][idx_r] is not None:
                amv_pct[ti, j] = float(reg["pct"][idx_r]) * 100.0
    all_pct_64 = np.full(D_all, np.nan, dtype=np.float64)
    for r in bf_pull[bf_pull["code"] == "ALL"].itertuples(index=False):
        if (ti := d_idx.get(str(r.date))) is not None and pd.notna(r.pct):
            all_pct_64[ti] = float(r.pct)
    w_mcap = np.where(valid_bar & np.isfinite(mcap_prev) & (mcap_prev > 0.0) & np.isfinite(ret_1d), mcap_prev.astype(np.float64), 0.0)
    w_ret = w_mcap * np.where(np.isfinite(ret_1d), ret_1d.astype(np.float64), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        all_pct = np.where(np.isfinite(all_pct_64), all_pct_64, np.where(w_mcap.sum(1) > 0.0, w_ret.sum(1) / w_mcap.sum(1), 0.0)).astype(np.float32)
    all_idx = np.cumprod(1.0 + all_pct.astype(np.float64) / 100.0)
    db_pct, db_fc, db_amt, db_fmain = (np.full((D_all, S_sec), np.nan, dtype=np.float64) for _ in range(4))
    bf_sec = bf_pull[bf_pull["code"].isin(code_set)]
    bf_di = bf_sec["date"].map(d_idx)
    if (bf_ok := bf_di.notna().to_numpy()).any():
        bd, bc = bf_di[bf_ok].to_numpy(dtype=np.int32), bf_sec.loc[bf_ok, "code"].map(sec_idx).to_numpy(dtype=np.int32)
        for arr, col in ((db_pct, "pct"), (db_fc, "flow_calc"), (db_amt, "amt"), (db_fmain, "flow_main")):
            arr[bd, bc] = bf_sec.loc[bf_ok, col].to_numpy(dtype=np.float64)
    sec_w_den = w_mcap @ Mem64
    with np.errstate(divide="ignore", invalid="ignore"):
        calc_sec_pct = np.where(sec_w_den > 0.0, (w_ret @ Mem64) / sec_w_den, np.nan)
    sec_pct = np.where(present & np.isfinite(db_pct), db_pct, np.where(present, calc_sec_pct, np.nan)).astype(np.float32)
    idx_close_64 = np.where(present, np.cumprod(1.0 + np.where(present & np.isfinite(sec_pct), sec_pct.astype(np.float64), 0.0) / 100.0, axis=0), np.nan)
    idx_ma5_64, idx_ma10_64, idx_ma20_64 = (_rolling_mean_2d(idx_close_64, w, w) for w in (5, 10, 20))
    dd_20h_64 = (idx_close_64 / _rolling_max_2d(idx_close_64, 20) - 1.0) * 100.0
    def _aret(h: int):
        out_a = np.full(D_all, np.nan, dtype=np.float64)
        if D_all > h:
            out_a[h:] = (all_idx[h:] / all_idx[:-h] - 1.0) * 100.0
        return out_a
    sec_ret_3d_64, sec_ret_5d_64, sec_ret_10d_64 = (_ret_h(idx_close_64, h) for h in (3, 5, 10))
    ex_ret_3d_64, ex_ret_5d_64, ex_ret_10d_64 = sec_ret_3d_64 - _aret(3)[:, None], sec_ret_5d_64 - _aret(5)[:, None], sec_ret_10d_64 - _aret(10)[:, None]
    share_5_64 = _ref_k(sec_share.astype(np.float64), 5)
    rel_d5_64 = np.where(np.isfinite(sec_d5) & np.isfinite(share_5_64), (sec_d5.astype(np.float64) / np.maximum(share_5_64, 1e-8)) * 100.0, np.nan)
    resid_5d_64 = rel_d5_64 - sec_ret_5d_64 + T_amv_pct_5d[:, None]
    sec_amt_stk_64 = amt0 @ Mem64
    sec_clv_stk_64 = np.where(valid_bar & np.isfinite(clv_amt), clv_amt.astype(np.float64), 0.0) @ Mem64
    with np.errstate(divide="ignore", invalid="ignore"):
        sec_amt_share_64 = np.where(mkt_amt_total[:, None] > 0.0, sec_amt_stk_64 / mkt_amt_total[:, None], np.nan)
        s5_amt, db5_amt = _rolling_sum_2d(sec_amt_stk_64, 5, 1), _rolling_sum_2d(db_amt, 5, 1)
        clv_ratio_5d_stk_64 = np.where(s5_amt > 0.0, _rolling_sum_2d(sec_clv_stk_64, 5, 1) / s5_amt, np.nan)
        flow_ratio_5d_bf_64 = np.where(db5_amt > 0.0, _rolling_sum_2d(db_fc, 5, 1) / db5_amt, np.nan)
    n_valid_mem = (valid_bar.astype(np.float64) @ Mem64).astype(np.int32)
    u40_n_valid = ((u40 & valid_bar).astype(np.float64) @ Mem64).astype(np.int32)
    sec_val_safe = np.maximum(n_valid_mem.astype(np.float64), 1.0)
    zt_cnt = (is_zt.astype(np.float64) @ Mem64).astype(np.int16)
    beat_med = valid_bar & np.isfinite(ret_1d) & (ret_1d > mkt_med_ret[:, None])
    ex_dict = _compute_ex_topk_on_window(valid_bar, u40, ret_1d, ret_5d, beat_med, above_ma20, valid_bar & np.isfinite(ma20), sec_mem_indices)
    panel: Dict[str, Any] = {
        "dates": np.array(grid_dates, dtype="<U10"), "stocks": stocks, "is_st": is_st, "l2_primary_idx": l2_primary_idx,
        "close": close, "amount": amount, "mcap_prev": mcap_prev, "u40": u40, "ret_1d": ret_1d, "ret_5d": ret_5d,
        "ret_10d": ret_10d, "ret_15d": ret_15d, "ma20": ma20, "ma20_prev5": ma20_prev5, "above_ma20": above_ma20,
        "amt_5d": amt_5d, "amt_20d": amt_20d, "role_redline": role_redline, "zt_15d": zt_15d,
        "max_consec_15d": max_consec_15d, "first_zt_age_15d": first_zt_age_15d, "stock_amv": stock_amv,
        "amv_multi": amv_multi, "samv_2": samv_2, "samv_5": samv_5, "mkt_amv_state": mkt_amv_state,
        "mkt_state3": mkt_state3, "mkt_ret_ew_u40": mkt_ret_ew_u40, "all_pct": all_pct, "all_idx": all_idx,
        "sec_codes": sec_codes, "sec_levels": sec_levels, "sec_names": sec_names, "sec_l1": sec_l1,
        "is_custom_999": is_custom_999, "n_mem_static": Mem.sum(axis=0).astype(np.int32), "Mem": Mem, "present": present,
        "amv": sec_amv, "d5": sec_d5, "d20": sec_d20, "amv_state_code": amv_state_code, "amv_ma10": amv_ma10,
        "amv_pct": amv_pct, "pct": sec_pct, "idx_close": idx_close_64.astype(np.float32),
        "idx_ma5": idx_ma5_64.astype(np.float32), "idx_ma10": idx_ma10_64.astype(np.float32),
        "idx_ma20": idx_ma20_64.astype(np.float32), "dd_20h": dd_20h_64.astype(np.float32),
        "sec_ret_3d": sec_ret_3d_64.astype(np.float32), "sec_ret_5d": sec_ret_5d_64.astype(np.float32),
        "sec_ret_10d": sec_ret_10d_64.astype(np.float32), "ex_ret_3d": ex_ret_3d_64.astype(np.float32),
        "ex_ret_5d": ex_ret_5d_64.astype(np.float32), "ex_ret_10d": ex_ret_10d_64.astype(np.float32),
        "rel_d5": rel_d5_64.astype(np.float32), "resid_5d": resid_5d_64.astype(np.float32),
        "sec_amt_stk": sec_amt_stk_64.astype(np.float32), "sec_clv_stk": sec_clv_stk_64.astype(np.float32),
        "sec_amt_share": sec_amt_share_64.astype(np.float32), "clv_ratio_5d_stk": clv_ratio_5d_stk_64.astype(np.float32),
        "flow_ratio_5d_bf": flow_ratio_5d_bf_64.astype(np.float32), "flow_main_db": db_fmain.astype(np.float32),
        "n_valid_mem": n_valid_mem, "u40_n_valid": u40_n_valid, "zt_cnt": zt_cnt,
        "zt_cnt_5d": _rolling_sum_2d(zt_cnt.astype(np.float64), 5, 1).astype(np.int16),
        "amv_breadth": np.where(present, (amv_multi.astype(np.float64) @ Mem64) / sec_val_safe, np.nan).astype(np.float32),
        "rel_breadth_5d": _rolling_mean_2d((beat_med.astype(np.float64) @ Mem64) / sec_val_safe, 5, 1).astype(np.float32),
        "ws_5d": _rolling_mean_2d(_compute_ws_1d_matrix(ret_1d, mcap_prev, sec_mem_indices).astype(np.float64), 5, 1).astype(np.float32),
        **ex_dict,
    }
    log(f"Loaded read-only DB panel (D={D_all}, N={N_stk}, S={S_sec}) in {time.time() - t0:.1f}s")
    return panel, {"mkt_info": mkt_info, "name_map": name_map, "l2_primary": l2_primary, "end_iso": end_iso}

def compute_track1_l1a_and_track2_v3(panel: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Run strictly causal Track 1 L1A + Track 2 Dual-Axis State Machine across all days."""
    present = panel["present"]
    D, S = present.shape
    levels, is999, mkt3 = panel["sec_levels"], panel["is_custom_999"], panel["mkt_state3"]
    n_mem, n_val, u40_n = panel["n_mem_static"].astype(np.float64), np.maximum(panel["n_valid_mem"].astype(np.float64), 1.0), panel["u40_n_valid"].astype(np.int32)
    close, ma5, ma10, ma20, dd20, pct, all_pct = (panel[k].astype(np.float64) for k in ("idx_close", "idx_ma5", "idx_ma10", "idx_ma20", "dd_20h", "pct", "all_pct"))
    ex1 = pct - all_pct[:, None]
    sec_r3, sec_r5, sec_r10, ex3, ex5, ex10 = (panel[k].astype(np.float64) for k in ("sec_ret_3d", "sec_ret_5d", "sec_ret_10d", "ex_ret_3d", "ex_ret_5d", "ex_ret_10d"))
    all_r5 = sec_r5 - ex5
    amv, amv_ma10, amv_pct, d5, rel_d5, resid_5d = (panel[k].astype(np.float64) for k in ("amv", "amv_ma10", "amv_pct", "d5", "rel_d5", "resid_5d"))
    amv_st = panel["amv_state_code"]
    clv5, sec_amt, ex_rb5, ex_rb1, ex_abv20, ex_r1, ex_r5, u40_ex_r5, t3_share, ws5 = (
        panel[k].astype(np.float64)
        for k in ("clv_ratio_5d_stk", "sec_amt_stk", "ex_topK_rel_breadth_5d", "ex_topK_beat_med", "ex_topK_above_ma20", "ex_topK_ret_1d", "ex_topK_ret_5d", "u40_ex_topK_ret_5d", "top3_ret_contrib_share", "ws_5d")
    )
    clv1 = np.where(sec_amt > 0.0, panel["sec_clv_stk"].astype(np.float64) / sec_amt, np.nan)
    ex_topK_ex5 = ex_r5 - all_r5
    l1a_c, t2 = cfg["track1"]["l1a"], cfg["track2"]
    is_c = (levels == "CONCEPT")[None, :]
    zt_ratio_5d = panel["zt_cnt_5d"].astype(np.float64) / np.where(is_c, 5.0 * n_val, 5.0 * (n_val + float(t2.get("l23_zt_shrink_m", 10.0))))
    r5_eff = np.where(is_c & np.isfinite(u40_ex_r5) & (u40_n >= 4), u40_ex_r5 - all_r5, ex_topK_ex5)
    t3_ok_c = np.nan_to_num(t3_share, nan=1.0) <= float(l1a_c["t3_cap_c"])
    t3_ok_l = (panel["n_valid_mem"] < int(l1a_c["t3_l_min_nv"])) | (np.nan_to_num(t3_share, nan=1.0) <= float(l1a_c["t3_cap_l"]))
    ex_topK_pass = (np.nan_to_num(ex_rb5, nan=0.0) >= float(l1a_c["rb_min"])) & (np.nan_to_num(r5_eff, nan=-99.0) > float(l1a_c["r5_min"])) & np.where(is_c, t3_ok_c, t3_ok_l) & ((~is_c) | (u40_n >= int(l1a_c["u40_min_c"])))
    l1a_parasite_concept = is_c & (~ex_topK_pass)
    l23_soft_pen = np.where((~is_c) & (~ex_topK_pass), float(l1a_c["l23_soft_penalty_pts"]), 0.0)
    amt_ma5, amt_ma20 = _rolling_mean_2d(sec_amt, 5, 3), _rolling_mean_2d(sec_amt, 20, 10)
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
    consec_amv_below = _streak_true_2d(present & np.isfinite(amv) & np.isfinite(amv_ma10) & (amv < amv_ma10))
    consec_d5_neg = _streak_true_2d(present & np.isfinite(d5) & (d5 < 0.0))
    consec_abv20 = _streak_true_2d(present & (close > ma20))
    beat_mkt = present & np.isfinite(ex1) & (ex1 > 0.0)
    beat2 = np.zeros_like(beat_mkt)
    beat2[1:] = beat_mkt[1:] & beat_mkt[:-1]
    beat3 = _count_bool_2d(ex1 > 0.0, 3) >= 2
    hyg = present & (panel["n_valid_mem"] >= np.maximum(3, np.round(0.20 * n_mem).astype(np.int32))[None, :]) & (np.abs(np.nan_to_num(pct, nan=0.0)) <= 21.5)
    feat_mats = {"rel_d5": rel_d5, "resid_5d": resid_5d, "ex_ret_10d": ex10, "zt_ratio_5d": zt_ratio_5d, "ex_topK_rel_breadth_5d": ex_rb5, "clv_ratio_5d_stk": clv5, "ws_5d": ws5}
    rks = {k: np.where(np.isfinite(r := _rank_pct_by_level_pit(m, levels, present, is999)), r, 0.5) for k, m in feat_mats.items()}
    rk_ws5 = rks["ws_5d"]
    score = np.where(present, np.clip(100.0 * sum(t2["score_weights"][k] * rks[k] for k in feat_mats) - l23_soft_pen, 0.0, 100.0), np.nan)
    c1_amt = np.clip((np.nan_to_num(amt_sh_p250, nan=0.5) - 0.45) / 0.50, 0.0, 1.0) * 100.0
    c2_bias = np.clip((np.nan_to_num(bias20, nan=0.0) - 1.5) / 8.5, 0.0, 1.0) * 100.0
    v_heat = np.clip((np.nan_to_num(vr_3_20, nan=1.0) - 1.00) / 0.80, 0.0, 1.0)
    c4_div = 100.0 * (0.45 * v_heat + 0.55 * v_heat * (0.40 * np.clip(-np.nan_to_num(rb_delta3, nan=0.0) / 0.10, 0.0, 1.0) + 0.35 * np.clip(-np.nan_to_num(clv1, nan=0.0) / 0.25, 0.0, 1.0) + 0.25 * np.clip((0.5 - np.nan_to_num(ex1, nan=0.0)) / 3.0, 0.0, 1.0)))
    em_c, est_c, pb_c, cr_c, ex_c = t2["em"], t2["est"], t2["pb"], t2["crowd"], t2["exit"]
    em_steady = beat3 & (ex3 > em_c["em_ex3_min"]) & (ex5 > em_c["em_ex5_min"]) & (close > ma5) & (close > ma10) & ((amv > amv_ma10) | (amv_pct >= 2.0) | (rel_d5 > 0.0)) & (clv5 > 0.0) & (ex_rb5 >= em_c["em_rb_min"]) & (ex_topK_ex5 > 0.0) & (rk_ws5 >= em_c["rk_ws_em_min"])
    em_ignite = beat2 & (ex3 > em_c["em_ig_ex3"]) & (close > ma5) & (close > ma10) & ((amv > amv_ma10) | (amv_pct >= 1.5) | (rel_d5 > 0.0)) & ((ex_rb1 >= em_c["em_ig_rb1"]) | (ex_rb5 >= em_c["em_rb_min"])) & (ex_r1 > all_pct[:, None]) & ((np.nan_to_num(clv1, nan=0.0) > 0.0) | (clv5 > 0.0)) & (np.nan_to_num(vr_1_20p, nan=0.0) >= em_c["em_ig_vr"]) & (rk_ws5 >= em_c["rk_ws_em_min"])
    em_sig = hyg & (em_steady | em_ignite) & (np.nan_to_num(amt_sh_p250, nan=0.5) < em_c["em_p250_max"]) & (np.nan_to_num(bias20, nan=0.0) < em_c["em_bias_max"])
    est_sig = hyg & (amv_st == 1) & (rel_d5 > 0.0) & (resid_5d > 0.0) & (ex5 > est_c["est_ex5_min"]) & (close > ma10) & (close > ma20) & (ex_rb5 >= est_c["est_rb_min"]) & (ex_topK_ex5 > 0.0) & (clv5 > 0.0) & (rk_ws5 >= est_c["rk_ws_est_min"])
    pb_ok = ((close < ma5) | (sec_r3 < 0.0) | (dd20 <= -2.0)) & (close >= ma20) & (rk_ws5 >= pb_c["rk_ws_pb_min"]) & (np.nan_to_num(vr_5_20, nan=1.0) <= pb_c["pb_vr520_max"]) & (np.nan_to_num(vr_1_20, nan=1.0) <= pb_c["pb_vr120_max"]) & (np.nan_to_num(amt_sh_p250, nan=0.5) < pb_c["pb_p250_max"])
    e1, e2, e3, e4 = (amv_st == -1) & (consec_amv_below >= 2), close < ma20, dd20 <= ex_c["exit_dd_sev"], (consec_d5_neg >= 4) & (resid_5d < 0.0) & (clv5 < 0.0)
    sev_brk, mld_brk = present & (e1 | e3), present & (~(e1 | e3)) & (e2 | e4)
    was_elev = (np.nan_to_num(amt_sh_p250_max10, nan=0.0) >= ex_c["brk_p250_min"]) | (np.nan_to_num(bias20_max10, nan=0.0) >= ex_c["brk_bias_min"])
    is_dist = ((np.nan_to_num(vr_5_20_max5, nan=0.0) >= ex_c["brk_vr_min"]) & ((clv5 < 0.0) | (resid_5d < 0.0))) | ((np.nan_to_num(vr_3_20, nan=0.0) >= ex_c["brk_vr_min"] + 0.10) & ((clv1 < 0.0) | (clv5 < 0.0))) | ((dd20 <= -10.0) & (clv5 < 0.0) & (np.nan_to_num(amt_sh_p250_max10, nan=0.0) >= 0.70))
    true_brk_cond = was_elev & is_dist
    w1, w2, w3, w4, calm_floor, crowd_thr = cr_c["w1"], cr_c["w2"], cr_c["w3"], cr_c["w4"], cr_c["calm_floor"], float(cr_c["crowd_thr"])
    cool_days, cool_days_sys, em_max_days = int(ex_c["cool_days"]), int(ex_c.get("cool_days_sys", ex_c["cool_days"])), int(em_c["em_max_days"])
    mkt_u40 = panel.get("mkt_ret_ew_u40")
    sys_crash_day = (np.isfinite(m64 := np.asarray(mkt_u40, dtype=np.float64)) & (m64 <= float(ex_c["sys_mkt_ret_th"]))) if (ex_c.get("sys_mkt_ret_th") is not None and mkt_u40 is not None) else np.zeros(D, dtype=bool)
    lc_id, c_type = np.zeros((D, S), dtype=np.int8), np.zeros((D, S), dtype=np.int8)
    crowd_sc = np.full((D, S), np.nan, dtype=np.float32)
    crowd_w_arr, exit_day0 = np.zeros((D, S), dtype=bool), np.zeros((D, S), dtype=bool)
    days_in, cool_arr = np.zeros((D, S), dtype=np.int16), np.zeros((D, S), dtype=np.int16)
    for j in range(S):
        in_pool = from_em = False
        cool_rem = pf_rem = in_cnt = mild_streak = was_crowded_recent = 0
        for t in range(D):
            if not present[t, j]:
                continue
            run_d = (in_cnt + 1) if in_pool else int(consec_abv20[t, j])
            c1v = c1_amt[t, j]
            c3 = min(max((run_d - 2.0) / 14.0, 0.0), 1.0) * 100.0 * (calm_floor + (1.0 - calm_floor) * c1v / 100.0)
            cs = w1 * c1v + w2 * c2_bias[t, j] + w3 * c3 + w4 * c4_div[t, j]
            crowd_sc[t, j] = cs
            is_cw = cs >= crowd_thr
            if not in_pool:
                if cool_rem > 0:
                    lc_id[t, j], c_type[t, j], cool_arr[t, j] = 5, 1, cool_rem
                    cool_rem -= 1
                elif em_sig[t, j] or est_sig[t, j]:
                    in_pool, from_em = True, bool(em_sig[t, j])
                    pf_rem, in_cnt, mild_streak, was_crowded_recent = 0, 1, 0, (1 if is_cw else 0)
                    days_in[t, j] = 1
                    lc_id[t, j] = 4 if is_cw else (1 if from_em else 2)
                    if is_cw:
                        crowd_w_arr[t, j] = True
                elif pf_rem > 0:
                    c_type[t, j] = 2
                    pf_rem -= 1
            else:
                was_crowded_recent = 5 if is_cw else max(0, was_crowded_recent - 1)
                if sev_brk[t, j]:
                    do_exit = True
                elif mld_brk[t, j]:
                    mild_streak += 1
                    do_exit = mild_streak >= 2
                else:
                    mild_streak, do_exit = 0, False
                if do_exit:
                    in_pool = from_em = False
                    in_cnt = mild_streak = 0
                    is_tb = bool(true_brk_cond[t, j]) or (was_crowded_recent > 0 and bool(is_dist[t, j]))
                    was_crowded_recent = 0
                    if is_tb:
                        cd = cool_days_sys if bool(sys_crash_day[t]) else cool_days
                        lc_id[t, j], c_type[t, j], exit_day0[t, j], cool_arr[t, j] = 5, 1, True, cd
                        cool_rem = max(cd - 1, 0)
                    else:
                        c_type[t, j], pf_rem = 2, max(cool_days - 1, 0)
                else:
                    in_cnt += 1
                    days_in[t, j] = in_cnt
                    if is_cw:
                        lc_id[t, j], crowd_w_arr[t, j] = 4, True
                    elif pb_ok[t, j] and in_cnt >= 2:
                        lc_id[t, j] = 3
                    elif from_em and in_cnt <= em_max_days and not est_sig[t, j]:
                        lc_id[t, j] = 1
                    else:
                        from_em, lc_id[t, j] = False, 2
    tt = t2["tier_score_thresholds"]
    u40_floor = np.where(levels == "CONCEPT", t2["u40_concept_min"], t2["u40_l23_min"])[None, :]
    is_bull, is_trans, is_bear = (mkt3 == "多")[:, None], (mkt3 == "转换")[:, None], (mkt3 == "空")[:, None]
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
    allow_sa = ~l1a_parasite_concept
    cond_s = is_active & allow_sa & abs_S & (score >= thr_S)
    cond_a = is_active & allow_sa & (~cond_s) & abs_A & (score >= thr_A)
    grade[is_active & (~cond_s) & (~cond_a)] = 2
    grade[cond_a], grade[cond_s] = 3, 4
    z_thr, z_neg = float(t2.get("zombie_b_score_floor", 40.0)), float(t2.get("zombie_b_amv_neg_floor", 45.0))
    if z_thr > 0.0:
        low_sc = np.isfinite(score) & (score < z_thr)
        zombie_b = (grade == 2) & ((low_sc & np.vstack([np.zeros((1, S), dtype=bool), low_sc[:-1]])) | ((amv_st == -1) & (ex5 < 0.0) & np.isfinite(score) & (score < z_neg)))
        grade, lc_id, crowd_w_arr = np.where(zombie_b, 0, grade), np.where(zombie_b, 0, lc_id), np.where(zombie_b, False, crowd_w_arr)
    sr250_d_over = np.full((D, S), 0.50, dtype=np.float32)
    for t_sr in range(60, D):
        s0_sr = max(0, t_sr - 250)
        with np.errstate(all="ignore"):
            h250 = np.nanmax(close[s0_sr : max(s0_sr + 1, t_sr - 2)], axis=0)
        cur_sr = close[t_sr]
        sr250_d_over[t_sr] = np.where(np.isfinite(cur_sr) & (cur_sr > 0.0) & np.isfinite(h250) & (h250 > cur_sr * 1.005), (h250 - cur_sr) / cur_sr, 0.50).astype(np.float32)
    return {
        "v3_grade_id": grade, "v3_lifecycle_id": lc_id, "v3_score": score.astype(np.float32),
        "crowd_score": crowd_sc, "crowd_warn": crowd_w_arr, "c_type": c_type, "exit_day0": exit_day0,
        "v3_days_in": days_in, "v3_cool": cool_arr, "ex_topK_pass": ex_topK_pass,
        "l1a_parasite_concept": l1a_parasite_concept, "sr250_d_overhead": sr250_d_over,
    }

def compute_day_track3_roles(t: int, panel: Dict[str, Any], cfg: Dict[str, Any], sec_mem_indices: List[Any]) -> Dict[str, Any]:
    """Compute Track 3 (L2_ew40 + M5_calm_dilutefree + E1_balanced) for day t."""
    t3, present_t, is_st = cfg["track3"], panel["present"][t], panel["is_st"]
    S_sec = panel["Mem"].shape[1]
    s0, s1 = max(0, t - 59), t + 1
    mkt = panel["mkt_ret_ew_u40"][s0:s1].astype(np.float64)
    E_stk = _market_neutral_excess(panel["ret_1d"][s0:s1].astype(np.float64), mkt)
    E_sec = _market_neutral_excess(panel["pct"][s0:s1].astype(np.float64), mkt)
    ew20_mat = _ew_corr_rect(E_stk[-20:], E_sec[-20:], halflife=10.0, min_obs=10)
    c_t, m20_t, m20p5_t, r1_t, r5_t, r10_t, r15_t, mcap_t, amt5_t, samv_t, samv2_t, samv5_t = (
        panel[k][t].astype(np.float64)
        for k in ("close", "ma20", "ma20_prev5", "ret_1d", "ret_5d", "ret_10d", "ret_15d", "mcap_prev", "amt_5d", "stock_amv", "samv_2", "samv_5")
    )
    ab20_t, u40_t, zt15_t, mc15_t, fage_t, amvm_t = panel["above_ma20"][t], panel["u40"][t], panel["zt_15d"][t], panel["max_consec_15d"][t], panel["first_zt_age_15d"][t], panel["amv_multi"][t]
    bias20_t = np.where(np.isfinite(m20_t) & (m20_t > 0.0), (c_t / m20_t - 1.0) * 100.0, np.nan)
    with np.errstate(all="ignore"):
        amt20_t = panel["amt_20d"][t].astype(np.float64) if "amt_20d" in panel else np.nanmean(panel["amount"][max(0, t - 19) : s1].astype(np.float64), axis=0)
        sec_amt5 = np.nanmean(panel["sec_amt_stk"][max(0, t - 4) : s1].astype(np.float64), axis=0)
        sec_amt20 = np.nanmean(panel["sec_amt_stk"][max(0, t - 19) : s1].astype(np.float64), axis=0)
    sec_amv0 = panel["amv"][t].astype(np.float64)
    sec_amv2 = panel["amv"][t - 2].astype(np.float64) if t >= 2 else np.full(S_sec, np.nan)
    sec_amv5 = panel["amv"][t - 5].astype(np.float64) if t >= 5 else np.full(S_sec, np.nan)
    ex_br_s = panel["ex_topK_rel_breadth_5d"][t].astype(np.float64)
    all_idx = panel["all_idx"].astype(np.float64)
    mkt_ret5 = float((all_idx[t] / all_idx[t - 5] - 1.0) * 100.0) if (t >= 5 and all_idx[t - 5] > 0) else 0.0
    ew_min, bias_cap, ret15_cap, mc_cap = float(t3["link_ew20_min"]), float(t3["mid_bias_cap"]), float(t3["mid_ret15_cap"]), int(t3["mid_mc_cap"])
    leaders_by_sec, mids_by_sec = [[] for _ in range(S_sec)], [[] for _ in range(S_sec)]
    ech_health, nl_u40_act = np.full(S_sec, np.nan, dtype=np.float32), np.full(S_sec, np.nan, dtype=np.float32)
    ech_label = np.zeros(S_sec, dtype=np.int8)
    n_lead_u40, n_lead_mic, n_mids = (np.zeros(S_sec, dtype=np.int16) for _ in range(3))
    for j in range(S_sec):
        if not present_t[j] or not len(mems := sec_mem_indices[j]):
            continue
        valid_m = (~is_st[mems]) & np.isfinite(c_t[mems])
        if t3.get("role_redline_veto", True) and "role_redline" in panel:
            valid_m = valid_m & (~panel["role_redline"][t, mems])
        v_idx = mems[valid_m]
        if not (nv := len(v_idx)):
            continue
        ew_v = ew20_mat[v_idx, j]
        pass_link = ew_v >= ew_min
        r15_v = np.nan_to_num(r15_t[v_idx], nan=-999.0)
        ret_cut = float(np.percentile(r15_v, 80)) if nv >= 5 else 5.0
        zt15_v, mc15_v, fage_v = zt15_t[v_idx], mc15_t[v_idx], fage_t[v_idx]
        l_pos = np.flatnonzero(((zt15_v >= 2) | (mc15_v >= 2) | ((zt15_v >= 1) & (r15_v >= ret_cut))) & pass_link & (r15_v > 0.0))
        leader_set = set()
        if len(l_pos):
            for k in sorted(l_pos.tolist(), key=lambda k: (int(mc15_v[k]), int(zt15_v[k]), int(fage_v[k]), float(r15_v[k])), reverse=True)[: max(3, min(5, int(nv * 0.15)))]:
                gi = int(v_idx[k])
                leader_set.add(gi)
                rw_i = (float(samv_t[gi] / sec_amv0[j]) * 100.0) if (np.isfinite(samv_t[gi]) and sec_amv0[j] > 0) else None
                leaders_by_sec[j].append({"stock_idx": gi, "streak": int(mc15_v[k]), "zt_15d": int(zt15_v[k]), "ret_15d": _f(r15_v[k], 1), "pct": _f(r1_t[gi], 2), "leader_ew20": _f(float(ew_v[k]), 2), "is_micro_cap": not bool(u40_t[gi]), "rel_w_pct": _f(rw_i, 2)})
        with np.errstate(all="ignore"):
            w0_amv = np.where((sec_amv0[j] > 0) & np.isfinite(samv_t[v_idx]), samv_t[v_idx] / sec_amv0[j], np.nan)
            w2_amv = np.where((sec_amv2[j] > 0) & np.isfinite(samv2_t[v_idx]), samv2_t[v_idx] / sec_amv2[j], np.nan)
            w5_amv = np.where((sec_amv5[j] > 0) & np.isfinite(samv5_t[v_idx]), samv5_t[v_idx] / sec_amv5[j], np.nan)
            w0_amt = np.where((sec_amt5[j] > 0) & np.isfinite(amt5_t[v_idx]), amt5_t[v_idx] / sec_amt5[j], np.nan)
            w20_amt = np.where((sec_amt20[j] > 0) & np.isfinite(amt20_t[v_idx]), amt20_t[v_idx] / sec_amt20[j], np.nan)
        w_hyb = np.where(np.isfinite(w0_amv), w0_amv, w0_amt)
        ord_w = np.argsort(-np.where(np.isfinite(w_hyb), w_hyb, -1e30))
        in_top_w = np.zeros(nv, dtype=bool)
        tk = min(max(5, int(nv * 0.30)), nv)
        in_top_w[ord_w[:tk]] = np.isfinite(w_hyb[ord_w[:tk]])
        amt_exp = np.isfinite(amt20_t[v_idx]) & (amt20_t[v_idx] > 0.0) & (amt5_t[v_idx] >= amt20_t[v_idx] * 1.05)
        amt_rise = amt_exp & np.isfinite(w0_amt) & np.isfinite(w20_amt) & ((w0_amt >= w20_amt * 0.95) | (amt5_t[v_idx] >= amt20_t[v_idx] * 1.20))
        cap_rise = np.where(np.isfinite(w0_amv) & np.isfinite(w5_amv), ((w0_amv > w2_amv) & (w0_amv > w5_amv)) | (amvm_t[v_idx] & np.isfinite(samv5_t[v_idx]) & (samv_t[v_idx] > samv5_t[v_idx]) & amt_exp), amt_rise)
        mc_v, am_v = mcap_t[v_idx], amt5_t[v_idx]
        mcap_th = max(4e9, min(8e9, float(np.nanpercentile(mc_v, 55)) if np.isfinite(mc_v).any() else 8e9))
        amt_th = max(1e8, min(3e8, float(np.nanpercentile(am_v, 60)) if np.isfinite(am_v).any() else 3e8))
        not_lead = np.array([int(g) not in leader_set for g in v_idx], dtype=bool)
        smooth = u40_t[v_idx] & (c_t[v_idx] > m20_t[v_idx]) & (m20_t[v_idx] >= m20p5_t[v_idx]) & (r10_t[v_idx] > -3.0) & (bias20_t[v_idx] <= bias_cap) & (r15_v <= ret15_cap) & (mc15_v <= mc_cap) & (mc_v >= mcap_th) & (am_v >= amt_th)
        m_pos = np.flatnonzero(pass_link & in_top_w & cap_rise & smooth & not_lead)
        if len(m_pos):
            for k in sorted(m_pos.tolist(), key=lambda k: float(np.nan_to_num(w_hyb[k], nan=0.0)) * (0.5 + max(float(ew_v[k]), 0.0)), reverse=True)[: max(3, min(6, int(nv * 0.15)))]:
                gi = int(v_idx[k])
                mids_by_sec[j].append({"stock_idx": gi, "rel_w_pct": _f(float(w_hyb[k]) * 100.0, 2), "ret_15d": _f(r15_v[k], 1), "pct": _f(r1_t[gi], 2), "leader_ew20": _f(float(ew_v[k]), 2), "bias_ma20": _f(bias20_t[gi], 1)})
        nlu = sum(1 for x in leaders_by_sec[j] if not x["is_micro_cap"])
        nlm, nm = len(leaders_by_sec[j]) - nlu, len(mids_by_sec[j])
        n_lead_u40[j], n_lead_mic[j], n_mids[j] = nlu, nlm, nm
        nl_u40_m = u40_t[v_idx] & not_lead
        act_r = float((nl_u40_m & ab20_t[v_idx] & (np.nan_to_num(r5_t[v_idx], nan=-999.0) > mkt_ret5 - 2.0)).sum()) / float(cnt_nlu) if (cnt_nlu := int(nl_u40_m.sum())) > 0 else float("nan")
        nl_u40_act[j] = act_r
        ech_health[j], ech_label[j] = _echelon_score_and_label(nlu, nlm, nm, float(ex_br_s[j]) if np.isfinite(ex_br_s[j]) else 0.0, act_r if np.isfinite(act_r) else 0.0, t3["ech_weights"], t3["ech_thresholds"])
    return {"ew20_mat": ew20_mat, "leaders_by_sec": leaders_by_sec, "mids_by_sec": mids_by_sec, "ech_health": ech_health, "ech_label": ech_label, "nl_u40_act": nl_u40_act, "n_lead_u40": n_lead_u40, "n_lead_mic": n_lead_mic, "n_mids": n_mids}

def _clean_name_root(nm: str) -> str:
    for suf in ("概念股", "概念", "板块"):
        if nm.endswith(suf) and len(nm) > len(suf) + 1:
            return nm[: -len(suf)]
    return nm

def compute_day_track1_l1b_and_l1c(
    t: int, panel: Dict[str, Any], v3_base: Dict[str, Any], t3_day: Dict[str, Any], cfg: Dict[str, Any],
    sec_scope_mask: Any, sec_mems_nonst: List[Any], stk_l1_oh: Any, sec_l1_id: Any, name_map: Dict[str, str],
) -> Dict[str, Any]:
    """Run Track 1 Layer 1B (Driver Attribution) + Layer 1C (Two-Level Clustering)."""
    present_t, levels, sec_codes, sec_names = panel["present"][t], panel["sec_levels"], panel["sec_codes"], panel["sec_names"]
    Mem, u40_t, l2_pidx, stocks = panel["Mem"], panel["u40"][t], panel["l2_primary_idx"], panel["stocks"]
    N_stk, S_sec = Mem.shape
    v3_g, v3_lc, v3_sc, v3_cr = v3_base["v3_grade_id"][t].copy(), v3_base["v3_lifecycle_id"][t], v3_base["v3_score"][t], v3_base["crowd_score"][t]
    ex_topK_pass_t, l1a_para_c = v3_base["ex_topK_pass"][t], v3_base["l1a_parasite_concept"][t]
    ex_rb5_t, sec_r5_t, ex_r5_t, n_valid_t = panel["ex_topK_rel_breadth_5d"][t], panel["sec_ret_5d"][t], panel["ex_ret_5d"][t], panel["n_valid_mem"][t]
    mkt2, mkt3 = str(panel["mkt_amv_state"][t]), str(panel["mkt_state3"][t])
    def _extract_drivers(sec_idxs: Any) -> List[Any]:
        r5_t, r15_t, zt_t = panel["ret_5d"][t], panel["ret_15d"][t], panel["zt_15d"][t]
        out_d = []
        for j in sec_idxs:
            m = sec_mems_nonst[int(j)]
            if not len(m):
                out_d.append(np.empty(0, dtype=np.int32))
                continue
            r5m, r15m, ztm = r5_t[m], r15_t[m], zt_t[m]
            f5, f15 = np.isfinite(r5m), np.isfinite(r15m)
            sel = (ztm >= 2) & (f5 | f15)
            for fm, rm in ((f5, r5m), (f15, r15m)):
                if (nf := int(fm.sum())) > 0:
                    k = min(3, nf)
                    sel[np.argpartition(np.where(fm, rm, -1e9), -k)[-k:]] = True
            out_d.append(m[sel])
        return out_d
    # Layer 1B
    l1b_c = cfg["track1"]["l1b"]
    sab_c = np.where(present_t & sec_scope_mask & (levels == "CONCEPT") & (v3_lc >= 1) & (v3_lc <= 4))[0]
    attr_purity, attr_eff = np.full(S_sec, np.nan, dtype=np.float32), np.full(S_sec, np.nan, dtype=np.float32)
    attr_parent, driver_parasite = np.full(S_sec, -1, dtype=np.int16), np.zeros(S_sec, dtype=bool)
    folded_children: Dict[int, List[int]] = defaultdict(list)
    t0_w = max(0, t - 59)
    mkt_w = panel["all_pct"][t0_w : t + 1].astype(np.float64)
    if len(sab_c):
        c_drvs = _extract_drivers(sab_c)
        D_sab = np.zeros((N_stk, len(sab_c)), dtype=np.float32)
        for loc, dr in enumerate(c_drvs):
            if len(dr):
                D_sab[dr, loc] = 1.0
        if len(all_drv := np.where(D_sab.sum(axis=1) > 0)[0]):
            cm = _ew_corr_rect(
                _market_neutral_excess(panel["ret_1d"][t0_w : t + 1, all_drv].astype(np.float64), mkt_w)[-20:],
                _market_neutral_excess(panel["pct"][t0_w : t + 1, sab_c].astype(np.float64), mkt_w)[-20:],
                halflife=10.0, min_obs=10,
            )
            pur_c = np.sqrt(16.0 / np.maximum(np.maximum(n_valid_t[sab_c].astype(np.float32), 12.0), 16.0))
            br_c = np.clip(np.nan_to_num(ex_rb5_t[sab_c], nan=0.40), 0.05, 1.0)
            p1a_c = np.where(ex_topK_pass_t[sab_c], 1.0, float(l1b_c["l1a_fail_damping"])).astype(np.float32)
            raw_w = Mem[np.ix_(all_drv, sab_c)].astype(np.float32) * (pur_c * br_c * p1a_c)[None, :] * np.clip(cm, 0.02, 1.0)
            rs = raw_w.sum(axis=1, keepdims=True)
            W = np.divide(raw_w, rs, out=np.zeros_like(raw_w), where=rs > 1e-12)
            drv_pos = {int(s): i for i, s in enumerate(all_drv)}
            for loc, j in enumerate(sab_c):
                if not (nd := len(dr := c_drvs[loc])):
                    continue
                ws = W[np.array([drv_pos[int(s)] for s in dr], dtype=np.int32), :]
                own_eff, pur_val = float(ws[:, loc].sum()), float(ws[:, loc].sum()) / nd
                spill = ws.sum(axis=0).copy()
                spill[loc] = -1.0
                bp = int(np.argmax(spill))
                p_sec, pr = (int(sab_c[bp]), own_eff / max(float(spill[bp]), 1e-6)) if spill[bp] > 0.0 else (-1, 99.0)
                attr_purity[j], attr_eff[j], attr_parent[j] = pur_val, own_eff, p_sec
                if pr < float(l1b_c["pr_max"]) and pur_val < float(l1b_c["pur_max"]) and own_eff < float(l1b_c["eff_max"]):
                    driver_parasite[j] = True
                    if p_sec >= 0:
                        folded_children[p_sec].append(int(j))
    is_parasite = l1a_para_c | driver_parasite
    v3_g[(levels == "CONCEPT") & is_parasite & (v3_g >= 3)] = 2
    # Layer 1C
    l1c_c = cfg["track1"]["l1c"]
    w1, w2, w3, w4 = (l1c_c["sim_weights"][k] for k in ("w1", "w2", "w3", "w4"))
    is_clean = ~((levels == "CONCEPT") & is_parasite)
    sa_clean = present_t & sec_scope_mask & (v3_g >= 3) & is_clean
    ex_rb5_z, ex_r5_z, sec_r5_z = np.nan_to_num(ex_rb5_t, nan=0.0), np.nan_to_num(ex_r5_t, nan=-99.0), np.nan_to_num(sec_r5_t, nan=-99.0)
    if mkt3 == "多":
        act_mask = sa_clean | (present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 70.0) & (ex_rb5_z >= 0.50) & (ex_r5_z > 0.0))
    elif mkt3 == "转换":
        act_mask = (sa_clean & (ex_rb5_z >= 0.48) & (ex_r5_z > 0.0)) | (present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 74.0) & (ex_rb5_z >= 0.50) & (ex_r5_z > 0.5))
    else:
        act_mask = (sa_clean & (ex_rb5_z >= 0.50) & (ex_r5_z > 0.0)) | (present_t & sec_scope_mask & (v3_g == 2) & is_clean & (v3_sc >= 78.0) & (ex_rb5_z >= 0.52) & (ex_r5_z > 1.5) & (sec_r5_z > 0.0))
    act_c, act_l = np.where(act_mask & (levels == "CONCEPT"))[0], np.where(act_mask & (levels != "CONCEPT"))[0]
    l1_cls_local, concept_clusters_out, concept_to_cluster_out = [], [], {}
    if len(act_c):
        corr_c = np.clip(_unweighted_corr_sym(_market_neutral_excess(panel["pct"][t0_w : t + 1, act_c].astype(np.float64), mkt_w)[-20:], min_obs=10), 0.0, 1.0)
        D_c = np.zeros((N_stk, len(act_c)), dtype=np.float32)
        for loc, dr in enumerate(_extract_drivers(act_c)):
            if len(dr):
                D_c[dr, loc] = 1.0
        U_c = (Mem[:, act_c] * u40_t[:, None]).astype(np.float32)
        rl1 = stk_l1_oh.T @ U_c
        P_c = np.divide(rl1, rl1.sum(axis=0, keepdims=True), out=np.zeros_like(rl1), where=rl1.sum(axis=0, keepdims=True) > 0)
        sim_c = w1 * corr_c + w2 * _cosine_sim_cols(D_c) + w3 * _cosine_sim_cols(U_c) + w4 * (P_c.T @ P_c)
        l1_cls_local = _avg_linkage_clusters(sim_c, threshold=float(l1c_c["tau_l1"]))
        for grp in l1_cls_local:
            gs, sub_sim = act_c[grp], sim_c[np.ix_(grp, grp)]
            rep = int(gs[max(range(len(grp)), key=lambda p: float(v3_sc[gs[p]]) * (0.75 + 0.25 * float(sub_sim[p].mean())) * (1.0 + 0.12 * math.sqrt(16.0 / max(float(n_valid_t[gs[p]]), 16.0))))])
            cid, rep_g = f"CL_{sec_codes[rep]}", GRADE_ID_TO_NAME[int(v3_g[rep])]
            sorted_gs = sorted(gs.tolist(), key=lambda jj: float(v3_sc[jj]), reverse=True)
            for jj in sorted_gs:
                concept_to_cluster_out[str(sec_codes[jj])] = cid
            concept_clusters_out.append({
                "cluster_id": cid, "rep_code": str(sec_codes[rep]), "rep_name": str(sec_names[rep]), "rep_grade": rep_g,
                "rep_badge_key": "pullback" if int(v3_lc[rep]) == 3 else ("watch" if rep_g == "B" else "accel"),
                "rep_score": _f(float(v3_sc[rep]), 1), "max_score": _f(float(np.max(v3_sc[gs])), 1),
                "rep_pct": _f(float(panel["pct"][t, rep]), 2), "cluster_size": int(len(gs)),
                "member_codes": [str(sec_codes[jj]) for jj in sorted_gs],
                "members": [{"code": str(sec_codes[jj]), "name": str(sec_names[jj]), "grade": GRADE_ID_TO_NAME[int(v3_g[jj])], "badge_key": "pullback" if int(v3_lc[jj]) == 3 else ("watch" if int(v3_g[jj]) == 2 else "accel"), "mainline_score": _f(float(v3_sc[jj]), 1), "pct": _f(float(panel["pct"][t, jj]), 2), "lifecycle_stage": LIFECYCLE_ID_TO_NAME[int(v3_lc[jj])], "crowd_score": _f(float(v3_cr[jj]), 1)} for jj in sorted_gs],
                "macro_theme_id": "", "macro_theme_name": "",
            })
    n_l1, n_ind = len(l1_cls_local), len(act_l)
    M2 = n_l1 + n_ind
    macro_themes_out, sec_to_theme = [], {}
    if M2 > 0:
        R_l2 = np.full((t - t0_w + 1, M2), np.nan, dtype=np.float32)
        D_l2, U_l2, P_l2 = np.zeros((N_stk, M2), dtype=np.float32), np.zeros((N_stk, M2), dtype=np.float32), np.zeros((stk_l1_oh.shape[1], M2), dtype=np.float32)
        item_secs, item_cids = [], []
        for k, grp in enumerate(l1_cls_local):
            gs = act_c[grp]
            item_secs.append(gs); item_cids.append(concept_clusters_out[k]["cluster_id"])
            R_l2[:, k], D_l2[:, k], U_l2[:, k] = np.nanmean(panel["pct"][t0_w : t + 1, gs], axis=1), D_c[:, grp].mean(axis=1), U_c[:, grp].mean(axis=1)
            if (ps := P_c[:, grp].mean(axis=1)).sum() > 0:
                P_l2[:, k] = ps / ps.sum()
        if n_ind:
            di_l, U_ind = _extract_drivers(act_l), (Mem[:, act_l] * u40_t[:, None]).astype(np.float32)
            for m_i, j in enumerate(act_l):
                k = n_l1 + m_i
                item_secs.append(np.array([int(j)], dtype=np.int32)); item_cids.append(None)
                R_l2[:, k], U_l2[:, k] = panel["pct"][t0_w : t + 1, j], U_ind[:, m_i]
                if len(di_l[m_i]):
                    D_l2[di_l[m_i], k] = 1.0
                if sec_l1_id[j] >= 0:
                    P_l2[sec_l1_id[j], k] = 1.0
        corr_l2 = np.clip(_unweighted_corr_sym(_market_neutral_excess(R_l2.astype(np.float64), mkt_w)[-20:], min_obs=10), 0.0, 1.0)
        sim_l2 = w1 * corr_l2 + w2 * _cosine_sim_cols(D_l2) + w3 * _cosine_sim_cols(U_l2) + w4 * (P_l2.T @ P_l2)
        if n_l1 and n_ind:
            mem_bin = np.column_stack([(Mem[:, s_m].sum(axis=1) > 0).astype(np.float32) for s_m in item_secs])
            shared = mem_bin.T @ mem_bin
            mask_zero = shared[:n_l1, n_l1:] < 1.0
            sim_l2[:n_l1, n_l1:][mask_zero] = 0.0
            sim_l2[n_l1:, :n_l1][mask_zero.T] = 0.0
        qual_raw = []
        for g in _avg_linkage_clusters(sim_l2, threshold=float(l1c_c["tau_l2"])):
            secs = np.concatenate([item_secs[ii] for ii in g])
            n_sec, n_s, n_sa, has_ind = int(len(secs)), int((v3_g[secs] == 4).sum()), int((v3_g[secs] >= 3).sum()), bool(np.any(levels[secs] != "CONCEPT"))
            sc_sorted = np.sort(v3_sc[secs])[::-1]
            max_sc, top3_sc, m_rb = float(sc_sorted[0]), float(sc_sorted[:3].mean()), float(np.nanmean(ex_rb5_t[secs]))
            top3_idx = secs[np.argsort(v3_sc[secs])[::-1][:3]]
            m_r5, m_ex5 = float(np.nanmean(sec_r5_t[top3_idx])), float(np.nanmean(ex_r5_t[top3_idx]))
            t_score = 0.65 * top3_sc + 25.0 * m_rb + 3.0 * math.log1p(n_sec) + (4.0 if has_ind else 0.0) + (2.5 if n_s >= 1 else 0.0)
            if mkt3 == "多":
                ok = (n_sa >= 1 and n_sec >= 2) or (n_s >= 1 and max_sc >= 86.0) or (n_sec >= 3 and max_sc >= 74.0)
            elif mkt3 == "转换":
                ok = (((n_s >= 1) or (n_sa >= 2 and has_ind)) and m_ex5 > 0.5) if mkt2 == "空" else (((n_sa >= 1) or (n_sec >= 3 and has_ind)) and m_ex5 > 0.0)
            else:
                ok = ((n_s >= 1) or (n_sa >= 2 and max_sc >= 83.0)) and m_ex5 > 0.5 and m_r5 > -1.0
            if ok:
                qual_raw.append((t_score, secs, g))
        caps = l1c_c["regime_caps"]
        cap = caps["多"] if mkt3 == "多" else (caps["空"] if mkt3 == "空" else (caps["转换_amv空"] if mkt2 == "空" else caps["转换_amv多"]))
        qual_raw = sorted(qual_raw, key=lambda x: x[0], reverse=True)[:cap]
        ew, et = cfg["track3"]["ech_weights"], cfg["track3"]["ech_thresholds"]
        for rank, (t_score, secs, g) in enumerate(qual_raw, 1):
            sim_w = np.clip(_unweighted_corr_sym(_market_neutral_excess(panel["pct"][t0_w : t + 1, secs].astype(np.float64), mkt_w)[-20:], min_obs=10), 0.0, 1.0) if len(secs) > 1 else None
            c_pos = [idx for idx, j in enumerate(secs) if levels[j] == "CONCEPT"]
            l2_secs, l3_secs = [int(j) for j in secs if levels[j] == "L2"], [int(j) for j in secs if levels[j] == "L3"]
            mother_c = ""
            if c_pos:
                focused = [p for p in c_pos if n_valid_t[secs[p]] <= 220] or c_pos
                best_p = max(focused, key=lambda p: float(v3_sc[secs[p]]) * (0.75 + 0.25 * (float(sim_w[p].mean()) if sim_w is not None else 1.0)) * (1.0 + 0.12 * math.sqrt(16.0 / max(float(n_valid_t[secs[p]]), 16.0)) + 0.08 * min(float(attr_purity[secs[p]]) if np.isfinite(attr_purity[secs[p]]) else 0.15, 0.6)))
                mother_c = str(sec_names[secs[best_p]])
            core_l2 = ""
            if l2_secs:
                core_l2 = str(sec_names[max(l2_secs, key=lambda j: float(v3_sc[j]))])
            elif l3_secs:
                best_l3 = max(l3_secs, key=lambda j: float(v3_sc[j]))
                votes = l2_pidx[np.where((Mem[:, best_l3] > 0) & u40_t)[0]]
                votes = votes[votes >= 0]
                core_l2 = str(sec_names[np.unique(votes, return_counts=True)[0][int(np.argmax(np.unique(votes, return_counts=True)[1]))]]) if len(votes) else str(sec_names[best_l3])
            elif c_pos:
                votes = l2_pidx[np.any(Mem[:, secs[c_pos]] > 0, axis=1) & u40_t]
                votes = votes[votes >= 0]
                if len(votes):
                    vv, cc = np.unique(votes, return_counts=True)
                    if cc[bi := int(np.argmax(cc))] / len(votes) >= 0.25:
                        core_l2 = str(sec_names[vv[bi]])
            mc_r, l2_r = (_clean_name_root(mother_c) if mother_c else ""), (_clean_name_root(core_l2) if core_l2 else "")
            if mc_r and l2_r:
                if mc_r in l2_r or l2_r in mc_r:
                    other_l2 = [str(sec_names[j]) for j in sorted(l2_secs, key=lambda jj: float(v3_sc[jj]), reverse=True) if _clean_name_root(str(sec_names[j])) not in (mc_r, l2_r) and l2_r not in str(sec_names[j])]
                    tname = f"{l2_r}·{other_l2[0]}" if other_l2 else (l2_r if len(l2_r) >= len(mc_r) else mc_r)
                else:
                    tname = f"{mc_r}·{l2_r}"
            else:
                tname = mc_r or l2_r or str(sec_names[secs[0]])
            tid = f"TH_{rank:02d}"
            for jj in secs:
                sec_to_theme[int(jj)] = (tid, tname)
            for ii in g:
                if item_cids[ii] is not None:
                    concept_clusters_out[ii]["macro_theme_id"], concept_clusters_out[ii]["macro_theme_name"] = tid, tname
            top3_idx = secs[np.argsort(v3_sc[secs])[::-1][:3]]
            theme_crowd_sc = float(np.nanmean(v3_cr[top3_idx]))
            theme_crowd_warn = bool(theme_crowd_sc >= float(cfg["track2"]["crowd"]["crowd_thr"]))
            lc_counts = {LIFECYCLE_ID_TO_NAME[k]: int((v3_lc[secs] == k).sum()) for k in (1, 2, 3, 4)}
            top3_lcs = v3_lc[top3_idx]
            if theme_crowd_warn or int((top3_lcs == 4).sum()) >= 2:
                th_lc_id, theme_crowd_warn = 4, True
            elif int((top3_lcs == 3).sum()) >= 2 or (lc_counts["BENIGN_PULLBACK"] > 0 and lc_counts["BENIGN_PULLBACK"] >= lc_counts["MAIN_UP"]):
                th_lc_id = 3
            elif int((top3_lcs == 1).sum()) >= 2 or (lc_counts["EMERGING"] > lc_counts["MAIN_UP"] and lc_counts["EMERGING"] >= 1):
                th_lc_id = 1
            else:
                th_lc_id = 2
            u40_lm, mic_lm, mid_m = {}, {}, {}
            for jj in secs:
                jj_i, snm = int(jj), str(sec_names[int(jj)])
                for ld in t3_day["leaders_by_sec"][jj_i]:
                    si, tm = ld["stock_idx"], (mic_lm if ld["is_micro_cap"] else u40_lm)
                    if si not in tm or (ld["leader_ew20"] or 0.0) > (tm[si]["leader_ew20"] or 0.0):
                        c6 = str(stocks[si])
                        tm[si] = {"code6": c6, "name": name_map.get(c6, c6), "from_sector": snm, **{k: ld[k] for k in ("streak", "zt_15d", "ret_15d", "pct", "leader_ew20", "is_micro_cap")}}
                for md in t3_day["mids_by_sec"][jj_i]:
                    si = md["stock_idx"]
                    if si in u40_lm or si in mic_lm:
                        continue
                    sc_m = (md["rel_w_pct"] or 0.0) * (0.5 + max(md["leader_ew20"] or 0.0, 0.0))
                    if si not in mid_m or sc_m > mid_m[si]["_rs"]:
                        c6 = str(stocks[si])
                        mid_m[si] = {"code6": c6, "name": name_map.get(c6, c6), "from_sector": snm, "_rs": sc_m, **{k: md[k] for k in ("rel_w_pct", "ret_15d", "pct", "leader_ew20", "bias_ma20")}}
            u40_leaders = sorted(u40_lm.values(), key=lambda x: (x["streak"], x["zt_15d"], x["ret_15d"] or -999), reverse=True)
            mic_leaders = sorted(mic_lm.values(), key=lambda x: (x["streak"], x["zt_15d"], x["ret_15d"] or -999), reverse=True)
            core_mids_sorted = [{k: v for k, v in it.items() if k != "_rs"} for it in sorted(mid_m.values(), key=lambda x: x["_rs"], reverse=True)]
            mean_exbr = float(np.nanmean(ex_rb5_t[secs])) if np.isfinite(ex_rb5_t[secs]).any() else 0.0
            mean_act = float(np.nanmean(t3_day["nl_u40_act"][secs])) if np.isfinite(t3_day["nl_u40_act"][secs]).any() else 0.0
            th_eh, th_ech_id = _echelon_score_and_label(len(u40_leaders), len(mic_leaders), len(core_mids_sorted), mean_exbr, mean_act, ew, et)
            secs_set = set(secs.tolist())
            folded_list = list(dict.fromkeys(str(sec_names[ch]) for jj in secs for ch in folded_children.get(int(jj), []) if ch not in secs_set))
            def _sec_list_fmt(lv_name: str) -> List[Dict[str, Any]]:
                return [
                    {"code": str(sec_codes[jj]), "name": str(sec_names[jj]), "grade": GRADE_ID_TO_NAME[int(v3_g[jj])], "score": _f(float(v3_sc[jj]), 1), "pct": _f(float(panel["pct"][t, jj]), 2), "lifecycle": LIFECYCLE_ID_TO_NAME[int(v3_lc[jj])], "crowd_score": _f(float(v3_cr[jj]), 1), "ex_topK_breadth": _f(float(ex_rb5_t[jj]), 3), "ex_ret_5d": _f(float(ex_r5_t[jj]), 2)}
                    for jj in sorted((int(x) for x in secs if levels[x] == lv_name), key=lambda jj: float(v3_sc[jj]), reverse=True)
                ]
            macro_themes_out.append({
                "theme_id": tid, "rank": rank, "theme_name": tname, "mother_concept": mother_c, "core_l2": core_l2,
                "theme_grade": GRADE_ID_TO_NAME[int(np.max(v3_g[secs]))], "theme_score": _f(t_score, 1),
                "theme_pct": _f(float(np.nanmean(panel["pct"][t, top3_idx])), 2),
                "lifecycle_stage": LIFECYCLE_ID_TO_NAME[th_lc_id], "lifecycle_cn": LIFECYCLE_ID_TO_CN[th_lc_id],
                "lifecycle_counts": lc_counts, "crowd_score": _f(theme_crowd_sc, 1), "crowd_warn": theme_crowd_warn,
                "echelon_health": _f(th_eh, 1), "echelon_label": ECH_ID_TO_CN[th_ech_id],
                "ex_topK_breadth": _f(mean_exbr, 3), "top3_ret_5d": _f(float(np.nanmean(sec_r5_t[top3_idx])), 2),
                "top3_ex_ret_5d": _f(float(np.nanmean(ex_r5_t[top3_idx])), 2), "n_sectors": int(len(secs)),
                "l2_sectors": _sec_list_fmt("L2"), "l3_sectors": _sec_list_fmt("L3")[:10],
                "core_concepts": _sec_list_fmt("CONCEPT")[:12], "folded_parasite_concepts": folded_list[:12],
                "u40_leaders": u40_leaders[:6], "micro_cap_leaders": mic_leaders[:4], "core_mids": core_mids_sorted[:6],
            })
    concept_clusters_out.sort(key=lambda x: x["max_score"] or -1.0, reverse=True)
    return {
        "v3_grade_final": v3_g, "is_parasite": is_parasite, "driver_parasite": driver_parasite,
        "attr_purity": attr_purity, "attr_eff": attr_eff, "attr_parent": attr_parent,
        "concept_clusters": concept_clusters_out, "concept_to_cluster": concept_to_cluster_out,
        "macro_themes": macro_themes_out, "sec_to_theme": sec_to_theme,
        "n_parasite_blocked_concepts": int((present_t & sec_scope_mask & (levels == "CONCEPT") & is_parasite & (v3_lc >= 1) & (v3_lc <= 4)).sum()),
    }

def _badge_for_v3(grade: str, lc_id: int, cool: int, days_in: int, crowd_sc: float, exit_day0: Optional[bool] = None) -> Tuple[str, str, str, str]:
    if grade == "C" or lc_id == 5:
        ex_c = INTEGRATED_FROZEN_CFG["track2"]["exit"]
        is_day0 = bool(exit_day0) if exit_day0 is not None else (cool in (int(ex_c["cool_days"]), int(ex_c.get("cool_days_sys", ex_c["cool_days"]))))
        return "走坏", "broken", ("BROKEN_EXIT" if is_day0 else "NON_MAINLINE"), f"高位放量派发真退潮（精准C级，避坑冷却剩{cool}日）"
    if grade in ("S", "A"):
        if lc_id == 4:
            return "拥挤", "accel", "ACCELERATING", f"{grade}级主线高位拥挤预警（拥挤分{crowd_sc:.0f}，在池{days_in}日，切忌追高）"
        if lc_id == 3:
            return "回调", "pullback", "BENIGN_PULLBACK", f"{grade}级主线缩量良性回调（在池{days_in}日，MA20与中军完好）"
        if lc_id == 1:
            return "起势", "accel", "ESTABLISHED", f"{grade}级左端独立起势萌芽（在池{days_in}日，低拥挤扩散启动）"
        return "主升", "accel", "ACCELERATING", f"{grade}级主线健康发酵（在池{days_in}日，去头广度与资金共振）"
    if grade == "B":
        leg = "ESTABLISHED" if lc_id == 1 else ("BENIGN_PULLBACK" if lc_id == 3 else "ACCELERATING")
        return "观察", "watch", leg, f"B级活跃主线（{LIFECYCLE_ID_TO_CN[lc_id]}，在池{days_in}日）"
    return "", "", "NON_MAINLINE", ""

def build_v3_snapshot_json(panel: Dict[str, Any], extra: Dict[str, Any], v3_base: Dict[str, Any], t3_day: Dict[str, Any], t1_day: Dict[str, Any]) -> Dict[str, Any]:
    t = len(panel["dates"]) - 1
    end_iso, name_map, l2_primary, mkt_info = extra["end_iso"], extra["name_map"], extra["l2_primary"], extra["mkt_info"]
    present_t, levels, sec_codes, sec_names, sec_l1 = panel["present"][t], panel["sec_levels"], panel["sec_codes"], panel["sec_names"], panel["sec_l1"]
    stocks, is_st, u40_t, c_t, m20_t, amvm_t, Mem = panel["stocks"], panel["is_st"], panel["u40"][t], panel["close"][t], panel["ma20"][t], panel["amv_multi"][t], panel["Mem"]
    N_stk, S_sec = Mem.shape
    v3_g, v3_lc, v3_sc, v3_cr, v3_cw = t1_day["v3_grade_final"], v3_base["v3_lifecycle_id"][t], v3_base["v3_score"][t], v3_base["crowd_score"][t], v3_base["crowd_warn"][t]
    v3_ct, v3_di, v3_cl, v3_ed0, ex_pass_t = v3_base["c_type"][t], v3_base["v3_days_in"][t], v3_base["v3_cool"][t], v3_base["exit_day0"][t], v3_base["ex_topK_pass"][t]
    is_para_t, attr_pur_t, attr_par_t, sec_to_theme = t1_day["is_parasite"], t1_day["attr_purity"], t1_day["attr_parent"], t1_day["sec_to_theme"]
    counts = {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0}
    by_level = {lv: {"S": 0, "A": 0, "B": 0, "C": 0, "D": 0} for lv in ("L2", "L3", "CONCEPT")}
    lc_counts = {**{LIFECYCLE_ID_TO_NAME[k]: 0 for k in range(6)}, "PASSIVE_FADED_D": 0}
    by_code, sectors_list, sector_roles = {}, [], {}
    tier_rank = {"TIER1_UP_LEADER": 4, "TIER2_WEIGHT_LEADER": 3, "TIER3_FOLLOWER_ACTIVE": 2, "TIER3_WEAK_LAGGARD": 1}
    # Per-stock best tuple: (g_num, score, code, name, lv, leg_state, lbl, bkey, lc_name, cw, tid, tnm, tier, role_sec, role_sec_nm, role_reason)
    def _init_tier(i: int) -> str:
        return "TIER3_FOLLOWER_ACTIVE" if ((not is_st[i]) and ((np.isfinite(c_t[i]) and np.isfinite(m20_t[i]) and c_t[i] > m20_t[i]) or bool(amvm_t[i]))) else "TIER3_WEAK_LAGGARD"
    best_rec = [(0, -1.0, "", "", "", "NON_MAINLINE", "", "", "NON", False, "", "", _init_tier(i), "", "", "") for i in range(N_stk)]
    is_sa_leader, is_core_mid = np.zeros(N_stk, dtype=bool), np.zeros(N_stk, dtype=bool)
    broken_c_map: Dict[int, List[str]] = defaultdict(list)
    order_secs = sorted((j for j in range(S_sec) if present_t[j]), key=lambda j: (-int(v3_g[j]), -float(np.nan_to_num(v3_sc[j], nan=-1.0)), str(sec_codes[j])))
    for j in order_secs:
        sc_code, sc_name, sc_lv, g_num = str(sec_codes[j]), str(sec_names[j]), str(levels[j]), int(v3_g[j])
        sc_grade, lc_id_j, ct_j, cool_j, days_j = GRADE_ID_TO_NAME[g_num], int(v3_lc[j]), int(v3_ct[j]), int(v3_cl[j]), int(v3_di[j])
        sc_score = float(v3_sc[j]) if np.isfinite(v3_sc[j]) else 0.0
        cw_sc = float(v3_cr[j]) if np.isfinite(v3_cr[j]) else 0.0
        lbl, bkey, leg_state, reason = _badge_for_v3(sc_grade, lc_id_j, cool_j, days_j, cw_sc, exit_day0=bool(v3_ed0[j]))
        counts[sc_grade] += 1
        if sc_lv in by_level:
            by_level[sc_lv][sc_grade] += 1
        lc_counts[LIFECYCLE_ID_TO_NAME[lc_id_j]] += 1
        if ct_j == 2:
            lc_counts["PASSIVE_FADED_D"] += 1
        amv_sc_code = int(panel["amv_state_code"][t, j])
        d5_v, d20_v, fr5_v = panel["d5"][t, j], panel["d20"][t, j], panel["flow_ratio_5d_bf"][t, j]
        par_idx, (th_tid, th_tnm) = int(attr_par_t[j]), sec_to_theme.get(j, ("", ""))
        has_sr = "sr250_d_overhead" in v3_base
        sec_info = {
            "code": sc_code, "name": sc_name, "level": sc_lv, "l1": str(sec_l1[j]), "grade": sc_grade, "state": leg_state,
            "label": lbl, "badge_key": bkey, "reason": reason, "mainline_score": _f(sc_score, 1), "pct": _f(panel["pct"][t, j], 2),
            "amv_state": "多" if amv_sc_code == 1 else ("空" if amv_sc_code == -1 else ""),
            "d5_pp": _f(float(d5_v) * 100.0, 3) if np.isfinite(d5_v) else None,
            "d20_pp": _f(float(d20_v) * 100.0, 3) if np.isfinite(d20_v) else None,
            "resid_5d": _f(panel["resid_5d"][t, j], 2), "ex_ret_5d": _f(panel["ex_ret_5d"][t, j], 2),
            "ex_ret_10d": _f(panel["ex_ret_10d"][t, j], 2), "dd_20h": _f(panel["dd_20h"][t, j], 2),
            "flow_ratio_5d": _f(float(fr5_v) * 100.0, 2) if np.isfinite(fr5_v) else None,
            "flow_main_wan": _f(panel["flow_main_db"][t, j], 1) if "flow_main_db" in panel else None,
            "zt_cnt": int(panel["zt_cnt"][t, j]), "zt_cnt_5d": int(panel["zt_cnt_5d"][t, j]),
            "amv_breadth": _f(panel["amv_breadth"][t, j], 3), "rel_breadth_5d": _f(panel["rel_breadth_5d"][t, j], 3),
            "ws_5d": _f(panel["ws_5d"][t, j], 2), "days_in_pool": days_j, "cooldown_left": cool_j, "n_members": int(panel["n_valid_mem"][t, j]),
            "lifecycle_stage": LIFECYCLE_ID_TO_NAME[lc_id_j], "lifecycle_cn": LIFECYCLE_ID_TO_CN[lc_id_j],
            "crowd_score": _f(cw_sc, 1), "crowd_warn": bool(v3_cw[j]), "is_parasite": bool(is_para_t[j]),
            "ex_topK_pass": bool(ex_pass_t[j]), "ex_topK_breadth": _f(panel["ex_topK_rel_breadth_5d"][t, j], 3),
            "attr_purity": _f(attr_pur_t[j], 3), "folded_into_code": str(sec_codes[par_idx]) if (bool(t1_day["driver_parasite"][j]) and par_idx >= 0) else "",
            "c_type": ct_j, "c_type_name": CTYPE_ID_TO_NAME[ct_j], "echelon_health": _f(t3_day["ech_health"][j], 1),
            "echelon_label": ECH_ID_TO_CN[int(t3_day["ech_label"][j])], "macro_theme_id": th_tid, "macro_theme_name": th_tnm,
            "sr250_d_overhead": _f(float(v3_base["sr250_d_overhead"][t, j]), 4) if has_sr else None,
            "sr250_near_ceiling": bool(float(v3_base["sr250_d_overhead"][t, j]) < 0.05) if has_sr else False,
        }
        if sc_code not in by_code or g_num > GRADE_NAME_TO_ID.get(by_code[sc_code]["grade"], 0):
            by_code[sc_code] = sec_info
        roles_this_sec, t1_items, t2_items = {}, [], []
        lead_lookup, mid_lookup = {x["stock_idx"]: x for x in t3_day["leaders_by_sec"][j]}, {x["stock_idx"]: x for x in t3_day["mids_by_sec"][j]}
        for ld in t3_day["leaders_by_sec"][j]:
            si = ld["stock_idx"]
            c6, nm = str(stocks[si]), name_map.get(str(stocks[si]), str(stocks[si]))
            rs = f"{'微盘警示龙(<40亿)' if ld['is_micro_cap'] else 'U40情绪主龙'}（15日{ld['zt_15d']}涨停·{ld['streak']}板，联动ew20={ld['leader_ew20']}）"
            t1_items.append({"code6": c6, "name": nm, **{k: ld[k] for k in ("streak", "zt_15d", "ret_15d", "pct", "leader_ew20", "is_micro_cap")}})
            roles_this_sec[c6] = {"tier": "TIER1_UP_LEADER", "label": "龙头(微)" if ld["is_micro_cap"] else "龙头", "key": "leader", "reason": rs, "streak_15d": ld["streak"], "zt_15d": ld["zt_15d"], "rel_w_pct": ld["rel_w_pct"], "leader_ew20": ld["leader_ew20"], "is_micro_cap": ld["is_micro_cap"]}
            if g_num >= 3 and not ld["is_micro_cap"]:
                is_sa_leader[si] = True
        for md in t3_day["mids_by_sec"][j]:
            si = md["stock_idx"]
            c6, nm = str(stocks[si]), name_map.get(str(stocks[si]), str(stocks[si]))
            rs = f"U40容量趋势中军（占比{md['rel_w_pct'] or 0:.2f}%升势，联动ew20={md['leader_ew20']}，MA20乖离{md['bias_ma20']}%）"
            t2_items.append({"code6": c6, "name": nm, **{k: md[k] for k in ("rel_w_pct", "ret_15d", "pct", "leader_ew20", "bias_ma20")}})
            roles_this_sec[c6] = {"tier": "TIER2_WEIGHT_LEADER", "label": "中军", "key": "core", "reason": rs, "streak_15d": 0, "zt_15d": 0, "rel_w_pct": md["rel_w_pct"], "leader_ew20": md["leader_ew20"], "is_micro_cap": False}
            is_core_mid[si] = True
        if roles_this_sec:
            sector_roles[sc_code] = roles_this_sec
        for si in np.flatnonzero(Mem[:, j] > 0).tolist():
            if sc_grade == "C" and sc_name not in broken_c_map[si]:
                broken_c_map[si].append(sc_name)
            if si in lead_lookup:
                t_lbl, r_rs = "TIER1_UP_LEADER", roles_this_sec[str(stocks[si])]["reason"]
            elif si in mid_lookup:
                t_lbl, r_rs = "TIER2_WEIGHT_LEADER", roles_this_sec[str(stocks[si])]["reason"]
            elif (not is_st[si]) and ((np.isfinite(c_t[si]) and np.isfinite(m20_t[si]) and c_t[si] > m20_t[si]) or bool(amvm_t[si])):
                t_lbl, r_rs = "TIER3_FOLLOWER_ACTIVE", ""
            else:
                t_lbl, r_rs = "TIER3_WEAK_LAGGARD", "弱势掉队（跌破MA20且AMV非多头）"
            cur = best_rec[si]
            if g_num > cur[0] or (g_num == cur[0] and (tier_rank[t_lbl] > tier_rank[cur[12]] or (tier_rank[t_lbl] == tier_rank[cur[12]] and sc_score > cur[1]))):
                best_rec[si] = (g_num, sc_score, sc_code, sc_name, sc_lv, leg_state, lbl, bkey, LIFECYCLE_ID_TO_NAME[lc_id_j], bool(v3_cw[j]), th_tid, th_tnm, t_lbl, sc_code, sc_name, r_rs)
        if sc_grade in ("S", "A", "B", "C"):
            sectors_list.append({**sec_info, "n_tier1": len(t1_items), "n_tier2": len(t2_items), "n_tier1_u40": int(t3_day["n_lead_u40"][j]), "n_tier1_micro": int(t3_day["n_lead_mic"][j]), "leaders": t1_items[:8], "core_mids": t2_items[:8]})
    role_meta = {"TIER1_UP_LEADER": ("龙头", "leader"), "TIER2_WEIGHT_LEADER": ("中军", "core"), "TIER3_FOLLOWER_ACTIVE": ("", "follower"), "TIER3_WEAK_LAGGARD": ("弱", "weak")}
    stock_summary = {}
    for si in range(N_stk):
        c6, br = str(stocks[si]), best_rec[si]
        r_lb, r_key = role_meta[br[12]]
        p_code, p_name = l2_primary.get(c6, ("", ""))
        p_sec = by_code.get(p_code) if p_code else None
        brk_names = broken_c_map.get(si, [])
        stock_summary[c6] = {
            "best_role": br[12], "role_label": r_lb, "role_key": r_key, "role_sector_code": br[13] or p_code,
            "role_sector_name": br[14] or p_name, "role_reason": br[15], "is_sa_leader": bool(is_sa_leader[si]),
            "is_core_mid": bool(is_core_mid[si]), "primary_sector_code": p_code, "primary_sector_name": p_name,
            "primary_grade": p_sec["grade"] if p_sec else "D", "primary_state": p_sec["state"] if p_sec else "NON_MAINLINE",
            "primary_label": p_sec["label"] if p_sec else "", "primary_key": p_sec["badge_key"] if p_sec else "",
            "best_ml_code": br[2] or p_code, "best_ml_name": br[3] or p_name, "best_ml_level": br[4] or ("L2" if p_code else ""),
            "best_ml_grade": GRADE_ID_TO_NAME[br[0]], "best_ml_state": br[5], "best_ml_label": br[6], "best_ml_key": br[7],
            "best_ml_score": _f(float(br[1]), 1) if br[1] >= 0 else None, "any_broken_c": bool(brk_names),
            "broken_c_names": brk_names[:4], "lifecycle_stage": br[8], "crowd_warn": br[9],
            "is_micro_cap": not bool(u40_t[si]), "macro_theme_id": br[10], "macro_theme_name": br[11],
        }
    return {
        "meta": {
            "schema_version": "1.0.0", "document_type": "amv_mainline_v3", "v3_engine_version": INTEGRATED_FROZEN_CFG["version"],
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "asof": end_iso, "amv_regime": mkt_info,
            "mkt_state3": str(panel["mkt_state3"][t]), "counts": {**counts, "total": sum(counts.values())},
            "by_level_counts": by_level, "lifecycle_counts": lc_counts, "macro_theme_count": len(t1_day["macro_themes"]),
            "parasite_blocked_concepts": t1_day["n_parasite_blocked_concepts"],
            "caliber": "0AMV 主线雷达 v3（Track1 反寄生+驱动股归因竞争+两级连续相似度主题聚合 / Track2 同层级独立稀缺定级+五段因果生命周期+4因子拥挤灯+精准5日冷却C级 / Track3 ew20>=0.40价格联动纯化U40主龙与M5容量趋势中军+描述性梯队健康度）",
            "concept_cluster_stats": {"method": "L1C_Continuous_AvgLinkage_v3", "n_concepts": int(sum(c["cluster_size"] for c in t1_day["concept_clusters"])), "n_clusters": len(t1_day["concept_clusters"]), "n_macro_themes": len(t1_day["macro_themes"]), "n_parasite_blocked": t1_day["n_parasite_blocked_concepts"]},
        },
        "macro_themes": t1_day["macro_themes"], "sectors": sectors_list, "by_code": by_code,
        "sector_roles": sector_roles, "stock_summary": stock_summary,
        "concept_clusters": t1_day["concept_clusters"], "concept_to_cluster": t1_day["concept_to_cluster"],
    }

def _prep_l1_and_members(panel: Dict[str, Any]) -> Tuple[List[Any], List[Any], Any, Any]:
    Mem, is_st, sec_l1 = panel["Mem"], panel["is_st"], panel["sec_l1"]
    N_stk, S_sec = Mem.shape
    sec_mem_indices = [np.flatnonzero(Mem[:, j] > 0).astype(np.int32) for j in range(S_sec)]
    sec_mems_nonst = [m[~is_st[m]] for m in sec_mem_indices]
    l1_list = sorted({str(x) for x in sec_l1 if str(x) and str(x) != "题材"})
    l1_map = {nm: i for i, nm in enumerate(l1_list)}
    sec_l1_id = np.array([l1_map.get(str(x), -1) for x in sec_l1], dtype=np.int16)
    stk_l1_oh = np.zeros((N_stk, max(len(l1_list), 1)), dtype=np.float32)
    for i, j2 in enumerate(panel["l2_primary_idx"].tolist()):
        if j2 >= 0 and sec_l1_id[j2] >= 0:
            stk_l1_oh[i, sec_l1_id[j2]] = 1.0
    return sec_mem_indices, sec_mems_nonst, stk_l1_oh, sec_l1_id

def _validate_out_path(raw_out: Optional[str], data_dir: Path) -> Path:
    out_path = Path(raw_out).expanduser().resolve() if raw_out else (data_dir / "panel" / "amv_mainline_v3_latest.json").resolve()
    if out_path.name.lower() == FORBIDDEN_OUT_NAME.lower():
        raise ValueError("P0 物理隔离禁止覆盖 amv_mainline_latest.json")
    return out_path

def run_mainline_v3(data_dir: Path, *, out_path: Optional[Path] = None, asof: Optional[str] = None, lookback: int = 180, no_write: bool = False) -> Dict[str, Any]:
    """程序化入口：针对指定 `--data-dir` 运行完整 0AMV 主线雷达 v3。"""
    global AMV_DB, THS_DB, TRACK_DB, NAMES_JSON, DEFAULT_OUT
    _ensure_np_pd()
    ddir = Path(data_dir).expanduser().resolve()
    target = _validate_out_path(str(out_path) if out_path else None, ddir)
    AMV_DB, THS_DB, TRACK_DB, NAMES_JSON, DEFAULT_OUT = ddir / "amv_board.db", ddir / "ths_board.db", ddir / "track_pool.db", ddir / "stock_names.json", target
    panel, extra = load_panel_from_readonly_dbs(asof, lookback)
    sec_mem_indices, sec_mems_nonst, stk_l1_oh, sec_l1_id = _prep_l1_and_members(panel)
    t = len(panel["dates"]) - 1
    v3_base = compute_track1_l1a_and_track2_v3(panel, INTEGRATED_FROZEN_CFG)
    t3_day = compute_day_track3_roles(t, panel, INTEGRATED_FROZEN_CFG, sec_mem_indices)
    t1_day = compute_day_track1_l1b_and_l1c(t, panel, v3_base, t3_day, INTEGRATED_FROZEN_CFG, np.ones(len(panel["sec_codes"]), dtype=bool), sec_mems_nonst, stk_l1_oh, sec_l1_id, extra["name_map"])
    doc = build_v3_snapshot_json(panel, extra, v3_base, t3_day, t1_day)
    if not no_write:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + f".{os.getpid()}.tmp")
        try:
            tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
            os.replace(tmp, target)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return doc

def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="0AMV 主线雷达 v3 完整开源引擎")
    p.add_argument("--data-dir", type=str, default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    p.add_argument("--asof", "--date", dest="asof", type=str, default=None, help="目标交易日 YYYY-MM-DD")
    p.add_argument("--lookback", type=int, default=180, help="回溯交易日数（默认 180）")
    p.add_argument("--out", type=str, default=None, help="输出快照路径（默认 <data-dir>/panel/amv_mainline_v3_latest.json）")
    p.add_argument("--no-write", "--dry-run", dest="no_write", action="store_true", help="仅试算并打印摘要，不落盘")
    args = p.parse_args(argv)
    t0, ddir = time.time(), Path(args.data_dir).expanduser().resolve()
    try:
        target = _validate_out_path(args.out, ddir)
        doc = run_mainline_v3(ddir, out_path=target, asof=args.asof, lookback=args.lookback, no_write=args.no_write)
    except Exception as exc:
        log(f"ERROR: {type(exc).__name__}: {exc}")
        return 1
    size_kb = (target.stat().st_size / 1024) if (not args.no_write and target.is_file()) else 0.0
    log(f"Done ({'no-write' if args.no_write else str(target)}, {size_kb:.1f} KB) in {time.time() - t0:.1f}s | asof={doc['meta']['asof']} mkt3={doc['meta']['mkt_state3']} counts={doc['meta']['counts']} L1_clusters={len(doc['concept_clusters'])} macro_themes={len(doc['macro_themes'])}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
