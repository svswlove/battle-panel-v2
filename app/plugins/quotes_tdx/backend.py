# -*- coding: utf-8 -*-
"""通达信行情提供方插件入口（quotes_tdx）：注册 quotes / live_quotes 钩子，返回空路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.contract import PluginContext
from app.plugins.quotes_tdx import (
    client as _cli,
    ex_catalog as _ex_cat,
    ex_client as _ex_cli,
    f10 as _f10,
    live_hub as _hub,
    order as _order,
)

_ROUTES: dict[str, tuple[Any, str]] = {
    **{k: (_cli, k) for k in (
        "call", "hist_call", "depth", "today_ticks", "minute_bars", "daily_bars",
        "index_daily_bars", "stock_aux", "minute_bars_history", "minute_bars_days",
        "xdxr", "free_float",
    )},
    **{k: (_order, k) for k in ("order_metrics", "order_quote", "build_quote5_payload")},
    **{k: (_ex_cat, k) for k in ("resolve_global_index", "warm_global_catalog", "search_global_symbols")},
    **{k: (_ex_cli, k) for k in (
        "global_ex_ticks", "global_ex_kline", "global_ex_intraday", "global_ex_quote", "reset_ex_cache",
    )},
    **{k: (_f10, k) for k in (
        "f10_call", "f10_b1_flow", "f10_b1_finance", "money_flow_daily", "ths_index_weekly", "http_get_text",
    )},
}


class TdxQuotesProvider:
    """实现 QuotesProvider 协议的 eltdx 提供方门面（动态委派，保留模块级 monkeypatch）。"""

    def __getattr__(self, name: str) -> Any:
        target = _ROUTES.get(name)
        if target is not None:
            return getattr(target[0], target[1])
        raise AttributeError(name)

    def reset(self) -> None:
        _cli.reset_client_caches()
        _ex_cli.reset_ex_cache()
        _hub.live_reset()
        _f10.reset_f10()


_PROVIDER = TdxQuotesProvider()


def get_quotes_provider() -> TdxQuotesProvider:
    return _PROVIDER


def register(ctx: PluginContext) -> APIRouter:
    """绑定运行上下文并向核心注册行情与实时中枢钩子；返回空 APIRouter。"""
    _cli.set_context(ctx)
    ctx.register_hook("quotes.provider", get_quotes_provider)
    ctx.register_hook("live_quotes.provider", _hub.get_hub)
    ctx.register_hook("live_quotes.start", _hub.start_hub)
    ctx.register_hook("live_quotes.stop", _hub.stop_hub)
    ctx.register_hook("live_quotes.status", _hub.live_status)
    return APIRouter()
