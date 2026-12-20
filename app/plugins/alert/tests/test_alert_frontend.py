# -*- coding: utf-8 -*-
"""alert 卡片前端模块化、零裸色、纯预警契约与 Node 单测守门。"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS = PLUGIN_DIR / "frontend.js"
FRONTEND_SUB_DIR = PLUGIN_DIR / "frontend"
MANIFEST = PLUGIN_DIR / "plugin.json"
NODE_TEST_DIR = PLUGIN_DIR / "tests" / "js"

EXPECTED_SUBMODULES = ("banner.js", "css.js", "cards.js", "decision.js", "expiry.js", "form.js", "ruler.js", "utils.js")


def _all_js_files() -> list:
    files = [FRONTEND_JS]
    if FRONTEND_SUB_DIR.exists():
        files.extend(sorted(FRONTEND_SUB_DIR.glob("*.js")))
    return files


def _entry_src() -> str:
    return FRONTEND_JS.read_text(encoding="utf-8")


def _all_src() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in _all_js_files())


def test_submodules_present_and_within_600_lines() -> None:
    for name in EXPECTED_SUBMODULES:
        p = FRONTEND_SUB_DIR / name
        assert p.exists(), "缺少子模块：%s" % p
    for p in _all_js_files():
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限：%d" % (p.name, lines)


def test_only_local_relative_imports() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^\s*import\s+[\s\S]*?from\s+['\"]([^'\"]+)['\"]", src, re.M):
            spec = m.group(1)
            assert spec.startswith("./"), "%s 出现非本地相对 import：%s" % (p.name, spec)
            assert ".." not in spec, "%s 禁止越界相对 import：%s" % (p.name, spec)


def test_no_top_level_dom_side_effects() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        assert not re.search(r"^(?:if\s*\([^)]*\bdocument\b|document\.)", src, re.M), (
            "%s 存在顶层 DOM 副作用语句" % p.name
        )
    assert "ensureCss();" in _entry_src()


def test_no_raw_hex_or_rgb_colors() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hex_found = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        assert not hex_found, "%s 出现裸 hex 色值：%s" % (p.name, hex_found[:8])
        rgb_found = re.findall(r"rgba?\([^)]*\)", src, re.I)
        assert not rgb_found, "%s 出现裸 rgb/rgba 色值：%s" % (p.name, rgb_found[:8])


def test_pure_alert_no_order_position_account_entries() -> None:
    """严守纯预警、零下单 / 零持仓 / 零账户 / 零仓位契约。"""
    src = _all_src()
    for banned in ("下单", "委托单", "持仓市值", "可用资金", "仓位占比", "/api/order", "/api/ledger", "/api/condition", "PaperOrder"):
        assert banned not in src, "alert 前端严禁引入交易/持仓/账户入口：%s" % banned


def test_visual_and_shell_contract_markers() -> None:
    src = _all_src()
    for marker in (
        "al-cmd",
        "al-drawer",
        "al-ruler",
        "pv-card",
        "data-open-kline",
        "position:sticky",
        "var(--ease-out)",
        "已触发",
        "监控中",
        "今日决策点",
        "已静默",
    ):
        assert marker in src, "alert 前端缺少关键重构标识：%s" % marker


def test_manifest_card_matches_frontend() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ids = [c["id"] for c in data["frontend"]["cards"]]
    assert ids == ["alert.main"]
    src = _entry_src()
    assert "export default" in src
    assert "id: 'alert.main'" in src
    assert "mount(" in src and "unmount:" in src and "refresh:" in src


def test_js_syntax_valid_with_node() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --check")
    test_files = sorted(NODE_TEST_DIR.glob("*.test.mjs"))
    assert test_files
    for p in _all_js_files() + test_files:
        res = subprocess.run([node_bin, "--check", str(p)], capture_output=True, text=True)
        assert res.returncode == 0, "%s 语法检查失败:\n%s" % (p.name, res.stderr)


def test_node_unit_tests_pass() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --test")
    test_files = [str(p) for p in sorted(NODE_TEST_DIR.glob("*.test.mjs"))]
    assert len(test_files) >= 2
    res = subprocess.run(
        [node_bin, "--test", *test_files],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert res.returncode == 0, "Node 单测失败:\n%s\n%s" % (res.stdout, res.stderr)
