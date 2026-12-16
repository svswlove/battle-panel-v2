# -*- coding: utf-8 -*-
"""concept/render.py · 概念概况 MD → 正文 HTML（含个股名 linkify，零 common 依赖）。"""
from __future__ import annotations

import html as _html
import re
from typing import Callable

NameResolver = Callable[[str], str | None]

def _linkify_seg(text: str, name_to_code: NameResolver) -> str:
    """纯文本段内个股名 → 可点元素（最长优先 ≥3 字）。"""
    out, i, n = [], 0, len(text)
    while i < n:
        hit = next(((text[i:i + ln], c) for ln in range(min(8, n - i), 2, -1) if (c := name_to_code(text[i:i + ln]))), None)
        if hit:
            ec, en = _html.escape(str(hit[1]), quote=True), _html.escape(str(hit[0]), quote=True)
            out.append(f'<span class="k-name" data-open-kline="{ec}" data-open-name="{en}" title="{ec} · 点击看 K 线">{en}</span>')
            i += len(hit[0])
        else:
            out.append(text[i])
            i += 1
    return "".join(out)

def linkify_stock_names(html: str, name_to_code: NameResolver | None = None) -> str:
    """概念概况正文里的个股名 → 可点元素（仅处理标签外文本）。"""
    if not html or "k-name" in html or not callable(name_to_code):
        return html
    return "".join(_linkify_seg(seg, name_to_code) if seg and not seg.startswith("<") and seg.strip() else seg for seg in re.split(r"(<[^>]*>)", html))

def md_to_html(md_text: str, name_to_code: NameResolver | None = None) -> str:
    """概念概况 MD → 正文 HTML（包裹 .md-table-wrap、XSS 过滤与个股名 linkify）。"""
    import markdown  # noqa: PLC0415

    html = markdown.markdown(md_text or "", extensions=["tables", "fenced_code", "sane_lists"], output_format="html5")
    html = re.sub(r"(<table>)", r'<div class="md-table-wrap">\1', html)
    html = re.sub(r"(</table>)", r"\1</div>", html)
    html = re.sub(r"<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>", "", html, flags=re.I)
    html = re.sub(r"<\s*(?:script|iframe)\b[^>]*>", "", html, flags=re.I)
    html = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", html, flags=re.I)
    html = re.sub(r'(href|src)\s*=\s*(["\']?)\s*(?:javascript|vbscript):[^"\'\s>]*', r"\1=\2#", html, flags=re.I)
    return linkify_stock_names(html, name_to_code)
