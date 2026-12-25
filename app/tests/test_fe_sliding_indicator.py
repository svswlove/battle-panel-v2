# -*- coding: utf-8 -*-
"""panel-v2 滑动激活指示器（Sliding Active Indicator）静态契约与 Node 行为门禁测试。

守门目标：
1. 公共模块 app/web/v2_sliding_indicator.js 与 app/web/themes/base_craft.css 零裸色值、零硬编码时长、<=600 行；
2. 仅允许动画 GPU 合成层属性（transform / opacity），严禁对 left / width / top 或 all 做过渡；
3. 双降级通道（html[data-userfx="off"] 与 @media (prefers-reduced-motion: reduce)）彻底归零；
4. 壳层 .shell-subtabs-track 与 selection / review / daxiao / valuation 分段槽均完成接线且不触碰 core_freeze 冻结文件；
5. 运行 app/tests/js/sliding_indicator.test.mjs 锁死首次挂载不动画、A->B->C 中断重定向、ResizeObserver 瞬移校准与跨 Host 接力。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "app" / "web"
PLUGINS = ROOT / "app" / "plugins"
SLIDING_JS = WEB / "v2_sliding_indicator.js"
CRAFT_CSS = WEB / "themes" / "base_craft.css"
SHELL_HTML = WEB / "shell.html"
NODE_SUITE = ROOT / "app" / "tests" / "js" / "sliding_indicator.test.mjs"

HEX_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b")
RAW_COLOR_RE = re.compile(r"\b(?:rgba?|hsla?)\s*\(", re.I)


def test_sliding_indicator_module_and_shell_wiring() -> None:
    assert SLIDING_JS.is_file(), "缺少 app/web/v2_sliding_indicator.js"
    src = SLIDING_JS.read_text(encoding="utf-8")
    lines = src.splitlines()
    assert len(lines) <= 600, f"v2_sliding_indicator.js 超 600 行预算: {len(lines)}"
    assert not HEX_RE.findall(src), "v2_sliding_indicator.js 严禁裸 hex 色值"
    assert not RAW_COLOR_RE.findall(src), "v2_sliding_indicator.js 严禁裸 rgb/rgba/hsl 色值"
    assert not re.findall(r"\b\d+(?:\.\d+)?(?:ms|s)\b", src), "v2_sliding_indicator.js 严禁硬编码 ms/s 时长"

    for sym in (
        "export function bindSlidingTrack",
        "export function createSlidingIndicatorObserver",
        "export function isSlidingMotionReduced",
        "ResizeObserver",
        "MutationObserver",
        "prefers-reduced-motion: reduce",
        "data-userfx",
    ):
        assert sym in src, f"v2_sliding_indicator.js 缺少关键实现: {sym}"

    html = SHELL_HTML.read_text(encoding="utf-8")
    assert 'src="/static/v2_sliding_indicator.js"' in html, "shell.html 未挂载 v2_sliding_indicator.js"


def test_base_craft_css_compositor_only_and_dual_degrade() -> None:
    css = CRAFT_CSS.read_text(encoding="utf-8")
    assert not HEX_RE.findall(css), "base_craft.css 严禁裸 hex 色值"
    assert not RAW_COLOR_RE.findall(css), "base_craft.css 严禁裸 rgb/rgba/hsl 色值"

    for required in (
        "[data-pv-glide],.shell-subtabs-track{",
        "[data-pv-glide]::before,.shell-subtabs-track::before{",
        '[data-pv-glide="underline"]::before{',
        ':is([data-pv-glide],.shell-subtabs-track)[data-pv-glide-ready="1"]::before{opacity:1}',
        ':is([data-pv-glide],.shell-subtabs-track)[data-pv-glide-anim="1"]::before{transition:transform var(--fx-base) var(--ease-out),opacity var(--fx-fast) var(--ease-out)}',
        'html[data-userfx="off"] :is([data-pv-glide]::before,.shell-subtabs-track::before){transition:none !important}',
        "[data-pv-glide]::before,.shell-subtabs-track::before{transition:none !important}",
    ):
        assert required in css, f"base_craft.css 缺少滑动指示器契约样式: {required}"

    # 锁死滑块伪元素只允许过渡 transform 与 opacity，严禁 left/width/top/all
    anim_rule = css.split('[data-pv-glide-anim="1"]::before{', 1)[1].split("}", 1)[0]
    for banned in ("width", "left", "top", "all"):
        assert banned not in anim_rule, f"滑动指示器过渡属性严禁包含 {banned}: {anim_rule}"

    # 锁死伪元素含 box-sizing:border-box，且同组 Keep-Alive 正文区无左右推拉动画
    pseudo_rule = css.split("[data-pv-glide]::before,.shell-subtabs-track::before{", 1)[1].split("}", 1)[0]
    assert "box-sizing:border-box" in pseudo_rule
    assert ".is-subtab-enter-r,.is-subtab-enter-l){animation:none}" in css


def test_target_plugins_wired_to_sliding_indicator() -> None:
    targets = {
        "selection_toolbar": (PLUGINS / "selection" / "frontend" / "toolbar.js", 3),
        "selection_etf": (PLUGINS / "selection" / "frontend" / "etf.js", 1),
        "selection_pc": (PLUGINS / "selection" / "frontend" / "perfect_chart.js", 1),
        "review": (PLUGINS / "review" / "frontend.js", 1),
        "daxiao_top": (PLUGINS / "daxiao" / "frontend.js", 1),
        "daxiao_v12": (PLUGINS / "daxiao" / "frontend" / "views_12.js", 1),
        "daxiao_v345": (PLUGINS / "daxiao" / "frontend" / "views_345.js", 2),
        "valuation": (PLUGINS / "valuation" / "frontend.js", 1),
    }
    for label, (path, min_count) in targets.items():
        txt = path.read_text(encoding="utf-8")
        cnt = txt.count("data-pv-glide")
        assert cnt >= min_count, f"{label} ({path.name}) data-pv-glide 接线数量不足: {cnt} < {min_count}"


def test_sliding_indicator_node_behavior_suite() -> None:
    node_bin = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
    if not Path(node_bin).exists() and shutil.which("node") is None:
        pytest.skip("Node.js 未安装，跳过 sliding_indicator.test.mjs")
    proc = subprocess.run(
        [node_bin, "--test", str(NODE_SUITE)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        timeout=30,
    )
    assert proc.returncode == 0, f"sliding_indicator.test.mjs 失败:\n{proc.stdout}\n{proc.stderr}"
