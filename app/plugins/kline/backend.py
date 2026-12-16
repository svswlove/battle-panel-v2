# -*- coding: utf-8 -*-
"""kline 插件入口：`/api/p/kline/*` 端点与根路径 compat 转接。"""
from __future__ import annotations

import sys
from typing import Any, Dict, Optional, Sequence, Tuple
from fastapi import APIRouter, Query
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")
_SP = load_sibling_module(__file__, __package__ or "", "kline", "sparks")
_I = load_sibling_module(__file__, __package__ or "", "kline", "intraday")
_Q = load_sibling_module(__file__, __package__ or "", "kline", "quote5")
_f10 = load_sibling_module(__file__, __package__ or "", "kline", "f10")
_DNA = load_sibling_module(__file__, __package__ or "", "kline", "dna")
_TY = load_sibling_module(__file__, __package__ or "", "kline", "tianyan")
_root_routes = load_sibling_module(__file__, __package__ or "", "kline", "root_routes")

_sparks_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
AMV_DB, MAX_LIMIT, REGIME_LIB, NOTICE = _C.AMV_DB, _D.MAX_PLUGIN_LIMIT, _C.REGIME_LIB, _D.PLUGIN_NOTICE
_yellow_white, _avg_price, _intraday_slots = _C._yellow_white, _I._avg_price, _C._slots
_recent_ticks, _fmt_hhmmss, _elapsed_minutes = _Q._recent_ticks, _Q._fmt_hhmmss, _Q._elapsed_minutes
_INTRADAY_CACHE_VER = 2
build_bars, build_bg, build_intraday_multi = _D.build_bars, _D.build_bg, _I.build_intraday_multi_plugin
build_dna, build_tianyan, register_root = _DNA.build_dna, _TY.build_tianyan, _root_routes.register_root

def build_intraday(ctx: Any, ts_code: str) -> Dict[str, Any]: return _I.build_intraday_plugin(ctx, ts_code, cache_ver=_INTRADAY_CACHE_VER)
def build_quote5(ctx: Any, ts_code: str) -> Dict[str, Any]: return _Q.build_quote5(ctx, ts_code, include_ok=True)
def build_volume_profile(ctx: Any, ts_code: str, until: Optional[str] = None) -> Dict[str, Any]: return _Q.build_volume_profile(ctx, ts_code, until=until, plugin_mode=True)
def build_volume_ticks(ctx: Any, ts_code: str) -> Dict[str, Any]: return _Q.build_volume_ticks(ctx, ts_code, plugin_mode=True)
def build_kline_sparks(ctx: Any, codes: Sequence[str], tail: Any = 45, limit: Any = 160, ohlcv: Any = False) -> Dict[str, Any]:
    return _SP.build_kline_sparks(ctx, codes, tail=tail, limit=limit, ohlcv=ohlcv, owner=sys.modules[__name__])

def register(ctx: Any) -> APIRouter:
    if callable(reg := getattr(ctx, "register_hook", None)):
        reg("kline.f10_brief", _f10.f10_brief)
        reg("kline.f10_valuation_only", _f10.f10_valuation_only)
        def _ai_snapshot(ts_code: str) -> Dict[str, Any]:
            bars_doc = build_bars(ctx, ts_code, 25, "qfq")
            try:
                dna_doc = build_dna(ctx, ts_code, include_5m=False)
            except Exception:  # noqa: BLE001
                dna_doc = None
            return {"bars": (bars_doc.get("bars") or [])[-20:], "warnings": bars_doc.get("warnings") or [], "dna": dna_doc}
        reg("kline.ai_snapshot", _ai_snapshot)

    router = APIRouter()
    @router.get("/bars/{ts_code}")
    def bars(ts_code: str, limit: int = Query(default=120), adjust: str = Query(default="qfq")) -> Dict[str, Any]: return build_bars(ctx, ts_code, limit, adjust)
    @router.get("/quote/{ts_code}")
    def quote(ts_code: str, adjust: str = Query(default="qfq")) -> Dict[str, Any]:
        data = build_bars(ctx, ts_code, 1, adjust)
        return {"code": ts_code, "adjust": adjust, "bar": data["bars"][-1] if data.get("bars") else None, "warnings": data["warnings"]}
    @router.get("/bg/{ts_code}")
    def bg(ts_code: str, limit: int = Query(default=120)) -> Dict[str, Any]: return build_bg(ctx, ts_code, limit)
    @router.get("/intraday/{ts_code}")
    def intraday(ts_code: str) -> Dict[str, Any]: return build_intraday(ctx, ts_code)
    @router.get("/intraday_multi/{ts_code}")
    def intraday_multi(ts_code: str, days: int = Query(default=5)) -> Dict[str, Any]: return build_intraday_multi(ctx, ts_code, days)
    @router.get("/quote5/{ts_code}")
    def quote5(ts_code: str) -> Dict[str, Any]: return build_quote5(ctx, ts_code)
    @router.get("/volume_profile/{ts_code}")
    def volume_profile(ts_code: str, until: Optional[str] = Query(default=None)) -> Dict[str, Any]: return build_volume_profile(ctx, ts_code, until)
    @router.get("/volume_ticks/{ts_code}")
    def volume_ticks(ts_code: str) -> Dict[str, Any]: return build_volume_ticks(ctx, ts_code)
    @router.get("/sparks")
    def sparks(codes: str = Query(default=""), tail: int = Query(default=45), limit: int = Query(default=160), ohlcv: int = Query(default=0)) -> Dict[str, Any]:
        return build_kline_sparks(ctx, [c for c in str(codes or "").replace(" ", "").split(",") if c], tail=tail, limit=limit, ohlcv=bool(ohlcv))
    @router.get("/dna/{ts_code}")
    def dna(ts_code: str, include_5m: int = Query(default=0)) -> Dict[str, Any]: return build_dna(ctx, ts_code, include_5m=bool(include_5m))
    @router.get("/tianyan/{ts_code}")
    def tianyan(ts_code: str, records: int = Query(default=700), refresh: int = Query(default=0)) -> Dict[str, Any]: return build_tianyan(ctx, ts_code, records=records, refresh=bool(refresh))
    return router
