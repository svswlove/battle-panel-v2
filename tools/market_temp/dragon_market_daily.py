# -*- coding: utf-8 -*-
"""全市场龙虎榜日汇总序列 · 温度计资金维度免费回退源（东财公开数据中心，免 Key）。"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

PANEL_DIR = Path(__file__).resolve().parents[2]
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

from tools._common import default_data_dir, default_ws, norm_d8, now_str, read_json, safe_float, utf8_stdout, write_json_atomic  # noqa: E402

WS = default_ws()
DATA_DIR = default_data_dir()
_OUT_ROOT = Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DATA_DIR / "panel_v2")
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "dragon_market_series.json"

EASTMONEY_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORT_NAME = "RPT_DAILYBILLBOARD_DETAILSNEW"
COLUMNS = "SECURITY_CODE,TRADE_DATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,EXPLANATION"
PAGE_SIZE, FULL_LOOKBACK_DAYS, INCR_OVERLAP_DAYS = 500, 420, 7
MIN_FULL_ROWS, KEEP_MAX_ROWS, DEFAULT_WORKERS, DEFAULT_TIMEOUT = 250, 420, 4, 12.0
MULTI_DAY_TOKENS = ("连续三个交易日", "三个交易日", "3个交易日")


def _as_float(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    out = safe_float(v)
    return None if (out is None or math.isinf(out)) else out


def aggregate_dragon_rows(raw_rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """把东财龙虎榜原始明细行按 `(date8, SECURITY_CODE)` 去重（优先 1 日行）并按日汇总。"""
    grouped: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = defaultdict(lambda: defaultdict(lambda: {"one": [], "multi": []}))
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        d8, code = norm_d8(r.get("TRADE_DATE") or r.get("date")), str(r.get("SECURITY_CODE") or r.get("code") or "").strip()
        if d8 and code:
            is_multi = any(tok in str(r.get("EXPLANATION") or "") for tok in MULTI_DAY_TOKENS)
            grouped[d8][code]["multi" if is_multi else "one"].append(r)

    out = []
    for d8 in sorted(grouped):
        by_code, net_vals, buy_vals, sell_vals = grouped[d8], [], [], []
        for code in sorted(by_code):
            cands = by_code[code]["one"] or by_code[code]["multi"]
            picked = next((row for row in cands if _as_float(row.get("BILLBOARD_NET_AMT")) is not None), None)
            if picked is None:
                continue
            for key, arr in (("BILLBOARD_NET_AMT", net_vals), ("BILLBOARD_BUY_AMT", buy_vals), ("BILLBOARD_SELL_AMT", sell_vals)):
                if (val := _as_float(picked.get(key))) is not None:
                    arr.append(val)
        net_sum = sum(net_vals) if net_vals else None
        out.append({
            "date": d8,
            "net_sum": round(net_sum, 2) if net_sum is not None else None,
            "net_yi": round(net_sum / 1e8, 4) if net_sum is not None else None,
            "buy_yi": round(sum(buy_vals) / 1e8, 4) if buy_vals else None,
            "sell_yi": round(sum(sell_vals) / 1e8, 4) if sell_vals else None,
            "n": len(by_code), "n_net": len(net_vals), "source": "eastmoney:lhb",
        })
    return out


def merge_series(existing: Sequence[dict[str, Any]], incoming: Sequence[dict[str, Any]], *, keep_max: int = KEEP_MAX_ROWS) -> list[dict[str, Any]]:
    by_date: dict[str, dict[str, Any]] = {}
    for seq in (existing, incoming):
        for row in seq:
            if isinstance(row, dict) and (d8 := norm_d8(row.get("date"))):
                by_date[d8] = {**row, "date": d8}
    merged = [by_date[d] for d in sorted(by_date)]
    return merged[-keep_max:] if keep_max > 0 and len(merged) > keep_max else merged


def _fetch_page(since_iso: str, page: int, *, page_size: int = PAGE_SIZE, timeout: float = DEFAULT_TIMEOUT, retries: int = 2) -> tuple[list[dict[str, Any]], int]:
    params = urllib.parse.urlencode({
        "reportName": REPORT_NAME, "columns": COLUMNS, "filter": f"(TRADE_DATE>='{since_iso}')",
        "pageNumber": str(page), "pageSize": str(page_size), "sortTypes": "-1,1", "sortColumns": "TRADE_DATE,SECURITY_CODE",
    })
    url, opener, last_err = f"{EASTMONEY_URL}?{params}", urllib.request.build_opener(urllib.request.ProxyHandler({})), None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Referer": "https://data.eastmoney.com/"})
            with opener.open(req, timeout=timeout) as resp:
                res = (json.loads(resp.read().decode("utf-8")) or {}).get("result") or {}
            return list(res.get("data") or []), max(1, int(res.get("pages") or 1))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
    raise RuntimeError(f"东财龙虎榜第 {page} 页拉取失败：{type(last_err).__name__}: {last_err}")


def fetch_eastmoney_dragon(since_iso: str, *, page_size: int = PAGE_SIZE, timeout: float = DEFAULT_TIMEOUT, workers: int = DEFAULT_WORKERS) -> list[dict[str, Any]]:
    first_rows, total_pages = _fetch_page(since_iso, 1, page_size=page_size, timeout=timeout)
    if total_pages <= 1:
        return first_rows
    all_rows = list(first_rows)
    with ThreadPoolExecutor(max_workers=max(1, min(workers, total_pages - 1))) as pool:
        for fut in as_completed([pool.submit(_fetch_page, since_iso, p, page_size=page_size, timeout=timeout) for p in range(2, total_pages + 1)]):
            all_rows.extend(fut.result()[0])
    return all_rows


def _choose_since_iso(existing: Sequence[dict[str, Any]], *, force_full: bool = False) -> tuple[str, str]:
    if not force_full and len(existing) >= MIN_FULL_ROWS:
        try:
            last_dt = datetime.strptime(max(norm_d8(r.get("date")) for r in existing), "%Y%m%d").date()
            return (last_dt - timedelta(days=INCR_OVERLAP_DAYS)).isoformat(), "incremental"
        except ValueError:
            pass
    return (date.today() - timedelta(days=FULL_LOOKBACK_DAYS)).isoformat(), "full"


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description="全市场龙虎榜日汇总（东财公开数据中心，免 Key）")
    for opt, kw in (("--data-dir", {"default": None}), ("--out", {"default": None}), ("--full", {"action": "store_true"}), ("--dry-run", {"action": "store_true"}), ("--timeout", {"type": float, "default": DEFAULT_TIMEOUT})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)

    primary = Path(args.data_dir).expanduser().resolve() / "panel_v2" / "thermometer" / "dragon_market_series.json" if args.data_dir else SERIES_FILE
    doc_old = read_json(primary)
    existing = [r for r in ((doc_old.get("series") if isinstance(doc_old, dict) else []) or []) if isinstance(r, dict) and norm_d8(r.get("date"))]
    since_iso, mode = _choose_since_iso(existing, force_full=bool(args.full))
    t0 = time.perf_counter()
    raw_rows = fetch_eastmoney_dragon(since_iso, timeout=float(args.timeout))
    incoming = aggregate_dragon_rows(raw_rows)
    if not incoming and not existing:
        raise SystemExit("东财龙虎榜返回空序列，无法落盘")

    series = merge_series(existing, incoming, keep_max=KEEP_MAX_ROWS)
    last = series[-1]
    print(f"[dragon_market_daily] mode={mode} since={since_iso} raw={len(raw_rows)} days={len(series)} ({series[0]['date']}..{last['date']}) 最新净买={last.get('net_yi')}亿 (n={last.get('n')}) elapsed={round(time.perf_counter() - t0, 2)}s")
    if args.dry_run:
        print("dry-run：不写文件")
        return 0
    doc = {
        "meta": {
            "source": f"eastmoney:{REPORT_NAME}（公开免 Key，按日去重汇总）",
            "caliber": "按 (trade_date, SECURITY_CODE) 去重，优先 1 日上榜行、无 1 日行时回退 3 日行；net_sum 为当日全市场去重后龙虎榜净买额合计（元），net_yi = net_sum / 1e8",
            "mode": mode, "rows": len(series), "first": series[0]["date"], "last": last["date"], "updated_at": now_str(),
        },
        "series": series,
    }
    for tgt in dict.fromkeys([primary] + ([Path(args.out).expanduser().resolve()] if args.out else [])):
        write_json_atomic(tgt, doc, compact=True)
        print(f"已写 {tgt}（{len(series)} 日，最新 {last['date']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
