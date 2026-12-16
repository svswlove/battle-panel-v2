# -*- coding: utf-8 -*-
"""通达信行情提供方插件入口（quotes_tdx）：注册 quotes / live_quotes 钩子，返回空路由。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.core.contract import PluginContext
from app.plugins.quotes_tdx import client as _cli
from app.plugins.quotes_tdx import ex_catalog as _ex_cat
from app.plugins.quotes_tdx import ex_client as _ex_cli
from app.plugins.quotes_tdx import f10 as _f10
from app.plugins.quotes_tdx import live_hub as _hub
from app.plugins.quotes_tdx import order as _order


class TdxQuotesProvider:
    """实现 QuotesProvider 协议的 eltdx 提供方门面。"""

    def call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return _cli.call(fn_name, *args, **kwargs)

    def hist_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return _cli.hist_call(fn_name, *args, **kwargs)

    def depth(self, glb: str) -> Any:
        return _cli.depth(glb)

    def today_ticks(self, glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]:
        return _cli.today_ticks(glb, pages=pages, page_size=page_size)

    def minute_bars(self, glb: str, count: int = 241) -> list[Any]:
        return _cli.minute_bars(glb, count=count)

    def daily_bars(self, glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
        return _cli.daily_bars(glb, count=count, adjust=adjust)

    def index_daily_bars(self, ts_code: str, count: int = 40) -> list[dict[str, Any]]:
        return _cli.index_daily_bars(ts_code, count=count)

    def stock_aux(self, glb: str) -> dict[str, Any]:
        return _cli.stock_aux(glb)

    def minute_bars_history(self, glb: str, date8: str) -> list[dict[str, Any]]:
        return _cli.minute_bars_history(glb, date8)

    def minute_bars_days(self, glb: str, days: int = 5) -> dict[str, list[Any]]:
        return _cli.minute_bars_days(glb, days=days)

    def xdxr(self, ts_code: str) -> list[dict[str, Any]]:
        return _cli.xdxr(ts_code)

    def free_float(self, glb: str) -> float | None:
        return _cli.free_float(glb)

    def order_metrics(self, glb: str) -> dict[str, float | None]:
        return _order.order_metrics(glb)

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        return _order.order_quote(ts_code)

    def build_quote5_payload(
        self, ts_code: str, rec: Any, ticks: Any = None,
        aux: dict[str, Any] | None = None, asof: str | None = None,
    ) -> dict[str, Any]:
        return _order.build_quote5_payload(ts_code, rec, ticks=ticks, aux=aux, asof=asof)

    def resolve_global_index(self, code: str) -> dict[str, Any] | None:
        return _ex_cat.resolve_global_index(code)

    def global_ex_ticks(self, *args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return _ex_cli.global_ex_ticks(*args, **kwargs)

    def global_ex_kline(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return _ex_cli.global_ex_kline(code, **kwargs)

    def global_ex_intraday(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return _ex_cli.global_ex_intraday(code, **kwargs)

    def global_ex_quote(self, codes: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return _ex_cli.global_ex_quote(codes, **kwargs)

    def warm_global_catalog(self, **kwargs: Any) -> int:
        return _ex_cat.warm_global_catalog(**kwargs)

    def search_global_symbols(self, q: str, **kwargs: Any) -> list[dict[str, Any]]:
        return _ex_cat.search_global_symbols(q, **kwargs)

    def f10_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return _f10.f10_call(fn_name, *args, **kwargs)

    def f10_b1_flow(self, glb: str) -> dict[str, Any]:
        return _f10.f10_b1_flow(glb)

    def f10_b1_finance(self, glb: str) -> dict[str, Any]:
        return _f10.f10_b1_finance(glb)

    def money_flow_daily(self, code: str) -> list[dict[str, Any]]:
        return _f10.money_flow_daily(code)

    def ths_index_weekly(self, code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
        return _f10.ths_index_weekly(code, start8, end8=end8)

    def http_get_text(self, url: str, **kwargs: Any) -> tuple[int, str]:
        return _f10.http_get_text(url, **kwargs)

    def reset_ex_cache(self) -> None:
        _ex_cli.reset_ex_cache()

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
