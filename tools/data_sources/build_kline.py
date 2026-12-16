# -*- coding: utf-8 -*-
"""全 A 不复权日线与流通股本构建器（eltdx 通达信 7709），写 `{data_dir}/track_pool.db`。"""
from __future__ import annotations

import argparse, sqlite3, sys, time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, WS, DATA_DIR_DEFAULT = _u.ROOT, _u.default_ws(), _u.default_data_dir()
TRACK_DDL: Tuple[str, ...] = (
    "CREATE TABLE IF NOT EXISTS kline (ts_code TEXT NOT NULL, trade_date TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, vol REAL, amount REAL, PRIMARY KEY (ts_code, trade_date))",
    "CREATE INDEX IF NOT EXISTS idx_kline_date ON kline(trade_date)",
    "CREATE TABLE IF NOT EXISTS float_anchor (code TEXT PRIMARY KEY, float_shares REAL NOT NULL, total_shares REAL, free_float_shares REAL, updated_at TEXT)",
    "CREATE TABLE IF NOT EXISTS float_shares_events (code TEXT NOT NULL, ex_date TEXT NOT NULL, float_shares REAL, ratio REAL, source TEXT, PRIMARY KEY (code, ex_date))",
)
code6_to_full_code = _u.code6_to_full

def full_code_to_ts_code(full_code: str) -> Optional[str]:
    s = str(full_code or "").strip().lower()
    if len(s) == 8 and s[:2] in ("sh", "sz", "bj") and s[2:].isdigit():
        return f"{s[2:]}.{s[:2].upper()}"
    if "." in s:
        p0, p1 = s.split(".", 1)
        if len(p0) == 6 and p0.isdigit() and p1 in ("sh", "sz", "bj"):
            return f"{p0}.{p1.upper()}"
    return None

def _bar_date8(bar: Any) -> Optional[str]:
    t = getattr(bar, "time", None)
    if t is not None and hasattr(t, "date"):
        return t.date().strftime("%Y%m%d")
    return _u.norm_d8(t if t is not None else (getattr(bar, "date", None) or getattr(bar, "trade_date", None))) or None
def _bar_vol_shares(bar: Any) -> float:
    for attr in ("volume_lots", "volume"):
        if (v := getattr(bar, attr, None)) is not None:
            return float(v) * 100.0
    return 0.0
def ensure_track_schema(con: sqlite3.Connection) -> None:
    for ddl in TRACK_DDL:
        con.execute(ddl)
def existing_kline_stats(db_path: Path) -> Tuple[int, Optional[str]]:
    if not db_path.is_file():
        return 0, None
    try:
        con = _u.ro_connect(db_path)
        try:
            row = con.execute("SELECT COUNT(*), MAX(trade_date) FROM kline").fetchone()
            return int(row[0] or 0), (str(row[1]) if row[1] else None)
        finally:
            con.close()
    except sqlite3.Error:
        return 0, None
def _create_eltdx_client(timeout: int = 15) -> Any:
    from eltdx import Client  # noqa: PLC0415
    return Client(timeout=timeout)
def fetch_stock_universe(client: Any) -> Tuple[List[str], Dict[str, str]]:
    full_codes, names, seen = [], {}, set()
    for r in client.codes.latest_stock_list():
        cat, c6 = str(getattr(r, "category", "") or ""), str(getattr(r, "code", "") or "").strip()
        if (cat and cat != "a_share") or len(c6) != 6 or not c6.isdigit():
            continue
        fc = str(getattr(r, "full_code", "") or "").strip().lower() or code6_to_full_code(c6)
        if fc not in seen:
            seen.add(fc)
            full_codes.append(fc)
            names[c6] = str(getattr(r, "name", "") or c6)
    full_codes.sort()
    return full_codes, names
def fetch_float_anchors(client: Any) -> List[Tuple[str, float, Optional[float], Optional[float]]]:
    table = client.helpers.daily_share_capital()
    rows = getattr(table, "rows", None)
    rows = list(table) if (rows is None and table is not None) else (rows or [])
    out = []
    for r in rows:
        fc = str(getattr(r, "full_code", "") or "").strip().lower()
        c6 = fc[2:] if len(fc) == 8 and fc[:2] in ("sh", "sz", "bj") else str(getattr(r, "code", "") or "").strip()
        if len(c6) == 6 and c6.isdigit():
            circ, free, tot = float(getattr(r, "circulating_shares", 0) or 0), float(getattr(r, "free_float_shares", 0) or 0), float(getattr(r, "total_shares", 0) or 0)
            if (sh := circ or free or tot) > 0:
                out.append((c6, sh, tot or None, free or None))
    return out
def build_kline_db(data_dir: Path, *, days: int = 260, incremental: Optional[bool] = None, incr_days: int = 15, batch_size: int = 400, with_float: bool = True, dry_run: bool = False, client_factory: Optional[Callable[[], Any]] = None, log: Callable[[str], None] = print) -> Dict[str, Any]:
    t0, db_path = time.time(), data_dir / "track_pool.db"
    ex_rows, ex_latest = existing_kline_stats(db_path)
    use_incr = (ex_rows > 0) if incremental is None else bool(incremental)
    fetch_count, mode_label = int(incr_days if use_incr else days), ("incremental" if use_incr else "full")
    client = (client_factory or _create_eltdx_client)()
    try:
        full_codes, _ = fetch_stock_universe(client)
        if not full_codes:
            raise RuntimeError("eltdx 返回 A 股清单为空")
        if dry_run:
            return {"ok": True, "dry_run": True, "mode": mode_label, "fetch_count": fetch_count, "universe": len(full_codes),
                    "bars_written": 0, "stocks_ok": 0, "float_written": 0, "latest_date": ex_latest, "elapsed_sec": round(time.time() - t0, 2)}
        con = _u.open_db(db_path, wal=True, ddl=TRACK_DDL)
        try:
            con.commit()
            total_bars = stocks_ok = stocks_empty = 0
            latest_seen, step = ex_latest or "", max(1, int(batch_size))
            batches = [full_codes[i:i + step] for i in range(0, len(full_codes), step)]
            for idx, batch in enumerate(batches, 1):
                insert_rows = []
                for fc, page in client.bars.get(list(batch), period="day", count=fetch_count).items():
                    bars = list(getattr(page, "bars", None) or ())
                    if not bars:
                        stocks_empty += 1
                        continue
                    if not (ts_code := full_code_to_ts_code(fc)):
                        continue
                    stocks_ok += 1
                    for b in bars:
                        if d8 := _bar_date8(b):
                            latest_seen = max(latest_seen, d8)
                            insert_rows.append((ts_code, d8, float(getattr(b, "open", 0) or 0), float(getattr(b, "high", 0) or 0),
                                                float(getattr(b, "low", 0) or 0), float(getattr(b, "close", 0) or 0),
                                                _bar_vol_shares(b), float(getattr(b, "amount", 0) or 0)))
                if insert_rows:
                    con.executemany("INSERT OR REPLACE INTO kline(ts_code,trade_date,open,high,low,close,vol,amount) VALUES(?,?,?,?,?,?,?,?)", insert_rows)
                    con.commit()
                    total_bars += len(insert_rows)
                if idx == len(batches) or idx % 5 == 0:
                    log(f"  · kline 进度 {idx}/{len(batches)} 批：累计 {stocks_ok} 只 / {total_bars} 行")
            float_written = 0
            if with_float:
                try:
                    anchors, now_s = fetch_float_anchors(client), _u.now_iso()
                    if anchors:
                        con.executemany("INSERT OR REPLACE INTO float_anchor VALUES(?,?,?,?,?)", [(c, sh, tot, free, now_s) for c, sh, tot, free in anchors])
                        con.commit()
                        float_written = len(anchors)
                except Exception as exc:  # noqa: BLE001
                    log(f"  · [warn] daily_share_capital 失败：{type(exc).__name__}: {exc}")
            return {"ok": True, "dry_run": False, "mode": mode_label, "fetch_count": fetch_count, "universe": len(full_codes),
                    "stocks_ok": stocks_ok, "stocks_empty": stocks_empty, "bars_written": total_bars,
                    "float_written": float_written, "latest_date": latest_seen or None, "elapsed_sec": round(time.time() - t0, 2)}
        finally:
            con.close()
    finally:
        _u.close_client(client)
def main(argv: Optional[Sequence[str]] = None) -> int:
    _u.utf8_stdout()
    ap = argparse.ArgumentParser(description="全 A 不复权日线与流通股本构建器（eltdx）")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--days", {"type": int, "default": 260}),
                    ("--incremental", {"action": "store_true"}), ("--full", {"action": "store_true"}),
                    ("--incr-days", {"type": int, "default": 15}), ("--batch-size", {"type": int, "default": 400}),
                    ("--no-float", {"action": "store_true"}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    if args.incremental and args.full:
        print("[build_kline] --incremental 与 --full 不能同时指定", file=sys.stderr)
        return 2
    try:
        res = build_kline_db(Path(args.data_dir).expanduser().resolve(), days=args.days,
                             incremental=(True if args.incremental else (False if args.full else None)),
                             incr_days=args.incr_days, batch_size=args.batch_size, with_float=not args.no_float, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001
        print(f"[build_kline] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"[build_kline] 完成：{res}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
