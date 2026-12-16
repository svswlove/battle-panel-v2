# -*- coding: utf-8 -*-
"""温度计轻快照统一编排器（880008 日线 + 全市场两融 + 东财龙虎榜）。"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools._common import default_data_dir, utf8_stdout  # noqa: E402

DEFAULT_DATA_DIR = default_data_dir()
SNAPSHOT_SPECS = (
    ("index_880008", "tools/market_temp/index_880008_daily.py", "index_880008_series.json"),
    ("margin_market", "tools/market_temp/margin_market_daily.py", "margin_market_series.json"),
    ("dragon_market", "tools/market_temp/dragon_market_daily.py", "dragon_market_series.json"),
)


def _run_sub_script(script: Path, args: Sequence[str], *, data_dir: Path, timeout_s: float = 60.0) -> tuple[int, str]:
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "PANEL_V2_DATA_DIR": str(data_dir), "PANEL_V2_OUT_DIR": str(data_dir / "panel_v2")}
    try:
        proc = subprocess.run([sys.executable, "-X", "utf8", str(script), *args], cwd=str(ROOT), env=env, timeout=timeout_s, capture_output=True, text=True, encoding="utf-8", errors="replace")
        out, err = (proc.stdout or "").strip(), (proc.stderr or "").strip()
        return int(proc.returncode), (out.splitlines()[-1] if out else (err.splitlines()[-1] if err else ""))
    except subprocess.TimeoutExpired:
        return -1, f"超时（>{int(timeout_s)}s）"
    except Exception as exc:  # noqa: BLE001
        return -2, f"{type(exc).__name__}: {exc}"


def refresh_snapshots(data_dir: Path, *, only_missing: bool = False, dry_run: bool = False, timeout_s: float = 60.0, log=print) -> dict[str, Any]:
    ddir, t0, results = Path(data_dir).expanduser().resolve(), time.perf_counter(), []
    for key, rel_script, filename in SNAPSHOT_SPECS:
        target = ddir / "panel_v2" / "thermometer" / filename
        if only_missing and target.is_file() and target.stat().st_size > 0:
            results.append({"key": key, "status": "skipped", "path": str(target), "note": "已存在"})
            log(f"[thermometer_snapshots] {key}: 跳过（已存在 {target.name}）")
            continue
        script = ROOT / rel_script
        if not script.is_file():
            results.append({"key": key, "status": "missing_script", "path": str(target), "note": f"脚本不存在: {rel_script}"})
            log(f"[thermometer_snapshots] {key}: [降级] 脚本不存在 {rel_script}")
            continue
        st = time.perf_counter()
        rc, msg = _run_sub_script(script, ["--data-dir", str(ddir)] + (["--dry-run"] if dry_run else []), data_dir=ddir, timeout_s=timeout_s)
        dt_s = round(time.perf_counter() - st, 2)
        if rc == 0:
            results.append({"key": key, "status": "ok", "elapsed_s": dt_s, "path": str(target), "note": msg})
            log(f"[thermometer_snapshots] {key}: OK ({dt_s}s) {msg}")
        else:
            results.append({"key": key, "status": "degraded", "elapsed_s": dt_s, "returncode": rc, "path": str(target), "note": msg})
            log(f"[thermometer_snapshots] {key}: [降级] rc={rc} ({dt_s}s) {msg}")

    elapsed = round(time.perf_counter() - t0, 2)
    by_key = {r["key"]: r for r in results}
    ok = bool(by_key.get("index_880008", {}).get("status") in ("ok", "skipped") or (only_missing and any(r["status"] in ("ok", "skipped") for r in results)))
    log(f"[thermometer_snapshots] 完成 ({elapsed}s) · " + " / ".join(f"{r['key']}={r['status']}" for r in results))
    return {"ok": ok, "elapsed_s": elapsed, "results": results}


def main(argv: Sequence[str] | None = None) -> int:
    utf8_stdout()
    ap = argparse.ArgumentParser(description="温度计轻快照统一编排器（880008 + 两融 + 龙虎榜）")
    for opt, kw in (("--data-dir", {"default": str(DEFAULT_DATA_DIR)}), ("--only-missing", {"action": "store_true"}), ("--dry-run", {"action": "store_true"}), ("--timeout", {"type": float, "default": 60.0})):
        ap.add_argument(opt, **kw)
    args = ap.parse_args(argv)
    return 0 if refresh_snapshots(Path(args.data_dir), only_missing=bool(args.only_missing), dry_run=bool(args.dry_run), timeout_s=float(args.timeout))["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
