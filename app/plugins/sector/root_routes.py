# -*- coding: utf-8 -*-
"""sector 插件根路径兼容路由入口（mount via backend.root_entry）。"""
from __future__ import annotations

import sys
from typing import Any, Callable, Dict

from fastapi import APIRouter

from app.shared.plugin_kit import load_sibling_module

_cards, _track = (load_sibling_module(__file__, __package__ or "", "sector", n) for n in ("cards", "track"))

AMV_DB, LEVELS = _cards._store.AMV_DB, _cards._store.LEVELS
SMA_LIB, INDICATOR_LIB, MA_N = _cards.SMA_LIB, _cards.INDICATOR_LIB, _cards.MA_N
CARD_TOP_W, CARD_TOP_H, CARD_BOT_W, CARD_BOT_H = _cards.CARD_TOP_W, _cards.CARD_TOP_H, _cards.CARD_BOT_W, _cards.CARD_BOT_H
SPARK_W, SPARK_H = _cards.SPARK_W, _cards.SPARK_H
TRACK_PANEL, ETF_PANEL, TEMPERATURE_JSON = _track.TRACK_PANEL, _track.ETF_PANEL, _track.TEMPERATURE_JSON
AUCTION, STALE_SECONDS, IDX_CODES, IDX_CACHE_TTL = _track.AUCTION, _track.STALE_SECONDS, _track.IDX_CODES, _track.IDX_CACHE_TTL
_IDX_LOCK, _IDX_CACHE, ETF_SKELETON = _track._IDX_LOCK, _track._IDX_CACHE, _track.ETF_SKELETON

_mk, _finite, _digits, _rolling_ma = _cards._mk, _cards.is_finite, _cards.digits6, _cards._rolling_ma
build_sector_card, build_sector_spark = _cards.build_sector_card, _cards.build_sector_spark
build_sector_amv, build_sector_kline = _cards.build_sector_amv, _cards.build_sector_kline
build_sector_intraday, build_backfill_status = _track.build_sector_intraday, _track.build_backfill_status
build_health, build_etf_sector_map, _track_stale = _track.build_health, _track.build_etf_sector_map, _track._track_stale


def _bind(fn: Callable[..., Any]) -> Callable[..., Any]:
    return lambda *a, **k: fn(*a, owner=sys.modules[__name__], **k)


idx_series_map, fill_idx_chg, build_sector_track = _bind(_track.idx_series_map), _bind(_track.fill_idx_chg), _bind(_track.build_sector_track)


def register_root(ctx: Any) -> APIRouter:
    router = APIRouter()
    router.add_api_route("/etf_sector_map.json", lambda: build_etf_sector_map(ctx), methods=["GET"])
    return router
