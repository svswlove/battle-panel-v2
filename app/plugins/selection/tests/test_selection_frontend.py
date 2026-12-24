# -*- coding: utf-8 -*-
"""selection 卡片前端静态检查（只读，不跑浏览器）。

守的是 docs/selection_contract.md §3 与 docs/CONTRACT.md §5 的「卡片交互契约」：
  · 零 import / 零裸 fetch / 零裸 hex / 不写全局 / 不写盘 / 不引子进程
  · 读走 ctx.api.get、写一律 ctx.api.post；四个端点都是根路径 /api/selection*（compat_misc mount=root）
  · 8.2MB 大载荷纪律：固定行高 42px + 滚动窗口，DOM 只留可视区 ± 缓冲；窗口不变不重建 DOM
  · 写纪律：偏好 300ms 防抖 + 回读核对；池增删行内二次点击（data-arm）；失败回执原样
  · 不声明 refreshEvery；unmount 释放定时器/监听
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parents[1]
FRONTEND_JS = PLUGIN_DIR / "frontend.js"
MANIFEST = PLUGIN_DIR / "plugin.json"

# 与 tools/cutover_gate.py::_check_no_write_code 同一份禁令（此处只守本插件前端）
BANNED = (
    ".write_text(", ".write_bytes(", ".mkdir(", ".touch(", ".unlink(", ".rmdir(", ".symlink_to(",
    "os.remove(", "os.unlink(", "os.rename(", "os.replace(", "os.makedirs(", "shutil.rmtree(",
    "shutil.move(", "shutil.copy", "json.dump(", ".to_sql(", ".to_csv(", ".to_parquet(",
    "INSERT INTO", "INSERT OR", "UPDATE ", "DELETE FROM", "DROP TABLE", "CREATE TABLE",
    "requests.post", "requests.put", "requests.delete", "requests.patch",
    "urllib.request.urlopen", "httpx.post", "httpx.put", "subprocess.", "os.system(", "os.popen(",
    "Popen(",
)
OPEN_WRITE_RE = re.compile(r"""open\s*\([^)]{0,240}?,\s*["'](?:w|a|wb|ab|x|xb)["']""")

# 任务书 §1 点名的四个读端点（全部由 compat_misc 以 root 挂载提供）
# 2026-10-29 加 `/api/p/score/map`：唯一个跨插件**只读**依赖（score 插件的打分投影）。
READ_ENDPOINTS = [
    "/api/selection",
    "/api/selection?slot=",      # 2026-12-15 选股公式插槽切换读取
    "/api/selection_slots",      # 2026-12-15 选股公式插槽清单与外部 Agent 提示词
    "/api/selection_live",       # 2026-11-04 盘中刷新：轮询产物 generated_at（只读）
    "/api/selection_prefs",
    "/api/selection_pool",
    "/api/selection_pool?date=",
    "/api/selection_board_options",
    "/api/selection_etf",        # 2026-11-11 ETF 模式：etf_snapshot 只读端点（compat_misc）
    "/api/selection_quotes?codes=",  # 2026-11-12 标注 N89：盘中「涨幅」实时覆盖（eltdx 快照）
    "/api/p/score/map",
    "/api/p/score/strategy_map?strat=",  # 2026-12-09 v5：只读按战法拉取分策略分与波段速览标
    "/api/p/score/hints_map",            # 2026-12-09 v5：只读大白话要点提示投影
    "/api/p/perfect_chart/map",          # 2026-12-15 Phase1：只读纯量价完美图稀缺印章投影（404 静默降级）
    "/api/p/perfect_chart/meta",         # 2026-12-24 第1单：完美图海选元数据懒加载（404 静默降级）
    "/api/p/perfect_chart/rows?",        # 2026-12-24 第1单：完美图海选列表懒加载
    "/api/panic",                        # 2026-12-24 第1单：阶段二外置择时交通灯只读广度温度计（404 静默降级）
    "/api/p/amv/regime",                 # 2026-12-24 第1单：阶段二外置择时交通灯只读全A AMV体制（404 静默降级）
    "/api/p/amv/breadth",                # 2026-12-24 第1单：阶段二外置择时交通灯只读AMV广度（404 静默降级）
]
WRITE_ENDPOINTS = [
    "/api/selection_prefs",
    "/api/selection_slots",
    "/api/selection_slots/delete",
    # 2026-11-13：选股池 = 自选池的 MMDD 组 → 写口走 watchlist 插件（2026-12-07 迁至 /api/p/watchlist/...）
    #   （watchlist.json 的唯一写入者；本插件不写，避免双写锁）
    "/api/p/watchlist/add",
    "/api/p/watchlist/remove",
    # 2026-11-04 盘中刷新：触发全市场重算（core 侧的脚本白名单，插件不碰 subprocess）。
    # 本插件只发一个名字，不会把自己变成执行器；服务端白名单里没有的名字一律 400。
    "/api/shell/run-script",
]
# 旧端 SEL_POOLS 五档（legacy/index.html 6130-6136 逐字）
OLD_POOLS = [
    ("mainboard", "主板", "主"), ("chinext", "创业板", "创"), ("star", "科创板", "科"),
    ("bse", "北交所", "北"), ("st", "含ST", "ST"),
]


def _src() -> str:
    files = [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js"))
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def _manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- 主题 / 依赖纪律


def test_no_raw_hex_colors() -> None:
    found = re.findall(r"#[0-9a-fA-F]{3,8}\b", _src())
    assert not found, "frontend.js 出现裸 hex 色值：%s" % found[:8]


def test_no_raw_rgba_colors() -> None:
    """v0.3 三主题原生纪律：selection 前端所有 JS/CSS 零裸 rgb()/rgba()。"""
    bad = {}
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        hits = re.findall(r"rgba?\([^)]*\)", path.read_text(encoding="utf-8"))
        if hits:
            bad[path.name] = hits[:6]
    assert not bad, "selection 前端出现裸 rgb/rgba 色值：%s" % bad


def test_selection_js_files_within_line_budget() -> None:
    """模块化上限：selection 前端每个 JS 文件不得超过 600 行。"""
    over = {}
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        n = len(path.read_text(encoding="utf-8").splitlines())
        if n > 600:
            over[path.name] = n
    assert not over, "selection 前端存在超 600 行文件：%s" % over


def test_no_hidden_contextmenu_or_blocking_confirm() -> None:
    """v0.3 零隐藏右键设置、零阻塞式 window.confirm()。"""
    src = _src()
    assert "contextmenu" not in src, "不得再用隐藏右键 contextmenu 承载筛选或盘中现算设置"
    assert not re.search(r"(?:window\.)?\bconfirm\s*\(", src), "不得使用阻塞式 window.confirm()，应走行内二次确认"
    assert "'data-act': 'live-menu'" in src or 'data-act="live-menu"' in src, "盘中现算范围须有显式分裂下拉触发器"
    assert "a === 'live-menu'" in src, "缺少 live-menu 点击分发"
    assert "armAction(" in (PLUGIN_DIR / "frontend" / "live.js").read_text(encoding="utf-8")


def test_reduced_motion_and_userfx_guards() -> None:
    """动效降级纪律：同时尊重 html[data-userfx=\"off\"] 与 prefers-reduced-motion。"""
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert 'html[data-userfx="off"]' in css_src
    assert "@media (prefers-reduced-motion: reduce)" in css_src


def test_uses_theme_tokens() -> None:
    src = _src()
    for token in ("var(--up)", "var(--down)", "var(--warn)", "var(--danger)", "var(--dim)",
                  "var(--accent)", "var(--card2)", "var(--fg-strong)", "var(--radius-pill)",
                  "var(--border-color)"):
        assert token in src, "缺少主题 token %s" % token


def test_style_injected_once() -> None:
    src = _src()
    assert "selection-card-css" in src
    assert "document.getElementById(STYLE_ID)" in src, "样式注入必须做 id 判重"
    assert not re.search(r"\.card\s*\{", src), "不得改写 shell 的 .card 规则"


def test_no_write_or_subprocess_tokens() -> None:
    src = _src()
    hits = [t for t in BANNED if t in src]
    assert not hits, "frontend.js 命中门禁禁令：%s" % hits
    assert not OPEN_WRITE_RE.search(src), "frontend.js 出现 open(...,'w') 写模式"


def test_only_local_or_shared_imports() -> None:
    for path in [FRONTEND_JS] + sorted((PLUGIN_DIR / "frontend").glob("*.js")):
        src = path.read_text(encoding="utf-8")
        for spec in re.findall(r"^\s*import\s[^'\"]*['\"]([^'\"]+)['\"]", src, re.M):
            assert spec.startswith("./") or spec.startswith("/web/shared/"), f"{path.name}: 非法导入 {spec}"
            assert "http://" not in spec and "https://" not in spec


def test_no_global_writes() -> None:
    assert not re.search(r"(^|\s)(?:window|globalThis)\.[A-Za-z_$]+\s*=", _src())
    assert "window._selCache" not in _src(), "不得复用旧页全局缓存（跨卡共享状态）"


def test_no_bare_fetch() -> None:
    assert "fetch(" not in _src(), "应统一走 ctx.api.get/post，不直接 fetch"


def test_no_cross_plugin_dependency() -> None:
    """CONTRACT §5：卡片不得依赖其它插件（旧页的 KLineApp / watchBadges 等全局一律不碰）。

    唯一例外（2026-10-29 主人定）：个股打分列可以从 score 插件只读拉 `/api/p/score/map`。
    这个依赖单向且可缺：插件删了，404 只让那一列变「—」/「无打分数据」。
    """
    src = _src()
    for bad in ("KLineApp", "watchBadges", "watchRegimeBadge", "kNameRaw", "kNameClick",
                "/api/p/kline", "/api/p/watchlist/enriched", "/api/p/watchlist/state"):
        assert bad not in src, "出现跨插件依赖：%s" % bad
    allowed = {
        "/api/p/score/map",
        "/api/p/score/strategy_map",
        "/api/p/score/hints_map",
        "/api/p/perfect_chart/map",
        "/api/p/perfect_chart/meta",
        "/api/p/perfect_chart/rows",
        "/api/p/amv/regime",
        "/api/p/amv/breadth",
        "/api/p/watchlist/add",
        "/api/p/watchlist/remove",
    }
    others = [p for p in re.findall(r"/api/p/[\w.\-]+/?[\w.\-]*", src) if p not in allowed]
    assert not others, "除打分只读投影与 watchlist MMDD 池写入外不得依赖其它插件：%s" % others


# ---------------------------------------------------------------- 端点


def test_read_endpoints_are_absolute_root_api() -> None:
    calls = re.findall(r"""api\.get\(\s*['"]([^'"]+)['"]""", _src())
    assert calls, "找不到任何 api.get 调用"
    for path in calls:
        assert path.startswith("/api/"), "root 挂载端点必须写绝对 /api/：%s" % path
        assert not path.startswith("http"), "不得直连旧端：%s" % path
        assert "/api/p/selection" not in path, "选股端点在根路径，没有 /api/p/selection 前缀：%s" % path
    assert sorted(set(calls)) == sorted(READ_ENDPOINTS), sorted(set(calls))


def test_write_endpoints_are_the_three_declared() -> None:
    calls = re.findall(r"""api\.post\(\s*['"]([^'"]+)['"]""", _src())
    assert calls, "找不到任何 api.post 调用"
    for path in calls:
        assert path.startswith("/api/"), "写端点必须用绝对 /api/ 路径：%s" % path
    assert sorted(set(calls)) == sorted(WRITE_ENDPOINTS), sorted(set(calls))


def test_pool_date_param_is_encoded() -> None:
    """切历史快照走 ?date=，且必须 encodeURIComponent（日期来自服务端快照目录）。"""
    assert "/api/selection_pool?date=' + encodeURIComponent(" in _src()


# ---------------------------------------------------------------- 大载荷渲染纪律


def test_virtual_scroll_constants() -> None:
    src = _src()
    assert re.search(r"const ROW_H = 42;", src), "固定行高常量缺失"
    assert "height:42px" in src, "行样式 height 必须与 ROW_H 一致"
    assert re.search(r"const BUFFER = 6;", src), "可视区缓冲常量缺失"


def test_rows_are_absolutely_positioned_by_index() -> None:
    """虚拟滚动的判据：行按 i*ROW_H 绝对定位，容器高度 = 行数 * ROW_H。"""
    src = _src()
    assert "i * ROW_H" in src
    assert "total * ROW_H" in src
    assert "position:absolute" in src, "行必须绝对定位（否则滚不动）"


def test_visible_window_is_sliced_not_全部渲染() -> None:
    """只渲染 [first, last) 窗口；不得对全量 rows 做 map/join 后一次性 innerHTML。"""
    src = _src()
    m = re.search(r"const paintRows = \(\) => \{([\s\S]*?)\n      \};", src)
    assert m, "找不到 paintRows"
    body = m.group(1)
    assert "Math.floor(vpEl.scrollTop / ROW_H)" in body
    assert "for (let i = first; i < last; i++)" in body
    assert "S.view.map" not in body, "不得对全量视图 map（会渲染 2824 行）"
    # 窗口未变则不重建 DOM
    assert "if (S.html.range === range) return;" in body


def test_scroll_handler_is_throttled() -> None:
    src = _src()
    assert "requestAnimationFrame" in src, "滚动重绘要过 rAF，不能每个 scroll 事件都重排"
    assert "addEventListener('scroll', onScroll, { passive: true })" in src


def test_sparkline_only_for_visible_rows() -> None:
    """走势 SVG 只在行渲染函数内生成（即只为可见行），不得预计算全量。

    2026-11-11：个股行实现改名 rowHtmlStock，rowHtml 成为两模式分派入口（ETF 无走势列）。
    """
    src = _src()
    m = re.search(r"const rowHtmlStock = \(r, top\) => \{([\s\S]*?)\n      \};", src)
    assert m, "找不到 rowHtmlStock"
    assert "sparkSvg(r)" in m.group(1)
    # 分派入口不得自己再算一遍
    disp = re.search(r"const rowHtml = \(r, top\) => \{([\s\S]*?)\n      \};", src)
    assert disp, "找不到 rowHtml 分派入口"
    assert "rowHtmlStock(r, top)" in disp.group(1)
    assert "sparkSvg(" not in disp.group(1)
    assert src.count("sparkSvg(") == 2, "sparkSvg 只应有定义 + 行内调用各一处"


def test_paint_time_recorded_for_perf() -> None:
    """首屏耗时写到自己的 root 上（供浏览器实测取值，不写全局变量）。"""
    src = _src()
    assert "root.setAttribute('data-paint-ms'" in src
    assert "root.setAttribute('data-rows'" in src


def test_sort_comparator_handles_nulls() -> None:
    """旧 6922-6936：缺值沉底，且比较器必须自反（两个都缺返回 0）。"""
    src = _src()
    assert "if (na && nb) return 0;" in src
    assert "if (na) return 1;" in src
    assert "if (nb) return -1;" in src


# ---------------------------------------------------------------- 筛选口径（对旧 selPassFilter）


def test_board_prefix_rules_match_old() -> None:
    src = _src()
    m = re.search(r"function boardOf\(code6\) \{([\s\S]*?)\n\}", src)
    assert m, "找不到 boardOf"
    body = m.group(1)
    assert r"/^(60\d{4}|00\d{4})$/" in body
    assert r"/^30\d{4}$/" in body
    assert r"/^688\d{3}$/" in body
    assert r"/^92\d{4}$/" in body


def test_st_rule_matches_old() -> None:
    assert r"/^\*?ST/i" in _src()


def test_pools_match_old() -> None:
    m = re.search(r"const POOLS = \[([\s\S]*?)\n\];", _src())
    assert m, "找不到 POOLS"
    got = re.findall(r"key: '([a-z]+)', label: '([^']+)', short: '([^']+)'", m.group(1))
    assert got == OLD_POOLS, got


def test_kdj_ma_filter_all_groups_split_switches() -> None:
    """2026-11-02（标注 67/68）：KDJ 与均线拆成两个开关，且对全部策略组生效。

    历史：旧 6219-6237 把 KDJ与均线 无条件套到别的组（bug）； 2026-10-30 砖形图单开；
    2026-11-01 扩到五组白名单（B1/B2/B3/单针/动能）。主人 2026-11-02 要求：
    ① 所有策略都能**分别**开关 KDJ、均线（不再有白名单）；
    ② 白线≥黄线、收盘≥黄线 的默认系数统一 0.995。
    """
    src = _src()
    assert "if (m.kdjOn && (r.j == null || !(Number(r.j) < m.jMax))) return false;" in src
    assert "if (m.maOn) {" in src
    assert "if (w == null || y == null || !(Number(w) >= Number(y) * m.shortOverLong)) return false;" in src
    assert "if (c == null || y == null || !(Number(c) >= Number(y) * m.closeOverLong)) return false;" in src
    assert "MA_GROUPS.includes(g) && maOf(g).on" not in src, "白名单已废，所有组同构"
    assert "const MA_DEFAULTS = { kdjOn: false, maOn: false, jMax: 13, shortOverLong: 0.995, closeOverLong: 0.995 };" in src
    assert "if (g === '单针' && P.pin.on) {" in src


def test_kdj_ma_switches_render_for_every_group() -> None:
    """精简后单层直选契约：KDJ/均线/长短期/自选板块统一收进「更多筛选」单层托盘，零双层复选框嵌套。"""
    src = _src()
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    assert 'data-panel="more"' in toolbar_src and "更多筛选" in toolbar_src
    assert 'data-kdj-on' not in panels_src and 'data-ma-on' not in panels_src and 'data-pin-on' not in panels_src
    assert "data-kdj-preset=" in panels_src and "data-ma-preset=" in panels_src and "data-pin-preset=" in panels_src
    assert "const writeMa = (patch) => {" in src
    assert "if (kind === 'kdj') {" in src and "if (kind === 'ma') {" in src


def test_hot_sector_retired_and_board_filter_standalone() -> None:
    """v0.3 热门板块退役契约：UI 彻底移除热门板块、passFilter 忽略遗留 hot.on、提交仍发 hot:{on:false} 兼容后端。"""
    src = _src()
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")

    # UI 与工具函数不得再渲染热门板块按钮/提示
    assert 'data-chip="hot"' not in src
    assert "热门板块" not in toolbar_src
    assert "function hotTitle" not in cells_src
    assert "hotSet(" not in prefs_src

    # applyPrefs 强制归零，passFilter 不再按 P.hot.on 静默滤股；自选板块独立按三层并集匹配
    assert "P.hot = { on: false };" in prefs_src
    m = re.search(r"const passFilter = \(r\) => \{([\s\S]*?)\n  \};", prefs_src)
    assert m, "找不到 passFilter"
    pf_body = m.group(1)
    assert "P.hot" not in pf_body and "hotOn" not in pf_body, "passFilter 不得再按遗留 hot.on 过滤标的"
    assert "const boardOn = gf.boardOn && selBoards.length > 0;" in pf_body
    assert "bm.ind_codes" in pf_body and "bm.ind3_codes" in pf_body and "bm.con_codes" in pf_body

    # prefsPayload 仍显式回传 hot: { on: false } 保持后端 SelectionPrefsBody 向后兼容
    assert "hot: { on: false }" in frontend_src


def test_mcap_missing_is_filtered_out() -> None:
    """旧 6905：市值缺值被区间过滤掉（不猜）。"""
    assert "if (v == null || isNaN(v)) return false;" in _src()


def test_unified_escape_and_active_filter_clear_hooks() -> None:
    """v0.3 交互细节：Escape 关闭面板/浮层、活跃筛选标签支持 × 单清、个股/ETF 搜索与板块自动补全齐备。"""
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    etf_src = (PLUGIN_DIR / "frontend" / "etf.js").read_text(encoding="utf-8")

    assert "ev.key !== 'Escape'" in frontend_src
    assert "removeEventListener('keydown'" in frontend_src
    assert "data-clear-filter=" in toolbar_src
    assert "data-search" in toolbar_src and 'data-act="search-clear"' in toolbar_src
    assert "data-board-sugs" in panels_src and "data-board-pick-code=" in panels_src
    assert 'data-panel="more"' in toolbar_src and "sel-all-grid" in panels_src
    assert "data-etf-search" in etf_src and "data-clear-etf=" in etf_src


# ---------------------------------------------------------------- 结果表列集


def test_columns_match_old_nine_columns() -> None:
    """2026-12-10：在涨幅列后新增「5分涨速」(pct_5m)，个股 12 列、ETF 11 列。"""
    src = _src()
    m = re.search(r"const COLS = \[([\s\S]*?)\n\];", src)
    assert m, "找不到 COLS"
    labels = re.findall(r"label: '([^']*)'", m.group(1))
    assert labels == ["标的", "板块", "涨幅", "5分涨速", "量比", "J", "打分", "流通市值",
                      "主力净额", "走势", "要点提示", ""], labels
    assert "mav_pct" not in src
    me = re.search(r"const COLS_ETF = \[([\s\S]*?)\n\];", src)
    assert me, "找不到 COLS_ETF"
    etf_labels = re.findall(r"label: '([^']*)'", me.group(1))
    assert etf_labels == ["标的", "分类", "涨幅", "5分涨速", "5日", "20日", "距MA20",
                          "成交额(亿)", "量比", "尾盘占比", ""], etf_labels


def test_grid_tracks_match_cols() -> None:
    """列数变了必须同步改轨数，否则整表错列（虚滚动行是绝对定位的）。"""
    src = _src()
    m = re.search(r"\.sel-grid\{display:grid;grid-template-columns:([^;]+);", src)
    assert m, "找不到 .sel-grid 轨定义"
    tracks = m.group(1).split()
    mcols = re.search(r"const COLS = \[([\s\S]*?)\n\];", src)
    n_cols = len(re.findall(r"label: '[^']*'", mcols.group(1)))
    assert len(tracks) == n_cols, "个股轨数 %d ≠ 列数 %d" % (len(tracks), n_cols)

    me = re.search(r"\.sel-grid\.is-etf\{grid-template-columns:([^;]+);", src)
    assert me, "找不到 .sel-grid.is-etf 轨定义"
    etf_tracks = me.group(1).split()
    me_cols = re.search(r"const COLS_ETF = \[([\s\S]*?)\n\];", src)
    n_etf = len(re.findall(r"label: '[^']*'", me_cols.group(1)))
    assert len(etf_tracks) == n_etf, "ETF 轨数 %d ≠ 列数 %d" % (len(etf_tracks), n_etf)


def test_score_column_is_readonly_projection() -> None:
    """打分列只能从 score 插件拉一次、本地查表：不得在选股插件里重算或第二套匹配。"""
    src = _src()
    assert "'/api/p/score/map'" in src, "没接 score 插件的 /map"
    assert "readScore(" in src and "attachScoreRows(" in src
    assert "state: 'none'" in src, "缺 score 插件时必须降级成 none，不得抛"
    assert "日频收盘口径，盘中不更新" in src, "列头没写数据时效"
    # 不重算：选股插件源码里不得出现六维分项字段名（那是 score 插件的事）
    for dim in ("dim_fund", "dim_trend", "dim_value", "dim_quality"):
        assert dim not in src, "选股卡出现了 %s —— 不得在本插件重算打分" % dim


def test_hint_cell_replaces_defense_column() -> None:
    """2026-12-09：要点提示列替代旧距防线列，止损距离静默保留在悬停提示中，零裸 hex/rgba。"""
    src = _src()
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "export function readHints(" in src
    assert "export function hintCell(" in src
    assert "export function hintTip(" in src
    assert "hintCell(r, S)" in src and "hintTip(r, S)" in src
    assert ".sel-hints" in css_src and ".sel-htag" in css_src
    assert "止损参考：" in src
    htag_css = "\n".join(line for line in css_src.splitlines() if ".sel-htag" in line or ".sel-hints" in line)
    assert htag_css and "#" not in htag_css and "rgba(" not in htag_css


def test_sparkline_three_lines_shared_scale() -> None:
    """收盘/黄线/白线共用同一归一化区间，缺值不插值；
    收盘线按**多空区间**分段染色（2026-11-03 主人：白线>黄线且收盘>黄线 = 多头/红）。"""
    src = _src()
    m = re.search(r"function sparkSvg\(r\) \{([\s\S]*?)\n\}", src)
    assert m
    body = m.group(1)
    assert "const lo = Math.min.apply(null, all), hi = Math.max.apply(null, all);" in body
    assert "poly(ws, 'spw') + poly(ys, 'spy') + segHtml" in body
    assert "(ws[i] > ys[i] && cs[i] > ys[i]) ? 'up' : 'down'" in body, "多空判据必须是白线>黄线且收盘>黄线"
    assert '"spc \' + sg.cls + \'"' in body, "收盘线必须按段着色"


def test_veto_rows_greyed() -> None:
    assert "veto_reason" in _src()
    assert re.search(r"/\^\(V1\|V2\)/", _src())


# ---------------------------------------------------------------- 写纪律


def test_prefs_save_debounced_and_readback_verified() -> None:
    """改一项 → 300ms 防抖 → POST → 回读核对（任务书 §1.2「POST 后回读一致」）。"""
    src = _src()
    assert re.search(r"const SAVE_DEBOUNCE_MS = 300;", src)
    m = re.search(r"const savePrefs = \(\) => \{([\s\S]*?)\n      \};", src)
    assert m, "找不到 savePrefs"
    body = m.group(1)
    assert "clearTimeout(S.saveTimer)" in body, "必须清旧定时器（防抖）"
    assert "api.post('/api/selection_prefs', sent)" in body
    assert "api.get('/api/selection_prefs')" in body, "写后必须回读核对"
    assert "回读一致" in body and "回读与提交不一致" in body


def test_prefs_payload_carries_all_nine_fields() -> None:
    """服务端只落显式字段；漏字段等于把已有配置覆盖成空（旧 6181-6185 全量回传）。"""
    src = _src()
    m = re.search(r"const prefsPayload = \(\) => \(\{([\s\S]*?)\}\);", src)
    assert m, "找不到 prefsPayload"
    body = m.group(1)
    for key in ("pools", "ma", "pin", "boards", "boardOn", "sigs", "inds", "cons", "hot"):
        assert key + ":" in body, "偏好提交缺字段 %s" % key


def test_pool_toggle_uses_inline_second_click() -> None:
    """任务书 §1.3 + paper 卡同款：第一次点亮「确认…」，4s 内第二次才 POST。"""
    src = _src()
    assert re.search(r"const ARM_MS = 4000;", src)
    assert "const armAction = (btnEl, idle, armText, idleCls, run) => {" in src
    assert "btnEl.getAttribute('data-arm') === '1'" in src
    assert "btnEl.setAttribute('data-arm', '1')" in src
    assert "'确认移出？' : '确认入池？'" in src
    assert "setTimeout(() => {" in src and "}, ARM_MS);" in src


def test_pool_write_uses_server_receipt_not_optimistic_update() -> None:
    """写成功后重拉池（以服务端为准），不做乐观更新。

    2026-11-13：池子改映射自选池的 MMDD 组，写口改成 compat_watchlist 的
    `/api/watchlist/add|remove`；集合仍由 loadPool() 重建，不手改。
    """
    src = _src()
    m = re.search(r"const poolToggle = async \(code, btnEl\) => \{([\s\S]*?)\n      \};", src)
    assert m, "找不到 poolToggle"
    body = m.group(1)
    assert "await api.post('/api/p/watchlist/remove'" in body
    assert "await api.post('/api/p/watchlist/add'" in body
    assert "await loadPool();" in body
    assert "S.poolSet = new Set(" not in body, "不得乐观更新（集合由 loadPool 重建）"


def test_failure_receipt_rendered_verbatim() -> None:
    src = _src()
    for prefix in ("'保存筛选偏好失败：'", "'移出选股池失败：'", "'加入选股池失败：'"):
        assert prefix in src, "缺少失败回执渲染：%s" % prefix
    assert "errText(e)" in src
    assert "setStatus('移出选股池失败：' + errText(e), 'err');" in src
    assert "setStatus('加入选股池失败：' + errText(e), 'err');" in src
    assert not re.search(r"setTimeout\([^)]*api\.post", src), "不得用定时器重试写请求"


def test_submitting_guard_prevents_double_post() -> None:
    src = _src()
    m = re.search(r"const poolToggle = async \(code, btnEl\) => \{([\s\S]*?)\n      \};", src)
    assert m
    body = m.group(1)
    assert "if (S.submitting) return;" in body
    assert "S.submitting = true;" in body
    assert "if (btnEl) btnEl.disabled = true;" in body


def test_pool_snapshot_switch_is_read_only() -> None:
    """历史快照只允许看，不允许移除（旧 6470：只有当日快照才给 ×）。"""
    src = _src()
    assert "const cur = pool.is_current !== false;" in src
    assert "(cur ? '<button type=\"button\" class=\"sel-star on\" data-pool=" in src


# ---------------------------------------------------------------- 盘中实时涨幅（N89 / 2026-11-16）


def test_live_quote_overlay_covers_after_close() -> None:
    """统一实时行情 + 双阶段盘后过渡 + 5分钟涨速（2026-12-10）。

    彻底移除 09:15 `quoteWindow()` 闸门与 `last===pre` >50% 整批丢弃启发式，
    统一依据后端 `live_phase` / `frozen_close` / `live_pct_applied` 控制轮询频率与状态标，
    并同步覆写 `pct` 与 `pct_5m`。
    """
    src = _src()
    live_src = (PLUGIN_DIR / "frontend" / "live.js").read_text(encoding="utf-8")
    assert "quoteWindow" not in src, "不得再保留 09:15 quoteWindow() 锁定"
    assert "if (l === pc) flat += 1" not in live_src, "不得再保留 fragile last===pre >50% 丢弃启发式"
    assert "LIVE_IDLE_MS" in live_src, "定格/盘后固化态必须限频至 LIVE_IDLE_MS"
    assert "frozen_close" in live_src and "post_close_solidified" in live_src and "post_close_transition" in live_src
    for badge in ("盘中实时", "收盘实时(待固化)", "盘后固化"):
        assert badge in live_src, "缺少实时阶段状态标：%s" % badge
    assert 'data-k="pct_5m"' in src and '[data-k="pct_5m"]' in live_src


# ---------------------------------------------------------------- 刷新 / 生命周期


def test_no_refresh_every_declared() -> None:
    """T-1 盘后快照：不声明 refreshEvery（避免无意义重拉 8.2MB）。"""
    assert not re.search(r"^\s*refreshEvery\s*:", _src(), re.M)
    assert "async refresh()" in _src()


def test_refresh_guarded() -> None:
    m = re.search(r"async refresh\(\) \{([\s\S]*?)\n    \},", _src())
    assert m, "找不到 refresh()"
    body = m.group(1)
    for token in ("S.alive", "S.loading", "S.saving", "S.submitting"):
        assert token in body, "refresh 缺少守卫 %s" % token


def test_event_delegation_not_inline_onclick() -> None:
    src = _src()
    assert "wrap.addEventListener('click'" in src
    assert "onclick=" not in src, "不得使用内联 onclick（CSP/注入面）"
    assert "innerHTML = html" in src, "表格走 setHtml 防闪（内容不变不碰 DOM）"


def test_unmount_releases_state() -> None:
    m = re.search(r"async unmount\(\) \{([\s\S]*?)\n    \},", _src())
    assert m, "找不到 unmount()"
    body = m.group(1)
    for token in ("S.alive = false", "clearTimeout(S.toastTimer)", "clearTimeout(S.armTimer)",
                  "clearTimeout(S.saveTimer)", "removeEventListener('resize'", "this._sel = null"):
        assert token in body, "unmount 缺少释放：%s" % token


def test_load_guarded_against_reentry() -> None:
    m = re.search(r"const load = async \(\) => \{([\s\S]*?)\n      \};", _src())
    assert m, "找不到 load"
    body = m.group(1)
    assert "if (!S.alive || S.loading) return;" in body
    assert body.count("api.get(") == 9, "load() 应含 9 处 api.get（含默认/插槽双分支、slots 清单、score 与 perfect_chart）"
    assert "api.post" not in body, "刷新路径里不得出现写请求"


# ---------------------------------------------------------------- 卡片声明 / manifest


def test_manifest_card_matches_frontend() -> None:
    data = _manifest()
    assert data["frontend"]["module"] == "frontend.js"
    cards = data["frontend"]["cards"]
    assert [c["id"] for c in cards] == ["selection.main"]
    src = _src()
    assert re.search(r"id: 'selection\.main'", src)
    assert re.search(r"order: 55", src)
    assert "mount(" in src and "unmount(" in src and "refresh(" in src


def test_manifest_has_no_write_permission() -> None:
    data = _manifest()
    assert set(data["data"]["write"]) == {"selection_filter", "selection_pool"}
    assert data["backend"]["mount"] == "root"


def test_mainline_and_regime_controls_present() -> None:
    """0AMV 主线内联四档分段控件（off|sa|noc|lc）+ 龙头回调空头防御横幅契约。"""
    src = _src()
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    backend_src = (PLUGIN_DIR / "backend.py").read_text(encoding="utf-8")

    assert "mainline: Optional[str] = None" in backend_src
    assert "'mainline'" in prefs_src and "gf.mlGrades.length" in prefs_src and "S.showLpWatch" in prefs_src
    for ml_key in ("'off'", "'sa'", "'noc'", "'lc'"):
        assert ml_key in prefs_src, f"ML_FILTER_OPTS 缺少档位 {ml_key}"
    assert "export function roleBadge(" in cells_src and "leader_pullback_watch" in cells_src
    assert "export function conceptTip(" in cells_src and "con.src === 'ml'" in cells_src
    assert 'class="sel-seg"' in toolbar_src and "'mainline'" in toolbar_src and 'data-mlpreset="' in (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    assert 'data-act="toggle-lp-watch"' in toolbar_src and "大盘空头防御中" in toolbar_src
    assert "roleBadge(r)" in src and "sectorCell(r.sector, r.mainline, r.concept, r.true_cluster)" in src
    assert "mainline: P.mainline || 'off'" in src
    assert ".sel-ml." in css_src and ".sel-role." in css_src and ".sel-regime-bar" in css_src
    assert ".sel-sec-top" in css_src and ".sel-sec-con" in css_src
    added_css = "\n".join(line for line in css_src.splitlines()
                          if any(tok in line for tok in (".sel-ml", ".sel-role", ".sel-regime-bar", ".lp-emo", ".lp-trd", ".lp-w", ".sel-sg.db", ".sel-sec-top", ".sel-sec-con", ".c-sec")))
    assert added_css and "#" not in added_css and "rgba(" not in added_css


def test_ge40_mcap_shortcut_and_2pct_defense_hint() -> None:
    """2026-12-09：选股页 ≥40亿 一键快捷开关与悬停止损参考提示契约。"""
    src = _src()
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    assert 'data-act="mcap-ge40"' in panels_src and "≥40亿" in panels_src
    assert "a === 'mcap-ge40'" in src
    assert "止损参考：" in cells_src


def test_zg_clean_top30_and_gap4_controls() -> None:
    """2026-12-09：Z 哥精纯公式开关、精选Top30 两档观察池与次日超±4%警示契约。"""
    src = _src()
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    backend_src = (PLUGIN_DIR / "backend.py").read_text(encoding="utf-8")

    assert "zgClean: Optional[bool] = None" in backend_src
    assert "'zgClean'" in prefs_src and "zgClean: true" in prefs_src
    assert 'data-toggle="zgclean"' in toolbar_src and "精选Top30" in toolbar_src
    assert "✦ 仅看完美图" not in toolbar_src and 'data-toggle="pconly"' in toolbar_src and "✦ 完美图" in toolbar_src
    assert "export function zgTags(" in cells_src and "export function gapWarnBadge(" in cells_src
    assert "超4%弃" in cells_src and "周多" in cells_src
    assert "zgTags(r)" in src and "gapWarnBadge(" in src
    zg_css = "\n".join(line for line in css_src.splitlines() if ".sel-zg" in line)
    assert zg_css and "#" not in zg_css and "rgba(" not in zg_css


def test_v5_strategy_score_and_zgclean_guard() -> None:
    """2026-12-09 v5 选股页接入契约：映射5战法、精纯池默认走底座分不强行偏移、展示要点提示标。"""
    src = _src()
    assert "STRAT_GROUP_MAP" in src
    assert "'砖形图': 'BRICK'" in src and "'单针': 'NEEDLE'" in src
    assert "effectiveDscore" in src
    assert "S.zgClean === false" in src
    assert "sel-htag" in src and "hintCell" in src


def test_v7_pin_presets_and_rs_u40_ui_contract() -> None:
    """2026-12-11 v7 前端契约：单针快捷预设对齐 80/30，要点提示展示 F6_RS_U40（零裸 hex/rgba）。"""
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    cells_src = (PLUGIN_DIR / "frontend" / "cells.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "css.js").read_text(encoding="utf-8")
    assert "'80,30'" in panels_src and "'70,35'" not in panels_src
    assert "rs_u40_20d" in cells_src and "rs_u40_ok" in cells_src
    assert ".sel-htag.rs" in css_src
    rs_line = next(line for line in css_src.splitlines() if ".sel-htag.rs" in line)
    assert "#" not in rs_line and "rgba(" not in rs_line


def test_import_has_zero_dom_side_effects() -> None:
    """模块化红线：import frontend.js 期间不得调用 ensureStyle() 或操作 DOM。"""
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    head_before_export = frontend_src.split("export default", 1)[0]
    assert "ensureStyle(" not in head_before_export, "ensureStyle() 不得在模块顶层调用，应移入 mount()"
    assert "ensureStyle();" in frontend_src.split("async mount(root, ctx)", 1)[1]
    assert (PLUGIN_DIR / "frontend" / "cards.js").is_file()
    assert (PLUGIN_DIR / "frontend" / "cards_css.js").is_file()


def test_card_first_default_and_kline_pool_contract() -> None:
    """2026-12-11 卡片化重构契约：默认卡片网格、卡片↔列表 localStorage 持久化、K 线股池全量透传、零裸色。"""
    src = _src()
    cards_src = (PLUGIN_DIR / "frontend" / "cards.js").read_text(encoding="utf-8")
    cards_css = (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")

    assert "LS_VIEW = 'sel_view_v1'" in src
    assert "localStorage.getItem(LS_VIEW) === 'list' ? 'list' : 'card'" in src
    assert "'data-viewmode': 'card'" in toolbar_src and "'data-viewmode': 'list'" in toolbar_src
    assert "sel-bcard pv-card" in cards_src
    assert ".sel-bcard.pv-card" in cards_css and ".sel-cgrid" in cards_css
    assert "html[data-userfx=\"off\"]" in cards_css
    assert "@media (prefers-reduced-motion: reduce)" in cards_css
    assert "buildKlinePool" in cards_src and "syncKlinePools(S)" in cards_src
    assert "syncKlinePools(S);" in FRONTEND_JS.read_text(encoding="utf-8")
    assert "_klineList" in cards_src
    assert "open-kline-pool" not in src and "sel-kline-pool" not in src
    assert 'data-grade="' in toolbar_src and "sel-score-fill" in cards_src and "sel-grade-pill" in cards_src


def _find_jsdom_dir() -> Path | None:
    for env_dir in os.environ.get("NODE_PATH", "").split(os.pathsep):
        if env_dir and (Path(env_dir) / "jsdom").exists():
            return Path(env_dir)
    cur = Path(__file__).resolve().parent
    while True:
        cand = cur / "node_modules" / "jsdom"
        if cand.exists():
            return cur / "node_modules"
        if cur.parent == cur:
            return None
        cur = cur.parent


def test_selection_ui_offline_jsdom_suite() -> None:
    """离线 Node + JSDOM 全交互回归（无网络、不碰真库/真偏好；缺 node 或 jsdom 时自动跳过）。"""
    node_bin = shutil.which("node")
    jsdom_root = _find_jsdom_dir()
    if not node_bin or jsdom_root is None:
        pytest.skip("node or jsdom unavailable")
    script = Path(__file__).resolve().parent / "test_selection_ui.mjs"
    assert script.is_file(), f"缺少离线行为测试脚本：{script}"
    env = dict(os.environ)
    env["NODE_PATH"] = str(jsdom_root)
    proc = subprocess.run(
        [node_bin, str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, f"test_selection_ui.mjs failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "PASS 28/28" in proc.stdout


def test_selection_cards_no_duplicate_why_and_suppress_hover() -> None:
    """选股卡片不渲染重复 .sel-bc-why 描述行，且声明 data-no-hover-card 禁用壳层悬浮卡。"""
    cards_src = (PLUGIN_DIR / "frontend" / "cards.js").read_text(encoding="utf-8")
    css_src = (PLUGIN_DIR / "frontend" / "cards_css.js").read_text(encoding="utf-8")
    assert "sel-bc-why" not in cards_src
    assert "sel-bc-why" not in css_src
    assert 'data-no-hover-card="1"' in cards_src
    hover_src = (PLUGIN_DIR.parents[1] / "web" / "shell_hover_card.js").read_text(encoding="utf-8")
    assert "data-no-hover-card" in hover_src
    assert len(hover_src.splitlines()) <= 600
    m = re.search(r"export const STOCK_CARD_H\s*=\s*(\d+);", cards_src)
    assert m and int(m.group(1)) >= 214, "股票卡高度须 >= 214px 以避免双行板块+要点标签被裁切"
    assert "height:216px" in css_src, "卡片样式 height 须与 STOCK_CARD_H 同步"


def test_norm_mcap_sanitizes_zero_yi_defaults() -> None:
    """历史快照或脏偏好带 {min:0, max:0} 时自动归一为不限，避免新用户选不出股。"""
    prefs_src = (PLUGIN_DIR / "frontend" / "prefs.js").read_text(encoding="utf-8")
    frontend_src = FRONTEND_JS.read_text(encoding="utf-8")
    panels_src = (PLUGIN_DIR / "frontend" / "panels.js").read_text(encoding="utf-8")
    assert "export function normMcap(" in prefs_src
    assert "normMcap(" in frontend_src and "normMcap(" in panels_src
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node unavailable")
    prefs_url = (PLUGIN_DIR / "frontend" / "prefs.js").resolve().as_uri()
    app_dir = PLUGIN_DIR.parents[1].resolve().as_posix()
    script = (
        "import assert from 'node:assert/strict';\n"
        "import { registerHooks } from 'node:module';\n"
        "import { join } from 'node:path';\n"
        "import { pathToFileURL } from 'node:url';\n"
        f"const APP_DIR = {json.dumps(app_dir)};\n"
        "registerHooks({ resolve(spec, ctx, next) {\n"
        "  const c = spec.split('?', 1)[0];\n"
        "  if (c.startsWith('/web/')) return { url: pathToFileURL(join(APP_DIR, c.slice(1))).href, shortCircuit: true };\n"
        "  return next(spec, ctx);\n"
        "} });\n"
        f"const {{ normMcap, mcapLabel }} = await import({json.dumps(prefs_url)});\n"
        "assert.deepEqual(normMcap({ min: 0, max: 0 }), { min: '', max: '' });\n"
        "assert.deepEqual(normMcap({ min: 0, max: 300 }), { min: '', max: 300 });\n"
        "assert.deepEqual(normMcap({ min: 40, max: 0 }), { min: 40, max: '' });\n"
        "assert.deepEqual(normMcap({ min: 40, max: 300 }), { min: 40, max: 300 });\n"
        "assert.equal(mcapLabel(normMcap({ min: 0, max: 0 })), '不限');\n"
    )
    proc = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"normMcap check failed:\n{proc.stdout}\n{proc.stderr}"


def test_perfect_chart_stamp_and_v7_shadow_tip_contract() -> None:
    """Phase1 联动契约：同战法隔离印章（>=85 ✦完美图 / 75-84.9 ◇准完美 / <75 隐藏）+ dsTip 附 v7 影子。"""
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node unavailable")
    pc_url = (PLUGIN_DIR / "frontend" / "perfect_chart.js").resolve().as_uri()
    cells_url = (PLUGIN_DIR / "frontend" / "cells.js").resolve().as_uri()
    app_dir = PLUGIN_DIR.parents[1].resolve().as_posix()
    script = (
        "import assert from 'node:assert/strict';\n"
        "import { registerHooks } from 'node:module';\n"
        "import { join } from 'node:path';\n"
        "import { pathToFileURL } from 'node:url';\n"
        f"const APP_DIR = {json.dumps(app_dir)};\n"
        "registerHooks({ resolve(spec, ctx, next) {\n"
        "  const c = spec.split('?', 1)[0];\n"
        "  if (c.startsWith('/web/')) return { url: pathToFileURL(join(APP_DIR, c.slice(1))).href, shortCircuit: true };\n"
        "  return next(spec, ctx);\n"
        "} });\n"
        f"const {{ readPerfectChart, pcStampHtml }} = await import({json.dumps(pc_url)});\n"
        f"const {{ readHints, dsTip }} = await import({json.dumps(cells_url)});\n"
        "const pc = readPerfectChart({ ok: true, asof: '2026-12-14',\n"
        "  map: { '600366': ['B1', 88.2, 'S', 88.2, 21.0, 0, 85.4, 18.0, 1, 0.62],\n"
        "         '688799': ['B2', 81.5, 'A', 20.0, 81.5, 0, 30.0, 15.0, 0, 1.85],\n"
        "         '000001': ['B1', 72.0, 'B', 72.0, 10.0, 0, 10.0, 10.0, 0, 0.90] },\n"
        "  protos: { '600366': { B1: '白线缩量回踩B1' }, '688799': { B2: '标准放量确认B2' } },\n"
        "  res: { '600366': ['B1×砖型图共振'] } });\n"
        "const S = { group: 'B1', pc, score: { state: 'ok', asof: '2026-12-14', map: { '600366': [74.5, 'A', 120] } },\n"
        "  hints: readHints({ available: true, map: {}, v7_shadow: { '600366': [81.2, 'S'] } }) };\n"
        "const s1 = pcStampHtml({ code6: '600366' }, S);\n"
        "assert.ok(s1.includes('✦ 完美图') && s1.includes('形态匹配度 88.2%') && s1.includes('白线缩量回踩B1'));\n"
        "assert.equal(pcStampHtml({ code6: '688799' }, S), '', 'B1 tab must not cross-apply B2 ruler');\n"
        "assert.equal(pcStampHtml({ code6: '000001' }, S), '', '<75 must be hidden');\n"
        "const s2 = pcStampHtml({ code6: '688799' }, Object.assign({}, S, { group: 'B2' }));\n"
        "assert.ok(s2.includes('◇ 准完美') && s2.includes('81.5%'));\n"
        "assert.ok(dsTip(S, '600366').includes('v7分市值影子 81.2 (S)'));\n"
    )
    proc = subprocess.run([node_bin, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"perfect_chart selection contract failed:\n{proc.stdout}\n{proc.stderr}"


def test_no_ai_review_button_on_selection_page() -> None:
    """选股页顶栏不挂载 AI 复盘按钮，也不派发 panel:open-ai-review。"""
    src = _src()
    for forbidden in ("open-ai-review", "sel-ai-btn", "panel:open-ai-review"):
        assert forbidden not in src, f"选股页不应包含 {forbidden}"


def test_perfect_chart_fusion_three_modes_and_trap_contract() -> None:
    """2026-12-24 第1单：选股 + 完美图合二为一（三模式、完美图过滤胶囊、阶段二交通灯与好看的陷阱提示）。"""
    src = _src()
    toolbar_src = (PLUGIN_DIR / "frontend" / "toolbar.js").read_text(encoding="utf-8")
    pc_src = (PLUGIN_DIR / "frontend" / "perfect_chart.js").read_text(encoding="utf-8")
    pc_manifest = json.loads((PLUGIN_DIR.parent / "perfect_chart" / "plugin.json").read_text(encoding="utf-8"))
    assert "nav" not in pc_manifest, "perfect_chart/plugin.json 必须移除顶层 nav 字段"
    assert pc_manifest.get("frontend", {}).get("cards") == [], "perfect_chart/plugin.json frontend.cards 必须为 []"
    for mode_attr in ("'data-mode': 'stock'", "'data-mode': 'pc'", "'data-mode': 'etf'"):
        assert mode_attr in toolbar_src, f"缺少顶栏模式按钮 {mode_attr}"
    assert "完美图海选" in toolbar_src and "规则选股" in toolbar_src
    assert "⚠ 好看的陷阱" in src
    assert "perfect_chart_refresh" in pc_src and "__v2SimShell" in pc_src
