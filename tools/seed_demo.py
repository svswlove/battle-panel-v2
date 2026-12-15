#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复盘六格 · 演示数据种子（DEMO）

DEMO 数据，非真实行情，仅用于演示面板效果。

给谁用
    手上没有任何行情数据、只想看看「完整六格长什么样」的人（也用于我们自己的 UI 回归）。
    一条命令铺一套**自洽**的假数据 + 调一次六格生成器，产物可被面板直接读。

造什么（路径全部落在 --out 指定的演示工作区里，默认 <临时目录>/panel_demo_ws）
    <out>/data/panel/sector_temp_latest.json            M1  L2 板块清单（24 个「示例行业 NN」）
    <out>/data/amv_board.db::sector_daily               M2  12 个交易日份额序列 + d1/d5
    <out>/data/panel/sector_ladder_{YYYYMMDD}.json      M3  当日涨停总家数
    <out>/data/pool/hithink_{YYYYMMDD}_limitup.json     M4  逐股涨停池（与 M3 家数一致）
    <out>/data/ths_board.db::board + board_member       M5  144 只假股票 → 唯一 L2 归属
    <out>/data/track_pool.db::sentiment                 M6  涨停/跌停家数等情绪读数
    <out>/data/panel/amv_regime_latest.json             O1  AMV 温度 / 切换点
    <out>/data/panel/position_cap_latest.json           O2  仓位闸门
    <out>/data/panel/amv_breadth_latest.json            O3  多头家数占比
    <out>/data/panel/panic_breadth.json                 O5  恐慌广度 95 日演示序列（含极冰点）
    <out>/data/ths_index.db::index_daily                O4  沪深两市成交额
    <out>/夏天-activity/每日复盘/日复盘 {date}.md        复盘 MD 骨架（示例性质，无行情结论）
    <out>/夏天-activity/概念追踪/概念与催化总表.md       概念总表占位行

为什么自洽（生成器逐条硬校验，错一条就退出）
    · 份额：share 由「基准权重 × 日漂移」逐日归一得到（Σshare=1），**不四舍五入**；
      d1/d5 用同一批 float 直接相减，故生成器重算误差恒为 0（阈值 1e-9）。
    · 涨停：M3 的 limitup_total、M4 的 pagination.total、len(item) 取同一个数。
    · 归属：一只股票只挂一个 L2，覆盖率 100%（unmapped 为空）。
    · 日期：M1/M3/M4/M6 与 O1-O4 的 date 全部 == 目标日。

六格能不能命中（这是演示的意义所在）
    24 个板块按形态分配漂移与涨跌幅：持续吸金 4 / 冷门流入 4 / 强共振 5 / 共振流出 5 /
    杠杆背离 3 / 中性 3，所以格 1-5 都有命中行，格 6 有 18 家涨停且全部归得上。

边界
    · 只写 --out 指定的演示工作区；**拒绝**写进生产工作区、生产 data/、或本仓库。
    · 生产数据目录 <OH-WorkSpace>/data 一律不碰，源码与插件不改。
    · 只用标准库；不引入 akshare / pandas。

用法
    python tools/seed_demo.py                          # 生成到临时目录并跑一次六格
    python tools/seed_demo.py --out D:\\demo_ws          # 指定演示工作区根目录
    python tools/seed_demo.py --out D:\\demo_ws --install  # 额外提示怎么用该目录起面板
    python tools/seed_demo.py --clean                  # 清掉自己生成的演示目录
    可选 --date 2026-11-20：指定目标交易日（默认取今天，周末自动回退到最近的周五）
    可选 --seed 20260101：随机种子（同种子 = 同数据，便于截图对比）
"""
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
from datetime import date as _date
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List, Tuple

# ---------------------------------------------------------------- 常量
TOOL_NAME = "tools/seed_demo.py"
DEMO_TAG = "DEMO 数据，非真实行情，仅用于演示面板效果"
MARKER_NAME = ".panel_demo_marker.json"
DEFAULT_DIRNAME = "panel_demo_ws"
CALIBER = ("DEMO 演示数据：份额=自造权重逐日归一（非真实行情，非 AMV 口径、非成交额口径），"
           "数值仅用于演示面板效果")

L2_COUNT = 24                 # L2 板块数（契约允许 20~30，不必 90）
MEMBERS_PER_SECTOR = 6        # 每个板块的假成分股数
HISTORY_DAYS = 12             # 交易日历史长度（d5 需要 5 个交易日前，留足余量）
TOTAL_AMV = 128600.0          # 亿元。O1.amv 与 Σ(sector_daily.amv) 取同一个数 → 演示数据自身对得上
ZT_TOTAL_CAP = 0.28           # 连板（≥2 板）占涨停家数的比例，用于生成连板分布
DT_TOTAL = 5                  # 跌停家数

REPO = Path(__file__).resolve().parents[1]           # panel-v2 或便携包 <PortableRoot>/app
PROD_WS = REPO.parents[1] if len(REPO.parents) > 1 else REPO.parent  # 开发态 OH-WorkSpace（禁写）
PROD_DATA = PROD_WS / "data"                         # 开发态生产数据目录，禁写
BUILDER = REPO / "tools" / "review" / "review_six_build.py"

# 板块形态：决定份额漂移方向与涨跌幅，让六格各有命中行。
# (形态, 基准权重, 日相对漂移, 抖动幅度, 当日涨跌幅%, 当日多空状态, 涨停家数)
SECTOR_SPEC: List[Tuple[str, float, float, float, float, str, int]] = [
    # 持续吸金：钱天天进、结构性多头、价格同步走强（不给涨停，免得先占掉格 3 的首行）
    ("P", 0.052, +0.0200, 0.0015, +2.40, "多", 0),
    ("P", 0.048, +0.0200, 0.0015, +1.85, "多", 0),
    ("P", 0.044, +0.0200, 0.0015, +1.10, "多", 0),
    ("P", 0.040, +0.0200, 0.0015, +0.62, "多", 0),
    # 冷门流入：钱在进、价没动、没有涨停。state 一律「空」——结构还没转多，这才是「潜伏」；
    # 若标成「多」，这几行会先被格 1（持续吸金）收走，格 2 再把它们排除，冷门格就空了。
    ("C", 0.038, +0.0100, 0.0012, +0.35, "空", 0),
    ("C", 0.036, +0.0100, 0.0012, -0.45, "空", 0),
    ("C", 0.034, +0.0100, 0.0012, +0.72, "空", 0),
    ("C", 0.032, +0.0100, 0.0012, +0.18, "空", 0),
    # 强共振：价涨 + 钱进 + 有涨停
    ("S", 0.050, +0.0110, 0.0012, +3.60, "多", 5),
    ("S", 0.046, +0.0110, 0.0012, +2.70, "多", 4),
    ("S", 0.042, +0.0110, 0.0012, +2.10, "多", 3),
    ("S", 0.038, +0.0110, 0.0012, +1.40, "多", 2),
    ("S", 0.036, +0.0110, 0.0012, +0.90, "多", 3),
    # 共振流出：价跌 + 钱走
    ("O", 0.048, -0.0180, 0.0020, -3.10, "空", 0),
    ("O", 0.044, -0.0180, 0.0020, -2.40, "空", 0),
    ("O", 0.040, -0.0180, 0.0020, -1.90, "空", 0),
    ("O", 0.036, -0.0180, 0.0020, -1.20, "空", 0),
    ("O", 0.034, -0.0180, 0.0020, -0.70, "空", 0),
    # 杠杆背离：价涨 ≥1% 但钱在走（|d1| 需 ≥ 0.02pp，漂移给足余量）
    ("L", 0.030, -0.0140, 0.0015, +4.20, "多", 1),
    ("L", 0.028, -0.0140, 0.0015, +2.60, "多", 0),
    ("L", 0.026, -0.0140, 0.0015, +1.50, "多", 0),
    # 中性：小漂移，制造横截面噪声
    ("N", 0.030, +0.0010, 0.0020, +0.40, "多", 0),
    ("N", 0.028, -0.0010, 0.0020, -0.50, "空", 0),
    ("N", 0.026, +0.0000, 0.0020, +0.05, "空", 0),
]


# ---------------------------------------------------------------- 小工具
def _jwrite(path: Path, doc: Any) -> None:
    """原子写 JSON（先写 .tmp 再 replace，不留半个文件）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _jread(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm_date(raw: str) -> str:
    """'2026-11-20' / '20261120' → '2026-11-20'。"""
    s = str(raw or "").strip()
    digits = s.replace("-", "")
    if len(digits) != 8 or not digits.isdigit():
        raise SystemExit(f"[seed_demo] 日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"


def _date8(date: str) -> str:
    return date.replace("-", "")


def _default_target() -> str:
    """默认目标日 = 今天；周末回退到最近的周五（演示数据不做节假日日历）。"""
    d = _date.today()
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d.isoformat()


def _trade_calendar(end: str, n: int) -> List[str]:
    """从 end 倒推 n 个工作日（升序返回）。不排节假日——演示数据够用，文件头已注明。"""
    cur = _date.fromisoformat(end)
    days: List[str] = []
    while len(days) < n:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur -= timedelta(days=1)
    return list(reversed(days))


def _guard_target(path: Path) -> Path:
    """拒绝写进受保护目录（开发态禁写 OH-WorkSpace/panel-v2；便携态保护 app/runtime/data 与 PANEL_V2_DATA_DIR，显式放行 <PortableRoot>/state/demo_ws）。"""
    rp = path.expanduser().resolve()
    if rp.parent == rp:
        raise SystemExit(f"[seed_demo] 拒绝使用盘根目录：{rp}")
    if rp == Path.home().resolve():
        raise SystemExit(f"[seed_demo] 拒绝直接使用家目录：{rp}")

    repo = REPO.resolve()
    env_data_raw = os.environ.get("PANEL_V2_DATA_DIR", "").strip()
    env_data = Path(env_data_raw).expanduser().resolve() if env_data_raw else None

    if repo.parent.name == "projects":
        # 开发工作区模式：保持原护栏，禁写 panel-v2 仓库、OH-WorkSpace 及 PANEL_V2_DATA_DIR
        prod_ws = repo.parents[1] if len(repo.parents) > 1 else repo.parent
        guarded: List[Tuple[Path, str]] = [
            (repo, "panel-v2 仓库"),
            (prod_ws, "生产工作区（含生产 data/）"),
        ]
        if env_data is not None:
            guarded.append((env_data, "环境变量 PANEL_V2_DATA_DIR 指向的数据目录"))
        for bad, why in guarded:
            if rp == bad or bad in rp.parents:
                raise SystemExit(
                    f"[seed_demo] 拒绝写入{why}：{rp}\n"
                    f"           演示数据换一个 --out（例如 D:\\demo_ws 或默认临时目录）")
        return rp

    # 便携包模式（<PortableRoot>/app）：保护 app/、runtime/、data/、PANEL_V2_DATA_DIR 与便携根目录本身；
    # 显式放行 <PortableRoot>/state/demo_ws（含子目录）及外部独立目录。
    portable_root = repo.parent
    if rp == portable_root:
        raise SystemExit(
            f"[seed_demo] 拒绝直接写入便携包根目录：{rp}\n"
            f"           请使用 {portable_root / 'state' / 'demo_ws'} 或外部临时目录")

    guarded_portable: List[Tuple[Path, str]] = [
        (repo, "便携包程序目录 app/"),
        (portable_root / "runtime", "便携包运行时目录 runtime/"),
        (portable_root / "data", "便携包用户数据目录 data/"),
    ]
    if env_data is not None:
        guarded_portable.append((env_data, "环境变量 PANEL_V2_DATA_DIR 指向的数据目录"))

    for bad, why in guarded_portable:
        if rp == bad or bad in rp.parents:
            raise SystemExit(
                f"[seed_demo] 拒绝写入{why}：{rp}\n"
                f"           便携模式下请写入 {portable_root / 'state' / 'demo_ws'} 或临时目录")
    return rp


def _marker_doc(target: str) -> Dict[str, Any]:
    return {"demo": True, "tool": TOOL_NAME, "note": DEMO_TAG, "target_date": target}


# ---------------------------------------------------------------- 份额序列
def _sector_records() -> List[Dict[str, Any]]:
    """SECTOR_SPEC → 板块记录（代码 / 名称 / 形态 / 漂移参数）。"""
    out: List[Dict[str, Any]] = []
    for i, (kind, base, drift, jitter, pct, state, limitup) in enumerate(SECTOR_SPEC, 1):
        out.append({
            "code": f"88D{i:03d}.TI",             # D 段有意做成一眼可辨的假码
            "name": f"示例行业 {i:02d}",
            "kind": kind,
            "base": base,
            "drift": drift,
            "jitter": jitter,
            "pct": pct,
            "state": state,
            "limitup": limitup,
        })
    return out


def _build_shares(dates: List[str], recs: List[Dict[str, Any]],
                  rng: random.Random) -> Dict[str, Dict[str, float]]:
    """返回 {date: {code: share}}。

    权重重演：w ← w × (1 + 漂移 + 噪声)，逐日按当日 Σw 归一 → Σshare 恒为 1。
    share 不做四舍五入：d1/d5 直接由同一批 float 相减，生成器重算误差恒 0（< 1e-9）。
    """
    w = {r["code"]: r["base"] for r in recs}
    out: Dict[str, Dict[str, float]] = {}
    for i, d in enumerate(dates):
        if i:                                        # 第 0 天是基准，不施漂移
            for r in recs:
                step = r["drift"] + rng.uniform(-r["jitter"], r["jitter"])
                w[r["code"]] *= (1.0 + step)
        total = sum(w.values())
        out[d] = {c: w[c] / total for c in w}
    return out


def _delta(shares: Dict[str, Dict[str, float]], dates: List[str], idx: int,
           code: str, back: int) -> float | None:
    """share(当日) − share(back 个交易日前)；历史不够 → None（不补零）。"""
    if idx - back < 0:
        return None
    return shares[dates[idx]][code] - shares[dates[idx - back]][code]


# ---------------------------------------------------------------- 股票与涨停池
def _stock_book(recs: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, str]]]:
    """每个 L2 板块 → 6 只假股票（600000 起递增；名称一律「示例个股 NNN」，不映射真实公司）。"""
    book: Dict[str, List[Dict[str, str]]] = {}
    idx = 0
    for r in recs:
        members = []
        for _ in range(MEMBERS_PER_SECTOR):
            code = f"{600000 + idx:06d}"
            members.append({"ticker": code, "name": f"示例个股 {idx + 1:03d}"})
            idx += 1
        book[r["code"]] = members
    return book


def _cnt_plan(n: int) -> List[int]:
    """连板分布：1 家 4 板、2 家 3 板、约 28% 二板、其余首板（求和恰为 n）。"""
    plan = [4, 3, 3] + [2] * max(0, round(n * ZT_TOTAL_CAP)) + [1] * n
    return plan[:n]


def _build_limitup(recs: List[Dict[str, Any]],
                   book: Dict[str, List[Dict[str, str]]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """按板块的涨停家数抓成分股进涨停池，返回 (items, top_boards)。"""
    total = sum(r["limitup"] for r in recs)
    plan = _cnt_plan(total)
    items: List[Dict[str, Any]] = []
    top: List[Dict[str, Any]] = []
    k = 0
    for r in recs:
        n = r["limitup"]
        if not n:
            continue
        picked = book[r["code"]][:n]
        for m in picked:
            items.append({"ticker": m["ticker"], "name": m["name"],
                          "continue_day_cnt": plan[k], "board": r["name"]})
            k += 1
        top.append({"code": r["code"], "name": r["name"], "n": n})
    items.sort(key=lambda it: (-int(it["continue_day_cnt"]), it["ticker"]))
    top.sort(key=lambda x: (-x["n"], x["code"]))
    return items, top


# ---------------------------------------------------------------- 各源落盘
def _db_open(path: Path, ddl: List[str]) -> sqlite3.Connection:
    """新建库（已存在先删）+ 建表 + 写 meta 演示标记。"""
    if path.exists():
        path.unlink()
    con = sqlite3.connect(str(path))
    for stmt in ddl:
        con.execute(stmt)
    con.execute("create table if not exists meta (key text primary key, value text)")
    con.execute("insert or replace into meta(key, value) values (?, ?)", ("demo", DEMO_TAG))
    return con


def write_amv_board(path: Path, dates: List[str], shares: Dict[str, Dict[str, float]],
                    recs: List[Dict[str, Any]],
                    book: Dict[str, List[Dict[str, str]]] | None = None) -> int:
    """M2 sector_daily + 完整生产同构表（daily_total/sector_meta/stock_amv/stock_state/stock_top/board_flow/stock_flow）。"""
    con = _db_open(path, [
        """CREATE TABLE daily_total (date TEXT PRIMARY KEY, total REAL NOT NULL)""",
        """CREATE TABLE sector_daily (
             date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
             amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER,
             d1 REAL, d5 REAL, d20 REAL,
             PRIMARY KEY (date, level, code))""",
        """CREATE TABLE sector_meta (
             level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
             l1 TEXT, exclude INTEGER NOT NULL DEFAULT 0, is_unmap INTEGER NOT NULL DEFAULT 0,
             level_num INTEGER, ord INTEGER, PRIMARY KEY (level, code))""",
        """CREATE TABLE stock_amv (
             date TEXT NOT NULL, stock TEXT NOT NULL, amv REAL,
             PRIMARY KEY (date, stock))""",
        """CREATE TABLE stock_state (
             stock TEXT NOT NULL, date TEXT NOT NULL, alive REAL, sh REAL,
             PRIMARY KEY (stock, date))""",
        """CREATE TABLE stock_top (
             date TEXT NOT NULL, sector_code TEXT NOT NULL, stock_code TEXT NOT NULL,
             stock_name TEXT, amt REAL, contrib REAL, rank INTEGER,
             PRIMARY KEY (date, sector_code, stock_code))""",
        """CREATE TABLE board_flow (
             date TEXT NOT NULL, board_code TEXT NOT NULL,
             main_net REAL, main_pct REAL, close REAL, pct REAL,
             flow_em REAL, flow_em_pct REAL, flow_calc REAL, flow_main REAL,
             o REAL, h REAL, l REAL, amt REAL,
             PRIMARY KEY (date, board_code))""",
        """CREATE TABLE stock_flow (
             date TEXT NOT NULL, stock_code TEXT NOT NULL, main_flow REAL,
             PRIMARY KEY (date, stock_code))""",
        """CREATE TABLE store_meta (key TEXT PRIMARY KEY, value TEXT)""",
    ])
    try:
        rows = []
        tot_rows = []
        bf_rows = []
        sa_rows = []
        st_rows = []
        top_rows = []
        board_close: Dict[str, float] = {r["code"]: 1000.0 for r in recs}

        for idx, d in enumerate(dates):
            day = shares[d]
            order = sorted(day.items(), key=lambda kv: -kv[1])
            rank = {code: i for i, (code, _) in enumerate(order, 1)}
            tot_yuan = TOTAL_AMV * 1e8 * (1.0 + 0.002 * (idx - len(dates) + 1))
            tot_rows.append((d, round(tot_yuan, 2)))
            for r in recs:
                code = r["code"]
                share = day[code]
                rows.append((d, "L2", code, r["name"], share * TOTAL_AMV, share,
                             rank[code], _delta(shares, dates, idx, code, 1),
                             _delta(shares, dates, idx, code, 5), None))
                day_pct = r["pct"] if idx == len(dates) - 1 else round(r["drift"] * 100.0, 2)
                board_close[code] = round(board_close[code] * (1.0 + day_pct / 100.0), 4)
                bf_rows.append((
                    d, code, None, None, board_close[code], day_pct,
                    None, None, None, None, None, None, None, round(share * 1.4e12, 2),
                ))
                if book and code in book:
                    mems = book[code]
                    per_amv = (share * tot_yuan) / max(1, len(mems))
                    for m_i, m in enumerate(mems, 1):
                        sa_rows.append((d, m["ticker"], round(per_amv, 2)))
                        if idx == len(dates) - 1:
                            st_rows.append((m["ticker"], d, round(per_amv / 15.0, 2), 1.0e8))
                            top_rows.append((d, code, m["ticker"], m["name"],
                                             round(per_amv * 0.05, 2), round(per_amv, 2), m_i))

        meta_rows = [
            ("L2", r["code"], r["name"], f"示例一级 {(i // 4) + 1:02d}", 0, 0, 2, i)
            for i, r in enumerate(recs)
        ]
        con.executemany("insert into daily_total values (?,?)", tot_rows)
        con.executemany("insert into sector_daily values (?,?,?,?,?,?,?,?,?,?)", rows)
        con.executemany("insert into sector_meta values (?,?,?,?,?,?,?,?)", meta_rows)
        con.executemany("insert into board_flow values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", bf_rows)
        if sa_rows:
            con.executemany("insert into stock_amv values (?,?,?)", sa_rows)
        if st_rows:
            con.executemany("insert into stock_state values (?,?,?,?)", st_rows)
        if top_rows:
            con.executemany("insert into stock_top values (?,?,?,?,?,?,?)", top_rows)

        con.executemany("insert or replace into store_meta(key, value) values (?, ?)", [
            ("caliber", "DEMO 演示数据（自造权重逐日归一）"),
            ("engine", "demo_seed v1（非 AMV）"),
            ("init_date", dates[0].replace("-", "") if dates else ""),
            ("latest_date", dates[-1].replace("-", "") if dates else ""),
            ("demo", DEMO_TAG),
        ])
        con.commit()
    finally:
        con.close()
    return len(rows)


def write_ths_board(path: Path, recs: List[Dict[str, Any]],
                    book: Dict[str, List[Dict[str, str]]]) -> int:
    """M5 board + board_member：一股只挂一个 L2（互斥由构造保证）。"""
    con = _db_open(path, [
        """CREATE TABLE board (code TEXT PRIMARY KEY, name TEXT, sw_level INTEGER,
                                kind TEXT, parent_code TEXT)""",
        """CREATE TABLE board_member (board_code TEXT NOT NULL, stock TEXT NOT NULL,
                                      PRIMARY KEY (board_code, stock))""",
        "CREATE INDEX idx_board_member_stock ON board_member(stock)",
    ])
    try:
        con.executemany("insert into board values (?,?,?,?,?)",
                        [(r["code"], r["name"], 2, r["kind"], "") for r in recs])
        members = [(r["code"], m["ticker"]) for r in recs for m in book[r["code"]]]
        con.executemany("insert into board_member values (?,?)", members)
        con.commit()
    finally:
        con.close()
    return len(members)


def write_track_pool(path: Path, date: str, items: List[Dict[str, Any]],
                     dates: List[str] | None = None,
                     book: Dict[str, List[Dict[str, str]]] | None = None,
                     rng: random.Random | None = None) -> None:
    """M6 sentiment（生产 41 列完整结构，含 12 日历史）+ 示例 kline / float_anchor。"""
    zt = len(items)
    lb2plus = sum(1 for it in items if int(it["continue_day_cnt"]) >= 2)
    height = max((int(it["continue_day_cnt"]) for it in items), default=0)
    cal = dates or [date]
    rgen = rng or random.Random(20260101)
    con = _db_open(path, [
        """CREATE TABLE sentiment (
             trade_date TEXT NOT NULL, ts TEXT NOT NULL,
             zt_total REAL, zt_ever REAL, dt_total REAL, dt_ever REAL,
             zt_pure REAL, dt_pure REAL, lb_all REAL, lb_pure REAL,
             height REAL, lb2plus REAL, up_cnt REAL, down_cnt REAL,
             zt_fd REAL, dt_fd REAL, turnover_zt REAL, reseal_rate REAL,
             zt_ever_pure REAL, dt_ever_pure REAL, up5 REAL, down5 REAL,
             seal_ok REAL, seal_fail REAL, hgt_net REAL, sgt_net REAL,
             rz_bal REAL, rq_bal REAL, etf_ns REAL, etf_ns_amt REAL,
             lhb_buy REAL, lhb_sell REAL, nh20 REAL, nl20 REAL,
             stage TEXT, stage_note TEXT, premium REAL,
             promotion_2b REAL, promotion_3b REAL, promotion_4b REAL, promotion_5b REAL,
             PRIMARY KEY (trade_date, ts))""",
        """CREATE TABLE kline (
             ts_code TEXT NOT NULL, trade_date TEXT NOT NULL,
             open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL,
             PRIMARY KEY (ts_code, trade_date))""",
        """CREATE TABLE float_anchor (
             code TEXT PRIMARY KEY, float_shares REAL NOT NULL,
             total_shares REAL, free_float_shares REAL, updated_at TEXT)""",
    ])
    try:
        s_rows = []
        for idx, d in enumerate(cal):
            is_last = (d == date)
            d_zt = zt if is_last else max(8, zt + rgen.randint(-5, 5))
            d_dt = DT_TOTAL if is_last else max(1, DT_TOTAL + rgen.randint(-3, 4))
            d_zt_p = max(0, d_zt - 2)
            d_dt_p = max(0, d_dt - 1)
            d_lb2 = lb2plus if is_last else max(2, lb2plus + rgen.randint(-2, 2))
            d_h = height if is_last else max(2, height + rgen.randint(-1, 1))
            up_c = 2850 + rgen.randint(-500, 500)
            dn_c = 5100 - up_c
            s_rows.append((
                _date8(d), "close",
                float(d_zt), float(d_zt + 8), float(d_dt), float(d_dt + 3),
                float(d_zt_p), float(d_dt_p), float(d_lb2), float(max(0, d_lb2 - 1)),
                float(d_h), float(d_lb2), float(up_c), float(dn_c),
                12.5, 1.2, float(max(1, d_zt - 3)), 68.5,
                float(d_zt_p + 6), float(d_dt_p + 2), 210.0, 85.0,
                10.2, 3.1, 18.0, 12.0,
                16800.0, 120.0, 2.5, 3.8,
                28.0, 24.0, 180.0, 65.0,
                "高潮" if is_last else "发酵",
                "DEMO 演示：示例情绪阶段，非真实读数",
                None, 32.0, 25.0, 20.0, 15.0,
            ))
        con.executemany(
            "INSERT INTO sentiment VALUES (" + ",".join("?" * 41) + ")",
            s_rows,
        )
        if book:
            k_rows = []
            f_rows = []
            for mems in book.values():
                for m in mems:
                    c6 = m["ticker"]
                    ts = f"{c6}.SH"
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
    """O4：沪 000001.SH + 深 399001.SZ 日成交额（元）。给满 12 天，让「环比」那列有上一交易日。"""
    con = _db_open(path, [
        """CREATE TABLE index_daily (date TEXT NOT NULL, code TEXT NOT NULL,
                                      turnover REAL, PRIMARY KEY (date, code))""",
    ])
    try:
        rows = []
        for d in dates:
            sh = round(6.10e11 + rng.uniform(-3.0e10, 3.0e10), 2)
            sz = round(8.35e11 + rng.uniform(-4.0e10, 4.0e10), 2)
            rows.append((_date8(d), "000001.SH", sh))
            rows.append((_date8(d), "399001.SZ", sz))
        con.executemany("insert into index_daily values (?,?,?)", rows)
        con.commit()
    finally:
        con.close()


def write_panel_jsons(panel_dir: Path, date: str, dates: List[str],
                      recs: List[Dict[str, Any]], shares: Dict[str, Dict[str, float]],
                      items: List[Dict[str, Any]], top_boards: List[Dict[str, Any]]) -> None:
    """M1 / M3 / O1 / O2 / O3 五份 JSON。"""
    day = shares[date]

    # M1 sector_temp_latest：只消费 level=L2 的行；pct 单位是 %
    _jwrite(panel_dir / "sector_temp_latest.json", {
        "_comment": DEMO_TAG,
        "demo": True,
        "date": date,
        "boards": [{
            "code": r["code"], "name": r["name"], "level": "L2", "date": date,
            "state": r["state"], "pct": r["pct"],
            "weight": round(day[r["code"]], 6),
            "amv": round(day[r["code"]] * TOTAL_AMV, 2),
        } for r in recs],
    })

    # M3 sector_ladder：生成器只读 trade_date + limitup_total，其余字段随意
    _jwrite(panel_dir / f"sector_ladder_{_date8(date)}.json", {
        "_comment": DEMO_TAG,
        "demo": True,
        "trade_date": date,
        "limitup_total": len(items),
        "top_boards": top_boards,
        "note": "演示数据：limitup_total 与涨停池 pagination.total 取同一个数",
    })

    # O1 AMV 温度：切换日落在 sector_daily 的交易日序列里，否则生成器会拦
    switch_day = dates[-5]
    _jwrite(panel_dir / "amv_regime_latest.json", {
        "_comment": DEMO_TAG,
        "demo": True,
        "date": date,
        "amv": TOTAL_AMV,
        "ma10": round(TOTAL_AMV * 1.0434, 2),
        "state": "空",
        "pct": -1.24,
        "resonance": True,
        "last_switch": {"date": switch_day, "mark": "多转空", "trigger": "共振",
                        "dir": "空", "delay_any": 0, "delay_track": 0},
        "recent_switches": [
            {"date": dates[-11], "dir": "多", "mark": "空转多", "trigger": "共振"},
            {"date": switch_day, "dir": "空", "mark": "多转空", "trigger": "共振"},
        ],
    })

    # O2 仓位闸门
    _jwrite(panel_dir / "position_cap_latest.json", {
        "_comment": DEMO_TAG,
        "demo": True,
        "trade_date": date,
        "final_pct": 30,
        "base_pct": 50,
        "cap_amount": round(494200.00 * 0.30, 2),
        "total_asset": 494200.00,
        "factors": [
            {"name": "多头家数", "value": "28.45% < 40%", "mult": 0.8},
            {"name": "AMV 结构", "value": "空（低于 MA10）", "mult": 0.75},
        ],
        "note": "DEMO 演示数据，非真实仓位",
    })

    # O3 多头家数：ratio 是小数；multi/valid 为整数家数；series 要有目标日之前的点才能算环比
    _jwrite(panel_dir / "amv_breadth_latest.json", {
        "_comment": DEMO_TAG,
        "demo": True,
        "date": date,
        "market": {"ratio": 0.2845, "multi": 41, "valid": 144,
                   "series": [{"date": dates[-3], "ratio": 0.3291, "multi": 47, "valid": 144},
                              {"date": dates[-2], "ratio": 0.3021, "multi": 44, "valid": 144},
                              {"date": date, "ratio": 0.2845, "multi": 41, "valid": 144}]},
    })


def write_full_demo_extras(
    out: Path,
    data_dir: Path,
    panel_dir: Path,
    date: str,
    dates: List[str],
    recs: List[Dict[str, Any]],
    shares: Dict[str, Dict[str, float]],
    book: Dict[str, List[Dict[str, str]]],
    rng: random.Random,
) -> None:
    """补齐其余 19 插件零 500 / 零 503 所需的演示产物（全部明确标注 DEMO）。"""
    d8 = _date8(date)
    asof = f"{date} 15:00:00"
    cal310 = _trade_calendar(date, 310)
    cal260 = cal310[-260:]

    # 1. all_a_latest.json (60d) + thermometer/index_880008_series.json (310d，支持满 250 日位置分位)
    a_series_all = []
    val = 1000.0
    for d in cal310:
        prev = val
        val = round(val * (1.0 + rng.uniform(-0.012, 0.014)), 2)
        hi = round(val * (1.0 + rng.uniform(0.002, 0.012)), 2)
        a_series_all.append({
            "date": d,
            "close": val,
            "high": hi,
            "pct": round((val / prev - 1.0) * 100.0, 2),
            "ma10": round(val * 0.992, 2),
            "ma20": round(val * 0.985, 2),
            "amount": 1.45e12,
        })
    a_series = a_series_all[-60:]
    _jwrite(panel_dir / "all_a_latest.json", {
        "_comment": DEMO_TAG, "demo": True, "code": "880008", "name": "全A等权(DEMO)",
        "date": date, "close": a_series[-1]["close"], "pct": a_series[-1]["pct"],
        "ma10": a_series[-1]["ma10"], "ma20": a_series[-1]["ma20"], "ma60": round(a_series[0]["close"], 2),
        "state": "多", "series": a_series, "source": "demo_seed", "generated_at": asof,
    })
    thm_dir = data_dir / "panel_v2" / "thermometer"
    _jwrite(thm_dir / "index_880008_series.json", {
        "meta": {"merged_last": d8, "rows": len(a_series_all), "demo": True, "note": DEMO_TAG},
        "series": [{"date": _date8(x["date"]), "close": x["close"], "high": x["high"]} for x in a_series_all],
    })

    # 1b. thermometer/margin_market_series.json (260d，末日取 T-1 模拟交易所次日晨间披露)
    mg_cal = cal310[-261:-1]
    mg_series = []
    rz_bal = 18500.0
    for d in mg_cal:
        rz_net = round(rng.uniform(-120.0, 140.0), 4)
        prev_bal = rz_bal
        rz_bal = round(max(12000.0, rz_bal + rz_net), 4)
        amt_yi = round(14500.0 + rng.uniform(-2200.0, 2800.0), 2)
        mg_series.append({
            "date": _date8(d),
            "rz_bal_yi": rz_bal,
            "rq_bal_yi": round(110.0 + rng.uniform(-10.0, 12.0), 4),
            "rzrq_bal_yi": round(rz_bal + 110.0, 4),
            "rz_buy_yi": round(amt_yi * rng.uniform(0.075, 0.105), 4),
            "rz_net_yi": rz_net,
            "rz_chg_pct": round(rz_net / prev_bal * 100.0, 4),
            "amount_yi": amt_yi,
            "rz_net_pct_amt": round(rz_net / amt_yi * 100.0, 4),
            "rz_buy_pct_amt": round(rng.uniform(7.5, 10.5), 4),
        })
    _jwrite(thm_dir / "margin_market_series.json", {
        "meta": {
            "source": "demo:seed_demo（全市场两融 T-1 演示序列）",
            "rows": len(mg_series),
            "first": mg_series[0]["date"],
            "last": mg_series[-1]["date"],
            "demo": True,
            "note": DEMO_TAG,
        },
        "series": mg_series,
    })

    # 1c. thermometer/dragon_market_series.json (260d，全市场龙虎榜日汇总演示序列)
    dg_series = []
    for d in cal260:
        net_yi = round(rng.uniform(-18.0, 36.0), 4)
        n_stk = rng.randint(45, 85)
        dg_series.append({
            "date": _date8(d),
            "net_sum": round(net_yi * 1e8, 2),
            "net_yi": net_yi,
            "buy_yi": round(abs(net_yi) + rng.uniform(45.0, 95.0), 4),
            "sell_yi": round(rng.uniform(40.0, 85.0), 4),
            "n": n_stk,
            "n_net": n_stk,
            "source": "demo:seed_demo",
        })
    _jwrite(thm_dir / "dragon_market_series.json", {
        "meta": {
            "source": "demo:seed_demo（全市场龙虎榜日汇总演示序列）",
            "rows": len(dg_series),
            "first": dg_series[0]["date"],
            "last": dg_series[-1]["date"],
            "demo": True,
            "note": DEMO_TAG,
        },
        "series": dg_series,
    })

    # 2. hcl_latest.json（在 data/ 根目录）
    cal250 = _trade_calendar(date, 250)
    hcl_pts = [[_date8(d), round(32.0 + 8.0 * ((i % 25) / 25.0), 2)] for i, d in enumerate(cal250)]
    _jwrite(data_dir / "hcl_latest.json", {
        "demo": True, "date": d8, "hcl_raw": hcl_pts[-1][1], "hcl_smooth": hcl_pts[-1][1],
        "pct_5y": 38.5, "chg_1d": 0.4, "chg_5d": -1.1,
        "peak_all": {"date": hcl_pts[-20][0], "value": 40.0},
        "history_len": len(hcl_pts),
        "series": hcl_pts, "series_smooth": hcl_pts,
        "series_all": hcl_pts, "series_all_smooth": hcl_pts,
        "source": "demo_seed",
        "caliber": {"name": "DEMO 演示 HCL", "universe": L2_COUNT, "with_data": L2_COUNT},
    })

    # 3. amv_live.json + amv_live_sector_track.json + intraday.json
    leaders = [{"code": r["code"], "name": r["name"], "amv_pct": round(r["pct"] * 1.1, 2), "change_pct": r["pct"]}
               for r in sorted(recs, key=lambda x: -x["pct"])[:5]]
    laggards = [{"code": r["code"], "name": r["name"], "amv_pct": round(r["pct"] * 1.1, 2), "change_pct": r["pct"]}
                for r in sorted(recs, key=lambda x: x["pct"])[:5]]
    _jwrite(panel_dir / "amv_live.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "amv_live", "trade_date": date,
                 "generated_at": asof, "producer": TOOL_NAME, "source": "demo_seed", "demo": True},
        "asof": asof, "trade_date": date, "tick_date": date, "phase": "CLOSED",
        "source": "demo_seed", "state_date": date,
        "coverage": {"valid": 144, "denom": 144, "denom_kind": "tradable", "pct": 1.0, "threshold": 0.95, "ok": True},
        "all": {"amv": TOTAL_AMV * 1e8, "amv_pct": -1.24},
        "indices": [{"code": "000300", "name": "沪深300(DEMO)", "amv": 3.2e12, "amv_pct": -0.65}],
        "sectors": {"leaders": leaders, "laggards": laggards},
        "forecast": {"ok": False, "note": DEMO_TAG},
        "breadth": {"advance": 2850, "decline": 2100, "flat": 150},
        "holdings": [],
    })
    snaps = []
    for hm, all_v in (("09:35:00", 0.35), ("10:30:00", -0.18), ("11:30:00", -0.62), ("14:00:00", -0.95), ("15:00:00", -1.24)):
        b_map = {
            r["code"]: {
                "name": r["name"], "amv_pct": round(r["pct"] * 0.9, 2),
                "amt_share": round(shares[date][r["code"]] * 100.0, 4),
                "change_pct": r["pct"], "chg_e": r["pct"], "chg_w": r["pct"],
            }
            for r in recs
        }
        snaps.append({"ts": f"{date} {hm}", "all": all_v, "boards": b_map})
    _jwrite(panel_dir / "amv_live_sector_track.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "amv_live_sector_track",
                 "generated_at": asof, "producer": TOOL_NAME, "source": "demo_seed", "demo": True},
        "dates": {d8: snaps},
    })
    _jwrite(panel_dir / "intraday.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "intraday", "trade_date": date,
                 "generated_at": asof, "producer": TOOL_NAME, "source": "demo_seed", "demo": True},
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

    # 4. watchlist / watchlist_quotes / focus_levels / alert_todo / battle_plan
    sample_stocks = [book[recs[i]["code"]][0] for i in range(4)]
    _jwrite(panel_dir / "watchlist.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "updated_at": asof, "source": "demo_seed", "demo": True},
        "groups": [{"id": "demo_g1", "name": "示例自选", "kind": "stock", "order": 1}],
        "items": [
            {"kind": "stock", "code": f"{m['ticker']}.SH", "name": m["name"], "added_at": asof, "order": idx, "group": "demo_g1"}
            for idx, m in enumerate(sample_stocks, 1)
        ],
    })
    _jwrite(panel_dir / "watchlist_quotes.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist_quotes", "generated_at": asof, "source": "demo_seed", "demo": True},
        "asof": asof,
        "quotes": {
            f"{m['ticker']}.SH": {"price": 15.2 + i, "pre_close": 15.0 + i, "change_pct": 1.33, "quote_time": asof, "volume": 2.0e6, "amount": 3.1e7}
            for i, m in enumerate(sample_stocks)
        },
    })
    _jwrite(panel_dir / "focus_levels.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "focus_levels", "trade_date": date, "generated_at": asof, "producer": TOOL_NAME, "demo": True},
        "quote_asof": asof,
        "items": [
            {"code": f"{m['ticker']}.SH", "name": m["name"], "origin": ["watchlist"], "price": 15.2 + i, "price_source": "demo_seed", "key_levels": [], "bar_asof": date}
            for i, m in enumerate(sample_stocks)
        ],
    })
    _jwrite(panel_dir / "alert_todo.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "alert_todo", "trade_date": date, "generated_at": asof, "producer": TOOL_NAME, "demo": True},
        "date": date, "updated_at": asof, "mode": "snapshot", "phase": "CLOSED", "alerts": [], "todos": [],
    })
    _jwrite(panel_dir / "battle_plan.json", {
        "meta": {"schema_version": "1.1.0", "document_type": "battle_plan", "trade_date": date, "generated_at": asof, "producer": TOOL_NAME, "demo": True},
        "plan_date": date, "plan_version": "demo-v1",
        "module_switches": {"entry": False, "exit_stop": True, "exit_profit": True, "alert": True},
        "sign": {"status": "UNSIGNED", "signed_at": None, "signer": "", "note": DEMO_TAG},
        "market_context": {"regime": "DEMO", "summary": DEMO_TAG},
        "operations": [], "watch_levels": [], "buy_plan": [],
    })

    # 5. dashboard.json + ops_status.json
    _jwrite(panel_dir / "dashboard.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "dashboard", "trade_date": date, "generated_at": asof, "producer": TOOL_NAME, "demo": True},
        "engine": {"status": "demo", "mode": "paper", "note": DEMO_TAG},
        "account": {"total_asset": 500000.0, "cash": 500000.0, "market_value": 0.0},
        "positions": [], "orders_today": [], "environment": {"regime": "空", "cap_pct": 30},
        "alerts": [], "risk_locks": [], "executor": {"status": "demo"}, "watchdog": {"ok": True},
    })
    _jwrite(panel_dir / "ops_status.json", {
        "meta": {"schema_version": "1.0.0", "document_type": "ops_status", "trade_date": date, "generated_at": asof, "producer": TOOL_NAME, "demo": True},
        "summary": {"ok": True, "mode": "demo", "note": DEMO_TAG},
        "tasks": [], "daemons": [], "freshness": {},
    })

    # 6. score/latest.json + daxiao/daxiao_latest.json + paper/*
    score_rows = []
    rank_n = 0
    for r in recs[:6]:
        for m in book[r["code"]]:
            rank_n += 1
            sc = round(max(40.0, 92.0 - rank_n * 1.2), 1)
            score_rows.append({
                "code": m["ticker"], "ts_code": f"{m['ticker']}.SH", "name": m["name"],
                "sector": r["name"], "score": sc, "grade": "A" if sc >= 80 else "B",
                "rank": rank_n, "pct": r["pct"],
            })
    _jwrite(data_dir / "panel_v2" / "score" / "latest.json", {
        "meta": {"asof": date, "generated_at": asof, "caliber": "DEMO 演示打分（非私盘实盘公式）", "demo": True, "total": len(score_rows)},
        "rows": score_rows,
    })
    pc_demo_specs = [
        ("B1", 89.2, "S", "白线缩量回踩B1", ["B1", "BRICK"], ["B1×砖型图共振"], 0.61, 11.4, 7.2, "", ""),
        ("B2", 83.6, "A", "标准放量确认B2", ["B2"], ["B1→B2确认链"], 1.88, 46.5, 14.8, dates[-2] if len(dates) >= 2 else date, ""),
        ("BRICK", 86.1, "S", "横盘起跳砖", ["BRICK"], [], 1.35, 38.0, 12.1, "", ""),
    ]
    pc_demo_rows = []
    for idx_i, st in enumerate(sample_stocks[:3]):
        b_st, b_sc, b_gr, proto, act_s, res_t, rv1, kj, brk, cb1, ab2 = pc_demo_specs[idx_i]
        rec_i = recs[idx_i] if idx_i < len(recs) else {"pct": 1.2}
        rulers_d = {}
        for s_k in ("B1", "B2", "B3", "BRICK", "NEEDLE"):
            is_a = s_k in act_s
            sc_k = b_sc if s_k == b_st else (85.2 if is_a else (0.0 if s_k == "B3" else 22.0))
            gr_k = "S" if sc_k >= 85 else ("A" if sc_k >= 75 else "D")
            rulers_d[s_k] = {
                "active": is_a,
                "score": sc_k,
                "grade": gr_k,
                "sub_prototype": proto if s_k == b_st else ("横盘起跳砖" if s_k == "BRICK" else s_k),
                "twins_top3": [{"code6": st["ticker"], "name": st["name"], "anchor_date": date, "sub_prototype": proto, "sim": 0.91}] if is_a else [],
            }
        pc_demo_rows.append({
            "code6": st["ticker"], "ts_code": f"{st['ticker']}.SH", "name": st["name"], "asof": date,
            "close": round(18.5 + idx_i * 6.2, 2), "pct_chg": round(float(rec_i.get("pct", 1.2)), 2),
            "r_vol_1d": rv1, "kdj_j": kj, "brick": brk, "float_mv_yi": round(120.0 + idx_i * 65.0, 1),
            "cap_tier": "中盘(80-300亿)", "best_strategy": b_st, "best_score": b_sc, "best_grade": b_gr,
            "active_strategies": act_s, "resonance_tags": res_t,
            "confirmed_b1_date": cb1, "anchor_b2_date": ab2,
            "brick_sub_style": "横盘起跳砖" if "BRICK" in act_s else "", "dirty_flags": [],
            "dims_5d": {"趋势双线": 86.0, "N型关键位": 84.0, "逐日量能呼吸": 90.0, "K线干净度": 87.0, "无出货瑕疵": 100.0},
            "rulers": rulers_d,
        })
    _jwrite(data_dir / "panel_v2" / "perfect_chart" / "latest.json", {
        "meta": {
            "version": "pc_v5_demo", "trained_on_gpu": "DEMO", "generated_at": asof, "asof": date,
            "elapsed_sec": 0.1, "universe_scored": len(pc_demo_rows), "demo": True,
            "volume_anchor": "V[t]/V[t-1] (zero MA5_VOL)",
            "strategies": ["B1", "B2", "B3", "BRICK", "NEEDLE"],
            "strategy_counts": {
                "B1": {"S": 1, "A": 0, "active": 1}, "B2": {"S": 0, "A": 1, "active": 1},
                "B3": {"S": 0, "A": 0, "active": 0}, "BRICK": {"S": 2, "A": 0, "active": 2},
                "NEEDLE": {"S": 0, "A": 0, "active": 0},
            },
            "resonance_candidates": 2,
        },
        "rows": pc_demo_rows,
    })
    _jwrite(data_dir / "panel_v2" / "daxiao" / "daxiao_latest.json", {
        "schema": 1, "run_date": date, "generated_at": asof, "demo": True, "note": DEMO_TAG,
        "branch1": {"as_of": date, "rows": [], "summary": {"note": DEMO_TAG}},
        "branch2": {"as_of": date, "rows": []},
        "branch3": {"as_of": date, "rows": []},
        "branch4": {"as_of": date, "rows": []},
    })
    paper_dir = data_dir / "panel_v2" / "paper"
    _jwrite(paper_dir / "paper_account.json", {
        "demo": True, "initial_cash": 500000.0, "cash": 500000.0, "positions": {}, "updated_at": asof,
    })
    _jwrite(paper_dir / "paper_trades.json", {"demo": True, "trades": [], "updated_at": asof})

    # 7. news.db（最小生产同构表 + 3 条 DEMO 快讯）
    news_db = data_dir / "news" / "news.db"
    news_db.parent.mkdir(parents=True, exist_ok=True)
    con = _db_open(news_db, [
        """CREATE TABLE news_raw (
             uid TEXT PRIMARY KEY, source TEXT NOT NULL, source_id TEXT NOT NULL,
             source_ts INTEGER, trade_date TEXT NOT NULL DEFAULT '', time_text TEXT NOT NULL DEFAULT '',
             fetched_at TEXT NOT NULL, parse_warn INTEGER NOT NULL DEFAULT 0,
             title TEXT NOT NULL DEFAULT '', content TEXT NOT NULL DEFAULT '',
             url TEXT NOT NULL DEFAULT '', source_level TEXT NOT NULL DEFAULT '',
             source_sort TEXT NOT NULL DEFAULT '', stocks_json TEXT NOT NULL DEFAULT '[]',
             stock_codes TEXT NOT NULL DEFAULT '', stock_names TEXT NOT NULL DEFAULT '',
             raw_json TEXT NOT NULL DEFAULT '{}', first_run_id TEXT)""",
        """CREATE TABLE news_tag (
             uid TEXT PRIMARY KEY, norm_title TEXT, usability TEXT,
             usability_reason TEXT, flags TEXT, rule_version TEXT, tagged_at TEXT)""",
        """CREATE TABLE news_group (
             group_id INTEGER PRIMARY KEY AUTOINCREMENT, group_key TEXT UNIQUE NOT NULL,
             norm_title TEXT, first_uid TEXT, first_source_ts INTEGER,
             member_count INTEGER DEFAULT 0, created_at TEXT)""",
        """CREATE TABLE news_group_member (
             uid TEXT PRIMARY KEY, group_id INTEGER NOT NULL, added_at TEXT)""",
        """CREATE TABLE source_state (
             source TEXT PRIMARY KEY, cursor TEXT, cursor_ts INTEGER, status TEXT,
             status_reason TEXT, consecutive_failures INTEGER DEFAULT 0,
             last_success_at TEXT, last_nonempty_at TEXT, last_error_at TEXT,
             last_error TEXT, last_run_id TEXT, updated_at TEXT)""",
        """CREATE TABLE run_log (
             run_id TEXT NOT NULL, source TEXT NOT NULL, started_at TEXT, finished_at TEXT,
             mode TEXT, status TEXT, pages INTEGER DEFAULT 0, fetched INTEGER DEFAULT 0,
             inserted INTEGER DEFAULT 0, dup INTEGER DEFAULT 0, requests INTEGER DEFAULT 0,
             min_interval_s REAL, oldest_ts INTEGER, newest_ts INTEGER, error TEXT, note TEXT,
             PRIMARY KEY (run_id, source))""",
    ])
    try:
        ts_base = int(os.path.getmtime(panel_dir / "amv_live.json"))
        demo_news = [
            ("demo:1", "cls", "1", ts_base - 600, d8, "14:50", asof, 0,
             "【DEMO】示例行业 01 活跃度持续提升", "演示快讯内容，非真实市场资讯。", "", "B", "1", "[]",
             sample_stocks[0]["ticker"], sample_stocks[0]["name"], "{}", "demo_run"),
            ("demo:2", "em", "2", ts_base - 300, d8, "14:55", asof, 0,
             "【DEMO】示例宽基指数收盘平稳", "演示快讯内容，用于验证消息流与标签展示。", "", "", "2", "[]",
             "", "", "{}", "demo_run"),
        ]
        con.executemany("INSERT INTO news_raw VALUES (" + ",".join("?" * 18) + ")", demo_news)
        con.executemany(
            "INSERT INTO news_tag VALUES (?,?,?,?,?,?,?)",
            [("demo:1", "demo示例行业01", "U2", "demo", "[]", "demo", asof),
             ("demo:2", "demo示例宽基指数", "U3", "demo", "[]", "demo", asof)],
        )
        con.execute(
            "INSERT INTO source_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            ("cls", "1", ts_base, "ok", "demo", 0, asof, asof, None, None, "demo_run", asof),
        )
        con.commit()
    finally:
        con.close()

    # 8. 事件台账 DEMO JSON
    ev_dir = out / "夏天-activity" / "事件台账"
    ev_dir.mkdir(parents=True, exist_ok=True)
    _jwrite(ev_dir / "demo_event.json", {
        "id": "demo_event_01",
        "名称": "示例产业催化事件（DEMO）",
        "主题": "示例行业 01",
        "状态": "发酵中",
        "起始日": dates[0],
        "最近进展日": date,
        "一句话结论": "DEMO 演示事件节点，用于验证事件时间轴渲染。",
        "关联标的": [{"code": sample_stocks[0]["ticker"], "name": sample_stocks[0]["name"], "角色": "示例龙头"}],
        "节点": [
            {"date": dates[0], "类型": "产业", "事实": "示例事件首次出现", "影响": "中性偏多", "来源": "DEMO"},
            {"date": date, "类型": "盘面", "事实": "示例板块热度升温", "影响": "持续跟踪", "来源": "DEMO"},
        ],
    })

    # 9. 估值页 DEMO 数据与 HTML（同时写 peg_latest.json 与完整版 peg_dashboard.html）
    peg_html = out / "夏天-activity" / "工具" / "peg" / "output" / "peg_dashboard.html"
    peg_html.parent.mkdir(parents=True, exist_ok=True)
    _demo_pool = []
    for idx_i, st in enumerate(sample_stocks[:3]):
        _rec = recs[idx_i] if idx_i < len(recs) else {}
        _pe_fwd = round(14.0 + idx_i * 4.5, 2)
        _g_pct = round(26.0 - idx_i * 3.0, 1)
        _peg_val = round(_pe_fwd / _g_pct, 2)
        _demo_pool.append({
            "code": st["ticker"], "name": st["name"], "industry": _rec.get("name", f"示例行业 {idx_i + 1:02d}"),
            "eps_q": round(1.2 + idx_i * 0.3, 2), "np_yoy_pct": _g_pct, "rev_yoy_pct": round(_g_pct * 0.8, 1),
            "roe_pct": round(14.5 + idx_i * 2.0, 1), "revenue": 120.0 + idx_i * 40.0,
            "price": round(18.5 + idx_i * 6.2, 2), "change_pct": round(float(_rec.get("pct", 1.2)), 2),
            "pe_ttm": round(_pe_fwd * 1.15, 2), "pb": round(2.6 + idx_i * 0.4, 2),
            "mcap_yi": round(180.0 + idx_i * 75.0, 1), "turnover_pct": 1.8,
            "eps_cur": 1.5, "eps_next": round(1.5 * (1.0 + _g_pct / 100.0), 2),
            "eps_min": 1.4, "eps_max": 1.7, "cagr_fwd2y_pct": _g_pct, "pe_fwd": _pe_fwd,
            "g_pct": _g_pct, "peg": _peg_val, "analyst_count": 12 + idx_i * 3, "data_ok": True,
            "peg_1y": _peg_val, "peg_cagr": _peg_val, "peg_cons": _peg_val, "rank_spread": 0,
            "peg_consistent": True, "ind_pct": round(18.0 + idx_i * 15.0, 1), "pe3y_pct": round(25.0 + idx_i * 12.0, 1),
            "score_total": round(82.0 - idx_i * 4.0, 1), "score_grade": "A" if idx_i == 0 else "B",
        })
    _demo_peg_data = {
        "generated": {"date": date, "time": "15:00:00", "weekday": "DEMO"},
        "meta": {
            "report_period": f"DEMO 演示数据（{date}）", "report_period_short": "DEMO",
            "report_basis": "3秒体验合成样本；切换到真实模式并点击右上角「刷新数据」即可拉取全市场 120 只实时 PEG 雷达",
            "sources": ["DEMO 演示样本"], "candidate_limit": len(_demo_pool),
            "exclude_financial": True, "excluded": {"st_delisted": 0, "suspended": 0},
            "industry_quota": 4,
            "peg_metrics": {"n_triple": len(_demo_pool), "spearman_1y_cagr": 1.0, "consistent_n": len(_demo_pool)},
            "quantile": {"threshold": 0.9, "n_selected": 1, "n_valid": len(_demo_pool), "quantile": 0.20},
            "neutral": {}, "cache_mode": True, "cache_date": date, "degraded": False,
            "health": {"DEMO 演示": "正常（示例样本）"}, "score": {"ok": True, "asof": date, "n_matched": len(_demo_pool), "n_pool": len(_demo_pool)},
        },
        "pool": _demo_pool, "market": {"idx": [], "width": None},
        "news": [], "notices": [], "klines": {},
        "revision": {"ok": False, "reason": "DEMO 演示模式无历史快照库"},
    }
    _jwrite(peg_html.parent / "peg_latest.json", _demo_peg_data)
    _peg_written = False
    try:
        if str(REPO) not in sys.path:
            sys.path.insert(0, str(REPO))
        from tools.peg import peg_dashboard as _peg_mod  # noqa: PLC0415
        peg_html.write_text(_peg_mod.render_html(_demo_peg_data), encoding="utf-8")
        _peg_written = True
    except Exception:  # noqa: BLE001
        _peg_written = False
    if not _peg_written:
        peg_html.write_text(
            "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><title>估值演示页 (DEMO)</title></head>"
            f"<body><h2>PEG 估值仪表盘 · DEMO</h2><p>{DEMO_TAG}（目标日：{date}）。</p></body></html>\n",
            encoding="utf-8",
        )

    # 10. 0AMV 主线雷达 v3 DEMO + 选股快照 DEMO（社区公开替代公式）
    tools_dir = REPO / "tools"
    if str(tools_dir) not in sys.path:
        sys.path.insert(0, str(tools_dir))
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
    """加载随包唯一口径库 `app/lib/panic_breadth.py`（纯标准库，零公式复制）。"""
    lib_path = REPO / "app" / "lib" / "panic_breadth.py"
    spec = importlib.util.spec_from_file_location("_seed_demo_panic_breadth", lib_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载恐慌广度口径库：{lib_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def write_panic_demo(panel_dir: Path, date: str, rng: random.Random) -> Path:
    """O5 恐慌广度：95 个交易日（30 日热身 + 65 日有效分位，含 3 个极冰点），经唯一口径库打分。"""
    pb = _load_panic_lib()
    cal = _trade_calendar(date, 95)
    ice_indices = {58, 72, 83}
    series: List[Dict[str, Any]] = []
    prev_amt: float | None = None
    for i, d_iso in enumerate(cal):
        d8 = _date8(d_iso)
        prev8 = _date8(cal[i - 1]) if i > 0 else None
        total = 5000
        if i in ice_indices:
            up = rng.randint(280, 460)
            down = total - up
            limit_down = rng.randint(120, 190)
            limit_up = rng.randint(6, 14)
            median_pct = round(rng.uniform(-4.8, -3.5), 4)
            amt = round(1.85e12 + rng.uniform(0.0, 2.5e11), 2)
        elif i == len(cal) - 1:
            up = 2820
            down = total - up
            limit_down = DT_TOTAL
            limit_up = 48
            median_pct = 0.42
            amt = round(1.48e12, 2)
        else:
            up = rng.randint(1550, 3450)
            down = total - up
            limit_down = rng.randint(2, 24)
            limit_up = rng.randint(28, 95)
            median_pct = round((up / total - 0.5) * 6.0 + rng.uniform(-0.4, 0.4), 4)
            amt = round(1.25e12 + rng.uniform(-1.5e11, 3.0e11), 2)
        denom = up + down
        row: Dict[str, Any] = {
            "date": d8,
            "prev_cal": prev8,
            "up": up,
            "down": down,
            "total": total,
            "limit_down": limit_down,
            "limit_up": limit_up,
            "up_pct": round(up / denom * 100.0, 4),
            "limit_down_pct": round(limit_down / denom * 100.0, 4),
            "median_pct": median_pct,
            "n": total,
            "breadth_src": "demo",
            "amount": amt,
            "amount_kind": "actual",
            "amount_prev": prev_amt,
            "amount_ratio": pb.volume_ratio(amt, prev_amt),
            "amount_source": "demo:seed_demo",
        }
        row.update(pb.score_row(series, row))
        series.append(row)
        prev_amt = amt

    out_path = panel_dir / "panic_breadth.json"
    _jwrite(out_path, {
        "_comment": DEMO_TAG,
        "meta": {
            "demo": True,
            "demo_note": DEMO_TAG,
            "schema_version": "1.0.0",
            "document_type": "panic_breadth",
            "window": pb.WINDOW,
            "min_sample": pb.MIN_SAMPLE,
            "count": len(series),
            "last": _date8(date),
            "source": "demo:seed_demo",
        },
        "series": series,
    })
    return out_path


def write_pool(pool_dir: Path, date: str, items: List[Dict[str, Any]]) -> Path:
    """M4 涨停池：文件名严格 hithink_YYYYMMDD_limitup.json，日期无横线。"""
    path = pool_dir / f"hithink_{_date8(date)}_limitup.json"
    _jwrite(path, {
        "_comment": DEMO_TAG,
        "demo": True,
        "date": _date8(date),
        "data": {"data": {"item": items,
                          "pagination": {"total": len(items), "page": 1, "page_size": 50}}},
    })
    return path


# ---------------------------------------------------------------- 两个 MD（示例骨架）
def write_review_md(ws: Path, date: str, items: List[Dict[str, Any]],
                    recs: List[Dict[str, Any]]) -> Path:
    zt = len(items)
    lb2plus = sum(1 for it in items if int(it["continue_day_cnt"]) >= 2)
    height = max((int(it["continue_day_cnt"]) for it in items), default=0)
    p = ws / "夏天-activity" / "每日复盘" / f"日复盘 {date}.md"
    body = f"""# 日复盘 {date}（DEMO 演示样例）

> **{DEMO_TAG}**。这份文件只是给面板「复盘」页撑个骨架，**不含任何真实行情结论**，
> 数字全部来自 `tools/seed_demo.py` 造的合成数据。正式复盘请直接点击面板「选股 / 复盘」页顶部的「✨ AI 复盘 / 提示词」按钮（一键直出或复制最新提示词与契约，唯一契约源：`app/examples/agent_skills/battle-panel/references/daily-review.md`）。

## 一、温度区（演示读数）

- AMV 总量 {TOTAL_AMV:,.0f} 亿，MA10 {TOTAL_AMV * 1.0434:,.2f} 亿，state=空，多转空第 5 天
- 仓位闸门 30%（基准 50%），有多头家数与结构两条压制因子
- 多头家数 28.45%（前一日 30.21%，−1.76pp）
- 涨停 {zt} 家 / 跌停 {DT_TOTAL} 家；两板以上 {lb2plus} 家，最高 {height} 板

## 二、六格（占位说明，不是结论）

| 格 | 名称 | 演示数据里有什么 |
|---|---|---|
| 01 | 重点配置 · 持续吸金 | 4 个板块份额连涨，示例行业 01 最强 |
| 02 | 潜伏观察 · 冷门流入 | 4 个板块钱进价不动、无涨停 |
| 03 | 趋势确认 · 强共振 | 5 个板块价涨 + 钱进 + 有涨停（共 {zt} 家全归得上） |
| 04 | 风险最高 · 共振流出 | 5 个板块价跌 + 钱走 |
| 05 | 分歧提示 · 杠杆背离 | 3 个板块价涨 ≥1% 但份额在掉 |
| 06 | 情绪焦点 · 涨停集中 | {zt} 家涨停，前三板块集中度见面板 |

## 三、板块份额（演示读数）

{chr(10).join(f"- {r['name']}：{r['state']}，当日 {r['pct']:+.2f}%，涨停 {r['limitup']} 家" for r in recs[:6])}
- 其余板块略（见面板「板块」页与六格卡片）

## 四、结论与次日动作（占位）

- 这份是演示骨架，**不写行情判断**。
- 想看真实结构，把 `--out` 目录换成你自己的数据工作区，用 `tools/review_six_build.py` 跑真数据。
"""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    return p


def write_concept_md(ws: Path, date: str) -> Path:
    p = ws / "夏天-activity" / "概念追踪" / "概念与催化总表.md"
    body = f"""# 概念与催化总表

> 最后更新：{date}
> **{DEMO_TAG}**。下表全是占位行，不对应任何真实题材、真实标的，
> 只为让面板「概念」页能渲染出结构和版式。

## 活跃概念（有明确催化 + 盘面响应）

| 概念 | 当前阶段 | 逻辑类型 | 持续性 | 最近更新 | 下一个验证节点 | 核心标的 |
|------|---------|---------|-------|---------|--------------|---------|
| 示例概念甲 | 发酵·待验证 | 产业事实确认（占位） | 结构性（占位） | {date} | 演示占位：看份额能否连正 | 示例个股 001/示例个股 002 |
| 示例概念乙 | 高位分化 | 事件驱动（占位） | 脉冲（占位） | {date} | 演示占位：看涨停能否延续 | 示例个股 010/示例个股 011 |

## 观察池（AMV 口径）

| 方向 | AMV 参照板块（THS） | 多空 | 待验证问题 |
|------|--------------------|------|-----------|
| 示例概念丙 | 示例行业 19 88D019.TI | 多·但份额流出 | 演示占位：价格新高但钱在走，怎么看？ |
| 示例概念丁 | 示例行业 14 88D014.TI | 空 | 演示占位：流出第几天算到位？ |

## 产业链链位映射

| 概念 | 上游 | 本环节 | 下游 |
|------|------|--------|------|
| 示例概念甲 | 示例环节（占位） | 示例环节（占位） | 示例环节（占位） |

## 已归档

| 概念 | 说明 |
|------|------|
| 示例概念戊 | 演示占位：已退潮归档 |
"""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding="utf-8")
    return p


# ---------------------------------------------------------------- 调六格生成器
def run_builder(out: Path, date: str) -> int:
    """调 tools/review_six_build.py（只读我们的演示数据），stdout 原样打印。"""
    data_dir = out / "data"
    panel_dir = data_dir / "panel"
    cmd = [sys.executable, str(BUILDER),
           "--date", date,
           "--data-dir", str(data_dir),
           "--panel-dir", str(panel_dir),
           "--pool-dir", str(data_dir / "pool"),
           "--out-dir", str(panel_dir),
           "--caliber-note", CALIBER]
    print("\n[seed_demo] 调六格生成器：")
    print("  " + " ".join(cmd[1:]))
    print("  --- tools/review_six_build.py 输出 ---")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.returncode != 0:
        if proc.stderr:
            print(proc.stderr.rstrip(), file=sys.stderr)
        print(f"[seed_demo] 六格生成失败（exit={proc.returncode}）；数据已落盘，可修数据后单跑生成器重试",
              file=sys.stderr)
    print("  --- 输出结束 ---")
    return proc.returncode


def stamp_demo_meta(panel_dir: Path, date: str) -> Dict[str, Any] | None:
    """给生成器产物补 meta.demo（生成器本身不知道「这是演示数据」）。只加标记，不改任何数字。"""
    latest = panel_dir / "review_six_cells_latest.json"
    dated = panel_dir / f"review_six_cells_{_date8(date)}.json"
    if not latest.is_file():
        return None
    for path in (dated, latest):
        if not path.is_file():
            continue
        doc = _jread(path)
        meta = doc.setdefault("meta", {})
        meta["demo"] = True
        meta.setdefault("demo_note", DEMO_TAG)
        meta["demo_source"] = {"seed": TOOL_NAME, "synthetic": True,
                               "l2_boards": L2_COUNT, "fake_stocks": L2_COUNT * MEMBERS_PER_SECTOR}
        _jwrite(path, doc)
    return _jread(latest)


def summarize(doc: Dict[str, Any]) -> Tuple[int, str]:
    """打印六格命中概况；返回 (有命中的格数, 一行摘要)。"""
    cells = doc.get("cells") or []
    parts: List[str] = []
    hit = 0
    for c in cells:
        key = c.get("key")
        if key == "limitup_concentration":
            parts.append(f"格6 涨停集中={c.get('total_limitup')}家/HHI={c.get('hhi')}")
            continue
        n = int(c.get("n_matched") or 0)
        if n > 0:
            hit += 1
        parts.append(f"格{c.get('no')} {c.get('short')}={n}")
    return hit, "  ".join(parts)


# ---------------------------------------------------------------- 主流程
def generate(out: Path, date: str, seed: int) -> int:
    out = _guard_target(out)

    # 目录占用检查：只接受「自己生成的」目录（带 marker），否则拒绝覆盖
    if out.exists():
        if not (out / MARKER_NAME).is_file():
            raise SystemExit(f"[seed_demo] 目录已存在且不是演示目录，拒绝覆盖：{out}\n"
                             f"           换一个 --out，或先把该目录挪走")
        shutil.rmtree(out)
    out.mkdir(parents=True)
    # 先落 marker：--clean 与「重复运行可覆盖」都靠它认「这目录是我造的」
    _jwrite(out / MARKER_NAME, _marker_doc(date))

    dates = _trade_calendar(date, HISTORY_DAYS)
    if dates[-1] != date:                        # 目标日本身是周末
        print(f"[seed_demo] 提醒：{date} 不是工作日，演示数据仍按该日为目标日生成")

    rng = random.Random(seed)
    recs = _sector_records()
    shares = _build_shares(dates, recs, rng)
    book = _stock_book(recs)
    items, top_boards = _build_limitup(recs, book)

    data_dir = out / "data"
    panel_dir = data_dir / "panel"
    pool_dir = data_dir / "pool"
    panel_dir.mkdir(parents=True)
    pool_dir.mkdir(parents=True)

    print(f"[seed_demo] 演示工作区：{out}")
    print(f"[seed_demo] 目标日 {date}；交易日序列 {dates[0]} → {dates[-1]}（{len(dates)} 天）")

    n_rows = write_amv_board(data_dir / "amv_board.db", dates, shares, recs, book=book)
    n_members = write_ths_board(data_dir / "ths_board.db", recs, book)
    write_track_pool(data_dir / "track_pool.db", date, items, dates=dates, book=book, rng=rng)
    write_index_daily(data_dir / "ths_index.db", dates, rng)
    write_panel_jsons(panel_dir, date, dates, recs, shares, items, top_boards)
    panic_path = write_panic_demo(panel_dir, date, rng)
    write_full_demo_extras(out, data_dir, panel_dir, date, dates, recs, shares, book, rng)
    pool_path = write_pool(pool_dir, date, items)
    md_review = write_review_md(out, date, items, recs)
    md_concept = write_concept_md(out, date)

    # Σshare 自查（硬约束 6）：容差按浮点误差给，不放宽到 1e-6
    share_sum = sum(shares[date].values())
    print(f"[seed_demo] 生成：sector_daily {n_rows} 行 / board_member {n_members} 条 / "
          f"涨停 {len(items)} 家 / Σshare={share_sum:.12f}")

    rc = run_builder(out, date)
    doc = stamp_demo_meta(panel_dir, date)
    if doc:
        hit, line = summarize(doc)
        print(f"[seed_demo] 六格命中：{line}")
        print(f"[seed_demo] 有命中的格数：{hit}/5"
              + ("" if hit >= 3 else "  ⚠ 命中偏少，演示效果会打折（调 SECTOR_SPEC 的漂移再跑）"))
        print(f"[seed_demo] meta.degraded={doc.get('meta', {}).get('degraded')}"
              f"  demo={doc.get('meta', {}).get('demo')}")
    print("\n[seed_demo] 产物：")
    for p in (panel_dir / f"review_six_cells_{_date8(date)}.json",
              panel_dir / "review_six_cells_latest.json",
              panic_path, pool_path, md_review, md_concept):
        print(f"  {'✓' if p.is_file() else '✗'} {p}")
    return 0 if rc == 0 and doc else 1


def print_install(out: Path) -> None:
    print("\n[seed_demo] 把这个演示工作区当 PANEL_V2_WS 起面板（PowerShell）：")
    print(f'  $env:PANEL_V2_WS = "{out}"')
    print("  cd " + str(REPO))
    print("  python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8811")
    print("  浏览器打开 http://127.0.0.1:8811/v2/  → 「复盘 → 六格」")
    print("  用完还原：Remove-Item Env:PANEL_V2_WS")
    print("  注意：8810 是常驻生产端口，演示务必换个端口（示例 8811），别顶掉生产进程。")
    print(f"  清掉演示数据：python {TOOL_NAME} --clean --out \"{out}\"")


def clean(out: Path) -> int:
    out = _guard_target(out)
    if not out.exists():
        print(f"[seed_demo] 没有可删的演示目录：{out}")
        return 0
    if not (out / MARKER_NAME).is_file():
        raise SystemExit(f"[seed_demo] 拒绝删除：{out} 不是 seed_demo 生成的目录"
                         f"（缺 {MARKER_NAME}），不碰别人的文件")
    n_files = sum(1 for p in out.rglob("*") if p.is_file())
    shutil.rmtree(out)
    print(f"[seed_demo] 已删除演示目录：{out}（{n_files} 个文件）")
    return 0


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="生成一套自洽的演示数据（DEMO，非真实行情）并跑一次复盘六格",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="默认 --out = <临时目录>/panel_demo_ws，绝不默认写生产目录")
    ap.add_argument("--out", default=None, help="演示工作区根目录（默认 <临时目录>/panel_demo_ws）")
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD / YYYYMMDD（默认最近一个工作日）")
    ap.add_argument("--install", action="store_true", help="生成后提示如何把该目录当 PANEL_V2_WS 起面板")
    ap.add_argument("--clean", action="store_true", help="删除 --out 指定的演示目录（须是 seed_demo 生成的）")
    ap.add_argument("--seed", type=int, default=20260101, help="随机种子（同种子=同数据，默认 20260101）")
    args = ap.parse_args(argv)

    out = Path(args.out) if args.out else (Path(tempfile.gettempdir()) / DEFAULT_DIRNAME)
    if not out.is_absolute():
        out = Path.cwd() / out
    out = out.expanduser()

    if args.clean:
        return clean(out)

    date = _norm_date(args.date) if args.date else _default_target()
    rc = generate(out, date, args.seed)
    if args.install:
        print_install(_guard_target(out))
    else:
        print(f"\n[seed_demo] 提示：加 --install 看怎么用这个目录起面板；--clean 清掉演示数据")
    return rc


if __name__ == "__main__":
    sys.exit(main())
