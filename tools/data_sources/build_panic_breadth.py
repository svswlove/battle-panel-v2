#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_panic_breadth.py · 恐慌广度公开仓独立数据生成器（支持零 vipdoc / 零本地库冷启动）。

口径唯一源：`app/lib/panic_breadth.py`（随包同步自生产正本，本脚本零公式复制）。

两种运行模式（`--mode auto|kline|eltdx`，默认 `auto`）：
- `kline`：当 `<data_dir>/track_pool.db` 含有效 `kline` 表（≥30 个交易日）时，直接调用
  `panic_breadth.build_history` / `append_day`（全 A 自算中位 + 880005/880006 广度与成交额；
  无本地 vipdoc 时自动走 eltdx 远程补齐）。
- `eltdx`：纯远程冷启动模式（零 vipdoc、零 track_pool.db），直接经 eltdx 拉取
  `sh880005` / `sh880006` / `sh880009` 日线，对齐交集日期后复用 `panic_breadth.score_row`
  打分落盘，并在 `meta.caliber` 中透明标明 `eltdx_standalone`。

用法：
    python tools/data_sources/build_panic_breadth.py --backfill
    python tools/data_sources/build_panic_breadth.py --append
    python tools/data_sources/build_panic_breadth.py --append --date 20261211
    python tools/data_sources/build_panic_breadth.py --status
    python tools/data_sources/build_panic_breadth.py --backfill --mode eltdx --dry-run
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

REPO = Path(__file__).resolve().parents[2]
LIB_PATH = REPO / "app" / "lib" / "panic_breadth.py"

_PB_CACHE: Any = None


def _default_ws() -> Path:
    env_ws = os.environ.get("PANEL_V2_WS")
    if env_ws:
        return Path(env_ws).expanduser().resolve()
    if REPO.parent.name == "projects":
        return REPO.parents[1]
    return REPO


def _default_data_dir() -> Path:
    env_data = os.environ.get("PANEL_V2_DATA_DIR")
    if env_data:
        return Path(env_data).expanduser().resolve()
    return _default_ws() / "data"


def _norm_date8(raw: Optional[str]) -> str:
    if not raw:
        return datetime.datetime.now().strftime("%Y%m%d")
    digits = "".join(ch for ch in str(raw).strip() if ch.isdigit())
    if len(digits) != 8:
        raise ValueError(f"日期格式非法：{raw!r}（需要 YYYYMMDD 或 YYYY-MM-DD）")
    return digits


def load_panic_lib() -> Any:
    """加载随包唯一口径库 `app/lib/panic_breadth.py`（零公式复制）。"""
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
    """检查 track_pool.db 是否存在且含 >= MIN_SAMPLE 个有效交易日。"""
    if not db_path.is_file():
        return False
    conn = None
    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
        has_tbl = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='kline'"
        ).fetchone()
        if not has_tbl:
            return False
        cal = pb_mod.build_calendar(conn, pb_mod.RAW_START)
        return len(cal) >= int(pb_mod.MIN_SAMPLE)
    except Exception:  # noqa: BLE001
        return False
    finally:
        if conn is not None:
            conn.close()


def _choose_mode(mode: str, pb_mod: Any, db_path: Path) -> str:
    if mode == "eltdx":
        return "eltdx"
    has_db = _has_valid_kline_db(pb_mod, db_path)
    if mode == "kline":
        if not has_db:
            raise RuntimeError(
                f"kline 模式要求有效的 track_pool.db（>= {pb_mod.MIN_SAMPLE} 个交易日）：{db_path}"
            )
        return "kline"
    return "kline" if has_db else "eltdx"


def _read_store(path: Path) -> Dict[str, Any]:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("series"), list):
            return doc
    except (OSError, ValueError):
        pass
    return {"meta": {}, "series": []}


def _save_store(
    out_path: Path,
    doc: Dict[str, Any],
    pb_mod: Any,
    caliber_meta: Dict[str, Any],
) -> Path:
    """原子落盘，字段与生产 `panic_breadth.json` 严格对齐。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    series = doc.get("series") or []
    meta = doc.setdefault("meta", {})
    meta.update({
        "schema_version": "1.0.0",
        "document_type": "panic_breadth",
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "window": pb_mod.WINDOW,
        "min_sample": pb_mod.MIN_SAMPLE,
        "count": len(series),
        "last": series[-1].get("date") if series else None,
        "note": (
            "恐慌广度=有效项250日滚动分位均值反向（低值=恐慌）；价三维=跌停占比/上涨占比/中位，"
            "量能仅作冰点区确认标签；limit_up/q_limit_up=涨停家数及其分位（展示项，不进合成分数）；"
            "仅面板展示，不接闸位/信号"
        ),
    })
    meta.update(caliber_meta)
    tmp = out_path.with_name(f"{out_path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, out_path)
    return out_path


def _eltdx_caliber_meta() -> Dict[str, Any]:
    return {
        "caliber": "eltdx_standalone",
        "median_source": "eltdx:880009",
        "source": "eltdx:sh880005+sh880006+sh880009（零 vipdoc / 零本地库独立口径）",
    }


def _kline_caliber_meta() -> Dict[str, Any]:
    return {
        "caliber": "kline_full",
        "median_source": "kline",
        "source": "kline:全A涨跌中位数（自算）| 880005+880006（vipdoc/eltdx 自动补齐）",
    }


def build_eltdx_history(
    pb_mod: Any,
    count: int = 800,
    end8: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """纯 eltdx 远程拉取 880005/880006/880009 日线并经 `pb_mod._attach_percentiles` 打分。"""
    bars = pb_mod.fetch_breadth_bars_eltdx(count=count) or {}
    c9 = pb_mod.fetch_880009_daily(count=count) or {}
    dates = sorted(d for d in (set(bars) & set(c9)) if not end8 or str(d) <= str(end8))
    series: List[Dict[str, Any]] = []
    for i in range(1, len(dates)):
        d, prev_d = str(dates[i]), str(dates[i - 1])
        b = bars.get(d) or {}
        cur_c, prev_c = c9.get(d), c9.get(prev_d)
        up = int(b.get("up") or 0)
        down = int(b.get("down") or 0)
        denom = up + down
        if denom <= 0 or not prev_c or cur_c is None:
            continue
        limit_down = int(b.get("limit_down") or 0)
        limit_up = b.get("limit_up")
        amt_cur = b.get("amount")
        amt_prev = (bars.get(prev_d) or {}).get("amount")
        series.append({
            "date": d,
            "prev_cal": prev_d,
            "up": up,
            "down": down,
            "total": int(b.get("total") or denom),
            "limit_down": limit_down,
            "limit_up": int(limit_up) if limit_up is not None else None,
            "up_pct": round(up / denom * 100.0, 4),
            "limit_down_pct": round(limit_down / denom * 100.0, 4),
            "median_pct": round((float(cur_c) / float(prev_c) - 1.0) * 100.0, 4),
            "n": 0,
            "median_src": "eltdx:880009",
            "breadth_src": "eltdx",
            "amount": float(amt_cur) if amt_cur else None,
            "amount_kind": "actual" if amt_cur else None,
            "amount_prev": float(amt_prev) if amt_prev else None,
            "amount_ratio": pb_mod.volume_ratio(amt_cur, amt_prev),
            "amount_source": "eltdx:880005" if amt_cur else None,
        })
    pb_mod._attach_percentiles(series)
    return series


def append_eltdx_day(
    pb_mod: Any,
    out_path: Path,
    day8: str,
    count: int = 800,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """纯 eltdx 模式每日追加（幂等；空库自动回补）。"""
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
            _save_store(out_path, doc, pb_mod, _eltdx_caliber_meta())
        return {"ok": True, "date": fresh[-1]["date"], "reason": "rebuilt", "panic": fresh[-1].get("panic")}

    bars = pb_mod.fetch_breadth_bars_eltdx(count=count) or {}
    c9 = pb_mod.fetch_880009_daily(count=count) or {}
    prev_d = str(series[-1]["date"])
    row: Optional[Dict[str, Any]] = None

    if day8 in bars and day8 in c9 and prev_d in c9 and c9[prev_d]:
        b = bars[day8]
        up, down = int(b.get("up") or 0), int(b.get("down") or 0)
        denom = up + down
        if denom > 0:
            amt_cur = b.get("amount")
            amt_prev = series[-1].get("amount") or (bars.get(prev_d) or {}).get("amount")
            row = {
                "date": day8,
                "prev_cal": prev_d,
                "up": up,
                "down": down,
                "total": int(b.get("total") or denom),
                "limit_down": int(b.get("limit_down") or 0),
                "limit_up": int(b["limit_up"]) if b.get("limit_up") is not None else None,
                "up_pct": round(up / denom * 100.0, 4),
                "limit_down_pct": round(int(b.get("limit_down") or 0) / denom * 100.0, 4),
                "median_pct": round((float(c9[day8]) / float(c9[prev_d]) - 1.0) * 100.0, 4),
                "n": 0,
                "median_src": "eltdx:880009",
                "breadth_src": "eltdx",
                "amount": float(amt_cur) if amt_cur else None,
                "amount_kind": "actual" if amt_cur else None,
                "amount_prev": float(amt_prev) if amt_prev else None,
                "amount_ratio": pb_mod.volume_ratio(amt_cur, amt_prev),
                "amount_source": "eltdx:880005" if amt_cur else None,
            }

    today8 = datetime.datetime.now().strftime("%Y%m%d")
    if row is None and day8 == today8:
        snap = pb_mod.fetch_880_snapshot() or {}
        raw = pb_mod.raw_from_snapshot(snap) if snap else None
        if raw:
            row = {
                "date": day8,
                "prev_cal": prev_d,
                "up": raw["up"],
                "down": raw["down"],
                "total": raw["up"] + raw["down"],
                "limit_down": raw["limit_down"],
                "limit_up": raw.get("limit_up"),
                "up_pct": raw["up_pct"],
                "limit_down_pct": raw["limit_down_pct"],
                "median_pct": raw["median_pct"],
                "n": 0,
                "median_src": "eltdx:880009",
                "breadth_src": "eltdx:snapshot",
                "amount": None,
                "amount_kind": None,
                "amount_prev": series[-1].get("amount"),
                "amount_ratio": None,
                "amount_source": None,
            }

    if row is None:
        return {"ok": False, "date": day8, "reason": "day_data_missing"}

    amt_win = [r["amount_ratio"] for r in series[-pb_mod.WINDOW:] if r.get("amount_ratio") is not None]
    row.update(pb_mod.score_row(series, row, amount_window=amt_win or None))
    series.append(row)
    doc["series"] = series
    if not dry_run:
        _save_store(out_path, doc, pb_mod, _eltdx_caliber_meta())
    return {"ok": True, "date": day8, "reason": "appended", "panic": row.get("panic")}


def _run_kline_backfill(pb_mod: Any, db_path: Path, out_path: Path, dry_run: bool) -> int:
    series = pb_mod.build_history(pb_mod.RAW_START, db_path=str(db_path))
    if not series:
        print("[build_panic_breadth] FAIL 无可用历史（检查 track_pool.db / eltdx）")
        return 1
    doc = {"series": series}
    if not dry_run:
        _save_store(out_path, doc, pb_mod, _kline_caliber_meta())
    last = series[-1]
    tag = "DRY-RUN" if dry_run else f"OK → {out_path}"
    print(
        f"[build_panic_breadth] backfill(kline) {tag} | "
        f"行数={len(series)} {series[0]['date']}~{last['date']} "
        f"最新={last.get('panic')} ({last.get('state')})"
    )
    return 0


def _run_kline_append(pb_mod: Any, db_path: Path, out_path: Path, day8: str, dry_run: bool) -> int:
    if dry_run:
        doc = _read_store(out_path)
        series = doc.get("series") or []
        print(f"[build_panic_breadth] DRY-RUN append(kline) date={day8} existing_rows={len(series)}")
        return 0
    prev_env = os.environ.get("DSH_PANIC_STORE")
    os.environ["DSH_PANIC_STORE"] = str(out_path)
    try:
        res = pb_mod.append_day(day8, db_path=str(db_path))
    finally:
        if prev_env is None:
            os.environ.pop("DSH_PANIC_STORE", None)
        else:
            os.environ["DSH_PANIC_STORE"] = prev_env
    print(
        f"[build_panic_breadth] append(kline) {res.get('date')}: "
        f"{res.get('reason')} panic={res.get('panic')} ok={res.get('ok')}"
    )
    return 0 if res.get("ok") else 1


def _cmd_status(out_path: Path) -> int:
    doc = _read_store(out_path)
    series = doc.get("series") or []
    if not series:
        print(f"[build_panic_breadth] 空库：{out_path}（先跑 --backfill）")
        return 1
    last = series[-1]
    meta = doc.get("meta") or {}
    print(f"[build_panic_breadth] {out_path} (caliber={meta.get('caliber', 'unknown')})")
    print(f"    行数 {len(series)}  {series[0]['date']} ~ {last['date']}")
    print(
        f"    最新 {last['date']} 恐慌广度={last.get('panic')} ({last.get('state')}) "
        f"跌停占比={last.get('limit_down_pct')}% 上涨占比={last.get('up_pct')}% "
        f"中位={last.get('median_pct')}%"
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="恐慌广度公开仓独立数据生成器（零 vipdoc 可用）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--backfill", action="store_true", help="历史回补（冷启动建库）")
    g.add_argument("--append", action="store_true", help="每日追加（幂等）")
    g.add_argument("--status", action="store_true", help="打印当前序列库状态")
    ap.add_argument("--date", default=None, help="目标交易日 YYYYMMDD 或 YYYY-MM-DD（缺省今日）")
    ap.add_argument("--data-dir", default=None, help="数据目录（默认 PANEL_V2_DATA_DIR 或 <WS>/data）")
    ap.add_argument("--out", default=None, help="输出 JSON 路径（默认 <data_dir>/panel/panic_breadth.json）")
    ap.add_argument("--mode", choices=("auto", "kline", "eltdx"), default="auto",
                    help="数据源模式：auto 优先 track_pool.db，缺失时自动回退纯 eltdx")
    ap.add_argument("--count", type=int, default=800, help="eltdx 模式拉取历史日线根数（默认 800）")
    ap.add_argument("--dry-run", action="store_true", help="只计算并打印摘要，不写盘")
    args = ap.parse_args(argv)

    data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else _default_data_dir()
    if args.out:
        out_path = Path(args.out).expanduser().resolve()
    elif os.environ.get("DSH_PANIC_STORE"):
        out_path = Path(os.environ["DSH_PANIC_STORE"]).expanduser().resolve()
    else:
        out_path = data_dir / "panel" / "panic_breadth.json"

    if args.status:
        return _cmd_status(out_path)

    pb_mod = load_panic_lib()
    db_path = data_dir / "track_pool.db"
    try:
        eff_mode = _choose_mode(args.mode, pb_mod, db_path)
    except RuntimeError as exc:
        print(f"[build_panic_breadth] FAIL {exc}", file=sys.stderr)
        return 1

    if args.backfill:
        if eff_mode == "kline":
            return _run_kline_backfill(pb_mod, db_path, out_path, args.dry_run)
        end8 = _norm_date8(args.date) if args.date else None
        series = build_eltdx_history(pb_mod, count=args.count, end8=end8)
        if not series:
            print("[build_panic_breadth] FAIL eltdx 未取到足够历史数据（检查网络与 eltdx 安装）", file=sys.stderr)
            return 1
        doc = {"series": series}
        if not args.dry_run:
            _save_store(out_path, doc, pb_mod, _eltdx_caliber_meta())
        last = series[-1]
        tag = "DRY-RUN" if args.dry_run else f"OK → {out_path}"
        print(
            f"[build_panic_breadth] backfill(eltdx) {tag} | "
            f"行数={len(series)} {series[0]['date']}~{last['date']} "
            f"最新={last.get('panic')} ({last.get('state')})"
        )
        return 0

    day8 = _norm_date8(args.date)
    if eff_mode == "kline":
        return _run_kline_append(pb_mod, db_path, out_path, day8, args.dry_run)
    res = append_eltdx_day(pb_mod, out_path, day8, count=args.count, dry_run=args.dry_run)
    print(
        f"[build_panic_breadth] append(eltdx) {res.get('date')}: "
        f"{res.get('reason')} panic={res.get('panic')} ok={res.get('ok')}"
    )
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
