#!/usr/bin/env python3
"""md2html.py — Markdown → 排版 HTML（v2 · 版面纸感/数据日报）。

冻结接口：extract_title_and_meta / colorize_td_symbols / apply_color_marks。
"""
import os
import re
from datetime import datetime
from html import escape as esc, unescape as unesc
from markdown import markdown

from app.shared.plugin_kit import load_sibling_module as _load_sibling_module

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CSS_PATH = os.path.join(SCRIPT_DIR, "report.css")

COLOR_MARKS = {"r": "#c0392b", "y": "#8a6a00", "g": "#1e7a52", "x": "#888"}
SWIM_SYMBOLS = {"\u25cf": "#c0392b", "\u25cb": "#9a7114", "\u00b7": "#888", "\u00d7": "#bbb"}
UP_COLOR = "#c0392b"
DOWN_COLOR = "#1e7a52"

_mt = _load_sibling_module(__file__, __package__ or "", "review", "md_tables")
for _name in (
    "strip_tags", "_TONES", "_MAJOR_TONES", "_SEC_NUM", "_SEC_NOTE", "_tone_of",
    "decorate_sections", "_PCT_KEYS", "_NUM_KEYS", "_col_kind", "_add_classes",
    "_mark_chips", "enhance_tables", "enhance_figures", "_SEMANTIC_BLOCKS",
    "_DEFAULT_QUOTE_CLASS", "_CONCLUSION_CLASSES", "_MARK_CLASS", "_MARK_LINE",
    "_TAG_TOKEN", "_VOID_TAGS", "_quote_units", "_split_at_mark_lines",
    "_mark_class", "_quote_to_blocks", "_META_HEAD", "_take_leading_meta",
    "apply_semantic_blocks",
):
    globals()[_name] = getattr(_mt, _name)


def fix_lists(md_text):
    """在非块元素行与下一行列表项之间补空行，强制列表解析。"""
    lines = md_text.split("\n")
    out = []
    for i, line in enumerate(lines):
        out.append(line)
        cur = line.strip()
        nx = lines[i + 1].strip() if i + 1 < len(lines) else ""
        is_list = nx.startswith(("- ", "* ", "+ ")) or bool(re.match(r"^\d+\.\s", nx))
        if (cur and not cur.startswith((">", "#", "|", "- ", "* ", "+ "))
                and not re.match(r"^\d+\.\.?\s", cur) and nx and is_list):
            out.append("")
    return "\n".join(out)


def colorize_td_symbols(html):
    """表格单元格内状态符号自动着色。"""
    def repl(m):
        cell = m.group(0)
        for sym, c in SWIM_SYMBOLS.items():
            if sym in cell:
                cell = cell.replace(sym, '<span class="sw" style="color:%s">%s</span>' % (c, sym))
        return cell
    return re.sub(r'<t[dh][^>]*>.*?</t[dh]>', repl, html, flags=re.S)


def colorize_td_pct(html):
    """表格单元格内涨跌幅数字自动着色（仅带 % / ％ 后缀的数字）。"""
    pct_re = re.compile(r'(?<![\d.])([+＋]|[-−－–])(\d+(?:\.\d+)?)\s*[%％]')

    def sub(mm):
        sign, num = mm.group(1), mm.group(2)
        up = sign in ("+", "\uff0b")
        cls = "pct pct--up" if up else "pct pct--down"
        tail = mm.group(0)[len(sign) + len(num):]
        return '<span class="%s" style="color:%s">%s%s%s</span>' % (
            cls, UP_COLOR if up else DOWN_COLOR, sign, num, tail)

    def repl(m):
        parts = re.split(r'(<[^>]+>)', m.group(0))
        return "".join(p if p.startswith("<") else pct_re.sub(sub, p) for p in parts)

    return re.sub(r'<t[dh][^>]*>.*?</t[dh]>', repl, html, flags=re.S)


def apply_color_marks(html):
    """{r}文字{r} 等色标记 → 带色 span；单开标记到行尾自动闭合。"""
    if html:
        for k, c in COLOR_MARKS.items():
            tpl = lambda m, k=k, c=c: '<span class="cm cm-%s" style="color:%s">%s</span>' % (k, c, m.group(1))
            html = re.sub(r'\{' + k + r'\}(.+?)\{' + k + r'\}', tpl, html, flags=re.S)
            html = re.sub(r'\{' + k + r'\}([^{}\n]*)$', tpl, html, flags=re.M)
    return html


def load_css():
    if os.path.exists(CSS_PATH):
        with open(CSS_PATH, "r", encoding="utf-8") as f:
            return f.read()
    return ""


def sanitize_filename(name):
    name = re.sub(r'\s+', ' ', re.sub(r'[<>:"/\\|?*]', '', name)).strip()
    return name[:80]


def get_output_dir():
    workspace = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPT_DIR)))
    return os.path.join(workspace, "Desktop", "OH-WorkSpace", "夏天-activity", "每日复盘")


_TITLE_DATE = re.compile(r'(\d{4})[-年](\d{1,2})[-月](\d{1,2})')
_TITLE_FULL = re.compile(r'^\s*(.*?)[\s　]*(\d{4}[-年]\d{1,2}[-月]\d{1,2})\s*[（(]([^）)]*)[）)]\s*$')
_WEEKDAY = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
BRIEF_LABELS = ("数据时点", "口径", "温度", "指令", "执行说明", "备注")
DISCLAIMER = ("本报告由 TdxClaw 报告管线离线生成，数据源见正文各处标注；"
              "内容仅用于个人研究与复盘记录，不构成任何投资建议，据此操作风险自负。")


def title_date(title):
    m = _TITLE_DATE.search(title or "")
    return "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3))) if m else datetime.now().strftime("%Y-%m-%d")


def md_inline(text):
    try:
        h = markdown(text or "", extensions=[], output_format="html5").strip()
    except Exception:
        return esc(text or "")
    return re.sub(r'(^<p>|</p>$)', '', h)


def extract_title_and_meta(md_text):
    """从 markdown 提取 h1 作为标题，📅 行作为自定义 meta。"""
    lines = md_text.split("\n")
    title = date_str = custom_meta = ""
    content_start = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("# ") and not title:
            title, content_start = s[2:].strip(), i + 1
        elif s.startswith("📅") and not custom_meta:
            custom_meta, content_start = s, i + 1
        elif s.lower().startswith(("date:", "日期:")):
            date_str = s.split(":", 1)[1].strip()
            if content_start <= i:
                content_start = i + 1
        elif s == "" and content_start <= i + 1:
            continue
        elif not title:
            continue
        else:
            break
    if not title:
        for line in lines:
            s = line.strip()
            if s and not s.startswith(("date:", "日期:", "📅")):
                title = s.lstrip("#").strip()
                break
    if not date_str and not custom_meta:
        date_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")
    return title, date_str, "\n".join(lines[content_start:]).strip(), custom_meta


def _split_brief_label(text):
    m = re.match(r'^\*{0,2}\s*([^：:]{2,8}?)\s*[：:]\s*(.+)$', text, re.S)
    return (m.group(1).strip(), m.group(2).strip()) if (m and m.group(1).strip() in BRIEF_LABELS) else (None, text.strip())


def parse_temp(text):
    m = re.match(r'^\s*(-?\d+(?:\.\d+)?)\s*[°度]?\s*[CcC℃]?\s*(.*)$', text or "")
    if not m:
        return None
    val, rest = float(m.group(1)), (m.group(2) or "").strip()
    label, meta = rest, ""
    m2 = re.search(r'[（(]([^）)]*)[）)]', rest)
    if m2:
        label, meta = rest[:m2.start()].strip(" ··-—"), m2.group(1).strip()
    band = "cold" if val < 20 else "cool" if val < 40 else "mid" if val < 60 else "warm" if val < 80 else "hot"
    return {"val": "%g" % val, "label": label.strip(" ·"), "meta": meta, "band": band}


def extract_briefing(md_text):
    lines = md_text.split("\n")
    items, temp = [], None
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    start, j = None, i
    while j < len(lines):
        s = lines[j].strip()
        if s.startswith("#"):
            break
        if s.startswith(">"):
            body = s.lstrip(">").strip()
            label, text = _split_brief_label(body)
            if label is None and "**本次" in body[:12]:
                label = "备注"
            if label is None:
                break
            if start is None:
                start = j
            if label == "温度":
                temp = parse_temp(text)
                if temp is not None:
                    j += 1
                    continue
            items.append((label, text))
            j += 1
        elif s == "":
            j += 1
        else:
            break
    if not items and temp is None:
        return [], None, md_text
    cleaned = "\n".join(lines[:(j if start is None else start)] + lines[j:])
    return items, temp, cleaned


def _weekday_of(date_ymd):
    try:
        return _WEEKDAY[datetime.strptime(date_ymd, "%Y-%m-%d").weekday()]
    except Exception:
        return ""


def parse_title(title):
    t = (title or "").strip()
    m = _TITLE_FULL.match(t)
    if not m:
        return t, "", "", []
    prefix, date_raw, inner = m.group(1).strip(), m.group(2), m.group(3).strip()
    d = _TITLE_DATE.search(date_raw)
    date = "%s-%02d-%02d" % (d.group(1), int(d.group(2)), int(d.group(3))) if d else date_raw
    wd, rest = "", inner
    m2 = re.match(r'^\s*(周[一二三四五六日天]|星期[一二三四五六日天])\s*[·•、,，\-—]?\s*(.*)$', inner)
    if m2:
        wd, rest = m2.group(1).replace("星期", "周").replace("周天", "周日"), m2.group(2)
    chips = [c.strip() for c in re.split(r'[·•|｜]', rest) if c.strip()]
    return (prefix or "每日复盘"), date, (wd or _weekday_of(date)), chips


def build_masthead(title, date_str, custom_meta, items, temp, notes=""):
    prefix, date, weekday, chips = parse_title(title)
    if not date:
        date = title_date(title)
        weekday = _weekday_of(date)
    if not chips:
        head_line, prefix_show = esc(unesc(title)), "每日复盘"
    else:
        head_line, prefix_show = '<i>·</i>'.join(esc(c) for c in chips), (prefix or "每日复盘")
    date_line = esc(date) + (" · " + esc(weekday) if weekday else "")
    temp_html = ""
    if temp:
        meta = '<div class="temp-meta">%s</div>' % esc(temp["meta"]) if temp["meta"] else ""
        temp_html = ('<div class="temp" data-band="%s"><div class="temp-val">%s<i>°C</i></div>'
                     '<div class="temp-lab">%s</div>%s</div>'
                     % (temp["band"], esc(temp["val"]), esc(temp["label"] or "—"), meta))
    bis = ['<dl class="bi"><dt>%s</dt><dd>%s</dd></dl>' % (esc(l), md_inline(tx)) for l, tx in items]
    items_html = '<div class="brief-items">%s</div>' % "".join(bis) if bis else ""
    notes_html = '<div class="brief-notes">%s</div>' % notes if notes else ""
    brief_html = ""
    if items_html or notes_html:
        brief_html = '<div class="brief%s">%s%s%s</div>' % (
            " is-solo" if not temp_html else "", temp_html, items_html, notes_html)
    elif temp_html:
        brief_html = '<div class="brief is-solo">%s</div>' % temp_html
    foot = (esc(unesc(custom_meta)) if custom_meta
            else ("数据日期 %s%s" % (esc(date), (" · " + esc(weekday)) if weekday else "") if date else ""))
    return (
        '<header class="masthead"><div class="mh-band">'
        '<div class="mh-bar"><span class="mh-brand">%s<i>DAILY REVIEW</i></span>'
        '<span class="mh-date">%s</span></div><h1 class="mh-title">%s</h1>%s</div>%s</header>'
        % (esc(prefix_show), date_line, head_line,
           '<div class="mh-foot">%s</div>' % foot if foot else "", brief_html)
    )


def wrap_html(title, date_str, body_html, css, custom_meta="", masthead_html=""):
    meta_html = custom_meta or ("📅 %s" % date_str if date_str else "")
    if not masthead_html:
        masthead_html = (
            '<header class="masthead mh-simple"><div class="mh-band">'
            '<div class="mh-bar"><span class="mh-brand">%s<i>REPORT</i></span></div>'
            '<h1 class="mh-title">%s</h1>%s</div></header>'
            % (esc("每日复盘"), esc(unesc(title)),
               '<div class="mh-foot">%s</div>' % esc(unesc(meta_html)) if meta_html else "")
        )
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        '<title>%(title)s</title>\n<style>\n%(css)s\n</style>\n</head>\n<body>\n'
        '<div class="sheet">\n%(masthead)s\n<main class="doc">\n\n%(body)s\n\n</main>\n'
        '<footer class="colophon">\n  <div class="disc">%(disc)s</div>\n'
        '  <div class="mark">OFFLINE · NO-JS · report-builder v2</div>\n</footer>\n'
        '</div>\n</body>\n</html>'
    ) % {"title": esc(unesc(title)), "css": css, "masthead": masthead_html,
         "body": body_html, "disc": esc(DISCLAIMER)}


def convert_md_to_html(md_text, css):
    title, date_str, body_md, custom_meta = extract_title_and_meta(md_text)
    items, temp, body_md = extract_briefing(body_md)
    body_html = markdown(fix_lists(body_md),
                         extensions=["tables", "fenced_code", "codehilite", "sane_lists"],
                         output_format="html5")
    body_html = apply_color_marks(enhance_tables(colorize_td_pct(colorize_td_symbols(body_html))))
    body_html = re.sub(r'(<table>)', r'<div class="table-wrapper">\1', body_html)
    body_html = re.sub(r'(</table>)', r'\1</div>', body_html)
    body_html, meta_notes = _take_leading_meta(apply_semantic_blocks(body_html))
    body_html = decorate_sections(enhance_figures(body_html))
    masthead_html = build_masthead(title, date_str, custom_meta, items, temp, meta_notes)
    return title, date_str, wrap_html(title, date_str, body_html, css, custom_meta, masthead_html)
