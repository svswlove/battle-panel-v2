# -*- coding: utf-8 -*-
"""app/plugins/review/review_chart.py · 复盘 Tab 图表/卡片模板服务端装配门面。"""
from __future__ import annotations

import os
import sys
import threading
from collections import OrderedDict
from contextvars import ContextVar
from datetime import datetime as _dt
from typing import Any

from app.core import paths as core_paths  # noqa: E402
from app.core.paths import DATA_DIR, PANEL_DIR, SUMMER_TOOLS_DIR, WS as WORKSPACE  # noqa: E402
from app.shared.plugin_kit import load_sibling_module

_MD = load_sibling_module(__file__, __package__ or "", "review", "chart_md")
_BK = load_sibling_module(__file__, __package__ or "", "review", "chart_books")
_ASM = load_sibling_module(__file__, __package__ or "", "review", "chart_assemble")

_CTX_VAR: ContextVar[Any] = ContextVar("review_chart_ctx", default=None)
_DEFAULT_CTX: Any = None


def bind_ctx(ctx: Any) -> None:
    """绑定插件上下文（由 review.backend.register(ctx) 在装载时注入）。"""
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx


def _active_ctx() -> Any:
    return _CTX_VAR.get() or _DEFAULT_CTX


TEMPERATURE_FILE = os.path.join(SUMMER_TOOLS_DIR, "temperature_data", "temperature_latest.json")
TRACK_DB = os.path.join(DATA_DIR, "track_pool.db")
REAL_ACCOUNT_FILE = os.path.join(PANEL_DIR, "real_account.json")
PAPER_ACCOUNT_FILE = str(core_paths.PAPER_STATE_DIR / "paper_account.json")
QMT_CACHE_FILE = os.path.join(PANEL_DIR, "real_positions.json")
ALL_A_FILE = os.path.join(PANEL_DIR, "all_a_latest.json")
TEMP_RETIRED_AT = "2026-11-06"

INDEX_CARDS = [
    ("880008.SH", "全A"), ("000001.SH", "上证"), ("399001.SZ", "深成"), ("399006.SZ", "创业板"),
    ("000688.SH", "科创50"), ("000300.SH", "沪深300"), ("000905.SH", "中证500"), ("000852.SH", "中证1000"),
]
LAYER_LABEL = {
    "L0_market": "大盘 · 多头家数", "L1_sector_L2": "板块 L2", "L1_sector_L3": "板块 L3",
    "L1_sector_CONCEPT": "板块 CONCEPT", "L2_holdings": "个股 · 持仓样本",
}
SCENARIO_LAYER_CN = {"discipline": "纪律", "sentiment": "情绪", "selection": "选股", "news": "消息", "market": "大盘"}
SCENARIO_OPEN_DEFAULT = ["纪律", "情绪"]
TEMP_DIM_REF = {"估值": "唯此卡有数", "量能": "成交额见明细卡", "趋势": "距MA20 见全A卡", "情绪": "宽度见上条"}

CACHE_MAX = 4
_cache_lock = threading.Lock()
_cache: "OrderedDict[tuple, dict]" = OrderedDict()
_idx_series_cache: "OrderedDict[tuple, list]" = OrderedDict()
_idx_series_cache_lock = threading.Lock()
_IDX_SERIES_MAX_KEY = 64


class ReviewChartError(Exception):
    """复盘图表装配失败（MD 缺失关键结构 / 源读取异常）——调用方降级到纸面路径。"""


_read_json = _MD._read_json
_real_book = _BK._real_book
_paper_book = _BK._paper_book
_qmt_degraded = _BK._qmt_degraded
_key_nums = _BK._key_nums
backfill_ladder_codes = _BK.backfill_ladder_codes


def parse_md(md_text: str, date: str) -> dict:
    return _MD.parse_md(md_text, date, err_cls=ReviewChartError)


def assemble(md_text: str, date: str, md_rel: str) -> dict:
    return _ASM.assemble(md_text, date, md_rel, R=sys.modules[__name__])


def _stat_sig(path):
    try:
        st = os.stat(path)
        return (path, st.st_mtime_ns, st.st_size)
    except OSError:
        return (path, -1, -1)


def _index_series_cached(code, n):
    ctx = _active_ctx()
    if ctx is None:
        return []
    key = (str(code), int(n), _dt.now().strftime("%Y%m%d%H%M"))
    with _idx_series_cache_lock:
        if (hit := _idx_series_cache.get(key)) is not None:
            _idx_series_cache.move_to_end(key)
            return hit
    bars = ctx.quotes.index_daily_bars(code, int(n))
    rows = [(b["date8"], b["o"], b["h"], b["l"], b["c"], b.get("amount")) for b in bars]
    with _idx_series_cache_lock:
        _idx_series_cache[key] = rows
        _idx_series_cache.move_to_end(key)
        while len(_idx_series_cache) > _IDX_SERIES_MAX_KEY:
            _idx_series_cache.popitem(last=False)
    return rows


def _sources_fingerprint(date8):
    paths = [
        os.path.join(PANEL_DIR, "amv_regime_latest.json"),
        os.path.join(PANEL_DIR, "amv_breadth_latest.json"),
        os.path.join(PANEL_DIR, "sector_temp_latest.json"),
        REAL_ACCOUNT_FILE, PAPER_ACCOUNT_FILE, QMT_CACHE_FILE,
        os.path.join(PANEL_DIR, "hyp_ledger.json"),
        os.path.join(PANEL_DIR, f"review_six_cells_{date8}.json"),
        os.path.join(PANEL_DIR, f"sector_ladder_{date8}.json"),
        os.path.join(PANEL_DIR, f"sector_anomaly_{date8}.json"),
        TEMPERATURE_FILE, str(core_paths.db_path("track_pool.db") or TRACK_DB),
        os.path.join(PANEL_DIR, "position_cap_latest.json"),
        ALL_A_FILE,
    ]
    return tuple(_stat_sig(p) for p in paths)


def build(pick, ctx=None):
    token = _CTX_VAR.set(ctx) if ctx is not None else None
    try:
        try:
            with open(pick.path, encoding="utf-8") as f:
                md_text = f.read()
        except OSError as e:
            raise ReviewChartError(f"复盘 MD 不可读：{e}") from e
        md_rel = os.path.relpath(pick.path, WORKSPACE).replace(os.sep, "/")
        data = assemble(md_text, pick.date, md_rel)
        data["file"], data["mtime_ns"] = os.path.basename(pick.path), pick.mtime_ns
        return backfill_ladder_codes(data)
    finally:
        if token is not None:
            _CTX_VAR.reset(token)


def build_cached(pick, ctx=None):
    token = _CTX_VAR.set(ctx) if ctx is not None else None
    try:
        key = (pick.path, pick.mtime_ns, pick.size, _sources_fingerprint(pick.date.replace("-", "")))
        with _cache_lock:
            if (hit := _cache.get(key)) is not None:
                _cache.move_to_end(key)
                out = dict(hit)
                out["cache"] = "hit"
                return out
        data = build(pick, ctx=ctx)
        out = dict(data)
        out["cache"] = "miss"
        with _cache_lock:
            _cache[key] = dict(out)
            _cache.move_to_end(key)
            while len(_cache) > CACHE_MAX:
                _cache.popitem(last=False)
        return out
    finally:
        if token is not None:
            _CTX_VAR.reset(token)


def reset_cache():
    with _cache_lock:
        _cache.clear()
