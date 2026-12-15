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
    """共享组件三文件必须 100% 通过 T1–T8 主题合规守门（零裸色、零硬编码时长、零滚动条覆写）。"""
    official = load_official_tokens(PANEL)
    for fname in ("dragon_penetration.js", "dragon_penetration_matrix.js", "dragon_penetration.css.js"):
        fpath = SHARED / fname
        assert fpath.is_file(), f"缺少文件: {fpath}"
        code = fpath.read_text(encoding="utf-8")
        hits = scan_frontend_source(code, f"app/web/shared/{fname}", "shared", official_tokens=official)
        assert not hits, f"{fname} 命中主题违规: {hits}"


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
    assert init["matrixBtnPressed"] == "true", "默认应进入多指数矩阵模式"
    assert init["hasSvgHiddenCss"] is True, "必须包含 .dp-svg [hidden] 规则避免残影"
    align = init["leftAlignInitial"]
    assert align["count"] == 7 and align["allHaveOrigin"] is True and align["maxDiffY"] <= 0.25, (
        f"初始视角全部 7 图双线必须在最左侧精确对齐，实测: {align}"
    )
    assert init["overviewSurgeCount"] == 2, "顶部「异动哨兵速览」必须展示核心指数集中放量异动"
    assert init["bottomSurgeCount"] == 2, "底部「新目标异动哨兵雷达」必须展示完整集中放量列表"
    assert init["gradeCDots"] >= 3, "Grade C 回退渲染仍须保留诚实锚点支持"
    assert init["zoomPillVisible"] is False


def test_sync_hover_crosshair_all_7_charts(dom_out: dict) -> None:
    hv = dom_out["hover"]
    assert hv["visibleCrossCount"] == 7, "悬停任意一图时全部 7 图十字线同步显示"
    assert hv["alignedSingleX"] is True, "全部 7 图十字线 X 坐标严格垂直对齐"
    assert hv["cybHasDailyPct"] is True, "升级为 A 级日频后的创业板应直接展示日频穿透率而非季报锚点"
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
    assert cm["chartStoppedBeforeDoc"] is True, "图表内右键不得冒泡触发全局 shell_ctxmenu"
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
    assert sd["storedViewMode"] == "single"
    assert sd["zoomPreserved"] is True, "从矩阵点「精研 ↗」切单图必须保持同一缩放窗口"
    assert sd["liveMatchedIndexEtf"] is True, "单图 KPI 第 6 卡必须优先匹配当前指数 top_etfs 龙头实时数据"
    assert sd["tooltipVisible"] is True
    assert sd["tooltipHasDateSpan"] is True
    assert sd["tooltipSingleSrcTag"] is True, "悬停浮卡不得重复显示 src 行"


def test_dblclick_reset_and_destroy_cleanup(dom_out: dict) -> None:
    assert dom_out["dblclickReset"]["zoomPillGone"] is True
    assert dom_out["dblclickReset"]["resetToastEmitted"] is True
    assert dom_out["destroy"]["hostEmpty"] is True
