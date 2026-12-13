# -*- coding: utf-8 -*-
"""tools/data_sources/build_etf_snapshot.py · 开源独立版 ETF 日度快照生成器（纯标准库顶层 + 延迟导入 eltdx）。

产出：`{panel_dir}/etf_snapshot_latest.json`，字段与 `app/plugins/selection/etf.py::ETF_ROW_FIELDS`
完全同构，使独立部署下选股页「ETF」模式开箱即用。

用法：
  python tools/data_sources/build_etf_snapshot.py --data-dir D:\\mydata --panel-dir D:\\mydata\\panel
  python tools/data_sources/build_etf_snapshot.py --limit 300 --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = Path(os.environ.get("PANEL_V2_DATA_DIR") or (WS / "data"))

TZ_SH = dt.timezone(dt.timedelta(hours=8))

_NON_STOCK_KW = ("货币", "添益", "日利", "银华日", "华宝添", "国债", "政金债", "城投债", "短融", "可转债", "信用债", "地方债", "基准债", "黄金", "白银", "豆粕", "原油", "有色期货", "能化")
_CROSS_KW = ("纳指", "纳斯达克", "标普", "道琼斯", "日经", "德国", "法国", "沙特", "印度", "亚太", "恒生", "港股", "H股", "中概", "香港", "海外", "全球", "东南亚", "美国", "美股", "欧美")
_BROAD_KW = ("300", "500", "1000", "2000", "50ETF", "上证50", "上证180", "上证指数", "深证", "创业板", "科创50", "科创100", "科创200", "科创综指", "双创", "A50", "A500", "中证A", "中证全指", "红利", "价值", "成长", "央企", "国企", "MSCI", "北证")


def _now_str() -> str:
    return dt.datetime.now(TZ_SH).strftime("%Y-%m-%d %H:%M:%S")


def _classify_etf(name: str) -> Tuple[str, str, bool]:
    """返回 `(cat, sub, is_stock_etf)`。"""
    nm = str(name or "").strip()
    if any(k in nm for k in _NON_STOCK_KW):
        return "非股ETF", "货币/债券/商品", False
    if any(k in nm for k in _CROSS_KW):
        return "跨境", "跨境", True
    if any(k in nm for k in _BROAD_KW):
        return "宽基", "宽基", True
    return "行业主题", "行业主题", True


def _etf_full_code(code6: str) -> str:
    c = str(code6).strip().zfill(6)
    return ("sh" + c) if c.startswith(("5", "6")) else ("sz" + c)


def _load_etf_universe(data_dir: Path, log=print) -> Dict[str, str]:
    sn_path = data_dir / "stock_names.json"
    if sn_path.is_file():
        try:
            doc = json.loads(sn_path.read_text(encoding="utf-8"))
            etfs = doc.get("etfs")
            if isinstance(etfs, dict) and etfs:
                return {str(k).zfill(6): str(v).strip() for k, v in etfs.items() if len(str(k).strip()) == 6}
        except Exception:  # noqa: BLE001
            pass
    from eltdx import TdxClient  # noqa: PLC0415

    out: Dict[str, str] = {}
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        for market in ("sh", "sz"):
            for r in cli.codes.etfs(market) or ():
                c = str(getattr(r, "code", "") or "").strip()
                n = str(getattr(r, "name", "") or "").strip()
                if len(c) == 6 and c.isdigit() and n:
                    out[c] = n
    log(f"[etf_snapshot] 从 eltdx 拉取 ETF 清单 {len(out)} 只")
    return out


def _compute_row_from_bars(full_code: str, name: str, cat: str, sub: str, bars: Sequence[Any]) -> Optional[Dict[str, Any]]:
    if not bars or len(bars) < 2:
        return None
    closes: List[float] = []
    highs: List[float] = []
    amts: List[float] = []
    dates: List[str] = []
    for b in bars:
        c = float(getattr(b, "close", 0) or 0)
        h = float(getattr(b, "high", 0) or 0) or c
        a = float(getattr(b, "amount", 0) or 0)
        t = getattr(b, "time", None)
        d8 = t.strftime("%Y%m%d") if hasattr(t, "strftime") else str(getattr(b, "date", ""))[:8]
        if c <= 0 or not d8:
            continue
        closes.append(c)
        highs.append(h)
        amts.append(a)
        dates.append(d8)
    n = len(closes)
    if n < 2 or closes[-2] <= 0:
        return None
    c_now = closes[-1]
    amt_now = amts[-1]
    if amt_now <= 0:
        return None
    pct = round((c_now / closes[-2] - 1.0) * 100.0, 2)
    pct5 = round((c_now / closes[-6] - 1.0) * 100.0, 2) if n >= 6 and closes[-6] > 0 else None
    pct20 = round((c_now / closes[-21] - 1.0) * 100.0, 2) if n >= 21 and closes[-21] > 0 else None
    ma20 = (sum(closes[-20:]) / 20.0) if n >= 20 else None
    above_ma20 = round((c_now / ma20 - 1.0) * 100.0, 2) if (ma20 and ma20 > 0) else None
    hi60 = max(highs[-60:]) if n >= 5 else None
    dist_hi60 = round((c_now / hi60 - 1.0) * 100.0, 2) if (hi60 and hi60 > 0) else None

    prev_amts = [x for x in amts[-21:-1] if x > 0]
    avg20_amt = (sum(prev_amts) / len(prev_amts)) if len(prev_amts) >= 5 else None
    ratio = round(amt_now / avg20_amt, 4) if (avg20_amt and avg20_amt > 0) else None

    split_suspect = False
    for i in range(max(1, n - 20), n):
        if closes[i - 1] > 0 and abs(closes[i] / closes[i - 1] - 1.0) > 0.50:
            split_suspect = True
            break

    return {
        "code": full_code,
        "name": name,
        "cat": cat,
        "sub": sub,
        "date": dates[-1],
        "close": round(c_now, 4),
        "pct": pct,
        "amount": round(amt_now, 2),
        "avg20_amount": round(avg20_amt, 2) if avg20_amt is not None else None,
        "ratio": ratio,
        "pct5": pct5,
        "pct20": pct20,
        "above_ma20": above_ma20,
        "dist_hi60": dist_hi60,
        "split_suspect": split_suspect,
        "tail30_ratio": None,
        "premium": None,
        "share": None,
        "sector": None,
        "sector_code": None,
    }


def build_etf_snapshot(
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    out_path: Optional[Path] = None,
    max_etfs: int = 320,
    workers: int = 6,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    """拉取活跃股票型 ETF 快照并按成交额精选前 N 只拉日线，写 `etf_snapshot_latest.json`。"""
    t0 = time.time()
    ddir = Path(data_dir).expanduser().resolve()
    pdir = Path(panel_dir).expanduser().resolve() if panel_dir else (ddir / "panel")
    target = Path(out_path).expanduser().resolve() if out_path else (pdir / "etf_snapshot_latest.json")

    from eltdx import TdxClient  # noqa: PLC0415

    etf_map = _load_etf_universe(ddir, log=log)
    stock_etfs: List[Tuple[str, str, str, str]] = []
    non_stock = 0
    by_cat_uni: Dict[str, int] = {}
    for c6, nm in etf_map.items():
        cat, sub, is_stk = _classify_etf(nm)
        if not is_stk:
            non_stock += 1
            continue
        stock_etfs.append((_etf_full_code(c6), nm, cat, sub))
        by_cat_uni[cat] = by_cat_uni.get(cat, 0) + 1

    # 先批量快照按成交额排序，优先覆盖全市场最活跃 ETF（320 只已覆盖 >98% 股票 ETF 成交额，耗时仅 ~8s）
    amt_by_fc: Dict[str, float] = {}
    all_fcs = [x[0] for x in stock_etfs]
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        for i in range(0, len(all_fcs), 80):
            try:
                snaps = cli.quotes.get_snapshots(all_fcs[i:i + 80]) or []
            except Exception:  # noqa: BLE001
                continue
            for s in snaps:
                fc = str(getattr(s, "full_code", "") or "").lower()
                amt = float(getattr(s, "amount", 0) or 0)
                if fc and amt > 0:
                    amt_by_fc[fc] = amt

    ranked = sorted(stock_etfs, key=lambda x: amt_by_fc.get(x[0], 0.0), reverse=True)
    picked = [x for x in ranked if amt_by_fc.get(x[0], 0.0) > 0][:max_etfs]
    if not picked:
        picked = ranked[:min(max_etfs, 120)]

    # 分片并发拉取 65 根日线
    rows: List[Dict[str, Any]] = []
    chunks: List[List[Tuple[str, str, str, str]]] = []
    n_workers = max(1, min(workers, len(picked)))
    step = max(1, (len(picked) + n_workers - 1) // n_workers)
    for i in range(0, len(picked), step):
        chunks.append(picked[i:i + step])

    def _worker(chunk: List[Tuple[str, str, str, str]]) -> List[Dict[str, Any]]:
        local_rows: List[Dict[str, Any]] = []
        with TdxClient(timeout=15, probe_hosts=False) as cli:
            for fc, nm, cat, sub in chunk:
                try:
                    ser = cli.bars.get(fc, period="day", count=65)
                    bars = getattr(ser, "bars", ()) or ()
                    row = _compute_row_from_bars(fc, nm, cat, sub, bars)
                    if row is not None:
                        local_rows.append(row)
                except Exception:  # noqa: BLE001
                    continue
        return local_rows

    with ThreadPoolExecutor(max_workers=len(chunks) or 1) as ex:
        futs = [ex.submit(_worker, ch) for ch in chunks]
        for f in as_completed(futs):
            try:
                rows.extend(f.result())
            except Exception:  # noqa: BLE001
                continue

    rows.sort(key=lambda r: -(r.get("amount") or 0.0))
    latest_date = max((r["date"] for r in rows), default=dt.datetime.now(TZ_SH).strftime("%Y%m%d"))
    gen_at = _now_str()
    doc: Dict[str, Any] = {
        "date": latest_date,
        "generated_at": gen_at,
        "meta": {
            "generator": "tools/data_sources/build_etf_snapshot.py",
            "source": "eltdx: bars.get(period=day) (open-source)",
            "date": latest_date,
            "generated_at": gen_at,
            "universe": {
                "etf_total": len(etf_map),
                "stock": len(stock_etfs),
                "non_stock": non_stock,
                "by_cat": by_cat_uni,
            },
            "coverage": {"rows": len(rows), "sampled_active": len(picked)},
            "warnings": [],
        },
        "fields": [
            "code", "name", "cat", "sub", "date", "close", "pct", "amount",
            "avg20_amount", "ratio", "pct5", "pct20", "above_ma20", "dist_hi60",
            "split_suspect", "tail30_ratio", "premium", "share", "sector", "sector_code",
        ],
        "rows": rows,
    }

    if not dry_run and rows:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)

    log(f"[etf_snapshot] 完成（{time.time() - t0:.1f}s）：date={latest_date} rows={len(rows)} / {len(stock_etfs)} dry_run={dry_run}")
    return doc


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="开源独立版 ETF 日度快照生成器（eltdx 源）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录")
    ap.add_argument("--panel-dir", default=None, help="面板目录（默认 <data-dir>/panel）")
    ap.add_argument("--out", default=None, help="输出路径（默认 <panel-dir>/etf_snapshot_latest.json）")
    ap.add_argument("--limit", type=int, default=320, help="按成交额取前 N 只活跃股票 ETF（默认 320）")
    ap.add_argument("--workers", type=int, default=6, help="并发线程数（默认 6）")
    ap.add_argument("--dry-run", action="store_true", help="只算不落盘")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel")
    out_path = Path(args.out).expanduser().resolve() if args.out else (panel_dir / "etf_snapshot_latest.json")
    try:
        doc = build_etf_snapshot(
            data_dir, panel_dir, out_path=out_path, max_etfs=args.limit, workers=args.workers, dry_run=args.dry_run
        )
        return 0 if doc.get("rows") else 1
    except Exception as exc:  # noqa: BLE001
        print(f"[etf_snapshot] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
