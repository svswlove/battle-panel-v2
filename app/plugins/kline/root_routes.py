# -*- coding: utf-8 -*-
"""kline 插件根路径路由（`/api/*` 兼容层，委托给拆分后的 kline 子模块）。"""
from __future__ import annotations

import os
import sys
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
KLINE_VERSION = _C.KLINE_VERSION
INTRADAY_VERSION = _C.INTRADAY_VERSION
KLINE_LIMIT_DEFAULT = _C.KLINE_LIMIT_DEFAULT
KLINE_LIMIT_MIN = _C.KLINE_LIMIT_MIN
KLINE_LIMIT_MAX = _C.KLINE_LIMIT_MAX
SESSION_START = _C.SESSION_START
SESSION_END = _C.SESSION_END

LOCAL_DAILY_DB = _C.LOCAL_DAILY_DB
LOCAL_DAILY_ON = os.environ.get("PANEL_KLINE_LOCAL", "0") == "1"
FACTOR_HEALTH_UNEXPLAINED_MAX = _LD.FACTOR_HEALTH_UNEXPLAINED_MAX
MF_RECORDS_DEFAULT = _D.MF_RECORDS_DEFAULT
MF_RECORDS_PAGED = _D.MF_RECORDS_PAGED

_THS_WEEK_MEMO: Dict[Any, Tuple[float, Optional[List[Dict[str, Any]]]]] = _IX._THS_WEEK_MEMO
_sparks_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_INTRADAY_DISK_VER = 2

_slots = _C._slots
_yellow_white = _C._yellow_white
_avg_price = _I._avg_price
_elapsed_minutes = _Q._elapsed_minutes
_amv_map = _D._amv_map
_amv_series_out = _D._amv_series_out
_is_index_like = _LD._is_index_like
is_index_kline_code = _IX.is_index_kline_code
_index_kline_rows = _IX._index_kline_rows
build_mf = _D.build_mf
build_kline_bg = _SP.build_kline_bg
build_f10_brief = _F10.build_f10_brief


def _self() -> Any:
    return sys.modules[__name__]


def bind_ctx(ctx: Any) -> None:
    """绑定最近一次挂载的 PluginContext，供无显式 ctx 的日历辅助函数使用。"""
    global _DEFAULT_CTX
    _DEFAULT_CTX = ctx


def _local_eligible(ts_code: str) -> bool:
    return _LD._local_eligible(ts_code, owner=_self())


def _factor_health_bad(ctx: Any) -> set:
    return _LD._factor_health_bad(ctx, owner=_self())


def _local_daily_bars(ctx: Any, code: str, want: int) -> Optional[List[Dict[str, Any]]]:
    return _LD._local_daily_bars(ctx, code, want, owner=_self())


def _local_daily_with_topup(ctx: Any, code: str, glb: str, period_key: str,
                            want: int, adjust: Optional[str]) -> Optional[Tuple[List[Dict[str, Any]], str]]:
    return _LD._local_daily_with_topup(ctx, code, glb, period_key, want, adjust, owner=_self())


def build_factor_health(ctx: Any) -> Dict[str, Any]:
    return _LD.build_factor_health(ctx, owner=_self())


def _index_expected_latest_date8(today8: str, now: Optional[datetime] = None, ctx: Any = None) -> str:
    return _IX._index_expected_latest_date8(today8, now=now, ctx=ctx, default_ctx=_DEFAULT_CTX)


def build_index_kline(ctx: Any, ts_code: str, period: str = "d",
                      limit: Any = KLINE_LIMIT_DEFAULT,
                      before: Optional[str] = None,
                      today8: Optional[str] = None,
                      now: Optional[datetime] = None) -> Dict[str, Any]:
    return _IX.build_index_kline(ctx, ts_code, period=period, limit=limit, before=before,
                                 today8=today8, now=now, owner=_self(), payload_fn=_D._kline_payload)


def build_kline(ctx: Any, ts_code: str, period: str = "d", limit: Any = KLINE_LIMIT_DEFAULT,
                before: Optional[str] = None, mf_lookback: Any = None,
                refresh: bool = False, include_mf: bool = True,
                include_chips_meta: bool = False) -> Dict[str, Any]:
    return _D.build_kline(ctx, ts_code, period=period, limit=limit, before=before,
                          mf_lookback=mf_lookback, refresh=refresh,
                          include_mf=include_mf, include_chips_meta=include_chips_meta,
                          owner=_self())


def build_kline_sparks(ctx: Any, codes: Sequence[str], tail: Any = 45, limit: Any = 160,
                       ohlcv: Any = False) -> Dict[str, Any]:
    return _SP.build_kline_sparks(ctx, codes, tail=tail, limit=limit, ohlcv=ohlcv, owner=_self())


def build_intraday(ctx: Any, ts_code: str, date: Optional[str] = None,
                   refresh: bool = False) -> Dict[str, Any]:
    """当日分时（旧端 `/api/intraday/{ts_code}` 形状 + 盘后当日落盘守门）。"""
    raw_code = str(ts_code or "").strip().lower()
    if raw_code in ("", "null", "undefined", "none"):
        slots = _slots()
        return {
            "version": "intraday-" + INTRADAY_VERSION, "code": None, "date": None,
            "adj": "front", "stale": True, "vol_unit": "股", "source": "none",
            "ok": False, "reason": "empty_code", "prev_close": None,
            "session": {"start": SESSION_START, "end": SESSION_END, "slots": slots, "slot_count": len(slots)},
            "auction": [], "points": [], "count": 0, "date_fallback": False,
        }
    if _GB.is_global_kline_code(ctx, ts_code):
        return _GB.build_global_intraday(ctx, ts_code, date=date, plugin_mode=False, refresh=refresh)
    code = _C._to_ts(ctx, ts_code)
    glb = _C._glb(ctx, code) if code else ""
    in_replay = _C._is_sim_replay(ctx)
    postclose = _C._is_postclose(ctx) and (not in_replay)
    today8 = _C._cache_date8(ctx) if postclose else _C._sim_now(ctx).strftime("%Y%m%d")
    cache_name = ""
    if code and postclose and not str(date or "").strip():
        cache_name = "intraday_root_%s_%s" % (glb, today8)
        if not refresh:
            try:
                hit = ctx.cache_read(cache_name)
            except Exception:  # noqa: BLE001
                hit = None
            if isinstance(hit, dict) and hit.get("v") == _INTRADAY_DISK_VER and hit.get("date8") == today8:
                cached = hit.get("payload")
                if (isinstance(cached, dict) and cached.get("count")
                        and cached.get("date") == today8 and not cached.get("date_fallback")):
                    return cached
    payload, resolved, fallback, points = _I.build_intraday_root_core(ctx, ts_code, date, today8, refresh=refresh)
    if postclose and cache_name and points and not fallback and resolved == today8:
        try:
            ctx.cache_write(cache_name, {"v": _INTRADAY_DISK_VER, "date8": today8, "payload": payload})
        except Exception:  # noqa: BLE001
            pass
    return payload


def build_intraday_multi(ctx: Any, ts_code: str, days: Any = None,
                         end: Optional[str] = None, before: Optional[str] = None,
                         after: Optional[str] = None,
                         refresh: bool = False) -> Dict[str, Any]:
    return _I.build_intraday_multi_root(ctx, ts_code, days=days, end=end, before=before,
                                        after=after, refresh=refresh)


def build_quote5(ctx: Any, ts_code: str) -> Dict[str, Any]:
    return _Q.build_quote5(ctx, ts_code, include_ok=False)


def build_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None) -> Dict[str, Any]:
    return _Q.build_volume_profile(ctx, ts_code, until=until, plugin_mode=False)


def build_volume_ticks(ctx: Any, ts_code: str) -> Dict[str, Any]:
    return _Q.build_volume_ticks(ctx, ts_code, plugin_mode=False)


def register_root(ctx: Any) -> APIRouter:
    """注册 K 线域根路径端点（`/api/<path>`）。"""
    bind_ctx(ctx)
    router = APIRouter()

    @router.get("/kline/{ts_code}")
    def kline(ts_code: str, period: str = Query(default="d"),
              limit: int = Query(default=KLINE_LIMIT_DEFAULT),
              before: Optional[str] = Query(default=None),
              refresh: int = Query(default=0),
              mf_lookback: Optional[int] = Query(default=None),
              include_mf: int = Query(default=1),
              include_chips_meta: int = Query(default=0)) -> Dict[str, Any]:
        return build_kline(ctx, ts_code, period=period, limit=limit, before=before,
                           mf_lookback=mf_lookback, refresh=bool(refresh),
                           include_mf=bool(include_mf),
                           include_chips_meta=bool(include_chips_meta))

    @router.get("/kline_bg/{ts_code}")
    def kline_bg(ts_code: str, mode: str = Query(default="l2")) -> Dict[str, Any]:
        return build_kline_bg(ctx, ts_code, mode=mode)

    @router.get("/health/factor")
    def health_factor() -> Dict[str, Any]:
        return build_factor_health(ctx)

    @router.get("/intraday/{ts_code}")
    def intraday(ts_code: str, date: Optional[str] = Query(default=None),
                 refresh: int = Query(default=0)) -> Dict[str, Any]:
        return build_intraday(ctx, ts_code, date=date, refresh=bool(refresh))

    @router.get("/intraday_multi/{ts_code}")
    def intraday_multi(ts_code: str, days: Optional[int] = Query(default=None),
                       end: Optional[str] = Query(default=None), before: Optional[str] = Query(default=None),
                       after: Optional[str] = Query(default=None), refresh: int = Query(default=0)) -> Dict[str, Any]:
        return build_intraday_multi(ctx, ts_code, days=days, end=end, before=before,
                                    after=after, refresh=bool(refresh))

    @router.get("/quote5/{ts_code}")
    def quote5(ts_code: str) -> Dict[str, Any]:
        return build_quote5(ctx, ts_code)

    @router.get("/volume_profile/{ts_code}")
    def volume_profile(ts_code: str, until: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return build_volume_profile(ctx, ts_code, until=until)

    @router.get("/volume_ticks/{ts_code}")
    def volume_ticks(ts_code: str) -> Dict[str, Any]:
        return build_volume_ticks(ctx, ts_code)

    @router.get("/f10_brief/{ts_code}")
    def f10_brief(ts_code: str, force: int = Query(default=0)) -> Dict[str, Any]:
        return build_f10_brief(ctx, ts_code, force=bool(force))

    @router.get("/f10_brief/{ts_code}/quick")
    def f10_brief_quick(ts_code: str, force: int = Query(default=0)) -> Dict[str, Any]:
        return _F10.build_f10_quick(ctx, ts_code)

    return router


register = register_root
