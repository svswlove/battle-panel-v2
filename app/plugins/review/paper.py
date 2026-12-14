# -*- coding: utf-8 -*-
"""review/paper.py · 复盘纸面管线门面（样式作用域 + 展示后处理）。"""
from __future__ import annotations

import os
import re
import sys
import types

from app.shared.plugin_kit import load_sibling_module

REPORT_CSS_PATH = os.path.join(os.path.expanduser("~"), ".hanako", "skills", "report-builder", "report.css")
_DEFAULT_REPORT_CSS_PATH = REPORT_CSS_PATH
_LOCAL_REPORT_CSS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "report.css")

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
_enhance_dense_paragraphs = _CRD._enhance_dense_paragraphs


def _render_module():
    return load_sibling_module(__file__, __package__ or "", "review", "render")


def _md2html():
    return _render_module()._md2html()


def _resolve_report_css_path() -> str:
    """优先使用 REPORT_CSS_PATH；仅当默认路径在用户机器上不存在且未被自定义覆盖时回退插件内置副本。"""
    configured = REPORT_CSS_PATH
    if configured and os.path.isfile(configured):
        return configured
    if configured != _DEFAULT_REPORT_CSS_PATH:
        return configured
    if os.path.isfile(_LOCAL_REPORT_CSS_PATH):
        return _LOCAL_REPORT_CSS_PATH
    return configured


def _paper_scope_css():
    mod = sys.modules[__name__]
    resolved = _resolve_report_css_path()
    if resolved == mod.REPORT_CSS_PATH:
        return _CSS._paper_scope_css(owner=mod)
    proxy = types.SimpleNamespace(
        REPORT_CSS_PATH=resolved,
        _PAPER_SHIELD=mod._PAPER_SHIELD,
        _md2html=mod._md2html,
    )
    return _CSS._paper_scope_css(owner=proxy)


_PAPER_CN_TERM_SUBS = (
    (re.compile(r"\bmkt_state3\s*=", re.I), "大盘多空周期："),
    (re.compile(r"D\s*[·•]\s*NON_MAINLINE\b", re.I), "D级·非主线"),
    (re.compile(r"\bNON_MAINLINE\b", re.I), "非主线"),
    (re.compile(r"C\s*[·•]\s*(?:BROKEN_EXIT|TRUE_BROKEN|BROKEN)\b", re.I), "C级·破位走坏"),
    (re.compile(r"\b(?:BROKEN_EXIT|TRUE_BROKEN|BROKEN)\b", re.I), "破位走坏"),
    (re.compile(r"\bCROWDED_WARN\b", re.I), "高位拥挤预警"),
    (re.compile(r"\bACCELERATING\b", re.I), "加速主升"),
    (re.compile(r"\bMAIN_UP\b", re.I), "主升期"),
    (re.compile(r"\bESTABLISHED\b", re.I), "趋势确立"),
    (re.compile(r"\bBENIGN_PULLBACK\b", re.I), "良性分歧"),
    (re.compile(r"\bEMERGING\b", re.I), "右侧萌芽"),
    (re.compile(r"\bPASSIVE_FADED_D\b", re.I), "缩量退潮"),
    (re.compile(r"\bTTL\s*(\d+)\s*天", re.I), r"有效期 \1 天"),
    (re.compile(r"\bINDEX_PRICE_BELOW\b"), "指数跌破"),
    (re.compile(r"\bINDEX_PCT_BELOW\b"), "指数跌幅超"),
    (re.compile(r"\bPRICE_BELOW\b"), "股价跌破"),
    (re.compile(r"\bPRICE_ABOVE\b"), "股价突破"),
    (re.compile(r"\bMA_BELOW\b"), "跌破均线"),
    (re.compile(r"\bMA_ABOVE\b"), "站上均线"),
    (re.compile(r"\bLINE_BELOW\b"), "跌破趋势线"),
    (re.compile(r"\bCHANGE_PCT\b"), "涨跌幅达"),
    (re.compile(r"\bREVERSE_T_DEVIATION\b"), "分时偏离反做差价"),
    (re.compile(r"\bLINE_TOUCH_HOLD\b"), "回踩趋势线企稳"),
    (re.compile(r"\bPRICE_TOUCH_HOLD\b"), "回踩关键价企稳"),
    (re.compile(r"\bPULLBACK_MA\b"), "回踩均线观察"),
    (re.compile(r"\bPULLBACK_KEYK\b"), "回踩关键K线"),
    (re.compile(r"\bAMV_LEVEL_BELOW\b"), "活跃市值跌破"),
    (re.compile(r"\bAMV_MA_GAP_BELOW\b"), "活跃市值均线乖离低于"),
    (re.compile(r"\bBREADTH_UP_BELOW\b"), "上涨家数低于"),
)


def _normalize_md_terms_cn(md_text: str) -> str:
    """纸面展示兜底：把历史复盘或外部 AI 稿件里残留的内部英文枚举转为中文，保留 **关键数**：AMV。"""
    out_lines = []
    for ln in str(md_text or "").splitlines():
        if "**关键数**" in ln:
            out_lines.append(ln)
            continue
        cur = ln
        for pat, repl in _PAPER_CN_TERM_SUBS:
            cur = pat.sub(repl, cur)
        out_lines.append(cur)
    return "\n".join(out_lines)


def _paper_pipeline(md_text, md_dir):
    m = _md2html()
    if m is None:
        raise RuntimeError("md2html 不可用")
    md_text = _normalize_md_terms_cn(md_text)
    title, _date, full = m.convert_md_to_html(md_text, "")
    mh = re.search(r'<header class="masthead">[\s\S]*?</header>', full)
    doc = re.search(r'<main class="doc">([\s\S]*?)</main>', full)
    foot = re.search(r'<footer class="colophon">[\s\S]*?</footer>', full)
    if not mh or not doc:
        raise RuntimeError("纸面管线未产出 masthead/doc")
    masthead_html = mh.group(0).replace("<i>DAILY REVIEW</i>", "<i>每日复盘</i>")
    footer_html = (foot.group(0) if foot else "").replace(
        "OFFLINE · NO-JS · report-builder v2", "本地离线直读 · 每日复盘纸面版"
    )
    body = _inline_svg_paper(doc.group(1).strip(), md_dir)
    body = re.sub(r'<\s*script\b[^>]*>[\s\S]*?<\s*/\s*script\s*>', "", body, flags=re.I)
    body = re.sub(r'<\s*(?:script|iframe)\b[^>]*>', "", body, flags=re.I)
    body = re.sub(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", body, flags=re.I)
    body = re.sub(r'(href|src)\s*=\s*(["\']?)\s*(?:javascript|vbscript):[^"\'\s>]*', r"\1=\2#", body, flags=re.I)
    return title, masthead_html, body, footer_html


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
        "_transform_news_section", "_transform_watch_and_check", "_enhance_dense_paragraphs",
        "_hoist_conclusion_hero",
    ):
        html = globals()[fn_name](html)
    return {
        "date": pick.date, "file": os.path.basename(pick.path),
        "title": title or os.path.basename(pick.path), "html": html,
        "masthead": masthead, "footer": footer, "css": css, "paper": True,
        "mtime_ns": pick.mtime_ns, "charts": {"swimlane": None, "track": None},
    }
