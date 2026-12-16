# -*- coding: utf-8 -*-
"""mainline_engine.py — 0AMV 主线雷达 v3（开源脱敏与 DEMO 配套工具 · 纯标准库）。"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from mainline import contract, degraded as degraded_mod, demo as demo_mod  # noqa: E402

REPO = TOOLS_DIR.parent
DEFAULT_WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else REPO.parents[1]
DEFAULT_DATA_DIR = DEFAULT_WS / "data"
_OUT_ROOT = Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve() if os.environ.get("PANEL_V2_OUT_DIR") else (DEFAULT_DATA_DIR / "panel_v2")
DEFAULT_DEGRADED_OUT_DIR = _OUT_ROOT / "mainline"
DEFAULT_DEMO_OUT_DIR = Path(tempfile.gettempdir()) / "mainline_v3_demo_ws" / "data" / "panel"


def log(msg: str) -> None:
    print(f"[mainline] {msg}", flush=True)


def _print_summary(doc: Dict[str, Any], target: Optional[Path], dry_run: bool) -> None:
    meta = doc["meta"]
    c, lc = meta.get("counts") or {}, meta.get("lifecycle_counts") or {}
    print(f"\n=== 0AMV 主线雷达 v3（{'DEMO' if meta.get('demo') else '开源降级'}）===")
    print(f"  口径日：{meta.get('asof')} ｜ 大盘三态：{meta.get('mkt_state3')}（AMV={(meta.get('amv_regime') or {}).get('state')}）")
    print(f"  口径：{meta.get('caliber')}")
    print(f"  主线赛道：{len(doc.get('macro_themes') or [])} 条 ｜ 拦截寄生：{int(meta.get('parasite_blocked_concepts') or 0)} ｜ 概念簇：{len(doc.get('concept_clusters') or [])}")
    print(f"  分级计数：S={c.get('S', 0)} A={c.get('A', 0)} B={c.get('B', 0)} C={c.get('C', 0)} D={c.get('D', 0)}（总 {c.get('total', 0)}）")
    print(f"  五段周期：起势={lc.get('EMERGING', 0)} 主升={lc.get('MAIN_UP', 0)} 回调={lc.get('BENIGN_PULLBACK', 0)} 拥挤={lc.get('CROWDED_WARN', 0)} 避坑C={lc.get('TRUE_BROKEN', 0)}")
    for w in meta.get("warnings") or []:
        print(f"  提示：{w}")
    print("  落盘：--dry-run 已跳过" if dry_run else (f"  产物：{target}" if target is not None else ""))


def _print_install(target: Path) -> None:
    if target.parent.name == "panel":
        print(f'\n=== 独立面板联调（不碰 8810 生产端口）===\n  $env:PANEL_V2_DATA_DIR = "{target.parent.parent}"\n  cd {REPO}\n  python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8811\n  打开 http://127.0.0.1:8811/v2/ 或 /api/p/sector/mainline\n  用完清理：Remove-Item Env:PANEL_V2_DATA_DIR')
    else:
        print(f"\n=== 产物已写入指定路径 ===\n  产物文件：{target}\n  若需接入面板，请将产物放到自定义 <data_dir>/panel/amv_mainline_v3_latest.json 并设置 PANEL_V2_DATA_DIR")


def run(args: argparse.Namespace) -> int:
    t0 = time.time()
    default_dir = DEFAULT_DEMO_OUT_DIR if args.demo else DEFAULT_DEGRADED_OUT_DIR
    target: Optional[Path] = None
    if not args.dry_run or args.out:
        try:
            target = contract.resolve_and_guard_out_path(args.out, default_dir)
        except ValueError as exc:
            log(str(exc))
            return 3

    try:
        if args.demo:
            doc = demo_mod.build_demo_payload(asof=args.date, seed=args.seed, scenario=args.scenario)
        else:
            data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DEFAULT_DATA_DIR
            if not data_dir.is_dir():
                log(f"数据目录不存在：{data_dir}（用 --data-dir 指定，或改用 --demo 一键生成演示数据）")
                return 2
            doc = degraded_mod.build_degraded_payload(data_dir, asof=args.date)
    except (FileNotFoundError, ValueError) as exc:
        log(f"{'参数错误' if args.demo else '开源降级计算中止'}：{exc}")
        return 2

    if issues := contract.validate_v3_payload(doc):
        log("契约校验失败（拒绝落盘）：")
        for item in issues[:20]:
            log(f"  - {item}")
        return 4

    if not args.dry_run:
        assert target is not None
        contract.write_json_atomic(target, doc)
    _print_summary(doc, target, args.dry_run)
    if args.install and not args.dry_run and target is not None:
        _print_install(target)
    log(f"完成（{time.time() - t0:.2f}s）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="0AMV 主线雷达 v3 · 开源脱敏版 & DEMO 生成器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="安全护栏：默认禁止覆写生产 data/panel/amv_mainline_latest.json 与 amv_mainline_v3_latest.json",
    )
    ap.add_argument("--demo", action="store_true", help="零外部依赖生成完整契约对齐（100%% 兼容）的 DEMO v3 快照")
    ap.add_argument("--scenario", default="mixed", choices=("mixed", "bear"), help="--demo 场景：mixed=常态混合，bear=空头防御零赛道")
    ap.add_argument("--data-dir", default=None, help="开源降级模式数据目录（只读 amv_board.db / ths_board.db / ths_index.db / track_pool.db）")
    ap.add_argument("--out", default=None, help="输出路径（目录或 .json 文件；默认隔离目录，严禁覆写生产 data/panel/amv_mainline*.json）")
    ap.add_argument("--date", default=None, help="口径日 YYYY-MM-DD / YYYYMMDD")
    ap.add_argument("--seed", type=int, default=20261211, help="--demo 随机种子（默认 20261211）")
    ap.add_argument("--dry-run", action="store_true", help="只算并校验契约，不写盘")
    ap.add_argument("--install", action="store_true", help="打印独立端口面板联调提示")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    return run(build_parser().parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
