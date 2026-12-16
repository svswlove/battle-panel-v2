#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/paper_import_legacy.py · 把旧 8800 纸面账本一次性导入 panel-v2（默认只预览，--yes 才写）。"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.paper import state  # noqa: E402
from tools._common import default_ws  # noqa: E402

DEFAULT_SOURCE = default_ws() / "engine" / "state"


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _summarize(account, trades, conditions=None) -> dict:
    acct = account if isinstance(account, dict) else {}
    rows = trades.get("trades") if isinstance(trades, dict) else trades
    conds = conditions.get("orders") if isinstance(conditions, dict) else conditions
    return {
        "cash": acct.get("cash"), "initial_cash": acct.get("initial_cash"),
        "positions": len(acct.get("positions") or {}), "realized_pnl": acct.get("realized_pnl"),
        "trades": len(rows) if isinstance(rows, list) else 0,
        "trade_date": acct.get("trade_date"),
        "conditions": len(conds) if isinstance(conds, list) else 0,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导入旧 8800 纸面账本到 panel-v2")
    ap.add_argument("--source", default=str(DEFAULT_SOURCE), help="旧 engine/state 目录")
    ap.add_argument("--root", default=None, help="目标账本目录（默认 PAPER_STATE_DIR）")
    ap.add_argument("--include-conditions", action="store_true", help="同时导入 conditional_orders.json")
    ap.add_argument("--force", action="store_true", help="目标账本已存在时仍覆盖（先备份）")
    ap.add_argument("--yes", action="store_true", help="确认写入（不带只预览）")
    ap.add_argument("--dry-run", action="store_true", help="强制只预览")
    args = ap.parse_args(argv)

    src = Path(args.source)
    src_account, src_trades = src / "paper_account.json", src / "paper_trades.json"
    if not src.is_dir() or not src_account.is_file():
        print(f"缺少源目录或账本：{src_account}", file=sys.stderr)
        return 2
    try:
        account = _read_json(src_account)
        trades = _read_json(src_trades) if src_trades.is_file() else {"trades": []}
        conditions = None
        if args.include_conditions:
            p = src / "conditional_orders.json"
            conditions = _read_json(p) if p.is_file() else {"orders": []}
    except (OSError, ValueError) as exc:
        print(f"源文件读取失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if not isinstance(account, dict) or "cash" not in account:
        print("源 paper_account.json 不是有效账户（缺 cash）", file=sys.stderr)
        return 2

    dst = state.get_paths(args.root)
    summary = _summarize(account, trades, conditions)
    print(f"源：{src}\n目标：{dst.root}\n摘要：{json.dumps(summary, ensure_ascii=False, indent=2)}")

    existing = [p.name for p in (dst.account, dst.trades, dst.conditions) if p.is_file()]
    if existing and not args.force:
        print(f"\n目标已有账本 {existing}；未加 --force，拒绝覆盖。", file=sys.stderr)
        return 3
    if args.dry_run or not args.yes:
        print("\n[预览] 未写入。确认导入请加 --yes（覆盖已有账本再加 --force）。")
        return 0

    ts = state.now_str().replace("-", "").replace(":", "").replace(" ", "_")
    backup_dir = dst.backups / f"import_{ts}"
    archived = []
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        backup_dir = dst.backups
    for p in (dst.account, dst.trades, dst.conditions):
        if p.is_file():
            try:
                shutil.copy2(p, backup_dir / p.name)
                archived.append(p.name)
            except OSError:
                pass

    state.atomic_write_json(dst.account, account, audit_event="import_legacy.account", detail=f"from {src_account}")
    state.atomic_write_json(dst.trades, trades, audit_event="import_legacy.trades", detail=f"from {src_trades}")
    if conditions is not None:
        state.atomic_write_json(dst.conditions, conditions, audit_event="import_legacy.conditions", detail=f"from {src / 'conditional_orders.json'}")
    print("\n导入完成：\n" + json.dumps({"root": str(dst.root), "backup_dir": str(backup_dir) if archived else "", "archived": archived, "summary": summary}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
