# -*- coding: utf-8 -*-
"""review/paper.py · 复盘纸面管线门面（样式作用域 + 展示后处理）。"""
from __future__ import annotations

import os
import re
import sys

from app.shared.plugin_kit import load_sibling_module

REPORT_CSS_PATH = os.path.join(os.path.expanduser("~"), ".hanako", "skills", "report-builder", "report.css")

_CSS = load_sibling_module(__file__, __package__ or "", "review", "paper_css")
_TBL = load_sibling_module(__file__, __package__ or "", "review", "paper_tables")
_SIX = load_sibling_module(__file__, __package__ or "", "review", "paper_six")
_BLK = load_sibling_module(__file__, __package__ or "", "review", "paper_blocks")
_CRD = load_sibling_module(__file__, __package__ or "", "review", "paper_cards")

_PAPER_SCOPE = _CSS._PAPER_SCOPE
_PAPER_SHIELD = _CSS._PAPER_SHIELD
_strip_css_comments = _CSS._strip_css_comments
_iter_css_rules = _CSS._iter_css_rules
_split_selectors = _CSS._split_selectors
_scope_selectors = _CSS._scope_selectors
_scope_css = _CSS._scope_css
_css_escaped_scope = _CSS._css_escaped_scope
reset_css_cache = _CSS.reset_css_cache
_inline_svg_paper = _CSS._inline_svg_paper

_extract_table_block = _TBL._extract_table_block
_merge_sector_front_back = _TBL._merge_sector_front_back
_plain_text = _TBL._plain_text
_parse_float = _TBL._parse_float
_signed_cls = _TBL._signed_cls
_colorize_signed_span = _TBL._colorize_signed_span
_parse_html_table = _TBL._parse_html_table
_transform_kv_tables = _TBL._transform_kv_tables
_enhance_semantic_tables = _TBL._enhance_semantic_tables

_norm_six_col = _SIX._norm_six_col
_colorize_six_table_cells = _SIX._colorize_six_table_cells
_build_sub_table = _SIX._build_sub_table
_build_six_chips = _SIX._build_six_chips
_build_hhi_svg = _SIX._build_hhi_svg
_build_limitup_visual = _SIX._build_limitup_visual
_transform_appendix_six = _SIX._transform_appendix_six

_transform_key_metrics = _BLK._transform_key_metrics
_transform_index_seesaw = _BLK._transform_index_seesaw
_transform_evidence_lists = _BLK._transform_evidence_lists
_extract_four_tiers_bar = _BLK._extract_four_tiers_bar
_transform_fund_layers = _BLK._transform_fund_layers

_transform_q3_ledger = _CRD._transform_q3_ledger
_news_verdict_pill = _CRD._news_verdict_pill
_transform_news_section = _CRD._transform_news_section
_transform_watch_and_check = _CRD._transform_watch_and_check
_hoist_conclusion_hero = _CRD._hoist_conclusion_hero


def _render_module():
    return load_sibling_module(__file__, __package__ or "", "review", "render")


def _md2html():
    return _render_module()._md2html()


def _paper_scope_css():
    return _CSS._paper_scope_css(owner=sys.modules[__name__])


def _paper_pipeline(md_text, md_dir):
    m = _md2html()
    if m is None:
        raise RuntimeError("md2html 不可用")
    title, _date, full = m.convert_md_to_html(md_text, "")
    mh = re.search(r'<header class="masthead">[\s\S]*?</header>', full)
    doc = re.search(r'<main class="doc">([\s\S]*?)</main>', full)
    foot = re.search(r'<footer class="colophon">[\s\S]*?</footer>', full)
    if not mh or not doc:
        raise RuntimeError("纸面管线未产出 masthead/doc")
    body = _inline_svg_paper(doc.group(1).strip(), md_dir)
    body = re.sub(r'<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>', "", body, flags=re.I)
    body = re.sub(r'<\s*(?:script|iframe)\b[^>]*>', "", body, flags=re.I)
    body = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", body, flags=re.I)
    body = re.sub(r'(href|src)\s*=\s*(["\']?)\s*(?:javascript|vbscript):[^"\'\s>]*', r"\1=\2#", body, flags=re.I)
    return title, mh.group(0), body, (foot.group(0) if foot else "")


def render_paper(pick) -> dict:
    """source.render_cached 注入的纸面渲染回调（只读 MD + report.css）。"""
    try:
        with open(pick.path, encoding="utf-8") as f:
            md_text = f.read()
    except OSError as exc:
        raise RuntimeError("复盘 MD 读取失败: %s: %s" % (type(exc).__name__, exc)) from exc
    css = _paper_scope_css()
    if not css:
        raise RuntimeError("纸面 CSS 派生失败（report.css 缺失或作用域自检未过）")
    title, masthead, html, footer = _paper_pipeline(md_text, os.path.dirname(pick.path))
    for fn_name in (
        "_merge_sector_front_back", "_transform_key_metrics", "_transform_index_seesaw",
        "_transform_appendix_six", "_transform_evidence_lists", "_transform_kv_tables",
        "_enhance_semantic_tables", "_transform_q3_ledger", "_transform_fund_layers",
        "_transform_news_section", "_transform_watch_and_check", "_hoist_conclusion_hero",
    ):
        html = globals()[fn_name](html)
    return {
        "date": pick.date, "file": os.path.basename(pick.path),
        "title": title or os.path.basename(pick.path), "html": html,
        "masthead": masthead, "footer": footer, "css": css, "paper": True,
        "mtime_ns": pick.mtime_ns, "charts": {"swimlane": None, "track": None},
    }
