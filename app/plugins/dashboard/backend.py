# -*- coding: utf-8 -*-
"""dashboard 插件：仪表盘薄壳后端（只读自省 + 透传看板/三道门）。"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from app.shared.panel_io import read_panel as _panel, read_panel_or_404 as _panel_or_404
from app.shared.plugin_kit import load_sibling_module

_gates = load_sibling_module(__file__, __package__ or "", "dashboard", "gates")
_root_routes = load_sibling_module(__file__, __package__ or "", "dashboard", "root_routes")
build_gates = _gates.build_gates

DATA_SOURCES = ("/api/ledger?mode=paper", "/api/p/dashboard/dashboard", "/api/p/dashboard/gates")
CARD_ID = "dashboard.main"


def build_health() -> Dict[str, Any]:
    return {
        "ok": True, "plugin": "dashboard", "card": CARD_ID, "read_only": True, "backend": "thin-shell",
        "data_via": "frontend ctx.api.get（绝对 /api/ 路径）", "sources": list(DATA_SOURCES),
        "write_ops": [], "refresh_every_ms": 3000,
    }


def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    def health() -> Dict[str, Any]:
        return build_health()

    @router.get("/dashboard")
    def dashboard() -> Dict[str, Any]:
        if _gates._is_sim_replay(ctx):
            doc = _panel(ctx, "dashboard")
            return doc if (isinstance(doc, dict) and doc) else _gates.build_replay_dashboard(ctx)
        return _panel_or_404(ctx, "dashboard")

    @router.get("/gates")
    def gates() -> Dict[str, Any]:
        return build_gates(ctx)

    return router


def register_root(ctx: Any) -> APIRouter:
    return _root_routes.register_root(ctx)
