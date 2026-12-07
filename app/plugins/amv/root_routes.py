# -*- coding: utf-8 -*-
"""amv 插件根路径兼容路由（/stock_amv 与 amv_live/amv_regime/position_cap/amv_research，批 4 迁入）。"""
from __future__ import annotations

import sys
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, Query

from app.shared.codes import digits6 as _digits
from app.shared.panel_io import db_conn_opt as _conn, db_rows_safe as _rows, read_panel_or_404 as _panel_or_404
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_postclose as _shared_is_postclose

_rc = load_sibling_module(__file__, __package__ or "", "amv", "research_cache")
_research = load_sibling_module(__file__, __package__ or "", "amv", "research")

AMV_DB = "amv_board.db"

RS_TTL = _rc.RS_TTL
RS_TTL_LIVE = _rc.RS_TTL_LIVE
RS_MEMBER_CAP = _rc.RS_MEMBER_CAP
RS_ALL_CAP = _rc.RS_ALL_CAP
RS_DAYS_MIN, RS_DAYS_MAX = _rc.RS_DAYS_MIN, _rc.RS_DAYS_MAX
RS_DAYS_DEFAULT = _rc.RS_DAYS_DEFAULT
RS_PREHEAT = _rc.RS_PREHEAT
RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD = _rc.RS_SPARK_W, _rc.RS_SPARK_H, _rc.RS_SPARK_PAD
RS_LEVELS = _rc.RS_LEVELS
RS_LEVEL_LABEL = _rc.RS_LEVEL_LABEL
RS_BJ_PREFIXES = _rc.RS_BJ_PREFIXES

_RS_CACHE = _rc._RS_CACHE
_RS_CACHE_LOCK = _rc._RS_CACHE_LOCK
_RS_CACHE_MAX = _rc._RS_CACHE_MAX


def _owner() -> Any:
    return sys.modules[__name__]


def build_stock_amv(ctx: Any, ts_code: Any, days: Any) -> Dict[str, Any]:
    """个股活跃市值序列（旧 8800 `api_stock_amv`）。"""
    code6 = _digits(ts_code, 6)
    if not code6 or not code6.isdigit():
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    try:
        n = max(1, min(int(days or 120), 500))
    except (TypeError, ValueError):
        n = 120
    with _conn(ctx, AMV_DB) as conn:
        if conn is None:
            raise HTTPException(status_code=503,
                                detail="%s 不可读（未在白名单/文件缺失）" % AMV_DB)
        rows = _rows(conn,
                     "SELECT date,alive,sh FROM stock_state WHERE stock=? "
                     "ORDER BY date DESC LIMIT ?", (code6, n))
    if not rows:
        raise HTTPException(status_code=404, detail="无该股 state 快照（state 仅保留近 31 日）")
    rows = list(reversed(rows))
    return {"code": code6, "ts_code": str(ts_code),
            "dates": [r[0] for r in rows],
            "alive": [r[1] for r in rows],
            "sh": [r[2] for r in rows],
            "note": "活跃市值 = alive × 前复权收盘 × 流通股本；alive 为 0~1 无量纲活跃度"}


def _rs_is_postclose(ctx: Any) -> bool:
    """收盘后（数据固定）时段；保留可 monkeypatch 出口。"""
    return _shared_is_postclose(ctx)


def _rs_base(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    return _research._rs_base(ctx, level, days, owner=_owner())


def build_amv_research(ctx: Any, level: Any = "L2", code: Any = "", days: Any = 30,
                       live: Any = 0, scope: Any = "board") -> Dict[str, Any]:
    return _research.build_amv_research(
        ctx, level=level, code=code, days=days, live=live, scope=scope, owner=_owner(),
    )


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/stock_amv/{ts_code}")
    def stock_amv(ts_code: str, days: int = Query(default=120)) -> Dict[str, Any]:
        return build_stock_amv(ctx, ts_code, days)

    @router.get("/amv_live.json")
    def amv_live_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "amv_live")

    @router.get("/amv_regime_latest.json")
    def amv_regime_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "amv_regime_latest")

    @router.get("/position_cap_latest.json")
    def position_cap_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "position_cap_latest")

    @router.get("/amv_research.json")
    def amv_research_json(level: str = Query(default="L2"), code: str = Query(default=""),
                          days: int = Query(default=30), live: int = Query(default=0),
                          scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(ctx, level=level, code=code, days=days, live=live, scope=scope)

    @router.get("/amv_research")
    def amv_research(level: str = Query(default="L2"), code: str = Query(default=""),
                     days: int = Query(default=30), live: int = Query(default=0),
                     scope: str = Query(default="board")) -> Dict[str, Any]:
        return build_amv_research(ctx, level=level, code=code, days=days, live=live, scope=scope)

    return router
