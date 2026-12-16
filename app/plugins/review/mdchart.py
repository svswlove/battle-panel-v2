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
_TRANS_SIGN = str.maketrans("\u2212\uff0d\u2013\uff0b,", "---+ ")
LABEL_HEADERS = ("板块", "名称", "标的", "指数")
SERIES_COLORS = ("#4da3ff", "#f0a63a", "#a880ff", "#35c4d0", "#9aa7b8", "#d8c04a", "#d08bd0", "#5b7fa6")
GROUP_COLORS, DOT_COLOR, _QUAD_KEYS = SERIES_COLORS, "#4da3ff", ("NW", "NE", "SW", "SE")

_norm_header = lambda h: (h or "").replace("**", "").replace("`", "").strip()
_label = lambda cell: "" if (not (s := _norm_header(cell)) or s in ("—", "-", "–", "无")) else s
_find_col = lambda header, name: next((i for i, h in enumerate(header) if _norm_header(h) == _norm_header(name)), None)
_text_w = lambda s, font=10: sum(1.0 if ord(ch) > 0x2E80 else 0.56 for ch in s) * font
_fmt = lambda v: "0" if (s := f"{v:.2f}".rstrip("0").rstrip(".")) in ("-0", "") else s
_cells = lambda line: [p.replace("\\|", "|").strip() for p in re.split(r"(?<!\\)\|", line.strip().removeprefix("|").removesuffix("|"))]
_svg_line_el = lambda x1, y1, x2, y2, op="0.10", ex="": f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="currentColor" stroke-opacity="{op}"{ex}/>'
_svg_text = lambda x, y, txt, sz=10, op="0.62", anc=None: f'<text x="{x:.1f}" y="{y:.1f}"{f" text-anchor=\"{anc}\"" if anc else ""} font-size="{sz}" fill="currentColor" fill-opacity="{op}">{_html.escape(txt)}</text>'


def _num(cell):
    s = re.sub(r"\s+", "", _norm_header(cell).translate(_TRANS_SIGN)).replace(" ", "")
    s = re.sub(r"(?:pp|PP|[%\uff05])$", "", s)
    return float(s) if _NUM_RE.match(s) else None


def _parse_kv(items, sep_fn, key_fn, valid=None):
    out = {}
    for item in items:
        k, sep, v = sep_fn(item)
        k, v = key_fn(k.strip()), v.strip()
        if not item or not sep or not k or not v or k in out or (valid and k not in valid):
            return None
        out[k] = v
    return out


def _read_table(lines, start):
    j = next((k for k in range(start, len(lines)) if lines[k].strip()), len(lines))
    if j + 1 >= len(lines) or not lines[j].strip().startswith("|"):
        return None, None, start
    head, sep = _cells(lines[j]), _cells(lines[j + 1])
    if len(sep) != len(head) or not all(_SEP_RE.match(c) for c in sep):
        return None, None, start
    rows, k = [], j + 2
    while k < len(lines) and lines[k].strip().startswith("|"):
        if len(cells := _cells(lines[k])) != len(head):
            return None, None, start
        rows.append(cells)
        k += 1
    return head, rows, k


def _spec_line(header, rows, params):
    if params:
        return None, "折线标记不带参数"
    tcols = [i for i, h in enumerate(header) if _TIME_RE.match(_norm_header(h))]
    others = [i for i in range(len(header)) if i not in tcols]
    if len(others) != 1 or len(tcols) < 2:
        return None, ("折线表要恰好一个序列名列（时点列以外只剩一列）" if len(others) != 1 else "折线表至少要两个时点列")
    series = []
    for r in rows:
        if not (name := _label(r[others[0]])):
            return None, "有序列名为空"
        vals = []
        for c in tcols:
            if (v := _num(r[c])) is None:
                return None, f"序列「{name}」的「{_norm_header(header[c])}」列不是数：{r[c]}"
            vals.append(v)
        series.append((name, vals))
    return (([_norm_header(header[c]) for c in tcols], series), None) if series else (None, "表里没有数据行")


def _spec_scatter(header, rows, params):
    if set(params) - {"x", "y", "label", "quad", "color"}:
        return None, "散点标记有未知参数"
    if not params.get("x") or not params.get("y"):
        return None, "散点标记必须写 x= 和 y="
    xi, yi = _find_col(header, params["x"]), _find_col(header, params["y"])
    if xi is None or yi is None:
        return None, f"找不到列「{params['x'] if xi is None else params['y']}」"
    if xi == yi:
        return None, "x 和 y 指到同一列"
    if params.get("label"):
        if (li := _find_col(header, params["label"])) is None:
            return None, f"找不到标签列「{params['label']}」"
    else:
        li = next((idx for c in LABEL_HEADERS if (idx := _find_col(header, c)) is not None), None)
        if li is None:
            rest = [i for i in range(len(header)) if i not in (xi, yi)]
            if len(rest) != 1:
                return None, "找不到标签列（可在标记里写 label=板块）"
            li = rest[0]
    quads = _parse_kv([s.strip() for s in params["quad"].split(",")],
                      lambda s: s.partition(":") if ":" in s else s.partition("\uff1a"), str.upper, _QUAD_KEYS) if params.get("quad") else {}
    if quads is None:
        return None, "quad 写法不对（形如 NW:价跌·钱在进,SW:价跌·钱在走）"
    ci = _find_col(header, params["color"]) if params.get("color") else None
    if params.get("color") and (ci is None or ci in (xi, yi, li)):
        return None, (f"找不到分组列「{params['color']}」" if ci is None else "color 列不能与 x / y / 标签列相同")
    pts = []
    for r in rows:
        if not (name := _label(r[li])):
            return None, "有板块名为空"
        if (x := _num(r[xi])) is None or (y := _num(r[yi])) is None:
            return None, f"「{name}」的 {params['x']} / {params['y']} 不是数"
        grp = _label(r[ci]) if ci is not None else None
        if ci is not None and not grp:
            return None, f"「{name}」的分组列为空"
        pts.append((name, x, y, grp))
    return ((pts, _norm_header(header[xi]), _norm_header(header[yi]), quads,
             _norm_header(header[ci]) if ci is not None else None), None) if pts else (None, "表里没有数据行")


def _ticks(lo, hi, n=5):
    hi = lo + 1.0 if hi <= lo else hi
    raw = (hi - lo) / n
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    step = next((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), 10 * mag)
    out, v = [], math.floor(lo / step) * step
    while v <= hi + step * 1e-6 and len(out) < 40:
        out.append(round(v, 10))
        v += step
    return out


def _range(vals, pad=0.08):
    lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
    lo, hi = (-1.0, 1.0) if hi - lo < 1e-9 else (lo, hi)
    d = (hi - lo) * pad
    return lo - d, hi + d


def _svg_line(times, series):
    W, H, x0, x1, y0, y1 = 920, 400, 58, 772, 28, 362
    lo, hi, n = *_range([v for _, vs in series for v in vs]), len(times)
    X = lambda i: x0 + (x1 - x0) * i / float(n - 1) if n > 1 else (x0 + x1) / 2.0
    Y = lambda v: y1 - (v - lo) / (hi - lo) * (y1 - y0)
    p = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="时点序列折线" style="display:block;width:100%;height:auto" xmlns="http://www.w3.org/2000/svg">']
    for t in _ticks(lo, hi):
        if y0 - 0.5 <= (y := Y(t)) <= y1 + 0.5:
            p.extend([_svg_line_el(x0, y, x1, y), _svg_text(x0 - 8, y + 3.5, _fmt(t), anc="end")])
    if lo < 0 < hi:
        p.append(_svg_line_el(x0, Y(0), x1, Y(0), "0.55", ' stroke-width="1.2" stroke-dasharray="5 3"'))
    p.append(_svg_text(x0, y0 - 12, "涨跌幅 %（零轴虚线）"))
    for i, t in enumerate(times):
        p.extend([_svg_text(X(i), y1 + 17, t, op="0.7", anc="middle"), _svg_line_el(X(i), y0, X(i), y1)])
    step = 20 if len(series) * 20 <= (y1 - y0) else max(13, (y1 - y0) // max(1, len(series)))
    for si, (name, vals) in enumerate(series):
        c, ly = SERIES_COLORS[si % len(SERIES_COLORS)], y0 + 12 + si * step
        p.append(f'<polyline points="{" ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))}" fill="none" stroke="{c}" stroke-width="1.9" stroke-linejoin="round" stroke-linecap="round"/>')
        p.extend(f'<circle cx="{X(i):.1f}" cy="{Y(v):.1f}" r="2.7" fill="{c}"/>' for i, v in enumerate(vals))
        p.extend([f'<rect x="{x1 + 12}" y="{ly - 8:.1f}" width="10" height="10" rx="2" fill="{c}"/>', _svg_text(x1 + 28, ly + 0.5, name, 11, "0.85")])
    return "".join(p) + "</svg>"


def _svg_scatter(points, xname, yname, quads, color_name=None):
    W, H, x0, x1, y0, y1 = 820, 520, 58, 796, 30, 476
    xlo, xhi = _range([pt[1] for pt in points])
    ylo, yhi = _range([pt[2] for pt in points])
    X, Y = (lambda v: x0 + (v - xlo) / (xhi - xlo) * (x1 - x0)), (lambda v: y1 - (v - ylo) / (yhi - ylo) * (y1 - y0))
    groups = list(dict.fromkeys(pt[3] for pt in points if color_name and pt[3] is not None))
    gcolor = {g: GROUP_COLORS[i % len(GROUP_COLORS)] for i, g in enumerate(groups)}
    p = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="四象限散点" style="display:block;width:100%;height:auto" xmlns="http://www.w3.org/2000/svg">']
    for t in _ticks(xlo, xhi):
        if x0 - 0.5 <= (xt := X(t)) <= x1 + 0.5:
            p.extend([_svg_line_el(xt, y0, xt, y1), _svg_text(xt, y1 + 18, _fmt(t), anc="middle")])
    for t in _ticks(ylo, yhi):
        if y0 - 0.5 <= (yt := Y(t)) <= y1 + 0.5:
            p.extend([_svg_line_el(x0, yt, x1, yt), _svg_text(x0 - 8, yt + 3.5, _fmt(t), anc="end")])
    dash = ' stroke-width="1.2" stroke-dasharray="5 3"'
    p.extend([_svg_line_el(X(0), y0, X(0), y1, "0.55", dash), _svg_line_el(x0, Y(0), x1, Y(0), "0.55", dash),
              _svg_text(x1, H - 8, f"{xname}（%） →", anc="end"), _svg_text(8, y0 - 10, f"↑ {yname}（pp）")])
    anchors = {"NW": (x0 + 10, y0 + 14, "start"), "NE": (x1 - 10, y0 + 14, "end"),
               "SW": (x0 + 10, y1 - 10, "start"), "SE": (x1 - 10, y1 - 10, "end")}
    for k, name in quads.items():
        p.append(_svg_text(*anchors[k][:2], name, 11, "0.45", anchors[k][2]))
    placed = _place_labels([(X(pt[1]), Y(pt[2]), pt[0]) for pt in points], x0, x1, y0, y1)
    for idx, pt in enumerate(points):
        c = gcolor[pt[3]] if (color_name and pt[3] is not None) else DOT_COLOR
        tx, ty, anc = placed[idx]
        p.extend([f'<circle cx="{X(pt[1]):.1f}" cy="{Y(pt[2]):.1f}" r="4.2" fill="{c}" fill-opacity="0.9" stroke="currentColor" stroke-opacity="0.35"/>',
                  _svg_text(tx, ty, pt[0], op="0.92", anc=anc)])
    legend = (f'<div class="rv-fig-legend" style="display:flex;flex-wrap:wrap;gap:14px;margin:8px 2px 0;font-size:11px;opacity:.85">'
              + "".join(f'<span style="display:inline-flex;align-items:center;gap:5px"><i style="width:9px;height:9px;border-radius:2px;background:{gcolor[g]};display:inline-block"></i>{_html.escape(g)}</span>' for g in groups)
              + "</div>") if groups else ""
    return "".join(p) + "</svg>", legend


def _place_labels(items, x_lo, x_hi, y_lo, y_hi, font=10, pad=3):
    hit = lambda a, b: a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
    placed, out, step = [], [], font + 12
    dots = [(cx - 6, cy - 6, cx + 6, cy + 6) for cx, cy, _ in items]
    for i, (cx, cy, name) in enumerate(items):
        w = _text_w(name, font)
        mkbox = lambda tx, ty, anc: ((tx if anc == "start" else tx - w) - pad, ty - font, (tx if anc == "start" else tx - w) + w + pad, ty + 3)
        cands = [(cx + s * 8, cy + dy * step, "start" if s > 0 else "end") for dy in (-0.25, 0.55, -1.15, 1.45, -2.05, 2.35) for s in (1, -1)]
        pick = next(((tx, ty, anc, box) for tx, ty, anc in cands
                     if x_lo <= (box := mkbox(tx, ty, anc))[0] and box[2] <= x_hi and y_lo <= box[1] and box[3] <= y_hi
                     and not any(hit(box, b) for b in placed) and not any(hit(box, d) for j, d in enumerate(dots) if j != i)), None)
        if pick is None:
            pick = next(((cx + 8, ty, "start", box) for k in range(1, 13)
                         if (ty := cy - 0.25 * step + k * step) <= y_hi and not any(hit((box := mkbox(cx + 8, ty, "start")), b) for b in placed)),
                        (cx + 8, cy - 0.25 * step, "start", mkbox(cx + 8, cy - 0.25 * step, "start")))
        placed.append(pick[3])
        out.append(pick[:3])
    return out


def _build_block(lines, idx, rest):
    if not (rest := (rest or "").strip().removeprefix(":").strip()):
        return "keep", None, "标记没写图类型"
    kind, _, ptext = rest.partition(" ")
    kind = kind.strip().lower()
    if (params := _parse_kv(ptext.split(), lambda s: s.partition("="), str.lower)) is None:
        return "keep", None, "标记参数写法不对"
    if kind not in (KIND_LINE, KIND_SCATTER):
        return "keep", None, f"不认识的图类型「{kind}」（只支持 line / scatter）"
    header, rows, nxt = _read_table(lines, idx + 1)
    if header is None:
        return "keep", None, "标记下面没有紧跟一张表"
    spec, err = (_spec_line if kind == KIND_LINE else _spec_scatter)(header, rows, params)
    if err:
        return "keep", None, err
    body = _svg_line(*spec) if kind == KIND_LINE else "".join(_svg_scatter(*spec))
    return "fig", f'<div class="rv-chart" data-rvchart="{kind}" style="margin:16px 0">{body}</div>', nxt


def apply(md_text):
    if not md_text or "rvchart" not in md_text:
        return md_text
    lines, out, i = md_text.split("\n"), [], 0
    while i < len(lines):
        if m := _MARK_RE.match(lines[i]):
            verdict, fig, extra = _build_block(lines, i, m.group("rest"))
            out.extend([fig, ""] if verdict == "fig" else [f"<!-- rvchart 未出图：{str(extra).replace('--', '—')}（已回落成表） -->"])
            i = extra if verdict == "fig" else i + 1
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)
