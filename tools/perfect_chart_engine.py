# -*- coding: utf-8 -*-
"""perfect_chart_engine.py — 纯量价「完美图」多策略识别与初筛主引擎（公开便携版）。"""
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
    MACRO_WARMUP_DAYS, STRATEGIES, align_market_close_causal,
    compute_zg_series, extract_window_and_geo, extract_window_geo_macro, load_all_a_close_map,
)
from tools.perfect_chart.model import PerfectChartModelBundle, score_to_grade  # noqa: E402

DEFAULT_WS = Path(os.environ.get("PANEL_V2_WS") or os.environ.get("DSH_WORKSPACE") or ROOT.parent.parent).expanduser().resolve()
DEFAULT_DATA_DIR = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (DEFAULT_WS / "data")
DEFAULT_OUT_DIR = (Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DEFAULT_DATA_DIR / "panel_v2")) / "perfect_chart"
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
    if isinstance(raw, dict) and isinstance(raw.get("names"), dict):
        return dict(raw["names"])
    return dict(raw) if isinstance(raw, dict) else {}


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    os.replace(tmp, path)


def _fmt_date(ymd8: str) -> str:
    s = str(ymd8).strip()
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 and s.isdigit() else s


def _ts_code_of(code6: str) -> str:
    c = str(code6 or "").strip().upper()
    if "." in c:
        return c
    return f"{c}.{'SH' if c.startswith(('60', '68')) else 'SZ'}" if len(c) == 6 and c.isdigit() else c


def _price_decimals(ts_code: str) -> int:
    return 3 if str(ts_code or "").split(".")[0].startswith(("5", "15", "16", "18")) else 2


def _ro_connect(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db_path).resolve().as_posix()}?mode=ro", uri=True, timeout=30.0)


def _latest_kline_date_ro(db_track: Path) -> Optional[str]:
    if not db_track.is_file() or db_track.stat().st_size <= 0:
        return None
    con = _ro_connect(db_track)
    try:
        row = con.execute("SELECT MAX(trade_date) FROM kline").fetchone()
        d8 = str(row[0]).replace("-", "").strip()[:8] if (row and row[0]) else ""
        return d8 if len(d8) == 8 and d8.isdigit() else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def _load_kline_panel_ro(
    db_track: Path, start_ymd: str, end_ymd: str, codes_ts: Optional[Sequence[str]] = None,
) -> pd.DataFrame:
    """只读加载日线面板（兼容含 factor 前复权主库与便携 build_kline 库 + float_anchor/events）。"""
    if not db_track.is_file() or db_track.stat().st_size <= 0:
        raise FileNotFoundError(f"track_pool.db not found: {db_track}")

    conn = _ro_connect(db_track)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        has_factor = "factor" in tables
        params: List[Any] = [start_ymd, end_ymd]
        sql = (
            "SELECT k.ts_code, k.trade_date, k.open, k.high, k.low, k.close, k.vol, k.amount, f.qfq_scale, f.qfq_offset "
            "FROM kline k LEFT JOIN factor f ON k.ts_code=f.ts_code AND k.trade_date=f.trade_date "
            "WHERE k.trade_date>=? AND k.trade_date<=?"
            if has_factor
            else "SELECT ts_code, trade_date, open, high, low, close, vol, amount FROM kline WHERE trade_date>=? AND trade_date<=?"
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
        rows = conn.execute(sql + " ORDER BY 1, 2", params).fetchall()

        anchor_map: Dict[str, float] = {}
        if "float_anchor" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(float_anchor)").fetchall()}
            code_col = "ts_code" if "ts_code" in cols else ("code" if "code" in cols else "")
            if code_col and "float_shares" in cols:
                for raw_c, sh in conn.execute(f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0").fetchall():
                    if str(raw_c or "").strip():
                        anchor_map[_ts_code_of(str(raw_c).strip())] = float(sh)

        ev_gb: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
        if "float_shares_events" in tables:
            ecols = {r[1] for r in conn.execute("PRAGMA table_info(float_shares_events)").fetchall()}
            ec_col = "ts_code" if "ts_code" in ecols else ("code" if "code" in ecols else "")
            ed_col = "eff_date" if "eff_date" in ecols else ("ex_date" if "ex_date" in ecols else "")
            if ec_col and ed_col and "float_shares" in ecols:
                tmp_ev: Dict[str, Tuple[List[int], List[float]]] = {}
                for raw_c, raw_d, sh in conn.execute(
                    f"SELECT {ec_col}, {ed_col}, float_shares FROM float_shares_events WHERE float_shares IS NOT NULL AND float_shares > 0 ORDER BY 1, 2"
                ).fetchall():
                    cs, ds = str(raw_c or "").strip(), str(raw_d or "").replace("-", "").strip()[:8]
                    if cs and len(ds) == 8 and ds.isdigit():
                        ks_l, vs_l = tmp_ev.setdefault(_ts_code_of(cs), ([], []))
                        ks_l.append(int(ds)); vs_l.append(float(sh))
                ev_gb = {ts: (np.asarray(ks, dtype=np.int64), np.asarray(vs, dtype=np.float64)) for ts, (ks, vs) in tmp_ev.items()}
    finally:
        conn.close()

    if not rows:
        return pd.DataFrame(columns=["ts_code", "trade_date", "open", "high", "low", "close", "close_raw", "vol", "amount", "float_shares", "pit_trusted"])

    c_raw = np.asarray([r[5] for r in rows], dtype="float64")
    df_dict: Dict[str, Any] = {
        "ts_code": [r[0] for r in rows], "trade_date": [r[1] for r in rows],
        "open": np.asarray([r[2] for r in rows], dtype="float64"),
        "high": np.asarray([r[3] for r in rows], dtype="float64"),
        "low": np.asarray([r[4] for r in rows], dtype="float64"),
        "close_raw": c_raw,
        "vol": np.asarray([r[6] for r in rows], dtype="float64"),
        "amount": np.asarray([r[7] if r[7] is not None else np.nan for r in rows], dtype="float64"),
    }
    if has_factor:
        df_dict["sc"] = np.asarray([r[8] for r in rows], dtype="float64")
        df_dict["of"] = np.asarray([r[9] for r in rows], dtype="float64")
        df = pd.DataFrame(df_dict)
        miss = df["sc"].isna() | df["of"].isna()
        if int(miss.sum()):
            df = df[~miss].copy()
        sc, of = df.pop("sc").to_numpy(), df.pop("of").to_numpy()
        p10 = np.power(10.0, np.fromiter((_price_decimals(c) for c in df["ts_code"]), dtype="float64", count=len(df)))
        df["close"] = np.round((df["close_raw"].to_numpy() * sc + of) * p10) / p10
        for col in ("open", "high", "low"):
            df[col] = np.round((df[col].to_numpy() * sc + of) * p10) / p10
    else:
        df_dict["close"] = c_raw.copy()
        df = pd.DataFrame(df_dict)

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
    df["pit_trusted"] = df["float_shares"].notna() & (df["float_shares"] > 0.0)
    return df.reset_index(drop=True)


def _resolve_model_dir(cfg: Dict[str, Any], explicit: Optional[Path]) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    cfg_rel = str(cfg.get("model_dir") or "").strip()
    cands = ([ROOT / cfg_rel] if cfg_rel else []) + [DEFAULT_MODEL_DIR] + ([DEFAULT_WS / cfg_rel] if cfg_rel else [])
    for c in cands:
        p = c.resolve()
        if (p / "calibration_and_twins.json").is_file():
            return p
    return DEFAULT_MODEL_DIR


def run_engine(
    asof_date: Optional[str] = None, codes_filter: Optional[List[str]] = None,
    config_path: Path = DEFAULT_CONFIG_PATH, write_snapshot: bool = True, *,
    data_dir: Optional[Path] = None, out_dir: Optional[Path] = None, model_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    t0 = time.time()
    cfg = load_config(config_path)
    eff_data_dir = Path(data_dir).expanduser().resolve() if data_dir is not None else DEFAULT_DATA_DIR
    eff_out_dir = Path(out_dir).expanduser().resolve() if out_dir is not None else (eff_data_dir / "panel_v2" / "perfect_chart" if data_dir is not None else DEFAULT_OUT_DIR)
    bundle = PerfectChartModelBundle(_resolve_model_dir(cfg, model_dir))
    stock_names = load_stock_names(eff_data_dir)
    cutoffs = cfg.get("grade_cutoffs", {"S": 85.0, "A": 75.0, "B": 65.0, "C": 50.0})
    top_k_twins = int(cfg.get("twins_top_k", 3))
    use_v2_ctx = bool(bundle.requires_ctx)
    min_bars = max(int(cfg.get("min_trading_days", 125)), MACRO_WARMUP_DAYS + 5) if use_v2_ctx else int(cfg.get("min_trading_days", 125))

    db_track = eff_data_dir / "track_pool.db"
    end_ymd = asof_date.replace("-", "").strip()[:8] if asof_date else (_latest_kline_date_ro(db_track) or datetime.now().strftime("%Y%m%d"))
    start_ymd = (datetime.strptime(end_ymd, "%Y%m%d") - timedelta(days=430 if use_v2_ctx else 300)).strftime("%Y%m%d")
    ts_codes_arg = [_ts_code_of(c) for c in codes_filter if str(c or "").strip()] if codes_filter else None

    df = _load_kline_panel_ro(db_track, start_ymd, end_ymd, codes_ts=ts_codes_arg)
    if df.empty:
        raise RuntimeError(f"track_pool.db returned 0 rows for start={start_ymd}, end={end_ymd}")
    df = df[df["ts_code"].astype(str).str.match(r"^(00|30|60|68)\d{4}\.(SH|SZ)$")].copy()
    if cfg.get("exclude_st", True):
        st_set = {_ts_code_of(k) for k, v in stock_names.items() if "ST" in str(v).upper()}
        df = df[~df["ts_code"].isin(st_set)].copy()

    latest_ymd = str(df["trade_date"].max())
    asof_str = _fmt_date(latest_ymd)
    all_a_map = load_all_a_close_map(eff_data_dir / "panel_v2" / "thermometer" / "index_880008_series.json") if use_v2_ctx else {}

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
        v = g["vol"].to_numpy(dtype=np.float64)
        if str(dts[-1]) != latest_ymd or not np.isfinite(v[-1]) or float(v[-1]) <= 0.0:
            continue
        o, h, l, c = (g[col].to_numpy(dtype=np.float64) for col in ("open", "high", "low", "close"))
        ser = compute_zg_series(o, h, l, c, v, dates=dts, mkt_c=align_market_close_causal(dts, all_a_map) if all_a_map else None) if use_v2_ctx else compute_zg_series(o, h, l, c, v)
        idx = len(dts) - 1
        if not np.isfinite(ser["yellow"][idx]):
            continue
        if use_v2_ctx:
            seq, geo, macro, meta = extract_window_geo_macro(ser, idx)
            macros_list.append(macro)
        else:
            seq, geo, meta = extract_window_and_geo(ser, idx)

        code6 = str(ts)[:6]
        b1_off, b2_off = int(meta["confirmed_b1_offset"]), int(meta["anchor_b2_offset"])
        c_raw = float(g["close_raw"].iloc[idx]) if "close_raw" in g.columns else np.nan
        f_sh = float(g["float_shares"].iloc[idx]) if "float_shares" in g.columns else np.nan
        pit_ok = bool(g["pit_trusted"].iloc[idx]) if "pit_trusted" in g.columns else False
        if np.isfinite(c_raw) and c_raw > 0.0 and np.isfinite(f_sh) and f_sh > 0.0 and pit_ok:
            mv: Optional[float] = round(float(c_raw * f_sh / 1e8), 2)
            cap_tier = "大盘(>=300亿)" if mv >= 300.0 else ("中盘(80-300亿)" if mv >= 80.0 else "小盘(<80亿)")
        else:
            mv, cap_tier = None, "未知"

        seqs_list.append(seq); geos_list.append(geo)
        stock_metas.append({
            "code6": code6, "ts_code": str(ts), "name": stock_names.get(code6, code6), "asof": asof_str,
            "close": round(float(c[idx]), 2), "pct_chg": round(float(ser["day_ret"][idx] * 100.0), 2),
            "r_vol_1d": round(float(ser["r_vol_1d"][idx]), 3), "kdj_j": round(float(ser["kdj_j"][idx]), 1),
            "brick": round(float(ser["brick"][idx]), 2), "float_mv_yi": mv, "cap_tier": cap_tier,
            "gates": meta["gates"], "brick_sub_style": meta["brick_sub_style"], "resonance_tags": meta["resonance_tags"],
            "dirty_flags": meta["dirty_flags"], "dims_5d": meta["dims_5d"],
            "confirmed_b1_date": _fmt_date(str(dts[idx - b1_off])) if (b1_off > 0 and idx >= b1_off) else "",
            "anchor_b2_date": _fmt_date(str(dts[idx - b2_off])) if (b2_off > 0 and idx >= b2_off) else "",
        })

    n_scored = len(seqs_list)
    seqs_arr = np.stack(seqs_list, axis=0) if n_scored else np.zeros((0, 16, 60), dtype=np.float32)
    geos_arr = np.stack(geos_list, axis=0) if n_scored else np.zeros((0, 48), dtype=np.float32)
    macros_arr = (np.stack(macros_list, axis=0) if n_scored else np.zeros((0, 22), dtype=np.float32)) if use_v2_ctx else None
    preds = bundle.predict_batch(seqs_arr, geos_arr, ctx=macros_arr, batch_size=512, top_k_twins=top_k_twins)

    rows: List[Dict[str, Any]] = []
    strat_sa_counts = {s: {"S": 0, "A": 0, "active": 0} for s in STRATEGIES}
    resonance_count = 0
    for i, sm in enumerate(stock_metas):
        gates = sm["gates"]
        rulers_out: Dict[str, Dict[str, Any]] = {}
        active_strats: List[str] = []
        best_strat, best_score = "", -1.0
        for sname in STRATEGIES:
            is_act = bool(gates[sname])
            raw_s = float(preds[sname]["scores"][i])
            eff_score = 0.0 if (sname == "B3" and not is_act) else round(raw_s if is_act else min(raw_s * 0.45, 45.0), 1)
            grd = score_to_grade(eff_score, cutoffs)
            sub_lbl = sm["brick_sub_style"] if (sname == "BRICK" and sm["brick_sub_style"]) else bundle.sub_labels[sname][int(preds[sname]["proto_idx"][i])]
            rulers_out[sname] = {"active": is_act, "score": eff_score, "grade": grd, "sub_prototype": sub_lbl, "twins_top3": preds[sname]["twins"][i] if is_act else []}
            if is_act:
                active_strats.append(sname)
                strat_sa_counts[sname]["active"] += 1
                if grd in ("S", "A"):
                    strat_sa_counts[sname][grd] += 1
                if eff_score > best_score:
                    best_score, best_strat = eff_score, sname
        if best_score < 0.0:
            best_strat = max(STRATEGIES, key=lambda s: rulers_out[s]["score"])
            best_score = rulers_out[best_strat]["score"]

        qual_res_tags = [
            tag for tag in sm["resonance_tags"]
            if (tag != "B2×砖型图共振" or (rulers_out["B2"]["score"] >= 60.0 and rulers_out["BRICK"]["score"] >= 55.0))
            and (tag != "B1×砖型图共振" or rulers_out["B1"]["score"] >= 60.0)
        ]
        if qual_res_tags and best_score >= 65.0:
            resonance_count += 1
        row = {k: v for k, v in sm.items() if k != "gates"}
        row.update({
            "best_strategy": best_strat, "best_score": round(best_score, 1), "best_grade": score_to_grade(best_score, cutoffs),
            "active_strategies": active_strats, "resonance_tags": qual_res_tags, "rulers": rulers_out,
        })
        rows.append(row)

    rows.sort(key=lambda r: (-r["best_score"], r["code6"]))
    cap_tier_counts: Dict[str, int] = {}
    for r in rows:
        cap_tier_counts[r["cap_tier"]] = cap_tier_counts.get(r["cap_tier"], 0) + 1

    payload = {
        "meta": {
            "version": bundle.version, "trained_on_gpu": bundle.trained_on_gpu,
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "asof": asof_str,
            "elapsed_sec": round(time.time() - t0, 2), "universe_scored": n_scored,
            "volume_anchor": "V[t]/V[t-1] (zero MA5_VOL)", "strategies": list(STRATEGIES),
            "strategy_labels": cfg.get("strategy_labels", {}), "grade_cutoffs": cutoffs,
            "strategy_counts": strat_sa_counts, "cap_tier_counts": cap_tier_counts,
            "resonance_candidates": resonance_count,
        },
        "rows": rows,
    }
    if write_snapshot and not codes_filter:
        _atomic_write_json(eff_out_dir / "latest.json", payload)
        _atomic_write_json(eff_out_dir / "runs" / f"perfect_{asof_str}.json", payload)
    return payload


def main() -> None:
    p = argparse.ArgumentParser(description="纯量价「完美图」多策略识别与初筛引擎（便携公开版）")
    p.add_argument("--date", "--asof", dest="date", type=str, default=None, help="指定交易日 YYYY-MM-DD 或 YYYYMMDD")
    p.add_argument("--data-dir", type=str, default=None, help="数据目录（含 track_pool.db 与 stock_names.json）")
    p.add_argument("--out-dir", type=str, default=None, help="输出目录（默认 <data-dir>/panel_v2/perfect_chart）")
    p.add_argument("--model-dir", type=str, default=None, help="模型权重目录（默认 tools/perfect_chart/model_v1）")
    p.add_argument("--screen", action="store_true", help="初筛模式（打印 Top 列表，不覆盖 latest.json 除非指定 --save）")
    p.add_argument("--save", action="store_true", help="强制落盘 latest.json")
    p.add_argument("--strategy", type=str, default="ALL", help="策略尺子: B1|B2|B3|BRICK|NEEDLE|RESONANCE|ALL")
    p.add_argument("--min-score", type=float, default=75.0, help="初筛最低分（默认 75.0）")
    p.add_argument("--top", type=int, default=25, help="初筛最多展示条数")
    p.add_argument("--codes", type=str, default=None, help="逗号分隔的 6 位股票代码子集")
    p.add_argument("--no-dirty", action="store_true", help="初筛剔除含脏图/出货瑕疵标记的标的")
    p.add_argument("--export-blk", type=str, default=None, help="导出通达信 .blk 路径")
    args = p.parse_args()

    codes_list = [c.strip() for c in args.codes.split(",") if c.strip()] if args.codes else None
    payload = run_engine(
        asof_date=args.date, codes_filter=codes_list, write_snapshot=(not args.screen) or args.save,
        data_dir=Path(args.data_dir) if args.data_dir else None,
        out_dir=Path(args.out_dir) if args.out_dir else None,
        model_dir=Path(args.model_dir) if args.model_dir else None,
    )
    meta, rows = payload["meta"], payload["rows"]
    print(f"[PerfectChart] asof={meta['asof']} | scored={meta['universe_scored']} stocks in {meta['elapsed_sec']}s | model={meta['version']} ({meta['trained_on_gpu']})")
    for s in STRATEGIES:
        sc = meta["strategy_counts"][s]
        print(f"  Ruler[{s:6s}]: active={sc['active']:4d} | S(>=85)={sc['S']:3d} | A(75-85)={sc['A']:3d}")
    print(f"  Resonance(>=65): {meta['resonance_candidates']}")

    if args.screen:
        strat, matched = args.strategy.upper(), []
        for r in rows:
            if args.no_dirty and r["dirty_flags"]:
                continue
            if strat == "RESONANCE" and r["resonance_tags"] and r["best_score"] >= args.min_score:
                matched.append((r["best_score"], r["best_strategy"], r))
            elif strat == "ALL" and r["active_strategies"] and r["best_score"] >= args.min_score:
                matched.append((r["best_score"], r["best_strategy"], r))
            elif strat in STRATEGIES and r["rulers"][strat]["active"] and r["rulers"][strat]["score"] >= args.min_score:
                matched.append((r["rulers"][strat]["score"], strat, r))
        matched.sort(key=lambda x: -x[0])
        print(f"\n=== 初筛结果 [{strat}] (score >= {args.min_score}, 共 {len(matched)} 只，展示前 {args.top}) ===")
        for sc_val, st_k, r in matched[: args.top]:
            ru = r["rulers"][st_k]
            res_s = ",".join(r["resonance_tags"]) or "-"
            chain_s = f"B1@{r['confirmed_b1_date']}" if r["confirmed_b1_date"] else (f"B2@{r['anchor_b2_date']}" if r["anchor_b2_date"] else "-")
            twin0 = ru["twins_top3"][0] if ru["twins_top3"] else None
            twin_s = f"{twin0['name']}({twin0['anchor_date']},sim={twin0['sim']})" if twin0 else "-"
            mv_s = f"{r['float_mv_yi']:.1f}亿({r['cap_tier'][:2]})" if r.get("float_mv_yi") is not None else "未知"
            print(f"  {r['code6']} {r['name']:6s} | {st_k:6s} {sc_val:5.1f}({ru['grade']}) | 市值={mv_s:11s} | 涨跌={r['pct_chg']:+5.2f}% 较昨量={r['r_vol_1d']:.2f}x | {ru['sub_prototype']} | 共振={res_s} | 链={chain_s} | 孪生={twin_s}")
        if args.export_blk:
            blk_lines = [("1" if r["code6"].startswith(("60", "68")) else "0") + r["code6"] for _, _, r in matched[: args.top]]
            Path(args.export_blk).write_text("\n".join(blk_lines) + "\n", encoding="ascii")
            print(f"[Export] Wrote {len(blk_lines)} codes to {args.export_blk}")


if __name__ == "__main__":
    main()
