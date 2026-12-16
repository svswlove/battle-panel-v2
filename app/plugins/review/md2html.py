#!/usr/bin/env python3
"""md2html.py — Markdown → 排版 HTML（v2 · 版面纸感/数据日报）。"""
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
UP_COLOR, DOWN_COLOR = "#c0392b", "#1e7a52"

_mt = _load_sibling_module(__file__, __package__ or "", "review", "md_tables")
globals().update({k: v for k, v in vars(_mt).items() if not k.startswith("__")})

_TITLE_DATE = re.compile(r'(\d{4})[-年](\d{1,2})[-月](\d{1,2})')
_TITLE_FULL = re.compile(r'^\s*(.*?)[\s　]*(\d{4}[-年]\d{1,2}[-月]\d{1,2})\s*[（(]([^）)]*)[）)]\s*$')
_WEEKDAY = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
BRIEF_LABELS = ("数据时点", "口径", "温度", "指令", "执行说明", "备注")
DISCLAIMER = ("本报告由 TdxClaw 报告管线离线生成，数据源见正文各处标注；"
              "内容仅用于个人研究与复盘记录，不构成任何投资建议，据此操作风险自负。")


def fix_lists(md_text):
    lines, out = md_text.split("\n"), []
    for i, line in enumerate(lines):
        out.append(line)
        cur, nx = line.strip(), (lines[i + 1].strip() if i + 1 < len(lines) else "")
        if (cur and nx and not cur.startswith((">", "#", "|", "- ", "* ", "+ "))
                and not re.match(r"^\d+\.\.?\s", cur)
                and (nx.startswith(("- ", "* ", "+ ")) or bool(re.match(r"^\d+\.\s", nx)))):
            out.append("")
    return "\n".join(out)


def colorize_td_symbols(html):
    def repl(m):
        cell = m.group(0)
        for sym, c in SWIM_SYMBOLS.items():
            if sym in cell:
                cell = cell.replace(sym, f'<span class="sw" style="color:{c}">{sym}</span>')
        return cell
    return re.sub(r'<t[dh][^>]*>.*?</t[dh]>', repl, html, flags=re.S)


def colorize_td_pct(html):
    pct_re = re.compile(r'(?<![\d.])([+＋]|[-−－–])(\d+(?:\.\d+)?)\s*[%％]')
    sub = lambda mm: f'<span class="pct pct--{"up" if (u := mm.group(1) in ("+", "\uff0b")) else "down"}" style="color:{UP_COLOR if u else DOWN_COLOR}">{mm.group(0)}</span>'
    return re.sub(r'<t[dh][^>]*>.*?</t[dh]>',
                  lambda m: "".join(p if p.startswith("<") else pct_re.sub(sub, p) for p in re.split(r'(<[^>]+>)', m.group(0))),
                  html, flags=re.S)


def apply_color_marks(html):
    for k, c in (COLOR_MARKS.items() if html else ()):
        tpl = lambda m, k=k, c=c: f'<span class="cm cm-{k}" style="color:{c}">{m.group(1)}</span>'
        html = re.sub(r'\{' + k + r'\}([^{}\n]*)$', tpl, re.sub(r'\{' + k + r'\}(.+?)\{' + k + r'\}', tpl, html, flags=re.S), flags=re.M)
    return html


def title_date(title):
    m = _TITLE_DATE.search(title or "")
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else datetime.now().strftime("%Y-%m-%d")


def md_inline(text):
    try:
        return re.sub(r'(^<p>|</p>$)', '', markdown(text or "", extensions=[], output_format="html5").strip())
    except Exception:
        return esc(text or "")


def extract_title_and_meta(md_text):
    lines, title, date_str, custom_meta, content_start = md_text.split("\n"), "", "", "", 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("# ") and not title:
            title, content_start = s[2:].strip(), i + 1
        elif s.startswith("📅") and not custom_meta:
            custom_meta, content_start = s, i + 1
        elif s.lower().startswith(("date:", "日期:")):
            date_str, content_start = s.split(":", 1)[1].strip(), max(content_start, i + 1)
        elif not ((s == "" and content_start <= i + 1) or not title):
            break
    if not title:
        title = next((ln.strip().lstrip("#").strip() for ln in lines
                      if ln.strip() and not ln.strip().startswith(("date:", "日期:", "📅"))), "")
    if not date_str and not custom_meta:
        date_str = datetime.now().strftime("%Y年%m月%d日 %H:%M")
    return title, date_str, "\n".join(lines[content_start:]).strip(), custom_meta


def _split_brief_label(text):
    m = re.match(r'^\*{0,2}\s*([^：:]{2,8}?)\s*[：:]\s*(.+)$', text, re.S)
    return (m.group(1).strip(), m.group(2).strip()) if (m and m.group(1).strip() in BRIEF_LABELS) else (None, text.strip())


def parse_temp(text):
    if not (m := re.match(r'^\s*(-?\d+(?:\.\d+)?)\s*[°度]?\s*[CcC℃]?\s*(.*)$', text or "")):
        return None
    val, rest = float(m.group(1)), (m.group(2) or "").strip()
    m2 = re.search(r'[（(]([^）)]*)[）)]', rest)
    label, meta = (rest[:m2.start()].strip(" ··-—"), m2.group(1).strip()) if m2 else (rest, "")
    band = "cold" if val < 20 else "cool" if val < 40 else "mid" if val < 60 else "warm" if val < 80 else "hot"
    return {"val": f"{val:g}", "label": label.strip(" ·"), "meta": meta, "band": band}


def extract_briefing(md_text):
    lines, items, temp, start = md_text.split("\n"), [], None, None
    j = next((k for k, ln in enumerate(lines) if ln.strip()), len(lines))
    while j < len(lines):
        s = lines[j].strip()
        if s.startswith(">"):
            body = s.lstrip(">").strip()
            label, text = _split_brief_label(body)
            if (label := "备注" if (label is None and "**本次" in body[:12]) else label) is None:
                break
            start = j if start is None else start
            if label == "温度" and (t := parse_temp(text)) is not None:
                temp = t
            else:
                items.append((label, text))
        elif s != "":
            break
        j += 1
    return (items, temp, "\n".join(lines[:(j if start is None else start)] + lines[j:])) if (items or temp is not None) else ([], None, md_text)


def _weekday_of(date_ymd):
    try:
        return _WEEKDAY[datetime.strptime(date_ymd, "%Y-%m-%d").weekday()]
    except Exception:
        return ""


def parse_title(title):
    if not (m := _TITLE_FULL.match((title or "").strip())):
        return (title or "").strip(), "", "", []
    prefix, date_raw, inner = m.group(1).strip(), m.group(2), m.group(3).strip()
    d = _TITLE_DATE.search(date_raw)
    date = f"{d.group(1)}-{int(d.group(2)):02d}-{int(d.group(3)):02d}" if d else date_raw
    m2 = re.match(r'^\s*(周[一二三四五六日天]|星期[一二三四五六日天])\s*[·•、,，\-—]?\s*(.*)$', inner)
    wd, rest = (m2.group(1).replace("星期", "周").replace("周天", "周日"), m2.group(2)) if m2 else ("", inner)
    return (prefix or "每日复盘"), date, (wd or _weekday_of(date)), [c.strip() for c in re.split(r'[·•|｜]', rest) if c.strip()]


def build_masthead(title, date_str, custom_meta, items, temp, notes=""):
    prefix, date, weekday, chips = parse_title(title)
    if not date:
        date = title_date(title)
        weekday = _weekday_of(date)
    head_line, prefix_show = ('<i>·</i>'.join(esc(c) for c in chips), prefix or "每日复盘") if chips else (esc(unesc(title)), "每日复盘")
    date_line = esc(date) + (f" · {esc(weekday)}" if weekday else "")
    temp_meta = f'<div class="temp-meta">{esc(temp["meta"])}</div>' if (temp and temp["meta"]) else ""
    temp_html = (f'<div class="temp" data-band="{temp["band"]}"><div class="temp-val">{esc(temp["val"])}<i>°C</i></div>'
                 f'<div class="temp-lab">{esc(temp["label"] or "—")}</div>{temp_meta}</div>') if temp else ""
    items_html = f'<div class="brief-items">{"".join(f"<dl class=\"bi\"><dt>{esc(l)}</dt><dd>{md_inline(tx)}</dd></dl>" for l, tx in items)}</div>' if items else ""
    notes_html = f'<div class="brief-notes">{notes}</div>' if notes else ""
    brief_html = (f'<div class="brief{" is-solo" if not temp_html else ""}">{temp_html}{items_html}{notes_html}</div>'
                  if (items_html or notes_html) else (f'<div class="brief is-solo">{temp_html}</div>' if temp_html else ""))
    foot = esc(unesc(custom_meta)) if custom_meta else (f"数据日期 {date_line}" if date else "")
    return (f'<header class="masthead"><div class="mh-band"><div class="mh-bar">'
            f'<span class="mh-brand">{esc(prefix_show)}<i>DAILY REVIEW</i></span><span class="mh-date">{date_line}</span></div>'
            f'<h1 class="mh-title">{head_line}</h1>{f"<div class=\"mh-foot\">{foot}</div>" if foot else ""}</div>{brief_html}</header>')


def wrap_html(title, date_str, body_html, css, custom_meta="", masthead_html=""):
    t_esc = esc(unesc(title))
    if not masthead_html:
        meta_html = custom_meta or (f"📅 {date_str}" if date_str else "")
        masthead_html = (f'<header class="masthead mh-simple"><div class="mh-band"><div class="mh-bar">'
                         f'<span class="mh-brand">{esc("每日复盘")}<i>REPORT</i></span></div><h1 class="mh-title">{t_esc}</h1>'
                         f'{f"<div class=\"mh-foot\">{esc(unesc(meta_html))}</div>" if meta_html else ""}</div></header>')
    return (f'<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
            f'<title>{t_esc}</title>\n<style>\n{css}\n</style>\n</head>\n<body>\n<div class="sheet">\n{masthead_html}\n<main class="doc">\n\n{body_html}\n\n</main>\n'
            f'<footer class="colophon">\n  <div class="disc">{esc(DISCLAIMER)}</div>\n  <div class="mark">OFFLINE · NO-JS · report-builder v2</div>\n</footer>\n</div>\n</body>\n</html>')


def convert_md_to_html(md_text, css):
    title, date_str, body_md, custom_meta = extract_title_and_meta(md_text)
    items, temp, body_md = extract_briefing(body_md)
    body_html = markdown(fix_lists(body_md), extensions=["tables", "fenced_code", "codehilite", "sane_lists"], output_format="html5")
    body_html = apply_color_marks(enhance_tables(colorize_td_pct(colorize_td_symbols(body_html))))
    body_html = re.sub(r'(</table>)', r'\1</div>', re.sub(r'(<table>)', r'<div class="table-wrapper">\1', body_html))
    body_html, meta_notes = _take_leading_meta(apply_semantic_blocks(body_html))
    body_html = decorate_sections(enhance_figures(body_html))
    return title, date_str, wrap_html(title, date_str, body_html, css, custom_meta, build_masthead(title, date_str, custom_meta, items, temp, meta_notes))
