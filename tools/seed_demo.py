#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复盘六格 · 演示数据种子（DEMO，非真实行情，仅用于演示面板效果）。"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date as _date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

TOOL_NAME = "tools/seed_demo.py"
DEMO_TAG = "DEMO 数据，非真实行情，仅用于演示面板效果"
MARKER_NAME = ".panel_demo_marker.json"
DEFAULT_DIRNAME = "panel_demo_ws"
CALIBER = "DEMO 演示数据：份额=自造权重逐日归一（非真实行情，非 AMV 口径、非成交额口径），数值仅用于演示面板效果"

L2_COUNT, MEMBERS_PER_SECTOR, HISTORY_DAYS = 24, 6, 12
TOTAL_AMV, ZT_TOTAL_CAP, DT_TOTAL = 128600.0, 0.28, 5

REPO = Path(__file__).resolve().parents[1]
PROD_WS = REPO.parents[1] if len(REPO.parents) > 1 else REPO.parent
PROD_DATA = PROD_WS / "data"
BUILDER = REPO / "tools" / "review" / "review_six_build.py"

SECTOR_SPEC: List[Tuple[str, float, float, float, float, str, int]] = [
    ("P", 0.052, +0.0200, 0.0015, +2.40, "多", 0), ("P", 0.048, +0.0200, 0.0015, +1.85, "多", 0),
    ("P", 0.044, +0.0200, 0.0015, +1.10, "多", 0), ("P", 0.040, +0.0200, 0.0015, +0.62, "多", 0),
    ("C", 0.038, +0.0100, 0.0012, +0.35, "空", 0), ("C", 0.036, +0.0100, 0.0012, -0.45, "空", 0),
    ("C", 0.034, +0.0100, 0.0012, +0.72, "空", 0), ("C", 0.032, +0.0100, 0.0012, +0.18, "空", 0),
    ("S", 0.050, +0.0110, 0.0012, +3.60, "多", 5), ("S", 0.046, +0.0110, 0.0012, +2.70, "多", 4),
    ("S", 0.042, +0.0110, 0.0012, +2.10, "多", 3), ("S", 0.038, +0.0110, 0.0012, +1.40, "多", 2),
    ("S", 0.036, +0.0110, 0.0012, +0.90, "多", 3),
    ("O", 0.048, -0.0180, 0.0020, -3.10, "空", 0), ("O", 0.044, -0.0180, 0.0020, -2.40, "空", 0),
    ("O", 0.040, -0.0180, 0.0020, -1.90, "空", 0), ("O", 0.036, -0.0180, 0.0020, -1.20, "空", 0),
    ("O", 0.034, -0.0180, 0.0020, -0.70, "空", 0),
    ("L", 0.030, -0.0140, 0.0015, +4.20, "多", 1), ("L", 0.028, -0.0140, 0.0015, +2.60, "多", 0),
    ("L", 0.026, -0.0140, 0.0015, +1.50, "多", 0),
    ("N", 0.030, +0.0010, 0.0020, +0.40, "多", 0), ("N", 0.028, -0.0010, 0.0020, -0.50, "空", 0),
    ("N", 0.026, +0.0000, 0.0020, +0.05, "空", 0),
]


def _jwrite(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _jread(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm_date(raw: str) -> str:
    digits = str(raw or "").strip().replace("-", "")
    if len(digits) != 8 or not digits.isdigit():
        raise SystemExit(f"[seed_demo] 日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _date8(date: str) -> str:
    return date.replace("-", "")


def _default_target() -> str:
    d = _date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def _trade_calendar(end: str, n: int) -> List[str]:
    cur, days = _date.fromisoformat(end), []
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur -= timedelta(days=1)
    return list(reversed(days))


def _guard_target(path: Path) -> Path:
    rp = path.expanduser().resolve()
    if rp.parent == rp:
        raise SystemExit(f"[seed_demo] 拒绝使用盘根目录：{rp}")
    if rp == Path.home().resolve():
        raise SystemExit(f"[seed_demo] 拒绝直接使用家目录：{rp}")
    repo = REPO.resolve()
    env_raw = os.environ.get("PANEL_V2_DATA_DIR", "").strip()
    env_data = Path(env_raw).expanduser().resolve() if env_raw else None
    if repo.parent.name == "projects":
        prod_ws = repo.parents[1] if len(repo.parents) > 1 else repo.parent
        guarded = [(repo, "panel-v2 仓库"), (prod_ws, "生产工作区（含生产 data/）")]
        if env_data is not None:
            guarded.append((env_data, "环境变量 PANEL_V2_DATA_DIR 指向的数据目录"))
        for bad, why in guarded:
            if rp == bad or bad in rp.parents:
                raise SystemExit(f"[seed_demo] 拒绝写入{why}：{rp}\n           演示数据换一个 --out")
        return rp
    portable_root = repo.parent
    if rp == portable_root:
        raise SystemExit(f"[seed_demo] 拒绝直接写入便携包根目录：{rp}")
    guarded_p = [(repo, "便携包程序目录 app/"), (portable_root / "runtime", "便携包运行时目录 runtime/"),
                 (portable_root / "data", "便携包用户数据目录 data/")]
    if env_data is not None:
        guarded_p.append((env_data, "环境变量 PANEL_V2_DATA_DIR 指向的数据目录"))
    for bad, why in guarded_p:
        if rp == bad or bad in rp.parents:
            raise SystemExit(f"[seed_demo] 拒绝写入{why}：{rp}")
    return rp


def _marker_doc(target: str) -> Dict[str, Any]:
    return {"demo": True, "tool": TOOL_NAME, "note": DEMO_TAG, "target_date": target}


def _sector_records() -> List[Dict[str, Any]]:
    return [{"code": f"88D{i:03d}.TI", "name": f"示例行业 {i:02d}", "kind": k, "base": b,
             "drift": d, "jitter": j, "pct": p, "state": s, "limitup": lu}
            for i, (k, b, d, j, p, s, lu) in enumerate(SECTOR_SPEC, 1)]


def _build_shares(dates: List[str], recs: List[Dict[str, Any]], rng: random.Random) -> Dict[str, Dict[str, float]]:
    w = {r["code"]: r["base"] for r in recs}
    out: Dict[str, Dict[str, float]] = {}
    for i, d in enumerate(dates):
        if i:
            for r in recs:
                w[r["code"]] *= 1.0 + r["drift"] + rng.uniform(-r["jitter"], r["jitter"])
        tot = sum(w.values())
        out[d] = {c: w[c] / tot for c in w}
    return out


def _delta(shares: Dict[str, Dict[str, float]], dates: List[str], idx: int, code: str, back: int) -> float | None:
    return None if idx - back < 0 else shares[dates[idx]][code] - shares[dates[idx - back]][code]


def _stock_book(recs: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, str]]]:
    book, idx = {}, 0
    for r in recs:
        book[r["code"]] = [{"ticker": f"{600000 + idx + j:06d}", "name": f"示例个股 {idx + j + 1:03d}"} for j in range(MEMBERS_PER_SECTOR)]
        idx += MEMBERS_PER_SECTOR
    return book


def _cnt_plan(n: int) -> List[int]:
    return ([4, 3, 3] + [2] * max(0, round(n * ZT_TOTAL_CAP)) + [1] * n)[:n]


def _build_limitup(recs: List[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    plan, items, top, k = _cnt_plan(sum(r["limitup"] for r in recs)), [], [], 0
    for r in recs:
        if not (n := r["limitup"]):
            continue
        for m in book[r["code"]][:n]:
            items.append({"ticker": m["ticker"], "name": m["name"], "continue_day_cnt": plan[k], "board": r["name"]})
            k += 1
        top.append({"code": r["code"], "name": r["name"], "n": n})
    items.sort(key=lambda it: (-int(it["continue_day_cnt"]), it["ticker"]))
    top.sort(key=lambda x: (-x["n"], x["code"]))
    return items, top


def _db_open(path: Path, ddl: List[str]) -> sqlite3.Connection:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(str(path))
    for stmt in ddl:
        con.execute(stmt)
    con.execute("create table if not exists meta (key text primary key, value text)")
    con.execute("insert or replace into meta(key, value) values (?, ?)", ("demo", DEMO_TAG))
    return con


def write_amv_board(path: Path, dates: List[str], shares: Dict[str, Dict[str, float]],
                    recs: List[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]] | None = None) -> int:
    con = _db_open(path, [
        "CREATE TABLE daily_total (date TEXT PRIMARY KEY, total REAL NOT NULL)",
        "CREATE TABLE sector_daily (date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER, d1 REAL, d5 REAL, d20 REAL, PRIMARY KEY (date, level, code))",
        "CREATE TABLE sector_meta (level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, l1 TEXT, exclude INTEGER NOT NULL DEFAULT 0, is_unmap INTEGER NOT NULL DEFAULT 0, level_num INTEGER, ord INTEGER, PRIMARY KEY (level, code))",
        "CREATE TABLE stock_amv (date TEXT NOT NULL, stock TEXT NOT NULL, amv REAL, PRIMARY KEY (date, stock))",
        "CREATE TABLE stock_state (stock TEXT NOT NULL, date TEXT NOT NULL, alive REAL, sh REAL, PRIMARY KEY (stock, date))",
        "CREATE TABLE stock_top (date TEXT NOT NULL, sector_code TEXT NOT NULL, stock_code TEXT NOT NULL, stock_name TEXT, amt REAL, contrib REAL, rank INTEGER, PRIMARY KEY (date, sector_code, stock_code))",
        "CREATE TABLE board_flow (date TEXT NOT NULL, board_code TEXT NOT NULL, main_net REAL, main_pct REAL, close REAL, pct REAL, flow_em REAL, flow_em_pct REAL, flow_calc REAL, flow_main REAL, o REAL, h REAL, l REAL, amt REAL, PRIMARY KEY (date, board_code))",
        "CREATE TABLE stock_flow (date TEXT NOT NULL, stock_code TEXT NOT NULL, main_flow REAL, PRIMARY KEY (date, stock_code))",
        "CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT)",
    ])
    try:
        rows, tot_rows, bf_rows, sa_rows, st_rows, top_rows = [], [], [], [], [], []
        board_close = {r["code"]: 1000.0 for r in recs}
        for idx, d in enumerate(dates):
            day = shares[d]
            rank = {code: i for i, (code, _) in enumerate(sorted(day.items(), key=lambda kv: -kv[1]), 1)}
            tot_yuan = TOTAL_AMV * 1e8 * (1.0 + 0.002 * (idx - len(dates) + 1))
            tot_rows.append((d, round(tot_yuan, 2)))
            for r in recs:
                code, share = r["code"], day[r["code"]]
                rows.append((d, "L2", code, r["name"], share * TOTAL_AMV, share, rank[code],
                             _delta(shares, dates, idx, code, 1), _delta(shares, dates, idx, code, 5), None))
                day_pct = r["pct"] if idx == len(dates) - 1 else round(r["drift"] * 100.0, 2)
                board_close[code] = round(board_close[code] * (1.0 + day_pct / 100.0), 4)
                bf_rows.append((d, code, None, None, board_close[code], day_pct, None, None, None, None, None, None, None, round(share * 1.4e12, 2)))
                if book and code in book:
                    mems = book[code]
                    per_amv = (share * tot_yuan) / max(1, len(mems))
                    for m_i, m in enumerate(mems, 1):
                        sa_rows.append((d, m["ticker"], round(per_amv, 2)))
                        if idx == len(dates) - 1:
                            st_rows.append((m["ticker"], d, round(per_amv / 15.0, 2), 1.0e8))
                            top_rows.append((d, code, m["ticker"], m["name"], round(per_amv * 0.05, 2), round(per_amv, 2), m_i))
        con.executemany("insert into daily_total values (?,?)", tot_rows)
        con.executemany("insert into sector_daily values (?,?,?,?,?,?,?,?,?,?)", rows)
        con.executemany("insert into sector_meta values (?,?,?,?,?,?,?,?)",
                        [("L2", r["code"], r["name"], f"示例一级 {(i // 4) + 1:02d}", 0, 0, 2, i) for i, r in enumerate(recs)])
        con.executemany("insert into board_flow values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", bf_rows)
        if sa_rows:
            con.executemany("insert into stock_amv values (?,?,?)", sa_rows)
        if st_rows:
            con.executemany("insert into stock_state values (?,?,?,?)", st_rows)
        if top_rows:
            con.executemany("insert into stock_top values (?,?,?,?,?,?,?)", top_rows)
        con.executemany("insert or replace into store_meta(key, value) values (?, ?)", [
            ("caliber", "DEMO 演示数据（自造权重逐日归一）"), ("engine", "demo_seed v1（非 AMV）"),
            ("init_date", dates[0].replace("-", "") if dates else ""), ("latest_date", dates[-1].replace("-", "") if dates else ""), ("demo", DEMO_TAG),
        ])
        con.commit()
    finally:
        con.close()
    return len(rows)


def write_ths_board(path: Path, recs: List[Dict[str, Any]], book: Dict[str, List[Dict[str, str]]]) -> int:
    con = _db_open(path, [
        "CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER, kind TEXT, parent_code TEXT)",
        "CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock))",
        "CREATE INDEX idx_board_member_stock ON board_member(stock)",
    ])
    try:
        con.executemany("insert into board values (?,?,?,?,?)", [(r["code"], r["name"], 2, r["kind"], "") for r in recs])
        members = [(r["code"], m["ticker"]) for r in recs for m in book[r["code"]]]
        con.executemany("insert into board_member values (?,?)", members)
        con.commit()
    finally:
        con.close()
    return len(members)


def write_track_pool(path: Path, date: str, items: List[Dict[str, Any]], dates: List[str] | None = None,
                     book: Dict[str, List[Dict[str, str]]] | None = None, rng: random.Random | None = None) -> None:
    zt = len(items)
    lb2plus = sum(1 for it in items if int(it["continue_day_cnt"]) >= 2)
    height = max((int(it["continue_day_cnt"]) for it in items), default=0)
    cal, rgen = dates or [date], rng or random.Random(20260101)
    con = _db_open(path, [
        "CREATE TABLE sentiment (trade_date TEXT NOT NULL, ts TEXT NOT NULL, zt_total REAL, zt_ever REAL, dt_total REAL, dt_ever REAL, zt_pure REAL, dt_pure REAL, lb_all REAL, lb_pure REAL, height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL, zt_fd REAL, dt_fd REAL, turnover_zt REAL, reseal_rate REAL, zt_ever_pure REAL, dt_ever_pure REAL, up5 REAL, down5 REAL, seal_ok REAL, seal_fail REAL, hgt_net REAL, sgt_net REAL, rz_bal REAL, rq_bal REAL, etf_ns REAL, etf_ns_amt REAL, lhb_buy REAL, lhb_sell REAL, nh20 REAL, nl20 REAL, stage TEXT, stage_note TEXT, premium REAL, promotion_2b REAL, promotion_3b REAL, promotion_4b REAL, promotion_5b REAL, PRIMARY KEY (trade_date, ts))",
        "CREATE TABLE kline (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))",
        "CREATE TABLE float_anchor (code TEXT PRIMARY KEY, float_shares REAL NOT NULL, total_shares REAL, free_float_shares REAL, updated_at TEXT)",
    ])
    try:
        s_rows = []
        for d in cal:
            is_last = (d == date)
            d_zt = zt if is_last else max(8, zt + rgen.randint(-5, 5))
            d_dt = DT_TOTAL if is_last else max(1, DT_TOTAL + rgen.randint(-3, 4))
            d_zt_p, d_dt_p = max(0, d_zt - 2), max(0, d_dt - 1)
            d_lb2 = lb2plus if is_last else max(2, lb2plus + rgen.randint(-2, 2))
            d_h = height if is_last else max(2, height + rgen.randint(-1, 1))
            up_c = 2850 + rgen.randint(-500, 500)
            s_rows.append((
                _date8(d), "close", float(d_zt), float(d_zt + 8), float(d_dt), float(d_dt + 3),
                float(d_zt_p), float(d_dt_p), float(d_lb2), float(max(0, d_lb2 - 1)), float(d_h), float(d_lb2),
                float(up_c), float(5100 - up_c), 12.5, 1.2, float(max(1, d_zt - 3)), 68.5,
                float(d_zt_p + 6), float(d_dt_p + 2), 210.0, 85.0, 10.2, 3.1, 18.0, 12.0,
                16800.0, 120.0, 2.5, 3.8, 28.0, 24.0, 180.0, 65.0,
                "高潮" if is_last else "发酵", "DEMO 演示：示例情绪阶段，非真实读数", None, 32.0, 25.0, 20.0, 15.0,
            ))
        con.executemany("INSERT INTO sentiment VALUES (" + ",".join("?" * 41) + ")", s_rows)
        if book:
            k_rows, f_rows = [], []
            for mems in book.values():
                for m in mems:
                    c6, ts = m["ticker"], f"{m['ticker']}.SH"
                    base = 12.0 + (int(c6) % 30)
                    f_rows.append((c6, 1.0e8, 1.2e8, 0.9e8, f"{date}T15:00:00+08:00"))
                    for idx, d in enumerate(cal):
                        c = round(base * (1.0 + 0.005 * (idx - len(cal) + 1)), 2)
                        k_rows.append((ts, _date8(d), c, round(c * 1.02, 2), round(c * 0.98, 2), c, 2.0e6, round(c * 2.0e6, 2)))
            con.executemany("INSERT OR REPLACE INTO kline VALUES (?,?,?,?,?,?,?,?)", k_rows)
            con.executemany("INSERT OR REPLACE INTO float_anchor VALUES (?,?,?,?,?)", f_rows)
        con.commit()
    finally:
        con.close()


def write_index_daily(path: Path, dates: List[str], rng: random.Random) -> None:
    con = _db_open(path, ["CREATE TABLE index_daily (date TEXT NOT NULL, code TEXT NOT NULL, turnover REAL, PRIMARY KEY (date, code))"])
    try:
        rows = []
        for d in dates:
            rows.append((_date8(d), "000001.SH", round(6.10e11 + rng.uniform(-3.0e10, 3.0e10), 2)))
            rows.append((_date8(d), "399001.SZ", round(8.35e11 + rng.uniform(-4.0e10, 4.0e10), 2)))
        con.executemany("insert into index_daily values (?,?,?)", rows)
        con.commit()
    finally:
        con.close()


def write_panel_jsons(panel_dir: Path, date: str, dates: List[str], recs: List[Dict[str, Any]],
                      shares: Dict[str, Dict[str, float]], items: List[Dict[str, Any]], top_boards: List[Dict[str, Any]]) -> None:
    day, switch_day = shares[date], dates[-5]
    _jwrite(panel_dir / "sector_temp_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "date": date,
        "boards": [{"code": r["code"], "name": r["name"], "level": "L2", "date": date, "state": r["state"],
                    "pct": r["pct"], "weight": round(day[r["code"]], 6), "amv": round(day[r["code"]] * TOTAL_AMV, 2)} for r in recs],
    })
    _jwrite(panel_dir / f"sector_ladder_{_date8(date)}.json", {
        "_comment": DEMO_TAG, "demo": True, "trade_date": date, "limitup_total": len(items),
        "top_boards": top_boards, "note": "演示数据：limitup_total 与涨停池 pagination.total 取同一个数",
    })
    _jwrite(panel_dir / "amv_regime_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "date": date, "amv": TOTAL_AMV, "ma10": round(TOTAL_AMV * 1.0434, 2),
        "state": "空", "pct": -1.24, "resonance": True,
        "last_switch": {"date": switch_day, "mark": "多转空", "trigger": "共振", "dir": "空", "delay_any": 0, "delay_track": 0},
        "recent_switches": [{"date": dates[-11], "dir": "多", "mark": "空转多", "trigger": "共振"},
                            {"date": switch_day, "dir": "空", "mark": "多转空", "trigger": "共振"}],
    })
    _jwrite(panel_dir / "position_cap_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "trade_date": date, "final_pct": 30, "base_pct": 50,
        "cap_amount": round(494200.00 * 0.30, 2), "total_asset": 494200.00,
        "factors": [{"name": "多头家数", "value": "28.45% < 40%", "mult": 0.8}, {"name": "AMV 结构", "value": "空（低于 MA10）", "mult": 0.75}],
        "note": "DEMO 演示数据，非真实仓位",
    })
    _jwrite(panel_dir / "amv_breadth_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "date": date,
        "market": {"ratio": 0.2845, "multi": 41, "valid": 144, "series": [
            {"date": dates[-3], "ratio": 0.3291, "multi": 47, "valid": 144},
            {"date": dates[-2], "ratio": 0.3021, "multi": 44, "valid": 144},
            {"date": date, "ratio": 0.2845, "multi": 41, "valid": 144},
        ]},
    })


def write_full_demo_extras(out: Path, data_dir: Path, panel_dir: Path, date: str, dates: List[str],
                           recs: List[Dict[str, Any]], shares: Dict[str, Dict[str, float]],
                           book: Dict[str, List[Dict[str, str]]], rng: random.Random) -> None:
    d8, asof = _date8(date), f"{date} 15:00:00"
    cal310 = _trade_calendar(date, 310)
    cal260, thm_dir = cal310[-260:], data_dir / "panel_v2" / "thermometer"

    def _meta(doc_type: str, **kw: Any) -> Dict[str, Any]:
        return {"schema_version": "1.0.0", "document_type": doc_type, "trade_date": date,
                "generated_at": asof, "producer": TOOL_NAME, "demo": True, **kw}

    a_all, val = [], 1000.0
    for d in cal310:
        prev = val
        val = round(val * (1.0 + rng.uniform(-0.012, 0.014)), 2)
        a_all.append({"date": d, "close": val, "high": round(val * (1.0 + rng.uniform(0.002, 0.012)), 2),
                      "pct": round((val / prev - 1.0) * 100.0, 2), "ma10": round(val * 0.992, 2), "ma20": round(val * 0.985, 2), "amount": 1.45e12})
    a_series = a_all[-60:]
    _jwrite(panel_dir / "all_a_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "code": "880008", "name": "全A等权(DEMO)", "date": date,
        "close": a_series[-1]["close"], "pct": a_series[-1]["pct"], "ma10": a_series[-1]["ma10"], "ma20": a_series[-1]["ma20"],
        "ma60": round(a_series[0]["close"], 2), "state": "多", "series": a_series, "source": "demo_seed", "generated_at": asof,
    })
    _jwrite(thm_dir / "index_880008_series.json", {
        "meta": {"merged_last": d8, "rows": len(a_all), "demo": True, "note": DEMO_TAG},
        "series": [{"date": _date8(x["date"]), "close": x["close"], "high": x["high"]} for x in a_all],
    })
    mg_series, rz_bal = [], 18500.0
    for d in cal310[-261:-1]:
        rz_net, prev_bal = round(rng.uniform(-120.0, 140.0), 4), rz_bal
        rz_bal, amt_yi = round(max(12000.0, rz_bal + rz_net), 4), round(14500.0 + rng.uniform(-2200.0, 2800.0), 2)
        mg_series.append({"date": _date8(d), "rz_bal_yi": rz_bal, "rq_bal_yi": round(110.0 + rng.uniform(-10.0, 12.0), 4),
                          "rzrq_bal_yi": round(rz_bal + 110.0, 4), "rz_buy_yi": round(amt_yi * rng.uniform(0.075, 0.105), 4),
                          "rz_net_yi": rz_net, "rz_chg_pct": round(rz_net / prev_bal * 100.0, 4), "amount_yi": amt_yi,
                          "rz_net_pct_amt": round(rz_net / amt_yi * 100.0, 4), "rz_buy_pct_amt": round(rng.uniform(7.5, 10.5), 4)})
    _jwrite(thm_dir / "margin_market_series.json", {
        "meta": {"source": "demo:seed_demo（全市场两融 T-1 演示序列）", "rows": len(mg_series), "first": mg_series[0]["date"], "last": mg_series[-1]["date"], "demo": True, "note": DEMO_TAG},
        "series": mg_series,
    })
    dg_series = [{"date": _date8(d), "net_sum": round((ny := round(rng.uniform(-18.0, 36.0), 4)) * 1e8, 2), "net_yi": ny,
                  "buy_yi": round(abs(ny) + rng.uniform(45.0, 95.0), 4), "sell_yi": round(rng.uniform(40.0, 85.0), 4),
                  "n": (ns := rng.randint(45, 85)), "n_net": ns, "source": "demo:seed_demo"} for d in cal260]
    _jwrite(thm_dir / "dragon_market_series.json", {
        "meta": {"source": "demo:seed_demo（全市场龙虎榜日汇总演示序列）", "rows": len(dg_series), "first": dg_series[0]["date"], "last": dg_series[-1]["date"], "demo": True, "note": DEMO_TAG},
        "series": dg_series,
    })
    hcl_pts = [[_date8(d), round(32.0 + 8.0 * ((i % 25) / 25.0), 2)] for i, d in enumerate(_trade_calendar(date, 250))]
    _jwrite(data_dir / "hcl_latest.json", {
        "demo": True, "date": d8, "hcl_raw": hcl_pts[-1][1], "hcl_smooth": hcl_pts[-1][1], "pct_5y": 38.5, "chg_1d": 0.4, "chg_5d": -1.1,
        "peak_all": {"date": hcl_pts[-20][0], "value": 40.0}, "history_len": len(hcl_pts),
        "series": hcl_pts, "series_smooth": hcl_pts, "series_all": hcl_pts, "series_all_smooth": hcl_pts,
        "source": "demo_seed", "caliber": {"name": "DEMO 演示 HCL", "universe": L2_COUNT, "with_data": L2_COUNT},
    })
    leaders = [{"code": r["code"], "name": r["name"], "amv_pct": round(r["pct"] * 1.1, 2), "change_pct": r["pct"]} for r in sorted(recs, key=lambda x: -x["pct"])[:5]]
    laggards = [{"code": r["code"], "name": r["name"], "amv_pct": round(r["pct"] * 1.1, 2), "change_pct": r["pct"]} for r in sorted(recs, key=lambda x: x["pct"])[:5]]
    _jwrite(panel_dir / "amv_live.json", {
        "meta": _meta("amv_live", source="demo_seed"), "asof": asof, "trade_date": date, "tick_date": date, "phase": "CLOSED",
        "source": "demo_seed", "state_date": date, "coverage": {"valid": 144, "denom": 144, "denom_kind": "tradable", "pct": 1.0, "threshold": 0.95, "ok": True},
        "all": {"amv": TOTAL_AMV * 1e8, "amv_pct": -1.24}, "indices": [{"code": "000300", "name": "沪深300(DEMO)", "amv": 3.2e12, "amv_pct": -0.65}],
        "sectors": {"leaders": leaders, "laggards": laggards}, "forecast": {"ok": False, "note": DEMO_TAG},
        "breadth": {"advance": 2850, "decline": 2100, "flat": 150}, "holdings": [],
    })
    b_map = {r["code"]: {"name": r["name"], "amv_pct": round(r["pct"] * 0.9, 2), "amt_share": round(shares[date][r["code"]] * 100.0, 4),
                         "change_pct": r["pct"], "chg_e": r["pct"], "chg_w": r["pct"]} for r in recs}
    snaps = [{"ts": f"{date} {hm}", "all": v, "boards": b_map} for hm, v in (("09:35:00", 0.35), ("10:30:00", -0.18), ("11:30:00", -0.62), ("14:00:00", -0.95), ("15:00:00", -1.24))]
    _jwrite(panel_dir / "amv_live_sector_track.json", {"meta": _meta("amv_live_sector_track", source="demo_seed"), "dates": {d8: snaps}})
    _jwrite(panel_dir / "intraday.json", {
        "meta": _meta("intraday", source="demo_seed"),
        "session": {"date": date, "phase": "CLOSED", "state": "MONITORING", "frozen_reason": None, "last_reset_at": None},
        "signals": [], "strength_snapshots": [], "env_adjustments": [], "events": [], "commands_b": [],
        "day_summary": {"signal_count": 0, "triggered_count": 0, "executed_count": 0, "blocked_count": 0, "latest_at": None},
        "sector_rotation": {"asof": asof, "date": date, "source": "demo_seed", "leaders": leaders, "laggards": laggards},
        "market_quotes": [
            {"code": "000001.SH", "name": "上证指数(DEMO)", "price": 3320.5, "change_pct": 0.42, "amount": 6.1e11, "volume": 4.2e10, "quote_time": asof, "source": "demo_seed"},
            {"code": "399001.SZ", "name": "深证成指(DEMO)", "price": 10680.2, "change_pct": 0.68, "amount": 8.3e11, "volume": 5.5e10, "quote_time": asof, "source": "demo_seed"},
        ],
        "market_turnover": {"total_amount": 1.44e12, "progress": 1.0, "estimated": False, "source": "demo_seed", "asof": asof, "forecast_full_day_amount": 1.44e12},
        "market_breadth": {"advance": 2850, "decline": 2100, "flat": 150, "total": 5100, "source": "demo_seed", "asof": asof},
    })
    sample_stocks = [book[recs[i]["code"]][0] for i in range(4)]
    _jwrite(panel_dir / "watchlist.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "updated_at": asof, "source": "demo_seed", "demo": True},
        "groups": [{"id": "demo_g1", "name": "示例自选", "kind": "stock", "order": 1}],
        "items": [{"kind": "stock", "code": f"{m['ticker']}.SH", "name": m["name"], "added_at": asof, "order": idx, "group": "demo_g1"} for idx, m in enumerate(sample_stocks, 1)],
    })
    _jwrite(panel_dir / "watchlist_quotes.json", {
        "meta": _meta("watchlist_quotes", source="demo_seed"), "asof": asof,
        "quotes": {f"{m['ticker']}.SH": {"price": 15.2 + i, "pre_close": 15.0 + i, "change_pct": 1.33, "quote_time": asof, "volume": 2.0e6, "amount": 3.1e7} for i, m in enumerate(sample_stocks)},
    })
    _jwrite(panel_dir / "focus_levels.json", {
        "meta": _meta("focus_levels"), "quote_asof": asof,
        "items": [{"code": f"{m['ticker']}.SH", "name": m["name"], "origin": ["watchlist"], "price": 15.2 + i, "price_source": "demo_seed", "key_levels": [], "bar_asof": date} for i, m in enumerate(sample_stocks)],
    })
    _jwrite(panel_dir / "alert_todo.json", {"meta": _meta("alert_todo"), "date": date, "updated_at": asof, "mode": "snapshot", "phase": "CLOSED", "alerts": [], "todos": []})
    _jwrite(panel_dir / "battle_plan.json", {
        "meta": _meta("battle_plan", schema_version="1.1.0"), "plan_date": date, "plan_version": "demo-v1",
        "module_switches": {"entry": False, "exit_stop": True, "exit_profit": True, "alert": True},
        "sign": {"status": "UNSIGNED", "signed_at": None, "signer": "", "note": DEMO_TAG},
        "market_context": {"regime": "DEMO", "summary": DEMO_TAG}, "operations": [], "watch_levels": [], "buy_plan": [],
    })
    _jwrite(panel_dir / "dashboard.json", {
        "meta": _meta("dashboard"), "engine": {"status": "demo", "mode": "paper", "note": DEMO_TAG},
        "account": {"total_asset": 500000.0, "cash": 500000.0, "market_value": 0.0}, "positions": [], "orders_today": [],
        "environment": {"regime": "空", "cap_pct": 30}, "alerts": [], "risk_locks": [], "executor": {"status": "demo"}, "watchdog": {"ok": True},
    })
    _jwrite(panel_dir / "ops_status.json", {"meta": _meta("ops_status"), "summary": {"ok": True, "mode": "demo", "note": DEMO_TAG}, "tasks": [], "daemons": [], "freshness": {}})

    score_rows = []
    for r in recs[:6]:
        for m in book[r["code"]]:
            rn = len(score_rows) + 1
            sc = round(max(40.0, 92.0 - rn * 1.2), 1)
            score_rows.append({"code": m["ticker"], "ts_code": f"{m['ticker']}.SH", "name": m["name"], "sector": r["name"], "score": sc, "grade": "A" if sc >= 80 else "B", "rank": rn, "pct": r["pct"]})
    _jwrite(data_dir / "panel_v2" / "score" / "latest.json", {"meta": {"asof": date, "generated_at": asof, "caliber": "DEMO 演示打分（非私盘实盘公式）", "demo": True, "total": len(score_rows)}, "rows": score_rows})

    pc_specs = [
        ("B1", 89.2, "S", "白线缩量回踩B1", ["B1", "BRICK"], ["B1×砖型图共振"], 0.61, 11.4, 7.2, "", ""),
        ("B2", 83.6, "A", "标准放量确认B2", ["B2"], ["B1→B2确认链"], 1.88, 46.5, 14.8, dates[-2] if len(dates) >= 2 else date, ""),
        ("BRICK", 86.1, "S", "横盘起跳砖", ["BRICK"], [], 1.35, 38.0, 12.1, "", ""),
    ]
    pc_rows = []
    for i, st in enumerate(sample_stocks[:3]):
        b_st, b_sc, b_gr, proto, act_s, res_t, rv1, kj, brk, cb1, ab2 = pc_specs[i]
        rulers = {
            sk: {"active": (ia := sk in act_s), "score": (sc_k := b_sc if sk == b_st else (85.2 if ia else (0.0 if sk == "B3" else 22.0))),
                 "grade": "S" if sc_k >= 85 else ("A" if sc_k >= 75 else "D"),
                 "sub_prototype": proto if sk == b_st else ("横盘起跳砖" if sk == "BRICK" else sk),
                 "twins_top3": [{"code6": st["ticker"], "name": st["name"], "anchor_date": date, "sub_prototype": proto, "sim": 0.91}] if ia else []}
            for sk in ("B1", "B2", "B3", "BRICK", "NEEDLE")
        }
        pc_rows.append({
            "code6": st["ticker"], "ts_code": f"{st['ticker']}.SH", "name": st["name"], "asof": date,
            "close": round(18.5 + i * 6.2, 2), "pct_chg": round(float((recs[i] if i < len(recs) else {"pct": 1.2}).get("pct", 1.2)), 2),
            "r_vol_1d": rv1, "kdj_j": kj, "brick": brk, "float_mv_yi": round(120.0 + i * 65.0, 1), "cap_tier": "中盘(80-300亿)",
            "best_strategy": b_st, "best_score": b_sc, "best_grade": b_gr, "active_strategies": act_s, "resonance_tags": res_t,
            "confirmed_b1_date": cb1, "anchor_b2_date": ab2, "brick_sub_style": "横盘起跳砖" if "BRICK" in act_s else "", "dirty_flags": [],
            "dims_5d": {"趋势双线": 86.0, "N型关键位": 84.0, "逐日量能呼吸": 90.0, "K线干净度": 87.0, "无出货瑕疵": 100.0}, "rulers": rulers,
        })
    _jwrite(data_dir / "panel_v2" / "perfect_chart" / "latest.json", {
        "meta": {"version": "pc_v5_demo", "trained_on_gpu": "DEMO", "generated_at": asof, "asof": date, "elapsed_sec": 0.1,
                 "universe_scored": len(pc_rows), "demo": True, "volume_anchor": "V[t]/V[t-1] (zero MA5_VOL)",
                 "strategies": ["B1", "B2", "B3", "BRICK", "NEEDLE"],
                 "strategy_counts": {"B1": {"S": 1, "A": 0, "active": 1}, "B2": {"S": 0, "A": 1, "active": 1}, "B3": {"S": 0, "A": 0, "active": 0}, "BRICK": {"S": 2, "A": 0, "active": 2}, "NEEDLE": {"S": 0, "A": 0, "active": 0}},
                 "resonance_candidates": 2},
        "rows": pc_rows,
    })
    _jwrite(data_dir / "panel_v2" / "daxiao" / "daxiao_latest.json", {
        "schema": 1, "run_date": date, "generated_at": asof, "demo": True, "note": DEMO_TAG,
        "branch1": {"as_of": date, "rows": [], "summary": {"note": DEMO_TAG}},
        "branch2": {"as_of": date, "rows": []}, "branch3": {"as_of": date, "rows": []}, "branch4": {"as_of": date, "rows": []},
    })
    paper_dir = data_dir / "panel_v2" / "paper"
    _jwrite(paper_dir / "paper_account.json", {"demo": True, "initial_cash": 500000.0, "cash": 500000.0, "positions": {}, "updated_at": asof})
    _jwrite(paper_dir / "paper_trades.json", {"demo": True, "trades": [], "updated_at": asof})

    news_db = data_dir / "news" / "news.db"
    news_db.parent.mkdir(parents=True, exist_ok=True)
    con = _db_open(news_db, [
        "CREATE TABLE news_raw (uid TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL, source_ts INTEGER, trade_date TEXT NOT NULL DEFAULT '', time_text TEXT NOT NULL DEFAULT '', fetched_at TEXT NOT NULL, parse_warn INTEGER NOT NULL DEFAULT 0, title TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', source_level TEXT NOT NULL DEFAULT '', source_sort TEXT NOT NULL DEFAULT '', stocks_json TEXT NOT NULL DEFAULT '[]', stock_codes TEXT NOT NULL DEFAULT '', stock_names TEXT NOT NULL DEFAULT '', raw_json TEXT NOT NULL DEFAULT '{}', first_run_id TEXT)",
        "CREATE TABLE news_tag (uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT, usability_reason TEXT, flags TEXT, rule_version TEXT, tagged_at TEXT)",
        "CREATE TABLE news_group (group_id INTEGER PRIMARY KEY AUTOINCREMENT, group_key TEXT UNIQUE NOT NULL, norm_title TEXT, first_uid TEXT, first_source_ts INTEGER, member_count INTEGER DEFAULT 0, created_at TEXT)",
        "CREATE TABLE news_group_member (uid TEXT PRIMARY KEY, group_id INTEGER NOT NULL, added_at TEXT)",
        "CREATE TABLE source_state (source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER, status TEXT, status_reason TEXT, consecutive_failures INTEGER DEFAULT 0, last_success_at TEXT, last_nonempty_at TEXT, last_error_at TEXT, last_error TEXT, last_run_id TEXT, updated_at TEXT)",
        "CREATE TABLE run_log (run_id TEXT NOT NULL, source TEXT NOT NULL, started_at TEXT, finished_at TEXT, mode TEXT, status TEXT, pages INTEGER DEFAULT 0, fetched INTEGER DEFAULT 0, inserted INTEGER DEFAULT 0, dup INTEGER DEFAULT 0, requests INTEGER DEFAULT 0, min_interval_s REAL, oldest_ts INTEGER, newest_ts INTEGER, error TEXT, note TEXT, PRIMARY KEY (run_id, source))",
    ])
    try:
        ts_base = int(os.path.getmtime(panel_dir / "amv_live.json"))
        con.executemany("INSERT INTO news_raw VALUES (" + ",".join("?" * 18) + ")", [
            ("demo:1", "cls", "1", ts_base - 600, d8, "14:50", asof, 0, "【DEMO】示例行业 01 活跃度持续提升", "演示快讯内容，非真实市场资讯。", "", "B", "1", "[]", sample_stocks[0]["ticker"], sample_stocks[0]["name"], "{}", "demo_run"),
            ("demo:2", "em", "2", ts_base - 300, d8, "14:55", asof, 0, "【DEMO】示例宽基指数收盘平稳", "演示快讯内容，用于验证消息流与标签展示。", "", "", "2", "[]", "", "", "{}", "demo_run"),
        ])
        con.executemany("INSERT INTO news_tag VALUES (?,?,?,?,?,?,?)", [("demo:1", "demo示例行业01", "U2", "demo", "[]", "demo", asof), ("demo:2", "demo示例宽基指数", "U3", "demo", "[]", "demo", asof)])
        con.execute("INSERT INTO source_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ("cls", "1", ts_base, "ok", "demo", 0, asof, asof, None, None, "demo_run", asof))
        con.commit()
    finally:
        con.close()

    ev_dir = out / "夏天-activity" / "事件台账"
    ev_dir.mkdir(parents=True, exist_ok=True)
    _jwrite(ev_dir / "demo_event.json", {
        "id": "demo_event_01", "名称": "示例产业催化事件（DEMO）", "主题": "示例行业 01", "状态": "发酵中",
        "起始日": dates[0], "最近进展日": date, "一句话结论": "DEMO 演示事件节点，用于验证事件时间轴渲染。",
        "关联标的": [{"code": sample_stocks[0]["ticker"], "name": sample_stocks[0]["name"], "角色": "示例龙头"}],
        "节点": [{"date": dates[0], "类型": "产业", "事实": "示例事件首次出现", "影响": "中性偏多", "来源": "DEMO"},
                 {"date": date, "类型": "盘面", "事实": "示例板块热度升温", "影响": "持续跟踪", "来源": "DEMO"}],
    })

    peg_html = out / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"
    peg_html.parent.mkdir(parents=True, exist_ok=True)
    _demo_pool = []
    for i, st in enumerate(sample_stocks[:3]):
        _rec, _pe_fwd, _g_pct = (recs[i] if i < len(recs) else {}), round(14.0 + i * 4.5, 2), round(26.0 - i * 3.0, 1)
        _peg_val = round(_pe_fwd / _g_pct, 2)
        _demo_pool.append({
            "code": st["ticker"], "name": st["name"], "industry": _rec.get("name", f"示例行业 {i + 1:02d}"),
            "eps_q": round(1.2 + i * 0.3, 2), "np_yoy_pct": _g_pct, "rev_yoy_pct": round(_g_pct * 0.8, 1),
            "roe_pct": round(14.5 + i * 2.0, 1), "revenue": 120.0 + i * 40.0, "price": round(18.5 + i * 6.2, 2),
            "change_pct": round(float(_rec.get("pct", 1.2)), 2), "pe_ttm": round(_pe_fwd * 1.15, 2), "pb": round(2.6 + i * 0.4, 2),
            "mcap_yi": round(180.0 + i * 75.0, 1), "turnover_pct": 1.8, "eps_cur": 1.5, "eps_next": round(1.5 * (1.0 + _g_pct / 100.0), 2),
            "eps_min": 1.4, "eps_max": 1.7, "cagr_fwd2y_pct": _g_pct, "pe_fwd": _pe_fwd, "g_pct": _g_pct, "peg": _peg_val,
            "analyst_count": 12 + i * 3, "data_ok": True, "peg_1y": _peg_val, "peg_cagr": _peg_val, "peg_cons": _peg_val,
            "rank_spread": 0, "peg_consistent": True, "ind_pct": round(18.0 + i * 15.0, 1), "pe3y_pct": round(25.0 + i * 12.0, 1),
            "score_total": round(82.0 - i * 4.0, 1), "score_grade": "A" if i == 0 else "B",
        })
    _demo_peg_data = {
        "generated": {"date": date, "time": "15:00:00", "weekday": "DEMO"},
        "meta": {"report_period": f"DEMO 演示数据（{date}）", "report_period_short": "DEMO",
                 "report_basis": "3秒体验合成样本；切换到真实模式点击「刷新数据」即可拉取全市场 PEG 雷达",
                 "sources": ["DEMO 演示样本"], "candidate_limit": len(_demo_pool), "exclude_financial": True,
                 "excluded": {"st_delisted": 0, "suspended": 0}, "industry_quota": 4,
                 "peg_metrics": {"n_triple": len(_demo_pool), "spearman_1y_cagr": 1.0, "consistent_n": len(_demo_pool)},
                 "quantile": {"threshold": 0.9, "n_selected": 1, "n_valid": len(_demo_pool), "quantile": 0.20},
                 "neutral": {}, "cache_mode": True, "cache_date": date, "degraded": False,
                 "health": {"DEMO 演示": "正常（示例样本）"}, "score": {"ok": True, "asof": date, "n_matched": len(_demo_pool), "n_pool": len(_demo_pool)}},
        "pool": _demo_pool, "market": {"idx": [], "width": None}, "news": [], "notices": [], "klines": {},
        "revision": {"ok": False, "reason": "DEMO 演示模式无历史快照库"},
    }
    _jwrite(peg_html.parent / "peg_latest.json", _demo_peg_data)
    try:
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        from tools.peg import peg_dashboard as _peg_mod  # noqa: PLC0415
        peg_html.write_text(_peg_mod.render_html(_demo_peg_data), encoding="utf-8")
    except Exception:  # noqa: BLE001
        peg_html.write_text(f"<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>估值演示页 (DEMO)</title><body><h2>PEG 估值仪表盘 · DEMO</h2><p>{DEMO_TAG}（{date}）。</p></body></html>\n", encoding="utf-8")

    if str(REPO / "tools") not in sys.path:
        sys.path.insert(0, str(REPO / "tools"))
    try:
        from mainline import demo as ml_demo  # noqa: PLC0415
        _jwrite(panel_dir / "amv_mainline_v3_latest.json", ml_demo.build_demo_v3_payload(asof=date, scenario="normal"))
    except Exception:  # noqa: BLE001
        pass
    try:
        import selection_engine as sel_eng  # noqa: PLC0415
        _jwrite(panel_dir / "selection_latest.json", sel_eng.build_demo_selection_payload(date, recs, book))
    except Exception:  # noqa: BLE001
        pass


def _load_panic_lib() -> Any:
    lib_path = REPO / "app" / "lib" / "panic_breadth.py"
    spec = importlib.util.spec_from_file_location("_seed_demo_panic_breadth", lib_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载恐慌广度口径库：{lib_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def write_panic_demo(panel_dir: Path, date: str, rng: random.Random) -> Path:
    pb, cal, series, prev_amt = _load_panic_lib(), _trade_calendar(date, 95), [], None
    for i, d_iso in enumerate(cal):
        total = 5000
        if i in {58, 72, 83}:
            up, ld, lu, med, amt = rng.randint(280, 460), rng.randint(120, 190), rng.randint(6, 14), round(rng.uniform(-4.8, -3.5), 4), round(1.85e12 + rng.uniform(0.0, 2.5e11), 2)
        elif i == len(cal) - 1:
            up, ld, lu, med, amt = 2820, DT_TOTAL, 48, 0.42, round(1.48e12, 2)
        else:
            up, ld, lu = rng.randint(1550, 3450), rng.randint(2, 24), rng.randint(28, 95)
            med, amt = round((up / total - 0.5) * 6.0 + rng.uniform(-0.4, 0.4), 4), round(1.25e12 + rng.uniform(-1.5e11, 3.0e11), 2)
        down = total - up
        row: Dict[str, Any] = {
            "date": _date8(d_iso), "prev_cal": _date8(cal[i - 1]) if i > 0 else None,
            "up": up, "down": down, "total": total, "limit_down": ld, "limit_up": lu,
            "up_pct": round(up / total * 100.0, 4), "limit_down_pct": round(ld / total * 100.0, 4),
            "median_pct": med, "n": total, "breadth_src": "demo", "amount": amt, "amount_kind": "actual",
            "amount_prev": prev_amt, "amount_ratio": pb.volume_ratio(amt, prev_amt), "amount_source": "demo:seed_demo",
        }
        row.update(pb.score_row(series, row))
        series.append(row)
        prev_amt = amt
    out_path = panel_dir / "panic_breadth.json"
    _jwrite(out_path, {
        "_comment": DEMO_TAG,
        "meta": {"demo": True, "demo_note": DEMO_TAG, "schema_version": "1.0.0", "document_type": "panic_breadth",
                 "window": pb.WINDOW, "min_sample": pb.MIN_SAMPLE, "count": len(series), "last": _date8(date), "source": "demo:seed_demo"},
        "series": series,
    })
    return out_path


def write_pool(pool_dir: Path, date: str, items: List[Dict[str, Any]]) -> Path:
    path = pool_dir / f"hithink_{_date8(date)}_limitup.json"
    _jwrite(path, {"_comment": DEMO_TAG, "demo": True, "date": _date8(date),
                   "data": {"data": {"item": items, "pagination": {"total": len(items), "page": 1, "page_size": 50}}}})
    return path


def write_review_md(ws: Path, date: str, items: List[Dict[str, Any]], recs: List[Dict[str, Any]]) -> Path:
    zt = len(items)
    lb2plus = sum(1 for it in items if int(it["continue_day_cnt"]) >= 2)
    height = max((int(it["continue_day_cnt"]) for it in items), default=0)
    p = ws / "夏天-activity" / "每日复盘" / f"日复盘 {date}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    lines = "\n".join(f"- {r['name']}：{r['state']}，当日 {r['pct']:+.2f}%，涨停 {r['limitup']} 家" for r in recs[:6])
    p.write_text(f"# 日复盘 {date}（DEMO 演示样例）\n\n> **{DEMO_TAG}**。数字来自 `tools/seed_demo.py`。\n\n"
                 f"## 一、温度区（演示读数）\n- AMV 总量 {TOTAL_AMV:,.0f} 亿，state=空；仓位闸门 30%\n"
                 f"- 涨停 {zt} 家 / 跌停 {DT_TOTAL} 家；两板以上 {lb2plus} 家，最高 {height} 板\n\n"
                 f"## 二、板块份额（演示读数）\n{lines}\n", encoding="utf-8")
    return p


def write_concept_md(ws: Path, date: str) -> Path:
    p = ws / "夏天-activity" / "概念追踪" / "概念与催化总表.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"# 概念与催化总表\n\n> 最后更新：{date}\n> **{DEMO_TAG}**。\n\n"
                 f"## 活跃概念（有明确催化 + 盘面响应）\n\n"
                 f"| 概念 | 当前阶段 | 逻辑类型 | 持续性 | 最近更新 | 下一个验证节点 | 核心标的 |\n"
                 f"|------|---------|---------|-------|---------|--------------|---------|\n"
                 f"| 示例概念甲 | 发酵·待验证 | 产业事实确认（占位） | 结构性（占位） | {date} | 看份额能否连正 | 示例个股 001/示例个股 002 |\n"
                 f"| 示例概念乙 | 高位分化 | 事件驱动（占位） | 脉冲（占位） | {date} | 看涨停能否延续 | 示例个股 010/示例个股 011 |\n\n"
                 f"## 观察池（AMV 口径）\n\n| 方向 | AMV 参照板块（THS） | 多空 | 待验证问题 |\n|------|--------------------|------|-----------|\n"
                 f"| 示例概念丙 | 示例行业 19 88D019.TI | 多·但份额流出 | 价格新高但钱在走，怎么看？ |\n", encoding="utf-8")
    return p


def run_builder(out: Path, date: str) -> int:
    data_dir, panel_dir = out / "data", out / "data" / "panel"
    cmd = [sys.executable, str(BUILDER), "--date", date, "--data-dir", str(data_dir),
           "--panel-dir", str(panel_dir), "--pool-dir", str(data_dir / "pool"), "--out-dir", str(panel_dir), "--caliber-note", CALIBER]
    proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0 and proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    return proc.returncode


def stamp_demo_meta(panel_dir: Path, date: str) -> Dict[str, Any] | None:
    latest, dated = panel_dir / "review_six_cells_latest.json", panel_dir / f"review_six_cells_{_date8(date)}.json"
    if not latest.is_file():
        return None
    for path in (dated, latest):
        if path.is_file():
            doc = _jread(path)
            meta = doc.setdefault("meta", {})
            meta["demo"] = True
            meta.setdefault("demo_note", DEMO_TAG)
            meta["demo_source"] = {"seed": TOOL_NAME, "synthetic": True, "l2_boards": L2_COUNT, "fake_stocks": L2_COUNT * MEMBERS_PER_SECTOR}
            _jwrite(path, doc)
    return _jread(latest)


def summarize(doc: Dict[str, Any]) -> Tuple[int, str]:
    parts, hit = [], 0
    for c in doc.get("cells") or []:
        if c.get("key") == "limitup_concentration":
            parts.append(f"格6 涨停集中={c.get('total_limitup')}家/HHI={c.get('hhi')}")
        else:
            n = int(c.get("n_matched") or 0)
            hit += int(n > 0)
            parts.append(f"格{c.get('no')} {c.get('short')}={n}")
    return hit, "  ".join(parts)


def generate(out: Path, date: str, seed: int) -> int:
    out = _guard_target(out)
    if out.exists():
        if not (out / MARKER_NAME).is_file():
            raise SystemExit(f"[seed_demo] 目录已存在且不是演示目录，拒绝覆盖：{out}")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    _jwrite(out / MARKER_NAME, _marker_doc(date))
    dates, rng, recs = _trade_calendar(date, HISTORY_DAYS), random.Random(seed), _sector_records()
    shares, book = _build_shares(dates, recs, rng), _stock_book(recs)
    items, top_boards = _build_limitup(recs, book)
    data_dir, panel_dir, pool_dir = out / "data", out / "data" / "panel", out / "data" / "pool"
    panel_dir.mkdir(parents=True)
    pool_dir.mkdir(parents=True)
    n_rows = write_amv_board(data_dir / "amv_board.db", dates, shares, recs, book=book)
    n_members = write_ths_board(data_dir / "ths_board.db", recs, book)
    write_track_pool(data_dir / "track_pool.db", date, items, dates=dates, book=book, rng=rng)
    write_index_daily(data_dir / "ths_index.db", dates, rng)
    write_panel_jsons(panel_dir, date, dates, recs, shares, items, top_boards)
    write_panic_demo(panel_dir, date, rng)
    write_full_demo_extras(out, data_dir, panel_dir, date, dates, recs, shares, book, rng)
    write_pool(pool_dir, date, items)
    write_review_md(out, date, items, recs)
    write_concept_md(out, date)
    print(f"[seed_demo] ws={out} date={date} sector_daily={n_rows} members={n_members} zt={len(items)}")
    rc = run_builder(out, date)
    doc = stamp_demo_meta(panel_dir, date)
    if doc:
        hit, line = summarize(doc)
        print(f"[seed_demo] 六格命中({hit}/5)：{line}")
    return 0 if rc == 0 and doc else 1


def print_install(out: Path) -> None:
    print(f'\n[seed_demo] $env:PANEL_V2_WS = "{out}"; python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8811')


def clean(out: Path) -> int:
    out = _guard_target(out)
    if not out.exists():
        return 0
    if not (out / MARKER_NAME).is_file():
        raise SystemExit(f"[seed_demo] 拒绝删除：{out} 不是 seed_demo 生成的目录")
    shutil.rmtree(out)
    print(f"[seed_demo] 已删除演示目录：{out}")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成一套自洽的演示数据（DEMO）并跑一次复盘六格")
    ap.add_argument("--out", default=None)
    ap.add_argument("--date", default=None)
    ap.add_argument("--install", action="store_true")
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--seed", type=int, default=20260101)
    args = ap.parse_args(argv)
    out = Path(args.out) if args.out else (Path(tempfile.gettempdir()) / DEFAULT_DIRNAME)
    if not out.is_absolute():
        out = Path.cwd() / out
    out = out.expanduser()
    if args.clean:
        return clean(out)
    rc = generate(out, _norm_date(args.date) if args.date else _default_target(), args.seed)
    if args.install:
        print_install(_guard_target(out))
    return rc


if __name__ == "__main__":
    sys.exit(main())
