# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 纯标准库轻量兜底引擎（`--data-dir` 模式，供无 numpy/pandas 环境回退；完整生产版见 `tools/mainline_v3.py`）。"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

try:
    from .. import _common as _C
except ImportError:
    import _common as _C
from .demo import _mk_cluster, _mk_envelope, _mk_sector_record, _mk_stock_summary_item, _mk_sub_chip, _register_sector_roles

OPEN_ENGINE_VERSION = "ml_v3_open_degraded_1.0"
OPEN_CALIBER = "开源通用降级口径（无 numpy/pandas 时的纯标准库轻量兜底版：仅基础 AMV 份额 + 普通 OHLCV 等权横截面百分位；完整生产公式与精调阈值已随仓开源于 tools/mainline_v3.py，两者口径不同请勿混比）"
_cols = lambda con, tbl: set(_C.table_cols(con, tbl)) if _C.table_exists(con, tbl) else set()
_norm_d = lambda raw: _C.fmt_d10(raw) or str(raw or "").strip()
_fmt_d = lambda nd, dashed: nd if dashed else nd.replace("-", "")
_to_ts = lambda c6: c6 if "." in c6 else f"{c6}.{'BJ' if c6.startswith(('92', '4', '8')) else ('SH' if c6.startswith(('6', '9')) else 'SZ')}"


def _col_dashed(con: sqlite3.Connection, tbl: str, col: str) -> Optional[bool]:
    row = con.execute(f"SELECT {col} FROM {tbl} WHERE {col} IS NOT NULL LIMIT 1").fetchone()
    return ("-" in str(row[0])) if row is not None else None

def _iter_batched(con: sqlite3.Connection, sql_prefix: str, code_col: str, codes: Sequence[str], tail: str = "", params: Sequence[Any] = (), chunk: int = 400):
    if not codes:
        yield from con.execute(sql_prefix + (f" WHERE {tail}" if tail else ""), tuple(params))
        return
    extra = f" AND ({tail})" if tail else ""
    for i in range(0, len(codes), chunk):
        b = codes[i : i + chunk]
        yield from con.execute(f"{sql_prefix} WHERE {code_col} IN ({','.join('?' * len(b))}){extra}", (*b, *params))

def _pct_ranks(values: Sequence[Optional[float]]) -> List[Optional[float]]:
    valid = sorted(((i, float(v)) for i, v in enumerate(values) if v is not None), key=lambda kv: kv[1])
    out: List[Optional[float]] = [None] * len(values)
    n = len(valid)
    if n <= 1:
        if n == 1:
            out[valid[0][0]] = 50.0
        return out
    pos = 0
    while pos < n:
        end = pos + 1
        while end < n and valid[end][1] == valid[pos][1]:
            end += 1
        pct = round(0.5 * (pos + end - 1) / (n - 1) * 100.0, 2)
        for k in range(pos, end):
            out[valid[k][0]] = pct
        pos = end
    return out

def _resolve_asof(data_dir: Path, explicit: Optional[str]) -> Tuple[str, List[str]]:
    if explicit:
        return _norm_d(explicit), []
    for db_name, tbl, col in (("amv_board.db", "daily_total", "date"), ("amv_board.db", "sector_daily", "date"), ("ths_index.db", "index_daily", "date"), ("track_pool.db", "kline", "trade_date")):
        if (db := data_dir / db_name).is_file():
            try:
                with closing(_C.ro_connect(db, row_factory=True)) as con:
                    if _C.table_exists(con, tbl) and (val := con.execute(f"SELECT MAX({col}) FROM {tbl}").fetchone()[0]):
                        return _norm_d(val), []
            except sqlite3.Error:
                pass
    doc = _C.read_json(data_dir / "panel" / "sector_temp_latest.json") or {}
    if isinstance(doc, dict) and doc.get("date"):
        return _norm_d(doc["date"]), []
    today = _C.now_sh().strftime("%Y-%m-%d")
    return today, [f"数据源未提供有效日期，暂按当前日期 {today} 运行"]

def _load_amv_and_regime(data_dir: Path, asof: str, known_codes: Sequence[str] = ()):
    regime: Dict[str, Any] = {"state": "多", "asof": asof, "amv": 0.0, "ma10": 0.0, "pct": 0.0}
    mkt_state3, sec_hist, meta_map, board_closes, flow5, stock_amv, dates_asc = "转换", {}, {}, {}, {}, {}, []
    if not (db := data_dir / "amv_board.db").is_file():
        return regime, mkt_state3, sec_hist, meta_map, board_closes, flow5, stock_amv, dates_asc
    with closing(_C.ro_connect(db, row_factory=True)) as con:
        if _C.table_exists(con, "daily_total"):
            tot = sorted((_norm_d(r[0]), float(r[1])) for r in con.execute("SELECT date, total FROM daily_total") if r[1] is not None and _norm_d(r[0]) <= asof)[-25:]
            dates_asc = [d for d, _ in tot]
            if tot:
                vals = [v for _, v in tot]
                cur, ma10 = vals[-1], sum(vals[-10:]) / len(vals[-10:])
                pct = ((cur / vals[-2] - 1.0) * 100.0) if len(vals) >= 2 and vals[-2] > 0 else 0.0
                st, mkt_state3 = ("多", "多") if (cur > ma10 and pct >= 0.0) else (("空", "空") if (cur < ma10 and pct <= 0.0) else (("多" if cur >= ma10 else "空"), "转换"))
                regime = {"state": st, "asof": tot[-1][0], "amv": round(cur / 1e8, 1) if cur > 1e7 else round(cur, 1), "ma10": round(ma10 / 1e8, 1) if ma10 > 1e7 else round(ma10, 1), "pct": round(pct, 2)}
        if cols := _cols(con, "sector_meta"):
            meta_map = {str(r["code"]): dict(r) for r in con.execute(f"SELECT {', '.join(['level', 'code', 'name'] + [c for c in ('l1', 'exclude', 'is_unmap') if c in cols])} FROM sector_meta")}
        if _C.table_exists(con, "sector_daily") and (sd_d := _col_dashed(con, "sector_daily", "date")) is not None:
            sd_asof = _fmt_d(asof, sd_d)
            if not dates_asc:
                dates_asc = sorted({_norm_d(r[0]) for r in con.execute("SELECT DISTINCT date FROM sector_daily WHERE date <= ? ORDER BY date DESC LIMIT 25", (sd_asof,))})
            sql = "SELECT date, level, code, name, amv, share, d1, d5, d20 FROM sector_daily WHERE level IN ('L2','L3','CONCEPT') AND " + ("date >= ? AND date <= ?" if dates_asc else "date <= ?")
            for r in con.execute(sql, (_fmt_d(dates_asc[0], sd_d), sd_asof) if dates_asc else (sd_asof,)):
                sec_hist.setdefault(str(r["code"]), []).append({"date": _norm_d(r["date"]), "level": str(r["level"]).upper(), "name": str(r["name"] or r["code"]), "amv": float(r["amv"] or 0.0), "share": float(r["share"] or 0.0), "d1": r["d1"], "d5": r["d5"], "d20": r["d20"]})
            for lst in sec_hist.values():
                lst.sort(key=lambda x: x["date"])
        if {"board_code", "date"}.issubset(bcols := _cols(con, "board_flow")) and (targets := sorted(set(sec_hist) | set(known_codes))) and (bf_d := _col_dashed(con, "board_flow", "date")) is not None:
            has_c, has_fm, bf_asof = "close" in bcols, "flow_main" in bcols, _fmt_d(asof, bf_d)
            if not dates_asc:
                dates_asc = sorted({_norm_d(r[0]) for r in con.execute("SELECT DISTINCT date FROM board_flow WHERE board_code = ? AND date <= ? ORDER BY date DESC LIMIT 25", (targets[0], bf_asof))})
            d5_cut = dates_asc[-5] if len(dates_asc) >= 5 else (dates_asc[0] if dates_asc else "")
            sel = ["date", "board_code"] + (["close"] if has_c else []) + (["flow_main"] if has_fm else [])
            tail, tp = ("date >= ? AND date <= ?", (_fmt_d(dates_asc[0], bf_d), bf_asof)) if dates_asc else ("date <= ?", (bf_asof,))
            for r in _iter_batched(con, f"SELECT {', '.join(sel)} FROM board_flow", "board_code", targets, tail, tp):
                d, bc = _norm_d(r["date"]), str(r["board_code"])
                if has_c and r["close"] is not None:
                    board_closes.setdefault(bc, {})[d] = float(r["close"])
                if has_fm and r["flow_main"] is not None and (not d5_cut or d >= d5_cut):
                    flow5[bc] = flow5.get(bc, 0.0) + float(r["flow_main"])
        if _C.table_exists(con, "stock_amv") and (sa_d := _col_dashed(con, "stock_amv", "date")) is not None:
            if (lr := con.execute("SELECT MAX(date) FROM stock_amv WHERE date <= ?", (_fmt_d(asof, sa_d),)).fetchone()) and lr[0]:
                sa_norm = _norm_d(lr[0])
                for r in con.execute("SELECT stock, amv FROM stock_amv WHERE date = ? AND amv IS NOT NULL", (lr[0],)):
                    stock_amv.setdefault(str(r["stock"]).zfill(6), {})[sa_norm] = float(r["amv"])
    return regime, mkt_state3, sec_hist, meta_map, board_closes, flow5, stock_amv, dates_asc

def _load_boards_and_members(data_dir: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]], Dict[str, List[str]]]:
    boards, b_mem, c_mem = {}, {}, {}
    if not (db := data_dir / "ths_board.db").is_file():
        return boards, b_mem, c_mem
    with closing(_C.ro_connect(db, row_factory=True)) as con:
        if cols := _cols(con, "board"):
            has_l1, has_sw = "l1" in cols, "sw_level" in cols
            for r in con.execute("SELECT * FROM board"):
                if code := str((rd := dict(r)).get("code") or ""):
                    boards[code] = {"code": code, "name": str(rd.get("name") or code), "level": "L3" if (has_sw and rd.get("sw_level") == 3) else "L2", "l1": str(rd.get("l1") or "") if has_l1 else ""}
        if _C.table_exists(con, "concept"):
            for r in con.execute("SELECT code, name FROM concept"):
                if code := str(r[0] or ""):
                    boards[code] = {"code": code, "name": str(r[1] or code), "level": "CONCEPT", "l1": "题材"}
        for tbl, col, dst in (("board_member", "board_code", b_mem), ("concept_member", "concept_code", c_mem)):
            if _C.table_exists(con, tbl):
                for r in con.execute(f"SELECT {col}, stock FROM {tbl}"):
                    dst.setdefault(str(r[0]), []).append(str(r[1]).zfill(6))
    for dm in (b_mem, c_mem):
        for m in dm.values():
            m[:] = sorted(set(m))
    return boards, b_mem, c_mem

def _load_index_closes(data_dir: Path, asof: str, target_codes: Sequence[str] = (), min_date: str = "") -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    if not (db := data_dir / "ths_index.db").is_file():
        return out
    with closing(_C.ro_connect(db, row_factory=True)) as con:
        if not {"date", "code", "c"}.issubset(_cols(con, "index_daily")) or (idx_d := _col_dashed(con, "index_daily", "date")) is None:
            return out
        idx_asof = _fmt_d(asof, idx_d)
        if not min_date:
            bd = sorted({_norm_d(r[0]) for r in con.execute("SELECT DISTINCT date FROM index_daily WHERE code IN ('000001.SH','000300.SH') AND date <= ? ORDER BY date DESC LIMIT 25", (idx_asof,))})
            min_date = bd[-25:][0] if bd else ""
        tail, tp = ("date >= ? AND date <= ? AND c IS NOT NULL", (_fmt_d(min_date, idx_d), idx_asof)) if min_date else ("date <= ? AND c IS NOT NULL", (idx_asof,))
        for r in _iter_batched(con, "SELECT date, code, c FROM index_daily", "code", sorted(set(target_codes) | {"000300.SH", "000001.SH"}), tail, tp):
            out.setdefault(str(r["code"]), {})[_norm_d(r["date"])] = float(r["c"])
    return out

def _load_ohlcv(data_dir: Path, asof: str, member_codes: Sequence[str], warnings: List[str]):
    series: Dict[str, List[Tuple[str, float, float, Optional[float]]]] = {}
    float_sh, pool_names, pool_ts = {}, {}, {}
    if not (db := data_dir / "track_pool.db").is_file():
        return series, float_sh, pool_names
    with closing(_C.ro_connect(db, row_factory=True)) as con:
        if "ts_code" in (pcols := _cols(con, "pool")):
            has_nm = "name" in pcols
            for r in con.execute("SELECT ts_code, name FROM pool" if has_nm else "SELECT ts_code FROM pool"):
                c6 = (ts := str(r["ts_code"])).split(".")[0].zfill(6)
                pool_ts[c6] = ts
                if has_nm and r["name"]:
                    pool_names[c6] = str(r["name"])
        if {"ts_code", "float_shares"}.issubset(_cols(con, "float_anchor")):
            for r in con.execute("SELECT ts_code, float_shares FROM float_anchor WHERE float_shares > 0"):
                c6 = (ts := str(r[0])).split(".")[0].zfill(6)
                float_sh[c6] = float(r[1]); pool_ts.setdefault(c6, ts)
        kcols = _cols(con, "kline")
        if not {"ts_code", "trade_date", "close"}.issubset(kcols) or (sample := con.execute("SELECT ts_code, trade_date FROM kline WHERE trade_date IS NOT NULL LIMIT 1").fetchone()) is None:
            return series, float_sh, pool_names
        k_d, has_dot = "-" in str(sample["trade_date"]), "." in str(sample["ts_code"])
        k_asof = _fmt_d(asof, k_d)
        anchors = list(dict.fromkeys([ac if has_dot else ac.split(".")[0] for ac in ("000001.SZ", "600519.SH", "300750.SZ")] + [str(sample["ts_code"])] + list(pool_ts.values())[:3]))
        raw_dates = sorted({_norm_d(r[0]) for ac in anchors for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 25", (ac, k_asof))})
        if len(raw_dates) < 10 and len(pool_ts) <= 100:
            raw_dates = sorted({_norm_d(r[0]) for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE trade_date <= ?", (k_asof,))})
        if not raw_dates:
            return series, float_sh, pool_names
        keep, min_n, max_n = set(raw_dates[-25:]), raw_dates[-25:][0], raw_dates[-1]
        has_pct, has_amt = "pct_chg" in kcols, "amount" in kcols
        target_ts = sorted({pool_ts.get(c6) or (_to_ts(c6) if has_dot else c6) for c6 in member_codes})
        factors: Dict[Tuple[str, str], Tuple[float, float]] = {}
        has_fac = _C.table_exists(con, "factor")
        if has_fac and (f_d := _col_dashed(con, "factor", "trade_date")) is not None:
            for r in _iter_batched(con, "SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor", "ts_code", target_ts, "trade_date >= ? AND trade_date <= ?", (_fmt_d(min_n, f_d), _fmt_d(max_n, f_d))):
                if r[2] is not None and r[3] is not None:
                    factors[(str(r[0]), _norm_d(r[1]))] = (float(r[2]), float(r[3]))
        elif not has_fac:
            warnings.append("track_pool.db 缺 factor 表，OHLCV 收益按未复权收盘近似")
        sel = "ts_code, trade_date, close" + (", amount" if has_amt else "") + (", pct_chg" if has_pct else "")
        for r in _iter_batched(con, f"SELECT {sel} FROM kline", "ts_code", target_ts, "trade_date >= ? AND trade_date <= ? AND close IS NOT NULL", (_fmt_d(min_n, k_d), k_asof)):
            if (d := _norm_d(r["trade_date"])) not in keep:
                continue
            ts, cl = str(r["ts_code"]), float(r["close"])
            if has_fac and (ts, d) in factors:
                sc, off = factors[(ts, d)]
                cl = cl * sc + off
            if cl > 0:
                series.setdefault(ts.split(".")[0].zfill(6), []).append((d, cl, float(r["amount"] or 0.0) if has_amt else 0.0, float(r["pct_chg"]) if (has_pct and r["pct_chg"] is not None) else None))
    for c6, bars in series.items():
        bars.sort(key=lambda b: b[0])
        series[c6] = [(d, cl, amt, (cl / bars[i - 1][1] - 1.0) * 100.0 if (pct is None and i > 0 and bars[i - 1][1] > 0) else pct) for i, (d, cl, amt, pct) in enumerate(bars)]
    return series, float_sh, pool_names

def _series_metrics(closes_by_date: Dict[str, float]) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    pts = [v for _, v in sorted(closes_by_date.items())][-20:]
    if not pts or pts[-1] <= 0:
        return None, None, None, None
    c_now, hi20 = pts[-1], max(pts)
    ret = lambda k: ((c_now / pts[-k] - 1.0) * 100.0) if len(pts) >= k and pts[-k] > 0 else None
    return ret(2), ret(6), ret(11), (((c_now / hi20 - 1.0) * 100.0) if hi20 > 0 else None)

def _member_stats(members: Sequence[str], ohlcv, stock_amv, float_sh, names, asof: str) -> Dict[str, Any]:
    rets_5d, rets_1d, lead_c, mid_c, weak_c = [], [], [], [], []
    zt_cnt = zt_5d = 0
    amv_now = {c6: (dm[asof] if asof in dm else dm[max(dm)]) for c6 in members if (dm := stock_amv.get(c6))}
    sec_amv = sum(amv_now.values())
    for c6 in members:
        if not (bars := ohlcv.get(c6)):
            continue
        closes, r1 = [b[1] for b in bars], bars[-1][3]
        c_now = closes[-1]
        if r1 is not None:
            rets_1d.append(r1); zt_cnt += int(r1 >= 9.8)
        r5 = ((c_now / closes[-6] - 1.0) * 100.0) if len(closes) >= 6 and closes[-6] > 0 else None
        if r5 is not None:
            rets_5d.append(r5)
        r15 = ((c_now / closes[-16] - 1.0) * 100.0) if len(closes) >= 16 and closes[-16] > 0 else (r5 or 0.0)
        zt15 = sum(1 for b in bars[-15:] if b[3] is not None and b[3] >= 9.8)
        zt_5d += sum(1 for b in bars[-5:] if b[3] is not None and b[3] >= 9.8)
        streak = 0
        for b in reversed(bars):
            if b[3] is None or b[3] < 9.8:
                break
            streak += 1
        ma20 = sum(closes[-20:]) / len(closes[-20:])
        bias20 = ((c_now / ma20 - 1.0) * 100.0) if ma20 > 0 else 0.0
        is_mic = bool((fs := float_sh.get(c6, 0.0)) > 0 and (c_now * fs / 1e8) < 40.0)
        rel_w = (amv_now[c6] / sec_amv * 100.0) if (sec_amv > 0 and c6 in amv_now) else (min(25.0, bars[-1][2] / 1e8) if bars[-1][2] > 0 else 0.0)
        nm = names.get(c6, c6)
        if zt15 >= 1 or r15 >= 8.0:
            lead_c.append((zt15, r15, {"code6": c6, "name": nm, "streak": streak, "zt_15d": zt15, "ret_15d": round(r15, 2), "pct": round(r1 or 0.0, 2), "leader_ew20": 0.5, "is_micro_cap": is_mic}))
        if bias20 >= 0.0 and rel_w > 0:
            mid_c.append((rel_w, {"code6": c6, "name": nm, "rel_w_pct": round(rel_w, 2), "ret_15d": round(r15, 2), "pct": round(r1 or 0.0, 2), "leader_ew20": 0.5, "bias_ma20": round(bias20, 2)}))
        elif bias20 < -3.0:
            weak_c.append(c6)
    leaders = [t[2] for t in sorted(lead_c, key=lambda t: (-t[0], -t[1], t[2]["code6"]))[:3]]
    lcodes = {x["code6"] for x in leaders}
    core_mids = [t[1] for t in sorted(mid_c, key=lambda t: (-t[0], t[1]["code6"])) if t[1]["code6"] not in lcodes][:3]
    ex_br = None
    if base := sorted(rets_5d or rets_1d):
        trimmed = base[:-2] if len(base) >= 5 else (base[:-1] if len(base) >= 3 else base)
        ex_br = sum(1 for x in trimmed if x > 0.0) / len(trimmed)
    return {"ew_1d": (sum(rets_1d) / len(rets_1d)) if rets_1d else None, "ew_5d": (sum(rets_5d) / len(rets_5d)) if rets_5d else None, "zt_cnt": zt_cnt, "zt_cnt_5d": zt_5d, "ex_breadth": ex_br, "leaders": leaders, "core_mids": core_mids, "weak_codes": weak_c}


def _cluster_concepts(concept_secs: List[Dict[str, Any]], concept_members: Dict[str, List[str]]) -> Tuple[List[Dict[str, Any]], Dict[str, str], Set[str]]:
    active = [s for s in concept_secs if s["grade"] in ("S", "A", "B") and concept_members.get(s["code"])]
    if not active:
        return [], {}, set()
    sets, by_code, codes = {s["code"]: set(concept_members[s["code"]]) for s in active}, {s["code"]: s for s in active}, [s["code"] for s in active]
    adj, parasites = {c: set() for c in codes}, set()
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            if (u := len(sets[a] | sets[b])) and (jacc := len(sets[a] & sets[b]) / u) >= 0.50:
                adj[a].add(b); adj[b].add(a)
                if jacc >= 0.75:
                    parasites.add(b if by_code[a]["mainline_score"] >= by_code[b]["mainline_score"] else a)
    visited, clusters, c2c = set(), [], {}
    for code in codes:
        if code in visited:
            continue
        comp, stack = [], [code]
        visited.add(code)
        while stack:
            comp.append(cur := stack.pop())
            for nxt in adj[cur] - visited:
                visited.add(nxt); stack.append(nxt)
        secs = [by_code[c] for c in comp]
        rep = max(secs, key=lambda x: float(x["mainline_score"]))
        cid = f"CL_{rep['code']}"
        clusters.append(_mk_cluster(cid, secs, rep.get("macro_theme_id") or "", rep.get("macro_theme_name") or ""))
        for c in comp:
            c2c[c] = cid
    clusters.sort(key=lambda cl: -float(cl["max_score"]))
    return clusters, c2c, parasites

def _classify_sector(score: float, crowd_warn: bool, r: Dict[str, Any]) -> Tuple[str, str, str, str, str, int, int, str, str]:
    if r["dd_20h"] <= -8.0 or (r["ex_ret_5d"] < -3.0 and r["amv_state"] == "空"):
        return "C", "BROKEN", "走坏", "broken", "TRUE_BROKEN", 3, 1, "趋势破位型C", "开源降级口径：20日回撤或相对超额走弱触发走坏C"
    if score >= 80.0:
        return ("S", "MAIN_ACCEL", "拥挤", "accel", "CROWDED_WARN", 0, 0, "", "开源降级口径：S级高强度且短线拥挤分偏高") if crowd_warn else ("S", "MAIN_ACCEL", "主升", "accel", "MAIN_UP", 0, 0, "", "开源降级口径：S级主升（5日超额与份额迁移居前）")
    if score >= 65.0:
        if r["pct"] < 0 and r["ex_ret_5d"] > 0:
            return "A", "PULLBACK", "回调", "pullback", "BENIGN_PULLBACK", 0, 0, "", "开源降级口径：A级缩量良性回调"
        return ("A", "MAIN_ACCEL", "主升", "accel", "MAIN_UP", 0, 0, "", "开源降级口径：A级主升发酵") if (r["d5_pp"] > 0 and r["ex_topK_breadth"] >= 0.5) else ("A", "WATCH", "起势", "watch", "EMERGING", 0, 0, "", "开源降级口径：A级起势观察")
    if score >= 50.0:
        return ("B", "PULLBACK", "回调", "pullback", "BENIGN_PULLBACK", 0, 0, "", "开源降级口径：B级跟踪观察") if r["pct"] < 0 else ("B", "WATCH", "起势", "watch", "EMERGING", 0, 0, "", "开源降级口径：B级跟踪观察")
    return "D", "NON", "平淡", "watch", "PASSIVE_FADED_D", 0, 0, "", "开源降级口径：强度低于主线门槛"

def build_degraded_payload(data_dir: Path, asof: Optional[str] = None) -> Dict[str, Any]:
    """基于 `--data-dir` 基础 AMV + OHLCV 指标生成纯标准库兜底版 v3 JSON（完整生产版请用 `tools/mainline_v3.py`）。"""
    if not (ddir := data_dir.expanduser().resolve()).is_dir():
        raise FileNotFoundError(f"数据目录不存在：{ddir}")
    day, warnings = _resolve_asof(ddir, asof)
    boards_ths, board_members, concept_members = _load_boards_and_members(ddir)
    regime, mkt_state3, sec_hist, meta_map, board_closes, flow5_map, stock_amv_map, dates_asc = _load_amv_and_regime(ddir, day, known_codes=list(boards_ths))
    all_codes = sorted(set(sec_hist) | set(boards_ths))
    idx_closes = _load_index_closes(ddir, day, target_codes=all_codes, min_date=dates_asc[0] if dates_asc else "")
    temp_doc = _C.read_json(ddir / "panel" / "sector_temp_latest.json") or {}
    temp_pct = {str(b["code"]): float(b["pct"]) for b in (temp_doc.get("boards") or []) if isinstance(b, dict) and b.get("code") and b.get("pct") is not None} if isinstance(temp_doc, dict) else {}
    ohlcv, float_sh, pool_names = _load_ohlcv(ddir, day, sorted({c for m in (*board_members.values(), *concept_members.values()) for c in m}), warnings)
    sn_raw = (_C.read_json(ddir / "stock_names.json") or {}).get("names")
    names = {**pool_names, **({str(k).zfill(6): str(v) for k, v in sn_raw.items() if v} if isinstance(sn_raw, dict) else {})}
    if not ohlcv:
        warnings.append("track_pool.db 缺失或无 OHLCV 日线：去头广度与个股龙头/中军已降级为空")
    if not idx_closes and not board_closes:
        warnings.append("ths_index.db 与 board_flow 均不可用：板块涨跌优先回退成分等权或 AMV 环比")

    candidates: Dict[str, Dict[str, Any]] = {}
    for code in all_codes:
        if (m := meta_map.get(code) or {}).get("exclude") or m.get("is_unmap"):
            continue
        hist, binfo = sec_hist.get(code) or [], boards_ths.get(code) or {}
        lv = hist[-1]["level"] if hist else binfo.get("level", "L2")
        nm = (hist[-1]["name"] if hist else "") or binfo.get("name") or code
        candidates[code] = {"code": code, "name": nm, "level": lv, "l1": str(m.get("l1") or binfo.get("l1") or ("题材" if lv == "CONCEPT" else "")), "hist": hist}
    if not candidates:
        raise ValueError(f"在 {ddir} 未找到任何可用板块（amv_board.db 与 ths_board.db 均为空）")

    bench_5d = bench_10d = None
    for bc in ("000300.SH", "000001.SH"):
        if bc in idx_closes and (bench_5d := _series_metrics(idx_closes[bc])[1]) is not None:
            bench_10d = _series_metrics(idx_closes[bc])[2]
            break
    if bench_5d is None and ohlcv:
        r5s = [(b[-1][1] / b[-6][1] - 1.0) * 100.0 for b in ohlcv.values() if len(b) >= 6 and b[-6][1] > 0]
        bench_5d = (sum(r5s) / len(r5s)) if r5s else 0.0
    bench_5d, bench_10d = bench_5d or 0.0, bench_10d or 0.0

    raw_rows = []
    for code, info in sorted(candidates.items()):
        hist = info["hist"]
        members = (concept_members if info["level"] == "CONCEPT" else board_members).get(code, [])
        ms = _member_stats(members, ohlcv, stock_amv_map, float_sh, names, day)
        pct_1d, ret_5d, ret_10d, dd_20h = _series_metrics(idx_closes.get(code) or board_closes.get(code) or {})
        if pct_1d is None:
            pct_1d = temp_pct.get(code) if temp_pct.get(code) is not None else ms["ew_1d"]
        if pct_1d is None and len(hist) >= 2 and hist[-2]["amv"] > 0:
            pct_1d = (hist[-1]["amv"] / hist[-2]["amv"] - 1.0) * 100.0
        if ret_5d is None:
            ret_5d = ms["ew_5d"] if ms["ew_5d"] is not None else (((hist[-1]["amv"] / hist[-6]["amv"] - 1.0) * 100.0) if len(hist) >= 6 and hist[-6]["amv"] > 0 else None)
        d5_pp, d20_pp, amv_state = None, None, "多"
        if hist:
            lh = hist[-1]
            d5_pp = float(lh["d5"]) * 100.0 if lh.get("d5") is not None else ((lh["share"] - hist[-6]["share"]) * 100.0 if len(hist) >= 6 else None)
            d20_pp = float(lh["d20"]) * 100.0 if lh.get("d20") is not None else ((lh["share"] - hist[-20]["share"]) * 100.0 if len(hist) >= 20 else None)
            if amvs := [h["amv"] for h in hist[-10:] if h["amv"] is not None]:
                amv_state = "多" if lh["amv"] >= (sum(amvs) / len(amvs)) else "空"
        ex_5d = (ret_5d - bench_5d) if ret_5d is not None else (d5_pp * 5.0 if d5_pp is not None else 0.0)
        raw_rows.append({"code": code, "name": info["name"], "level": info["level"], "l1": info["l1"], "n_members": len(members), "pct": float(pct_1d or 0.0), "ex_ret_5d": float(ex_5d), "ex_ret_10d": float((ret_10d - bench_10d) if ret_10d is not None else ex_5d * 1.4), "dd_20h": float(dd_20h if dd_20h is not None else (-1.0 if ex_5d >= 0 else -6.0)), "d5_pp": float(d5_pp or 0.0), "d20_pp": float(d20_pp or 0.0), "amv_state": amv_state, "flow_main_wan": float(flow5_map.get(code, 0.0)), "zt_cnt": int(ms["zt_cnt"]), "zt_cnt_5d": int(ms["zt_cnt_5d"]), "ex_topK_breadth": float(ms["ex_breadth"] if ms["ex_breadth"] is not None else (0.6 if ex_5d > 0 else 0.35)), "leaders": ms["leaders"], "core_mids": ms["core_mids"], "weak_codes": ms["weak_codes"]})

    ranked = [_pct_ranks(col) if len({v for v in col if v is not None}) >= 2 else None for col in ([r[k] for r in raw_rows] for k in ("ex_ret_5d", "d5_pp", "ex_topK_breadth", "zt_cnt_5d"))]
    p_ex, p_pct = ranked[0] or [50.0] * len(raw_rows), _pct_ranks([r["pct"] for r in raw_rows])
    sectors, by_code, sector_roles, stock_summary = [], {}, {}, {}
    weak_role = {"tier": "TIER3_WEAK_LAGGARD", "label": "弱", "key": "weak", "reason": "开源降级：跌破MA20（弱势掉队）", "is_micro_cap": False}
    for idx, r in enumerate(raw_rows):
        comps = [col[idx] for col in ranked if col is not None and col[idx] is not None]
        score = round(sum(comps) / len(comps), 2) if comps else 50.0
        crowd = round(0.6 * (p_ex[idx] or 50.0) + 0.4 * (p_pct[idx] or 50.0), 1)
        crowd_warn = bool(crowd >= 85.0 and r["pct"] > 2.0)
        grade, state, label, bkey, lc, cd, c_type, c_name, reason = _classify_sector(score, crowd_warn, r)
        ech_lbl, ech_val = ("梯队齐涨", 82.0) if (r["leaders"] and r["core_mids"]) else (("龙头独行", 64.0) if r["leaders"] else (("中军带队", 66.0) if r["core_mids"] else ("无梯队", 0.0)))
        rec_full, compact = _mk_sector_record(code=r["code"], name=r["name"], level=r["level"], l1=r["l1"], grade=grade, state=state, label=label, badge_key=bkey, reason=reason, score=score, pct=r["pct"], amv_state=r["amv_state"], d5_pp=r["d5_pp"], d20_pp=r["d20_pp"], ex_ret_5d=r["ex_ret_5d"], ex_ret_10d=r["ex_ret_10d"], dd_20h=r["dd_20h"], flow_ratio_5d=0.0, flow_main_wan=r["flow_main_wan"], zt_cnt=r["zt_cnt"], zt_cnt_5d=r["zt_cnt_5d"], breadth=r["ex_topK_breadth"], amv_breadth=r["ex_topK_breadth"], days_in_pool=1 if grade in ("S", "A", "B") else 0, cooldown_left=cd, n_members=r["n_members"], lifecycle_stage=lc, crowd_score=crowd, crowd_warn=crowd_warn, echelon_health=ech_val, echelon_label=ech_lbl, leaders=r["leaders"], core_mids=r["core_mids"], c_type=c_type, c_type_name=c_name)
        by_code[r["code"]] = compact
        if grade in ("S", "A", "B", "C"):
            sectors.append(rec_full)
        _register_sector_roles(rec_full, r["leaders"], r["core_mids"], sector_roles, stock_summary, lambda x, _m: f"开源降级：15日{x['zt_15d']}涨停/涨幅{x['ret_15d']:.1f}%", lambda x: f"开源降级：占比{x['rel_w_pct']:.2f}%且站上MA20")
        for wc in r["weak_codes"]:
            stock_summary.setdefault(wc, _mk_stock_summary_item(rec_full, weak_role, is_leader=False, is_mid=False, any_broken_c=(grade == "C")))

    sectors.sort(key=lambda s: (-float(s["mainline_score"]), s["code"]))
    macro_themes = _build_macro_themes(sectors, by_code, mkt_state3)
    for item in stock_summary.values():
        if b_info := by_code.get(item.get("best_ml_code") or ""):
            item["macro_theme_id"], item["macro_theme_name"] = b_info.get("macro_theme_id") or "", b_info.get("macro_theme_name") or ""
    clusters, c2c, parasites = _cluster_concepts([s for s in sectors if s["level"] == "CONCEPT"], concept_members)
    theme_by_id = {th["theme_id"]: th for th in macro_themes}
    for pc in parasites:
        if pc in by_code:
            by_code[pc]["is_parasite"] = True
            if (tid := by_code[pc].get("macro_theme_id") or "") in theme_by_id:
                theme_by_id[tid]["folded_parasite_concepts"].append(by_code[pc]["name"])
    for s in sectors:
        if s["code"] in parasites:
            s["is_parasite"] = True
    return _mk_envelope(engine_ver=OPEN_ENGINE_VERSION, demo=False, mode="degraded", day=day, regime=regime, mkt_state3=mkt_state3, caliber=OPEN_CALIBER, cluster_method="Open_Jaccard_Cluster_v1", warnings=warnings, macro_themes=macro_themes, sectors=sectors, by_code=by_code, sector_roles=sector_roles, stock_summary=stock_summary, concept_clusters=clusters, concept_to_cluster=c2c, parasite_n=len(parasites))

def _build_macro_themes(sectors: List[Dict[str, Any]], by_code: Dict[str, Dict[str, Any]], mkt_state3: str) -> List[Dict[str, Any]]:
    active = [s for s in sectors if s["grade"] in ("S", "A", "B")] if mkt_state3 != "空" else []
    if not active:
        return []
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in active:
        groups.setdefault(s["name"] if (gkey := s.get("l1") or s["name"]) == "题材" else gkey, []).append(s)
    themes = []
    for idx, (gname, grp) in enumerate(sorted(groups.items(), key=lambda kv: (-max(x["mainline_score"] for x in kv[1]), kv[0]))[:6], 1):
        tid, gs = f"TH_{idx:02d}", sorted(grp, key=lambda x: -float(x["mainline_score"]))
        lead, (l2s, l3s, cons) = gs[0], ([_mk_sub_chip(s) for s in gs if s["level"] == lv] for lv in ("L2", "L3", "CONCEPT"))
        tname = f"{gname}·{lead['name']}" if gname != lead["name"] else lead["name"]
        u40, micro, mids, seen, lc_counts = [], [], [], set(), {}
        for s in gs:
            s["macro_theme_id"], s["macro_theme_name"] = tid, tname
            if s["code"] in by_code:
                by_code[s["code"]]["macro_theme_id"], by_code[s["code"]]["macro_theme_name"] = tid, tname
            lc_counts[s["lifecycle_stage"]] = lc_counts.get(s["lifecycle_stage"], 0) + 1
            for x in s.get("leaders") or []:
                if x["code6"] not in seen:
                    seen.add(x["code6"]); (micro if x.get("is_micro_cap") else u40).append(dict(x, from_sector=s["name"]))
            for x in s.get("core_mids") or []:
                if x["code6"] not in seen:
                    seen.add(x["code6"]); mids.append(dict(x, from_sector=s["name"]))
        avg_ex5 = round(sum(float(s["ex_ret_5d"]) for s in gs[:3]) / min(3, len(gs)), 2)
        themes.append({"theme_id": tid, "rank": idx, "theme_name": tname, "mother_concept": cons[0]["name"] if cons else lead["name"], "core_l2": l2s[0]["name"] if l2s else lead["name"], "theme_grade": lead["grade"], "theme_score": round(lead["mainline_score"], 1), "theme_pct": round(sum(float(s["pct"]) for s in gs[:3]) / min(3, len(gs)), 2), "lifecycle_stage": lead["lifecycle_stage"], "lifecycle_cn": lead["lifecycle_cn"], "lifecycle_counts": lc_counts, "crowd_score": lead["crowd_score"], "crowd_warn": lead["crowd_warn"], "echelon_health": lead["echelon_health"], "echelon_label": lead["echelon_label"], "ex_topK_breadth": lead["ex_topK_breadth"], "top3_ret_5d": avg_ex5, "top3_ex_ret_5d": avg_ex5, "n_sectors": len(gs), "l2_sectors": l2s, "l3_sectors": l3s, "core_concepts": cons, "folded_parasite_concepts": [], "u40_leaders": u40[:6], "micro_cap_leaders": micro[:4], "core_mids": mids[:6]})
    return themes
