# -*- coding: utf-8 -*-
r"""板块份额日序 + 板块温度 · 同花顺板块成分合成（DATA_CONTRACT §3 的 M2 / M1）。

`build_boards_ths.py` 只建板块骨架（`ths_board.db`：90 个二级行业 + 成分），
六格还要两份东西才跑得起来：份额日序（M2）和板块温度（M1）。本脚本从同花顺成分 + 个股日线
把这两份算出来，**不改 `ths_board.db` 一个字节**。

| 契约 | 路径 | 内容 |
|---|---|---|
| M2 | `{data_dir}/amv_board.db::sector_daily` | 90 个 L2 板块的 share / d1 / d5 / d20（level='L2'） |
| —  | `{data_dir}/amv_board.db::store_meta` | 口径标识（board_source / caliber / engine / pct_caliber …） |
| M1 | `{panel_dir}/sector_temp_latest.json` | L2 板块清单 + 当日涨跌幅 + 多空状态 |

## 口径（唯一源，改动必须同步本节与 store_meta）

1. **板块成交额** `amount = Σ(成分股当日成交额)`，个股成交额取 eltdx 日线 `amount`（元）。
   某成分当日没有 bar（停牌 / 未上市）→ 该股当日不计，停牌成交额本来就是 0，语义正确；
   某板块当日一个成分都没有 bar（极端，正常不会发生）→ 该日不出行，其后的 d1/d5 落 NULL。
2. **份额** `share = amount / Σ(全部 90 个 L2 板块当日 amount)`，同日 Σshare ≈ 1（必校验）。
   分母是「90 个 L2 的合计」而不是「全市场成交额」——契约 §3 就是这么定的；两者差多少写在报告的
   板块覆盖率里（实测 100.00%，差在 0.005% 以内：5581 只有成分的股里 5580 只拿到 bar，
   没成分的那 3 只成交额可以忽略）。
3. **Δ份额** `d1 = share(今) − share(上一交易日)`、`d5 = share(今) − share(5 个交易日前)`、
   `d20` 同理。**全部由同一份 share 序列差分得到**，落库后再回读重算，误差必须 < 1e-9
   （生成器 `review_six_build.py` 也会做同一项硬校验，不一致直接退出）。
4. **板块涨跌幅** `pct = Σ(个股成交额 × 个股当日涨跌幅) / Σ(个股成交额)`——成交额加权合成值。
   **这是合成值，不是官方板块指数，必须当口径代价看**：
   - 同花顺 881xxx 二级行业在通达信行情里**没有对应的板块指数**（eltdx 自己也有一套 881 段，
     那是通达信的划分，与同花顺不是同一个板块），所以「官方板块涨跌幅」这一项根本拿不到；
   - 成交额加权会**偏向当天换手活跃的个股**，**禁止把本字段与同花顺/东财客户端的板块涨幅并列比较**；
   - **实测代价（2026-11-20，90 个板块对生产 `board_flow` 的官方 pct）**：成交额加权平均差
     1.05pp、最大 4.01pp；同一天**等权均值与官方值平均只差 0.0097pp、最大 0.20pp**——
     也就是说同花顺 881 行业指数是**等权**口径（例：白酒 19 只，官方 -3.86%、等权 -3.858%、
     成交额加权 -0.23%，因为茅台当天 +1.75% 且独占 59% 成交额）。本脚本按任务口径用成交额加权，
     所以 pct 与客户端会差 1pp 量级；要贴官方值就把权重换成等权（只改这一行，口径必须同步改掉
     `pct_caliber` 与本段注释，不许两套并存）；
   - 个股涨跌幅 = 收盘 / 昨收 − 1，昨收优先用日线自带的 `last_close_price_milli`（除权日已修正），
     没有才回退到上一根 bar 的收盘价。缺昨收的个股当日不进 pct 的分子分母。
     坑：`count=1` 时服务端不返回 `last_close_price_milli`（实测全为 None），所以取数至少 2 根。
5. **板块自建指数**：以 1000 为基点，逐日按当日 pct 累乘（`idx *= 1 + pct/100`），
   `state = '多' if 指数收盘 > MA10 else '空'`。MA10 取最近 10 个收盘（含当日）；
   不足 10 根用现有根数，不足 3 根不出该板块并记 `_errors`（不拿 0 顶）。
   这条指数只服务于多空状态，**不是拿来报价的指数**，基点/窗口随 `--days` 变化。
6. **`amv` 列写板块成交额（元）**。列名叫 amv 是沿用契约字段名，语义已换成成交额：
   这列只用于展示、不参与判据，所以不另开字段；`store_meta.caliber` 已写明是成交额份额。

## 和 eltdx 那套不能混

`build_boards.py`（eltdx 反推 **128** 个二级）与本脚本（同花顺 **90** 个二级）是两套板块划分，
同一个 881xxx 码在两套里不是同一个板块。切换来源请换干净的 `--data-dir`：
`sector_daily` 按 code 存，混用等于把两套划分拼进一条时间序列，d1 会变成板块定义变化的差。
本脚本写 `store_meta.board_source = ths`，面板靠它判断「这份数据能不能和我们的结论并列看」。

## 不写什么

- 不写 `ths_board.db`（只读成分）；
- 不写 AMV / 分箱 / 资金流 / 概念 / 三级行业——那是别的管线的活；
- 不调用 `review_six_build.py`，生成器由用户自己跑；
- 不需要也不接受任何 API Key（成分已经在 `ths_board.db` 里，行情只走 eltdx）。

## 用法

```powershell
python tools\data_sources\build_sector_daily.py                        # 默认 {WS}/data，近 60 交易日
python tools\data_sources\build_sector_daily.py --dry-run              # 只算不落库，报数
python tools\data_sources\build_sector_daily.py --data-dir D:\d --days 60
python tools\data_sources\build_sector_daily.py --data-dir D:\d --panel-dir D:\d\panel
```

参数：`--data-dir`（默认 `{WS}/data`）、`--panel-dir`（默认 `<data-dir>/panel`）、
`--days`（保留交易日数，默认 60）、`--dry-run`。

耗时（实测 2026-11-20，全量 5584 只 × 60 根）：清单 1.1–1.4s，日线批取 96–116s（网络波动），
合计 99.0 / 105.6 / 118.7s 三次。产出：90 个板块 × 60 天 = 5400 行，最大 |d1 误差| 0，
同日 Σshare − 1 = 0。
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]           # panel-v2
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"

# ---------------------------------------------------------------- 口径常量
LEVEL = "L2"
SW_LEVEL_L2 = 2                  # ths_board.db::board.sw_level = 2 → 二级行业
MA_N = 10                        # 多空状态用的均线根数
MIN_MA_BARS = 3                  # 少于这么多根收盘就不出多空（不拿 0 顶）
INDEX_BASE = 1000.0              # 板块自建指数基点

CALIBER = "成交额份额（同花顺板块成分合成）"
ENGINE = "turnover_share v1（非 AMV）"
PCT_CALIBER = "成分成交额加权合成（非官方板块指数）"
BOARD_SOURCE = "ths"

STOCK_RE = re.compile(r"^\d{6}$")

ERRORS: List[Dict[str, str]] = []

# DDL 与 build_boards.py 逐字一致（形状契约，不许各写一套）
AMV_DDL = (
    """CREATE TABLE IF NOT EXISTS sector_daily (
  date TEXT NOT NULL, level TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL,
  amv REAL NOT NULL, share REAL NOT NULL, rank INTEGER,
  d1 REAL, d5 REAL, d20 REAL,
  PRIMARY KEY (date, level, code))""",
    """CREATE TABLE IF NOT EXISTS store_meta (key TEXT PRIMARY KEY, value TEXT)""",
)


# ---------------------------------------------------------------- 小工具
def _log(msg: str) -> None:
    print(msg, flush=True)


def _err(stage: str, msg: str) -> None:
    ERRORS.append({"stage": stage, "msg": msg})
    print(f"  [err:{stage}] {msg}", flush=True)


def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def _ro_connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _full_code(code6: str) -> str:
    """6 位代码 → eltdx 的 <market><code>。**只在个股不在全A清单里时兜底用**。

    踩过的坑（同 build_boards.py）：北交所现在全在 `92` 号段，按「9 开头=沪市」判会推出
    `sh92xxxx` 取回 0 根 bar。所以先排除 `92` 再按号段判。
    """
    code6 = str(code6).strip()
    if code6.startswith("92"):
        return "bj" + code6
    if code6.startswith(("6", "9", "5")):
        return "sh" + code6
    if code6.startswith(("0", "3", "1", "2")):
        return "sz" + code6
    if code6.startswith(("4", "8")):
        return "bj" + code6
    return "sh" + code6


# ---------------------------------------------------------------- 板块骨架（只读）
def load_boards(db_path: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[str]]]:
    """读 ths_board.db 的 L2（sw_level=2）板块与成分 → ({code: {...}}, {stock: [code]})。

    互斥假设在这里**先自查**：一股落进两个 L2 会让 HHI 重复计数、份额失真，
    所以宁可当场停，把名单打出来，也不带着脏映射往下算。
    """
    con = _ro_connect(db_path)
    try:
        boards: Dict[str, Dict[str, Any]] = {}
        for r in con.execute("select code,name from board where sw_level=? order by code", (SW_LEVEL_L2,)):
            boards[str(r["code"])] = {"name": str(r["name"]), "members": []}
        if not boards:
            return {}, {}
        seen = collections.defaultdict(list)
        for r in con.execute(
                "select bm.board_code as bc, bm.stock as s from board_member bm "
                "join board b on b.code=bm.board_code where b.sw_level=?", (SW_LEVEL_L2,)):
            code, stock = str(r["bc"]), str(r["s"]).strip()
            if code not in boards or not STOCK_RE.match(stock):
                continue
            boards[code]["members"].append(stock)
            seen[stock].append(code)
    finally:
        con.close()

    conflicts = {s: sorted(v) for s, v in seen.items() if len(v) > 1}
    if conflicts:
        sample = "、".join(f"{s}→{','.join(v)}" for s, v in list(conflicts.items())[:5])
        raise SystemExit(
            f"[build_sector_daily] ths_board.db 里 {len(conflicts)} 只股票落在多个 L2（如 {sample}）："
            "板块必须互斥完备，先合并成唯一归属再跑")
    empty = [c for c, v in boards.items() if not v["members"]]
    for c in empty:
        _err("boards", f"L2 {c} {boards[c]['name']} 没有成分股，不进 sector_daily")
        boards.pop(c)
    return boards, dict(seen)


# ---------------------------------------------------------------- 取数
def fetch_daily(codes_members: Sequence[str], days: int) -> Tuple[Dict[str, Dict[str, Tuple[float, Optional[float]]]], Dict[str, Any]]:
    """全A 个股日线 → ({6位代码: {date: (成交额元, 涨跌幅小数|None)}}, 取数统计)。

    全A 清单取 `codes.latest_stock_list()`（category=a_share）；板块成分里若有不在清单内的
    （退市 / 停牌摘牌），用号段规则兜底拼 full_code，拿得到就拿、拿不到就计入缺 bar。
    """
    from eltdx import Client  # 延迟导入：--help 不需要装 eltdx

    t0 = time.time()
    client = Client(timeout=15)
    try:
        rows = client.codes.latest_stock_list()
        full_of: Dict[str, str] = {}
        for r in rows:
            if str(getattr(r, "category", "")) != "a_share":
                continue
            full = str(getattr(r, "full_code", "") or "")
            if full:
                full_of[str(r.code)] = full
        n_all_a = len(full_of)
        _log(f"  · 全A 清单 {n_all_a} 只（{time.time() - t0:.1f}s）")

        want = set(full_of) | set(codes_members)
        extra = sorted(c for c in codes_members if c not in full_of)
        for c in extra:
            full_of[c] = _full_code(c)
        if extra:
            _log(f"  · 成分里有 {len(extra)} 只不在全A清单（如 {', '.join(extra[:5])}），按号段兜底拼代码")

        full_list = [full_of[c] for c in sorted(want)]
        t1 = time.time()
        raw = client.bars.get(full_list, period="day", count=int(days))
        _log(f"  · 日线批取 {len(full_list)} 只 × {days} 根：{time.time() - t1:.1f}s")
    finally:
        try:
            client.close()
        except Exception:                                 # noqa: BLE001
            pass

    code6_of = {full_of[c]: c for c in full_of}
    series: Dict[str, Dict[str, Tuple[float, Optional[float]]]] = {}
    no_bar: List[str] = []
    for full, page in raw.items():
        code6 = code6_of.get(str(full)) or str(full)[2:]
        bars = getattr(page, "bars", None) or ()
        one: Dict[str, Tuple[float, Optional[float]]] = {}
        prev_close: Optional[float] = None
        for b in bars:
            d = str(b.time.date())
            amt = float(getattr(b, "amount", 0.0) or 0.0)
            close = float(getattr(b, "close", 0.0) or 0.0)
            milli = getattr(b, "last_close_price_milli", None)
            base: Optional[float] = None
            if milli:
                base = float(milli) / 1000.0
            elif prev_close:
                base = prev_close
            pct = (close / base - 1.0) if (base and base > 0 and close > 0) else None
            one[d] = (amt, pct)
            if close > 0:
                prev_close = close
        if not one:
            no_bar.append(code6)
            continue
        series[code6] = one
    stats = {"all_a": n_all_a, "asked": len(full_list), "got": len(series),
             "no_bar": len(no_bar), "no_bar_sample": no_bar[:10], "extra": len(extra)}
    return series, stats


# ---------------------------------------------------------------- 计算
def aggregate_boards(boards: Dict[str, Dict[str, Any]],
                     series: Dict[str, Dict[str, Tuple[float, Optional[float]]]],
                     days: int) -> Dict[str, Any]:
    """成分成交额 → 板块成交额 / 份额 / 涨跌幅。返回中间结果，不落库。"""
    amount: Dict[str, Dict[str, float]] = {c: {} for c in boards}
    pnum: Dict[str, Dict[str, float]] = {c: {} for c in boards}   # Σ 成交额 × pct
    pden: Dict[str, Dict[str, float]] = {c: {} for c in boards}   # Σ 成交额（pct 有效者）
    miss: List[str] = []

    for code, info in boards.items():
        a_c, n_c, d_c = amount[code], pnum[code], pden[code]
        for m in info["members"]:
            one = series.get(m)
            if not one:
                miss.append(m)
                continue
            for d, (amt, pct) in one.items():
                a_c[d] = a_c.get(d, 0.0) + amt
                if pct is not None and amt:
                    n_c[d] = n_c.get(d, 0.0) + amt * pct
                    d_c[d] = d_c.get(d, 0.0) + amt

    if miss:
        uniq = sorted(set(miss))
        _err("bars", f"{len(uniq)} 只成分股一根日线都没拿到，未计入任何板块"
                     f"（如 {', '.join(uniq[:8])}{' …' if len(uniq) > 8 else ''}）")

    dates = sorted({d for c in amount for d in amount[c]})
    if len(dates) > days:
        dates = dates[-days:]

    totals: Dict[str, float] = {}
    for d in dates:
        t = sum(amount[c].get(d, 0.0) for c in amount)
        if t <= 0:
            _err("daily", f"{d} 全部 L2 板块成交额合计为 0，该日跳过")
            continue
        totals[d] = t
    dates = [d for d in dates if d in totals]

    share: Dict[Tuple[str, str], float] = {}
    for d in dates:
        for c in amount:
            if d in amount[c]:
                share[(d, c)] = amount[c][d] / totals[d]

    pct: Dict[Tuple[str, str], float] = {}
    for d in dates:
        for c in amount:
            den = pden[c].get(d)
            if den:
                pct[(d, c)] = pnum[c][d] / den * 100.0          # 百分比

    return {"amount": amount, "share": share, "pct": pct, "dates": dates, "totals": totals}


def build_rows(boards: Dict[str, Dict[str, Any]], agg: Dict[str, Any]) -> List[Tuple]:
    """份额序列 → sector_daily 行；d1/d5/d20 全部由 share 序列差分得到。"""
    dates, share, amount = agg["dates"], agg["share"], agg["amount"]
    rows: List[Tuple] = []
    for i, d in enumerate(dates):
        day = [(c, share[(d, c)]) for c in amount if (d, c) in share]
        order = sorted(day, key=lambda kv: (-kv[1], kv[0]))
        rank = {c: n + 1 for n, (c, _s) in enumerate(order)}
        for c, sh in day:
            def _diff(back: int) -> Optional[float]:
                if i - back < 0:
                    return None
                key = (dates[i - back], c)
                if key not in share:
                    return None
                return sh - share[key]
            rows.append((d, LEVEL, c, boards[c]["name"], amount[c][d], sh,
                         rank[c], _diff(1), _diff(5), _diff(20)))
    return rows


def build_states(boards: Dict[str, Dict[str, Any]], agg: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """板块自建指数（1000 基点逐日累乘）→ 收盘 vs MA10 判多空；pct 取目标日。"""
    dates, pct = agg["dates"], agg["pct"]
    if not dates:
        return {}, ["没有任何交易日，sector_temp 无法生成"]
    target = dates[-1]
    out: List[Dict[str, Any]] = []
    problems: List[str] = []
    for c in sorted(boards):
        own = [d for d in dates if (d, c) in pct]
        if not own or own[-1] != target:
            problems.append(f"{c} {boards[c]['name']} 在 {target} 没有成交额/涨跌幅，未进 sector_temp")
            continue
        idx = INDEX_BASE
        closes: List[float] = []
        for d in own:
            idx *= 1.0 + pct[(d, c)] / 100.0
            closes.append(idx)
        tail = closes[-MA_N:]
        if len(tail) < MIN_MA_BARS:
            problems.append(f"{c} {boards[c]['name']} 收盘序列仅 {len(tail)} 根，MA10 不成立")
            continue
        if len(tail) < MA_N:
            problems.append(f"{c} {boards[c]['name']} 收盘仅 {len(tail)} 根，MA10 按现有根数算")
        ma = sum(tail) / len(tail)
        out.append({"code": c, "name": boards[c]["name"], "level": LEVEL, "date": target,
                    "state": "多" if closes[-1] > ma else "空",
                    "pct": round(pct[(target, c)], 4)})
    return ({"date": target, "boards": out} if out else {}), problems


# ---------------------------------------------------------------- 落库
def write_amv_board(path: Path, rows: Sequence[Tuple], meta: Dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path))
    try:
        for ddl in AMV_DDL:
            con.execute(ddl)
        if rows:
            dates = sorted({r[0] for r in rows})
            codes = sorted({r[2] for r in rows})
            con.execute(
                f"delete from sector_daily where level=? and date>=? and date<=?"
                f" and code in ({','.join('?' * len(codes))})",
                [LEVEL, dates[0], dates[-1], *codes])
            con.executemany(
                "insert or replace into sector_daily(date,level,code,name,amv,share,rank,d1,d5,d20)"
                " values(?,?,?,?,?,?,?,?,?,?)", rows)
        con.executemany("insert or replace into store_meta(key,value) values(?,?)",
                        [(k, str(v)) for k, v in meta.items()])
        con.commit()
    finally:
        con.close()


def write_sector_temp(panel_dir: Path, doc: Dict[str, Any]) -> Path:
    panel_dir.mkdir(parents=True, exist_ok=True)
    path = panel_dir / "sector_temp_latest.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def _read_meta(path: Path) -> Dict[str, str]:
    if not path.is_file():
        return {}
    try:
        con = _ro_connect(path)
    except sqlite3.Error:
        return {}
    try:
        return {str(r["key"]): str(r["value"]) for r in con.execute("select key,value from store_meta")}
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def verify_db(path: Path, latest: str) -> Dict[str, Any]:
    """落库回读：d1/d5 与 share 差重算、同日 Σshare、M1/M2 板块对齐。"""
    con = _ro_connect(path)
    try:
        dates = [str(r[0]) for r in con.execute(
            "select distinct date from sector_daily where level=? order by date", (LEVEL,))]
        rows = list(con.execute(
            "select date,code,share,d1,d5,d20 from sector_daily where level=?", (LEVEL,)))
    finally:
        con.close()
    if not dates:
        return {"dates": 0, "rows": 0, "err_d1": None, "err_d5": None, "err_d20": None,
                "sum_share": None, "sum_dev_max": None, "codes_latest": set()}

    by: Dict[str, Dict[str, Dict[str, Optional[float]]]] = collections.defaultdict(dict)
    for r in rows:
        by[str(r["date"])][str(r["code"])] = {"share": float(r["share"]),
                                              "d1": r["d1"], "d5": r["d5"], "d20": r["d20"]}
    worst = {"d1": 0.0, "d5": 0.0, "d20": 0.0}
    for i, d in enumerate(dates):
        for back, col in ((1, "d1"), (5, "d5"), (20, "d20")):
            if i - back < 0:
                continue
            prev = by[dates[i - back]]
            for code, row in by[d].items():
                if row[col] is None or code not in prev:
                    continue
                worst[col] = max(worst[col], abs((row["share"] - prev[code]["share"]) - float(row[col])))
    sums = {d: sum(v["share"] for v in by[d].values()) for d in dates}
    return {
        "dates": len(dates), "rows": len(rows),
        "err_d1": worst["d1"], "err_d5": worst["d5"], "err_d20": worst["d20"],
        "sum_share": sums.get(latest), "sum_dev_max": max(abs(s - 1.0) for s in sums.values()),
        "codes_latest": set(by.get(latest) or {}),
    }


# ---------------------------------------------------------------- 主流程
def _report(elapsed: float, hard_fail: bool) -> int:
    _log("")
    if ERRORS:
        _log(f"== _errors（{len(ERRORS)} 条）==")
        for item in ERRORS[:40]:
            _log(f"  - [{item['stage']}] {item['msg']}")
        if len(ERRORS) > 40:
            _log(f"  … 其余 {len(ERRORS) - 40} 条同上")
    else:
        _log("  _errors: 0 条")
    _log(f"  耗时           : {elapsed:.1f}s")
    return 1 if hard_fail else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="build_sector_daily.py",
        description="板块份额日序 + 多空温度（同花顺板块成分合成）：写 amv_board.db::sector_daily "
                    "与 panel/sector_temp_latest.json，不动 ths_board.db。",
    )
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT),
                    help="数据目录（读 ths_board.db，写 amv_board.db），默认 {WS}/data")
    ap.add_argument("--panel-dir", default=None,
                    help="sector_temp_latest.json 落盘目录，默认 <data-dir>/panel")
    ap.add_argument("--days", type=int, default=60, help="保留交易日数，默认 60")
    ap.add_argument("--dry-run", action="store_true", help="只取数算数、报数，不落库不落盘")
    args = ap.parse_args(argv)

    if args.days < 1:
        _log("[build_sector_daily] --days 必须 ≥ 1")
        return 2

    t_start = time.time()
    ERRORS.clear()                      # 同进程内重复调用（测试/回填）时不能累计上一轮的错
    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else data_dir / "panel"
    ths_db = data_dir / "ths_board.db"
    amv_db = data_dir / "amv_board.db"

    _log(f"[build_sector_daily] data-dir={data_dir}")
    _log(f"[build_sector_daily] panel-dir={panel_dir} days={args.days} dry-run={args.dry_run}")

    if not ths_db.is_file():
        _err("source", f"缺源：{ths_db}（先跑 build_boards_ths.py 建板块骨架）")
        return _report(time.time() - t_start, hard_fail=True)

    _log("[1/5] 板块骨架（只读）")
    boards, _stock_map = load_boards(ths_db)
    if not boards:
        _err("source", f"{ths_db} 里没有 sw_level=2 的板块")
        return _report(time.time() - t_start, hard_fail=True)
    members = sorted({m for b in boards.values() for m in b["members"]})
    _log(f"  · L2 板块 {len(boards)} 个，成分 {len(members)} 只（一股只归一个板块，已自查）")

    _log("[2/5] 个股日线")
    try:
        series, fstats = fetch_daily(members, args.days)
    except Exception as exc:                              # noqa: BLE001 - 通道不通就停，不落半成品
        _err("bars", f"取日线失败：{type(exc).__name__}: {exc}（行情通道不可用，停止）")
        return _report(time.time() - t_start, hard_fail=True)
    if not series:
        _err("bars", "一根日线都没拿到：行情通道不可用，停止（不落半成品）")
        return _report(time.time() - t_start, hard_fail=True)
    _log(f"  · 拿到 {fstats['got']}/{fstats['asked']} 只，空 {fstats['no_bar']}"
         + (f"（如 {', '.join(fstats['no_bar_sample'][:5])}）" if fstats["no_bar"] else ""))

    _log("[3/5] 份额序列 / 板块涨跌幅 / 多空")
    agg = aggregate_boards(boards, series, args.days)
    dates = agg["dates"]
    if not dates:
        _err("daily", "sector_daily 没算出任何行")
        return _report(time.time() - t_start, hard_fail=True)
    latest = dates[-1]
    rows = build_rows(boards, agg)
    _log(f"  · sector_daily {len(rows)} 行 / {len(dates)} 天（{dates[0]} … {latest}）")

    temp_doc, problems = build_states(boards, agg)
    for p in problems:
        _err("temp", p)
    if not temp_doc:
        _err("temp", "sector_temp 一个板块都没生成")
        return _report(time.time() - t_start, hard_fail=True)
    up = sum(1 for b in temp_doc["boards"] if b["state"] == "多")
    _log(f"  · sector_temp：{len(temp_doc['boards'])} 个 L2，多 {up} / 空 {len(temp_doc['boards']) - up}")

    # 板块覆盖率：Σ板块成交额 / Σ全A成交额（只报数，不改口径）
    cover = None
    try:
        day_total_a = sum(v.get(latest, (0.0, None))[0] for v in series.values())
        if day_total_a > 0:
            cover = agg["totals"][latest] / day_total_a
    except Exception:                                     # noqa: BLE001
        cover = None

    _log("[4/5] 落库")
    old_meta = _read_meta(amv_db)
    init_date = old_meta.get("init_date") if old_meta.get("board_source") == BOARD_SOURCE else ""
    if not init_date:
        init_date = old_meta.get("init_date") or _now_iso()[:10]
    meta = {
        "board_source": BOARD_SOURCE,
        "caliber": CALIBER,
        "engine": ENGINE,
        "pct_caliber": PCT_CALIBER,
        "latest_date": latest,
        "init_date": init_date,
        "l2_boards": str(len(boards)),
        "first_date": dates[0],
        "days": str(len(dates)),
        "source": f"ths_board.db L2 成分 × eltdx 个股日线（{fstats['got']} 只）",
        "generator": "tools/data_sources/build_sector_daily.py",
        "built_at": _now_iso(),
    }
    if args.dry_run:
        _log(f"  · dry-run：不写 {amv_db.name}、不写 {panel_dir / 'sector_temp_latest.json'}")
        _log(f"  · dry-run：回读校验跳过（内存口径：Σshare = "
             f"{sum(agg['share'][(latest, c)] for c in boards if (latest, c) in agg['share']):.12f}）")
        v = {"dates": len(dates), "rows": len(rows), "err_d1": None, "err_d5": None,
             "err_d20": None,
             "sum_share": sum(agg["share"][(latest, c)] for c in boards if (latest, c) in agg["share"]),
             "sum_dev_max": None, "codes_latest": {c for c in boards if (latest, c) in agg["share"]}}
    else:
        write_amv_board(amv_db, rows, meta)
        write_sector_temp(panel_dir, temp_doc)
        _log(f"  · 已写 {amv_db.name}（sector_daily + store_meta）与 {panel_dir / 'sector_temp_latest.json'}")
        v = verify_db(amv_db, latest)
        _log(f"  · 落库回读：最大 |d1 误差| = {v['err_d1']:.3e}，|d5| = {v['err_d5']:.3e}，"
             f"|d20| = {v['err_d20']:.3e}")
        if v["err_d1"] >= 1e-9 or v["err_d5"] >= 1e-9:
            _err("verify", f"d1/d5 与 share 差重算不一致（{v['err_d1']:.3e}/{v['err_d5']:.3e} ≥ 1e-9）")
        if v["sum_dev_max"] is not None and v["sum_dev_max"] >= 1e-9:
            _err("verify", f"同日 Σshare 偏离 1 超过 1e-9（最大 {v['sum_dev_max']:.3e}）")
        miss_in_m2 = sorted({b["code"] for b in temp_doc["boards"]} - v["codes_latest"])
        if miss_in_m2:
            _err("verify", f"M1 有 {len(miss_in_m2)} 个板块在 M2 当日无行：{', '.join(miss_in_m2[:5])}")

    tags = sorted({r[3] for r in rows})
    _log("[5/5] 汇总")
    _log(f"  L2 板块        : {len(boards)}（成分 {len(members)} 只，拿数 {fstats['got']} 只）")
    _log(f"  sector_daily   : {v['rows']} 行 / {v['dates']} 天（{dates[0]} … {latest}）")
    _log(f"  Σshare(当日)   : {v['sum_share']:.12f}"
         + (f"（全窗口最大偏差 {v['sum_dev_max']:.3e}）" if v["sum_dev_max"] is not None else ""))
    _log(f"  最大 |d1 误差| : {'（dry-run 未回读）' if v['err_d1'] is None else format(v['err_d1'], '.3e')}")
    _log(f"  sector_temp    : {len(temp_doc['boards'])} 个 L2，多 {up} / 空 {len(temp_doc['boards']) - up}")
    if cover is not None:
        _log(f"  板块覆盖率     : Σ板块成交额 / Σ全A成交额 = {cover * 100:.2f}%")
    top = sorted(((agg["share"][(latest, c)], c) for c in boards if (latest, c) in agg["share"]),
                 reverse=True)[:5]
    _log("  份额前 5       : " + "、".join(
        f"{boards[c]['name']} {s * 100:.2f}%" for s, c in top) + f"（{latest}）")
    _log(f"  板块来源       : {BOARD_SOURCE}（{len(boards)} 个二级，与 eltdx 128 个划分不同，历史库不要混用）")
    if len(tags) != len(boards):
        _err("daily", f"名字去重后 {len(tags)} ≠ 板块 {len(boards)}（有重名板块？展示会分不清）")
    return _report(time.time() - t_start, hard_fail=False)


if __name__ == "__main__":
    sys.exit(main())
