#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_panic_breadth.py · 恐慌广度公开仓独立数据生成器（复用 app/lib/panic_breadth.py）。"""
from __future__ import annotations

import argparse, datetime, importlib.util, os, sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

try:
    from . import _util as _u
except ImportError:
    import _util as _u

REPO, LIB_PATH, _PB_CACHE = _u.ROOT, _u.ROOT / "app" / "lib" / "panic_breadth.py", None
_NOTE = "恐慌广度=有效项250日滚动分位均值反向（低值=恐慌）；价三维=跌停占比/上涨占比/中位，量能仅作冰点区确认标签；limit_up/q_limit_up=涨停家数及其分位（展示项，不进合成分数）；仅面板展示，不接闸位/信号"
_ELTDX_META = {"caliber": "eltdx_standalone", "median_source": "eltdx:880009", "source": "eltdx:sh880005+sh880006+sh880009（零 vipdoc / 零本地库独立口径）"}
_KLINE_META = {"caliber": "kline_full", "median_source": "kline", "source": "kline:全A涨跌中位数（自算）| 880005+880006（vipdoc/eltdx 自动补齐）"}

def _norm_date8(raw: Optional[str]) -> str:
    if not raw:
        return datetime.datetime.now().strftime("%Y%m%d")
    digits = "".join(ch for ch in str(raw).strip() if ch.isdigit())
    if len(digits) != 8:
        raise ValueError(f"日期格式非法：{raw!r}")
    return digits
def load_panic_lib() -> Any:
    global _PB_CACHE
    if _PB_CACHE is not None:
        return _PB_CACHE
    if not LIB_PATH.is_file():
        raise FileNotFoundError(f"缺少随包口径库：{LIB_PATH}")
    spec = importlib.util.spec_from_file_location("_panel_v2_public_panic_breadth", LIB_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法为 {LIB_PATH} 建立 import spec")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    _PB_CACHE = mod
    return mod
def _has_valid_kline_db(pb_mod: Any, db_path: Path) -> bool:
    if not db_path.is_file():
        return False
    conn = None
    try:
        conn = _u.ro_connect(db_path)
        return _u.table_exists(conn, "kline") and len(pb_mod.build_calendar(conn, pb_mod.RAW_START)) >= int(pb_mod.MIN_SAMPLE)
    except Exception:  # noqa: BLE001
        return False
    finally:
        if conn is not None:
            conn.close()

def _choose_mode(mode: str, pb_mod: Any, db_path: Path) -> str:
    if mode == "eltdx":
        return "eltdx"
    has_db = _has_valid_kline_db(pb_mod, db_path)
    if mode == "kline" and not has_db:
        raise RuntimeError(f"kline 模式要求有效的 track_pool.db：{db_path}")
    return "kline" if has_db else "eltdx"
def _read_store(path: Path) -> Dict[str, Any]:
    doc = _u.read_json_safe(path)
    return doc if isinstance(doc, dict) and isinstance(doc.get("series"), list) else {"meta": {}, "series": []}
def _save_store(out_path: Path, doc: Dict[str, Any], pb_mod: Any, caliber_meta: Dict[str, Any]) -> Path:
    series = doc.get("series") or []
    doc.setdefault("meta", {}).update({
        "schema_version": "1.0.0", "document_type": "panic_breadth", "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window": pb_mod.WINDOW, "min_sample": pb_mod.MIN_SAMPLE, "count": len(series),
        "last": series[-1].get("date") if series else None, "note": _NOTE, **caliber_meta,
    })
    return _u.write_json_atomic(out_path, doc)
def _make_eltdx_row(pb_mod: Any, d: str, prev_d: str, b: Dict[str, Any], cur_c: Any, prev_c: Any, amt_prev: Any) -> Optional[Dict[str, Any]]:
    up, down = int(b.get("up") or 0), int(b.get("down") or 0)
    denom = up + down
    if denom <= 0 or not prev_c or cur_c is None:
        return None
    ld, lu, amt_cur = int(b.get("limit_down") or 0), b.get("limit_up"), b.get("amount")
    return {
        "date": d, "prev_cal": prev_d, "up": up, "down": down, "total": int(b.get("total") or denom),
        "limit_down": ld, "limit_up": int(lu) if lu is not None else None,
        "up_pct": round(up / denom * 100.0, 4), "limit_down_pct": round(ld / denom * 100.0, 4),
        "median_pct": round((float(cur_c) / float(prev_c) - 1.0) * 100.0, 4),
        "n": 0, "median_src": "eltdx:880009", "breadth_src": "eltdx",
        "amount": float(amt_cur) if amt_cur else None, "amount_kind": "actual" if amt_cur else None,
        "amount_prev": float(amt_prev) if amt_prev else None,
        "amount_ratio": pb_mod.volume_ratio(amt_cur, amt_prev), "amount_source": "eltdx:880005" if amt_cur else None,
    }

def build_eltdx_history(pb_mod: Any, count: int = 800, end8: Optional[str] = None) -> List[Dict[str, Any]]:
    bars, c9 = pb_mod.fetch_breadth_bars_eltdx(count=count) or {}, pb_mod.fetch_880009_daily(count=count) or {}
    dates = sorted(d for d in (set(bars) & set(c9)) if not end8 or str(d) <= str(end8))
    series = [row for i in range(1, len(dates))
              if (row := _make_eltdx_row(pb_mod, str(dates[i]), str(dates[i - 1]), bars.get(str(dates[i])) or {}, c9.get(str(dates[i])), c9.get(str(dates[i - 1])), (bars.get(str(dates[i - 1])) or {}).get("amount")))]
    pb_mod._attach_percentiles(series)
    return series
def append_eltdx_day(pb_mod: Any, out_path: Path, day8: str, count: int = 800, dry_run: bool = False) -> Dict[str, Any]:
    doc = _read_store(out_path)
    series = list(doc.get("series") or [])
    if series and str(series[-1].get("date")) == day8:
        return {"ok": True, "date": day8, "reason": "already", "panic": series[-1].get("panic")}
    if not series:
        fresh = build_eltdx_history(pb_mod, count=count, end8=day8)
        if not fresh:
            return {"ok": False, "date": day8, "reason": "no_data"}
        doc["series"] = fresh
        if not dry_run:
            _save_store(out_path, doc, pb_mod, _ELTDX_META)
        return {"ok": True, "date": fresh[-1]["date"], "reason": "rebuilt", "panic": fresh[-1].get("panic")}
    bars, c9, prev_d, row = pb_mod.fetch_breadth_bars_eltdx(count=count) or {}, pb_mod.fetch_880009_daily(count=count) or {}, str(series[-1]["date"]), None
    if day8 in bars and day8 in c9 and prev_d in c9 and c9[prev_d]:
        row = _make_eltdx_row(pb_mod, day8, prev_d, bars[day8], c9[day8], c9[prev_d], series[-1].get("amount") or (bars.get(prev_d) or {}).get("amount"))
    if row is None and day8 == datetime.datetime.now().strftime("%Y%m%d"):
        snap = pb_mod.fetch_880_snapshot() or {}
        if raw := (pb_mod.raw_from_snapshot(snap) if snap else None):
            row = {"date": day8, "prev_cal": prev_d, "up": raw["up"], "down": raw["down"], "total": raw["up"] + raw["down"],
                   "limit_down": raw["limit_down"], "limit_up": raw.get("limit_up"), "up_pct": raw["up_pct"],
                   "limit_down_pct": raw["limit_down_pct"], "median_pct": raw["median_pct"], "n": 0,
                   "median_src": "eltdx:880009", "breadth_src": "eltdx:snapshot", "amount": None, "amount_kind": None,
                   "amount_prev": series[-1].get("amount"), "amount_ratio": None, "amount_source": None}
    if row is None:
        return {"ok": False, "date": day8, "reason": "day_data_missing"}
    amt_win = [r["amount_ratio"] for r in series[-pb_mod.WINDOW:] if r.get("amount_ratio") is not None]
    row.update(pb_mod.score_row(series, row, amount_window=amt_win or None))
    series.append(row)
    doc["series"] = series
    if not dry_run:
        _save_store(out_path, doc, pb_mod, _ELTDX_META)
    return {"ok": True, "date": day8, "reason": "appended", "panic": row.get("panic")}
def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="恐慌广度公开仓独立数据生成器")
    g = ap.add_mutually_exclusive_group(required=True)
    for opt in ("--backfill", "--append", "--status"):
        g.add_argument(opt, action="store_true")
    for opt, kw in (("--date", {}), ("--data-dir", {}), ("--out", {}), ("--mode", {"choices": ("auto", "kline", "eltdx"), "default": "auto"}),
                    ("--count", {"type": int, "default": 800}), ("--dry-run", {"action": "store_true"})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    data_dir = _u.resolve_path(args.data_dir, _u.default_data_dir())
    out_path = _u.resolve_path(args.out or os.environ.get("DSH_PANIC_STORE"), data_dir / "panel" / "panic_breadth.json")
    if args.status:
        doc = _read_store(out_path)
        if not (series := doc.get("series") or []):
            print(f"[build_panic_breadth] 空库：{out_path}")
            return 1
        last = series[-1]
        print(f"[build_panic_breadth] {out_path} ({(doc.get('meta') or {}).get('caliber', 'unknown')}) 行数={len(series)} {series[0]['date']}~{last['date']} 恐慌={last.get('panic')}({last.get('state')})")
        return 0
    pb_mod, db_path = load_panic_lib(), data_dir / "track_pool.db"
    try:
        eff_mode = _choose_mode(args.mode, pb_mod, db_path)
    except RuntimeError as exc:
        print(f"[build_panic_breadth] FAIL {exc}", file=sys.stderr)
        return 1
    if args.backfill:
        series, meta = (pb_mod.build_history(pb_mod.RAW_START, db_path=str(db_path)), _KLINE_META) if eff_mode == "kline" else (
            build_eltdx_history(pb_mod, count=args.count, end8=_norm_date8(args.date) if args.date else None), _ELTDX_META)
        if not series:
            return 1
        if not args.dry_run:
            _save_store(out_path, {"series": series}, pb_mod, meta)
        print(f"[build_panic_breadth] backfill({eff_mode}) 行数={len(series)} 最新={series[-1].get('panic')}")
        return 0
    day8 = _norm_date8(args.date)
    if eff_mode == "kline":
        if args.dry_run:
            return 0
        prev_env = os.environ.get("DSH_PANIC_STORE")
        os.environ["DSH_PANIC_STORE"] = str(out_path)
        try:
            res = pb_mod.append_day(day8, db_path=str(db_path))
        finally:
            os.environ.pop("DSH_PANIC_STORE", None) if prev_env is None else os.environ.__setitem__("DSH_PANIC_STORE", prev_env)
    else:
        res = append_eltdx_day(pb_mod, out_path, day8, count=args.count, dry_run=args.dry_run)
    print(f"[build_panic_breadth] append({eff_mode}) {res.get('date')}: {res.get('reason')} panic={res.get('panic')} ok={res.get('ok')}")
    return 0 if res.get("ok") else 1

if __name__ == "__main__":
    raise SystemExit(main())
