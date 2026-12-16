# -*- coding: utf-8 -*-
"""AMV v9 活跃市值统一引擎 CLI（建库/续算 + 三件套 + 可选全 A 880008）。"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.amv.exports import export_all_a_880008, export_amv_breadth, export_amv_regime, export_position_cap  # noqa: E402
from tools.amv.store import build_amv_db  # noqa: E402


def _norm_date(raw: str | None) -> str | None:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        raise ValueError(f"日期格式不合法：{raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def run_amv_pipeline(
    data_dir: Path, panel_dir: Path | None = None, *,
    asof: str | None = None, full: bool = False, force_full: bool = False,
    with_all_a: bool = True, total_asset: float = 0.0, dry_run: bool = False, log=print,
) -> dict[str, Any]:
    """执行 AMV v9 全链路（建库/续算 + 三件套 + 可选 880008）。"""
    t0 = time.time()
    p_dir, amv_db = panel_dir or (data_dir / "panel"), data_dir / "amv_board.db"
    summary: dict[str, Any] = {"ok": True, "dry_run": dry_run, "steps": {}}
    summary["steps"]["store"] = build_amv_db(data_dir, p_dir, full=full, force_full=force_full, asof=asof, dry_run=dry_run, log=log)
    if dry_run:
        summary["elapsed_sec"] = round(time.time() - t0, 2)
        return summary

    reg = export_amv_regime(amv_db, p_dir, asof=asof, dry_run=dry_run)
    summary["steps"]["regime"] = {k: reg.get(k) for k in ("date", "state", "amv", "ma10")}
    log(f"[amv_engine] regime: date={reg.get('date')} state={reg.get('state')} amv={reg.get('amv')}亿 ma10={reg.get('ma10')}亿")

    brd = export_amv_breadth(amv_db, p_dir, asof=asof, dry_run=dry_run)
    mk = brd.get("market") or {}
    summary["steps"]["breadth"] = {"date": brd.get("date"), "ratio": mk.get("ratio"), "multi": mk.get("multi"), "valid": mk.get("valid")}
    log(f"[amv_engine] breadth: date={brd.get('date')} ratio={mk.get('ratio')} ({mk.get('multi')}/{mk.get('valid')})")

    cap = export_position_cap(p_dir, total_asset=total_asset, asof=asof or reg.get("date"), dry_run=dry_run)
    summary["steps"]["position_cap"] = {k: cap.get(k) for k in ("trade_date", "final_pct", "base_pct", "degraded")}
    log(f"[amv_engine] position_cap: date={cap.get('trade_date')} final_pct={cap.get('final_pct')}% (base={cap.get('base_pct')}%)")

    if with_all_a:
        try:
            a8 = export_all_a_880008(p_dir, data_dir=data_dir, asof=asof, dry_run=dry_run)
            summary["steps"]["all_a"] = {"ok": True, **{k: a8.get(k) for k in ("date", "close", "state", "source")}}
            log(f"[amv_engine] all_a(880008): date={a8.get('date')} close={a8.get('close')} state={a8.get('state')}")
        except Exception as exc:  # noqa: BLE001
            summary["steps"]["all_a"] = {"ok": False, "degraded": True, "reason": f"{type(exc).__name__}: {exc}"}
            log(f"[amv_engine] [warn] all_a(880008) 跳过（降级）：{type(exc).__name__}: {exc}")

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="AMV v9 活跃市值统一引擎（开源版）")
    for opts, kw in (
        (("--data-dir",), {"default": str(DATA_DIR_DEFAULT)}), (("--panel-dir", "--out-dir"), {"dest": "panel_dir", "default": None}),
        (("--date",), {"default": None}), (("--full",), {"action": "store_true"}), (("--force-full",), {"action": "store_true"}),
        (("--no-all-a",), {"action": "store_true"}), (("--total-asset",), {"type": float, "default": 0.0}), (("--dry-run",), {"action": "store_true"}),
    ):
        ap.add_argument(*opts, **kw)
    args = ap.parse_args(argv)
    try:
        asof = _norm_date(args.date)
    except ValueError as exc:
        print(f"[amv_engine] {exc}", file=sys.stderr)
        return 2

    data_dir = Path(args.data_dir).expanduser().resolve()
    panel_dir = Path(args.panel_dir).expanduser().resolve() if args.panel_dir else (data_dir / "panel")
    try:
        res = run_amv_pipeline(
            data_dir, panel_dir, asof=asof, full=args.full, force_full=args.force_full,
            with_all_a=not args.no_all_a, total_asset=args.total_asset, dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[amv_engine] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"[amv_engine] 完成（{res['elapsed_sec']}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
