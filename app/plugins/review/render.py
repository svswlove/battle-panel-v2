# -*- coding: utf-8 -*-
"""review/render.py · 复盘 MD → 面板正文 HTML（v6 默认路径，零写盘）。"""
from __future__ import annotations

import html as _html
import os
import re
from typing import Optional

from app.shared.plugin_kit import load_sibling_module

_MD2HTML = _MDCHART = None
_SANITIZE_SUBS = (
    (re.compile(r'<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>', re.I), ''),
    (re.compile(r'<\s*iframe\b[^>]*>[\s\S]*?<\s*/\s*iframe\s*>', re.I), ''),
    (re.compile(r'<\s*/?\s*(?:script|iframe|object|embed)\b[^>]*>', re.I), ''),
    (re.compile(r'[\s/]+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s/>]+)', re.I), ''),
)
_URI_ATTR_RE = re.compile(r'(href|src|xlink:href)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', re.I)
_CTRL_WS_RE = re.compile(r'[\x00-\x20]+')


def _neutralize_uri(m: re.Match[str]) -> str:
    val = m.group(2) if m.group(2) is not None else (m.group(3) if m.group(3) is not None else m.group(4))
    norm = _CTRL_WS_RE.sub('', _html.unescape(_html.unescape(val or ''))).lower()
    return f'{m.group(1)}="#"' if norm.startswith(('javascript:', 'vbscript:', 'data:')) else m.group(0)


def _mdchart():
    global _MDCHART
    if _MDCHART is None:
        _MDCHART = load_sibling_module(__file__, __package__ or "", "review", "mdchart")
    return _MDCHART


class _Md2HtmlProxy:
    def __init__(self, module):
        self._mod = module
    def __getattr__(self, name):
        return getattr(self._mod, name)
    def extract_title_and_meta(self, md_text):
        return self._mod.extract_title_and_meta(_mdchart().apply(md_text))
    def convert_md_to_html(self, md_text, css):
        return self._mod.convert_md_to_html(_mdchart().apply(md_text), css)


def _md2html():
    global _MD2HTML
    if _MD2HTML is None:
        _MD2HTML = _Md2HtmlProxy(load_sibling_module(__file__, __package__ or "", "review", "md2html"))
    return _MD2HTML


def _safe_svg_path(md_dir: str, src: str) -> Optional[str]:
    if not md_dir or not src or "\x00" in md_dir or "\x00" in src or os.path.isabs(src):
        return None
    base, resolved = os.path.realpath(md_dir), os.path.realpath(os.path.join(os.path.realpath(md_dir), src))
    try:
        return resolved if (os.path.commonpath([base, resolved]) == base and resolved.lower().endswith(".svg")) else None
    except ValueError:
        return None


def _sanitize_html(html: str) -> str:
    for _ in range(10):
        prev = html
        for pat, repl in _SANITIZE_SUBS:
            html = pat.sub(repl, html)
        html = _URI_ATTR_RE.sub(_neutralize_uri, html)
        if html == prev:
            break
    return html


def _inline_svg(body_html, md_dir, max_bytes=2_000_000):
    if not body_html:
        return body_html, 0
    count = 0

    def _repl(m):
        nonlocal count
        if (p := _safe_svg_path(md_dir, m.group(1))) is None:
            return m.group(0)
        try:
            if not os.path.exists(p) or os.path.getsize(p) > max_bytes:
                return m.group(0)
            with open(p, encoding="utf-8") as f:
                svg = f.read()
        except OSError:
            return m.group(0)
        if "<svg" not in svg:
            return m.group(0)
        count += 1
        svg = re.sub(r'<rect\s+width="(\d+(?:\.\d+)?)"\s+height="(\d+(?:\.\d+)?)"\s+fill="#FFFFFF"\s*/>',
                     r'<rect width="\1" height="\2" fill="transparent"/>', _sanitize_html(svg), count=1)
        return f'<div class="rv-chart">{svg}</div>'

    return re.sub(r'<img[^>]*src="([^"]+\.svg)"[^>]*>', _repl, body_html), count


def md_to_body_html(md_text, md_dir=None):
    m = _md2html()
    try:
        import markdown  # noqa: PLC0415
        title, date_str, body_md, custom_meta = m.extract_title_and_meta(md_text)
        body_html = markdown.markdown(body_md, extensions=["tables", "fenced_code", "codehilite", "sane_lists"], output_format="html5")
        body_html = m.apply_color_marks(m.colorize_td_symbols(body_html))
        body_html = re.sub(r'(</table>)', r'\1</div>', re.sub(r'(<table>)', r'<div class="md-table-wrap">\1', body_html))
        if md_dir:
            body_html, _ = _inline_svg(body_html, md_dir)
        return title, date_str or custom_meta or "", _sanitize_html(body_html)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"复盘 MD 渲染失败: {type(exc).__name__}: {exc}") from exc


def render_review(pick) -> dict:
    try:
        with open(pick.path, encoding="utf-8") as f:
            md_text = f.read()
    except OSError as exc:
        raise RuntimeError(f"复盘 MD 读取失败: {type(exc).__name__}: {exc}") from exc
    title, _meta_date, html = md_to_body_html(md_text, md_dir=os.path.dirname(pick.path))
    return {"date": pick.date, "file": os.path.basename(pick.path), "title": title or os.path.basename(pick.path),
            "html": html, "mtime_ns": pick.mtime_ns, "charts": {"swimlane": None, "track": None}}
