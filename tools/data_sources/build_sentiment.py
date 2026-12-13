# -*- coding: utf-8 -*-
"""涨停池 / 情绪读数 / 两市成交额 · 六格供数适配器（源：eltdx 通达信）。

产出四份（形状对齐 `docs/DATA_CONTRACT.md` §3）：

| 契约 | 路径 | 内容 |
|---|---|---|
| M4 | `{pool_dir}/hithink_{YYYYMMDD}_limitup.json` | 逐股涨停名单 + 连板数 |
| M3 | `{panel_dir}/sector_ladder_{YYYYMMDD}.json` | 当日涨停总家数（== M4 的 total） |
| M6 | `{data_dir}/track_pool.db::sentiment` | 涨跌停家数 / 2板+ / 高度 / 涨跌家数 / 阶段 |
| O4 | `{data_dir}/ths_index.db::index_daily` | 沪 000001.SH + 深 399001.SZ 近 N 日（turnover 单位元） |

## 两个源，各管一段（不是同一个数，别互相顶替）

1. **逐股名单（M3/M4）来自 `helpers.limit_ladder()`** —— 收盘仍在封板（`limit_status='sealed'`）
   的逐股梯队，带 `ladder_level`（连板数，含今日）。这是唯一能给出「哪只票、几连板」的口子。
2. **涨跌停家数（M6）来自 `helpers.market_stat()`** —— 880005 统计指数的读数，含全市场（含 ST、
   含未进梯队的票）。跌停家数只有这个口子有，梯队只管涨停。

所以两个数**允许不相等**：M3 只要求等于 M4（同源交叉校验），M6 的 `zt_total` 是另一路统计口径。
实测 2026-11-20：梯队 29 家、统计 30 家，差 1 家来自下面这条已知偏差。

## 已知偏差（实测，不是推测）

`limit_ladder` 自己算涨停价，对 ST 股一律按 5% 算。当日 ST 股实际按 10% 涨的有两只
（`000838 *ST发展` 2 板、`600340 *ST华幸` 首板），超出它算出的涨停价 → 被漏掉；
反过来 `300044 *ST赛为` 当日恰好 +4.98%（真的 5% 封板）进了梯队，而 hithink 池没收它。
两家口径各偏一边，不互相顶替，也不做「补一只删一只」的手工配平——那种配平就是编数据。
`zt_pure`（剔 ST）同样因此留 NULL：ST 涨停家数在这套源里点不准，宁可空。

## 用法

```powershell
python tools\\data_sources\\build_sentiment.py                       # 最新交易日，写默认目录
python tools\\data_sources\\build_sentiment.py --dry-run             # 只算不写
python tools\\data_sources\\build_sentiment.py --date 2026-11-20 --days 60
python tools\\data_sources\\build_sentiment.py --data-dir D:\\d --panel-dir D:\\d\\panel --pool-dir D:\\d\\pool
```

耗时：`limit_ladder` 要遍历全市场算涨停价与梯队，实测 95–120 秒；其余（清单 1s、统计 0.02s、
两条指数 60 根 0.02s）可忽略。`--dry-run` 也一样要跑这一趟才能算数。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]          # panel-v2
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parent.parent
DATA_DIR = Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_DATA_DIR") else (WS / "data")
PANEL_DIR = DATA_DIR / "panel"
POOL_DIR = WS / "夏天-activity" / "工具" / "xiaoshi_cache"

#: 契约码 → eltdx glob 码。eltdx 不认 `000001.SH` 这种后缀写法（实测 ProtocolError）。
INDEX_CODES: Tuple[Tuple[str, str], ...] = (("000001.SH", "sh000001"), ("399001.SZ", "sz399001"))
DEFAULT_DAYS = 60
MAX_DAYS = 800                                      # eltdx 单次 K 线上限


# ---------------------------------------------------------------- 基础 IO
def _norm_date(raw: Optional[str]) -> str:
    """'2026-11-02' / '20261102' → '2026-11-02'。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        raise SystemExit(f"[build_sentiment] 日期格式不认识：{raw!r}（要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _date8(day: str) -> str:
    return day.replace("-", "")


def _write_json_atomic(path: Path, doc: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _open_db(path: Path) -> sqlite3.Connection:
    """建库连接（WAL：面板与本脚本可并发读）。路径不存在就连目录一起建。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(path), timeout=15.0)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


SENTIMENT_DDL = """
CREATE TABLE IF NOT EXISTS sentiment (
    trade_date   TEXT NOT NULL,        -- YYYYMMDD
    ts           TEXT NOT NULL,        -- 'close'（本脚本只写收盘档）
    zt_total     REAL,                 -- 涨停家数（880005 全口径，含 ST）
    zt_ever      REAL,                 -- 曾涨停（含炸板）；本源无源时为 NULL
    dt_total     REAL,                 -- 跌停家数（同上）
    zt_pure      REAL,                 -- 剔 ST 涨停：本源点不准，恒 NULL
    dt_pure      REAL,                 -- 剔 ST 跌停：同上
    lb2plus      REAL,                 -- 2 板及以上家数（涨停池逐股统计）
    height       REAL,                 -- 市场高度 = 最大连板数（涨停池逐股统计）
    up_cnt       REAL,                 -- 上涨家数
    down_cnt     REAL,                 -- 下跌家数
    reseal_rate  REAL,                 -- 封板率（无源时 NULL）
    stage        TEXT,                 -- 情绪阶段（粗分档，规则见 judge_stage）
    stage_note   TEXT,                 -- 判定依据
    promotion_2b REAL,                 -- 1进2 晋级率（%）
    promotion_3b REAL,                 -- 2进3 晋级率（%）
    promotion_4b REAL,                 -- 3进4 晋级率（%）
    promotion_5b REAL,                 -- 4进5 晋级率（%）
    premium      REAL,                 -- 昨涨停溢价：本脚本无源，恒 NULL
    PRIMARY KEY (trade_date, ts)
);
"""

_SENTIMENT_EXTRA_COLS: Tuple[Tuple[str, str], ...] = (
    ("zt_ever", "REAL"),
    ("reseal_rate", "REAL"),
    ("promotion_2b", "REAL"),
    ("promotion_3b", "REAL"),
    ("promotion_4b", "REAL"),
    ("promotion_5b", "REAL"),
)

INDEX_DDL = """
CREATE TABLE IF NOT EXISTS index_daily (
    date      TEXT NOT NULL,           -- YYYYMMDD
    code      TEXT NOT NULL,           -- 000001.SH / 399001.SZ
    o REAL, h REAL, l REAL, c REAL,
    volume    REAL,                    -- 成交量（股，口径见 _index_rows 注释）
    turnover  REAL,                    -- 成交额（元）
    source    TEXT NOT NULL,
    filled_at TEXT,
    PRIMARY KEY (date, code)
);
CREATE INDEX IF NOT EXISTS idx_idx_code ON index_daily(code, date);
"""


# ---------------------------------------------------------------- 取数（eltdx）
def _stat_scale(total_count: float, ref_count: int) -> int:
    """880005 统计口径把「家」按 0.1 家存（实测 total_count=55800，A 股清单 5584 家 → 10 倍）。

    用清单家数反推除数、不写死 10：上游哪天修了这个换算，这里自动跟上，不会把 30 写成 300。
    """
    if not total_count or not ref_count:
        raise SystemExit(f"[build_sentiment] 无法判定统计家数倍数（total_count={total_count} / 清单 {ref_count}）")
    ratio = float(total_count) / float(ref_count)
    div = int(round(ratio))
    if div not in (1, 10, 100):
        raise SystemExit(
            f"[build_sentiment] 880005 家数倍数异常：total_count={total_count} / 清单 {ref_count} = {ratio:.3f}，"
            "拒绝猜倍数")
    return div


def _stat_counts(stat: Any, div: int) -> Dict[str, Optional[int]]:
    """统计口径 → 人读家数（已除倍数）。"""
    def n(v):
        return None if v is None else int(round(float(v) / div))

    return {
        "zt_total": n(getattr(stat, "limit_up_count", None)),
        "dt_total": n(getattr(stat, "limit_down_count", None)),
        "up_cnt": n(getattr(stat, "up_count", None)),
        "down_cnt": n(getattr(stat, "down_count", None)),
        "total_cnt": n(getattr(stat, "total_count", None)),
        "neutral_cnt": n(getattr(stat, "neutral_count", None)),
        "suspended_cnt": n(getattr(stat, "suspended_count", None)),
        "amount": getattr(stat, "total_amount", None),      # 元，不参与倍数换算
    }


def _pool_items(ladder: Any, names: Dict[str, str]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """梯队行 → 契约 item[]（ticker / continue_day_cnt / name）。

    连板数取 `ladder_level`（eltdx 定义为「含今日的连板天数」，与 hithink 的 continue_day_cnt 同义；
    实测 29 行全部满足 ladder_level == limit_up_streak_days + 1）。取不到就报错，绝不填 1 顶替。
    """
    rows = []
    dropped = 0
    for r in getattr(ladder, "rows", ()) or ():
        status = getattr(r, "limit_status", None)
        if status not in (None, "sealed"):
            dropped += 1          # include_touched=False 时理论上没有；出现即丢弃，不进池
            continue
        code = str(getattr(r, "code", "") or "").strip()
        if not re.fullmatch(r"\d{6}", code):
            raise SystemExit(f"[build_sentiment] 梯队给的行代码不是 6 位：{code!r}，无法对契约 ticker")
        cnt = getattr(r, "ladder_level", None)
        if not cnt:
            streak = getattr(r, "limit_up_streak_days", None)
            cnt = (int(streak) + 1) if streak is not None else None
        if not cnt or int(cnt) < 1:
            raise SystemExit(
                f"[build_sentiment] {code} 连板数取不到（ladder_level={getattr(r, 'ladder_level', None)!r}、"
                f"limit_up_streak_days={getattr(r, 'limit_up_streak_days', None)!r}）：不填 1 顶替，先查源")
        rows.append({
            "ticker": code,
            "name": names.get(code) or "",
            "continue_day_cnt": int(cnt),
            "limit_board_text": getattr(r, "limit_board_text", None),
        })
    rows.sort(key=lambda x: (-x["continue_day_cnt"], x["ticker"]))
    return rows, {"dropped_not_sealed": dropped}


def _pool_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """池内统计：首板 / 2板+ / 高度 / 连板分布。"""
    dist: Dict[int, int] = {}
    for it in items:
        dist[it["continue_day_cnt"]] = dist.get(it["continue_day_cnt"], 0) + 1
    first = sum(n for k, n in dist.items() if k == 1)
    lb2plus = sum(n for k, n in dist.items() if k >= 2)
    height = max(dist) if dist else None
    return {"total": len(items), "first_board": first, "lb2plus": lb2plus, "height": height,
            "dist": {str(k): dist[k] for k in sorted(dist)}}


def _index_rows(client: Any, code: str, eltdx_code: str, days: int, target8: str
                ) -> List[Dict[str, Any]]:
    """指数日线 → index_daily 行。

    单位：`turnover = bar.amount`（元，实测 000001.SH 2026-11-20 = 702,573,838,336，与生产 ths 口径
    702,573,850,000 相差 0.000002%）；`volume` 用 `bar.volume_wire_value * 100`（股）——
    指数 bar 的 wire 值按「万手」缩放，×100 才是股，该换算法与生产库逐位对得上（499.71 亿股 vs
    499.71 亿股）。个股 bar 不是这个缩放，别照抄。
    """
    series = client.bars.get(eltdx_code, period="day", count=days)
    bars = [b for b in (series.bars or ()) if b.time.strftime("%Y%m%d") <= target8][-days:]
    if not bars:
        raise SystemExit(f"[build_sentiment] {code} 没有 ≤{target8} 的日线")
    last = bars[-1].time.strftime("%Y%m%d")
    if last != target8:
        raise SystemExit(
            f"[build_sentiment] {code} 指数日线最后一根={last} ≠ 目标日 {target8}"
            "（目标日不是交易日，或源还没更新到该日；不拿旧值顶替）")
    out = []
    for b in bars:
        o, h, l, c = float(b.open), float(b.high), float(b.low), float(b.close)
        amt = None if b.amount is None else float(b.amount)
        if min(o, h, l, c) <= 0 or amt is None or amt <= 0:
            raise SystemExit(f"[build_sentiment] {code} {b.time.date()} 行情异常（o={o} h={h} l={l} c={c} amount={amt}）")
        out.append({
            "date": b.time.strftime("%Y%m%d"), "code": code,
            "o": o, "h": h, "l": l, "c": c,
            "volume": (float(b.volume_wire_value) * 100.0) if b.volume_wire_value is not None else None,
            "turnover": amt,
        })
    return out


# ---------------------------------------------------------------- 情绪阶段
def judge_stage(zt: Optional[int], dt: Optional[int], height: Optional[int],
                lb2plus: Optional[int]) -> Tuple[str, str]:
    """情绪阶段粗分档（项目内的完整版在 `夏天-activity/工具/sentiment_snap.py::judge_stage`）。

    这里只用当日涨跌停家数 + 连板高度，**去掉**了完整版里依赖前一日快照（骤降 / 断板）、
    炸板率、涨跌比的分支——本适配器没有那些源，不拿缺的数据凑判定。分支顺序照完整版：
    退潮 → 冰点（跌停潮）→ 高潮 → 分歧 → 发酵 → 启动 → 冰点兜底。
    """
    zt = int(zt or 0)
    dt = int(dt or 0)
    h = int(height or 0)
    lb2 = int(lb2plus or 0)

    if dt >= 15 and zt < 50:
        return "退潮", f"跌停 {dt} ≥15 且涨停仅 {zt}（跌停潮）"
    if dt >= 20 and zt < dt:
        return "冰点", f"跌停 {dt} ≥20 且涨停 {zt} <跌停（恐慌出清）"
    if zt >= 80 and h >= 6:
        return "高潮", f"涨停 {zt} ≥80 且高度 {h} 板"
    if zt >= 100 and h >= 5:
        return "高潮", f"涨停 {zt} ≥100 且高度 {h} 板（普涨首板潮；涨跌比源缺失，按涨停/高度判）"
    if zt >= 60 and h <= 4 and lb2 <= 5:
        return "分歧", f"涨停 {zt} 但高度仅 {h} 板且 2板以上仅 {lb2} 家（无量无梯队）"
    if zt >= 45 and h >= 4:
        return "发酵", f"涨停 {zt} + 高度 {h} 板（主线扩散）"
    if zt >= 25 and h >= 3:
        return "启动", f"涨停 {zt} + 高度 {h} 板（冰点回升）"
    if zt < 25 or (zt < 40 and h <= 2):
        return "冰点", f"涨停 {zt} <25 或 涨停<40 且高度 {h} ≤2（无主线）"
    return "冰点", f"未命中其余阶段（涨停 {zt}/高度 {h}）——兜底"


# ---------------------------------------------------------------- 落盘
def write_pool_json(path: Path, date8: str, items: List[Dict[str, Any]],
                    meta: Dict[str, Any]) -> None:
    doc = {
        "date": date8,
        "data": {
            "data": {
                "item": items,
                "pagination": {"total": len(items), "pages": 1, "size": len(items), "page": 1},
            }
        },
        "meta": meta,
    }
    _write_json_atomic(path, doc)


def write_ladder_json(path: Path, date: str, total: int, dist: Dict[str, int],
                      meta: Dict[str, Any]) -> Dict[str, Any]:
    """写 M3。

    同名文件若已是同一交易日（例如板块维度由 build_boards.py 写进了 `boards`），**保留对方字段**
    再覆盖本脚本口径的字段：谁后跑都不会把另一个人的数据抹掉。跨交易日则整份重写。
    """
    doc: Dict[str, Any] = {
        "date": _date8(date),
        "trade_date": date,
        "limitup_total": total,
        "limitup_by_cnt": dist,
        "generated_at": meta.get("generated_at"),
        "source": "eltdx helpers.limit_ladder（当日收盘封板 sealed）",
        "caliber": "涨停=收盘仍封板；连板数=eltdx ladder_level（含今日）；全市场口径，不含板块归属",
        "meta": meta,
    }
    base: Dict[str, Any] = {}
    if path.is_file():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            old = {}
        if str(old.get("trade_date") or "").replace("-", "") == _date8(date):
            base = old
    kept = sorted(k for k in base if k not in doc)
    if kept:
        doc["meta"] = dict(doc["meta"], preserved_keys=kept)
    merged = dict(base)
    merged.update(doc)
    merged.setdefault("boards", [])     # 板块维度不由本脚本供；留空数组让消费端形状稳定
    _write_json_atomic(path, merged)
    return merged


def ensure_sentiment_schema(con: sqlite3.Connection) -> None:
    """建表并幂等补齐 emotion 插件必需的 6 列，兼容老库原地升级。"""
    con.executescript(SENTIMENT_DDL)
    existing = {r[1] for r in con.execute("PRAGMA table_info(sentiment)")}
    for col, col_type in _SENTIMENT_EXTRA_COLS:
        if col not in existing:
            con.execute(f"ALTER TABLE sentiment ADD COLUMN {col} {col_type}")


def write_sentiment(db: Path, row: Dict[str, Any]) -> None:
    con = _open_db(db)
    try:
        ensure_sentiment_schema(con)
        full_row = {
            "zt_ever": None, "reseal_rate": None,
            "promotion_2b": None, "promotion_3b": None,
            "promotion_4b": None, "promotion_5b": None,
        }
        full_row.update(row)
        con.execute(
            """INSERT INTO sentiment (trade_date, ts, zt_total, zt_ever, dt_total, zt_pure, dt_pure,
                                      lb2plus, height, up_cnt, down_cnt, reseal_rate,
                                      stage, stage_note,
                                      promotion_2b, promotion_3b, promotion_4b, promotion_5b, premium)
               VALUES (:trade_date, :ts, :zt_total, :zt_ever, :dt_total, :zt_pure, :dt_pure,
                       :lb2plus, :height, :up_cnt, :down_cnt, :reseal_rate,
                       :stage, :stage_note,
                       :promotion_2b, :promotion_3b, :promotion_4b, :promotion_5b, :premium)
               ON CONFLICT(trade_date, ts) DO UPDATE SET
                 zt_total=excluded.zt_total, zt_ever=COALESCE(excluded.zt_ever, sentiment.zt_ever),
                 dt_total=excluded.dt_total,
                 zt_pure=excluded.zt_pure, dt_pure=excluded.dt_pure,
                 lb2plus=excluded.lb2plus, height=excluded.height,
                 up_cnt=excluded.up_cnt, down_cnt=excluded.down_cnt,
                 reseal_rate=COALESCE(excluded.reseal_rate, sentiment.reseal_rate),
                 stage=excluded.stage, stage_note=excluded.stage_note,
                 promotion_2b=COALESCE(excluded.promotion_2b, sentiment.promotion_2b),
                 promotion_3b=COALESCE(excluded.promotion_3b, sentiment.promotion_3b),
                 promotion_4b=COALESCE(excluded.promotion_4b, sentiment.promotion_4b),
                 promotion_5b=COALESCE(excluded.promotion_5b, sentiment.promotion_5b),
                 premium=excluded.premium""",
            full_row)
        con.commit()
    finally:
        con.close()


def write_index(db: Path, rows: List[Dict[str, Any]], filled_at: str) -> int:
    con = _open_db(db)
    try:
        con.executescript(INDEX_DDL)
        con.executemany(
            """INSERT INTO index_daily (date, code, o, h, l, c, volume, turnover, source, filled_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(date, code) DO UPDATE SET
                 o=excluded.o, h=excluded.h, l=excluded.l, c=excluded.c,
                 volume=excluded.volume, turnover=excluded.turnover,
                 source=excluded.source, filled_at=excluded.filled_at""",
            [(r["date"], r["code"], r["o"], r["h"], r["l"], r["c"], r["volume"],
              r["turnover"], "eltdx", filled_at) for r in rows])
        con.commit()
    finally:
        con.close()
    return len(rows)


# ---------------------------------------------------------------- 主流程
def main(argv=None) -> int:
    global DATA_DIR, PANEL_DIR, POOL_DIR
    ap = argparse.ArgumentParser(description="涨停池 + 情绪 + 两市成交额（六格供数，eltdx 源）")
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD / YYYYMMDD，默认取涨停梯队的当日")
    ap.add_argument("--data-dir", default=None, help="库目录（track_pool.db / ths_index.db 落这里）")
    ap.add_argument("--panel-dir", default=None, help="面板产物目录（sector_ladder_*.json 落这里）")
    ap.add_argument("--pool-dir", default=None, help="涨停池目录（hithink_*_limitup.json 落这里）")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS, help=f"指数回补天数（默认 {DEFAULT_DAYS}，上限 {MAX_DAYS}）")
    ap.add_argument("--dry-run", action="store_true", help="只算并打印，不写任何文件")
    args = ap.parse_args(argv)

    if args.data_dir:
        DATA_DIR = Path(args.data_dir)
    if args.panel_dir:
        PANEL_DIR = Path(args.panel_dir)
    if args.pool_dir:
        POOL_DIR = Path(args.pool_dir)
    if not 1 <= args.days <= MAX_DAYS:
        raise SystemExit(f"[build_sentiment] --days 要在 1..{MAX_DAYS}（eltdx 单次上限）")

    try:
        import eltdx
    except ImportError:
        raise SystemExit("[build_sentiment] 缺 eltdx：pip install -r requirements-optional.txt（或 pip install eltdx）")

    t0 = time.perf_counter()
    print("[build_sentiment] 拉涨停梯队（eltdx 全市场，实测 95–120s）…", file=sys.stderr, flush=True)
    client = eltdx.Client()
    try:
        client.connect()
        ladder = client.helpers.limit_ladder()
        ladder_day = str(getattr(ladder, "trade_date", "") or "")   # datetime.date → '2026-11-20'
        if not _norm_date(ladder_day):
            raise SystemExit(f"[build_sentiment] 梯队 trade_date={ladder_day!r} 不可用，无法定交易日")
        ladder_day = _norm_date(ladder_day)

        target = _norm_date(args.date) if args.date else ladder_day
        if target != ladder_day:
            raise SystemExit(
                f"[build_sentiment] eltdx 梯队只覆盖当前交易日 {ladder_day}，给不了 {target} 的逐股名单；"
                "历史日请用当日线上跑出来的池子，不要拿今天的名单顶旧日子")

        names_raw = client.codes.latest_stock_list()
        names = {str(getattr(r, "code", "")): (getattr(r, "name", None) or "") for r in names_raw}
        stat = client.helpers.market_stat()
        div = _stat_scale(getattr(stat, "total_count", None), len(names_raw))
        counts = _stat_counts(stat, div)

        date8 = _date8(target)
        items, drop = _pool_items(ladder, names)
        stats = _pool_stats(items)
        idx_rows: List[Dict[str, Any]] = []
        for code, eltdx_code in INDEX_CODES:
            idx_rows.extend(_index_rows(client, code, eltdx_code, args.days, date8))
    finally:
        try:
            client.close()
        except Exception:
            pass

    missing_names = sum(1 for it in items if not it["name"])
    zt = counts["zt_total"]
    dt = counts["dt_total"]
    stage, stage_note = judge_stage(zt, dt, stats["height"], stats["lb2plus"])
    generated_at = time.strftime("%Y-%m-%d %H:%M:%S")
    delta = (stats["total"] - zt) if zt is not None else None
    note = ""
    if delta:
        note = (f"涨停池 {stats['total']} 家 ≠ 880005 统计 {zt} 家（差 {delta:+d}）：eltdx 梯队按 ST 5% 算涨停价，"
                "当日实际按 10% 涨停的 ST 股会被漏掉；两边口径不同，不做人工配平")

    # ---- 汇总（--dry-run 也照样打印，形状数字都看得见）
    last_rows = {r["code"]: r for r in idx_rows if r["date"] == date8}
    turnover = (sum(float(last_rows[c]["turnover"]) for c, _ in INDEX_CODES)
                if len(last_rows) == len(INDEX_CODES) else None)
    print(f"[build_sentiment] 交易日 {target}（梯队 trade_date）· 耗时 {time.perf_counter() - t0:.1f}s")
    print(f"[build_sentiment] 涨停 {zt} 家（880005）· 涨停池 {stats['total']} 家 · 首板 {stats['first_board']}"
          f" · 2板+ {stats['lb2plus']} · 最高 {stats['height']} 板 · 连板分布 {stats['dist']}")
    print(f"[build_sentiment] 跌停 {dt} 家 · 上涨 {counts['up_cnt']} · 下跌 {counts['down_cnt']}"
          f" · 阶段 {stage}（{stage_note}）")
    if turnover:
        parts = " + ".join(f"{c.split('.')[0]} {float(last_rows[c]['turnover']) / 1e8:.2f} 亿" for c, _ in INDEX_CODES)
        print(f"[build_sentiment] 两市成交额 {turnover:.0f} 元（{turnover / 1e8:.2f} 亿）= {parts}")
        stat_amt = counts.get("amount")
        if stat_amt:
            print(f"[build_sentiment] 交叉核对：880005 统计成交额 {float(stat_amt) / 1e8:.2f} 亿 ≥ 沪深两市"
                  f" {turnover / 1e8:.2f} 亿（差 {(float(stat_amt) - turnover) / 1e8:.2f} 亿，推断为北交所）")
    if note:
        print(f"[build_sentiment] ⚠ {note}")
    if missing_names:
        print(f"[build_sentiment] ⚠ 池内 {missing_names} 家没查到名称（清单里没有该代码）")
    if drop.get("dropped_not_sealed"):
        print(f"[build_sentiment] ⚠ 丢弃 {drop['dropped_not_sealed']} 行非 sealed 记录")

    pool_path = POOL_DIR / f"hithink_{date8}_limitup.json"
    ladder_path = PANEL_DIR / f"sector_ladder_{date8}.json"
    track_db = DATA_DIR / "track_pool.db"
    index_db = DATA_DIR / "ths_index.db"

    senti_row = {
        "trade_date": date8, "ts": "close",
        "zt_total": zt, "dt_total": dt,
        "zt_pure": None, "dt_pure": None,        # 见模块头「已知偏差」：ST 家数点不准就留空
        "lb2plus": stats["lb2plus"], "height": stats["height"],
        "up_cnt": counts["up_cnt"], "down_cnt": counts["down_cnt"],
        "stage": stage, "stage_note": stage_note,
        "premium": None,                         # 无源（契约允许空）
    }

    if args.dry_run:
        print(f"[build_sentiment] --dry-run：应写 {pool_path.name} / {ladder_path.name}"
              f" / {track_db.name}::sentiment / {index_db.name}::index_daily（{len(idx_rows)} 行），本次不落盘")
        return 0

    meta = {
        "generated_at": generated_at,
        "source": "eltdx helpers.limit_ladder（sealed）+ helpers.market_stat（880005）",
        "stat_zt_total": zt, "stat_dt_total": dt, "stat_scale_div": div,
        "note": note or None,
    }
    write_pool_json(pool_path, date8, items, dict(meta, pool_total=stats["total"],
                                                  stat_delta=delta,
                                                  caliber="涨停=收盘仍封板；continue_day_cnt 取 ladder_level（含今日）"))
    merged = write_ladder_json(ladder_path, target, stats["total"], stats["dist"], dict(meta, pool_total=stats["total"]))
    write_sentiment(track_db, senti_row)
    n_idx = write_index(index_db, idx_rows, generated_at)

    print(f"[build_sentiment] 写 {pool_path}（{len(items)} 家）")
    print(f"[build_sentiment] 写 {ladder_path}（limitup_total={merged['limitup_total']}）")
    print(f"[build_sentiment] 写 {track_db}::sentiment（{date8} close，stage={stage}）")
    print(f"[build_sentiment] 写 {index_db}::index_daily（{n_idx} 行，{min(r['date'] for r in idx_rows)}~"
          f"{max(r['date'] for r in idx_rows)}）")
    print(f"[build_sentiment] 完成 · 总耗时 {time.perf_counter() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
