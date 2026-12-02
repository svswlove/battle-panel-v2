# -*- coding: utf-8 -*-
"""review/mdchart.py · 复盘 MD 里「显式标记的宽表」→ 内联 SVG 图（文档视图显示层）

工单 20261122-2235（主人：“宽表人读不懂，只能核数”）。口径按工单写死，不扩展：

标记（写在表格上面一行，纯 HTML 注释，纯 MD 阅读器里不可见 → 表格照原样显示）
    <!-- rvchart line -->
    <!-- rvchart scatter x=pct y=d1 -->
    <!-- rvchart scatter x=pct y=d1 label=板块 quad=NW:价跌·钱在进,SW:价跌·钱在走 -->
    <!-- rvchart scatter x=pct y=d1 color=格 -->（按「格」列分组着色并出图例；不写就不启用）

两种图，没有第三种
    line     时点序列折线：首列 = 序列名；其余每列表头必须是时点（14:15 / 11-20 / 2026-11-20）。
             横轴按列顺序（左→右即时间先后），纵轴 = 单元格数值（%），**必画零轴虚线**。
    scatter  四象限散点：x= / y= 指定列表头（必须是表头名，不按列序号猜）；
             标签列默认找「板块」→「名称」→「标的」→「指数」，都没有则要求写 label=；
             必画零点十字；quad= 可选，给四个象限起名（NE/NW/SE/SW，缺哪个就哪个不写）；
             color= 可选（表头名），按该列分组着色 + 出图例。

保守降级（工单第 4 条：有任何一处解析不确定就回落成表）
    标记写法不认识 / 表头列名找不到 / 单元格不是数 / 标记下面没有表 / 行格数与表头不符
    → 整块**原样保留为表格**，只在原标记位置留一句不可见注释说明原因。
    不猜表型、不补数、不画半张图。

数据来源
    只读紧跟标记的那张 MD 表，就地转 SVG 字符串；不取外部数、不落 PNG/SVG 文件、
    不写盘、不连网。本模块是纯函数：str -> str。

显示层边界
    只作用于 8810 复盘卡「文档」视图（render.md_to_body_html 调用）；纸面/六格/
    review_chart 链路不经过本模块。表格本体留在 MD 里，图只是渲染时的替身。
"""

from __future__ import annotations

import html as _html
import math
import re

__all__ = ["apply", "KIND_LINE", "KIND_SCATTER"]

KIND_LINE = "line"
KIND_SCATTER = "scatter"

# 标记行：<!-- rvchart ... -->（整行，允许前后空白）
_MARK_RE = re.compile(r"^[ \t]*<!--[ \t]*rvchart(?P<rest>[^\n]*?)[ \t]*-->[ \t]*$")
# 时点表头（只认这三种写法，别的一律当"非时点列"）
_TIME_RE = re.compile(r"^(?:\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}-\d{1,2}|\d{4}-\d{1,2}-\d{1,2})$")
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_SEP_RE = re.compile(r"^:?-{2,}:?$")

# 散点标签列的默认候选（按顺序取第一个存在的；都没有且没写 label= → 回落成表）
LABEL_HEADERS = ("板块", "名称", "标的", "指数")

# 折线/散点配色：按序列（或分组）在表里的先后顺序取色，不按名字猜。
# **刻意不用红绿**（2026-11-22 主人验收）：A 股红涨绿跌，用红色画一条全程下跌的线观感是反的；
# “被拉/被碎”靠零轴上下与线宽表达，不靠色相。蓝 / 橙 / 紫 / 青 / 灰 / 黄 / 藕 / 石板。
SERIES_COLORS = ("#4da3ff", "#f0a63a", "#a880ff", "#35c4d0", "#9aa7b8",
                 "#d8c04a", "#d08bd0", "#5b7fa6")
GROUP_COLORS = SERIES_COLORS
DOT_COLOR = "#4da3ff"          # 散点不分组的默认色（同上，不用红绿）

_QUAD_KEYS = ("NW", "NE", "SW", "SE")


# =====================================================================
# 一、单元格 / 数值解析
# =====================================================================
def _cells(line):
    """'| a | b |' → ['a', 'b']；保留中间空单元格，支持 \\| 转义。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [p.replace("\\|", "|").strip() for p in re.split(r"(?<!\\)\|", s)]


def _num(cell):
    """单元格 → float；不是数就返回 None（不猜、不补 0）。

    吃这几种写法：+0.37 / -5.56 / 0.45 / -1.74% / **+2.19pp** / −1.23（U+2212）
    带 % 或 pp 只是单位后缀，剥掉；千分位逗号也剥。
    """
    if not cell:
        return None
    s = cell.replace("**", "").replace("`", "").strip()
    if not s:
        return None
    s = (s.replace("\u2212", "-").replace("\uff0d", "-").replace("\u2013", "-")
          .replace("\uff0b", "+"))
    s = re.sub(r"\s+", "", s).replace(",", "")
    for suf in ("pp", "PP", "%", "\uff05"):
        if s.endswith(suf):
            s = s[: -len(suf)]
            break
    return float(s) if _NUM_RE.match(s) else None


def _label(cell):
    """标签文本：去粗体/行内代码标记；空或只有占位符 → 视为不可用。"""
    s = (cell or "").replace("**", "").replace("`", "").strip()
    if not s or s in ("—", "-", "–", "无"):
        return ""
    return s


def _norm_header(h):
    return (h or "").replace("**", "").replace("`", "").strip()


def _find_col(header, name):
    """按表头名找列（忽略粗体/行内代码；同名取第一列）；找不到返回 None。"""
    want = _norm_header(name)
    for i, h in enumerate(header):
        if _norm_header(h) == want:
            return i
    return None


# =====================================================================
# 二、标记与参数
# =====================================================================
def _params(text):
    """'x=pct y=d1 quad=NW:甲,SW:乙' → dict；写法不合法返回 None。"""
    out = {}
    for tok in (text or "").split():
        if "=" not in tok:
            return None
        k, _, v = tok.partition("=")
        k, v = k.strip().lower(), v.strip()
        if not k or not v or k in out:
            return None
        out[k] = v
    return out


def _parse_quad(spec):
    """'NW:价跌·钱在进,SW:...' → {'NW': '价跌·钱在进', ...}；不写 → {}；写错 → None。"""
    if not spec:
        return {}
    out = {}
    for seg in spec.split(","):
        seg = seg.strip()
        if not seg:
            return None
        k, sep, v = seg.partition(":") if ":" in seg else seg.partition("\uff1a")
        k, v = k.strip().upper(), v.strip()
        if not sep or k not in _QUAD_KEYS or not v or k in out:
            return None
        out[k] = v
    return out


# =====================================================================
# 三、表格抽取
# =====================================================================
def _read_table(lines, start):
    """从 start 行起读一张 pipe 表 → (header, rows, next_index)；不是表 → (None, None, start)。"""
    j = start
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j >= len(lines) or not lines[j].strip().startswith("|"):
        return None, None, start
    head = _cells(lines[j])
    if j + 1 >= len(lines):
        return None, None, start
    sep = _cells(lines[j + 1])
    if len(sep) != len(head) or not all(_SEP_RE.match(c) for c in sep):
        return None, None, start
    rows = []
    k = j + 2
    while k < len(lines) and lines[k].strip().startswith("|"):
        cells = _cells(lines[k])
        if len(cells) != len(head):
            return None, None, start
        rows.append(cells)
        k += 1
    return head, rows, k


# =====================================================================
# 四、两种图的规格校验
# =====================================================================
def _spec_line(header, rows, params):
    """折线规格 → (times, series) 或 (None, 原因)。"""
    if params:
        return None, "折线标记不带参数"
    tcols = [i for i, h in enumerate(header) if _TIME_RE.match(_norm_header(h))]
    others = [i for i in range(len(header)) if i not in tcols]
    if len(others) != 1:
        return None, "折线表要恰好一个序列名列（时点列以外只剩一列）"
    if len(tcols) < 2:
        return None, "折线表至少要两个时点列"
    series = []
    for r in rows:
        name = _label(r[others[0]])
        if not name:
            return None, "有序列名为空"
        vals = []
        for c in tcols:
            v = _num(r[c])
            if v is None:
                return None, "序列「%s」的「%s」列不是数：%s" % (
                    name, _norm_header(header[c]), r[c])
            vals.append(v)
        series.append((name, vals))
    if not series:
        return None, "表里没有数据行"
    return ([_norm_header(header[c]) for c in tcols], series), None


def _spec_scatter(header, rows, params):
    """散点规格 → (points, xname, yname, quads, color_name) 或 (None, 原因)。

    points 每项 = (标签, x, y, 分组名或 None)；分组只在写了 color= 时才取。
    """
    if set(params) - {"x", "y", "label", "quad", "color"}:
        return None, "散点标记有未知参数"
    xi, yi = _find_col(header, params.get("x")), _find_col(header, params.get("y"))
    if not params.get("x") or not params.get("y"):
        return None, "散点标记必须写 x= 和 y="
    if xi is None:
        return None, "找不到列「%s」" % params["x"]
    if yi is None:
        return None, "找不到列「%s」" % params["y"]
    if xi == yi:
        return None, "x 和 y 指到同一列"
    li = None
    if params.get("label"):
        li = _find_col(header, params["label"])
        if li is None:
            return None, "找不到标签列「%s」" % params["label"]
    else:
        for cand in LABEL_HEADERS:
            li = _find_col(header, cand)
            if li is not None:
                break
        if li is None:
            rest = [i for i in range(len(header)) if i not in (xi, yi)]
            if len(rest) != 1:
                return None, "找不到标签列（可在标记里写 label=板块）"
            li = rest[0]
    quads = _parse_quad(params.get("quad"))
    if quads is None:
        return None, "quad 写法不对（形如 NW:价跌·钱在进,SW:价跌·钱在走）"
    ci = None
    if params.get("color"):
        ci = _find_col(header, params["color"])
        if ci is None:
            return None, "找不到分组列「%s」" % params["color"]
        if ci in (xi, yi, li):
            return None, "color 列不能与 x / y / 标签列相同"
    pts = []
    for r in rows:
        name = _label(r[li])
        if not name:
            return None, "有板块名为空"
        x, y = _num(r[xi]), _num(r[yi])
        if x is None or y is None:
            return None, "「%s」的 %s / %s 不是数" % (name, params["x"], params["y"])
        grp = None
        if ci is not None:
            grp = _label(r[ci])
            if not grp:
                return None, "「%s」的分组列为空" % name
        pts.append((name, x, y, grp))
    if not pts:
        return None, "表里没有数据行"
    return ((pts, _norm_header(header[xi]), _norm_header(header[yi]), quads,
             _norm_header(header[ci]) if ci is not None else None), None)


# =====================================================================
# 五、坐标与刻度
# =====================================================================
def _ticks(lo, hi, n=5):
    if hi <= lo:
        hi = lo + 1.0
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), 10 * mag)
    out, v = [], math.floor(lo / step) * step
    while v <= hi + step * 1e-6 and len(out) < 40:
        out.append(round(v, 10))
        v += step
    return out


def _fmt(v):
    s = ("%.2f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _range(vals, pad=0.08):
    """值域 → (lo, hi)，**强制含 0**（零轴/零十字必须有地方画）。"""
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    if hi - lo < 1e-9:
        lo, hi = -1.0, 1.0
    d = (hi - lo) * pad
    return lo - d, hi + d


# =====================================================================
# 六、画图（内联 SVG，纯字符串，不落文件）
# =====================================================================
def _svg_line(times, series):
    W, H = 920, 400
    left, right, top, bot = 58, 148, 28, 38
    x0, x1, y0, y1 = left, W - right, top, H - bot
    lo, hi = _range([v for _, vs in series for v in vs])
    n = len(times)

    def X(i):
        return x0 + (x1 - x0) * i / float(n - 1) if n > 1 else (x0 + x1) / 2.0

    def Y(v):
        return y1 - (v - lo) / (hi - lo) * (y1 - y0)

    p = ['<svg viewBox="0 0 %d %d" role="img" aria-label="时点序列折线" '
         'style="display:block;width:100%%;height:auto" '
         'xmlns="http://www.w3.org/2000/svg">' % (W, H)]
    for t in _ticks(lo, hi):
        y = Y(t)
        if y < y0 - 0.5 or y > y1 + 0.5:
            continue
        p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
                 'stroke-opacity="0.10"/>' % (x0, y, x1, y))
        p.append('<text x="%.1f" y="%.1f" text-anchor="end" font-size="10" fill="currentColor" '
                 'fill-opacity="0.62">%s</text>' % (x0 - 8, y + 3.5, _html.escape(_fmt(t))))
    # 零轴（工单第 1 条：不是装饰，是这张图的全部信息）
    if lo < 0 < hi:
        yz = Y(0)
        p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
                 'stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>'
                 % (x0, yz, x1, yz))
    p.append('<text x="%.1f" y="%.1f" font-size="10" fill="currentColor" fill-opacity="0.62">'
             '涨跌幅 %%（零轴虚线）</text>' % (x0, y0 - 12))
    for i, t in enumerate(times):
        p.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="10" '
                 'fill="currentColor" fill-opacity="0.7">%s</text>'
                 % (X(i), y1 + 17, _html.escape(t)))
        p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
                 'stroke-opacity="0.10"/>' % (X(i), y0, X(i), y1))
    for si, (name, vals) in enumerate(series):
        c = SERIES_COLORS[si % len(SERIES_COLORS)]
        pts = " ".join("%.1f,%.1f" % (X(i), Y(v)) for i, v in enumerate(vals))
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="1.9" '
                 'stroke-linejoin="round" stroke-linecap="round"/>' % (pts, c))
        for i, v in enumerate(vals):
            p.append('<circle cx="%.1f" cy="%.1f" r="2.7" fill="%s"/>' % (X(i), Y(v), c))
    # 图例（序列名与颜色都由表给出：名字取首列，颜色按表内顺序）
    step = 20 if len(series) * 20 <= (y1 - y0) else max(13, (y1 - y0) // max(1, len(series)))
    for si, (name, _vals) in enumerate(series):
        ly = y0 + 12 + si * step
        c = SERIES_COLORS[si % len(SERIES_COLORS)]
        p.append('<rect x="%d" y="%.1f" width="10" height="10" rx="2" fill="%s"/>'
                 % (W - right + 12, ly - 8, c))
        p.append('<text x="%d" y="%.1f" font-size="11" fill="currentColor" '
                 'fill-opacity="0.85">%s</text>'
                 % (W - right + 28, ly + 0.5, _html.escape(name)))
    p.append("</svg>")
    return "".join(p)


def _svg_scatter(points, xname, yname, quads, color_name=None):
    """散点 → (svg, legend_html)。points 每项 = (标签, x, y, 分组或 None)。

    几何与本版首版逐像素一致（W/H/left/top 不动，主人已复核过坐标）；只多两件事：
    · color_name 给定时按该列分组着色 + 出图例（不写就不启用，全点同色）；
    · 标签避让改成 _place_labels（躲已放标签，也躲其它点）。
    """
    W, H = 820, 520
    left, right, top, bot = 58, 24, 30, 44
    x0, x1, y0, y1 = left, W - right, top, H - bot
    xlo, xhi = _range([p[1] for p in points])
    ylo, yhi = _range([p[2] for p in points])

    def X(v):
        return x0 + (v - xlo) / (xhi - xlo) * (x1 - x0)

    def Y(v):
        return y1 - (v - ylo) / (yhi - ylo) * (y1 - y0)

    groups = []
    for pt in points:
        g = pt[3] if color_name else None
        if g is not None and g not in groups:
            groups.append(g)
    gcolor = {g: GROUP_COLORS[i % len(GROUP_COLORS)] for i, g in enumerate(groups)}

    p = ['<svg viewBox="0 0 %d %d" role="img" aria-label="四象限散点" '
         'style="display:block;width:100%%;height:auto" '
         'xmlns="http://www.w3.org/2000/svg">' % (W, H)]
    for t in _ticks(xlo, xhi):
        if x0 - 0.5 <= X(t) <= x1 + 0.5:
            p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
                     'stroke-opacity="0.10"/>' % (X(t), y0, X(t), y1))
            p.append('<text x="%.1f" y="%.1f" text-anchor="middle" font-size="10" '
                     'fill="currentColor" fill-opacity="0.62">%s</text>'
                     % (X(t), y1 + 18, _html.escape(_fmt(t))))
    for t in _ticks(ylo, yhi):
        if y0 - 0.5 <= Y(t) <= y1 + 0.5:
            p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
                     'stroke-opacity="0.10"/>' % (x0, Y(t), x1, Y(t)))
            p.append('<text x="%.1f" y="%.1f" text-anchor="end" font-size="10" fill="currentColor" '
                     'fill-opacity="0.62">%s</text>' % (x0 - 8, Y(t) + 3.5, _html.escape(_fmt(t))))
    # 零点十字（工单：必须画）
    p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
             'stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>'
             % (X(0), y0, X(0), y1))
    p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="currentColor" '
             'stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>'
             % (x0, Y(0), x1, Y(0)))
    p.append('<text x="%.1f" y="%.1f" text-anchor="end" font-size="10" fill="currentColor" '
             'fill-opacity="0.62">%s →</text>' % (x1, H - 8, _html.escape(xname + "（%）")))
    p.append('<text x="8" y="%.1f" font-size="10" fill="currentColor" fill-opacity="0.62">'
             '↑ %s</text>' % (y0 - 10, _html.escape(yname + "（pp）")))
    anchors = {"NW": (x0 + 10, y0 + 14, "start"), "NE": (x1 - 10, y0 + 14, "end"),
               "SW": (x0 + 10, y1 - 10, "start"), "SE": (x1 - 10, y1 - 10, "end")}
    for k, name in quads.items():
        ax, ay, anchor = anchors[k]
        p.append('<text x="%.1f" y="%.1f" text-anchor="%s" font-size="11" fill="currentColor" '
                 'fill-opacity="0.45">%s</text>' % (ax, ay, anchor, _html.escape(name)))
    placed = _place_labels([(X(pt[1]), Y(pt[2]), pt[0]) for pt in points],
                           x_lo=x0, x_hi=x1, y_lo=y0, y_hi=y1)
    for idx, pt in enumerate(points):
        name, x, y = pt[0], pt[1], pt[2]
        g = pt[3] if color_name else None
        c = gcolor[g] if g is not None else DOT_COLOR
        cx, cy = X(x), Y(y)
        p.append('<circle cx="%.1f" cy="%.1f" r="4.2" fill="%s" fill-opacity="0.9" '
                 'stroke="currentColor" stroke-opacity="0.35"/>' % (cx, cy, c))
        tx, ty, anchor = placed[idx]
        p.append('<text x="%.1f" y="%.1f" text-anchor="%s" font-size="10" fill="currentColor" '
                 'fill-opacity="0.92">%s</text>' % (tx, ty, anchor, _html.escape(name)))
    p.append("</svg>")
    legend = _legend_html(groups, [gcolor[g] for g in groups]) if groups else ""
    return "".join(p), legend


def _text_w(s, font=10):
    """粗估文本宽度：CJK / 全角按 1em，其余按 0.56em。只用于避让判重，不需要精确。"""
    return sum(1.0 if ord(ch) > 0x2E80 else 0.56 for ch in s) * font


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place_labels(items, x_lo, x_hi, y_lo, y_hi, font=10, pad=3):
    """[(cx, cy, name)] → [(tx, ty, anchor)]，贪心避让（主人 2026-11-22 验收第 3 条）。

    每个标签依次试「右 / 左 × 上下多档偏移」，第一份既不压已放标签、也不压其它点、
    也不出图框的位置胜出；全都撞上就继续向下多推几档，宁可靠边也不叠字。
    """
    placed = []
    dots = [(cx - 6, cy - 6, cx + 6, cy + 6) for cx, cy, _ in items]
    out = []
    step = font + 12
    for i, (cx, cy, name) in enumerate(items):
        w = _text_w(name, font)
        cands = []
        # 先近后远：同一个偏移量先右后左交替，保证标签贴着自己的点（不因“右侧排满”被推到 25px 外）
        for dy in (-0.25, 0.55, -1.15, 1.45, -2.05, 2.35):
            for side in (1, -1):
                cands.append((cx + side * 8, cy + dy * step, "start" if side > 0 else "end"))
        pick = None
        for tx, ty, anchor in cands:
            bx = tx if anchor == "start" else tx - w
            box = (bx - pad, ty - font, bx + w + pad, ty + 3)
            if box[0] < x_lo or box[2] > x_hi or box[1] < y_lo or box[3] > y_hi:
                continue
            if any(_hit(box, b) for b in placed):
                continue
            if any(_hit(box, d) for j, d in enumerate(dots) if j != i):
                continue
            pick = (tx, ty, anchor, box)
            break
        if pick is None:                      # 兜底：向右下方逐档下推，直到不撞标签
            for k in range(1, 13):
                tx, ty, anchor = cx + 8, cy - 0.25 * step + k * step, "start"
                if ty > y_hi:
                    break
                box = (tx - pad, ty - font, tx + w + pad, ty + 3)
                if not any(_hit(box, b) for b in placed):
                    pick = (tx, ty, anchor, box)
                    break
        if pick is None:
            tx, ty, anchor = cx + 8, cy - 0.25 * step, "start"
            pick = (tx, ty, anchor, (tx - pad, ty - font, tx + w + pad, ty + 3))
        placed.append(pick[3])
        out.append(pick[:3])
    return out


def _legend_html(groups, colors):
    """分组图例（HTML，不占 SVG 坐标；不用红绿）。"""
    chips = "".join(
        '<span style="display:inline-flex;align-items:center;gap:5px">'
        '<i style="width:9px;height:9px;border-radius:2px;background:%s;display:inline-block"></i>%s</span>'
        % (c, _html.escape(g)) for g, c in zip(groups, colors))
    return ('<div class="rv-fig-legend" style="display:flex;flex-wrap:wrap;gap:14px;'
            'margin:8px 2px 0;font-size:11px;opacity:.85">%s</div>' % chips)


# =====================================================================
# 七、主入口
# =====================================================================
def _wrap(kind, svg, legend=""):
    """包一层 `.rv-chart`：文档视图套现成图表外框；纸面没有这套样式，靠内联 margin 呼吸。

    SVG 自带 `style="width:100%;height:auto"`：纸面没有 `.rv-chart svg` 规则时也能满宽，
    否则会退回 SVG 默认的 300×150。
    """
    return ('<div class="rv-chart" data-rvchart="%s" style="margin:16px 0">%s%s</div>'
            % (kind, svg, legend))


def _build_block(lines, idx, rest):
    """一行标记 → ('fig', html, next_index) / ('keep', None, reason)。

    'keep' 表示这块回落成表：调用方原地保留标记并继续正常渲染表格。
    """
    rest = (rest or "").strip()
    if rest.startswith(":"):
        rest = rest[1:].strip()
    if not rest:
        return "keep", None, "标记没写图类型"
    kind, _, ptext = rest.partition(" ")
    kind = kind.strip().lower()
    params = _params(ptext)
    if params is None:
        return "keep", None, "标记参数写法不对"
    if kind not in (KIND_LINE, KIND_SCATTER):
        return "keep", None, "不认识的图类型「%s」（只支持 line / scatter）" % kind
    header, rows, nxt = _read_table(lines, idx + 1)
    if header is None:
        return "keep", None, "标记下面没有紧跟一张表"
    if kind == KIND_LINE:
        spec, err = _spec_line(header, rows, params)
        if err:
            return "keep", None, err
        times, series = spec
        return "fig", _wrap(KIND_LINE, _svg_line(times, series)), nxt
    spec, err = _spec_scatter(header, rows, params)
    if err:
        return "keep", None, err
    pts, xname, yname, quads, color_name = spec
    svg, legend = _svg_scatter(pts, xname, yname, quads, color_name)
    return "fig", _wrap(KIND_SCATTER, svg, legend), nxt


def apply(md_text):
    """Markdown 文本 → 同一份文本，但把「标记 + 紧跟的表格」换成内联 SVG 图。

    纯函数；不改动未标记的内容；任何一块出问题都只影响自己那块（回落成表）。
    """
    if not md_text or "rvchart" not in md_text:
        return md_text
    lines = md_text.split("\n")
    out, i, n = [], 0, len(lines)
    while i < n:
        m = _MARK_RE.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        verdict, fig, extra = _build_block(lines, i, m.group("rest"))
        if verdict == "fig":
            out.extend([fig, ""])
            i = extra
            continue
        # 回落：原标记换成一句不可见注释（说明为什么没出图），表格继续按普通表格渲染
        out.append("<!-- rvchart 未出图：%s（已回落成表） -->" % str(extra).replace("--", "—"))
        i += 1
    return "\n".join(out)
