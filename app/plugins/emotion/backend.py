# -*- coding: utf-8 -*-
"""emotion 插件后端：情绪连续打分 v2.0（沪深非 ST 现算 + 3C 涨停连板率 + 4A 盘中实时）。

## 分工

| 事 | 谁做 | 位置 |
|---|---|---|
| 沪深非 ST 日线/盘中现算 + 除权 + 溢价 | `calc.py`（纯函数，零 IO） | 本插件 |
| 六因子口径 + 到达进度曲线 + 滚动分位 | `engine.py`（纯函数，零 IO） | 本插件 |
| 主键取数 + 本地缓存 + LiveQuoteHub 叠加 | `source.py`（只读 + `ctx.cache_*`） | 本插件 |
| HTTP | **本模块**：`/payload`（一次拿全）与 `/meta`（轻量健康/口径） | 本插件 |

**只读边界**：`ctx.db_read("track_pool.db")`（core 只读白名单，`PRAGMA query_only=ON`），
`ctx.json_read("stock_names")`，`ctx.quotes.live_snapshot()`，插件自留缓存走 `ctx.cache_read/write`
（回放态自动隔离）。本插件不写任何生产数据源，`manifest.data.write` 为空。
"""
from __future__ import annotations

import importlib.util as _ilu
import sys
from pathlib import Path
from typing import Any, Dict

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

try:                                        # 1) 包导入（pytest / 其他模块 import）
    from . import source  # type: ignore
except ImportError:                         # pragma: no cover - core 按文件加载时走这里
    try:                                    # 2) 项目根在 sys.path 时的绝对导入
        from app.plugins.emotion import source  # type: ignore
    except ImportError:                     # 3) 按路径加载同目录兄弟模块
        _here = Path(__file__).resolve().parent
        _spec = _ilu.spec_from_file_location("_panel_v2_emotion_source", _here / "source.py")
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 emotion 插件的 source 模块")
        source = _ilu.module_from_spec(_spec)  # type: ignore
        sys.modules[_spec.name] = source
        _spec.loader.exec_module(source)

#: 缺数据时的提示（唯一补数据方式）
REFRESH_HINT = (
    "检查 data/track_pool.db::kline 日线与 data/stock_names.json（或旧库 sentiment ts='close' 行）是否已就位"
)


def register(ctx) -> APIRouter:
    router = APIRouter()

    def _payload(history_days: int) -> Dict[str, Any]:
        conn = ctx.db_read("track_pool.db")
        try:
            return source.build_payload(conn, history_days=history_days, ctx=ctx)
        finally:
            conn.close()

    def _daily_history(min_days: int = 260) -> Any:
        conn = ctx.db_read("track_pool.db")
        try:
            return source.load_daily_history(conn, min_days=min_days, ctx=ctx)
        finally:
            conn.close()

    def _prewarm_replay(wm8: str, history_days: int = 200) -> Dict[str, Any]:
        conn = ctx.db_read("track_pool.db")
        try:
            return source.prewarm_replay(conn, wm8=wm8, history_days=history_days, ctx=ctx)
        finally:
            conn.close()

    reg_hook = getattr(ctx, "register_hook", None)
    if callable(reg_hook):
        reg_hook("emotion.daily_history", _daily_history)
        reg_hook("emotion.prewarm_replay", _prewarm_replay)
        reg_hook("emotion.clear_replay_cache", source.clear_cache)

    @router.get("/meta")
    def meta() -> Dict[str, Any]:
        """轻量口径/健康：数据日、实时态、溢价、晋级明细与口径元信息。"""
        payload = _payload(0)
        today = payload.get("today") or {}
        return {
            "ok": True,
            "asof": payload.get("asof"),
            "n_trade_dates": payload.get("n_trade_dates"),
            "window": payload.get("window"),
            "is_live": payload.get("is_live"),
            "live_phase": payload.get("live_phase"),
            "live_time": payload.get("live_time"),
            "live_progress": payload.get("live_progress"),
            "live_early": payload.get("live_early"),
            "score": today.get("score"),
            "band": today.get("band"),
            "stage": today.get("stage"),
            "premium": payload.get("premium"),
            "preopen_premium": payload.get("preopen_premium"),
            "promotions_detail": today.get("promotions_detail"),
            "promotion": payload.get("promotion"),
            "checks": payload.get("checks"),
            "caliber": payload.get("caliber"),
            "hint": REFRESH_HINT,
        }

    @router.get("/payload")
    def payload(history_days: int = Query(60, ge=1, le=400)) -> Any:
        """今日明细（六因子逐项 + 实时态 + 溢价 + 三口径晋级）+ 近 N 日序列 + 口径元信息。

        没有可用收盘/日线数据 → 503 + 提示（面板显示「还没数据」，不 500、不编分数）。
        """
        data = _payload(history_days)
        if not data.get("today"):
            return JSONResponse(
                {"error": "emotion: no valid kline or close sentiment rows", "hint": REFRESH_HINT},
                status_code=503,
            )
        return data

    return router
