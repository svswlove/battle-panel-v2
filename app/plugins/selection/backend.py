# -*- coding: utf-8 -*-
"""selection 插件后端：选股页 10 个根路径端点（批 4 由 compat_misc 归位至 selection 域）。

只经 `ctx.db_read` / `ctx.panel_json` / `ctx.panel_write` / `ctx.quotes` 取得与写入数据；
实现拆分于 `pool.py` 与 `etf.py`。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.shared.plugin_kit import load_sibling_module

_pool = load_sibling_module(__file__, __package__ or "", "selection", "pool")
_etf = load_sibling_module(__file__, __package__ or "", "selection", "etf")
_slots = load_sibling_module(__file__, __package__ or "", "selection", "slots")

AMV_DB = _pool.AMV_DB
THS_DB = _pool.THS_DB
SEL_POOL_KEEP = _pool.SEL_POOL_KEEP
SELECTION_PRODUCE_BY = _etf.SELECTION_PRODUCE_BY
SELECTION_SKELETON = _etf.SELECTION_SKELETON
ETF_SNAP = _etf.ETF_SNAP
ETF_ROW_FIELDS = _etf.ETF_ROW_FIELDS
_VOL20_CACHE = _etf._VOL20_CACHE

DATA_CONTRACT: dict[str, str] = {
    "selection": "GET /api/selection —— 盘后选股快照（selection 域 root 挂载）",
    "selection_prefs": "GET|POST /api/selection_prefs —— 筛选偏好（selection 域受控写）",
    "selection_pool": "GET /api/selection_pool?date= ／ POST /api/selection_pool/add|remove —— 选股池（selection 域）",
    "selection_board_options": "GET /api/selection_board_options —— 板块筛选候选（selection 域）",
}


class SelectionPrefsBody(BaseModel):
    pools: Optional[List[str]] = None
    ma: Optional[Dict[str, Any]] = None
    pin: Optional[Dict[str, Any]] = None
    inds: Optional[List[str]] = None
    cons: Optional[List[str]] = None
    boards: Optional[List[Dict[str, Any]]] = None
    sigs: Optional[Dict[str, Any]] = None
    boardOn: Optional[bool] = None
    hot: Optional[Dict[str, Any]] = None
    maBy: Optional[Dict[str, Any]] = None
    ntype: Optional[Dict[str, Any]] = None
    mcap: Optional[Dict[str, Any]] = None
    liveGroups: Optional[List[str]] = None
    mainline: Optional[str] = None
    zgClean: Optional[bool] = None


class SelectionPoolAddBody(BaseModel):
    code: str
    name: str = ""
    group: str = ""
    sig: str = ""


class SelectionPoolRemoveBody(BaseModel):
    code: str


class SelectionSlotSaveBody(BaseModel):
    id: str
    name: str = ""
    desc: str = ""
    code: str


class SelectionSlotDeleteBody(BaseModel):
    id: str


_vol_avg20 = _etf._vol_avg20
_live_vol_ratio = _etf._live_vol_ratio
_is_custom_board = _pool._is_custom_board
_dash_date = _pool._dash_date
_code_norm = _pool._code_norm
_freshness = _etf._freshness
_etf_code = _etf._etf_code
build_selection_prefs = _etf.build_selection_prefs
build_selection_prefs_save = _etf.build_selection_prefs_save
build_selection_pool_add = _pool.build_selection_pool_add
build_selection_pool_remove = _pool.build_selection_pool_remove
build_selection_board_options = _pool.build_selection_board_options


def _now_dt() -> datetime:
    return datetime.now()


def _ctx_now(ctx: Any) -> datetime:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            if sim.is_replay():
                fn = getattr(sim, "effective_now", None)
                if callable(fn):
                    return fn()
        except Exception:  # noqa: BLE001
            pass
    return _now_dt()


def _mmdd_groups(wl: Dict[str, Any]) -> List[Dict[str, Any]]:
    return _pool._mmdd_groups(wl, now_fn=_now_dt)


def _mmdd_to_date(nm: str) -> str:
    return _pool._mmdd_to_date(nm, now_fn=_now_dt)


def build_selection_pool(ctx: Any, date: Any = "", today: Any = None) -> Dict[str, Any]:
    return _pool.build_selection_pool(ctx, date=date, today=today, now_fn=lambda: _ctx_now(ctx))


def build_selection(ctx: Any, slot: str = "") -> Dict[str, Any]:
    return _etf.build_selection(ctx, now_fn=lambda: _ctx_now(ctx), slot=slot)


def build_selection_etf(ctx: Any) -> Dict[str, Any]:
    return _etf.build_selection_etf(ctx, now_fn=lambda: _ctx_now(ctx))


def build_selection_live(ctx: Any) -> Dict[str, Any]:
    return _etf.build_selection_live(ctx, now_fn=lambda: _ctx_now(ctx))


def build_selection_quotes(ctx: Any, codes: str) -> Dict[str, Any]:
    return _etf.build_selection_quotes(ctx, codes, now_fn=lambda: _ctx_now(ctx))


def register(ctx: Any) -> APIRouter:
    """插件入口：返回 APIRouter（manifest `mount=root` ⇒ core 挂到 `/api`）。"""
    router = APIRouter()

    @router.get("/selection")
    def selection(slot: str = Query(default="")) -> Dict[str, Any]:
        return build_selection(ctx, slot=slot)

    @router.get("/selection_slots")
    def selection_slots() -> Dict[str, Any]:
        return _slots.list_slots(ctx)

    @router.post("/selection_slots")
    def selection_slots_save(body: SelectionSlotSaveBody) -> Dict[str, Any]:
        return _slots.save_slot(ctx, slot_id=body.id, name=body.name, desc=body.desc, code=body.code)

    @router.post("/selection_slots/delete")
    def selection_slots_delete(body: SelectionSlotDeleteBody) -> Dict[str, Any]:
        return _slots.delete_slot(ctx, body.id)

    @router.get("/selection_live")
    def selection_live() -> Dict[str, Any]:
        return build_selection_live(ctx)

    @router.get("/selection_quotes")
    def selection_quotes(codes: str = Query(default="")) -> Dict[str, Any]:
        return build_selection_quotes(ctx, codes)

    @router.get("/selection_board_options")
    def selection_board_options() -> Dict[str, Any]:
        return build_selection_board_options(ctx)

    @router.get("/selection_etf")
    def selection_etf() -> Dict[str, Any]:
        return build_selection_etf(ctx)

    @router.get("/selection_pool")
    def selection_pool(date: str = Query(default="")) -> Dict[str, Any]:
        return build_selection_pool(ctx, date)

    @router.get("/selection_prefs")
    def selection_prefs() -> Dict[str, Any]:
        return build_selection_prefs(ctx)

    @router.post("/selection_prefs")
    def selection_prefs_save(body: SelectionPrefsBody) -> Dict[str, Any]:
        return build_selection_prefs_save(ctx, body)

    @router.post("/selection_pool/add")
    def selection_pool_add(body: SelectionPoolAddBody) -> Dict[str, Any]:
        return build_selection_pool_add(ctx, body)

    @router.post("/selection_pool/remove")
    def selection_pool_remove(body: SelectionPoolRemoveBody) -> Dict[str, Any]:
        return build_selection_pool_remove(ctx, body)

    return router
