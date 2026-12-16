# -*- coding: utf-8 -*-
"""Stage 0 双向棘轮守门：Core 冻结、文件行数预算（<=600）、插件测试隔离（create_app）。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

DEFAULT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FILE_BUDGET_LIMIT = 600
CORE_FREEZE_BASELINE_REL = "tools/core_freeze_baseline.json"
FILE_BUDGET_BASELINE_REL = "tools/file_budget_baseline.json"
TEST_ISOLATION_BASELINE_REL = "tools/test_isolation_baseline.json"

_EXCLUDED_DIR_PARTS = frozenset({"tests", "vendor", "legacy", "__pycache__"})
_BUDGET_SUFFIXES = frozenset({".py", ".js", ".mjs"})


def _count_lines(path: Path) -> int:
    return len(path.read_text(encoding="utf-8", errors="replace").splitlines())


def _is_excluded_budget_file(path: Path) -> bool:
    name = path.name
    return (
        any(part in _EXCLUDED_DIR_PARTS for part in path.parts)
        or (name.startswith("test_") and path.suffix == ".py")
        or name.endswith(".test.mjs")
    )


def scan_core_freeze(root: Path | None = None) -> dict[str, int]:
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    candidates: set[Path] = set()
    if (core_dir := base / "app" / "core").is_dir():
        candidates.update(p for p in core_dir.rglob("*.py") if "tests" not in p.parts and "__pycache__" not in p.parts)
    if (web_dir := base / "app" / "web").is_dir():
        for pat in ("shell*.js", "shell*.css"):
            candidates.update(p for p in web_dir.glob(pat) if p.is_file())
        if (shared_dir := web_dir / "shared").is_dir():
            for pat in ("*.js", "*.css"):
                candidates.update(p for p in shared_dir.glob(pat) if p.is_file())
    return {p.relative_to(base).as_posix(): _count_lines(p) for p in sorted(candidates, key=lambda p: p.relative_to(base).as_posix())}


def scan_file_budgets(root: Path | None = None, limit: int = DEFAULT_FILE_BUDGET_LIMIT) -> dict[str, int]:
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    result: dict[str, int] = {}
    for top_name in ("app", "tools"):
        if not (top_dir := base / top_name).is_dir():
            continue
        for path in sorted(top_dir.rglob("*")):
            if not path.is_file() or path.suffix not in _BUDGET_SUFFIXES:
                continue
            rel_path = path.relative_to(base)
            if not _is_excluded_budget_file(rel_path) and (lines := _count_lines(path)) > limit:
                result[rel_path.as_posix()] = lines
    return dict(sorted(result.items()))


def scan_test_isolation(root: Path | None = None) -> dict[str, int]:
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    if not (plugins_dir := base / "app" / "plugins").is_dir():
        return {}
    result: dict[str, int] = {}
    for pdir in sorted(plugins_dir.iterdir()):
        if not (tests_dir := pdir / "tests").is_dir():
            continue
        for py in sorted(tests_dir.rglob("*.py")):
            if "__pycache__" not in py.parts and (cnt := py.read_text(encoding="utf-8", errors="replace").count("create_app(")) > 0:
                result[py.relative_to(base).as_posix()] = cnt
    return dict(sorted(result.items()))


def load_baseline_files(path: Path) -> tuple[dict[str, Any], dict[str, int]]:
    doc = json.loads(path.read_text(encoding="utf-8"))
    return doc, {str(k): int(v) for k, v in doc.get("files", {}).items()}


def _check_ratchet(
    actual: dict[str, int], baseline: dict[str, int],
    add_fmt: str, inc_fmt: str, stale_fmt: str,
) -> list[str]:
    errors = [add_fmt.format(rel=rel, val=actual[rel]) for rel in sorted(set(actual) - set(baseline))]
    errors.extend(inc_fmt.format(rel=rel, actual=actual[rel], base=baseline[rel]) for rel in sorted(set(actual) & set(baseline)) if actual[rel] > baseline[rel])
    errors.extend(stale_fmt.format(rel=rel) for rel in sorted(set(baseline) - set(actual)))
    return errors


def check_core_freeze(actual: dict[str, int], baseline: dict[str, int]) -> list[str]:
    return _check_ratchet(
        actual, baseline,
        "core_freeze 新增未登记文件: {rel} ({val} 行)",
        "core_freeze 行数超基线: {rel} actual={actual} > baseline={base}",
        "core_freeze 已移除文件未收紧基线: {rel} (请从基线删除)",
    )


def check_file_budgets(actual: dict[str, int], baseline: dict[str, int], limit: int = DEFAULT_FILE_BUDGET_LIMIT) -> list[str]:
    return _check_ratchet(
        actual, baseline,
        f"file_budget 新增超 {limit} 行文件: {{rel}} ({{val}} 行)",
        "file_budget 超限文件涨行: {rel} actual={actual} > baseline={base}",
        f"file_budget 已达标(<= {limit} 行)未收紧基线: {{rel}} (请从基线删除)",
    )


def check_test_isolation(actual: dict[str, int], baseline: dict[str, int]) -> list[str]:
    return _check_ratchet(
        actual, baseline,
        "test_isolation 新增插件测试调用 create_app(: {rel} ({val} 次)",
        "test_isolation create_app( 次数增加: {rel} actual={actual} > baseline={base}",
        "test_isolation 已归零未收紧基线: {rel} (请从基线删除)",
    )


def write_baselines(root: Path | None = None, limit: int = DEFAULT_FILE_BUDGET_LIMIT) -> dict[str, Path]:
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    outputs = {
        "core_freeze": (base / CORE_FREEZE_BASELINE_REL, {"version": 1, "files": scan_core_freeze(base)}),
        "file_budget": (base / FILE_BUDGET_BASELINE_REL, {"version": 1, "limit": limit, "files": scan_file_budgets(base, limit=limit)}),
        "test_isolation": (base / TEST_ISOLATION_BASELINE_REL, {"version": 1, "files": scan_test_isolation(base)}),
    }
    written: dict[str, Path] = {}
    for key, (path, payload) in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written[key] = path
    return written


def check_all_baselines(root: Path | None = None) -> list[str]:
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    _, cf_base = load_baseline_files(base / CORE_FREEZE_BASELINE_REL)
    fb_doc, fb_base = load_baseline_files(base / FILE_BUDGET_BASELINE_REL)
    limit = int(fb_doc.get("limit", DEFAULT_FILE_BUDGET_LIMIT))
    _, ti_base = load_baseline_files(base / TEST_ISOLATION_BASELINE_REL)
    return (
        check_core_freeze(scan_core_freeze(base), cf_base)
        + check_file_budgets(scan_file_budgets(base, limit=limit), fb_base, limit=limit)
        + check_test_isolation(scan_test_isolation(base), ti_base)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 0 双向棘轮守门工具")
    parser.add_argument("--root", default="", help="项目根目录（默认自动定位 panel-v2）")
    parser.add_argument("--write-baseline", action="store_true", help="重写三份棘轮基线 JSON")
    parser.add_argument("--check", action="store_true", help="执行双向棘轮校验（默认）")
    parser.add_argument("--limit", type=int, default=DEFAULT_FILE_BUDGET_LIMIT, help="文件行数预算上限")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve() if args.root else DEFAULT_ROOT
    if args.write_baseline:
        for key, path in write_baselines(root, limit=args.limit).items():
            _, files = load_baseline_files(path)
            print(f"[core_guard] wrote {key}: {path.relative_to(root).as_posix()} ({len(files)} entries)")
        return 0
    if errors := check_all_baselines(root):
        for err in errors:
            print(f"[core_guard] FAIL: {err}", file=sys.stderr)
        return 1
    print("[core_guard] PASS: core_freeze + file_budget + test_isolation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
