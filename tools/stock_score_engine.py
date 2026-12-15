# -*- coding: utf-8 -*-
r"""stock_score_engine.py — 个股正交实战打分与动态评级引擎（v6 板块P02排雷 + 精纯池软封顶 + 6项完美图形徽章 + 350日预拉）

职责：
  收盘后一次性对沪深全 A（剔北交）计算：
  1. 通用排雷底座分 `score`（v4 四维正交底座 + ST/C级板块/蜈蚣图/低波死鱼/换手发散/60日翻倍 + v5 场景锁定版 `F17` 3/4阴量假突破；P02 绝不进 `is_ox`、绝不改动旧 5 战法底座与排位）；
  2. 用途 A · 分策略专属排序分 `strat_scores`（B1/B2/BRICK/B3/NEEDLE 各 4 维正交核心因子，保持 v5 骨架与低 VIF，不叠加 P14/P04）；
  3. 用途 B · 板块内掐头去尾核心分 `score_in_sector_v5`（v6 叠加 `P02` S1 20 日冷却锁与 S4 双头巨量阴排雷：扣 20 分封顶 <=44.9，不加 P16）；
  4. 精纯池软封顶通道 `score_clean_v6` / `grade_clean_v6`（`S1_SoftCap649_NoOX`：仅对 `new5` 精纯池按配置开关对 `P02` 红灯软封顶 64.9、不进硬拦）；
  5. 独立左侧底背离灰度通道 `f14_left_signal` 与 `strat_scores["F14_LEFT"]`；
  6. 6 项严格因果图形徽章与出货红灯特征（`P02`/`P03`/`P04`/`P05`/`P13`/`P14`/`P15`，预拉 350 交易日消除冷启动偏差）。

设计初心（2026-12-09 蜂群 Phase 1+2 因子实验室 + 分年度牛熊基准闭环回测 + 零信任红队终审定案）：
  「策略负责找买点，打分负责择优排序与排雷，人眼过一遍做终审」。
  100% 守住现网 `old5` 策略池牛市弹性，同时把确定性的板块排雷、结构风控与大白话看盘徽章落到同一份产物 JSON 内（只加不改名），
  100% 兼容 `/api/p/score/map` 3 字段契约与 `< 200 KB` 体积红线。

数据源与口径：
  · 个股前复权 K 线、不复权价 `close_raw` 与流通股本经内置只读 SQLite 加载器（兼容含 factor 前复权主库与便携 build_kline 库）取数（预拉 350 交易日）；
  · 沪深全 A 剔北交采用 SH(60/68)/SZ(00/30) 白名单；
  · 日频黄白线直接载入 `app/lib/indicators.py::yellow_white_lines`（唯一口径）；
  · 板块主线归属唯一源 = `panel_dir/{amv_mainline_v3_latest.json, amv_mainline_latest.json}`；
  · 板块 10 日涨幅与近 20 日挨打日涨跌只用 `amv_board.db::board_flow.pct`；
  · `amv_board.db::stock_flow` 严守 0% 影子期；
  · 不制造 `.bak` 副本，临时文件 + `os.replace` 原子写盘。

上下游：
  · 上游：`OH_PostCloseChain` 收盘后取数链（`track_pool.db`、`amv_board.db`、`ths_board.db`、`amv_mainline_latest.json`）；
  · 下游：`data/panel_v2/score/{latest.json, runs/score_<asof>.json}` → `projects/panel-v2/app/plugins/score/backend.py`
    (`/map`, `/strategy_map`, `/sector_map`, `/left_div`, `/hints_map`, `/rows`, `/meta`) → `selection` 选股页、`sector` 板块详情卡与 `kline` K 线体检条。
"""
from __future__ import annotations

import argparse
from collections import deque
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

WS = Path(os.environ.get("PANEL_V2_WS") or os.environ.get("DSH_WORKSPACE") or ROOT.parent.parent).expanduser().resolve()
DATA_DIR = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS / "data")
PANEL_DIR = DATA_DIR / "panel"
DB_AMV = DATA_DIR / "amv_board.db"
DB_TRACK = DATA_DIR / "track_pool.db"
DB_THS = DATA_DIR / "ths_board.db"
MAINLINE_V3_JSON = PANEL_DIR / "amv_mainline_v3_latest.json"
MAINLINE_JSON = PANEL_DIR / "amv_mainline_latest.json"
STOCK_NAMES_JSON = DATA_DIR / "stock_names.json"
CONFIG_PATH = TOOLS_DIR / "score" / "stock_score_config.json"
ASOF_OVERRIDE: Optional[str] = None
DEFAULT_OUT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (DATA_DIR / "panel_v2")
) / "score"


def configure_paths(
    data_dir: Optional[Path] = None,
    panel_dir: Optional[Path] = None,
    asof: Optional[str] = None,
) -> None:
    """按 CLI/调用方参数动态绑定只读数据源路径。"""
    global DATA_DIR, PANEL_DIR, DB_AMV, DB_TRACK, DB_THS, MAINLINE_V3_JSON, MAINLINE_JSON, STOCK_NAMES_JSON, ASOF_OVERRIDE
    if data_dir is not None:
        DATA_DIR = Path(data_dir).expanduser().resolve()
    PANEL_DIR = Path(panel_dir).expanduser().resolve() if panel_dir is not None else (DATA_DIR / "panel")
    DB_AMV = DATA_DIR / "amv_board.db"
    DB_TRACK = DATA_DIR / "track_pool.db"
    DB_THS = DATA_DIR / "ths_board.db"
    MAINLINE_V3_JSON = PANEL_DIR / "amv_mainline_v3_latest.json"
    MAINLINE_JSON = PANEL_DIR / "amv_mainline_latest.json"
    STOCK_NAMES_JSON = DATA_DIR / "stock_names.json"
    s_asof = str(asof or "").strip()
    if s_asof:
        d8 = s_asof.replace("-", "")[:8]
        ASOF_OVERRIDE = f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}" if len(d8) == 8 and d8.isdigit() else s_asof
    else:
        ASOF_OVERRIDE = None

MIN_XS = 30
MIN_BARS = 60
STALE_BARS = 5
KLINE_LOOKBACK_DAYS = 350

# 市值分档唯一枚举（红队防呆红线：0=<40亿, 1=40-150亿中小盘, 2>=150亿大中盘中军）
MCAP_TIER_SMALL = 0
MCAP_TIER_MID_SMALL = 1
MCAP_TIER_LARGE_CORE = 2

V5_WAVE_LABELS = {
    0: "未入多头",
    1: "第1波·建仓",
    2: "第2波·拉升鱼身",
    3: "第3波·冲刺鱼尾",
}

V6_BRICK_PATTERN_LABELS = {
    0: "",
    1: "砖形N型起跳",
    2: "砖形横盘起跳",
    3: "砖形波段反包",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "version": 6,
    "profile": "strict",
    "weights": {
        "mainline": 0.25,
        "ywl_trend": 0.15,
        "amv_health": 0.30,
        "pos_calm": 0.30,
    },
    "amv_ols": {"a": 1.5858, "b": 1.9826},
    "bias_soft": {"lo": 8.0, "hi": 18.0, "max_pen": -12.0},
    "caps": {
        "broken": 49.9,
        "st": 49.9,
        "risk": 64.9,
        "dead_fish": 69.9,
        "no_s": 77.9,
    },
    "zg_v4": {
        "st_cap_enabled": True,
        "centipede_mode": "cap649",
        "centipede_threshold": 60,
        "centipede_soft_lo": 40,
        "centipede_soft_hi": 80,
        "centipede_soft_max_pen": -15.0,
        "centipede_pstd_10cm": 2.0,
        "centipede_pstd_20cm": 3.2,
        "dead_fish_mode": "cap699",
        "dead_fish_atr_max": 2.8,
        "dead_fish_amp_max": 15.0,
        "dead_fish_max1d_max": 3.5,
        "dead_fish_turn20_max": 0.80,
        "trap_mode": "f17_locked3d_649",
        "turn_mode": "turn10d_779",
        "turn_10d_limit": 38.0,
        "turn_yang3_limit": 38.0,
        "doubled_60d_ratio": 2.0,
        "doubled_60d_mode": "cap649",
    },
    "v5": {
        "enabled": True,
        "spec_version": "v5.0-frozen-IS-rev2",
        "new5_clean_use_base_only": True,
        "mcap_tier_bounds_yi": {"mid_min": 40.0, "large_min": 150.0},
        "normalization_is_params": {
            "v5_base": {"type": "robust_z", "sign": 1.0, "med": 51.724419, "scale": 11.294937, "clip": 2.0},
            "f02_wave_gain": {"type": "robust_z", "sign": -1.0, "med": 27.419348, "scale": 23.504078, "clip": 2.0},
            "f02_is_stage2": {"type": "binary", "sign": 1.0, "med": 0.0, "scale": 1.0, "clip": 1.0},
            "f04_break_qual": {"type": "robust_z", "sign": 1.0, "med": 1.0, "scale": 0.74129, "clip": 2.0},
            "f05_overhang": {"type": "robust_z", "sign": -1.0, "med": 34.435883, "scale": 42.488031, "clip": 2.0},
            "f06_ignite_mid": {"type": "robust_z", "sign": 1.0, "med": -0.199334, "scale": 8.36576, "clip": 2.0},
            "f07_stop_sweet": {"type": "binary", "sign": 1.0, "med": 0.0, "scale": 1.0, "clip": 1.0},
            "f09_breath": {"type": "robust_z", "sign": 1.0, "med": 1.117252, "scale": 0.186478, "clip": 2.0},
            "f10_down_clv": {"type": "robust_z", "sign": 1.0, "med": 0.25048, "scale": 0.094058, "clip": 2.0},
            "f11_bear_exh": {"type": "robust_z", "sign": 1.0, "med": 0.47, "scale": 0.259492, "clip": 2.0},
            "f18_resil": {"type": "robust_z", "sign": 1.0, "med": 0.044129, "scale": 1.118262, "clip": 2.0},
        },
        "strategies": {
            "B1": {
                "side": "left_pullback", "base_weight": 1.0, "delta_clip": [-12.0, 12.0], "ml_sa_bonus": 5.0,
                "factors": {"f05_overhang": 3.5, "f02_wave_gain": 3.0, "f18_resil": 2.0},
                "caps": {"f17": 64.9, "small_mid_w3": 69.9},
            },
            "B2": {
                "side": "right_breakout", "base_weight": 1.0, "delta_clip": [-12.0, 12.0], "ml_sa_bonus": 5.0,
                "factors": {"f09_breath": 3.5, "f10_down_clv": 2.5, "f18_resil": 2.5},
                "caps": {"f17": 64.9, "small_mid_w3": 69.9, "large_top_div": 69.9},
            },
            "BRICK": {
                "side": "right_turn", "base_weight": 1.0, "delta_clip": [-12.0, 12.0], "ml_sa_bonus": 5.0,
                "factors": {"f02_wave_gain": 3.0, "f04_break_qual": 2.5, "f06_ignite_mid": 2.0},
                "caps": {"f17": 64.9, "any_w3": 69.9},
            },
            "B3": {
                "side": "right_consensus", "base_weight": 1.0, "delta_clip": [-12.0, 12.0], "ml_sa_bonus": 5.0,
                "factors": {"f02_is_stage2": 3.0, "f09_breath": 3.0, "f05_overhang": 2.5},
                "caps": {"f17": 64.9, "small_mid_w3": 69.9, "large_top_div": 69.9},
            },
            "NEEDLE": {
                "side": "right_washout", "base_weight": 1.0, "delta_clip": [-12.0, 12.0], "ml_sa_bonus": 5.0,
                "factors": {"f02_wave_gain": 3.5, "f05_overhang": 2.5, "f07_stop_sweet": 2.5},
                "caps": {"small_mid_w3": 64.9, "yaogu": 64.9},
            },
            "F14_LEFT": {
                "side": "left_divergence", "base_weight": 0.45, "base_anchor": 60.0,
                "delta_clip": [-15.0, 15.0], "ml_sa_bonus": 0.0,
                "factors": {"f05_overhang": 5.0, "f06_ignite_mid": 3.5, "f11_bear_exh": 2.5},
                "caps": {"dn_vol_dump": 64.9},
            },
        },
        "sector_core": {
            "delta_clip": [-12.0, 12.0],
            "factors": {"f05_overhang": 3.5, "f02_is_stage2": 3.0, "f06_ignite_mid": 2.5},
            "pinch": {
                "tail_penalty": -20.0, "tail_cap": 49.9,
                "head_penalty": -25.0, "head_cap": 44.9,
                "hard_red_penalty": -30.0, "hard_red_cap": 39.9,
            },
        },
    },
    "v6": {
        "enabled": True,
        "spec_version": "v6.1-deep-bt-20261215",
        "kline_lookback_days": 350,
        "p02_s1_cool_days": 15,
        "p02_s2_cool_days": 10,
        "sector_p02_enabled": True,
        "sector_p02_penalty": -20.0,
        "sector_p02_cap": 44.9,
        "old5_p02_soft_cap_enabled": True,
        "new5_p02_soft_cap_enabled": True,
        "new5_p02_soft_cap": 64.9,
        "p14_in_score": False,
        "p16_in_sector_core": False,
        "v7_badges_spec": "v7-redteam-p14-p15-parity",
        "badges": {
            "p05_min": 70.0,
            "p04_min": 65.0,
            "p14_min": 80.0,
            "p15_min": 65.0,
        },
        "ortho_v7": {
            "enabled": True,
            "shadow_only": True,
            "spec_version": "ortho-v7-mcap-k1-20-40-40",
            "inner_weights": {
                "bull_gated": 0.20,
                "amv_cs_ols20_mcap": 0.40,
                "calm_v7_mcap": 0.40,
            },
            "mainline_weight": 0.25,
            "tau_lo": 4.0,
            "tau_hi": 12.0,
            "s_bear": 30.0,
            "calm_alpha": 0.45,
            "mcap_group_min_n": 15,
            "p02_soft_cap": 64.9,
        },
    },
    "grade_thresholds": {"S": 78.0, "A": 65.0, "B": 50.0, "C": 35.0},
    "grade_cutoffs": [78.0, 65.0, 50.0, 35.0],
    "grade_labels": ["S", "A", "B", "C", "D"],
}

_BALANCED_ZG_PRESET: Dict[str, Any] = {
    "centipede_mode": "pen_lin",
    "dead_fish_mode": "cap779",
    "trap_mode": "s1_5d_649",
    "turn_mode": "ty3_779",
    "doubled_60d_mode": "cap649",
}

_YWL_FN = None


def _load_ywl_fn():
    """载入仓内唯一黄白线实现（app/lib/indicators.py::yellow_white_lines）。"""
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
    """递归合并嵌套 dict 配置，防止部分覆写丢失子项默认值。"""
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


def is_st_name(name: str) -> bool:
    """判定 ST / *ST / 退市警示股（与 stock_names.json 195 只口径一致）。"""
    s = str(name or "").strip()
    if not s:
        return False
    return ("ST" in s.upper()) or ("退" in s)


def classify_mcap_tier(
    mcap_yi: Optional[float],
    bounds: Optional[Dict[str, float]] = None,
) -> int:
    """市值分档唯一纯函数（0=<40亿, 1=40-150亿中小盘, 2>=150亿大中盘中军；缺失/非正返回0）。"""
    if mcap_yi is None:
        return MCAP_TIER_SMALL
    try:
        val = float(mcap_yi)
    except (TypeError, ValueError):
        return MCAP_TIER_SMALL
    if not np.isfinite(val) or val <= 0.0:
        return MCAP_TIER_SMALL
    mid_min = float((bounds or {}).get("mid_min", 40.0))
    large_min = float((bounds or {}).get("large_min", 150.0))
    if val >= large_min:
        return MCAP_TIER_LARGE_CORE
    if val >= mid_min:
        return MCAP_TIER_MID_SMALL
    return MCAP_TIER_SMALL


def ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect("file:%s?mode=ro" % str(path).replace("\\", "/"), uri=True)


def log(msg: str) -> None:
    print("[score] %s" % msg, flush=True)


def pct_rank(s: pd.Series) -> pd.Series:
    v = pd.to_numeric(s, errors="coerce")
    n = int(v.notna().sum())
    if n < MIN_XS:
        return pd.Series(np.nan, index=s.index, dtype="float64")
    r = v.rank(method="average", na_option="keep")
    return (r - 1.0) / float(n - 1) * 100.0


def compute_dim_ywl_bull_gated(
    dim_ywl_trend: Any,
    bias_w: Any,
    wave_stage: int,
    tau_lo: float = 4.0,
    tau_hi: float = 12.0,
    s_bear: float = 30.0,
) -> float:
    """严格因果非追高多头门控分（基于 {35,25,20,20} 子集和双射 + 乖离冷静门控，绝不改动 dim_ywl_trend）。"""
    if dim_ywl_trend is None:
        return np.nan
    try:
        ywl_f = float(dim_ywl_trend)
    except (TypeError, ValueError):
        return np.nan
    if not np.isfinite(ywl_f):
        return np.nan

    ywl_int = int(round(ywl_f))
    ws_int = int(wave_stage) if wave_stage is not None else 0
    if ywl_int in (80, 100):
        s_struct = 100.0 if ws_int in (1, 2) else 85.0
    elif ywl_int == 60:
        s_struct = 70.0
    elif ywl_int in (35, 55, 75):
        s_struct = 65.0
    elif ywl_int == 0:
        # 2026-12-15 深度回测修正：四项全空头不得高于部分多头(s_bear=30.0)
        s_struct = float(s_bear)
    elif ywl_int in (20, 25, 40, 45, 65):
        s_struct = float(s_bear)
    else:
        s_struct = 50.0

    bw_f = np.nan
    if bias_w is not None:
        try:
            bw_f = float(bias_w)
        except (TypeError, ValueError):
            bw_f = np.nan
    if np.isfinite(bw_f):
        g_calm = 1.0 - float(np.clip((bw_f - float(tau_lo)) / max(float(tau_hi) - float(tau_lo), 1e-6), 0.0, 1.0))
    else:
        g_calm = 0.5
    return float(50.0 + g_calm * max(s_struct - 50.0, 0.0) - max(50.0 - s_struct, 0.0))


def compute_cs_ols_neg_resid_pct_rank_by_mcap(
    amv_log20: pd.Series,
    ret20: pd.Series,
    valid_mask: pd.Series,
    mcap_tier: pd.Series,
    min_n: int = 15,
    mcap_valid: Optional[pd.Series] = None,
    winsor: bool = True,
) -> pd.Series:
    """严格因果当日分市值档截面 OLS（amv_log20 ~ ret20，1%-99% 缩尾）负残差百分位（档内样本不足或缺失市值时回退全市场当日截面）。"""
    amv_s = pd.to_numeric(amv_log20, errors="coerce")
    ret_s = pd.to_numeric(ret20, errors="coerce")
    vm = valid_mask.reindex(amv_s.index).fillna(False).astype(bool)
    mt_raw = pd.to_numeric(mcap_tier.reindex(amv_s.index), errors="coerce")
    if mcap_valid is not None:
        mt_ok = mcap_valid.reindex(amv_s.index).fillna(False).astype(bool) & mt_raw.notna()
    else:
        mt_ok = mt_raw.notna()
    mt = mt_raw.fillna(-1).astype(int)
    m_all = vm & np.isfinite(amv_s) & np.isfinite(ret_s)

    def _fit_rank(mask_g: pd.Series) -> pd.Series:
        x = ret_s.loc[mask_g].to_numpy(dtype=np.float64)
        y = amv_s.loc[mask_g].to_numpy(dtype=np.float64)
        if winsor and len(x) >= 20:
            x_lo, x_hi = np.percentile(x, [1.0, 99.0])
            y_lo, y_hi = np.percentile(y, [1.0, 99.0])
            x_fit = np.clip(x, x_lo, x_hi)
            y_fit = np.clip(y, y_lo, y_hi)
        else:
            x_fit, y_fit = x, y
        xm, ym = float(x_fit.mean()), float(y_fit.mean())
        denom = float(np.sum((x_fit - xm) ** 2))
        b = float(np.sum((x_fit - xm) * (y_fit - ym)) / denom) if denom > 1e-12 else 0.0
        a = ym - b * xm
        neg_res = pd.Series(-(y - (a + b * x)), index=amv_s.index[mask_g], dtype="float64")
        r = neg_res.rank(method="average")
        return (r - 1.0) / float(max(len(r) - 1, 1)) * 100.0

    out = pd.Series(np.nan, index=amv_s.index, dtype="float64")
    if int(m_all.sum()) >= MIN_XS:
        out.loc[m_all] = _fit_rank(m_all)

    for mt_v in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL, MCAP_TIER_LARGE_CORE):
        m = m_all & mt_ok & (mt == mt_v)
        if int(m.sum()) >= int(min_n):
            out.loc[m] = _fit_rank(m)
    return out


def compute_dim_calm_v7_by_mcap(
    dim_pos_calm: pd.Series,
    delta_bias: pd.Series,
    valid_mask: pd.Series,
    mcap_tier: pd.Series,
    alpha: float = 0.45,
    min_n: int = 15,
    mcap_valid: Optional[pd.Series] = None,
    rank_method: str = "max",
    clean_fallback: bool = True,
) -> Tuple[pd.Series, pd.Series]:
    """统一正交冷静分（alpha * pos_calm + (1-alpha) * bias_100）及其当日分市值档截面百分位（默认 method='max' 消除饱和并列天花板，档内不足回退全市场百分位）。"""
    pc = pd.to_numeric(dim_pos_calm, errors="coerce")
    db = pd.to_numeric(delta_bias.reindex(pc.index), errors="coerce").fillna(0.0)
    vm = valid_mask.reindex(pc.index).fillna(False).astype(bool)
    mt_raw = pd.to_numeric(mcap_tier.reindex(pc.index), errors="coerce")
    if mcap_valid is not None:
        mt_ok = mcap_valid.reindex(pc.index).fillna(False).astype(bool) & mt_raw.notna()
    else:
        mt_ok = mt_raw.notna()
    mt = mt_raw.fillna(-1).astype(int)
    bias_100 = 100.0 + (100.0 / 12.0) * db
    m_fin = vm & np.isfinite(pc)
    calm_raw = pd.Series(
        np.where(m_fin, np.clip(float(alpha) * pc + (1.0 - float(alpha)) * bias_100, 0.0, 100.0), np.nan),
        index=pc.index,
        dtype="float64",
    )

    def _rank_pct(ser: pd.Series, method: str) -> pd.Series:
        r = ser.rank(method=method)
        return (r - 1.0) / float(max(len(r) - 1, 1)) * 100.0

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
    if c.startswith(("60", "68")):
        return c + ".SH"
    if c.startswith(("00", "30")):
        return c + ".SZ"
    return c + ".BJ"


def is_hs_a_code6(code6: str) -> bool:
    """沪深全 A 剔北交（SH 60/68 + SZ 00/30 白名单）。"""
    c = str(code6 or "").strip()
    return len(c) == 6 and c.isdigit() and c.startswith(("60", "68", "00", "30"))


def is_20cm_code(code6: str) -> bool:
    """判断是否为 20cm 涨跌停板块（创业板 300/301 或科创板 688/689）。"""
    c = str(code6 or "").strip().split(".")[0]
    return c.startswith(("30", "68"))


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
        raw = json.loads(STOCK_NAMES_JSON.read_text(encoding="utf-8"))
        names = raw.get("names") or {}
        return {k: v for k, v in names.items() if v}
    except (OSError, ValueError):
        return {}


def load_universe() -> pd.DataFrame:
    """加载沪深全 A 股票池（严格剔除北交所）。"""
    conn = ro(DB_THS)
    try:
        rows = conn.execute(
            "SELECT m.stock, b.code, b.name FROM board_member m "
            "JOIN board b ON b.code = m.board_code WHERE b.sw_level = 2 ORDER BY m.stock"
        ).fetchall()
    finally:
        conn.close()
    df = pd.DataFrame(rows, columns=["code6", "sector_code", "sector_name"])
    df = df.drop_duplicates("code6")
    df = df[df["code6"].map(is_hs_a_code6)].reset_index(drop=True)
    df["ts_code"] = df["code6"].map(ts_code_of)
    return df


def load_mainline_doc() -> Dict[str, Any]:
    """优先读主线 v3（与作战面板 sector/score 统一口径），缺失时回退 v2。"""
    for p, ver in ((MAINLINE_V3_JSON, "v3"), (MAINLINE_JSON, "v2")):
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and (doc.get("stock_summary") or doc.get("by_code")):
                doc["_loaded_ver"] = ver
                doc["_loaded_path"] = str(p)
                return doc
        except Exception as e:  # noqa: BLE001
            log("⚠ 读取主线产物失败(%s)：%r" % (p, e))
    log("⚠ 找不到主线产物 v3/v2，主线维度将填中性 50")
    return {}


def compute_mainline_dim(
    uni: pd.DataFrame, ml_doc: Dict[str, Any]
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """维度 1（主线势能 25%）+ 板块 C 级走坏元信息（2026-12-15 统一 v3 口径 + 拆分主行业 C vs 聚焦概念 C）。"""
    codes = uni["code6"].tolist()
    ssum = ml_doc.get("stock_summary") or {}
    by_code = ml_doc.get("by_code") or {}
    ml_ver = str(ml_doc.get("_loaded_ver") or "v2")

    all_ms = pd.Series(
        {c: (v.get("mainline_score") if v.get("mainline_score") is not None else np.nan)
         for c, v in by_code.items()}
    )
    all_ms_pct = pct_rank(all_ms).to_dict() if len(all_ms) >= MIN_XS else {}

    # 反向构建 个股 -> C级板块列表 & 总板块数（用于精确区分宽泛概念连坐 vs 聚焦概念走坏）
    c_boards_by_stock: Dict[str, List[Tuple[str, str, int, str]]] = {}
    tot_boards_by_stock: Dict[str, int] = {}
    for bcode, binfo in by_code.items():
        if not isinstance(binfo, dict):
            continue
        mems = binfo.get("members") or binfo.get("stocks") or []
        if not isinstance(mems, list):
            continue
        b_grade_i = str(binfo.get("grade") or "").upper()
        b_name_i = str(binfo.get("name") or bcode)
        b_lv_i = str(binfo.get("level") or "").upper()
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
        sec_info = by_code.get(b_code) or by_code.get(sec_code) or {}
        p_info = by_code.get(sec_code) or {}

        p_grade = str(st.get("primary_grade") or p_info.get("grade") or "D").upper()
        b_grade = str(st.get("best_ml_grade") or p_grade).upper()
        b_state = st.get("best_ml_state") or p_info.get("state") or "NON_MAINLINE"
        any_c = bool(st.get("any_broken_c"))

        ms_raw = sec_info.get("mainline_score")
        ms_val = float(ms_raw) if ms_raw is not None else 40.0
        d_pct = (
            float(all_ms_pct.get(b_code, 45.0))
            if (b_code in all_ms_pct and np.isfinite(all_ms_pct.get(b_code, np.nan)))
            else 45.0
        )

        if not ml_doc:
            dim_ml = np.nan
        elif b_grade == "S":
            base = 80.0 if b_state == "BENIGN_PULLBACK" else 88.0
            dim_ml = min(100.0, base + 0.12 * ms_val)
        elif b_grade == "A":
            base = 76.0 if b_state == "BENIGN_PULLBACK" else 80.0
            dim_ml = min(94.0, base + 0.12 * ms_val)
        elif b_grade == "B":
            dim_ml = min(72.0, 56.0 + 0.15 * ms_val)
        elif b_grade == "C":
            dim_ml = max(5.0, min(22.0, 8.0 + 0.12 * ms_val))
        else:
            dim_ml = min(56.0, 34.0 + 0.22 * d_pct)

        if p_grade == "C" and b_grade not in ("S", "A") and np.isfinite(dim_ml):
            dim_ml = min(dim_ml, 24.0)

        # 2026-12-15 Exp3 回测锁定：主行业走坏(C)才硬封顶；宽泛概念(>=150成分股)不再一票连坐，
        # 仅聚焦概念(<150成分股)或>=50%所属板块走坏且无 S/A/B 主线时给柔和扣分(-8)。
        c_list = c_boards_by_stock.get(code6) or []
        broken_c_names: List[str] = []
        if p_grade == "C":
            p_nm = str(st.get("primary_sector_name") or p_info.get("name") or sec_code)
            broken_c_names.append(p_nm)
        focused_c_hit = False
        for _bc, bnm, nmem, blv in c_list:
            if bnm not in broken_c_names:
                broken_c_names.append(bnm)
            if blv not in ("L2", "IND2", "INDUSTRY_L2") and 0 < nmem < 150:
                focused_c_hit = True
        tot_b = max(tot_boards_by_stock.get(code6, 0), 1)
        frac_c = len(c_list) / float(tot_b)
        if any_c and not broken_c_names:
            # stock_summary 标了 any_broken_c 但 by_code 未带 members 列表时的兜底
            for bc_raw in (st.get("broken_c_codes") or []):
                bi = by_code.get(bc_raw) or {}
                bnm = str(bi.get("name") or bc_raw)
                if bnm not in broken_c_names:
                    broken_c_names.append(bnm)
                nmem = int(bi.get("n_members") or 0)
                if 0 < nmem < 150:
                    focused_c_hit = True

        broken_primary = (p_grade == "C")
        broken_concept_soft = (not broken_primary) and (focused_c_hit or frac_c >= 0.50) and (b_grade not in ("S", "A", "B"))
        broken_cap = broken_primary

        rows.append({
            "code6": code6,
            "dim_mainline": round(float(dim_ml), 2) if np.isfinite(dim_ml) else np.nan,
            "mainline_grade": b_grade,
            "mainline_state": b_state,
            "mainline_label": st.get("best_ml_label") or "",
            "best_ml_code": b_code,
            "primary_grade": p_grade,
            "broken_cap": broken_cap,
            "broken_primary": broken_primary,
            "broken_concept_soft": broken_concept_soft,
            "broken_c_names": broken_c_names[:4],
            "mainline_ver": ml_ver,
            "role_label": st.get("role_label") or "",
            "days_in_pool": float(sec_info.get("days_in_pool") or 0.0),
        })

    df = pd.DataFrame(rows).set_index("code6")
    meta = {
        "asof": (ml_doc.get("meta") or {}).get("asof"),
        "amv_regime": ((ml_doc.get("meta") or {}).get("amv_regime") or {}).get("state"),
        "n_ssum": len(ssum),
        "ver": ml_ver,
    }
    return df, meta


def load_board_10d_returns(asof: str) -> Tuple[Dict[str, float], float]:
    """用 board_flow.pct 累乘算近 10 日板块涨幅与 ALL 全市场 10 日涨幅（严禁使用收盘断点列）。"""
    c_amv = ro(DB_AMV)
    try:
        dates = [
            r[0]
            for r in c_amv.execute(
                "SELECT date FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT 10",
                (asof,),
            )
        ]
        if not dates:
            return {}, 0.0
        d_lo, d_hi = dates[-1], dates[0]
        rows = c_amv.execute(
            "SELECT board_code, date, pct FROM board_flow WHERE date >= ? AND date <= ? ORDER BY board_code, date",
            (d_lo, d_hi),
        ).fetchall()
    finally:
        c_amv.close()

    by_b: Dict[str, List[float]] = {}
    for bc, _d, p in rows:
        if p is None or not np.isfinite(float(p)):
            continue
        by_b.setdefault(str(bc), []).append(float(p))

    ret10: Dict[str, float] = {}
    for bc, ps in by_b.items():
        if len(ps) < 5:
            continue
        acc = 1.0
        for p in ps:
            acc *= (1.0 + p / 100.0)
        ret10[bc] = (acc - 1.0) * 100.0
    all_ret10 = ret10.get("ALL", 0.0)
    return ret10, all_ret10


def load_board_daily_pct_20d(asof: str, lookback: int = 25) -> Dict[str, Dict[str, float]]:
    """只读加载各板块近 20–25 个交易日日涨跌幅（amv_board.db::board_flow.pct，供 F18 挨打日抗跌使用）。"""
    c_amv = ro(DB_AMV)
    try:
        dates = [
            r[0]
            for r in c_amv.execute(
                "SELECT date FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT ?",
                (asof, int(lookback)),
            )
        ]
        if not dates:
            return {}
        d_lo, d_hi = dates[-1], dates[0]
        rows = c_amv.execute(
            "SELECT board_code, date, pct FROM board_flow WHERE date >= ? AND date <= ?",
            (d_lo, d_hi),
        ).fetchall()
    finally:
        c_amv.close()

    out: Dict[str, Dict[str, float]] = {}
    for bc, dt, p in rows:
        if p is None:
            continue
        try:
            pf = float(p)
        except (TypeError, ValueError):
            continue
        if np.isfinite(pf):
            out.setdefault(str(bc), {})[str(dt)] = pf
    return out


def _compute_causal_n_structure(
    h: np.ndarray, l: np.ndarray
) -> Tuple[np.ndarray, np.ndarray]:
    """严格因果 5 根分型确认的前 N 高 / 前 N 低序列（在 bar k 仅使用 <= k 数据，零未来函数）。"""
    n = len(h)
    nh = np.full(n, np.nan, dtype=np.float64)
    nl = np.full(n, np.nan, dtype=np.float64)
    cur_nh = np.nan
    cur_nl = np.nan
    for k in range(4, n):
        m = k - 2
        if h[m] > h[m - 1] and h[m] > h[m + 1] and h[m] >= h[m - 2] and h[m] >= h[m + 2]:
            cur_nh = float(h[m])
        if l[m] < l[m - 1] and l[m] < l[m + 1] and l[m] <= l[m - 2] and l[m] <= l[m + 2]:
            cur_nl = float(l[m])
        nh[k] = cur_nh
        nl[k] = cur_nl
    return nh, nl


def _tdx_sma_1d(arr: np.ndarray, period: int, weight: int = 1) -> np.ndarray:
    """通达信 SMA(X, N, M) 严格因果 1D 递推（首有效值初始化，零未来函数）。"""
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    cur = np.nan
    alpha = float(weight) / float(period)
    beta = 1.0 - alpha
    for k in range(n):
        xk = float(arr[k])
        if not np.isfinite(xk):
            continue
        if not np.isfinite(cur):
            cur = xk
        else:
            cur = alpha * xk + beta * cur
        out[k] = cur
    return out


def _rolling_max_1d(arr: np.ndarray, win: int) -> np.ndarray:
    """严格因果 1D 滚动最大值（向量化 C 内核，忽略 NaN，窗口全 NaN 返回 NaN）。"""
    n = len(arr)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    w = min(int(win), n)
    fin = np.isfinite(arr)
    safe = np.where(fin, arr, -np.inf)
    out = np.empty(n, dtype=np.float64)
    out[: w - 1] = np.maximum.accumulate(safe[: w - 1])
    if n >= w:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w)
        out[w - 1 :] = sw.max(axis=1)
    return np.where(np.isfinite(out), out, np.nan)


def _rolling_min_1d(arr: np.ndarray, win: int) -> np.ndarray:
    """严格因果 1D 滚动最小值（向量化 C 内核，忽略 NaN，窗口全 NaN 返回 NaN）。"""
    n = len(arr)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    w = min(int(win), n)
    fin = np.isfinite(arr)
    safe = np.where(fin, arr, np.inf)
    out = np.empty(n, dtype=np.float64)
    out[: w - 1] = np.minimum.accumulate(safe[: w - 1])
    if n >= w:
        sw = np.lib.stride_tricks.sliding_window_view(safe, w)
        out[w - 1 :] = sw.min(axis=1)
    return np.where(np.isfinite(out), out, np.nan)


def _compute_p01_healthy_waves_last(
    h: np.ndarray, l: np.ndarray, v: np.ndarray, lt: np.ndarray
) -> int:
    """严格因果 1D 近 90 日健康 N 波计数（仅内部供 P13 砖形N型起跳判定，不进打分/徽章）。"""
    n = len(h)
    if n < 5:
        return 0
    v_safe = np.where(np.isfinite(v), v, 0.0)
    v_cs = np.cumsum(v_safe)

    piv_type = 0  # 0=未初始化, 1=低点, 2=高点
    piv_k = -1
    piv_px = np.nan

    pend_up_valid = False
    pend_up_low = np.nan
    pend_up_high = np.nan
    pend_up_avgv = np.nan
    pend_up_peakv = np.nan

    w_end_k = [-999, -999, -999, -999]
    w_healthy = [False, False, False, False]

    for k in range(4, n):
        m = k - 2
        hm = float(h[m])
        lm = float(l[m])
        tc = (
            np.isfinite(hm)
            and hm >= h[m - 2] and hm >= h[m - 1] and hm >= h[m + 1] and hm >= h[m + 2]
            and (hm > h[m - 1] or hm > h[m + 1])
        )
        bc = (
            np.isfinite(lm)
            and lm <= l[m - 2] and lm <= l[m - 1] and lm <= l[m + 1] and lm <= l[m + 2]
            and (lm < l[m - 1] or lm < l[m + 1])
        )
        if tc and bc:
            continue

        if bc:
            if piv_type == 0:
                piv_type, piv_k, piv_px = 1, m, lm
            elif piv_type == 1 and lm < piv_px:
                piv_k, piv_px = m, lm
            elif piv_type == 2 and (m - piv_k) >= 2:
                cnt_dn = max(m - piv_k, 1)
                avg_dn = float(v_cs[m] - v_cs[piv_k]) / cnt_dn
                min_dn = float(np.fmin(v[m], np.fmin(v[m + 1], v[k])))
                ltm = float(lt[m]) if np.isfinite(lt[m]) else np.nan
                no_break_lt = (not np.isfinite(ltm)) or (lm >= ltm * 0.98)
                if pend_up_valid:
                    vr = (pend_up_avgv / avg_dn) if avg_dn > 1e-6 else 1.0
                    shrink = np.isfinite(pend_up_peakv) and pend_up_peakv > 1e-6 and (min_dn <= 0.45 * pend_up_peakv)
                    hl_ok = lm >= pend_up_low * 0.99
                    healthy = bool(((vr >= 1.15) or shrink) and hl_ok and no_break_lt)
                    w_end_k = [m] + w_end_k[:3]
                    w_healthy = [healthy] + w_healthy[:3]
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
                cnt_up = max(m - piv_k, 1)
                avg_up = float(v_cs[m] - v_cs[piv_k]) / cnt_up
                peak_up = float(np.fmax(v[m], np.fmax(v[m - 1], avg_up * 1.5)))
                pend_up_valid = True
                pend_up_low = piv_px
                pend_up_high = hm
                pend_up_avgv = avg_up
                pend_up_peakv = peak_up
                piv_type, piv_k, piv_px = 2, m, hm

    last_k = n - 1
    return sum(1 for ek, ok in zip(w_end_k, w_healthy) if ok and (last_k - ek) <= 90)


def fast_cyq_250(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    turn_frac: np.ndarray,
    bins: int = 64,
    decay: float = 1.0,
) -> Dict[str, Any]:
    """与前端 chips_calc.js 数学同源的 O(T) 向量化 CYQ 筹码分布（严格因果，无前视）。"""
    n = len(c)
    if n < 15 or not np.isfinite(c[-1]) or c[-1] <= 0:
        return {"poc": np.nan, "winner": np.nan, "over_15": np.nan, "over_peak": np.nan, "sup_peak": np.nan}
    tf = np.clip(np.where(np.isfinite(turn_frac), turn_frac, 0.0), 0.0, 1.0)
    fe = 1.0 - np.exp(-decay * tf)
    # 反向存活累乘 O(T)
    keep = 1.0 - fe
    surv = np.ones(n, dtype=np.float64)
    if n >= 2:
        surv[:-1] = np.cumprod(keep[1:][::-1])[::-1]
    start = 0
    if n > 60:
        below = np.where(surv[: n - 60] < 0.005)[0]
        if len(below) > 0:
            start = int(below[-1]) + 1
    w = fe[start:] * surv[start:]
    w_sum = float(w.sum())
    if w_sum <= 1e-12:
        return {"poc": np.nan, "winner": np.nan, "over_15": np.nan, "over_peak": np.nan, "sup_peak": np.nan}
    w = w / w_sum

    o_s, h_s, l_s, c_s = o[start:], h[start:], l[start:], c[start:]
    p_min = float(np.nanmin(l_s))
    p_max = float(np.nanmax(h_s))
    if not (np.isfinite(p_min) and np.isfinite(p_max)) or p_max <= p_min * 1.001:
        return {"poc": float(c[-1]), "winner": 0.5, "over_15": 0.0, "over_peak": np.nan, "sup_peak": np.nan}

    edges = np.linspace(p_min, p_max, bins + 1)
    centers = 0.5 * (edges[:-1] + edges[1:])
    step = (p_max - p_min) / bins

    avg_p = 0.25 * (o_s + h_s + l_s + c_s)
    hi = np.maximum(h_s, l_s + step * 0.5)
    lo = l_s
    b_lo = np.minimum(o_s, c_s)
    b_hi = np.maximum(np.maximum(o_s, c_s), b_lo + step * 0.5)

    P = centers[None, :]
    ls = np.maximum(avg_p - lo, step * 0.5)[:, None]
    rs = np.maximum(hi - avg_p, step * 0.5)[:, None]
    tri = np.where(
        (P >= lo[:, None]) & (P <= avg_p[:, None]),
        (P - lo[:, None]) / ls,
        np.where((P > avg_p[:, None]) & (P <= hi[:, None]), (hi[:, None] - P) / rs, 0.0),
    )
    near_idx = np.clip(np.where(np.isfinite(avg_p), ((avg_p - p_min) / step), 0.0).astype(np.int64), 0, bins - 1)
    tri_s = tri.sum(axis=1, keepdims=True)
    zt = tri_s[:, 0] <= 1e-12
    if np.any(zt):
        tri[zt, near_idx[zt]] = 1.0
        tri_s = tri.sum(axis=1, keepdims=True)
    tri /= np.maximum(tri_s, 1e-12)

    body = ((P >= b_lo[:, None]) & (P <= b_hi[:, None])).astype(np.float64)
    body_s = body.sum(axis=1, keepdims=True)
    zb = body_s[:, 0] <= 1e-12
    if np.any(zb):
        body[zb, near_idx[zb]] = 1.0
        body_s = body.sum(axis=1, keepdims=True)
    body /= np.maximum(body_s, 1e-12)

    dist = w @ (0.65 * tri + 0.35 * body)
    sm = dist.copy()
    sm[1:-1] = 0.22 * dist[:-2] + 0.56 * dist[1:-1] + 0.22 * dist[2:]
    sm[0] = 0.78 * dist[0] + 0.22 * dist[1]
    sm[-1] = 0.22 * dist[-2] + 0.78 * dist[-1]
    sm /= max(float(sm.sum()), 1e-12)

    c_now = float(c[-1])
    poc = float(centers[int(np.argmax(sm))])
    winner = float(sm[centers <= c_now].sum())
    over_15 = float(sm[(centers > c_now) & (centers <= c_now * 1.15)].sum())

    # 局部密集筹码峰（半径 2，±2.5% 带宽质量 >= 12%）
    over_peak = np.nan
    sup_peak = np.nan
    is_pk = (
        (sm[2:-2] >= sm[1:-3]) & (sm[2:-2] >= sm[3:-1])
        & (sm[2:-2] >= sm[:-4]) & (sm[2:-2] >= sm[4:])
        & (sm[2:-2] > 0.015)
    )
    for k in (np.where(is_pk)[0] + 2):
        pk_p = float(centers[k])
        bm = float(sm[(centers >= pk_p * 0.975) & (centers <= pk_p * 1.025)].sum())
        if bm >= 0.12:
            if pk_p > c_now * 1.005 and (over_15 >= 0.20 or bm >= 0.15):
                if not np.isfinite(over_peak) or pk_p < over_peak:
                    over_peak = pk_p
            elif pk_p < c_now * 0.995 and bm >= 0.15:
                if not np.isfinite(sup_peak) or pk_p > sup_peak:
                    sup_peak = pk_p
    return {"poc": poc, "winner": winner, "over_15": over_15, "over_peak": over_peak, "sup_peak": sup_peak}


def compute_sr250_and_flip(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    turn_frac: np.ndarray,
    ma20_turn_prev: np.ndarray,
    st_now: float,
    lt_now: float,
    lt_t5: float,
    nl_now: float,
    nh_now: float,
    atr20_pct: float,
    is_20cm: bool,
    trap_veto: bool,
    cyq_bins: int = 64,
    rr_min: float = 1.0,
    win_min: float = 0.50,
) -> Dict[str, Any]:
    """250日因果 N 型高点/筹码密集峰压制 + 突破回踩不破「顶底互换」识别 + v6.1 防线/过前高门控。"""
    n = len(c)
    c_now = float(c[-1]) if n else np.nan
    atr = (atr20_pct / 100.0) if (np.isfinite(atr20_pct) and atr20_pct > 0) else 0.04
    cyq = fast_cyq_250(o, h, l, c, turn_frac, bins=cyq_bins)
    win_v = cyq["winner"]
    ov15_v = cyq["over_15"]
    poc_v = cyq["poc"]
    cyq_over_p = cyq["over_peak"]
    cyq_sup_p = cyq["sup_peak"]

    # 1) 因果 L=5 250日 N 型高点（最晚确认于 n-6，零前视）+ 250日最高点
    s0 = max(0, n - 250)
    pk_list: List[Tuple[float, int]] = []
    prom_thr = max(0.05, 1.2 * atr)
    for m in range(max(s0 + 5, 5), max(s0 + 5, n - 5)):
        hm = float(h[m])
        if not np.isfinite(hm) or hm <= 0:
            continue
        if hm >= float(np.nanmax(h[m - 5 : m + 6])) - 1e-6:
            min_l = float(np.nanmin(l[m - 5 : m + 6]))
            if (hm - min_l) / hm >= prom_thr:
                pk_list.append((hm, m))
    if n - 3 > s0:
        sl_h = h[s0 : n - 2]
        if np.any(np.isfinite(sl_h)):
            pk_list.append((float(np.nanmax(sl_h)), s0 + int(np.nanargmax(sl_h))))

    # 聚类相近高点
    clust_tol = max(0.025, 0.5 * atr)
    zones: List[Tuple[float, int]] = []
    for pv, pm in sorted(pk_list, key=lambda x: x[0]):
        if zones and abs(pv - zones[-1][0]) / max(zones[-1][0], 1e-6) <= clust_tol:
            zones[-1] = (max(zones[-1][0], pv), max(zones[-1][1], pm))
        else:
            zones.append((pv, pm))

    # 2) 最近头顶压制（黄线 / 250日N高 / CYQ筹码峰）
    npeak_over = np.nan
    for pv, _pm in zones:
        if pv > c_now * 1.005:
            if not np.isfinite(npeak_over) or pv < npeak_over:
                npeak_over = pv
    best_over = np.nan
    over_src = ""
    if np.isfinite(lt_now) and lt_now > c_now:
        best_over, over_src = lt_now, "yellow"
    if np.isfinite(npeak_over) and (not np.isfinite(best_over) or npeak_over < best_over):
        best_over, over_src = npeak_over, "npeak250"
    if np.isfinite(cyq_over_p) and (not np.isfinite(best_over) or cyq_over_p < best_over):
        best_over, over_src = cyq_over_p, "cyq_peak"
    d_overhead = ((best_over - c_now) / c_now) if (np.isfinite(best_over) and c_now > 0) else 0.50
    heavy_wall = bool(np.isfinite(win_v) and np.isfinite(ov15_v) and (win_v < 0.45) and (ov15_v >= 0.35))

    # 3) 有效突破 -> 缩量回踩不破「顶底互换」
    brk_m = 0.015 if is_20cm else 0.010
    hold_tol = 0.020 if is_20cm else 0.015
    hi_band = 1.10 if is_20cm else 1.08
    flip_hold = False
    flipped_sup = np.nan
    above_lt = bool(np.isfinite(lt_now) and np.isfinite(c_now) and c_now >= lt_now)
    lt_not_fall = bool(np.isfinite(lt_now) and np.isfinite(lt_t5) and lt_now >= 0.995 * lt_t5)

    if above_lt and n >= 10:
        cand_R: List[Tuple[float, int]] = []
        for pv, pm in zones:
            if pv * 0.995 <= c_now <= pv * hi_band:
                cand_R.append((pv, pm))
        if np.isfinite(cyq_sup_p) and np.isfinite(win_v) and win_v >= 0.65 and (cyq_sup_p * 0.995 <= c_now <= cyq_sup_p * hi_band):
            if np.any(c[max(0, n - 31) : max(1, n - 2)] < 0.985 * cyq_sup_p):
                cand_R.append((cyq_sup_p, max(0, n - 31)))

        for R, zm in cand_R:
            k_start = max(zm + 5, n - 26, 1)
            k_end = n - 1  # k <= n-2
            for k in range(k_end - 1, k_start - 1, -1):
                hk, lk, ok, ck = float(h[k]), float(l[k]), float(o[k]), float(c[k])
                usr_k = (hk - max(ok, ck)) / max(hk - lk, 1e-6) if hk > lk else 0.0
                if float(c[k - 1]) <= 1.01 * R and ck > R * (1.0 + brk_m) and ck > ok and usr_k < 0.38:
                    mtk = float(ma20_turn_prev[k]) if np.isfinite(ma20_turn_prev[k]) else np.nan
                    tk = float(turn_frac[k]) if np.isfinite(turn_frac[k]) else 0.0
                    vol_ok = np.isfinite(mtk) and mtk > 0 and tk >= 1.30 * mtk
                    two_close_ok = (k + 1 < n) and (float(c[k + 1]) > R * (1.0 + brk_m))
                    if not (vol_ok or two_close_ok):
                        continue
                    post_c = c[k + 1 :]
                    if len(post_c) == 0 or float(np.nanmin(post_c)) < R * (1.0 - hold_tol):
                        continue
                    low5 = float(np.nanmin(l[max(k + 1, n - 5) :]))
                    if low5 > R * (1.0 + max(0.025, 0.55 * atr)):
                        continue
                    t_now = float(turn_frac[-1]) if np.isfinite(turn_frac[-1]) else 0.0
                    t_prev = float(turn_frac[-2]) if (n >= 2 and np.isfinite(turn_frac[-2])) else t_now
                    t_rec = t_now if (n - 1 == k + 1) else min(t_now, 0.5 * (t_now + t_prev))
                    if tk <= 0 or t_rec <= 0.85 * tk:
                        if not np.isfinite(flipped_sup) or R > flipped_sup:
                            flipped_sup = R
                            flip_hold = True
                        break

    # 4) v6.1 防线舒服 (f07_stop_sweet_v61, Exp1 G10: win>=50%, rr>=1.0, 10/20cm 均衡)
    bull_ma = bool(above_lt and np.isfinite(st_now) and (st_now > lt_now) and lt_not_fall)
    sup_cands: List[Tuple[float, bool]] = []
    if flip_hold and np.isfinite(flipped_sup):
        sup_cands.append((flipped_sup, True))
    if bull_ma and np.isfinite(st_now) and st_now < c_now:
        sup_cands.append((st_now, False))
    if bull_ma and np.isfinite(lt_now) and lt_now <= c_now:
        sup_cands.append((lt_now, True))
    if above_lt and np.isfinite(cyq_sup_p) and cyq_sup_p < c_now and np.isfinite(win_v) and win_v >= 0.55:
        sup_cands.append((cyq_sup_p, False))
    if bull_ma and np.isfinite(nl_now) and nl_now < c_now:
        sup_cands.append((nl_now, False))

    f07_v61 = False
    if sup_cands and above_lt and (not heavy_wall) and (not trap_veto) and np.isfinite(win_v) and win_v >= win_min:
        best_sup, is_flip_or_y = (flipped_sup, True) if (flip_hold and np.isfinite(flipped_sup)) else max(sup_cands, key=lambda x: x[0])
        s_dist = (c_now - best_sup) / c_now
        max_d = min(0.10 if is_20cm else 0.08, 1.8 * atr)
        lo_d = -0.005 if is_flip_or_y else max(0.01, 0.30 * atr)
        min_denom = max(max(s_dist, 0.0), 0.035 if is_20cm else 0.025)
        if lo_d <= s_dist <= max_d and d_overhead >= max(0.06, rr_min * min_denom):
            f07_v61 = True

    # 5) v6.1 蓄势过前高 (f04_break_qual_v61, Exp1c: 250日邻近缩量横蓄或顶底互换, 禁假突破)
    fake_brk_5d = False
    if np.isfinite(nh_now) and nh_now > 0:
        for kk in range(max(0, n - 5), n):
            if float(h[kk]) > 1.005 * nh_now and float(c[kk]) < nh_now:
                fake_brk_5d = True
                break
    target_r = npeak_over if np.isfinite(npeak_over) else nh_now
    coil_lo_m = 0.93 if is_20cm else 0.95
    coil_ok = False
    if np.isfinite(target_r) and target_r > 0 and (coil_lo_m * target_r <= c_now <= 1.03 * target_r):
        c_cnt = 0
        for kk in range(max(0, n - 5), n):
            mtk = float(ma20_turn_prev[kk]) if np.isfinite(ma20_turn_prev[kk]) else np.nan
            tk = float(turn_frac[kk]) if np.isfinite(turn_frac[kk]) else np.nan
            if np.isfinite(mtk) and np.isfinite(tk) and tk < mtk and (coil_lo_m * target_r <= float(c[kk]) <= 1.03 * target_r):
                c_cnt += 1
        coil_ok = c_cnt >= 2
    f04_v61 = bool(above_lt and lt_not_fall and (not heavy_wall) and (not trap_veto) and (not fake_brk_5d) and (flip_hold or coil_ok))

    return {
        "cyq_winner": round(float(win_v), 4) if np.isfinite(win_v) else np.nan,
        "cyq_poc": round(float(poc_v), 2) if np.isfinite(poc_v) else np.nan,
        "cyq_overhang_15": round(float(ov15_v), 4) if np.isfinite(ov15_v) else np.nan,
        "sr250_d_overhead": round(float(d_overhead), 4) if np.isfinite(d_overhead) else np.nan,
        "sr250_overhead_src": over_src,
        "support_flip_hold": bool(flip_hold),
        "flipped_support": round(float(flipped_sup), 2) if np.isfinite(flipped_sup) else np.nan,
        "f07_stop_sweet_v61": bool(f07_v61),
        "f04_break_qual_v61": bool(f04_v61),
        "is_short_hist": bool(n < 250),
    }


def compute_single_stock_v3_features(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    v: np.ndarray,
    ywl_fn=None,
    fsh: Optional[np.ndarray] = None,
    c_raw: Optional[np.ndarray] = None,
    dates: Optional[Sequence[str]] = None,
    sec_pct_by_date: Optional[Dict[str, float]] = None,
    code6: str = "",
    p02_cool_days: int = 15,
    p02_s2_cool_days: int = 10,
    centipede_pstd_10cm: float = 2.0,
    centipede_pstd_20cm: float = 3.2,
    amt: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """计算单只股票在末日 t 的全部严格因果 v3/v4/v5/v6 特征（完全向后兼容 5 参/6 参调用）。"""
    n = len(c)
    rec: Dict[str, Any] = {
        "valid_bars": n >= MIN_BARS,
        "above_ma20": False,
        "close": float(c[-1]) if n else np.nan,
        "st_t1": np.nan,
        "lt_t1": np.nan,
        "dim_ywl_trend": np.nan,
        "dim_ywl_bull_gated": np.nan,
        "bias_w": np.nan,
        "bias_atr_w": np.nan,
        "ret_5d": np.nan,
        "ret_10d": np.nan,
        "ret_20d": np.nan,
        "ret_60d": np.nan,
        "m2b_bias18": False,
        "m3a_highpos": False,
        "f4c_stall3d": False,
        "m4_ywl_pullback": False,
        "s1_near_resist": False,
        "s2_valid_breakout": False,
        "s3_breakout_pullback": False,
        "v1_unreclaimed": False,
        # v4 Z 哥严格因果排雷与弹性诊断特征
        "atr20_pct": np.nan,
        "amp20_pct": np.nan,
        "max1d_ret_20d": np.nan,
        "turn20_mean": np.nan,
        "is_dead_fish": False,
        "centipede_score": 0,
        "is_centipede": False,
        "is_34_yin_trap": False,
        "is_34_yin_trap_3d": False,
        "is_s1_top_bear_3d": False,
        "is_s1_top_bear_5d": False,
        "turn_10d": np.nan,
        "turn_ok_38": True,
        "turn_yang3_30d": 0.0,
        "turn_yang3_ok": True,
        "llv60_ratio": np.nan,
        "not_doubled_60d": True,
        # v5 严格因果核心因子与场景锁特征
        "mcap_yi": np.nan,
        "mcap_tier": MCAP_TIER_SMALL,
        "f02_wave_stage": 0,
        "f02_wave_step": 0,
        "f02_wave_gain_pct": np.nan,
        "f04_break_quality": np.nan,
        "f05_overhang_turn": np.nan,
        "f06_ignite_dist_mid": np.nan,
        "f06_ignite_hold_open": -1,
        "f07_room_to_nh": np.nan,
        "f07_stop_sweet": False,
        "f09_breath_ratio": np.nan,
        "f10_down_clv_10d": np.nan,
        "f11_bear_exhaust": np.nan,
        "f14_macd_bot_div": False,
        "f15_macd_top_div_3d": False,
        "f16_dn_vol_dump": False,
        "f17_prev_is_breakout": False,
        "f17_34_yin_locked": False,
        "f17_34_yin_locked_3d": False,
        "f18_sec_beat_resilience": np.nan,
        "f18_sec_beat_days": 0,
        "f20_max_consec_30d": 0,
        "f20_big_yang_30d": 0,
        "f20_yaogu_ashar": False,
        "f20_mild_footprint": False,
        # v6 严格因果完美图形徽章与主力出货五式冷却锁特征
        "f03_er20": np.nan,
        "p02_s1_giant_yin": False,
        "p02_s2_subpeak_yin": False,
        "p02_s2_cool_10d": False,
        "p02_s3_step_down": False,
        "p02_s4_double_top_yin": False,
        "p02_s5_top_green_fat": False,
        "p02_days_since_s1": -1,
        "p02_s1_cool_20d": False,
        "p02_s1_cool_rem": 0,
        "p02_s1_trigger_date": "",
        "p02_hard_red": False,
        "p03_has_down_keyk_20d": False,
        "p03_pit_rim_hold": False,
        "p04_smoothness": np.nan,
        "p05_b1_peak_shrink_doji": np.nan,
        "p05_shrink_ratio": np.nan,
        "p13_brick_pattern_type": 0,
        "p14_brick_health": np.nan,
        "p15_needle_slope_wash": np.nan,
    }
    if n < MIN_BARS:
        return rec

    if ywl_fn is None:
        ywl_fn = _load_ywl_fn()

    c_now = float(c[-1])
    ma20 = float(np.mean(c[-20:]))
    rec["above_ma20"] = bool(c_now > ma20)

    if c[-6] > 0:
        rec["ret_5d"] = (c_now / float(c[-6]) - 1.0) * 100.0
    if c[-11] > 0:
        rec["ret_10d"] = (c_now / float(c[-11]) - 1.0) * 100.0
    if c[-21] > 0:
        rec["ret_20d"] = (c_now / float(c[-21]) - 1.0) * 100.0

    # 1) 日频黄白线（仓内唯一实现）
    yellow_raw, white_raw = ywl_fn(c.tolist())
    yellow = np.array([np.nan if x is None else float(x) for x in yellow_raw], dtype=np.float64)
    white = np.array([np.nan if x is None else float(x) for x in white_raw], dtype=np.float64)
    st_now, lt_now = float(white[-1]), float(yellow[-1])
    rec["st_t1"] = st_now
    rec["lt_t1"] = lt_now

    # ATR20
    c_prev = np.empty(n, dtype=np.float64)
    c_prev[0] = np.nan
    c_prev[1:] = c[:-1]
    tr = np.where(
        np.isfinite(c_prev),
        np.maximum(h - l, np.maximum(np.abs(h - c_prev), np.abs(l - c_prev))),
        h - l,
    )
    atr20 = float(np.mean(tr[-20:]))

    if np.isfinite(st_now) and st_now > 0:
        bw = (c_now - st_now) / st_now * 100.0
        rec["bias_w"] = bw
        rec["m2b_bias18"] = bool(bw > 18.0)
        if np.isfinite(atr20) and atr20 > 1e-8:
            rec["bias_atr_w"] = (c_now - st_now) / atr20

    # M1_ywl_trend: 35*I[ST>LT] + 25*I[C>=LT] + 20*I[LT>=LT_{t-5}] + 20*I[ST>=ST_{t-5}]
    if (
        n >= 6
        and np.isfinite(lt_now)
        and np.isfinite(yellow[-6])
        and np.isfinite(st_now)
        and np.isfinite(white[-6])
    ):
        rec["dim_ywl_trend"] = (
            35.0 * float(st_now > lt_now)
            + 25.0 * float(c_now >= lt_now)
            + 20.0 * float(lt_now >= yellow[-6])
            + 20.0 * float(st_now >= white[-6])
        )
        if (
            st_now > lt_now
            and lt_now >= yellow[-6]
            and np.isfinite(rec["bias_w"])
            and -3.0 <= rec["bias_w"] <= 3.0
            and c_now >= 0.98 * lt_now
        ):
            rec["m4_ywl_pullback"] = True
    else:
        # 2026-12-15 Exp2 修复次新(<119根K线) MA114 预热不足假 50 分：改降级短中均线趋势，不再硬填 50
        rec["is_short_ipo"] = True
        if n >= 60 and np.isfinite(st_now) and np.isfinite(white[-6]):
            ma57_now = float(np.mean(c[-57:]))
            ma57_t5 = float(np.mean(c[-62:-5])) if n >= 62 else ma57_now
            rec["dim_ywl_trend"] = (
                35.0 * float(st_now > ma57_now)
                + 25.0 * float(c_now >= ma57_now)
                + 20.0 * float(ma57_now >= ma57_t5)
                + 20.0 * float(st_now >= white[-6])
            )
        else:
            rec["dim_ywl_trend"] = np.nan

    # 2) ZG 高位红线 M3a: dist120 < 10% & rise20 > 50%
    hi120 = float(np.max(h[-120:]))
    dist120 = ((hi120 / c_now - 1.0) * 100.0) if (hi120 > 0 and c_now > 0) else 999.0
    rise20 = rec["ret_20d"] if np.isfinite(rec["ret_20d"]) else 0.0
    rec["m3a_highpos"] = bool(dist120 < 10.0 and rise20 > 50.0)

    # 统一提前计算除权安全换手口径 v_eff / ma5_v / ma20_v / ma20_v_prev 与 is_20cm_stk（供 V1/P02/F04-F18 共享，fsh 缺失时自动回退 v）
    is_20cm_stk = str(code6).startswith(("300", "301", "688", "689"))
    tr_pct = np.where(np.isfinite(c_prev) & (c_prev > 0), tr / c_prev * 100.0, np.nan)
    r1 = np.where(np.isfinite(c_prev) & (c_prev > 0), (c / c_prev - 1.0) * 100.0, np.nan)
    if fsh is not None and len(fsh) == n:
        fsh_arr = np.asarray(fsh, dtype=np.float64)
        turn_p = np.where(np.isfinite(v) & np.isfinite(fsh_arr) & (fsh_arr > 0), v / fsh_arr * 100.0, np.nan)
    else:
        turn_p = np.full(n, np.nan, dtype=np.float64)
    use_turn_vol = bool(np.sum(np.isfinite(turn_p[-25:])) >= 15)
    v_eff = np.where(np.isfinite(turn_p) & (turn_p >= 0), turn_p, np.nan) if use_turn_vol else np.where(np.isfinite(v) & (v >= 0), v, np.nan)
    v_clean = np.where(np.isfinite(v_eff), v_eff, 0.0)
    cs_v = np.concatenate([[0.0], np.cumsum(v_clean)])
    idx_a = np.arange(n)
    lo5 = np.maximum(0, idx_a - 4)
    lo20 = np.maximum(0, idx_a - 19)
    ma5_v = (cs_v[idx_a + 1] - cs_v[lo5]) / np.maximum(1, idx_a - lo5 + 1)
    ma20_v = (cs_v[idx_a + 1] - cs_v[lo20]) / np.maximum(1, idx_a - lo20 + 1)
    ma20_v_prev = np.empty(n, dtype=np.float64)
    ma20_v_prev[0] = np.nan
    ma20_v_prev[1:] = ma20_v[:-1]

    # 3) 高位放量滞涨/长上影 3 日未收复 F4c（与 ablation.py L464-480 完全对齐）
    f4c = False
    for k in range(max(20, n - 3), n):
        w60_lo = max(0, k - 59)
        hh60_k = float(np.max(h[w60_lo : k + 1]))
        ll60_k = float(np.min(l[w60_lo : k + 1]))
        p60_k = ((c[k] - ll60_k) / (hh60_k - ll60_k) * 100.0) if (hh60_k > ll60_k) else 0.0
        r20_k = ((c[k] / c[k - 20] - 1.0) * 100.0) if (k >= 20 and c[k - 20] > 0) else 0.0
        avg20_v = float(np.mean(v[k - 20 : k]))
        vr20_k = (float(v[k]) / avg20_v) if avg20_v > 0 else 0.0
        ret1_k = (c[k] / c[k - 1] - 1.0) if (k >= 1 and c[k - 1] > 0) else 0.0
        rng_k = float(h[k] - l[k])
        if rng_k > 1e-8:
            usr_k = (float(h[k]) - max(float(o[k]), float(c[k]))) / rng_k
            clv_k = (2.0 * float(c[k]) - float(h[k]) - float(l[k])) / rng_k
        else:
            usr_k, clv_k = 0.0, 0.0
        is_f4b_k = (
            (p60_k >= 70.0 or r20_k >= 20.0)
            and vr20_k >= 2.0
            and ((usr_k >= 0.45 and ret1_k < 0.04) or (ret1_k <= 0.01 and clv_k <= -0.40))
        )
        if is_f4b_k and c_now < float(h[k]):
            f4c = True
            break
    rec["f4c_stall3d"] = f4c

    # 4) 修正版 V1（仅作橙色风险提示，不封顶）：60 根内除权安全天量巨阴（10cm<-5% / 20cm<-7%）后未收复
    start_v1 = max(20, n - 60)
    v1_body_th = -7.0 if is_20cm_stk else -5.0
    for i in range(start_v1, n):
        avg20_i = float(ma20_v_prev[i]) if np.isfinite(ma20_v_prev[i]) else 0.0
        vi = float(v_eff[i]) if np.isfinite(v_eff[i]) else 0.0
        if avg20_i <= 0 or o[i] <= 0:
            continue
        body_ret = (float(c[i]) / float(o[i]) - 1.0) * 100.0
        if vi > avg20_i * 2.5 and body_ret < v1_body_th:
            top = max(float(o[i]), float(c[i]))
            max_after = float(np.max(c[i + 1 :])) if (i + 1 < n) else float(c[i])
            if max_after < top:
                rec["v1_unreclaimed"] = True
                break

    # 5) 零权重形态标签：S1 近压蓄势 / S2 突破慎追 / S3 破后缩量回踩（严格因果）
    def _upper_resist_at(idx: int) -> float:
        if idx < 25:
            return np.nan
        # 箱体检测（20日横盘振幅<=18%且净位移/振幅<=0.55）
        b_hi = float(np.max(h[idx - 20 : idx]))
        b_lo = float(np.min(l[idx - 20 : idx]))
        amp = (b_hi - b_lo) / b_lo if b_lo > 0 else 1.0
        net = abs(float(c[idx - 1]) / float(c[idx - 20]) - 1.0) if c[idx - 20] > 0 else 1.0
        if amp <= 0.18 and (amp > 1e-6 and net / amp <= 0.55):
            return b_hi
        # 否则用 [idx-60, idx-5] 严格截断前高
        lo_i = max(0, idx - 60)
        hi_i = max(lo_i + 1, idx - 4)
        return float(np.max(h[lo_i:hi_i]))

    u_now = _upper_resist_at(n - 1)
    avg20_now = float(np.mean(v[n - 21 : n - 1]))
    rng_now = float(h[-1] - l[-1])
    usr_now = ((float(h[-1]) - max(float(o[-1]), c_now)) / rng_now) if rng_now > 1e-8 else 0.0
    ret1_now = (c_now / float(c[-2]) - 1.0) if c[-2] > 0 else 0.0

    if np.isfinite(u_now) and u_now > 0:
        d_res = (u_now - c_now) / u_now
        if c_now <= u_now and 0.0 <= d_res <= 0.04:
            if ret1_now < 0.02 or usr_now >= 0.35 or (avg20_now > 0 and float(v[-1]) < 1.2 * avg20_now):
                rec["s1_near_resist"] = True
        if (
            c_now > u_now
            and float(c[-2]) <= u_now * 1.01
            and (c_now - u_now) / u_now <= 0.07
            and avg20_now > 0
            and float(v[-1]) / avg20_now >= 1.35
            and c_now > float(o[-1])
            and usr_now < 0.35
        ):
            rec["s2_valid_breakout"] = True

    # S3: 近 [t-12, t-2] 存在有效突破日 k，此后不破 0.985*u_k 且当日缩量贴近上沿
    if not rec["s2_valid_breakout"] and n >= 35:
        for k in range(n - 3, max(24, n - 14), -1):
            uk = _upper_resist_at(k)
            if not (np.isfinite(uk) and uk > 0):
                continue
            avg20_k = float(np.mean(v[k - 20 : k]))
            rng_k = float(h[k] - l[k])
            usr_k = ((float(h[k]) - max(float(o[k]), float(c[k]))) / rng_k) if rng_k > 1e-8 else 0.0
            is_brk_k = (
                float(c[k]) > uk
                and float(c[k - 1]) <= uk * 1.01
                and (float(c[k]) - uk) / uk <= 0.07
                and avg20_k > 0
                and float(v[k]) / avg20_k >= 1.35
                and float(c[k]) > float(o[k])
                and usr_k < 0.35
            )
            if not is_brk_k:
                continue
            min_c_after = float(np.min(c[k + 1 :]))
            if (
                min_c_after >= uk * 0.985
                and c_now >= uk * 0.99
                and c_now <= uk * 1.05
                and float(v[-1]) <= 0.75 * float(v[k])
            ):
                rec["s3_breakout_pullback"] = True
                break

    # 6) v4 Z 哥严格因果特征（低波死鱼 / 蜈蚣图 / 3/4阴量假突破 / 换手发散 / 60日翻倍；S1 统一由下方新版 P02 产出）
    if np.sum(np.isfinite(tr_pct[-20:])) >= 15:
        rec["atr20_pct"] = float(np.nanmean(tr_pct[-20:]))
    ll20 = float(np.nanmin(l[-20:]))
    hh20 = float(np.nanmax(h[-20:]))
    if np.isfinite(ll20) and ll20 > 0:
        rec["amp20_pct"] = float((hh20 - ll20) / ll20 * 100.0)
    if np.sum(np.isfinite(r1[-20:])) >= 15:
        rec["max1d_ret_20d"] = float(np.nanmax(r1[-20:]))
    if np.sum(np.isfinite(turn_p[-20:])) >= 10:
        rec["turn20_mean"] = float(np.nanmean(turn_p[-20:]))

    atr20_p = rec["atr20_pct"]
    amp20_p = rec["amp20_pct"]
    m1d_p = rec["max1d_ret_20d"]
    t20m_p = rec["turn20_mean"]
    cond_df1 = np.isfinite(atr20_p) and np.isfinite(amp20_p) and (atr20_p < 2.8) and (amp20_p < 15.0)
    cond_df2 = np.isfinite(m1d_p) and np.isfinite(t20m_p) and (m1d_p < 3.5) and (t20m_p < 0.80)
    rec["is_dead_fish"] = bool(cond_df1 or cond_df2)

    # 6.2 蜈蚣图 20 日五因子（Z 哥正本口径）
    bd20 = np.abs(c[-20:] - o[-20:])
    up_r = float(np.mean((bd20 > 0) & ((h[-20:] - c[-20:]) > 2.0 * bd20)))
    dn_r = float(np.mean((bd20 > 0) & ((c[-20:] - l[-20:]) > 2.0 * bd20)))
    dj_r = float(np.mean((o[-20:] > 0) & (bd20 / np.maximum(o[-20:], 1e-9) < 0.01)))
    vm20 = float(np.mean(v[-20:]))
    vcv = float(np.std(v[-20:], ddof=0) / vm20) if vm20 > 0 else 0.0
    tot_chg = (c_now - float(o[-20])) / float(o[-20]) if o[-20] > 0 else 0.0
    pstd = float(np.nanstd(r1[-20:], ddof=0)) if np.sum(np.isfinite(r1[-20:])) >= 15 else 0.0
    pstd_th = float(centipede_pstd_20cm) if is_20cm_code(code6) else float(centipede_pstd_10cm)
    c_sc = (
        (20 if up_r > 0.40 else (10 if up_r > 0.25 else 0))
        + (20 if dn_r > 0.40 else (10 if dn_r > 0.25 else 0))
        + (20 if dj_r > 0.30 else (10 if dj_r > 0.15 else 0))
        + (20 if vcv > 0.80 else (10 if vcv > 0.50 else 0))
        + (20 if (abs(tot_chg) < 0.05 and pstd > pstd_th) else (10 if (abs(tot_chg) < 0.05 or pstd > pstd_th) else 0))
    )
    rec["centipede_score"] = int(c_sc)
    rec["is_centipede"] = bool(c_sc >= 60)

    # 6.3 四分之三阴量假突破（当日 & 近 3 日未收复）
    rec["is_34_yin_trap"] = bool(
        np.isfinite(r1[-2])
        and (r1[-2] >= 3.0)
        and (c[-2] > o[-2])
        and (c_now < o[-1])
        and (v[-1] > 0.75 * v[-2])
    )
    trap_3d = False
    for k in range(max(2, n - 3), n):
        is_34_k = (
            np.isfinite(r1[k - 1])
            and (r1[k - 1] >= 3.0)
            and (c[k - 1] > o[k - 1])
            and (c[k] < o[k])
            and (v[k] > 0.75 * v[k - 1])
        )
        if is_34_k and (k == n - 1 or c_now < max(float(o[k]), float(c[k]))):
            trap_3d = True
            break
    rec["is_34_yin_trap_3d"] = bool(trap_3d)

    # 6.4 S1 顶部放量长阴（2026-12-15 PIT 实证统一至下方新版 P02 S1：脱离成本区 + 斜率加速 + 除权安全 v_eff + 10/20cm，消除双口径打架）

    # 6.5 换手发散（10日累计 & Z 哥正本近30日最近3根大阳线换手和，缺失 fail-safe 放行）
    if np.sum(np.isfinite(turn_p[-10:])) >= 5:
        t10 = float(np.nansum(turn_p[-10:]))
        rec["turn_10d"] = t10
        rec["turn_ok_38"] = bool(t10 < 38.0)
    w30_lo = max(1, n - 30)
    big_yang_idx = [i for i in range(w30_lo, n) if np.isfinite(r1[i]) and r1[i] >= 3.0 and c[i] > o[i]]
    last3 = big_yang_idx[-3:]
    if last3:
        t_vals = [turn_p[i] for i in last3]
        if all(np.isfinite(x) for x in t_vals):
            ty3 = float(sum(t_vals))
            rec["turn_yang3_30d"] = ty3
            rec["turn_yang3_ok"] = bool(ty3 < 38.0)

    # 6.6 60 日翻倍高位
    ll60 = float(np.nanmin(l[-60:]))
    if np.isfinite(ll60) and ll60 > 0:
        ratio60 = float(c_now / ll60)
        rec["llv60_ratio"] = ratio60
        rec["not_doubled_60d"] = bool(ratio60 < 2.0)

    # 7) v5 严格因果核心因子与场景锁（F01/F02/F04/F05/F06/F07/F09/F10/F11/F14/F15/F16/F17/F18/F20）
    if n >= 61 and c[-61] > 0:
        rec["ret_60d"] = float((c_now / float(c[-61]) - 1.0) * 100.0)

    # 7.1 T-1 PIT 流通市值（亿元）与 mcap_tier 枚举（0=<40亿, 1=40-150亿, 2>=150亿）
    if fsh is not None and len(fsh) == n and n >= 2:
        fsh_arr_v5 = np.asarray(fsh, dtype=np.float64)
        px_prev = (
            float(c_raw[-2])
            if (c_raw is not None and len(c_raw) == n and np.isfinite(c_raw[-2]) and c_raw[-2] > 0)
            else float(c[-2])
        )
        if np.isfinite(px_prev) and px_prev > 0 and np.isfinite(fsh_arr_v5[-2]) and fsh_arr_v5[-2] > 0:
            mc_yi = float(px_prev * fsh_arr_v5[-2] / 1e8)
            rec["mcap_yi"] = mc_yi
            rec["mcap_tier"] = classify_mcap_tier(mc_yi)

    # 2026-12-15 A 股制度红线特征（面值/流动性/涨跌停锁死/炸板/短期A杀/单日天量换手）
    lim_r_stk = 0.195 if is_20cm_stk else 0.095
    rec["is_short_ipo"] = bool(rec.get("is_short_ipo") or (n < 119))
    cr_now = float(c_raw[-1]) if (c_raw is not None and len(c_raw) == n and np.isfinite(c_raw[-1]) and c_raw[-1] > 0) else np.nan
    rec["close_raw"] = round(cr_now, 3) if np.isfinite(cr_now) else np.nan
    if amt is not None and len(amt) == n:
        amt_a = np.asarray(amt, dtype=np.float64)
        a5_sl = amt_a[-5:]
        a5_fin = a5_sl[np.isfinite(a5_sl) & (a5_sl >= 0)]
        rec["amt_5d_wan"] = round(float(np.mean(a5_fin)) / 10000.0, 1) if len(a5_fin) >= 3 else np.nan
    else:
        rec["amt_5d_wan"] = np.nan

    ret1_frac = (c_now / float(c[-2]) - 1.0) if (n >= 2 and c[-2] > 0) else np.nan
    is_zt_now = bool(np.isfinite(ret1_frac) and ret1_frac >= lim_r_stk and c_now >= float(h[-1]) - 1e-4)
    is_dt_now = bool(np.isfinite(ret1_frac) and ret1_frac <= -lim_r_stk and c_now <= float(l[-1]) + 1e-4)
    one_word_now = bool(abs(float(h[-1]) - float(l[-1])) <= 1e-4 and abs(float(o[-1]) - c_now) <= 1e-4)
    rec["is_limit_down"] = is_dt_now
    rec["is_yizi_zt"] = bool(is_zt_now and one_word_now)
    rec["is_feng_zt"] = is_zt_now
    rec["usr_now"] = float((float(h[-1]) - max(float(o[-1]), c_now)) / max(float(h[-1]) - float(l[-1]), 1e-6)) if float(h[-1]) > float(l[-1]) else 0.0

    # 近3/5日炸板、近3日长上影/T+1高开闷杀、短期A杀
    zb_flags = np.zeros(n, dtype=bool)
    ush_flags = np.zeros(n, dtype=bool)
    gap_dump_flags = np.zeros(n, dtype=bool)
    wick_thr_stk = 0.035 if is_20cm_stk else 0.020
    for kk in range(max(1, n - 5), n):
        pk_c = float(c[kk - 1])
        if pk_c > 0:
            if (float(h[kk]) / pk_c - 1.0) >= lim_r_stk and (float(c[kk]) / pk_c - 1.0) < lim_r_stk - 0.015:
                zb_flags[kk] = True
            if (float(o[kk]) / pk_c - 1.0) >= 0.02 and float(o[kk]) > 0 and (float(c[kk]) / float(o[kk]) - 1.0) <= -0.025:
                gap_dump_flags[kk] = True
        rng_k = float(h[kk]) - float(l[kk])
        if rng_k > 1e-6 and float(c[kk]) > 0:
            wk = float(h[kk]) - max(float(o[kk]), float(c[kk]))
            if (wk / rng_k) >= 0.45 and (wk / float(c[kk])) >= wick_thr_stk:
                ush_flags[kk] = True
    rec["zhaban_today"] = bool(zb_flags[-1])
    rec["zhaban_3d"] = bool(np.any(zb_flags[-3:]))
    rec["zhaban_5d"] = bool(np.any(zb_flags[-5:]))
    rec["trap_veto_v61"] = bool(np.any(zb_flags[-5:]) or np.any(ush_flags[-3:]) or np.any(gap_dump_flags[-3:]))
    hh20_now = float(np.nanmax(h[-20:])) if n >= 20 else float(np.nanmax(h))
    dd20_now = (c_now / hh20_now - 1.0) if (hh20_now > 0 and np.isfinite(c_now)) else 0.0
    r5_frac = (rec["ret_5d"] / 100.0) if np.isfinite(rec.get("ret_5d", np.nan)) else 0.0
    rec["akill_now"] = bool(dd20_now <= -0.20 and r5_frac <= -0.10)

    # 换手率特征（v_eff / ma5_v / ma20_v / ma20_v_prev 已在上方统一计算）
    turn_frac_arr = np.where(np.isfinite(turn_p) & (turn_p >= 0), turn_p / 100.0, np.nan)
    rec["turn_1d_frac"] = float(turn_frac_arr[-1]) if np.isfinite(turn_frac_arr[-1]) else np.nan
    t10_sl = turn_frac_arr[-10:]
    rec["turn_10d_frac"] = float(np.nansum(t10_sl)) if np.any(np.isfinite(t10_sl)) else np.nan

    # 7.2 严格因果分型 N 高 / N 低（F01 / F02 / F04 / F07 / F14 / F17 共用）
    nh_arr, nl_arr = _compute_causal_n_structure(h, l)
    nh_now = float(nh_arr[-1]) if np.isfinite(nh_arr[-1]) else np.nan
    nl_now = float(nl_arr[-1]) if np.isfinite(nl_arr[-1]) else np.nan

    # 7.3 F02 客观三波段计数（严格因果递推，逐 bar 记录 f02_stage_arr 供 v6 P02 严格因果复用）
    tp_fin = np.isfinite(turn_p)
    tp_val = np.where(tp_fin, turn_p, 0.0)
    cs_tp_v = np.concatenate([[0.0], np.cumsum(tp_val)])
    cs_tp_c = np.concatenate([[0], np.cumsum(tp_fin.astype(np.int32))])
    lo10 = np.maximum(0, idx_a - 9)
    c10_tp = cs_tp_c[idx_a + 1] - cs_tp_c[lo10]
    ma10_tp = np.where(c10_tp >= 5, (cs_tp_v[idx_a + 1] - cs_tp_v[lo10]) / np.maximum(1, c10_tp), np.nan)
    c20_tp = cs_tp_c[idx_a + 1] - cs_tp_c[lo20]
    ma20_tp = np.where(c20_tp >= 10, (cs_tp_v[idx_a + 1] - cs_tp_v[lo20]) / np.maximum(1, c20_tp), np.nan)
    ma20_tp_prev = np.empty(n, dtype=np.float64)
    ma20_tp_prev[0] = np.nan
    ma20_tp_prev[1:] = ma20_tp[:-1]
    tacc_arr = np.where(
        np.isfinite(ma10_tp) & np.isfinite(ma20_tp_prev) & (ma20_tp_prev > 1e-6),
        np.clip(ma10_tp / ma20_tp_prev, 0.0, 10.0),
        1.0,
    )
    hh60_c_arr = _rolling_max_1d(c, 60)
    ll60_l_arr = _rolling_min_1d(l, 60)

    f02_stage_arr = np.zeros(n, dtype=np.int8)
    wave_active = False
    step_cnt = 0
    anchor_low = np.nan
    wave_start_px = np.nan
    last_cnt_nh = np.nan
    w_stage = 0
    w_gain = np.nan
    for k in range(n):
        stk = float(white[k]) if np.isfinite(white[k]) else np.nan
        ltk = float(yellow[k]) if np.isfinite(yellow[k]) else np.nan
        ck = float(c[k])
        lk = float(l[k])
        if not (np.isfinite(stk) and np.isfinite(ltk) and ltk > 0 and np.isfinite(ck)):
            continue
        hh60_ck = float(hh60_c_arr[k])
        deep_dd = np.isfinite(hh60_ck) and (hh60_ck > 0) and (ck <= hh60_ck * 0.80) and (ck < stk)
        reset = (ck < ltk) or (stk < ltk) or deep_dd
        if reset:
            wave_active = False
            step_cnt = 0
            anchor_low = min(anchor_low, lk) if np.isfinite(anchor_low) else lk
            wave_start_px = np.nan
            last_cnt_nh = np.nan
            w_stage = 0
            w_gain = np.nan
            continue
        if stk > ltk and ck >= ltk:
            if (not wave_active) and (ck >= stk):
                wave_active = True
                step_cnt = 1
                ll60_k = float(ll60_l_arr[k])
                base_px = min(anchor_low, lk) if np.isfinite(anchor_low) else (ll60_k if np.isfinite(ll60_k) else lk)
                wave_start_px = max(base_px, 1e-6)
                last_cnt_nh = nh_arr[k]
                anchor_low = np.nan
            elif wave_active:
                nhk = nh_arr[k]
                if np.isfinite(nhk):
                    if not np.isfinite(last_cnt_nh):
                        last_cnt_nh = nhk
                    elif nhk > last_cnt_nh * 1.03 and ck > last_cnt_nh:
                        step_cnt = min(step_cnt + 1, 9)
                        last_cnt_nh = nhk
        if wave_active and np.isfinite(wave_start_px) and wave_start_px > 0:
            w_gain = (ck / wave_start_px - 1.0) * 100.0
            tacc_k = float(tacc_arr[k])
            if (step_cnt >= 3) or (w_gain >= 55.0) or (step_cnt >= 2 and w_gain >= 35.0 and tacc_k >= 1.5):
                st_k = 3
            elif (step_cnt == 2) or (w_gain >= 25.0):
                st_k = 2
            else:
                st_k = 1
            f02_stage_arr[k] = st_k
            if k == n - 1:
                w_stage = st_k
    if np.isfinite(rec.get("dim_ywl_trend", np.nan)) and float(rec["dim_ywl_trend"]) <= 55.0:
        w_stage = 0
    rec["f02_wave_stage"] = int(w_stage)
    rec["f02_wave_step"] = int(step_cnt)
    rec["f02_wave_gain_pct"] = float(w_gain) if np.isfinite(w_gain) else np.nan
    rec["dim_ywl_bull_gated"] = compute_dim_ywl_bull_gated(
        rec["dim_ywl_trend"], rec["bias_w"], rec["f02_wave_stage"]
    )

    # 7.4 F04 过前 N 高防骗炮质量（风化天数>=10 + 前高下缩量横蓄 + 破后缩量回踩守住）
    if np.isfinite(nh_now) and nh_now > 0:
        nh_age = 1
        for k in range(n - 2, max(-1, n - 61), -1):
            if np.isfinite(nh_arr[k]) and abs(nh_arr[k] - nh_now) <= nh_now * 0.002:
                nh_age += 1
            else:
                break
        coil_cnt = 0
        for k in range(max(1, n - 5), n - 1):
            if (
                np.isfinite(nh_arr[k]) and nh_arr[k] > 0
                and nh_arr[k] * 0.95 <= c[k] <= nh_arr[k] * 1.005
                and np.isfinite(ma20_v_prev[k]) and np.isfinite(v_eff[k]) and v_eff[k] < ma20_v_prev[k]
            ):
                coil_cnt += 1
        retest = False
        for k in range(max(1, n - 6), n - 1):
            nhp = nh_arr[k - 1]
            if np.isfinite(nhp) and nhp > 0 and c[k] > nhp and c[k - 1] <= nhp:
                if c_now >= nhp * 0.985 and l[-1] <= nhp * 1.02 and np.isfinite(v_eff[-1]) and v_eff[-1] < ma5_v[-1]:
                    retest = True
                    break
        rec["f04_break_quality"] = float((1.0 if nh_age >= 10 else 0.0) + (1.0 if coil_cnt >= 2 else 0.0) + (1.0 if retest else 0.0))

    # 7.5 F05 上方套牢墙厚度（[n-120..n-2] 不含当日，典型价落在 [1.03*C, 1.15*C] 的累计换手率 %）
    lo5_w = max(0, n - 120)
    tp_win = (h[lo5_w : n - 1] + l[lo5_w : n - 1] + c[lo5_w : n - 1]) / 3.0
    tn_win = turn_p[lo5_w : n - 1]
    if np.sum(np.isfinite(tn_win)) >= 20 and np.isfinite(c_now) and c_now > 0:
        in_band = (tp_win >= c_now * 1.03) & (tp_win <= c_now * 1.15) & np.isfinite(tn_win)
        rec["f05_overhang_turn"] = float(np.sum(np.where(in_band, tn_win, 0.0)))

    # 7.6 F06 主力点火大阳成本锚（近 30 日不含当日）
    ig_idx = -1
    for k in range(max(1, n - 31), n - 1):
        if (
            np.isfinite(r1[k]) and r1[k] >= 5.0 and c[k] > o[k]
            and np.isfinite(ma20_v_prev[k]) and ma20_v_prev[k] > 0 and np.isfinite(v_eff[k]) and v_eff[k] >= 2.0 * ma20_v_prev[k]
        ):
            ig_idx = k
    if ig_idx >= 0:
        ig_mid = 0.5 * (float(o[ig_idx]) + float(c[ig_idx]))
        if ig_mid > 0:
            rec["f06_ignite_dist_mid"] = float((c_now / ig_mid - 1.0) * 100.0)
            rec["f06_ignite_hold_open"] = 1 if c_now >= float(o[ig_idx]) else 0

    # 7.7 F07 距前 N 高反弹空间（%）& 止损防线 2%-8% 甜蜜带
    if np.isfinite(nh_now) and nh_now > 0 and c_now > 0:
        rec["f07_room_to_nh"] = float((nh_now / c_now - 1.0) * 100.0)
    stop_candidates = [x for x in (nl_now, st_now, lt_now) if np.isfinite(x) and 0 < x < c_now]
    if stop_candidates and c_now > 0:
        best_stop = max(stop_candidates)
        s_dist = (c_now - best_stop) / c_now
        rec["f07_stop_sweet"] = bool(0.02 <= s_dist <= 0.08)

    # 7.8 F09 成交量红肥绿瘦比（近 20 日）
    m20v_now = float(ma20_v[-1])
    if np.isfinite(m20v_now) and m20v_now > 0:
        w20_c, w20_o, w20_v, w20_r = c[-20:], o[-20:], v_clean[-20:], r1[-20:]
        is_yg = w20_c > w20_o
        is_yn = w20_c < w20_o
        avg_yg = (float(np.sum(np.where(is_yg, w20_v, 0.0))) + m20v_now) / (float(np.sum(is_yg)) + 1.0)
        avg_yn = (float(np.sum(np.where(is_yn, w20_v, 0.0))) + m20v_now) / (float(np.sum(is_yn)) + 1.0)
        rg = float(np.clip(avg_yg / avg_yn, 0.2, 5.0)) if avg_yn > 0 else np.nan
        is_up = np.isfinite(w20_r) & (w20_r > 0)
        is_dn = np.isfinite(w20_r) & (w20_r < 0)
        avg_up = (float(np.sum(np.where(is_up, w20_v, 0.0))) + m20v_now) / (float(np.sum(is_up)) + 1.0)
        avg_dn = (float(np.sum(np.where(is_dn, w20_v, 0.0))) + m20v_now) / (float(np.sum(is_dn)) + 1.0)
        ud = float(np.clip(avg_up / avg_dn, 0.2, 5.0)) if avg_dn > 0 else np.nan
        if np.isfinite(rg) and np.isfinite(ud):
            rec["f09_breath_ratio"] = 0.5 * rg + 0.5 * ud

    # 7.9 F10 回调日下影暗接度（近 10 日）
    hl_rng = h[-10:] - l[-10:]
    clv10 = np.where(hl_rng > 1e-12, np.clip((c[-10:] - l[-10:]) / np.where(hl_rng > 1e-12, hl_rng, 1.0), 0.0, 1.0), 0.5)
    dn10 = np.isfinite(r1[-10:]) & (r1[-10:] < 0)
    rec["f10_down_clv_10d"] = float(np.mean(clv10[dn10])) if np.any(dn10) else float(np.mean(clv10))

    # 7.10 F11 极致地量 / 空头衰竭度（左侧专用）
    w60_m5 = ma5_v[max(0, n - 60) :]
    if len(w60_m5) >= 20 and np.isfinite(ma5_v[-1]):
        vol5_pct60 = float(np.mean(w60_m5 <= ma5_v[-1]))
        body_arr = np.abs(c - o)
        ma10_b = float(np.nanmean(body_arr[-10:]))
        b_shr = float(np.clip(body_arr[-1] / ma10_b, 0.0, 3.0)) if ma10_b > 1e-8 else 1.0
        rec["f11_bear_exhaust"] = (1.0 - vol5_pct60) * 0.6 + (1.0 - min(b_shr / 1.5, 1.0)) * 0.4

    # 7.11 严格因果 MACD (12, 26, 9) -> F14 底背离 & F15 右肩顶背离
    a12, a26, a9 = 2.0 / 13.0, 2.0 / 27.0, 2.0 / 10.0
    dif = np.empty(n, dtype=np.float64)
    hist = np.empty(n, dtype=np.float64)
    e12 = float(c[0])
    e26 = float(c[0])
    dea = 0.0
    dif[0] = 0.0
    hist[0] = 0.0
    for k in range(1, n):
        ck = float(c[k])
        e12 = a12 * ck + (1.0 - a12) * e12
        e26 = a26 * ck + (1.0 - a26) * e26
        dk = e12 - e26
        dea = a9 * dk + (1.0 - a9) * dea
        dif[k] = dk
        hist[k] = 2.0 * (dk - dea)

    # F14 N 型新低 + MACD 底背离（严格因果段状态机 + 左侧场景锁：必须非右侧多头波段且 DIF < 0）
    if n >= 35 and w_stage == 0 and dif[-1] < 0.0 and np.isfinite(nl_now) and nl_now > 0 and (not np.isfinite(nh_now) or c_now < nh_now):
        prev_nl_v = np.nan
        prev_seg_min_dif = np.nan
        prev_seg_garea = 0.0
        cur_seg_min_dif = np.nan
        cur_seg_garea = 0.0
        for k in range(1, n):
            nlk = nl_arr[k]
            dk = dif[k]
            hk = hist[k]
            hp = hist[k - 1]
            nl_chg = np.isfinite(nlk) and (not np.isfinite(prev_nl_v) or abs(nlk - prev_nl_v) > nlk * 0.002)
            if nl_chg:
                if np.isfinite(cur_seg_min_dif):
                    prev_seg_min_dif = cur_seg_min_dif
                    prev_seg_garea = cur_seg_garea
                prev_nl_v = nlk
                cur_seg_min_dif = dk
                cur_seg_garea = max(-hk, 0.0)
            elif hk < 0.0 and hp >= 0.0:
                if np.isfinite(cur_seg_min_dif) and cur_seg_garea > 0.0:
                    prev_seg_min_dif = cur_seg_min_dif
                    prev_seg_garea = cur_seg_garea
                cur_seg_min_dif = dk
                cur_seg_garea = -hk
            elif hk < 0.0:
                cur_seg_min_dif = min(cur_seg_min_dif, dk) if np.isfinite(cur_seg_min_dif) else dk
                cur_seg_garea += -hk
        low4 = float(np.min(l[-4:]))
        dif_div = (
            np.isfinite(prev_seg_min_dif)
            and np.isfinite(cur_seg_min_dif)
            and (prev_seg_min_dif < -0.005 * c_now)
            and (cur_seg_min_dif > prev_seg_min_dif * 0.85)
        )
        area_div = (prev_seg_garea > 1e-6) and (cur_seg_garea > 0.0) and (cur_seg_garea < prev_seg_garea * 0.70)
        turn_up = ((hist[-1] > hist[-2]) or (dif[-1] > dif[-2])) and (c_now >= float(o[-1]))
        f14_liq_ok = (not np.isfinite(rec.get("amt_5d_wan", np.nan))) or (float(rec["amt_5d_wan"]) >= 3000.0)
        f14_px_ok = (not np.isfinite(rec.get("close_raw", np.nan))) or (float(rec["close_raw"]) >= 2.0)
        rec["f14_macd_bot_div"] = bool((low4 <= nl_now * 1.02) and (dif_div or area_div) and turn_up and f14_liq_ok and f14_px_ok)

    # F15 右肩/冲刺新高 + MACD 顶背离（近 3 日）
    top_div_3d = False
    for k in range(max(61, n - 3), n):
        lp_c = float(np.max(c[max(0, k - 59) : k - 4]))
        lp_dif = float(np.max(dif[max(0, k - 59) : k - 4]))
        hh60_p = float(np.max(h[max(0, k - 60) : k]))
        r60_k = (c[k] / c[k - 60] - 1.0) * 100.0 if c[k - 60] > 0 else 0.0
        nhk = nh_arr[k]
        nh_ok = np.isfinite(nhk) and nhk > 0 and c[k] >= nhk * 0.98
        cond_td = (
            lp_dif > 0.0
            and h[k] >= lp_c * 0.98
            and (nh_ok or h[k] >= hh60_p * 0.99)
            and r60_k >= 15.0
            and dif[k] < lp_dif * 0.85
            and hist[k] < hist[k - 1]
            and ((np.isfinite(ma20_v_prev[k]) and ma5_v[k] < ma20_v_prev[k] * 0.95) or (np.isfinite(v_eff[k]) and v_eff[k] < ma5_v[k]))
        )
        if cond_td:
            top_div_3d = True
            break
    rec["f15_macd_top_div_3d"] = bool(top_div_3d)

    # 7.12 F16 左侧下跌放量砸盘
    if n >= 6 and c[-6] > 0 and np.isfinite(ma20_v_prev[-1]) and ma20_v_prev[-1] > 0:
        r5_v = (c_now / float(c[-6]) - 1.0) * 100.0
        rec["f16_dn_vol_dump"] = bool(r5_v <= -5.0 and c_now < float(o[-1]) and np.isfinite(v_eff[-1]) and v_eff[-1] >= 1.5 * ma20_v_prev[-1])

    # 7.13 F17 场景锁定版 3/4 阴量假突破（前一日必须为突破前N高或20日高阳线，次日收阴且量>0.75*昨量）
    locked_3d = False
    for k in range(max(2, n - 3), n):
        py3 = np.isfinite(r1[k - 1]) and (r1[k - 1] >= 3.0) and (c[k - 1] > o[k - 1])
        hh20_prev = float(np.max(c[max(0, k - 21) : k - 1])) if k >= 2 else np.nan
        brk_hh20 = np.isfinite(hh20_prev) and (c[k - 1] >= hh20_prev)
        nh_p2 = nh_arr[k - 2] if k >= 2 else np.nan
        brk_nh = np.isfinite(nh_p2) and nh_p2 > 0 and (c[k - 1] > nh_p2) and (c[k - 2] <= nh_p2 * 1.01)
        prev_brk = py3 and (brk_nh or brk_hh20)
        lk_k = prev_brk and (c[k] < o[k]) and np.isfinite(v_eff[k]) and np.isfinite(v_eff[k - 1]) and (v_eff[k] > 0.75 * v_eff[k - 1])
        if k == n - 1:
            rec["f17_prev_is_breakout"] = bool(prev_brk)
            rec["f17_34_yin_locked"] = bool(lk_k)
        if lk_k and (k == n - 1 or c_now < max(float(o[k]), float(c[k]))):
            locked_3d = True
    rec["f17_34_yin_locked_3d"] = bool(locked_3d)

    # 7.14 F18 板块挨打日抗跌先手（近 20 日，无挨打日严格保持 NaN）
    if dates is not None and sec_pct_by_date:
        beat_ex: List[float] = []
        for k in range(max(1, n - 20), n):
            d_raw = str(dates[k])
            d_iso = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else d_raw
            spct = sec_pct_by_date.get(d_iso)
            if spct is not None and spct <= -1.5 and np.isfinite(r1[k]):
                ex = float(r1[k] - spct)
                if (c[k] < o[k]) and (r1[k] <= -3.0) and np.isfinite(ma20_v_prev[k]) and np.isfinite(v_eff[k]) and (v_eff[k] >= 1.8 * ma20_v_prev[k]):
                    ex = min(ex, -3.0)
                beat_ex.append(ex)
        if beat_ex:
            rec["f18_sec_beat_resilience"] = float(np.mean(beat_ex))
            rec["f18_sec_beat_days"] = len(beat_ex)

    # 7.15 F20 温和资金脚印 vs 连板妖股 A 杀红灯（近 30 日）
    zt_thr = 19.5 if str(code6).startswith(("30", "68")) else 9.5
    consec = 0
    max_consec30 = 0
    big_yang30 = 0
    for k in range(max(0, n - 30), n):
        is_zt_k = np.isfinite(r1[k]) and (r1[k] >= zt_thr)
        if is_zt_k:
            consec += 1
            if consec > max_consec30:
                max_consec30 = consec
        else:
            consec = 0
        if is_zt_k or (np.isfinite(r1[k]) and r1[k] >= 7.0 and c[k] > o[k]):
            big_yang30 += 1
    rec["f20_max_consec_30d"] = int(max_consec30)
    rec["f20_big_yang_30d"] = int(big_yang30)
    hh20_h = float(np.max(h[-20:]))
    r20_v = rec["ret_20d"]
    r60_v = rec["ret_60d"]
    t10_v = rec["turn_10d"]
    rec["f20_yaogu_ashar"] = bool(
        (max_consec30 >= 3)
        or (np.isfinite(r20_v) and r20_v >= 60.0 and np.isfinite(t10_v) and t10_v >= 60.0)
        or (np.isfinite(r60_v) and r60_v >= 60.0 and hh20_h > 0 and c_now < hh20_h * 0.85)
    )
    rec["f20_mild_footprint"] = bool(
        (1 <= big_yang30 <= 3) and (max_consec30 <= 2) and np.isfinite(r20_v) and (r20_v < 45.0)
    )

    # 8) v6 严格因果完美图形徽章与主力出货五式冷却锁（P02/P03/P04/P05/P13/P14/P15，零近似对齐回测）
    ma20_v_prev_v6 = ma20_v_prev.copy()
    if n >= 5:
        ma20_v_prev_v6[:5] = np.nan
    else:
        ma20_v_prev_v6[:] = np.nan
    max20_v_arr = _rolling_max_1d(v_eff, 20)
    max20_v_prev = np.empty(n, dtype=np.float64)
    max20_v_prev[0] = np.nan
    max20_v_prev[1:] = max20_v_arr[:-1]

    body_ret = np.where((o > 0.0) & np.isfinite(o) & np.isfinite(c), (c / o - 1.0) * 100.0, np.nan)
    amp1 = np.where(np.isfinite(c_prev) & (c_prev > 0.0) & np.isfinite(h) & np.isfinite(l), (h - l) / c_prev * 100.0, np.nan)
    gap_open = np.where(np.isfinite(c_prev) & (c_prev > 0.0) & np.isfinite(o), (o / c_prev - 1.0) * 100.0, np.nan)

    c_lag20 = np.full(n, np.nan, dtype=np.float64)
    if n > 20:
        c_lag20[20:] = c[:-20]
    c_lag60 = np.full(n, np.nan, dtype=np.float64)
    if n > 60:
        c_lag60[60:] = c[:-60]
    ret20_arr = np.where(np.isfinite(c_lag20) & (c_lag20 > 0.0), (c / c_lag20 - 1.0) * 100.0, np.nan)
    ret60_arr = np.where(np.isfinite(c_lag60) & (c_lag60 > 0.0), (c / c_lag60 - 1.0) * 100.0, np.nan)

    hh60_h = _rolling_max_1d(h, 60)
    span60 = hh60_h - ll60_l_arr
    pos60_arr = np.full(n, np.nan, dtype=np.float64)
    np.divide(c - ll60_l_arr, span60, out=pos60_arr, where=np.isfinite(span60) & (span60 > 1e-9))
    is_yin = np.isfinite(c) & np.isfinite(o) & (c < o)
    is_yang = np.isfinite(c) & np.isfinite(o) & (c > o)
    is_dn_day = is_yin | (np.isfinite(r1) & (r1 < 0.0))

    # F03 ER20（末日严格因果，供 P04 与 P15 复用）
    f03_er20 = np.nan
    if n >= 21 and np.isfinite(c[-21]):
        abs_dc20 = np.abs(c[-20:] - c[-21:-1])
        if np.sum(np.isfinite(abs_dc20)) >= 15:
            s_abs = float(np.nansum(abs_dc20))
            if s_abs > 1e-12:
                f03_er20 = float(abs(c_now - float(c[-21])) / s_abs)
    rec["f03_er20"] = f03_er20

    # 8.1 P02 主力出货五式（v6.1 严格 PIT 实证升级：共同前置=脱离成本区 + 加速斜率变陡；S1 15日冷、S2 10日冷、S3 仅黄警、S4 硬红、S5 橙警）
    ll120_l_arr = _rolling_min_1d(l, 120)
    hh250_h_arr = _rolling_max_1d(h, 250)
    ll250_l_arr = _rolling_min_1d(l, 250)
    span250 = hh250_h_arr - ll250_l_arr
    pos250_arr = np.full(n, np.nan, dtype=np.float64)
    np.divide(c - ll250_l_arr, span250, out=pos250_arr, where=np.isfinite(span250) & (span250 > 1e-9))
    if n < 120:
        pos250_arr = np.where(np.isfinite(pos250_arr), pos250_arr, pos60_arr)
    gain_ll60 = np.where(np.isfinite(ll60_l_arr) & (ll60_l_arr > 0.0), (h / ll60_l_arr - 1.0) * 100.0, np.nan)
    gain_ll120 = np.where(np.isfinite(ll120_l_arr) & (ll120_l_arr > 0.0), (h / ll120_l_arr - 1.0) * 100.0, np.nan)

    # 严格 t-1 触发前状态（斜率变陡与偏离均线）
    c_l1_p = np.r_[np.nan, c[:-1]]
    yl_l1_p = np.r_[np.nan, yellow[:-1]]
    wl_l1_p = np.r_[np.nan, white[:-1]]
    by_pre = np.where(np.isfinite(yl_l1_p) & (yl_l1_p > 0.0), (c_l1_p / yl_l1_p - 1.0) * 100.0, np.nan)
    bw_pre = np.where(np.isfinite(wl_l1_p) & (wl_l1_p > 0.0), (c_l1_p / wl_l1_p - 1.0) * 100.0, np.nan)
    c_l11_p = np.full(n, np.nan, dtype=np.float64)
    c_l31_p = np.full(n, np.nan, dtype=np.float64)
    if n > 11:
        c_l11_p[11:] = c[:-11]
    if n > 31:
        c_l31_p[31:] = c[:-31]
    ret10_pre = np.where(np.isfinite(c_l11_p) & (c_l11_p > 0.0), (c_l1_p / c_l11_p - 1.0) * 100.0, np.nan)
    ret20_prior = np.where(np.isfinite(c_l31_p) & (c_l31_p > 0.0), (c_l11_p / c_l31_p - 1.0) * 100.0, np.nan)
    slope_diff = ret10_pre - 1.5 * np.maximum(ret20_prior * 0.5, 0.0)
    is_zt_arr = np.isfinite(r1) & (r1 >= (19.5 if is_20cm_stk else 9.5))
    zt2_consec = np.r_[False, is_zt_arr[1:] & is_zt_arr[:-1]]
    had_consec_zt15 = _rolling_max_1d(zt2_consec.astype(np.float64), 15) > 0.5

    p02_cost_exit = (
        np.isfinite(pos250_arr) & (pos250_arr >= 0.45)
        & (
            (np.isfinite(gain_ll60) & (gain_ll60 >= (45.0 if is_20cm_stk else 35.0)))
            | (np.isfinite(by_pre) & (by_pre >= (16.0 if is_20cm_stk else 12.0)))
            | (np.isfinite(gain_ll120) & (gain_ll120 >= (60.0 if is_20cm_stk else 45.0)))
        )
    )
    p02_slope_accel = (
        (np.isfinite(ret10_pre) & (ret10_pre >= (20.0 if is_20cm_stk else 14.0)) & np.isfinite(slope_diff) & (slope_diff >= 5.0))
        | (np.isfinite(bw_pre) & (bw_pre >= (9.0 if is_20cm_stk else 6.0)))
        | had_consec_zt15
    )

    vr20_arr = np.where(
        np.isfinite(ma20_v_prev_v6) & (ma20_v_prev_v6 > 0.0) & np.isfinite(v_eff),
        v_eff / ma20_v_prev_v6,
        np.nan,
    )
    s1_vol_ok = np.isfinite(vr20_arr) & (
        (vr20_arr >= 2.2)
        | ((vr20_arr >= 1.8) & np.isfinite(max20_v_prev) & (max20_v_prev > 0.0) & (v_eff >= max20_v_prev * 0.98))
    )
    s1_drop_ok = (
        (is_yin & np.isfinite(body_ret) & (body_ret <= (-4.5 if is_20cm_stk else -3.5)))
        | (np.isfinite(r1) & (r1 <= (-5.5 if is_20cm_stk else -4.0)))
        | (np.isfinite(gap_open) & (gap_open >= 2.5) & is_yin & np.isfinite(body_ret) & (body_ret <= (-4.0 if is_20cm_stk else -3.0)))
    )
    p02_s1_arr = p02_cost_exit & p02_slope_accel & s1_vol_ok & s1_drop_ok
    rec["p02_s1_giant_yin"] = bool(p02_s1_arr[-1])

    # 统一 v4 is_s1_top_bear_3d / 5d 至新版 P02 S1（近 3/5 日内触发且未收复上沿，实证消除低位误杀与双口径冲突）
    def _check_s1_unified(win: int) -> bool:
        for kk in range(max(0, n - win), n):
            if bool(p02_s1_arr[kk]) and (kk == n - 1 or c_now < max(float(o[kk]), float(c[kk]))):
                return True
        return False

    rec["is_s1_top_bear_3d"] = _check_s1_unified(3)
    rec["is_s1_top_bear_5d"] = _check_s1_unified(5)

    s1_hits = np.flatnonzero(p02_s1_arr)
    cool_lim = max(0, int(p02_cool_days))
    if len(s1_hits) > 0:
        last_s1_k = int(s1_hits[-1])
        days_s1 = (n - 1) - last_s1_k
        cool_20 = 0 <= days_s1 <= cool_lim
        cool_rem = max(0, cool_lim - days_s1) if cool_20 else 0
        trig_d = ""
        if dates is not None and len(dates) == n:
            d_raw = str(dates[last_s1_k])
            trig_d = f"{d_raw[:4]}-{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else d_raw
    else:
        days_s1 = -1
        cool_20 = False
        cool_rem = 0
        trig_d = ""
    rec["p02_days_since_s1"] = int(days_s1)
    rec["p02_s1_cool_20d"] = bool(cool_20)
    rec["p02_s1_cool_rem"] = int(cool_rem)
    rec["p02_s1_trigger_date"] = trig_d

    # S2 加速后次高点巨量长阴（实证 OOS ex5=-0.92% t=-2.63，10日冷却 OOS ex5=-0.60% t=-2.10 -> 晋升硬红灯）
    hh20_arr_p02 = _rolling_max_1d(h, 20)
    h_lag2 = np.full(n, np.nan, dtype=np.float64)
    if n > 2:
        h_lag2[2:] = h[:-2]
    h_pre2_15 = _rolling_max_1d(h_lag2, 14)
    is_subpeak_arr = (
        np.isfinite(h_pre2_15) & (h_pre2_15 > 0.0)
        & (h >= 0.90 * h_pre2_15) & (h <= 1.02 * h_pre2_15)
        & np.isfinite(hh20_arr_p02) & (h_pre2_15 >= hh20_arr_p02 * 0.995)
    )
    s2_body_arr = (
        is_yin
        & (
            (np.isfinite(body_ret) & (body_ret <= (-3.5 if is_20cm_stk else -2.5)))
            | (np.isfinite(r1) & (r1 <= (-4.5 if is_20cm_stk else -3.0)))
        )
        & np.isfinite(vr20_arr) & (vr20_arr >= 1.8)
    )
    p02_s2_arr = p02_cost_exit & (p02_slope_accel | (np.isfinite(by_pre) & (by_pre >= 12.0))) & is_subpeak_arr & s2_body_arr
    rec["p02_s2_subpeak_yin"] = bool(p02_s2_arr[-1])
    s2_hits = np.flatnonzero(p02_s2_arr)
    s2_cool_lim = max(0, int(p02_s2_cool_days))
    p02_s2_cool = bool(len(s2_hits) > 0 and 0 <= ((n - 1) - int(s2_hits[-1])) <= s2_cool_lim)
    rec["p02_s2_cool_10d"] = p02_s2_cool

    # S3 加速新高后阶梯放量下跌（实证 OOS 存在超跌反抽 ex20=+0.58% -> 仅作橙色 warn 提示，绝不进硬红灯）
    near_nh5 = _rolling_max_1d((np.isfinite(hh60_h) & (hh60_h > 0.0) & (h >= hh60_h * 0.985)).astype(np.float64), 5) > 0.5
    ve_l1_p = np.r_[np.nan, v_eff[:-1]]
    ve_l2_p = np.r_[np.nan, np.nan, v_eff[:-2]] if n >= 2 else np.full(n, np.nan)
    yin_l1_p = np.r_[False, is_yin[:-1]]
    yin_l2_p = np.r_[False, False, is_yin[:-2]] if n >= 2 else np.zeros(n, dtype=bool)
    r2_cum_p = np.full(n, np.nan, dtype=np.float64)
    r3_cum_p = np.full(n, np.nan, dtype=np.float64)
    if n > 2:
        r2_cum_p[2:] = np.where(c[:-2] > 0.0, (c[2:] / c[:-2] - 1.0) * 100.0, np.nan)
    if n > 3:
        r3_cum_p[3:] = np.where(c[:-3] > 0.0, (c[3:] / c[:-3] - 1.0) * 100.0, np.nan)
    s3_2bar = near_nh5 & is_yin & yin_l1_p & np.isfinite(v_eff) & np.isfinite(ve_l1_p) & (v_eff > ve_l1_p * 1.10) & np.isfinite(vr20_arr) & (vr20_arr >= 1.5) & np.isfinite(r2_cum_p) & (r2_cum_p <= (-8.0 if is_20cm_stk else -5.5))
    s3_3bar = near_nh5 & is_yin & yin_l1_p & yin_l2_p & np.isfinite(v_eff) & np.isfinite(ve_l1_p) & np.isfinite(ve_l2_p) & (v_eff > ve_l1_p) & (ve_l1_p > ve_l2_p) & np.isfinite(vr20_arr) & (vr20_arr >= 1.4) & np.isfinite(r3_cum_p) & (r3_cum_p <= (-9.0 if is_20cm_stk else -6.5))
    rec["p02_s3_step_down"] = bool(p02_cost_exit[-1] and p02_slope_accel[-1] and (s3_2bar[-1] or s3_3bar[-1]))

    # S4 双头双巨量阴（间距 5..35 日均近 60 高区，前置升级为脱离成本区 p02_cost_exit）
    heavy_top_yin = (
        is_yin
        & ((np.isfinite(body_ret) & (body_ret <= -2.0)) | (np.isfinite(r1) & (r1 <= -2.5)))
        & np.isfinite(vr20_arr) & (vr20_arr >= 1.6)
        & np.isfinite(hh60_h) & (hh60_h > 0.0) & (h >= 0.92 * hh60_h)
    )
    lo_s4 = max(0, n - 36)
    hi_s4 = max(0, n - 5)
    prev_hty_5_35 = bool(np.any(heavy_top_yin[lo_s4:hi_s4])) if hi_s4 > lo_s4 else False
    p02_s4 = bool(p02_cost_exit[-1] and heavy_top_yin[-1] and prev_hty_5_35)
    rec["p02_s4_double_top_yin"] = p02_s4

    # S5 顶部绿肥红瘦（橙色 warn 徽章，前置升级为脱离成本区 p02_cost_exit）
    dn10_m = is_dn_day[-10:]
    v10 = v_eff[-10:]
    v_dn10 = v10[dn10_m & np.isfinite(v10)]
    v_up10 = v10[(~dn10_m) & np.isfinite(v10)]
    hh10_h = float(np.nanmax(h[-10:]))
    p02_s5 = bool(
        p02_cost_exit[-1]
        and int(np.sum(dn10_m)) >= 3
        and len(v_dn10) >= 3
        and len(v_up10) >= 1
        and float(np.mean(v_up10)) > 1e-6
        and (float(np.mean(v_dn10)) / float(np.mean(v_up10)) >= 1.40)
        and np.isfinite(hh10_h) and hh10_h > 0.0 and c_now < 0.96 * hh10_h
    )
    rec["p02_s5_top_green_fat"] = p02_s5
    rec["p02_hard_red"] = bool(cool_20 or p02_s2_cool or p02_s4)

    # 8.2 P03 关键 K 管辖与坑沿守卫
    up_keyk_evt = (
        is_yang
        & np.isfinite(r1) & (r1 >= 4.5)
        & np.isfinite(body_ret) & (body_ret >= 3.0)
        & np.isfinite(ma20_v_prev_v6) & (ma20_v_prev_v6 > 0.0) & np.isfinite(v_eff) & (v_eff >= 1.8 * ma20_v_prev_v6)
    )
    dn_keyk_evt = (
        is_yin
        & ((np.isfinite(r1) & (r1 <= -4.0)) | (np.isfinite(body_ret) & (body_ret <= -3.5)))
        & np.isfinite(ma20_v_prev_v6) & (ma20_v_prev_v6 > 0.0) & np.isfinite(v_eff) & (v_eff >= 1.8 * ma20_v_prev_v6)
    )
    uk_age = 999
    uk_low = np.nan
    dk_age = 999
    dk_high = np.nan
    dk_unrecl = False
    p03_has_dn20 = False
    p03_pit_hold = False
    for k in range(n):
        uk_age = min(uk_age + 1, 999)
        dk_age = min(dk_age + 1, 999)
        if dk_unrecl and np.isfinite(c[k]) and np.isfinite(dk_high) and c[k] >= dk_high:
            dk_unrecl = False
        if k == n - 1:
            p03_has_dn20 = bool(dk_unrecl and dk_age <= 20)
            has_uk45 = (uk_age <= 45) and np.isfinite(uk_low)
            hold_lt = (not np.isfinite(lt_now)) or (c_now >= lt_now * 0.98)
            p03_pit_hold = bool(
                has_uk45 and np.isfinite(c_now) and (c_now >= uk_low)
                and (float(l[-1]) >= uk_low * 0.985) and hold_lt and (not p03_has_dn20)
            )
        if up_keyk_evt[k]:
            uk_age = 0
            uk_low = float(l[k])
        if dn_keyk_evt[k]:
            dk_age = 0
            dk_high = float(h[k])
            dk_unrecl = True
    rec["p03_has_down_keyk_20d"] = p03_has_dn20
    rec["p03_pit_rim_hold"] = p03_pit_hold

    # 8.3 P04 量价流畅无锯齿度（2026-12-15 Exp1d 修正：带方向上涨流畅 + 禁追高 bias_w<8% & ret20<25% & C>=LT）
    hl_span20 = np.maximum(h[-20:] - l[-20:], 1e-6)
    sh_1d = ((h[-20:] - np.maximum(o[-20:], c[-20:])) + (np.minimum(o[-20:], c[-20:]) - l[-20:])) / hl_span20
    sh_fin = sh_1d[np.isfinite(sh_1d)]
    shadow20 = float(np.mean(sh_fin)) if len(sh_fin) >= 10 else np.nan
    amp_w = amp1[-20:]
    amp_fin = amp_w[np.isfinite(amp_w)]
    if len(amp_fin) >= 10:
        amp20_m = float(np.mean(amp_fin))
        amp20_s = float(np.std(amp_fin, ddof=0))
        amp_cv20 = (amp20_s / amp20_m) if amp20_m > 1e-6 else np.nan
    else:
        amp_cv20 = np.nan
    stall_1d = (
        np.isfinite(ma20_v_prev_v6[-20:]) & (ma20_v_prev_v6[-20:] > 0.0)
        & np.isfinite(v_eff[-20:]) & (v_eff[-20:] >= 1.4 * ma20_v_prev_v6[-20:])
        & np.isfinite(r1[-20:]) & (np.abs(r1[-20:]) < 1.5)
    ).astype(np.float64)
    stall20 = float(np.mean(stall_1d))

    r20_p04 = float(rec["ret_20d"]) if np.isfinite(rec.get("ret_20d", np.nan)) else 0.0
    bw_p04 = float(rec["bias_w"]) if np.isfinite(rec.get("bias_w", np.nan)) else 99.0
    p04_bull_ok = bool(np.isfinite(lt_now) and c_now >= lt_now and r20_p04 > 0.0 and r20_p04 < 25.0 and bw_p04 < 8.0)
    er20_up = f03_er20 if (np.isfinite(f03_er20) and r20_p04 > 0.0) else 0.0
    er20_safe = float(np.clip(er20_up / 0.60, 0.0, 1.0))
    cent_safe = float(np.clip(1.0 - float(rec["centipede_score"]) / 100.0, 0.0, 1.0))
    sh_safe = float(np.clip(1.0 - shadow20, 0.0, 1.0)) if np.isfinite(shadow20) else 0.5
    cv_safe = float(np.clip(1.0 - amp_cv20 / 1.2, 0.0, 1.0)) if np.isfinite(amp_cv20) else 0.5
    st_safe = float(np.clip(1.0 - stall20 / 0.25, 0.0, 1.0))
    p04_val = float(np.clip(100.0 * (0.30 * sh_safe + 0.25 * er20_safe + 0.25 * cent_safe + 0.10 * cv_safe + 0.10 * st_safe), 0.0, 100.0))
    rec["p04_smoothness"] = p04_val if p04_bull_ok else min(p04_val, 59.9)

    # 8.4 P05 B1 异动缩量十字星（严格因果 KDJ(9,3,3) + 近20日放量阳峰值缩量比）
    llv9 = _rolling_min_1d(l, 9)
    hhv9 = _rolling_max_1d(h, 9)
    span9 = hhv9 - llv9
    rsv9 = np.full(n, 50.0, dtype=np.float64)
    np.divide((c - llv9) * 100.0, span9, out=rsv9, where=np.isfinite(span9) & (span9 > 1e-12))
    rsv9 = np.where(np.isfinite(c) & np.isfinite(llv9) & np.isfinite(hhv9), rsv9, np.nan)
    kdj_k = _tdx_sma_1d(rsv9, 3, 1)
    kdj_d = _tdx_sma_1d(kdj_k, 3, 1)
    kdj_j_now = float(3.0 * kdj_k[-1] - 2.0 * kdj_d[-1]) if (np.isfinite(kdj_k[-1]) and np.isfinite(kdj_d[-1])) else np.nan

    ab_lo = max(0, n - 21)
    ab_surge_win = (
        is_yang[ab_lo : n - 1]
        & np.isfinite(r1[ab_lo : n - 1]) & (r1[ab_lo : n - 1] >= 3.0)
        & np.isfinite(ma20_v_prev_v6[ab_lo : n - 1]) & (ma20_v_prev_v6[ab_lo : n - 1] > 0.0)
        & np.isfinite(v_eff[ab_lo : n - 1]) & (v_eff[ab_lo : n - 1] >= 1.4 * ma20_v_prev_v6[ab_lo : n - 1])
    )
    has_ab_20d = bool(np.any(ab_surge_win))
    up_vol_mask = (
        is_yang[ab_lo : n - 1]
        & np.isfinite(r1[ab_lo : n - 1]) & (r1[ab_lo : n - 1] > 0.0)
        & np.isfinite(v_eff[ab_lo : n - 1])
    )
    peak_up_vol_20 = float(np.max(v_eff[ab_lo : n - 1][up_vol_mask])) if np.any(up_vol_mask) else np.nan
    if np.isfinite(peak_up_vol_20) and peak_up_vol_20 > 1e-6 and np.isfinite(v_eff[-1]):
        sr_val = float(np.clip(float(v_eff[-1]) / peak_up_vol_20, 0.0, 5.0))
        rec["p05_shrink_ratio"] = sr_val
        if (1.0 / 6.0) <= sr_val <= (1.0 / 3.0):
            sr_sc = 35.0
        elif (1.0 / 3.0) < sr_val <= 0.55:
            sr_sc = 35.0 * (0.55 - sr_val) / (0.55 - 1.0 / 3.0)
        elif 0.08 <= sr_val < (1.0 / 6.0):
            sr_sc = 35.0 * (sr_val - 0.08) / (1.0 / 6.0 - 0.08)
        else:
            sr_sc = 0.0
    else:
        sr_sc = 0.0
    doji_ok = np.isfinite(r1[-1]) and (-2.0 <= r1[-1] <= 1.8) and np.isfinite(amp1[-1]) and (amp1[-1] <= 7.0)
    doji_tight = doji_ok and np.isfinite(body_ret[-1]) and (abs(body_ret[-1]) <= 1.5)
    p05_sc = (
        (30.0 if has_ab_20d else 0.0)
        + sr_sc
        + (25.0 if doji_tight else (15.0 if doji_ok else 0.0))
        + (10.0 if (np.isfinite(kdj_j_now) and kdj_j_now < 10.0) else 0.0)
    )
    p05_bull_gate = (
        np.isfinite(lt_now) and c_now >= lt_now
        and (not bool(rec["p02_hard_red"]))
        and (not bool(rec["p03_has_down_keyk_20d"]))
        and ((not np.isfinite(rec.get("amt_5d_wan", np.nan))) or float(rec["amt_5d_wan"]) >= 3000.0)
    )
    rec["p05_b1_peak_shrink_doji"] = float(np.clip(p05_sc, 0.0, 100.0)) if p05_bull_gate else min(float(np.clip(p05_sc, 0.0, 100.0)), 64.9)

    # 8.5 P13 砖形图三式 & P14 砖形图健康度（纯徽章，严禁入线性打分）
    hhv4 = _rolling_max_1d(h, 4)
    llv4 = _rolling_min_1d(l, 4)
    hl4 = hhv4 - llv4 + 0.001
    var1a = np.where(np.isfinite(hl4) & (hl4 > 1e-9), (hhv4 - c) / hl4 * 100.0 - 90.0, np.nan)
    var3a = np.where(np.isfinite(hl4) & (hl4 > 1e-9), (c - llv4) / hl4 * 100.0, np.nan)
    var2a = _tdx_sma_1d(var1a, 4, 1)
    var4a = _tdx_sma_1d(var3a, 6, 1)
    var5a = _tdx_sma_1d(var4a, 6, 1)
    var6a = var5a - var2a
    brick = np.where(np.isfinite(var6a) & (var6a > 4.0), var6a - 4.0, 0.0)

    rs_cur = 0
    gs_cur = 0
    gs_prev = 0
    for k in range(1, n):
        if k == n - 1:
            gs_prev = gs_cur
        is_r = brick[k] > brick[k - 1]
        is_g = (brick[k] < brick[k - 1]) or (brick[k] == 0.0)
        rs_cur = min(rs_cur + 1, 999) if is_r else 0
        gs_cur = min(gs_cur + 1, 999) if is_g else 0

    br_1 = float(brick[-2])
    br_2 = float(brick[-3])
    br_3 = float(brick[-4])
    today_red = float(brick[-1]) - br_1
    yest_green = br_2 - br_1
    first_red = (rs_cur == 1) and (today_red > 0.0)
    bull_ywl = np.isfinite(st_now) and np.isfinite(lt_now) and (st_now > lt_now) and (c_now >= lt_now)

    style3_fanbao = bool(
        bull_ywl
        and (gs_prev == 1) and (br_2 >= br_3) and (br_2 > 0.0)
        and np.isfinite(v[-2]) and np.isfinite(v[-3]) and (v[-2] < v[-3])
        and (c_now > float(h[-2])) and first_red
    )
    p01_waves = _compute_p01_healthy_waves_last(h, l, v, yellow) if (bull_ywl and first_red and gs_prev >= 2) else 0
    style1_n_jump = bool(bull_ywl and (p01_waves >= 1) and first_red and (gs_prev >= 2))
    style2_side_jump = bool(
        bull_ywl and np.isfinite(amp20_p) and (amp20_p <= 20.0)
        and first_red and (gs_prev >= 2) and (c_now >= st_now * 0.98)
    )
    p13_clean = (
        c_now > float(o[-1])
        and np.isfinite(r1[-1]) and float(r1[-1]) > 0.0
        and float(rec.get("usr_now", 0.0)) < 0.40
        and (not bool(rec["is_dead_fish"]))
        and (not bool(rec["p02_hard_red"]))
        and (not bool(rec["p03_has_down_keyk_20d"]))
    )
    rec["p13_brick_pattern_type"] = (3 if style3_fanbao else (1 if style1_n_jump else (2 if style2_side_jump else 0))) if p13_clean else 0

    # 8.5b P14 砖形图健康度 v7（红队终审锁定：纯图形徽章，严禁入线性打分，严格因果）
    bull_ywl_v7 = bool(np.isfinite(st_now) and np.isfinite(lt_now) and (st_now > lt_now))
    bw_v = rec["bias_w"]
    not_doubled_60d_v = bool(rec["not_doubled_60d"])
    p02_hard_red_today = bool(rec["p02_hard_red"])
    w6_h = h[-6:]
    w6_l = l[-6:]
    hh6 = float(np.nanmax(w6_h)) if np.any(np.isfinite(w6_h)) else np.nan
    ll6 = float(np.nanmin(w6_l)) if np.any(np.isfinite(w6_l)) else np.nan
    brick_amp = (
        ((hh6 - ll6) / ll6 * 100.0)
        if (np.isfinite(ll6) and ll6 > 0.0 and np.isfinite(hh6))
        else np.nan
    )
    p14_raw = (
        (20.0 if bull_ywl_v7 else 0.0)
        + (25.0 if (np.isfinite(brick_amp) and brick_amp < 10.0)
           else (10.0 if (np.isfinite(brick_amp) and brick_amp < 15.0) else -15.0))
        + (25.0 if (np.isfinite(bw_v) and (-2.0 <= bw_v <= 6.0))
           else (-25.0 if (np.isfinite(bw_v) and bw_v > 10.0) else 0.0))
        + (20.0 if (np.isfinite(kdj_j_now) and kdj_j_now < 60.0)
           else (-20.0 if (np.isfinite(kdj_j_now) and kdj_j_now >= 80.0) else 0.0))
        + (10.0 if not_doubled_60d_v else -30.0)
        - (30.0 if bool(rec["is_centipede"]) else 0.0)
        - (25.0 if p02_hard_red_today else 0.0)
    )
    p14_gate = bool(bull_ywl_v7 and np.isfinite(lt_now) and c_now >= lt_now and (not bool(rec["is_dead_fish"])) and float(brick[-1]) > 0.0)
    rec["p14_brick_health"] = float(np.clip(p14_raw, 0.0, 100.0)) if p14_gate else min(float(np.clip(p14_raw, 0.0, 100.0)), 74.9)

    # 8.5c 2026-12-15 v6.1 250日结构压制 + CYQ筹码峰 + 顶底互换（严格因果）
    lt_t5_v = float(yellow[-6]) if (n >= 6 and np.isfinite(yellow[-6])) else np.nan
    ma20_tf_prev = ma20_tp_prev / 100.0
    sr250 = compute_sr250_and_flip(
        o, h, l, c, turn_frac_arr, ma20_tf_prev,
        st_now, lt_now, lt_t5_v, nl_now, nh_now,
        float(rec.get("atr20_pct", np.nan)),
        is_20cm_stk,
        bool(rec["trap_veto_v61"] or rec["p02_hard_red"] or rec.get("f17_34_yin_locked_3d")),
    )
    rec.update(sr250)
    # 同步门控 p03_pit_rim_hold：必须 C >= lt_now 且无 P02 冷却
    if bool(rec["p03_pit_rim_hold"]) and (not (np.isfinite(lt_now) and c_now >= lt_now) or bool(rec["p02_hard_red"])):
        rec["p03_pit_rim_hold"] = False

    # 8.6 P15 单针主升斜率洗盘 v7（红队终审锁定：纯图形徽章，20日 log-OLS 斜率/R² + 精确单针 LONG/SHORT）
    w20_c = c[-20:]
    n20 = len(w20_c)
    if n20 >= 2 and bool(np.all(np.isfinite(w20_c) & (w20_c > 0.0))):
        x20 = np.arange(n20, dtype=np.float64)
        xd20 = x20 - float(np.mean(x20))
        sxx20 = float(np.sum(xd20 * xd20))
        log_c20 = np.log(w20_c)
        yd20 = log_c20 - float(np.mean(log_c20))
        sxy20 = float(np.sum(xd20 * yd20))
        syy20 = float(np.sum(yd20 * yd20))
        slope_lin20_pct = (sxy20 / sxx20) * 100.0 if sxx20 > 0.0 else np.nan
        r2_lin20 = (
            float(np.clip((sxy20 * sxy20) / (sxx20 * syy20), 0.0, 1.0))
            if (sxx20 > 0.0 and syy20 > 1e-12)
            else 0.0
        )
    else:
        slope_lin20_pct = np.nan
        r2_lin20 = np.nan
    angle_lin20 = float(np.degrees(np.arctan(slope_lin20_pct))) if np.isfinite(slope_lin20_pct) else 0.0

    w3_l = l[-3:]
    w3_c = c[-3:]
    llv3_l = float(np.nanmin(w3_l)) if np.any(np.isfinite(w3_l)) else np.nan
    hhv3_c = float(np.nanmax(w3_c)) if np.any(np.isfinite(w3_c)) else np.nan
    nd_short = (
        ((c_now - llv3_l) / (hhv3_c - llv3_l) * 100.0)
        if (np.isfinite(llv3_l) and np.isfinite(hhv3_c) and (hhv3_c - llv3_l) > 1e-9)
        else np.nan
    )
    w21_l = l[-21:]
    w21_c = c[-21:]
    llv21_l = float(np.nanmin(w21_l)) if np.any(np.isfinite(w21_l)) else np.nan
    hhv21_c = float(np.nanmax(w21_c)) if np.any(np.isfinite(w21_c)) else np.nan
    nd_long = (
        ((c_now - llv21_l) / (hhv21_c - llv21_l) * 100.0)
        if (np.isfinite(llv21_l) and np.isfinite(hhv21_c) and (hhv21_c - llv21_l) > 1e-9)
        else np.nan
    )

    v_prev5 = v[-6:-1]
    v_prev5_fin = v_prev5[np.isfinite(v_prev5)]
    v_prev5_mean = float(np.mean(v_prev5_fin)) if len(v_prev5_fin) > 0 else np.nan
    vr5 = (
        (float(v[-1]) / v_prev5_mean)
        if (np.isfinite(v[-1]) and np.isfinite(v_prev5_mean) and v_prev5_mean > 1e-9)
        else np.nan
    )

    p15_slope_v7 = (
        bull_ywl_v7
        and not_doubled_60d_v
        and (15.0 <= angle_lin20 <= 55.0)
        and np.isfinite(r2_lin20) and (r2_lin20 >= 0.50)
    )
    p15_slope_mid_v7 = (
        bull_ywl_v7
        and (angle_lin20 >= 10.0)
        and np.isfinite(r2_lin20) and (r2_lin20 >= 0.35)
    )
    p15_long_v7 = np.isfinite(nd_long) and (nd_long >= 80.0)
    p15_short_v7 = np.isfinite(nd_short) and (nd_short <= 30.0)
    p15_short_mid_v7 = np.isfinite(nd_short) and (nd_short <= 40.0)
    p15_vol_v7 = np.isfinite(vr5) and (vr5 < 1.8)
    p15_bias_v7 = np.isfinite(bw_v) and (bw_v <= 8.0)

    p15_raw = (
        (35.0 if p15_slope_v7 else (15.0 if p15_slope_mid_v7 else 0.0))
        + (25.0 if p15_long_v7 else 0.0)
        + (20.0 if p15_short_v7 else (8.0 if p15_short_mid_v7 else 0.0))
        + (10.0 if p15_vol_v7 else 0.0)
        + (10.0 if p15_bias_v7 else -15.0)
        - (30.0 if (not not_doubled_60d_v) else 0.0)
        - (30.0 if p02_hard_red_today else 0.0)
    )
    rec["p15_needle_slope_wash"] = float(np.clip(p15_raw, 0.0, 100.0))

    return rec


compute_single_stock_v4_features = compute_single_stock_v3_features
compute_single_stock_v5_features = compute_single_stock_v3_features
compute_single_stock_v6_features = compute_single_stock_v3_features


def _v5_norm_scalar(val: Any, p: Dict[str, Any]) -> float:
    if val is None:
        return 0.0
    try:
        x = float(val)
    except (TypeError, ValueError):
        return 0.0
    if not np.isfinite(x):
        return 0.0
    sign = float(p.get("sign", 1.0))
    clip_v = float(p.get("clip", 2.0))
    if p.get("type") == "binary":
        return float(np.clip(x * sign, -clip_v, clip_v))
    med = float(p.get("med", 0.0))
    scale = max(float(p.get("scale", 1.0)), 1e-6)
    return float(np.clip(sign * (x - med) / scale, -clip_v, clip_v))


def compute_v5_row_scores(row_feats: Dict[str, Any], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """纯函数：根据单股特征字典与 v5 冻结配置计算 6 策略分、板块掐头去尾分与大白话速览标签。"""
    v5_cfg = (cfg or {}).get("v5") or DEFAULT_CONFIG["v5"]
    v6_cfg = (cfg or {}).get("v6") or {}
    v6_en = bool(v6_cfg.get("enabled", False))
    norm_p = v5_cfg.get("normalization_is_params") or DEFAULT_CONFIG["v5"]["normalization_is_params"]
    strats_cfg = v5_cfg.get("strategies") or DEFAULT_CONFIG["v5"]["strategies"]
    sec_cfg = v5_cfg.get("sector_core") or DEFAULT_CONFIG["v5"]["sector_core"]

    base = row_feats.get("v5_base")
    if base is None or not np.isfinite(float(base)):
        return {
            "strat_scores": {},
            "strat_tags": {},
            "score_in_sector_v5": np.nan,
            "sector_pinch": "",
            "sector_tags": [],
            "v5_quick_tags": [],
        }
    base_f = float(base)
    ws = int(row_feats.get("f02_wave_stage") or 0)
    mt = int(row_feats.get("mcap_tier") or 0)
    ml_sa = bool(row_feats.get("ml_is_sa"))
    f17_3d = bool(row_feats.get("f17_34_yin_locked_3d"))
    f15_3d = bool(row_feats.get("f15_macd_top_div_3d"))
    f16_dn = bool(row_feats.get("f16_dn_vol_dump"))
    f20_yg = bool(row_feats.get("f20_yaogu_ashar"))
    f19_lg = bool(row_feats.get("f19_late_laggard"))
    is_df = bool(row_feats.get("is_dead_fish"))
    is_cent = bool(row_feats.get("is_centipede"))
    is_s1_3d = bool(row_feats.get("is_s1_top_bear_3d"))
    brk = bool(row_feats.get("broken_cap"))
    st_flag = bool(row_feats.get("is_st"))
    any_cap649_v3 = bool(row_feats.get("any_cap649_v3"))
    nd60 = bool(row_feats.get("not_doubled_60d", True))
    r20 = row_feats.get("ret_20d")
    rs_sec = row_feats.get("rs_in_sec_rank")

    fmap = {
        "f02_wave_gain": row_feats.get("f02_wave_gain_pct"),
        "f02_is_stage2": 1.0 if ws == 2 else 0.0,
        "f04_break_qual": row_feats.get("f04_break_quality"),
        "f05_overhang": row_feats.get("f05_overhang_turn"),
        "f06_ignite_mid": row_feats.get("f06_ignite_dist_mid"),
        "f07_stop_sweet": 1.0 if row_feats.get("f07_stop_sweet") else 0.0,
        "f09_breath": row_feats.get("f09_breath_ratio"),
        "f10_down_clv": row_feats.get("f10_down_clv_10d"),
        "f11_bear_exh": row_feats.get("f11_bear_exhaust"),
        "f18_resil": row_feats.get("f18_sec_beat_resilience"),
    }

    strat_scores: Dict[str, float] = {}
    strat_tags: Dict[str, List[str]] = {}
    for sk, scfg in strats_cfg.items():
        bw = float(scfg.get("base_weight", 1.0))
        anchor = float(scfg.get("base_anchor", 0.0))
        dlo, dhi = scfg.get("delta_clip", [-12.0, 12.0])
        delta = 0.0
        for fk, fw in (scfg.get("factors") or {}).items():
            if fk in norm_p:
                delta += float(fw) * _v5_norm_scalar(fmap.get(fk), norm_p[fk])
        delta = float(np.clip(delta, float(dlo), float(dhi)))
        bonus = float(scfg.get("ml_sa_bonus", 0.0)) if ml_sa else 0.0
        val = (bw * base_f + (1.0 - bw) * anchor) + delta + bonus

        caps_s = scfg.get("caps") or {}
        if st_flag or brk:
            val = min(val, 49.9)
        if "f17" in caps_s and f17_3d:
            val = min(val, float(caps_s["f17"]))
        if "small_mid_w3" in caps_s and ws == 3 and mt in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL):
            val = min(val, float(caps_s["small_mid_w3"]))
        if "any_w3" in caps_s and ws == 3:
            val = min(val, float(caps_s["any_w3"]))
        if "large_top_div" in caps_s and mt == MCAP_TIER_LARGE_CORE and f15_3d:
            val = min(val, float(caps_s["large_top_div"]))
        if "yaogu" in caps_s and f20_yg:
            val = min(val, float(caps_s["yaogu"]))
        if "dn_vol_dump" in caps_s and f16_dn:
            val = min(val, float(caps_s["dn_vol_dump"]))
        if is_df:
            val = min(val, 69.9)
        if is_cent:
            val = min(val, 64.9)
        if v6_en and bool(v6_cfg.get("old5_p02_soft_cap_enabled", True)):
            if (
                bool(row_feats.get("p02_hard_red"))
                or bool(row_feats.get("p02_s1_cool_20d"))
                or bool(row_feats.get("p02_s2_cool_10d"))
                or bool(row_feats.get("p02_s4_double_top_yin"))
            ):
                val = min(val, float(v6_cfg.get("new5_p02_soft_cap", 64.9)))
        # 2026-12-15 Exp2/4b 实锤剧毒红线接入右侧策略软封顶 64.9
        if sk != "F14_LEFT":
            t1_f = row_feats.get("turn_1d_frac")
            if f20_yg or bool(row_feats.get("zhaban_3d")) or (t1_f is not None and np.isfinite(float(t1_f)) and float(t1_f) >= 0.20):
                val = min(val, 64.9)

        strat_scores[sk] = round(float(np.clip(val, 0.0, 100.0)), 1)

        # 1–2 个大白话速览标签（按优先级取前 2）
        tags_s: List[str] = []
        f05_v = row_feats.get("f05_overhang_turn")
        f18_v = row_feats.get("f18_sec_beat_resilience")
        f09_v = row_feats.get("f09_breath_ratio")
        f10_v = row_feats.get("f10_down_clv_10d")
        f11_v = row_feats.get("f11_bear_exhaust")
        f07_r = row_feats.get("f07_room_to_nh")
        if f20_yg:
            tags_s.append("连板妖股防A杀")
        elif sk != "F14_LEFT" and ws == 3 and mt in (MCAP_TIER_SMALL, MCAP_TIER_MID_SMALL):
            tags_s.append("中小盘冲刺防A杀")
        elif sk != "F14_LEFT" and mt == MCAP_TIER_LARGE_CORE and f15_3d:
            tags_s.append("右肩顶背离警惕")
        if is_df and len(tags_s) < 2:
            tags_s.append("低波死鱼")
        if sk == "B1":
            if ws == 2:
                tags_s.append("拉升鱼身回调")
            if f05_v is not None and np.isfinite(float(f05_v)) and float(f05_v) <= 15.0:
                tags_s.append("上方阻力薄")
            if f18_v is not None and np.isfinite(float(f18_v)) and float(f18_v) > 0.5:
                tags_s.append("板块挨打抗跌")
        elif sk == "B2":
            if f09_v is not None and np.isfinite(float(f09_v)) and float(f09_v) >= 1.25:
                tags_s.append("红肥绿瘦呼吸顺")
            if f10_v is not None and np.isfinite(float(f10_v)) and float(f10_v) >= 0.55:
                tags_s.append("下影暗接强")
            if f18_v is not None and np.isfinite(float(f18_v)) and float(f18_v) > 0.5:
                tags_s.append("板块挨打抗跌")
        elif sk == "BRICK":
            if ws == 2:
                tags_s.append("拉升波鱼身")
            if int(row_feats.get("f06_ignite_hold_open") or 0) == 1:
                tags_s.append("守住点火大阳")
            if bool(row_feats.get("f04_break_qual_v61")):
                tags_s.append("蓄势过前高")
        elif sk == "B3":
            if ws == 2:
                tags_s.append("拉升鱼身蓄势")
            if f09_v is not None and np.isfinite(float(f09_v)) and float(f09_v) >= 1.25:
                tags_s.append("红肥绿瘦")
            if f05_v is not None and np.isfinite(float(f05_v)) and float(f05_v) <= 15.0:
                tags_s.append("上方阻力薄")
        elif sk == "NEEDLE":
            if bool(row_feats.get("support_flip_hold")):
                tags_s.append("顶底互换")
            if bool(row_feats.get("f07_stop_sweet_v61")):
                tags_s.append("止损防线舒服")
            if ws == 2:
                tags_s.append("拉升波急洗")
            if f05_v is not None and np.isfinite(float(f05_v)) and float(f05_v) <= 15.0:
                tags_s.append("上方阻力薄")
        elif sk == "F14_LEFT":
            if f11_v is not None and np.isfinite(float(f11_v)) and float(f11_v) >= 0.65:
                tags_s.append("地量空头衰竭")
            if f05_v is not None and np.isfinite(float(f05_v)) and float(f05_v) <= 15.0:
                tags_s.append("上方阻力薄")
            if f07_r is not None and np.isfinite(float(f07_r)) and float(f07_r) >= 10.0:
                tags_s.append("距前高空间足")
        # 去重保序限 2 条
        uniq_t: List[str] = []
        for t in tags_s:
            if t not in uniq_t:
                uniq_t.append(t)
            if len(uniq_t) >= 2:
                break
        if uniq_t:
            strat_tags[sk] = uniq_t

    # 用途 B · 板块内掐头去尾排序分 score_in_sector_v5
    # 2026-12-15 Exp4c 深度回测大胜修复：用未封顶内生分 inner_base + 单一最重扣分(禁叠加砸穿归零)，
    # 归零率 21.3%->0.23%, 板块内 OOS IC5 +0.0299->+0.0371, Top3 Sharpe +0.15->+0.39。
    sdlo, sdhi = sec_cfg.get("delta_clip", [-12.0, 12.0])
    s_delta = 0.0
    for fk, fw in (sec_cfg.get("factors") or {}).items():
        if fk in norm_p:
            s_delta += float(fw) * _v5_norm_scalar(fmap.get(fk), norm_p[fk])
    s_delta = float(np.clip(s_delta, float(sdlo), float(sdhi)))
    inner_b = row_feats.get("inner_base")
    sec_base = float(inner_b) if (inner_b is not None and np.isfinite(float(inner_b))) else base_f
    sc_sec_raw = float(np.clip(sec_base + s_delta, 0.0, 100.0))

    p_cfg = sec_cfg.get("pinch") or DEFAULT_CONFIG["v5"]["sector_core"]["pinch"]
    tail_hit = is_df or f19_lg or (rs_sec is not None and np.isfinite(float(rs_sec)) and float(rs_sec) < 0.30)
    head_hit = f20_yg or (ws == 3) or (not nd60) or (r20 is not None and np.isfinite(float(r20)) and float(r20) >= 40.0)
    # 仅真实硬红灯(ST/主行业C/硬排雷/蜈蚣/假突破/跌停/面值)记 red_hit，宽泛概念软扣不再打成红灯
    red_hit = st_flag or brk or any_cap649_v3 or is_cent or f17_3d or is_s1_3d
    p02_s1_cool = bool(row_feats.get("p02_s1_cool_20d"))
    p02_s2_cool = bool(row_feats.get("p02_s2_cool_10d"))
    p02_s4_dbl = bool(row_feats.get("p02_s4_double_top_yin"))
    p02_hard_red = bool(row_feats.get("p02_hard_red")) or p02_s1_cool or p02_s2_cool or p02_s4_dbl

    pen_cands: List[Tuple[float, float]] = []
    pinch = ""
    sec_tags: List[str] = []
    if tail_hit:
        pen_cands.append((float(p_cfg.get("tail_penalty", -20.0)), float(p_cfg.get("tail_cap", 49.9))))
        pinch = "tail"
        sec_tags.append("后排杂毛/死鱼")
    if head_hit:
        pen_cands.append((float(p_cfg.get("head_penalty", -25.0)), float(p_cfg.get("head_cap", 44.9))))
        pinch = "head"
        sec_tags = ["妖股/冲刺防A杀"]
    if v6_en and bool(v6_cfg.get("sector_p02_enabled", True)) and p02_hard_red:
        pen_cands.append((float(v6_cfg.get("sector_p02_penalty", -20.0)), float(v6_cfg.get("sector_p02_cap", 44.9))))
        if not red_hit:
            pinch = "red"
            sec_tags = ["出货冷却期" if p02_s1_cool else ("次高点巨阴" if p02_s2_cool else "双头巨量阴")]
    if red_hit:
        pen_cands.append((float(p_cfg.get("hard_red_penalty", -30.0)), float(p_cfg.get("hard_red_cap", 39.9))))
        pinch = "red"
        sec_tags = ["硬排雷红灯"]

    if pen_cands:
        # 取最重一档扣分与封顶（禁止多档叠加把 24% 股票砸到 0.0）
        worst_pen = min(p for p, _c in pen_cands)
        worst_cap = min(c_v for _p, c_v in pen_cands)
        sc_sec = min(sc_sec_raw + worst_pen, worst_cap)
    else:
        sc_sec = sc_sec_raw

    above_lt_v = bool(row_feats.get("above_lt", False))
    ywl_v = row_feats.get("dim_ywl_trend")
    core_bull_ok = (ws in (1, 2)) or (above_lt_v and ywl_v is not None and np.isfinite(float(ywl_v)) and float(ywl_v) >= 60.0)
    if not pinch and core_bull_ok:
        if ws == 2:
            pinch = "core"
            sec_tags.append("流畅拉升中军")
        elif row_feats.get("f05_overhang_turn") is not None and np.isfinite(float(row_feats["f05_overhang_turn"])) and float(row_feats["f05_overhang_turn"]) <= 15.0:
            pinch = "core"
            sec_tags.append("上方阻力薄")
        elif row_feats.get("f18_sec_beat_resilience") is not None and np.isfinite(float(row_feats["f18_sec_beat_resilience"])) and float(row_feats["f18_sec_beat_resilience"]) > 0.5:
            pinch = "core"
            sec_tags.append("板块挨打抗跌")

    sc_sec = round(float(np.clip(sc_sec, 0.0, 100.0)), 2)

    # 通用 1–2 个大白话速览标签
    q_tags: List[str] = []
    if ws in (1, 2, 3):
        q_tags.append(V5_WAVE_LABELS[ws])
    if sec_tags and sec_tags[0] not in q_tags:
        q_tags.append(sec_tags[0])

    return {
        "strat_scores": strat_scores,
        "strat_tags": strat_tags,
        "score_in_sector_v5": sc_sec,
        "sector_pinch": pinch,
        "sector_tags": sec_tags[:2],
        "v5_quick_tags": q_tags[:2],
    }


compute_v6_row_scores = compute_v5_row_scores


def _price_decimals(ts_code: str) -> int:
    c6 = str(ts_code or "").split(".")[0]
    return 3 if c6.startswith(("5", "15", "16", "18")) else 2


def _load_kline_panel_ro(
    db_track: Path,
    start_ymd: str,
    end_ymd: str,
    codes_ts: Sequence[str],
) -> pd.DataFrame:
    """只读加载日线面板（自动兼容含 factor 前复权主库与便携 build_kline 库 + float_anchor/events）。"""
    conn = ro(db_track)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        has_factor = "factor" in tables
        params: List[Any] = [start_ymd, end_ymd]
        if has_factor:
            sql = (
                "SELECT k.ts_code, k.trade_date, k.open, k.high, k.low, k.close, "
                "k.vol, k.amount, f.qfq_scale, f.qfq_offset "
                "FROM kline k LEFT JOIN factor f "
                "ON k.ts_code=f.ts_code AND k.trade_date=f.trade_date "
                "WHERE k.trade_date>=? AND k.trade_date<=?"
            )
        else:
            sql = (
                "SELECT ts_code, trade_date, open, high, low, close, vol, amount "
                "FROM kline WHERE trade_date>=? AND trade_date<=?"
            )
        codes_l = list(codes_ts)
        if codes_l:
            if len(codes_l) <= 900:
                col_ref = "k.ts_code" if has_factor else "ts_code"
                sql += f" AND {col_ref} IN ({','.join('?' * len(codes_l))})"
                params.extend(codes_l)
            else:
                col_ref = "k.ts_code" if has_factor else "ts_code"
                sql += f" AND {col_ref} IN (SELECT value FROM json_each(?))"
                params.append(json.dumps(codes_l, ensure_ascii=False))
        sql += " ORDER BY 1, 2"
        rows = conn.execute(sql, params).fetchall()

        anchor_map: Dict[str, float] = {}
        if "float_anchor" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(float_anchor)").fetchall()}
            code_col = "ts_code" if "ts_code" in cols else ("code" if "code" in cols else "")
            if code_col and "float_shares" in cols:
                for raw_c, sh in conn.execute(f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0").fetchall():
                    cs = str(raw_c or "").strip()
                    if not cs:
                        continue
                    ts = cs if "." in cs else ts_code_of(cs)
                    anchor_map[ts] = float(sh)

        ev_gb: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        if "float_shares_events" in tables:
            ecols = {r[1] for r in conn.execute("PRAGMA table_info(float_shares_events)").fetchall()}
            ec_col = "ts_code" if "ts_code" in ecols else ("code" if "code" in ecols else "")
            ed_col = "eff_date" if "eff_date" in ecols else ("ex_date" if "ex_date" in ecols else "")
            if ec_col and ed_col and "float_shares" in ecols:
                ev_rows = conn.execute(
                    f"SELECT {ec_col}, {ed_col}, float_shares FROM float_shares_events "
                    "WHERE float_shares IS NOT NULL AND float_shares > 0 ORDER BY 1, 2"
                ).fetchall()
                if ev_rows:
                    tmp_ev: Dict[str, Tuple[List[int], List[float]]] = {}
                    for raw_c, raw_d, sh in ev_rows:
                        cs = str(raw_c or "").strip()
                        ds = str(raw_d or "").replace("-", "").strip()[:8]
                        if not cs or len(ds) != 8 or not ds.isdigit():
                            continue
                        ts = cs if "." in cs else ts_code_of(cs)
                        ks_l, vs_l = tmp_ev.setdefault(ts, ([], []))
                        ks_l.append(int(ds))
                        vs_l.append(float(sh))
                    for ts, (ks_l, vs_l) in tmp_ev.items():
                        ev_gb[ts] = (np.asarray(ks_l, dtype=np.int64), np.asarray(vs_l, dtype=np.float64))
    finally:
        conn.close()

    if not rows:
        return pd.DataFrame(columns=["ts_code", "trade_date", "open", "high", "low", "close", "close_raw", "vol", "amount", "float_shares"])

    if has_factor:
        df = pd.DataFrame({
            "ts_code": [r[0] for r in rows],
            "trade_date": [r[1] for r in rows],
            "open": np.asarray([r[2] for r in rows], dtype="float64"),
            "high": np.asarray([r[3] for r in rows], dtype="float64"),
            "low": np.asarray([r[4] for r in rows], dtype="float64"),
            "close_raw": np.asarray([r[5] for r in rows], dtype="float64"),
            "vol": np.asarray([r[6] for r in rows], dtype="float64"),
            "amount": np.asarray([r[7] if r[7] is not None else np.nan for r in rows], dtype="float64"),
            "sc": np.asarray([r[8] for r in rows], dtype="float64"),
            "of": np.asarray([r[9] for r in rows], dtype="float64"),
        })
        miss = df["sc"].isna() | df["of"].isna()
        if int(miss.sum()):
            df = df[~miss].copy()
        dec = np.fromiter((_price_decimals(c) for c in df["ts_code"]), dtype="float64", count=len(df))
        sc = df.pop("sc").to_numpy()
        of = df.pop("of").to_numpy()
        p10 = np.power(10.0, dec)
        df["close"] = np.round((df["close_raw"].to_numpy() * sc + of) * p10) / p10
        for col in ("open", "high", "low"):
            df[col] = np.round((df[col].to_numpy() * sc + of) * p10) / p10
    else:
        c_raw = np.asarray([r[5] for r in rows], dtype="float64")
        df = pd.DataFrame({
            "ts_code": [r[0] for r in rows],
            "trade_date": [r[1] for r in rows],
            "open": np.asarray([r[2] for r in rows], dtype="float64"),
            "high": np.asarray([r[3] for r in rows], dtype="float64"),
            "low": np.asarray([r[4] for r in rows], dtype="float64"),
            "close": c_raw.copy(),
            "close_raw": c_raw,
            "vol": np.asarray([r[6] for r in rows], dtype="float64"),
            "amount": np.asarray([r[7] if r[7] is not None else np.nan for r in rows], dtype="float64"),
        })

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


def compute_price_amv_dims(
    uni: pd.DataFrame, ml_df: pd.DataFrame, asof: str, cfg: Dict[str, Any]
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """计算黄白线趋势、去偏 AMV 筹码健康、单边防过热冷静、硬红灯与零权重标签。"""
    codes_ts = uni["ts_code"].tolist()
    code6_list = uni["code6"].tolist()
    sec_map = dict(zip(uni["code6"], uni["sector_code"]))
    t0 = time.time()

    v6_cfg = (cfg or {}).get("v6") or DEFAULT_CONFIG["v6"]
    lookback_days = int(v6_cfg.get("kline_lookback_days", KLINE_LOOKBACK_DAYS))
    p02_cool_days = int(v6_cfg.get("p02_s1_cool_days", 15))
    p02_s2_cool_days = int(v6_cfg.get("p02_s2_cool_days", 10))
    zg_cfg_p = (cfg or {}).get("zg_v4") or DEFAULT_CONFIG["zg_v4"]
    cent_pstd_10cm = float(zg_cfg_p.get("centipede_pstd_10cm", 2.0))
    cent_pstd_20cm = float(zg_cfg_p.get("centipede_pstd_20cm", 3.2))

    conn_tr = ro(DB_TRACK)
    try:
        cal = [
            r[0]
            for r in conn_tr.execute(
                "SELECT DISTINCT trade_date FROM kline WHERE ts_code='000001.SZ' "
                "AND trade_date <= ? ORDER BY trade_date DESC LIMIT ?",
                (asof.replace("-", ""), lookback_days),
            )
        ]
    finally:
        conn_tr.close()
    if not cal:
        return pd.DataFrame(index=pd.Index(code6_list, name="code6")), {"error": "no kline"}
    cal = sorted(cal)
    start_ymd, end_ymd = cal[0], cal[-1]
    stale_cut = cal[-STALE_BARS] if len(cal) >= STALE_BARS else cal[0]

    panel = _load_kline_panel_ro(DB_TRACK, start_ymd, end_ymd, codes_ts)
    log("get_panel %d 只 / %d 行 / %.1fs" % (len(codes_ts), len(panel), time.time() - t0))

    # 读取 stock_amv（5 日变化用于现网 v6；20 日份额对数变化用于 ortho_v7 影子列）+ 板块 10 日涨幅（仅 pct 累乘）
    c_amv = ro(DB_AMV)
    try:
        dt_cols = {r[1] for r in c_amv.execute("PRAGMA table_info(daily_total)").fetchall()}
        tot_col = "total" if "total" in dt_cols else ("total_amv" if "total_amv" in dt_cols else "NULL")
        amv_tot_rows = c_amv.execute(
            f"SELECT date, {tot_col} FROM daily_total WHERE date <= ? ORDER BY date DESC LIMIT 25",
            (asof,),
        ).fetchall()
        amv_dates = [str(r[0]) for r in amv_tot_rows]
        d0_iso = amv_dates[0] if amv_dates else asof
        d5_iso = amv_dates[min(5, len(amv_dates) - 1)] if amv_dates else asof
        tot0 = float(amv_tot_rows[0][1]) if (amv_tot_rows and amv_tot_rows[0][1] is not None) else 0.0
        d20_iso = amv_dates[20] if len(amv_dates) > 20 else ""
        tot20 = float(amv_tot_rows[20][1]) if (len(amv_tot_rows) > 20 and amv_tot_rows[20][1] is not None) else 0.0
        samv_cur = dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d0_iso,)).fetchall())
        samv_prev = dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d5_iso,)).fetchall())
        samv_prev20 = (
            dict(c_amv.execute("SELECT stock, amv FROM stock_amv WHERE date = ?", (d20_iso,)).fetchall())
            if d20_iso
            else {}
        )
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
        fsh_col = grp["float_shares"].to_numpy(dtype=np.float64) if "float_shares" in grp.columns else None
        craw_col = grp["close_raw"].to_numpy(dtype=np.float64) if "close_raw" in grp.columns else None
        amt_col = grp["amount"].to_numpy(dtype=np.float64) if "amount" in grp.columns else None
        p_code_for_f18 = sec_map.get(c6, "")
        sec_pct_map = board_daily_20d.get(p_code_for_f18) or {}
        rec = compute_single_stock_v3_features(
            grp["open"].to_numpy(dtype=np.float64),
            grp["high"].to_numpy(dtype=np.float64),
            grp["low"].to_numpy(dtype=np.float64),
            grp["close"].to_numpy(dtype=np.float64),
            grp["vol"].to_numpy(dtype=np.float64),
            ywl_fn=ywl_fn,
            fsh=fsh_col,
            c_raw=craw_col,
            dates=dates,
            sec_pct_by_date=sec_pct_map,
            code6=c6,
            p02_cool_days=p02_cool_days,
            p02_s2_cool_days=p02_s2_cool_days,
            centipede_pstd_10cm=cent_pstd_10cm,
            centipede_pstd_20cm=cent_pstd_20cm,
            amt=amt_col,
        )
        # 去偏 AMV 残差（IS 冻结 OLS）
        a1, a0 = samv_cur.get(c6), samv_prev.get(c6)
        r5 = rec.get("ret_5d", np.nan)
        if a1 and a0 and a0 > 0 and np.isfinite(r5):
            amv_5d = (float(a1) / float(a0) - 1.0) * 100.0
            rec["neg_amv_resid"] = -(amv_5d - (ols_a + ols_b * r5))
        else:
            rec["neg_amv_resid"] = np.nan
        # ortho_v7 影子列专用：20 日全市场份额对数变化（严格因果）
        a20 = samv_prev20.get(c6) if d20_iso else None
        if a1 and a20 and float(a1) > 0.0 and float(a20) > 0.0 and tot0 > 0.0 and tot20 > 0.0:
            rec["amv_log20"] = float(np.log((float(a1) / tot0) / (float(a20) / tot20)))
        else:
            rec["amv_log20"] = np.nan

        # SR3b 弱板块孤立暴涨（与 ablation.py L1985-1993 对齐）
        bg = str(ml_df.at[c6, "mainline_grade"]) if c6 in ml_df.index else "D"
        b_code = str(ml_df.at[c6, "best_ml_code"]) if c6 in ml_df.index else sec_map.get(c6, "")
        p_code = sec_map.get(c6, "")
        sec_r10 = board_ret10.get(b_code if bg in ("S", "A", "B") else p_code, np.nan)
        r10 = rec.get("ret_10d", np.nan)
        if np.isfinite(sec_r10) and np.isfinite(r10):
            sec_ex_all = sec_r10 - all_ret10
            ex_sec10 = r10 - sec_r10
            sec_weak = (bg == "C") or (sec_ex_all <= -2.0)
            rec["sr3b_iso_spike"] = bool(sec_weak and ex_sec10 >= 5.0 and rec["above_ma20"] and r10 > 15.0)
        else:
            rec["sr3b_iso_spike"] = False

        rows_dict[c6] = rec

    df = pd.DataFrame.from_dict(rows_dict, orient="index").reindex(code6_list)
    df.index.name = "code6"
    df["valid_bars"] = df["valid_bars"].fillna(False).astype(bool)

    # 仅在有效沪深 A 上做当日横截面百分位（dim_amv_health）
    valid_mask = df["valid_bars"]
    amv_ser = df["neg_amv_resid"].where(valid_mask)
    df["dim_amv_health"] = pct_rank(amv_ser)

    # 单边过热冷静分（bias_atr <= 0 恒 100，仅 bias_atr > 0 线性扣分）
    ba = pd.to_numeric(df["bias_atr_w"], errors="coerce")
    df["dim_pos_calm"] = np.where(
        valid_mask & np.isfinite(ba),
        100.0 * (1.0 - np.clip(ba / 3.0, 0.0, 1.0)),
        np.nan,
    )

    # 白线乖离软扣 M2a
    bs = cfg.get("bias_soft") or DEFAULT_CONFIG["bias_soft"]
    lo_b, hi_b, max_pen = float(bs["lo"]), float(bs["hi"]), float(bs["max_pen"])
    bw = pd.to_numeric(df["bias_w"], errors="coerce")
    df["delta_bias"] = np.where(
        np.isfinite(bw),
        max_pen * np.clip((bw - lo_b) / max(1e-6, hi_b - lo_b), 0.0, 1.0),
        0.0,
    )

    # ortho_v7 影子支柱：分市值档当日截面 OLS AMV + 分市值档正交冷静分（绝不改动 v6 原列）
    ortho_cfg = v6_cfg.get("ortho_v7") or DEFAULT_CONFIG["v6"]["ortho_v7"]
    min_n_mcap = int(ortho_cfg.get("mcap_group_min_n", 15))
    mcap_ser = (
        pd.to_numeric(df["mcap_tier"], errors="coerce").fillna(MCAP_TIER_SMALL).astype(int)
        if "mcap_tier" in df.columns
        else pd.Series(MCAP_TIER_SMALL, index=df.index, dtype="int64")
    )
    mcap_valid_ser = (
        pd.to_numeric(df["mcap_yi"], errors="coerce").gt(0.0)
        if "mcap_yi" in df.columns
        else pd.Series(True, index=df.index, dtype=bool)
    )
    amv20_ser = pd.to_numeric(df["amv_log20"], errors="coerce") if "amv_log20" in df.columns else pd.Series(np.nan, index=df.index)
    ret20_ser = pd.to_numeric(df["ret_20d"], errors="coerce") if "ret_20d" in df.columns else pd.Series(np.nan, index=df.index)
    df["dim_amv_cs_ols20_mcap"] = compute_cs_ols_neg_resid_pct_rank_by_mcap(
        amv20_ser, ret20_ser, valid_mask, mcap_ser, min_n=min_n_mcap, mcap_valid=mcap_valid_ser, winsor=True
    )
    _, df["dim_calm_v7_mcap"] = compute_dim_calm_v7_by_mcap(
        df["dim_pos_calm"],
        df["delta_bias"],
        valid_mask,
        mcap_ser,
        alpha=float(ortho_cfg.get("calm_alpha", 0.45)),
        min_n=min_n_mcap,
        mcap_valid=mcap_valid_ser,
        rank_method="max",
        clean_fallback=True,
    )

    # Stock-DNA R3（复用已拉取的 350d panel，零额外 DB 查询；仅附加只读列，绝不改打分）
    t_dna = time.time()
    from score import stock_dna_core  # noqa: E402

    dna_dates = sorted(panel["trade_date"].astype(str).unique().tolist()) if len(panel) else []
    T_dna, S_dna = len(dna_dates), len(code6_list)
    if T_dna > 0 and S_dna > 0:
        d_map_dna = {d: i for i, d in enumerate(dna_dates)}
        s_map_dna = {c: i for i, c in enumerate(code6_list)}
        c6_ser = panel["ts_code"].astype(str).str.slice(0, 6)
        s_idx_arr = c6_ser.map(s_map_dna)
        t_idx_arr = panel["trade_date"].astype(str).map(d_map_dna)
        ok_p = s_idx_arr.notna() & t_idx_arr.notna()
        ti_p = t_idx_arr[ok_p].to_numpy(dtype=np.int32)
        si_p = s_idx_arr[ok_p].to_numpy(dtype=np.int32)
        p_ok = panel.loc[ok_p]

        O_g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
        H_g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
        L_g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
        C_g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
        V_g = np.full((T_dna, S_dna), np.nan, dtype=np.float32)
        O_g[ti_p, si_p] = p_ok["open"].to_numpy(dtype=np.float32)
        H_g[ti_p, si_p] = p_ok["high"].to_numpy(dtype=np.float32)
        L_g[ti_p, si_p] = p_ok["low"].to_numpy(dtype=np.float32)
        C_g[ti_p, si_p] = p_ok["close"].to_numpy(dtype=np.float32)
        V_g[ti_p, si_p] = p_ok["vol"].to_numpy(dtype=np.float32)

        sec_codes_uniq = sorted({str(sec_map.get(c) or "") for c in code6_list if sec_map.get(c)})
        sec_to_id = {sc: i for i, sc in enumerate(sec_codes_uniq)}
        l2_id_arr = np.array(
            [sec_to_id.get(str(sec_map.get(c) or ""), -1) for c in code6_list],
            dtype=np.int32,
        )
        dna_res = stock_dna_core.compute_dna_r3(
            O_g,
            H_g,
            L_g,
            C_g,
            V_g,
            l2_id_arr,
            dates=dna_dates,
            codes=code6_list,
            valid_stocks=valid_mask.to_numpy(dtype=bool),
            min_bars=MIN_BARS,
            event_lookback=260,
        )
        dna_df = pd.DataFrame.from_dict(dna_res["summary"], orient="index").reindex(code6_list)
        for col_dna in dna_df.columns:
            df[col_dna] = dna_df[col_dna]
        dna_payload = {
            "ver": dna_res["ver"],
            "mkt_ctx": dna_res["mkt_ctx"],
            "events": dna_res["events"],
        }
        log("stock_dna_core R3 %d 只 / %.2fs" % (S_dna, time.time() - t_dna))
    else:
        dna_payload = {
            "ver": stock_dna_core.DNA_VER,
            "mkt_ctx": {
                "dates": [],
                "mkt_ret1": [],
                "mkt_ret5": [],
                "mkt_gb": [],
                "mkt_fade_share": [],
                "mkt_fy_share": [],
            },
            "events": {},
        }

    meta = {
        "kline_last": f"{end_ymd[:4]}-{end_ymd[4:6]}-{end_ymd[6:8]}",
        "n_rows": int(len(panel)),
        "n_valid": int(valid_mask.sum()),
        "n_amv_health": int(df["dim_amv_health"].notna().sum()),
        "n_amv_cs_ols20_mcap": int(df["dim_amv_cs_ols20_mcap"].notna().sum()),
        "dna_payload": dna_payload,
    }
    return df, meta


def assign_grade_v3(
    score: float,
    ml_grade: str,
    broken_cap: bool,
    above_ma20: bool,
    close: float,
    lt_t1: float,
    st_t1: float,
    cap649_reasons: List[str],
    th: Dict[str, float],
    caps: Dict[str, float],
    cap699_reasons: Optional[List[str]] = None,
    cap779_reasons: Optional[List[str]] = None,
    st_cap: bool = False,
    d_cap_reasons: Optional[List[str]] = None,
    c_cap_reasons: Optional[List[str]] = None,
    broken_concept_soft: bool = False,
    broken_c_names: Optional[List[str]] = None,
    dim_ywl_trend: Optional[float] = None,
    grade_a_requires_ywl_pos: bool = False,
) -> Tuple[Optional[str], float, str]:
    """v6.1 动态评级（2026-12-15 深度回测锁定：D级单调封顶34.9，主行业C柔和-15/封顶49.9，聚焦概念C柔和-8不硬封，A级须趋势非全空）。"""
    if not np.isfinite(score):
        return None, np.nan, ""

    c_d = float(caps.get("d_hard", 34.9))
    c_st = float(caps.get("st", c_d))
    c_brk = float(caps.get("broken", 49.9))
    c_rsk = float(caps.get("risk", 64.9))
    c_df = float(caps.get("dead_fish", 69.9))
    c_nos = float(caps.get("no_s", 77.9))
    s = float(np.clip(score, 0.0, 100.0))

    # 聚焦概念走坏（非主行业C且无S/A/B主线）：柔和扣 -8，不制造 49.9 堵车
    soft_note = ""
    if broken_concept_soft and not broken_cap:
        s = max(0.0, s - 8.0)
        c_nm = "、".join((broken_c_names or [])[:2])
        soft_note = f"（关联概念走坏：{c_nm}）" if c_nm else "（关联概念走坏）"

    if st_cap:
        capped = round(min(s, c_st, c_d), 2)
        return "D", capped, "ST股风控封顶"

    if d_cap_reasons:
        capped = round(min(s, c_d), 2)
        return "D", capped, "D级硬红线封顶：" + "、".join(d_cap_reasons)

    if broken_cap:
        # 主行业 C 级走坏：柔和 -15 且封顶 49.9(站上MA20) / 34.9(跌破MA20)
        s_adj = max(0.0, s - 15.0)
        if above_ma20:
            capped = round(min(s_adj, c_brk), 2)
            if capped >= th["C"]:
                return "C", capped, "所属行业走坏(C级)降级封顶"
            return "D", round(min(capped, c_d), 2), "所属行业走坏(C级)分低降D"
        return "D", round(min(s_adj, c_d), 2), "所属行业走坏(C级)且跌破MA20"

    if c_cap_reasons:
        capped = round(min(s, c_brk), 2)
        rsn = "C级红线封顶：" + "、".join(c_cap_reasons)
        if capped >= th["C"]:
            return "C", capped, rsn
        return "D", round(min(capped, c_d), 2), rsn

    if cap649_reasons:
        capped = round(min(s, c_rsk), 2)
        rsn = "硬红灯禁入S/A：" + "、".join(cap649_reasons) + soft_note
        if capped >= th["B"]:
            return "B", capped, rsn
        if capped >= th["C"]:
            return "C", capped, rsn
        return "D", capped, rsn

    if cap699_reasons:
        capped = round(min(s, c_df), 2)
        rsn = "禁入S级封顶：" + "、".join(cap699_reasons) + soft_note
        if capped >= th["A"]:
            if grade_a_requires_ywl_pos and dim_ywl_trend is not None and np.isfinite(float(dim_ywl_trend)) and float(dim_ywl_trend) <= 0.0:
                return "B", capped, "左侧超跌分高(空头趋势限B级)" + soft_note
            return "A", capped, rsn
        if capped >= th["B"]:
            return "B", capped, rsn
        if capped >= th["C"]:
            return "C", capped, rsn
        return "D", capped, rsn

    if cap779_reasons:
        capped = round(min(s, c_nos), 2)
        rsn = "禁入S级封顶：" + "、".join(cap779_reasons) + soft_note
        if capped >= th["A"]:
            if grade_a_requires_ywl_pos and dim_ywl_trend is not None and np.isfinite(float(dim_ywl_trend)) and float(dim_ywl_trend) <= 0.0:
                return "B", capped, "左侧超跌分高(空头趋势限B级)" + soft_note
            return "A", capped, rsn
        if capped >= th["B"]:
            return "B", capped, rsn
        if capped >= th["C"]:
            return "C", capped, rsn
        return "D", capped, rsn

    s_fin = round(s, 2)
    above_lt = np.isfinite(lt_t1) and close >= lt_t1
    near_st = np.isfinite(st_t1) and close >= 0.98 * st_t1
    if s_fin >= th["S"] and ml_grade in ("S", "A") and above_lt and near_st:
        return "S", s_fin, "主线(S/A)+黄白线多头+锁仓冷静"
    if s_fin >= th["A"]:
        if grade_a_requires_ywl_pos and dim_ywl_trend is not None and np.isfinite(float(dim_ywl_trend)) and float(dim_ywl_trend) <= 0.0:
            return "B", s_fin, "左侧超跌分高(空头趋势限B级)" + soft_note
        return "A", s_fin, "多维正交强势(无硬红灯)" + soft_note
    if s_fin >= th["B"]:
        return "B", s_fin, "中性观察" + soft_note
    if s_fin >= th["C"]:
        return "C", s_fin, "偏弱警戒" + soft_note
    return "D", s_fin, "弱势回避" + soft_note


assign_grade_v4 = assign_grade_v3


def compose(
    uni: pd.DataFrame,
    cfg: Dict[str, Any],
    dna_events_out: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    codes = uni["code6"].tolist()
    asof = latest_amv_date()
    ml_doc = load_mainline_doc()

    ml_df, ml_meta = compute_mainline_dim(uni, ml_doc)
    pf_df, pf_meta = compute_price_amv_dims(uni, ml_df, asof, cfg)

    dim_order = ["mainline", "ywl_trend", "amv_health", "pos_calm"]
    dims_raw = pd.DataFrame(index=pd.Index(codes, name="code6"))
    dims_raw["mainline"] = ml_df["dim_mainline"]
    dims_raw["ywl_trend"] = pf_df["dim_ywl_trend"]
    dims_raw["amv_health"] = pf_df["dim_amv_health"]
    dims_raw["pos_calm"] = pf_df["dim_pos_calm"]

    valid_bars = pf_df["valid_bars"].fillna(False).to_numpy(dtype=bool)
    n_dims_arr = dims_raw[dim_order].notna().sum(axis=1).to_numpy(dtype=int)

    # P0 卫生：缺失维填中性 50.0（严禁单维重加权跳榜）
    d_ml = dims_raw["mainline"].fillna(50.0).to_numpy(dtype=np.float64)
    d_ywl = dims_raw["ywl_trend"].fillna(50.0).to_numpy(dtype=np.float64)
    d_amv = dims_raw["amv_health"].fillna(50.0).to_numpy(dtype=np.float64)
    d_pos = dims_raw["pos_calm"].fillna(50.0).to_numpy(dtype=np.float64)
    delta_bias = pf_df["delta_bias"].fillna(0.0).to_numpy(dtype=np.float64)

    w_cfg = cfg["weights"]
    w_ml = float(w_cfg["mainline"])
    w_ywl = float(w_cfg["ywl_trend"])
    w_amv = float(w_cfg["amv_health"])
    w_pos = float(w_cfg["pos_calm"])

    zg_cfg = cfg.get("zg_v4") or DEFAULT_CONFIG["zg_v4"]
    c_mode = str(zg_cfg.get("centipede_mode", "cap649"))
    df_mode = str(zg_cfg.get("dead_fish_mode", "cap699"))
    trap_mode = str(zg_cfg.get("trap_mode", "f17_locked3d_649"))
    turn_mode = str(zg_cfg.get("turn_mode", "turn10d_779"))
    dbl_mode = str(zg_cfg.get("doubled_60d_mode", "cap649"))
    st_cap_en = bool(zg_cfg.get("st_cap_enabled", True))
    v5_cfg = cfg.get("v5") or DEFAULT_CONFIG["v5"]
    v5_enabled = bool(v5_cfg.get("enabled", True))
    v6_cfg = cfg.get("v6") or DEFAULT_CONFIG["v6"]
    v6_enabled = bool(v6_cfg.get("enabled", True))
    v6_new5_soft_cap = v6_enabled and bool(v6_cfg.get("new5_p02_soft_cap_enabled", True))
    v6_new5_cap_val = float(v6_cfg.get("new5_p02_soft_cap", 64.9))

    c_scores = pd.to_numeric(pf_df["centipede_score"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    if c_mode == "pen_lin":
        c_lo = float(zg_cfg.get("centipede_soft_lo", 40.0))
        c_hi = float(zg_cfg.get("centipede_soft_hi", 80.0))
        c_pen_max = float(zg_cfg.get("centipede_soft_max_pen", -15.0))
        delta_cent = c_pen_max * np.clip((c_scores - c_lo) / max(1e-6, c_hi - c_lo), 0.0, 1.0)
    else:
        delta_cent = np.zeros(len(codes), dtype=np.float64)

    total_raw = w_ml * d_ml + w_ywl * d_ywl + w_amv * d_amv + w_pos * d_pos + delta_bias + delta_cent
    total_raw = np.where(valid_bars, total_raw, np.nan)

    # 板块内相对分（不含板块主线维）
    w_in = w_ywl + w_amv + w_pos
    inner_raw = np.where(
        valid_bars & (w_in > 0),
        np.clip((w_ywl * d_ywl + w_amv * d_amv + w_pos * d_pos) / w_in + delta_bias + delta_cent, 0.0, 100.0),
        np.nan,
    )

    # 预留只读纯质地分 q_quality（Cand_B 35/25/40，仅受 broken_cap & low_dims 封顶）
    q_raw = np.where(valid_bars, np.clip(0.35 * d_ml + 0.25 * d_ywl + 0.40 * d_amv, 0.0, 100.0), np.nan)

    # ortho_v7 影子通道（固定零网格 20/40/40 + 分市值档归一化，只加不改，绝不改动现网 v6/old5）
    ortho_cfg = v6_cfg.get("ortho_v7") or DEFAULT_CONFIG["v6"]["ortho_v7"]
    ortho_iw = ortho_cfg.get("inner_weights") or DEFAULT_CONFIG["v6"]["ortho_v7"]["inner_weights"]
    wb_o = float(ortho_iw.get("bull_gated", 0.20))
    wa_o = float(ortho_iw.get("amv_cs_ols20_mcap", 0.40))
    wc_o = float(ortho_iw.get("calm_v7_mcap", 0.40))
    wml_o = float(ortho_cfg.get("mainline_weight", 0.25))
    p02_cap_o = float(ortho_cfg.get("p02_soft_cap", 64.9))
    d_bull_g = (
        pd.to_numeric(pf_df["dim_ywl_bull_gated"], errors="coerce").fillna(50.0).to_numpy(dtype=np.float64)
        if "dim_ywl_bull_gated" in pf_df.columns
        else np.full(len(codes), 50.0, dtype=np.float64)
    )
    d_amv_mcap = (
        pd.to_numeric(pf_df["dim_amv_cs_ols20_mcap"], errors="coerce").fillna(50.0).to_numpy(dtype=np.float64)
        if "dim_amv_cs_ols20_mcap" in pf_df.columns
        else np.full(len(codes), 50.0, dtype=np.float64)
    )
    d_calm_mcap = (
        pd.to_numeric(pf_df["dim_calm_v7_mcap"], errors="coerce").fillna(50.0).to_numpy(dtype=np.float64)
        if "dim_calm_v7_mcap" in pf_df.columns
        else np.full(len(codes), 50.0, dtype=np.float64)
    )
    ortho_inner_raw = np.where(
        valid_bars,
        np.clip(wb_o * d_bull_g + wa_o * d_amv_mcap + wc_o * d_calm_mcap + delta_cent, 0.0, 100.0),
        np.nan,
    )
    ortho_full_raw = np.where(
        valid_bars,
        wml_o * d_ml + (1.0 - wml_o) * ortho_inner_raw,
        np.nan,
    )
    # 2026-12-15 Exp3 深度回测大胜晋升（M2_FINAL_GRADE_A_BULL_GATE）：
    # Full-A OOS IC5 +0.0261->+0.0381, IC20 +0.0220->+0.0408, U40 Top30 Sh +0.01->+0.30, v7 OOS Sh -1.49->-1.29
    if bool(v6_cfg.get("promote_ortho_v7_core", True)):
        total_raw = np.where(valid_bars, np.clip(ortho_full_raw + delta_bias, 0.0, 100.0), np.nan)
        inner_raw = np.where(valid_bars, np.clip(ortho_inner_raw + delta_bias, 0.0, 100.0), np.nan)
    grade_a_bull_gate = bool(v6_cfg.get("grade_a_requires_ywl_pos", True))
    red_cfg = v6_cfg.get("redlines") or {}
    px_d_cap = float(red_cfg.get("price_d_cap", 1.05))
    px_c_cap = float(red_cfg.get("price_c_cap", 1.50))
    px_warn = float(red_cfg.get("price_warn", 2.00))
    amt_c_cap = float(red_cfg.get("amt5d_c_cap_wan", 1000.0))
    amt_warn = float(red_cfg.get("amt5d_warn_wan", 3000.0))
    t1d_cap = float(red_cfg.get("turn1d_cap", 0.20))
    t1d_warn = float(red_cfg.get("turn1d_warn", 0.15))
    t10d_cap = float(red_cfg.get("turn10d_cap", 1.50))
    left_side_high_col: List[bool] = []
    advisory_flags_col: List[List[str]] = []

    th = cfg.get("grade_thresholds") or DEFAULT_CONFIG["grade_thresholds"]
    caps = cfg.get("caps") or DEFAULT_CONFIG["caps"]
    names = load_name_map()

    out = uni.copy().set_index("code6")
    out["name"] = [names.get(c, c) for c in codes]

    # 板块内 20 日相对强弱百分位 rs_in_sec_rank（用于 v5 板块掐头去尾后排杂毛与 F19 错位判定）
    r20_ser = pd.to_numeric(pf_df["ret_20d"], errors="coerce") if "ret_20d" in pf_df.columns else pd.Series(np.nan, index=pf_df.index)
    rs_sec_df = pd.DataFrame({"sec": out["sector_code"], "r20": r20_ser.reindex(out.index), "vb": valid_bars})
    rs_in_sec = (
        rs_sec_df["r20"]
        .where(rs_sec_df["vb"])
        .groupby(rs_sec_df["sec"])
        .rank(pct=True, method="average")
    )

    grades_col: List[Optional[str]] = []
    reasons_col: List[str] = []
    final_scores: List[float] = []
    q_scores: List[float] = []
    pos_tags: List[str] = []
    action_tags: List[str] = []
    risk_flags_col: List[List[str]] = []
    zg_flags_col: List[List[str]] = []
    is_st_col: List[bool] = []
    # v5 新增列（只加不改名）
    v5_sec_scores: List[float] = []
    v5_sec_pinch: List[str] = []
    v5_sec_tags: List[List[str]] = []
    v5_strat_scores: List[Dict[str, float]] = []
    v5_strat_tags: List[Dict[str, List[str]]] = []
    v5_quick_tags_col: List[List[str]] = []
    v5_f14_left_col: List[bool] = []
    # v6 新增列（精纯池软封顶，只加不改名，绝不污染底座 score/pos_tag/action_tag）
    v6_clean_scores: List[float] = []
    v6_clean_grades: List[Optional[str]] = []
    v6_new5_capped_cnt = 0
    # ortho_v7 影子列（只加不改名，绝不污染底座 score/grade/rank）
    ortho_scores: List[float] = []
    ortho_grades: List[Optional[str]] = []
    ortho_inner_scores: List[float] = []
    cap_counts = {
        "st": 0,
        "broken": 0,
        "m2b_bias18": 0,
        "m3a_highpos": 0,
        "f4c_stall3d": 0,
        "sr3b_iso_spike": 0,
        "low_dims": 0,
        "centipede": 0,
        "yin34_3d": 0,
        "yin34_broad_3d": 0,
        "s1_bear": 0,
        "doubled_60d": 0,
        "dead_fish": 0,
        "turn_high": 0,
    }

    for idx_i, c in enumerate(codes):
        sc_val = float(total_raw[idx_i])
        st_flag = is_st_name(names.get(c, ""))
        is_st_col.append(st_flag)
        brk = bool(ml_df.at[c, "broken_cap"])
        m2b = bool(pf_df.at[c, "m2b_bias18"]) if pd.notna(pf_df.at[c, "m2b_bias18"]) else False
        m3a = bool(pf_df.at[c, "m3a_highpos"]) if pd.notna(pf_df.at[c, "m3a_highpos"]) else False
        f4c = bool(pf_df.at[c, "f4c_stall3d"]) if pd.notna(pf_df.at[c, "f4c_stall3d"]) else False
        sr3b = bool(pf_df.at[c, "sr3b_iso_spike"]) if pd.notna(pf_df.at[c, "sr3b_iso_spike"]) else False
        low_d = bool(n_dims_arr[idx_i] < 3)

        is_cent = bool(pf_df.at[c, "is_centipede"]) if pd.notna(pf_df.at[c, "is_centipede"]) else False
        is_df = bool(pf_df.at[c, "is_dead_fish"]) if pd.notna(pf_df.at[c, "is_dead_fish"]) else False
        is_y34_3d = bool(pf_df.at[c, "is_34_yin_trap_3d"]) if pd.notna(pf_df.at[c, "is_34_yin_trap_3d"]) else False
        is_f17_3d = bool(pf_df.at[c, "f17_34_yin_locked_3d"]) if ("f17_34_yin_locked_3d" in pf_df.columns and pd.notna(pf_df.at[c, "f17_34_yin_locked_3d"])) else False
        is_s1_3d = bool(pf_df.at[c, "is_s1_top_bear_3d"]) if pd.notna(pf_df.at[c, "is_s1_top_bear_3d"]) else False
        is_s1_5d = bool(pf_df.at[c, "is_s1_top_bear_5d"]) if pd.notna(pf_df.at[c, "is_s1_top_bear_5d"]) else False
        t10_ok = bool(pf_df.at[c, "turn_ok_38"]) if pd.notna(pf_df.at[c, "turn_ok_38"]) else True
        ty3_ok = bool(pf_df.at[c, "turn_yang3_ok"]) if pd.notna(pf_df.at[c, "turn_yang3_ok"]) else True
        nd60 = bool(pf_df.at[c, "not_doubled_60d"]) if pd.notna(pf_df.at[c, "not_doubled_60d"]) else True
        dbl60 = not nd60
        if is_y34_3d and valid_bars[idx_i]:
            cap_counts["yin34_broad_3d"] += 1

        cap649_rsn: List[str] = []
        cap699_rsn: List[str] = []
        cap779_rsn: List[str] = []
        st_cap_hit = bool(st_cap_en and st_flag)
        if st_cap_hit and valid_bars[idx_i]:
            cap_counts["st"] += 1
        if m2b:
            cap649_rsn.append("白线乖离>18%")
            if valid_bars[idx_i]:
                cap_counts["m2b_bias18"] += 1
        if m3a:
            cap649_rsn.append("ZG高位红线")
            if valid_bars[idx_i]:
                cap_counts["m3a_highpos"] += 1
        if f4c:
            cap649_rsn.append("高位放量滞涨")
            if valid_bars[idx_i]:
                cap_counts["f4c_stall3d"] += 1
        if sr3b:
            cap649_rsn.append("弱板孤立暴涨")
            if valid_bars[idx_i]:
                cap_counts["sr3b_iso_spike"] += 1
        if low_d:
            cap649_rsn.append("有效维<3")
            if valid_bars[idx_i]:
                cap_counts["low_dims"] += 1
        if brk and valid_bars[idx_i]:
            cap_counts["broken"] += 1

        # v4 Z 哥新增闸门
        cent_cap = bool(c_mode == "cap649" and is_cent)
        if cent_cap:
            cap649_rsn.append("蜈蚣图")
            if valid_bars[idx_i]:
                cap_counts["centipede"] += 1

        trap_cap = False
        active_yin34 = False
        if trap_mode == "f17_locked3d_649":
            if is_f17_3d:
                cap649_rsn.append("突破口3/4阴量假突破")
                trap_cap = True
                active_yin34 = True
                if valid_bars[idx_i]:
                    cap_counts["yin34_3d"] += 1
            if is_s1_3d:
                cap649_rsn.append("高位放量长阴")
                trap_cap = True
                if valid_bars[idx_i]:
                    cap_counts["s1_bear"] += 1
        elif trap_mode == "union3d_649":
            if is_y34_3d:
                cap649_rsn.append("3/4阴量假突破")
                trap_cap = True
                active_yin34 = True
                if valid_bars[idx_i]:
                    cap_counts["yin34_3d"] += 1
            if is_s1_3d:
                cap649_rsn.append("高位放量长阴")
                trap_cap = True
                if valid_bars[idx_i]:
                    cap_counts["s1_bear"] += 1
        elif trap_mode == "s1_5d_649" and is_s1_5d:
            cap649_rsn.append("高位放量长阴")
            trap_cap = True
            if valid_bars[idx_i]:
                cap_counts["s1_bear"] += 1

        dbl_cap = bool(dbl_mode == "cap649" and dbl60)
        if dbl_cap:
            cap649_rsn.append("60日翻倍高位")
            if valid_bars[idx_i]:
                cap_counts["doubled_60d"] += 1

        if df_mode == "cap699" and is_df:
            cap699_rsn.append("低波死鱼")
            if valid_bars[idx_i]:
                cap_counts["dead_fish"] += 1
        elif df_mode == "cap779" and is_df:
            cap779_rsn.append("低波死鱼")
            if valid_bars[idx_i]:
                cap_counts["dead_fish"] += 1

        turn_cap = False
        if turn_mode == "turn10d_779" and (not t10_ok):
            cap779_rsn.append("10日换手>=38%")
            turn_cap = True
            if valid_bars[idx_i]:
                cap_counts["turn_high"] += 1
        elif turn_mode == "ty3_779" and (not ty3_ok):
            cap779_rsn.append("3阳换手>=38%")
            turn_cap = True
            if valid_bars[idx_i]:
                cap_counts["turn_high"] += 1

        # 2026-12-15 Exp2 实锤 A 股制度红线（严守回测结论：仅 <1000万硬封，1000-3000万仅提醒不杀小盘alpha）
        d_cap_rsn: List[str] = []
        c_cap_rsn: List[str] = []
        adv_flags: List[str] = []
        cr_v = float(pf_df.at[c, "close_raw"]) if ("close_raw" in pf_df.columns and pd.notna(pf_df.at[c, "close_raw"])) else np.nan
        a5_v = float(pf_df.at[c, "amt_5d_wan"]) if ("amt_5d_wan" in pf_df.columns and pd.notna(pf_df.at[c, "amt_5d_wan"])) else np.nan
        dt_hit = bool(pf_df.at[c, "is_limit_down"]) if ("is_limit_down" in pf_df.columns and pd.notna(pf_df.at[c, "is_limit_down"])) else False
        yz_zt = bool(pf_df.at[c, "is_yizi_zt"]) if ("is_yizi_zt" in pf_df.columns and pd.notna(pf_df.at[c, "is_yizi_zt"])) else False
        fg_zt = bool(pf_df.at[c, "is_feng_zt"]) if ("is_feng_zt" in pf_df.columns and pd.notna(pf_df.at[c, "is_feng_zt"])) else False
        short_ipo = bool(pf_df.at[c, "is_short_ipo"]) if ("is_short_ipo" in pf_df.columns and pd.notna(pf_df.at[c, "is_short_ipo"])) else False
        zb5_hit = bool(pf_df.at[c, "zhaban_5d"]) if ("zhaban_5d" in pf_df.columns and pd.notna(pf_df.at[c, "zhaban_5d"])) else False
        ak_hit = bool(pf_df.at[c, "akill_now"]) if ("akill_now" in pf_df.columns and pd.notna(pf_df.at[c, "akill_now"])) else False
        yg_hit = bool(pf_df.at[c, "f20_yaogu_ashar"]) if ("f20_yaogu_ashar" in pf_df.columns and pd.notna(pf_df.at[c, "f20_yaogu_ashar"])) else False
        t1d_v = float(pf_df.at[c, "turn_1d_frac"]) if ("turn_1d_frac" in pf_df.columns and pd.notna(pf_df.at[c, "turn_1d_frac"])) else np.nan
        t10f_v = float(pf_df.at[c, "turn_10d_frac"]) if ("turn_10d_frac" in pf_df.columns and pd.notna(pf_df.at[c, "turn_10d_frac"])) else np.nan
        p02_s1_c = bool(pf_df.at[c, "p02_s1_cool_20d"]) if ("p02_s1_cool_20d" in pf_df.columns and pd.notna(pf_df.at[c, "p02_s1_cool_20d"])) else False
        p02_s2_c = bool(pf_df.at[c, "p02_s2_cool_10d"]) if ("p02_s2_cool_10d" in pf_df.columns and pd.notna(pf_df.at[c, "p02_s2_cool_10d"])) else False
        p02_s4_c = bool(pf_df.at[c, "p02_s4_double_top_yin"]) if ("p02_s4_double_top_yin" in pf_df.columns and pd.notna(pf_df.at[c, "p02_s4_double_top_yin"])) else False
        p02_hr_c = bool(
            (bool(pf_df.at[c, "p02_hard_red"]) if ("p02_hard_red" in pf_df.columns and pd.notna(pf_df.at[c, "p02_hard_red"])) else False)
            or p02_s1_c
            or p02_s2_c
            or p02_s4_c
        )
        p02_hit_early = p02_hr_c
        if np.isfinite(cr_v) and cr_v > 0:
            if cr_v < px_d_cap:
                d_cap_rsn.append("面值退市红线")
            elif cr_v < px_c_cap:
                c_cap_rsn.append("低价面值风险")
            elif cr_v < px_warn:
                adv_flags.append("低价警惕")
        if dt_hit:
            d_cap_rsn.append("跌停锁死")
        if np.isfinite(a5_v) and a5_v > 0:
            if a5_v < amt_c_cap:
                c_cap_rsn.append("流动性枯竭")
            elif a5_v < amt_warn:
                adv_flags.append("低流动性提示")
        if p02_s1_c:
            cap649_rsn.append("出货冷却期")
        if p02_s2_c:
            cap649_rsn.append("次高点巨阴")
        if p02_s4_c:
            cap649_rsn.append("双头巨量阴")
        if p02_hit_early and not (p02_s1_c or p02_s2_c or p02_s4_c):
            cap649_rsn.append("出货冷却期")
        if yz_zt:
            cap649_rsn.append("一字不可买")
            adv_flags.append("一字不可买")
        elif fg_zt:
            adv_flags.append("涨停慎追")
        if short_ipo:
            cap649_rsn.append("次新样本不足")
        if (np.isfinite(t1d_v) and t1d_v >= t1d_cap) or (np.isfinite(t10f_v) and t10f_v >= t10d_cap):
            cap649_rsn.append("天量换手派发")
        elif np.isfinite(t1d_v) and t1d_v >= t1d_warn:
            adv_flags.append("换手过热")
        if zb5_hit:
            cap649_rsn.append("近5日炸板")
        if yg_hit:
            cap649_rsn.append("连板妖股防A杀")
        if ak_hit:
            cap649_rsn.append("短期A杀中")

        brk_concept_soft = bool(ml_df.at[c, "broken_concept_soft"]) if "broken_concept_soft" in ml_df.columns else False
        brk_c_names = list(ml_df.at[c, "broken_c_names"]) if ("broken_c_names" in ml_df.columns and isinstance(ml_df.at[c, "broken_c_names"], list)) else []
        ywl_now_v = float(pf_df.at[c, "dim_ywl_trend"]) if ("dim_ywl_trend" in pf_df.columns and pd.notna(pf_df.at[c, "dim_ywl_trend"])) else np.nan

        g, sc_fin, rsn = assign_grade_v4(
            sc_val,
            str(ml_df.at[c, "mainline_grade"]),
            brk,
            bool(pf_df.at[c, "above_ma20"]) if pd.notna(pf_df.at[c, "above_ma20"]) else False,
            float(pf_df.at[c, "close"]) if pd.notna(pf_df.at[c, "close"]) else np.nan,
            float(pf_df.at[c, "lt_t1"]) if pd.notna(pf_df.at[c, "lt_t1"]) else np.nan,
            float(pf_df.at[c, "st_t1"]) if pd.notna(pf_df.at[c, "st_t1"]) else np.nan,
            cap649_rsn,
            th,
            caps,
            cap699_reasons=cap699_rsn,
            cap779_reasons=cap779_rsn,
            st_cap=st_cap_hit,
            d_cap_reasons=d_cap_rsn,
            c_cap_reasons=c_cap_rsn,
            broken_concept_soft=brk_concept_soft,
            broken_c_names=brk_c_names,
            dim_ywl_trend=ywl_now_v,
            grade_a_requires_ywl_pos=grade_a_bull_gate,
        )
        grades_col.append(g)
        final_scores.append(sc_fin)
        reasons_col.append(rsn)
        left_side_high_col.append(bool("左侧超跌分高" in rsn))
        advisory_flags_col.append(adv_flags)

        qv = float(q_raw[idx_i])
        if np.isfinite(qv):
            if st_cap_hit or brk:
                qv = min(qv, float(caps.get("broken", 49.9)))
            if low_d:
                qv = min(qv, float(caps.get("risk", 64.9)))
            q_scores.append(round(qv, 2))
        else:
            q_scores.append(np.nan)

        # 零权重 7 态位置标签（2026-12-15 修复 and not brk 静默抹 X 的 bug + 门控 P/S/B）
        s2_b = bool(pf_df.at[c, "s2_valid_breakout"]) if pd.notna(pf_df.at[c, "s2_valid_breakout"]) else False
        s3_p = bool(pf_df.at[c, "s3_breakout_pullback"]) if pd.notna(pf_df.at[c, "s3_breakout_pullback"]) else False
        s1_r = bool(pf_df.at[c, "s1_near_resist"]) if pd.notna(pf_df.at[c, "s1_near_resist"]) else False
        m4_s = bool(pf_df.at[c, "m4_ywl_pullback"]) if pd.notna(pf_df.at[c, "m4_ywl_pullback"]) else False
        c_now_i = float(pf_df.at[c, "close"]) if pd.notna(pf_df.at[c, "close"]) else np.nan
        lt_now_i = float(pf_df.at[c, "lt_t1"]) if pd.notna(pf_df.at[c, "lt_t1"]) else np.nan
        above_lt_i = bool(np.isfinite(c_now_i) and np.isfinite(lt_now_i) and c_now_i >= lt_now_i)
        usr_i = float(pf_df.at[c, "usr_now"]) if ("usr_now" in pf_df.columns and pd.notna(pf_df.at[c, "usr_now"])) else 0.0
        zb_td_i = bool(pf_df.at[c, "zhaban_today"]) if ("zhaban_today" in pf_df.columns and pd.notna(pf_df.at[c, "zhaban_today"])) else False
        psb_ok = above_lt_i and (not p02_hit_early) and (usr_i < 0.45) and (not zb_td_i)
        hard_x_hit = bool(st_cap_hit or bool(d_cap_rsn) or f4c or sr3b or cent_cap or trap_cap)
        if not valid_bars[idx_i]:
            pt, at = "", ""
        elif m2b or m3a or dbl_cap:
            pt, at = "O", "O"
        elif brk or hard_x_hit:
            pt = "X"
            at = "X" if hard_x_hit else ""
        elif s2_b and psb_ok:
            pt, at = "B", "B"
        elif s3_p and psb_ok:
            pt, at = "P", "P"
        elif s1_r:
            pt, at = "R", "R"
        elif m4_s and psb_ok:
            pt, at = "S", "S"
        else:
            pt, at = "N", ""
        pos_tags.append(pt)
        action_tags.append(at)

        rflags: List[str] = []
        zflags: List[str] = []
        if st_flag:
            rflags.append("ST股")
            zflags.append("ST")
        for _rf in d_cap_rsn + c_cap_rsn:
            if _rf not in rflags:
                rflags.append(_rf)
        if f4c:
            rflags.append("高位放量滞涨")
        if sr3b:
            rflags.append("弱板孤立暴涨")
        for _rf in ("天量换手派发", "近5日炸板", "连板妖股防A杀", "短期A杀中", "次新样本不足"):
            if _rf in cap649_rsn and _rf not in rflags:
                rflags.append(_rf)
        if is_cent:
            rflags.append("蜈蚣图")
            zflags.append("蜈")
        if active_yin34:
            rflags.append("突破口3/4阴量假突破" if trap_mode == "f17_locked3d_649" else "3/4阴量假突破")
            zflags.append("假")
        if is_s1_3d or (trap_mode == "s1_5d_649" and is_s1_5d):
            rflags.append("高位放量长阴")
            if "假" not in zflags:
                zflags.append("假")
        if dbl60:
            rflags.append("60日翻倍高位")
            zflags.append("高")
        if turn_cap:
            rflags.append("换手发散>=38%")
            zflags.append("散")
        if is_df:
            rflags.append("低波死鱼")
            zflags.append("慢")
        if bool(pf_df.at[c, "v1_unreclaimed"]) if pd.notna(pf_df.at[c, "v1_unreclaimed"]) else False:
            rflags.append("V1巨阴未复")
        risk_flags_col.append(rflags)
        zg_flags_col.append(zflags)

        # v5/v6 分策略专属分 + 板块掐头去尾核心分 + 精纯池软封顶 + 独立左侧底背离灰度（复用上方含 S1/S2/S4 的 p02_hr_c）
        if v6_new5_soft_cap and valid_bars[idx_i] and np.isfinite(sc_fin) and p02_hr_c:
            sc_clean = round(min(float(sc_fin), v6_new5_cap_val), 2)
            if g in ("S", "A"):
                g_clean = "B" if sc_clean >= th["B"] else ("C" if sc_clean >= th["C"] else "D")
            else:
                g_clean = g
            if sc_clean < float(sc_fin):
                v6_new5_capped_cnt += 1
        else:
            sc_clean = sc_fin
            g_clean = g
        v6_clean_scores.append(sc_clean)
        v6_clean_grades.append(g_clean)

        # ortho_v7 影子分（全口径 25/75 + 纯内生 20/40/40，同步风险封顶 + P02 64.9 软封顶）
        g_o, sc_o, _ = assign_grade_v4(
            float(ortho_full_raw[idx_i]),
            str(ml_df.at[c, "mainline_grade"]),
            brk,
            bool(pf_df.at[c, "above_ma20"]) if pd.notna(pf_df.at[c, "above_ma20"]) else False,
            float(pf_df.at[c, "close"]) if pd.notna(pf_df.at[c, "close"]) else np.nan,
            float(pf_df.at[c, "lt_t1"]) if pd.notna(pf_df.at[c, "lt_t1"]) else np.nan,
            float(pf_df.at[c, "st_t1"]) if pd.notna(pf_df.at[c, "st_t1"]) else np.nan,
            cap649_rsn,
            th,
            caps,
            cap699_reasons=cap699_rsn,
            cap779_reasons=cap779_rsn,
            st_cap=st_cap_hit,
        )
        if valid_bars[idx_i] and np.isfinite(sc_o) and p02_hr_c:
            sc_o = round(min(float(sc_o), p02_cap_o), 2)
            if g_o in ("S", "A"):
                g_o = "B" if sc_o >= th["B"] else ("C" if sc_o >= th["C"] else "D")
        ortho_scores.append(sc_o)
        ortho_grades.append(g_o)

        sc_o_in = float(ortho_inner_raw[idx_i])
        if valid_bars[idx_i] and np.isfinite(sc_o_in):
            if st_cap_hit:
                sc_o_in = min(sc_o_in, float(caps.get("st", 49.9)))
            if cap649_rsn or p02_hr_c:
                sc_o_in = min(sc_o_in, p02_cap_o)
            if cap699_rsn:
                sc_o_in = min(sc_o_in, float(caps.get("dead_fish", 69.9)))
            if cap779_rsn:
                sc_o_in = min(sc_o_in, float(caps.get("no_s", 77.9)))
            ortho_inner_scores.append(round(float(np.clip(sc_o_in, 0.0, 100.0)), 2))
        else:
            ortho_inner_scores.append(np.nan)

        if v5_enabled and valid_bars[idx_i] and np.isfinite(sc_fin):
            dip_v = float(ml_df.at[c, "days_in_pool"]) if ("days_in_pool" in ml_df.columns and pd.notna(ml_df.at[c, "days_in_pool"])) else 0.0
            ml_st_v = str(ml_df.at[c, "mainline_state"])
            rs_s_v = float(rs_in_sec.at[c]) if pd.notna(rs_in_sec.at[c]) else np.nan
            ws_v = int(pf_df.at[c, "f02_wave_stage"]) if ("f02_wave_stage" in pf_df.columns and pd.notna(pf_df.at[c, "f02_wave_stage"])) else 0
            f19_lg = bool((dip_v > 25.0 or ml_st_v == "BROKEN_EXIT") and ws_v <= 1 and np.isfinite(rs_s_v) and rs_s_v < 0.40)
            f14_hit = bool(pf_df.at[c, "f14_macd_bot_div"]) if ("f14_macd_bot_div" in pf_df.columns and pd.notna(pf_df.at[c, "f14_macd_bot_div"])) else False
            if f14_hit:
                dna_t_c = float(pf_df.at[c, "dna_r3_tox"]) if ("dna_r3_tox" in pf_df.columns and pd.notna(pf_df.at[c, "dna_r3_tox"])) else np.nan
                if yg_hit or p02_hr_c or (np.isfinite(dna_t_c) and dna_t_c >= 0.90):
                    f14_hit = False
            row_f = {
                "v5_base": sc_fin,
                "inner_base": float(inner_raw[idx_i]) if np.isfinite(inner_raw[idx_i]) else sc_fin,
                "above_lt": above_lt_i,
                "dim_ywl_trend": ywl_now_v,
                "zhaban_3d": bool(pf_df.at[c, "zhaban_3d"]) if ("zhaban_3d" in pf_df.columns and pd.notna(pf_df.at[c, "zhaban_3d"])) else False,
                "turn_1d_frac": t1d_v,
                "f07_stop_sweet_v61": bool(pf_df.at[c, "f07_stop_sweet_v61"]) if ("f07_stop_sweet_v61" in pf_df.columns and pd.notna(pf_df.at[c, "f07_stop_sweet_v61"])) else False,
                "f04_break_qual_v61": bool(pf_df.at[c, "f04_break_qual_v61"]) if ("f04_break_qual_v61" in pf_df.columns and pd.notna(pf_df.at[c, "f04_break_qual_v61"])) else False,
                "support_flip_hold": bool(pf_df.at[c, "support_flip_hold"]) if ("support_flip_hold" in pf_df.columns and pd.notna(pf_df.at[c, "support_flip_hold"])) else False,
                "f02_wave_stage": ws_v,
                "f02_wave_gain_pct": pf_df.at[c, "f02_wave_gain_pct"] if "f02_wave_gain_pct" in pf_df.columns else np.nan,
                "f04_break_quality": pf_df.at[c, "f04_break_quality"] if "f04_break_quality" in pf_df.columns else np.nan,
                "f05_overhang_turn": pf_df.at[c, "f05_overhang_turn"] if "f05_overhang_turn" in pf_df.columns else np.nan,
                "f06_ignite_dist_mid": pf_df.at[c, "f06_ignite_dist_mid"] if "f06_ignite_dist_mid" in pf_df.columns else np.nan,
                "f06_ignite_hold_open": pf_df.at[c, "f06_ignite_hold_open"] if "f06_ignite_hold_open" in pf_df.columns else -1,
                "f07_room_to_nh": pf_df.at[c, "f07_room_to_nh"] if "f07_room_to_nh" in pf_df.columns else np.nan,
                "f07_stop_sweet": bool(pf_df.at[c, "f07_stop_sweet"]) if ("f07_stop_sweet" in pf_df.columns and pd.notna(pf_df.at[c, "f07_stop_sweet"])) else False,
                "f09_breath_ratio": pf_df.at[c, "f09_breath_ratio"] if "f09_breath_ratio" in pf_df.columns else np.nan,
                "f10_down_clv_10d": pf_df.at[c, "f10_down_clv_10d"] if "f10_down_clv_10d" in pf_df.columns else np.nan,
                "f11_bear_exhaust": pf_df.at[c, "f11_bear_exhaust"] if "f11_bear_exhaust" in pf_df.columns else np.nan,
                "f15_macd_top_div_3d": bool(pf_df.at[c, "f15_macd_top_div_3d"]) if ("f15_macd_top_div_3d" in pf_df.columns and pd.notna(pf_df.at[c, "f15_macd_top_div_3d"])) else False,
                "f16_dn_vol_dump": bool(pf_df.at[c, "f16_dn_vol_dump"]) if ("f16_dn_vol_dump" in pf_df.columns and pd.notna(pf_df.at[c, "f16_dn_vol_dump"])) else False,
                "f17_34_yin_locked_3d": is_f17_3d,
                "f18_sec_beat_resilience": pf_df.at[c, "f18_sec_beat_resilience"] if "f18_sec_beat_resilience" in pf_df.columns else np.nan,
                "f19_late_laggard": f19_lg,
                "f20_yaogu_ashar": bool(pf_df.at[c, "f20_yaogu_ashar"]) if ("f20_yaogu_ashar" in pf_df.columns and pd.notna(pf_df.at[c, "f20_yaogu_ashar"])) else False,
                "mcap_tier": int(pf_df.at[c, "mcap_tier"]) if ("mcap_tier" in pf_df.columns and pd.notna(pf_df.at[c, "mcap_tier"])) else MCAP_TIER_SMALL,
                "ml_is_sa": str(ml_df.at[c, "mainline_grade"]) in ("S", "A"),
                "is_dead_fish": is_df,
                "is_centipede": is_cent,
                "is_s1_top_bear_3d": is_s1_3d,
                "broken_cap": brk,
                "is_st": st_cap_hit,
                "any_cap649_v3": (m2b or m3a or f4c or sr3b or low_d),
                "not_doubled_60d": nd60,
                "ret_20d": pf_df.at[c, "ret_20d"] if "ret_20d" in pf_df.columns else np.nan,
                "rs_in_sec_rank": rs_s_v,
                "p02_s1_cool_20d": p02_s1_c,
                "p02_s2_cool_10d": p02_s2_c,
                "p02_s4_double_top_yin": p02_s4_c,
                "p02_hard_red": p02_hr_c,
            }
            v5_res = compute_v5_row_scores(row_f, cfg)
            v5_sec_scores.append(v5_res["score_in_sector_v5"])
            v5_sec_pinch.append(v5_res["sector_pinch"])
            v5_sec_tags.append(v5_res["sector_tags"])
            v5_strat_scores.append(v5_res["strat_scores"])
            v5_strat_tags.append(v5_res["strat_tags"])
            v5_quick_tags_col.append(v5_res["v5_quick_tags"])
            v5_f14_left_col.append(bool(f14_hit and (not st_flag)))
        else:
            v5_sec_scores.append(np.nan)
            v5_sec_pinch.append("")
            v5_sec_tags.append([])
            v5_strat_scores.append({})
            v5_strat_tags.append({})
            v5_quick_tags_col.append([])
            v5_f14_left_col.append(False)

    out["score"] = final_scores
    out["score_in_sector"] = np.round(inner_raw, 2)
    out["q_quality"] = q_scores
    out["grade"] = grades_col
    out["grade_reason"] = reasons_col
    out["pos_tag"] = pos_tags
    out["action_tag"] = action_tags
    out["risk_flags"] = risk_flags_col
    out["zg_flags"] = zg_flags_col
    out["bias_w"] = pd.to_numeric(pf_df["bias_w"], errors="coerce").round(2)
    out["atr20_pct"] = pd.to_numeric(pf_df["atr20_pct"], errors="coerce").round(2)
    out["centipede_score"] = pd.to_numeric(pf_df["centipede_score"], errors="coerce").fillna(0).astype(int)
    out["turn_10d"] = pd.to_numeric(pf_df["turn_10d"], errors="coerce").round(2)
    out["llv60_ratio"] = pd.to_numeric(pf_df["llv60_ratio"], errors="coerce").round(2)
    out["is_dead_fish"] = pf_df["is_dead_fish"].fillna(False).astype(bool)
    out["is_centipede"] = pf_df["is_centipede"].fillna(False).astype(bool)
    out["is_st"] = is_st_col
    # v5 只加不改名扩展字段
    out["wave_stage"] = pd.to_numeric(pf_df["f02_wave_stage"], errors="coerce").fillna(0).astype(int) if "f02_wave_stage" in pf_df.columns else 0
    out["mcap_tier"] = pd.to_numeric(pf_df["mcap_tier"], errors="coerce").fillna(0).astype(int) if "mcap_tier" in pf_df.columns else 0
    out["mcap_yi"] = pd.to_numeric(pf_df["mcap_yi"], errors="coerce").round(1) if "mcap_yi" in pf_df.columns else np.nan
    out["f17_yin34_locked_3d"] = pf_df["f17_34_yin_locked_3d"].fillna(False).astype(bool) if "f17_34_yin_locked_3d" in pf_df.columns else False
    out["f14_left_signal"] = v5_f14_left_col
    out["score_in_sector_v5"] = v5_sec_scores
    out["sector_pinch"] = v5_sec_pinch
    out["sector_tags"] = v5_sec_tags
    out["strat_scores"] = v5_strat_scores
    out["strat_tags"] = v5_strat_tags
    out["v5_quick_tags"] = v5_quick_tags_col
    # v6 只加不改名扩展字段（精纯池软封顶 + 出货五式冷却锁 + 6 项人眼图形徽章）
    out["score_clean_v6"] = v6_clean_scores
    out["grade_clean_v6"] = v6_clean_grades
    # ortho_v7 影子通道字段（只加不改名，绝不污染现网 score/grade/rank/strat_scores）
    out["dim_ywl_bull_gated"] = (
        pd.to_numeric(pf_df["dim_ywl_bull_gated"], errors="coerce").round(2)
        if "dim_ywl_bull_gated" in pf_df.columns
        else np.nan
    )
    out["dim_amv_cs_ols20_mcap"] = (
        pd.to_numeric(pf_df["dim_amv_cs_ols20_mcap"], errors="coerce").round(2)
        if "dim_amv_cs_ols20_mcap" in pf_df.columns
        else np.nan
    )
    out["dim_calm_v7_mcap"] = (
        pd.to_numeric(pf_df["dim_calm_v7_mcap"], errors="coerce").round(2)
        if "dim_calm_v7_mcap" in pf_df.columns
        else np.nan
    )
    out["score_ortho_v7_inner"] = ortho_inner_scores
    out["score_ortho_v7"] = ortho_scores
    out["grade_ortho_v7"] = ortho_grades
    out["p02_s1_cool_20d"] = pf_df["p02_s1_cool_20d"].fillna(False).astype(bool) if "p02_s1_cool_20d" in pf_df.columns else False
    out["p02_days_since_s1"] = pd.to_numeric(pf_df["p02_days_since_s1"], errors="coerce").fillna(-1).astype(int) if "p02_days_since_s1" in pf_df.columns else -1
    out["p02_s1_cool_rem"] = pd.to_numeric(pf_df["p02_s1_cool_rem"], errors="coerce").fillna(0).astype(int) if "p02_s1_cool_rem" in pf_df.columns else 0
    out["p02_s1_trigger_date"] = pf_df["p02_s1_trigger_date"].fillna("").astype(str) if "p02_s1_trigger_date" in pf_df.columns else ""
    out["p02_s2_subpeak_yin"] = pf_df["p02_s2_subpeak_yin"].fillna(False).astype(bool) if "p02_s2_subpeak_yin" in pf_df.columns else False
    out["p02_s2_cool_10d"] = pf_df["p02_s2_cool_10d"].fillna(False).astype(bool) if "p02_s2_cool_10d" in pf_df.columns else False
    out["p02_s3_step_down"] = pf_df["p02_s3_step_down"].fillna(False).astype(bool) if "p02_s3_step_down" in pf_df.columns else False
    out["p02_s4_double_top_yin"] = pf_df["p02_s4_double_top_yin"].fillna(False).astype(bool) if "p02_s4_double_top_yin" in pf_df.columns else False
    out["p02_s5_top_green_fat"] = pf_df["p02_s5_top_green_fat"].fillna(False).astype(bool) if "p02_s5_top_green_fat" in pf_df.columns else False
    out["p02_hard_red"] = pf_df["p02_hard_red"].fillna(False).astype(bool) if "p02_hard_red" in pf_df.columns else False
    out["p03_has_down_keyk_20d"] = pf_df["p03_has_down_keyk_20d"].fillna(False).astype(bool) if "p03_has_down_keyk_20d" in pf_df.columns else False
    out["p03_pit_rim_hold"] = pf_df["p03_pit_rim_hold"].fillna(False).astype(bool) if "p03_pit_rim_hold" in pf_df.columns else False
    out["p04_smoothness"] = pd.to_numeric(pf_df["p04_smoothness"], errors="coerce").round(1) if "p04_smoothness" in pf_df.columns else np.nan
    out["p05_b1_peak_shrink_doji"] = pd.to_numeric(pf_df["p05_b1_peak_shrink_doji"], errors="coerce").round(1) if "p05_b1_peak_shrink_doji" in pf_df.columns else np.nan
    out["p05_shrink_ratio"] = pd.to_numeric(pf_df["p05_shrink_ratio"], errors="coerce").round(3) if "p05_shrink_ratio" in pf_df.columns else np.nan
    out["p13_brick_pattern_type"] = pd.to_numeric(pf_df["p13_brick_pattern_type"], errors="coerce").fillna(0).astype(int) if "p13_brick_pattern_type" in pf_df.columns else 0
    out["p14_brick_health"] = pd.to_numeric(pf_df["p14_brick_health"], errors="coerce").round(1) if "p14_brick_health" in pf_df.columns else np.nan
    out["p15_needle_slope_wash"] = pd.to_numeric(pf_df["p15_needle_slope_wash"], errors="coerce").round(1) if "p15_needle_slope_wash" in pf_df.columns else np.nan
    # Stock-DNA R3 附加只读列（绝不改动 score / grade / rank / score_clean_v6 / score_in_sector_v5 / pos_tag / action_tag）
    out["dna_r3_tox"] = pd.to_numeric(pf_df["dna_r3_tox"], errors="coerce").round(4) if "dna_r3_tox" in pf_df.columns else np.nan
    out["dna_r1_pct"] = pd.to_numeric(pf_df["dna_r1_pct"], errors="coerce").round(4) if "dna_r1_pct" in pf_df.columns else np.nan
    out["dna_r2_pct"] = pd.to_numeric(pf_df["dna_r2_pct"], errors="coerce").round(4) if "dna_r2_pct" in pf_df.columns else np.nan
    out["dna_r3_score"] = pd.to_numeric(pf_df["dna_r3_score"], errors="coerce").round(1) if "dna_r3_score" in pf_df.columns else np.nan
    out["dna_badge"] = pf_df["dna_badge"].fillna("").astype(str) if "dna_badge" in pf_df.columns else ""
    out["sec_vol_pct"] = pd.to_numeric(pf_df["sec_vol_pct"], errors="coerce").round(4) if "sec_vol_pct" in pf_df.columns else np.nan
    out["sec_vol_badge"] = pf_df["sec_vol_badge"].fillna("").astype(str) if "sec_vol_badge" in pf_df.columns else ""
    out["dna_idio_akill_120"] = pd.to_numeric(pf_df["dna_idio_akill_120"], errors="coerce").fillna(0).astype(int) if "dna_idio_akill_120" in pf_df.columns else 0
    out["dna_victim_akill_120"] = pd.to_numeric(pf_df["dna_victim_akill_120"], errors="coerce").fillna(0).astype(int) if "dna_victim_akill_120" in pf_df.columns else 0
    out["dna_idio_fbrk_250"] = pd.to_numeric(pf_df["dna_idio_fbrk_250"], errors="coerce").fillna(0).astype(int) if "dna_idio_fbrk_250" in pf_df.columns else 0
    out["dna_drift_alarm"] = pf_df["dna_drift_alarm"].fillna(False).astype(bool) if "dna_drift_alarm" in pf_df.columns else False
    out["dna_ver"] = pf_df["dna_ver"].fillna("r3_v1").astype(str) if "dna_ver" in pf_df.columns else "r3_v1"
    for k in dim_order:
        out["dim_" + k] = dims_raw[k].round(2)
    out["mainline_grade"] = ml_df["mainline_grade"]
    out["mainline_state"] = ml_df["mainline_state"]
    out["mainline_label"] = ml_df["mainline_label"]
    out["best_ml_code"] = ml_df["best_ml_code"]
    out["stock_role"] = ml_df["role_label"]
    out["n_dims"] = n_dims_arr
    # v6.1 2026-12-15 只加不改名扩展字段（250日压制/CYQ/顶底互换/A股红线/v3概念明细）
    out["close_raw"] = pd.to_numeric(pf_df["close_raw"], errors="coerce").round(3) if "close_raw" in pf_df.columns else np.nan
    out["amt_5d_wan"] = pd.to_numeric(pf_df["amt_5d_wan"], errors="coerce").round(1) if "amt_5d_wan" in pf_df.columns else np.nan
    out["is_limit_down"] = pf_df["is_limit_down"].fillna(False).astype(bool) if "is_limit_down" in pf_df.columns else False
    out["above_lt"] = (
        (pd.to_numeric(pf_df["close"], errors="coerce") >= pd.to_numeric(pf_df["lt_t1"], errors="coerce"))
        .fillna(False).astype(bool)
    )
    out["cyq_winner"] = pd.to_numeric(pf_df["cyq_winner"], errors="coerce").round(4) if "cyq_winner" in pf_df.columns else np.nan
    out["cyq_poc"] = pd.to_numeric(pf_df["cyq_poc"], errors="coerce").round(2) if "cyq_poc" in pf_df.columns else np.nan
    out["cyq_overhang_15"] = pd.to_numeric(pf_df["cyq_overhang_15"], errors="coerce").round(4) if "cyq_overhang_15" in pf_df.columns else np.nan
    out["sr250_d_overhead"] = pd.to_numeric(pf_df["sr250_d_overhead"], errors="coerce").round(4) if "sr250_d_overhead" in pf_df.columns else np.nan
    out["sr250_overhead_src"] = pf_df["sr250_overhead_src"].fillna("").astype(str) if "sr250_overhead_src" in pf_df.columns else ""
    out["support_flip_hold"] = pf_df["support_flip_hold"].fillna(False).astype(bool) if "support_flip_hold" in pf_df.columns else False
    out["flipped_support"] = pd.to_numeric(pf_df["flipped_support"], errors="coerce").round(2) if "flipped_support" in pf_df.columns else np.nan
    out["f07_stop_sweet_v61"] = pf_df["f07_stop_sweet_v61"].fillna(False).astype(bool) if "f07_stop_sweet_v61" in pf_df.columns else False
    out["f04_break_qual_v61"] = pf_df["f04_break_qual_v61"].fillna(False).astype(bool) if "f04_break_qual_v61" in pf_df.columns else False
    out["broken_primary"] = ml_df["broken_primary"].astype(bool) if "broken_primary" in ml_df.columns else False
    out["broken_concept_soft"] = ml_df["broken_concept_soft"].astype(bool) if "broken_concept_soft" in ml_df.columns else False
    out["broken_c_names"] = ml_df["broken_c_names"] if "broken_c_names" in ml_df.columns else [[] for _ in range(len(out))]
    out["mainline_ver"] = ml_df["mainline_ver"].astype(str) if "mainline_ver" in ml_df.columns else "v3"
    out["left_side_high_score"] = left_side_high_col
    out["advisory_flags"] = advisory_flags_col
    out = out.reset_index()

    scored = out[out["score"].notna()].copy()
    # 2026-12-15 复合单调排名：(等级序 S>A>B>C>D, 综合分, 内生分) 打破同分扎堆并杜绝等级倒挂
    _g_ord_map = {"S": 4, "A": 3, "B": 2, "C": 1, "D": 0}
    scored["_g_ord"] = scored["grade"].map(_g_ord_map).fillna(-1).astype(int)
    scored["_in_sc"] = pd.to_numeric(scored["score_in_sector"], errors="coerce").fillna(-1.0)
    scored = scored.sort_values(
        ["_g_ord", "score", "_in_sc", "code6"],
        ascending=[False, False, False, True],
    )
    scored["rank"] = np.arange(1, len(scored) + 1, dtype=int)
    inner_rank = scored["score_in_sector"].groupby(scored["sector_code"]).rank(ascending=False, method="min")
    scored["rank_in_sector"] = inner_rank.where(scored["score_in_sector"].notna()).astype("Int64")
    inner_rank_v5 = scored["score_in_sector_v5"].groupby(scored["sector_code"]).rank(ascending=False, method="min")
    scored["rank_in_sector_v5"] = inner_rank_v5.where(scored["score_in_sector_v5"].notna()).astype("Int64")
    out = out.merge(scored[["code6", "rank", "rank_in_sector", "rank_in_sector_v5"]], on="code6", how="left")
    out = out.sort_values(
        ["rank", "score_in_sector", "code6"],
        ascending=[True, False, True],
        na_position="last",
    ).reset_index(drop=True)

    cov = {
        "universe": int(len(out)),
        "scored": int(out["score"].notna().sum()),
        "dims": {k: int(out["dim_" + k].notna().sum()) for k in dim_order},
        "caps": cap_counts,
        "action_tags": int((out["action_tag"] != "").sum()),
        "reweight": {
            "mode": "neutral_fill_50",
            "stocks_with_missing_dim": int((out["n_dims"] < len(dim_order)).sum()),
            "by_n_dims": {str(k): int(v) for k, v in out["n_dims"].value_counts().sort_index().items()},
            "missing_dim_counts": {k: int(out["dim_" + k].isna().sum()) for k in dim_order},
        },
    }
    dist: Dict[str, float] = {}
    s_ser = out["score"].dropna()
    if len(s_ser):
        for q in (10, 25, 50, 75, 90):
            dist["p%d" % q] = round(float(np.percentile(s_ser, q)), 2)
        dist["min"] = round(float(s_ser.min()), 2)
        dist["max"] = round(float(s_ser.max()), 2)
        dist["mean"] = round(float(s_ser.mean()), 2)
    grades = {k: int(v) for k, v in out["grade"].value_counts().items()} if out["grade"].notna().any() else {}
    pos_dist = {k: int(v) for k, v in out["pos_tag"].value_counts().items() if k}

    pinch_dist = {k: int(v) for k, v in out["sector_pinch"].value_counts().items() if k}
    wave_dist = {str(k): int(v) for k, v in out["wave_stage"].value_counts().sort_index().items()}
    v6_badges_cfg = v6_cfg.get("badges") or DEFAULT_CONFIG["v6"]["badges"]
    p13_dist = {str(k): int(v) for k, v in out["p13_brick_pattern_type"].value_counts().sort_index().items() if int(k) > 0}
    generated_at_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    dna_payload = pf_meta.get("dna_payload") or {}
    dna_ver = str(dna_payload.get("ver") or "r3_v1")
    dna_events = dna_payload.get("events") or {}
    dna_mkt_ctx = dna_payload.get("mkt_ctx") or {
        "dates": [],
        "mkt_ret1": [],
        "mkt_ret5": [],
        "mkt_gb": [],
        "mkt_fade_share": [],
        "mkt_fy_share": [],
    }
    dna_tox_s = out["dna_r3_tox"].fillna(-1.0)
    dna_meta_summary = {
        "ver": dna_ver,
        "n_valid": int(out["dna_r3_tox"].notna().sum()),
        "high_risk_ge90": int((dna_tox_s >= 0.90).sum()),
        "warn_80_90": int(((dna_tox_s >= 0.80) & (dna_tox_s < 0.90)).sum()),
        "high_vol_sec_ge80": int((out["sec_vol_pct"].fillna(-1.0) >= 0.80).sum()),
        "drift_alarm_count": int(out["dna_drift_alarm"].sum()),
        "events_stocks": int(len(dna_events)),
    }
    if dna_events_out is not None:
        dna_events_out.clear()
        dna_events_out.update({
            "meta": {
                "asof": asof,
                "generated_at": generated_at_str,
                "ver": dna_ver,
                "n_stocks": int(len(out)),
            },
            "mkt_ctx": dna_mkt_ctx,
            "events": dna_events,
        })

    return {
        "meta": {
            "version": int(cfg.get("version", 6)),
            "profile": str(cfg.get("profile", "strict")),
            "generated_at": generated_at_str,
            "asof": asof,
            "caliber": (
                "v6板块P02排雷+精纯池软封顶+6项完美图形徽章：继承v5四维正交底座与6战法骨架（P02不进is_ox、不动旧5战法排位）；"
                "板块核心分叠加P02 S1 20日冷却锁与双头巨量阴(扣20封顶<=44.9)；精纯池默认对P02软封顶64.9(不硬拦)；"
                "350日预拉精确现算P03/P04/P05/P13/P14/P15大白话徽章"
            ),
            "weights": cfg["weights"],
            "grade_cutoffs": [th["S"], th["A"], th["B"], th["C"]],
            "grade_labels": cfg.get("grade_labels") or ["S", "A", "B", "C", "D"],
            "coverage": cov,
            "distribution": dist,
            "grades": grades,
            "pos_tags": pos_dist,
            "v5": {
                "enabled": v5_enabled,
                "spec_version": str(v5_cfg.get("spec_version", "v5.0-frozen-IS-rev2")),
                "new5_clean_use_base_only": bool(v5_cfg.get("new5_clean_use_base_only", True)),
                "trap_mode": trap_mode,
                "f17_locked_3d": int(cap_counts["yin34_3d"]),
                "yin34_broad_3d": int(cap_counts["yin34_broad_3d"]),
                "f14_left_count": int(out["f14_left_signal"].sum()),
                "sector_pinch_counts": pinch_dist,
                "wave_stage_counts": wave_dist,
            },
            "v6": {
                "enabled": v6_enabled,
                "spec_version": str(v6_cfg.get("spec_version", "v6.0-frozen-IS-p2")),
                "kline_lookback_days": int(v6_cfg.get("kline_lookback_days", KLINE_LOOKBACK_DAYS)),
                "sector_p02_enabled": bool(v6_cfg.get("sector_p02_enabled", True)),
                "old5_p02_soft_cap_enabled": bool(v6_cfg.get("old5_p02_soft_cap_enabled", False)),
                "new5_p02_soft_cap_enabled": bool(v6_cfg.get("new5_p02_soft_cap_enabled", True)),
                "new5_p02_soft_cap": v6_new5_cap_val,
                "p14_in_score": bool(v6_cfg.get("p14_in_score", False)),
                "p16_in_sector_core": bool(v6_cfg.get("p16_in_sector_core", False)),
                "p02_s1_cool_20d_count": int(out["p02_s1_cool_20d"].sum()),
                "p02_s2_cool_10d_count": int(out["p02_s2_cool_10d"].sum()),
                "p02_s3_count": int(out["p02_s3_step_down"].sum()),
                "p02_s4_count": int(out["p02_s4_double_top_yin"].sum()),
                "p02_hard_red_count": int(out["p02_hard_red"].sum()),
                "p02_s5_count": int(out["p02_s5_top_green_fat"].sum()),
                "new5_soft_capped_count": int(v6_new5_capped_cnt),
                "p03_pit_hold_count": int(out["p03_pit_rim_hold"].sum()),
                "p03_down_keyk_count": int(out["p03_has_down_keyk_20d"].sum()),
                "p04_smooth_ge65_count": int((out["p04_smoothness"].fillna(-1.0) >= float(v6_badges_cfg.get("p04_min", 65.0))).sum()),
                "p05_doji_ge70_count": int((out["p05_b1_peak_shrink_doji"].fillna(-1.0) >= float(v6_badges_cfg.get("p05_min", 70.0))).sum()),
                "p13_type_counts": p13_dist,
                "p14_health_ge70_count": int((out["p14_brick_health"].fillna(-1.0) >= 70.0).sum()),
                "p14_health_ge80_count": int((out["p14_brick_health"].fillna(-1.0) >= float(v6_badges_cfg.get("p14_min", 80.0))).sum()),
                "p15_needle_ge65_count": int((out["p15_needle_slope_wash"].fillna(-1.0) >= float(v6_badges_cfg.get("p15_min", 65.0))).sum()),
                "centipede_pstd_10cm": float(zg_cfg.get("centipede_pstd_10cm", 2.0)),
                "centipede_pstd_20cm": float(zg_cfg.get("centipede_pstd_20cm", 3.2)),
                "ortho_v7": {
                    "enabled": bool(ortho_cfg.get("enabled", True)),
                    "shadow_only": bool(ortho_cfg.get("shadow_only", True)),
                    "spec_version": str(ortho_cfg.get("spec_version", "ortho-v7-mcap-k1-20-40-40")),
                    "n_scored": int(out["score_ortho_v7"].notna().sum()),
                    "n_amv_cs_ols20_mcap": int(pf_meta.get("n_amv_cs_ols20_mcap", 0)),
                    "grades": (
                        {k: int(v) for k, v in out["grade_ortho_v7"].value_counts().items()}
                        if out["grade_ortho_v7"].notna().any()
                        else {}
                    ),
                },
            },
            "dna": dna_meta_summary,
            "sources": {
                "mainline": "%s（asof=%s，大盘AMV=%s）"
                            % (
                                "data/panel/amv_mainline_v3_latest.json" if str(ml_meta.get("ver") or "v3") == "v3" else "data/panel/amv_mainline_latest.json",
                                ml_meta.get("asof"),
                                ml_meta.get("amv_regime"),
                            ),
                "ywl_trend": "track_pool.db + app/lib/indicators.py::yellow_white_lines（K线至 %s）"
                             % pf_meta.get("kline_last"),
                "amv_health": "amv_board.db::stock_amv（IS冻结OLS去偏残差，覆盖 %d 只；stock_flow 0%% 影子期）"
                              % pf_meta.get("n_amv_health", 0),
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
    ap.add_argument("--data-dir", default=None, help="数据目录（默认 PANEL_V2_DATA_DIR 或 <WS>/data）")
    ap.add_argument("--panel-dir", default=None, help="面板产物目录（默认 <data-dir>/panel）")
    ap.add_argument("--asof", "--date", dest="asof", default=None, help="目标交易日 YYYY-MM-DD 或 YYYYMMDD")
    ap.add_argument("--limit", type=int, default=0, help="只算前 N 只（联调用；0=全沪深 A）")
    ap.add_argument("--out", default=None, help="产物目录（默认 <data-dir>/panel_v2/score）")
    ap.add_argument("--config", default=str(CONFIG_PATH))
    ap.add_argument("--calibrate", action="store_true", help="兼容保留参数（沿用动态阈值）")
    ap.add_argument("--refresh-val", action="store_true", help="兼容保留参数（已停用外部估值爬取）")
    ap.add_argument("--no-write", action="store_true", help="只算不落盘（联调）")
    args = ap.parse_args()

    configure_paths(
        data_dir=Path(args.data_dir) if args.data_dir else None,
        panel_dir=Path(args.panel_dir) if args.panel_dir else None,
        asof=args.asof,
    )
    cfg = load_config(Path(args.config))
    out_dir = Path(args.out).expanduser().resolve() if args.out else (DATA_DIR / "panel_v2" / "score")
    t_all = time.time()

    uni = load_universe()
    if args.limit:
        uni = uni.head(args.limit).copy()
    log("股票池 %d 只沪深A（二级行业 %d 个）" % (len(uni), uni["sector_code"].nunique()))

    dna_events_doc: Dict[str, Any] = {}
    payload = compose(uni, cfg, dna_events_out=dna_events_doc)
    meta = payload["meta"]

    print("\n=== 分位数分布（总分 v3）===")
    for k, v in meta["distribution"].items():
        print("  %-5s %s" % (k, v))
    print("\n=== 覆盖率与硬红灯 ===")
    cov = meta["coverage"]
    print("  股票池 %d · 有总分 %d（%.1f%%）· 可行动角标 %d"
          % (cov["universe"], cov["scored"], 100.0 * cov["scored"] / max(1, cov["universe"]), cov["action_tags"]))
    for k, v in cov["dims"].items():
        print("  维度 %-10s %5d（%.1f%%）" % (k, v, 100.0 * v / max(1, cov["universe"])))
    print("  硬红灯触发：%s" % cov["caps"])
    if meta["grades"]:
        print("  评级分布：%s" % meta["grades"])
    if meta["pos_tags"]:
        print("  位置标签：%s" % meta["pos_tags"])

    if meta.get("dna"):
        print("  DNA R3 摘要：%s" % meta["dna"])

    if not args.no_write:
        txt = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        _write_atomic(out_dir / "latest.json", txt)
        _write_atomic(out_dir / "runs" / ("score_%s.json" % meta["asof"]), txt)
        if dna_events_doc:
            dna_txt = json.dumps(dna_events_doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            _write_atomic(out_dir / "dna_events_latest.json", dna_txt)
        log("产物：%s" % (out_dir / "latest.json"))
    log("总耗时 %.1fs" % (time.time() - t_all))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
