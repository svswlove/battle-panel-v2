# -*- coding: utf-8 -*-
"""watchlist 插件后端入口：只读查询 + 写端点 + 根路径兼容挂载。"""
from __future__ import annotations

import contextlib
import sys
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import register_hook
from app.shared.plugin_kit import load_sibling_module
from app.shared.watchlist_groups import item_in_group as _wl_item_in_group

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
_mutations = load_sibling_module(__file__, __package__ or "", "watchlist", "mutations")
_enrich = load_sibling_module(__file__, __package__ or "", "watchlist", "enrich")
_quotes = load_sibling_module(__file__, __package__ or "", "watchlist", "quotes")
_root_routes = load_sibling_module(__file__, __package__ or "", "watchlist", "root_routes")

CACHE_TTL_S, DB_TTL_S = _store.CACHE_TTL_S, _store.DB_TTL_S
EOD_BATCH_TTL_S, PAYLOAD_TTL_S = _store.EOD_BATCH_TTL_S, _store.PAYLOAD_TTL_S
_DISK_VERSION = _store._DISK_VERSION
_to_ts_code, _reset_cache = _store._to_ts_code, _store._reset_cache
_reset_disk_state, _body_dict = _store._reset_disk_state, _store._body_dict

PANEL, PANEL_QUOTES, PANEL_LEVELS = "watchlist", "watchlist_quotes", "focus_levels"
_SIM_EMPTY: Dict[str, Dict[str, Any]] = {
    PANEL: {"groups": [], "items": [], "meta": {"source": "sim_replay"}, "sim_sealed": True},
    PANEL_QUOTES: {"quotes": {}, "asof": None, "meta": {"source": "sim_replay"}, "sim_sealed": True},
    PANEL_LEVELS: {"items": [], "meta": {"source": "sim_replay"}, "quote_asof": None, "sim_sealed": True},
}

def _badges_key(ts_code: str) -> str:
    return "badges:" + ts_code

def _amv_lib(ctx: Any):
    if callable(getter := getattr(ctx, "lib", None)):
        with contextlib.suppress(Exception):
            return getter("amv_regime")
    return None

def _now_dt() -> datetime:
    return datetime.now()

def _owner() -> Any:
    return sys.modules[__name__]

def build_watchlist(ctx: Any, mode: str = "") -> Dict[str, Any]:
    return _quotes.build_watchlist(ctx, mode=mode, owner=_owner())

def build_state(ctx: Any, kind: str = "stock", code: str = "") -> Dict[str, Any]:
    return _mutations.build_state(ctx, kind=kind, code=code, owner=_owner())

def build_add(ctx: Any, body: Any) -> Dict[str, Any]:
    return _mutations.build_add(ctx, body, owner=_owner())

build_groups, build_search = _mutations.build_groups, _quotes.build_search
build_remove, build_move, build_reorder = _mutations.build_remove, _mutations.build_move, _mutations.build_reorder
build_group_add, build_group_rename = _mutations.build_group_add, _mutations.build_group_rename
build_group_remove, build_group_reorder = _mutations.build_group_remove, _mutations.build_group_reorder

def _load_named(ctx: Any, name: str) -> Dict[str, Any]:
    if not callable(getattr(ctx, "panel_json", None)):
        raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
    try:
        return ctx.panel_json(name)
    except FileNotFoundError as exc:
        if _store._is_sim_replay(ctx) and name in _SIM_EMPTY:
            return dict(_SIM_EMPTY[name])
        raise HTTPException(status_code=503, detail=f"{name} 不存在: {exc}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"{name} 读取失败: {exc}")

def _items(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [x for x in (data.get("items") or []) if isinstance(x, dict)]

def _sorted(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rank = {"stock": 0, "sector": 1}
    return sorted(items, key=lambda x: (rank.get(str(x.get("kind")), 9), x.get("order") or 0, x.get("code") or ""))

def build_summary(ctx: Any) -> Dict[str, Any]:
    data = _load_named(ctx, PANEL)
    items = _items(data)
    groups = [g for g in (data.get("groups") or []) if isinstance(g, dict)]
    by_kind: Dict[str, int] = {}
    by_group: Dict[str, int] = {}
    for x in items:
        k, g = str(x.get("kind") or "unknown"), str(x.get("group") or "ungrouped")
        by_kind[k], by_group[g] = by_kind.get(k, 0) + 1, by_group.get(g, 0) + 1
    return {
        "meta": data.get("meta") or {},
        "counts": {"groups": len(groups), "items": len(items), "by_kind": by_kind, "by_group": by_group},
        "groups": groups, "updated_at": (data.get("meta") or {}).get("updated_at"), "read_only": True,
    }

def build_items(ctx: Any, kind: str | None, group: str | None, limit: int) -> Dict[str, Any]:
    data = _load_named(ctx, PANEL)
    items = _sorted(_items(data))
    if kind:
        items = [x for x in items if str(x.get("kind")) == kind]
    if group:
        gmap = {g["id"]: g for g in (data.get("groups") or []) if isinstance(g, dict) and g.get("id")}
        items = [x for x in items if _wl_item_in_group(x, group, gmap)]
    return {"kind": kind, "group": group, "n": len(items), "items": items[:limit]}

def build_quotes(ctx: Any) -> Dict[str, Any]:
    data = _load_named(ctx, PANEL_QUOTES)
    quotes = data.get("quotes") if isinstance(data.get("quotes"), dict) else {}
    return {"asof": data.get("asof"), "meta": data.get("meta") or {}, "n": len(quotes), "quotes": quotes}

def build_items_with_quotes(ctx: Any, kind: str | None, group: str | None, limit: int) -> Dict[str, Any]:
    base = build_items(ctx, kind, group, limit)
    try:
        q = _load_named(ctx, PANEL_QUOTES)
    except HTTPException:
        q = {}
    quotes = q.get("quotes") if isinstance(q.get("quotes"), dict) else {}
    miss_global: List[tuple] = []
    for item in base["items"]:
        code = str(item.get("code") or "")
        item["quote"] = quotes.get(code)
        if item["quote"] is None and item.get("kind") == "stock" and (gs := _store._resolve_global_index(code, ctx=ctx)):
            miss_global.append((item, code, str(gs.get("code") or code)))
    if miss_global:
        gq = _quotes._global_quotes_for(ctx, list(dict.fromkeys(c for _, _, c in miss_global)))
        for item, code, canon in miss_global:
            item["quote"] = gq.get(code) or gq.get(code.upper()) or gq.get(canon) or gq.get(canon.upper())
    base["quote_asof"] = q.get("asof")
    return base

def build_levels(ctx: Any, code: str | None = None, only_effective: bool = True) -> Dict[str, Any]:
    data = _load_named(ctx, PANEL_LEVELS)
    items = [x for x in _items(data) if not code or str(x.get("code")) == str(code)]
    out = [{
        "code": x.get("code"), "name": x.get("name"), "origin": x.get("origin") or [],
        "price": x.get("price"), "price_source": x.get("price_source"), "bar_asof": x.get("bar_asof"),
        "key_levels": [lv for lv in (x.get("key_levels") or []) if isinstance(lv, dict) and (not only_effective or lv.get("effective", True))],
    } for x in items]
    return {"meta": data.get("meta") or {}, "quote_asof": data.get("quote_asof"), "n": len(out), "items": out}

def _post_ep(ctx: Any, fn: Callable[[Any, Any], Dict[str, Any]]):
    def _ep(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return fn(ctx, body)
    return _ep

def register(ctx: Any) -> APIRouter:
    register_hook("watchlist.invalidate", _store._reset_cache)
    router = APIRouter()
    router.add_api_route("/summary", lambda: build_summary(ctx), methods=["GET"])
    router.add_api_route("/quotes", lambda: build_quotes(ctx), methods=["GET"])
    router.add_api_route("/groups", lambda: {"groups": [g for g in (_load_named(ctx, PANEL).get("groups") or []) if isinstance(g, dict)]}, methods=["GET"])

    @router.get("/items")
    def items(kind: str | None = Query(default=None), group: str | None = Query(default=None),
              quotes: bool = Query(default=False), limit: int = Query(default=200)) -> Dict[str, Any]:
        lim = max(1, min(1000, int(limit or 200)))
        return build_items_with_quotes(ctx, kind, group, lim) if quotes else build_items(ctx, kind, group, lim)

    @router.get("/levels")
    def levels(code: str | None = Query(default=None), effective_only: bool = Query(default=True)) -> Dict[str, Any]:
        return build_levels(ctx, code, bool(effective_only))

    @router.get("/enriched")
    def enriched(mode: str = Query(default="")) -> Dict[str, Any]:
        return build_watchlist(ctx, mode=mode)

    @router.get("/state")
    def state(kind: str = Query(default="stock"), code: str = Query(default="")) -> Dict[str, Any]:
        return build_state(ctx, kind=kind, code=code)

    @router.get("/search")
    def search_get(q: str = Query(default=""), limit: Optional[int] = Query(default=None)) -> Dict[str, Any]:
        return build_search(ctx, q=q, limit=limit)

    @router.post("/search")
    def search_post(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = _body_dict(body)
        return build_search(ctx, q=p.get("q"), limit=p.get("limit"))

    for path, fn in (
        ("/add", build_add), ("/remove", build_remove), ("/move", build_move), ("/reorder", build_reorder),
        ("/group/add", build_group_add), ("/group/rename", build_group_rename),
        ("/group/remove", build_group_remove), ("/group/reorder", build_group_reorder),
    ):
        router.add_api_route(path, _post_ep(ctx, fn), methods=["POST"])
    return router

def register_root(ctx: Any) -> APIRouter:
    return _root_routes.register_root(ctx)
