# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 通用开源降级计算引擎（`--data-dir` 模式，纯标准库）。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .contract import DOCUMENT_TYPE, LIFECYCLE_META, SCHEMA_VERSION
from .demo import _count_grades_and_lifecycle, _mk_cluster, _mk_stock_summary_item, _mk_sub_chip

OPEN_ENGINE_VERSION = "ml_v3_open_degraded_1.0"
OPEN_CALIBER = (
    "开源通用降级口径（仅基础 AMV 份额 + 普通 OHLCV 等权横截面百分位；"
    "不含私有 track_data 与生产精调阈值，不可与生产版直接混比）"
)


def _ro(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _table_cols(con: sqlite3.Connection, name: str) -> Set[str]:
    return {str(r[1]) for r in con.execute(f"PRAGMA table_info({name})").fetchall()} if _has_table(con, name) else set()


def _norm_date(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = s.replace("-", "")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if (len(digits) >= 8 and digits[:8].isdigit()) else s


def _d8(ds: str) -> str:
    return ds.replace("-", "")


def _to_ts_code(c6: str) -> str:
    if "." in c6:
        return c6
    if c6.startswith(("92", "4", "8")):
        return f"{c6}.BJ"
    return f"{c6}.{'SH' if c6.startswith(('6', '9')) else 'SZ'}"


def _col_is_dashed(con: sqlite3.Connection, tbl: str, col: str) -> Optional[bool]:
    row = con.execute(f"SELECT {col} FROM {tbl} WHERE {col} IS NOT NULL LIMIT 1").fetchone()
    return ("-" in str(row[0])) if row is not None else None


def _fmt_date(norm_d: str, dashed: bool) -> str:
    return norm_d if dashed else _d8(norm_d)


def _iter_batched_rows(
    con: sqlite3.Connection, sql_prefix: str, code_col: str, codes: Sequence[str],
    tail_sql: str = "", tail_params: Sequence[Any] = (), chunk_size: int = 400,
):
    if not codes:
        yield from con.execute(sql_prefix + (f" WHERE {tail_sql}" if tail_sql else ""), tuple(tail_params))
        return
    extra = f" AND ({tail_sql})" if tail_sql else ""
    for i in range(0, len(codes), chunk_size):
        batch = codes[i : i + chunk_size]
        yield from con.execute(f"{sql_prefix} WHERE {code_col} IN ({','.join('?' * len(batch))}){extra}", (*batch, *tail_params))


def _pct_ranks(values: Sequence[Optional[float]]) -> List[Optional[float]]:
    valid = [(i, float(v)) for i, v in enumerate(values) if v is not None]
    out: List[Optional[float]] = [None] * len(values)
    n = len(valid)
    if n <= 1:
        if n == 1:
            out[valid[0][0]] = 50.0
        return out
    valid.sort(key=lambda kv: kv[1])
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
    warnings: List[str] = []
    if explicit:
        return _norm_date(explicit), warnings
    for db_name, tbl, sql in (
        ("amv_board.db", "daily_total", "SELECT MAX(date) FROM daily_total"),
        ("amv_board.db", "sector_daily", "SELECT MAX(date) FROM sector_daily"),
        ("ths_index.db", "index_daily", "SELECT MAX(date) FROM index_daily"),
        ("track_pool.db", "kline", "SELECT MAX(trade_date) FROM kline"),
    ):
        db = data_dir / db_name
        if not db.is_file():
            continue
        try:
            con = _ro(db)
            try:
                if _has_table(con, tbl) and (val := con.execute(sql).fetchone()[0]):
                    return _norm_date(val), warnings
            finally:
                con.close()
        except sqlite3.Error:
            pass
    temp_p = data_dir / "panel" / "sector_temp_latest.json"
    if temp_p.is_file():
        try:
            doc = json.loads(temp_p.read_text(encoding="utf-8"))
            if doc.get("date"):
                return _norm_date(doc["date"]), warnings
        except (OSError, ValueError):
            pass
    today = datetime.now().strftime("%Y-%m-%d")
    warnings.append(f"数据源未提供有效日期，暂按当前日期 {today} 运行")
    return today, warnings


def _load_amv_and_regime(data_dir: Path, asof: str, known_board_codes: Sequence[str] = ()):
    db = data_dir / "amv_board.db"
    regime: Dict[str, Any] = {"state": "多", "asof": asof, "amv": 0.0, "ma10": 0.0, "pct": 0.0}
    mkt_state3 = "转换"
    sec_hist: Dict[str, List[Dict[str, Any]]] = {}
    meta_map: Dict[str, Dict[str, Any]] = {}
    board_closes: Dict[str, Dict[str, float]] = {}
    board_flow_5d: Dict[str, float] = {}
    stock_amv_hist: Dict[str, Dict[str, float]] = {}
    dates_asc: List[str] = []
    if not db.is_file():
        return regime, mkt_state3, sec_hist, meta_map, board_closes, {"flow5": board_flow_5d}, dates_asc

    con = _ro(db)
    try:
        if _has_table(con, "daily_total"):
            tot_rows = sorted(
                (_norm_date(r[0]), float(r[1]))
                for r in con.execute("SELECT date, total FROM daily_total")
                if r[1] is not None and _norm_date(r[0]) <= asof
            )[-25:]
            dates_asc = [d for d, _ in tot_rows]
            if tot_rows:
                vals = [v for _, v in tot_rows]
                cur, ma10 = vals[-1], sum(vals[-10:]) / len(vals[-10:])
                pct = ((cur / vals[-2] - 1.0) * 100.0) if len(vals) >= 2 and vals[-2] > 0 else 0.0
                st, mkt_state3 = ("多", "多") if (cur > ma10 and pct >= 0.0) else (("空", "空") if (cur < ma10 and pct <= 0.0) else (("多" if cur >= ma10 else "空"), "转换"))
                regime = {
                    "state": st, "asof": tot_rows[-1][0],
                    "amv": round(cur / 1e8, 1) if cur > 1e7 else round(cur, 1),
                    "ma10": round(ma10 / 1e8, 1) if ma10 > 1e7 else round(ma10, 1), "pct": round(pct, 2),
                }

        if _has_table(con, "sector_meta"):
            cols = _table_cols(con, "sector_meta")
            sel = ["level", "code", "name"] + [c for c in ("l1", "exclude", "is_unmap") if c in cols]
            for r in con.execute(f"SELECT {', '.join(sel)} FROM sector_meta"):
                rd = dict(r)
                meta_map[str(rd["code"])] = rd

        if _has_table(con, "sector_daily") and (sd_dashed := _col_is_dashed(con, "sector_daily", "date")) is not None:
            sd_asof = _fmt_date(asof, sd_dashed)
            if not dates_asc:
                dates_asc = sorted({_norm_date(r[0]) for r in con.execute("SELECT DISTINCT date FROM sector_daily WHERE date <= ? ORDER BY date DESC LIMIT 25", (sd_asof,))})
            if dates_asc:
                rows = con.execute("SELECT date, level, code, name, amv, share, d1, d5, d20 FROM sector_daily WHERE date >= ? AND date <= ? AND level IN ('L2','L3','CONCEPT')", (_fmt_date(dates_asc[0], sd_dashed), sd_asof)).fetchall()
            else:
                rows = con.execute("SELECT date, level, code, name, amv, share, d1, d5, d20 FROM sector_daily WHERE date <= ? AND level IN ('L2','L3','CONCEPT')", (sd_asof,)).fetchall()
            for r in rows:
                sec_hist.setdefault(str(r["code"]), []).append({
                    "date": _norm_date(r["date"]), "level": str(r["level"]).upper(), "name": str(r["name"] or r["code"]),
                    "amv": float(r["amv"] or 0.0), "share": float(r["share"] or 0.0), "d1": r["d1"], "d5": r["d5"], "d20": r["d20"],
                })
            for lst in sec_hist.values():
                lst.sort(key=lambda x: x["date"])

        if _has_table(con, "board_flow"):
            cols = _table_cols(con, "board_flow")
            target_boards = sorted(set(sec_hist) | set(known_board_codes))
            if {"board_code", "date"}.issubset(cols) and target_boards and (bf_dashed := _col_is_dashed(con, "board_flow", "date")) is not None:
                has_close, has_fm, bf_asof = "close" in cols, "flow_main" in cols, _fmt_date(asof, bf_dashed)
                if not dates_asc:
                    dates_asc = sorted({_norm_date(r[0]) for r in con.execute("SELECT DISTINCT date FROM board_flow WHERE board_code = ? AND date <= ? ORDER BY date DESC LIMIT 25", (target_boards[0], bf_asof))})
                d5_cut = dates_asc[-5] if len(dates_asc) >= 5 else (dates_asc[0] if dates_asc else "")
                sel_cols = ["date", "board_code"] + (["close"] if has_close else []) + (["flow_main"] if has_fm else [])
                tail_sql, tail_params = ("date >= ? AND date <= ?", (_fmt_date(dates_asc[0], bf_dashed), bf_asof)) if dates_asc else ("date <= ?", (bf_asof,))
                for r in _iter_batched_rows(con, f"SELECT {', '.join(sel_cols)} FROM board_flow", "board_code", target_boards, tail_sql, tail_params):
                    d, bc = _norm_date(r["date"]), str(r["board_code"])
                    if has_close and r["close"] is not None:
                        board_closes.setdefault(bc, {})[d] = float(r["close"])
                    if has_fm and r["flow_main"] is not None and (not d5_cut or d >= d5_cut):
                        board_flow_5d[bc] = board_flow_5d.get(bc, 0.0) + float(r["flow_main"])

        if _has_table(con, "stock_amv") and (sa_dashed := _col_is_dashed(con, "stock_amv", "date")) is not None:
            latest_row = con.execute("SELECT MAX(date) FROM stock_amv WHERE date <= ?", (_fmt_date(asof, sa_dashed),)).fetchone()
            if latest_row and latest_row[0]:
                sa_norm = _norm_date(latest_row[0])
                for r in con.execute("SELECT stock, amv FROM stock_amv WHERE date = ? AND amv IS NOT NULL", (latest_row[0],)):
                    stock_amv_hist.setdefault(str(r["stock"]).zfill(6), {})[sa_norm] = float(r["amv"])
    finally:
        con.close()
    return regime, mkt_state3, sec_hist, meta_map, board_closes, {"flow5": board_flow_5d, "stock_amv": stock_amv_hist}, dates_asc


def _load_boards_and_members(data_dir: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]], Dict[str, List[str]]]:
    db = data_dir / "ths_board.db"
    boards, board_members, concept_members = {}, {}, {}
    if not db.is_file():
        return boards, board_members, concept_members
    con = _ro(db)
    try:
        if _has_table(con, "board"):
            cols = _table_cols(con, "board")
            has_l1, has_sw = "l1" in cols, "sw_level" in cols
            for r in con.execute("SELECT * FROM board"):
                rd = dict(r)
                code = str(rd.get("code") or "")
                if code:
                    boards[code] = {"code": code, "name": str(rd.get("name") or code), "level": "L3" if (has_sw and rd.get("sw_level") == 3) else "L2", "l1": str(rd.get("l1") or "") if has_l1 else ""}
        if _has_table(con, "board_member"):
            for r in con.execute("SELECT board_code, stock FROM board_member"):
                board_members.setdefault(str(r[0]), []).append(str(r[1]).zfill(6))
        if _has_table(con, "concept"):
            for r in con.execute("SELECT code, name FROM concept"):
                if code := str(r[0] or ""):
                    boards[code] = {"code": code, "name": str(r[1] or code), "level": "CONCEPT", "l1": "题材"}
        if _has_table(con, "concept_member"):
            for r in con.execute("SELECT concept_code, stock FROM concept_member"):
                concept_members.setdefault(str(r[0]), []).append(str(r[1]).zfill(6))
    finally:
        con.close()
    for dmap in (board_members, concept_members):
        for m in dmap.values():
            m[:] = sorted(set(m))
    return boards, board_members, concept_members


def _load_index_closes(data_dir: Path, asof: str, target_codes: Sequence[str] = (), min_date: str = "") -> Dict[str, Dict[str, float]]:
    db, out = data_dir / "ths_index.db", {}
    if not db.is_file():
        return out
    con = _ro(db)
    try:
        if not {"date", "code", "c"}.issubset(_table_cols(con, "index_daily")):
            return out
        if (idx_dashed := _col_is_dashed(con, "index_daily", "date")) is None:
            return out
        idx_asof = _fmt_date(asof, idx_dashed)
        codes = sorted(set(target_codes) | {"000300.SH", "000001.SH"})
        eff_min = min_date
        if not eff_min:
            bd = sorted({_norm_date(r[0]) for r in con.execute("SELECT DISTINCT date FROM index_daily WHERE code IN ('000001.SH','000300.SH') AND date <= ? ORDER BY date DESC LIMIT 25", (idx_asof,))})
            eff_min = bd[-25:][0] if bd else ""
        tail_sql, tail_params = ("date >= ? AND date <= ? AND c IS NOT NULL", (_fmt_date(eff_min, idx_dashed), idx_asof)) if eff_min else ("date <= ? AND c IS NOT NULL", (idx_asof,))
        for r in _iter_batched_rows(con, "SELECT date, code, c FROM index_daily", "code", codes, tail_sql, tail_params):
            out.setdefault(str(r["code"]), {})[_norm_date(r["date"])] = float(r["c"])
    finally:
        con.close()
    return out


def _load_stock_names(data_dir: Path) -> Dict[str, str]:
    p = data_dir / "stock_names.json"
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8")).get("names")
            if isinstance(raw, dict):
                return {str(k).zfill(6): str(v) for k, v in raw.items() if v}
        except (OSError, ValueError, AttributeError):
            pass
    return {}


def _load_ohlcv(data_dir: Path, asof: str, member_codes: Sequence[str], warnings: List[str]):
    db = data_dir / "track_pool.db"
    series: Dict[str, List[Tuple[str, float, float, Optional[float]]]] = {}
    float_sh, pool_names, pool_ts_by_c6 = {}, {}, {}
    if not db.is_file():
        return series, float_sh, pool_names
    con = _ro(db)
    try:
        if _has_table(con, "pool") and "ts_code" in (pcols := _table_cols(con, "pool")):
            has_nm = "name" in pcols
            for r in con.execute("SELECT ts_code, name FROM pool" if has_nm else "SELECT ts_code FROM pool"):
                ts = str(r["ts_code"])
                c6 = ts.split(".")[0].zfill(6)
                pool_ts_by_c6[c6] = ts
                if has_nm and r["name"]:
                    pool_names[c6] = str(r["name"])
        if _has_table(con, "float_anchor") and {"ts_code", "float_shares"}.issubset(_table_cols(con, "float_anchor")):
            for r in con.execute("SELECT ts_code, float_shares FROM float_anchor WHERE float_shares > 0"):
                ts = str(r[0])
                c6 = ts.split(".")[0].zfill(6)
                float_sh[c6] = float(r[1])
                pool_ts_by_c6.setdefault(c6, ts)
        kcols = _table_cols(con, "kline")
        if not {"ts_code", "trade_date", "close"}.issubset(kcols):
            return series, float_sh, pool_names
        sample = con.execute("SELECT ts_code, trade_date FROM kline WHERE trade_date IS NOT NULL LIMIT 1").fetchone()
        if sample is None:
            return series, float_sh, pool_names
        k_dashed, has_dot = "-" in str(sample["trade_date"]), "." in str(sample["ts_code"])
        k_asof = _fmt_date(asof, k_dashed)
        anchors = list(dict.fromkeys([ac if has_dot else ac.split(".")[0] for ac in ("000001.SZ", "600519.SH", "300750.SZ")] + [str(sample["ts_code"])] + list(pool_ts_by_c6.values())[:3]))
        anchor_dates = {_norm_date(r[0]) for ac in anchors for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 25", (ac, k_asof))}
        raw_dates = sorted(anchor_dates)
        if len(raw_dates) < 10 and len(pool_ts_by_c6) <= 100:
            raw_dates = sorted({_norm_date(r[0]) for r in con.execute("SELECT DISTINCT trade_date FROM kline WHERE trade_date <= ?", (k_asof,))})
        if not raw_dates:
            return series, float_sh, pool_names
        keep_dates, min_norm, max_norm = set(raw_dates[-25:]), raw_dates[-25:][0], raw_dates[-1]
        has_pct, has_amt = "pct_chg" in kcols, "amount" in kcols
        target_ts = sorted({pool_ts_by_c6.get(c6) or (_to_ts_code(c6) if has_dot else c6) for c6 in member_codes})

        factors: Dict[Tuple[str, str], Tuple[float, float]] = {}
        has_factor = _has_table(con, "factor")
        if has_factor and (f_dashed := _col_is_dashed(con, "factor", "trade_date")) is not None:
            for r in _iter_batched_rows(con, "SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor", "ts_code", target_ts, "trade_date >= ? AND trade_date <= ?", (_fmt_date(min_norm, f_dashed), _fmt_date(max_norm, f_dashed))):
                if r[2] is not None and r[3] is not None:
                    factors[(str(r[0]), _norm_date(r[1]))] = (float(r[2]), float(r[3]))
        elif not has_factor:
            warnings.append("track_pool.db 缺 factor 表，OHLCV 收益按未复权收盘近似")

        sel = "ts_code, trade_date, close" + (", amount" if has_amt else "") + (", pct_chg" if has_pct else "")
        for r in _iter_batched_rows(con, f"SELECT {sel} FROM kline", "ts_code", target_ts, "trade_date >= ? AND trade_date <= ? AND close IS NOT NULL", (_fmt_date(min_norm, k_dashed), k_asof)):
            d = _norm_date(r["trade_date"])
            if d not in keep_dates:
                continue
            ts, cl = str(r["ts_code"]), float(r["close"])
            if has_factor and (ts, d) in factors:
                sc, off = factors[(ts, d)]
                cl = cl * sc + off
            if cl > 0:
                series.setdefault(ts.split(".")[0].zfill(6), []).append((d, cl, float(r["amount"] or 0.0) if has_amt else 0.0, float(r["pct_chg"]) if (has_pct and r["pct_chg"] is not None) else None))
    finally:
        con.close()

    for c6, bars in series.items():
        bars.sort(key=lambda b: b[0])
        series[c6] = [
            (d, cl, amt, (cl / bars[i - 1][1] - 1.0) * 100.0 if (pct is None and i > 0 and bars[i - 1][1] > 0) else pct)
            for i, (d, cl, amt, pct) in enumerate(bars)
        ]
    return series, float_sh, pool_names


def _load_sector_temp_pct(data_dir: Path) -> Dict[str, float]:
    p = data_dir / "panel" / "sector_temp_latest.json"
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        return {str(b["code"]): float(b["pct"]) for b in (doc.get("boards") or []) if isinstance(b, dict) and b.get("code") and b.get("pct") is not None}
    except (OSError, ValueError):
        return {}


def _series_metrics(closes_by_date: Dict[str, float]) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    if not closes_by_date:
        return None, None, None, None
    pts = [v for _, v in sorted(closes_by_date.items())][-20:]
    if not pts or pts[-1] <= 0:
        return None, None, None, None
    c_now, hi20 = pts[-1], max(pts)
    return (
        ((c_now / pts[-2] - 1.0) * 100.0) if len(pts) >= 2 and pts[-2] > 0 else None,
        ((c_now / pts[-6] - 1.0) * 100.0) if len(pts) >= 6 and pts[-6] > 0 else None,
        ((c_now / pts[-11] - 1.0) * 100.0) if len(pts) >= 11 and pts[-11] > 0 else None,
        ((c_now / hi20 - 1.0) * 100.0) if hi20 > 0 else None,
    )


def _member_stats(members: Sequence[str], ohlcv, stock_amv, float_sh, names, asof: str) -> Dict[str, Any]:
    rets_5d, rets_1d, leader_cands, mid_cands, weak_cands = [], [], [], [], []
    zt_cnt = zt_5d = 0
    amv_now_by_stk = {c6: (dmap[asof] if asof in dmap else dmap[max(dmap)]) for c6 in members if (dmap := stock_amv.get(c6))}
    sec_amv_now = sum(amv_now_by_stk.values())

    for c6 in members:
        bars = ohlcv.get(c6) or []
        if not bars:
            continue
        closes = [b[1] for b in bars]
        c_now, r1 = closes[-1], bars[-1][3]
        if r1 is not None:
            rets_1d.append(r1)
            if r1 >= 9.8:
                zt_cnt += 1
        r5 = ((c_now / closes[-6] - 1.0) * 100.0) if len(closes) >= 6 and closes[-6] > 0 else None
        if r5 is not None:
            rets_5d.append(r5)
        r15 = ((c_now / closes[-16] - 1.0) * 100.0) if len(closes) >= 16 and closes[-16] > 0 else (r5 or 0.0)
        zt15 = sum(1 for b in bars[-15:] if b[3] is not None and b[3] >= 9.8)
        zt_5d += sum(1 for b in bars[-5:] if b[3] is not None and b[3] >= 9.8)
        streak = 0
        for b in reversed(bars):
            if b[3] is not None and b[3] >= 9.8:
                streak += 1
            else:
                break
        ma20 = sum(closes[-20:]) / len(closes[-20:])
        bias_ma20 = ((c_now / ma20 - 1.0) * 100.0) if ma20 > 0 else 0.0
        fs = float_sh.get(c6, 0.0)
        is_micro = bool(fs > 0 and (c_now * fs / 1e8) < 40.0)
        rel_w = (amv_now_by_stk[c6] / sec_amv_now * 100.0) if (sec_amv_now > 0 and c6 in amv_now_by_stk) else (min(25.0, bars[-1][2] / 1e8) if bars[-1][2] > 0 else 0.0)
        nm = names.get(c6, c6)
        if zt15 >= 1 or r15 >= 8.0:
            leader_cands.append((zt15, r15, {"code6": c6, "name": nm, "streak": streak, "zt_15d": zt15, "ret_15d": round(r15, 2), "pct": round(r1 or 0.0, 2), "leader_ew20": 0.5, "is_micro_cap": is_micro}))
        if bias_ma20 >= 0.0 and rel_w > 0:
            mid_cands.append((rel_w, {"code6": c6, "name": nm, "rel_w_pct": round(rel_w, 2), "ret_15d": round(r15, 2), "pct": round(r1 or 0.0, 2), "leader_ew20": 0.5, "bias_ma20": round(bias_ma20, 2)}))
        elif bias_ma20 < -3.0:
            weak_cands.append(c6)

    leader_cands.sort(key=lambda t: (-t[0], -t[1], t[2]["code6"]))
    leaders = [t[2] for t in leader_cands[:3]]
    lcodes = {x["code6"] for x in leaders}
    mid_cands.sort(key=lambda t: (-t[0], t[1]["code6"]))
    core_mids = [t[1] for t in mid_cands if t[1]["code6"] not in lcodes][:3]
    base_rets = rets_5d or rets_1d
    ex_breadth = None
    if base_rets:
        ordered = sorted(base_rets)
        trimmed = ordered[:-2] if len(ordered) >= 5 else (ordered[:-1] if len(ordered) >= 3 else ordered)
        ex_breadth = sum(1 for x in trimmed if x > 0.0) / len(trimmed)
    return {
        "ew_1d": (sum(rets_1d) / len(rets_1d)) if rets_1d else None, "ew_5d": (sum(rets_5d) / len(rets_5d)) if rets_5d else None,
        "zt_cnt": zt_cnt, "zt_cnt_5d": zt_5d, "ex_breadth": ex_breadth, "leaders": leaders, "core_mids": core_mids, "weak_codes": weak_cands,
    }


def _cluster_concepts(concept_secs: List[Dict[str, Any]], concept_members: Dict[str, List[str]]) -> Tuple[List[Dict[str, Any]], Dict[str, str], Set[str]]:
    active = [s for s in concept_secs if s["grade"] in ("S", "A", "B") and concept_members.get(s["code"])]
    if not active:
        return [], {}, set()
    sets = {s["code"]: set(concept_members[s["code"]]) for s in active}
    adj: Dict[str, Set[str]] = {s["code"]: set() for s in active}
    by_code = {s["code"]: s for s in active}
    parasites: Set[str] = set()
    codes = [s["code"] for s in active]
    for i, a in enumerate(codes):
        for b in codes[i + 1 :]:
            u = len(sets[a] | sets[b])
            if u and (jacc := len(sets[a] & sets[b]) / u) >= 0.50:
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
            cur = stack.pop()
            comp.append(cur)
            for nxt in adj[cur]:
                if nxt not in visited:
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
        if r["d5_pp"] > 0 and r["ex_topK_breadth"] >= 0.5:
            return "A", "MAIN_ACCEL", "主升", "accel", "MAIN_UP", 0, 0, "", "开源降级口径：A级主升发酵"
        return "A", "WATCH", "起势", "watch", "EMERGING", 0, 0, "", "开源降级口径：A级起势观察"
    if score >= 50.0:
        return ("B", "PULLBACK", "回调", "pullback", "BENIGN_PULLBACK", 0, 0, "", "开源降级口径：B级跟踪观察") if r["pct"] < 0 else ("B", "WATCH", "起势", "watch", "EMERGING", 0, 0, "", "开源降级口径：B级跟踪观察")
    return "D", "NON", "平淡", "watch", "PASSIVE_FADED_D", 0, 0, "", "开源降级口径：强度低于主线门槛"


def build_degraded_payload(data_dir: Path, asof: Optional[str] = None) -> Dict[str, Any]:
    """基于 `--data-dir` 公开/基础 AMV + OHLCV 指标生成开源降级版 v3 JSON。"""
    ddir = data_dir.expanduser().resolve()
    if not ddir.is_dir():
        raise FileNotFoundError(f"数据目录不存在：{ddir}")
    day, warnings = _resolve_asof(ddir, asof)
    boards_ths, board_members, concept_members = _load_boards_and_members(ddir)
    regime, mkt_state3, sec_hist, meta_map, board_closes, extra_amv, dates_asc = _load_amv_and_regime(ddir, day, known_board_codes=list(boards_ths))
    all_board_codes = sorted(set(sec_hist) | set(boards_ths))
    all_member_codes = sorted({c for m in (*board_members.values(), *concept_members.values()) for c in m})
    idx_closes = _load_index_closes(ddir, day, target_codes=all_board_codes, min_date=dates_asc[0] if dates_asc else "")
    temp_pct = _load_sector_temp_pct(ddir)
    ohlcv, float_sh, pool_names = _load_ohlcv(ddir, day, all_member_codes, warnings)
    names = {**pool_names, **_load_stock_names(ddir)}
    if not ohlcv:
        warnings.append("track_pool.db 缺失或无 OHLCV 日线：去头广度与个股龙头/中军已降级为空")
    if not idx_closes and not board_closes:
        warnings.append("ths_index.db 与 board_flow 均不可用：板块涨跌优先回退成分等权或 AMV 环比")

    candidate_codes: Dict[str, Dict[str, Any]] = {}
    for code, hist in sec_hist.items():
        m = meta_map.get(code) or {}
        if m.get("exclude") or m.get("is_unmap"):
            continue
        last, binfo = hist[-1], boards_ths.get(code) or {}
        candidate_codes[code] = {"code": code, "name": last["name"] or binfo.get("name") or code, "level": last["level"], "l1": str(m.get("l1") or binfo.get("l1") or ("题材" if last["level"] == "CONCEPT" else "")), "hist": hist}
    for code, binfo in boards_ths.items():
        if code not in candidate_codes and not ((m := meta_map.get(code) or {}).get("exclude") or m.get("is_unmap")):
            candidate_codes[code] = {"code": code, "name": binfo["name"], "level": binfo["level"], "l1": str(m.get("l1") or binfo.get("l1") or ""), "hist": []}
    if not candidate_codes:
        raise ValueError(f"在 {ddir} 未找到任何可用板块（amv_board.db 与 ths_board.db 均为空）")

    bench_5d = bench_10d = None
    for bcode in ("000300.SH", "000001.SH"):
        if bcode in idx_closes:
            _, bench_5d, bench_10d, _ = _series_metrics(idx_closes[bcode])
            if bench_5d is not None:
                break
    if bench_5d is None and ohlcv:
        r5s = [(b[-1][1] / b[-6][1] - 1.0) * 100.0 for b in ohlcv.values() if len(b) >= 6 and b[-6][1] > 0]
        bench_5d = (sum(r5s) / len(r5s)) if r5s else 0.0
    bench_5d, bench_10d = bench_5d or 0.0, bench_10d or 0.0

    raw_rows, stock_amv_map, flow5_map = [], extra_amv.get("stock_amv") or {}, extra_amv.get("flow5") or {}
    for code, info in sorted(candidate_codes.items()):
        hist = info["hist"]
        members = concept_members.get(code, []) if info["level"] == "CONCEPT" else board_members.get(code, [])
        ms = _member_stats(members, ohlcv, stock_amv_map, float_sh, names, day)
        pct_1d, ret_5d, ret_10d, dd_20h = _series_metrics(idx_closes.get(code) or board_closes.get(code) or {})
        if pct_1d is None:
            pct_1d = temp_pct.get(code) if temp_pct.get(code) is not None else ms["ew_1d"]
        if pct_1d is None and len(hist) >= 2 and hist[-2]["amv"] > 0:
            pct_1d = (hist[-1]["amv"] / hist[-2]["amv"] - 1.0) * 100.0
        if ret_5d is None:
            ret_5d = ms["ew_5d"]
        if ret_5d is None and len(hist) >= 6 and hist[-6]["amv"] > 0:
            ret_5d = (hist[-1]["amv"] / hist[-6]["amv"] - 1.0) * 100.0

        d5_pp = d20_pp = None
        amv_state = "多"
        if hist:
            lh = hist[-1]
            d5_pp = float(lh["d5"]) * 100.0 if lh.get("d5") is not None else ((lh["share"] - hist[-6]["share"]) * 100.0 if len(hist) >= 6 else None)
            d20_pp = float(lh["d20"]) * 100.0 if lh.get("d20") is not None else ((lh["share"] - hist[-20]["share"]) * 100.0 if len(hist) >= 20 else None)
            amvs = [h["amv"] for h in hist[-10:] if h["amv"] is not None]
            if amvs:
                amv_state = "多" if lh["amv"] >= (sum(amvs) / len(amvs)) else "空"
        ex_5d = (ret_5d - bench_5d) if ret_5d is not None else (d5_pp * 5.0 if d5_pp is not None else 0.0)
        raw_rows.append({
            "code": code, "name": info["name"], "level": info["level"], "l1": info["l1"], "n_members": len(members),
            "pct": float(pct_1d or 0.0), "ex_ret_5d": float(ex_5d),
            "ex_ret_10d": float((ret_10d - bench_10d) if ret_10d is not None else (ex_5d * 1.4)),
            "dd_20h": float(dd_20h if dd_20h is not None else (-1.0 if ex_5d >= 0 else -6.0)),
            "d5_pp": float(d5_pp or 0.0), "d20_pp": float(d20_pp or 0.0), "amv_state": amv_state,
            "flow_main_wan": float(flow5_map.get(code, 0.0)), "zt_cnt": int(ms["zt_cnt"]), "zt_cnt_5d": int(ms["zt_cnt_5d"]),
            "ex_topK_breadth": float(ms["ex_breadth"] if ms["ex_breadth"] is not None else (0.6 if ex_5d > 0 else 0.35)),
            "leaders": ms["leaders"], "core_mids": ms["core_mids"], "weak_codes": ms["weak_codes"],
        })

    feat_cols = [[r["ex_ret_5d"] for r in raw_rows], [r["d5_pp"] for r in raw_rows], [r["ex_topK_breadth"] for r in raw_rows], [float(r["zt_cnt_5d"]) for r in raw_rows]]
    ranked_feats = [_pct_ranks(col) if len({v for v in col if v is not None}) >= 2 else None for col in feat_cols]
    p_ex, p_pct = ranked_feats[0] or [50.0] * len(raw_rows), _pct_ranks([r["pct"] for r in raw_rows])

    sectors, by_code, sector_roles, stock_summary = [], {}, {}, {}
    for idx, r in enumerate(raw_rows):
        comps = [col[idx] for col in ranked_feats if col is not None and col[idx] is not None]
        score = round(sum(comps) / len(comps), 2) if comps else 50.0
        crowd = round(0.6 * (p_ex[idx] or 50.0) + 0.4 * (p_pct[idx] or 50.0), 1)
        crowd_warn = bool(crowd >= 85.0 and r["pct"] > 2.0)
        grade, state, label, badge_key, lc, cd, c_type, c_name, reason = _classify_sector(score, crowd_warn, r)
        has_l, has_m = bool(r["leaders"]), bool(r["core_mids"])
        ech_lbl, ech_val = ("梯队齐涨", 82.0) if (has_l and has_m) else (("龙头独行", 64.0) if has_l else (("中军带队", 66.0) if has_m else ("无梯队", 0.0)))

        rec_full = {
            "code": r["code"], "name": r["name"], "level": r["level"], "l1": r["l1"], "grade": grade, "state": state,
            "label": label, "badge_key": badge_key, "reason": reason, "mainline_score": score, "pct": round(r["pct"], 2),
            "amv_state": r["amv_state"], "d5_pp": round(r["d5_pp"], 3), "d20_pp": round(r["d20_pp"], 3),
            "resid_5d": round(r["ex_ret_5d"] * 0.8, 2), "ex_ret_5d": round(r["ex_ret_5d"], 2),
            "ex_ret_10d": round(r["ex_ret_10d"], 2), "dd_20h": round(r["dd_20h"], 2), "flow_ratio_5d": 0.0,
            "flow_main_wan": round(r["flow_main_wan"], 1), "zt_cnt": r["zt_cnt"], "zt_cnt_5d": r["zt_cnt_5d"],
            "amv_breadth": round(r["ex_topK_breadth"], 3), "rel_breadth_5d": round(r["ex_topK_breadth"], 3),
            "ws_5d": round(score / 100.0, 3), "days_in_pool": 1 if grade in ("S", "A", "B") else 0,
            "cooldown_left": cd, "n_members": r["n_members"], "lifecycle_stage": lc,
            "lifecycle_cn": LIFECYCLE_META.get(lc, "非主线"), "crowd_score": crowd, "crowd_warn": crowd_warn,
            "is_parasite": False, "ex_topK_pass": r["ex_topK_breadth"] >= 0.45,
            "ex_topK_breadth": round(r["ex_topK_breadth"], 3), "attr_purity": None, "folded_into_code": "",
            "c_type": c_type, "c_type_name": c_name, "echelon_health": ech_val, "echelon_label": ech_lbl,
            "macro_theme_id": "", "macro_theme_name": "",
            "n_tier1": len(r["leaders"]), "n_tier2": len(r["core_mids"]),
            "n_tier1_u40": sum(1 for x in r["leaders"] if not x["is_micro_cap"]),
            "n_tier1_micro": sum(1 for x in r["leaders"] if x["is_micro_cap"]),
            "leaders": r["leaders"], "core_mids": r["core_mids"],
        }
        by_code[r["code"]] = {k: v for k, v in rec_full.items() if k not in ("n_tier1", "n_tier2", "n_tier1_u40", "n_tier1_micro", "leaders", "core_mids")}
        if grade in ("S", "A", "B", "C"):
            sectors.append(rec_full)

        rmap: Dict[str, Dict[str, Any]] = {}
        for x in r["leaders"]:
            is_mic = bool(x["is_micro_cap"])
            rmap[x["code6"]] = {"tier": "TIER1_UP_LEADER", "label": "龙头(微)" if is_mic else "龙头", "key": "leader", "reason": f"开源降级：15日{x['zt_15d']}涨停/涨幅{x['ret_15d']:.1f}%", "streak_15d": x["streak"], "zt_15d": x["zt_15d"], "rel_w_pct": 0.0, "leader_ew20": x["leader_ew20"], "is_micro_cap": is_mic}
            stock_summary.setdefault(x["code6"], _mk_stock_summary_item(rec_full, rmap[x["code6"]], is_leader=True, is_mid=False))
        for x in r["core_mids"]:
            rmap[x["code6"]] = {"tier": "TIER2_WEIGHT_LEADER", "label": "中军", "key": "core", "reason": f"开源降级：占比{x['rel_w_pct']:.2f}%且站上MA20", "streak_15d": 0, "zt_15d": 0, "rel_w_pct": x["rel_w_pct"], "leader_ew20": x["leader_ew20"], "is_micro_cap": False}
            stock_summary.setdefault(x["code6"], _mk_stock_summary_item(rec_full, rmap[x["code6"]], is_leader=False, is_mid=True))
        if rmap:
            sector_roles[r["code"]] = rmap
        weak_role = {"tier": "TIER3_WEAK_LAGGARD", "label": "弱", "key": "weak", "reason": "开源降级：跌破MA20（弱势掉队）", "is_micro_cap": False}
        for wc in r["weak_codes"]:
            stock_summary.setdefault(wc, _mk_stock_summary_item(rec_full, weak_role, is_leader=False, is_mid=False, any_broken_c=(grade == "C")))

    sectors.sort(key=lambda s: (-float(s["mainline_score"]), s["code"]))
    macro_themes = _build_macro_themes(sectors, by_code, mkt_state3)
    for item in stock_summary.values():
        if b_info := by_code.get(item.get("best_ml_code") or ""):
            item["macro_theme_id"], item["macro_theme_name"] = b_info.get("macro_theme_id") or "", b_info.get("macro_theme_name") or ""

    concept_clusters, concept_to_cluster, parasite_codes = _cluster_concepts([s for s in sectors if s["level"] == "CONCEPT"], concept_members)
    theme_by_id = {th["theme_id"]: th for th in macro_themes}
    for pc in parasite_codes:
        if pc in by_code:
            by_code[pc]["is_parasite"] = True
            if (tid := by_code[pc].get("macro_theme_id") or "") in theme_by_id:
                theme_by_id[tid]["folded_parasite_concepts"].append(by_code[pc]["name"])
    for s in sectors:
        if s["code"] in parasite_codes:
            s["is_parasite"] = True

    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)
    return {
        "meta": {
            "schema_version": SCHEMA_VERSION, "document_type": DOCUMENT_TYPE, "v3_engine_version": OPEN_ENGINE_VERSION,
            "demo": False, "mode": "degraded", "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "asof": day,
            "amv_regime": regime, "mkt_state3": mkt_state3, "counts": counts, "by_level_counts": by_level,
            "lifecycle_counts": lc_counts, "macro_theme_count": len(macro_themes), "parasite_blocked_concepts": len(parasite_codes),
            "caliber": OPEN_CALIBER,
            "concept_cluster_stats": {"method": "Open_Jaccard_Cluster_v1", "n_concepts": len(concept_to_cluster), "n_clusters": len(concept_clusters), "n_macro_themes": len(macro_themes), "n_parasite_blocked": len(parasite_codes)},
            "warnings": warnings,
        },
        "macro_themes": macro_themes, "sectors": sectors, "by_code": by_code,
        "sector_roles": sector_roles, "stock_summary": stock_summary,
        "concept_clusters": concept_clusters, "concept_to_cluster": concept_to_cluster,
    }


def _build_macro_themes(sectors: List[Dict[str, Any]], by_code: Dict[str, Dict[str, Any]], mkt_state3: str) -> List[Dict[str, Any]]:
    active = [s for s in sectors if s["grade"] in ("S", "A", "B")] if mkt_state3 != "空" else []
    if not active:
        return []
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in active:
        gkey = s.get("l1") or s["name"]
        groups.setdefault(s["name"] if gkey == "题材" else gkey, []).append(s)

    themes = []
    for idx, (gname, grp) in enumerate(sorted(groups.items(), key=lambda kv: (-max(x["mainline_score"] for x in kv[1]), kv[0]))[:6], 1):
        tid = f"TH_{idx:02d}"
        gs = sorted(grp, key=lambda x: -float(x["mainline_score"]))
        lead = gs[0]
        l2s, l3s, cons = [_mk_sub_chip(s) for s in gs if s["level"] == "L2"], [_mk_sub_chip(s) for s in gs if s["level"] == "L3"], [_mk_sub_chip(s) for s in gs if s["level"] == "CONCEPT"]
        tname = f"{gname}·{lead['name']}" if gname != lead["name"] else lead["name"]
        u40, micro, mids, seen_stk, lc_counts = [], [], [], set(), {}
        for s in gs:
            s["macro_theme_id"], s["macro_theme_name"] = tid, tname
            if s["code"] in by_code:
                by_code[s["code"]]["macro_theme_id"], by_code[s["code"]]["macro_theme_name"] = tid, tname
            lc_counts[s["lifecycle_stage"]] = lc_counts.get(s["lifecycle_stage"], 0) + 1
            for x in s.get("leaders") or []:
                if x["code6"] not in seen_stk:
                    seen_stk.add(x["code6"])
                    (micro if x.get("is_micro_cap") else u40).append(dict(x, from_sector=s["name"]))
            for x in s.get("core_mids") or []:
                if x["code6"] not in seen_stk:
                    seen_stk.add(x["code6"]); mids.append(dict(x, from_sector=s["name"]))
        top_pcts, top_ex5 = [float(s["pct"]) for s in gs[:3]], [float(s["ex_ret_5d"]) for s in gs[:3]]
        avg_ex5 = round(sum(top_ex5) / len(top_ex5), 2)
        themes.append({
            "theme_id": tid, "rank": idx, "theme_name": tname,
            "mother_concept": cons[0]["name"] if cons else lead["name"], "core_l2": l2s[0]["name"] if l2s else lead["name"],
            "theme_grade": lead["grade"], "theme_score": round(lead["mainline_score"], 1),
            "theme_pct": round(sum(top_pcts) / len(top_pcts), 2), "lifecycle_stage": lead["lifecycle_stage"],
            "lifecycle_cn": lead["lifecycle_cn"], "lifecycle_counts": lc_counts, "crowd_score": lead["crowd_score"],
            "crowd_warn": lead["crowd_warn"], "echelon_health": lead["echelon_health"], "echelon_label": lead["echelon_label"],
            "ex_topK_breadth": lead["ex_topK_breadth"], "top3_ret_5d": avg_ex5, "top3_ex_ret_5d": avg_ex5,
            "n_sectors": len(gs), "l2_sectors": l2s, "l3_sectors": l3s, "core_concepts": cons,
            "folded_parasite_concepts": [], "u40_leaders": u40[:6], "micro_cap_leaders": micro[:4], "core_mids": mids[:6],
        })
    return themes
