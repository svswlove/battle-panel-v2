# -*- coding: utf-8 -*-
"""compat_watchlist：旧面板前端「自选池」域 12 条根路径端点（4 读 + 8 写路由）的装配入口。

数据读写全部经 ctx 能力入口：`ctx.panel_json` / `ctx.panel_write` / `ctx.db_read` / `ctx.quotes` / `ctx.lib`；
存储/缓存见 `store.py`，写与状态查询见 `mutations.py`，日更库富化见 `enrich.py`，
行情/整包装配/搜索见 `quotes.py`。
"""
from __future__ import annotations

import sys
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
_mutations = load_sibling_module(__file__, __package__ or "", "watchlist", "mutations")
_enrich = load_sibling_module(__file__, __package__ or "", "watchlist", "enrich")
_quotes = load_sibling_module(__file__, __package__ or "", "watchlist", "quotes")

PANEL = _store.PANEL
PANEL_QUOTES = _store.PANEL_QUOTES
WATCH_GROUP_DEFAULT = _store.WATCH_GROUP_DEFAULT
WATCH_GROUP_DEFAULT_NAME = _store.WATCH_GROUP_DEFAULT_NAME

CACHE_TTL_S = _store.CACHE_TTL_S
DB_TTL_S = _store.DB_TTL_S
EOD_BATCH_TTL_S = _store.EOD_BATCH_TTL_S
PAYLOAD_TTL_S = _store.PAYLOAD_TTL_S
_DISK_VERSION = _store._DISK_VERSION

SEARCH_LIMIT_DEFAULT = _quotes.SEARCH_LIMIT_DEFAULT
SEARCH_LIMIT_MAX = _quotes.SEARCH_LIMIT_MAX
LIVE_QUOTE_MAX_AGE_S = _quotes.LIVE_QUOTE_MAX_AGE_S
MMDD_KEEP = _mutations.MMDD_KEEP
MMDD_CUTOFF_HOUR = _mutations.MMDD_CUTOFF_HOUR

_to_ts_code = _store._to_ts_code
_reset_cache = _store._reset_cache
_reset_disk_state = _store._reset_disk_state
_body_dict = _store._body_dict


def _badges_key(ts_code: str) -> str:
    """徽标缓存键按完整 ts_code 隔离（防止 600xxx 与 000xxx/ETF 串键）。"""
    return "badges:" + ts_code


def _amv_lib(ctx: Any):
    getter = getattr(ctx, "lib", None)
    if not callable(getter):
        return None
    try:
        return getter("amv_regime")
    except Exception:  # noqa: BLE001
        return None


def _now_dt() -> datetime:
    return datetime.now()


def _owner() -> Any:
    return sys.modules[__name__]


def build_watchlist(ctx: Any, mode: str = "") -> Dict[str, Any]:
    return _quotes.build_watchlist(ctx, mode=mode, owner=_owner())


def build_groups(ctx: Any) -> Dict[str, Any]:
    return _mutations.build_groups(ctx)


def build_state(ctx: Any, kind: str = "stock", code: str = "") -> Dict[str, Any]:
    return _mutations.build_state(ctx, kind=kind, code=code)


def build_search(ctx: Any, q: Any = "", limit: Any = None) -> Dict[str, Any]:
    return _quotes.build_search(ctx, q=q, limit=limit)


def build_add(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_add(ctx, body, owner=_owner())


def build_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_remove(ctx, body)


def build_move(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_move(ctx, body)


def build_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_reorder(ctx, body)


def build_group_add(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_group_add(ctx, body)


def build_group_rename(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_group_rename(ctx, body)


def build_group_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_group_remove(ctx, body)


def build_group_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_group_reorder(ctx, body)


def register_root(ctx: Any) -> APIRouter:
    """注册 12 条根路径路由（manifest 里 `backend.root_entry = "register_root"` → 最终 `/api/<path>`）。"""
    router = APIRouter()

    @router.get("/watchlist.json")
    def watchlist_json(mode: str = Query(default="")) -> Dict[str, Any]:
        return build_watchlist(ctx, mode=mode)

    @router.get("/watchlist/groups")
    def watchlist_groups() -> Dict[str, Any]:
        return build_groups(ctx)

    @router.get("/watchlist/state")
    def watchlist_state(kind: str = Query(default="stock"),
                        code: str = Query(default="")) -> Dict[str, Any]:
        return build_state(ctx, kind=kind, code=code)

    @router.get("/watchlist/search")
    def watchlist_search_get(q: str = Query(default=""),
                             limit: Optional[int] = Query(default=None)) -> Dict[str, Any]:
        return build_search(ctx, q=q, limit=limit)

    @router.post("/watchlist/search")
    def watchlist_search_post(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = _body_dict(body)
        return build_search(ctx, q=payload.get("q"), limit=payload.get("limit"))

    @router.post("/watchlist/add")
    def watchlist_add(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_add(ctx, body)

    @router.post("/watchlist/remove")
    def watchlist_remove(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_remove(ctx, body)

    @router.post("/watchlist/move")
    def watchlist_move(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_move(ctx, body)

    @router.post("/watchlist/reorder")
    def watchlist_reorder(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_reorder(ctx, body)

    @router.post("/watchlist/group/add")
    def watchlist_group_add(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_group_add(ctx, body)

    @router.post("/watchlist/group/rename")
    def watchlist_group_rename(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_group_rename(ctx, body)

    @router.post("/watchlist/group/remove")
    def watchlist_group_remove(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_group_remove(ctx, body)

    @router.post("/watchlist/group/reorder")
    def watchlist_group_reorder(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return build_group_reorder(ctx, body)

    return router


register = register_root
