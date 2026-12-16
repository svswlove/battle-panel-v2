# -*- coding: utf-8 -*-
"""行情源 L0 门面（薄回放闸门 + 纯代码归一，所有实时/外盘/F10 委派 quotes.provider 钩子）。"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlsplit

from app.core.quotes_protocol import NULL_QUOTES_PROVIDER, resolve_provider
from .live_quotes import (  # noqa: F401
    live_indices, live_quote, live_quotes_map, live_reset, live_snapshot, live_status,
)

HIST_ALLOWED_METHODS: frozenset[str] = frozenset({
    "bars.get", "minutes.history", "trades.history", "auctions.series",
    "corporate.adjustment_factors", "corporate.capital_changes",
    "codes.all_a_shares", "codes.all_etfs", "codes.all_indices", "codes.etfs", "codes.latest_stock_list",
    "helpers.index_members", "helpers.board_quotes", "helpers.board_members",
    "workdays.is_trading_day", "workdays.trading_days", "workdays.prev_trading_day", "workdays.next_trading_day",
    "workdays.is_workday", "workdays.range", "workdays.previous_workday", "workdays.next_workday",
    "workdays.iter_days", "workdays.today", "workdays.today_is_workday",
})
XDXR_CATEGORY: dict[int, str] = {
    1: "除权除息", 2: "送配股上市", 3: "非流通股上市", 4: "未知", 5: "股本变化",
    6: "增发新股", 7: "股份回购", 8: "增发新股上市", 9: "转配股上市",
    10: "可转债上市", 11: "扩缩股", 12: "非流通股缩股", 13: "送认购权证", 14: "送认沽权证",
}
DEFAULT_INTL_CODES: tuple[str, ...] = ("A_DJI", "A_SPX", "A_IXIC", "NK0Y", "C_NQJP", "D_NQKR")
_US_TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,9}$")
_HK_DIGITS_RE = re.compile(r"^\d{4,5}$")


def _spec(code: str, market: int, ex_code: str, name: str, fallbacks: tuple[str, ...] = ()) -> dict[str, Any]:
    return {"code": code, "market": market, "ex_code": ex_code, "fallbacks": fallbacks, "name": name, "decimals": 2, "kind": "外盘", "is_stock": False}


GLOBAL_INDEX_SPECS: dict[str, dict[str, Any]] = {
    row[0]: _spec(*row) for row in (
        ("^IXIC", 12, "A_IXIC", "纳斯达克"), ("^GSPC", 12, "A_SPX", "标普500"),
        ("^DJI", 12, "A_DJI", "道琼斯"), ("^N225", 12, "NK0Y", "日经225", ("C_NQJP",)),
        ("^KS11", 12, "D_NQKR", "韩国KOSPI"), ("NQ=F", 12, "A_NDX", "纳指期货"),
        ("^HSI", 27, "HSI", "恒生指数"), ("A_IXIC", 12, "A_IXIC", "纳斯达克"),
        ("A_SPX", 12, "A_SPX", "标普500"), ("A_DJI", 12, "A_DJI", "道琼斯"),
        ("A_NDX", 12, "A_NDX", "纳斯达克100"), ("NK0Y", 12, "NK0Y", "日经225期指", ("C_NQJP",)),
        ("C_NQJP", 12, "C_NQJP", "纳斯达克日本"), ("D_NQKR", 12, "D_NQKR", "纳斯达克韩国"),
        ("A_SOX", 12, "A_SOX", "费城半导体"), ("A_HXC", 12, "A_HXC", "金龙中国指数"),
        ("CNY0", 12, "CNY0", "富时A50期指"), ("HSI", 27, "HSI", "恒生指数"),
        ("HZ5017", 27, "HZ5017", "恒生科技指数"), ("B_DAX", 12, "B_DAX", "德国DAX"),
    )
}


def _provider() -> Any: return resolve_provider("quotes.provider", NULL_QUOTES_PROVIDER)


def normalize(code: str) -> str | None:
    if not (raw := str(code or "").strip()):
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) == 8 and low[2:].isascii() and low[2:].isdigit():
        return low
    body, _, suffix = raw.partition(".")
    body, sfx = body.strip(), suffix.upper()
    if len(body) != 6 or not body.isdigit() or (suffix and sfx not in ("SH", "SZ", "BJ")):
        return None
    if sfx:
        return sfx.lower() + body
    if body.startswith("920") or body[0] in "48":
        return "bj" + body
    return ("sh" + body) if body[0] in "659" else (("sz" + body) if body[0] in "013" else None)


def _today_str() -> str:
    from datetime import datetime, timedelta  # noqa: PLC0415
    now = datetime.now()
    return (now - timedelta(days=1) if now.hour < 8 else now).strftime("%Y%m%d")


def to_ts_code(code: str) -> str | None:
    return (g[2:] + "." + {"sh": "SH", "sz": "SZ", "bj": "BJ"}[g[:2]]) if (g := normalize(code)) else None


def _resolve_global_index_pure(code: str) -> dict[str, Any] | None:
    if code is None or not (decoded := unquote(str(code).strip()).strip().upper()):
        return None
    if decoded in GLOBAL_INDEX_SPECS:
        return dict(GLOBAL_INDEX_SPECS[decoded])
    us = decoded[3:].strip() if decoded.startswith("US:") else (decoded[:-3].strip() if decoded.endswith(".US") else "")
    if us and us[-1] not in "._-" and ".." not in us and _US_TICKER_RE.match(us) and any("A" <= c <= "Z" for c in us):
        return {"code": f"{us}.US", "market": 74, "ex_code": us, "fallbacks": (), "name": us, "decimals": 2, "kind": "美股", "is_stock": True}
    hk = decoded[3:].strip() if decoded.startswith("HK:") else (decoded[:-3].strip() if decoded.endswith(".HK") else "")
    if hk and _HK_DIGITS_RE.match(hk) and int(hk) > 0:
        d5 = hk.zfill(5)
        return {"code": f"{d5}.HK", "market": 48 if d5.startswith("08") else 31, "ex_code": d5, "fallbacks": (), "name": d5, "decimals": 3, "kind": "港股", "is_stock": True}
    return None


def resolve_global_index(code: str) -> dict[str, Any] | None:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    if not _sc.is_replay() and callable(fn := getattr(_provider(), "resolve_global_index", None)):
        if (res := fn(code)) is not None:
            return res
    return _resolve_global_index_pure(code)


def _sim_quotes_dispatch(method: str, *args: Any, default: Any = None, **kwargs: Any) -> tuple[bool, Any]:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    if not _sc.is_replay():
        return False, None
    from app.core.contract import get_hook  # noqa: PLC0415
    if callable(hook := get_hook("sim.quotes")) and (res := hook(method, _sc.get_sim_context(), *args, **kwargs)) is not None:
        return True, res
    return True, default


def _dispatch(method: str, *args: Any, default: Any = None, **kwargs: Any) -> Any:
    hit, val = _sim_quotes_dispatch(method, *args, default=default, **kwargs)
    return val if hit else getattr(_provider(), method)(*args, **kwargs)


def hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    if (clean_name := str(fn_name or "").strip()) not in HIST_ALLOWED_METHODS:
        raise PermissionError(f"hist_call 仅放行只读历史/静态白名单 RPC，禁止调用: {fn_name!r}")
    return _provider().hist_call(clean_name, *args, **kwargs)


def call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    from app.core import sim_clock as _sc  # noqa: PLC0415
    return None if _sc.is_replay() else _provider().call(fn_name, *args, **kwargs)


def depth(glb: str) -> Any: return _dispatch("depth", glb, default=None)
def today_ticks(glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]: return _dispatch("today_ticks", glb, default=[], pages=pages, page_size=page_size)
def minute_bars(glb: str, count: int = 241) -> list[Any]: return _dispatch("minute_bars", glb, default=[], count=count)
def daily_bars(glb: str, count: int = 8, adjust: str | None = None) -> list[Any]: return _dispatch("daily_bars", glb, default=[], count=count, adjust=adjust)
def index_daily_bars(ts_code: str, count: int = 40) -> list[dict[str, Any]]: return _dispatch("index_daily_bars", ts_code, default=[], count=count)
def stock_aux(glb: str) -> dict[str, Any]: return _dispatch("stock_aux", glb, default={"avg5": None, "circ": None, "limit_up": None, "limit_down": None})
def minute_bars_days(glb: str, days: int = 5) -> dict[str, list[Any]]: return _dispatch("minute_bars_days", glb, default={}, days=days)
def xdxr(ts_code: str) -> list[dict[str, Any]]: return _dispatch("xdxr", ts_code, default=[])
def free_float(glb: str) -> float | None: return _dispatch("free_float", glb, default=None)
def order_metrics(glb: str) -> dict[str, float | None]: return _dispatch("order_metrics", glb, default={"atr14": None, "ma5": None})
def order_quote(ts_code: str) -> dict[str, Any]: return _dispatch("order_quote", ts_code, default={})
def build_quote5_payload(ts_code: str, rec: Any, ticks: Any = None, aux: dict[str, Any] | None = None, asof: str | None = None) -> dict[str, Any]: return _provider().build_quote5_payload(ts_code, rec, ticks=ticks, aux=aux, asof=asof)
def global_ex_ticks(*args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]: return _dispatch("global_ex_ticks", *args, default={}, **kwargs)
def global_ex_quote(codes: Any, *, timeout: float = 4.0, client_factory: Any = None) -> dict[str, dict[str, Any]]: return _dispatch("global_ex_quote", codes, default={}, timeout=timeout, client_factory=client_factory)
def search_global_symbols(q: str, *, limit: int = 12, client_factory: Any = None) -> list[dict[str, Any]]: return _dispatch("search_global_symbols", q, default=[], limit=limit, client_factory=client_factory)
def f10_call(fn_name: str, *args: Any, **kwargs: Any) -> Any: return _dispatch("f10_call", fn_name, *args, default=None, **kwargs)
def f10_b1_flow(glb: str) -> dict[str, Any]: return _dispatch("f10_b1_flow", glb, default={})
def f10_b1_finance(glb: str) -> dict[str, Any]: return _dispatch("f10_b1_finance", glb, default={})
def money_flow_daily(code: str) -> list[dict[str, Any]]: return _dispatch("money_flow_daily", code, default=[])
def ths_index_weekly(code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None: return _dispatch("ths_index_weekly", code, start8, default=None, end8=end8)

_f10_call = f10_call


def minute_bars_history(glb: str, date8: str) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("minute_bars_history", glb, default=[], date8=date8)
    return val if hit else _provider().minute_bars_history(glb, date8)


def global_ex_kline(code: str, *, period: str = "d", count: int = 240, start: int = 0, timeout: float = 5.0, client_factory: Any = None) -> dict[str, Any]:
    spec = resolve_global_index(code)
    sealed = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "period": str(period or "d").strip().lower() or "d", "bars": [], "float_shares": None}
    return _dispatch("global_ex_kline", code, default=sealed, period=period, count=count, start=start, timeout=timeout, client_factory=client_factory)


def global_ex_intraday(code: str, *, query_date: Any = None, timeout: float = 5.0, client_factory: Any = None) -> dict[str, Any]:
    spec = resolve_global_index(code)
    sealed = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "date": "", "prev_close": None, "last_price": None, "slots": [], "points": []}
    return _dispatch("global_ex_intraday", code, default=sealed, query_date=query_date, timeout=timeout, client_factory=client_factory)


def warm_global_catalog(*, blocking: bool = False, client_factory: Any = None) -> int:
    hit, val = _sim_quotes_dispatch("warm_global_catalog", default=0, blocking=blocking, client_factory=client_factory)
    return int(val or 0) if hit else _provider().warm_global_catalog(blocking=blocking, client_factory=client_factory)


def http_get_text(url: str, *, headers: dict[str, str] | None = None, timeout: float = 6.0, use_proxy: bool = True, encoding: str = "utf-8") -> tuple[int, str]:
    hit, val = _sim_quotes_dispatch("http_get_text", url, default=(503, ""), headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)
    if hit:
        return val
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"仅支持 http/https URL: {url!r}")
    return _provider().http_get_text(url, headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)


def reset() -> None:
    _provider().reset()
    live_reset()
