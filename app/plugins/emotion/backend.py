# -*- coding: utf-8 -*-
"""emotion 插件后端：情绪连续打分 v2.0（只读，不写生产数据源）。"""
from __future__ import annotations

from typing import Any, Callable, Dict

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from app.shared.plugin_kit import load_sibling_module

source = load_sibling_module(__file__, __package__ or "", "emotion", "source")

REFRESH_HINT = "检查 data/track_pool.db::kline 日线与 data/stock_names.json（或旧库 sentiment ts='close' 行）是否已就位"
_META_PAYLOAD_KEYS = (
    "asof", "n_trade_dates", "window", "is_live", "live_phase", "live_time",
    "live_progress", "live_early", "premium", "preopen_premium", "promotion", "checks", "caliber",
)
_META_TODAY_KEYS = ("score", "band", "stage", "promotions_detail")


def register(ctx) -> APIRouter:
    router = APIRouter()

    def _with_db(fn: Callable[..., Any], **kw: Any) -> Any:
        conn = ctx.db_read("track_pool.db")
        try:
            return fn(conn, ctx=ctx, **kw)
        finally:
            conn.close()

    reg_hook = getattr(ctx, "register_hook", None)
    if callable(reg_hook):
        reg_hook("emotion.daily_history", lambda min_days=260: _with_db(source.load_daily_history, min_days=min_days))
        reg_hook("emotion.prewarm_replay", lambda wm8, history_days=200: _with_db(source.prewarm_replay, wm8=wm8, history_days=history_days))
        reg_hook("emotion.clear_replay_cache", source.clear_cache)

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        p = _with_db(source.build_payload, history_days=0)
        today = p.get("today") or {}
        return {
            "ok": True, "hint": REFRESH_HINT,
            **{k: p.get(k) for k in _META_PAYLOAD_KEYS},
            **{k: today.get(k) for k in _META_TODAY_KEYS},
        }

    @router.get("/payload")
    def payload(history_days: int = Query(60, ge=1, le=400)) -> Any:
        data = _with_db(source.build_payload, history_days=history_days)
        if not data.get("today"):
            return JSONResponse({"error": "emotion: no valid kline or close sentiment rows", "hint": REFRESH_HINT}, status_code=503)
        return data

    return router
