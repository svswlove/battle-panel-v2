# -*- coding: utf-8 -*-
"""concept/render.py · 概念概况 MD → 正文 HTML（含个股名 linkify，零 common 依赖）。"""

from __future__ import annotations

import html as _html
import re
from typing import Callable, Optional

NameResolver = Callable[[str], Optional[str]]


def _linkify_seg(text: str, name_to_code: NameResolver) -> str:
    """纯文本段内个股名 → 可点元素（最长优先 ≥3 字）。"""
    out, i, n = [], 0, len(text)
    while i < n:
        hit = None
        for ln in range(min(8, n - i), 2, -1):
            cand = text[i:i + ln]
            code = name_to_code(cand)
            if code:
                hit = (cand, code)
                break
        if hit:
            e_code = _html.escape(str(hit[1]), quote=True)
            e_name = _html.escape(str(hit[0]), quote=True)
            out.append(
                f'<span class="k-name" data-open-kline="{e_code}" data-open-name="{e_name}" '
                f'title="{e_code} · 点击看 K 线">{e_name}</span>'
            )
            i += len(hit[0])
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def linkify_stock_names(html: str, name_to_code: Optional[NameResolver] = None) -> str:
    """概念概况正文里的个股名 → 可点元素（仅处理标签外文本）。"""
    if not html or "k-name" in html or not callable(name_to_code):
        return html
    parts = re.split(r"(<[^>]*>)", html)
    for i, seg in enumerate(parts):
        if seg and not seg.startswith("<") and seg.strip():
            parts[i] = _linkify_seg(seg, name_to_code)
    return "".join(parts)


def md_to_html(md_text: str, name_to_code: Optional[NameResolver] = None) -> str:
    """概念概况 MD → 正文 HTML（包裹 .md-table-wrap、XSS 过滤与个股名 linkify）。"""
    import markdown  # noqa: PLC0415

    html = markdown.markdown(
        md_text or "",
        extensions=["tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )
    html = re.sub(r"(<table>)", r'<div class="md-table-wrap">\1', html)
    html = re.sub(r"(</table>)", r"\1</div>", html)
    html = re.sub(r"<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>", "", html, flags=re.I)
    html = re.sub(r"<\s*(?:script|iframe)\b[^>]*>", "", html, flags=re.I)
    html = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", html, flags=re.I)
    html = re.sub(r'(href|src)\s*=\s*(["\']?)\s*(?:javascript|vbscript):[^"\'\s>]*', r"\1=\2#", html, flags=re.I)
    return linkify_stock_names(html, name_to_code)
