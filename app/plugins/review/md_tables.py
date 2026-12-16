# -*- coding: utf-8 -*-
"""review md2html 子模块：节装饰、表格列增强、图表与语义分块（零写盘）。"""
import re
from html import escape as esc, unescape as unesc

strip_tags = lambda s: unesc(re.sub(r"<[^>]+>", "", s or ""))

_TONES = (
    ("三问", "q3"), ("情景", "scenario"), ("应对", "scenario"),
    ("温度", "temp"), ("AMV", "temp"), ("基准与操作", "temp"),
    ("消息", "news"), ("主线预警", "sector"), ("板块", "sector"), ("复板块", "sector"),
    ("情绪", "mood"), ("选股", "pick"), ("冷门潜伏", "pool"), ("池内", "pool"), ("买点", "pool"),
    ("持仓", "hold"), ("纪律", "hold"), ("五日线", "signal"), ("信号", "signal"),
    ("盯盘", "watch"), ("明日", "watch"),
    ("自查", "check"), ("收尾", "check"), ("缺口", "check"), ("存疑", "check"),
)
_MAJOR_TONES = ("q3", "temp", "sector", "mood", "hold", "scenario")
_SEC_NUM = re.compile(r'^\s*([〇零一二三四五六七八九十\d]{1,3})\s*[、\.．]\s*(.+)$')
_SEC_NOTE = re.compile(r'[（(]([^）)]*)[）)]\s*$')
_PCT_KEYS = ("涨跌", "当日", "3日", "5日", "距锚", "涨幅", "跌幅")
_NUM_KEYS = ("家数", "收盘", "成交额", "得分", "量", "成本", "价格", "股数", "板")

_SEMANTIC_BLOCKS = (("🎯", "takeaway"), ("🚨", "alert"), ("📌", "keycard"),
                    ("⚠", "warning"), ("💡", "highlight"), ("📊", "highlight"))
_DEFAULT_QUOTE_CLASS = "quote"
_CONCLUSION_CLASSES = ("takeaway", "keycard", "alert")
_MARK_CLASS = dict(_SEMANTIC_BLOCKS)
_MARK_LINE = re.compile(r"\n[ \t]*(?=(?:%s))" % "|".join(re.escape(m) for m, _ in _SEMANTIC_BLOCKS))
_TAG_TOKEN = re.compile(r"<(/?)([a-zA-Z][\w-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>")
_VOID_TAGS = frozenset(("br", "img", "hr", "input", "meta", "link", "col", "area", "base", "source", "wbr"))
_META_HEAD = re.compile(r'\A\s*(?:<div class="meta">[\s\S]*?</div>\s*)+')


def _tone_of(text):
    return next((tone for key, tone in _TONES if key in text), "note")


def decorate_sections(html):
    out = []
    for p in re.split(r'(?=<h2>)', html):
        m = re.match(r'<h2>(.*?)</h2>', p, re.S)
        if not m:
            out.append(p)
            continue
        raw = strip_tags(m.group(1))
        num, title, note = "", raw, ""
        if mn := _SEC_NUM.match(raw):
            num, title = mn.group(1), mn.group(2).strip()
        if mnote := _SEC_NOTE.search(title):
            note, title = mnote.group(1).strip(), title[:mnote.start()].strip()
        tone = _tone_of(title)
        if tone == "note":
            tone = _tone_of(raw)
        cls = f'sec sec--{"major" if tone in _MAJOR_TONES else "minor"} tone-{tone}'
        head = (f'<h2 class="sec-h">{f"<span class=\"s-num\">{esc(num)}</span>" if num else ""}'
                f'<span class="s-t">{esc(title)}</span>'
                f'{f"<span class=\"s-note\">{esc(note)}</span>" if note else ""}<span class="s-rule"></span></h2>')
        out.append(f'<section class="{cls}">{head}{p[m.end():]}</section>')
    return "".join(out)


def _col_kind(text, idx):
    t = (text or "").strip()
    if idx == 0:
        return "lbl"
    if any(k in t for k in _PCT_KEYS):
        return "num pctcol"
    return "num" if (any(k in t for k in _NUM_KEYS) or re.fullmatch(r'[\d\.,]+', t)) else ""


def _add_classes(block, tag, kinds):
    idx = [0]

    def _r(m):
        i, idx[0] = idx[0], idx[0] + 1
        k, t = (kinds[i] if i < len(kinds) else ""), m.group(0)
        if not k:
            return t
        return re.sub(r'class="', f'class="{k} ', t, count=1) if 'class="' in t else f'{t[:-1]} class="{k}">'

    return re.sub(rf'<{tag}\b[^>]*>', _r, block)


def _mark_chips(block):
    def td_sub(m):
        cell = m.group(0)
        if ("pct " in cell or 'pct"' in cell) and re.fullmatch(r'[+＋\-−－–]\d+(?:\.\d+)?[%％]', strip_tags(cell).strip()):
            return cell.replace('class="pct ', 'class="pct chip ')
        return cell
    return re.sub(r'<td\b[^>]*>.*?</td>', td_sub, block, flags=re.S)


def enhance_tables(html):
    def repl(m):
        tbl = m.group(0)
        hm = re.search(r'<thead[^>]*>.*?</thead>', tbl, re.S)
        if not hm:
            return _mark_chips(tbl)
        kinds = [_col_kind(strip_tags(t), i) for i, t in enumerate(re.findall(r'<th[^>]*>(.*?)</th>', hm.group(0), re.S))]
        tbl = tbl[:hm.start()] + _add_classes(hm.group(0), "th", kinds) + tbl[hm.end():]
        return _mark_chips(re.sub(r'<tr\b[^>]*>.*?</tr>', lambda rm: _add_classes(rm.group(0), "td", kinds), tbl, flags=re.S))
    return re.sub(r'<table\b[^>]*>.*?</table>', repl, html, flags=re.S)


def enhance_figures(html):
    def repl(m):
        attrs = m.group(1)
        src, alt = re.search(r'src="([^"]+)"', attrs), re.search(r'alt="([^"]*)"', attrs)
        if not src:
            return m.group(0)
        cap = esc(unesc(alt.group(1))) if alt else ""
        return f'<figure class="chart"><img src="{src.group(1)}" alt="{cap}">{f"<figcaption>{cap}</figcaption>" if cap else ""}</figure>'
    return re.sub(r'<p>\s*<img((?:(?!>).)*)>\s*</p>', repl, html, flags=re.S)


def _quote_units(inner):
    units, pos, depth, p_start = [], 0, 0, None
    for m in _TAG_TOKEN.finditer(inner):
        closing, name, selfclose = bool(m.group(1)), m.group(2).lower(), m.group(4) == "/"
        if not closing:
            if name == "p" and depth == 0 and p_start is None:
                if m.start() > pos:
                    units.append(("raw", inner[pos:m.start()]))
                p_start = m.start()
            if name not in _VOID_TAGS and not selfclose:
                depth += 1
        else:
            depth = max(0, depth - 1)
            if name == "p" and depth == 0 and p_start is not None:
                units.append(("p", inner[p_start:m.end()]))
                p_start, pos = None, m.end()
    if pos < len(inner):
        units.append(("raw", inner[pos:]))
    return units


def _split_at_mark_lines(html):
    out, buf, depth = [], [], 0
    for tok in re.findall(r"<[^>]+>|[^<]+", html):
        if tok.startswith("<"):
            if m := _TAG_TOKEN.match(tok):
                if m.group(1):
                    depth = max(0, depth - 1)
                elif not m.group(4) and m.group(2).lower() not in _VOID_TAGS:
                    depth += 1
            buf.append(tok)
            continue
        segs = _MARK_LINE.split(tok)
        buf.append(segs[0])
        for s in segs[1:]:
            if depth == 0:
                out.append("".join(buf))
                buf = [s]
            else:
                buf.extend(("\n", s))
    out.append("".join(buf))
    return [s for s in out if s.strip() and strip_tags(s).strip()]


def _mark_class(html_seg):
    text = strip_tags(html_seg).strip()
    return next((cls for mark, cls in _SEMANTIC_BLOCKS if text.startswith(mark)), None)


def _quote_to_blocks(inner):
    parts = []
    for kind, chunk in _quote_units(inner):
        if kind == "p":
            body = re.sub(r"^<p(?:\s[^>]*)?>", "", chunk)
            body = body[:-4] if body.endswith("</p>") else body
            parts.extend([_mark_class(seg), f"<p>{seg}</p>"] for seg in _split_at_mark_lines(body))
        elif chunk.strip():
            parts.append([None, chunk])
    if not parts:
        return ""
    first_conc = next((i for i, p in enumerate(parts) if p[0] in _CONCLUSION_CLASSES), None)
    has_ledger_before = first_conc is not None and any(
        any(k in strip_tags(p[1]) for k in ("今日新挂", "昨日核销", "今天真正学到的")) for p in parts[:first_conc]
    )
    groups = []
    for i, (cls, h) in enumerate(parts):
        if first_conc is not None and i < first_conc and not has_ledger_before:
            cls = "meta"
        if cls is None:
            if groups:
                groups[-1][1].append(h)
            else:
                groups.append([_DEFAULT_QUOTE_CLASS, [h]])
        elif groups and groups[-1][0] == cls == "meta":
            groups[-1][1].append(h)
        else:
            groups.append([cls, [h]])
    return "".join(f'<div class="{c}">{"".join(hs)}</div>' for c, hs in groups)


def _take_leading_meta(html):
    m = _META_HEAD.match(html or "")
    if not m:
        return html, ""
    return html[m.end():], "".join(re.findall(r'<div class="meta">([\s\S]*?)</div>', m.group(0)))


def apply_semantic_blocks(html):
    if "<blockquote>" not in html and "</blockquote>" not in html:
        return html
    bufs, pos = [[]], 0
    for m in re.finditer(r'<blockquote>|</blockquote>', html):
        bufs[-1].append(html[pos:m.start()])
        pos = m.end()
        if m.group(0) == "<blockquote>":
            bufs.append([])
        elif len(bufs) > 1:
            inner = "".join(bufs.pop())
            bufs[-1].append(_quote_to_blocks(inner))
    bufs[-1].append(html[pos:])
    while len(bufs) > 1:
        inner = "".join(bufs.pop())
        bufs[-1].append(_quote_to_blocks(inner))
    return "".join(bufs[0])
