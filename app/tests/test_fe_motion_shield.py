"""panel-v2 前端动效与服务器延迟遮蔽层契约测试。

职责：
    校验作战面板第一期（切页微动效 + 分级服务器延迟等待提示与遮蔽）的关键契约，
    涵盖 shell 骨架、K 线弹窗遮蔽、板块详情防塌陷骨架与各慢接口卡片等待态，
    同时校验修改过的 JS 模块无语法错误。

设计初心：
    防止后续重构误删动效降级档位（off/light/mid + prefers-reduced-motion）、
    防并发切页竞态（selectSeq / reqSeq）或把 L0 高频后台轮询（refreshEvery）
    误接入顶栏请求胶囊导致界面闪烁。

数据源与口径：
    仅静态读取 projects/panel-v2/app/web 与 app/plugins/* 前端源码文件及 themes.css，
    不连接实盘端口或外部数据库。

上下游调用关系：
    由 pytest 在项目级自动化验证与 cutover_gate 门禁中调用；
    受测目标为 app/web/shell.* 与 kline / sector / daxiao / thermometer / valuation 前端插件。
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

MODIFIED_JS_FILES = [
    WEB / "shell.js",
    WEB / "shell_nav.js",
    WEB / "shell_overlays.js",
    WEB / "v2_note.js",
    WEB / "v2_note_dom.js",
    WEB / "v2_notes_panel.js",
    WEB / "v2_notes_panel_view.js",
    PLUGINS / "dashboard" / "frontend.js",
    PLUGINS / "intraday" / "frontend" / "evo.js",
    PLUGINS / "intraday" / "frontend" / "evo_calc.js",
    PLUGINS / "intraday" / "frontend" / "evo_render.js",
    PLUGINS / "intraday" / "frontend" / "indexgrid.js",
    PLUGINS / "intraday" / "frontend" / "indexgrid_calc.js",
    PLUGINS / "kline" / "frontend.js",
    PLUGINS / "kline" / "frontend" / "canvas.js",
    PLUGINS / "kline" / "frontend" / "compare.js",
    PLUGINS / "kline" / "frontend" / "compare_model.js",
    PLUGINS / "kline" / "frontend" / "compare_render.js",
    PLUGINS / "kline" / "frontend" / "compare_bind.js",
    PLUGINS / "kline" / "frontend" / "v2" / "index.js",
    PLUGINS / "kline" / "frontend" / "v2" / "host.js",
    PLUGINS / "kline" / "frontend" / "v2" / "ind_panel.js",
    PLUGINS / "review" / "frontend.js",
    PLUGINS / "sector" / "frontend" / "detail.js",
    PLUGINS / "sector" / "frontend" / "detail_render.js",
    PLUGINS / "sector" / "frontend" / "board_ui.js",
    PLUGINS / "sector" / "frontend" / "legacy.css.js",
    PLUGINS / "sector" / "frontend.js",
    PLUGINS / "daxiao" / "frontend.js",
    PLUGINS / "daxiao" / "frontend" / "css.js",
    PLUGINS / "daxiao" / "frontend" / "sphere.js",
    PLUGINS / "thermometer" / "frontend.js",
    PLUGINS / "valuation" / "frontend.js",
    PLUGINS / "valuation" / "frontend" / "css.js",
    PLUGINS / "valuation" / "frontend" / "helpers.js",
    PLUGINS / "valuation" / "frontend" / "view_pool.js",
    PLUGINS / "valuation" / "frontend" / "view_industry.js",
    PLUGINS / "valuation" / "frontend" / "view_rev_news.js",
]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_shell_motion_and_shield_markup() -> None:
    """shell.html 必须包含请求胶囊、舞台静态遮蔽层、M3 三主题分段切换，并清理急停旧文案。"""
    html = _read(WEB / "shell.html")
    for marker in (
        'href="/static/themes.css"',
        'id="theme-seg"',
        'id="req-pill"',
        'id="req-pill-text"',
        'id="stage-shield"',
        'id="sh-title"',
        'id="sh-sub"',
        'class="sh-wire"',
        'id="fx-seg"',
    ):
        assert marker in html, f"shell.html 缺少关键节点: {marker}"

    # 遮蔽与请求胶囊必须带 data-un="1"，避免被批注层扫描为业务正文
    assert 'id="req-pill" data-un="1"' in html or ('id="req-pill"' in html and 'data-un="1"' in html)
    assert 'id="stage-shield" data-un="1"' in html or ('id="stage-shield"' in html and 'data-un="1"' in html)
    assert 'id="btn-kill"' not in html
    assert "旧 8800" not in html


def test_independent_m3_three_themes_contract() -> None:
    """panel-v2 独立 themes.css 仅保留黑夜/白天/护眼三套 Google Material 3 主题。"""
    css = _read(WEB / "themes.css")
    m = re.search(r'--theme-manifest\s*:\s*"([^"]*)"', css)
    assert m, "app/web/themes.css 缺少 --theme-manifest"
    codes = [e.split("|")[0].strip() for e in m.group(1).split(";") if e.strip()]
    assert codes == ["dark", "light", "eyecare"], f"主题清单异常: {codes}"
    for code in ("dark", "light", "eyecare"):
        assert f'[data-theme="{code}"]' in css, f"缺少 [data-theme=\"{code}\"] 定义"
    for removed in ("comic", "acrylic", "frostglass", "frostnight", "moonwhite", "warmpaper", "nightsail"):
        assert f'[data-theme="{removed}"]' not in css, f"已淘汰主题仍在 themes.css 中: {removed}"


def test_shell_css_motion_tiers_and_static_wireframe() -> None:
    """shell.css 必须定义动效降级档位、轨道滑动条、遮蔽层且保持静态骨架无脉冲闪烁。"""
    css = _read(WEB / "shell.css")
    for token in (
        "--z-shield",
        "--fx-fast",
        "--fx-base",
        "--fx-slow",
        "--ease-out",
        "--ease-standard",
        "--ease-press",
        '[data-userfx="light"]',
        '[data-userfx="off"]',
        "prefers-reduced-motion",
        ".rail-ink",
        ".req-pill",
        ".stage-shield",
        ".sh-wire",
        ".card-host.is-enter",
    ):
        assert token in css, f"shell.css 缺少动效/遮蔽规则: {token}"

    # 卡片容器默认不能依赖全局 stageIn 动画，只在 mount 后通过 .is-enter 触发
    card_host_rule = css.split(".card-host{")[1].split("}")[0]
    assert "animation" not in card_host_rule
    assert "animation:stageIn" in css.split(".card-host.is-enter{")[1].split("}")[0]
    assert 'data-theme="comic"' not in css


def test_shell_js_concurrency_and_l0_poll_isolation() -> None:
    """shell.js 必须具备切页并发保护、旧主题迁移、舞台遮蔽防闪烁以及后台轮询隔离，且无急停残留。"""
    js = _read(WEB / "shell.js") + "\n" + _read(WEB / "shell_nav.js") + "\n" + _read(WEB / "shell_overlays.js")
    for symbol in (
        "LS_FXS",
        "normalizeTheme",
        "buildFxSeg",
        "fxOff",
        "stageShield",
        "reqTracker",
        "bgRefreshDepth",
        "selectSeq",
        "playCardEnter",
        "syncNavActive",
        "rail-ink",
    ):
        assert symbol in js, f"shell.js 缺少核心实现: {symbol}"

    assert "doKill" not in js
    assert "旧 8800" not in js
    # 后台轮询期间不得触发顶栏请求胶囊
    assert ("if (bgRefreshDepth > 0) return false;" in js) or ("bgRefreshDepth > 0 ? false" in js)
    assert "bgRefreshDepth += 1;" in js and "bgRefreshDepth = Math.max(0, bgRefreshDepth - 1);" in js
    # 异步 mount 前后校验 seq，防止快速连续切换串台
    assert "if (seq !== state.selectSeq) return;" in js


def test_kline_modal_shield_and_entry() -> None:
    """K 线 v2 弹窗必须具备顶部加载进度条与直连入口（旧版 legacy_modal 已退役）。"""
    styles = _read(PLUGINS / "kline" / "frontend" / "v2" / "styles.js")
    chrome = _read(PLUGINS / "kline" / "frontend" / "v2" / "host_chrome.js")
    entry = _read(PLUGINS / "kline" / "frontend.js")

    for selector in (".klv2-prog", ".klv2-prog.is-busy", "klv2Scan"):
        assert selector in styles, f"kline/v2/styles.js 缺少样式: {selector}"

    for symbol in ("klv2-prog", "setBusy"):
        assert symbol in chrome, f"kline/v2/host_chrome.js 缺少符号: {symbol}"

    assert "openKlineV2" in entry and "legacy_modal" not in entry


def test_sector_and_slow_domain_cards_loading_states() -> None:
    """板块详情及大霄/温度计/估值卡片需具备防塌陷或就地等待态。"""
    detail_js = _read(PLUGINS / "sector" / "frontend" / "detail.js") + _read(PLUGINS / "sector" / "frontend" / "detail_render.js")
    legacy_css_js = _read(PLUGINS / "sector" / "frontend" / "legacy.css.js")
    sector_js = _read(PLUGINS / "sector" / "frontend.js") + _read(PLUGINS / "sector" / "frontend" / "board_ui.js")
    daxiao_js = _read(PLUGINS / "daxiao" / "frontend.js")
    daxiao_css_js = _read(PLUGINS / "daxiao" / "frontend" / "css.js")
    thm_js = _read(PLUGINS / "thermometer" / "frontend.js")
    thm_css_js = _read(PLUGINS / "thermometer" / "frontend" / "css.js")
    val_js = _read(PLUGINS / "valuation" / "frontend.js")

    assert "detailSkeletonHtml" in detail_js
    assert "sec-body-veil" in detail_js
    assert "st.reqSeq" in detail_js

    for marker in ("secModalIn", ".sec-skel-wrap", ".sec-body-veil", ".sector-card .sec-stage.is-loading"):
        assert marker in legacy_css_js, f"sector/legacy.css.js 缺少样式: {marker}"

    assert "sec-stage" in sector_js and "is-loading" in sector_js and "is-enter" in sector_js
    assert "Promise.all" in daxiao_js and "dx-loading" in daxiao_js and ".dx-loading" in daxiao_css_js
    assert "Promise.all" in thm_js and "thm-loading" in thm_js and ".thm-loading" in thm_css_js
    assert ".val-frame-box" in val_js and ".val-loading" in val_js


def test_modified_js_syntax_valid_if_node_available() -> None:
    """若运行环境安装有 Node.js，对本次修改的 JS 文件执行语法检查。"""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js 未安装，跳过 node --check")
    for js_path in MODIFIED_JS_FILES:
        res = subprocess.run([node_bin, "--check", str(js_path)], capture_output=True, text=True)
        assert res.returncode == 0, f"{js_path.name} 语法检查失败:\n{res.stderr}"
