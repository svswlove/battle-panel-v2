# -*- coding: utf-8 -*-
"""kline 插件根路径路由（`/api/*` 兼容层，委托给拆分后的 kline 子模块）。"""
from __future__ import annotations

import os, sys
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple
from fastapi import APIRouter, Query
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_IX = load_sibling_module(__file__, __package__ or "", "kline", "index_bars")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")
_SP = load_sibling_module(__file__, __package__ or "", "kline", "sparks")
_I = load_sibling_module(__file__, __package__ or "", "kline", "intraday")
_Q = load_sibling_module(__file__, __package__ or "", "kline", "quote5")
_F10 = load_sibling_module(__file__, __package__ or "", "kline", "f10_brief")

_DEFAULT_CTX: Any = None
KLINE_VERSION, INTRADAY_VERSION = _C.KLINE_VERSION, _C.INTRADAY_VERSION
KLINE_LIMIT_DEFAULT, KLINE_LIMIT_MIN, KLINE_LIMIT_MAX = _C.KLINE_LIMIT_DEFAULT, _C.KLINE_LIMIT_MIN, _C.KLINE_LIMIT_MAX
SESSION_START, SESSION_END, LOCAL_DAILY_DB = _C.SESSION_START, _C.SESSION_END, _C.LOCAL_DAILY_DB
LOCAL_DAILY_ON = os.environ.get("PANEL_KLINE_LOCAL", "0") == "1"
FACTOR_HEALTH_UNEXPLAINED_MAX = _LD.FACTOR_HEALTH_UNEXPLAINED_MAX
MF_RECORDS_DEFAULT, MF_RECORDS_PAGED = _D.MF_RECORDS_DEFAULT, _D.MF_RECORDS_PAGED
_THS_WEEK_MEMO: Dict[Any, Tuple[float, Optional[List[Dict[str, Any]]]]] = _IX._THS_WEEK_MEMO
_sparks_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_INTRADAY_DISK_VER = 2

_slots, _yellow_white, _avg_price, _elapsed_minutes = _C._slots, _C._yellow_white, _I._avg_price, _Q._elapsed_minutes
_amv_map, _amv_series_out, _is_index_like = _D._amv_map, _D._amv_series_out, _LD._is_index_like
is_index_kline_code, _index_kline_rows = _IX.is_index_kline_code, _IX._index_kline_rows
build_mf, build_kline_bg, build_f10_brief = _D.build_mf, _SP.build_kline_bg, _F10.build_f10_brief
build_intraday_multi = _I.build_intraday_multi_root

def _self() -> Any: return sys.modules[__name__]
def _own(fn: Any, **extra: Any) -> Any: return lambda *a, **kw: fn(*a, owner=_self(), **extra, **kw)

def bind_ctx(ctx: Any) -> None:
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx

_local_eligible = _own(_LD._local_eligible)
_factor_health_bad = _own(_LD._factor_health_bad)
_local_daily_bars = _own(_LD._local_daily_bars)
_local_daily_with_topup = _own(_LD._local_daily_with_topup)
build_factor_health = _own(_LD.build_factor_health)
build_index_kline = _own(_IX.build_index_kline, payload_fn=_D._kline_payload)
build_kline = _own(_D.build_kline)
build_kline_sparks = _own(_SP.build_kline_sparks)

def _index_expected_latest_date8(today8: str, now: Optional[datetime] = None, ctx: Any = None) -> str:
    return _IX._index_expected_latest_date8(today8, now=now, ctx=ctx, default_ctx=_DEFAULT_CTX)

def build_intraday(ctx: Any, ts_code: str, date: Optional[str] = None, refresh: bool = False) -> Dict[str, Any]:
    if str(ts_code or "").strip().lower() in ("", "null", "undefined", "none"):
        return {
            "version": "intraday-" + INTRADAY_VERSION, "code": None, "date": None, "adj": "front",
            "stale": True, "vol_unit": "股", "source": "none", "ok": False, "reason": "empty_code",
            "prev_close": None, "session": _I._session(_slots()), "auction": [], "points": [], "count": 0, "date_fallback": False,
        }
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday(ctx, ts_code, date=date, plugin_mode=False, refresh=refresh)
    code = _C._to_ts(ctx, ts_code)
    glb = _C._glb(ctx, code) if code else ""
    postclose = _C._is_postclose(ctx) and (not _C._is_sim_replay(ctx))
    today8 = _C._cache_date8(ctx) if postclose else _C._sim_now(ctx).strftime("%Y%m%d")
    cache_name = f"intraday_root_{glb}_{today8}" if (code and postclose and not str(date or "").strip()) else ""
    if cache_name and not refresh:
        cached = _I._disk_read(ctx, cache_name, _INTRADAY_DISK_VER, today8)
        if cached and cached.get("count") and cached.get("date") == today8 and not cached.get("date_fallback"):
            return cached
    payload, resolved, fallback, points = _I.build_intraday_root_core(ctx, ts_code, date, today8, refresh=refresh)
    if postclose and cache_name and points and not fallback and resolved == today8:
        _I._disk_write(ctx, cache_name, _INTRADAY_DISK_VER, today8, payload)
    return payload

def build_quote5(ctx: Any, ts_code: str) -> Dict[str, Any]: return _Q.build_quote5(ctx, ts_code, include_ok=False)
def build_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None) -> Dict[str, Any]: return _Q.build_volume_profile(ctx, ts_code, until=until, plugin_mode=False)
def build_volume_ticks(ctx: Any, ts_code: str) -> Dict[str, Any]: return _Q.build_volume_ticks(ctx, ts_code, plugin_mode=False)

def register_root(ctx: Any) -> APIRouter:
    bind_ctx(ctx)
    router = APIRouter()

    @router.get("/kline/{ts_code}")
    def kline(ts_code: str, period: str = Query(default="d"), limit: int = Query(default=KLINE_LIMIT_DEFAULT),
              before: Optional[str] = Query(default=None), refresh: int = Query(default=0),
              mf_lookback: Optional[int] = Query(default=None), include_mf: int = Query(default=1),
              include_chips_meta: int = Query(default=0)) -> Dict[str, Any]:
        return build_kline(ctx, ts_code, period=period, limit=limit, before=before, mf_lookback=mf_lookback, refresh=bool(refresh), include_mf=bool(include_mf), include_chips_meta=bool(include_chips_meta))

    @router.get("/kline_bg/{ts_code}")
    def kline_bg(ts_code: str, mode: str = Query(default="l2")) -> Dict[str, Any]: return build_kline_bg(ctx, ts_code, mode=mode)

    @router.get("/health/factor")
    def health_factor() -> Dict[str, Any]: return build_factor_health(ctx)

    @router.get("/intraday/{ts_code}")
    def intraday(ts_code: str, date: Optional[str] = Query(default=None), refresh: int = Query(default=0)) -> Dict[str, Any]:
        return build_intraday(ctx, ts_code, date=date, refresh=bool(refresh))

    @router.get("/intraday_multi/{ts_code}")
    def intraday_multi(ts_code: str, days: Optional[int] = Query(default=None), end: Optional[str] = Query(default=None),
                       before: Optional[str] = Query(default=None), after: Optional[str] = Query(default=None),
                       refresh: int = Query(default=0)) -> Dict[str, Any]:
        return build_intraday_multi(ctx, ts_code, days=days, end=end, before=before, after=after, refresh=bool(refresh))

    @router.get("/quote5/{ts_code}")
    def quote5(ts_code: str) -> Dict[str, Any]: return build_quote5(ctx, ts_code)

    @router.get("/volume_profile/{ts_code}")
    def volume_profile(ts_code: str, until: Optional[str] = Query(default=None)) -> Dict[str, Any]: return build_volume_profile(ctx, ts_code, until=until)

    @router.get("/volume_ticks/{ts_code}")
    def volume_ticks(ts_code: str) -> Dict[str, Any]: return build_volume_ticks(ctx, ts_code)

    @router.get("/f10_brief/{ts_code}")
    def f10_brief(ts_code: str, force: int = Query(default=0)) -> Dict[str, Any]: return build_f10_brief(ctx, ts_code, force=bool(force))

    @router.get("/f10_brief/{ts_code}/quick")
    def f10_brief_quick(ts_code: str, force: int = Query(default=0)) -> Dict[str, Any]: return _F10.build_f10_quick(ctx, ts_code)

    return router

register = register_root
