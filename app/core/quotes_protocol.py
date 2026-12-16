# -*- coding: utf-8 -*-
"""L0 行情 / 整推 / 实时中枢 / AMV 快照抽象协议与空实现（NullProvider）。

微内核只依赖本协议与运行时钩子，零外部行情 SDK 耦合；
当对应 provider 插件未启用或被拔出时，自动降级至 NullProvider，确保零崩溃。
"""
from __future__ import annotations

import datetime as _dt
import time
from typing import Any, Callable, Iterable, Optional, Protocol, Sequence, runtime_checkable


PROVIDER_HOOK_NAMES: tuple[str, ...] = (
    "quotes.provider", "live_quotes.provider",
    "live_quotes.start", "live_quotes.stop", "live_quotes.status",
    "feed.provider", "feed.start", "feed.stop", "amv_live.provider",
)


def clear_provider_hooks(hooks: dict[str, Any]) -> None:
    """清理上一轮应用实例注册的 L0 行情/整推/实时快照 provider 钩子。"""
    for name in PROVIDER_HOOK_NAMES:
        hooks.pop(name, None)


def resolve_provider(hook_name: str, fallback: Any) -> Any:
    """从核心钩子表解析已注册的 provider 实例；未注册或返回 None 时回退到 NullProvider。"""
    from app.core.contract import get_hook  # noqa: PLC0415

    hook = get_hook(hook_name)
    if callable(hook):
        prov = hook()
        if prov is not None:
            return prov
    return fallback


@runtime_checkable
class QuotesProvider(Protocol):
    """按需行情、外盘扩展、F10 与下单快照提供方协议。"""

    def call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any: ...
    def hist_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any: ...
    def depth(self, glb: str) -> Any: ...
    def today_ticks(self, glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]: ...
    def minute_bars(self, glb: str, count: int = 241) -> list[Any]: ...
    def daily_bars(self, glb: str, count: int = 8, adjust: str | None = None) -> list[Any]: ...
    def index_daily_bars(self, ts_code: str, count: int = 40) -> list[dict[str, Any]]: ...
    def stock_aux(self, glb: str) -> dict[str, Any]: ...
    def minute_bars_history(self, glb: str, date8: str) -> list[dict[str, Any]]: ...
    def minute_bars_days(self, glb: str, days: int = 5) -> dict[str, list[Any]]: ...
    def xdxr(self, ts_code: str) -> list[dict[str, Any]]: ...
    def free_float(self, glb: str) -> float | None: ...
    def order_metrics(self, glb: str) -> dict[str, float | None]: ...
    def order_quote(self, ts_code: str) -> dict[str, Any]: ...
    def build_quote5_payload(
        self, ts_code: str, rec: Any, ticks: Any = None,
        aux: dict[str, Any] | None = None, asof: str | None = None,
    ) -> dict[str, Any]: ...
    def global_ex_ticks(self, *args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]: ...
    def global_ex_kline(self, code: str, **kwargs: Any) -> dict[str, Any]: ...
    def global_ex_intraday(self, code: str, **kwargs: Any) -> dict[str, Any]: ...
    def global_ex_quote(self, codes: Any, **kwargs: Any) -> dict[str, dict[str, Any]]: ...
    def warm_global_catalog(self, **kwargs: Any) -> int: ...
    def search_global_symbols(self, q: str, **kwargs: Any) -> list[dict[str, Any]]: ...
    def f10_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any: ...
    def f10_b1_flow(self, glb: str) -> dict[str, Any]: ...
    def f10_b1_finance(self, glb: str) -> dict[str, Any]: ...
    def money_flow_daily(self, code: str) -> list[dict[str, Any]]: ...
    def ths_index_weekly(self, code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None: ...
    def http_get_text(self, url: str, **kwargs: Any) -> tuple[int, str]: ...
    def reset(self) -> None: ...


class NullQuotesProvider:
    """行情 provider 缺失/禁用时的安全空实现。"""

    def call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return None

    def hist_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return None

    def depth(self, glb: str) -> Any:
        return None

    def today_ticks(self, glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]:
        return []

    def minute_bars(self, glb: str, count: int = 241) -> list[Any]:
        return []

    def daily_bars(self, glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
        return []

    def index_daily_bars(self, ts_code: str, count: int = 40) -> list[dict[str, Any]]:
        return []

    def stock_aux(self, glb: str) -> dict[str, Any]:
        return {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}

    def minute_bars_history(self, glb: str, date8: str) -> list[dict[str, Any]]:
        return []

    def minute_bars_days(self, glb: str, days: int = 5) -> dict[str, list[Any]]:
        return {}

    def xdxr(self, ts_code: str) -> list[dict[str, Any]]:
        return []

    def free_float(self, glb: str) -> float | None:
        return None

    def order_metrics(self, glb: str) -> dict[str, float | None]:
        return {"atr14": None, "ma5": None}

    def order_quote(self, ts_code: str) -> dict[str, Any]:
        return {}

    def build_quote5_payload(
        self, ts_code: str, rec: Any, ticks: Any = None,
        aux: dict[str, Any] | None = None, asof: str | None = None,
    ) -> dict[str, Any]:
        return {
            "code": str(ts_code or ""),
            "last": None, "pre_close": None, "change": None, "change_pct": None,
            "high": None, "low": None, "limit_up": None, "limit_down": None,
            "quote_time": None, "asks": [], "bids": [],
            "stats": {"now_vol": None, "total_vol": None, "outer": None,
                      "inner": None, "turnover": None, "vol_ratio": None},
            "ticks": list(ticks or []), "asof": asof or "", "source": "null",
        }

    def global_ex_ticks(self, *args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return {}

    def global_ex_kline(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False, "code": str(code or "").strip(), "ex_code": "",
            "name": "", "period": str(kwargs.get("period", "d") or "d"),
            "bars": [], "float_shares": None,
        }

    def global_ex_intraday(self, code: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False, "code": str(code or "").strip(), "ex_code": "",
            "name": "", "date": "", "prev_close": None, "last_price": None,
            "slots": [], "points": [],
        }

    def global_ex_quote(self, codes: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return {}

    def warm_global_catalog(self, **kwargs: Any) -> int:
        return 0

    def search_global_symbols(self, q: str, **kwargs: Any) -> list[dict[str, Any]]:
        return []

    def f10_call(self, fn_name: str, *args: Any, **kwargs: Any) -> Any:
        return None

    def f10_b1_flow(self, glb: str) -> dict[str, Any]:
        return {}

    def f10_b1_finance(self, glb: str) -> dict[str, Any]:
        return {}

    def money_flow_daily(self, code: str) -> list[dict[str, Any]]:
        return []

    def ths_index_weekly(self, code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
        return None

    def http_get_text(self, url: str, **kwargs: Any) -> tuple[int, str]:
        return 503, ""

    def reset(self) -> None:
        return None


@runtime_checkable
class FeedProvider(Protocol):
    """整推行情订阅提供方协议。"""

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def ensure(self, codes: Iterable[str]) -> None: ...
    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None: ...
    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None: ...
    def quote(self, code: str) -> dict | None: ...
    def snapshot(self, codes: Iterable[str]) -> dict[str, dict]: ...
    def order_quote(self, ts_code: str) -> dict[str, Any]: ...
    def status(self) -> dict[str, Any]: ...


class NullFeedProvider:
    """整推行情 provider 缺失/禁用时的安全空实现。"""

    def start(self) -> None: return None
    def stop(self) -> None: return None
    def ensure(self, codes: Iterable[str]) -> None: return None
    def add_listener(self, fn: Callable[[dict[str, dict]], None]) -> None: return None
    def set_interest_provider(self, fn: Callable[[], Iterable[str]] | None) -> None: return None
    def quote(self, code: str) -> dict | None: return None
    def snapshot(self, codes: Iterable[str]) -> dict[str, dict]: return {}
    def order_quote(self, ts_code: str) -> dict[str, Any]: return {}

    def status(self) -> dict[str, Any]:
        return {
            "state": "DISABLED",
            "connected": False,
            "subscribed": [],
            "subscribed_count": 0,
            "codes": [],
            "codes_count": 0,
            "tick_count": 0,
            "last_tick_at": None,
            "last_tick_age_s": None,
            "reconnect_count": 0,
            "error": None,
            "queue_len": 0,
            "dropped": 0,
            "listener_errors": 0,
            "interest_provider": False,
            "interest_errors": 0,
            "host": "disabled",
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }


@runtime_checkable
class LiveQuotesProvider(Protocol):
    """统一实时行情中枢提供方协议。"""

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def live_snapshot(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, Any]: ...
    def live_quotes_map(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]: ...
    def live_quote(self, code: str, **kwargs: Any) -> dict[str, Any] | None: ...
    def live_indices(self, **kwargs: Any) -> dict[str, dict[str, Any]]: ...
    def status(self, now: _dt.datetime | None = None) -> dict[str, Any]: ...
    def reset(self) -> None: ...


class NullLiveQuotesProvider:
    """实时行情中枢 provider 缺失/禁用时的安全空实现。"""

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def live_snapshot(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, Any]:
        return {
            "trade_date": None,
            "asof": None,
            "phase": "disabled",
            "frozen_close": False,
            "source": "live_quotes:disabled",
            "count": 0,
            "quotes": {},
        }

    def live_quotes_map(self, codes: Iterable[str] | None = None, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return {}

    def live_quote(self, code: str, **kwargs: Any) -> dict[str, Any] | None:
        return None

    def live_indices(self, **kwargs: Any) -> dict[str, dict[str, Any]]:
        return {}

    def status(self, now: _dt.datetime | None = None) -> dict[str, Any]:
        return {
            "running": False,
            "trade_date": None,
            "asof": None,
            "source": "live_quotes:disabled",
            "phase": "disabled",
            "in_continuous_session": False,
            "frozen_close": {"ashares": False, "etfs": False, "indices": False},
            "all_frozen": False,
            "counts": {"total": 0, "ashares": 0, "etfs": 0, "indices": 0, "adhoc": 0},
            "ring_depth": {"ashares": 0, "etfs": 0, "indices": 0},
            "groups": {},
            "disk": {
                "dir": None,
                "quotes_file": None,
                "quotes_exists": False,
                "last_save_at": None,
                "last_ring_save_at": None,
            },
        }

    def reset(self) -> None:
        return None


@runtime_checkable
class AmvLiveProvider(Protocol):
    """实时活跃市值逐股快照提供方协议。"""

    def snapshot(self) -> Optional[dict]: ...
    def last_error(self) -> Optional[str]: ...
    def in_session(self) -> bool: ...
    def cached_at(self) -> float: ...
    def reset_cache(self) -> None: ...


class NullAmvLiveProvider:
    """AMV 实时快照 provider 缺失/禁用时的安全空实现。"""

    def snapshot(self) -> Optional[dict]: return None
    def last_error(self) -> Optional[str]: return "disabled"
    def in_session(self) -> bool: return False
    def cached_at(self) -> float: return 0.0
    def reset_cache(self) -> None: return None


NULL_QUOTES_PROVIDER = NullQuotesProvider()
NULL_FEED_PROVIDER = NullFeedProvider()
NULL_LIVE_QUOTES_PROVIDER = NullLiveQuotesProvider()
NULL_AMV_LIVE_PROVIDER = NullAmvLiveProvider()
