# -*- coding: utf-8 -*-
"""panel-v2 壳层 Google Pixel 点阵与 Antigravity 粒子动效契约测试。

职责：
    校验 shell_fx.js 存在性、行长上限、零裸色值、data-un="1" 防批注扫描标记，
    以及 shell.html 四档动效、shell.css 像素点阵/共享滑块/降级关闭与 shell_ctxmenu.js 安全三角契约。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_shell_fx_module_contract() -> None:
    """shell_fx.js 必须存在、<=600 行、无裸色、通过 node --check 且带 data-un 隔离。"""
    fx_path = WEB / "shell_fx.js"
    assert fx_path.is_file(), "缺少 app/web/shell_fx.js"
    src = _read(fx_path)
    lines = src.splitlines()
    assert len(lines) <= 600, f"shell_fx.js 行数超 600: {len(lines)}"

    assert re.search(r"export\s+(?:function|const)\s+normalizeFx\b", src), "shell_fx.js 缺少符号: normalizeFx"
    for sym in ("export function createShellFx", "pulseTopBar", "animateStageEntrance", "attachSegPill"):
        assert sym in src, f"shell_fx.js 缺少符号: {sym}"

    assert not re.findall(r"#[0-9a-fA-F]{3,8}\b", src), "shell_fx.js 出现裸 hex"
    assert not re.findall(r"rgba?\([^)]*\)", src), "shell_fx.js 出现裸 rgba"
    assert "setAttribute('data-un', '1')" in src, "画布与脉冲条必须带 data-un='1'"
    assert src.count("makeLayer(") >= 3, "必须挂载 bgCanvas / burstCanvas / pulseEl 三个 data-un 层"

    node_bin = shutil.which("node")
    if node_bin:
        res = subprocess.run([node_bin, "--check", str(fx_path)], capture_output=True, text=True)
        assert res.returncode == 0, f"shell_fx.js 语法检查失败:\n{res.stderr}"


def test_shell_html_four_fx_tiers() -> None:
    """shell.html 必须保留四档动效按钮：off / light / mid / vivid。"""
    html = _read(WEB / "shell.html")
    for level in ("off", "light", "mid", "vivid"):
        assert f'data-fx="{level}"' in html, f"shell.html 缺少 data-fx=\"{level}\""


def test_shell_css_pixel_fx_and_degrade_rules() -> None:
    """shell.css 必须包含四档、画布层、共享滑块、点阵加载、呼吸灯与子菜单安全展开规则。"""
    css = _read(WEB / "shell.css")
    for marker in (
        'html[data-userfx="light"]',
        'html[data-userfx="off"]',
        ".fx-canvas",
        ".fx-bg",
        ".fx-burst",
        ".main-pulse",
        ".seg-pill",
        ".ctx-sub.is-open>.ctx-submenu",
        "@keyframes pxMatrix",
        "@keyframes pxMatrixSm",
        "@keyframes lampPulse",
    ):
        assert marker in css, f"shell.css 缺少规则: {marker}"
    assert re.search(r'html\[data-userfx="light"\]\s+(?::is\([^)]*)?\.fx-canvas', css), "shell.css 缺少 light 档 .fx-canvas 降级规则"
    assert re.search(r'html\[data-userfx="off"\]\s+(?::is\([^)]*)?\.fx-canvas', css), "shell.css 缺少 off 档 .fx-canvas 降级规则"


def test_shell_ctxmenu_origin_and_safe_triangle() -> None:
    """shell_ctxmenu.js 必须具备动态 transformOrigin 与安全三角防误触判定。"""
    src = _read(WEB / "shell_ctxmenu.js")
    for marker in ("function inTriangle(", "transformOrigin", "is-open"):
        assert marker in src, f"shell_ctxmenu.js 缺少实现: {marker}"


def test_shell_js_within_600_lines_and_wired() -> None:
    """shell.js 必须保持 <=600 行并正确接入 createShellFx。"""
    src = _read(WEB / "shell.js")
    lines = src.splitlines()
    assert len(lines) <= 600, f"shell.js 行数超 600: {len(lines)}"
    assert "createShellFx" in src and "normalizeFx" in src


def test_fx_burst_layer_above_context_menus() -> None:
    """自定义彗星光标画布 #fx-burst 必须高于全局右键菜单与告警右键菜单，且保持点击穿透。"""
    shell_css = _read(WEB / "shell.css")
    craft_css = _read(WEB / "themes" / "base_craft.css")
    alert_css = _read(WEB.parent / "plugins" / "alert" / "frontend" / "css.js")
    m_burst = re.search(r"--z-fx-burst\s*:\s*(\d+)", shell_css)
    m_ctx = re.search(r"\.ctx-menu\{[^}]*z-index\s*:\s*(\d+)", shell_css)
    m_al = re.search(r"\.al-menu\{[^}]*z-index\s*:\s*(\d+)", alert_css)
    assert m_burst and m_ctx and m_al, "未找到 --z-fx-burst / .ctx-menu / .al-menu 的 z-index 定义"
    z_burst, z_ctx, z_al = int(m_burst.group(1)), int(m_ctx.group(1)), int(m_al.group(1))
    assert z_burst > z_ctx, f"--z-fx-burst ({z_burst}) 必须大于 .ctx-menu ({z_ctx})"
    assert z_burst > z_al, f"--z-fx-burst ({z_burst}) 必须大于 .al-menu ({z_al})"
    assert "pointer-events:none" in craft_css.split(".fx-canvas.fx-burst{")[1].split("}")[0]
