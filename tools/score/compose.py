# -*- coding: utf-8 -*-
"""打分引擎 · 合成与产物拼装。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence

from .caliber import MODE_MISSING, Ledger
from .config import FACTOR_KEYS, FACTOR_LABELS, cutoffs_usable, grade_of, renormalize
from .sources import FactorResult
from .stats import is_num, neg_pct, pct_rank, quantile, rank_desc, rank_desc_by_group, weighted_mean

SCHEMA_VERSION = "1.0.0"
ENGINE_NAME = "tools/score_engine.py"
GRADE_LABELS = ("S", "A", "B", "C", "D")


def build_payload(
    universe: Sequence[Dict[str, str]], factors: Sequence[FactorResult],
    cfg: Dict[str, Any], ledger: Ledger, asof: str, source_meta: Dict[str, Any],
) -> Dict[str, Any]:
    codes = [u["code6"] for u in universe]
    by_key = {f.key: f for f in factors}
    available = [k for k in FACTOR_KEYS if k in by_key and by_key[k].usable()]
    for key in FACTOR_KEYS:
        res = by_key.get(key)
        if res is not None and res.status is not None and key not in available:
            res.status.mode = MODE_MISSING
            res.status.reason = res.status.reason or "样本不足（<30 只）"
    weights_eff = renormalize(cfg.get("weights") or {}, available)
    ledger.weights_effective = weights_eff
    ledger.renormalized = bool(available) and len(available) < len(FACTOR_KEYS)

    subs: Dict[str, List[Optional[float]]] = {}
    dims: Dict[str, List[Optional[float]]] = {}
    for key in available:
        res = by_key[key]
        names = list(res.subs.keys())
        cols: List[List[Optional[float]]] = []
        for name, trans in zip(names, res.transforms):
            raw = [res.subs[name].get(c) for c in codes]
            col = [float(v) if is_num(v) else None for v in raw] if trans == "raw" else (neg_pct(raw) if trans == "neg" else pct_rank(raw))
            cols.append(col)
            subs[name] = col
        w = res.sub_weights or [1.0] * len(names)
        dims[key] = [weighted_mean([col[i] for col in cols], w) for i in range(len(codes))]

    total = [weighted_mean([dims[k][i] for k in available if k in dims], [weights_eff[k] for k in available if k in dims]) for i in range(len(codes))]
    inner_keys = [k for k in available if k != "sector"]
    inner = [weighted_mean([dims[k][i] for k in inner_keys if k in dims], [weights_eff[k] for k in inner_keys if k in dims]) for i in range(len(codes))]
    ranks = rank_desc(total)
    inner_numeric = [v if is_num(v) else None for v in inner]
    inner_ranks = rank_desc_by_group([u["sector_code"] for u in universe], inner_numeric)

    usable, cutoff_note = cutoffs_usable(cfg, ledger.signature())
    cutoffs = [float(c) for c in (cfg.get("grade_cutoffs") or [])] if usable else []
    labels = list(cfg.get("grade_labels") or GRADE_LABELS)

    rows: List[Dict[str, Any]] = []
    for i, uni in enumerate(universe):
        row: Dict[str, Any] = {
            "code6": uni["code6"], "sector_code": uni["sector_code"], "sector_name": uni["sector_name"],
            "ts_code": uni["ts_code"], "name": uni["name"] or "",
            "score": _round(total[i]), "score_in_sector": _round(inner[i]),
            **{"dim_" + k: (_round(dims[k][i]) if k in dims else None) for k in FACTOR_KEYS},
            **{"p_" + name: _round(col[i]) for name, col in subs.items()},
            "n_dims": sum(1 for k in FACTOR_KEYS if k in dims and is_num(dims[k][i])),
            "rank": ranks[i],
            "rank_in_sector": inner_ranks[i] if (is_num(inner_numeric[i]) and uni["sector_code"]) else None,
            "_inner_raw": inner[i],
        }
        row["grade"] = grade_of(row["score"], cutoffs, labels) if is_num(row["score"]) else None
        rows.append(row)

    rows.sort(key=_sort_key)
    for row in rows:
        row.pop("_inner_raw", None)
    return {"meta": _build_meta(rows, universe, by_key, available, cfg, ledger, asof, source_meta, cutoffs, labels, cutoff_note, subs, total), "rows": rows}


def load_raw_hint_panel_from_track_db(track_db: Any) -> Dict[str, List[Any]]:
    db = Path(track_db)
    if not db.is_file() or db.stat().st_size <= 0:
        return {}
    out: Dict[str, List[Any]] = {}
    try:
        con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
        try:
            tbls = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "kline" not in tbls:
                return {}
            d_rows = [str(r[0]) for r in con.execute("SELECT DISTINCT trade_date FROM kline ORDER BY trade_date DESC LIMIT 65")]
            if not d_rows:
                return {}
            floats: Dict[str, float] = {}
            if "float_anchor" in tbls:
                fcols = {r[1] for r in con.execute("PRAGMA table_info(float_anchor)")}
                code_col = "code" if "code" in fcols else ("ts_code" if "ts_code" in fcols else "")
                if code_col and "float_shares" in fcols:
                    for c, sh in con.execute(f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0"):
                        floats[str(c).split(".")[0].zfill(6)] = float(sh)
            for ts, td, cl, vl in con.execute("SELECT ts_code, trade_date, close, vol FROM kline WHERE trade_date >= ? ORDER BY ts_code, trade_date", (min(d_rows),)):
                if cl is not None and float(cl) > 0:
                    c6 = str(ts).split(".")[0].zfill(6)
                    out.setdefault(c6, []).append(SimpleNamespace(date8=str(td), close=float(cl), vol_lots=float(vl or 0.0), float_shares=floats.get(c6, 0.0)))
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return out


def enrich_public_v5_hints(payload: Dict[str, Any], panel: Optional[Dict[str, Any]]) -> None:
    rows = payload.get("rows") or []
    if not rows:
        return
    sec_counts: Dict[str, int] = {}
    for r in rows:
        sc = r.get("sector_code") or ""
        if sc and r.get("rank_in_sector") is not None:
            sec_counts[sc] = sec_counts.get(sc, 0) + 1
    panel_map = panel or {}

    for r in rows:
        c6, nm, sc = str(r.get("code6") or ""), str(r.get("name") or ""), str(r.get("sector_code") or "")
        rk_sec, m_sec = r.get("rank_in_sector"), sec_counts.get(sc, 0)
        sv5 = round(100.0 * (m_sec - int(rk_sec)) / max(1, m_sec - 1), 1) if (rk_sec is not None and m_sec >= 2) else None
        pinch = "core" if (rk_sec is not None and m_sec >= 5 and int(rk_sec) <= max(1, int(m_sec * 0.15))) else ("tail" if (rk_sec is not None and m_sec >= 5 and int(rk_sec) > int(m_sec * 0.80)) else "")
        sec_tags: List[str] = []
        bars = panel_map.get(c6) or []
        wave, bias_w, turn_10d, atag, ptag, smooth = 0, None, None, "", "", None
        is_st = "ST" in nm.upper()
        risk_flags: List[str] = ["ST股"] if is_st else []

        if len(bars) >= 20:
            closes = [float(b.close) for b in bars if getattr(b, "close", 0) > 0]
            vols = [float(getattr(b, "vol_lots", 0.0) or 0.0) for b in bars]
            if len(closes) >= 20:
                c_now = closes[-1]
                ma5, ma10, ma20 = sum(closes[-5:]) / 5.0, sum(closes[-10:]) / 10.0, sum(closes[-20:]) / 20.0
                ma60 = sum(closes[-60:]) / 60.0 if len(closes) >= 60 else ma20
                if ma10 > 0:
                    bias_w = round((c_now / ma10 - 1.0) * 100.0, 2)
                c_ref60 = closes[-60] if len(closes) >= 60 else closes[0]
                ret60 = ((c_now / c_ref60 - 1.0) * 100.0) if c_ref60 > 0 else 0.0
                if c_now >= ma20 or ma20 >= ma60:
                    wave = 3 if ret60 >= 48.0 else (2 if (ret60 >= 18.0 and ma20 >= ma60) else (1 if c_now >= ma20 else 0))
                v5 = sum(vols[-6:-1]) / 5.0 if len(vols) >= 6 else 0.0
                v_now = vols[-1] if vols else 0.0
                if ma20 >= ma60 and v5 > 0 and v_now < v5 * 0.90 and bias_w is not None and -2.5 <= bias_w <= 3.0:
                    atag = "P"
                elif c_now >= ma20 and bias_w is not None and abs(bias_w) <= 1.8:
                    ptag = "S"
                up_days = sum(1 for k in range(len(closes) - 19, len(closes)) if closes[k] >= closes[k - 1])
                if ma5 >= ma20 >= ma60 and up_days >= 12:
                    smooth = round(65.0 + (up_days - 11) * 3.5, 1)
                    if pinch == "core":
                        sec_tags.append("流畅拉升中军")
                turns10 = [float(getattr(b, "vol_lots", 0.0) or 0.0) / float(getattr(b, "float_shares", 0.0) or 0.0) * 100.0
                           for b in bars[-10:] if float(getattr(b, "float_shares", 0.0) or 0.0) > 0 and float(getattr(b, "vol_lots", 0.0) or 0.0) >= 0]
                if len(turns10) >= 5:
                    turn_10d = round(sum(turns10), 1)
                    if turn_10d >= 160.0:
                        risk_flags.append("换手发散>=38%")
                lo60 = min(closes[-60:]) if len(closes) >= 60 else min(closes)
                if lo60 > 0 and c_now / lo60 >= 2.0:
                    risk_flags.append("60日翻倍高位")
                hi20, lo20 = max(closes[-20:]), min(closes[-20:])
                if lo20 > 0 and (hi20 / lo20 - 1.0) * 100.0 < 6.5 and turn_10d is not None and turn_10d < 6.0:
                    risk_flags.append("低波死鱼")

        r.update({"score_in_sector_v5": sv5, "rank_in_sector_v5": rk_sec, "sector_pinch": pinch,
                  "wave_stage": wave, "bias_w": bias_w, "turn_10d": turn_10d,
                  "action_tag": atag, "pos_tag": ptag, "is_st": is_st})
        if sec_tags:
            r["sector_tags"] = sec_tags
        if smooth is not None:
            r["p04_smoothness"] = smooth
        if risk_flags:
            r["risk_flags"] = risk_flags
        base_sc = r.get("score")
        if is_num(base_sc):
            bv, dtv, dvv = float(base_sc), float(r.get("dim_trend") or base_sc), float(r.get("dim_volprice") or base_sc)
            r["strat_scores"] = {
                "B1": round(min(99.0, max(1.0, 0.70 * bv + 0.30 * dvv)), 1),
                "B2": round(min(99.0, max(1.0, 0.65 * bv + 0.35 * dtv)), 1),
                "B3": round(min(99.0, max(1.0, 0.75 * bv + 0.25 * dtv)), 1),
                "BRICK": round(min(99.0, max(1.0, 0.70 * bv + 0.30 * dtv)), 1),
                "NEEDLE": round(min(99.0, max(1.0, 0.72 * bv + 0.28 * dvv)), 1),
            }
    payload.setdefault("meta", {})["v5"] = {"caliber": "community_public", "new5_clean_use_base_only": True}


def _build_meta(
    rows: Sequence[Dict[str, Any]], universe: Sequence[Dict[str, str]],
    by_key: Dict[str, FactorResult], available: Sequence[str], cfg: Dict[str, Any],
    ledger: Ledger, asof: str, source_meta: Dict[str, Any],
    cutoffs: Sequence[float], labels: Sequence[str], cutoff_note: str,
    subs: Dict[str, List[Optional[float]]], total: Sequence[Optional[float]],
) -> Dict[str, Any]:
    dims_present = [k for k in FACTOR_KEYS if any(r.get("dim_" + k) is not None for r in rows)]
    coverage = {
        "universe": len(rows), "scored": sum(1 for r in rows if r["score"] is not None),
        "dims": {k: sum(1 for r in rows if r.get("dim_" + k) is not None) for k in FACTOR_KEYS},
        "subs": {name: sum(1 for v in col if v is not None) for name, col in subs.items()},
        "reweight": {
            "stocks_with_missing_dim": sum(1 for r in rows if r["n_dims"] < len(FACTOR_KEYS)),
            "by_n_dims": _count_by(rows, "n_dims"),
            "missing_dim_counts": {k: sum(1 for r in rows if r.get("dim_" + k) is None) for k in FACTOR_KEYS},
        },
    }
    scored = sorted(float(v) for v in total if is_num(v))
    dist: Dict[str, float] = {}
    if scored:
        for q in sorted({10, 25, 50, 75, 90} | {int(q) for q in (cfg.get("grade_quantiles") or [])}):
            v = quantile(scored, q)
            if v is not None:
                dist["p%d" % q] = round(v, 2)
        dist.update({"min": round(scored[0], 2), "max": round(scored[-1], 2), "mean": round(sum(scored) / len(scored), 2)})

    grades: Dict[str, int] = {}
    for r in rows:
        if r.get("grade"):
            grades[r["grade"]] = grades.get(r["grade"], 0) + 1

    warnings = list(ledger.notes) + (["评级边界未生效：%s" % cutoff_note] if not cutoffs else []) + list(source_meta.get("warnings") or [])
    caliber = "六维加权（%s）；子项当日横截面百分位；维度分=子项百分位加权平均；总分=Σ(维度分×权重)；缺项重分不顶替；%s" % (
        "/".join("%s %.4g" % (FACTOR_LABELS.get(k, k), ledger.weights_effective.get(k, 0.0)) for k in available), ledger.line()
    )
    degraded = ledger.degraded()
    return {
        "schema_version": SCHEMA_VERSION,
        "engine": {"name": ENGINE_NAME, "version": SCHEMA_VERSION, "mode": "full" if not degraded else "degraded"},
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "asof": asof,
        "caliber": caliber, "caliber_note": "原生六维口径" if not degraded else ("非原生口径：%s" % "；".join(degraded)),
        "degraded": degraded, "weights": cfg.get("weights"), "weights_effective": ledger.weights_effective,
        "weight_renormalized": ledger.renormalized, "factors_available": list(available), "factors_missing": ledger.missing(),
        "fund_windows": cfg.get("fund_windows"), "grade_cutoffs": list(cutoffs), "grade_labels": labels, "grade_note": cutoff_note,
        "coverage": coverage, "distribution": dist, "grades": grades,
        "sources": {dst: _src_text(by_key.get(src)) for dst, src in (("fund", "fund"), ("sector", "sector"), ("price", "trend"), ("value", "value"), ("quality", "quality"))},
        "source_status": {k: {"mode": by_key[k].status.mode, "use": by_key[k].status.use, "detail": by_key[k].status.detail, "reason": by_key[k].status.reason}
                          for k in FACTOR_KEYS if k in by_key and by_key[k].status is not None},
        "universe": source_meta.get("universe") or {},
        "price": _price_meta(by_key.get("trend")), "sector": _sector_meta(by_key.get("sector")),
        "sector_temp": _sector_temp_meta(by_key.get("sector")), "valuation": _val_meta(by_key.get("value")),
        "quality": _qual_meta(by_key.get("quality")), "warnings": warnings, "n_dims_index": dims_present,
    }


def _round(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(float(v), 2)


def _count_by(rows: Sequence[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        k = str(r.get(key))
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items()))


def _sort_key(row: Dict[str, Any]):
    rank, inner = row.get("rank"), row.get("_inner_raw")
    return (rank is None, rank if rank is not None else 0, -float(inner) if is_num(inner) else float("inf"), row.get("code6") or "")


def _src_text(res: Optional[FactorResult]) -> str:
    if res is None or res.status is None:
        return "缺"
    return (res.status.detail or res.status.use) + {"primary": "", "substitute": "（替代）", "missing": "（缺）"}.get(res.status.mode, "")


def _price_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if not res or not res.status or res.status.mode == MODE_MISSING:
        return {"available": False, "reason": res.status.reason if res and res.status else ""}
    m = res.meta or {}
    return {"available": True, **{k: m.get(k) for k in ("source", "index_src", "last_date", "n_codes", "float_note", "subs")}}


def _sector_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    return {"available": False} if (not res or not res.status) else {**{k: v for k, v in (res.meta or {}).items() if k != "names"}, "available": res.status.mode != MODE_MISSING, "use": res.status.use}


def _val_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    return {"available": False, "cached": False, "n_raw": 0} if (not res or not res.status) else {"available": res.status.mode != MODE_MISSING, "n_raw": (res.meta or {}).get("n_raw"), "use": res.status.use, "cached": res.status.use == "valuation_cache"}


def _sector_temp_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if not res or not res.status or res.status.mode == MODE_MISSING:
        return {"source_date": None, "n_boards": 0, "n_l2": 0}
    m = res.meta or {}
    if res.status.use != "sector_temp":
        return {"source_date": m.get("date"), "n_boards": m.get("n_boards", 0), "n_l2": 0, "use": res.status.use}
    return {"source_date": m.get("date"), "generated_at": m.get("generated_at"), "n_boards": m.get("n_boards"), "n_l2": m.get("n_l2")}


def _qual_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if not res or not res.status:
        return {"available": False}
    m = res.meta or {}
    return {"available": res.status.mode != MODE_MISSING, "use": res.status.use, "n": m.get("n"), "latest_report": m.get("latest_report")}


def dumps(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def write_products(payload: Dict[str, Any], out_dir) -> List[str]:
    out = Path(out_dir)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    text = dumps(payload)
    written = []
    for path in (out / "latest.json", out / "runs" / ("score_%s.json" % payload["meta"]["asof"])):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        written.append(str(path))
    return written


def asof_from_sources(data_dir, explicit: Optional[str]) -> tuple[str, bool]:
    if explicit:
        return (explicit if "-" in explicit else "%s-%s-%s" % (explicit[:4], explicit[4:6], explicit[6:8])), True
    data = Path(data_dir)
    for name, sql in (("amv_board.db", "SELECT MAX(date) FROM stock_amv"), ("track_pool.db", "SELECT MAX(trade_date) FROM kline")):
        db = data / name
        if not db.is_file():
            continue
        try:
            con = sqlite3.connect("file:%s?mode=ro" % str(db).replace("\\", "/"), uri=True)
            try:
                raw = con.execute(sql).fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error:
            continue
        if raw:
            s = str(raw)
            return (s if "-" in s else "%s-%s-%s" % (s[:4], s[4:6], s[6:8])), True
    return datetime.now().strftime("%Y-%m-%d"), False
