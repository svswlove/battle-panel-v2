# -*- coding: utf-8 -*-
"""dashboard 插件根路径兼容路由（状态/搜索/通配 {name}.json）。"""
from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, HTTPException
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
STATE_ENGINE, STATE_KILL = "engine_state", "kill_switch"
_PANEL_JSON_NAMES = frozenset(core_paths.READABLE_PANEL)

_trade_mode = _gates._trade_mode
_stop_distance_state = _gates._stop_distance_state
build_gates = _gates.build_gates
build_real_positions = _gates.build_real_positions
build_search = _search.build_search


def build_status(ctx: Any) -> Dict[str, Any]:
    if _gates._is_sim_replay(ctx):
        return {
            "code": "RUNNING", "label": "回放推演", "state": "ARMED", "mode": "REPLAY",
            "kill_switch_active": False, "kill_reason": None, "trade_mode": "paper",
            "sim_replay": True, "updated_at": _gates._sim_now_str(ctx),
        }
    kill = ((_panel(ctx, "dashboard") or {}).get("engine") or {}).get("kill_switch") or {}
    state_doc, kill_doc = _state(ctx, STATE_ENGINE), _state(ctx, STATE_KILL)
    src = kill_doc if kill_doc is not None else kill
    kill_active = bool(src.get("active"))
    return {
        "code": "FROZEN" if kill_active else "RUNNING", "label": "已急停" if kill_active else "运行中",
        "state": "FROZEN" if kill_active else "ARMED", "mode": "ARMED",
        "kill_switch_active": kill_active, "kill_reason": src.get("reason"),
        "trade_mode": (state_doc or {}).get("trade_mode", "live"), "updated_at": _now(),
    }


def _collect_literal_paths(routes: Any, prefix: str, out: set) -> None:
    for route in routes or ():
        child = getattr(route, "original_router", None)
        if child is not None:
            sub = getattr(getattr(route, "include_context", None), "prefix", "") or ""
            _collect_literal_paths(getattr(child, "routes", None), prefix + sub, out)
            continue
        path = getattr(route, "path", None)
        if isinstance(path, str) and path and "{" not in path:
            out.add(prefix + path)


def shadow_aware_route_class() -> type:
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
            app = scope.get("app")
            if match is Match.NONE or app is None:
                return match, child
            return (Match.NONE, {}) if scope.get("path", "") in self._app_literals(app) else (match, child)

    return _WildcardRoute


def register_wildcard(router: APIRouter, ctx: Any) -> None:
    def panel_json_wildcard(name: str) -> Any:
        if name not in _PANEL_JSON_NAMES:
            raise HTTPException(status_code=404, detail=f"未知文档 {name}")
        getter = getattr(ctx, "panel_json", None)
        if not callable(getter):
            raise HTTPException(status_code=500, detail="ctx.panel_json 不可用")
        try:
            return getter(name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=f"无数据：{name}（{exc}）")
        except PermissionError as exc:
            raise HTTPException(status_code=404, detail=f"无数据：{name}（未在 compat 清单声明：{exc}）")
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=f"{name} 读取失败：{exc}")

    router.add_api_route("/{name}.json", panel_json_wildcard, methods=["GET"], include_in_schema=False, route_class_override=shadow_aware_route_class())


def register_root(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/shell/status")
    def shell_status() -> Dict[str, Any]:
        st = build_status(ctx)
        ts = st.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            clock = ctx.trade_clock.status()
        except Exception:  # noqa: BLE001
            clock = {}
        return {"panel_up": True, "engine": st, "ts": ts, "data_clock": clock}

    @router.post("/shell/search")
    def shell_search(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        p = body if isinstance(body, dict) else {}
        return build_search(ctx, q=p.get("q"), limit=p.get("limit"))

    register_wildcard(router, ctx)
    return router
