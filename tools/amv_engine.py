# -*- coding: utf-8 -*-
"""AMV v9 活跃市值统一引擎 CLI（开源版，纯 Python 标准库）。

一键串行产出：
  1. `{data_dir}/amv_board.db`（全量冷启或从 `stock_state` 增量续算）
  2. `{panel_dir}/sector_temp_latest.json`
  3. `{panel_dir}/amv_regime_latest.json`
  4. `{panel_dir}/amv_breadth_latest.json`
  5. `{panel_dir}/position_cap_latest.json`
  6. `{panel_dir}/all_a_latest.json`（全 A 880008，可 `--no-all-a` 跳过；缺源降级不阻断前 5 项）

用法
    python tools/amv_engine.py                                     # 增量续算（或空库自动冷启）
    python tools/amv_engine.py --full                              # 全量重算（多年历史库需 --force-full）
    python tools/amv_engine.py --data-dir D:\\d --panel-dir D:\\d\\panel --no-all-a
    python tools/amv_engine.py --dry-run
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
WS = Path(os.environ.get("PANEL_V2_WS") or ROOT.parent.parent)
DATA_DIR_DEFAULT = WS / "data"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.amv.exports import (  # noqa: E402
    export_all_a_880008,
    export_amv_breadth,
    export_amv_regime,
    export_position_cap,
)
from tools.amv.store import build_amv_db  # noqa: E402


def _norm_date(raw: Optional[str]) -> Optional[str]:
    s = str(raw or "").strip()
    if not s:
        return None
    m = re.match(r"^(\d{4})-?(\d{2})-?(\d{2})$", s)
    if not m:
        raise ValueError(f"日期格式不合法：{raw!r}（需要 YYYY-MM-DD 或 YYYYMMDD）")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def run_amv_pipeline(
    data_dir: Path,
    panel_dir: Optional[Path] = None,
    *,
    asof: Optional[str] = None,
    full: bool = False,
    force_full: bool = False,
    with_all_a: bool = True,
    total_asset: float = 0.0,
    dry_run: bool = False,
    log=print,
) -> Dict[str, Any]:
    """执行 AMV v9 全链路（建库/续算 + 三件套 + 可选 880008）。"""
    t0 = time.time()
    p_dir = panel_dir or (data_dir / "panel")
    amv_db = data_dir / "amv_board.db"

    summary: Dict[str, Any] = {"ok": True, "dry_run": dry_run, "steps": {}}

    # 1. 建库 / 增量续算 + sector_temp_latest.json
    store_res = build_amv_db(
        data_dir,
        p_dir,
        full=full,
        force_full=force_full,
        asof=asof,
        dry_run=dry_run,
        log=log,
    )
    summary["steps"]["store"] = store_res

    if dry_run:
        summary["elapsed_sec"] = round(time.time() - t0, 2)
        return summary

    # 2. amv_regime_latest.json
    regime_doc = export_amv_regime(amv_db, p_dir, asof=asof, dry_run=dry_run)
    summary["steps"]["regime"] = {
        "date": regime_doc.get("date"),
        "state": regime_doc.get("state"),
        "amv": regime_doc.get("amv"),
        "ma10": regime_doc.get("ma10"),
    }
    log(f"[amv_engine] regime: date={regime_doc.get('date')} state={regime_doc.get('state')} "
        f"amv={regime_doc.get('amv')}亿 ma10={regime_doc.get('ma10')}亿")

    # 3. amv_breadth_latest.json
    breadth_doc = export_amv_breadth(amv_db, p_dir, asof=asof, dry_run=dry_run)
    mk = breadth_doc.get("market") or {}
    summary["steps"]["breadth"] = {
        "date": breadth_doc.get("date"),
        "ratio": mk.get("ratio"),
        "multi": mk.get("multi"),
        "valid": mk.get("valid"),
    }
    log(f"[amv_engine] breadth: date={breadth_doc.get('date')} "
        f"ratio={mk.get('ratio')} ({mk.get('multi')}/{mk.get('valid')})")

    # 4. position_cap_latest.json
    cap_doc = export_position_cap(
        p_dir,
        total_asset=total_asset,
        asof=asof or regime_doc.get("date"),
        dry_run=dry_run,
    )
    summary["steps"]["position_cap"] = {
        "trade_date": cap_doc.get("trade_date"),
        "final_pct": cap_doc.get("final_pct"),
        "base_pct": cap_doc.get("base_pct"),
        "degraded": cap_doc.get("degraded"),
    }
    log(f"[amv_engine] position_cap: date={cap_doc.get('trade_date')} "
        f"final_pct={cap_doc.get('final_pct')}% (base={cap_doc.get('base_pct')}%)")

    # 5. all_a_latest.json（可选；缺源降级不阻断前 4 项）
    if with_all_a:
        try:
            all_a_doc = export_all_a_880008(
                p_dir, data_dir=data_dir, asof=asof, dry_run=dry_run
            )
            summary["steps"]["all_a"] = {
                "ok": True,
                "date": all_a_doc.get("date"),
                "close": all_a_doc.get("close"),
                "state": all_a_doc.get("state"),
                "source": all_a_doc.get("source"),
            }
            log(f"[amv_engine] all_a(880008): date={all_a_doc.get('date')} "
                f"close={all_a_doc.get('close')} state={all_a_doc.get('state')}")
        except Exception as exc:  # noqa: BLE001
            summary["steps"]["all_a"] = {
                "ok": False,
                "degraded": True,
                "reason": f"{type(exc).__name__}: {exc}",
            }
            log(f"[amv_engine] [warn] all_a(880008) 跳过（降级）：{type(exc).__name__}: {exc}")

    summary["elapsed_sec"] = round(time.time() - t0, 2)
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="AMV v9 活跃市值统一引擎（开源版）")
    ap.add_argument("--data-dir", default=str(DATA_DIR_DEFAULT), help="数据目录（默认 {WS}/data）")
    ap.add_argument("--panel-dir", "--out-dir", dest="panel_dir", default=None,
                    help="面板 JSON 输出目录（默认 <data-dir>/panel）")
    ap.add_argument("--date", default=None, help="截至交易日 YYYY-MM-DD 或 YYYYMMDD（默认最新）")
    ap.add_argument("--full", action="store_true", help="强制全量重算（非增量）")
    ap.add_argument("--force-full", action="store_true", help="允许全量覆盖 init_date < 2010 的历史库")
    ap.add_argument("--no-all-a", action="store_true", help="跳过全 A 880008（all_a_latest.json）导出")
    ap.add_argument("--total-asset", type=float, default=0.0, help="总资产（用于计算仓位上限金额，默认 0 不算金额）")
    ap.add_argument("--dry-run", action="store_true", help="只校验并运行内存递推，不写库不落盘")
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
            data_dir,
            panel_dir,
            asof=asof,
            full=args.full,
            force_full=args.force_full,
            with_all_a=not args.no_all_a,
            total_asset=args.total_asset,
            dry_run=args.dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[amv_engine] 失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    print(f"[amv_engine] 完成（{res['elapsed_sec']}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
