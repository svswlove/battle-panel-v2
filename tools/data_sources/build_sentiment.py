# -*- coding: utf-8 -*-
"""涨停池 / 情绪读数 / 两市成交额 · 六格供数适配器（源：eltdx 通达信）。"""
from __future__ import annotations

import argparse, re, sqlite3, sys, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR = _u.ROOT, _u.default_ws(), _u.default_data_dir()
PANEL_DIR, POOL_DIR = DATA_DIR / "panel", WS / "夏天-activity" / "工具" / "xiaoshi_cache"
INDEX_CODES: Tuple[Tuple[str, str], ...] = (("000001.SH", "sh000001"), ("399001.SZ", "sz399001"))
DEFAULT_DAYS, MAX_DAYS = 60, 800
SENTIMENT_DDL = (
    "CREATE TABLE IF NOT EXISTS sentiment (trade_date TEXT NOT NULL, ts TEXT NOT NULL, zt_total REAL, zt_ever REAL, "
    "dt_total REAL, zt_pure REAL, dt_pure REAL, lb2plus REAL, height REAL, up_cnt REAL, down_cnt REAL, reseal_rate REAL, "
    "stage TEXT, stage_note TEXT, promotion_2b REAL, promotion_3b REAL, promotion_4b REAL, promotion_5b REAL, premium REAL, PRIMARY KEY (trade_date, ts));"
)
_SENTIMENT_EXTRA_COLS: Tuple[Tuple[str, str], ...] = (
    ("zt_ever", "REAL"), ("reseal_rate", "REAL"), ("promotion_2b", "REAL"), ("promotion_3b", "REAL"), ("promotion_4b", "REAL"), ("promotion_5b", "REAL"),
)
INDEX_DDL = (
    "CREATE TABLE IF NOT EXISTS index_daily (date TEXT NOT NULL, code TEXT NOT NULL, o REAL, h REAL, l REAL, c REAL, volume REAL, turnover REAL, source TEXT NOT NULL, filled_at TEXT, PRIMARY KEY (date, code));\n"
    "CREATE INDEX IF NOT EXISTS idx_idx_code ON index_daily(code, date);"
)

def _norm_date(raw: Optional[str]) -> str:
    if not (s := str(raw or "").strip()):
        return ""
    if not (m := re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)):
        raise SystemExit(f"[build_sentiment] 日期格式不认识：{raw!r}")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
def _stat_scale(total_count: float, ref_count: int) -> int:
    if not total_count or not ref_count:
        raise SystemExit(f"[build_sentiment] 无法判定统计家数倍数（{total_count}/{ref_count}）")
    div = int(round(float(total_count) / float(ref_count)))
    if div not in (1, 10, 100):
        raise SystemExit(f"[build_sentiment] 880005 家数倍数异常：{total_count}/{ref_count}")
    return div
def _stat_counts(stat: Any, div: int) -> Dict[str, Optional[int]]:
    n = lambda attr: None if (v := getattr(stat, attr, None)) is None else int(round(float(v) / div))
    return {"zt_total": n("limit_up_count"), "dt_total": n("limit_down_count"), "up_cnt": n("up_count"), "down_cnt": n("down_count"),
            "total_cnt": n("total_count"), "neutral_cnt": n("neutral_count"), "suspended_cnt": n("suspended_count"), "amount": getattr(stat, "total_amount", None)}

def _pool_items(ladder: Any, names: Dict[str, str]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    rows, dropped = [], 0
    for r in getattr(ladder, "rows", ()) or ():
        if getattr(r, "limit_status", None) not in (None, "sealed"):
            dropped += 1
            continue
        code = str(getattr(r, "code", "") or "").strip()
        if not re.fullmatch(r"\d{6}", code):
            raise SystemExit(f"[build_sentiment] 梯队行代码非 6 位：{code!r}")
        cnt = getattr(r, "ladder_level", None)
        if not cnt and getattr(r, "limit_up_streak_days", None) is not None:
            cnt = int(getattr(r, "limit_up_streak_days")) + 1
        if not cnt or int(cnt) < 1:
            raise SystemExit(f"[build_sentiment] {code} 连板数取不到")
        rows.append({"ticker": code, "name": names.get(code) or "", "continue_day_cnt": int(cnt), "limit_board_text": getattr(r, "limit_board_text", None)})
    rows.sort(key=lambda x: (-x["continue_day_cnt"], x["ticker"]))
    return rows, {"dropped_not_sealed": dropped}

def _pool_stats(items: List[Dict[str, Any]]) -> Dict[str, Any]:
    dist: Dict[int, int] = {}
    for it in items:
        dist[it["continue_day_cnt"]] = dist.get(it["continue_day_cnt"], 0) + 1
    return {"total": len(items), "first_board": dist.get(1, 0), "lb2plus": sum(n for k, n in dist.items() if k >= 2),
            "height": max(dist) if dist else None, "dist": {str(k): dist[k] for k in sorted(dist)}}

def _index_rows(client: Any, code: str, eltdx_code: str, days: int, target8: str) -> List[Dict[str, Any]]:
    bars = [b for b in (client.bars.get(eltdx_code, period="day", count=days).bars or ()) if b.time.strftime("%Y%m%d") <= target8][-days:]
    if not bars or bars[-1].time.strftime("%Y%m%d") != target8:
        raise SystemExit(f"[build_sentiment] {code} 指数日线缺失或未到目标日 {target8}")
    out = []
    for b in bars:
        o, h, l, c, amt = float(b.open), float(b.high), float(b.low), float(b.close), (None if b.amount is None else float(b.amount))
        if min(o, h, l, c) <= 0 or not amt or amt <= 0:
            raise SystemExit(f"[build_sentiment] {code} {b.time.date()} 行情异常")
        out.append({"date": b.time.strftime("%Y%m%d"), "code": code, "o": o, "h": h, "l": l, "c": c,
                    "volume": (float(b.volume_wire_value) * 100.0) if b.volume_wire_value is not None else None, "turnover": amt})
    return out

def judge_stage(zt: Optional[int], dt: Optional[int], height: Optional[int], lb2plus: Optional[int]) -> Tuple[str, str]:
    zt, dt, h, lb2 = int(zt or 0), int(dt or 0), int(height or 0), int(lb2plus or 0)
    for cond, stage, note in (
        (dt >= 15 and zt < 50, "退潮", f"跌停 {dt} ≥15 且涨停仅 {zt}（跌停潮）"),
        (dt >= 20 and zt < dt, "冰点", f"跌停 {dt} ≥20 且涨停 {zt} <跌停（恐慌出清）"),
        (zt >= 80 and h >= 6, "高潮", f"涨停 {zt} ≥80 且高度 {h} 板"),
        (zt >= 100 and h >= 5, "高潮", f"涨停 {zt} ≥100 且高度 {h} 板（普涨首板潮）"),
        (zt >= 60 and h <= 4 and lb2 <= 5, "分歧", f"涨停 {zt} 但高度仅 {h} 板且 2板+ 仅 {lb2} 家"),
        (zt >= 45 and h >= 4, "发酵", f"涨停 {zt} + 高度 {h} 板（主线扩散）"),
        (zt >= 25 and h >= 3, "启动", f"涨停 {zt} + 高度 {h} 板（冰点回升）"),
        (zt < 25 or (zt < 40 and h <= 2), "冰点", f"涨停 {zt} <25 或 涨停<40 且高度 {h} ≤2"),
    ):
        if cond:
            return stage, note
    return "冰点", f"未命中其余阶段（涨停 {zt}/高度 {h}）——兜底"
def write_pool_json(path: Path, date8: str, items: List[Dict[str, Any]], meta: Dict[str, Any]) -> None:
    _u.write_json_atomic(path, {"date": date8, "data": {"data": {"item": items, "pagination": {"total": len(items), "pages": 1, "size": len(items), "page": 1}}}, "meta": meta})
def write_ladder_json(path: Path, date: str, total: int, dist: Dict[str, int], meta: Dict[str, Any]) -> Dict[str, Any]:
    d8 = date.replace("-", "")
    doc: Dict[str, Any] = {"date": d8, "trade_date": date, "limitup_total": total, "limitup_by_cnt": dist, "generated_at": meta.get("generated_at"),
                           "source": "eltdx helpers.limit_ladder（当日收盘封板 sealed）", "caliber": "涨停=收盘仍封板；连板数=eltdx ladder_level（含今日）；全市场口径，不含板块归属", "meta": meta}
    old = _u.read_json_safe(path) or {}
    base = old if isinstance(old, dict) and str(old.get("trade_date") or "").replace("-", "") == d8 else {}
    if kept := sorted(k for k in base if k not in doc):
        doc["meta"] = dict(doc["meta"], preserved_keys=kept)
    merged = {**base, **doc}
    merged.setdefault("boards", [])
    _u.write_json_atomic(path, merged)
    return merged
def ensure_sentiment_schema(con: sqlite3.Connection) -> None:
    con.executescript(SENTIMENT_DDL)
    existing = {r[1] for r in con.execute("PRAGMA table_info(sentiment)")}
    for col, col_type in _SENTIMENT_EXTRA_COLS:
        if col not in existing:
            con.execute(f"ALTER TABLE sentiment ADD COLUMN {col} {col_type}")
def write_sentiment(db: Path, row: Dict[str, Any]) -> None:
    con = _u.open_db(db)
    try:
        ensure_sentiment_schema(con)
        full_row = {"zt_ever": None, "reseal_rate": None, "promotion_2b": None, "promotion_3b": None, "promotion_4b": None, "promotion_5b": None, **row}
        con.execute(
            "INSERT INTO sentiment (trade_date,ts,zt_total,zt_ever,dt_total,zt_pure,dt_pure,lb2plus,height,up_cnt,down_cnt,reseal_rate,stage,stage_note,promotion_2b,promotion_3b,promotion_4b,promotion_5b,premium)"
            " VALUES (:trade_date,:ts,:zt_total,:zt_ever,:dt_total,:zt_pure,:dt_pure,:lb2plus,:height,:up_cnt,:down_cnt,:reseal_rate,:stage,:stage_note,:promotion_2b,:promotion_3b,:promotion_4b,:promotion_5b,:premium)"
            " ON CONFLICT(trade_date,ts) DO UPDATE SET zt_total=excluded.zt_total, zt_ever=COALESCE(excluded.zt_ever,sentiment.zt_ever), dt_total=excluded.dt_total, zt_pure=excluded.zt_pure, dt_pure=excluded.dt_pure, lb2plus=excluded.lb2plus, height=excluded.height, up_cnt=excluded.up_cnt, down_cnt=excluded.down_cnt, reseal_rate=COALESCE(excluded.reseal_rate,sentiment.reseal_rate), stage=excluded.stage, stage_note=excluded.stage_note, promotion_2b=COALESCE(excluded.promotion_2b,sentiment.promotion_2b), promotion_3b=COALESCE(excluded.promotion_3b,sentiment.promotion_3b), promotion_4b=COALESCE(excluded.promotion_4b,sentiment.promotion_4b), promotion_5b=COALESCE(excluded.promotion_5b,sentiment.promotion_5b), premium=excluded.premium",
            full_row,
        )
        con.commit()
    finally:
        con.close()

def write_index(db: Path, rows: List[Dict[str, Any]], filled_at: str) -> int:
    con = _u.open_db(db)
    try:
        con.executescript(INDEX_DDL)
        con.executemany(
            "INSERT INTO index_daily (date,code,o,h,l,c,volume,turnover,source,filled_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(date,code) DO UPDATE SET o=excluded.o,h=excluded.h,l=excluded.l,c=excluded.c,volume=excluded.volume,turnover=excluded.turnover,source=excluded.source,filled_at=excluded.filled_at",
            [(r["date"], r["code"], r["o"], r["h"], r["l"], r["c"], r["volume"], r["turnover"], "eltdx", filled_at) for r in rows],
        )
        con.commit()
    finally:
        con.close()
    return len(rows)

def main(argv=None) -> int:
    global DATA_DIR, PANEL_DIR, POOL_DIR
    ap = argparse.ArgumentParser(description="涨停池 + 情绪 + 两市成交额（eltdx 源）")
    for opt, kw in (("--date", {}), ("--data-dir", {}), ("--panel-dir", {}), ("--pool-dir", {}), ("--days", {"type": int, "default": DEFAULT_DAYS}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    DATA_DIR = Path(args.data_dir) if args.data_dir else DATA_DIR
    PANEL_DIR = Path(args.panel_dir) if args.panel_dir else PANEL_DIR
    POOL_DIR = Path(args.pool_dir) if args.pool_dir else POOL_DIR
    if not 1 <= args.days <= MAX_DAYS:
        raise SystemExit(f"[build_sentiment] --days 要在 1..{MAX_DAYS}")
    try:
        import eltdx
    except ImportError:
        raise SystemExit("[build_sentiment] 缺 eltdx：pip install eltdx")

    t0, client = time.perf_counter(), eltdx.Client()
    try:
        client.connect()
        ladder = client.helpers.limit_ladder()
        ladder_day = _norm_date(str(getattr(ladder, "trade_date", "") or ""))
        target = _norm_date(args.date) if args.date else ladder_day
        if not ladder_day or target != ladder_day:
            raise SystemExit(f"[build_sentiment] eltdx 梯队仅覆盖 {ladder_day!r}，无法满足 {target!r}")
        names_raw = client.codes.latest_stock_list()
        names = {str(getattr(r, "code", "")): (getattr(r, "name", None) or "") for r in names_raw}
        stat = client.helpers.market_stat()
        div = _stat_scale(getattr(stat, "total_count", None), len(names_raw))
        counts, date8 = _stat_counts(stat, div), target.replace("-", "")
        items, _ = _pool_items(ladder, names)
        stats = _pool_stats(items)
        idx_rows = [row for code, ec in INDEX_CODES for row in _index_rows(client, code, ec, args.days, date8)]
    finally:
        _u.close_client(client)

    zt, dt_cnt = counts["zt_total"], counts["dt_total"]
    stage, stage_note = judge_stage(zt, dt_cnt, stats["height"], stats["lb2plus"])
    gen_at = time.strftime("%Y-%m-%d %H:%M:%S")
    delta = (stats["total"] - zt) if zt is not None else None
    note = f"涨停池 {stats['total']} ≠ 880005 {zt}（差 {delta:+d}）" if delta else ""
    print(f"[build_sentiment] {target} 涨停={zt}(池{stats['total']} 2板+{stats['lb2plus']} 高{stats['height']}) 跌停={dt_cnt} 阶段={stage}")
    if args.dry_run:
        return 0
    meta = {"generated_at": gen_at, "source": "eltdx helpers.limit_ladder（sealed）+ helpers.market_stat（880005）",
            "stat_zt_total": zt, "stat_dt_total": dt_cnt, "stat_scale_div": div, "note": note or None}
    write_pool_json(POOL_DIR / f"hithink_{date8}_limitup.json", date8, items, {**meta, "pool_total": stats["total"], "stat_delta": delta, "caliber": "涨停=收盘仍封板；continue_day_cnt 取 ladder_level（含今日）"})
    write_ladder_json(PANEL_DIR / f"sector_ladder_{date8}.json", target, stats["total"], stats["dist"], {**meta, "pool_total": stats["total"]})
    write_sentiment(DATA_DIR / "track_pool.db", {"trade_date": date8, "ts": "close", "zt_total": zt, "dt_total": dt_cnt, "zt_pure": None, "dt_pure": None, "lb2plus": stats["lb2plus"], "height": stats["height"], "up_cnt": counts["up_cnt"], "down_cnt": counts["down_cnt"], "stage": stage, "stage_note": stage_note, "premium": None})
    n_idx = write_index(DATA_DIR / "ths_index.db", idx_rows, gen_at)
    print(f"[build_sentiment] 完成 pool={len(items)} index={n_idx} 耗时={time.perf_counter() - t0:.1f}s")
    return 0

if __name__ == "__main__":
    sys.exit(main())
