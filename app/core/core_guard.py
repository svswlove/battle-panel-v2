# -*- coding: utf-8 -*-
"""Stage 0 双向棘轮守门：Core 冻结、文件行数预算（<=600）、插件测试隔离（create_app）。

CLI:
  python -m app.core.core_guard --write-baseline
  python -m app.core.core_guard --check
"""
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
    if any(part in _EXCLUDED_DIR_PARTS for part in path.parts):
        return True
    name = path.name
    if name.startswith("test_") and path.suffix == ".py":
        return True
    if name.endswith(".test.mjs"):
        return True
    return False


def scan_core_freeze(root: Path | None = None) -> dict[str, int]:
    """扫描 app/core/*.py 与 app/web/{shell*.js,shell*.css,shared/*.js,shared/*.css} 行数。"""
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    candidates: set[Path] = set()

    core_dir = base / "app" / "core"
    if core_dir.is_dir():
        for py in core_dir.rglob("*.py"):
            if "tests" in py.parts or "__pycache__" in py.parts:
                continue
            candidates.add(py)

    web_dir = base / "app" / "web"
    if web_dir.is_dir():
        for pattern in ("shell*.js", "shell*.css"):
            candidates.update(p for p in web_dir.glob(pattern) if p.is_file())
        shared_dir = web_dir / "shared"
        if shared_dir.is_dir():
            for pattern in ("*.js", "*.css"):
                candidates.update(p for p in shared_dir.glob(pattern) if p.is_file())

    result: dict[str, int] = {}
    for path in sorted(candidates, key=lambda p: p.relative_to(base).as_posix()):
        rel = path.relative_to(base).as_posix()
        result[rel] = _count_lines(path)
    return result


def scan_file_budgets(
    root: Path | None = None,
    limit: int = DEFAULT_FILE_BUDGET_LIMIT,
) -> dict[str, int]:
    """扫描 app/ 与 tools/ 下超限（> limit 行）的生产 .py/.js/.mjs 文件。"""
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    result: dict[str, int] = {}
    for top_name in ("app", "tools"):
        top_dir = base / top_name
        if not top_dir.is_dir():
            continue
        for path in sorted(top_dir.rglob("*")):
            if not path.is_file() or path.suffix not in _BUDGET_SUFFIXES:
                continue
            rel_path = path.relative_to(base)
            if _is_excluded_budget_file(rel_path):
                continue
            lines = _count_lines(path)
            if lines > limit:
                result[rel_path.as_posix()] = lines
    return dict(sorted(result.items()))


def scan_test_isolation(root: Path | None = None) -> dict[str, int]:
    """统计 app/plugins/*/tests/*.py 中 create_app( 出现次数（仅保留 >0 的文件）。"""
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    plugins_dir = base / "app" / "plugins"
    if not plugins_dir.is_dir():
        return {}
    result: dict[str, int] = {}
    for pdir in sorted(plugins_dir.iterdir()):
        tests_dir = pdir / "tests"
        if not tests_dir.is_dir():
            continue
        for py in sorted(tests_dir.rglob("*.py")):
            if "__pycache__" in py.parts:
                continue
            text = py.read_text(encoding="utf-8", errors="replace")
            cnt = text.count("create_app(")
            if cnt > 0:
                result[py.relative_to(base).as_posix()] = cnt
    return dict(sorted(result.items()))


def load_baseline_files(path: Path) -> tuple[dict[str, Any], dict[str, int]]:
    """读取基线 JSON，返回 (完整文档, {rel_path: int_value})。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    raw_files = doc.get("files", {})
    files = {str(k): int(v) for k, v in raw_files.items()}
    return doc, files


def check_core_freeze(actual: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """双向棘轮：禁新增 core/shell 文件、禁涨行、已删除文件必须从基线收紧。"""
    errors: list[str] = []
    for rel in sorted(set(actual) - set(baseline)):
        errors.append(f"core_freeze 新增未登记文件: {rel} ({actual[rel]} 行)")
    for rel in sorted(set(actual) & set(baseline)):
        if actual[rel] > baseline[rel]:
            errors.append(
                f"core_freeze 行数超基线: {rel} actual={actual[rel]} > baseline={baseline[rel]}"
            )
    for rel in sorted(set(baseline) - set(actual)):
        errors.append(f"core_freeze 已移除文件未收紧基线: {rel} (请从基线删除)")
    return errors


def check_file_budgets(
    actual: dict[str, int],
    baseline: dict[str, int],
    limit: int = DEFAULT_FILE_BUDGET_LIMIT,
) -> list[str]:
    """双向棘轮：禁新增超限文件、禁存量超限文件涨行、已降至 <=limit 的文件须移出基线。"""
    errors: list[str] = []
    for rel in sorted(set(actual) - set(baseline)):
        errors.append(f"file_budget 新增超 {limit} 行文件: {rel} ({actual[rel]} 行)")
    for rel in sorted(set(actual) & set(baseline)):
        if actual[rel] > baseline[rel]:
            errors.append(
                f"file_budget 超限文件涨行: {rel} actual={actual[rel]} > baseline={baseline[rel]}"
            )
    for rel in sorted(set(baseline) - set(actual)):
        errors.append(f"file_budget 已达标(<= {limit} 行)未收紧基线: {rel} (请从基线删除)")
    return errors


def check_test_isolation(actual: dict[str, int], baseline: dict[str, int]) -> list[str]:
    """双向棘轮：禁新增插件测试调用 create_app(、禁存量涨次、归零文件须移出基线。"""
    errors: list[str] = []
    for rel in sorted(set(actual) - set(baseline)):
        errors.append(f"test_isolation 新增插件测试调用 create_app(: {rel} ({actual[rel]} 次)")
    for rel in sorted(set(actual) & set(baseline)):
        if actual[rel] > baseline[rel]:
            errors.append(
                f"test_isolation create_app( 次数增加: {rel} actual={actual[rel]} > baseline={baseline[rel]}"
            )
    for rel in sorted(set(baseline) - set(actual)):
        errors.append(f"test_isolation 已归零未收紧基线: {rel} (请从基线删除)")
    return errors


def write_baselines(
    root: Path | None = None,
    limit: int = DEFAULT_FILE_BUDGET_LIMIT,
) -> dict[str, Path]:
    """按当前代码树生成三份基线 JSON。"""
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    outputs = {
        "core_freeze": (
            base / CORE_FREEZE_BASELINE_REL,
            {"version": 1, "files": scan_core_freeze(base)},
        ),
        "file_budget": (
            base / FILE_BUDGET_BASELINE_REL,
            {"version": 1, "limit": limit, "files": scan_file_budgets(base, limit=limit)},
        ),
        "test_isolation": (
            base / TEST_ISOLATION_BASELINE_REL,
            {"version": 1, "files": scan_test_isolation(base)},
        ),
    }
    written: dict[str, Path] = {}
    for key, (path, payload) in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        written[key] = path
    return written


def check_all_baselines(root: Path | None = None) -> list[str]:
    """对照三份基线执行全量双向棘轮检查。"""
    base = Path(root).resolve() if root is not None else DEFAULT_ROOT
    errors: list[str] = []

    _, cf_base = load_baseline_files(base / CORE_FREEZE_BASELINE_REL)
    errors.extend(check_core_freeze(scan_core_freeze(base), cf_base))

    fb_doc, fb_base = load_baseline_files(base / FILE_BUDGET_BASELINE_REL)
    limit = int(fb_doc.get("limit", DEFAULT_FILE_BUDGET_LIMIT))
    errors.extend(check_file_budgets(scan_file_budgets(base, limit=limit), fb_base, limit=limit))

    _, ti_base = load_baseline_files(base / TEST_ISOLATION_BASELINE_REL)
    errors.extend(check_test_isolation(scan_test_isolation(base), ti_base))
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stage 0 双向棘轮守门工具")
    parser.add_argument("--root", default="", help="项目根目录（默认自动定位 panel-v2）")
    parser.add_argument("--write-baseline", action="store_true", help="重写三份棘轮基线 JSON")
    parser.add_argument("--check", action="store_true", help="执行双向棘轮校验（默认）")
    parser.add_argument("--limit", type=int, default=DEFAULT_FILE_BUDGET_LIMIT, help="文件行数预算上限")
    args = parser.parse_args(argv)

    root = Path(args.root).resolve() if args.root else DEFAULT_ROOT
    if args.write_baseline:
        written = write_baselines(root, limit=args.limit)
        for key, path in written.items():
            doc, files = load_baseline_files(path)
            print(f"[core_guard] wrote {key}: {path.relative_to(root).as_posix()} ({len(files)} entries)")
        return 0

    errors = check_all_baselines(root)
    if errors:
        for err in errors:
            print(f"[core_guard] FAIL: {err}", file=sys.stderr)
        return 1
    print("[core_guard] PASS: core_freeze + file_budget + test_isolation")
    return 0


if __name__ == "__main__":
    sys.exit(main())
