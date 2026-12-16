# -*- coding: utf-8 -*-
"""watchlist 根路径兼容路由（供 K 线弹窗旧版 legacy/*.js 使用）。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Query

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
_mutations = load_sibling_module(__file__, __package__ or "", "watchlist", "mutations")
_quotes = load_sibling_module(__file__, __package__ or "", "watchlist", "quotes")


def register_root(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/watchlist.json")
    def watchlist_json(mode: str = Query(default="")) -> Dict[str, Any]:
        return _quotes.build_watchlist(ctx, mode=mode)

    @router.get("/watchlist/search")
    def watchlist_search_get(q: str = Query(default=""), limit: Optional[int] = Query(default=None)) -> Dict[str, Any]:
        return _quotes.build_search(ctx, q=q, limit=limit)

    @router.post("/watchlist/search")
    def watchlist_search_post(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = _store._body_dict(body)
        return _quotes.build_search(ctx, q=p.get("q"), limit=p.get("limit"))

    @router.post("/watchlist/add")
    def watchlist_add(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return _mutations.build_add(ctx, body)

    @router.post("/watchlist/remove")
    def watchlist_remove(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return _mutations.build_remove(ctx, body)

    return router


register = register_root
