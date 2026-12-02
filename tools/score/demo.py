# -*- coding: utf-8 -*-
"""打分引擎 · 演示数据（DEMO：自造一套自洽的行情库，不碰任何私有数据）

职责
    `--demo` 用：在指定目录造一套最小可跑的数据库与 JSON，让拿到仓库的人在**没有任何行情源**
    的情况下也能把六维打分跑通、把面板打分页点亮。造完直接调本引擎跑一遍。

设计初心
    1. **自洽优先**：个股 AMV 逐日求和 == `daily_total`；板块份额由 AMV 直接算出来再写回
       温度文件；K 线、复权因子、流通股本、财务四张表逐票对得上。假数据也要能自证，
       否则演示出来的「六维」是坏数据的产物，看不出引擎哪里有问题。
    2. **绝不写生产**：目标目录必须在工作区与仓库之外（与 `tools/seed_demo.py` 同一套护栏），
       且只肯覆盖自己造的目录（凭 `.score_demo_marker.json` 认领）。
    3. 只用标准库：演示不该要求装任何东西。

造什么（全部落在 `<root>/` 下）
    data/ths_board.db        36 个二级行业 + 216 只成分（一股一行业）
    data/track_pool.db       kline / factor / float_anchor / float_shares_events / fundamental
    data/amv_board.db        stock_amv + daily_total（逐日求和一致）
    data/ths_index.db        index_daily：000300.SH + 36 个板块指数
    data/panel/sector_temp_latest.json   板块温度三要素（钱/价/权重变化）
    data/score_cache/…       估值快照（PE/PB），供引擎离线读缓存
    out/score/               引擎产物（latest.json / runs/ / cache/）

上下游
    上游：score_engine.py `--demo`。
    下游：score_engine.py（造完就地跑一遍）；面板 `app/plugins/score`（读 out/score/latest.json）。
"""
from __future__ import annotations

import json
import os
import random
import shutil
import sqlite3
from datetime import date as _date
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

REPO = Path(__file__).resolve().parents[2]          # projects/panel-v2
PROD_WS = REPO.parents[1]                            # 工作区根（禁写）
MARKER_NAME = ".score_demo_marker.json"
DEMO_TAG = "DEMO 数据，非真实行情，仅用于演示打分口径"

N_SECTORS = 36        # 二级行业数（≥ MIN_XS=30，否则板块温度做不出百分位）
N_MEMBERS = 6         # 每行业成分股数
HISTORY = 70          # 交易日数（60 日均线 + 20 日资金窗口都够）
BASE_INDEX = 3800.0   # 沪深处数（任意基准，仅让 20 日相对超额算得出来）


# ---------------------------------------------------------------- 护栏
def guard_target(path: Path) -> Path:
    """拒绝写进生产工作区 / 本仓库 / 盘根 / 家目录，返回 resolve 后的路径。"""
    rp = path.expanduser().resolve()
    if rp.parent == rp:
        raise SystemExit("[score-demo] 拒绝使用盘根目录：%s" % rp)
    if rp == Path.home().resolve():
        raise SystemExit("[score-demo] 拒绝直接使用家目录：%s" % rp)
    for bad, why in ((REPO, "panel-v2 仓库"), (PROD_WS, "生产工作区（含生产 data/）")):
        if rp == bad or bad in rp.parents:
            raise SystemExit("[score-demo] 拒绝写入%s：%s\n"
                             "            演示数据换个 --demo-dir（或默认临时目录）" % (why, rp))
    return rp


# ---------------------------------------------------------------- 小工具
def _write_json(path: Path, doc: Any, indent: int = 1) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    return sqlite3.connect(str(path))


def trade_days(end: str, n: int) -> List[str]:
    """从 end 倒推 n 个工作日（升序，YYYYMMDD）。不排节假日——演示数据够用，文件头已注明。"""
    cur = _date.fromisoformat(end)
    days: List[str] = []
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


# ---------------------------------------------------------------- 造数
def build(root: Path, date: str, seed: int = 20260101) -> Dict[str, Any]:
    """造整套演示数据并返回路径台账。`root` 必须是空目录或上次 demo 造的目录。"""
    root = guard_target(root)
    if root.exists():
        if not (root / MARKER_NAME).is_file():
            raise SystemExit("[score-demo] 目录已存在且不是演示目录，拒绝覆盖：%s" % root)
        shutil.rmtree(root)
    root.mkdir(parents=True)
    _write_json(root / MARKER_NAME, {"demo": True, "note": DEMO_TAG, "date": date})

    rng = random.Random(seed)
    days = trade_days(date, HISTORY)
    data_dir = root / "data"
    out_dir = root / "out" / "score"      # panel 读 OUT_DIR/score/latest.json → PANEL_V2_OUT_DIR 指到 <root>/out

    sectors = [{"code": "88D%03d.TI" % (i + 1), "name": "示例行业 %02d" % (i + 1),
                "drift": rng.uniform(-0.0012, 0.0016), "pct": 0.0,
                "base_amv": rng.uniform(0.015, 0.035)}
               for i in range(N_SECTORS)]

    stocks: List[Dict[str, Any]] = []
    idx = 0
    for sec in sectors:
        for _ in range(N_MEMBERS):
            idx += 1
            stocks.append({
                "code6": "%06d" % (600000 + idx),
                "name": "示例个股 %03d" % idx,
                "sector": sec["code"],
                "close0": rng.uniform(8.0, 60.0),
                "alpha": rng.gauss(0.0, 0.0008),          # 个股超额，让横截面有区分度
                "sigma": rng.uniform(0.008, 0.020),
                "float_shares": float(rng.randint(2, 20) * 100_000_000),
                "turn_base": rng.uniform(0.008, 0.040),
                "pe": round(rng.uniform(6.0, 60.0), 2),
                "pb": round(rng.uniform(0.6, 8.0), 2),
                "roe": round(rng.uniform(2.0, 22.0), 2),
                "growth": round(rng.uniform(-30.0, 90.0), 2),
            })

    # ---- 逐日行情 ----
    closes: Dict[str, List[float]] = {}
    for s in stocks:
        px, series = s["close0"], []
        for i in range(HISTORY):
            if i:
                step = rng.gauss(sectors[0]["drift"] * 0.0, s["sigma"]) + s["alpha"]
                step += next(x["drift"] for x in sectors if x["code"] == s["sector"])
                px = max(1.0, px * (1.0 + step))
            series.append(round(px, 2))
        closes[s["code6"]] = series

    rows_kline: List[Tuple] = []
    rows_factor: List[Tuple] = []
    rows_amv: List[Tuple] = []
    day_total: Dict[str, float] = {}
    for j, d8 in enumerate(days):
        total = 0.0
        for s in stocks:
            ts = s["code6"] + _suffix(s["code6"])
            close = closes[s["code6"]][j]
            prev = closes[s["code6"]][j - 1] if j else s["close0"]
            turn = s["turn_base"] * rng.uniform(0.6, 1.6)
            amount = close * s["float_shares"] * turn
            vol_lots = amount / close / 100.0
            amv = amount * 0.7                     # 演示「资金量」，与成交额成固定比例
            total += amv
            rows_kline.append((ts, d8, prev, max(prev, close), min(prev, close), close,
                               vol_lots, amount, round((close / prev - 1.0) * 100.0, 4)))
            rows_factor.append((ts, d8, 1.0, 0.0))
            rows_amv.append((_dash(d8), s["code6"], amv))
        day_total[_dash(d8)] = total

    _write_track_pool(data_dir / "track_pool.db", stocks, rows_kline, rows_factor)
    _write_amv(data_dir / "amv_board.db", rows_amv, day_total)
    _write_boards(data_dir / "ths_board.db", sectors, stocks)
    board_pct = _write_index(data_dir / "ths_index.db", days, stocks, closes, sectors)
    _write_sector_temp(data_dir / "panel" / "sector_temp_latest.json", date, sectors,
                       stocks, day_total, board_pct, days)
    _write_valuation(out_dir / "cache" / ("valuation_%s.json" % date.replace("-", "")), stocks)

    return {"root": root, "data_dir": data_dir, "out_dir": out_dir, "days": days,
            "n_stocks": len(stocks), "n_sectors": len(sectors),
            "last_day": days[-1], "date": date}


def _suffix(code6: str) -> str:
    return ".SH" if code6[0] == "6" else ".SZ"


def _dash(d8: str) -> str:
    return "%s-%s-%s" % (d8[:4], d8[4:6], d8[6:8])


def _write_track_pool(path: Path, stocks: Sequence[Dict[str, Any]], kline: Sequence[Tuple],
                      factor: Sequence[Tuple]) -> None:
    con = _connect(path)
    try:
        con.executescript("""
        CREATE TABLE kline (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL,
            pct_chg REAL, PRIMARY KEY (ts_code, trade_date));
        CREATE TABLE factor (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL,
            qfq_scale REAL NOT NULL, qfq_offset REAL NOT NULL, PRIMARY KEY (ts_code, trade_date));
        CREATE TABLE float_anchor (ts_code TEXT PRIMARY KEY, float_shares REAL, total_shares REAL,
            checked_at TEXT);
        CREATE TABLE float_shares_events (ts_code TEXT NOT NULL, eff_date TEXT NOT NULL,
            category INTEGER NOT NULL, category_name TEXT, prev_float REAL, prev_total REAL,
            float_shares REAL, total_shares REAL, PRIMARY KEY (ts_code, eff_date, category));
        CREATE TABLE fundamental (ts_code TEXT, report_date TEXT, announce_time TEXT,
            roe REAL, rev_growth REAL, gross_margin REAL, net_growth REAL,
            inventory REAL, ocf REAL, PRIMARY KEY (ts_code, report_date));
        """)
        con.executemany("INSERT INTO kline VALUES (?,?,?,?,?,?,?,?,?)", kline)
        con.executemany("INSERT INTO factor VALUES (?,?,?,?)", factor)
        con.executemany("INSERT INTO float_anchor VALUES (?,?,?,?)",
                        [(s["code6"] + _suffix(s["code6"]), s["float_shares"],
                          s["float_shares"], datetime.now().strftime("%Y-%m-%d"))
                         for s in stocks])
        con.executemany("INSERT INTO fundamental VALUES (?,?,?,?,?,?,?,?,?)",
                        [(s["code6"] + _suffix(s["code6"]), "20260930", "20261025",
                          s["roe"], s["growth"] * 0.8, round(s["roe"] * 1.2, 2), s["growth"],
                          0.0, 0.0) for s in stocks])
        con.commit()
    finally:
        con.close()


def _write_amv(path: Path, rows: Sequence[Tuple], totals: Dict[str, float]) -> None:
    con = _connect(path)
    try:
        con.executescript("""
        CREATE TABLE stock_amv (date TEXT NOT NULL, stock TEXT NOT NULL, amv REAL,
            PRIMARY KEY (date, stock));
        CREATE TABLE daily_total (date TEXT PRIMARY KEY, total REAL NOT NULL);
        """)
        con.executemany("INSERT INTO stock_amv VALUES (?,?,?)", rows)
        con.executemany("INSERT INTO daily_total VALUES (?,?)", sorted(totals.items()))
        con.commit()
        # 自洽硬校验：逐日 Σ(stock_amv) == daily_total（相对容差 1e-12，只给浮点求和顺序差异留位）
        bad = con.execute(
            "SELECT t.date, t.total, s.s FROM daily_total t JOIN "
            "(SELECT date, SUM(amv) s FROM stock_amv GROUP BY date) s ON s.date=t.date "
            "WHERE ABS(t.total - s.s) > 1e-12 * t.total").fetchall()
        if bad:
            raise SystemExit("[score-demo] AMV 自洽校验失败：%s" % bad[:3])
    finally:
        con.close()


def _write_boards(path: Path, sectors: Sequence[Dict[str, Any]],
                  stocks: Sequence[Dict[str, Any]]) -> None:
    con = _connect(path)
    try:
        con.executescript("""
        CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT NOT NULL, sw_level INTEGER,
            l1 TEXT, l1_src TEXT, n_members INTEGER, updated_at TEXT);
        CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL,
            PRIMARY KEY (board_code, stock));
        """)
        now = datetime.now().strftime("%Y-%m-%d")
        con.executemany("INSERT INTO board VALUES (?,?,?,?,?,?,?)",
                        [(s["code"], s["name"], 2, "示例一级", "demo", N_MEMBERS, now)
                         for s in sectors])
        con.executemany("INSERT INTO board_member VALUES (?,?)",
                        [(s["sector"], s["code6"]) for s in stocks])
        con.commit()
    finally:
        con.close()


def _write_index(path: Path, days: Sequence[str], stocks: Sequence[Dict[str, Any]],
                 closes: Dict[str, List[float]], sectors: Sequence[Dict[str, Any]]
                 ) -> Dict[str, float]:
    """写 000300.SH 与各板块指数日线；返回「板块 → 最后一根涨跌幅%」。"""
    con = _connect(path)
    try:
        con.executescript("""
        CREATE TABLE index_daily (date TEXT NOT NULL, code TEXT NOT NULL, o REAL, h REAL,
            l REAL, c REAL, volume REAL, turnover REAL, source TEXT NOT NULL, filled_at TEXT,
            PRIMARY KEY (date, code));
        """)
        rows: List[Tuple] = []
        level = BASE_INDEX                       # 全市场等权指数
        for j, d8 in enumerate(days):
            if j:
                rets = [closes[s["code6"]][j] / closes[s["code6"]][j - 1] - 1.0 for s in stocks]
                level *= 1.0 + (sum(rets) / len(rets) if rets else 0.0)
            rows.append((d8, "000300.SH", level, level, level, level, 0.0, 0.0,
                         "self_calc", "demo"))

        board_last_pct: Dict[str, float] = {}
        for sec in sectors:
            members = [s for s in stocks if s["sector"] == sec["code"]]
            level_b = 1000.0
            series: List[float] = []
            for j, d8 in enumerate(days):
                if j:
                    rets = [closes[m["code6"]][j] / closes[m["code6"]][j - 1] - 1.0
                            for m in members]
                    level_b *= 1.0 + (sum(rets) / len(rets) if rets else 0.0)
                series.append(level_b)
                rows.append((d8, sec["code"], level_b, level_b, level_b, level_b, 0.0, 0.0,
                             "self_calc", "demo"))
            if len(series) >= 2 and series[-2]:
                board_last_pct[sec["code"]] = (series[-1] / series[-2] - 1.0) * 100.0
        con.executemany("INSERT INTO index_daily VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
        con.commit()
    finally:
        con.close()
    return board_last_pct


def _write_sector_temp(path: Path, date: str, sectors: Sequence[Dict[str, Any]],
                       stocks: Sequence[Dict[str, Any]], totals: Dict[str, float],
                       board_pct: Dict[str, float], days: Sequence[str]) -> None:
    """板块温度三要素：钱（amv 占比环比）/ 价（板块指数当日涨跌）/ 权重变化。"""
    today, prev = days[-1], days[-2]
    con = sqlite3.connect("file:%s?mode=ro" % str(path.parent.parent / "amv_board.db")
                          .replace("\\", "/"), uri=True)
    try:
        today_amv = {r[0]: r[1] for r in con.execute(
            "SELECT stock, amv FROM stock_amv WHERE date=?", (_dash(today),))}
        prev_amv = {r[0]: r[1] for r in con.execute(
            "SELECT stock, amv FROM stock_amv WHERE date=?", (_dash(prev),))}
    finally:
        con.close()
    t_tot, p_tot = totals[_dash(today)], totals[_dash(prev)]

    boards = []
    for sec in sectors:
        members = [s["code6"] for s in stocks if s["sector"] == sec["code"]]
        a_now = sum(today_amv.get(m, 0.0) for m in members)
        a_prev = sum(prev_amv.get(m, 0.0) for m in members)
        share_now, share_prev = a_now / t_tot, a_prev / p_tot
        boards.append({
            "code": sec["code"], "name": sec["name"], "level": "L2", "date": date,
            "state": "多" if board_pct.get(sec["code"], 0.0) >= 0 else "空",
            "weight": round(share_now, 8),
            "weight_delta": round(share_now - share_prev, 8),
            "amv": round(a_now, 2), "ma10": round(a_now * 1.02, 2), "amv_multi": False,
            "amv_pct": round((a_now / a_prev - 1.0) * 100.0, 4) if a_prev else 0.0,
            "pct": round(board_pct.get(sec["code"], 0.0), 4), "pct_source": "self_calc",
        })
    _write_json(path, {
        "_comment": DEMO_TAG, "demo": True, "date": date, "n_boards": len(boards),
        "counts": {"L2": len(boards)}, "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": "tools/score/demo.py", "boards": boards,
    })


def _write_valuation(path: Path, stocks: Sequence[Dict[str, Any]]) -> None:
    """估值快照缓存（引擎先读缓存，离线也能算估值维度）。"""
    doc = {s["code6"]: [s["name"], s["pe"], s["pb"]] for s in stocks}
    _write_json(path, doc, indent=None)


def run(root: Path, date: str, seed: int) -> Dict[str, Any]:
    return build(root, date, seed)
