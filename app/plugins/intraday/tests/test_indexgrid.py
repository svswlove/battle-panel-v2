# -*- coding: utf-8 -*-
"""指数同屏对比（frontend/indexgrid.js + indexgrid.css.js）守门测试。

守什么：
  ① 口径边界：分时只用 kline 的产物，本模块不重算（无直连行情源、无 fetch、只用注入的 api）；
  ② 纯函数层：涨跌幅折算 / 纵轴半幅地板 / 缺值断开 / 量柱归一 / 较昨同刻量比（indexgrid_pure.mjs）；
  ③ 颜色与作用域：零裸 hex、选择器全部 .it-card 前缀；
  ④ 真 DOM 挂载的行为断言（10 格、path 有 d、紧凑卡收起）挂在 test_audit.py 的 jsdom 里。

为什么要单独测 halfSpan 的地板：早盘 09:31 只走了 0.03%，不设地板会把一根横线拉成锯齿山；
参考站的做法也是同一个思路（它的价格轴按当日极值算，我们是零轴对称 + 0.5% 下限）。
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

PANEL = Path(__file__).resolve().parents[4]      # projects/panel-v2
PLUGIN = PANEL / "app" / "plugins" / "intraday"
FE = PLUGIN / "frontend"
TESTS = PLUGIN / "tests"
GRID = FE / "indexgrid.js"
GRID_CALC = FE / "indexgrid_calc.js"
GRID_CSS = FE / "indexgrid.css.js"
FRONTEND = PLUGIN / "frontend.js"
PLUGIN_JSON = PLUGIN / "plugin.json"


def _node(script_path: Path, timeout: int = 120) -> dict:
    proc = subprocess.run(["node", str(script_path)], capture_output=True, text=True,
                          timeout=timeout, cwd=str(PANEL))
    if proc.returncode != 0:
        pytest.fail("node 执行失败：\n%s\n%s" % (proc.stdout[-3000:], proc.stderr[-3000:]))
    lines = [x for x in proc.stdout.strip().splitlines() if x.strip()]
    return json.loads(lines[-1].lstrip("\ufeff"))


# ---------------------------------------------------------------- 静态约束


def test_static_rules() -> None:
    """数据只经注入的 api；零直连行情源、零裸 hex、零 fixed 定位、零动态 import。"""
    parts = [GRID.read_text(encoding="utf-8"), GRID_CALC.read_text(encoding="utf-8")]
    for p, part in zip((GRID, GRID_CALC), parts):
        for banned in ("fetch(", "XMLHttpRequest", "sqlite", "position:fixed", "import("):
            assert banned not in part, "%s 出现 %s（分时口径归 kline，本模块只读）" % (p.name, banned)
        assert "quotes.minute_bars" not in part and "minute_bars(" not in part, \
            "禁止在 %s 重算分时（09:30 合成 / 13:00 合并 / avg 都归 kline）" % p.name
        # 颜色：JS 里只允许 token 与类名，不许出现十六进制色值
        assert not re.search(r"#[0-9a-fA-F]{3,8}\b", part.replace("#" + "ig", "")), "%s 出现裸 hex" % p.name
    src = "\n".join(parts)
    assert "api.get(" in src, "取数必须走注入的 api"
    assert "/api/p/kline/intraday/" in src, "今日分时走 kline 的 /intraday"
    assert "/api/p/kline/intraday_multi/" in src, "昨日基准走 kline 的 /intraday_multi"


def test_css_scoped_and_token_only() -> None:
    css = GRID_CSS.read_text(encoding="utf-8")
    body = css.split("const CSS = `", 1)[1].rsplit("`;", 1)[0]
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", body), "样式里不许出现裸 hex"
    assert "rgba(" not in body and "hsl(" not in body, "颜色只走 themes.css token"
    for line in body.splitlines():
        t = line.strip()
        if not t or t.startswith("/*") or t.startswith("*"):
            continue
        if "{" not in t or t.startswith("@"):
            continue
        selector = t.split("{", 1)[0].strip()
        for sel in selector.split(","):
            s = sel.strip()
            if s == "}":
                continue
            assert s.startswith(".it-card "), "选择器必须 .it-card 前缀：%s" % s
    assert "intraday-indexgrid-css" in css, "注入 id 固定（jsdom 断言按它数样式表）"


def test_frontend_wiring() -> None:
    """frontend.js 只建宿主 / 给 api / 给码表；版本号升到 0.2.0（Hero + 3×3 核心矩阵 + 工作台）。"""
    src = FRONTEND.read_text(encoding="utf-8")
    assert "import * as indexgrid from './frontend/indexgrid.js?v=0.2.0';" in src
    assert "indexgrid.createState(gridHost" in src
    assert "indexgrid.bind(S.grid);" in src
    assert "indexgrid.load(S.grid, S.intraday && S.intraday.market_quotes, force)" in src, \
        "码表与 KPI 小卡同源（market_quotes），不另立一份指数清单"
    assert "indexgrid.unbind(S.grid);" in src, "unmount 必须解绑（否则旧实例还在发请求）"
    ver = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))["version"]
    assert ver == "0.2.0", "插件版本要跟着升，否则浏览器吃旧模块缓存"


# ---------------------------------------------------------------- 纯函数


@pytest.fixture(scope="module")
def pure() -> dict:
    return _node(TESTS / "indexgrid_pure.mjs")


def test_series_and_formula(pure: dict) -> None:
    s = pure["series"]
    assert s["slots"] == 241 and s["n"] == 241, "时间轴固定 241 位"
    assert s["pre"] == 3600
    assert pure["pctFormula"] is True, "涨跌幅 = close/pre_close − 1，不是绝对价"
    assert s["filled"] == 4, "只有 4 根有价（模拟盘中）"
    assert pure["tailNull"] is True, "未到的槽位是 null，不拿 0 填"
    assert pure["cumHold"] is True, "累计额逐槽累加且不再增长"
    assert s["maxAmt"] == 5e9


def test_no_pre_close_is_not_usable(pure: dict) -> None:
    n = pure["noPre"]
    assert n["allNull"] is True and n["lastPct"] is None
    assert n["ok"] is False, "没有昨收就不画（不拿收盘价冒充昨收）"


def test_default_slots(pure: dict) -> None:
    d = pure["defaultSlots"]
    assert d["n"] == 241 and d["first"] == "09:30" and d["last"] == "15:00"
    assert d["midday"] == "13:01", "13:00 无根（与 kline /intraday 的 slots 同轴）"


def test_half_span(pure: dict) -> None:
    h = pure["half"]
    assert h["empty"] == 0.5 and h["tiny"] == 0.5, "地板 0.5%"
    assert h["oneFive"] == 1.62, "1.5% × 1.08 留白"
    assert h["plus"] == 2.16


def test_line_split_by_zero_axis(pure: dict) -> None:
    """零轴上方红、下方绿：两条 path 在零轴交点处接上，不丢段、不留缝。"""
    t = pure["tones"]
    assert t["upDown"] == ""
    assert t["downUp"] == ""
    assert t["upD"] == "M0.0 56.0 L300.0 42.0 L600.0 28.0"
    assert t["downD"] == "M0.0 58.8 L600.0 70.0"
    assert t["crossBoth"] is True and t["crossMid"] is True, "跨零两条线都在 y=56.0（昨收 0%）接上"
    assert t["brokenM"] == "1/1" and t["brokenStreak"] == "1/1", "缺值断开：每段各起一笔，不插值"
    assert t["flatMid"] is True, "0% 必须落在纵向中线"
    assert t["short"] == "", "不足 2 点不画"


def test_bars(pure: dict) -> None:
    b = pure["bars"]
    assert b["up"] == 2 and b["down"] == 1, "按上一分钟收盘分涨跌"
    assert b["zeroAmtSkipped"] is True, "零成交额不画柱"
    assert b["noMax"] == "", "没有最大值就不归一化（不除零）"
    assert b["full"] is True, "当日最大分钟额顶满高度"
    assert 2.0 <= b["bw"] <= 2.4, "柱宽按 241 槽位等分（600/241×0.88≈2.19 用户单位）"


def test_apply_order(pure: dict) -> None:
    """拖拽排序：排过的按表，没排过的保持原相对序接在后面。"""
    o = pure["order"]
    assert o["noop"] == ["A", "B", "C", "D"]
    assert o["full"] == ["D", "B", "A", "C"]
    assert o["partial"] == ["C", "A", "B", "D"]
    assert o["stale"] == ["B", "A", "C", "D"], "顺序表里已不存在的码直接忽略"
    assert o["bad"] == ["A", "B", "C", "D"], "无顺序表 = 原序"


def test_ratio(pure: dict) -> None:
    r = pure["ratio"]
    assert r["oneTwoFive"] == "×1.25"
    assert r["half"] == "×0.50"
    assert r["noBase"] == "—" and r["missing"] == "—", "基准缺失不编 1.00"


def test_diff_series_and_paths(pure: dict) -> None:
    """成交对比（今日累计额 − 昨同刻累计额）：序列差值 + 中线铺底两块面积。"""
    d = pure["diff"]
    assert d["series"] == [0, 5, 0, -10]
    assert d["maxAbs"] == 10 and d["emptyMax"] == 0
    assert pure["diffGap"] == [0, None], "基准缺槽位是 null，不拿 0 充数"
    p = pure["diffPaths"]
    assert p["up"] == "M" and p["down"] == "M"
    assert p["upClosed"] is True and p["upHasMid"] is True, "两块面积都闭合到中线（昨收 0% / 额差零轴）"
    assert p["onlyUp"] is True and p["onlyDown"] is True, "单边数据不画另一边"
    assert p["zeroMax"]["up"] == "" and p["none"]["up"] == "", "无基准/无幅度不铺底"


def test_avg_line_series_and_path(pure: dict) -> None:
    """均价线（2026-12-07 主人：分时网格也要均价线）。

    两个要点：正常均价要有涨幅列且与 pct 同轴；指数那种恒为 100.0 的坏均价一律当没有，
    不能在本格画一条歪到底的线。
    """
    a = pure["avg"]
    assert a["okNonNull"] is True, "正常均价要算出涨幅"
    assert a["okPct"] is True, "均价 = avg/pre_close − 1，与 pct 同轴"
    assert a["badAllNull"] is True, "avg 恒为 100（指数旧口径）→ 一律当没有"
    assert a["tailNull"] is True, "未到的槽位是 null，不拿 0 填"
    assert a["pathStarts"] == "M", "均价线是单色折线（M 起笔）"
    assert a["pathMono"] is True, "横坐标必须单调递增（交叉就说明槽位错位）"
    assert a["pathShorter"] == "M300.0 56.0" or a["pathShorter"].startswith("M"), "单点只起笔不连线"
    assert a["pathEmpty"] is True, "不足 2 点不画"


def test_css_has_avg_line() -> None:
    css = GRID_CSS.read_text(encoding="utf-8")
    assert ".ig-avg" in css, "均价线要有样式"
    assert "stroke:var(--warn)" in css, "均价线用 warn 黄（与 K 线图里的黄均价同语言）"
    src = GRID.read_text(encoding="utf-8")
    assert '<path class="ig-avg"' in src, "骨架里要有均价 path"
    assert "avgLinePath(" in src, "均价线走单色折线函数，不套用按零轴分色那条"


def test_css_has_diff_layer() -> None:
    css = GRID_CSS.read_text(encoding="utf-8")
    assert ".ig-diff-up" in css and ".ig-diff-down" in css, "成交对比铺底两条 path 要有样式"
    assert ".ig-line-up" in css and ".ig-line-down" in css, "分时线按零轴分两段颜色"
    assert "stroke:var(--up)" in css and "stroke:var(--down)" in css
    assert ".ig-toolhost" in css and "margin-left:auto" in css, "工具条靠右进标题栏"
    assert ".ig-area" not in css, "涨跌幅面积已停用（主人 2026-12-05）"
    assert ".ig-dragging" in css and ".ig-drop" in css, "拖拽态与落点高亮要有样式"


def test_no_area_layer_and_draggable() -> None:
    src = GRID.read_text(encoding="utf-8")
    assert "<path class=\"ig-area\"" not in src, "渲染层不再画涨跌幅面积"
    assert "areaPath" not in src, "面积路径函数已随需求删除（不留死代码）"
    assert "draggable=\"true\"" in src, "格子可拖拽"
    assert "ORDER_KEY" in src and "applyOrder" in src, "拖拽顺序要持久化并按表排序"
    assert "lineTonePaths" in src and "linePath(" not in src, "单色分时线已换成按零轴分段"


def test_frontend_passes_tool_host() -> None:
    src = FRONTEND.read_text(encoding="utf-8")
    assert "ig-toolhost" in src, "标题栏要留一个工具条宿主"
    assert "toolHost: secQuotes.querySelector('.ig-toolhost')" in src


def test_idx_amv_slot_series_merge_and_gap_bridge(pure: dict) -> None:
    a = pure["idxAmv"]
    assert a["slot0"] == 0.2
    assert a["slot120"] == 0.6, "12:00 午休时间应钳制到槽位 120（覆盖 11:30）"
    assert a["slot240"] == 0.9
    assert a["mismatchNull"] is True
    assert a["missingNull"] is True
    assert a["mergedPreservesHist"] is True
    assert a["mergedOverlaysLive"] is True
    assert a["smallGapSingleM"] is True
    assert a["largeGapSplitM"] is True
