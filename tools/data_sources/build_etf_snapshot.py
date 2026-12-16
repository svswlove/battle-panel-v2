# -*- coding: utf-8 -*-
"""tools/data_sources/build_etf_snapshot.py · 开源独立版 ETF 日度快照生成器（eltdx 源）。"""
from __future__ import annotations

import argparse, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    from . import _util as _u
except ImportError:
    import _util as _u

ROOT, TZ_SH = _u.ROOT, _u.TZ_SH
WS, DATA_DIR_DEFAULT = _u.default_ws(), _u.default_data_dir()
_NON_STOCK_KW = ("货币", "添益", "日利", "银华日", "华宝添", "国债", "政金债", "城投债", "短融", "可转债", "信用债", "地方债", "基准债", "黄金", "白银", "豆粕", "原油", "有色期货", "能化")
_CROSS_KW = ("纳指", "纳斯达克", "标普", "道琼斯", "日经", "德国", "法国", "沙特", "印度", "亚太", "恒生", "港股", "H股", "中概", "香港", "海外", "全球", "东南亚", "美国", "美股", "欧美")
_BROAD_KW = ("300", "500", "1000", "2000", "50ETF", "上证50", "上证180", "上证指数", "深证", "创业板", "科创50", "科创100", "科创200", "科创综指", "双创", "A50", "A500", "中证A", "中证全指", "红利", "价值", "成长", "央企", "国企", "MSCI", "北证")
_FIELDS = ["code", "name", "cat", "sub", "date", "close", "pct", "amount", "avg20_amount", "ratio", "pct5", "pct20", "above_ma20", "dist_hi60", "split_suspect", "tail30_ratio", "premium", "share", "sector", "sector_code"]

def _classify_etf(name: str) -> Tuple[str, str, bool]:
    nm = str(name or "").strip()
    for kws, res in ((_NON_STOCK_KW, ("非股ETF", "货币/债券/商品", False)), (_CROSS_KW, ("跨境", "跨境", True)), (_BROAD_KW, ("宽基", "宽基", True))):
        if any(k in nm for k in kws):
            return res
    return "行业主题", "行业主题", True
def _etf_full_code(code6: str) -> str:
    c = str(code6).strip().zfill(6)
    return ("sh" if c.startswith(("5", "6")) else "sz") + c
def _load_etf_universe(data_dir: Path, log=print) -> Dict[str, str]:
    doc = _u.read_json_safe(data_dir / "stock_names.json") or {}
    if isinstance(etfs := doc.get("etfs") if isinstance(doc, dict) else None, dict) and etfs:
        return {str(k).zfill(6): str(v).strip() for k, v in etfs.items() if len(str(k).strip()) == 6}
    from eltdx import TdxClient  # noqa: PLC0415
    out: Dict[str, str] = {}
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        for mkt in ("sh", "sz"):
            for r in cli.codes.etfs(mkt) or ():
                c, n = str(getattr(r, "code", "") or "").strip(), str(getattr(r, "name", "") or "").strip()
                if len(c) == 6 and c.isdigit() and n:
                    out[c] = n
    log(f"[etf_snapshot] 从 eltdx 拉取 ETF 清单 {len(out)} 只")
    return out

def _compute_row_from_bars(full_code: str, name: str, cat: str, sub: str, bars: Sequence[Any]) -> Optional[Dict[str, Any]]:
    if not bars or len(bars) < 2:
        return None
    pts = [(c, float(getattr(b, "high", 0) or 0) or c, float(getattr(b, "amount", 0) or 0), d8)
           for b in bars
           if (c := float(getattr(b, "close", 0) or 0)) > 0
           and (d8 := (b.time.strftime("%Y%m%d") if hasattr(getattr(b, "time", None), "strftime") else str(getattr(b, "date", ""))[:8]))]
    if len(pts) < 2 or pts[-2][0] <= 0 or pts[-1][2] <= 0:
        return None
    closes, highs, amts, dates = zip(*pts)
    n, c_now, amt_now = len(closes), closes[-1], amts[-1]
    ma20, hi60 = ((sum(closes[-20:]) / 20.0) if n >= 20 else None), (max(highs[-60:]) if n >= 5 else None)
    prev_amts = [x for x in amts[-21:-1] if x > 0]
    avg20 = (sum(prev_amts) / len(prev_amts)) if len(prev_amts) >= 5 else None
    return {
        "code": full_code, "name": name, "cat": cat, "sub": sub, "date": dates[-1], "close": round(c_now, 4),
        "pct": round((c_now / closes[-2] - 1.0) * 100.0, 2), "amount": round(amt_now, 2),
        "avg20_amount": round(avg20, 2) if avg20 is not None else None, "ratio": round(amt_now / avg20, 4) if (avg20 and avg20 > 0) else None,
        "pct5": round((c_now / closes[-6] - 1.0) * 100.0, 2) if n >= 6 and closes[-6] > 0 else None,
        "pct20": round((c_now / closes[-21] - 1.0) * 100.0, 2) if n >= 21 and closes[-21] > 0 else None,
        "above_ma20": round((c_now / ma20 - 1.0) * 100.0, 2) if (ma20 and ma20 > 0) else None,
        "dist_hi60": round((c_now / hi60 - 1.0) * 100.0, 2) if (hi60 and hi60 > 0) else None,
        "split_suspect": any(closes[i - 1] > 0 and abs(closes[i] / closes[i - 1] - 1.0) > 0.50 for i in range(max(1, n - 20), n)),
        "tail30_ratio": None, "premium": None, "share": None, "sector": None, "sector_code": None,
    }

def build_etf_snapshot(data_dir: Path, panel_dir: Optional[Path] = None, *, out_path: Optional[Path] = None, max_etfs: int = 320, workers: int = 6, dry_run: bool = False, log=print) -> Dict[str, Any]:
    t0, ddir = time.time(), Path(data_dir).expanduser().resolve()
    pdir = _u.resolve_path(str(panel_dir) if panel_dir else None, ddir / "panel")
    target = _u.resolve_path(str(out_path) if out_path else None, pdir / "etf_snapshot_latest.json")
    from eltdx import TdxClient  # noqa: PLC0415
    etf_map, stock_etfs, non_stock, by_cat = _load_etf_universe(ddir, log=log), [], 0, {}
    for c6, nm in etf_map.items():
        cat, sub, is_stk = _classify_etf(nm)
        if not is_stk:
            non_stock += 1
        else:
            stock_etfs.append((_etf_full_code(c6), nm, cat, sub))
            by_cat[cat] = by_cat.get(cat, 0) + 1
    amt_by_fc: Dict[str, float] = {}
    all_fcs = [x[0] for x in stock_etfs]
    with TdxClient(timeout=15, probe_hosts=False) as cli:
        for i in range(0, len(all_fcs), 80):
            try:
                for s in cli.quotes.get_snapshots(all_fcs[i:i + 80]) or ():
                    if (fc := str(getattr(s, "full_code", "") or "").lower()) and (amt := float(getattr(s, "amount", 0) or 0)) > 0:
                        amt_by_fc[fc] = amt
            except Exception:  # noqa: BLE001
                continue
    ranked = sorted(stock_etfs, key=lambda x: amt_by_fc.get(x[0], 0.0), reverse=True)
    picked = [x for x in ranked if amt_by_fc.get(x[0], 0.0) > 0][:max_etfs] or ranked[:min(max_etfs, 120)]
    nw = max(1, min(workers, len(picked)))
    step = max(1, (len(picked) + nw - 1) // nw)
    chunks = [picked[i:i + step] for i in range(0, len(picked), step)]

    def _worker(chunk):
        out = []
        with TdxClient(timeout=15, probe_hosts=False) as cli:
            for fc, nm, cat, sub in chunk:
                try:
                    if (row := _compute_row_from_bars(fc, nm, cat, sub, getattr(cli.bars.get(fc, period="day", count=65), "bars", ()) or ())) is not None:
                        out.append(row)
                except Exception:  # noqa: BLE001
                    continue
        return out

    rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=len(chunks) or 1) as ex:
        for f in as_completed([ex.submit(_worker, ch) for ch in chunks]):
            try:
                rows.extend(f.result())
            except Exception:  # noqa: BLE001
                continue
    rows.sort(key=lambda r: -(r.get("amount") or 0.0))
    latest_date, gen_at = max((r["date"] for r in rows), default=_u.now_sh().strftime("%Y%m%d")), _u.now_str()
    doc: Dict[str, Any] = {
        "date": latest_date, "generated_at": gen_at,
        "meta": {"generator": "tools/data_sources/build_etf_snapshot.py", "source": "eltdx: bars.get(period=day) (open-source)",
                 "date": latest_date, "generated_at": gen_at,
                 "universe": {"etf_total": len(etf_map), "stock": len(stock_etfs), "non_stock": non_stock, "by_cat": by_cat},
                 "coverage": {"rows": len(rows), "sampled_active": len(picked)}, "warnings": []},
        "fields": list(_FIELDS), "rows": rows,
    }
    if not dry_run and rows:
        _u.write_json_atomic(target, doc, compact=True)
    log(f"[etf_snapshot] 完成（{time.time() - t0:.1f}s）：date={latest_date} rows={len(rows)}/{len(stock_etfs)}")
    return doc

def main(argv: Optional[Sequence[str]] = None) -> int:
    _u.utf8_stdout()
    ap = argparse.ArgumentParser(description="开源独立版 ETF 日度快照生成器（eltdx 源）")
    for opt, kw in (("--data-dir", {"default": str(DATA_DIR_DEFAULT)}), ("--panel-dir", {}), ("--out", {}),
                    ("--limit", {"type": int, "default": 320}), ("--workers", {"type": int, "default": 6}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    ddir = Path(args.data_dir).expanduser().resolve()
    pdir = _u.resolve_path(args.panel_dir, ddir / "panel")
    try:
        doc = build_etf_snapshot(ddir, pdir, out_path=_u.resolve_path(args.out, pdir / "etf_snapshot_latest.json"), max_etfs=args.limit, workers=args.workers, dry_run=args.dry_run)
        return 0 if doc.get("rows") else 1
    except Exception as exc:  # noqa: BLE001
        print(f"[etf_snapshot] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
