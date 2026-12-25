# -*- coding: utf-8 -*-
"""多指数龙队穿透率 · 3×3 同步矩阵交互单测与 T1–T8 主题合规守门。"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from app.core.theme_guard import load_official_tokens, scan_frontend_source

PANEL = Path(__file__).resolve().parents[4]
SHARED = PANEL / "app" / "web" / "shared"
TESTS = Path(__file__).resolve().parent


def _run_node(script: Path, timeout: int = 120) -> dict:
    proc = subprocess.run(
        ["node", str(script)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        cwd=str(PANEL),
    )
    if proc.returncode != 0:
        pytest.fail(f"node 执行失败：\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}")
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    return json.loads(lines[-1].lstrip("\ufeff"))


@pytest.fixture(scope="module")
def dom_out() -> dict:
    return _run_node(TESTS / "penetration_ui_dom.mjs")


def test_penetration_shared_theme_guard_zero_violations() -> None:
    """共享组件五文件必须 100% 通过 T1–T8 主题合规守门（零裸色、零硬编码时长、零滚动条覆写）。"""
    official = load_official_tokens(PANEL)
    for fname in (
        "dragon_penetration.js",
        "dragon_penetration_matrix.js",
        "dragon_penetration_chip.js",
        "dragon_penetration_intraday.js",
        "dragon_penetration.css.js",
    ):
        fpath = SHARED / fname
        assert fpath.is_file(), f"缺少文件: {fpath}"
        code = fpath.read_text(encoding="utf-8")
        hits = scan_frontend_source(code, f"app/web/shared/{fname}", "shared", official_tokens=official)
        assert not hits, f"{fname} 命中主题违规: {hits}"


def test_intraday_default_mode_settings_and_review_mode(dom_out: dict) -> None:
    """盘中页默认进「盘中追踪」+ 全项设置即时生效并持久化 + 复盘页默认「历史穿透(1年)」且可切分时。"""
    iv = dom_out["intradayMode"]
    assert iv["trackLivePressed"] == "true", "盘中页默认必须进入「盘中追踪」模式"
    assert iv["cardCount"] == 7 and iv["gridChildCount"] == 8
    assert iv["topSixIds"] == [
        "000300.SH", "000016.SH", "000905.SH", "000852.SH", "000688.SH", "399006.SZ"
    ]
    assert iv["seventhIsAllA"] is True and iv["eighthIsOverview"] is True
    assert iv["overviewHasMcardOverviewClass"] is True, "盘中底行右侧看板必须使用 .dp-mcard-overview 占满两列"
    assert iv["cssHasSvgAxisAndCross"] is True, "必须声明 .dp-axis-lbl/.dp-grid-line/.dp-cross-x 等 SVG 语义样式"
    assert iv["intraCardsHaveDataCtx"] is True and iv["intraCard300Code"] == "000300.SH"
    assert iv["intraRightClickBubbled"] is True, "盘中追踪卡片右键必须冒泡触发全局 shell_ctxmenu"
    assert iv["bannerVisible"] is True and iv["bannerJumpCrossCount"] == 7
    assert iv["bannerHiddenAfterDismiss"] is True and iv["storedShowBanner"] is False
    assert iv["allSameViewBox"] is True
    assert iv["hoverCrossCount"] == 7 and iv["hoverAlignedX"] is True
    assert iv["barsCount5m"] < iv["barsCount1m"], "切换 5分→1分 粒度应即时增加柱体数量且不重复请求接口"
    assert iv["extraApiCallsOnSettings"] == 0, "修改盘中设置必须零网络即时重绘"
    assert iv["premRemovedWhenOff"] is True and iv["baseRemovedWhenOff"] is True
    assert iv["surgeReducedAt3x"] is True, "放量阈值调高至 3.0x 应动态减少标红柱数量"
    assert iv["storedGranularity"] == "1m" and iv["storedThresh"] == 3.0
    assert iv["singleDrillHasLegend"] is True
    assert iv["intraDrillIsChip"] is True, "日内点击「精研 ↗」必须统一进入 3 年成本筹码共振舱而非日内放大图"
    assert iv["intraDrillHasWaterlineLbl"] is True and iv["intraDrillHasLiveBin"] is True, "盘中打开筹码精研舱必须投射盘中现价水位线并高亮命中筹码档"

    rv = dom_out["reviewMode"]
    assert rv["defaultTrackHistory"] is True, "复盘页默认应进入「历史穿透」模式"
    assert rv["defaultRange1yPressed"] is True, "历史穿透默认周期必须为「近1年」"
    assert rv["reviewIntradayUrlHasDate"] is True, "复盘页切至「盘中追踪」必须携带 ?date= 请求对应复盘日"
    assert rv["tabDefaultHistory"] is True, "独立龙队穿透 Tab (defaultTrack=history) 默认应直落历史穿透"
    assert rv["portalHasChipModal"] is True and rv["portalClosedClean"] is True, "跨面板 modalHost 门户打开筹码精研舱应正常渲染水位线并可关闭"


def test_matrix_initial_layout_and_left_edge_alignment(dom_out: dict) -> None:
    init = dom_out["initial"]
    assert init["cardCount"] == 7, "矩阵必须展示全部 7 大视图"
    assert init["gridChildCount"] == 8, "上方 6 大核心指数 + 最底行全A+速览(2格) = 8 个网格子节点"
    assert init["topSixIds"] == [
        "000300.SH", "000016.SH", "000905.SH", "000852.SH", "000688.SH", "399006.SZ"
    ], "前两行必须为 6 大核心指数整齐的 3×2 矩阵"
    assert init["seventhIsAllA"] is True, "最底行第 1 格必须为全A卡片"
    assert init["eighthIsOverview"] is True, "全A 龙队宽基风格四象限速览卡必须紧跟在最底行全A卡片正右侧"
    assert init["hasOverview"] is True
    assert init["allSameViewBox"] is True, "7 张小图必须使用完全一致的 SVG viewBox 保证 X 轴垂直对齐"
    assert init["hasViewToggle"] is False, "单图页面模式已取消，工具栏不得再保留多图/单图切换按钮"
    assert init["hasSvgHiddenCss"] is True, "必须包含 .dp-svg [hidden] 规则避免残影"
    align = init["leftAlignInitial"]
    assert align["count"] == 7 and align["allHaveOrigin"] is True and align["maxDiffY"] <= 0.25, (
        f"初始视角全部 7 图双线必须在最左侧精确对齐，实测: {align}"
    )
    assert init["overviewSurgeCount"] == 2, "顶部「异动哨兵速览」必须展示核心指数集中放量异动"
    assert init["bottomSurgeCount"] == 2, "底部「新目标异动哨兵雷达」必须展示完整集中放量列表"
    assert init["gradeCDots"] >= 3, "Grade C 回退渲染仍须保留诚实锚点支持"
    assert init["zoomPillVisible"] is False
    assert init["defaultRange1yPressed"] is True, "历史穿透默认周期必须为「近1年」"
    assert init["defaultWindowDays"] == 250, "近1年默认窗口应为 250 个交易日而非全3年"
    assert init["rootNoTranslate"] is True, ".dp-root 必须带 translate=no 与 notranslate 防止翻译插件制造双日期/双数字"
    assert init["readoutHasSingleCharLabels"] is True, "多图矩阵读数必须带 穿 / 申(赎) / 指 单字前缀"
    shell_html = (PANEL / "app" / "web" / "shell.html").read_text(encoding="utf-8")
    assert 'translate="no"' in shell_html and 'class="notranslate"' in shell_html and 'content="notranslate"' in shell_html, (
        "shell.html 必须启用全局防翻译标记，防止 AMV/日期等纯数字文本被浏览器翻译插件重复"
    )


def test_sync_hover_crosshair_all_7_charts(dom_out: dict) -> None:
    hv = dom_out["hover"]
    assert hv["visibleCrossCount"] == 7, "悬停任意一图时全部 7 图十字线同步显示"
    assert hv["alignedSingleX"] is True, "全部 7 图十字线 X 坐标严格垂直对齐"
    assert hv["cybHasDailyPct"] is True, "升级为 A 级日频后的创业板应直接展示日频穿透率而非季报锚点"
    assert hv["headerDateVisible"] is True and hv["clearedOnMoveToHeader"] is True and hv["headerDateHiddenAfterLeave"] is True, "悬停日期应展示在小卡标题栏并在移出图表区域或离开后立即隐藏"
    assert hv["hiddenAfterLeave"] is True, "移出图表后全部 7 图十字线隐藏复位"


def test_wheel_does_not_hijack_scroll_and_left_drag_pan(dom_out: dict) -> None:
    wh = dom_out["wheel"]
    assert wh["prevented"] is False, "鼠标滚轮不得被图表劫持，保证正常滚动屏幕不误触"
    assert wh["hasZoomPill"] is False, "普通滚轮不得触发图表缩放"

    pan = dom_out["pan"]
    assert pan["windowShifted"] is True, "左键拖动必须同步平移时间窗口"
    assert pan["sameSpan"] is True, "平移时窗口跨度保持不变"
    assert pan["leftAlignAfterPan"]["allHaveOrigin"] is True and pan["leftAlignAfterPan"]["maxDiffY"] <= 0.25, (
        f"左键平移后全部 7 图必须在最左侧重新对齐: {pan['leftAlignAfterPan']}"
    )


def test_contextmenu_isolation_and_right_drag_directional_zoom(dom_out: dict) -> None:
    cm = dom_out["contextmenu"]
    assert cm["chartPrevented"] is True
    assert cm["chartStoppedBeforeDoc"] is True, "历史图表内右键不得冒泡触发全局 shell_ctxmenu"
    assert cm["headerBubbledToDoc"] is True and cm["histCardHasDataCtx"] is True, "历史模式指数卡头右键必须冒泡触发全局菜单"
    assert cm["tableBubbledToDoc"] is True, "下方 ETF 明细表右键菜单必须保留不受影响"

    br = dom_out["brush"]
    assert br["visibleBrushRects"] == 7, "右键左→右拖选时全部 7 图同步高亮选区矩形"
    assert br["zoomInHasOutClass"] is False, "左→右放大选区不得误标缩小样式"
    assert br["brushBadgeVisible"] is True and br["brushBadgeHasZoomIn"] is True
    assert br["zoomApplied"] is True and br["zoomDays"] is not None and 5 <= br["zoomDays"] < br["totalDays"]
    assert br["toastEmitted"] is True
    assert br["leftAlignAfterBrush"]["allHaveOrigin"] is True and br["leftAlignAfterBrush"]["maxDiffY"] <= 0.25, (
        f"右键左→右放大后全部 7 图必须在最左侧重新对齐: {br['leftAlignAfterBrush']}"
    )

    zo = dom_out["zoomOut"]
    assert zo["zoomOutRectClass"] is True and zo["zoomOutBadgeClass"] is True, "右键右→左拖动必须切换为缩小样式"
    assert zo["zoomOutBadgeHasLabel"] is True
    assert zo["widerThanBefore"] is True, "右键右→左拖动松手后必须扩大时间窗口实现缩小视图"
    assert zo["toastEmitted"] is True
    assert zo["leftAlignAfterZoomOut"]["allHaveOrigin"] is True and zo["leftAlignAfterZoomOut"]["maxDiffY"] <= 0.25, (
        f"右键右→左缩小后全部 7 图必须在最左侧重新对齐: {zo['leftAlignAfterZoomOut']}"
    )


def test_card_selection_drilldown_preserves_zoom_and_qa_fixes(dom_out: dict) -> None:
    sel = dom_out["selectCard"]
    assert sel["selectedClass"] is True
    assert "科创50" in sel["etfCardTitle"], "点击矩阵卡头应联动刷新下方核心跟踪 ETF 明细表"

    sd = dom_out["singleDrill"]
    assert sd["modalOpen"] is True and sd["matrixKeptUnderneath"] is True, "点「精研 ↗」应弹出居中悬浮舱并保留底层矩阵"
    assert sd["modalTabCount"] == 7, "精研悬浮舱顶栏必须内置 7 指数迷你切换胶囊"
    assert sd["zoomPreserved"] is True, "从矩阵点「精研 ↗」打开悬浮舱必须保持同一缩放窗口"
    assert sd["liveMatchedIndexEtf"] is True, "单图 KPI 第 6 卡必须优先匹配当前指数 top_etfs 龙头实时数据"
    assert sd["tooltipVisible"] is True
    assert sd["tooltipHasDateSpan"] is True
    assert sd["tooltipSingleSrcTag"] is True, "悬停浮卡不得重复显示 src 行"
    assert sd["tooltipNoRawEnglishEnum"] is True, "浮卡数据来源标签必须翻译为中文，不得透出 dual_official 等英文枚举"

    fl = dom_out["flowBarsToggle"]
    assert fl["defaultPressed"] is True and fl["matrixBarsOn"] > 0
    assert fl["matrixReadoutHasFlow"] is True, "多图矩阵读数必须追加当日净申赎"
    assert fl["matrixBarsOff"] == 0 and fl["storedOff"] == "0"
    assert fl["matrixBarsRestored"] > 0 and fl["storedOn"] == "1"

    cw = dom_out["chipWall"]
    assert cw["isChipSvg"] is True and cw["viewBox"] == "0 0 960 300"
    assert cw["kpiCount"] == 6 and cw["hasCostLine"] is True and cw["hasPriceLine"] is True
    assert cw["noRestingPeakBand"] is True, "左图静态不得残留常驻灰色峰档带"
    assert cw["minDotDxOk"] is True, "加仓圆点横向间距必须 >= 9px 防叠团"
    assert cw["penMaskOnDefault"] is True, "精研图默认必须叠加龙队穿透率雾面山体蒙版"
    assert cw["binCount"] >= 8 and cw["flowBarCount"] > 0 and cw["addDotCount"] > 0
    assert cw["leftHoverLitBin"] == 1 and cw["leftHoverTipHasChipFields"] is True
    assert cw["rightHoverBandVisible"] is True and cw["rightHoverHitCount"] > 0
    assert cw["rightHoverTipHasBin"] is True and cw["hoverDateClearedOnBin"] is True
    assert cw["binPinnedOnClick"] is True and cw["dblclickBinKeptZoom"] is True, "点击筹码档位必须钉住，且双击档位不得误重置缩放"
    assert cw["pinKeptBandOnLeftHover"] is True and cw["pinLeftHoverShowsDateTip"] is True and cw["pinKeptAfterMaskToggle"] is True, "钉住档位后移到左图看日期或切换蒙版开关，水平价格带与命中柱点必须保持常亮"
    assert cw["escUnpinnedKeptModal"] is True, "有钉住档位时首按 Esc 应先取消钉住并清掉悬停浮卡，不误关悬浮舱"
    assert cw["penLineDashed"] is True, "穿透率山脊线应保持虚线轮廓样式"
    assert cw["penMaskOffAfterToggle"] is True and cw["storedPenMaskOff"] == "0"
    assert cw["penMaskRestored"] is True and cw["storedPenMaskOn"] == "1"
    assert cw["sameModalHeaderBtnCount"] is True, "切指数时悬浮舱顶栏按钮数必须恒定，避免换行跳变"
    assert cw["switchedTo300Selected"] is True and cw["switchedTo300Etf"] is True and cw["zoomKeptOnModalSwitch"] is True
    assert cw["arrowRightActiveId"] == "000016.SH" and cw["arrowLeftActiveId"] == "000300.SH"
    assert cw["closedByEsc"] is True and cw["openedByDblclickHd"] is True and cw["closedByBackdrop"] is True

    ca = dom_out["chipAlgo"]
    assert ca["unitFlows"] == [None, None, 0, 12.5, 0], f"deriveDailyFlows 数值异常: {ca}"
    assert ca["costLast"] == pytest.approx(1100.0) and ca["costStaysFlatOnRedeem"] is True
    assert ca["costPnlYi"] == pytest.approx(30.0) and ca["costNetFlow"] == pytest.approx(155.0)
    assert ca["noBuyFallbackCost"] == pytest.approx(3500.0) and ca["noBuyDevNull"] is True
    assert ca["preClearoutCostsMasked"] is True and ca["postClearoutCostClean"] is True, "清仓归零前的微尘成本跳变必须截断屏蔽"
    assert ca["fullExitCostAndDevNull"] is True, "清仓归零后未再买入时滚动成本与偏离率必须置空"


def test_dblclick_reset_and_destroy_cleanup(dom_out: dict) -> None:
    assert dom_out["dblclickReset"]["zoomPillGone"] is True
    assert dom_out["dblclickReset"]["resetToastEmitted"] is True
    assert dom_out["destroy"]["hostEmpty"] is True


def test_shell_dragon_banner_cross_page_and_theme_guard() -> None:
    """跨页龙队异动横幅必须通过主题守门、shell.js <= 600 行，并在 JSDOM 中完成跨页弹出/去重/避让/跳转/静音验证。"""
    official = load_official_tokens(PANEL)
    web_dir = PANEL / "app" / "web"
    for fname in ("shell_dragon_banner.js", "shell_dragon_banner.css"):
        fpath = web_dir / fname
        assert fpath.is_file(), f"缺少文件: {fpath}"
        hits = scan_frontend_source(fpath.read_text(encoding="utf-8"), f"app/web/{fname}", "shell", official_tokens=official)
        assert not hits, f"{fname} 命中主题违规: {hits}"

    shell_lines = (web_dir / "shell.js").read_text(encoding="utf-8").splitlines()
    assert len(shell_lines) <= 600, f"shell.js 超过 600 行红线: {len(shell_lines)}"

    out = _run_node(TESTS / "dragon_banner_dom.mjs")
    assert out["postcloseIgnored"] is True
    assert out["staleIgnored"] is True
    assert out["freshPicked"] is True
    assert out["shownOnOtherPage"] is True
    assert out["offsetWithNews"] == "60px", f"应自动下移避让快讯横幅，实测: {out['offsetWithNews']}"
    assert out["dedupSameWave"] is True
    assert out["jumpCalled"] is True and out["hiddenAfterJump"] is True
    assert out["shownOnNewWave"] is True and out["hiddenOnSettingsOff"] is True
    assert out["suppressedOnDragonPage"] is True
    assert out["mutePersisted"] is True and out["destroyedClean"] is True
