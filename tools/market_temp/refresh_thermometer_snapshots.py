# -*- coding: utf-8 -*-
"""温度计轻快照统一编排器（880008 日线 + 全市场两融 + 东财龙虎榜）。

职责：
- 按序拉取情绪温度计的 3 份免费秒级轻快照（全部落 `<data-dir>/panel_v2/thermometer/`）：
  1. `index_880008_series.json`（全 A 位置维度，eltdx 800 根，~1s）
  2. `margin_market_series.json`（全市场两融 T-1，eltdx F10，~0.5s）
  3. `dragon_market_series.json`（全市场龙虎榜日汇总，东财免 Key，冷启 ~3s / 增量 ~0.3s）
- 单步容错隔离：任意外部源网络异常不会阻断其余轻快照；
  只要 `index_880008` 成功（或 `--only-missing` 下无缺失），退出码即为 `0`。
- 复用场景：
  1. `tools/daily_update.py` 第 9 步（保持 19 步契约兼容 Go 桌面端）；
  2. `tools/bootstrap_standalone.py --enrich`（传 `--only-missing` 幂等补缺）；
  3. `POST /api/shell/run-script {"name": "thermometer_refresh"}`（温度计页一键补齐轻快照）。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[2]  # panel-v2
WS = Path(os.environ["PANEL_V2_WS"]).expanduser().resolve() if os.environ.get("PANEL_V2_WS") else ROOT.parents[1]
DEFAULT_DATA_DIR = (
    Path(os.environ["PANEL_V2_DATA_DIR"]).expanduser().resolve()
    if os.environ.get("PANEL_V2_DATA_DIR")
    else (WS / "data")
)

SNAPSHOT_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("index_880008", "tools/market_temp/index_880008_daily.py", "index_880008_series.json"),
    ("margin_market", "tools/market_temp/margin_market_daily.py", "margin_market_series.json"),
    ("dragon_market", "tools/market_temp/dragon_market_daily.py", "dragon_market_series.json"),
)


def _target_path(data_dir: Path, filename: str) -> Path:
    return data_dir / "panel_v2" / "thermometer" / filename


def _is_present(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _run_sub_script(
    script: Path,
    args: Sequence[str],
    *,
    data_dir: Path,
    timeout_s: float = 60.0,
) -> Tuple[int, str]:
    env = os.environ.copy()
    env.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PANEL_V2_DATA_DIR": str(data_dir),
        "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2"),
    })
    cmd = [sys.executable, "-X", "utf8", str(script), *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(ROOT),
            env=env,
            timeout=timeout_s,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        msg = out.splitlines()[-1] if out else (err.splitlines()[-1] if err else "")
        return int(proc.returncode), msg
    except subprocess.TimeoutExpired:
        return -1, f"超时（>{int(timeout_s)}s）"
    except Exception as exc:  # noqa: BLE001
        return -2, f"{type(exc).__name__}: {exc}"


def refresh_snapshots(
    data_dir: Path,
    *,
    only_missing: bool = False,
    dry_run: bool = False,
    timeout_s: float = 60.0,
    log=print,
) -> Dict[str, Any]:
    """依次刷新 3 份温度计轻快照，返回各步状态字典。"""
    ddir = Path(data_dir).expanduser().resolve()
    t0 = time.perf_counter()
    results: List[Dict[str, Any]] = []

    for key, rel_script, filename in SNAPSHOT_SPECS:
        target = _target_path(ddir, filename)
        if only_missing and _is_present(target):
            results.append({"key": key, "status": "skipped", "path": str(target), "note": "已存在"})
            log(f"[thermometer_snapshots] {key}: 跳过（已存在 {target.name}）")
            continue

        script = ROOT / rel_script
        if not script.is_file():
            results.append({"key": key, "status": "missing_script", "path": str(target), "note": f"脚本不存在: {rel_script}"})
            log(f"[thermometer_snapshots] {key}: [降级] 脚本不存在 {rel_script}")
            continue

        sub_args = ["--data-dir", str(ddir)]
        if dry_run:
            sub_args.append("--dry-run")

        st = time.perf_counter()
        rc, msg = _run_sub_script(script, sub_args, data_dir=ddir, timeout_s=timeout_s)
        dt = round(time.perf_counter() - st, 2)
        if rc == 0:
            results.append({"key": key, "status": "ok", "elapsed_s": dt, "path": str(target), "note": msg})
            log(f"[thermometer_snapshots] {key}: OK ({dt}s) {msg}")
        else:
            results.append({"key": key, "status": "degraded", "elapsed_s": dt, "returncode": rc, "path": str(target), "note": msg})
            log(f"[thermometer_snapshots] {key}: [降级] rc={rc} ({dt}s) {msg}")

    elapsed = round(time.perf_counter() - t0, 2)
    by_key = {r["key"]: r for r in results}
    idx_ok = by_key.get("index_880008", {}).get("status") in ("ok", "skipped")
    any_ok = any(r["status"] in ("ok", "skipped") for r in results)
    ok = bool(idx_ok or (only_missing and any_ok))
    log(
        f"[thermometer_snapshots] 完成 ({elapsed}s) · "
        + " / ".join(f"{r['key']}={r['status']}" for r in results)
    )
    return {"ok": ok, "elapsed_s": elapsed, "results": results}


def main(argv: Optional[Sequence[str]] = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="温度计轻快照统一编排器（880008 + 两融 + 龙虎榜）")
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help="数据目录（默认 <WS>/data）")
    ap.add_argument("--only-missing", action="store_true", help="仅补齐缺失或空文件")
    ap.add_argument("--dry-run", action="store_true", help="试跑不落盘")
    ap.add_argument("--timeout", type=float, default=60.0, help="单步超时秒数（默认 60）")
    args = ap.parse_args(argv)

    res = refresh_snapshots(
        Path(args.data_dir),
        only_missing=bool(args.only_missing),
        dry_run=bool(args.dry_run),
        timeout_s=float(args.timeout),
    )
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
