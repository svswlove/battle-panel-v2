# -*- coding: utf-8 -*-
"""全市场龙虎榜日汇总序列 · 温度计资金维度免费回退源（东财公开数据中心，免 Key）。"""
from __future__ import annotations

import argparse, json, math, os, sys, time, urllib.parse, urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Sequence

PANEL_DIR = Path(__file__).resolve().parents[2]
_ep = lambda k, d: Path(os.environ[k]).expanduser().resolve() if os.environ.get(k) else d
WS = _ep("PANEL_V2_WS", PANEL_DIR.parents[1])
DATA_DIR = _ep("PANEL_V2_DATA_DIR", WS / "data")
_OUT_ROOT = _ep("PANEL_V2_OUT_DIR", DATA_DIR / "panel_v2")
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "dragon_market_series.json"

EASTMONEY_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORT_NAME = "RPT_DAILYBILLBOARD_DETAILSNEW"
COLUMNS = "SECURITY_CODE,TRADE_DATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,EXPLANATION"
PAGE_SIZE, FULL_LOOKBACK_DAYS, INCR_OVERLAP_DAYS = 500, 420, 7
MIN_FULL_ROWS, KEEP_MAX_ROWS, DEFAULT_WORKERS, DEFAULT_TIMEOUT = 250, 420, 4, 12.0
MULTI_DAY_TOKENS = ("连续三个交易日", "三个交易日", "3个交易日")


def _as_float(v: Any) -> float | None:
    try:
        out = None if (v is None or v == "" or isinstance(v, bool)) else float(v)
    except (TypeError, ValueError):
        return None
    return None if (out is None or math.isnan(out) or math.isinf(out)) else out


def _norm_date8(raw: Any) -> str:
    s = str(raw or "").strip()[:10].replace("-", "").replace("/", "")
    return s if len(s) == 8 and s.isdigit() else ""


def _date8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"


def _is_multi_day_reason(explanation: Any) -> bool:
    txt = str(explanation or "")
    return any(tok in txt for tok in MULTI_DAY_TOKENS)


def aggregate_dragon_rows(raw_rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """把东财龙虎榜原始明细行按 `(date8, SECURITY_CODE)` 去重（优先 1 日行）并按日汇总。"""
    grouped: dict[str, dict[str, dict[str, list[dict[str, Any]]]]] = defaultdict(lambda: defaultdict(lambda: {"one": [], "multi": []}))
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        d8, code = _norm_date8(r.get("TRADE_DATE") or r.get("date")), str(r.get("SECURITY_CODE") or r.get("code") or "").strip()
        if d8 and code:
            grouped[d8][code]["multi" if _is_multi_day_reason(r.get("EXPLANATION")) else "one"].append(r)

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
            if isinstance(row, dict) and (d8 := _norm_date8(row.get("date"))):
                by_date[d8] = {**row, "date": d8}
    merged = [by_date[d] for d in sorted(by_date)]
    return merged[-keep_max:] if keep_max > 0 and len(merged) > keep_max else merged


def _build_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fetch_page(since_iso: str, page: int, *, page_size: int = PAGE_SIZE, timeout: float = DEFAULT_TIMEOUT, retries: int = 2) -> tuple[list[dict[str, Any]], int]:
    params = urllib.parse.urlencode({
        "reportName": REPORT_NAME, "columns": COLUMNS, "filter": f"(TRADE_DATE>='{since_iso}')",
        "pageNumber": str(page), "pageSize": str(page_size), "sortTypes": "-1,1", "sortColumns": "TRADE_DATE,SECURITY_CODE",
    })
    url, opener, last_err = f"{EASTMONEY_URL}?{params}", _build_opener(), None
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


def _load_existing(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        rows = doc.get("series") if isinstance(doc, dict) else []
        return [r for r in (rows or []) if isinstance(r, dict) and _norm_date8(r.get("date"))]
    except (OSError, ValueError):
        return []


def _choose_since_iso(existing: Sequence[dict[str, Any]], *, force_full: bool = False) -> tuple[str, str]:
    if not force_full and len(existing) >= MIN_FULL_ROWS:
        try:
            last_dt = datetime.strptime(max(_norm_date8(r.get("date")) for r in existing), "%Y%m%d").date()
            return (last_dt - timedelta(days=INCR_OVERLAP_DAYS)).isoformat(), "incremental"
        except ValueError:
            pass
    return (date.today() - timedelta(days=FULL_LOOKBACK_DAYS)).isoformat(), "full"


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="全市场龙虎榜日汇总（东财公开数据中心，免 Key）")
    for opt, kw in (("--data-dir", {"default": None}), ("--out", {"default": None}), ("--full", {"action": "store_true"}), ("--dry-run", {"action": "store_true"}), ("--timeout", {"type": float, "default": DEFAULT_TIMEOUT})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)

    primary = Path(args.data_dir).expanduser().resolve() / "panel_v2" / "thermometer" / "dragon_market_series.json" if args.data_dir else SERIES_FILE
    existing = _load_existing(primary)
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
            "mode": mode, "rows": len(series), "first": series[0]["date"], "last": last["date"],
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "series": series,
    }
    payload = json.dumps(doc, ensure_ascii=False)
    for tgt in dict.fromkeys([primary] + ([Path(args.out).expanduser().resolve()] if args.out else [])):
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tmp = tgt.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, tgt)
        print(f"已写 {tgt}（{len(series)} 日，最新 {last['date']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
