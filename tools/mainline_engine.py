# -*- coding: utf-8 -*-
"""mainline_engine.py — 0AMV 主线雷达 v3（开源脱敏与 DEMO 配套工具 · 产物契约与生产版对齐）

职责
    为公开开源仓 `projects/panel-v2` 提供 0AMV 主线雷达 v3 的脱敏可运行工具：
      1) `--demo`：零外部依赖一键生成与 `app/plugins/sector/mainline.py` 及
         `frontend/mainline_v3.js` 100% 契约对齐的样例 JSON（支持常态混合日与空头防御日）；
      2) `--data-dir`：通用开源降级模式，仅读取基础 AMV 与普通 OHLCV 行情生成 v3 快照。

设计初心（为什么另起一份而不是搬运生产版）
    生产真引擎依赖工作区外部的私有计算模块与实盘精调阈值参数，不应进公开仓库。
    本脚本把开源可公开部分剥离为独立纯标准库工具，让任何拿到公开仓的人都能：
      · 零配置一键 `--demo` 点亮 0AMV 主线雷达 v3 全套前端卡片/筛选/角色抽屉；
      · 在自有公开库（`amv_board.db` / `ths_board.db` / `track_pool.db`）上跑出可验证的降级快照；
      · 同时通过内置写盘安全护栏保证绝不覆写生产 `data/panel/amv_mainline*.json`。

数据源与口径
    · `--demo`：纯内存合成 DEMO 数据（`88D*` 示例板块与 `示例个股`），零外部依赖；
    · `--data-dir`：只读（sqlite `mode=ro`）读取基础 AMV 份额与 OHLCV 指标，
      使用等权横截面百分位与通用规则，不含私有 `track_data` 与精调阈值，
      降级事实诚实写入 `meta.caliber` 与 `meta.warnings`。

上下游调用关系
    上游：命令行人工执行 / CI 契约测试（`tools/test_mainline_engine.py`）。
    下游：输出 `amv_mainline_v3_latest.json` 供 `app/plugins/sector/mainline.py`
          及前端 `mainline_v3.js` / `mainline_view.js` / `detail.js` 消费。

用法
    python tools/mainline_engine.py --demo
    python tools/mainline_engine.py --demo --scenario bear --out D:\\tmp\\ml_bear.json
    python tools/mainline_engine.py --data-dir D:\\mydata --out D:\\out\\mainline
    python tools/mainline_engine.py --demo --dry-run
"""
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

REPO = TOOLS_DIR.parent                       # projects/panel-v2
DEFAULT_WS = (
    Path(os.environ["PANEL_V2_WS"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_WS")
    else REPO.parents[1]
)
DEFAULT_DATA_DIR = DEFAULT_WS / "data"
_OUT_ROOT = (
    Path(os.environ["PANEL_V2_OUT_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_OUT_DIR")
    else (DEFAULT_DATA_DIR / "panel_v2")
)
DEFAULT_DEGRADED_OUT_DIR = _OUT_ROOT / "mainline"
DEFAULT_DEMO_OUT_DIR = Path(tempfile.gettempdir()) / "mainline_v3_demo_ws" / "data" / "panel"


def log(msg: str) -> None:
    print(f"[mainline] {msg}", flush=True)


def _print_summary(doc: Dict[str, Any], target: Optional[Path], dry_run: bool) -> None:
    meta = doc["meta"]
    counts = meta.get("counts") or {}
    lc = meta.get("lifecycle_counts") or {}
    print("\n=== 0AMV 主线雷达 v3（%s）===" % ("DEMO" if meta.get("demo") else "开源降级"))
    print("  口径日：%s ｜ 大盘三态：%s（AMV=%s）"
          % (meta.get("asof"), meta.get("mkt_state3"), (meta.get("amv_regime") or {}).get("state")))
    print("  口径：%s" % meta.get("caliber"))
    print("  主线赛道：%d 条 ｜ 拦截寄生：%d ｜ 概念簇：%d"
          % (len(doc.get("macro_themes") or []),
             int(meta.get("parasite_blocked_concepts") or 0),
             len(doc.get("concept_clusters") or [])))
    print("  分级计数：S=%d A=%d B=%d C=%d D=%d（总 %d）"
          % (counts.get("S", 0), counts.get("A", 0), counts.get("B", 0),
             counts.get("C", 0), counts.get("D", 0), counts.get("total", 0)))
    print("  五段周期：起势=%d 主升=%d 回调=%d 拥挤=%d 避坑C=%d"
          % (lc.get("EMERGING", 0), lc.get("MAIN_UP", 0), lc.get("BENIGN_PULLBACK", 0),
             lc.get("CROWDED_WARN", 0), lc.get("TRUE_BROKEN", 0)))
    for w in meta.get("warnings") or []:
        print("  提示：%s" % w)
    if dry_run:
        print("  落盘：--dry-run 已跳过")
    elif target is not None:
        print("  产物：%s" % target)


def _print_install(target: Path) -> None:
    if target.parent.name == "panel":
        data_dir = target.parent.parent
        print("\n=== 独立面板联调（不碰 8810 生产端口）===")
        print(f'  $env:PANEL_V2_DATA_DIR = "{data_dir}"')
        print(f"  cd {REPO}")
        print("  python -m uvicorn app.core.main:app --host 127.0.0.1 --port 8811")
        print("  打开 http://127.0.0.1:8811/v2/ 或 /api/p/sector/mainline")
        print("  用完清理：Remove-Item Env:PANEL_V2_DATA_DIR")
    else:
        print("\n=== 产物已写入指定路径 ===")
        print(f"  产物文件：{target}")
        print("  若需接入面板，请将产物放到自定义 <data_dir>/panel/amv_mainline_v3_latest.json 并设置 PANEL_V2_DATA_DIR")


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

    if args.demo:
        try:
            doc = demo_mod.build_demo_payload(
                asof=args.date,
                seed=args.seed,
                scenario=args.scenario,
            )
        except ValueError as exc:
            log(f"参数错误：{exc}")
            return 2
    else:
        data_dir = Path(args.data_dir).expanduser().resolve() if args.data_dir else DEFAULT_DATA_DIR
        if not data_dir.is_dir():
            log(f"数据目录不存在：{data_dir}（用 --data-dir 指定，或改用 --demo 一键生成演示数据）")
            return 2
        try:
            doc = degraded_mod.build_degraded_payload(data_dir, asof=args.date)
        except (FileNotFoundError, ValueError) as exc:
            log(f"开源降级计算中止：{exc}")
            return 2

    issues = contract.validate_v3_payload(doc)
    if issues:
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
    ap.add_argument(
        "--scenario",
        default="mixed",
        choices=("mixed", "bear"),
        help="--demo 场景：mixed=常态混合（覆盖五段周期与三档角色），bear=空头防御零赛道",
    )
    ap.add_argument(
        "--data-dir",
        default=None,
        help="开源降级模式数据目录（只读 amv_board.db / ths_board.db / ths_index.db / track_pool.db）",
    )
    ap.add_argument(
        "--out",
        default=None,
        help="输出路径（目录或 .json 文件；默认隔离目录，严禁覆写生产 data/panel/amv_mainline*.json）",
    )
    ap.add_argument("--date", default=None, help="口径日 YYYY-MM-DD / YYYYMMDD")
    ap.add_argument("--seed", type=int, default=20261211, help="--demo 随机种子（默认 20261211）")
    ap.add_argument("--dry-run", action="store_true", help="只算并校验契约，不写盘")
    ap.add_argument("--install", action="store_true", help="打印独立端口面板联调提示")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
