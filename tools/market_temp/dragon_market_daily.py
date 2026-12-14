# -*- coding: utf-8 -*-
"""全市场龙虎榜日汇总序列 · 温度计资金维度免费回退源（东财公开数据中心，免 Key）。

## 数据源与口径

- 接口：东方财富数据中心 `RPT_DAILYBILLBOARD_DETAILSNEW`（无需 API Key、免费公开）。
- 去重口径：按 `(trade_date, SECURITY_CODE)` 分组：
  1. 优先保留「1 日上榜」记录（`EXPLANATION` 不含「连续三个交易日」「三个交易日」「3个交易日」）；
  2. 仅当某股当日只有 3 日榜时回退保留其 3 日记录；
  3. 同股同日同优先级若因多个上榜原因重复出现，只取首条有效 `BILLBOARD_NET_AMT`（实测同股多因净买额一致），不重复加总。
- 汇总字段（按交易日升序）：
  - `date`：`YYYYMMDD`
  - `net_sum`：当日去重后全市场龙虎榜净买额合计（元，与 `hithink_*_dragon.json` 单位一致）
  - `net_yi`：`net_sum / 1e8`（亿元，保留 4 位小数）
  - `buy_yi` / `sell_yi`：买入/卖出合计（亿元）
  - `n`：当日去重后上榜股票家数
  - `n_net`：有有效净买额的股票家数
  - `source`：`"eastmoney:lhb"`
- 口径隔离原则：本产物独立落盘至 `data/panel_v2/thermometer/dragon_market_series.json`，
  温度计在存在新鲜 `hithink_*_dragon.json` 时仍优先用 `hithink`；无 `hithink`（如新用户便携版）时
  自动整段切换至本序列算 250 日分位，绝不把两个源混在同一窗口。

## 用法

```powershell
python projects/panel-v2/tools/market_temp/dragon_market_daily.py
python projects/panel-v2/tools/market_temp/dragon_market_daily.py --data-dir D:\\d
python projects/panel-v2/tools/market_temp/dragon_market_daily.py --full --dry-run
```
"""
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
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

PANEL_DIR = Path(__file__).resolve().parents[2]
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else PANEL_DIR.parents[1]
DATA_DIR = (
    Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_DATA_DIR")
    else (WS / "data")
)
_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (DATA_DIR / "panel_v2")
)
OUT_DIR = _OUT_ROOT / "thermometer"
SERIES_FILE = OUT_DIR / "dragon_market_series.json"

EASTMONEY_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
REPORT_NAME = "RPT_DAILYBILLBOARD_DETAILSNEW"
COLUMNS = "SECURITY_CODE,TRADE_DATE,BILLBOARD_NET_AMT,BILLBOARD_BUY_AMT,BILLBOARD_SELL_AMT,EXPLANATION"
PAGE_SIZE = 500
FULL_LOOKBACK_DAYS = 420
INCR_OVERLAP_DAYS = 7
MIN_FULL_ROWS = 250
KEEP_MAX_ROWS = 420
DEFAULT_WORKERS = 4
DEFAULT_TIMEOUT = 12.0
MULTI_DAY_TOKENS: Tuple[str, ...] = ("连续三个交易日", "三个交易日", "3个交易日")


def _as_float(v: Any) -> Optional[float]:
    if v is None or v == "" or isinstance(v, bool):
        return None
    try:
        out = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(out) or math.isinf(out):
        return None
    return out


def _norm_date8(raw: Any) -> str:
    s = str(raw or "").strip()[:10].replace("-", "").replace("/", "")
    return s if len(s) == 8 and s.isdigit() else ""


def _date8_to_iso(d8: str) -> str:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"


def _is_multi_day_reason(explanation: Any) -> bool:
    txt = str(explanation or "")
    return any(tok in txt for tok in MULTI_DAY_TOKENS)


def aggregate_dragon_rows(raw_rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """把东财龙虎榜原始明细行去重并按日汇总（纯函数，无 IO）。

    去重规则：同一 `(date8, SECURITY_CODE)` 优先取 1 日上榜行；仅当无 1 日行时回退取 3 日行；
    同优先级取首条有效净买额，避免多上榜原因导致重复加总。
    """
    # grouped[date8][code] = {"one": [rows...], "multi": [rows...]}
    grouped: Dict[str, Dict[str, Dict[str, List[Dict[str, Any]]]]] = defaultdict(
        lambda: defaultdict(lambda: {"one": [], "multi": []})
    )
    for r in raw_rows:
        if not isinstance(r, dict):
            continue
        d8 = _norm_date8(r.get("TRADE_DATE") or r.get("date"))
        code = str(r.get("SECURITY_CODE") or r.get("code") or "").strip()
        if not d8 or not code:
            continue
        bucket = "multi" if _is_multi_day_reason(r.get("EXPLANATION")) else "one"
        grouped[d8][code][bucket].append(r)

    out: List[Dict[str, Any]] = []
    for d8 in sorted(grouped):
        by_code = grouped[d8]
        net_vals: List[float] = []
        buy_vals: List[float] = []
        sell_vals: List[float] = []
        for code in sorted(by_code):
            cands = by_code[code]["one"] or by_code[code]["multi"]
            picked = None
            for row in cands:
                if _as_float(row.get("BILLBOARD_NET_AMT")) is not None:
                    picked = row
                    break
            if picked is None:
                continue
            net = _as_float(picked.get("BILLBOARD_NET_AMT"))
            buy = _as_float(picked.get("BILLBOARD_BUY_AMT"))
            sell = _as_float(picked.get("BILLBOARD_SELL_AMT"))
            if net is not None:
                net_vals.append(net)
            if buy is not None:
                buy_vals.append(buy)
            if sell is not None:
                sell_vals.append(sell)
        net_sum = sum(net_vals) if net_vals else None
        out.append({
            "date": d8,
            "net_sum": round(net_sum, 2) if net_sum is not None else None,
            "net_yi": round(net_sum / 1e8, 4) if net_sum is not None else None,
            "buy_yi": round(sum(buy_vals) / 1e8, 4) if buy_vals else None,
            "sell_yi": round(sum(sell_vals) / 1e8, 4) if sell_vals else None,
            "n": len(by_code),
            "n_net": len(net_vals),
            "source": "eastmoney:lhb",
        })
    return out


def merge_series(
    existing: Sequence[Dict[str, Any]],
    incoming: Sequence[Dict[str, Any]],
    *,
    keep_max: int = KEEP_MAX_ROWS,
) -> List[Dict[str, Any]]:
    """按日期合并已有序列与新拉取序列（新数据覆盖同日旧数据），按日升序并截断至最近 keep_max 日。"""
    by_date: Dict[str, Dict[str, Any]] = {}
    for row in existing:
        if isinstance(row, dict):
            d8 = _norm_date8(row.get("date"))
            if d8:
                r2 = dict(row)
                r2["date"] = d8
                by_date[d8] = r2
    for row in incoming:
        if isinstance(row, dict):
            d8 = _norm_date8(row.get("date"))
            if d8:
                r2 = dict(row)
                r2["date"] = d8
                by_date[d8] = r2
    merged = [by_date[d] for d in sorted(by_date)]
    if keep_max > 0 and len(merged) > keep_max:
        merged = merged[-keep_max:]
    return merged


def _build_opener() -> urllib.request.OpenerDirector:
    """直连东财，忽略本机失效 HTTP_PROXY/HTTPS_PROXY 环境变量。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _fetch_page(
    since_iso: str,
    page: int,
    *,
    page_size: int = PAGE_SIZE,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = 2,
) -> Tuple[List[Dict[str, Any]], int]:
    params = urllib.parse.urlencode({
        "reportName": REPORT_NAME,
        "columns": COLUMNS,
        "filter": f"(TRADE_DATE>='{since_iso}')",
        "pageNumber": str(page),
        "pageSize": str(page_size),
        "sortTypes": "-1,1",
        "sortColumns": "TRADE_DATE,SECURITY_CODE",
    })
    url = f"{EASTMONEY_URL}?{params}"
    opener = _build_opener()
    last_err: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                    "Referer": "https://data.eastmoney.com/",
                },
            )
            with opener.open(req, timeout=timeout) as resp:
                doc = json.loads(resp.read().decode("utf-8"))
            res = doc.get("result") or {}
            rows = res.get("data") or []
            pages = int(res.get("pages") or 1)
            return list(rows), max(1, pages)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
    raise RuntimeError(f"东财龙虎榜第 {page} 页拉取失败：{type(last_err).__name__}: {last_err}")


def fetch_eastmoney_dragon(
    since_iso: str,
    *,
    page_size: int = PAGE_SIZE,
    timeout: float = DEFAULT_TIMEOUT,
    workers: int = DEFAULT_WORKERS,
) -> List[Dict[str, Any]]:
    """拉取 since_iso（YYYY-MM-DD）至今的全部东财龙虎榜明细行。"""
    first_rows, total_pages = _fetch_page(since_iso, 1, page_size=page_size, timeout=timeout)
    if total_pages <= 1:
        return first_rows

    all_rows: List[Dict[str, Any]] = list(first_rows)
    max_workers = max(1, min(workers, total_pages - 1))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {
            pool.submit(_fetch_page, since_iso, p, page_size=page_size, timeout=timeout): p
            for p in range(2, total_pages + 1)
        }
        for fut in as_completed(futs):
            page_rows, _ = fut.result()
            all_rows.extend(page_rows)
    return all_rows


def _load_existing(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        rows = doc.get("series") if isinstance(doc, dict) else []
        return [r for r in (rows or []) if isinstance(r, dict) and _norm_date8(r.get("date"))]
    except (OSError, ValueError):
        return []


def _choose_since_iso(existing: Sequence[Dict[str, Any]], *, force_full: bool = False) -> Tuple[str, str]:
    today = date.today()
    if force_full or len(existing) < MIN_FULL_ROWS:
        since = (today - timedelta(days=FULL_LOOKBACK_DAYS)).isoformat()
        return since, "full"
    last8 = max(_norm_date8(r.get("date")) for r in existing)
    try:
        last_dt = datetime.strptime(last8, "%Y%m%d").date()
        since = (last_dt - timedelta(days=INCR_OVERLAP_DAYS)).isoformat()
        return since, "incremental"
    except ValueError:
        since = (today - timedelta(days=FULL_LOOKBACK_DAYS)).isoformat()
        return since, "full"


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="全市场龙虎榜日汇总（东财公开数据中心，免 Key）")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认推导 <data-dir>/panel_v2/thermometer/dragon_market_series.json）")
    ap.add_argument("--out", default=None, help="可选额外输出 JSON 路径")
    ap.add_argument("--full", action="store_true", help="强制拉取近 420 自然日全量序列")
    ap.add_argument("--dry-run", action="store_true", help="只拉取并打印汇总，不写文件")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="单页请求超时秒数（默认 12）")
    args = ap.parse_args(argv)

    if args.data_dir:
        primary_file = Path(args.data_dir).expanduser().resolve() / "panel_v2" / "thermometer" / "dragon_market_series.json"
    else:
        primary_file = SERIES_FILE

    existing = _load_existing(primary_file)
    since_iso, mode = _choose_since_iso(existing, force_full=bool(args.full))

    t0 = time.perf_counter()
    raw_rows = fetch_eastmoney_dragon(since_iso, timeout=float(args.timeout))
    incoming = aggregate_dragon_rows(raw_rows)
    if not incoming and not existing:
        raise SystemExit("东财龙虎榜返回空序列，无法落盘")

    series = merge_series(existing, incoming, keep_max=KEEP_MAX_ROWS)
    elapsed = round(time.perf_counter() - t0, 2)
    last = series[-1]
    print(
        f"[dragon_market_daily] mode={mode} since={since_iso} raw={len(raw_rows)} "
        f"days={len(series)} ({series[0]['date']}..{last['date']}) "
        f"最新净买={last.get('net_yi')}亿 (n={last.get('n')}) elapsed={elapsed}s"
    )

    if args.dry_run:
        print("dry-run：不写文件")
        return 0

    doc = {
        "meta": {
            "source": f"eastmoney:{REPORT_NAME}（公开免 Key，按日去重汇总）",
            "caliber": (
                "按 (trade_date, SECURITY_CODE) 去重，优先 1 日上榜行、无 1 日行时回退 3 日行；"
                "net_sum 为当日全市场去重后龙虎榜净买额合计（元），net_yi = net_sum / 1e8"
            ),
            "mode": mode,
            "rows": len(series),
            "first": series[0]["date"],
            "last": last["date"],
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "series": series,
    }

    targets = [primary_file]
    if args.out:
        extra = Path(args.out).expanduser().resolve()
        if extra != primary_file:
            targets.append(extra)

    payload = json.dumps(doc, ensure_ascii=False)
    for tgt in targets:
        tgt.parent.mkdir(parents=True, exist_ok=True)
        tmp = tgt.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, tgt)
        print(f"已写 {tgt}（{len(series)} 日，最新 {last['date']}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
