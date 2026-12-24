# -*- coding: utf-8 -*-
"""sector × concept 语义消歧与产业链直达静态契约及 Node JSDOM 联动单测。"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
DETAIL_RENDER_JS = PLUGIN_DIR / "frontend" / "detail_render.js"
BOARD_UI_JS = PLUGIN_DIR / "frontend" / "board_ui.js"
BRIDGE_MJS = PLUGIN_DIR / "tests" / "js" / "sector_concept_bridge.test.mjs"


def test_sector_concept_disambiguation_and_line_budget() -> None:
    for p in (DETAIL_RENDER_JS, BOARD_UI_JS):
        src = p.read_text(encoding="utf-8")
        lines = len(src.splitlines())
        assert lines <= 600, f"{p.name} 超过 600 行上限：{lines}"
        assert "fetch(" not in src and "window.confirm" not in src

    dr_src = DETAIL_RENDER_JS.read_text(encoding="utf-8")
    ui_src = BOARD_UI_JS.read_text(encoding="utf-8")
    assert "data-sec-concept" in dr_src
    assert "题材图谱：" in dr_src
    assert "产业链" in dr_src
    assert "同花顺概念资金异动榜" in ui_src
    assert "题材图谱 · 产业链追踪" in ui_src
    assert "concept.main" in ui_src


def test_sector_concept_bridge_node_suite() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 Node JSDOM 单测")
    res = subprocess.run(
        [node_bin, "--test", str(BRIDGE_MJS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert res.returncode == 0, f"sector_concept_bridge.test.mjs 失败:\n{res.stdout}\n{res.stderr}"
