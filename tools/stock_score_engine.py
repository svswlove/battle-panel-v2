# -*- coding: utf-8 -*-
r"""stock_score_engine.py — 个股正交实战打分与动态评级引擎（v6/v6.1）。"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

WS = Path(os.environ.get("PANEL_V2_WS") or os.environ.get("DSH_WORKSPACE") or ROOT.parent.parent).expanduser().resolve()
DATA_DIR = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS / "data")
PANEL_DIR = DATA_DIR / "panel"
DB_AMV, DB_TRACK, DB_THS = DATA_DIR / "amv_board.db", DATA_DIR / "track_pool.db", DATA_DIR / "ths_board.db"
MAINLINE_V3_JSON = PANEL_DIR / "amv_mainline_v3_latest.json"
MAINLINE_JSON = PANEL_DIR / "amv_mainline_latest.json"
STOCK_NAMES_JSON = DATA_DIR / "stock_names.json"
CONFIG_PATH = TOOLS_DIR / "score" / "stock_score_config.json"
ASOF_OVERRIDE: Optional[str] = None
DEFAULT_OUT = (Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DATA_DIR / "panel_v2")) / "score"


def configure_paths(data_dir: Optional[Path] = None, panel_dir: Optional[Path] = None, asof: Optional[str] = None) -> None:
    """按 CLI/调用方参数动态绑定只读数据源路径。"""
    global DATA_DIR, PANEL_DIR, DB_AMV, DB_TRACK, DB_THS, MAINLINE_V3_JSON, MAINLINE_JSON, STOCK_NAMES_JSON, ASOF_OVERRIDE
    if data_dir is not None:
        DATA_DIR = Path(data_dir).expanduser().resolve()
    PANEL_DIR = Path(panel_dir).expanduser().resolve() if panel_dir is not None else (DATA_DIR / "panel")
    DB_AMV, DB_TRACK, DB_THS = DATA_DIR / "amv_board.db", DATA_DIR / "track_pool.db", DATA_DIR / "ths_board.db"
    MAINLINE_V3_JSON, MAINLINE_JSON = PANEL_DIR / "amv_mainline_v3_latest.json", PANEL_DIR / "amv_mainline_latest.json"
    STOCK_NAMES_JSON = DATA_DIR / "stock_names.json"
    s_asof = str(asof or "").strip()
    if s_asof:
        d8 = s_asof.replace("-", "")[:8]
        ASOF_OVERRIDE = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else s_asof
    else:
        ASOF_OVERRIDE = None


MIN_XS, MIN_BARS, STALE_BARS, KLINE_LOOKBACK_DAYS = 30, 60, 5, 350
MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL, MCAP_TIER_LARGE_CORE = 0, 1, 2
V5_WAVE_LABELS = {0: "未入多头", 1: "第1波·建仓", 2: "第2波·拉升鱼身", 3: "第3波·冲刺鱼尾"}
V6_BRICK_PATTERN_LABELS = {0: "", 1: "砖形N型起跳", 2: "砖形横盘起跳", 3: "砖形波段反包"}

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 6,
    "profile": "strict",
    "weights": {"mainline": 0.25, "ywl_trend": 0.15, "amv_health": 0.30, "pos_calm": 0.30},
    "amv_ols": {"a": 1.5858, "b": 1.9826},
    "bias_soft": {"lo": 8.0, "hi": 18.0, "max_pen": -12.0},
    "caps": {"broken": 49.9, "st": 49.9, "risk": 64.9, "dead_fish": 69.9, "no_s": 77.9},
    "zg_v4": {
        "st_cap_enabled": True, "centipede_mode": "cap649", "centipede_threshold": 60,
        "centipede_soft_lo": 40, "centipede_soft_hi": 80, "centipede_soft_max_pen": -15.0,
        "centipede_pstd_10cm": 2.0, "centipede_pstd_20cm": 3.2,
        "dead_fish_mode": "cap699", "dead_fish_atr_max": 2.8, "dead_fish_amp_max": 15.0,
        "dead_fish_max1d_max": 3.5, "dead_fish_turn20_max": 0.80,
        "trap_mode": "f17_locked3d_649", "turn_mode": "turn10d_779",
        "turn_10d_limit": 38.0, "turn_yang3_limit": 38.0,
        "doubled_60d_ratio": 2.0, "doubled_60d_mode": "cap649",
    },
    "v5": {
        "enabled": True, "spec_version": "v5.0-frozen-IS-rev2", "new5_clean_use_base_only": True,
        "mcap_tier_bounds_yi": {"mid_min": 40.0, "large_min": 150.0},
        "normalization_is_params": {
            k: {"type": tp, "sign": sg, "med": md, "scale": sc, "clip": cl}
            for k, tp, sg, md, sc, cl in (
                ("v5_base", "robust_z", 1.0, 51.724419, 11.294937, 2.0), ("f02_wave_gain", "robust_z", -1.0, 27.419348, 23.504078, 2.0),
                ("f02_is_stage2", "binary", 1.0, 0.0, 1.0, 1.0), ("f04_break_qual", "robust_z", 1.0, 1.0, 0.74129, 2.0),
                ("f05_overhang", "robust_z", -1.0, 34.435883, 42.488031, 2.0), ("f06_ignite_mid", "robust_z", 1.0, -0.199334, 8.36576, 2.0),
                ("f07_stop_sweet", "binary", 1.0, 0.0, 1.0, 1.0), ("f09_breath", "robust_z", 1.0, 1.117252, 0.186478, 2.0),
                ("f10_down_clv", "robust_z", 1.0, 0.25048, 0.094058, 2.0), ("f11_bear_exh", "robust_z", 1.0, 0.47, 0.259492, 2.0),
                ("f18_resil", "robust_z", 1.0, 0.044129, 1.118262, 2.0),
            )
        },
        "strategies": {
            k: {"side": sd, "base_weight": bw, **({"base_anchor": anc} if anc is not None else {}), "delta_clip": dc, "ml_sa_bonus": mlb, "factors": fac, "caps": cp}
            for k, sd, bw, anc, dc, mlb, fac, cp in (
                ("B1", "left_pullback", 1.0, None, [-12.0, 12.0], 5.0, {"f05_overhang": 3.5, "f02_wave_gain": 3.0, "f18_resil": 2.0}, {"f17": 64.9, "small_mid_w3": 69.9}),
                ("B2", "right_breakout", 1.0, None, [-12.0, 12.0], 5.0, {"f09_breath": 3.5, "f10_down_clv": 2.5, "f18_resil": 2.5}, {"f17": 64.9, "small_mid_w3": 69.9, "large_top_div": 69.9}),
                ("BRICK", "right_turn", 1.0, None, [-12.0, 12.0], 5.0, {"f02_wave_gain": 3.0, "f04_break_qual": 2.5, "f06_ignite_mid": 2.0}, {"f17": 64.9, "any_w3": 69.9}),
                ("B3", "right_consensus", 1.0, None, [-12.0, 12.0], 5.0, {"f02_is_stage2": 3.0, "f09_breath": 3.0, "f05_overhang": 2.5}, {"f17": 64.9, "small_mid_w3": 69.9, "large_top_div": 69.9}),
                ("NEEDLE", "right_washout", 1.0, None, [-12.0, 12.0], 5.0, {"f02_wave_gain": 3.5, "f05_overhang": 2.5, "f07_stop_sweet": 2.5}, {"small_mid_w3": 64.9, "yaogu": 64.9}),
                ("F14_LEFT", "left_divergence", 0.45, 60.0, [-15.0, 15.0], 0.0, {"f05_overhang": 5.0, "f06_ignite_mid": 3.5, "f11_bear_exh": 2.5}, {"dn_vol_dump": 64.9}),
            )
        },
        "sector_core": {
            "delta_clip": [-12.0, 12.0],
            "factors": {"f05_overhang": 3.5, "f02_is_stage2": 3.0, "f06_ignite_mid": 2.5},
            "pinch": {"tail_penalty": -20.0, "tail_cap": 49.9, "head_penalty": -25.0, "head_cap": 44.9, "hard_red_penalty": -30.0, "hard_red_cap": 39.9},
        },
    },
    "v6": {
        "enabled": True, "spec_version": "v6.1-deep-bt-20261215", "kline_lookback_days": 350,
        "p02_s1_cool_days": 15, "p02_s2_cool_days": 10,
        "sector_p02_enabled": True, "sector_p02_penalty": -20.0, "sector_p02_cap": 44.9,
        "old5_p02_soft_cap_enabled": True, "new5_p02_soft_cap_enabled": True, "new5_p02_soft_cap": 64.9,
        "p14_in_score": False, "p16_in_sector_core": False, "v7_badges_spec": "v7-redteam-p14-p15-parity",
        "badges": {"p05_min": 70.0, "p04_min": 65.0, "p14_min": 80.0, "p15_min": 65.0},
        "ortho_v7": {
            "enabled": True, "shadow_only": True, "spec_version": "ortho-v7-mcap-k1-20-40-40",
            "inner_weights": {"bull_gated": 0.20, "amv_cs_ols20_mcap": 0.40, "calm_v7_mcap": 0.40},
            "mainline_weight": 0.25, "tau_lo": 4.0, "tau_hi": 12.0, "s_bear": 30.0,
            "calm_alpha": 0.45, "mcap_group_min_n": 15, "p02_soft_cap": 64.9,
        },
    },
    "grade_thresholds": {"S": 78.0, "A": 65.0, "B": 50.0, "C": 35.0},
    "grade_cutoffs": [78.0, 65.0, 50.0, 35.0],
    "grade_labels": ["S", "A", "B", "C", "D"],
}

_BALANCED_ZG_PRESET: Dict[str, Any] = {
    "centipede_mode": "pen_lin", "dead_fish_mode": "cap779",
    "trap_mode": "s1_5d_649", "turn_mode": "ty3_779", "doubled_60d_mode": "cap649",
}
_YWL_FN = None


def _load_ywl_fn():
    global _YWL_FN
    if _YWL_FN is not None:
        return _YWL_FN
    ind_path = ROOT / "app" / "lib" / "indicators.py"
    spec = importlib.util.spec_from_file_location("_score_v3_indicators", str(ind_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"无法载入 {ind_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _YWL_FN = getattr(mod, "yellow_white_lines")
    return _YWL_FN


def _deep_merge(dst: Dict[str, Any], src: Dict[str, Any]) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _deep_merge(dst[k], v)
        else:
            dst[k] = v


def load_config(path: Path = CONFIG_PATH) -> Dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw.get("version", 1) >= 3:
                if raw.get("profile") == "balanced" and "zg_v4" not in raw:
                    cfg["zg_v4"].update(_BALANCED_ZG_PRESET)
                _deep_merge(cfg, raw)
        except Exception:
            pass
    return cfg


def _fnum(val: Any) -> float:
    if val is None:
        return np.nan
    try:
        x = float(val)
        return x if np.isfinite(x) else np.nan
    except (TypeError, ValueError):
        return np.nan


def _rank_pct(ser: pd.Series, method: str = "average") -> pd.Series:
    r = ser.rank(method=method)
    return (r - 1.0) / float(max(len(r) - 1, 1)) * 100.0


def _prep_mcap(index: pd.Index, mcap_tier: pd.Series, mcap_valid: Optional[pd.Series]) -> Tuple[pd.Series, pd.Series]:
    mt_raw = pd.to_numeric(mcap_tier.reindex(index), errors="coerce")
    mt_ok = (mcap_valid.reindex(index).fillna(False).astype(bool) & mt_raw.notna()) if mcap_valid is not None else mt_raw.notna()
    return mt_raw.fillna(-1).astype(int), mt_ok


def is_st_name(name: str) -> bool:
    s = str(name or "").strip()
    return bool(s) and (("ST" in s.upper()) or ("退" in s))


def classify_mcap_tier(mcap_yi: Optional[float], bounds: Optional[Dict[str, float]] = None) -> int:
    val = _fnum(mcap_yi)
    if not np.isfinite(val) or val <= 0.0:
        return MCAP_TIER_SMALL
    b = bounds or {}
    if val >= float(b.get("large_min", 150.0)):
        return MCAP_TIER_LARGE_CORE
    return MCAP_TIER_MID_SMALL if val >= float(b.get("mid_min", 40.0)) else MCAP_TIER_SMALL


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)


def log(msg: str) -> None:
    print("[score] %s" % msg, flush=True)


def pct_rank(s: pd.Series) -> pd.Series:
    v = pd.to_numeric(s, errors="coerce")
    n = int(v.notna().sum())
    if n < MIN_XS:
        return pd.Series(np.nan, index=s.index, dtype="float64")
    return (v.rank(method="average", na_option="keep") - 1.0) / float(n - 1) * 100.0


def compute_dim_ywl_bull_gated(
    dim_ywl_trend: Any, bias_w: Any, wave_stage: int,
    tau_lo: float = 4.0, tau_hi: float = 12.0, s_bear: float = 30.0,
) -> float:
    ywl_f = _fnum(dim_ywl_trend)
    if not np.isfinite(ywl_f):
        return np.nan
    yi, ws = int(round(ywl_f)), int(wave_stage) if wave_stage is not None else 0
    s_struct = (100.0 if ws in (1, 2) else 85.0) if yi in (80, 100) else (70.0 if yi == 60 else (65.0 if yi in (35, 55, 75) else (float(s_bear) if yi in (0, 20, 25, 40, 45, 65) else 50.0)))
    bw_f = _fnum(bias_w)
    g_calm = (1.0 - float(np.clip((bw_f - float(tau_lo)) / max(float(tau_hi) - float(tau_lo), 1e-6), 0.0, 1.0))) if np.isfinite(bw_f) else 0.5
    return float(50.0 + g_calm * max(s_struct - 50.0, 0.0) - max(50.0 - s_struct, 0.0))


def compute_cs_ols_neg_resid_pct_rank_by_mcap(
    amv_log20: pd.Series, ret20: pd.Series, valid_mask: pd.Series, mcap_tier: pd.Series,
    min_n: int = 15, mcap_valid: Optional[pd.Series] = None, winsor: bool = True,
) -> pd.Series:
    amv_s = pd.to_numeric(amv_log20, errors="coerce")
    ret_s = pd.to_numeric(ret20, errors="coerce")
    vm = valid_mask.reindex(amv_s.index).fillna(False).astype(bool)
    mt, mt_ok = _prep_mcap(amv_s.index, mcap_tier, mcap_valid)
    m_all = vm & np.isfinite(amv_s) & np.isfinite(ret_s)

    def _fit_rank(mask_g: pd.Series) -> pd.Series:
        x, y = ret_s.loc[mask_g].to_numpy(dtype=np.float64), amv_s.loc[mask_g].to_numpy(dtype=np.float64)
        if winsor and len(x) >= 20:
            x_fit = np.clip(x, *np.percentile(x, [1.0, 99.0]))
            y_fit = np.clip(y, *np.percentile(y, [1.0, 99.0]))
        else:
            x_fit, y_fit = x, y
        xm, ym = float(x_fit.mean()), float(y_fit.mean())
        denom = float(np.sum((x_fit - xm) ** 2))
        b = float(np.sum((x_fit - xm) * (y_fit - ym)) / denom) if denom > 1e-12 else 0.0
        a = ym - b * xm
        return _rank_pct(pd.Series(-(y - (a + b * x)), index=amv_s.index[mask_g], dtype="float64"))

    out = pd.Series(np.nan, index=amv_s.index, dtype="float64")
    if int(m_all.sum()) >= MIN_XS:
        out.loc[m_all] = _fit_rank(m_all)
    for mt_v in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL, MCAP_TIER_LARGE_CORE):
        m = m_all & mt_ok & (mt == mt_v)
        if int(m.sum()) >= int(min_n):
            out.loc[m] = _fit_rank(m)
    return out


def compute_dim_calm_v7_by_mcap(
    dim_pos_calm: pd.Series, delta_bias: pd.Series, valid_mask: pd.Series, mcap_tier: pd.Series,
    alpha: float = 0.45, min_n: int = 15, mcap_valid: Optional[pd.Series] = None,
    rank_method: str = "max", clean_fallback: bool = True,
) -> Tuple[pd.Series, pd.Series]:
    pc = pd.to_numeric(dim_pos_calm, errors="coerce")
    db = pd.to_numeric(delta_bias.reindex(pc.index), errors="coerce").fillna(0.0)
    vm = valid_mask.reindex(pc.index).fillna(False).astype(bool)
    mt, mt_ok = _prep_mcap(pc.index, mcap_tier, mcap_valid)
    m_fin = vm & np.isfinite(pc)
    calm_raw = pd.Series(
        np.where(m_fin, np.clip(float(alpha) * pc + (1.0 - float(alpha)) * (100.0 + (100.0 / 12.0) * db), 0.0, 100.0), np.nan),
        index=pc.index, dtype="float64",
    )
    if clean_fallback and int(m_fin.sum()) >= MIN_XS:
        out = pd.Series(np.nan, index=pc.index, dtype="float64")
        out.loc[m_fin] = _rank_pct(calm_raw.loc[m_fin], rank_method)
    else:
        out = calm_raw.copy()
    for mt_v in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL, MCAP_TIER_LARGE_CORE):
        m = m_fin & mt_ok & (mt == mt_v)
        if int(m.sum()) >= int(min_n):
            out.loc[m] = _rank_pct(calm_raw.loc[m], rank_method)
    return calm_raw, out


def ts_code_of(code6: str) -> str:
    c = code6.strip()
    return c + (".SH" if c.startswith(("60", "68")) else (".SZ" if c.startswith(("00", "30")) else ".BJ"))


def is_hs_a_code6(code6: str) -> bool:
    c = str(code6 or "").strip()
    return len(c) == 6 and c.isdigit() and c.startswith(("60", "68", "00", "30"))


def is_20cm_code(code6: str) -> bool:
    return str(code6 or "").strip().split(".")[0].startswith(("30", "68"))


def latest_amv_date() -> str:
    if ASOF_OVERRIDE:
        return ASOF_OVERRIDE
    conn = ro(DB_AMV)
    try:
        d = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()[0]
    finally:
        conn.close()
    return d or datetime.now().strftime("%Y-%m-%d")


def load_name_map() -> Dict[str, str]:
    try:
        names = (json.loads(STOCK_NAMES_JSON.read_text(encoding="utf-8"))).get("names") or {}
        return {k: v for k, v in names.items() if v}
    except (OSError, ValueError):
        return {}


def load_universe() -> pd.DataFrame:
    conn = ro(DB_THS)
    try:
        rows = conn.execute(
            "SELECT m.stock, b.code, b.name FROM board_member m "
            "JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 ORDER BY m.stock"
        ).fetchall()
    finally:
        conn.close()
    df = pd.DataFrame(rows, columns=["code6", "sector_code", "sector_name"]).drop_duplicates("code6")
    df = df[df["code6"].map(is_hs_a_code6)].reset_index(drop=True)
    df["ts_code"] = df["code6"].map(ts_code_of)
    return df


def load_mainline_doc() -> Dict[str, Any]:
    for p, ver in ((MAINLINE_V3_JSON, "v3"), (MAINLINE_JSON, "v2")):
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and (doc.get("stock_summary") or doc.get("by_code")):
                doc["_loaded_ver"], doc["_loaded_path"] = ver, str(p)
                return doc
        except Exception as e:  # noqa: BLE001
            log("⚠ 读取主线产物失败(%s)：%r" % (p, e))
    log("⚠ 找不到主线产物 v3/v2，主线维度将填中性 50")
    return {}


def compute_mainline_dim(uni: pd.DataFrame, ml_doc: Dict[str, Any]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    codes = uni["code6"].tolist()
    ssum, by_code = ml_doc.get("stock_summary") or {}, ml_doc.get("by_code") or {}
    ml_ver = str(ml_doc.get("_loaded_ver") or "v2")
    all_ms = pd.Series({c: (v.get("mainline_score") if v.get("mainline_score") is not None else np.nan) for c, v in by_code.items()})
    all_ms_pct = pct_rank(all_ms).to_dict() if len(all_ms) >= MIN_XS else {}

    c_boards_by_stock: Dict[str, List[Tuple[str, str, int, str]]] = {}
    tot_boards_by_stock: Dict[str, int] = {}
    for bcode, binfo in by_code.items():
        mems = binfo.get("members") or binfo.get("stocks") or [] if isinstance(binfo, dict) else []
        if not isinstance(mems, list):
            continue
        b_grade_i = str(binfo.get("grade") or "").upper()
        b_name_i, b_lv_i = str(binfo.get("name") or bcode), str(binfo.get("level") or "").upper()
        n_mem_i = int(binfo.get("n_members") or len(mems) or 0)
        for m in mems:
            mc6 = str(m).split(".")[0].strip()
            if not mc6:
                continue
            tot_boards_by_stock[mc6] = tot_boards_by_stock.get(mc6, 0) + 1
            if b_grade_i == "C":
                c_boards_by_stock.setdefault(mc6, []).append((bcode, b_name_i, n_mem_i, b_lv_i))

    rows = []
    for code6, sec_code in zip(codes, uni["sector_code"]):
        st = ssum.get(code6) or {}
        b_code = st.get("best_ml_code") or sec_code
        sec_info, p_info = by_code.get(b_code) or by_code.get(sec_code) or {}, by_code.get(sec_code) or {}
        p_grade = str(st.get("primary_grade") or p_info.get("grade") or "D").upper()
        b_grade = str(st.get("best_ml_grade") or p_grade).upper()
        b_state = st.get("best_ml_state") or p_info.get("state") or "NON_MAINLINE"
        ms_val = float(sec_info["mainline_score"]) if sec_info.get("mainline_score") is not None else 40.0
        pct_v = all_ms_pct.get(b_code, np.nan)
        d_pct = float(pct_v) if np.isfinite(pct_v) else 45.0

        if not ml_doc:
            dim_ml = np.nan
        elif b_grade == "S":
            dim_ml = min(100.0, (80.0 if b_state == "BENIGN_PULLBACK" else 88.0) + 0.12 * ms_val)
        elif b_grade == "A":
            dim_ml = min(94.0, (76.0 if b_state == "BENIGN_PULLBACK" else 80.0) + 0.12 * ms_val)
        elif b_grade == "B":
            dim_ml = min(72.0, 56.0 + 0.15 * ms_val)
        elif b_grade == "C":
            dim_ml = max(5.0, min(22.0, 8.0 + 0.12 * ms_val))
        else:
            dim_ml = min(56.0, 34.0 + 0.22 * d_pct)
        if p_grade == "C" and b_grade not in ("S", "A") and np.isfinite(dim_ml):
            dim_ml = min(dim_ml, 24.0)
        c_list = c_boards_by_stock.get(code6) or []
        broken_c_names: List[str] = [str(st.get("primary_sector_name") or p_info.get("name") or sec_code)] if p_grade == "C" else []
        focused_c_hit = False
        for _bc, bnm, nmem, blv in c_list:
            if bnm not in broken_c_names:
                broken_c_names.append(bnm)
            if blv not in ("L2", "IND2", "INDUSTRY_L2") and 0 < nmem < 150:
                focused_c_hit = True
        frac_c = len(c_list) / float(max(tot_boards_by_stock.get(code6, 0), 1))
        if bool(st.get("any_broken_c")) and not broken_c_names:
            for bc_raw in (st.get("broken_c_codes") or []):
                bi = by_code.get(bc_raw) or {}
                bnm = str(bi.get("name") or bc_raw)
                if bnm not in broken_c_names:
                    broken_c_names.append(bnm)
                if 0 < int(bi.get("n_members") or 0) < 150:
                    focused_c_hit = True
        broken_primary = (p_grade == "C")
        rows.append({
            "code6": code6, "dim_mainline": round(float(dim_ml), 2) if np.isfinite(dim_ml) else np.nan,
            "mainline_grade": b_grade, "mainline_state": b_state, "mainline_label": st.get("best_ml_label") or "",
            "best_ml_code": b_code, "primary_grade": p_grade, "broken_cap": broken_primary, "broken_primary": broken_primary,
            "broken_concept_soft": (not broken_primary) and (focused_c_hit or frac_c >= 0.50) and (b_grade not in ("S", "A", "B")),
            "broken_c_names": broken_c_names[:4], "mainline_ver": ml_ver,
            "role_label": st.get("role_label") or "", "days_in_pool": float(sec_info.get("days_in_pool") or 0.0),
        })
    ml_meta = ml_doc.get("meta") or {}
    return pd.DataFrame(rows).set_index("code6"), {"asof": ml_meta.get("asof"), "amv_regime": (ml_meta.get("amv_regime") or {}).get("state"), "n_ssum": len(ssum), "ver": ml_ver}


def _query_board_flow(asof: str, limit: int, ordered: bool = False) -> List[Tuple[Any, Any, Any]]:
    c_amv = ro(DB_AMV)
    try:
        dates = [r[0] for r in c_amv.execute("SELECT date FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT ?", (asof, int(limit)))]
        if not dates:
            return []
        sql = "SELECT board_code, date, pct FROM board_flow WHERE date >= ? AND date <= ?"
        if ordered:
            sql += " ORDER BY board_code, date"
        return c_amv.execute(sql, (dates[-1], dates[0])).fetchall()
    finally:
        c_amv.close()


def load_board_10d_returns(asof: str) -> Tuple[Dict[str, float], float]:
    by_b: Dict[str, List[float]] = {}
    for bc, _d, p in _query_board_flow(asof, 10, ordered=True):
        pf = _fnum(p)
        if np.isfinite(pf):
            by_b.setdefault(str(bc), []).append(pf)
    ret10: Dict[str, float] = {}
    for bc, ps in by_b.items():
        if len(ps) >= 5:
            acc = 1.0
            for p in ps:
                acc *= (1.0 + p / 100.0)
            ret10[bc] = (acc - 1.0) * 100.0
    return ret10, ret10.get("ALL", 0.0)


def load_board_daily_pct_20d(asof: str, lookback: int = 25) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    for bc, dt, p in _query_board_flow(asof, lookback):
        pf = _fnum(p)
        if np.isfinite(pf):
            out.setdefault(str(bc), {})[str(dt)] = pf
    return out


def _compute_causal_n_structure(h: np.ndarray, l: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    n = len(h)
    nh, nl = np.full(n, np.nan, dtype=np.float64), np.full(n, np.nan, dtype=np.float64)
    cur_nh = cur_nl = np.nan
    for k in range(4, n):
        m = k - 2
        if h[m] > h[m - 1] and h[m] > h[m + 1] and h[m] >= h[m - 2] and h[m] >= h[m + 2]:
            cur_nh = float(h[m])
        if l[m] < l[m - 1] and l[m] < l[m + 1] and l[m] <= l[m - 2] and l[m] <= l[m + 2]:
            cur_nl = float(l[m])
        nh[k], nl[k] = cur_nh, cur_nl
    return nh, nl


def _tdx_sma_1d(arr: np.ndarray, period: int, weight: int = 1) -> np.ndarray:
    out = np.full(len(arr), np.nan, dtype=np.float64)
    cur, alpha = np.nan, float(weight) / float(period)
    beta = 1.0 - alpha
    for k, xk in enumerate(arr):
        xf = float(xk)
        if np.isfinite(xf):
            cur = xf if not np.isfinite(cur) else (alpha * xf + beta * cur)
            out[k] = cur
    return out


def _rolling_extrema(arr: np.ndarray, win: int, is_max: bool) -> np.ndarray:
    n = len(arr)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    w = min(int(win), n)
    safe = np.where(np.isfinite(arr), arr, -np.inf if is_max else np.inf)
    out = np.empty(n, dtype=np.float64)
    out[: w - 1] = (np.maximum if is_max else np.minimum).accumulate(safe[: w - 1])
    if n >= w:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w)
        out[w - 1 :] = sw.max(axis=1) if is_max else sw.min(axis=1)
    return np.where(np.isfinite(out), out, np.nan)


def _rolling_max_1d(arr: np.ndarray, win: int) -> np.ndarray:
    return _rolling_extrema(arr, win, True)


def _rolling_min_1d(arr: np.ndarray, win: int) -> np.ndarray:
    return _rolling_extrema(arr, win, False)


def _lag(arr: np.ndarray, k: int, fill: Any = np.nan) -> np.ndarray:
    out = np.full(len(arr), fill, dtype=arr.dtype if isinstance(fill, (bool, np.bool_)) else np.float64)
    if len(arr) > k:
        out[k:] = arr[:-k]
    return out


def _compute_p01_healthy_waves_last(h: np.ndarray, l: np.ndarray, v: np.ndarray, lt: np.ndarray) -> int:
    n = len(h)
    if n < 5:
        return 0
    v_cs = np.cumsum(np.where(np.isfinite(v), v, 0.0))
    piv_type, piv_k, piv_px = 0, -1, np.nan
    pend_up_valid = False
    pend_up_low = pend_up_high = pend_up_avgv = pend_up_peakv = np.nan
    w_end_k, w_healthy = [-999] * 4, [False] * 4

    for k in range(4, n):
        m = k - 2
        hm, lm = float(h[m]), float(l[m])
        tc = np.isfinite(hm) and hm >= h[m - 2] and hm >= h[m - 1] and hm >= h[m + 1] and hm >= h[m + 2] and (hm > h[m - 1] or hm > h[m + 1])
        bc = np.isfinite(lm) and lm <= l[m - 2] and lm <= l[m - 1] and lm <= l[m + 1] and lm <= l[m + 2] and (lm < l[m - 1] or lm < l[m + 1])
        if tc and bc:
            continue
        if bc:
            if piv_type == 0:
                piv_type, piv_k, piv_px = 1, m, lm
            elif piv_type == 1 and lm < piv_px:
                piv_k, piv_px = m, lm
            elif piv_type == 2 and (m - piv_k) >= 2:
                avg_dn = float(v_cs[m] - v_cs[piv_k]) / max(m - piv_k, 1)
                min_dn = float(np.fmin(v[m], np.fmin(v[m + 1], v[k])))
                ltm = float(lt[m]) if np.isfinite(lt[m]) else np.nan
                no_break_lt = (not np.isfinite(ltm)) or (lm >= ltm * 0.98)
                if pend_up_valid:
                    vr = (pend_up_avgv / avg_dn) if avg_dn > 1e-6 else 1.0
                    shrink = np.isfinite(pend_up_peakv) and pend_up_peakv > 1e-6 and (min_dn <= 0.45 * pend_up_peakv)
                    healthy = bool(((vr >= 1.15) or shrink) and (lm >= pend_up_low * 0.99) and no_break_lt)
                    w_end_k, w_healthy = [m] + w_end_k[:3], [healthy] + w_healthy[:3]
                    pend_up_valid = False
                piv_type, piv_k, piv_px = 1, m, lm
        if tc:
            if piv_type == 0:
                piv_type, piv_k, piv_px = 2, m, hm
            elif piv_type == 2 and hm > piv_px:
                piv_k, piv_px = m, hm
                if np.isfinite(pend_up_high):
                    pend_up_high = max(pend_up_high, hm)
            elif piv_type == 1 and (m - piv_k) >= 2:
                avg_up = float(v_cs[m] - v_cs[piv_k]) / max(m - piv_k, 1)
                pend_up_valid, pend_up_low, pend_up_high = True, piv_px, hm
                pend_up_avgv, pend_up_peakv = avg_up, float(np.fmax(v[m], np.fmax(v[m - 1], avg_up * 1.5)))
                piv_type, piv_k, piv_px = 2, m, hm
    return sum(1 for ek, ok in zip(w_end_k, w_healthy) if ok and ((n - 1) - ek) <= 90)


def fast_cyq_250(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray,
    turn_frac: np.ndarray, bins: int = 64, decay: float = 1.0,
) -> Dict[str, Any]:
    empty = {"poc": np.nan, "winner": np.nan, "over_15": np.nan, "over_peak": np.nan, "sup_peak": np.nan}
    n = len(c)
    if n < 15 or not np.isfinite(c[-1]) or c[-1] <= 0:
        return empty
    fe = 1.0 - np.exp(-decay * np.clip(np.where(np.isfinite(turn_frac), turn_frac, 0.0), 0.0, 1.0))
    surv = np.ones(n, dtype=np.float64)
    if n >= 2:
        surv[:-1] = np.cumprod((1.0 - fe)[1:][::-1])[::-1]
    start = 0
    if n > 60:
        below = np.where(surv[: n - 60] < 0.005)[0]
        if len(below):
            start = int(below[-1]) + 1
    w = fe[start:] * surv[start:]
    w_sum = float(w.sum())
    if w_sum <= 1e-12:
        return empty
    w /= w_sum

    o_s, h_s, l_s, c_s = o[start:], h[start:], l[start:], c[start:]
    p_min, p_max = float(np.nanmin(l_s)), float(np.nanmax(h_s))
    if not (np.isfinite(p_min) and np.isfinite(p_max)) or p_max <= p_min * 1.001:
        return {"poc": float(c[-1]), "winner": 0.5, "over_15": 0.0, "over_peak": np.nan, "sup_peak": np.nan}

    edges = np.linspace(p_min, p_max, bins + 1)
    centers, step = 0.5 * (edges[:-1] + edges[1:]), (p_max - p_min) / bins
    avg_p = 0.25 * (o_s + h_s + l_s + c_s)
    hi, lo = np.maximum(h_s, l_s + step * 0.5), l_s
    b_lo = np.minimum(o_s, c_s)
    b_hi = np.maximum(np.maximum(o_s, c_s), b_lo + step * 0.5)
    P = centers[None, :]
    ls, rs = np.maximum(avg_p - lo, step * 0.5)[:, None], np.maximum(hi - avg_p, step * 0.5)[:, None]
    near_idx = np.clip(np.where(np.isfinite(avg_p), (avg_p - p_min) / step, 0.0).astype(np.int64), 0, bins - 1)

    def _norm_rows(mat: np.ndarray) -> np.ndarray:
        s = mat.sum(axis=1, keepdims=True)
        z = s[:, 0] <= 1e-12
        if np.any(z):
            mat[z, near_idx[z]] = 1.0
            s = mat.sum(axis=1, keepdims=True)
        return mat / np.maximum(s, 1e-12)

    tri = _norm_rows(np.where(
        (P >= lo[:, None]) & (P <= avg_p[:, None]), (P - lo[:, None]) / ls,
        np.where((P > avg_p[:, None]) & (P <= hi[:, None]), (hi[:, None] - P) / rs, 0.0),
    ))
    body = _norm_rows(((P >= b_lo[:, None]) & (P <= b_hi[:, None])).astype(np.float64))
    dist = w @ (0.65 * tri + 0.35 * body)
    sm = dist.copy()
    sm[1:-1] = 0.22 * dist[:-2] + 0.56 * dist[1:-1] + 0.22 * dist[2:]
    sm[0], sm[-1] = 0.78 * dist[0] + 0.22 * dist[1], 0.22 * dist[-2] + 0.78 * dist[-1]
    sm /= max(float(sm.sum()), 1e-12)

    c_now = float(c[-1])
    poc, winner = float(centers[int(np.argmax(sm))]), float(sm[centers <= c_now].sum())
    over_15 = float(sm[(centers > c_now) & (centers <= c_now * 1.15)].sum())
    over_peak = sup_peak = np.nan
    is_pk = (sm[2:-2] >= sm[1:-3]) & (sm[2:-2] >= sm[3:-1]) & (sm[2:-2] >= sm[:-4]) & (sm[2:-2] >= sm[4:]) & (sm[2:-2] > 0.015)
    for k in np.where(is_pk)[0] + 2:
        pk_p = float(centers[k])
        bm = float(sm[(centers >= pk_p * 0.975) & (centers <= pk_p * 1.025)].sum())
        if bm >= 0.12:
            if pk_p > c_now * 1.005 and (over_15 >= 0.20 or bm >= 0.15) and (not np.isfinite(over_peak) or pk_p < over_peak):
                over_peak = pk_p
            elif pk_p < c_now * 0.995 and bm >= 0.15 and (not np.isfinite(sup_peak) or pk_p > sup_peak):
                sup_peak = pk_p
    return {"poc": poc, "winner": winner, "over_15": over_15, "over_peak": over_peak, "sup_peak": sup_peak}


def compute_sr250_and_flip(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray,
    turn_frac: np.ndarray, ma20_turn_prev: np.ndarray,
    st_now: float, lt_now: float, lt_t5: float, nl_now: float, nh_now: float,
    atr20_pct: float, is_20cm: bool, trap_veto: bool,
    cyq_bins: int = 64, rr_min: float = 1.0, win_min: float = 0.50,
) -> Dict[str, Any]:
    n, c_now = len(c), (float(c[-1]) if len(c) else np.nan)
    atr = (atr20_pct / 100.0) if (np.isfinite(atr20_pct) and atr20_pct > 0) else 0.04
    cyq = fast_cyq_250(o, h, l, c, turn_frac, bins=cyq_bins)
    win_v, ov15_v, poc_v, cyq_over_p, cyq_sup_p = cyq["winner"], cyq["over_15"], cyq["poc"], cyq["over_peak"], cyq["sup_peak"]
    s0, prom_thr = max(0, n - 250), max(0.05, 1.2 * atr)
    pk_list: List[Tuple[float, int]] = [
        (float(h[m]), m) for m in range(max(s0 + 5, 5), max(s0 + 5, n - 5))
        if np.isfinite(h[m]) and h[m] > 0 and float(h[m]) >= float(np.nanmax(h[m - 5 : m + 6])) - 1e-6 and (float(h[m]) - float(np.nanmin(l[m - 5 : m + 6]))) / float(h[m]) >= prom_thr
    ]
    if n - 3 > s0 and np.any(np.isfinite(h[s0 : n - 2])):
        pk_list.append((float(np.nanmax(h[s0 : n - 2])), s0 + int(np.nanargmax(h[s0 : n - 2]))))
    clust_tol, zones = max(0.025, 0.5 * atr), []
    for pv, pm in sorted(pk_list, key=lambda x: x[0]):
        if zones and abs(pv - zones[-1][0]) / max(zones[-1][0], 1e-6) <= clust_tol:
            zones[-1] = (max(zones[-1][0], pv), max(zones[-1][1], pm))
        else:
            zones.append((pv, pm))
    npeak_over = min((pv for pv, _ in zones if pv > c_now * 1.005), default=np.nan)
    over_cands = [(v, s) for v, s in ((lt_now, "yellow"), (npeak_over, "npeak250"), (cyq_over_p, "cyq_peak")) if np.isfinite(v) and v > c_now]
    best_over, over_src = min(over_cands, key=lambda x: x[0]) if over_cands else (np.nan, "")
    d_overhead = ((best_over - c_now) / c_now) if (np.isfinite(best_over) and c_now > 0) else 0.50
    heavy_wall = bool(np.isfinite(win_v) and np.isfinite(ov15_v) and (win_v < 0.45) and (ov15_v >= 0.35))
    brk_m, hold_tol, hi_band = (0.015, 0.020, 1.10) if is_20cm else (0.010, 0.015, 1.08)
    flip_hold, flipped_sup = False, np.nan
    above_lt = bool(np.isfinite(lt_now) and np.isfinite(c_now) and c_now >= lt_now)
    lt_not_fall = bool(np.isfinite(lt_now) and np.isfinite(lt_t5) and lt_now >= 0.995 * lt_t5)
    if above_lt and n >= 10:
        cand_R = [(pv, pm) for pv, pm in zones if pv * 0.995 <= c_now <= pv * hi_band]
        if np.isfinite(cyq_sup_p) and np.isfinite(win_v) and win_v >= 0.65 and cyq_sup_p * 0.995 <= c_now <= cyq_sup_p * hi_band and np.any(c[max(0, n - 31) : max(1, n - 2)] < 0.985 * cyq_sup_p):
            cand_R.append((cyq_sup_p, max(0, n - 31)))
        for R, zm in cand_R:
            for k in range(n - 2, max(zm + 5, n - 26, 1) - 1, -1):
                hk, lk, ok, ck = float(h[k]), float(l[k]), float(o[k]), float(c[k])
                usr_k = (hk - max(ok, ck)) / max(hk - lk, 1e-6) if hk > lk else 0.0
                if not (float(c[k - 1]) <= 1.01 * R and ck > R * (1.0 + brk_m) and ck > ok and usr_k < 0.38):
                    continue
                mtk, tk = (float(ma20_turn_prev[k]) if np.isfinite(ma20_turn_prev[k]) else np.nan), (float(turn_frac[k]) if np.isfinite(turn_frac[k]) else 0.0)
                if not ((np.isfinite(mtk) and mtk > 0 and tk >= 1.30 * mtk) or ((k + 1 < n) and (float(c[k + 1]) > R * (1.0 + brk_m)))) or len(c[k + 1 :]) == 0 or float(np.nanmin(c[k + 1 :])) < R * (1.0 - hold_tol):
                    continue
                if float(np.nanmin(l[max(k + 1, n - 5) :])) > R * (1.0 + max(0.025, 0.55 * atr)):
                    continue
                t_now = float(turn_frac[-1]) if np.isfinite(turn_frac[-1]) else 0.0
                t_prev = float(turn_frac[-2]) if (n >= 2 and np.isfinite(turn_frac[-2])) else t_now
                if tk <= 0 or (t_now if (n - 1 == k + 1) else min(t_now, 0.5 * (t_now + t_prev))) <= 0.85 * tk:
                    if not np.isfinite(flipped_sup) or R > flipped_sup:
                        flipped_sup, flip_hold = R, True
                    break
    bull_ma = bool(above_lt and np.isfinite(st_now) and (st_now > lt_now) and lt_not_fall)
    sup_cands = [
        (val, is_fy) for cond, val, is_fy in (
            (flip_hold and np.isfinite(flipped_sup), flipped_sup, True), (bull_ma and np.isfinite(st_now) and st_now < c_now, st_now, False),
            (bull_ma and np.isfinite(lt_now) and lt_now <= c_now, lt_now, True), (above_lt and np.isfinite(cyq_sup_p) and cyq_sup_p < c_now and np.isfinite(win_v) and win_v >= 0.55, cyq_sup_p, False),
            (bull_ma and np.isfinite(nl_now) and nl_now < c_now, nl_now, False),
        ) if cond
    ]
    f07_v61 = False
    if sup_cands and above_lt and (not heavy_wall) and (not trap_veto) and np.isfinite(win_v) and win_v >= win_min:
        best_sup, is_fy = (flipped_sup, True) if (flip_hold and np.isfinite(flipped_sup)) else max(sup_cands, key=lambda x: x[0])
        s_dist = (c_now - best_sup) / c_now
        f07_v61 = bool((-0.005 if is_fy else max(0.01, 0.30 * atr)) <= s_dist <= min(0.10 if is_20cm else 0.08, 1.8 * atr) and d_overhead >= max(0.06, rr_min * max(max(s_dist, 0.0), 0.035 if is_20cm else 0.025)))
    fake_brk_5d = bool(np.isfinite(nh_now) and nh_now > 0 and any(float(h[kk]) > 1.005 * nh_now and float(c[kk]) < nh_now for kk in range(max(0, n - 5), n)))
    target_r, coil_lo_m = (npeak_over if np.isfinite(npeak_over) else nh_now), (0.93 if is_20cm else 0.95)
    coil_ok = bool(np.isfinite(target_r) and target_r > 0 and (coil_lo_m * target_r <= c_now <= 1.03 * target_r) and sum(1 for kk in range(max(0, n - 5), n) if np.isfinite(ma20_turn_prev[kk]) and np.isfinite(turn_frac[kk]) and float(turn_frac[kk]) < float(ma20_turn_prev[kk]) and (coil_lo_m * target_r <= float(c[kk]) <= 1.03 * target_r)) >= 2)
    f04_v61 = bool(above_lt and lt_not_fall and (not heavy_wall) and (not trap_veto) and (not fake_brk_5d) and (flip_hold or coil_ok))

    return {
        "cyq_winner": round(float(win_v), 4) if np.isfinite(win_v) else np.nan,
        "cyq_poc": round(float(poc_v), 2) if np.isfinite(poc_v) else np.nan,
        "cyq_overhang_15": round(float(ov15_v), 4) if np.isfinite(ov15_v) else np.nan,
        "sr250_d_overhead": round(float(d_overhead), 4) if np.isfinite(d_overhead) else np.nan,
        "sr250_overhead_src": over_src,
        "support_flip_hold": bool(flip_hold),
        "flipped_support": round(float(flipped_sup), 2) if np.isfinite(flipped_sup) else np.nan,
        "f07_stop_sweet_v61": f07_v61,
        "f04_break_qual_v61": f04_v61,
        "is_short_hist": bool(n < 250),
    }


_V3_FALSE_KEYS = (
    "above_ma20", "m2b_bias18", "m3a_highpos", "f4c_stall3d", "m4_ywl_pullback",
    "s1_near_resist", "s2_valid_breakout", "s3_breakout_pullback", "v1_unreclaimed",
    "is_dead_fish", "is_centipede", "is_34_yin_trap", "is_34_yin_trap_3d",
    "is_s1_top_bear_3d", "is_s1_top_bear_5d", "f07_stop_sweet", "f14_macd_bot_div",
    "f15_macd_top_div_3d", "f16_dn_vol_dump", "f17_prev_is_breakout",
    "f17_34_yin_locked", "f17_34_yin_locked_3d", "f20_yaogu_ashar", "f20_mild_footprint",
    "p02_s1_giant_yin", "p02_s2_subpeak_yin", "p02_s2_cool_10d", "p02_s3_step_down",
    "p02_s4_double_top_yin", "p02_s5_top_green_fat", "p02_s1_cool_20d", "p02_hard_red",
    "p03_has_down_keyk_20d", "p03_pit_rim_hold",
)
_V3_NAN_KEYS = (
    "st_t1", "lt_t1", "dim_ywl_trend", "dim_ywl_bull_gated", "bias_w", "bias_atr_w",
    "ret_5d", "ret_10d", "ret_20d", "ret_60d", "atr20_pct", "amp20_pct", "max1d_ret_20d",
    "turn20_mean", "turn_10d", "llv60_ratio", "mcap_yi", "f02_wave_gain_pct",
    "f04_break_quality", "f05_overhang_turn", "f06_ignite_dist_mid", "f07_room_to_nh",
    "f09_breath_ratio", "f10_down_clv_10d", "f11_bear_exhaust", "f18_sec_beat_resilience",
    "f03_er20", "p04_smoothness", "p05_b1_peak_shrink_doji", "p05_shrink_ratio",
    "p14_brick_health", "p15_needle_slope_wash",
)
_V3_ZERO_KEYS = (
    "centipede_score", "mcap_tier", "f02_wave_stage", "f02_wave_step",
    "f18_sec_beat_days", "f20_max_consec_30d", "f20_big_yang_30d",
    "p02_s1_cool_rem", "p13_brick_pattern_type",
)


def compute_single_stock_v3_features(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray,
    ywl_fn=None, fsh: Optional[np.ndarray] = None, c_raw: Optional[np.ndarray] = None,
    dates: Optional[Sequence[str]] = None, sec_pct_by_date: Optional[Dict[str, float]] = None,
    code6: str = "", p02_cool_days: int = 15, p02_s2_cool_days: int = 10,
    centipede_pstd_10cm: float = 2.0, centipede_pstd_20cm: float = 3.2,
    amt: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """计算单只股票在末日 t 的全部严格因果 v3/v4/v5/v6 特征（向后兼容 5/6 参调用）。"""
    n = len(c)
    rec: Dict[str, Any] = {
        "valid_bars": n >= MIN_BARS, "close": float(c[-1]) if n else np.nan,
        "turn_ok_38": True, "turn_yang3_30d": 0.0, "turn_yang3_ok": True, "not_doubled_60d": True,
        "f06_ignite_hold_open": -1, "p02_days_since_s1": -1, "p02_s1_trigger_date": "",
        **{k: False for k in _V3_FALSE_KEYS}, **{k: np.nan for k in _V3_NAN_KEYS}, **{k: 0 for k in _V3_ZERO_KEYS},
    }
    if n < MIN_BARS:
        return rec
    ywl_fn = ywl_fn or _load_ywl_fn()
    c_now = float(c[-1])
    rec["above_ma20"] = bool(c_now > float(np.mean(c[-20:])))
    for k_d, lag in (("ret_5d", 6), ("ret_10d", 11), ("ret_20d", 21), ("ret_60d", 61)):
        if n >= lag and c[-lag] > 0:
            rec[k_d] = float((c_now / float(c[-lag]) - 1.0) * 100.0)
    yellow_raw, white_raw = ywl_fn(c.tolist())
    yellow = np.array([np.nan if x is None else float(x) for x in yellow_raw], dtype=np.float64)
    white = np.array([np.nan if x is None else float(x) for x in white_raw], dtype=np.float64)
    st_now, lt_now = float(white[-1]), float(yellow[-1])
    rec["st_t1"], rec["lt_t1"] = st_now, lt_now
    c_prev = _lag(c, 1)
    tr = np.where(np.isfinite(c_prev), np.maximum(h - l, np.maximum(np.abs(h - c_prev), np.abs(l - c_prev))), h - l)
    atr20 = float(np.mean(tr[-20:]))
    if np.isfinite(st_now) and st_now > 0:
        bw = (c_now - st_now) / st_now * 100.0
        rec["bias_w"], rec["m2b_bias18"] = bw, bool(bw > 18.0)
        if np.isfinite(atr20) and atr20 > 1e-8:
            rec["bias_atr_w"] = (c_now - st_now) / atr20
    if n >= 6 and np.isfinite(lt_now) and np.isfinite(yellow[-6]) and np.isfinite(st_now) and np.isfinite(white[-6]):
        rec["dim_ywl_trend"] = 35.0 * (st_now > lt_now) + 25.0 * (c_now >= lt_now) + 20.0 * (lt_now >= yellow[-6]) + 20.0 * (st_now >= white[-6])
        rec["m4_ywl_pullback"] = bool(st_now > lt_now and lt_now >= yellow[-6] and np.isfinite(rec["bias_w"]) and -3.0 <= rec["bias_w"] <= 3.0 and c_now >= 0.98 * lt_now)
    else:
        rec["is_short_ipo"] = True
        if n >= 60 and np.isfinite(st_now) and np.isfinite(white[-6]):
            ma57_now = float(np.mean(c[-57:]))
            ma57_t5 = float(np.mean(c[-62:-5])) if n >= 62 else ma57_now
            rec["dim_ywl_trend"] = 35.0 * (st_now > ma57_now) + 25.0 * (c_now >= ma57_now) + 20.0 * (ma57_now >= ma57_t5) + 20.0 * (st_now >= white[-6])
    hi120 = float(np.max(h[-120:]))
    dist120 = ((hi120 / c_now - 1.0) * 100.0) if (hi120 > 0 and c_now > 0) else 999.0
    rec["m3a_highpos"] = bool(dist120 < 10.0 and (rec["ret_20d"] if np.isfinite(rec["ret_20d"]) else 0.0) > 50.0)

    is_20cm_stk = str(code6).startswith(("300", "301", "688", "689"))
    tr_pct = np.where(np.isfinite(c_prev) & (c_prev > 0), tr / c_prev * 100.0, np.nan)
    r1 = np.where(np.isfinite(c_prev) & (c_prev > 0), (c / c_prev - 1.0) * 100.0, np.nan)
    fsh_arr = np.asarray(fsh, dtype=np.float64) if (fsh is not None and len(fsh) == n) else None
    turn_p = np.where(np.isfinite(v) & np.isfinite(fsh_arr) & (fsh_arr > 0), v / fsh_arr * 100.0, np.nan) if fsh_arr is not None else np.full(n, np.nan, dtype=np.float64)
    v_eff = np.where(np.isfinite(turn_p) & (turn_p >= 0), turn_p, np.nan) if np.sum(np.isfinite(turn_p[-25:])) >= 15 else np.where(np.isfinite(v) & (v >= 0), v, np.nan)
    v_clean = np.where(np.isfinite(v_eff), v_eff, 0.0)
    cs_v, idx_a = np.concatenate([[0.0], np.cumsum(v_clean)]), np.arange(n)
    lo5, lo10, lo20 = np.maximum(0, idx_a - 4), np.maximum(0, idx_a - 9), np.maximum(0, idx_a - 19)
    ma5_v = (cs_v[idx_a + 1] - cs_v[lo5]) / np.maximum(1, idx_a - lo5 + 1)
    ma20_v = (cs_v[idx_a + 1] - cs_v[lo20]) / np.maximum(1, idx_a - lo20 + 1)
    ma20_v_prev = _lag(ma20_v, 1)

    for k in range(max(20, n - 3), n):
        hh60_k, ll60_k = float(np.max(h[max(0, k - 59) : k + 1])), float(np.min(l[max(0, k - 59) : k + 1]))
        p60_k = ((c[k] - ll60_k) / (hh60_k - ll60_k) * 100.0) if (hh60_k > ll60_k) else 0.0
        r20_k = ((c[k] / c[k - 20] - 1.0) * 100.0) if (k >= 20 and c[k - 20] > 0) else 0.0
        avg20_v, ret1_k, rng_k = float(np.mean(v[k - 20 : k])), (c[k] / c[k - 1] - 1.0) if (k >= 1 and c[k - 1] > 0) else 0.0, float(h[k] - l[k])
        vr20_k = (float(v[k]) / avg20_v) if avg20_v > 0 else 0.0
        usr_k = ((float(h[k]) - max(float(o[k]), float(c[k]))) / rng_k) if rng_k > 1e-8 else 0.0
        clv_k = ((2.0 * float(c[k]) - float(h[k]) - float(l[k])) / rng_k) if rng_k > 1e-8 else 0.0
        if (p60_k >= 70.0 or r20_k >= 20.0) and vr20_k >= 2.0 and ((usr_k >= 0.45 and ret1_k < 0.04) or (ret1_k <= 0.01 and clv_k <= -0.40)) and c_now < float(h[k]):
            rec["f4c_stall3d"] = True
            break

    v1_body_th = -7.0 if is_20cm_stk else -5.0
    for i in range(max(20, n - 60), n):
        avg20_i, vi = float(ma20_v_prev[i]) if np.isfinite(ma20_v_prev[i]) else 0.0, float(v_eff[i]) if np.isfinite(v_eff[i]) else 0.0
        if avg20_i > 0 and o[i] > 0 and vi > avg20_i * 2.5 and (float(c[i]) / float(o[i]) - 1.0) * 100.0 < v1_body_th:
            if (float(np.max(c[i + 1 :])) if (i + 1 < n) else float(c[i])) < max(float(o[i]), float(c[i])):
                rec["v1_unreclaimed"] = True
                break

    def _upper_resist_at(idx: int) -> float:
        if idx < 25:
            return np.nan
        b_hi, b_lo = float(np.max(h[idx - 20 : idx])), float(np.min(l[idx - 20 : idx]))
        amp = (b_hi - b_lo) / b_lo if b_lo > 0 else 1.0
        net = abs(float(c[idx - 1]) / float(c[idx - 20]) - 1.0) if c[idx - 20] > 0 else 1.0
        if 1e-6 < amp <= 0.18 and net / amp <= 0.55:
            return b_hi
        lo_i = max(0, idx - 60)
        return float(np.max(h[lo_i : max(lo_i + 1, idx - 4)]))

    def _is_valid_brk(k: int, uk: float) -> bool:
        avg20_k, rng_k = float(np.mean(v[k - 20 : k])), float(h[k] - l[k])
        usr_k = ((float(h[k]) - max(float(o[k]), float(c[k]))) / rng_k) if rng_k > 1e-8 else 0.0
        return bool(float(c[k]) > uk and float(c[k - 1]) <= uk * 1.01 and (float(c[k]) - uk) / uk <= 0.07 and avg20_k > 0 and float(v[k]) / avg20_k >= 1.35 and float(c[k]) > float(o[k]) and usr_k < 0.35)

    u_now, avg20_now, rng_now = _upper_resist_at(n - 1), float(np.mean(v[n - 21 : n - 1])), float(h[-1] - l[-1])
    usr_now = ((float(h[-1]) - max(float(o[-1]), c_now)) / rng_now) if rng_now > 1e-8 else 0.0
    ret1_now = (c_now / float(c[-2]) - 1.0) if c[-2] > 0 else 0.0
    if np.isfinite(u_now) and u_now > 0:
        if c_now <= u_now and 0.0 <= (u_now - c_now) / u_now <= 0.04 and (ret1_now < 0.02 or usr_now >= 0.35 or (avg20_now > 0 and float(v[-1]) < 1.2 * avg20_now)):
            rec["s1_near_resist"] = True
        rec["s2_valid_breakout"] = _is_valid_brk(n - 1, u_now)
    if not rec["s2_valid_breakout"] and n >= 35:
        for k in range(n - 3, max(24, n - 14), -1):
            uk = _upper_resist_at(k)
            if np.isfinite(uk) and uk > 0 and _is_valid_brk(k, uk) and float(np.min(c[k + 1 :])) >= uk * 0.985 and uk * 0.99 <= c_now <= uk * 1.05 and float(v[-1]) <= 0.75 * float(v[k]):
                rec["s3_breakout_pullback"] = True
                break

    if np.sum(np.isfinite(tr_pct[-20:])) >= 15:
        rec["atr20_pct"] = float(np.nanmean(tr_pct[-20:]))
    ll20, hh20 = float(np.nanmin(l[-20:])), float(np.nanmax(h[-20:]))
    if np.isfinite(ll20) and ll20 > 0:
        rec["amp20_pct"] = float((hh20 - ll20) / ll20 * 100.0)
    if np.sum(np.isfinite(r1[-20:])) >= 15:
        rec["max1d_ret_20d"] = float(np.nanmax(r1[-20:]))
    if np.sum(np.isfinite(turn_p[-20:])) >= 10:
        rec["turn20_mean"] = float(np.nanmean(turn_p[-20:]))
    atr20_p, amp20_p, m1d_p, t20m_p = rec["atr20_pct"], rec["amp20_pct"], rec["max1d_ret_20d"], rec["turn20_mean"]
    rec["is_dead_fish"] = bool((np.isfinite(atr20_p) and np.isfinite(amp20_p) and atr20_p < 2.8 and amp20_p < 15.0) or (np.isfinite(m1d_p) and np.isfinite(t20m_p) and m1d_p < 3.5 and t20m_p < 0.80))

    bd20 = np.abs(c[-20:] - o[-20:])
    up_r, dn_r = float(np.mean((bd20 > 0) & ((h[-20:] - c[-20:]) > 2.0 * bd20))), float(np.mean((bd20 > 0) & ((c[-20:] - l[-20:]) > 2.0 * bd20)))
    dj_r, vm20 = float(np.mean((o[-20:] > 0) & (bd20 / np.maximum(o[-20:], 1e-9) < 0.01))), float(np.mean(v[-20:]))
    vcv = float(np.std(v[-20:], ddof=0) / vm20) if vm20 > 0 else 0.0
    tot_chg = (c_now - float(o[-20])) / float(o[-20]) if o[-20] > 0 else 0.0
    pstd = float(np.nanstd(r1[-20:], ddof=0)) if np.sum(np.isfinite(r1[-20:])) >= 15 else 0.0
    pstd_th = float(centipede_pstd_20cm) if is_20cm_code(code6) else float(centipede_pstd_10cm)
    c_sc = (
        (20 if up_r > 0.40 else (10 if up_r > 0.25 else 0)) + (20 if dn_r > 0.40 else (10 if dn_r > 0.25 else 0))
        + (20 if dj_r > 0.30 else (10 if dj_r > 0.15 else 0)) + (20 if vcv > 0.80 else (10 if vcv > 0.50 else 0))
        + (20 if (abs(tot_chg) < 0.05 and pstd > pstd_th) else (10 if (abs(tot_chg) < 0.05 or pstd > pstd_th) else 0))
    )
    rec["centipede_score"], rec["is_centipede"] = int(c_sc), bool(c_sc >= 60)

    def _is_34_k(k: int) -> bool:
        return bool(np.isfinite(r1[k - 1]) and r1[k - 1] >= 3.0 and c[k - 1] > o[k - 1] and c[k] < o[k] and v[k] > 0.75 * v[k - 1])

    rec["is_34_yin_trap"] = _is_34_k(n - 1)
    rec["is_34_yin_trap_3d"] = any(_is_34_k(k) and (k == n - 1 or c_now < max(float(o[k]), float(c[k]))) for k in range(max(2, n - 3), n))
    if np.sum(np.isfinite(turn_p[-10:])) >= 5:
        rec["turn_10d"] = float(np.nansum(turn_p[-10:]))
        rec["turn_ok_38"] = bool(rec["turn_10d"] < 38.0)
    last3 = [i for i in range(max(1, n - 30), n) if np.isfinite(r1[i]) and r1[i] >= 3.0 and c[i] > o[i]][-3:]
    if last3 and all(np.isfinite(turn_p[i]) for i in last3):
        rec["turn_yang3_30d"] = float(sum(turn_p[i] for i in last3))
        rec["turn_yang3_ok"] = bool(rec["turn_yang3_30d"] < 38.0)
    ll60 = float(np.nanmin(l[-60:]))
    if np.isfinite(ll60) and ll60 > 0:
        rec["llv60_ratio"], rec["not_doubled_60d"] = float(c_now / ll60), bool(c_now / ll60 < 2.0)

    if fsh_arr is not None and n >= 2:
        fsh_prev = float(fsh_arr[-2])
        px_prev = float(c_raw[-2]) if (c_raw is not None and len(c_raw) == n and np.isfinite(c_raw[-2]) and c_raw[-2] > 0) else float(c[-2])
        if np.isfinite(px_prev) and px_prev > 0 and np.isfinite(fsh_prev) and fsh_prev > 0:
            rec["mcap_yi"] = float(px_prev * fsh_prev / 1e8)
            rec["mcap_tier"] = classify_mcap_tier(rec["mcap_yi"])
    lim_r_stk = 0.195 if is_20cm_stk else 0.095
    rec["is_short_ipo"] = bool(rec.get("is_short_ipo") or (n < 119))
    cr_now = float(c_raw[-1]) if (c_raw is not None and len(c_raw) == n and np.isfinite(c_raw[-1]) and c_raw[-1] > 0) else np.nan
    rec["close_raw"] = round(cr_now, 3) if np.isfinite(cr_now) else np.nan
    if amt is not None and len(amt) == n:
        a5_sl = np.asarray(amt, dtype=np.float64)[-5:]
        a5_fin = a5_sl[np.isfinite(a5_sl) & (a5_sl >= 0)]
        rec["amt_5d_wan"] = round(float(np.mean(a5_fin)) / 10000.0, 1) if len(a5_fin) >= 3 else np.nan
    ret1_frac = (c_now / float(c[-2]) - 1.0) if (n >= 2 and c[-2] > 0) else np.nan
    is_zt_now = bool(np.isfinite(ret1_frac) and ret1_frac >= lim_r_stk and c_now >= float(h[-1]) - 1e-4)
    is_dt_now = bool(np.isfinite(ret1_frac) and ret1_frac <= -lim_r_stk and c_now <= float(l[-1]) + 1e-4)
    one_word_now = bool(abs(float(h[-1]) - float(l[-1])) <= 1e-4 and abs(float(o[-1]) - c_now) <= 1e-4)
    rec["is_limit_down"], rec["is_yizi_zt"], rec["is_feng_zt"] = is_dt_now, bool(is_zt_now and one_word_now), is_zt_now
    rec["usr_now"] = float((float(h[-1]) - max(float(o[-1]), c_now)) / max(float(h[-1]) - float(l[-1]), 1e-6)) if float(h[-1]) > float(l[-1]) else 0.0

    zb_flags, ush_flags, gap_dump_flags = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    wick_thr_stk = 0.035 if is_20cm_stk else 0.020
    for kk in range(max(1, n - 5), n):
        pk_c, rng_k = float(c[kk - 1]), float(h[kk]) - float(l[kk])
        if pk_c > 0:
            zb_flags[kk] = (float(h[kk]) / pk_c - 1.0) >= lim_r_stk and (float(c[kk]) / pk_c - 1.0) < lim_r_stk - 0.015
            gap_dump_flags[kk] = (float(o[kk]) / pk_c - 1.0) >= 0.02 and float(o[kk]) > 0 and (float(c[kk]) / float(o[kk]) - 1.0) <= -0.025
        if rng_k > 1e-6 and float(c[kk]) > 0:
            wk = float(h[kk]) - max(float(o[kk]), float(c[kk]))
            ush_flags[kk] = (wk / rng_k) >= 0.45 and (wk / float(c[kk])) >= wick_thr_stk
    rec["zhaban_today"], rec["zhaban_3d"], rec["zhaban_5d"] = bool(zb_flags[-1]), bool(np.any(zb_flags[-3:])), bool(np.any(zb_flags[-5:]))
    rec["trap_veto_v61"] = bool(np.any(zb_flags[-5:]) or np.any(ush_flags[-3:]) or np.any(gap_dump_flags[-3:]))
    hh20_now = float(np.nanmax(h[-20:])) if n >= 20 else float(np.nanmax(h))
    rec["akill_now"] = bool(((c_now / hh20_now - 1.0) if (hh20_now > 0 and np.isfinite(c_now)) else 0.0) <= -0.20 and ((rec["ret_5d"] / 100.0) if np.isfinite(rec.get("ret_5d", np.nan)) else 0.0) <= -0.10)
    turn_frac_arr = np.where(np.isfinite(turn_p) & (turn_p >= 0), turn_p / 100.0, np.nan)
    rec["turn_1d_frac"] = float(turn_frac_arr[-1]) if np.isfinite(turn_frac_arr[-1]) else np.nan
    rec["turn_10d_frac"] = float(np.nansum(turn_frac_arr[-10:])) if np.any(np.isfinite(turn_frac_arr[-10:])) else np.nan
    nh_arr, nl_arr = _compute_causal_n_structure(h, l)
    nh_now, nl_now = (float(nh_arr[-1]) if np.isfinite(nh_arr[-1]) else np.nan), (float(nl_arr[-1]) if np.isfinite(nl_arr[-1]) else np.nan)

    # F02 客观三波段计数 / F04 / F05 / F06 / F07 / F09 / F10 / F11 / F14 / F15 / F16 / F17 / F18 / F20
    tp_fin = np.isfinite(turn_p)
    cs_tp_v, cs_tp_c = np.concatenate([[0.0], np.cumsum(np.where(tp_fin, turn_p, 0.0))]), np.concatenate([[0], np.cumsum(tp_fin.astype(np.int32))])
    c10_tp, c20_tp = cs_tp_c[idx_a + 1] - cs_tp_c[lo10], cs_tp_c[idx_a + 1] - cs_tp_c[lo20]
    ma10_tp = np.where(c10_tp >= 5, (cs_tp_v[idx_a + 1] - cs_tp_v[lo10]) / np.maximum(1, c10_tp), np.nan)
    ma20_tp_prev = _lag(np.where(c20_tp >= 10, (cs_tp_v[idx_a + 1] - cs_tp_v[lo20]) / np.maximum(1, c20_tp), np.nan), 1)
    tacc_arr = np.where(np.isfinite(ma10_tp) & np.isfinite(ma20_tp_prev) & (ma20_tp_prev > 1e-6), np.clip(ma10_tp / ma20_tp_prev, 0.0, 10.0), 1.0)
    hh60_c_arr, ll60_l_arr = _rolling_max_1d(c, 60), _rolling_min_1d(l, 60)
    wave_active, step_cnt, w_stage = False, 0, 0
    anchor_low = wave_start_px = last_cnt_nh = w_gain = np.nan
    for k in range(n):
        stk, ltk, ck, lk = (float(white[k]) if np.isfinite(white[k]) else np.nan), (float(yellow[k]) if np.isfinite(yellow[k]) else np.nan), float(c[k]), float(l[k])
        if not (np.isfinite(stk) and np.isfinite(ltk) and ltk > 0 and np.isfinite(ck)):
            continue
        hh60_ck = float(hh60_c_arr[k])
        if (ck < ltk) or (stk < ltk) or (np.isfinite(hh60_ck) and hh60_ck > 0 and ck <= hh60_ck * 0.80 and ck < stk):
            wave_active, step_cnt, w_stage = False, 0, 0
            anchor_low = min(anchor_low, lk) if np.isfinite(anchor_low) else lk
            wave_start_px = last_cnt_nh = w_gain = np.nan
            continue
        if stk > ltk and ck >= ltk:
            if (not wave_active) and (ck >= stk):
                wave_active, step_cnt = True, 1
                ll60_k = float(ll60_l_arr[k])
                base_px = min(anchor_low, lk) if np.isfinite(anchor_low) else (ll60_k if np.isfinite(ll60_k) else lk)
                wave_start_px, last_cnt_nh, anchor_low = max(base_px, 1e-6), nh_arr[k], np.nan
            elif wave_active and np.isfinite(nh_arr[k]):
                if not np.isfinite(last_cnt_nh):
                    last_cnt_nh = nh_arr[k]
                elif nh_arr[k] > last_cnt_nh * 1.03 and ck > last_cnt_nh:
                    step_cnt, last_cnt_nh = min(step_cnt + 1, 9), nh_arr[k]
        if wave_active and np.isfinite(wave_start_px) and wave_start_px > 0:
            w_gain = (ck / wave_start_px - 1.0) * 100.0
            if k == n - 1:
                w_stage = 3 if ((step_cnt >= 3) or (w_gain >= 55.0) or (step_cnt >= 2 and w_gain >= 35.0 and float(tacc_arr[k]) >= 1.5)) else (2 if ((step_cnt == 2) or (w_gain >= 25.0)) else 1)
    if np.isfinite(rec.get("dim_ywl_trend", np.nan)) and float(rec["dim_ywl_trend"]) <= 55.0:
        w_stage = 0
    rec["f02_wave_stage"], rec["f02_wave_step"] = int(w_stage), int(step_cnt)
    rec["f02_wave_gain_pct"] = float(w_gain) if np.isfinite(w_gain) else np.nan
    rec["dim_ywl_bull_gated"] = compute_dim_ywl_bull_gated(rec["dim_ywl_trend"], rec["bias_w"], rec["f02_wave_stage"])

    if np.isfinite(nh_now) and nh_now > 0:
        nh_age = 1
        for k in range(n - 2, max(-1, n - 61), -1):
            if np.isfinite(nh_arr[k]) and abs(nh_arr[k] - nh_now) <= nh_now * 0.002:
                nh_age += 1
            else:
                break
        coil_cnt = sum(1 for k in range(max(1, n - 5), n - 1) if np.isfinite(nh_arr[k]) and nh_arr[k] > 0 and nh_arr[k] * 0.95 <= c[k] <= nh_arr[k] * 1.005 and np.isfinite(ma20_v_prev[k]) and np.isfinite(v_eff[k]) and v_eff[k] < ma20_v_prev[k])
        retest = any(np.isfinite(nh_arr[k - 1]) and nh_arr[k - 1] > 0 and c[k] > nh_arr[k - 1] and c[k - 1] <= nh_arr[k - 1] and c_now >= nh_arr[k - 1] * 0.985 and l[-1] <= nh_arr[k - 1] * 1.02 and np.isfinite(v_eff[-1]) and v_eff[-1] < ma5_v[-1] for k in range(max(1, n - 6), n - 1))
        rec["f04_break_quality"] = float((nh_age >= 10) + (coil_cnt >= 2) + bool(retest))

    lo5_w = max(0, n - 120)
    tp_win, tn_win = (h[lo5_w : n - 1] + l[lo5_w : n - 1] + c[lo5_w : n - 1]) / 3.0, turn_p[lo5_w : n - 1]
    if np.sum(np.isfinite(tn_win)) >= 20 and np.isfinite(c_now) and c_now > 0:
        rec["f05_overhang_turn"] = float(np.sum(np.where((tp_win >= c_now * 1.03) & (tp_win <= c_now * 1.15) & np.isfinite(tn_win), tn_win, 0.0)))
    ig_idx = next((k for k in range(n - 2, max(0, n - 32), -1) if np.isfinite(r1[k]) and r1[k] >= 5.0 and c[k] > o[k] and np.isfinite(ma20_v_prev[k]) and ma20_v_prev[k] > 0 and np.isfinite(v_eff[k]) and v_eff[k] >= 2.0 * ma20_v_prev[k]), -1)
    if ig_idx >= 0 and (ig_mid := 0.5 * (float(o[ig_idx]) + float(c[ig_idx]))) > 0:
        rec["f06_ignite_dist_mid"], rec["f06_ignite_hold_open"] = float((c_now / ig_mid - 1.0) * 100.0), (1 if c_now >= float(o[ig_idx]) else 0)
    if np.isfinite(nh_now) and nh_now > 0 and c_now > 0:
        rec["f07_room_to_nh"] = float((nh_now / c_now - 1.0) * 100.0)
    stop_cands = [x for x in (nl_now, st_now, lt_now) if np.isfinite(x) and 0 < x < c_now]
    if stop_cands and c_now > 0:
        rec["f07_stop_sweet"] = bool(0.02 <= (c_now - max(stop_cands)) / c_now <= 0.08)

    m20v_now = float(ma20_v[-1])
    if np.isfinite(m20v_now) and m20v_now > 0:
        w20_v = v_clean[-20:]
        def _vratio(ma: np.ndarray, mb: np.ndarray) -> float:
            aa, ab = (float(np.sum(np.where(ma, w20_v, 0.0))) + m20v_now) / (float(np.sum(ma)) + 1.0), (float(np.sum(np.where(mb, w20_v, 0.0))) + m20v_now) / (float(np.sum(mb)) + 1.0)
            return float(np.clip(aa / ab, 0.2, 5.0)) if ab > 0 else np.nan
        rg, ud = _vratio(c[-20:] > o[-20:], c[-20:] < o[-20:]), _vratio(np.isfinite(r1[-20:]) & (r1[-20:] > 0), np.isfinite(r1[-20:]) & (r1[-20:] < 0))
        if np.isfinite(rg) and np.isfinite(ud):
            rec["f09_breath_ratio"] = 0.5 * rg + 0.5 * ud
    hl_rng = h[-10:] - l[-10:]
    clv10 = np.where(hl_rng > 1e-12, np.clip((c[-10:] - l[-10:]) / np.where(hl_rng > 1e-12, hl_rng, 1.0), 0.0, 1.0), 0.5)
    dn10 = np.isfinite(r1[-10:]) & (r1[-10:] < 0)
    rec["f10_down_clv_10d"] = float(np.mean(clv10[dn10])) if np.any(dn10) else float(np.mean(clv10))
    w60_m5 = ma5_v[max(0, n - 60) :]
    if len(w60_m5) >= 20 and np.isfinite(ma5_v[-1]):
        body_arr = np.abs(c - o)
        ma10_b = float(np.nanmean(body_arr[-10:]))
        b_shr = float(np.clip(body_arr[-1] / ma10_b, 0.0, 3.0)) if ma10_b > 1e-8 else 1.0
        rec["f11_bear_exhaust"] = (1.0 - float(np.mean(w60_m5 <= ma5_v[-1]))) * 0.6 + (1.0 - min(b_shr / 1.5, 1.0)) * 0.4

    a12, a26, a9 = 2.0 / 13.0, 2.0 / 27.0, 2.0 / 10.0
    dif, hist, e12, e26, dea = np.zeros(n, dtype=np.float64), np.zeros(n, dtype=np.float64), float(c[0]), float(c[0]), 0.0
    for k in range(1, n):
        ck = float(c[k])
        e12, e26 = a12 * ck + (1.0 - a12) * e12, a26 * ck + (1.0 - a26) * e26
        dk = e12 - e26
        dea = a9 * dk + (1.0 - a9) * dea
        dif[k], hist[k] = dk, 2.0 * (dk - dea)
    if n >= 35 and w_stage == 0 and dif[-1] < 0.0 and np.isfinite(nl_now) and nl_now > 0 and (not np.isfinite(nh_now) or c_now < nh_now):
        prev_nl_v = prev_seg_min_dif = cur_seg_min_dif = np.nan
        prev_seg_garea = cur_seg_garea = 0.0
        for k in range(1, n):
            nlk, dk, hk, hp = nl_arr[k], dif[k], hist[k], hist[k - 1]
            if np.isfinite(nlk) and (not np.isfinite(prev_nl_v) or abs(nlk - prev_nl_v) > nlk * 0.002):
                if np.isfinite(cur_seg_min_dif):
                    prev_seg_min_dif, prev_seg_garea = cur_seg_min_dif, cur_seg_garea
                prev_nl_v, cur_seg_min_dif, cur_seg_garea = nlk, dk, max(-hk, 0.0)
            elif hk < 0.0 and hp >= 0.0:
                if np.isfinite(cur_seg_min_dif) and cur_seg_garea > 0.0:
                    prev_seg_min_dif, prev_seg_garea = cur_seg_min_dif, cur_seg_garea
                cur_seg_min_dif, cur_seg_garea = dk, -hk
            elif hk < 0.0:
                cur_seg_min_dif = min(cur_seg_min_dif, dk) if np.isfinite(cur_seg_min_dif) else dk
                cur_seg_garea += -hk
        dif_div = np.isfinite(prev_seg_min_dif) and np.isfinite(cur_seg_min_dif) and prev_seg_min_dif < -0.005 * c_now and cur_seg_min_dif > prev_seg_min_dif * 0.85
        area_div = prev_seg_garea > 1e-6 and 0.0 < cur_seg_garea < prev_seg_garea * 0.70
        rec["f14_macd_bot_div"] = bool(float(np.min(l[-4:])) <= nl_now * 1.02 and (dif_div or area_div) and ((hist[-1] > hist[-2]) or (dif[-1] > dif[-2])) and c_now >= float(o[-1]) and ((not np.isfinite(rec.get("amt_5d_wan", np.nan))) or float(rec["amt_5d_wan"]) >= 3000.0) and ((not np.isfinite(rec.get("close_raw", np.nan))) or float(rec["close_raw"]) >= 2.0))
    for k in range(max(61, n - 3), n):
        lp_c, lp_dif, hh60_p = float(np.max(c[max(0, k - 59) : k - 4])), float(np.max(dif[max(0, k - 59) : k - 4])), float(np.max(h[max(0, k - 60) : k]))
        r60_k = (c[k] / c[k - 60] - 1.0) * 100.0 if c[k - 60] > 0 else 0.0
        nh_ok = np.isfinite(nh_arr[k]) and nh_arr[k] > 0 and c[k] >= nh_arr[k] * 0.98
        if lp_dif > 0.0 and h[k] >= lp_c * 0.98 and (nh_ok or h[k] >= hh60_p * 0.99) and r60_k >= 15.0 and dif[k] < lp_dif * 0.85 and hist[k] < hist[k - 1] and ((np.isfinite(ma20_v_prev[k]) and ma5_v[k] < ma20_v_prev[k] * 0.95) or (np.isfinite(v_eff[k]) and v_eff[k] < ma5_v[k])):
            rec["f15_macd_top_div_3d"] = True
            break
    if n >= 6 and c[-6] > 0 and np.isfinite(ma20_v_prev[-1]) and ma20_v_prev[-1] > 0:
        rec["f16_dn_vol_dump"] = bool((c_now / float(c[-6]) - 1.0) * 100.0 <= -5.0 and c_now < float(o[-1]) and np.isfinite(v_eff[-1]) and v_eff[-1] >= 1.5 * ma20_v_prev[-1])
    locked_3d = False
    for k in range(max(2, n - 3), n):
        py3 = np.isfinite(r1[k - 1]) and r1[k - 1] >= 3.0 and c[k - 1] > o[k - 1]
        hh20_prev, nh_p2 = (float(np.max(c[max(0, k - 21) : k - 1])) if k >= 2 else np.nan), (nh_arr[k - 2] if k >= 2 else np.nan)
        prev_brk = py3 and ((np.isfinite(nh_p2) and nh_p2 > 0 and c[k - 1] > nh_p2 and c[k - 2] <= nh_p2 * 1.01) or (np.isfinite(hh20_prev) and c[k - 1] >= hh20_prev))
        lk_k = prev_brk and c[k] < o[k] and np.isfinite(v_eff[k]) and np.isfinite(v_eff[k - 1]) and v_eff[k] > 0.75 * v_eff[k - 1]
        if k == n - 1:
            rec["f17_prev_is_breakout"], rec["f17_34_yin_locked"] = bool(prev_brk), bool(lk_k)
        if lk_k and (k == n - 1 or c_now < max(float(o[k]), float(c[k]))):
            locked_3d = True
    rec["f17_34_yin_locked_3d"] = bool(locked_3d)
    if dates is not None and sec_pct_by_date:
        beat_ex: List[float] = []
        for k in range(max(1, n - 20), n):
            d_raw = str(dates[k])
            spct = sec_pct_by_date.get(f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else d_raw)
            if spct is not None and spct <= -1.5 and np.isfinite(r1[k]):
                ex = float(r1[k] - spct)
                if c[k] < o[k] and r1[k] <= -3.0 and np.isfinite(ma20_v_prev[k]) and np.isfinite(v_eff[k]) and v_eff[k] >= 1.8 * ma20_v_prev[k]:
                    ex = min(ex, -3.0)
                beat_ex.append(ex)
        if beat_ex:
            rec["f18_sec_beat_resilience"], rec["f18_sec_beat_days"] = float(np.mean(beat_ex)), len(beat_ex)
    zt_thr = 19.5 if str(code6).startswith(("30", "68")) else 9.5
    consec = max_consec30 = big_yang30 = 0
    for k in range(max(0, n - 30), n):
        is_zt_k = np.isfinite(r1[k]) and r1[k] >= zt_thr
        consec = (consec + 1) if is_zt_k else 0
        max_consec30 = max(max_consec30, consec)
        if is_zt_k or (np.isfinite(r1[k]) and r1[k] >= 7.0 and c[k] > o[k]):
            big_yang30 += 1
    rec["f20_max_consec_30d"], rec["f20_big_yang_30d"] = int(max_consec30), int(big_yang30)
    hh20_h, r20_v, r60_v, t10_v = float(np.max(h[-20:])), rec["ret_20d"], rec["ret_60d"], rec["turn_10d"]
    rec["f20_yaogu_ashar"] = bool(max_consec30 >= 3 or (np.isfinite(r20_v) and r20_v >= 60.0 and np.isfinite(t10_v) and t10_v >= 60.0) or (np.isfinite(r60_v) and r60_v >= 60.0 and hh20_h > 0 and c_now < hh20_h * 0.85))
    rec["f20_mild_footprint"] = bool(1 <= big_yang30 <= 3 and max_consec30 <= 2 and np.isfinite(r20_v) and r20_v < 45.0)

    # P02 主力出货五式 & P03/P04/P05/P13/P14/P15
    def _pos_ratio(num: np.ndarray, den: np.ndarray, fill: float = np.nan, tol: float = 1e-9) -> np.ndarray:
        out_r = np.full(n, fill, dtype=np.float64)
        np.divide(num, den, out=out_r, where=np.isfinite(den) & (den > tol))
        return out_r

    ma20_v_prev_v6 = ma20_v_prev.copy()
    ma20_v_prev_v6[: min(5, n)] = np.nan
    max20_v_prev = _lag(_rolling_max_1d(v_eff, 20), 1)
    body_ret = np.where((o > 0.0) & np.isfinite(o) & np.isfinite(c), (c / o - 1.0) * 100.0, np.nan)
    amp1 = np.where(np.isfinite(c_prev) & (c_prev > 0.0) & np.isfinite(h) & np.isfinite(l), (h - l) / c_prev * 100.0, np.nan)
    gap_open = np.where(np.isfinite(c_prev) & (c_prev > 0.0) & np.isfinite(o), (o / c_prev - 1.0) * 100.0, np.nan)
    hh60_h, ll120_l_arr, hh250_h_arr, ll250_l_arr = _rolling_max_1d(h, 60), _rolling_min_1d(l, 120), _rolling_max_1d(h, 250), _rolling_min_1d(l, 250)
    pos60_arr, pos250_arr = _pos_ratio(c - ll60_l_arr, hh60_h - ll60_l_arr), _pos_ratio(c - ll250_l_arr, hh250_h_arr - ll250_l_arr)
    if n < 120:
        pos250_arr = np.where(np.isfinite(pos250_arr), pos250_arr, pos60_arr)
    is_yin, is_yang = np.isfinite(c) & np.isfinite(o) & (c < o), np.isfinite(c) & np.isfinite(o) & (c > o)
    is_dn_day = is_yin | (np.isfinite(r1) & (r1 < 0.0))
    f03_er20 = np.nan
    if n >= 21 and np.isfinite(c[-21]):
        abs_dc20 = np.abs(c[-20:] - c[-21:-1])
        if np.sum(np.isfinite(abs_dc20)) >= 15 and float(np.nansum(abs_dc20)) > 1e-12:
            f03_er20 = float(abs(c_now - float(c[-21])) / float(np.nansum(abs_dc20)))
    rec["f03_er20"] = f03_er20

    def _pct_arr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return np.where(np.isfinite(b) & (b > 0.0), (a / b - 1.0) * 100.0, np.nan)

    c_l1_p, c_l11_p, c_l31_p = _lag(c, 1), _lag(c, 11), _lag(c, 31)
    gain_ll60, gain_ll120 = _pct_arr(h, ll60_l_arr), _pct_arr(h, ll120_l_arr)
    by_pre, bw_pre = _pct_arr(c_l1_p, _lag(yellow, 1)), _pct_arr(c_l1_p, _lag(white, 1))
    ret10_pre, ret20_prior = _pct_arr(c_l1_p, c_l11_p), _pct_arr(c_l11_p, c_l31_p)
    slope_diff = ret10_pre - 1.5 * np.maximum(ret20_prior * 0.5, 0.0)
    is_zt_arr = np.isfinite(r1) & (r1 >= (19.5 if is_20cm_stk else 9.5))
    had_consec_zt15 = _rolling_max_1d(np.r_[False, is_zt_arr[1:] & is_zt_arr[:-1]].astype(np.float64), 15) > 0.5
    p02_cost_exit = np.isfinite(pos250_arr) & (pos250_arr >= 0.45) & ((np.isfinite(gain_ll60) & (gain_ll60 >= (45.0 if is_20cm_stk else 35.0))) | (np.isfinite(by_pre) & (by_pre >= (16.0 if is_20cm_stk else 12.0))) | (np.isfinite(gain_ll120) & (gain_ll120 >= (60.0 if is_20cm_stk else 45.0))))
    p02_slope_accel = (np.isfinite(ret10_pre) & (ret10_pre >= (20.0 if is_20cm_stk else 14.0)) & np.isfinite(slope_diff) & (slope_diff >= 5.0)) | (np.isfinite(bw_pre) & (bw_pre >= (9.0 if is_20cm_stk else 6.0))) | had_consec_zt15
    vr20_arr = np.where(np.isfinite(ma20_v_prev_v6) & (ma20_v_prev_v6 > 0.0) & np.isfinite(v_eff), v_eff / ma20_v_prev_v6, np.nan)
    s1_vol_ok = np.isfinite(vr20_arr) & ((vr20_arr >= 2.2) | ((vr20_arr >= 1.8) & np.isfinite(max20_v_prev) & (max20_v_prev > 0.0) & (v_eff >= max20_v_prev * 0.98)))
    s1_drop_ok = (is_yin & np.isfinite(body_ret) & (body_ret <= (-4.5 if is_20cm_stk else -3.5))) | (np.isfinite(r1) & (r1 <= (-5.5 if is_20cm_stk else -4.0))) | (np.isfinite(gap_open) & (gap_open >= 2.5) & is_yin & np.isfinite(body_ret) & (body_ret <= (-4.0 if is_20cm_stk else -3.0)))
    p02_s1_arr = p02_cost_exit & p02_slope_accel & s1_vol_ok & s1_drop_ok
    rec["p02_s1_giant_yin"] = bool(p02_s1_arr[-1])
    rec["is_s1_top_bear_3d"] = any(bool(p02_s1_arr[kk]) and (kk == n - 1 or c_now < max(float(o[kk]), float(c[kk]))) for kk in range(max(0, n - 3), n))
    rec["is_s1_top_bear_5d"] = any(bool(p02_s1_arr[kk]) and (kk == n - 1 or c_now < max(float(o[kk]), float(c[kk]))) for kk in range(max(0, n - 5), n))
    s1_hits, cool_lim = np.flatnonzero(p02_s1_arr), max(0, int(p02_cool_days))
    if len(s1_hits):
        last_s1_k = int(s1_hits[-1])
        days_s1 = (n - 1) - last_s1_k
        cool_20, cool_rem = 0 <= days_s1 <= cool_lim, max(0, cool_lim - days_s1) if 0 <= days_s1 <= cool_lim else 0
        d_raw = str(dates[last_s1_k]) if (dates is not None and len(dates) == n) else ""
        trig_d = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else d_raw
    else:
        days_s1, cool_20, cool_rem, trig_d = -1, False, 0, ""
    rec["p02_days_since_s1"], rec["p02_s1_cool_20d"], rec["p02_s1_cool_rem"], rec["p02_s1_trigger_date"] = int(days_s1), bool(cool_20), int(cool_rem), trig_d

    hh20_arr_p02, h_pre2_15 = _rolling_max_1d(h, 20), _rolling_max_1d(_lag(h, 2), 14)
    is_subpeak_arr = np.isfinite(h_pre2_15) & (h_pre2_15 > 0.0) & (h >= 0.90 * h_pre2_15) & (h <= 1.02 * h_pre2_15) & np.isfinite(hh20_arr_p02) & (h_pre2_15 >= hh20_arr_p02 * 0.995)
    s2_body_arr = is_yin & ((np.isfinite(body_ret) & (body_ret <= (-3.5 if is_20cm_stk else -2.5))) | (np.isfinite(r1) & (r1 <= (-4.5 if is_20cm_stk else -3.0)))) & np.isfinite(vr20_arr) & (vr20_arr >= 1.8)
    p02_s2_arr = p02_cost_exit & (p02_slope_accel | (np.isfinite(by_pre) & (by_pre >= 12.0))) & is_subpeak_arr & s2_body_arr
    s2_hits = np.flatnonzero(p02_s2_arr)
    p02_s2_cool = bool(len(s2_hits) > 0 and 0 <= ((n - 1) - int(s2_hits[-1])) <= max(0, int(p02_s2_cool_days)))
    rec["p02_s2_subpeak_yin"], rec["p02_s2_cool_10d"] = bool(p02_s2_arr[-1]), p02_s2_cool
    near_nh5 = _rolling_max_1d((np.isfinite(hh60_h) & (hh60_h > 0.0) & (h >= hh60_h * 0.985)).astype(np.float64), 5) > 0.5
    ve_l1_p, ve_l2_p, yin_l1_p, yin_l2_p = _lag(v_eff, 1), _lag(v_eff, 2), _lag(is_yin, 1, False), _lag(is_yin, 2, False)
    r2_cum_p, r3_cum_p = _pct_arr(c, _lag(c, 2)), _pct_arr(c, _lag(c, 3))
    s3_2bar = near_nh5 & is_yin & yin_l1_p & np.isfinite(v_eff) & np.isfinite(ve_l1_p) & (v_eff > ve_l1_p * 1.10) & np.isfinite(vr20_arr) & (vr20_arr >= 1.5) & np.isfinite(r2_cum_p) & (r2_cum_p <= (-8.0 if is_20cm_stk else -5.5))
    s3_3bar = near_nh5 & is_yin & yin_l1_p & yin_l2_p & np.isfinite(v_eff) & np.isfinite(ve_l1_p) & np.isfinite(ve_l2_p) & (v_eff > ve_l1_p) & (ve_l1_p > ve_l2_p) & np.isfinite(vr20_arr) & (vr20_arr >= 1.4) & np.isfinite(r3_cum_p) & (r3_cum_p <= (-9.0 if is_20cm_stk else -6.5))
    rec["p02_s3_step_down"] = bool(p02_cost_exit[-1] and p02_slope_accel[-1] and (s3_2bar[-1] or s3_3bar[-1]))
    heavy_top_yin = is_yin & ((np.isfinite(body_ret) & (body_ret <= -2.0)) | (np.isfinite(r1) & (r1 <= -2.5))) & np.isfinite(vr20_arr) & (vr20_arr >= 1.6) & np.isfinite(hh60_h) & (hh60_h > 0.0) & (h >= 0.92 * hh60_h)
    lo_s4, hi_s4 = max(0, n - 36), max(0, n - 5)
    p02_s4 = bool(p02_cost_exit[-1] and heavy_top_yin[-1] and (bool(np.any(heavy_top_yin[lo_s4:hi_s4])) if hi_s4 > lo_s4 else False))
    rec["p02_s4_double_top_yin"] = p02_s4
    dn10_m, v10, hh10_h = is_dn_day[-10:], v_eff[-10:], float(np.nanmax(h[-10:]))
    v_dn10, v_up10 = v10[dn10_m & np.isfinite(v10)], v10[(~dn10_m) & np.isfinite(v10)]
    rec["p02_s5_top_green_fat"] = bool(p02_cost_exit[-1] and int(np.sum(dn10_m)) >= 3 and len(v_dn10) >= 3 and len(v_up10) >= 1 and float(np.mean(v_up10)) > 1e-6 and float(np.mean(v_dn10)) / float(np.mean(v_up10)) >= 1.40 and np.isfinite(hh10_h) and hh10_h > 0.0 and c_now < 0.96 * hh10_h)
    rec["p02_hard_red"] = bool(cool_20 or p02_s2_cool or p02_s4)

    vol18 = np.isfinite(ma20_v_prev_v6) & (ma20_v_prev_v6 > 0.0) & np.isfinite(v_eff) & (v_eff >= 1.8 * ma20_v_prev_v6)
    up_keyk_evt = is_yang & np.isfinite(r1) & (r1 >= 4.5) & np.isfinite(body_ret) & (body_ret >= 3.0) & vol18
    dn_keyk_evt = is_yin & ((np.isfinite(r1) & (r1 <= -4.0)) | (np.isfinite(body_ret) & (body_ret <= -3.5))) & vol18
    uk_age, dk_age, uk_low, dk_high, dk_unrecl = 999, 999, np.nan, np.nan, False
    p03_has_dn20 = p03_pit_hold = False
    for k in range(n):
        uk_age, dk_age = min(uk_age + 1, 999), min(dk_age + 1, 999)
        if dk_unrecl and np.isfinite(c[k]) and np.isfinite(dk_high) and c[k] >= dk_high:
            dk_unrecl = False
        if k == n - 1:
            p03_has_dn20 = bool(dk_unrecl and dk_age <= 20)
            p03_pit_hold = bool(uk_age <= 45 and np.isfinite(uk_low) and np.isfinite(c_now) and c_now >= uk_low and float(l[-1]) >= uk_low * 0.985 and ((not np.isfinite(lt_now)) or c_now >= lt_now * 0.98) and not p03_has_dn20)
        if up_keyk_evt[k]:
            uk_age, uk_low = 0, float(l[k])
        if dn_keyk_evt[k]:
            dk_age, dk_high, dk_unrecl = 0, float(h[k]), True
    rec["p03_has_down_keyk_20d"], rec["p03_pit_rim_hold"] = p03_has_dn20, p03_pit_hold

    sh_1d = ((h[-20:] - np.maximum(o[-20:], c[-20:])) + (np.minimum(o[-20:], c[-20:]) - l[-20:])) / np.maximum(h[-20:] - l[-20:], 1e-6)
    sh_fin, amp_fin = sh_1d[np.isfinite(sh_1d)], amp1[-20:][np.isfinite(amp1[-20:])]
    shadow20 = float(np.mean(sh_fin)) if len(sh_fin) >= 10 else np.nan
    amp_cv20 = (float(np.std(amp_fin, ddof=0)) / float(np.mean(amp_fin))) if (len(amp_fin) >= 10 and float(np.mean(amp_fin)) > 1e-6) else np.nan
    stall20 = float(np.mean(np.isfinite(ma20_v_prev_v6[-20:]) & (ma20_v_prev_v6[-20:] > 0.0) & np.isfinite(v_eff[-20:]) & (v_eff[-20:] >= 1.4 * ma20_v_prev_v6[-20:]) & np.isfinite(r1[-20:]) & (np.abs(r1[-20:]) < 1.5)))
    r20_p04, bw_p04 = (float(rec["ret_20d"]) if np.isfinite(rec.get("ret_20d", np.nan)) else 0.0), (float(rec["bias_w"]) if np.isfinite(rec.get("bias_w", np.nan)) else 99.0)
    p04_val = float(np.clip(100.0 * (
        0.30 * (float(np.clip(1.0 - shadow20, 0.0, 1.0)) if np.isfinite(shadow20) else 0.5)
        + 0.25 * float(np.clip((f03_er20 if (np.isfinite(f03_er20) and r20_p04 > 0.0) else 0.0) / 0.60, 0.0, 1.0))
        + 0.25 * float(np.clip(1.0 - float(rec["centipede_score"]) / 100.0, 0.0, 1.0))
        + 0.10 * (float(np.clip(1.0 - amp_cv20 / 1.2, 0.0, 1.0)) if np.isfinite(amp_cv20) else 0.5)
        + 0.10 * float(np.clip(1.0 - stall20 / 0.25, 0.0, 1.0))
    ), 0.0, 100.0))
    rec["p04_smoothness"] = p04_val if (np.isfinite(lt_now) and c_now >= lt_now and 0.0 < r20_p04 < 25.0 and bw_p04 < 8.0) else min(p04_val, 59.9)

    llv9, hhv9 = _rolling_min_1d(l, 9), _rolling_max_1d(h, 9)
    rsv9 = np.where(np.isfinite(c) & np.isfinite(llv9) & np.isfinite(hhv9), _pos_ratio((c - llv9) * 100.0, hhv9 - llv9, 50.0, 1e-12), np.nan)
    kdj_k = _tdx_sma_1d(rsv9, 3, 1)
    kdj_d = _tdx_sma_1d(kdj_k, 3, 1)
    kdj_j_now = float(3.0 * kdj_k[-1] - 2.0 * kdj_d[-1]) if (np.isfinite(kdj_k[-1]) and np.isfinite(kdj_d[-1])) else np.nan
    ab_lo = max(0, n - 21)
    has_ab_20d = bool(np.any(is_yang[ab_lo : n - 1] & np.isfinite(r1[ab_lo : n - 1]) & (r1[ab_lo : n - 1] >= 3.0) & np.isfinite(ma20_v_prev_v6[ab_lo : n - 1]) & (ma20_v_prev_v6[ab_lo : n - 1] > 0.0) & np.isfinite(v_eff[ab_lo : n - 1]) & (v_eff[ab_lo : n - 1] >= 1.4 * ma20_v_prev_v6[ab_lo : n - 1])))
    up_vol_mask = is_yang[ab_lo : n - 1] & np.isfinite(r1[ab_lo : n - 1]) & (r1[ab_lo : n - 1] > 0.0) & np.isfinite(v_eff[ab_lo : n - 1])
    peak_up_vol_20 = float(np.max(v_eff[ab_lo : n - 1][up_vol_mask])) if np.any(up_vol_mask) else np.nan
    sr_sc = 0.0
    if np.isfinite(peak_up_vol_20) and peak_up_vol_20 > 1e-6 and np.isfinite(v_eff[-1]):
        sr_val = float(np.clip(float(v_eff[-1]) / peak_up_vol_20, 0.0, 5.0))
        rec["p05_shrink_ratio"] = sr_val
        sr_sc = 35.0 if (1.0 / 6.0) <= sr_val <= (1.0 / 3.0) else (35.0 * (0.55 - sr_val) / (0.55 - 1.0 / 3.0) if (1.0 / 3.0) < sr_val <= 0.55 else (35.0 * (sr_val - 0.08) / (1.0 / 6.0 - 0.08) if 0.08 <= sr_val < (1.0 / 6.0) else 0.0))
    doji_ok = np.isfinite(r1[-1]) and -2.0 <= r1[-1] <= 1.8 and np.isfinite(amp1[-1]) and amp1[-1] <= 7.0
    doji_tight = doji_ok and np.isfinite(body_ret[-1]) and abs(body_ret[-1]) <= 1.5
    p05_sc = float(np.clip((30.0 if has_ab_20d else 0.0) + sr_sc + (25.0 if doji_tight else (15.0 if doji_ok else 0.0)) + (10.0 if (np.isfinite(kdj_j_now) and kdj_j_now < 10.0) else 0.0), 0.0, 100.0))
    p05_bull_gate = np.isfinite(lt_now) and c_now >= lt_now and not rec["p02_hard_red"] and not rec["p03_has_down_keyk_20d"] and ((not np.isfinite(rec.get("amt_5d_wan", np.nan))) or float(rec["amt_5d_wan"]) >= 3000.0)
    rec["p05_b1_peak_shrink_doji"] = p05_sc if p05_bull_gate else min(p05_sc, 64.9)

    # P13 砖形图三式 & P14 砖形图健康度 v7 & v6.1 SR250 & P15
    hhv4, llv4 = _rolling_max_1d(h, 4), _rolling_min_1d(l, 4)
    hl4 = hhv4 - llv4 + 0.001
    var2a = _tdx_sma_1d(np.where(np.isfinite(hl4) & (hl4 > 1e-9), (hhv4 - c) / hl4 * 100.0 - 90.0, np.nan), 4, 1)
    var5a = _tdx_sma_1d(_tdx_sma_1d(np.where(np.isfinite(hl4) & (hl4 > 1e-9), (c - llv4) / hl4 * 100.0, np.nan), 6, 1), 6, 1)
    brick = np.where(np.isfinite(var5a - var2a) & ((var5a - var2a) > 4.0), (var5a - var2a) - 4.0, 0.0)
    rs_cur = gs_cur = gs_prev = 0
    for k in range(1, n):
        if k == n - 1:
            gs_prev = gs_cur
        rs_cur = min(rs_cur + 1, 999) if brick[k] > brick[k - 1] else 0
        gs_cur = min(gs_cur + 1, 999) if ((brick[k] < brick[k - 1]) or (brick[k] == 0.0)) else 0
    first_red = (rs_cur == 1) and (float(brick[-1]) - float(brick[-2]) > 0.0)
    bull_ywl = np.isfinite(st_now) and np.isfinite(lt_now) and st_now > lt_now and c_now >= lt_now
    style3_fanbao = bool(bull_ywl and gs_prev == 1 and float(brick[-3]) >= float(brick[-4]) and float(brick[-3]) > 0.0 and np.isfinite(v[-2]) and np.isfinite(v[-3]) and v[-2] < v[-3] and c_now > float(h[-2]) and first_red)
    style1_n_jump = bool(bull_ywl and first_red and gs_prev >= 2 and _compute_p01_healthy_waves_last(h, l, v, yellow) >= 1)
    style2_side_jump = bool(bull_ywl and np.isfinite(amp20_p) and amp20_p <= 20.0 and first_red and gs_prev >= 2 and c_now >= st_now * 0.98)
    p13_clean = c_now > float(o[-1]) and np.isfinite(r1[-1]) and float(r1[-1]) > 0.0 and float(rec["usr_now"]) < 0.40 and not rec["is_dead_fish"] and not rec["p02_hard_red"] and not rec["p03_has_down_keyk_20d"]
    rec["p13_brick_pattern_type"] = (3 if style3_fanbao else (1 if style1_n_jump else (2 if style2_side_jump else 0))) if p13_clean else 0
    bull_ywl_v7, bw_v, nd60_v, p02_hr_v = bool(np.isfinite(st_now) and np.isfinite(lt_now) and st_now > lt_now), rec["bias_w"], bool(rec["not_doubled_60d"]), bool(rec["p02_hard_red"])
    hh6, ll6 = (float(np.nanmax(h[-6:])) if np.any(np.isfinite(h[-6:])) else np.nan), (float(np.nanmin(l[-6:])) if np.any(np.isfinite(l[-6:])) else np.nan)
    brick_amp = ((hh6 - ll6) / ll6 * 100.0) if (np.isfinite(ll6) and ll6 > 0.0 and np.isfinite(hh6)) else np.nan
    p14_sc = float(np.clip((20.0 if bull_ywl_v7 else 0.0) + (25.0 if (np.isfinite(brick_amp) and brick_amp < 10.0) else (10.0 if (np.isfinite(brick_amp) and brick_amp < 15.0) else -15.0)) + (25.0 if (np.isfinite(bw_v) and -2.0 <= bw_v <= 6.0) else (-25.0 if (np.isfinite(bw_v) and bw_v > 10.0) else 0.0)) + (20.0 if (np.isfinite(kdj_j_now) and kdj_j_now < 60.0) else (-20.0 if (np.isfinite(kdj_j_now) and kdj_j_now >= 80.0) else 0.0)) + (10.0 if nd60_v else -30.0) - (30.0 if rec["is_centipede"] else 0.0) - (25.0 if p02_hr_v else 0.0), 0.0, 100.0))
    rec["p14_brick_health"] = p14_sc if (bull_ywl_v7 and np.isfinite(lt_now) and c_now >= lt_now and not rec["is_dead_fish"] and float(brick[-1]) > 0.0) else min(p14_sc, 74.9)
    rec.update(compute_sr250_and_flip(o, h, l, c, turn_frac_arr, ma20_tp_prev / 100.0, st_now, lt_now, float(yellow[-6]) if (n >= 6 and np.isfinite(yellow[-6])) else np.nan, nl_now, nh_now, float(rec.get("atr20_pct", np.nan)), is_20cm_stk, bool(rec["trap_veto_v61"] or rec["p02_hard_red"] or rec.get("f17_34_yin_locked_3d"))))
    if rec["p03_pit_rim_hold"] and (not (np.isfinite(lt_now) and c_now >= lt_now) or rec["p02_hard_red"]):
        rec["p03_pit_rim_hold"] = False
    w20_c = c[-20:]
    if len(w20_c) >= 2 and bool(np.all(np.isfinite(w20_c) & (w20_c > 0.0))):
        xd20, yd20 = np.arange(len(w20_c), dtype=np.float64), np.log(w20_c)
        xd20, yd20 = xd20 - float(np.mean(xd20)), yd20 - float(np.mean(yd20))
        sxx20, sxy20, syy20 = float(np.sum(xd20 * xd20)), float(np.sum(xd20 * yd20)), float(np.sum(yd20 * yd20))
        slope_lin20_pct = (sxy20 / sxx20) * 100.0 if sxx20 > 0.0 else np.nan
        r2_lin20 = float(np.clip((sxy20 * sxy20) / (sxx20 * syy20), 0.0, 1.0)) if (sxx20 > 0.0 and syy20 > 1e-12) else 0.0
    else:
        slope_lin20_pct = r2_lin20 = np.nan
    angle_lin20 = float(np.degrees(np.arctan(slope_lin20_pct))) if np.isfinite(slope_lin20_pct) else 0.0
    def _nd_pos(win: int) -> float:
        lo_w = float(np.nanmin(l[-win:])) if np.any(np.isfinite(l[-win:])) else np.nan
        hi_w = float(np.nanmax(c[-win:])) if np.any(np.isfinite(c[-win:])) else np.nan
        return ((c_now - lo_w) / (hi_w - lo_w) * 100.0) if (np.isfinite(lo_w) and np.isfinite(hi_w) and (hi_w - lo_w) > 1e-9) else np.nan
    nd_short, nd_long, v_prev5 = _nd_pos(3), _nd_pos(21), v[-6:-1][np.isfinite(v[-6:-1])]
    vr5 = (float(v[-1]) / float(np.mean(v_prev5))) if (np.isfinite(v[-1]) and len(v_prev5) > 0 and float(np.mean(v_prev5)) > 1e-9) else np.nan
    p15_slope = bull_ywl_v7 and nd60_v and 15.0 <= angle_lin20 <= 55.0 and np.isfinite(r2_lin20) and r2_lin20 >= 0.50
    p15_slope_mid = bull_ywl_v7 and angle_lin20 >= 10.0 and np.isfinite(r2_lin20) and r2_lin20 >= 0.35
    rec["p15_needle_slope_wash"] = float(np.clip((35.0 if p15_slope else (15.0 if p15_slope_mid else 0.0)) + (25.0 if (np.isfinite(nd_long) and nd_long >= 80.0) else 0.0) + (20.0 if (np.isfinite(nd_short) and nd_short <= 30.0) else (8.0 if (np.isfinite(nd_short) and nd_short <= 40.0) else 0.0)) + (10.0 if (np.isfinite(vr5) and vr5 < 1.8) else 0.0) + (10.0 if (np.isfinite(bw_v) and bw_v <= 8.0) else -15.0) - (30.0 if not nd60_v else 0.0) - (30.0 if p02_hr_v else 0.0), 0.0, 100.0))
    return rec


compute_single_stock_v4_features = compute_single_stock_v3_features
compute_single_stock_v5_features = compute_single_stock_v3_features
compute_single_stock_v6_features = compute_single_stock_v3_features


def _v5_norm_scalar(val: Any, p: Dict[str, Any]) -> float:
    x = _fnum(val)
    if not np.isfinite(x):
        return 0.0
    sign, clip_v = float(p.get("sign", 1.0)), float(p.get("clip", 2.0))
    if p.get("type") == "binary":
        return float(np.clip(x * sign, -clip_v, clip_v))
    return float(np.clip(sign * (x - float(p.get("med", 0.0))) / max(float(p.get("scale", 1.0)), 1e-6), -clip_v, clip_v))


def compute_v5_row_scores(row_feats: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """根据单股特征字典与 v5 冻结配置计算 6 策略分、板块掐头去尾分与速览标签。"""
    v5_cfg = (cfg or {}).get("v5") or DEFAULT_CONFIG["v5"]
    v6_cfg = (cfg or {}).get("v6") or {}
    v6_en = bool(v6_cfg.get("enabled", False))
    norm_p = v5_cfg.get("normalization_is_params") or DEFAULT_CONFIG["v5"]["normalization_is_params"]
    strats_cfg = v5_cfg.get("strategies") or DEFAULT_CONFIG["v5"]["strategies"]
    sec_cfg = v5_cfg.get("sector_core") or DEFAULT_CONFIG["v5"]["sector_core"]

    base_f = _fnum(row_feats.get("v5_base"))
    if not np.isfinite(base_f):
        return {"strat_scores": {}, "strat_tags": {}, "score_in_sector_v5": np.nan, "sector_pinch": "", "sector_tags": [], "v5_quick_tags": []}

    ws, mt = int(row_feats.get("f02_wave_stage") or 0), int(row_feats.get("mcap_tier") or 0)
    ml_sa, f17_3d, f15_3d, f16_dn = bool(row_feats.get("ml_is_sa")), bool(row_feats.get("f17_34_yin_locked_3d")), bool(row_feats.get("f15_macd_top_div_3d")), bool(row_feats.get("f16_dn_vol_dump"))
    f20_yg, f19_lg, is_df, is_cent = bool(row_feats.get("f20_yaogu_ashar")), bool(row_feats.get("f19_late_laggard")), bool(row_feats.get("is_dead_fish")), bool(row_feats.get("is_centipede"))
    is_s1_3d, brk, st_flag = bool(row_feats.get("is_s1_top_bear_3d")), bool(row_feats.get("broken_cap")), bool(row_feats.get("is_st"))
    any_cap649_v3, nd60 = bool(row_feats.get("any_cap649_v3")), bool(row_feats.get("not_doubled_60d", True))
    r20_f, rs_sec_f = _fnum(row_feats.get("ret_20d")), _fnum(row_feats.get("rs_in_sec_rank"))
    f05_f, f18_f, f09_f, f10_f, f11_f, f07_f = (
        _fnum(row_feats.get(k)) for k in ("f05_overhang_turn", "f18_sec_beat_resilience", "f09_breath_ratio", "f10_down_clv_10d", "f11_bear_exhaust", "f07_room_to_nh")
    )
    p02_s1_cool, p02_s2_cool, p02_s4_dbl = bool(row_feats.get("p02_s1_cool_20d")), bool(row_feats.get("p02_s2_cool_10d")), bool(row_feats.get("p02_s4_double_top_yin"))
    p02_hard_red = bool(row_feats.get("p02_hard_red")) or p02_s1_cool or p02_s2_cool or p02_s4_dbl
    t1_f = _fnum(row_feats.get("turn_1d_frac"))

    fmap = {
        "f02_wave_gain": row_feats.get("f02_wave_gain_pct"), "f02_is_stage2": 1.0 if ws == 2 else 0.0,
        "f04_break_qual": row_feats.get("f04_break_quality"), "f05_overhang": row_feats.get("f05_overhang_turn"),
        "f06_ignite_mid": row_feats.get("f06_ignite_dist_mid"), "f07_stop_sweet": 1.0 if row_feats.get("f07_stop_sweet") else 0.0,
        "f09_breath": row_feats.get("f09_breath_ratio"), "f10_down_clv": row_feats.get("f10_down_clv_10d"),
        "f11_bear_exh": row_feats.get("f11_bear_exhaust"), "f18_resil": row_feats.get("f18_sec_beat_resilience"),
    }
    cap_conds = {
        "f17": f17_3d, "small_mid_w3": ws == 3 and mt in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL),
        "any_w3": ws == 3, "large_top_div": mt == MCAP_TIER_LARGE_CORE and f15_3d,
        "yaogu": f20_yg, "dn_vol_dump": f16_dn,
    }
    strat_tag_rules = {
        "B1": ((ws == 2, "拉升鱼身回调"), (np.isfinite(f05_f) and f05_f <= 15.0, "上方阻力薄"), (np.isfinite(f18_f) and f18_f > 0.5, "板块挨打抗跌")),
        "B2": ((np.isfinite(f09_f) and f09_f >= 1.25, "红肥绿瘦呼吸顺"), (np.isfinite(f10_f) and f10_f >= 0.55, "下影暗接强"), (np.isfinite(f18_f) and f18_f > 0.5, "板块挨打抗跌")),
        "BRICK": ((ws == 2, "拉升波鱼身"), (int(row_feats.get("f06_ignite_hold_open") or 0) == 1, "守住点火大阳"), (bool(row_feats.get("f04_break_qual_v61")), "蓄势过前高")),
        "B3": ((ws == 2, "拉升鱼身蓄势"), (np.isfinite(f09_f) and f09_f >= 1.25, "红肥绿瘦"), (np.isfinite(f05_f) and f05_f <= 15.0, "上方阻力薄")),
        "NEEDLE": ((bool(row_feats.get("support_flip_hold")), "顶底互换"), (bool(row_feats.get("f07_stop_sweet_v61")), "止损防线舒服"), (ws == 2, "拉升波急洗"), (np.isfinite(f05_f) and f05_f <= 15.0, "上方阻力薄")),
        "F14_LEFT": ((np.isfinite(f11_f) and f11_f >= 0.65, "地量空头衰竭"), (np.isfinite(f05_f) and f05_f <= 15.0, "上方阻力薄"), (np.isfinite(f07_f) and f07_f >= 10.0, "距前高空间足")),
    }

    strat_scores: Dict[str, float] = {}
    strat_tags: Dict[str, List[str]] = {}
    for sk, scfg in strats_cfg.items():
        bw, anchor = float(scfg.get("base_weight", 1.0)), float(scfg.get("base_anchor", 0.0))
        dlo, dhi = scfg.get("delta_clip", [-12.0, 12.0])
        delta = float(np.clip(sum(float(fw) * _v5_norm_scalar(fmap.get(fk), norm_p[fk]) for fk, fw in (scfg.get("factors") or {}).items() if fk in norm_p), float(dlo), float(dhi)))
        val = (bw * base_f + (1.0 - bw) * anchor) + delta + (float(scfg.get("ml_sa_bonus", 0.0)) if ml_sa else 0.0)
        caps_s = scfg.get("caps") or {}
        for cond, cv in (
            (st_flag or brk, 49.9),
            *((cond, float(caps_s[ck])) for ck, cond in cap_conds.items() if ck in caps_s),
            (is_df, 69.9), (is_cent, 64.9),
            (v6_en and bool(v6_cfg.get("old5_p02_soft_cap_enabled", True)) and p02_hard_red, float(v6_cfg.get("new5_p02_soft_cap", 64.9))),
            (sk != "F14_LEFT" and (f20_yg or bool(row_feats.get("zhaban_3d")) or (np.isfinite(t1_f) and t1_f >= 0.20)), 64.9),
        ):
            if cond:
                val = min(val, cv)
        strat_scores[sk] = round(float(np.clip(val, 0.0, 100.0)), 1)
        tags_s: List[str] = (["连板妖股防A杀"] if f20_yg else (["中小盘冲刺防A杀"] if (sk != "F14_LEFT" and ws == 3 and mt in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL)) else (["右肩顶背离警惕"] if (sk != "F14_LEFT" and mt == MCAP_TIER_LARGE_CORE and f15_3d) else [])))
        if is_df and len(tags_s) < 2:
            tags_s.append("低波死鱼")
        tags_s.extend(lbl for cond, lbl in strat_tag_rules.get(sk, ()) if cond)
        if uniq_t := list(dict.fromkeys(tags_s))[:2]:
            strat_tags[sk] = uniq_t

    sdlo, sdhi = sec_cfg.get("delta_clip", [-12.0, 12.0])
    s_delta = float(np.clip(sum(float(fw) * _v5_norm_scalar(fmap.get(fk), norm_p[fk]) for fk, fw in (sec_cfg.get("factors") or {}).items() if fk in norm_p), float(sdlo), float(sdhi)))
    inner_b = _fnum(row_feats.get("inner_base"))
    sc_sec_raw = float(np.clip((inner_b if np.isfinite(inner_b) else base_f) + s_delta, 0.0, 100.0))
    p_cfg = sec_cfg.get("pinch") or DEFAULT_CONFIG["v5"]["sector_core"]["pinch"]
    tail_hit = is_df or f19_lg or (np.isfinite(rs_sec_f) and rs_sec_f < 0.30)
    head_hit = f20_yg or (ws == 3) or (not nd60) or (np.isfinite(r20_f) and r20_f >= 40.0)
    red_hit = st_flag or brk or any_cap649_v3 or is_cent or f17_3d or is_s1_3d
    pen_cands: List[Tuple[float, float]] = []
    pinch, sec_tags = "", []
    for cond, pen, cap_v, pk, lbl in (
        (tail_hit, float(p_cfg.get("tail_penalty", -20.0)), float(p_cfg.get("tail_cap", 49.9)), "tail", "后排杂毛/死鱼"),
        (head_hit, float(p_cfg.get("head_penalty", -25.0)), float(p_cfg.get("head_cap", 44.9)), "head", "妖股/冲刺防A杀"),
        (v6_en and bool(v6_cfg.get("sector_p02_enabled", True)) and p02_hard_red, float(v6_cfg.get("sector_p02_penalty", -20.0)), float(v6_cfg.get("sector_p02_cap", 44.9)), "red", "出货冷却期" if p02_s1_cool else ("次高点巨阴" if p02_s2_cool else "双头巨量阴")),
        (red_hit, float(p_cfg.get("hard_red_penalty", -30.0)), float(p_cfg.get("hard_red_cap", 39.9)), "red", "硬排雷红灯"),
    ):
        if cond:
            pen_cands.append((pen, cap_v))
            pinch, sec_tags = pk, [lbl]
    sc_sec = min(sc_sec_raw + min(p for p, _ in pen_cands), min(c_v for _, c_v in pen_cands)) if pen_cands else sc_sec_raw
    ywl_f = _fnum(row_feats.get("dim_ywl_trend"))
    if not pinch and ((ws in (1, 2)) or (bool(row_feats.get("above_lt", False)) and np.isfinite(ywl_f) and ywl_f >= 60.0)):
        core_lbl = "流畅拉升中军" if ws == 2 else ("上方阻力薄" if (np.isfinite(f05_f) and f05_f <= 15.0) else ("板块挨打抗跌" if (np.isfinite(f18_f) and f18_f > 0.5) else ""))
        if core_lbl:
            pinch, sec_tags = "core", sec_tags + [core_lbl]
    q_tags = ([V5_WAVE_LABELS[ws]] if ws in (1, 2, 3) else []) + ([sec_tags[0]] if sec_tags and (ws not in (1, 2, 3) or sec_tags[0] != V5_WAVE_LABELS[ws]) else [])
    return {"strat_scores": strat_scores, "strat_tags": strat_tags, "score_in_sector_v5": round(float(np.clip(sc_sec, 0.0, 100.0)), 2), "sector_pinch": pinch, "sector_tags": sec_tags[:2], "v5_quick_tags": q_tags[:2]}


compute_v6_row_scores = compute_v5_row_scores


def _price_decimals(ts_code: str) -> int:
    return 3 if str(ts_code or "").split(".")[0].startswith(("5", "15", "16", "18")) else 2


def _load_kline_panel_ro(db_track: Path, start_ymd: str, end_ymd: str, codes_ts: Sequence[str]) -> pd.DataFrame:
    conn = ro(db_track)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        has_factor = "factor" in tables
        params: List[Any] = [start_ymd, end_ymd]
        sql = ("SELECT k.ts_code, k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, f.qfq_scale, f.qfq_offset FROM kline k LEFT JOIN factor f ON k.ts_code=f.ts_code AND k.trade_date=f.trade_date WHERE k.trade_date>=? AND k.trade_date<=?"
               if has_factor else "SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM kline WHERE trade_date>=? AND trade_date<=?")
        codes_l = list(codes_ts)
        if codes_l:
            col_ref = "k.ts_code" if has_factor else "ts_code"
            if len(codes_l) <= 900:
                sql += f" AND {col_ref} IN ({','.join('?' * len(codes_l))})"
                params.extend(codes_l)
            else:
                sql += f" AND {col_ref} IN (SELECT value FROM json_each(?))"
                params.append(json.dumps(codes_l, ensure_ascii=False))
        rows = conn.execute(sql + " ORDER BY 1, 2", params).fetchall()
        anchor_map: Dict[str, float] = {}
        if "float_anchor" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(float_anchor)").fetchall()}
            code_col = "ts_code" if "ts_code" in cols else ("code" if "code" in cols else "")
            if code_col and "float_shares" in cols:
                anchor_map = {(cs if "." in cs else ts_code_of(cs)): float(sh) for raw_c, sh in conn.execute(f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0").fetchall() if (cs := str(raw_c or "").strip())}
        ev_gb: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        if "float_shares_events" in tables:
            ecols = {r[1] for r in conn.execute("PRAGMA table_info(float_shares_events)").fetchall()}
            ec_col = "ts_code" if "ts_code" in ecols else ("code" if "code" in ecols else "")
            ed_col = "eff_date" if "eff_date" in ecols else ("ex_date" if "ex_date" in ecols else "")
            if ec_col and ed_col and "float_shares" in ecols:
                tmp_ev: Dict[str, Tuple[List[int], List[float]]] = {}
                for raw_c, raw_d, sh in conn.execute(f"SELECT {ec_col}, {ed_col}, float_shares FROM float_shares_events WHERE float_shares IS NOT NULL AND float_shares > 0 ORDER BY 1, 2").fetchall():
                    cs, ds = str(raw_c or "").strip(), str(raw_d or "").replace("-", "").strip()[:8]
                    if cs and len(ds) == 8 and ds.isdigit():
                        ks_l, vs_l = tmp_ev.setdefault(cs if "." in cs else ts_code_of(cs), ([], []))
                        ks_l.append(int(ds))
                        vs_l.append(float(sh))
                ev_gb = {ts: (np.asarray(ks_l, dtype=np.int64), np.asarray(vs_l, dtype=np.float64)) for ts, (ks_l, vs_l) in tmp_ev.items()}
    finally:
        conn.close()
    if not rows:
        return pd.DataFrame(columns=["ts_code", "trade_date", "open", "high", "low", "close", "close_raw", "vol", "amount", "float_shares"])
    base_cols = {
        "ts_code": [r[0] for r in rows], "trade_date": [r[1] for r in rows],
        "open": np.asarray([r[2] for r in rows], dtype="float64"), "high": np.asarray([r[3] for r in rows], dtype="float64"),
        "low": np.asarray([r[4] for r in rows], dtype="float64"), "close_raw": np.asarray([r[5] for r in rows], dtype="float64"),
        "vol": np.asarray([r[6] for r in rows], dtype="float64"), "amount": np.asarray([r[7] if r[7] is not None else np.nan for r in rows], dtype="float64"),
    }
    if has_factor:
        base_cols["sc"], base_cols["of"] = np.asarray([r[8] for r in rows], dtype="float64"), np.asarray([r[9] for r in rows], dtype="float64")
        df = pd.DataFrame(base_cols)
        df = df[~(df["sc"].isna() | df["of"].isna())].copy()
        p10 = np.power(10.0, np.fromiter((_price_decimals(c) for c in df["ts_code"]), dtype="float64", count=len(df)))
        sc, of = df.pop("sc").to_numpy(), df.pop("of").to_numpy()
        df["close"] = np.round((df["close_raw"].to_numpy() * sc + of) * p10) / p10
        for col in ("open", "high", "low"):
            df[col] = np.round((df[col].to_numpy() * sc + of) * p10) / p10
    else:
        df = pd.DataFrame({**base_cols, "close": base_cols["close_raw"].copy()})
    if not ev_gb:
        df["float_shares"] = df["ts_code"].map(anchor_map).astype("float64")
    else:
        fsh = np.full(len(df), np.nan, dtype="float64")
        d_int = pd.to_numeric(df["trade_date"].astype(str).str.replace("-", "", regex=False).str.slice(0, 8), errors="coerce").fillna(0).to_numpy(dtype=np.int64)
        for ts, idx in df.groupby("ts_code", sort=False).indices.items():
            if ts in ev_gb:
                ks, vs = ev_gb[ts]
                pos = np.searchsorted(ks, d_int[idx], side="right") - 1
                ok = pos >= 0
                if np.any(ok):
                    fsh[idx[ok]] = vs[pos[ok]]
            elif ts in anchor_map:
                fsh[idx] = anchor_map[ts]
        df["float_shares"] = fsh
    return df.reset_index(drop=True)


def compute_price_amv_dims(uni: pd.DataFrame, ml_df: pd.DataFrame, asof: str, cfg: Dict[str, Any]) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    codes_ts, code6_list = uni["ts_code"].tolist(), uni["code6"].tolist()
    sec_map = dict(zip(uni["code6"], uni["sector_code"]))
    t0 = time.time()
    v6_cfg = (cfg or {}).get("v6") or DEFAULT_CONFIG["v6"]
    zg_cfg_p = (cfg or {}).get("zg_v4") or DEFAULT_CONFIG["zg_v4"]
    lookback_days = int(v6_cfg.get("kline_lookback_days", KLINE_LOOKBACK_DAYS))
    p02_cool_days, p02_s2_cool_days = int(v6_cfg.get("p02_s1_cool_days", 15)), int(v6_cfg.get("p02_s2_cool_days", 10))
    cent_pstd_10cm, cent_pstd_20cm = float(zg_cfg_p.get("centipede_pstd_10cm", 2.0)), float(zg_cfg_p.get("centipede_pstd_20cm", 3.2))

    conn_tr = ro(DB_TRACK)
    try:
        cal = sorted(r[0] for r in conn_tr.execute("SELECT DISTINCT trade_date FROM kline WHERE ts_code='000001.SZ' AND trade_date <= ? ORDER BY trade_date DESC LIMIT ?", (asof.replace("-", ""), lookback_days)))
    finally:
        conn_tr.close()
    if not cal:
        return pd.DataFrame(index=pd.Index(code6_list, name="code6")), {"error": "no kline"}
    start_ymd, end_ymd = cal[0], cal[-1]
    stale_cut = cal[-STALE_BARS] if len(cal) >= STALE_BARS else cal[0]
    panel = _load_kline_panel_ro(DB_TRACK, start_ymd, end_ymd, codes_ts)
    log("get_panel %d 只 / %d 行 / %.1fs" % (len(codes_ts), len(panel), time.time() - t0))

    c_amv = ro(DB_AMV)
    try:
        dt_cols = {r[1] for r in c_amv.execute("PRAGMA table_info(daily_total)").fetchall()}
        tot_col = "total" if "total" in dt_cols else ("total_amv" if "total_amv" in dt_cols else "NULL")
        amv_tot_rows = c_amv.execute(f"SELECT date, {tot_col} FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT 25", (asof,)).fetchall()
        amv_dates = [str(r[0]) for r in amv_tot_rows]
        d0_iso = amv_dates[0] if amv_dates else asof
        d5_iso = amv_dates[min(5, len(amv_dates) - 1)] if amv_dates else asof
        d20_iso = amv_dates[20] if len(amv_dates) > 20 else ""
        tot0 = float(amv_tot_rows[0][1]) if (amv_tot_rows and amv_tot_rows[0][1] is not None) else 0.0
        tot20 = float(amv_tot_rows[20][1]) if (len(amv_tot_rows) > 20 and amv_tot_rows[20][1] is not None) else 0.0
        samv_cur = dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d0_iso,)).fetchall())
        samv_prev = dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d5_iso,)).fetchall())
        samv_prev20 = dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d20_iso,)).fetchall()) if d20_iso else {}
    finally:
        c_amv.close()

    board_ret10, all_ret10 = load_board_10d_returns(asof)
    board_daily_20d = load_board_daily_pct_20d(asof, lookback=25)
    ywl_fn = _load_ywl_fn()
    amv_ols = cfg.get("amv_ols") or DEFAULT_CONFIG["amv_ols"]
    ols_a, ols_b = float(amv_ols["a"]), float(amv_ols["b"])

    rows_dict: Dict[str, Dict[str, Any]] = {}
    for ts_code, grp in panel.groupby("ts_code", sort=False):
        c6 = ts_code.split(".")[0]
        dates = grp["trade_date"].tolist()
        if not dates or dates[-1] < stale_cut:
            rows_dict[c6] = {"valid_bars": False}
            continue
        p_code = sec_map.get(c6, "")
        rec = compute_single_stock_v3_features(
            grp["open"].to_numpy(dtype=np.float64), grp["high"].to_numpy(dtype=np.float64),
            grp["low"].to_numpy(dtype=np.float64), grp["close"].to_numpy(dtype=np.float64),
            grp["vol"].to_numpy(dtype=np.float64), ywl_fn=ywl_fn,
            fsh=grp["float_shares"].to_numpy(dtype=np.float64) if "float_shares" in grp.columns else None,
            c_raw=grp["close_raw"].to_numpy(dtype=np.float64) if "close_raw" in grp.columns else None,
            dates=dates, sec_pct_by_date=board_daily_20d.get(p_code) or {}, code6=c6,
            p02_cool_days=p02_cool_days, p02_s2_cool_days=p02_s2_cool_days,
            centipede_pstd_10cm=cent_pstd_10cm, centipede_pstd_20cm=cent_pstd_20cm,
            amt=grp["amount"].to_numpy(dtype=np.float64) if "amount" in grp.columns else None,
        )
        a1, a0, r5 = samv_cur.get(c6), samv_prev.get(c6), rec.get("ret_5d", np.nan)
        rec["neg_amv_resid"] = -((float(a1) / float(a0) - 1.0) * 100.0 - (ols_a + ols_b * r5)) if (a1 and a0 and a0 > 0 and np.isfinite(r5)) else np.nan
        a20 = samv_prev20.get(c6) if d20_iso else None
        rec["amv_log20"] = float(np.log((float(a1) / tot0) / (float(a20) / tot20))) if (a1 and a20 and float(a1) > 0 and float(a20) > 0 and tot0 > 0 and tot20 > 0) else np.nan
        bg = str(ml_df.at[c6, "mainline_grade"]) if c6 in ml_df.index else "D"
        b_code = str(ml_df.at[c6, "best_ml_code"]) if c6 in ml_df.index else p_code
        sec_r10, r10 = board_ret10.get(b_code if bg in ("S", "A", "B") else p_code, np.nan), rec.get("ret_10d", np.nan)
        rec["sr3b_iso_spike"] = bool(np.isfinite(sec_r10) and np.isfinite(r10) and ((bg == "C") or (sec_r10 - all_ret10 <= -2.0)) and (r10 - sec_r10 >= 5.0) and rec["above_ma20"] and r10 > 15.0)
        rows_dict[c6] = rec

    df = pd.DataFrame.from_dict(rows_dict, orient="index").reindex(code6_list)
    df.index.name = "code6"
    valid_mask = df["valid_bars"].fillna(False).astype(bool)
    df["valid_bars"] = valid_mask
    df["dim_amv_health"] = pct_rank(df["neg_amv_resid"].where(valid_mask))
    ba = pd.to_numeric(df["bias_atr_w"], errors="coerce")
    df["dim_pos_calm"] = np.where(valid_mask & np.isfinite(ba), 100.0 * (1.0 - np.clip(ba / 3.0, 0.0, 1.0)), np.nan)
    bs = cfg.get("bias_soft") or DEFAULT_CONFIG["bias_soft"]
    bw = pd.to_numeric(df["bias_w"], errors="coerce")
    df["delta_bias"] = np.where(np.isfinite(bw), float(bs["max_pen"]) * np.clip((bw - float(bs["lo"])) / max(1e-6, float(bs["hi"]) - float(bs["lo"])), 0.0, 1.0), 0.0)

    ortho_cfg = v6_cfg.get("ortho_v7") or DEFAULT_CONFIG["v6"]["ortho_v7"]
    min_n_mcap = int(ortho_cfg.get("mcap_group_min_n", 15))
    mcap_ser = pd.to_numeric(df["mcap_tier"], errors="coerce").fillna(MCAP_TIER_SMALL).astype(int) if "mcap_tier" in df.columns else pd.Series(MCAP_TIER_SMALL, index=df.index, dtype="int64")
    mcap_valid_ser = pd.to_numeric(df["mcap_yi"], errors="coerce").gt(0.0) if "mcap_yi" in df.columns else pd.Series(True, index=df.index, dtype=bool)
    df["dim_amv_cs_ols20_mcap"] = compute_cs_ols_neg_resid_pct_rank_by_mcap(
        pd.to_numeric(df["amv_log20"], errors="coerce") if "amv_log20" in df.columns else pd.Series(np.nan, index=df.index),
        pd.to_numeric(df["ret_20d"], errors="coerce") if "ret_20d" in df.columns else pd.Series(np.nan, index=df.index),
        valid_mask, mcap_ser, min_n=min_n_mcap, mcap_valid=mcap_valid_ser, winsor=True,
    )
    _, df["dim_calm_v7_mcap"] = compute_dim_calm_v7_by_mcap(
        df["dim_pos_calm"], df["delta_bias"], valid_mask, mcap_ser,
        alpha=float(ortho_cfg.get("calm_alpha", 0.45)), min_n=min_n_mcap, mcap_valid=mcap_valid_ser, rank_method="max", clean_fallback=True,
    )

    t_dna = time.time()
    from score import stock_dna_core  # noqa: E402
    dna_dates = sorted(panel["trade_date"].astype(str).unique().tolist()) if len(panel) else []
    T_dna, S_dna = len(dna_dates), len(code6_list)
    if T_dna > 0 and S_dna > 0:
        d_map_dna, s_map_dna = {d: i for i, d in enumerate(dna_dates)}, {c: i for i, c in enumerate(code6_list)}
        s_idx_arr, t_idx_arr = panel["ts_code"].astype(str).str.slice(0, 6).map(s_map_dna), panel["trade_date"].astype(str).map(d_map_dna)
        ok_p = s_idx_arr.notna() & t_idx_arr.notna()
        ti_p, si_p, p_ok = t_idx_arr[ok_p].to_numpy(dtype=np.int32), s_idx_arr[ok_p].to_numpy(dtype=np.int32), panel.loc[ok_p]
        grids = []
        for col in ("open", "high", "low", "close", "vol"):
            g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
            g[ti_p, si_p] = p_ok[col].to_numpy(dtype=np.float32)
            grids.append(g)
        sec_to_id = {sc: i for i, sc in enumerate(sorted({str(sec_map.get(c) or "") for c in code6_list if sec_map.get(c)}))}
        l2_id_arr = np.array([sec_to_id.get(str(sec_map.get(c) or ""), -1) for c in code6_list], dtype=np.int32)
        dna_res = stock_dna_core.compute_dna_r3(*grids, l2_id_arr, dates=dna_dates, codes=code6_list, valid_stocks=valid_mask.to_numpy(dtype=bool), min_bars=MIN_BARS, event_lookback=260)
        dna_df = pd.DataFrame.from_dict(dna_res["summary"], orient="index").reindex(code6_list)
        for col_dna in dna_df.columns:
            df[col_dna] = dna_df[col_dna]
        dna_payload = {"ver": dna_res["ver"], "mkt_ctx": dna_res["mkt_ctx"], "events": dna_res["events"]}
        log("stock_dna_core R3 %d 只 / %.2fs" % (S_dna, time.time() - t_dna))
    else:
        dna_payload = {"ver": stock_dna_core.DNA_VER, "mkt_ctx": {"dates": [], "mkt_ret1": [], "mkt_ret5": [], "mkt_gb": [], "mkt_fade_share": [], "mkt_fy_share": []}, "events": {}}

    return df, {
        "kline_last": f"{end_ymd[:4]}-{end_ymd[4:6]}-{end_ymd[6:8]}", "n_rows": int(len(panel)),
        "n_valid": int(valid_mask.sum()), "n_amv_health": int(df["dim_amv_health"].notna().sum()),
        "n_amv_cs_ols20_mcap": int(df["dim_amv_cs_ols20_mcap"].notna().sum()), "dna_payload": dna_payload,
    }


def _grade_cascade(capped: float, th: Dict[str, float], rsn: str, allow_a: bool, ywl_pos_gate: bool, dim_ywl_trend: Optional[float], soft_note: str) -> Tuple[str, float, str]:
    if allow_a and capped >= th["A"]:
        ywl_f = _fnum(dim_ywl_trend)
        if ywl_pos_gate and np.isfinite(ywl_f) and ywl_f <= 0.0:
            return "B", capped, "左侧超跌分高(空头趋势限B级)" + soft_note
        return "A", capped, rsn
    if capped >= th["B"]:
        return "B", capped, rsn
    return ("C", capped, rsn) if capped >= th["C"] else ("D", capped, rsn)


def assign_grade_v3(
    score: float, ml_grade: str, broken_cap: bool, above_ma20: bool,
    close: float, lt_t1: float, st_t1: float, cap649_reasons: List[str],
    th: Dict[str, float], caps: Dict[str, float],
    cap699_reasons: Optional[List[str]] = None, cap779_reasons: Optional[List[str]] = None,
    st_cap: bool = False, d_cap_reasons: Optional[List[str]] = None, c_cap_reasons: Optional[List[str]] = None,
    broken_concept_soft: bool = False, broken_c_names: Optional[List[str]] = None,
    dim_ywl_trend: Optional[float] = None, grade_a_requires_ywl_pos: bool = False,
) -> Tuple[Optional[str], float, str]:
    if not np.isfinite(score):
        return None, np.nan, ""
    c_d = float(caps.get("d_hard", 34.9))
    c_st, c_brk, c_rsk = float(caps.get("st", c_d)), float(caps.get("broken", 49.9)), float(caps.get("risk", 64.9))
    c_df, c_nos = float(caps.get("dead_fish", 69.9)), float(caps.get("no_s", 77.9))
    s = float(np.clip(score, 0.0, 100.0))

    soft_note = ""
    if broken_concept_soft and not broken_cap:
        s = max(0.0, s - 8.0)
        c_nm = "、".join((broken_c_names or [])[:2])
        soft_note = f"（关联概念走坏：{c_nm}）" if c_nm else "（关联概念走坏）"

    if st_cap:
        return "D", round(min(s, c_st, c_d), 2), "ST股风控封顶"
    if d_cap_reasons:
        return "D", round(min(s, c_d), 2), "D级硬红线封顶：" + "、".join(d_cap_reasons)
    if broken_cap:
        s_adj = max(0.0, s - 15.0)
        if above_ma20:
            capped = round(min(s_adj, c_brk), 2)
            return ("C", capped, "所属行业走坏(C级)降级封顶") if capped >= th["C"] else ("D", round(min(capped, c_d), 2), "所属行业走坏(C级)分低降D")
        return "D", round(min(s_adj, c_d), 2), "所属行业走坏(C级)且跌破MA20"
    if c_cap_reasons:
        capped, rsn = round(min(s, c_brk), 2), "C级红线封顶：" + "、".join(c_cap_reasons)
        return ("C", capped, rsn) if capped >= th["C"] else ("D", round(min(capped, c_d), 2), rsn)
    if cap649_reasons:
        return _grade_cascade(round(min(s, c_rsk), 2), th, "硬红灯禁入S/A：" + "、".join(cap649_reasons) + soft_note, False, False, None, soft_note)
    if cap699_reasons:
        return _grade_cascade(round(min(s, c_df), 2), th, "禁入S级封顶：" + "、".join(cap699_reasons) + soft_note, True, grade_a_requires_ywl_pos, dim_ywl_trend, soft_note)
    if cap779_reasons:
        return _grade_cascade(round(min(s, c_nos), 2), th, "禁入S级封顶：" + "、".join(cap779_reasons) + soft_note, True, grade_a_requires_ywl_pos, dim_ywl_trend, soft_note)

    s_fin = round(s, 2)
    if s_fin >= th["S"] and ml_grade in ("S", "A") and np.isfinite(lt_t1) and close >= lt_t1 and np.isfinite(st_t1) and close >= 0.98 * st_t1:
        return "S", s_fin, "主线(S/A)+黄白线多头+锁仓冷静"
    if s_fin >= th["A"]:
        return _grade_cascade(s_fin, th, "多维正交强势(无硬红灯)" + soft_note, True, grade_a_requires_ywl_pos, dim_ywl_trend, soft_note)
    if s_fin >= th["B"]:
        return "B", s_fin, "中性观察" + soft_note
    return ("C", s_fin, "偏弱警戒" + soft_note) if s_fin >= th["C"] else ("D", s_fin, "弱势回避" + soft_note)


assign_grade_v4 = assign_grade_v3


_PF_FLOAT_COLS = (
    ("bias_w", 2), ("atr20_pct", 2), ("turn_10d", 2), ("llv60_ratio", 2), ("mcap_yi", 1),
    ("dim_ywl_bull_gated", 2), ("dim_amv_cs_ols20_mcap", 2), ("dim_calm_v7_mcap", 2),
    ("p04_smoothness", 1), ("p05_b1_peak_shrink_doji", 1), ("p05_shrink_ratio", 3),
    ("p14_brick_health", 1), ("p15_needle_slope_wash", 1),
    ("dna_r3_tox", 4), ("dna_r1_pct", 4), ("dna_r2_pct", 4), ("dna_r3_score", 1), ("sec_vol_pct", 4),
    ("close_raw", 3), ("amt_5d_wan", 1), ("cyq_winner", 4), ("cyq_poc", 2), ("cyq_overhang_15", 4),
    ("sr250_d_overhead", 4), ("flipped_support", 2),
)
_PF_BOOL_COLS = (
    ("is_dead_fish", "is_dead_fish"), ("is_centipede", "is_centipede"),
    ("f17_yin34_locked_3d", "f17_34_yin_locked_3d"), ("p02_s1_cool_20d", "p02_s1_cool_20d"),
    ("p02_s2_subpeak_yin", "p02_s2_subpeak_yin"), ("p02_s2_cool_10d", "p02_s2_cool_10d"),
    ("p02_s3_step_down", "p02_s3_step_down"), ("p02_s4_double_top_yin", "p02_s4_double_top_yin"),
    ("p02_s5_top_green_fat", "p02_s5_top_green_fat"), ("p02_hard_red", "p02_hard_red"),
    ("p03_has_down_keyk_20d", "p03_has_down_keyk_20d"), ("p03_pit_rim_hold", "p03_pit_rim_hold"),
    ("dna_drift_alarm", "dna_drift_alarm"), ("is_limit_down", "is_limit_down"),
    ("support_flip_hold", "support_flip_hold"), ("f07_stop_sweet_v61", "f07_stop_sweet_v61"),
    ("f04_break_qual_v61", "f04_break_qual_v61"),
)
_PF_INT_COLS = (
    ("centipede_score", "centipede_score", 0), ("wave_stage", "f02_wave_stage", 0),
    ("mcap_tier", "mcap_tier", 0), ("p02_days_since_s1", "p02_days_since_s1", -1),
    ("p02_s1_cool_rem", "p02_s1_cool_rem", 0), ("p13_brick_pattern_type", "p13_brick_pattern_type", 0),
    ("dna_idio_akill_120", "dna_idio_akill_120", 0), ("dna_victim_akill_120", "dna_victim_akill_120", 0),
    ("dna_idio_fbrk_250", "dna_idio_fbrk_250", 0),
)
_PF_STR_COLS = (
    ("p02_s1_trigger_date", ""), ("dna_badge", ""), ("sec_vol_badge", ""),
    ("dna_ver", "r3_v1"), ("sr250_overhead_src", ""),
)


def compose(uni: pd.DataFrame, cfg: Dict[str, Any], dna_events_out: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    codes = uni["code6"].tolist()
    asof = latest_amv_date()
    ml_df, ml_meta = compute_mainline_dim(uni, load_mainline_doc())
    pf_df, pf_meta = compute_price_amv_dims(uni, ml_df, asof, cfg)

    dim_order = ["mainline", "ywl_trend", "amv_health", "pos_calm"]
    dims_raw = pd.DataFrame({
        "mainline": ml_df["dim_mainline"], "ywl_trend": pf_df["dim_ywl_trend"],
        "amv_health": pf_df["dim_amv_health"], "pos_calm": pf_df["dim_pos_calm"],
    }, index=pd.Index(codes, name="code6"))

    valid_bars = pf_df["valid_bars"].fillna(False).to_numpy(dtype=bool)
    n_dims_arr = dims_raw[dim_order].notna().sum(axis=1).to_numpy(dtype=int)
    d_ml, d_ywl, d_amv, d_pos = (dims_raw[k].fillna(50.0).to_numpy(dtype=np.float64) for k in dim_order)
    delta_bias = pf_df["delta_bias"].fillna(0.0).to_numpy(dtype=np.float64)

    w_cfg = cfg["weights"]
    w_ml, w_ywl, w_amv, w_pos = float(w_cfg["mainline"]), float(w_cfg["ywl_trend"]), float(w_cfg["amv_health"]), float(w_cfg["pos_calm"])
    zg_cfg = cfg.get("zg_v4") or DEFAULT_CONFIG["zg_v4"]
    c_mode, df_mode = str(zg_cfg.get("centipede_mode", "cap649")), str(zg_cfg.get("dead_fish_mode", "cap699"))
    trap_mode, turn_mode = str(zg_cfg.get("trap_mode", "f17_locked3d_649")), str(zg_cfg.get("turn_mode", "turn10d_779"))
    dbl_mode, st_cap_en = str(zg_cfg.get("doubled_60d_mode", "cap649")), bool(zg_cfg.get("st_cap_enabled", True))
    v5_cfg = cfg.get("v5") or DEFAULT_CONFIG["v5"]
    v6_cfg = cfg.get("v6") or DEFAULT_CONFIG["v6"]
    v5_enabled, v6_enabled = bool(v5_cfg.get("enabled", True)), bool(v6_cfg.get("enabled", True))
    v6_new5_soft_cap = v6_enabled and bool(v6_cfg.get("new5_p02_soft_cap_enabled", True))
    v6_new5_cap_val = float(v6_cfg.get("new5_p02_soft_cap", 64.9))

    c_scores = pd.to_numeric(pf_df["centipede_score"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    if c_mode == "pen_lin":
        c_lo, c_hi = float(zg_cfg.get("centipede_soft_lo", 40.0)), float(zg_cfg.get("centipede_soft_hi", 80.0))
        delta_cent = float(zg_cfg.get("centipede_soft_max_pen", -15.0)) * np.clip((c_scores - c_lo) / max(1e-6, c_hi - c_lo), 0.0, 1.0)
    else:
        delta_cent = np.zeros(len(codes), dtype=np.float64)

    total_raw = np.where(valid_bars, w_ml * d_ml + w_ywl * d_ywl + w_amv * d_amv + w_pos * d_pos + delta_bias + delta_cent, np.nan)
    w_in = w_ywl + w_amv + w_pos
    inner_raw = np.where(valid_bars & (w_in > 0), np.clip((w_ywl * d_ywl + w_amv * d_amv + w_pos * d_pos) / w_in + delta_bias + delta_cent, 0.0, 100.0), np.nan)
    q_raw = np.where(valid_bars, np.clip(0.35 * d_ml + 0.25 * d_ywl + 0.40 * d_amv, 0.0, 100.0), np.nan)

    ortho_cfg = v6_cfg.get("ortho_v7") or DEFAULT_CONFIG["v6"]["ortho_v7"]
    ortho_iw = ortho_cfg.get("inner_weights") or DEFAULT_CONFIG["v6"]["ortho_v7"]["inner_weights"]
    wb_o, wa_o, wc_o = float(ortho_iw.get("bull_gated", 0.20)), float(ortho_iw.get("amv_cs_ols20_mcap", 0.40)), float(ortho_iw.get("calm_v7_mcap", 0.40))
    wml_o, p02_cap_o = float(ortho_cfg.get("mainline_weight", 0.25)), float(ortho_cfg.get("p02_soft_cap", 64.9))
    d_bull_g, d_amv_mcap, d_calm_mcap = (
        pd.to_numeric(pf_df[k], errors="coerce").fillna(50.0).to_numpy(dtype=np.float64) if k in pf_df.columns else np.full(len(codes), 50.0)
        for k in ("dim_ywl_bull_gated", "dim_amv_cs_ols20_mcap", "dim_calm_v7_mcap")
    )
    ortho_inner_raw = np.where(valid_bars, np.clip(wb_o * d_bull_g + wa_o * d_amv_mcap + wc_o * d_calm_mcap + delta_cent, 0.0, 100.0), np.nan)
    ortho_full_raw = np.where(valid_bars, wml_o * d_ml + (1.0 - wml_o) * ortho_inner_raw, np.nan)
    if bool(v6_cfg.get("promote_ortho_v7_core", True)):
        total_raw = np.where(valid_bars, np.clip(ortho_full_raw + delta_bias, 0.0, 100.0), np.nan)
        inner_raw = np.where(valid_bars, np.clip(ortho_inner_raw + delta_bias, 0.0, 100.0), np.nan)

    grade_a_bull_gate = bool(v6_cfg.get("grade_a_requires_ywl_pos", True))
    red_cfg = v6_cfg.get("redlines") or {}
    px_d_cap, px_c_cap, px_warn = float(red_cfg.get("price_d_cap", 1.05)), float(red_cfg.get("price_c_cap", 1.50)), float(red_cfg.get("price_warn", 2.00))
    amt_c_cap, amt_warn = float(red_cfg.get("amt5d_c_cap_wan", 1000.0)), float(red_cfg.get("amt5d_warn_wan", 3000.0))
    t1d_cap, t1d_warn, t10d_cap = float(red_cfg.get("turn1d_cap", 0.20)), float(red_cfg.get("turn1d_warn", 0.15)), float(red_cfg.get("turn10d_cap", 1.50))

    th = cfg.get("grade_thresholds") or DEFAULT_CONFIG["grade_thresholds"]
    caps = cfg.get("caps") or DEFAULT_CONFIG["caps"]
    names = load_name_map()
    out = uni.copy().set_index("code6")
    out["name"] = [names.get(c, c) for c in codes]

    r20_ser = pd.to_numeric(pf_df["ret_20d"], errors="coerce") if "ret_20d" in pf_df.columns else pd.Series(np.nan, index=pf_df.index)
    rs_in_sec = r20_ser.reindex(out.index).where(valid_bars).groupby(out["sector_code"]).rank(pct=True, method="average")

    pf_rows = pf_df.to_dict("index")
    ml_rows = ml_df.to_dict("index")
    cols_acc: Dict[str, List[Any]] = {k: [] for k in (
        "grade", "grade_reason", "score", "q_quality", "pos_tag", "action_tag", "risk_flags", "zg_flags", "is_st",
        "score_in_sector_v5", "sector_pinch", "sector_tags", "strat_scores", "strat_tags", "v5_quick_tags",
        "f14_left_signal", "score_clean_v6", "grade_clean_v6", "score_ortho_v7", "grade_ortho_v7",
        "score_ortho_v7_inner", "left_side_high_score", "advisory_flags",
    )}
    v6_new5_capped_cnt = 0
    cap_counts = {k: 0 for k in (
        "st", "broken", "m2b_bias18", "m3a_highpos", "f4c_stall3d", "sr3b_iso_spike", "low_dims",
        "centipede", "yin34_3d", "yin34_broad_3d", "s1_bear", "doubled_60d", "dead_fish", "turn_high",
    )}

    for idx_i, c in enumerate(codes):
        pr, mr = pf_rows.get(c) or {}, ml_rows.get(c) or {}
        vb = bool(valid_bars[idx_i])
        def _pb(k: str, default: bool = False) -> bool:
            v = pr.get(k)
            return bool(v) if (v is not None and pd.notna(v)) else default
        def _pf(k: str, default: float = np.nan) -> float:
            v = pr.get(k)
            return float(v) if (v is not None and pd.notna(v)) else default

        sc_val = float(total_raw[idx_i])
        st_flag = is_st_name(names.get(c, ""))
        cols_acc["is_st"].append(st_flag)
        brk = bool(mr.get("broken_cap"))
        m2b, m3a, f4c, sr3b = _pb("m2b_bias18"), _pb("m3a_highpos"), _pb("f4c_stall3d"), _pb("sr3b_iso_spike")
        low_d = bool(n_dims_arr[idx_i] < 3)
        is_cent, is_df = _pb("is_centipede"), _pb("is_dead_fish")
        is_y34_3d, is_f17_3d = _pb("is_34_yin_trap_3d"), _pb("f17_34_yin_locked_3d")
        is_s1_3d, is_s1_5d = _pb("is_s1_top_bear_3d"), _pb("is_s1_top_bear_5d")
        t10_ok, ty3_ok, nd60 = _pb("turn_ok_38", True), _pb("turn_yang3_ok", True), _pb("not_doubled_60d", True)
        dbl60 = not nd60
        if is_y34_3d and vb:
            cap_counts["yin34_broad_3d"] += 1

        cap649_rsn, cap699_rsn, cap779_rsn, d_cap_rsn, c_cap_rsn, adv_flags = [], [], [], [], [], []
        def _cap(cond: bool, dst: Optional[List[str]], lbl: str, ck: str = "") -> None:
            if cond:
                if dst is not None and lbl:
                    dst.append(lbl)
                if ck and vb:
                    cap_counts[ck] += 1

        st_cap_hit = bool(st_cap_en and st_flag)
        _cap(st_cap_hit, None, "", "st")
        _cap(brk, None, "", "broken")
        for cond, lbl, ck in (
            (m2b, "白线乖离>18%", "m2b_bias18"), (m3a, "ZG高位红线", "m3a_highpos"),
            (f4c, "高位放量滞涨", "f4c_stall3d"), (sr3b, "弱板孤立暴涨", "sr3b_iso_spike"),
            (low_d, "有效维<3", "low_dims"),
        ):
            _cap(cond, cap649_rsn, lbl, ck)

        cent_cap = bool(c_mode == "cap649" and is_cent)
        _cap(cent_cap, cap649_rsn, "蜈蚣图", "centipede")
        trap_cap = active_yin34 = False
        if trap_mode in ("f17_locked3d_649", "union3d_649"):
            y_hit, y_lbl = (is_f17_3d, "突破口3/4阴量假突破") if trap_mode == "f17_locked3d_649" else (is_y34_3d, "3/4阴量假突破")
            if y_hit:
                _cap(True, cap649_rsn, y_lbl, "yin34_3d")
                trap_cap = active_yin34 = True
            if is_s1_3d:
                _cap(True, cap649_rsn, "高位放量长阴", "s1_bear")
                trap_cap = True
        elif trap_mode == "s1_5d_649" and is_s1_5d:
            _cap(True, cap649_rsn, "高位放量长阴", "s1_bear")
            trap_cap = True
        dbl_cap = bool(dbl_mode == "cap649" and dbl60)
        _cap(dbl_cap, cap649_rsn, "60日翻倍高位", "doubled_60d")
        if df_mode in ("cap699", "cap779"):
            _cap(is_df, cap699_rsn if df_mode == "cap699" else cap779_rsn, "低波死鱼", "dead_fish")
        turn_cap = bool((turn_mode == "turn10d_779" and not t10_ok) or (turn_mode == "ty3_779" and not ty3_ok))
        if turn_cap:
            _cap(True, cap779_rsn, "10日换手>=38%" if turn_mode == "turn10d_779" else "3阳换手>=38%", "turn_high")

        cr_v, a5_v, t1d_v, t10f_v = _pf("close_raw"), _pf("amt_5d_wan"), _pf("turn_1d_frac"), _pf("turn_10d_frac")
        dt_hit, yz_zt, fg_zt, short_ipo = _pb("is_limit_down"), _pb("is_yizi_zt"), _pb("is_feng_zt"), _pb("is_short_ipo")
        zb5_hit, ak_hit, yg_hit = _pb("zhaban_5d"), _pb("akill_now"), _pb("f20_yaogu_ashar")
        p02_s1_c, p02_s2_c, p02_s4_c = _pb("p02_s1_cool_20d"), _pb("p02_s2_cool_10d"), _pb("p02_s4_double_top_yin")
        p02_hr_c = bool(_pb("p02_hard_red") or p02_s1_c or p02_s2_c or p02_s4_c)
        turn_hi = (np.isfinite(t1d_v) and t1d_v >= t1d_cap) or (np.isfinite(t10f_v) and t10f_v >= t10d_cap)
        if np.isfinite(cr_v) and cr_v > 0:
            (d_cap_rsn if cr_v < px_d_cap else (c_cap_rsn if cr_v < px_c_cap else adv_flags)).append("面值退市红线" if cr_v < px_d_cap else ("低价面值风险" if cr_v < px_c_cap else "低价警惕")) if cr_v < px_warn else None
        if dt_hit:
            d_cap_rsn.append("跌停锁死")
        if np.isfinite(a5_v) and 0 < a5_v < amt_warn:
            (c_cap_rsn if a5_v < amt_c_cap else adv_flags).append("流动性枯竭" if a5_v < amt_c_cap else "低流动性提示")
        for cond, lbl in (
            (p02_s1_c, "出货冷却期"), (p02_s2_c, "次高点巨阴"), (p02_s4_c, "双头巨量阴"),
            (p02_hr_c and not (p02_s1_c or p02_s2_c or p02_s4_c), "出货冷却期"), (short_ipo, "次新样本不足"),
            (turn_hi, "天量换手派发"), (zb5_hit, "近5日炸板"), (yg_hit, "连板妖股防A杀"), (ak_hit, "短期A杀中"), (yz_zt, "一字不可买"),
        ):
            if cond:
                cap649_rsn.append(lbl)
        if yz_zt or fg_zt:
            adv_flags.append("一字不可买" if yz_zt else "涨停慎追")
        if (not turn_hi) and np.isfinite(t1d_v) and t1d_v >= t1d_warn:
            adv_flags.append("换手过热")

        c_now_i, lt_now_i, st_now_i, ywl_now_v = _pf("close"), _pf("lt_t1"), _pf("st_t1"), _pf("dim_ywl_trend")
        above_ma20_i = _pb("above_ma20")
        ml_grade_i = str(mr.get("mainline_grade", "D"))
        g, sc_fin, rsn = assign_grade_v4(
            sc_val, ml_grade_i, brk, above_ma20_i, c_now_i, lt_now_i, st_now_i, cap649_rsn, th, caps,
            cap699_reasons=cap699_rsn, cap779_reasons=cap779_rsn, st_cap=st_cap_hit,
            d_cap_reasons=d_cap_rsn, c_cap_reasons=c_cap_rsn,
            broken_concept_soft=bool(mr.get("broken_concept_soft")),
            broken_c_names=list(mr.get("broken_c_names") or []) if isinstance(mr.get("broken_c_names"), list) else [],
            dim_ywl_trend=ywl_now_v, grade_a_requires_ywl_pos=grade_a_bull_gate,
        )
        cols_acc["grade"].append(g)
        cols_acc["score"].append(sc_fin)
        cols_acc["grade_reason"].append(rsn)
        cols_acc["left_side_high_score"].append(bool("左侧超跌分高" in rsn))
        cols_acc["advisory_flags"].append(adv_flags)

        qv = float(q_raw[idx_i])
        if np.isfinite(qv):
            if st_cap_hit or brk:
                qv = min(qv, float(caps.get("broken", 49.9)))
            if low_d:
                qv = min(qv, float(caps.get("risk", 64.9)))
            cols_acc["q_quality"].append(round(qv, 2))
        else:
            cols_acc["q_quality"].append(np.nan)

        above_lt_i = bool(np.isfinite(c_now_i) and np.isfinite(lt_now_i) and c_now_i >= lt_now_i)
        psb_ok = above_lt_i and (not p02_hr_c) and (_pf("usr_now", 0.0) < 0.45) and (not _pb("zhaban_today"))
        hard_x_hit = bool(st_cap_hit or d_cap_rsn or f4c or sr3b or cent_cap or trap_cap)
        if not vb:
            pt, at = "", ""
        elif m2b or m3a or dbl_cap:
            pt, at = "O", "O"
        elif brk or hard_x_hit:
            pt, at = "X", ("X" if hard_x_hit else "")
        elif _pb("s2_valid_breakout") and psb_ok:
            pt, at = "B", "B"
        elif _pb("s3_breakout_pullback") and psb_ok:
            pt, at = "P", "P"
        elif _pb("s1_near_resist"):
            pt, at = "R", "R"
        elif _pb("m4_ywl_pullback") and psb_ok:
            pt, at = "S", "S"
        else:
            pt, at = "N", ""
        cols_acc["pos_tag"].append(pt)
        cols_acc["action_tag"].append(at)

        rflags: List[str] = (["ST股"] if st_flag else []) + list(dict.fromkeys(d_cap_rsn + c_cap_rsn))
        zflags: List[str] = ["ST"] if st_flag else []
        for cond, r_lbl, z_lbl in (
            (f4c, "高位放量滞涨", ""), (sr3b, "弱板孤立暴涨", ""),
            (is_cent, "蜈蚣图", "蜈"),
            (active_yin34, "突破口3/4阴量假突破" if trap_mode == "f17_locked3d_649" else "3/4阴量假突破", "假"),
            (is_s1_3d or (trap_mode == "s1_5d_649" and is_s1_5d), "高位放量长阴", "假"),
            (dbl60, "60日翻倍高位", "高"), (turn_cap, "换手发散>=38%", "散"),
            (is_df, "低波死鱼", "慢"), (_pb("v1_unreclaimed"), "V1巨阴未复", ""),
        ):
            if cond:
                if r_lbl and r_lbl not in rflags:
                    rflags.append(r_lbl)
                if z_lbl and z_lbl not in zflags:
                    zflags.append(z_lbl)
        for _rf in ("天量换手派发", "近5日炸板", "连板妖股防A杀", "短期A杀中", "次新样本不足"):
            if _rf in cap649_rsn and _rf not in rflags:
                rflags.append(_rf)
        cols_acc["risk_flags"].append(rflags)
        cols_acc["zg_flags"].append(zflags)

        def _soft_cap(sc_v: float, g_v: Optional[str], cap_v: float) -> Tuple[float, Optional[str]]:
            sc_c = round(min(float(sc_v), cap_v), 2)
            return sc_c, (("B" if sc_c >= th["B"] else ("C" if sc_c >= th["C"] else "D")) if g_v in ("S", "A") else g_v)

        if v6_new5_soft_cap and vb and np.isfinite(sc_fin) and p02_hr_c:
            sc_clean, g_clean = _soft_cap(sc_fin, g, v6_new5_cap_val)
            v6_new5_capped_cnt += int(sc_clean < float(sc_fin))
        else:
            sc_clean, g_clean = sc_fin, g
        cols_acc["score_clean_v6"].append(sc_clean)
        cols_acc["grade_clean_v6"].append(g_clean)
        g_o, sc_o, _ = assign_grade_v4(float(ortho_full_raw[idx_i]), ml_grade_i, brk, above_ma20_i, c_now_i, lt_now_i, st_now_i, cap649_rsn, th, caps, cap699_reasons=cap699_rsn, cap779_reasons=cap779_rsn, st_cap=st_cap_hit)
        if vb and np.isfinite(sc_o) and p02_hr_c:
            sc_o, g_o = _soft_cap(sc_o, g_o, p02_cap_o)
        cols_acc["score_ortho_v7"].append(sc_o)
        cols_acc["grade_ortho_v7"].append(g_o)
        sc_o_in = float(ortho_inner_raw[idx_i])
        if vb and np.isfinite(sc_o_in):
            for cond, cv in ((st_cap_hit, float(caps.get("st", 49.9))), (bool(cap649_rsn or p02_hr_c), p02_cap_o), (bool(cap699_rsn), float(caps.get("dead_fish", 69.9))), (bool(cap779_rsn), float(caps.get("no_s", 77.9)))):
                if cond:
                    sc_o_in = min(sc_o_in, cv)
            cols_acc["score_ortho_v7_inner"].append(round(float(np.clip(sc_o_in, 0.0, 100.0)), 2))
        else:
            cols_acc["score_ortho_v7_inner"].append(np.nan)

        if v5_enabled and vb and np.isfinite(sc_fin):
            dip_v = float(mr.get("days_in_pool") or 0.0)
            rs_s_v = float(rs_in_sec.at[c]) if pd.notna(rs_in_sec.at[c]) else np.nan
            ws_v = int(pr["f02_wave_stage"]) if (pr.get("f02_wave_stage") is not None and pd.notna(pr.get("f02_wave_stage"))) else 0
            f14_hit = _pb("f14_macd_bot_div")
            if f14_hit and (yg_hit or p02_hr_c or (np.isfinite(_pf("dna_r3_tox")) and _pf("dna_r3_tox") >= 0.90)):
                f14_hit = False
            row_f = {
                **pr,
                "v5_base": sc_fin, "inner_base": float(inner_raw[idx_i]) if np.isfinite(inner_raw[idx_i]) else sc_fin,
                "above_lt": above_lt_i, "dim_ywl_trend": ywl_now_v, "turn_1d_frac": t1d_v,
                "f02_wave_stage": ws_v, "f17_34_yin_locked_3d": is_f17_3d,
                "f19_late_laggard": bool((dip_v > 25.0 or str(mr.get("mainline_state", "")) == "BROKEN_EXIT") and ws_v <= 1 and np.isfinite(rs_s_v) and rs_s_v < 0.40),
                "f20_yaogu_ashar": yg_hit, "mcap_tier": int(pr["mcap_tier"]) if (pr.get("mcap_tier") is not None and pd.notna(pr.get("mcap_tier"))) else MCAP_TIER_SMALL,
                "ml_is_sa": ml_grade_i in ("S", "A"), "is_dead_fish": is_df, "is_centipede": is_cent,
                "is_s1_top_bear_3d": is_s1_3d, "broken_cap": brk, "is_st": st_cap_hit,
                "any_cap649_v3": (m2b or m3a or f4c or sr3b or low_d), "not_doubled_60d": nd60,
                "rs_in_sec_rank": rs_s_v, "p02_s1_cool_20d": p02_s1_c, "p02_s2_cool_10d": p02_s2_c,
                "p02_s4_double_top_yin": p02_s4_c, "p02_hard_red": p02_hr_c,
            }
            v5_res = compute_v5_row_scores(row_f, cfg)
            for k_v5 in ("score_in_sector_v5", "sector_pinch", "sector_tags", "strat_scores", "strat_tags", "v5_quick_tags"):
                cols_acc[k_v5].append(v5_res[k_v5])
            cols_acc["f14_left_signal"].append(bool(f14_hit and not st_flag))
        else:
            for k_v5, empty_v in (("score_in_sector_v5", np.nan), ("sector_pinch", ""), ("sector_tags", []), ("strat_scores", {}), ("strat_tags", {}), ("v5_quick_tags", []), ("f14_left_signal", False)):
                cols_acc[k_v5].append(empty_v)

    for k, vals in cols_acc.items():
        out[k] = vals
    out["score_in_sector"] = np.round(inner_raw, 2)
    for col, dec in _PF_FLOAT_COLS:
        out[col] = pd.to_numeric(pf_df[col], errors="coerce").round(dec) if col in pf_df.columns else np.nan
    for dst, src in _PF_BOOL_COLS:
        out[dst] = pf_df[src].fillna(False).astype(bool) if src in pf_df.columns else False
    for dst, src, fill_v in _PF_INT_COLS:
        out[dst] = pd.to_numeric(pf_df[src], errors="coerce").fillna(fill_v).astype(int) if src in pf_df.columns else fill_v
    for col, fill_s in _PF_STR_COLS:
        out[col] = pf_df[col].fillna(fill_s).astype(str) if col in pf_df.columns else fill_s
    for k in dim_order:
        out["dim_" + k] = dims_raw[k].round(2)
    for dst, src in (("mainline_grade", "mainline_grade"), ("mainline_state", "mainline_state"), ("mainline_label", "mainline_label"), ("best_ml_code", "best_ml_code"), ("stock_role", "role_label")):
        out[dst] = ml_df[src]
    out["n_dims"] = n_dims_arr
    out["above_lt"] = (pd.to_numeric(pf_df["close"], errors="coerce") >= pd.to_numeric(pf_df["lt_t1"], errors="coerce")).fillna(False).astype(bool)
    out["broken_primary"] = ml_df["broken_primary"].astype(bool) if "broken_primary" in ml_df.columns else False
    out["broken_concept_soft"] = ml_df["broken_concept_soft"].astype(bool) if "broken_concept_soft" in ml_df.columns else False
    out["broken_c_names"] = ml_df["broken_c_names"] if "broken_c_names" in ml_df.columns else [[] for _ in range(len(out))]
    out["mainline_ver"] = ml_df["mainline_ver"].astype(str) if "mainline_ver" in ml_df.columns else "v3"
    out = out.reset_index()

    scored = out[out["score"].notna()].copy()
    scored["_g_ord"] = scored["grade"].map({"S": 4, "A": 3, "B": 2, "C": 1, "D": 0}).fillna(-1).astype(int)
    scored["_in_sc"] = pd.to_numeric(scored["score_in_sector"], errors="coerce").fillna(-1.0)
    scored = scored.sort_values(["_g_ord", "score", "_in_sc", "code6"], ascending=[False, False, False, True])
    scored["rank"] = np.arange(1, len(scored) + 1, dtype=int)
    for r_dst, r_src in (("rank_in_sector", "score_in_sector"), ("rank_in_sector_v5", "score_in_sector_v5")):
        rk = scored[r_src].groupby(scored["sector_code"]).rank(ascending=False, method="min")
        scored[r_dst] = rk.where(scored[r_src].notna()).astype("Int64")
    out = out.merge(scored[["code6", "rank", "rank_in_sector", "rank_in_sector_v5"]], on="code6", how="left")
    out = out.sort_values(["rank", "score_in_sector", "code6"], ascending=[True, False, True], na_position="last").reset_index(drop=True)

    cov = {
        "universe": int(len(out)), "scored": int(out["score"].notna().sum()),
        "dims": {k: int(out["dim_" + k].notna().sum()) for k in dim_order},
        "caps": cap_counts, "action_tags": int((out["action_tag"] != "").sum()),
        "reweight": {
            "mode": "neutral_fill_50", "stocks_with_missing_dim": int((out["n_dims"] < len(dim_order)).sum()),
            "by_n_dims": {str(k): int(v) for k, v in out["n_dims"].value_counts().sort_index().items()},
            "missing_dim_counts": {k: int(out["dim_" + k].isna().sum()) for k in dim_order},
        },
    }
    s_ser = out["score"].dropna()
    dist: Dict[str, float] = {**{f"p{q}": round(float(np.percentile(s_ser, q)), 2) for q in (10, 25, 50, 75, 90)}, "min": round(float(s_ser.min()), 2), "max": round(float(s_ser.max()), 2), "mean": round(float(s_ser.mean()), 2)} if len(s_ser) else {}
    grades = {k: int(v) for k, v in out["grade"].value_counts().items()} if out["grade"].notna().any() else {}
    v6_badges_cfg = v6_cfg.get("badges") or DEFAULT_CONFIG["v6"]["badges"]
    generated_at_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    dna_payload = pf_meta.get("dna_payload") or {}
    dna_ver = str(dna_payload.get("ver") or "r3_v1")
    dna_events = dna_payload.get("events") or {}
    dna_mkt_ctx = dna_payload.get("mkt_ctx") or {"dates": [], "mkt_ret1": [], "mkt_ret5": [], "mkt_gb": [], "mkt_fade_share": [], "mkt_fy_share": []}
    dna_tox_s = out["dna_r3_tox"].fillna(-1.0)
    if dna_events_out is not None:
        dna_events_out.clear()
        dna_events_out.update({"meta": {"asof": asof, "generated_at": generated_at_str, "ver": dna_ver, "n_stocks": int(len(out))}, "mkt_ctx": dna_mkt_ctx, "events": dna_events})

    return {
        "meta": {
            "version": int(cfg.get("version", 6)), "profile": str(cfg.get("profile", "strict")),
            "generated_at": generated_at_str, "asof": asof,
            "caliber": (
                "v6板块P02排雷+精纯池软封顶+6项完美图形徽章：继承v5四维正交底座与6战法骨架（P02不进is_ox、不动旧5战法排位）；"
                "板块核心分叠加P02 S1 20日冷却锁与双头巨量阴(扣20封顶<=44.9)；精纯池默认对P02软封顶64.9(不硬拦)；"
                "350日预拉精确现算P03/P04/P05/P13/P14/P15大白话徽章"
            ),
            "weights": cfg["weights"], "grade_cutoffs": [th["S"], th["A"], th["B"], th["C"]],
            "grade_labels": cfg.get("grade_labels") or ["S", "A", "B", "C", "D"],
            "coverage": cov, "distribution": dist, "grades": grades,
            "pos_tags": {k: int(v) for k, v in out["pos_tag"].value_counts().items() if k},
            "v5": {
                "enabled": v5_enabled, "spec_version": str(v5_cfg.get("spec_version", "v5.0-frozen-IS-rev2")),
                "new5_clean_use_base_only": bool(v5_cfg.get("new5_clean_use_base_only", True)),
                "trap_mode": trap_mode, "f17_locked_3d": int(cap_counts["yin34_3d"]),
                "yin34_broad_3d": int(cap_counts["yin34_broad_3d"]), "f14_left_count": int(out["f14_left_signal"].sum()),
                "sector_pinch_counts": {k: int(v) for k, v in out["sector_pinch"].value_counts().items() if k},
                "wave_stage_counts": {str(k): int(v) for k, v in out["wave_stage"].value_counts().sort_index().items()},
            },
            "v6": {
                "enabled": v6_enabled, "spec_version": str(v6_cfg.get("spec_version", "v6.0-frozen-IS-p2")),
                "kline_lookback_days": int(v6_cfg.get("kline_lookback_days", KLINE_LOOKBACK_DAYS)),
                **{k: bool(v6_cfg.get(k, dv)) for k, dv in (("sector_p02_enabled", True), ("old5_p02_soft_cap_enabled", False), ("new5_p02_soft_cap_enabled", True), ("p14_in_score", False), ("p16_in_sector_core", False))},
                "new5_p02_soft_cap": v6_new5_cap_val, "new5_soft_capped_count": int(v6_new5_capped_cnt),
                **{k: int(out[col].sum()) for k, col in (("p02_s1_cool_20d_count", "p02_s1_cool_20d"), ("p02_s2_cool_10d_count", "p02_s2_cool_10d"), ("p02_s3_count", "p02_s3_step_down"), ("p02_s4_count", "p02_s4_double_top_yin"), ("p02_hard_red_count", "p02_hard_red"), ("p02_s5_count", "p02_s5_top_green_fat"), ("p03_pit_hold_count", "p03_pit_rim_hold"), ("p03_down_keyk_count", "p03_has_down_keyk_20d"))},
                **{k: int((out[col].fillna(-1.0) >= thr).sum()) for k, col, thr in (("p04_smooth_ge65_count", "p04_smoothness", float(v6_badges_cfg.get("p04_min", 65.0))), ("p05_doji_ge70_count", "p05_b1_peak_shrink_doji", float(v6_badges_cfg.get("p05_min", 70.0))), ("p14_health_ge70_count", "p14_brick_health", 70.0), ("p14_health_ge80_count", "p14_brick_health", float(v6_badges_cfg.get("p14_min", 80.0))), ("p15_needle_ge65_count", "p15_needle_slope_wash", float(v6_badges_cfg.get("p15_min", 65.0))))},
                "p13_type_counts": {str(k): int(v) for k, v in out["p13_brick_pattern_type"].value_counts().sort_index().items() if int(k) > 0},
                "centipede_pstd_10cm": float(zg_cfg.get("centipede_pstd_10cm", 2.0)), "centipede_pstd_20cm": float(zg_cfg.get("centipede_pstd_20cm", 3.2)),
                "ortho_v7": {
                    "enabled": bool(ortho_cfg.get("enabled", True)), "shadow_only": bool(ortho_cfg.get("shadow_only", True)),
                    "spec_version": str(ortho_cfg.get("spec_version", "ortho-v7-mcap-k1-20-40-40")),
                    "n_scored": int(out["score_ortho_v7"].notna().sum()), "n_amv_cs_ols20_mcap": int(pf_meta.get("n_amv_cs_ols20_mcap", 0)),
                    "grades": {k: int(v) for k, v in out["grade_ortho_v7"].value_counts().items()} if out["grade_ortho_v7"].notna().any() else {},
                },
            },
            "dna": {
                "ver": dna_ver, "n_valid": int(out["dna_r3_tox"].notna().sum()),
                "high_risk_ge90": int((dna_tox_s >= 0.90).sum()), "warn_80_90": int(((dna_tox_s >= 0.80) & (dna_tox_s < 0.90)).sum()),
                "high_vol_sec_ge80": int((out["sec_vol_pct"].fillna(-1.0) >= 0.80).sum()),
                "drift_alarm_count": int(out["dna_drift_alarm"].sum()), "events_stocks": int(len(dna_events)),
            },
            "sources": {
                "mainline": "%s（asof=%s，大盘AMV=%s）" % ("data/panel/amv_mainline_v3_latest.json" if str(ml_meta.get("ver") or "v3") == "v3" else "data/panel/amv_mainline_latest.json", ml_meta.get("asof"), ml_meta.get("amv_regime")),
                "ywl_trend": "track_pool.db + app/lib/indicators.py::yellow_white_lines（K线至 %s）" % pf_meta.get("kline_last"),
                "amv_health": "amv_board.db::stock_amv（IS冻结OLS去偏残差，覆盖 %d 只；stock_flow 0%% 影子期）" % pf_meta.get("n_amv_health", 0),
            },
        },
        "rows": json.loads(out.to_json(orient="records", force_ascii=False)),
    }


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def main() -> int:
    ap = argparse.ArgumentParser(description="个股四维正交实战打分引擎 v3（沪深全 A · 收盘后一次）")
    for flags, kw in (
        (("--data-dir",), {"default": None, "help": "数据目录（默认 PANEL_V2_DATA_DIR 或 <WS>/data）"}),
        (("--panel-dir",), {"default": None, "help": "面板产物目录（默认 <data-dir>/panel）"}),
        (("--asof", "--date"), {"dest": "asof", "default": None, "help": "目标交易日 YYYY-MM-DD 或 YYYYMMDD"}),
        (("--limit",), {"type": int, "default": 0, "help": "只算前 N 只（联调用；0=全沪深 A）"}),
        (("--out",), {"default": None, "help": "产物目录（默认 <data-dir>/panel_v2/score）"}),
        (("--config",), {"default": str(CONFIG_PATH)}),
        (("--calibrate",), {"action": "store_true", "help": "兼容保留参数（沿用动态阈值）"}),
        (("--refresh-val",), {"action": "store_true", "help": "兼容保留参数（已停用外部估值爬取）"}),
        (("--no-write",), {"action": "store_true", "help": "只算不落盘（联调）"}),
    ):
        ap.add_argument(*flags, **kw)
    args = ap.parse_args()
    configure_paths(data_dir=Path(args.data_dir) if args.data_dir else None, panel_dir=Path(args.panel_dir) if args.panel_dir else None, asof=args.asof)
    cfg = load_config(Path(args.config))
    out_dir = Path(args.out).expanduser().resolve() if args.out else (DATA_DIR / "panel_v2" / "score")
    t_all = time.time()
    uni = load_universe()
    if args.limit:
        uni = uni.head(args.limit).copy()
    log("股票池 %d 只沪深A（二级行业 %d 个）" % (len(uni), uni["sector_code"].nunique()))
    dna_events_doc: Dict[str, Any] = {}
    payload = compose(uni, cfg, dna_events_out=dna_events_doc)
    meta, cov = payload["meta"], payload["meta"]["coverage"]
    print("\n=== 分位数分布（总分 v3）===\n" + "\n".join("  %-5s %s" % (k, v) for k, v in meta["distribution"].items()))
    print("\n=== 覆盖率与硬红灯 ===\n  股票池 %d · 有总分 %d（%.1f%%）· 可行动角标 %d" % (cov["universe"], cov["scored"], 100.0 * cov["scored"] / max(1, cov["universe"]), cov["action_tags"]))
    for k, v in cov["dims"].items():
        print("  维度 %-10s %5d（%.1f%%）" % (k, v, 100.0 * v / max(1, cov["universe"])))
    print("  硬红灯触发：%s" % cov["caps"])
    for lbl, key in (("评级分布", "grades"), ("位置标签", "pos_tags"), ("DNA R3 摘要", "dna")):
        if meta.get(key):
            print("  %s：%s" % (lbl, meta[key]))
    if not args.no_write:
        txt = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        _write_atomic(out_dir / "latest.json", txt)
        _write_atomic(out_dir / "runs" / ("score_%s.json" % meta["asof"]), txt)
        if dna_events_doc:
            _write_atomic(out_dir / "dna_events_latest.json", json.dumps(dna_events_doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
        log("产物：%s" % (out_dir / "latest.json"))
    log("总耗时 %.1fs" % (time.time() - t_all))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
