# -*- coding: utf-8 -*-
"""dashboard 插件：仪表盘卡的**薄壳**后端（已去 V1 实盘自动交易残留，固定消费模拟盘账本）。

本卡的数据全部来自既有 root 挂载端点，前端用 `ctx.api.get('/api/...')` 直接消费
（shell.js 的 makeCtx 对 `/api/` 开头的路径不拼插件前缀）：

| 端点 | 提供方 | 用途 |
|---|---|---|
| `/api/ledger?mode=paper` | `paper` 插件（root） | 模拟盘账户摘要 / 持仓 / 当日成交 / 活跃单 / 流水（主数据） |
| `/api/dashboard.json` | `compat` 插件（root） | 看门狗健康摘要与后台快照元数据 |
| `/api/gates` | `compat` 插件（root） | 三道门状态灯 |

因此本模块**只做健康自省**：不读 panel JSON、不连库、不写盘、不解析行情。
`ctx.panel` 留空 —— 加这条路径等于把「谁算账本」复制出第二份口径（口径唯一源 =
`app/core/paper/` + `app/plugins/paper/views.py`），与项目「一个指标一个 owner」冲突。

健康检查里的三个数据源名字是**给排障用的清单**，不代表本插件能读到它们的文件。
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter

from app.shared.panel_io import read_panel as _panel, read_panel_or_404 as _panel_or_404
from app.shared.plugin_kit import load_sibling_module


_gates = load_sibling_module(__file__, __package__ or "", "dashboard", "gates")
_root_routes = load_sibling_module(__file__, __package__ or "", "dashboard", "root_routes")
build_gates = _gates.build_gates

# 卡的数据源清单（前端 frontend.js 的 DATA_SOURCES 与此逐条对应，测试锁一致性）
DATA_SOURCES = (
    "/api/ledger?mode=paper",
    "/api/p/dashboard/dashboard",
    "/api/p/dashboard/gates",
)

CARD_ID = "dashboard.main"


def build_health() -> Dict[str, Any]:
    """GET /health：薄壳自省（无 IO、无写、无外部依赖）。"""
    return {
        "ok": True,
        "plugin": "dashboard",
        "card": CARD_ID,
        "read_only": True,
        "backend": "thin-shell",
        "data_via": "frontend ctx.api.get（绝对 /api/ 路径）",
        "sources": list(DATA_SOURCES),
        "write_ops": [],
        "refresh_every_ms": 3000,
    }


def register(ctx: Any) -> APIRouter:
    """入口：只挂健康检查（不改 ctx、不读数据、不注册任何写路由）。"""
    router = APIRouter()

    @router.get("/health")
    def health() -> Dict[str, Any]:
        return build_health()

    @router.get("/dashboard")
    def dashboard() -> Dict[str, Any]:
        if _gates._is_sim_replay(ctx):
            doc = _panel(ctx, "dashboard")
            if isinstance(doc, dict) and doc:
                return doc
            return _gates.build_replay_dashboard(ctx)
        return _panel_or_404(ctx, "dashboard")

    @router.get("/gates")
    def gates() -> Dict[str, Any]:
        return build_gates(ctx)

    return router


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    return _root_routes.register_root(ctx)
