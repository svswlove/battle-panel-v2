# -*- coding: utf-8 -*-
"""打分引擎 · 合成与产物拼装（产物格式的唯一出口）

职责
    把六个因子的原始值变成最终 JSON：子项横截面百分位 → 维度分 → 总分 → 名次 → 评级，
    再补上覆盖率 / 分布 / 口径台账。产物形状与生产版逐字段对齐（面板插件直接读它）。

设计初心
    1. **格式是契约**：顶层 `{"meta":{...},"rows":[...]}`，rows 每条的字段名、顺序、含义都不能
       变。现有 `app/plugins/score/backend.py` 按字节托管这份 JSON，前端 436 行按字段渲染。
       这里多出来的键（weights_effective / degraded / source_status）只加不改，
       老消费方按名取值，不受影响。
    2. **缺项重分**：行内缺子项 → 维度内权重重分；整因子缺源 → 维度权重按比例重分给其余维。
       两种「重分」不是一回事，权重台账里分得清清楚楚。
    3. **名次用未舍入的分算**：舍入会把不等变成相等，制造假并列（生产版同一条铁律）。

上下游
    上游：sources.py 的 FactorResult、caliber.Ledger、config.py 的权重与评级边界。
    下游：score_engine.py 落盘（latest.json + runs/score_<asof>.json）、
          app/plugins/score/backend.py 读取、compare.py 对表。
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from .caliber import MODE_MISSING, Ledger
from .config import FACTOR_KEYS, FACTOR_LABELS, cutoffs_usable, grade_of, renormalize
from .sources import FactorResult
from .stats import is_num, neg_pct, pct_rank, quantile, rank_desc, rank_desc_by_group, weighted_mean

SCHEMA_VERSION = "1.0.0"
ENGINE_NAME = "tools/score_engine.py"

#: 评级档位（与生产版同序：S 最高）
GRADE_LABELS = ("S", "A", "B", "C", "D")


def build_payload(universe: Sequence[Dict[str, str]], factors: Sequence[FactorResult],
                  cfg: Dict[str, Any], ledger: Ledger, asof: str,
                  source_meta: Dict[str, Any]) -> Dict[str, Any]:
    """六个因子 → 产物 dict（不落盘，落盘在 score_engine）。"""
    codes = [u["code6"] for u in universe]
    by_key = {f.key: f for f in factors}

    # ---- 参与总分的因子：有数、且样本够 ----
    available = [k for k in FACTOR_KEYS if k in by_key and by_key[k].usable()]
    for key in FACTOR_KEYS:
        res = by_key.get(key)
        if res is not None and res.status is not None and key not in available:
            res.status.mode = MODE_MISSING
            if not res.status.reason:
                res.status.reason = "样本不足（<%d 只）" % 30
    weights_eff = renormalize(cfg.get("weights") or {}, available)
    ledger.weights_effective = weights_eff
    ledger.renormalized = bool(available) and len(available) < len(FACTOR_KEYS)

    # ---- 子项百分位 → 维度分 ----
    subs: Dict[str, List[Optional[float]]] = {}
    dims: Dict[str, List[Optional[float]]] = {}
    for key in available:
        res = by_key[key]
        names = list(res.subs.keys())
        cols: List[List[Optional[float]]] = []
        for name, trans in zip(names, res.transforms):
            raw = [res.subs[name].get(c) for c in codes]
            if trans == "raw":
                # 已经是 0-100 的横截面分（如板块温度），直接用，不再套一层百分位
                cols.append([float(v) if is_num(v) else None for v in raw])
            elif trans == "neg":
                cols.append(neg_pct(raw))
            else:
                cols.append(pct_rank(raw))
            subs[name] = cols[-1]
        w = res.sub_weights or [1.0] * len(names)
        dims[key] = [weighted_mean([col[i] for col in cols], w) for i in range(len(codes))]

    total = [weighted_mean([dims[k][i] for k in available if k in dims],
                           [weights_eff[k] for k in available if k in dims])
             for i in range(len(codes))]
    inner_keys = [k for k in available if k != "sector"]
    inner = [weighted_mean([dims[k][i] for k in inner_keys if k in dims],
                           [weights_eff[k] for k in inner_keys if k in dims])
             for i in range(len(codes))]

    # ---- 名次（未舍入分数；并列取最小名次）----
    ranks = rank_desc(total)
    sectors = [u["sector_code"] for u in universe]
    inner_numeric = [v if is_num(v) else None for v in inner]
    inner_ranks = rank_desc_by_group(sectors, inner_numeric)

    # ---- 评级 ----
    mode_sig = ledger.signature()
    usable, cutoff_note = cutoffs_usable(cfg, mode_sig)
    cutoffs = [float(c) for c in (cfg.get("grade_cutoffs") or [])] if usable else []
    labels = list(cfg.get("grade_labels") or GRADE_LABELS)

    rows: List[Dict[str, Any]] = []
    for i, uni in enumerate(universe):
        code = uni["code6"]
        row: Dict[str, Any] = {
            "code6": code,
            "sector_code": uni["sector_code"],
            "sector_name": uni["sector_name"],
            "ts_code": uni["ts_code"],
            "name": uni["name"] or "",
            "score": _round(total[i]),
            "score_in_sector": _round(inner[i]),
        }
        for key in FACTOR_KEYS:
            row["dim_" + key] = _round(dims[key][i]) if key in dims else None
        for name, col in subs.items():
            row["p_" + name] = _round(col[i])
        row["n_dims"] = sum(1 for key in FACTOR_KEYS if key in dims and is_num(dims[key][i]))
        row["rank"] = ranks[i]
        # 没有行业归属时不给「板块内名次」：把全市场名次冒充板块内名次比空着更坑
        row["rank_in_sector"] = (inner_ranks[i]
                                 if is_num(inner_numeric[i]) and uni["sector_code"] else None)
        row["grade"] = grade_of(row["score"], cutoffs, labels) if is_num(row["score"]) else None
        row["_inner_raw"] = inner[i]
        rows.append(row)

    rows.sort(key=_sort_key)
    for row in rows:
        row.pop("_inner_raw", None)

    payload = {
        "meta": _build_meta(rows, universe, by_key, available, cfg, ledger, asof, source_meta,
                            cutoffs, labels, cutoff_note, subs, total),
        "rows": rows,
    }
    return payload


def load_raw_hint_panel_from_track_db(track_db: Any) -> Dict[str, List[Any]]:
    """当 panel 缺失（如 --offline 且独立库无 factor 表）时，只读拉取近 65 日 kline+float_anchor 供卡片提示。"""
    import sqlite3
    from pathlib import Path
    from types import SimpleNamespace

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
            d_rows = [str(r[0]) for r in con.execute(
                "SELECT DISTINCT trade_date FROM kline ORDER BY trade_date DESC LIMIT 65"
            )]
            if not d_rows:
                return {}
            min_d = min(d_rows)
            floats: Dict[str, float] = {}
            if "float_anchor" in tbls:
                fcols = {r[1] for r in con.execute("PRAGMA table_info(float_anchor)")}
                code_col = "code" if "code" in fcols else ("ts_code" if "ts_code" in fcols else "")
                if code_col and "float_shares" in fcols:
                    for c, sh in con.execute(f"SELECT {code_col}, float_shares FROM float_anchor WHERE float_shares > 0"):
                        floats[str(c).split(".")[0].zfill(6)] = float(sh)
            for ts, td, cl, vl in con.execute(
                "SELECT ts_code, trade_date, close, vol FROM kline WHERE trade_date >= ? ORDER BY ts_code, trade_date",
                (min_d,),
            ):
                if cl is None or float(cl) <= 0:
                    continue
                c6 = str(ts).split(".")[0].zfill(6)
                out.setdefault(c6, []).append(
                    SimpleNamespace(
                        date8=str(td),
                        close=float(cl),
                        vol_lots=float(vl or 0.0),
                        float_shares=floats.get(c6, 0.0),
                    )
                )
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    return out


def enrich_public_v5_hints(
    payload: Dict[str, Any],
    panel: Optional[Dict[str, Any]],
) -> None:
    """基于纯公开经典技术面为 rows 追加 v5 兼容属性字段，供 /api/p/score/hints_map 点亮选股卡标签。

    绝不修改原有 score / rank / grade / dim_* 数值，100% 保持与六维打分对表兼容。
    """
    rows = payload.get("rows") or []
    if not rows:
        return

    # 1. 统计每个二级行业内的有效样本数
    sec_counts: Dict[str, int] = {}
    for r in rows:
        sc = r.get("sector_code") or ""
        if sc and r.get("rank_in_sector") is not None:
            sec_counts[sc] = sec_counts.get(sc, 0) + 1

    panel_map = panel or {}
    for r in rows:
        c6 = str(r.get("code6") or "")
        nm = str(r.get("name") or "")
        sc = str(r.get("sector_code") or "")
        base_sc = r.get("score")
        rk_sec = r.get("rank_in_sector")
        m_sec = sec_counts.get(sc, 0)

        # 板块内核心/后排定位
        sv5: Optional[float] = None
        pinch = ""
        sec_tags: List[str] = []
        if rk_sec is not None and m_sec >= 2:
            sv5 = round(100.0 * (m_sec - int(rk_sec)) / max(1, m_sec - 1), 1)
            if m_sec >= 5 and int(rk_sec) <= max(1, int(m_sec * 0.15)):
                pinch = "core"
            elif m_sec >= 5 and int(rk_sec) > int(m_sec * 0.80):
                pinch = "tail"

        bars = panel_map.get(c6) or []
        wave = 0
        bias_w: Optional[float] = None
        turn_10d: Optional[float] = None
        atag = ""
        ptag = ""
        smooth: Optional[float] = None
        risk_flags: List[str] = []
        is_st = ("ST" in nm.upper())
        if is_st:
            risk_flags.append("ST股")

        if len(bars) >= 20:
            closes = [float(b.close) for b in bars if getattr(b, "close", 0) > 0]
            vols = [float(getattr(b, "vol_lots", 0.0) or 0.0) for b in bars]
            if len(closes) >= 20:
                c_now = closes[-1]
                ma5 = sum(closes[-5:]) / 5.0
                ma10 = sum(closes[-10:]) / 10.0
                ma20 = sum(closes[-20:]) / 20.0
                ma60 = sum(closes[-60:]) / 60.0 if len(closes) >= 60 else ma20
                if ma10 > 0:
                    bias_w = round((c_now / ma10 - 1.0) * 100.0, 2)

                # 波段阶段（纯公开 60 日涨幅位置 + 均线多头）
                c_ref60 = closes[-60] if len(closes) >= 60 else closes[0]
                ret60 = ((c_now / c_ref60 - 1.0) * 100.0) if c_ref60 > 0 else 0.0
                if c_now >= ma20 or ma20 >= ma60:
                    if ret60 >= 48.0:
                        wave = 3
                    elif ret60 >= 18.0 and ma20 >= ma60:
                        wave = 2
                    elif c_now >= ma20:
                        wave = 1

                # 缩量回踩 / 贴白线支撑
                v5 = sum(vols[-6:-1]) / 5.0 if len(vols) >= 6 else 0.0
                v_now = vols[-1] if vols else 0.0
                if ma20 >= ma60 and v5 > 0 and v_now < v5 * 0.90 and bias_w is not None and -2.5 <= bias_w <= 3.0:
                    atag = "P"
                elif c_now >= ma20 and bias_w is not None and abs(bias_w) <= 1.8:
                    ptag = "S"

                # 走势流畅度（近 20 日上涨天数占比 + 均线多头排列）
                up_days = sum(1 for k in range(len(closes) - 19, len(closes)) if closes[k] >= closes[k - 1])
                if ma5 >= ma20 >= ma60 and up_days >= 12:
                    smooth = round(65.0 + (up_days - 11) * 3.5, 1)
                    if pinch == "core":
                        sec_tags.append("流畅拉升中军")

                # 10 日累计换手与基础风控标记
                turns10: List[float] = []
                for b in bars[-10:]:
                    fs = float(getattr(b, "float_shares", 0.0) or 0.0)
                    vl = float(getattr(b, "vol_lots", 0.0) or 0.0)
                    if fs > 0 and vl >= 0:
                        turns10.append(vl / fs * 100.0)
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

        r["score_in_sector_v5"] = sv5
        r["rank_in_sector_v5"] = rk_sec
        r["sector_pinch"] = pinch
        if sec_tags:
            r["sector_tags"] = sec_tags
        r["wave_stage"] = wave
        r["bias_w"] = bias_w
        r["turn_10d"] = turn_10d
        r["action_tag"] = atag
        r["pos_tag"] = ptag
        r["is_st"] = is_st
        if smooth is not None:
            r["p04_smoothness"] = smooth
        if risk_flags:
            r["risk_flags"] = risk_flags

        # 公开版分策略参考分（供切换 B1/B2/B3/砖形图/单针 分组时展示）
        if is_num(base_sc):
            bval = float(base_sc)
            dt_v = float(r.get("dim_trend") or bval)
            dv_v = float(r.get("dim_volprice") or bval)
            r["strat_scores"] = {
                "B1": round(min(99.0, max(1.0, 0.70 * bval + 0.30 * dv_v)), 1),
                "B2": round(min(99.0, max(1.0, 0.65 * bval + 0.35 * dt_v)), 1),
                "B3": round(min(99.0, max(1.0, 0.75 * bval + 0.25 * dt_v)), 1),
                "BRICK": round(min(99.0, max(1.0, 0.70 * bval + 0.30 * dt_v)), 1),
                "NEEDLE": round(min(99.0, max(1.0, 0.72 * bval + 0.28 * dv_v)), 1),
            }

    meta = payload.setdefault("meta", {})
    meta["v5"] = {
        "caliber": "community_public",
        "new5_clean_use_base_only": True,
    }


# ============================================================ meta
def _build_meta(rows: Sequence[Dict[str, Any]], universe: Sequence[Dict[str, str]],
                by_key: Dict[str, FactorResult], available: Sequence[str], cfg: Dict[str, Any],
                ledger: Ledger, asof: str, source_meta: Dict[str, Any],
                cutoffs: Sequence[float], labels: Sequence[str], cutoff_note: str,
                subs: Dict[str, List[Optional[float]]],
                total: Sequence[Optional[float]]) -> Dict[str, Any]:
    dims_present = [k for k in FACTOR_KEYS if any(r.get("dim_" + k) is not None for r in rows)]
    coverage = {
        "universe": len(rows),
        "scored": sum(1 for r in rows if r["score"] is not None),
        "dims": {k: sum(1 for r in rows if r.get("dim_" + k) is not None) for k in FACTOR_KEYS},
        "subs": {name: sum(1 for v in col if v is not None) for name, col in subs.items()},
        "reweight": {
            "stocks_with_missing_dim": sum(1 for r in rows if r["n_dims"] < len(FACTOR_KEYS)),
            "by_n_dims": _count_by(rows, "n_dims"),
            "missing_dim_counts": {k: sum(1 for r in rows if r.get("dim_" + k) is None)
                                   for k in FACTOR_KEYS},
        },
    }
    scored = sorted(float(v) for v in total if is_num(v))
    dist: Dict[str, float] = {}
    if scored:
        qs = sorted({10, 25, 50, 75, 90} | {int(q) for q in (cfg.get("grade_quantiles") or [])})
        for q in qs:
            v = quantile(scored, q)
            if v is not None:
                dist["p%d" % q] = round(v, 2)
        dist["min"] = round(scored[0], 2)
        dist["max"] = round(scored[-1], 2)
        dist["mean"] = round(sum(scored) / len(scored), 2)

    grades: Dict[str, int] = {}
    for r in rows:
        g = r.get("grade")
        if g:
            grades[g] = grades.get(g, 0) + 1

    sources = {
        "fund": _src_text(by_key.get("fund")),
        "sector": _src_text(by_key.get("sector")),
        "price": _src_text(by_key.get("trend")),
        "value": _src_text(by_key.get("value")),
        "quality": _src_text(by_key.get("quality")),
    }
    status = {k: {"mode": by_key[k].status.mode, "use": by_key[k].status.use,
                  "detail": by_key[k].status.detail, "reason": by_key[k].status.reason}
              for k in FACTOR_KEYS if k in by_key and by_key[k].status is not None}

    warnings = list(ledger.notes)
    if not cutoffs:
        warnings.append("评级边界未生效：%s" % cutoff_note)
    for w in source_meta.get("warnings") or []:
        warnings.append(w)

    caliber = ("六维加权（%s）；子项当日横截面百分位；维度分=子项百分位加权平均；"
               "总分=Σ(维度分×权重)；缺项重分不顶替；%s"
               % ("/".join("%s %.4g" % (FACTOR_LABELS.get(k, k), ledger.weights_effective.get(k, 0.0))
                           for k in available), ledger.line()))
    note = ("原生六维口径" if not ledger.degraded() else
            "非原生口径：%s" % "；".join(ledger.degraded()))

    return {
        "schema_version": SCHEMA_VERSION,
        "engine": {"name": ENGINE_NAME, "version": SCHEMA_VERSION,
                   "mode": "full" if not ledger.degraded() else "degraded"},
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "asof": asof,
        "caliber": caliber,
        "caliber_note": note,
        "degraded": ledger.degraded(),
        "weights": cfg.get("weights"),
        "weights_effective": ledger.weights_effective,
        "weight_renormalized": ledger.renormalized,
        "factors_available": list(available),
        "factors_missing": ledger.missing(),
        "fund_windows": cfg.get("fund_windows"),
        "grade_cutoffs": list(cutoffs),
        "grade_labels": labels,
        "grade_note": cutoff_note,
        "coverage": coverage,
        "distribution": dist,
        "grades": grades,
        "sources": sources,
        "source_status": status,
        "universe": source_meta.get("universe") or {},
        "price": _price_meta(by_key.get("trend")),
        "sector": _sector_meta(by_key.get("sector")),
        "sector_temp": _sector_temp_meta(by_key.get("sector")),
        "valuation": _val_meta(by_key.get("value")),
        "quality": _qual_meta(by_key.get("quality")),
        "warnings": warnings,
        "n_dims_index": list(dims_present),
    }


def _round(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(float(v), 2)


def _count_by(rows: Sequence[Dict[str, Any]], key: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in rows:
        k = str(r.get(key))
        out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: kv[0]))


def _sort_key(row: Dict[str, Any]):
    """排名升序 → 板块内分降序 → 代码升序；缺失一律排最后（与生产版排序语义一致）。"""
    rank = row.get("rank")
    inner = row.get("_inner_raw")
    return (rank is None, rank if rank is not None else 0,
            -float(inner) if is_num(inner) else float("inf"), row.get("code6") or "")


def _src_text(res: Optional[FactorResult]) -> str:
    if res is None or res.status is None:
        return "缺"
    tag = {"primary": "", "substitute": "（替代）", "missing": "（缺）"}.get(res.status.mode, "")
    return (res.status.detail or res.status.use) + tag


def _price_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if res is None or res.status is None or res.status.mode == MODE_MISSING:
        return {"available": False, "reason": (res.status.reason if res and res.status else "")}
    meta = res.meta or {}
    return {"available": True, "source": meta.get("source"),
            "index_src": meta.get("index_src"), "last_date": meta.get("last_date"),
            "n_codes": meta.get("n_codes"), "float_note": meta.get("float_note"),
            "subs": meta.get("subs")}


def _sector_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if res is None or res.status is None:
        return {"available": False}
    meta = dict(res.meta or {})
    meta.pop("names", None)
    meta["available"] = res.status.mode != MODE_MISSING
    meta["use"] = res.status.use
    return meta


def _val_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if res is None or res.status is None:
        return {"available": False, "cached": False, "n_raw": 0}
    return {"available": res.status.mode != MODE_MISSING, "n_raw": (res.meta or {}).get("n_raw"),
            "use": res.status.use,
            "cached": res.status.use == "valuation_cache"}


def _sector_temp_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    """与生产版同形的 `meta.sector_temp`（source_date/generated_at/n_boards/n_l2）。

    旧消费方（或对表脚本）可能读这四个键；本版内部用的是更详细的 `meta.sector`。
    """
    if res is None or res.status is None or res.status.mode == MODE_MISSING:
        return {"source_date": None, "n_boards": 0, "n_l2": 0}
    meta = res.meta or {}
    if res.status.use != "sector_temp":
        return {"source_date": meta.get("date"), "n_boards": meta.get("n_boards", 0),
                "n_l2": 0, "use": res.status.use}
    return {"source_date": meta.get("date"), "generated_at": meta.get("generated_at"),
            "n_boards": meta.get("n_boards"), "n_l2": meta.get("n_l2")}


def _qual_meta(res: Optional[FactorResult]) -> Dict[str, Any]:
    if res is None or res.status is None:
        return {"available": False}
    return {"available": res.status.mode != MODE_MISSING, "use": res.status.use,
            "n": (res.meta or {}).get("n"), "latest_report": (res.meta or {}).get("latest_report")}


# ============================================================ 落盘
def dumps(payload: Dict[str, Any]) -> str:
    """紧凑 JSON（5580 行约 3.5MB；带缩进会翻三倍，面板每次刷新都要解一遍）。"""
    return json.dumps(payload, ensure_ascii=False)


def write_products(payload: Dict[str, Any], out_dir) -> List[str]:
    """写 latest.json + runs/score_<asof>.json（原子替换），返回落盘路径列表。"""
    from pathlib import Path

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "runs").mkdir(exist_ok=True)
    text = dumps(payload)
    written = []
    for path in (out / "latest.json",
                 out / "runs" / ("score_%s.json" % payload["meta"]["asof"])):
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
        written.append(str(path))
    return written


def asof_from_sources(data_dir, explicit: Optional[str]) -> tuple[str, bool]:
    """打分日：显式 --date 优先；否则取 AMV 库最新日，没有 AMV 就取 track_pool 最新 K 线日。

    返回 (asof, 是否来自数据源)。数据归属日 ≠ 系统日期（跨 0 点补跑会写错），
    所以这里不拿 datetime.now() 当 asof；两边都缺时返回今天 + False，由调用方补一个提示。
    """
    import sqlite3
    from pathlib import Path

    if explicit:
        d = explicit if "-" in explicit else "%s-%s-%s" % (explicit[:4], explicit[4:6], explicit[6:8])
        return d, True

    data = Path(data_dir)
    for name, sql in (("amv_board.db", "SELECT MAX(date) FROM stock_amv"),
                      ("track_pool.db", "SELECT MAX(trade_date) FROM kline")):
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
