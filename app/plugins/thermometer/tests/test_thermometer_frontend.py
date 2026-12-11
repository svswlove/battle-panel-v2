# -*- coding: utf-8 -*-
"""thermometer 前端重构契约、零裸色、import 零副作用与 Node 单测守门。"""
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
NODE_UNITS_FILE = PLUGIN_DIR / "tests" / "js" / "thermometer_units.mjs"
NODE_FE_TEST_FILE = PLUGIN_DIR / "tests" / "js" / "thermometer_frontend.test.mjs"
NODE_CDP_FILE = PLUGIN_DIR / "tests" / "js" / "thermometer_card.cdp.mjs"

EXPECTED_SUBMODULES = ("charts.js", "css.js", "helpers.js", "sections.js")


def _all_js_files() -> list[Path]:
    files = [FRONTEND_JS]
    if FRONTEND_SUB_DIR.exists():
        files.extend(sorted(FRONTEND_SUB_DIR.glob("*.js")))
    return files


def _entry_src() -> str:
    return FRONTEND_JS.read_text(encoding="utf-8")


def _all_src() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in _all_js_files())


def test_frontend_files_present_and_within_600_lines() -> None:
    for name in EXPECTED_SUBMODULES:
        p = FRONTEND_SUB_DIR / name
        assert p.exists(), "缺少子模块：%s" % p
    for p in _all_js_files():
        lines = len(p.read_text(encoding="utf-8").splitlines())
        assert lines <= 600, "%s 超过 600 行上限：%d" % (p.name, lines)


def test_only_local_relative_imports_and_zero_top_level_dom() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"^\s*import\s+[\s\S]*?from\s+['\"]([^'\"]+)['\"]", src, re.M):
            spec = m.group(1)
            assert spec.startswith("./"), "%s 出现非本地相对 import：%s" % (p.name, spec)
            assert ".." not in spec, "%s 禁止越界相对 import：%s" % (p.name, spec)
        assert not re.search(r"^(?:if\s*\([^)]*\bdocument\b|document\.|window\.)", src, re.M), (
            "%s 存在顶层 DOM 副作用语句" % p.name
        )
    assert "injectStyle();" in _entry_src()


def test_zero_raw_hex_or_rgb_colors() -> None:
    for p in _all_js_files():
        src = p.read_text(encoding="utf-8")
        hex_found = re.findall(r"#[0-9a-fA-F]{3,8}\b", src)
        assert not hex_found, "%s 出现裸 hex 色值：%s" % (p.name, hex_found[:8])
        rgb_found = re.findall(r"rgba?\([^)]*\)", src, re.I)
        assert not rgb_found, "%s 出现裸 rgb/rgba 色值：%s" % (p.name, rgb_found[:8])


def test_visual_and_shell_contract_markers() -> None:
    src = _all_src()
    for marker in (
        "pv-card",
        "thm-hero",
        "thm-gauge-svg",
        "--temp-cool",
        "--temp-mid",
        "--temp-warm",
        "--temp-hot",
        "--temp-very-hot",
        "thm-dim-card",
        "thm-ruler-row",
        "thm-score-area",
        "thm-zone-ice",
        "thm-zone-hot",
        "thm-cross-v",
        "thm-tip",
        "冰点",
        "偏冷",
        "中性",
        "偏热",
        "过热",
    ):
        assert marker in src, "thermometer 前端缺少关键重构标识：%s" % marker


def test_manifest_card_matches_frontend() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ids = [c["id"] for c in data["frontend"]["cards"]]
    assert ids == ["thermometer.main"]
    src = _entry_src()
    assert "export default" in src
    assert "id: 'thermometer.main'" in src
    assert "mount(" in src and "unmount(" in src


def test_js_syntax_valid_with_node() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --check")
    for p in _all_js_files() + [NODE_UNITS_FILE, NODE_FE_TEST_FILE, NODE_CDP_FILE]:
        res = subprocess.run([node_bin, "--check", str(p)], capture_output=True, text=True)
        assert res.returncode == 0, "%s 语法检查失败:\n%s" % (p.name, res.stderr)


def test_node_unit_and_frontend_tests_pass() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node 单测")
    for cmd in ([node_bin, str(NODE_UNITS_FILE)], [node_bin, "--test", str(NODE_FE_TEST_FILE)]):
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert res.returncode == 0, "Node 单测失败 (%s):\n%s\n%s" % (cmd, res.stdout, res.stderr)
