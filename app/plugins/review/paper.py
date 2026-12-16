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

_CSS, _TBL, _SIX, _BLK, _CRD = (
    load_sibling_module(__file__, __package__ or "", "review", n)
    for n in ("paper_css", "paper_tables", "paper_six", "paper_blocks", "paper_cards")
)
for _m in (_CSS, _TBL, _SIX, _BLK, _CRD):
    globals().update({k: v for k, v in vars(_m).items() if not k.startswith("__") and not isinstance(v, types.ModuleType)})

_PIPELINE_STEPS = (
    "_merge_sector_front_back", "_transform_key_metrics", "_transform_index_seesaw", "_transform_appendix_six",
    "_transform_evidence_lists", "_transform_kv_tables", "_enhance_semantic_tables", "_transform_q3_ledger",
    "_transform_fund_layers", "_transform_news_section", "_transform_watch_and_check", "_enhance_dense_paragraphs",
    "_hoist_conclusion_hero",
)
_PAPER_CN_TERM_SUBS = tuple(
    (re.compile(pat, flags), repl) for pat, repl, flags in (
        (r"\bmkt_state3\s*=", "大盘多空周期：", re.I), (r"D\s*[·•]\s*NON_MAINLINE\b", "D级·非主线", re.I),
        (r"\bNON_MAINLINE\b", "非主线", re.I), (r"C\s*[·•]\s*(?:BROKEN_EXIT|TRUE_BROKEN|BROKEN)\b", "C级·破位走坏", re.I),
        (r"\b(?:BROKEN_EXIT|TRUE_BROKEN|BROKEN)\b", "破位走坏", re.I), (r"\bCROWDED_WARN\b", "高位拥挤预警", re.I),
        (r"\bACCELERATING\b", "加速主升", re.I), (r"\bMAIN_UP\b", "主升期", re.I), (r"\bESTABLISHED\b", "趋势确立", re.I),
        (r"\bBENIGN_PULLBACK\b", "良性分歧", re.I), (r"\bEMERGING\b", "右侧萌芽", re.I),
        (r"\bPASSIVE_FADED_D\b", "缩量退潮", re.I), (r"\bTTL\s*(\d+)\s*天", r"有效期 \1 天", re.I),
        (r"\bINDEX_PRICE_BELOW\b", "指数跌破", 0), (r"\bINDEX_PCT_BELOW\b", "指数跌幅超", 0),
        (r"\bPRICE_BELOW\b", "股价跌破", 0), (r"\bPRICE_ABOVE\b", "股价突破", 0),
        (r"\bMA_BELOW\b", "跌破均线", 0), (r"\bMA_ABOVE\b", "站上均线", 0), (r"\bLINE_BELOW\b", "跌破趋势线", 0),
        (r"\bCHANGE_PCT\b", "涨跌幅达", 0), (r"\bREVERSE_T_DEVIATION\b", "分时偏离反做差价", 0),
        (r"\bLINE_TOUCH_HOLD\b", "回踩趋势线企稳", 0), (r"\bPRICE_TOUCH_HOLD\b", "回踩关键价企稳", 0),
        (r"\bPULLBACK_MA\b", "回踩均线观察", 0), (r"\bPULLBACK_KEYK\b", "回踩关键K线", 0),
        (r"\bAMV_LEVEL_BELOW\b", "活跃市值跌破", 0), (r"\bAMV_MA_GAP_BELOW\b", "活跃市值均线乖离低于", 0),
        (r"\bBREADTH_UP_BELOW\b", "上涨家数低于", 0),
    )
)


_render_module = lambda: load_sibling_module(__file__, __package__ or "", "review", "render")
_md2html = lambda: _render_module()._md2html()


def _resolve_report_css_path() -> str:
    if REPORT_CSS_PATH and os.path.isfile(REPORT_CSS_PATH):
        return REPORT_CSS_PATH
    if REPORT_CSS_PATH == _DEFAULT_REPORT_CSS_PATH and os.path.isfile(_LOCAL_REPORT_CSS_PATH):
        return _LOCAL_REPORT_CSS_PATH
    return REPORT_CSS_PATH


def _paper_scope_css():
    mod, resolved = sys.modules[__name__], _resolve_report_css_path()
    owner = mod if resolved == mod.REPORT_CSS_PATH else types.SimpleNamespace(
        REPORT_CSS_PATH=resolved, _PAPER_SHIELD=mod._PAPER_SHIELD, _md2html=mod._md2html)
    return _CSS._paper_scope_css(owner=owner)


def _normalize_md_terms_cn(md_text: str) -> str:
    out = []
    for ln in str(md_text or "").splitlines():
        if "**关键数**" not in ln:
            for pat, repl in _PAPER_CN_TERM_SUBS:
                ln = pat.sub(repl, ln)
        out.append(ln)
    return "\n".join(out)


def _paper_pipeline(md_text, md_dir):
    if (m := _md2html()) is None:
        raise RuntimeError("md2html 不可用")
    title, _date, full = m.convert_md_to_html(_normalize_md_terms_cn(md_text), "")
    mh, doc = re.search(r'<header class="masthead">[\s\S]*?</header>', full), re.search(r'<main class="doc">([\s\S]*?)</main>', full)
    if not mh or not doc:
        raise RuntimeError("纸面管线未产出 masthead/doc")
    foot = re.search(r'<footer class="colophon">[\s\S]*?</footer>', full)
    return (title, mh.group(0).replace("<i>DAILY REVIEW</i>", "<i>每日复盘</i>"),
            _render_module()._sanitize_html(_inline_svg_paper(doc.group(1).strip(), md_dir)),
            (foot.group(0) if foot else "").replace("OFFLINE · NO-JS · report-builder v2", "本地离线直读 · 每日复盘纸面版"))


def render_paper(pick) -> dict:
    try:
        with open(pick.path, encoding="utf-8") as f:
            md_text = f.read()
    except OSError as exc:
        raise RuntimeError(f"复盘 MD 读取失败: {type(exc).__name__}: {exc}") from exc
    if not (css := _paper_scope_css()):
        raise RuntimeError("纸面 CSS 派生失败（report.css 缺失或作用域自检未过）")
    title, masthead, html, footer = _paper_pipeline(md_text, os.path.dirname(pick.path))
    for fn_name in _PIPELINE_STEPS:
        html = globals()[fn_name](html)
    return {"date": pick.date, "file": os.path.basename(pick.path), "title": title or os.path.basename(pick.path),
            "html": html, "masthead": masthead, "footer": footer, "css": css, "paper": True,
            "mtime_ns": pick.mtime_ns, "charts": {"swimlane": None, "track": None}}
