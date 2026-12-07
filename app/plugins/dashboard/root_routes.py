# -*- coding: utf-8 -*-
"""dashboard 插件根路径兼容路由（看板/三道门/状态/搜索/通配 {name}.json，批 4 迁入）。"""
from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException, Query
from fastapi.routing import APIRoute
from starlette.routing import Match

from app.core import paths as core_paths
from app.shared.panel_io import read_panel as _panel, read_panel_or_404 as _panel_or_404, read_state as _state
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import now_str as _now, parse_ts as _parse_ts

_gates = load_sibling_module(__file__, __package__ or "", "dashboard", "gates")
_search = load_sibling_module(__file__, __package__ or "", "dashboard", "search")

_SHELL_VERSION = datetime.now().strftime("%Y%m%d%H%M%S")
GATES_VERSION = _gates.GATES_VERSION
ALERTS_VERSION = "v1-20260912"

STATE_ENGINE = "engine_state"
STATE_KILL = "kill_switch"

_PANEL_JSON_NAMES = frozenset(core_paths.READABLE_PANEL)

_trade_mode = _gates._trade_mode
_stop_distance_state = _gates._stop_distance_state
build_gates = _gates.build_gates
build_real_positions = _gates.build_real_positions
build_search = _search.build_search


def build_status(ctx: Any) -> Dict[str, Any]:
    """引擎状态徽章（旧端 `api_status` 同字段）。"""
    dashboard = _panel(ctx, "dashboard") or {}
    engine = dashboard.get("engine") or {}
    kill = engine.get("kill_switch") or {}

    state_doc = _state(ctx, STATE_ENGINE)
    kill_doc = _state(ctx, STATE_KILL)
    if kill_doc is not None:
        kill_active = bool(kill_doc.get("active"))
        kill_reason = kill_doc.get("reason")
    else:
        kill_active = bool(kill.get("active"))
        kill_reason = kill.get("reason")
    trade_mode = (state_doc or {}).get("trade_mode", "live")
    if kill_active:
        code, label = "FROZEN", "已急停"
    else:
        code, label = "RUNNING", "运行中"
    return {
        "code": code,
        "label": label,
        "state": "FROZEN" if kill_active else "ARMED",
        "mode": "ARMED",
        "kill_switch_active": kill_active,
        "kill_reason": kill_reason,
        "trade_mode": trade_mode,
        "updated_at": _now(),
    }


def _collect_literal_paths(routes: Any, prefix: str, out: set) -> None:
    """递归收集一组路由里的字面路径（不含 `{}` 参数），带上 include 前缀。"""
    for route in routes or ():
        child = getattr(route, "original_router", None)
        if child is not None:
            ctx = getattr(route, "include_context", None)
            sub = getattr(ctx, "prefix", "") or ""
            _collect_literal_paths(getattr(child, "routes", None), prefix + sub, out)
            continue
        path = getattr(route, "path", None)
        if isinstance(path, str) and path and "{" not in path:
            out.add(prefix + path)


def shadow_aware_route_class() -> type:
    """为通配路由生成一个「让路」的 APIRoute 子类。"""

    class _WildcardRoute(APIRoute):
        _literal_cache: Dict[int, Tuple[Any, frozenset]] = {}

        def _app_literals(self, app: Any) -> frozenset:
            key = id(app)
            hit = self._literal_cache.get(key)
            if hit is not None and hit[0] is app:
                return hit[1]
            out: set = set()
            with contextlib.suppress(Exception):
                _collect_literal_paths(getattr(getattr(app, "router", None), "routes", None), "", out)
            frozen = frozenset(out)
            self._literal_cache[key] = (app, frozen)
            return frozen

        def matches(self, scope):
            match, child = super().matches(scope)
            if match is Match.NONE:
                return match, child
            path = scope.get("path", "")
            app = scope.get("app")
            if app is None:
                return match, child
            if path in self._app_literals(app):
                return Match.NONE, {}
            return match, child

    return _WildcardRoute


def register_wildcard(router: APIRouter, ctx: Any) -> None:
    """注册 `/api/{name}.json` 通配（白名单 = `core.paths.READABLE_PANEL`）。"""

    def panel_json_wildcard(name: str) -> Any:
        if name not in _PANEL_JSON_NAMES:
            raise HTTPException(status_code=404, detail="未知文档 %s" % name)
        getter = getattr(ctx, "panel_json", None)
        if not callable(getter):
            raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
        try:
            return getter(name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail="无数据：%s（%s）" % (name, exc))
        except PermissionError as exc:
            raise HTTPException(status_code=404,
                                detail="无数据：%s（未在 compat 清单声明：%s）" % (name, exc))
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail="%s 读取失败：%s" % (name, exc))

    router.add_api_route("/{name}.json", panel_json_wildcard, methods=["GET"],
                         include_in_schema=False,
                         route_class_override=shadow_aware_route_class())


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    router = APIRouter()

    @router.get("/dashboard.json")
    def dashboard_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "dashboard")

    @router.get("/battle_plan.json")
    def battle_plan_json() -> Dict[str, Any]:
        return _panel_or_404(ctx, "battle_plan")

    @router.get("/shell/status")
    def shell_status() -> Dict[str, Any]:
        st = build_status(ctx)
        ts = st.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            clock = ctx.trade_clock.status()
        except Exception:  # noqa: BLE001
            clock = {}
        return {"panel_up": True, "engine": st, "ts": ts, "data_clock": clock}

    @router.get("/shell/version")
    def shell_version() -> Dict[str, Any]:
        return {"v": _SHELL_VERSION}

    @router.post("/shell/search")
    def shell_search(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        return build_search(ctx, q=payload.get("q"), limit=payload.get("limit"))

    @router.get("/positions.json")
    def positions_json() -> Dict[str, Any]:
        doc = _panel_or_404(ctx, "positions")
        if doc.get("holdings"):
            ts = _parse_ts(doc.get("updated_at")) or _parse_ts(doc.get("date"))
            if ts is None or (datetime.now() - ts).total_seconds() > 14 * 86400:
                return {
                    **doc,
                    "holdings": [],
                    "stale": True,
                    "stale_notice": "positions.json 已长期停更，持仓数据缺失（不展示过期持仓）",
                }
        return doc

    @router.get("/gates")
    def gates() -> Dict[str, Any]:
        return build_gates(ctx)

    @router.get("/status")
    def status() -> Dict[str, Any]:
        return build_status(ctx)

    @router.get("/real_positions")
    def real_positions() -> Dict[str, Any]:
        return build_real_positions(ctx)

    @router.get("/search/all")
    def search_all(q: str = Query(default=""), limit: Optional[int] = Query(default=None)) -> Dict[str, Any]:
        return build_search(ctx, q=q, limit=limit)

    @router.post("/search/all")
    def search_all_post(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload = body if isinstance(body, dict) else {}
        return build_search(ctx, q=payload.get("q"), limit=payload.get("limit"))

    # 通配 `/api/{name}.json` 必须最后注册
    register_wildcard(router, ctx)

    return router
