# -*- coding: utf-8 -*-
"""tools/run_pytest_parallel.py · 零外部依赖多进程分片 pytest 运行器。

特性：
1. 纯 Python stdlib，不依赖 pytest-xdist；
2. 遵循 pytest.ini 的 norecursedirs 规则发现 app/ 与 tools/ 下全部测试文件；
3. 按文件体积 + 重套件权重做 LPT 均衡分片，默认 8 进程并行（16 核机器友好）；
4. 每个分片独享临时 PANEL_V2_OUT_DIR / PANEL_V2_PAPER_DIR / pytest cache_dir，
   并固定 PANEL_V2_FEED=0、PANEL_V2_LIVE_QUOTES=0、PYTHONUTF8=1，杜绝跨分片冲突；
5. 精确汇总 passed / failed / errors / skipped / xfailed / xpassed，
   任一分片非零退出即打印完整失败输出并返回非零退出码。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PY = os.environ.get("PANEL_V2_PYTHON") or sys.executable
SKIP_DIRS = frozenset({"_vendor_src", "__pycache__", ".pytest_cache", ".git"})
SUMMARY_RE = re.compile(
    r"(\d+)\s+(passed|failed|errors?|skipped|xfailed|xpassed|deselected)\b"
)

HEAVY_BOOSTS: tuple[tuple[str, float], ...] = (
    ("app/plugins/paper/tests/", 3.0),
    ("app/plugins/sim/tests/", 2.5),
    ("app/plugins/intraday/tests/", 2.2),
    ("app/plugins/kline/tests/", 1.8),
    ("app/plugins/selection/tests/", 1.6),
    ("app/tests/test_invariants_formal.py", 3.0),
    ("app/tests/test_single_source.py", 2.0),
    ("app/tests/", 1.5),
)


def _skip_dir(name: str) -> bool:
    return name in SKIP_DIRS or name.startswith("_tmp")


def discover_test_files(targets: list[str]) -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for raw in targets:
        p = Path(raw)
        if not p.is_absolute():
            p = ROOT / p
        if p.is_file():
            key = os.path.normcase(str(p.resolve()))
            if key not in seen:
                seen.add(key)
                found.append(p)
            continue
        if not p.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(p):
            dirnames[:] = sorted(d for d in dirnames if not _skip_dir(d))
            for fn in sorted(filenames):
                if fn.endswith(".py") and (fn.startswith("test_") or fn.endswith("_test.py")):
                    fp = Path(dirpath) / fn
                    key = os.path.normcase(str(fp))
                    if key not in seen:
                        seen.add(key)
                        found.append(fp)
    return found


def _file_weight(path: Path) -> float:
    rel = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.as_posix()
    try:
        sz = float(max(512, path.stat().st_size))
    except OSError:
        sz = 2048.0
    for prefix, mult in HEAVY_BOOSTS:
        if rel.startswith(prefix) or rel == prefix:
            sz *= mult
            break
    return sz


def partition_shards(files: list[Path], workers: int) -> list[list[str]]:
    if not files:
        return []
    n_shards = max(1, min(workers, len(files)))
    weighted = sorted(
        ((_file_weight(f), f.relative_to(ROOT).as_posix() if f.is_relative_to(ROOT) else str(f)) for f in files),
        key=lambda x: (-x[0], x[1]),
    )
    loads = [0.0] * n_shards
    shards: list[list[str]] = [[] for _ in range(n_shards)]
    for w, rel in weighted:
        idx = min(range(n_shards), key=lambda i: loads[i])
        shards[idx].append(rel)
        loads[idx] += w
    return [sorted(s) for s in shards if s]


def _parse_counts(output: str) -> dict[str, int]:
    counts = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfailed": 0, "xpassed": 0}
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    for ln in reversed(lines[-8:]):
        hits = SUMMARY_RE.findall(ln)
        if hits:
            for num_s, kind in hits:
                k = "error" if kind.startswith("error") else kind
                if k in counts:
                    counts[k] = int(num_s)
            break
    return counts


def _run_shard(shard_idx: int, files: list[str], timeout_s: int, *, isolate_out_dir: bool = False) -> dict[str, Any]:
    tmp_dir = Path(tempfile.mkdtemp(prefix=f"panel_v2_pytest_s{shard_idx}_"))
    paper_dir = tmp_dir / "paper"
    cache_dir = tmp_dir / "pytest_cache"
    paper_dir.mkdir(parents=True, exist_ok=True)
    base_env = {k: v for k, v in os.environ.items() if k != "PANEL_KLINE_LOCAL"}
    env = {
        **base_env,
        "PANEL_V2_PYTHON": PY,
        "PANEL_V2_PAPER_DIR": str(paper_dir),
        "PANEL_V2_FEED": "0",
        "PANEL_V2_LIVE_QUOTES": "0",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    if isolate_out_dir:
        out_dir = tmp_dir / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        env["PANEL_V2_OUT_DIR"] = str(out_dir)
    cmd = [PY, "-m", "pytest", "-q", "--tb=short", "-o", f"cache_dir={cache_dir}", *files]
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout_s, env=env,
        )
        elapsed = round(time.perf_counter() - t0, 2)
        combined = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        return {
            "shard": shard_idx,
            "files": len(files),
            "returncode": proc.returncode,
            "elapsed_s": elapsed,
            "counts": _parse_counts(combined),
            "output": combined.strip(),
        }
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "shard": shard_idx,
            "files": len(files),
            "returncode": 124,
            "elapsed_s": elapsed,
            "counts": {"passed": 0, "failed": 0, "error": 1, "skipped": 0, "xfailed": 0, "xpassed": 0},
            "output": f"Shard {shard_idx} timed out after {timeout_s}s: {exc}",
        }
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_parallel(targets: list[str], workers: int = 8, timeout_s: int = 300, *, isolate_out_dir: bool = False) -> dict[str, Any]:
    files = discover_test_files(targets)
    shards = partition_shards(files, workers)
    t0 = time.perf_counter()
    results: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=max(1, len(shards))) as pool:
        futs = {pool.submit(_run_shard, idx, sh, timeout_s, isolate_out_dir=isolate_out_dir): idx for idx, sh in enumerate(shards)}
        for fut in as_completed(futs):
            results.append(fut.result())
    results.sort(key=lambda r: r["shard"])
    wall_s = round(time.perf_counter() - t0, 2)
    totals = {"passed": 0, "failed": 0, "error": 0, "skipped": 0, "xfailed": 0, "xpassed": 0}
    for r in results:
        for k in totals:
            totals[k] += r["counts"].get(k, 0)
    failed_shards = [r for r in results if r["returncode"] != 0]
    ok = (len(failed_shards) == 0) and totals["failed"] == 0 and totals["error"] == 0
    return {
        "ok": ok,
        "wall_s": wall_s,
        "workers": len(shards),
        "total_files": len(files),
        "totals": totals,
        "shards": results,
    }


def _format_summary(report: dict[str, Any]) -> str:
    t = report["totals"]
    parts = [f"{t['passed']} passed"]
    for key, label in (("failed", "failed"), ("error", "error"), ("skipped", "skipped"), ("xfailed", "xfailed"), ("xpassed", "xpassed")):
        if t[key]:
            parts.append(f"{t[key]} {label}")
    return f"{', '.join(parts)} in {report['wall_s']:.2f}s ({report['workers']} shards, {report['total_files']} files)"


def main() -> int:
    default_workers = int(os.environ.get("PANEL_V2_PYTEST_WORKERS") or str(min(8, max(4, os.cpu_count() or 8))))
    ap = argparse.ArgumentParser(description="panel-v2 parallel stdlib pytest runner")
    ap.add_argument("targets", nargs="*", default=["app", "tools"], help="Test dirs or files (default: app tools)")
    ap.add_argument("-w", "--workers", type=int, default=default_workers, help="Parallel shards (default: min(8, cpu))")
    ap.add_argument("--timeout", type=int, default=300, help="Per-shard timeout seconds (default: 300)")
    ap.add_argument("--isolate-out-dir", action="store_true", help="Also isolate PANEL_V2_OUT_DIR per shard")
    ap.add_argument("--json", action="store_true", help="Print JSON report")
    args = ap.parse_args()

    report = run_parallel(args.targets, workers=max(1, min(16, args.workers)), timeout_s=args.timeout, isolate_out_dir=args.isolate_out_dir)
    if args.json:
        slim = {**report, "shards": [{k: v for k, v in s.items() if k != "output"} for s in report["shards"]]}
        print(json.dumps(slim, ensure_ascii=False, indent=2))
    else:
        for s in report["shards"]:
            st = "OK" if s["returncode"] == 0 else f"FAIL(rc={s['returncode']})"
            c = s["counts"]
            print(f"[shard {s['shard']}] {st:<12} {s['elapsed_s']:5.2f}s | {s['files']:2d} files | {c['passed']} passed, {c['failed']} failed, {c['skipped']} skipped")
        for s in report["shards"]:
            if s["returncode"] != 0:
                print(f"\n=== SHARD {s['shard']} FAILURE OUTPUT (rc={s['returncode']}) ===")
                print(s["output"])
        print(_format_summary(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
