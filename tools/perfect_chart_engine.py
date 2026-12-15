# -*- coding: utf-8 -*-
"""
perfect_chart_engine.py — 纯量价「完美图」多策略识别与初筛主引擎（公开便携版）

职责:
  1. 盘后全市场纯量价完美图快照生产者：只读加载本地 SQLite `track_pool.db`
     （自动兼容含 `factor` 前复权主库与便携 `build_kline.py` 库）最新交易日沪深 A 股日线
     （>= 125 交易日），经 `tools/perfect_chart/features.py` 提取 16 通道 × 60 日因果序列与
     48 维 Zg 几何特征，调用 `tools/perfect_chart/model.py` 双塔多原型纯 NumPy 模型
     （本地 CPU < 5s 批量推理，零 torch / 零 lightgbm），原子写入
     `data/panel_v2/perfect_chart/latest.json` 与 `runs/perfect_<asof>.json`。
  2. 选股初筛命令行工具（`--screen`）：支持按策略尺子（B1 / B2 / B3 / BRICK / NEEDLE /
     RESONANCE / ALL）、分数阈值、指定候选池（`--codes`）快速初筛，并可导出通达信 `.blk`。

设计初心:
  - 与个股多维打分（`tools/stock_score_engine.py`）完全解耦：本引擎 100% 纯量价筛选。
  - 红线 1（完美图 ≠ 必涨）：输出纯量价结构保真度评分与历史金标孪生，不预测未来收益。
  - 红线 2（分策略多把尺子）：5 套独立策略尺子 + 独立共振层。
  - 红线 3（缩放量相对上一交易日）：核心量比字段 `r_vol_1d = V[t] / V[t-1]`，零 5 日均量比率。
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("OMP_NUM_THREADS", "1")

if os.name == "nt":
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000)
    except Exception:
        pass

import numpy as np
import pandas as pd

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.perfect_chart.features import (  # noqa: E402
    MACRO_WARMUP_DAYS,
    STRATEGIES,
    align_market_close_causal,
    compute_zg_series,
    extract_window_and_geo,
    extract_window_geo_macro,
    load_all_a_close_map,
)
from tools.perfect_chart.model import (  # noqa: E402
    PerfectChartModelBundle,
    score_to_grade,
)

DEFAULT_WS = Path(
    os.environ.get("PANEL_V2_WS") or os.environ.get("DSH_WORKSPACE") or ROOT.parent.parent
).expanduser().resolve()
DEFAULT_DATA_DIR = (
    Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_DATA_DIR")
    else (DEFAULT_WS / "data")
)
DEFAULT_OUT_DIR = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (DEFAULT_DATA_DIR / "panel_v2")
) / "perfect_chart"
DEFAULT_CONFIG_PATH = ROOT / "tools" / "perfect_chart" / "config.json"
DEFAULT_MODEL_DIR = ROOT / "tools" / "perfect_chart" / "model_v1"


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_stock_names(data_dir: Path) -> Dict[str, str]:
    path = Path(data_dir) / "stock_names.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(raw, dict) and "names" in raw and isinstance(raw["names"], dict):
        return dict(raw["names"])
    return dict(raw) if isinstance(raw, dict) else {}


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def _fmt_date(ymd8: str) -> str:
    s = str(ymd8).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return s


def _ts_code_of(code6: str) -> str:
    c = str(code6 or "").strip().upper()
    if "." in c:
        return c
    if len(c) == 6 and c.isdigit():
        return f"{c}.{'SH' if c.startswith(('60', '68')) else 'SZ'}"
    return c


def _price_decimals(ts_code: str) -> int:
    c6 = str(ts_code or "").split(".")[0]
    return 3 if c6.startswith(("5", "15", "16", "18")) else 2


def _ro_connect(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True, timeout=30.0)


def _latest_kline_date_ro(db_track: Path) -> Optional[str]:
    if not db_track.is_file() or db_track.stat().st_size <= 0:
        return None
    con = _ro_connect(db_track)
    try:
        row = con.execute("SELECT MAX(trade_date) FROM kline").fetchone()
        if not row or not row[0]:
            return None
        d8 = str(row[0]).replace("-", "").strip()[:8]
        return d8 if len(d8) == 8 and d8.isdigit() else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def _load_kline_panel_ro(
    db_track: Path,
    start_ymd: str,
    end_ymd: str,
    codes_ts: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """只读加载日线面板（自动兼容含 factor 前复权主库与便携 build_kline 库 + float_anchor/events）。"""
    if not db_track.is_file() or db_track.stat().st_size <= 0:
        raise FileNotFoundError(f"track_pool.db not found: {db_track}")

    conn = _ro_connect(db_track)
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
        codes_l = list(codes_ts) if codes_ts else []
        if codes_l:
            col_ref = "k.ts_code" if has_factor else "ts_code"
            if len(codes_l) <= 900:
                sql += f" AND {col_ref} IN ({','.join('?' * len(codes_l))})"
                params.extend(codes_l)
            else:
                sql += f" AND {col_ref} IN (SELECT value FROM json_each(?))"
                params.append(json.dumps(codes_l, ensure_ascii=False))
        sql += " ORDER BY 1, 2"
        rows = conn.execute(sql, params).fetchall()

        anchor_map: Dict[str, float] = {}
        if "float_anchor" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(float_anchor)").fetchall()}
            code_col = "ts_code" if "ts_code" in cols else ("code" if "code" in cols else "")
            if code_col and "float_shares" in cols:
                for raw_c, sh in conn.execute(
                    f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0"
                ).fetchall():
                    cs = str(raw_c or "").strip()
                    if cs:
                        anchor_map[_ts_code_of(cs)] = float(sh)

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
                        ks_l, vs_l = tmp_ev.setdefault(_ts_code_of(cs), ([], []))
                        ks_l.append(int(ds))
                        vs_l.append(float(sh))
                    for ts, (ks_l, vs_l) in tmp_ev.items():
                        ev_gb[ts] = (np.asarray(ks_l, dtype=np.int64), np.asarray(vs_l, dtype=np.float64))
    finally:
        conn.close()

    if not rows:
        return pd.DataFrame(
            columns=["ts_code", "trade_date", "open", "high", "low", "close", "close_raw", "vol", "amount", "float_shares", "pit_trusted"]
        )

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
        d_int = pd.to_numeric(
            df["trade_date"].astype(str).str.replace("-", "", regex=False).str.slice(0, 8), errors="coerce"
        ).fillna(0).to_numpy(dtype=np.int64)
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
    df["pit_trusted"] = df["float_shares"].notna() & (df["float_shares"] > 0.0)
    return df.reset_index(drop=True)


def _resolve_model_dir(cfg: Dict[str, Any], explicit: Optional[Path]) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    cfg_rel = str(cfg.get("model_dir") or "").strip()
    if cfg_rel:
        cand_root = (ROOT / cfg_rel).resolve()
        if (cand_root / "calibration_and_twins.json").is_file():
            return cand_root
    if (DEFAULT_MODEL_DIR / "calibration_and_twins.json").is_file():
        return DEFAULT_MODEL_DIR
    if cfg_rel:
        cand_ws = (DEFAULT_WS / cfg_rel).resolve()
        if (cand_ws / "calibration_and_twins.json").is_file():
            return cand_ws
    return DEFAULT_MODEL_DIR


def run_engine(
    asof_date: Optional[str] = None,
    codes_filter: Optional[List[str]] = None,
    config_path: Path = DEFAULT_CONFIG_PATH,
    write_snapshot: bool = True,
    *,
    data_dir: Optional[Path] = None,
    out_dir: Optional[Path] = None,
    model_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    t0 = time.time()
    cfg = load_config(config_path)
    eff_data_dir = Path(data_dir).expanduser().resolve() if data_dir is not None else DEFAULT_DATA_DIR
    if out_dir is not None:
        eff_out_dir = Path(out_dir).expanduser().resolve()
    elif data_dir is not None:
        eff_out_dir = eff_data_dir / "panel_v2" / "perfect_chart"
    else:
        eff_out_dir = DEFAULT_OUT_DIR
    eff_model_dir = _resolve_model_dir(cfg, model_dir)

    stock_names = load_stock_names(eff_data_dir)
    cutoffs = cfg.get("grade_cutoffs", {"S": 85.0, "A": 75.0, "B": 65.0, "C": 50.0})
    top_k_twins = int(cfg.get("twins_top_k", 3))
    min_bars = int(cfg.get("min_trading_days", 125))

    bundle = PerfectChartModelBundle(eff_model_dir)
    use_v2_ctx = bool(bundle.requires_ctx)
    if use_v2_ctx:
        min_bars = max(min_bars, MACRO_WARMUP_DAYS + 5)

    db_track = eff_data_dir / "track_pool.db"
    if asof_date:
        end_ymd = asof_date.replace("-", "").strip()[:8]
    else:
        end_ymd = _latest_kline_date_ro(db_track) or datetime.now().strftime("%Y%m%d")
    end_dt = datetime.strptime(end_ymd, "%Y%m%d")
    lookback_cal_days = 430 if use_v2_ctx else 300
    start_ymd = (end_dt - timedelta(days=lookback_cal_days)).strftime("%Y%m%d")

    ts_codes_arg: Optional[List[str]] = None
    if codes_filter:
        ts_codes_arg = [_ts_code_of(raw_c) for raw_c in codes_filter if str(raw_c or "").strip()]

    df = _load_kline_panel_ro(
        db_track=db_track,
        start_ymd=start_ymd,
        end_ymd=end_ymd,
        codes_ts=ts_codes_arg,
    )
    if df.empty:
        raise RuntimeError(f"track_pool.db returned 0 rows for start={start_ymd}, end={end_ymd}")

    # Filter HS-A stocks & optional ST exclusion
    ts_str = df["ts_code"].astype(str)
    df = df[ts_str.str.match(r"^(00|30|60|68)\d{4}\.(SH|SZ)$")].copy()
    if cfg.get("exclude_st", True):
        st_set = {
            _ts_code_of(k)
            for k, v in stock_names.items()
            if "ST" in str(v).upper()
        }
        df = df[~df["ts_code"].isin(st_set)].copy()

    latest_ymd = str(df["trade_date"].max())
    asof_str = _fmt_date(latest_ymd)

    idx_880008_path = eff_data_dir / "panel_v2" / "thermometer" / "index_880008_series.json"
    all_a_map = load_all_a_close_map(idx_880008_path) if use_v2_ctx else {}
    seqs_list: List[np.ndarray] = []
    geos_list: List[np.ndarray] = []
    macros_list: List[np.ndarray] = []
    stock_metas: List[Dict[str, Any]] = []

    for ts, g in df.groupby("ts_code", sort=False):
        if len(g) < min_bars:
            continue
        if not g["trade_date"].is_monotonic_increasing:
            g = g.sort_values("trade_date", kind="mergesort")
        dts = g["trade_date"].astype(str).to_numpy()
        # Only score stocks that traded on latest_ymd with positive volume (skip suspended/zero-vol stocks)
        if str(dts[-1]) != latest_ymd:
            continue
        v = g["vol"].to_numpy(dtype=np.float64)
        if not np.isfinite(v[-1]) or float(v[-1]) <= 0.0:
            continue
        o = g["open"].to_numpy(dtype=np.float64)
        h = g["high"].to_numpy(dtype=np.float64)
        l = g["low"].to_numpy(dtype=np.float64)
        c = g["close"].to_numpy(dtype=np.float64)
        if use_v2_ctx:
            mkt_c = align_market_close_causal(dts, all_a_map) if all_a_map else None
            ser = compute_zg_series(o, h, l, c, v, dates=dts, mkt_c=mkt_c)
        else:
            ser = compute_zg_series(o, h, l, c, v)
        idx = len(dts) - 1
        if not np.isfinite(ser["yellow"][idx]):
            continue
        if use_v2_ctx:
            seq, geo, macro, meta = extract_window_geo_macro(ser, idx)
            macros_list.append(macro)
        else:
            seq, geo, meta = extract_window_and_geo(ser, idx)
        code6 = str(ts)[:6]

        conf_b1_off = int(meta["confirmed_b1_offset"])
        conf_b1_date = _fmt_date(str(dts[idx - conf_b1_off])) if (conf_b1_off > 0 and idx - conf_b1_off >= 0) else ""
        anc_b2_off = int(meta["anchor_b2_offset"])
        anc_b2_date = _fmt_date(str(dts[idx - anc_b2_off])) if (anc_b2_off > 0 and idx - anc_b2_off >= 0) else ""

        c_raw = float(g["close_raw"].iloc[idx]) if "close_raw" in g.columns else np.nan
        f_sh = float(g["float_shares"].iloc[idx]) if "float_shares" in g.columns else np.nan
        pit_ok = bool(g["pit_trusted"].iloc[idx]) if "pit_trusted" in g.columns else False
        if np.isfinite(c_raw) and c_raw > 0.0 and np.isfinite(f_sh) and f_sh > 0.0 and pit_ok:
            float_mv_yi: Optional[float] = round(float(c_raw * f_sh / 1e8), 2)
            cap_tier = "大盘(>=300亿)" if float_mv_yi >= 300.0 else ("中盘(80-300亿)" if float_mv_yi >= 80.0 else "小盘(<80亿)")
        else:
            float_mv_yi = None
            cap_tier = "未知"

        seqs_list.append(seq)
        geos_list.append(geo)
        stock_metas.append({
            "code6": code6,
            "ts_code": str(ts),
            "name": stock_names.get(code6, code6),
            "asof": asof_str,
            "close": round(float(c[idx]), 2),
            "pct_chg": round(float(ser["day_ret"][idx] * 100.0), 2),
            "r_vol_1d": round(float(ser["r_vol_1d"][idx]), 3),
            "kdj_j": round(float(ser["kdj_j"][idx]), 1),
            "brick": round(float(ser["brick"][idx]), 2),
            "float_mv_yi": float_mv_yi,
            "cap_tier": cap_tier,
            "gates": meta["gates"],
            "brick_sub_style": meta["brick_sub_style"],
            "resonance_tags": meta["resonance_tags"],
            "dirty_flags": meta["dirty_flags"],
            "dims_5d": meta["dims_5d"],
            "confirmed_b1_date": conf_b1_date,
            "anchor_b2_date": anc_b2_date,
        })

    n_scored = len(seqs_list)
    seqs_arr = np.stack(seqs_list, axis=0) if n_scored > 0 else np.zeros((0, 16, 60), dtype=np.float32)
    geos_arr = np.stack(geos_list, axis=0) if n_scored > 0 else np.zeros((0, 48), dtype=np.float32)
    macros_arr = (
        (np.stack(macros_list, axis=0) if n_scored > 0 else np.zeros((0, 22), dtype=np.float32))
        if use_v2_ctx
        else None
    )

    preds = bundle.predict_batch(seqs_arr, geos_arr, ctx=macros_arr, batch_size=512, top_k_twins=top_k_twins)

    rows: List[Dict[str, Any]] = []
    strat_sa_counts = {s: {"S": 0, "A": 0, "active": 0} for s in STRATEGIES}
    resonance_count = 0

    for i in range(n_scored):
        sm = stock_metas[i]
        gates = sm["gates"]
        rulers_out: Dict[str, Dict[str, Any]] = {}
        active_strats: List[str] = []
        best_strat = ""
        best_score = -1.0

        for sname in STRATEGIES:
            is_act = bool(gates[sname])
            raw_s = float(preds[sname]["scores"][i])
            # Enforce strategy structural gate: inactive strategy cannot pose as a high-score hit!
            eff_score = round(raw_s if is_act else min(raw_s * 0.45, 45.0), 1)
            if sname == "B3" and not is_act:
                eff_score = 0.0
            grd = score_to_grade(eff_score, cutoffs)
            p_idx = int(preds[sname]["proto_idx"][i])
            sub_lbl = bundle.sub_labels[sname][p_idx]
            if sname == "BRICK" and sm["brick_sub_style"]:
                sub_lbl = sm["brick_sub_style"]

            rulers_out[sname] = {
                "active": is_act,
                "score": eff_score,
                "grade": grd,
                "sub_prototype": sub_lbl,
                "twins_top3": preds[sname]["twins"][i] if is_act else [],
            }
            if is_act:
                active_strats.append(sname)
                strat_sa_counts[sname]["active"] += 1
                if grd == "S":
                    strat_sa_counts[sname]["S"] += 1
                elif grd == "A":
                    strat_sa_counts[sname]["A"] += 1
                if eff_score > best_score:
                    best_score = eff_score
                    best_strat = sname

        if best_score < 0.0:
            best_strat = max(STRATEGIES, key=lambda s: rulers_out[s]["score"])
            best_score = rulers_out[best_strat]["score"]

        qual_res_tags: List[str] = []
        for tag in sm["resonance_tags"]:
            if tag == "B2×砖型图共振":
                if rulers_out["B2"]["score"] >= 60.0 and rulers_out["BRICK"]["score"] >= 55.0:
                    qual_res_tags.append(tag)
            elif tag == "B1×砖型图共振":
                if rulers_out["B1"]["score"] >= 60.0:
                    qual_res_tags.append(tag)
            else:
                qual_res_tags.append(tag)

        if qual_res_tags and best_score >= 65.0:
            resonance_count += 1

        rows.append({
            "code6": sm["code6"],
            "ts_code": sm["ts_code"],
            "name": sm["name"],
            "asof": sm["asof"],
            "close": sm["close"],
            "pct_chg": sm["pct_chg"],
            "r_vol_1d": sm["r_vol_1d"],
            "kdj_j": sm["kdj_j"],
            "brick": sm["brick"],
            "float_mv_yi": sm["float_mv_yi"],
            "cap_tier": sm["cap_tier"],
            "best_strategy": best_strat,
            "best_score": round(best_score, 1),
            "best_grade": score_to_grade(best_score, cutoffs),
            "active_strategies": active_strats,
            "resonance_tags": qual_res_tags,
            "confirmed_b1_date": sm["confirmed_b1_date"],
            "anchor_b2_date": sm["anchor_b2_date"],
            "brick_sub_style": sm["brick_sub_style"],
            "dirty_flags": sm["dirty_flags"],
            "dims_5d": sm["dims_5d"],
            "rulers": rulers_out,
        })

    rows.sort(key=lambda r: (-r["best_score"], r["code6"]))

    cap_tier_counts: Dict[str, int] = {}
    for r in rows:
        ct = r["cap_tier"]
        cap_tier_counts[ct] = cap_tier_counts.get(ct, 0) + 1

    elapsed = round(time.time() - t0, 2)
    payload = {
        "meta": {
            "version": bundle.version,
            "trained_on_gpu": bundle.trained_on_gpu,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "asof": asof_str,
            "elapsed_sec": elapsed,
            "universe_scored": n_scored,
            "volume_anchor": "V[t]/V[t-1] (zero MA5_VOL)",
            "strategies": list(STRATEGIES),
            "strategy_labels": cfg.get("strategy_labels", {}),
            "grade_cutoffs": cutoffs,
            "strategy_counts": strat_sa_counts,
            "cap_tier_counts": cap_tier_counts,
            "resonance_candidates": resonance_count,
        },
        "rows": rows,
    }

    if write_snapshot and not codes_filter:
        _atomic_write_json(eff_out_dir / "latest.json", payload)
        _atomic_write_json(eff_out_dir / "runs" / f"perfect_{asof_str}.json", payload)

    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="纯量价「完美图」多策略识别与初筛引擎（便携公开版）")
    parser.add_argument("--date", "--asof", dest="date", type=str, default=None, help="指定交易日 YYYY-MM-DD 或 YYYYMMDD")
    parser.add_argument("--data-dir", type=str, default=None, help="数据目录（含 track_pool.db 与 stock_names.json）")
    parser.add_argument("--out-dir", type=str, default=None, help="输出目录（默认 <data-dir>/panel_v2/perfect_chart）")
    parser.add_argument("--model-dir", type=str, default=None, help="模型权重目录（默认 tools/perfect_chart/model_v1）")
    parser.add_argument("--screen", action="store_true", help="初筛模式（打印 Top 列表，不覆盖 latest.json 除非指定 --save）")
    parser.add_argument("--save", action="store_true", help="强制落盘 latest.json")
    parser.add_argument("--strategy", type=str, default="ALL", help="策略尺子: B1|B2|B3|BRICK|NEEDLE|RESONANCE|ALL")
    parser.add_argument("--min-score", type=float, default=75.0, help="初筛最低分（默认 75.0）")
    parser.add_argument("--top", type=int, default=25, help="初筛最多展示条数")
    parser.add_argument("--codes", type=str, default=None, help="逗号分隔的 6 位股票代码子集")
    parser.add_argument("--no-dirty", action="store_true", help="初筛剔除含脏图/出货瑕疵标记的标的")
    parser.add_argument("--export-blk", type=str, default=None, help="导出通达信 .blk 路径")
    args = parser.parse_args()

    codes_list = [c.strip() for c in args.codes.split(",") if c.strip()] if args.codes else None
    write_snap = (not args.screen) or args.save
    payload = run_engine(
        asof_date=args.date,
        codes_filter=codes_list,
        write_snapshot=write_snap,
        data_dir=Path(args.data_dir) if args.data_dir else None,
        out_dir=Path(args.out_dir) if args.out_dir else None,
        model_dir=Path(args.model_dir) if args.model_dir else None,
    )
    meta = payload["meta"]
    rows = payload["rows"]

    print(
        f"[PerfectChart] asof={meta['asof']} | scored={meta['universe_scored']} stocks in {meta['elapsed_sec']}s | "
        f"model={meta['version']} ({meta['trained_on_gpu']})"
    )
    for s in STRATEGIES:
        sc = meta["strategy_counts"][s]
        print(f"  Ruler[{s:6s}]: active={sc['active']:4d} | S(>=85)={sc['S']:3d} | A(75-85)={sc['A']:3d}")
    print(f"  Resonance(>=65): {meta['resonance_candidates']}")

    if args.screen:
        strat = args.strategy.upper()
        matched = []
        for r in rows:
            if args.no_dirty and r["dirty_flags"]:
                continue
            if strat == "RESONANCE":
                if r["resonance_tags"] and r["best_score"] >= args.min_score:
                    matched.append((r["best_score"], r["best_strategy"], r))
            elif strat == "ALL":
                if r["active_strategies"] and r["best_score"] >= args.min_score:
                    matched.append((r["best_score"], r["best_strategy"], r))
            elif strat in STRATEGIES:
                ru = r["rulers"][strat]
                if ru["active"] and ru["score"] >= args.min_score:
                    matched.append((ru["score"], strat, r))
        matched.sort(key=lambda x: -x[0])
        print(f"\n=== 初筛结果 [{strat}] (score >= {args.min_score}, 共 {len(matched)} 只，展示前 {args.top}) ===")
        for sc_val, st_k, r in matched[: args.top]:
            ru = r["rulers"][st_k]
            res_s = ",".join(r["resonance_tags"]) if r["resonance_tags"] else "-"
            chain_s = f"B1@{r['confirmed_b1_date']}" if r["confirmed_b1_date"] else (f"B2@{r['anchor_b2_date']}" if r["anchor_b2_date"] else "-")
            twin0 = ru["twins_top3"][0] if ru["twins_top3"] else None
            twin_s = f"{twin0['name']}({twin0['anchor_date']},sim={twin0['sim']})" if twin0 else "-"
            mv_s = f"{r['float_mv_yi']:.1f}亿({r['cap_tier'][:2]})" if r.get("float_mv_yi") is not None else "未知"
            print(
                f"  {r['code6']} {r['name']:6s} | {st_k:6s} {sc_val:5.1f}({ru['grade']}) | "
                f"市值={mv_s:11s} | 涨跌={r['pct_chg']:+5.2f}% 较昨量={r['r_vol_1d']:.2f}x | {ru['sub_prototype']} | "
                f"共振={res_s} | 链={chain_s} | 孪生={twin_s}"
            )
        if args.export_blk:
            blk_lines = [
                ("1" if r["code6"].startswith(("60", "68")) else "0") + r["code6"]
                for _, _, r in matched[: args.top]
            ]
            Path(args.export_blk).write_text("\n".join(blk_lines) + "\n", encoding="ascii")
            print(f"[Export] Wrote {len(blk_lines)} codes to {args.export_blk}")


if __name__ == "__main__":
    main()
