# -*- coding: utf-8 -*-
"""0AMV 主线雷达 v3 · 通用开源降级计算引擎（`--data-dir` 模式，纯标准库）。

职责
    在公开仓库独立部署环境中，仅基于基础/公开 sqlite 表结构与普通 OHLCV 行情，
    生成与 v3 契约同构的主线快照。严禁引入私有 `track_data` 与私有精调阈值。

口径说明（开源通用降级基线）
    1. 板块池：优先读 `amv_board.db::sector_daily`（L2/L3/CONCEPT），辅以 `ths_board.db`
       成分映射；若缺 `sector_daily` 则退回 `ths_board.db` 板块列表。
    2. 价格与超额：优先读 `amv_board.db::board_flow` / `ths_index.db::index_daily` /
       `panel/sector_temp_latest.json`；缺失时由 `track_pool.db::kline` 成分等权替代。
    3. 综合得分与五段周期：对「5日超额、5日份额变化(pp)、去头广度、5日涨停数」做
       等权横截面百分位（0-100），并按通用趋势回撤规则划出 起势/主升/回调/拥挤/走坏C。
    4. 概念簇与主题：对概念成分做纯标准库 Jaccard 重合聚类；按 `l1` 或强板块归组出
       3-8 条主线赛道（空头日自动收口为空）。

上下游
    上游：`--data-dir`（只读 `mode=ro`）。
    下游：mainline_engine.py、contract.validate_v3_payload、sector/mainline.py。
"""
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


# ---------------------------------------------------------------- 只读 sqlite 助手
def _ro(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _table_cols(con: sqlite3.Connection, name: str) -> Set[str]:
    if not _has_table(con, name):
        return set()
    return {str(r[1]) for r in con.execute(f"PRAGMA table_info({name})").fetchall()}


def _norm_date(raw: Any) -> str:
    s = str(raw or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    digits = s.replace("-", "")
    if len(digits) >= 8 and digits[:8].isdigit():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    return s


def _d8(ds: str) -> str:
    return ds.replace("-", "")


def _to_ts_code(c6: str) -> str:
    if "." in c6:
        return c6
    if c6.startswith("92"):
        return f"{c6}.BJ"
    if c6.startswith(("6", "9")):
        return f"{c6}.SH"
    if c6.startswith(("4", "8")):
        return f"{c6}.BJ"
    return f"{c6}.SZ"


def _col_is_dashed(con: sqlite3.Connection, tbl: str, col: str) -> Optional[bool]:
    row = con.execute(f"SELECT {col} FROM {tbl} WHERE {col} IS NOT NULL LIMIT 1").fetchone()
    if row is None:
        return None
    return "-" in str(row[0])


def _fmt_date(norm_d: str, dashed: bool) -> str:
    return norm_d if dashed else _d8(norm_d)


def _iter_batched_rows(
    con: sqlite3.Connection,
    sql_prefix: str,
    code_col: str,
    codes: Sequence[str],
    tail_sql: str = "",
    tail_params: Sequence[Any] = (),
    chunk_size: int = 400,
):
    """按 code_col 分批走索引读取大表；codes 为空时回退按 tail_sql 读取。"""
    if not codes:
        sql = f"{sql_prefix}" + (f" WHERE {tail_sql}" if tail_sql else "")
        yield from con.execute(sql, tuple(tail_params))
        return
    extra = f" AND ({tail_sql})" if tail_sql else ""
    for i in range(0, len(codes), chunk_size):
        batch = codes[i : i + chunk_size]
        ph = ",".join("?" * len(batch))
        sql = f"{sql_prefix} WHERE {code_col} IN ({ph}){extra}"
        yield from con.execute(sql, (*batch, *tail_params))


def _pct_ranks(values: Sequence[Optional[float]]) -> List[Optional[float]]:
    """纯标准库横截面百分位（0-100，并列取平均，样本<2 时返回 50.0）。"""
    valid = [(i, float(v)) for i, v in enumerate(values) if v is not None]
    out: List[Optional[float]] = [None] * len(values)
    n = len(valid)
    if n == 0:
        return out
    if n == 1:
        out[valid[0][0]] = 50.0
        return out
    valid.sort(key=lambda kv: kv[1])
    pos = 0
    while pos < n:
        end = pos + 1
        while end < n and valid[end][1] == valid[pos][1]:
            end += 1
        avg_rank = 0.5 * (pos + end - 1)
        pct = avg_rank / (n - 1) * 100.0
        for k in range(pos, end):
            out[valid[k][0]] = round(pct, 2)
        pos = end
    return out


# ---------------------------------------------------------------- 数据读取
def _resolve_asof(data_dir: Path, explicit: Optional[str]) -> Tuple[str, List[str]]:
    """确定口径日（显式 --date 优先，否则按库内最新日期反推）。"""
    warnings: List[str] = []
    if explicit:
        return _norm_date(explicit), warnings

    candidates: List[Tuple[str, str, str]] = [
        ("amv_board.db", "daily_total", "SELECT MAX(date) FROM daily_total"),
        ("amv_board.db", "sector_daily", "SELECT MAX(date) FROM sector_daily"),
        ("ths_index.db", "index_daily", "SELECT MAX(date) FROM index_daily"),
        ("track_pool.db", "kline", "SELECT MAX(trade_date) FROM kline"),
    ]
    for db_name, tbl, sql in candidates:
        db = data_dir / db_name
        if not db.is_file():
            continue
        try:
            con = _ro(db)
            try:
                if not _has_table(con, tbl):
                    continue
                val = con.execute(sql).fetchone()[0]
                if val:
                    return _norm_date(val), warnings
            finally:
                con.close()
        except sqlite3.Error:
            continue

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


def _load_amv_and_regime(
    data_dir: Path, asof: str, known_board_codes: Sequence[str] = ()
) -> Tuple[Dict[str, Any], str, Dict[str, List[Dict[str, Any]]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, float]], Dict[str, Any], List[str]]:
    """读取 amv_board.db（daily_total / sector_daily / sector_meta / board_flow / stock_amv）。"""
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
            tot_rows = [
                (_norm_date(r[0]), float(r[1]))
                for r in con.execute("SELECT date, total FROM daily_total")
                if r[1] is not None and _norm_date(r[0]) <= asof
            ]
            tot_rows.sort(key=lambda x: x[0])
            tot_rows = tot_rows[-25:]
            dates_asc = [d for d, _ in tot_rows]
            if tot_rows:
                vals = [v for _, v in tot_rows]
                cur = vals[-1]
                ma10 = sum(vals[-10:]) / len(vals[-10:])
                pct = ((cur / vals[-2] - 1.0) * 100.0) if len(vals) >= 2 and vals[-2] > 0 else 0.0
                if cur > ma10 and pct >= 0.0:
                    st, m3 = "多", "多"
                elif cur < ma10 and pct <= 0.0:
                    st, m3 = "空", "空"
                else:
                    st, m3 = ("多" if cur >= ma10 else "空"), "转换"
                regime = {
                    "state": st,
                    "asof": tot_rows[-1][0],
                    "amv": round(cur / 1e8, 1) if cur > 1e7 else round(cur, 1),
                    "ma10": round(ma10 / 1e8, 1) if ma10 > 1e7 else round(ma10, 1),
                    "pct": round(pct, 2),
                }
                mkt_state3 = m3

        if _has_table(con, "sector_meta"):
            cols = _table_cols(con, "sector_meta")
            sel = ["level", "code", "name"]
            for opt in ("l1", "exclude", "is_unmap"):
                if opt in cols:
                    sel.append(opt)
            for r in con.execute(f"SELECT {', '.join(sel)} FROM sector_meta"):
                rd = dict(r)
                meta_map[str(rd["code"])] = rd

        if _has_table(con, "sector_daily"):
            sd_dashed = _col_is_dashed(con, "sector_daily", "date")
            if sd_dashed is not None:
                sd_asof = _fmt_date(asof, sd_dashed)
                if not dates_asc:
                    dates_asc = sorted(
                        {
                            _norm_date(r[0])
                            for r in con.execute(
                                "SELECT DISTINCT date FROM sector_daily WHERE date <= ? ORDER BY date DESC LIMIT 25",
                                (sd_asof,),
                            )
                        }
                    )
                if dates_asc:
                    sd_min = _fmt_date(dates_asc[0], sd_dashed)
                    q = (
                        "SELECT date, level, code, name, amv, share, d1, d5, d20 "
                        "FROM sector_daily WHERE date >= ? AND date <= ? AND level IN ('L2','L3','CONCEPT')"
                    )
                    rows = con.execute(q, (sd_min, sd_asof)).fetchall()
                else:
                    q = (
                        "SELECT date, level, code, name, amv, share, d1, d5, d20 "
                        "FROM sector_daily WHERE date <= ? AND level IN ('L2','L3','CONCEPT')"
                    )
                    rows = con.execute(q, (sd_asof,)).fetchall()
                for r in rows:
                    d = _norm_date(r["date"])
                    code = str(r["code"])
                    sec_hist.setdefault(code, []).append({
                        "date": d,
                        "level": str(r["level"]).upper(),
                        "name": str(r["name"] or code),
                        "amv": float(r["amv"] or 0.0),
                        "share": float(r["share"] or 0.0),
                        "d1": r["d1"],
                        "d5": r["d5"],
                        "d20": r["d20"],
                    })
                for lst in sec_hist.values():
                    lst.sort(key=lambda x: x["date"])

        if _has_table(con, "board_flow"):
            cols = _table_cols(con, "board_flow")
            target_boards = sorted(set(sec_hist.keys()) | set(known_board_codes))
            if "board_code" in cols and "date" in cols and target_boards:
                bf_dashed = _col_is_dashed(con, "board_flow", "date")
                if bf_dashed is not None:
                    has_close = "close" in cols
                    has_fm = "flow_main" in cols
                    bf_asof = _fmt_date(asof, bf_dashed)
                    if not dates_asc:
                        dates_asc = sorted(
                            {
                                _norm_date(r[0])
                                for r in con.execute(
                                    "SELECT DISTINCT date FROM board_flow WHERE board_code = ? AND date <= ? ORDER BY date DESC LIMIT 25",
                                    (target_boards[0], bf_asof),
                                )
                            }
                        )
                    d5_cut = dates_asc[-5] if len(dates_asc) >= 5 else (dates_asc[0] if dates_asc else "")
                    sel_cols = ["date", "board_code"]
                    if has_close:
                        sel_cols.append("close")
                    if has_fm:
                        sel_cols.append("flow_main")
                    if dates_asc:
                        tail_sql = "date >= ? AND date <= ?"
                        tail_params: Tuple[Any, ...] = (_fmt_date(dates_asc[0], bf_dashed), bf_asof)
                    else:
                        tail_sql = "date <= ?"
                        tail_params = (bf_asof,)
                    for r in _iter_batched_rows(
                        con,
                        f"SELECT {', '.join(sel_cols)} FROM board_flow",
                        "board_code",
                        target_boards,
                        tail_sql,
                        tail_params,
                    ):
                        d = _norm_date(r["date"])
                        bc = str(r["board_code"])
                        if has_close and r["close"] is not None:
                            board_closes.setdefault(bc, {})[d] = float(r["close"])
                        if has_fm and r["flow_main"] is not None and (not d5_cut or d >= d5_cut):
                            board_flow_5d[bc] = board_flow_5d.get(bc, 0.0) + float(r["flow_main"])

        if _has_table(con, "stock_amv"):
            sa_dashed = _col_is_dashed(con, "stock_amv", "date")
            if sa_dashed is not None:
                sa_asof = _fmt_date(asof, sa_dashed)
                latest_row = con.execute(
                    "SELECT MAX(date) FROM stock_amv WHERE date <= ?", (sa_asof,)
                ).fetchone()
                if latest_row and latest_row[0]:
                    sa_target = latest_row[0]
                    sa_norm = _norm_date(sa_target)
                    for r in con.execute(
                        "SELECT stock, amv FROM stock_amv WHERE date = ? AND amv IS NOT NULL",
                        (sa_target,),
                    ):
                        stock_amv_hist.setdefault(str(r["stock"]).zfill(6), {})[sa_norm] = float(r["amv"])
    finally:
        con.close()

    return (
        regime,
        mkt_state3,
        sec_hist,
        meta_map,
        board_closes,
        {"flow5": board_flow_5d, "stock_amv": stock_amv_hist},
        dates_asc,
    )


def _load_boards_and_members(
    data_dir: Path,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]], Dict[str, List[str]]]:
    """读取 ths_board.db 的板块目录与成分映射。"""
    db = data_dir / "ths_board.db"
    boards: Dict[str, Dict[str, Any]] = {}
    board_members: Dict[str, List[str]] = {}
    concept_members: Dict[str, List[str]] = {}
    if not db.is_file():
        return boards, board_members, concept_members

    con = _ro(db)
    try:
        if _has_table(con, "board"):
            cols = _table_cols(con, "board")
            has_l1 = "l1" in cols
            has_sw = "sw_level" in cols
            for r in con.execute("SELECT * FROM board"):
                rd = dict(r)
                code = str(rd.get("code") or "")
                if not code:
                    continue
                sw = rd.get("sw_level") if has_sw else 2
                lv = "L3" if sw == 3 else "L2"
                boards[code] = {
                    "code": code,
                    "name": str(rd.get("name") or code),
                    "level": lv,
                    "l1": str(rd.get("l1") or "") if has_l1 else "",
                }
        if _has_table(con, "board_member"):
            for r in con.execute("SELECT board_code, stock FROM board_member"):
                board_members.setdefault(str(r[0]), []).append(str(r[1]).zfill(6))
        if _has_table(con, "concept"):
            for r in con.execute("SELECT code, name FROM concept"):
                code = str(r[0] or "")
                if code:
                    boards[code] = {"code": code, "name": str(r[1] or code), "level": "CONCEPT", "l1": "题材"}
        if _has_table(con, "concept_member"):
            for r in con.execute("SELECT concept_code, stock FROM concept_member"):
                concept_members.setdefault(str(r[0]), []).append(str(r[1]).zfill(6))
    finally:
        con.close()

    for m in board_members.values():
        m[:] = sorted(set(m))
    for m in concept_members.values():
        m[:] = sorted(set(m))
    return boards, board_members, concept_members


def _load_index_closes(
    data_dir: Path, asof: str, target_codes: Sequence[str] = (), min_date: str = ""
) -> Dict[str, Dict[str, float]]:
    """读取 ths_index.db::index_daily 收盘序列（按 code 走 idx_idx_code 索引批量读取）。"""
    db = data_dir / "ths_index.db"
    out: Dict[str, Dict[str, float]] = {}
    if not db.is_file():
        return out
    con = _ro(db)
    try:
        cols = _table_cols(con, "index_daily")
        if not {"date", "code", "c"}.issubset(cols):
            return out
        idx_dashed = _col_is_dashed(con, "index_daily", "date")
        if idx_dashed is None:
            return out
        idx_asof = _fmt_date(asof, idx_dashed)
        codes = sorted(set(target_codes) | {"000300.SH", "000001.SH"})
        eff_min = min_date
        if not eff_min:
            bench_dates = sorted(
                {
                    _norm_date(r[0])
                    for r in con.execute(
                        "SELECT DISTINCT date FROM index_daily WHERE code IN ('000001.SH','000300.SH') AND date <= ? ORDER BY date DESC LIMIT 25",
                        (idx_asof,),
                    )
                }
            )
            if bench_dates:
                eff_min = bench_dates[-25:][0]
        if eff_min:
            tail_sql = "date >= ? AND date <= ? AND c IS NOT NULL"
            tail_params: Tuple[Any, ...] = (_fmt_date(eff_min, idx_dashed), idx_asof)
        else:
            tail_sql = "date <= ? AND c IS NOT NULL"
            tail_params = (idx_asof,)
        for r in _iter_batched_rows(
            con, "SELECT date, code, c FROM index_daily", "code", codes, tail_sql, tail_params
        ):
            d = _norm_date(r["date"])
            out.setdefault(str(r["code"]), {})[d] = float(r["c"])
    finally:
        con.close()
    return out


def _load_stock_names(data_dir: Path) -> Dict[str, str]:
    names: Dict[str, str] = {}
    p = data_dir / "stock_names.json"
    if p.is_file():
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            raw = doc.get("names") if isinstance(doc, dict) else None
            if isinstance(raw, dict):
                names.update({str(k).zfill(6): str(v) for k, v in raw.items() if v})
        except (OSError, ValueError):
            pass
    return names


def _load_ohlcv(
    data_dir: Path, asof: str, member_codes: Sequence[str], warnings: List[str]
) -> Tuple[Dict[str, List[Tuple[str, float, float, Optional[float]]]], Dict[str, float], Dict[str, str]]:
    """从 track_pool.db 仅读取普通日线 OHLCV（kline + factor + float_anchor + pool），绝不用私有 track_data。"""
    db = data_dir / "track_pool.db"
    series: Dict[str, List[Tuple[str, float, float, Optional[float]]]] = {}
    float_sh: Dict[str, float] = {}
    pool_names: Dict[str, str] = {}
    pool_ts_by_c6: Dict[str, str] = {}
    if not db.is_file():
        return series, float_sh, pool_names

    con = _ro(db)
    try:
        if _has_table(con, "pool"):
            cols = _table_cols(con, "pool")
            if "ts_code" in cols:
                has_name = "name" in cols
                sel_p = "ts_code, name" if has_name else "ts_code"
                for r in con.execute(f"SELECT {sel_p} FROM pool"):
                    ts = str(r["ts_code"])
                    c6 = ts.split(".")[0].zfill(6)
                    pool_ts_by_c6[c6] = ts
                    if has_name and r["name"]:
                        pool_names[c6] = str(r["name"])

        if _has_table(con, "float_anchor"):
            cols = _table_cols(con, "float_anchor")
            if {"ts_code", "float_shares"}.issubset(cols):
                for r in con.execute("SELECT ts_code, float_shares FROM float_anchor WHERE float_shares > 0"):
                    ts = str(r[0])
                    c6 = ts.split(".")[0].zfill(6)
                    float_sh[c6] = float(r[1])
                    pool_ts_by_c6.setdefault(c6, ts)

        if not _has_table(con, "kline"):
            return series, float_sh, pool_names

        kcols = _table_cols(con, "kline")
        if not {"ts_code", "trade_date", "close"}.issubset(kcols):
            return series, float_sh, pool_names

        sample_row = con.execute(
            "SELECT ts_code, trade_date FROM kline WHERE trade_date IS NOT NULL LIMIT 1"
        ).fetchone()
        if sample_row is None:
            return series, float_sh, pool_names
        k_dashed = "-" in str(sample_row["trade_date"])
        has_dot = "." in str(sample_row["ts_code"])
        k_asof = _fmt_date(asof, k_dashed)

        anchors: List[str] = []
        for ac in ("000001.SZ", "600519.SH", "300750.SZ"):
            cand = ac if has_dot else ac.split(".")[0]
            if cand not in anchors:
                anchors.append(cand)
        if str(sample_row["ts_code"]) not in anchors:
            anchors.append(str(sample_row["ts_code"]))
        for ts in list(pool_ts_by_c6.values())[:3]:
            if ts not in anchors:
                anchors.append(ts)

        anchor_dates: Set[str] = set()
        for ac in anchors:
            for r in con.execute(
                "SELECT DISTINCT trade_date FROM kline WHERE ts_code = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 25",
                (ac, k_asof),
            ):
                anchor_dates.add(_norm_date(r[0]))
        raw_dates = sorted(anchor_dates)
        if len(raw_dates) < 10 and len(pool_ts_by_c6) <= 100:
            raw_dates = sorted(
                {
                    _norm_date(r[0])
                    for r in con.execute(
                        "SELECT DISTINCT trade_date FROM kline WHERE trade_date <= ?", (k_asof,)
                    )
                }
            )
        if not raw_dates:
            return series, float_sh, pool_names
        keep_dates = set(raw_dates[-25:])
        min_norm = raw_dates[-25:][0]
        max_norm = raw_dates[-1]
        k_min = _fmt_date(min_norm, k_dashed)
        has_pct = "pct_chg" in kcols
        has_amt = "amount" in kcols

        target_ts = sorted(
            {
                pool_ts_by_c6[c6]
                if c6 in pool_ts_by_c6
                else (_to_ts_code(c6) if has_dot else c6)
                for c6 in member_codes
            }
        )

        factors: Dict[Tuple[str, str], Tuple[float, float]] = {}
        has_factor = _has_table(con, "factor")
        if has_factor:
            f_dashed = _col_is_dashed(con, "factor", "trade_date")
            if f_dashed is not None:
                f_min = _fmt_date(min_norm, f_dashed)
                f_max = _fmt_date(max_norm, f_dashed)
                for r in _iter_batched_rows(
                    con,
                    "SELECT ts_code, trade_date, qfq_scale, qfq_offset FROM factor",
                    "ts_code",
                    target_ts,
                    "trade_date >= ? AND trade_date <= ?",
                    (f_min, f_max),
                ):
                    if r[2] is not None and r[3] is not None:
                        factors[(str(r[0]), _norm_date(r[1]))] = (float(r[2]), float(r[3]))
        else:
            warnings.append("track_pool.db 缺 factor 表，OHLCV 收益按未复权收盘近似")

        sel = "ts_code, trade_date, close" + (", amount" if has_amt else "") + (", pct_chg" if has_pct else "")
        for r in _iter_batched_rows(
            con,
            f"SELECT {sel} FROM kline",
            "ts_code",
            target_ts,
            "trade_date >= ? AND trade_date <= ? AND close IS NOT NULL",
            (k_min, k_asof),
        ):
            d = _norm_date(r["trade_date"])
            if d not in keep_dates:
                continue
            ts = str(r["ts_code"])
            c6 = ts.split(".")[0].zfill(6)
            close = float(r["close"])
            if has_factor and (ts, d) in factors:
                sc, off = factors[(ts, d)]
                close = close * sc + off
            if close <= 0:
                continue
            amt = float(r["amount"] or 0.0) if has_amt else 0.0
            pct = float(r["pct_chg"]) if (has_pct and r["pct_chg"] is not None) else None
            series.setdefault(c6, []).append((d, close, amt, pct))
    finally:
        con.close()

    for c6, bars in series.items():
        bars.sort(key=lambda b: b[0])
        # 若缺 pct_chg 列则由相邻收盘推算
        fixed: List[Tuple[str, float, float, Optional[float]]] = []
        for idx, (d, cl, amt, pct) in enumerate(bars):
            if pct is None and idx > 0 and bars[idx - 1][1] > 0:
                pct = (cl / bars[idx - 1][1] - 1.0) * 100.0
            fixed.append((d, cl, amt, pct))
        series[c6] = fixed
    return series, float_sh, pool_names


def _load_sector_temp_pct(data_dir: Path) -> Dict[str, float]:
    p = data_dir / "panel" / "sector_temp_latest.json"
    if not p.is_file():
        return {}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: Dict[str, float] = {}
    for b in doc.get("boards") or []:
        if isinstance(b, dict) and b.get("code") and b.get("pct") is not None:
            out[str(b["code"])] = float(b["pct"])
    return out


# ---------------------------------------------------------------- 通用指标计算
def _series_metrics(closes_by_date: Dict[str, float]) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    """由按日收盘字典算 (1d_pct, 5d_ret_pct, 10d_ret_pct, dd_20h_pct)。"""
    if not closes_by_date:
        return None, None, None, None
    pts = [v for _, v in sorted(closes_by_date.items())][-20:]
    if not pts or pts[-1] <= 0:
        return None, None, None, None
    c_now = pts[-1]
    pct_1d = ((c_now / pts[-2] - 1.0) * 100.0) if len(pts) >= 2 and pts[-2] > 0 else None
    ret_5d = ((c_now / pts[-6] - 1.0) * 100.0) if len(pts) >= 6 and pts[-6] > 0 else None
    ret_10d = ((c_now / pts[-11] - 1.0) * 100.0) if len(pts) >= 11 and pts[-11] > 0 else None
    hi20 = max(pts)
    dd_20h = ((c_now / hi20 - 1.0) * 100.0) if hi20 > 0 else None
    return pct_1d, ret_5d, ret_10d, dd_20h


def _member_stats(
    members: Sequence[str],
    ohlcv: Dict[str, List[Tuple[str, float, float, Optional[float]]]],
    stock_amv: Dict[str, Dict[str, float]],
    float_sh: Dict[str, float],
    names: Dict[str, str],
    asof: str,
) -> Dict[str, Any]:
    """用通用 OHLCV + AMV 统计板块内广度、涨停数、龙头与中军候选。"""
    rets_5d: List[float] = []
    rets_1d: List[float] = []
    zt_cnt = 0
    zt_5d = 0
    leader_cands: List[Tuple[int, float, Dict[str, Any]]] = []
    mid_cands: List[Tuple[float, Dict[str, Any]]] = []
    weak_cands: List[str] = []
    sec_amv_now = 0.0
    amv_now_by_stk: Dict[str, float] = {}

    for c6 in members:
        amv_d = stock_amv.get(c6) or {}
        if amv_d:
            latest_a = amv_d.get(asof)
            if latest_a is None:
                latest_a = amv_d[max(amv_d)]
            amv_now_by_stk[c6] = latest_a
            sec_amv_now += latest_a

    for c6 in members:
        bars = ohlcv.get(c6) or []
        if not bars:
            continue
        closes = [b[1] for b in bars]
        c_now = closes[-1]
        r1 = bars[-1][3]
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
        fcap_yi = (c_now * fs / 1e8) if fs > 0 else None
        is_micro = bool(fcap_yi is not None and fcap_yi < 40.0)

        rel_w = (amv_now_by_stk[c6] / sec_amv_now * 100.0) if sec_amv_now > 0 and c6 in amv_now_by_stk else 0.0
        if rel_w == 0.0 and bars[-1][2] > 0:
            rel_w = min(25.0, bars[-1][2] / 1e8)

        nm = names.get(c6, c6)
        if zt15 >= 1 or r15 >= 8.0:
            leader_cands.append((
                zt15,
                r15,
                {
                    "code6": c6,
                    "name": nm,
                    "streak": streak,
                    "zt_15d": zt15,
                    "ret_15d": round(r15, 2),
                    "pct": round(r1 or 0.0, 2),
                    "leader_ew20": 0.5,
                    "is_micro_cap": is_micro,
                },
            ))
        if bias_ma20 >= 0.0 and rel_w > 0:
            mid_cands.append((
                rel_w,
                {
                    "code6": c6,
                    "name": nm,
                    "rel_w_pct": round(rel_w, 2),
                    "ret_15d": round(r15, 2),
                    "pct": round(r1 or 0.0, 2),
                    "leader_ew20": 0.5,
                    "bias_ma20": round(bias_ma20, 2),
                },
            ))
        elif bias_ma20 < -3.0:
            weak_cands.append(c6)

    leader_cands.sort(key=lambda t: (-t[0], -t[1], t[2]["code6"]))
    leaders = [t[2] for t in leader_cands[:3]]
    leader_codes = {x["code6"] for x in leaders}
    mid_cands.sort(key=lambda t: (-t[0], t[1]["code6"]))
    core_mids = [t[1] for t in mid_cands if t[1]["code6"] not in leader_codes][:3]

    # 去头广度：剔除涨幅最高的至多 2 只后，剩余成分走强占比
    base_rets = rets_5d if rets_5d else rets_1d
    ex_breadth: Optional[float] = None
    if base_rets:
        ordered = sorted(base_rets)
        trimmed = ordered[:-2] if len(ordered) >= 5 else (ordered[:-1] if len(ordered) >= 3 else ordered)
        ex_breadth = sum(1 for x in trimmed if x > 0.0) / len(trimmed)

    ew_1d = (sum(rets_1d) / len(rets_1d)) if rets_1d else None
    ew_5d = (sum(rets_5d) / len(rets_5d)) if rets_5d else None

    return {
        "ew_1d": ew_1d,
        "ew_5d": ew_5d,
        "zt_cnt": zt_cnt,
        "zt_cnt_5d": zt_5d,
        "ex_breadth": ex_breadth,
        "leaders": leaders,
        "core_mids": core_mids,
        "weak_codes": weak_cands,
    }


def _cluster_concepts(
    concept_secs: List[Dict[str, Any]],
    concept_members: Dict[str, List[str]],
) -> Tuple[List[Dict[str, Any]], Dict[str, str], Set[str]]:
    """纯标准库 Jaccard 相似度对概念做同源簇聚合与简单寄生折叠。"""
    active = [s for s in concept_secs if s["grade"] in ("S", "A", "B") and concept_members.get(s["code"])]
    if not active:
        return [], {}, set()

    sets = {s["code"]: set(concept_members[s["code"]]) for s in active}
    adj: Dict[str, Set[str]] = {s["code"]: set() for s in active}
    parasite_codes: Set[str] = set()
    by_code = {s["code"]: s for s in active}

    codes = [s["code"] for s in active]
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            a, b = codes[i], codes[j]
            sa, sb = sets[a], sets[b]
            union = len(sa | sb)
            if union == 0:
                continue
            jacc = len(sa & sb) / union
            if jacc >= 0.50:
                adj[a].add(b)
                adj[b].add(a)
                if jacc >= 0.75:
                    loser = b if by_code[a]["mainline_score"] >= by_code[b]["mainline_score"] else a
                    parasite_codes.add(loser)

    visited: Set[str] = set()
    clusters: List[Dict[str, Any]] = []
    c2c: Dict[str, str] = {}
    for code in codes:
        if code in visited:
            continue
        comp: List[str] = []
        stack = [code]
        visited.add(code)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nxt in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
        secs = [by_code[c] for c in comp]
        rep = max(secs, key=lambda x: float(x["mainline_score"]))
        cid = f"CL_{rep['code']}"
        clusters.append(_mk_cluster(cid, secs, rep.get("macro_theme_id") or "", rep.get("macro_theme_name") or ""))
        for c in comp:
            c2c[c] = cid

    clusters.sort(key=lambda cl: -float(cl["max_score"]))
    return clusters, c2c, parasite_codes


# ---------------------------------------------------------------- 主入口
def build_degraded_payload(data_dir: Path, asof: Optional[str] = None) -> Dict[str, Any]:
    """基于 `--data-dir` 公开/基础 AMV + OHLCV 指标生成开源降级版 v3 JSON。"""
    ddir = data_dir.expanduser().resolve()
    if not ddir.is_dir():
        raise FileNotFoundError(f"数据目录不存在：{ddir}")

    day, warnings = _resolve_asof(ddir, asof)
    boards_ths, board_members, concept_members = _load_boards_and_members(ddir)
    regime, mkt_state3, sec_hist, meta_map, board_closes, extra_amv, dates_asc = _load_amv_and_regime(
        ddir, day, known_board_codes=list(boards_ths.keys())
    )
    all_board_codes = sorted(set(sec_hist.keys()) | set(boards_ths.keys()))
    all_member_codes = sorted(
        {c for m in board_members.values() for c in m}
        | {c for m in concept_members.values() for c in m}
    )
    idx_closes = _load_index_closes(
        ddir, day, target_codes=all_board_codes, min_date=dates_asc[0] if dates_asc else ""
    )
    temp_pct = _load_sector_temp_pct(ddir)
    ohlcv, float_sh, pool_names = _load_ohlcv(ddir, day, all_member_codes, warnings)
    names = {**pool_names, **_load_stock_names(ddir)}

    if not ohlcv:
        warnings.append("track_pool.db 缺失或无 OHLCV 日线：去头广度与个股龙头/中军已降级为空")
    if not idx_closes and not board_closes:
        warnings.append("ths_index.db 与 board_flow 均不可用：板块涨跌优先回退成分等权或 AMV 环比")

    # 汇总候选板块集合
    candidate_codes: Dict[str, Dict[str, Any]] = {}
    for code, hist in sec_hist.items():
        m = meta_map.get(code) or {}
        if m.get("exclude") or m.get("is_unmap"):
            continue
        last = hist[-1]
        if last["date"] != day and sec_hist:
            # 容忍缺日时取最新一条但保留
            pass
        binfo = boards_ths.get(code) or {}
        candidate_codes[code] = {
            "code": code,
            "name": last["name"] or binfo.get("name") or code,
            "level": last["level"],
            "l1": str(m.get("l1") or binfo.get("l1") or ("题材" if last["level"] == "CONCEPT" else "")),
            "hist": hist,
        }
    for code, binfo in boards_ths.items():
        if code not in candidate_codes:
            m = meta_map.get(code) or {}
            if m.get("exclude") or m.get("is_unmap"):
                continue
            candidate_codes[code] = {
                "code": code,
                "name": binfo["name"],
                "level": binfo["level"],
                "l1": str(m.get("l1") or binfo.get("l1") or ""),
                "hist": [],
            }

    if not candidate_codes:
        raise ValueError(f"在 {ddir} 未找到任何可用板块（amv_board.db 与 ths_board.db 均为空）")

    # 大盘 5 日基准收益（沪深300 -> 上证 -> 全市场等权）
    bench_5d: Optional[float] = None
    bench_10d: Optional[float] = None
    for bcode in ("000300.SH", "000001.SH"):
        if bcode in idx_closes:
            _, bench_5d, bench_10d, _ = _series_metrics(idx_closes[bcode])
            if bench_5d is not None:
                break
    if bench_5d is None and ohlcv:
        r5s = [
            (bars[-1][1] / bars[-6][1] - 1.0) * 100.0
            for bars in ohlcv.values()
            if len(bars) >= 6 and bars[-6][1] > 0
        ]
        if r5s:
            bench_5d = sum(r5s) / len(r5s)
    bench_5d = bench_5d or 0.0
    bench_10d = bench_10d or 0.0

    # 计算每个板块的原始特征
    raw_rows: List[Dict[str, Any]] = []
    stock_amv_map = extra_amv.get("stock_amv") or {}
    flow5_map = extra_amv.get("flow5") or {}
    for code, info in sorted(candidate_codes.items()):
        hist = info["hist"]
        members = (
            concept_members.get(code, []) if info["level"] == "CONCEPT" else board_members.get(code, [])
        )
        mstats = _member_stats(members, ohlcv, stock_amv_map, float_sh, names, day)

        closes_map = idx_closes.get(code) or board_closes.get(code) or {}
        pct_1d, ret_5d, ret_10d, dd_20h = _series_metrics(closes_map)
        if pct_1d is None:
            pct_1d = temp_pct.get(code)
        if pct_1d is None:
            pct_1d = mstats["ew_1d"]
        if pct_1d is None and len(hist) >= 2 and hist[-2]["amv"] > 0:
            pct_1d = (hist[-1]["amv"] / hist[-2]["amv"] - 1.0) * 100.0

        if ret_5d is None:
            ret_5d = mstats["ew_5d"]
        if ret_5d is None and len(hist) >= 6 and hist[-6]["amv"] > 0:
            ret_5d = (hist[-1]["amv"] / hist[-6]["amv"] - 1.0) * 100.0

        d5_pp: Optional[float] = None
        d20_pp: Optional[float] = None
        amv_state = "多"
        if hist:
            last_h = hist[-1]
            if last_h.get("d5") is not None:
                d5_pp = float(last_h["d5"]) * 100.0
            elif len(hist) >= 6:
                d5_pp = (last_h["share"] - hist[-6]["share"]) * 100.0
            if last_h.get("d20") is not None:
                d20_pp = float(last_h["d20"]) * 100.0
            elif len(hist) >= 20:
                d20_pp = (last_h["share"] - hist[-20]["share"]) * 100.0
            amvs = [h["amv"] for h in hist[-10:] if h["amv"] is not None]
            if amvs:
                amv_state = "多" if last_h["amv"] >= (sum(amvs) / len(amvs)) else "空"

        ex_5d = (ret_5d - bench_5d) if ret_5d is not None else (d5_pp * 5.0 if d5_pp is not None else 0.0)
        ex_10d = (ret_10d - bench_10d) if ret_10d is not None else (ex_5d * 1.4)
        breadth = mstats["ex_breadth"]
        if breadth is None:
            breadth = 0.6 if ex_5d > 0 else 0.35

        raw_rows.append({
            "code": code,
            "name": info["name"],
            "level": info["level"],
            "l1": info["l1"],
            "n_members": len(members),
            "pct": float(pct_1d or 0.0),
            "ex_ret_5d": float(ex_5d),
            "ex_ret_10d": float(ex_10d),
            "dd_20h": float(dd_20h if dd_20h is not None else (-1.0 if ex_5d >= 0 else -6.0)),
            "d5_pp": float(d5_pp or 0.0),
            "d20_pp": float(d20_pp or 0.0),
            "amv_state": amv_state,
            "flow_main_wan": float(flow5_map.get(code, 0.0)),
            "zt_cnt": int(mstats["zt_cnt"]),
            "zt_cnt_5d": int(mstats["zt_cnt_5d"]),
            "ex_topK_breadth": float(breadth),
            "leaders": mstats["leaders"],
            "core_mids": mstats["core_mids"],
            "weak_codes": mstats["weak_codes"],
        })

    # 等权横截面百分位打分（纯基础公开口径；跳过零方差特征）
    def _has_var(vals: Sequence[Optional[float]]) -> bool:
        uniq = {v for v in vals if v is not None}
        return len(uniq) >= 2

    feat_cols = [
        [r["ex_ret_5d"] for r in raw_rows],
        [r["d5_pp"] for r in raw_rows],
        [r["ex_topK_breadth"] for r in raw_rows],
        [float(r["zt_cnt_5d"]) for r in raw_rows],
    ]
    ranked_feats = [_pct_ranks(col) if _has_var(col) else None for col in feat_cols]
    p_ex = ranked_feats[0] or [50.0] * len(raw_rows)
    p_pct = _pct_ranks([r["pct"] for r in raw_rows])

    sectors: List[Dict[str, Any]] = []
    by_code: Dict[str, Dict[str, Any]] = {}
    sector_roles: Dict[str, Dict[str, Dict[str, Any]]] = {}
    stock_summary: Dict[str, Dict[str, Any]] = {}

    for idx, r in enumerate(raw_rows):
        comps = [col[idx] for col in ranked_feats if col is not None and col[idx] is not None]
        score = round(sum(comps) / len(comps), 2) if comps else 50.0
        crowd = round(0.6 * (p_ex[idx] or 50.0) + 0.4 * (p_pct[idx] or 50.0), 1)
        crowd_warn = bool(crowd >= 85.0 and r["pct"] > 2.0)

        is_broken = bool(r["dd_20h"] <= -8.0 or (r["ex_ret_5d"] < -3.0 and r["amv_state"] == "空"))
        if is_broken:
            grade, state, label, badge_key = "C", "BROKEN", "走坏", "broken"
            lc, cd, c_type, c_name = "TRUE_BROKEN", 3, 1, "趋势破位型C"
            reason = "开源降级口径：20日回撤或相对超额走弱触发走坏C"
        elif score >= 80.0:
            grade = "S"
            if crowd_warn:
                state, label, badge_key, lc = "MAIN_ACCEL", "拥挤", "accel", "CROWDED_WARN"
                reason = "开源降级口径：S级高强度且短线拥挤分偏高"
            else:
                state, label, badge_key, lc = "MAIN_ACCEL", "主升", "accel", "MAIN_UP"
                reason = "开源降级口径：S级主升（5日超额与份额迁移居前）"
            cd, c_type, c_name = 0, 0, ""
        elif score >= 65.0:
            grade = "A"
            if r["pct"] < 0 and r["ex_ret_5d"] > 0:
                state, label, badge_key, lc = "PULLBACK", "回调", "pullback", "BENIGN_PULLBACK"
                reason = "开源降级口径：A级缩量良性回调"
            elif r["d5_pp"] > 0 and r["ex_topK_breadth"] >= 0.5:
                state, label, badge_key, lc = "MAIN_ACCEL", "主升", "accel", "MAIN_UP"
                reason = "开源降级口径：A级主升发酵"
            else:
                state, label, badge_key, lc = "WATCH", "起势", "watch", "EMERGING"
                reason = "开源降级口径：A级起势观察"
            cd, c_type, c_name = 0, 0, ""
        elif score >= 50.0:
            grade = "B"
            if r["pct"] < 0:
                state, label, badge_key, lc = "PULLBACK", "回调", "pullback", "BENIGN_PULLBACK"
            else:
                state, label, badge_key, lc = "WATCH", "起势", "watch", "EMERGING"
            reason = "开源降级口径：B级跟踪观察"
            cd, c_type, c_name = 0, 0, ""
        else:
            grade, state, label, badge_key = "D", "NON", "平淡", "watch"
            lc, cd, c_type, c_name = "PASSIVE_FADED_D", 0, 0, ""
            reason = "开源降级口径：强度低于主线门槛"

        has_l, has_m = bool(r["leaders"]), bool(r["core_mids"])
        if has_l and has_m:
            ech_lbl, ech_val = "梯队齐涨", 82.0
        elif has_l:
            ech_lbl, ech_val = "龙头独行", 64.0
        elif has_m:
            ech_lbl, ech_val = "中军带队", 66.0
        else:
            ech_lbl, ech_val = "无梯队", 0.0

        rec_full = {
            "code": r["code"],
            "name": r["name"],
            "level": r["level"],
            "l1": r["l1"],
            "grade": grade,
            "state": state,
            "label": label,
            "badge_key": badge_key,
            "reason": reason,
            "mainline_score": score,
            "pct": round(r["pct"], 2),
            "amv_state": r["amv_state"],
            "d5_pp": round(r["d5_pp"], 3),
            "d20_pp": round(r["d20_pp"], 3),
            "resid_5d": round(r["ex_ret_5d"] * 0.8, 2),
            "ex_ret_5d": round(r["ex_ret_5d"], 2),
            "ex_ret_10d": round(r["ex_ret_10d"], 2),
            "dd_20h": round(r["dd_20h"], 2),
            "flow_ratio_5d": 0.0,
            "flow_main_wan": round(r["flow_main_wan"], 1),
            "zt_cnt": r["zt_cnt"],
            "zt_cnt_5d": r["zt_cnt_5d"],
            "amv_breadth": round(r["ex_topK_breadth"], 3),
            "rel_breadth_5d": round(r["ex_topK_breadth"], 3),
            "ws_5d": round(score / 100.0, 3),
            "days_in_pool": 1 if grade in ("S", "A", "B") else 0,
            "cooldown_left": cd,
            "n_members": r["n_members"],
            "lifecycle_stage": lc,
            "lifecycle_cn": LIFECYCLE_META.get(lc, "非主线"),
            "crowd_score": crowd,
            "crowd_warn": crowd_warn,
            "is_parasite": False,
            "ex_topK_pass": r["ex_topK_breadth"] >= 0.45,
            "ex_topK_breadth": round(r["ex_topK_breadth"], 3),
            "attr_purity": None,
            "folded_into_code": "",
            "c_type": c_type,
            "c_type_name": c_name,
            "echelon_health": ech_val,
            "echelon_label": ech_lbl,
            "macro_theme_id": "",
            "macro_theme_name": "",
            "n_tier1": len(r["leaders"]),
            "n_tier2": len(r["core_mids"]),
            "n_tier1_u40": sum(1 for x in r["leaders"] if not x["is_micro_cap"]),
            "n_tier1_micro": sum(1 for x in r["leaders"] if x["is_micro_cap"]),
            "leaders": r["leaders"],
            "core_mids": r["core_mids"],
        }
        compact = {k: v for k, v in rec_full.items() if k not in ("n_tier1", "n_tier2", "n_tier1_u40", "n_tier1_micro", "leaders", "core_mids")}
        by_code[r["code"]] = compact
        if grade in ("S", "A", "B", "C"):
            sectors.append(rec_full)

        # 填充角色与个股摘要
        rmap: Dict[str, Dict[str, Any]] = {}
        for x in r["leaders"]:
            is_mic = bool(x["is_micro_cap"])
            rmap[x["code6"]] = {
                "tier": "TIER1_UP_LEADER",
                "label": "龙头(微)" if is_mic else "龙头",
                "key": "leader",
                "reason": f"开源降级：15日{x['zt_15d']}涨停/涨幅{x['ret_15d']:.1f}%",
                "streak_15d": x["streak"],
                "zt_15d": x["zt_15d"],
                "rel_w_pct": 0.0,
                "leader_ew20": x["leader_ew20"],
                "is_micro_cap": is_mic,
            }
            if x["code6"] not in stock_summary:
                stock_summary[x["code6"]] = _mk_stock_summary_item(rec_full, rmap[x["code6"]], is_leader=True, is_mid=False)
        for x in r["core_mids"]:
            rmap[x["code6"]] = {
                "tier": "TIER2_WEIGHT_LEADER",
                "label": "中军",
                "key": "core",
                "reason": f"开源降级：占比{x['rel_w_pct']:.2f}%且站上MA20",
                "streak_15d": 0,
                "zt_15d": 0,
                "rel_w_pct": x["rel_w_pct"],
                "leader_ew20": x["leader_ew20"],
                "is_micro_cap": False,
            }
            if x["code6"] not in stock_summary:
                stock_summary[x["code6"]] = _mk_stock_summary_item(rec_full, rmap[x["code6"]], is_leader=False, is_mid=True)
        if rmap:
            sector_roles[r["code"]] = rmap

        for wc in r["weak_codes"]:
            if wc not in stock_summary:
                stock_summary[wc] = {
                    "best_role": "TIER3_WEAK_LAGGARD",
                    "role_label": "弱",
                    "role_key": "weak",
                    "role_sector_code": r["code"],
                    "role_sector_name": r["name"],
                    "role_reason": "开源降级：跌破MA20（弱势掉队）",
                    "is_sa_leader": False,
                    "is_core_mid": False,
                    "primary_sector_code": r["code"],
                    "primary_sector_name": r["name"],
                    "primary_grade": grade,
                    "primary_state": state,
                    "primary_label": label,
                    "primary_key": badge_key,
                    "best_ml_code": r["code"],
                    "best_ml_name": r["name"],
                    "best_ml_level": r["level"],
                    "best_ml_grade": grade,
                    "best_ml_state": state,
                    "best_ml_label": label,
                    "best_ml_key": badge_key,
                    "best_ml_score": score,
                    "any_broken_c": is_broken,
                    "broken_c_names": [r["name"]] if is_broken else [],
                    "lifecycle_stage": lc,
                    "crowd_warn": crowd_warn,
                    "is_micro_cap": False,
                    "macro_theme_id": "",
                    "macro_theme_name": "",
                }

    sectors.sort(key=lambda s: (-float(s["mainline_score"]), s["code"]))

    # 聚合宏观赛道（空头态自动收口为空）并回填个股摘要赛道归属
    macro_themes = _build_macro_themes(sectors, by_code, mkt_state3)
    for item in stock_summary.values():
        b_info = by_code.get(item.get("best_ml_code") or "")
        if b_info:
            item["macro_theme_id"] = b_info.get("macro_theme_id") or ""
            item["macro_theme_name"] = b_info.get("macro_theme_name") or ""

    # 概念聚类与寄生标注
    concept_secs = [s for s in sectors if s["level"] == "CONCEPT"]
    concept_clusters, concept_to_cluster, parasite_codes = _cluster_concepts(concept_secs, concept_members)
    theme_by_id = {th["theme_id"]: th for th in macro_themes}
    for pc in parasite_codes:
        if pc in by_code:
            by_code[pc]["is_parasite"] = True
            tid = by_code[pc].get("macro_theme_id") or ""
            if tid in theme_by_id:
                theme_by_id[tid]["folded_parasite_concepts"].append(by_code[pc]["name"])
    for s in sectors:
        if s["code"] in parasite_codes:
            s["is_parasite"] = True

    counts, by_level, lc_counts = _count_grades_and_lifecycle(by_code)

    return {
        "meta": {
            "schema_version": SCHEMA_VERSION,
            "document_type": DOCUMENT_TYPE,
            "v3_engine_version": OPEN_ENGINE_VERSION,
            "demo": False,
            "mode": "degraded",
            "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "asof": day,
            "amv_regime": regime,
            "mkt_state3": mkt_state3,
            "counts": counts,
            "by_level_counts": by_level,
            "lifecycle_counts": lc_counts,
            "macro_theme_count": len(macro_themes),
            "parasite_blocked_concepts": len(parasite_codes),
            "caliber": OPEN_CALIBER,
            "concept_cluster_stats": {
                "method": "Open_Jaccard_Cluster_v1",
                "n_concepts": len(concept_to_cluster),
                "n_clusters": len(concept_clusters),
                "n_macro_themes": len(macro_themes),
                "n_parasite_blocked": len(parasite_codes),
            },
            "warnings": warnings,
        },
        "macro_themes": macro_themes,
        "sectors": sectors,
        "by_code": by_code,
        "sector_roles": sector_roles,
        "stock_summary": stock_summary,
        "concept_clusters": concept_clusters,
        "concept_to_cluster": concept_to_cluster,
    }


def _build_macro_themes(
    sectors: List[Dict[str, Any]],
    by_code: Dict[str, Dict[str, Any]],
    mkt_state3: str,
) -> List[Dict[str, Any]]:
    if mkt_state3 == "空":
        return []
    active = [s for s in sectors if s["grade"] in ("S", "A", "B")]
    if not active:
        return []

    groups: Dict[str, List[Dict[str, Any]]] = {}
    for s in active:
        gkey = s.get("l1") or s["name"]
        if gkey == "题材":
            gkey = s["name"]
        groups.setdefault(gkey, []).append(s)

    ranked = sorted(
        groups.items(),
        key=lambda kv: (-max(x["mainline_score"] for x in kv[1]), kv[0]),
    )[:6]

    themes: List[Dict[str, Any]] = []
    for idx, (gname, grp) in enumerate(ranked, 1):
        tid = f"TH_{idx:02d}"
        grp_sorted = sorted(grp, key=lambda x: -float(x["mainline_score"]))
        lead_sec = grp_sorted[0]
        l2s = [_mk_sub_chip(s) for s in grp_sorted if s["level"] == "L2"]
        l3s = [_mk_sub_chip(s) for s in grp_sorted if s["level"] == "L3"]
        cons = [_mk_sub_chip(s) for s in grp_sorted if s["level"] == "CONCEPT"]
        tname = f"{gname}·{lead_sec['name']}" if gname != lead_sec["name"] else lead_sec["name"]

        u40: List[Dict[str, Any]] = []
        micro: List[Dict[str, Any]] = []
        mids: List[Dict[str, Any]] = []
        seen_stk: Set[str] = set()
        for s in grp_sorted:
            s["macro_theme_id"] = tid
            s["macro_theme_name"] = tname
            if s["code"] in by_code:
                by_code[s["code"]]["macro_theme_id"] = tid
                by_code[s["code"]]["macro_theme_name"] = tname
            for x in s.get("leaders") or []:
                if x["code6"] in seen_stk:
                    continue
                seen_stk.add(x["code6"])
                rec = dict(x, from_sector=s["name"])
                if x.get("is_micro_cap"):
                    micro.append(rec)
                else:
                    u40.append(rec)
            for x in s.get("core_mids") or []:
                if x["code6"] in seen_stk:
                    continue
                seen_stk.add(x["code6"])
                mids.append(dict(x, from_sector=s["name"]))

        top_pcts = [float(s["pct"]) for s in grp_sorted[:3]]
        top_ex5 = [float(s["ex_ret_5d"]) for s in grp_sorted[:3]]
        lc_counts: Dict[str, int] = {}
        for s in grp_sorted:
            lc = s["lifecycle_stage"]
            lc_counts[lc] = lc_counts.get(lc, 0) + 1

        themes.append({
            "theme_id": tid,
            "rank": idx,
            "theme_name": tname,
            "mother_concept": cons[0]["name"] if cons else lead_sec["name"],
            "core_l2": l2s[0]["name"] if l2s else lead_sec["name"],
            "theme_grade": lead_sec["grade"],
            "theme_score": round(lead_sec["mainline_score"], 1),
            "theme_pct": round(sum(top_pcts) / len(top_pcts), 2),
            "lifecycle_stage": lead_sec["lifecycle_stage"],
            "lifecycle_cn": lead_sec["lifecycle_cn"],
            "lifecycle_counts": lc_counts,
            "crowd_score": lead_sec["crowd_score"],
            "crowd_warn": lead_sec["crowd_warn"],
            "echelon_health": lead_sec["echelon_health"],
            "echelon_label": lead_sec["echelon_label"],
            "ex_topK_breadth": lead_sec["ex_topK_breadth"],
            "top3_ret_5d": round(sum(top_ex5) / len(top_ex5), 2),
            "top3_ex_ret_5d": round(sum(top_ex5) / len(top_ex5), 2),
            "n_sectors": len(grp_sorted),
            "l2_sectors": l2s,
            "l3_sectors": l3s,
            "core_concepts": cons,
            "folded_parasite_concepts": [],
            "u40_leaders": u40[:6],
            "micro_cap_leaders": micro[:4],
            "core_mids": mids[:6],
        })
    return themes
