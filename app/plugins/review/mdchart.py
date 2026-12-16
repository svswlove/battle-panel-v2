# -*- coding: utf-8 -*-
"""review/mdchart.py · 复盘 MD 显式标记宽表 → 内联 SVG（line / scatter，纯函数）。"""
from __future__ import annotations

import html as _html
import math
import re

__all__ = ["apply", "KIND_LINE", "KIND_SCATTER"]
KIND_LINE, KIND_SCATTER = "line", "scatter"

_MARK_RE = re.compile(r"^[ \t]*<!--[ \t]*rvchart(?P<rest>[^\n]*?)[ \t]*-->[ \t]*$")
_TIME_RE = re.compile(r"^(?:\d{1,2}:\d{2}(?::\d{2})?|\d{1,2}-\d{1,2}|\d{4}-\d{1,2}-\d{1,2})$")
_NUM_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_SEP_RE = re.compile(r"^:?-{2,}:?$")

LABEL_HEADERS = ("板块", "名称", "标的", "指数")
SERIES_COLORS = ("#4da3ff", "#f0a63a", "#a880ff", "#35c4d0", "#9aa7b8", "#d8c04a", "#d08bd0", "#5b7fa6")
GROUP_COLORS = SERIES_COLORS
DOT_COLOR = "#4da3ff"
_QUAD_KEYS = ("NW", "NE", "SW", "SE")


def _cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [p.replace("\\|", "|").strip() for p in re.split(r"(?<!\\)\|", s)]


def _num(cell):
    if not cell:
        return None
    s = cell.replace("**", "").replace("`", "").strip()
    if not s:
        return None
    for a, b in (("\u2212", "-"), ("\uff0d", "-"), ("\u2013", "-"), ("\uff0b", "+")):
        s = s.replace(a, b)
    s = re.sub(r"\s+", "", s).replace(",", "")
    for suf in ("pp", "PP", "%", "\uff05"):
        if s.endswith(suf):
            s = s[:-len(suf)]
            break
    return float(s) if _NUM_RE.match(s) else None


def _norm_header(h):
    return (h or "").replace("**", "").replace("`", "").strip()


def _label(cell):
    s = _norm_header(cell)
    return "" if (not s or s in ("—", "-", "–", "无")) else s


def _find_col(header, name):
    want = _norm_header(name)
    return next((i for i, h in enumerate(header) if _norm_header(h) == want), None)


def _params(text):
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


def _read_table(lines, start):
    j = start
    while j < len(lines) and not lines[j].strip():
        j += 1
    if j + 1 >= len(lines) or not lines[j].strip().startswith("|"):
        return None, None, start
    head, sep = _cells(lines[j]), _cells(lines[j + 1])
    if len(sep) != len(head) or not all(_SEP_RE.match(c) for c in sep):
        return None, None, start
    rows, k = [], j + 2
    while k < len(lines) and lines[k].strip().startswith("|"):
        cells = _cells(lines[k])
        if len(cells) != len(head):
            return None, None, start
        rows.append(cells)
        k += 1
    return head, rows, k


def _spec_line(header, rows, params):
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
                return None, f"序列「{name}」的「{_norm_header(header[c])}」列不是数：{r[c]}"
            vals.append(v)
        series.append((name, vals))
    if not series:
        return None, "表里没有数据行"
    return ([_norm_header(header[c]) for c in tcols], series), None


def _spec_scatter(header, rows, params):
    if set(params) - {"x", "y", "label", "quad", "color"}:
        return None, "散点标记有未知参数"
    if not params.get("x") or not params.get("y"):
        return None, "散点标记必须写 x= 和 y="
    xi, yi = _find_col(header, params["x"]), _find_col(header, params["y"])
    if xi is None:
        return None, f"找不到列「{params['x']}」"
    if yi is None:
        return None, f"找不到列「{params['y']}」"
    if xi == yi:
        return None, "x 和 y 指到同一列"
    if params.get("label"):
        li = _find_col(header, params["label"])
        if li is None:
            return None, f"找不到标签列「{params['label']}」"
    else:
        li = next((idx for c in LABEL_HEADERS if (idx := _find_col(header, c)) is not None), None)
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
            return None, f"找不到分组列「{params['color']}」"
        if ci in (xi, yi, li):
            return None, "color 列不能与 x / y / 标签列相同"
    pts = []
    for r in rows:
        name = _label(r[li])
        if not name:
            return None, "有板块名为空"
        x, y = _num(r[xi]), _num(r[yi])
        if x is None or y is None:
            return None, f"「{name}」的 {params['x']} / {params['y']} 不是数"
        grp = _label(r[ci]) if ci is not None else None
        if ci is not None and not grp:
            return None, f"「{name}」的分组列为空"
        pts.append((name, x, y, grp))
    if not pts:
        return None, "表里没有数据行"
    return (pts, _norm_header(header[xi]), _norm_header(header[yi]), quads,
            _norm_header(header[ci]) if ci is not None else None), None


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
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _range(vals, pad=0.08):
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    if hi - lo < 1e-9:
        lo, hi = -1.0, 1.0
    d = (hi - lo) * pad
    return lo - d, hi + d


def _svg_line(times, series):
    W, H, left, right, top, bot = 920, 400, 58, 148, 28, 38
    x0, x1, y0, y1 = left, W - right, top, H - bot
    lo, hi = _range([v for _, vs in series for v in vs])
    n = len(times)
    X = lambda i: x0 + (x1 - x0) * i / float(n - 1) if n > 1 else (x0 + x1) / 2.0
    Y = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)

    p = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="时点序列折线" style="display:block;width:100%;height:auto" xmlns="http://www.w3.org/2000/svg">']
    for t in _ticks(lo, hi):
        y = Y(t)
        if y0 - 0.5 <= y <= y1 + 0.5:
            p.append(f'<line x1="{x0:.1f}" y1="{y:.1f}" x2="{x1:.1f}" y2="{y:.1f}" stroke="currentColor" stroke-opacity="0.10"/>')
            p.append(f'<text x="{x0 - 8:.1f}" y="{y + 3.5:.1f}" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.62">{_html.escape(_fmt(t))}</text>')
    if lo < 0 < hi:
        yz = Y(0)
        p.append(f'<line x1="{x0:.1f}" y1="{yz:.1f}" x2="{x1:.1f}" y2="{yz:.1f}" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>')
    p.append(f'<text x="{x0:.1f}" y="{y0 - 12:.1f}" font-size="10" fill="currentColor" fill-opacity="0.62">涨跌幅 %（零轴虚线）</text>')
    for i, t in enumerate(times):
        xi = X(i)
        p.append(f'<text x="{xi:.1f}" y="{y1 + 17:.1f}" text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.7">{_html.escape(t)}</text>')
        p.append(f'<line x1="{xi:.1f}" y1="{y0:.1f}" x2="{xi:.1f}" y2="{y1:.1f}" stroke="currentColor" stroke-opacity="0.10"/>')
    for si, (_name, vals) in enumerate(series):
        c = SERIES_COLORS[si % len(SERIES_COLORS)]
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        p.append(f'<polyline points="{pts}" fill="none" stroke="{c}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>')
        p.extend(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="2.7" fill="{c}"/>' for i, v in enumerate(vals))
    step = 20 if len(series) * 20 <= (y1 - y0) else max(13, (y1 - y0) // max(1, len(series)))
    for si, (name, _) in enumerate(series):
        ly, c = y0 + 12 + si * step, SERIES_COLORS[si % len(SERIES_COLORS)]
        p.append(f'<rect x="{W - right + 12}" y="{ly - 8:.1f}" width="10" height="10" rx="2" fill="{c}"/>')
        p.append(f'<text x="{W - right + 28}" y="{ly + 0.5:.1f}" font-size="11" fill="currentColor" fill-opacity="0.85">{_html.escape(name)}</text>')
    p.append("</svg>")
    return "".join(p)


def _svg_scatter(points, xname, yname, quads, color_name=None):
    W, H, left, right, top, bot = 820, 520, 58, 24, 30, 44
    x0, x1, y0, y1 = left, W - right, top, H - bot
    xlo, xhi = _range([pt[1] for pt in points])
    ylo, yhi = _range([pt[2] for pt in points])
    X = lambda v: x0 + (v - xlo) / (xhi - xlo) * (x1 - x0)
    Y = lambda v: y1 - (v - ylo) / (yhi - ylo) * (y1 - y0)

    groups = list(dict.fromkeys(pt[3] for pt in points if color_name and pt[3] is not None))
    gcolor = {g: GROUP_COLORS[i % len(GROUP_COLORS)] for i, g in enumerate(groups)}

    p = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="四象限散点" style="display:block;width:100%;height:auto" xmlns="http://www.w3.org/2000/svg">']
    for t in _ticks(xlo, xhi):
        xt = X(t)
        if x0 - 0.5 <= xt <= x1 + 0.5:
            p.append(f'<line x1="{xt:.1f}" y1="{y0:.1f}" x2="{xt:.1f}" y2="{y1:.1f}" stroke="currentColor" stroke-opacity="0.10"/>')
            p.append(f'<text x="{xt:.1f}" y="{y1 + 18:.1f}" text-anchor="middle" font-size="10" fill="currentColor" fill-opacity="0.62">{_html.escape(_fmt(t))}</text>')
    for t in _ticks(ylo, yhi):
        yt = Y(t)
        if y0 - 0.5 <= yt <= y1 + 0.5:
            p.append(f'<line x1="{x0:.1f}" y1="{yt:.1f}" x2="{x1:.1f}" y2="{yt:.1f}" stroke="currentColor" stroke-opacity="0.10"/>')
            p.append(f'<text x="{x0 - 8:.1f}" y="{yt + 3.5:.1f}" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.62">{_html.escape(_fmt(t))}</text>')
    p.append(f'<line x1="{X(0):.1f}" y1="{y0:.1f}" x2="{X(0):.1f}" y2="{y1:.1f}" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>')
    p.append(f'<line x1="{x0:.1f}" y1="{Y(0):.1f}" x2="{x1:.1f}" y2="{Y(0):.1f}" stroke="currentColor" stroke-opacity="0.55" stroke-width="1.2" stroke-dasharray="5 3"/>')
    p.append(f'<text x="{x1:.1f}" y="{H - 8:.1f}" text-anchor="end" font-size="10" fill="currentColor" fill-opacity="0.62">{_html.escape(xname + "（%）")} →</text>')
    p.append(f'<text x="8" y="{y0 - 10:.1f}" font-size="10" fill="currentColor" fill-opacity="0.62">↑ {_html.escape(yname + "（pp）")}</text>')
    anchors = {"NW": (x0 + 10, y0 + 14, "start"), "NE": (x1 - 10, y0 + 14, "end"),
               "SW": (x0 + 10, y1 - 10, "start"), "SE": (x1 - 10, y1 - 10, "end")}
    for k, name in quads.items():
        ax, ay, anchor = anchors[k]
        p.append(f'<text x="{ax:.1f}" y="{ay:.1f}" text-anchor="{anchor}" font-size="11" fill="currentColor" fill-opacity="0.45">{_html.escape(name)}</text>')
    placed = _place_labels([(X(pt[1]), Y(pt[2]), pt[0]) for pt in points], x0, x1, y0, y1)
    for idx, pt in enumerate(points):
        c = gcolor[pt[3]] if (color_name and pt[3] is not None) else DOT_COLOR
        tx, ty, anchor = placed[idx]
        p.append(f'<circle cx="{X(pt[1]):.1f}" cy="{Y(pt[2]):.1f}" r="4.2" fill="{c}" fill-opacity="0.9" stroke="currentColor" stroke-opacity="0.35"/>')
        p.append(f'<text x="{tx:.1f}" y="{ty:.1f}" text-anchor="{anchor}" font-size="10" fill="currentColor" fill-opacity="0.92">{_html.escape(pt[0])}</text>')
    p.append("</svg>")
    return "".join(p), (_legend_html(groups, [gcolor[g] for g in groups]) if groups else "")


def _text_w(s, font=10):
    return sum(1.0 if ord(ch) > 0x2E80 else 0.56 for ch in s) * font


def _hit(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _place_labels(items, x_lo, x_hi, y_lo, y_hi, font=10, pad=3):
    placed, out, step = [], [], font + 12
    dots = [(cx - 6, cy - 6, cx + 6, cy + 6) for cx, cy, _ in items]
    for i, (cx, cy, name) in enumerate(items):
        w = _text_w(name, font)
        cands = [(cx + side * 8, cy + dy * step, "start" if side > 0 else "end")
                 for dy in (-0.25, 0.55, -1.15, 1.45, -2.05, 2.35) for side in (1, -1)]
        pick = None
        for tx, ty, anchor in cands:
            bx = tx if anchor == "start" else tx - w
            box = (bx - pad, ty - font, bx + w + pad, ty + 3)
            if box[0] < x_lo or box[2] > x_hi or box[1] < y_lo or box[3] > y_hi:
                continue
            if any(_hit(box, b) for b in placed) or any(_hit(box, d) for j, d in enumerate(dots) if j != i):
                continue
            pick = (tx, ty, anchor, box)
            break
        if pick is None:
            for k in range(1, 13):
                tx, ty = cx + 8, cy - 0.25 * step + k * step
                if ty > y_hi:
                    break
                box = (tx - pad, ty - font, tx + w + pad, ty + 3)
                if not any(_hit(box, b) for b in placed):
                    pick = (tx, ty, "start", box)
                    break
        if pick is None:
            tx, ty = cx + 8, cy - 0.25 * step
            pick = (tx, ty, "start", (tx - pad, ty - font, tx + w + pad, ty + 3))
        placed.append(pick[3])
        out.append(pick[:3])
    return out


def _legend_html(groups, colors):
    chips = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:5px"><i style="width:9px;height:9px;border-radius:2px;background:{c};display:inline-block"></i>{_html.escape(g)}</span>'
        for g, c in zip(groups, colors)
    )
    return f'<div class="rv-fig-legend" style="display:flex;flex-wrap:wrap;gap:14px;margin:8px 2px 0;font-size:11px;opacity:.85">{chips}</div>'


def _wrap(kind, svg, legend=""):
    return f'<div class="rv-chart" data-rvchart="{kind}" style="margin:16px 0">{svg}{legend}</div>'


def _build_block(lines, idx, rest):
    rest = (rest or "").strip()
    if rest.startswith(":"):
        rest = rest[1:].strip()
    if not rest:
        return "keep", None, "标记没写图类型"
    kind, _, ptext = rest.partition(" ")
    kind, params = kind.strip().lower(), _params(ptext)
    if params is None:
        return "keep", None, "标记参数写法不对"
    if kind not in (KIND_LINE, KIND_SCATTER):
        return "keep", None, f"不认识的图类型「{kind}」（只支持 line / scatter）"
    header, rows, nxt = _read_table(lines, idx + 1)
    if header is None:
        return "keep", None, "标记下面没有紧跟一张表"
    if kind == KIND_LINE:
        spec, err = _spec_line(header, rows, params)
        return ("keep", None, err) if err else ("fig", _wrap(KIND_LINE, _svg_line(*spec)), nxt)
    spec, err = _spec_scatter(header, rows, params)
    if err:
        return "keep", None, err
    svg, legend = _svg_scatter(*spec)
    return "fig", _wrap(KIND_SCATTER, svg, legend), nxt


def apply(md_text):
    if not md_text or "rvchart" not in md_text:
        return md_text
    lines, out, i, n = md_text.split("\n"), [], 0, 0
    n = len(lines)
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
        else:
            out.append(f"<!-- rvchart 未出图：{str(extra).replace('--', '—')}（已回落成表） -->")
            i += 1
    return "\n".join(out)
