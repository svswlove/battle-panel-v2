# -*- coding: utf-8 -*-
"""浮层叠加 + 全局个股跳 K 线（2026-10-28 三条标注的契约守门）。

来源（主人标注）：
  · N20261028-100413-37：作战表点个股打不开 K 线；K 线里要能 ↑↓ 翻同列表的票。
  · N20261028-100527-38：板块详情里点个股开 K 线后，详情卡片不该消失；每次只关最上层。

这一档只有前端，没有可断言的后端行为；能守的是**结构契约**：
  1. 壳有一个跨模块浮层栈（window.__v2Overlay，push/pop/top）；
  2. 独立打开 K 线时不再 closeSectorModal（嵌入旧页仍收，因为父页弹窗盖住 iframe）；
  3. Esc 只在自己是栈顶时处理（K 线与板块详情各自判 top）；
  4. 打开 K 线时把同列表上下文传进旧弹窗（app.open 第三参），否则 ↑↓ 不可用；
  5. 作战表/纸面账本的个股单元格带 data-open-kline 占位（壳的全局委托靠它）。
"""

from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent
WEB = APP / "web"
SHELL_JS = WEB / "shell.js"
SHELL_OVERLAYS_JS = WEB / "shell_overlays.js"


def _shell_src() -> str:
    return _read(SHELL_JS) + "\n" + _read(SHELL_OVERLAYS_JS)
SHELL_CSS = WEB / "shell.css"
KLINE_V2 = APP / "plugins" / "kline" / "frontend" / "v2"
KLINE_V2_HOST = KLINE_V2 / "host.js"
KLINE_V2_STORE = KLINE_V2 / "store.js"
KLINE_V2_CHROME = KLINE_V2 / "host_chrome.js"
KLINE_V2_STYLES = KLINE_V2 / "styles.js"
SECTOR_DETAIL = APP / "plugins" / "sector" / "frontend" / "detail.js"
PAPER = APP / "plugins" / "paper" / "frontend.js"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig")


def _fn_body(src: str, head: str) -> str:
    """取一个函数体（从 head 到下一个行首 }）。"""
    i = src.index(head)
    j = src.index("\n}\n", i)
    return src[i:j + 3]


def test_shell_exposes_overlay_stack() -> None:
    src = _shell_src()
    assert "window.__v2Overlay" in src, "壳未暴露浮层栈"
    body = _fn_body(src, "function overlayStack()")
    for token in ("push", "pop", "top"):
        assert re.search(rf"\b{token}\s*[:(]", body), "浮层栈缺 %s" % token
    assert "overlayStack();" in src, "启动时未初始化浮层栈"


def test_kline_does_not_close_sector_modal_when_standalone() -> None:
    """独立打开 K 线时保留板块详情；嵌入旧页仍收（父页弹窗在 iframe 外）。"""
    src = _shell_src()
    i = src.index("if (k) {")
    j = src.index("return;", i)
    body = src[i:j]
    assert re.search(r"ctxOpenKline\(normalizeStockCode\(code(?:\.trim\(\))?\),\s*name,\s*klineListOf\(node\)\);", body), "独立分支未传列表上下文"
    # 独立分支（else 之后）不得出现 closeSectorModal
    tail = body[body.index("} else"):]
    assert "closeSectorModal" not in tail, "独立打开 K 线仍会收掉板块详情（N20261028-100527-38 回归）"


def test_kline_list_context_collects_stocks_only() -> None:
    src = _shell_src()
    body = _fn_body(src, "function klineListOf(node)")
    assert "ctxIsIndexCode" in body, "列表未排除板块/指数码（.TI）"
    assert "querySelectorAll('[data-open-kline], [data-code]')" in body, "列表收集口径不对"
    assert "list.length >= 2" in body, "不足两只时不应伪造列表"
    assert "return null" in body, "无上下文必须返回 null"


def test_kline_esc_only_when_top_of_stack() -> None:
    src = _read(KLINE_V2_HOST)
    assert "__v2Overlay?.push?.('kline')" in src, "K 线 v2 打开未入浮层栈"
    assert "__v2Overlay?.pop?.('kline')" in src, "K 线 v2 关闭未出浮层栈"
    assert "ov.top() !== 'kline'" in src, "Esc 未判栈顶"
    assert "stopImmediatePropagation()" in src, "Esc 未拦住下层的 document 监听"
    assert "store.openStock({ code, name: o.name || '', list: nextList" in src, "打开时未透传列表上下文"


def test_sector_detail_pushes_and_pops_stack() -> None:
    src = _read(SECTOR_DETAIL)
    assert re.search(r"(?:ov\.push|__v2Overlay\?\.push\?\.)\('sector'\)", src), "板块详情未入栈"
    assert re.search(r"(?:ov\.pop|__v2Overlay\?\.pop\?\.)\('sector'\)", src), "板块详情关闭未出栈"
    assert re.search(r"(?:ov\.top\(\)\s*!==\s*'sector'|__v2Overlay\.top\(\)\s*===\s*'sector')", src), "Esc 未判栈顶"


def test_paper_stock_cells_are_clickable() -> None:
    # 2026-11-07：作战表插件已整体删除（预警页顶替），本断言只留模拟交易（原纸面）账本
    for path, label in ((PAPER, "模拟交易账本"),):
        src = _read(path)
        assert "data-open-kline=" in src, "%s 个股单元格缺 data-open-kline" % label
        assert "data-open-name=" in src, "%s 缺 data-open-name（列表上下文要用）" % label


def test_interactive_controls_not_hijacked() -> None:
    """行/卡片带 data-open-kline 后，行内按钮（撤单/签收/删除）仍得点得动。"""
    src = _shell_src()
    body = _fn_body(src, "function bindKlineBridge()")
    assert "button, a, input, select, textarea, label" in body, "未排除交互控件"


def test_ctx_menu_offers_multi_compare() -> None:
    """右键菜单的「多股并列」（2026-12-06 主人）：入口、取码、接线三处都得在。

    入口只在个股上给（板块/指数码分钟档无数据，并列无意义）；取码用右键那一批的
    klineListOf 上下文（与左键开 K 线同一口径），从点击那只起往后数、不够回绕。
    """
    src = _shell_src()
    items = _fn_body(src, "function ctxItemsHtml(")
    assert ('data-act="compare"' in items) or ("ci('compare'" in items), "右键菜单缺「多股并列」入口"
    assert "kind === 'stock'" in items, "个股之外也给了多股并列入口"

    pick = _fn_body(src, "function compareCodes(code, list)")
    assert "CMP_PASS_MAX" in pick, "取码上限没有常量约束"
    assert "% arr.length" in pick, "取码未回绕（点击位置靠后时凑不够格）"

    run = _fn_body(src, "function ctxRunAction(item)")
    assert "ctxOpenCompare" in run, "菜单动作未接到打开函数"

    stack = _fn_body(src, "function overlayStack()")
    assert ("klineCompare" in stack) or ("klineCompare" in src and "OVERLAY_IDS" in stack), "浮层栈不认识 compare 层（叠放/z-index 会乱）"


def test_control_carrying_code_is_not_blocked() -> None:
    """控件**自身**带 data-open-kline 时必须放行（大霄观测的「K 线」按钮）。

    2026-12-06 主人报「大霄页面点 K 线无反应」：旧规则把所有 button 一律挡掉，
    而大霄的 K 线入口正是 `button[data-open-kline]`（卡片墙 / 星图侧卡 / 九维评分弹窗）
    ⇒ 点击既不开弹窗也不报错。两条约束必须同时在：控件自身带码 → 放行；
    行容器带码而控件不带码 → 照旧挡（上一条测试）。
    """
    src = _shell_src()
    body = _fn_body(src, "function bindKlineBridge()")
    assert "ctrl.contains(hit)" in body, "控件自身带码的按钮仍被挡：点上去无反应"
    assert "hit.hasAttribute('data-open-kline')" in body, "命中节点的取码方式不对（应看属性是否存在）"


def test_kline_list_keeps_names_when_row_container_hits_first() -> None:
    """自选卡的行容器带 data-code 无名称、名称节点在后面：先命中行时也要补上名称，
    否则 ↑↓ 翻页只显示代码（主人 2026-10-28 反馈）。"""
    src = _shell_src()
    body = _fn_body(src, "function klineListOf(node)")
    assert "if (!seen[c].name && nm) seen[c].name = nm;" in body, "重复 code 时未补名称"
    assert "globalNames" in body, "缺全页名称字典兜底"
    assert "t.length <= 8" in body, "缺节点文本兜底（只给代码列时取名称）"


def test_stock_code_normalized_before_open() -> None:
    """6 位代码要补交易所后缀：旧 F10 面板只认 ts_code（300432.SZ），
    否则「图能画、F10 卡片不弹」（主人 2026-10-28 在板块详情里发现）。"""
    src = _shell_src()
    body = _fn_body(src, "function normalizeStockCode(code)")
    for suffix in ("'.SH'", "'.SZ'", "'.BJ'"):
        assert suffix in body, "代码规范化缺 %s" % suffix
    assert re.search(r"ctxOpenKline\(normalizeStockCode\(code(?:\.trim\(\))?\),\s*name,\s*klineListOf\(node\)\)", src), \
        "点击路径未先规范化代码"
    kl = _fn_body(src, "function klineListOf(node)")
    assert ("const c = normalizeStockCode(raw);" in kl) or ("codeAttr(" in kl and "normalizeStockCode(" in src), \
        "列表上下文未规范化代码（↑↓ 翻票后 F10 会再丢）"


def test_overlay_stack_orders_z_index() -> None:
    """后开的层必须盖住先开的层（主人标注 43：自选池先开 K 线再开板块详情，详情被挡）。"""
    body = _fn_body(_shell_src(), "function overlayStack()")
    assert "syncZ" in body and (("Z_BASE" in body and "Z_STEP" in body) or "100 + i * 5" in body), "浮层栈未按栈序重排 z-index"
    assert "el.style.zIndex" in body, "未写入元素 z-index"


def test_kline_list_panel_and_f10_toggle() -> None:
    """左侧列表抽屉 + 右侧信息抽屉持久化 + 相邻票预取（K 线 v2 工作台）。"""
    store_src = _read(KLINE_V2_STORE)
    chrome_src = _read(KLINE_V2_CHROME)
    host_src = _read(KLINE_V2_HOST)
    assert "'v2.kline.listOpen'" in store_src and "'v2.kline.rightOpen'" in store_src, "抽屉显隐状态未持久化"
    for sym in ("listBtn", "rightBtn", "listDrawer", "rightDrawer"):
        assert sym in chrome_src, f"v2 chrome 缺 {sym}"
    assert "schedulePrefetch" in host_src and "dataCache.prefetchNeighbors" in host_src, "缺相邻票预取"


def test_note_layer_above_legacy_kline_modal() -> None:
    """标注层必须高于旧 K 线弹窗（z-index:100），否则标不到弹窗内元素。"""
    css = _read(SHELL_CSS)
    for var in ("--z-note", "--z-note-pop", "--z-note-fab"):
        m = re.search(re.escape(var) + r":\s*(\d+)", css)
        assert m and int(m.group(1)) > 100, "%s 必须 > 100（旧弹窗层级）" % var
