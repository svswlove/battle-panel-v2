# -*- coding: utf-8 -*-
"""Stage 0 双向棘轮守门测试：Core 冻结、文件行数预算（<=600）、插件测试隔离（create_app）。"""
from __future__ import annotations

import json
from pathlib import Path

from app.core import core_guard

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------- 真实仓库三棘轮守门


def test_core_freeze_baseline_schema_and_ratchet() -> None:
    baseline_path = ROOT / core_guard.CORE_FREEZE_BASELINE_REL
    doc, baseline = core_guard.load_baseline_files(baseline_path)
    assert doc.get("version") == 1
    assert isinstance(doc.get("files"), dict) and len(baseline) > 0
    assert list(baseline.keys()) == sorted(baseline.keys())
    assert all(isinstance(v, int) and v >= 0 for v in baseline.values())

    actual = core_guard.scan_core_freeze(ROOT)
    errors = core_guard.check_core_freeze(actual, baseline)
    assert not errors, "\n".join(errors)


def test_file_budget_baseline_schema_and_ratchet() -> None:
    baseline_path = ROOT / core_guard.FILE_BUDGET_BASELINE_REL
    doc, baseline = core_guard.load_baseline_files(baseline_path)
    assert doc.get("version") == 1
    limit = int(doc.get("limit", 0))
    assert limit == core_guard.DEFAULT_FILE_BUDGET_LIMIT
    assert list(baseline.keys()) == sorted(baseline.keys())
    assert all(isinstance(v, int) and v > limit for v in baseline.values())

    actual = core_guard.scan_file_budgets(ROOT, limit=limit)
    errors = core_guard.check_file_budgets(actual, baseline, limit=limit)
    assert not errors, "\n".join(errors)


def test_test_isolation_baseline_schema_and_ratchet() -> None:
    baseline_path = ROOT / core_guard.TEST_ISOLATION_BASELINE_REL
    doc, baseline = core_guard.load_baseline_files(baseline_path)
    assert doc.get("version") == 1
    assert list(baseline.keys()) == sorted(baseline.keys())
    assert all(isinstance(v, int) and v > 0 for v in baseline.values())

    actual = core_guard.scan_test_isolation(ROOT)
    errors = core_guard.check_test_isolation(actual, baseline)
    assert not errors, "\n".join(errors)


# ---------------------------------------------------------------- 合成目录正/反例校验


def _make_fake_repo(tmp_path: Path) -> Path:
    (tmp_path / "app" / "core").mkdir(parents=True)
    (tmp_path / "app" / "web" / "shared").mkdir(parents=True)
    (tmp_path / "app" / "plugins" / "alpha" / "tests").mkdir(parents=True)
    (tmp_path / "tools").mkdir(parents=True)

    (tmp_path / "app" / "core" / "alpha.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    (tmp_path / "app" / "web" / "shell.js").write_text("// 1\n// 2\n// 3\n", encoding="utf-8")
    (tmp_path / "app" / "web" / "shared" / "dom.css").write_text(".a{}\n", encoding="utf-8")
    (tmp_path / "app" / "plugins" / "alpha" / "backend.py").write_text(
        "\n".join(f"v{i} = {i}" for i in range(12)) + "\n", encoding="utf-8"
    )
    (tmp_path / "app" / "plugins" / "alpha" / "tests" / "test_alpha.py").write_text(
        "def test_ok():\n    app = create_app()\n", encoding="utf-8"
    )
    # 排除项：tests / vendor / legacy / test_*.py / *.test.mjs 不计入 file_budget
    (tmp_path / "app" / "plugins" / "alpha" / "vendor").mkdir(parents=True)
    (tmp_path / "app" / "plugins" / "alpha" / "vendor" / "big.js").write_text(
        "\n".join("//" for _ in range(50)) + "\n", encoding="utf-8"
    )
    (tmp_path / "tools" / "test_big.py").write_text(
        "\n".join("x = 1" for _ in range(50)) + "\n", encoding="utf-8"
    )
    (tmp_path / "tools" / "ui.test.mjs").write_text(
        "\n".join("//" for _ in range(50)) + "\n", encoding="utf-8"
    )
    return tmp_path


def test_core_freeze_bidirectional_ratchet(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path)
    core_guard.write_baselines(repo, limit=10)
    _, base = core_guard.load_baseline_files(repo / core_guard.CORE_FREEZE_BASELINE_REL)
    assert sorted(base.keys()) == [
        "app/core/alpha.py",
        "app/web/shared/dom.css",
        "app/web/shell.js",
    ]
    assert core_guard.check_core_freeze(core_guard.scan_core_freeze(repo), base) == []

    # 1) 新增未登记 core 文件 -> 失败
    (repo / "app" / "core" / "sneak.py").write_text("z = 1\n", encoding="utf-8")
    errs = core_guard.check_core_freeze(core_guard.scan_core_freeze(repo), base)
    assert any("新增未登记文件" in e and "sneak.py" in e for e in errs)
    (repo / "app" / "core" / "sneak.py").unlink()

    # 2) 存量 core 文件涨行 -> 失败
    (repo / "app" / "core" / "alpha.py").write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")
    errs = core_guard.check_core_freeze(core_guard.scan_core_freeze(repo), base)
    assert any("行数超基线" in e and "alpha.py" in e for e in errs)

    # 3) 存量 core 文件缩行 -> 允许
    (repo / "app" / "core" / "alpha.py").write_text("x = 1\n", encoding="utf-8")
    assert core_guard.check_core_freeze(core_guard.scan_core_freeze(repo), base) == []

    # 4) 存量 core 文件被删除但基线未收紧 -> 失败
    (repo / "app" / "web" / "shared" / "dom.css").unlink()
    errs = core_guard.check_core_freeze(core_guard.scan_core_freeze(repo), base)
    assert any("已移除文件未收紧基线" in e and "dom.css" in e for e in errs)


def test_file_budget_bidirectional_ratchet_and_exclusions(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path)
    core_guard.write_baselines(repo, limit=10)
    doc, base = core_guard.load_baseline_files(repo / core_guard.FILE_BUDGET_BASELINE_REL)
    assert doc["limit"] == 10
    # 只有 backend.py (12 行 > 10) 入基线，vendor/test_*.py/*.test.mjs 均被排除
    assert base == {"app/plugins/alpha/backend.py": 12}
    assert core_guard.check_file_budgets(core_guard.scan_file_budgets(repo, limit=10), base, limit=10) == []

    # 1) 新增超限文件 -> 失败
    (repo / "tools" / "huge.py").write_text("\n".join("a = 1" for _ in range(11)) + "\n", encoding="utf-8")
    errs = core_guard.check_file_budgets(core_guard.scan_file_budgets(repo, limit=10), base, limit=10)
    assert any("新增超 10 行文件" in e and "tools/huge.py" in e for e in errs)
    (repo / "tools" / "huge.py").unlink()

    # 2) 存量超限文件继续涨行 -> 失败
    (repo / "app" / "plugins" / "alpha" / "backend.py").write_text(
        "\n".join(f"v{i} = {i}" for i in range(13)) + "\n", encoding="utf-8"
    )
    errs = core_guard.check_file_budgets(core_guard.scan_file_budgets(repo, limit=10), base, limit=10)
    assert any("超限文件涨行" in e and "backend.py" in e for e in errs)

    # 3) 存量超限文件降至 <= limit，但基线未删除 -> 反向棘轮失败
    (repo / "app" / "plugins" / "alpha" / "backend.py").write_text("x = 1\n", encoding="utf-8")
    errs = core_guard.check_file_budgets(core_guard.scan_file_budgets(repo, limit=10), base, limit=10)
    assert any("未收紧基线" in e and "backend.py" in e for e in errs)


def test_test_isolation_bidirectional_ratchet(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path)
    core_guard.write_baselines(repo, limit=10)
    _, base = core_guard.load_baseline_files(repo / core_guard.TEST_ISOLATION_BASELINE_REL)
    assert base == {"app/plugins/alpha/tests/test_alpha.py": 1}
    assert core_guard.check_test_isolation(core_guard.scan_test_isolation(repo), base) == []

    # 1) 新增插件测试调用 create_app( -> 失败
    (repo / "app" / "plugins" / "alpha" / "tests" / "test_new.py").write_text(
        "create_app()\n", encoding="utf-8"
    )
    errs = core_guard.check_test_isolation(core_guard.scan_test_isolation(repo), base)
    assert any("新增插件测试调用" in e and "test_new.py" in e for e in errs)
    (repo / "app" / "plugins" / "alpha" / "tests" / "test_new.py").unlink()

    # 2) 存量测试文件增加 create_app( 次数 -> 失败
    (repo / "app" / "plugins" / "alpha" / "tests" / "test_alpha.py").write_text(
        "create_app()\ncreate_app()\n", encoding="utf-8"
    )
    errs = core_guard.check_test_isolation(core_guard.scan_test_isolation(repo), base)
    assert any("次数增加" in e and "test_alpha.py" in e for e in errs)

    # 3) 归零但基线未收紧 -> 反向棘轮失败
    (repo / "app" / "plugins" / "alpha" / "tests" / "test_alpha.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    errs = core_guard.check_test_isolation(core_guard.scan_test_isolation(repo), base)
    assert any("已归零未收紧基线" in e and "test_alpha.py" in e for e in errs)


def test_cli_write_and_check(tmp_path: Path) -> None:
    repo = _make_fake_repo(tmp_path)
    assert core_guard.main(["--root", str(repo), "--write-baseline", "--limit", "10"]) == 0
    assert core_guard.main(["--root", str(repo), "--check"]) == 0
    doc = json.loads((repo / core_guard.FILE_BUDGET_BASELINE_REL).read_text(encoding="utf-8"))
    assert doc["version"] == 1 and doc["limit"] == 10
