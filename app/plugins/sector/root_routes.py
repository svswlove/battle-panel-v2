# -*- coding: utf-8 -*-
"""sector 插件根路径兼容路由入口（mount via backend.root_entry）。

数据只经 `ctx.db_read` / `ctx.panel_json` / `ctx.lib` / `ctx.quotes` 取得；
卡片/指数图表见 `cards.py`，盘中轨迹/健康/ETF 映射见 `track.py`。
"""
from __future__ import annotations

import sys
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query

from app.shared.plugin_kit import load_sibling_module

_cards = load_sibling_module(__file__, __package__ or "", "sector", "cards")
_track = load_sibling_module(__file__, __package__ or "", "sector", "track")

AMV_DB = _cards._store.AMV_DB
SMA_LIB = _cards.SMA_LIB
INDICATOR_LIB = _cards.INDICATOR_LIB
TRACK_PANEL = _track.TRACK_PANEL
ETF_PANEL = _track.ETF_PANEL
TEMPERATURE_JSON = _track.TEMPERATURE_JSON
LEVELS = _cards._store.LEVELS
CARD_TOP_W, CARD_TOP_H = _cards.CARD_TOP_W, _cards.CARD_TOP_H
CARD_BOT_W, CARD_BOT_H = _cards.CARD_BOT_W, _cards.CARD_BOT_H
SPARK_W, SPARK_H = _cards.SPARK_W, _cards.SPARK_H
AUCTION = _track.AUCTION
STALE_SECONDS = _track.STALE_SECONDS
IDX_CODES = _track.IDX_CODES
IDX_CACHE_TTL = _track.IDX_CACHE_TTL
_IDX_LOCK = _track._IDX_LOCK
_IDX_CACHE = _track._IDX_CACHE
ETF_SKELETON = _track.ETF_SKELETON
MA_N = _cards.MA_N

_mk = _cards._mk
_finite = _cards.is_finite
_digits = _cards.digits6
_rolling_ma = _cards._rolling_ma
build_sector_card = _cards.build_sector_card
build_sector_spark = _cards.build_sector_spark
build_sector_amv = _cards.build_sector_amv
build_sector_kline = _cards.build_sector_kline
build_sector_intraday = _track.build_sector_intraday
build_backfill_status = _track.build_backfill_status
build_health = _track.build_health
build_etf_sector_map = _track.build_etf_sector_map


def _owner() -> Any:
    return sys.modules[__name__]


def _track_stale(last_ts: Any, now: Optional[Any] = None) -> tuple:
    return _track._track_stale(last_ts, now=now)


def idx_series_map(ctx: Any, date8: str) -> Dict[str, List[tuple]]:
    return _track.idx_series_map(ctx, date8, owner=_owner())


def fill_idx_chg(ctx: Any, snaps: Any, date8: str,
                 today8: Optional[str] = None) -> List[Dict[str, Any]]:
    return _track.fill_idx_chg(ctx, snaps, date8, today8=today8, owner=_owner())


def build_sector_track(ctx: Any, date: Any) -> Dict[str, Any]:
    return _track.build_sector_track(ctx, date, owner=_owner())


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/sector_card.json")
    def sector_card(codes: str = Query(default=""), level: str = Query(default="L2"),
                    days: str = Query(default="60"), win: str = Query(default="5")) -> Dict[str, Any]:
        return build_sector_card(ctx, codes, level, days, win)

    @router.get("/sector_spark.json")
    def sector_spark(codes: str = Query(default=""), days: str = Query(default="60"),
                     level: str = Query(default="L2")) -> Dict[str, Any]:
        return build_sector_spark(ctx, codes, days, level)

    @router.get("/sector_intraday.json")
    def sector_intraday(codes: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_intraday(ctx, codes)

    @router.get("/sector_track.json")
    def sector_track(date: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_track(ctx, date)

    @router.get("/sector_track_backfill_status")
    def sector_track_backfill_status() -> Dict[str, Any]:
        return build_backfill_status(ctx)

    @router.get("/sector/health")
    def sector_health() -> Dict[str, Any]:
        return build_health(ctx)

    @router.get("/etf_sector_map.json")
    def etf_sector_map() -> Dict[str, Any]:
        return build_etf_sector_map(ctx)

    @router.get("/sector_amv/{code}")
    def sector_amv(code: str, days: int = Query(default=120)) -> Dict[str, Any]:
        return build_sector_amv(ctx, code, days)

    @router.get("/sector_kline/{code}")
    def sector_kline(code: str, limit: int = Query(default=240)) -> Dict[str, Any]:
        return build_sector_kline(ctx, code, limit)

    return router
