# -*- coding: utf-8 -*-
"""打分引擎 · 演示数据（DEMO：自造自洽行情库，不碰任何私有数据）。"""
from __future__ import annotations

import contextlib, random, shutil, sqlite3
from datetime import date as _date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from tools._common import fmt_d10, now_str, ro_connect, write_json_atomic

REPO = Path(__file__).resolve().parents[2]
PROD_WS = REPO.parents[1]
MARKER_NAME, DEMO_TAG = ".score_demo_marker.json", "DEMO 数据，非真实行情，仅用于演示打分口径"
N_SECTORS, N_MEMBERS, HISTORY, BASE_INDEX = 36, 6, 70, 3800.0

def guard_target(path: Path) -> Path:
    rp = path.expanduser().resolve()
    if rp.parent == rp or rp == Path.home().resolve():
        raise SystemExit("[score-demo] 拒绝使用盘根目录或家目录：%s" % rp)
    for bad, why in ((REPO, "panel-v2 仓库"), (PROD_WS, "生产工作区（含生产 data/）")):
        if rp == bad or bad in rp.parents:
            raise SystemExit("[score-demo] 拒绝写入%s：%s\n            演示数据换个 --demo-dir（或默认临时目录）" % (why, rp))
    return rp

def _exec_db(path: Path, ddl: str, inserts: Sequence[Tuple[str, Sequence[Any]]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    with contextlib.closing(sqlite3.connect(str(path))) as con:
        con.executescript(ddl)
        for sql, rows in inserts:
            con.executemany(sql, rows)
        con.commit()

def trade_days(end: str, n: int) -> List[str]:
    cur, days = _date.fromisoformat(end), []
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur.strftime("%Y%m%d"))
        cur -= timedelta(days=1)
    return list(reversed(days))

def default_date() -> str:
    d = _date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()

def _ts(code6: str) -> str:
    return code6 + (".SH" if code6[0] == "6" else ".SZ")

def build(root: Path, date: str, seed: int = 20260101) -> Dict[str, Any]:
    root = guard_target(root)
    if root.exists():
        if not (root / MARKER_NAME).is_file():
            raise SystemExit("[score-demo] 目录已存在且不是演示目录，拒绝覆盖：%s" % root)
        shutil.rmtree(root)
    root.mkdir(parents=True)
    write_json_atomic(root / MARKER_NAME, {"demo": True, "note": DEMO_TAG, "date": date}, indent=1)

    rng, days, data_dir, out_dir = random.Random(seed), trade_days(date, HISTORY), root / "data", root / "out" / "score"
    sectors = [{"code": "88D%03d.TI" % (i + 1), "name": "示例行业 %02d" % (i + 1), "drift": rng.uniform(-0.0012, 0.0016), "pct": 0.0, "base_amv": rng.uniform(0.015, 0.035)} for i in range(N_SECTORS)]
    sec_drift = {s["code"]: s["drift"] for s in sectors}
    stocks = [{
        "code6": "%06d" % (600000 + idx), "name": "示例个股 %03d" % idx, "sector": sec["code"],
        "close0": rng.uniform(8.0, 60.0), "alpha": rng.gauss(0.0, 0.0008), "sigma": rng.uniform(0.008, 0.020),
        "float_shares": float(rng.randint(2, 20) * 100_000_000), "turn_base": rng.uniform(0.008, 0.040),
        "pe": round(rng.uniform(6.0, 60.0), 2), "pb": round(rng.uniform(0.6, 8.0), 2),
        "roe": round(rng.uniform(2.0, 22.0), 2), "growth": round(rng.uniform(-30.0, 90.0), 2),
    } for idx, sec in enumerate((s for s in sectors for _ in range(N_MEMBERS)), 1)]

    closes: Dict[str, List[float]] = {}
    for s in stocks:
        px, series = s["close0"], []
        for i in range(HISTORY):
            px = max(1.0, px * (1.0 + rng.gauss(0.0, s["sigma"]) + s["alpha"] + sec_drift[s["sector"]])) if i else px
            series.append(round(px, 2))
        closes[s["code6"]] = series

    rows_kline, rows_factor, rows_amv, day_total = [], [], [], {}
    for j, d8 in enumerate(days):
        total, d_iso = 0.0, fmt_d10(d8)
        for s in stocks:
            ts, close, prev = _ts(s["code6"]), closes[s["code6"]][j], (closes[s["code6"]][j - 1] if j else s["close0"])
            amount = close * s["float_shares"] * s["turn_base"] * rng.uniform(0.6, 1.6)
            amv = amount * 0.7
            total += amv
            rows_kline.append((ts, d8, prev, max(prev, close), min(prev, close), close, amount / close / 100.0, amount, round((close / prev - 1.0) * 100.0, 4)))
            rows_factor.append((ts, d8, 1.0, 0.0))
            rows_amv.append((d_iso, s["code6"], amv))
        day_total[d_iso] = total

    now_d = datetime.now().strftime("%Y-%m-%d")
    _exec_db(data_dir / "track_pool.db", (
        "CREATE TABLE kline (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, pct_chg REAL, PRIMARY KEY (ts_code, trade_date));"
        "CREATE TABLE factor (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, qfq_scale REAL NOT NULL, qfq_offset REAL NOT NULL, PRIMARY KEY (ts_code, trade_date));"
        "CREATE TABLE float_anchor (ts_code TEXT PRIMARY KEY, float_shares REAL, total_shares REAL, checked_at TEXT);"
        "CREATE TABLE float_shares_events (ts_code TEXT NOT NULL, eff_date TEXT NOT NULL, category INTEGER NOT NULL, category_name TEXT, prev_float REAL, prev_total REAL, float_shares REAL, total_shares REAL, PRIMARY KEY (ts_code, eff_date, category));"
        "CREATE TABLE fundamental (ts_code TEXT, report_date TEXT, announce_time TEXT, roe REAL, rev_growth REAL, gross_margin REAL, net_growth REAL, inventory REAL, ocf REAL, PRIMARY KEY (ts_code, report_date));"
    ), (
        ("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?,?)", rows_kline), ("INSERT INTO factor VALUES (?,?,?,?)", rows_factor),
        ("INSERT INTO float_anchor VALUES (?,?,?,?)", [(_ts(s["code6"]), s["float_shares"], s["float_shares"], now_d) for s in stocks]),
        ("INSERT INTO fundamental VALUES (?,?,?,?,?,?,?,?,?)", [(_ts(s["code6"]), "20260930", "20261025", s["roe"], s["growth"] * 0.8, round(s["roe"] * 1.2, 2), s["growth"], 0.0, 0.0) for s in stocks]),
    ))
    _exec_db(data_dir / "amv_board.db", "CREATE TABLE stock_amv (date TEXT NOT NULL, stock TEXT NOT NULL, amv REAL, PRIMARY KEY (date, stock)); CREATE TABLE daily_total (date TEXT PRIMARY KEY, total REAL NOT NULL);",
             (("INSERT INTO stock_amv VALUES (?,?,?)", rows_amv), ("INSERT INTO daily_total VALUES (?,?)", sorted(day_total.items()))))
    _exec_db(data_dir / "ths_board.db", "CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT NOT NULL, sw_level INTEGER, l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT); CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL, PRIMARY KEY (board_code, stock));",
             (("INSERT INTO board VALUES (?,?,?,?,?,?,?)", [(s["code"], s["name"], 2, "示例一级", "demo", N_MEMBERS, now_d) for s in sectors]),
              ("INSERT INTO board_member VALUES (?,?)", [(s["sector"], s["code6"]) for s in stocks])))
    board_pct = _write_index(data_dir / "ths_index.db", days, stocks, closes, sectors)
    _write_sector_temp(data_dir / "panel" / "sector_temp_latest.json", date, sectors, stocks, day_total, board_pct, days)
    write_json_atomic(out_dir / "cache" / ("valuation_%s.json" % date.replace("-", "")), {s["code6"]: [s["name"], s["pe"], s["pb"]] for s in stocks}, compact=True)
    return {"root": root, "data_dir": data_dir, "out_dir": out_dir, "days": days, "n_stocks": len(stocks), "n_sectors": len(sectors), "last_day": days[-1], "date": date}

def _write_index(path: Path, days: Sequence[str], stocks: Sequence[Dict[str, Any]], closes: Dict[str, List[float]], sectors: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    rows, level, board_last_pct = [], BASE_INDEX, {}
    for j, d8 in enumerate(days):
        if j and stocks:
            level *= 1.0 + sum(closes[s["code6"]][j] / closes[s["code6"]][j - 1] - 1.0 for s in stocks) / len(stocks)
        rows.append((d8, "000300.SH", level, level, level, level, 0.0, 0.0, "self_calc", "demo"))
    for sec in sectors:
        members, level_b, series = [s for s in stocks if s["sector"] == sec["code"]], 1000.0, []
        for j, d8 in enumerate(days):
            if j and members:
                level_b *= 1.0 + sum(closes[m["code6"]][j] / closes[m["code6"]][j - 1] - 1.0 for m in members) / len(members)
            series.append(level_b)
            rows.append((d8, sec["code"], level_b, level_b, level_b, level_b, 0.0, 0.0, "self_calc", "demo"))
        if len(series) >= 2 and series[-2]:
            board_last_pct[sec["code"]] = (series[-1] / series[-2] - 1.0) * 100.0
    _exec_db(path, "CREATE TABLE index_daily (date TEXT NOT NULL, code TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, volume REAL, turnover REAL, source TEXT NOT NULL, filled_at TEXT, PRIMARY KEY (date, code));", (("INSERT INTO index_daily VALUES (?,?,?,?,?,?,?,?,?,?)", rows),))
    return board_last_pct

def _write_sector_temp(path: Path, date: str, sectors: Sequence[Dict[str, Any]], stocks: Sequence[Dict[str, Any]], totals: Dict[str, float], board_pct: Dict[str, float], days: Sequence[str]) -> None:
    today, prev = fmt_d10(days[-1]), fmt_d10(days[-2])
    with contextlib.closing(ro_connect(path.parent.parent / "amv_board.db")) as con:
        today_amv = dict(con.execute("SELECT stock, amv FROM stock_amv WHERE date=?", (today,)))
        prev_amv = dict(con.execute("SELECT stock, amv FROM stock_amv WHERE date=?", (prev,)))
    t_tot, p_tot, boards = totals[today], totals[prev], []
    for sec in sectors:
        members = [s["code6"] for s in stocks if s["sector"] == sec["code"]]
        a_now, a_prev = sum(today_amv.get(m, 0.0) for m in members), sum(prev_amv.get(m, 0.0) for m in members)
        share_now, share_prev = a_now / t_tot, a_prev / p_tot
        boards.append({
            "code": sec["code"], "name": sec["name"], "level": "L2", "date": date,
            "state": "多" if board_pct.get(sec["code"], 0.0) >= 0 else "空",
            "weight": round(share_now, 8), "weight_delta": round(share_now - share_prev, 8),
            "amv": round(a_now, 2), "ma10": round(a_now * 1.02, 2), "amv_multi": False,
            "amv_pct": round((a_now / a_prev - 1.0) * 100.0, 4) if a_prev else 0.0,
            "pct": round(board_pct.get(sec["code"], 0.0), 4), "pct_source": "self_calc",
        })
    write_json_atomic(path, {"_comment": DEMO_TAG, "demo": True, "date": date, "n_boards": len(boards), "counts": {"L2": len(boards)}, "generated_at": now_str(), "source": "tools/score/demo.py", "boards": boards}, indent=1)

run = build
