# -*- coding: utf-8 -*-
"""全 A 日线与流通股本构建器（开源版 · 源：eltdx 通达信 7709）。

职责
    为独立部署的 panel-v2 构建/增量更新 `{data_dir}/track_pool.db` 中的：
      1. `kline` 表：全 A 股（沪/深/北）不复权日线（OHLCV + amount）。
         - `ts_code` 格式：`600000.SH` / `000001.SZ` / `920001.BJ`
         - `trade_date` 格式：`YYYYMMDD`
         - `vol` 单位：**股**（`eltdx` 的 `volume_lots` 是手，写入时 × 100.0，与 AMV v9 换手率口径一致）
      2. `float_anchor` 表：每只股票的当前流通股本锚点（单位：股），取自
         `eltdx` `client.helpers.daily_share_capital()` 的 `circulating_shares`（缺则回退
         `free_float_shares` / `total_shares`）。
      3. `float_shares_events` 表：除权/股本变动事件表（建表留位，便于后续扩展历史股本反推）。

    只操作上述三张表，绝不触碰同库中的 `sentiment` 等其它表。

设计边界
    - 模块 import 期纯 Python 标准库，不硬依赖 `eltdx` 或 `numpy`；仅在实际拉取行情时延迟导入 `eltdx`。
    - 默认增量策略：若 `kline` 表已有数据且未指定 `--full`，自动切换增量模式（默认拉最近 `--incr-days 15`
      个交易日）；空库或指定 `--full` 时拉取 `--days 260` 个交易日。

用法
    python tools/data_sources/build_kline.py                         # 自动判冷启/增量，写 {WS}/data/track_pool.db
    python tools/data_sources/build_kline.py --days 260              # 冷启 260 交易日
    python tools/data_sources/build_kline.py --incremental           # 仅增量拉近 15 交易日
    python tools/data_sources/build_kline.py --data-dir D:\\d --dry-run
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"

TRACK_DDL: Tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS kline (
  ts_code TEXT NOT NULL,
  trade_date TEXT NOT NULL,
  open REAL,
  high REAL,
  low REAL,
  close REAL,
  vol REAL,
  amount REAL,
  PRIMARY KEY (ts_code, trade_date)
)""",
    "CREATE INDEX IF NOT EXISTS idx_kline_date ON kline(trade_date)",
    """CREATE TABLE IF NOT EXISTS float_anchor (
  code TEXT PRIMARY KEY,
  float_shares REAL NOT NULL,
  total_shares REAL,
  free_float_shares REAL,
  updated_at TEXT
)""",
    """CREATE TABLE IF NOT EXISTS float_shares_events (
  code TEXT NOT NULL,
  ex_date TEXT NOT NULL,
  float_shares REAL,
  ratio REAL,
  source TEXT,
  PRIMARY KEY (code, ex_date)
)""",
)


def _now_iso() -> str:
    return datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")


def full_code_to_ts_code(full_code: str) -> Optional[str]:
    """'sh600000' -> '600000.SH'；'sz000001' -> '000001.SZ'；'bj920001' -> '920001.BJ'。"""
    s = str(full_code or "").strip().lower()
    if len(s) == 8 and s[:2] in ("sh", "sz", "bj") and s[2:].isdigit():
        return f"{s[2:]}.{s[:2].upper()}"
    if "." in s:
        parts = s.split(".", 1)
        if len(parts[0]) == 6 and parts[0].isdigit() and parts[1] in ("sh", "sz", "bj"):
            return f"{parts[0]}.{parts[1].upper()}"
    return None


def code6_to_full_code(code6: str) -> str:
    """6 位代码 -> eltdx full_code（兜底用；优先使用行情清单自带 full_code）。"""
    c = str(code6).strip()
    if len(c) == 8 and c[:2].lower() in ("sh", "sz", "bj"):
        return c.lower()
    c = c.zfill(6)
    if c[:2] in ("43", "83", "87", "88", "92"):
        return "bj" + c
    if c[0] in ("6", "9"):
        return "sh" + c
    return "sz" + c


def _bar_date8(bar: Any) -> Optional[str]:
    t = getattr(bar, "time", None)
    if t is None:
        d = getattr(bar, "date", None) or getattr(bar, "trade_date", None)
        if d is None:
            return None
        s = str(d).replace("-", "").strip()[:8]
        return s if len(s) == 8 and s.isdigit() else None
    if hasattr(t, "date"):
        return t.date().strftime("%Y%m%d")
    s = str(t).replace("-", "").strip()[:8]
    return s if len(s) == 8 and s.isdigit() else None


def _bar_vol_shares(bar: Any) -> float:
    """成交量统一转为「股」。eltdx 的 volume_lots 为手（1 手 = 100 股）。"""
    lots = getattr(bar, "volume_lots", None)
    if lots is not None:
        return float(lots) * 100.0
    vol = getattr(bar, "volume", None)
    if vol is not None:
        return float(vol) * 100.0
    return 0.0


def ensure_track_schema(con: sqlite3.Connection) -> None:
    for ddl in TRACK_DDL:
        con.execute(ddl)


def existing_kline_stats(db_path: Path) -> Tuple[int, Optional[str]]:
    """返回 (kline 行数, 最新 trade_date)；库或表不存在返回 (0, None)。"""
    if not db_path.is_file():
        return 0, None
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT COUNT(*), MAX(trade_date) FROM kline").fetchone()
            return int(row[0] or 0), (str(row[1]) if row[1] else None)
        finally:
            con.close()
    except sqlite3.Error:
        return 0, None


def _create_eltdx_client(timeout: int = 15) -> Any:
    """延迟导入 eltdx 并建立连接。"""
    from eltdx import Client  # noqa: PLC0415

    return Client(timeout=timeout)


def fetch_stock_universe(client: Any) -> Tuple[List[str], Dict[str, str]]:
    """拉取全 A 股清单，返回 (full_codes 升序列表, {code6: name})。"""
    rows = client.codes.latest_stock_list()
    full_codes: List[str] = []
    names: Dict[str, str] = {}
    seen = set()
    for r in rows:
        cat = str(getattr(r, "category", "") or "")
        if cat and cat != "a_share":
            continue
        code6 = str(getattr(r, "code", "") or "").strip()
        if len(code6) != 6 or not code6.isdigit():
            continue
        fc = str(getattr(r, "full_code", "") or "").strip().lower() or code6_to_full_code(code6)
        if fc in seen:
            continue
        seen.add(fc)
        full_codes.append(fc)
        names[code6] = str(getattr(r, "name", "") or code6)
    full_codes.sort()
    return full_codes, names


def fetch_float_anchors(client: Any) -> List[Tuple[str, float, Optional[float], Optional[float]]]:
    """拉取全市场最新流通股本快照（单位：股）。

    返回 [(code6, float_shares, total_shares, free_float_shares), ...]。
    """
    table = client.helpers.daily_share_capital()
    rows = getattr(table, "rows", None)
    if rows is None:
        rows = list(table) if table is not None else []
    out: List[Tuple[str, float, Optional[float], Optional[float]]] = []
    for r in rows:
        fc = str(getattr(r, "full_code", "") or "").strip().lower()
        code6 = fc[2:] if len(fc) == 8 and fc[:2] in ("sh", "sz", "bj") else str(getattr(r, "code", "") or "").strip()
        if len(code6) != 6 or not code6.isdigit():
            continue
        circ = float(getattr(r, "circulating_shares", 0.0) or 0.0)
        free = float(getattr(r, "free_float_shares", 0.0) or 0.0)
        tot = float(getattr(r, "total_shares", 0.0) or 0.0)
        sh = circ if circ > 0 else (free if free > 0 else tot)
        if sh <= 0:
            continue
        out.append((
            code6,
            sh,
            tot if tot > 0 else None,
            free if free > 0 else None,
        ))
    return out


def _chunks(seq: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    step = max(1, int(size))
    for i in range(0, len(seq), step):
        yield seq[i:i + step]


def build_kline_db(
    data_dir: Path,
    *,
    days: int = 260,
    incremental: Optional[bool] = None,
    incr_days: int = 15,
    batch_size: int = 400,
    with_float: bool = True,
    dry_run: bool = False,
    client_factory: Optional[Callable[[], Any]] = None,
    log: Callable[[str], None] = print,
) -> Dict[str, Any]:
    """构建或增量更新 `{data_dir}/track_pool.db` 中的 `kline` / `float_anchor` / `float_shares_events`。"""
    t0 = time.time()
    db_path = data_dir / "track_pool.db"
    existing_rows, existing_latest = existing_kline_stats(db_path)

    if incremental is None:
        use_incr = existing_rows > 0
    else:
        use_incr = bool(incremental)
    fetch_count = int(incr_days if use_incr else days)
    mode_label = "incremental" if use_incr else "full"

    log(f"[build_kline] db={db_path} mode={mode_label} count={fetch_count} "
        f"(existing_rows={existing_rows}, latest={existing_latest or '—'}) dry_run={dry_run}")

    factory = client_factory or _create_eltdx_client
    client = factory()
    try:
        full_codes, _names = fetch_stock_universe(client)
        if not full_codes:
            raise RuntimeError("eltdx 返回 A 股清单为空")
        log(f"[build_kline] 全 A 清单 {len(full_codes)} 只")

        if dry_run:
            return {
                "ok": True,
                "dry_run": True,
                "mode": mode_label,
                "fetch_count": fetch_count,
                "universe": len(full_codes),
                "bars_written": 0,
                "stocks_ok": 0,
                "float_written": 0,
                "latest_date": existing_latest,
                "elapsed_sec": round(time.time() - t0, 2),
            }

        data_dir.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(str(db_path))
        try:
            con.execute("PRAGMA journal_mode=WAL")
            ensure_track_schema(con)
            con.commit()

            total_bars = 0
            stocks_ok = 0
            stocks_empty = 0
            latest_seen = existing_latest or ""

            batches = list(_chunks(full_codes, batch_size))
            for idx, batch in enumerate(batches, start=1):
                raw = client.bars.get(list(batch), period="day", count=fetch_count)
                insert_rows: List[Tuple[str, str, float, float, float, float, float, float]] = []
                for fc, page in raw.items():
                    bars = list(getattr(page, "bars", None) or [])
                    if not bars:
                        stocks_empty += 1
                        continue
                    ts_code = full_code_to_ts_code(fc)
                    if not ts_code:
                        continue
                    stocks_ok += 1
                    for b in bars:
                        d8 = _bar_date8(b)
                        if not d8:
                            continue
                        if d8 > latest_seen:
                            latest_seen = d8
                        insert_rows.append((
                            ts_code,
                            d8,
                            float(getattr(b, "open", 0.0) or 0.0),
                            float(getattr(b, "high", 0.0) or 0.0),
                            float(getattr(b, "low", 0.0) or 0.0),
                            float(getattr(b, "close", 0.0) or 0.0),
                            _bar_vol_shares(b),
                            float(getattr(b, "amount", 0.0) or 0.0),
                        ))
                if insert_rows:
                    con.executemany(
                        "INSERT OR REPLACE INTO kline"
                        "(ts_code,trade_date,open,high,low,close,vol,amount)"
                        " VALUES(?,?,?,?,?,?,?,?)",
                        insert_rows,
                    )
                    con.commit()
                    total_bars += len(insert_rows)
                if idx == len(batches) or idx % 5 == 0:
                    log(f"  · kline 进度 {idx}/{len(batches)} 批：累计 {stocks_ok} 只 / {total_bars} 行")

            float_written = 0
            if with_float:
                try:
                    anchors = fetch_float_anchors(client)
                    now_s = _now_iso()
                    if anchors:
                        con.executemany(
                            "INSERT OR REPLACE INTO float_anchor"
                            "(code,float_shares,total_shares,free_float_shares,updated_at)"
                            " VALUES(?,?,?,?,?)",
                            [(c, sh, tot, free, now_s) for (c, sh, tot, free) in anchors],
                        )
                        con.commit()
                        float_written = len(anchors)
                        log(f"  · float_anchor 写入 {float_written} 只（circulating_shares，单位：股）")
                except Exception as exc:  # noqa: BLE001
                    log(f"  · [warn] daily_share_capital 拉取失败，保留已有 float_anchor：{type(exc).__name__}: {exc}")

            return {
                "ok": True,
                "dry_run": False,
                "mode": mode_label,
                "fetch_count": fetch_count,
                "universe": len(full_codes),
                "stocks_ok": stocks_ok,
                "stocks_empty": stocks_empty,
                "bars_written": total_bars,
                "float_written": float_written,
                "latest_date": latest_seen or None,
                "elapsed_sec": round(time.time() - t0, 2),
            }
        finally:
            con.close()
    finally:
        close_fn = getattr(client, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:  # noqa: BLE001
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="全 A 不复权日线与流通股本构建器（eltdx）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    ap.add_argument("--days", type=int, default=260, help="冷启拉取交易日数（默认 260）")
    ap.add_argument("--incremental", action="store_true", help="强制增量模式")
    ap.add_argument("--full", action="store_true", help="强制全量拉取 --days 天")
    ap.add_argument("--incr-days", type=int, default=15, help="增量模式拉取天数（默认 15）")
    ap.add_argument("--batch-size", type=int, default=400, help="每批拉取股票数（默认 400）")
    ap.add_argument("--no-float", action="store_true", help="跳过流通股本（float_anchor）更新")
    ap.add_argument("--dry-run", action="store_true", help="只拉清单与核对参数，不写库")
    args = ap.parse_args(argv)

    if args.incremental and args.full:
        print("[build_kline] --incremental 与 --full 不能同时指定", file=sys.stderr)
        return 2

    incr_opt: Optional[bool] = True if args.incremental else (False if args.full else None)
    data_dir = Path(args.data_dir).expanduser().resolve()
    try:
        res = build_kline_db(
            data_dir,
            days=args.days,
            incremental=incr_opt,
            incr_days=args.incr_days,
            batch_size=args.batch_size,
            with_float=not args.no_float,
            dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[build_kline] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"[build_kline] 完成：{res}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
