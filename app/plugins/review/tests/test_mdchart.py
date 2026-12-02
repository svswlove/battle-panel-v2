# -*- coding: utf-8 -*-
"""mdchart 单测：显式标记的宽表 → 内联 SVG（工单 20261122-2235）。

口径断言（对应工单验收）：
1. 11-20 复盘的两处真表能出图（5 序列 × 7 时点折线 / 16 行四象限散点）；
2. 折线必画零轴；散点必画零点十字；序列名与颜色来自表；
3. 数值三种写法都吃（+0.37 / -5.56 / 0.45），带 % / pp 后缀也吃；
4. 列只按表头名匹配，多余列（`格`）被忽略而不是错位；
5. 保守降级：列名写错 / 标记写错 / 单元格不是数 → 整块回落成表，不抛错、不画半张图；
6. 未标记的表一律不动；走完整 render 管线（文档视图）同样成立。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.plugins.review import mdchart  # noqa: E402

WS = Path(__file__).resolve().parents[6]
REAL_MD = WS / "夏天-activity" / "每日复盘" / "日复盘 2026-11-20.md"

LINE_BLOCK = """<!-- rvchart line -->
| 指数 | 14:15 | 14:20 | 15:00 |
|---|---:|---:|---:|
| 上证50 | -1.74 | -1.39 | 0.45 |
| 创业板 | -2.48 | -2.32 | -3.54 |
"""

SCATTER_BLOCK = """<!-- rvchart scatter x=pct y=d1 quad=NW:价跌·钱在进,SW:价跌·钱在走 -->
| 格 | 板块 | pct | d1 | d5 | 残差 |
|---|---|---:|---:|---:|---:|
| 持续吸金 | 白色家电 | -5.56 | 0.028 | 0.168 | 4.38 |
| 冷门背离 | 银行 | 0.22 | 0.247 | 0.561 | 2.84 |
| 共振流出 | 半导体 | -6.85 | -0.234 | 0.408 | 1.25 |
"""


def _real_block(md_text, kind):
    """从真复盘里截一段「标记 + 表格」用于断言（找不到就跳过）。"""
    lines = md_text.split("\n")
    for i, ln in enumerate(lines):
        if "rvchart" in ln and kind in ln:
            j = i + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            k = j
            while k < len(lines) and lines[k].strip().startswith("|"):
                k += 1
            return "\n".join(lines[i:k]), k - i - 1
    return None, 0


# ---------------------------------------------------------------- 数值解析
@pytest.mark.parametrize("cell,want", [
    ("+0.37", 0.37), ("-5.56", -5.56), ("0.45", 0.45),
    ("-1.74%", -1.74), ("**+2.19pp**", 2.19), ("\u22121.23", -1.23),
    ("1,234", 1234.0), (" 0.028 ", 0.028),
])
def test_num_variants(cell, want):
    assert mdchart._num(cell) == pytest.approx(want)


@pytest.mark.parametrize("cell", ["", "—", "多", "0.0911（5日均 0.066）", "n/a"])
def test_num_rejects(cell):
    assert mdchart._num(cell) is None


# ---------------------------------------------------------------- 折线
def test_line_renders_with_zero_axis():
    out = mdchart.apply(LINE_BLOCK)
    assert 'data-rvchart="line"' in out
    assert out.count("<polyline") == 2
    assert "stroke-dasharray" in out            # 零轴虚线（工单第 1 条）
    assert "上证50" in out and "创业板" in out   # 序列名来自表
    assert "| 指数 |" not in out                 # 表格已被图替代
    assert "<table" not in out


def test_line_real_1120_seven_points():
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    block, _n = _real_block(REAL_MD.read_text(encoding="utf-8"), "line")
    if not block:
        pytest.skip("11-20 未写 line 标记")
    out = mdchart.apply(block)
    assert 'data-rvchart="line"' in out
    assert out.count("<polyline") == 5
    assert out.count("<circle") == 35          # 5 序列 × 7 时点
    assert "14:50" in out


def test_line_rejects_non_time_column():
    """带「变化」列（不是时点）→ 回落成表，不硬画。"""
    md = ("<!-- rvchart line -->\n"
          "| 指数 | 14:15 | 15:00 | 变化 |\n|---|---:|---:|---:|\n"
          "| 上证50 | -1.74 | 0.45 | 2.19 |\n")
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "| 指数 | 14:15 | 15:00 | 变化 |" in out
    assert "未出图" in out


# ---------------------------------------------------------------- 散点
def test_scatter_extra_column_ignored():
    out = mdchart.apply(SCATTER_BLOCK)
    assert 'data-rvchart="scatter"' in out
    assert out.count("<circle") == 3
    assert "价跌·钱在进" in out
    assert "白色家电" in out


def test_scatter_real_1120_16_rows():
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    block, _n = _real_block(REAL_MD.read_text(encoding="utf-8"), "scatter")
    if not block:
        pytest.skip("11-20 未写 scatter 标记")
    out = mdchart.apply(block)
    assert out.count("<circle") == 16
    assert "半导体" in out and "银行" in out


def test_scatter_wrong_column_name_falls_back():
    """标记写错列名 → 原表照旧显示，不出图（降级证据 1）。"""
    md = SCATTER_BLOCK.replace("x=pct", "x=pctx")
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "| 格 | 板块 | pct | d1 | d5 | 残差 |" in out
    assert "找不到列「pctx」" in out


def test_scatter_bad_cell_falls_back():
    md = SCATTER_BLOCK.replace("| 银行 | 0.22 |", "| 银行 | — |")
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "| 银行 | — |" in out


# ---------------------------------------------------------------- 显示质量（2026-11-22 主人验收）
def _hsv_sat_hue(hexs):
    r, g, b = (int(hexs[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    sat = 0.0 if mx == 0 else d / mx
    if d == 0:
        return sat, 0.0
    if mx == r:
        h = (60 * ((g - b) / d)) % 360
    elif mx == g:
        h = 60 * ((b - r) / d) + 120
    else:
        h = 60 * ((r - g) / d) + 240
    return sat, h


def test_palette_has_no_red_no_green():
    """验收第 1 条：红涨绿跌的市场里，线图不能用红绿两色。"""
    for c in mdchart.SERIES_COLORS + (mdchart.DOT_COLOR, mdchart.GROUP_COLORS[0]):
        sat, hue = _hsv_sat_hue(c)
        if sat < 0.25:      # 灰类不管色相
            continue
        assert not (hue < 16 or hue > 344), "%s 偏红（hue=%.0f）" % (c, hue)
        assert not (76 < hue < 166), "%s 偏绿（hue=%.0f）" % (c, hue)


def test_scatter_color_group_legend():
    """验收第 2 条：color=格 按分组着色并出图例；不写就全点同色。"""
    plain = mdchart.apply(SCATTER_BLOCK)
    assert "rv-fig-legend" not in plain
    md = SCATTER_BLOCK.replace("x=pct y=d1", "x=pct y=d1 color=格")
    out = mdchart.apply(md)
    assert "rv-fig-legend" in out
    for g in ("持续吸金", "冷门背离", "共振流出"):
        assert g in out
    fills = set(re.findall(r'<circle[^>]*fill="(#[0-9a-f]{6})"', out))
    assert len(fills) == 3, fills


def test_scatter_missing_color_column_falls_back():
    md = SCATTER_BLOCK.replace("x=pct y=d1", "x=pct y=d1 color=行业")
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "找不到分组列「行业」" in out
    assert "| 格 | 板块 |" in out


POINT_LABEL_RE = re.compile(
    r'<text x="([\d.]+)" y="([\d.]+)" text-anchor="(start|end)" font-size="10" '
    r'fill="currentColor" fill-opacity="0.92">([^<]*)</text>')


def _label_boxes(svg):
    out = []
    for x, y, anchor, name in POINT_LABEL_RE.findall(svg):
        x, y = float(x), float(y)
        w = mdchart._text_w(name, 10)
        bx = x if anchor == "start" else x - w
        out.append((bx, y - 10, bx + w, y + 3, name))
    return out


def _overlaps(boxes):
    bad = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i], boxes[j]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                bad.append((a[4], b[4]))
    return bad


def test_scatter_labels_do_not_overlap():
    """验收第 3 条：标签不叠字（回放主人点名的「自动化设备 / 通用设备」那一对）。"""
    items = [(165.3, 309.1, "自动化设备"), (206.5, 317.1, "通用设备"),
             (150.0, 300.0, "消费电子"), (120.0, 260.0, "通信服务")]
    placed = mdchart._place_labels(items, x_lo=58, x_hi=796, y_lo=30, y_hi=476)
    boxes = []
    for (cx, cy, name), (tx, ty, anchor) in zip(items, placed):
        w = mdchart._text_w(name, 10)
        bx = tx if anchor == "start" else tx - w
        boxes.append((bx, ty - 10, bx + w, ty + 3, name))
    assert _overlaps(boxes) == []


def test_scatter_real_labels_do_not_overlap():
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    block, _n = _real_block(REAL_MD.read_text(encoding="utf-8"), "scatter")
    if not block:
        pytest.skip("11-20 未写 scatter 标记")
    out = mdchart.apply(block)
    boxes = _label_boxes(out)
    assert len(boxes) == 16
    assert _overlaps(boxes) == []


# ---------------------------------------------------------------- 标记本身写错
def test_unknown_kind_falls_back():
    md = LINE_BLOCK.replace("rvchart line", "rvchart brick")
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "| 指数 |" in out


def test_marker_without_table_falls_back():
    md = "<!-- rvchart line -->\n这里没有表。\n"
    out = mdchart.apply(md)
    assert "<svg" not in out
    assert "这里没有表。" in out


def test_unmarked_table_untouched():
    md = "| a | b |\n|---|---:|\n| 1 | 2 |\n"
    assert mdchart.apply(md) == md


def test_marker_invisible_to_plain_markdown():
    """纯 Markdown 阅读器口径：标记是 HTML 注释，表格照原样显示、不吞内容、不报错。"""
    import markdown  # noqa: PLC0415

    html = markdown.markdown(LINE_BLOCK, extensions=["tables"])
    assert "<table>" in html
    assert "上证50" in html
    # 标记会作为 HTML 注记留在源码里（浏览器不渲染），行内没有任何可见文字
    assert "<!-- rvchart line -->" in html


def test_no_marker_fast_path():
    md = "# 标题\n\n正文\n"
    assert mdchart.apply(md) == md


# ---------------------------------------------------------------- 整条渲染链
def test_render_pipeline_doc_view():
    """文档视图的真实链路：render.md_to_body_html 出两个图、其余表照旧。"""
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    from app.plugins.review import render  # noqa: PLC0415

    md = REAL_MD.read_text(encoding="utf-8")
    if "rvchart" not in md:
        pytest.skip("11-20 未写标记")
    _title, _date, html = render.md_to_body_html(md, md_dir=str(REAL_MD.parent))
    assert html.count('data-rvchart="line"') == 1
    assert html.count('data-rvchart="scatter"') == 1
    # 未标记的表仍在（11-20 有多张），且没有因为出图把它们带走
    assert html.count("<table") >= 5


# ---------------------------------------------------------------- 两个视图同图（补丁：纸面也要有图）
def _figure_sig(html):
    """图上所有点与线段的几何签名（坐标/填充/半径），用于比对两个视图是否逐点一致。"""
    out = []
    for m in re.finditer(r'<(circle|polyline)\b([^>]*)>', html):
        attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', m.group(2)))
        out.append((m.group(1), attrs.get("cx"), attrs.get("cy"),
                    attrs.get("points"), attrs.get("fill"), attrs.get("r")))
    return out


def test_paper_view_has_same_charts_as_doc():
    """纸面与文档两个视图：同一张表的图逐点一致，且不留标记注释。"""
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    from app.plugins.review import paper, render  # noqa: PLC0415

    md = REAL_MD.read_text(encoding="utf-8")
    if "rvchart" not in md:
        pytest.skip("11-20 未写标记")
    _t, _d, doc = render.md_to_body_html(md, md_dir=str(REAL_MD.parent))
    _t, _m, body, _f = paper._paper_pipeline(md, str(REAL_MD.parent))

    assert doc.count("<svg") == 2 and body.count("<svg") == 2
    assert "<!-- rvchart" not in doc and "<!-- rvchart" not in body   # 标记不残留
    assert doc.count("<table") == body.count("<table") == 6     # 其他表不受影响
    a, b = _figure_sig(doc), _figure_sig(body)
    assert len(a) == 56                                       # 5×7 点线 + 16 点
    assert a == b                                             # 逐点一致


def test_paper_view_degraded_keeps_table():
    """纸面写错标记也要回落成表，不是白屏也不是报错。"""
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    from app.plugins.review import paper  # noqa: PLC0415

    md = REAL_MD.read_text(encoding="utf-8").replace("x=pct y=d1", "x=pctx y=d1")
    _t, _m, body, _f = paper._paper_pipeline(md, str(REAL_MD.parent))
    assert body.count('data-rvchart="scatter"') == 0
    assert "白色家电" in body and "table-wrapper" in body
    assert "找不到列「pctx」" in body


def test_render_pipeline_degraded_keeps_table():
    """降级证据 2：列名写错 + 走完整渲染链 → 不抛错、表格还在、没有图。"""
    if not REAL_MD.exists():
        pytest.skip("缺 11-20 复盘")
    from app.plugins.review import render  # noqa: PLC0415

    md = REAL_MD.read_text(encoding="utf-8").replace("x=pct y=d1", "x=pctx y=d1")
    _title, _date, html = render.md_to_body_html(md, md_dir=str(REAL_MD.parent))
    assert html.count('data-rvchart="scatter"') == 0
    assert "白色家电" in html          # 原表还在
    assert "md-table-wrap" in html
