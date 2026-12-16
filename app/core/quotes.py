# -*- coding: utf-8 -*-
"""行情源 L0 门面（薄回放闸门 + 纯代码归一，所有实时/外盘/F10 委派 quotes.provider 钩子）。"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlsplit

from app.core.quotes_protocol import NULL_QUOTES_PROVIDER, resolve_provider

# 只读历史/静态 RPC 白名单（CONTRACT §4.1）：严禁放行任何实时行情/实时排行/当日逐笔 RPC
HIST_ALLOWED_METHODS: frozenset[str] = frozenset({
    "bars.get", "minutes.history", "trades.history", "auctions.series",
    "corporate.adjustment_factors", "corporate.capital_changes",
    "codes.all_a_shares", "codes.all_etfs", "codes.all_indices",
    "codes.etfs", "codes.latest_stock_list",
    "helpers.index_members", "helpers.board_quotes", "helpers.board_members",
    "workdays.is_trading_day", "workdays.trading_days",
    "workdays.prev_trading_day", "workdays.next_trading_day",
    "workdays.is_workday", "workdays.range",
    "workdays.previous_workday", "workdays.next_workday",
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
    "^IXIC": _spec("^IXIC", 12, "A_IXIC", "纳斯达克"),
    "^GSPC": _spec("^GSPC", 12, "A_SPX", "标普500"),
    "^DJI": _spec("^DJI", 12, "A_DJI", "道琼斯"),
    "^N225": _spec("^N225", 12, "NK0Y", "日经225", ("C_NQJP",)),
    "^KS11": _spec("^KS11", 12, "D_NQKR", "韩国KOSPI"),
    "NQ=F": _spec("NQ=F", 12, "A_NDX", "纳指期货"),
    "^HSI": _spec("^HSI", 27, "HSI", "恒生指数"),
    "A_IXIC": _spec("A_IXIC", 12, "A_IXIC", "纳斯达克"),
    "A_SPX": _spec("A_SPX", 12, "A_SPX", "标普500"),
    "A_DJI": _spec("A_DJI", 12, "A_DJI", "道琼斯"),
    "A_NDX": _spec("A_NDX", 12, "A_NDX", "纳斯达克100"),
    "NK0Y": _spec("NK0Y", 12, "NK0Y", "日经225期指", ("C_NQJP",)),
    "C_NQJP": _spec("C_NQJP", 12, "C_NQJP", "纳斯达克日本"),
    "D_NQKR": _spec("D_NQKR", 12, "D_NQKR", "纳斯达克韩国"),
    "A_SOX": _spec("A_SOX", 12, "A_SOX", "费城半导体"),
    "A_HXC": _spec("A_HXC", 12, "A_HXC", "金龙中国指数"),
    "CNY0": _spec("CNY0", 12, "CNY0", "富时A50期指"),
    "HSI": _spec("HSI", 27, "HSI", "恒生指数"),
    "HZ5017": _spec("HZ5017", 27, "HZ5017", "恒生科技指数"),
    "B_DAX": _spec("B_DAX", 12, "B_DAX", "德国DAX"),
}


def _provider() -> Any:
    return resolve_provider("quotes.provider", NULL_QUOTES_PROVIDER)


def normalize(code: str) -> str | None:
    """`600519.SH` / `sh600519` / `600519` → `sh600519`；无法识别返回 None。"""
    raw = str(code or "").strip()
    if not raw:
        return None
    low = raw.lower()
    if low[:2] in ("sh", "sz", "bj") and len(low) >= 8:
        return low
    body, _, suffix = raw.partition(".")
    body = body.strip()
    if len(body) != 6 or not body.isdigit():
        return None
    sfx = suffix.upper()
    if suffix and sfx not in ("SH", "SZ", "BJ"):
        return None
    if sfx:
        return sfx.lower() + body
    if body.startswith("920") or body[0] in "48":
        return "bj" + body
    if body[0] in "659":
        return "sh" + body
    if body[0] in "013":
        return "sz" + body
    return None


def _today_str() -> str:
    """缓存归属交易日（凌晨 8 点前算前一天）。"""
    from datetime import datetime, timedelta  # noqa: PLC0415

    now = datetime.now()
    if now.hour < 8:
        now = now - timedelta(days=1)
    return now.strftime("%Y%m%d")


def to_ts_code(code: str) -> str | None:
    """反向：`sh600519` → `600519.SH`。"""
    g = normalize(code)
    if not g:
        return None
    return g[2:] + "." + {"sh": "SH", "sz": "SZ", "bj": "BJ"}[g[:2]]


def _resolve_global_index_pure(code: str) -> dict[str, Any] | None:
    if code is None:
        return None
    decoded = unquote(str(code).strip()).strip().upper()
    if not decoded:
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

    if not _sc.is_replay():
        fn = getattr(_provider(), "resolve_global_index", None)
        if callable(fn):
            res = fn(code)
            if res is not None:
                return res
    return _resolve_global_index_pure(code)


def _sim_quotes_dispatch(method: str, *args: Any, default: Any = None, **kwargs: Any) -> tuple[bool, Any]:
    """回放态硬闸门（常驻 Core）：绝不调用任何 provider，优先委派 `sim.quotes`，否则安全空值。"""
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if not _sc.is_replay():
        return False, None
    from app.core.contract import get_hook  # noqa: PLC0415

    hook = get_hook("sim.quotes")
    if callable(hook):
        res = hook(method, _sc.get_sim_context(), *args, **kwargs)
        if res is not None:
            return True, res
    return True, default


def hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    """只读历史/静态白名单通道（Core 先做白名单硬校验）。"""
    clean_name = str(fn_name or "").strip()
    if clean_name not in HIST_ALLOWED_METHODS:
        raise PermissionError(f"hist_call 仅放行只读历史/静态白名单 RPC，禁止调用: {fn_name!r}")
    return _provider().hist_call(clean_name, *args, **kwargs)


def call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    from app.core import sim_clock as _sc  # noqa: PLC0415

    if _sc.is_replay():
        return None
    return _provider().call(fn_name, *args, **kwargs)


def depth(glb: str) -> Any:
    hit, val = _sim_quotes_dispatch("depth", glb, default=None)
    return val if hit else _provider().depth(glb)


def today_ticks(glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]:
    hit, val = _sim_quotes_dispatch("today_ticks", glb, default=[], pages=pages, page_size=page_size)
    return val if hit else _provider().today_ticks(glb, pages=pages, page_size=page_size)


def minute_bars(glb: str, count: int = 241) -> list[Any]:
    hit, val = _sim_quotes_dispatch("minute_bars", glb, default=[], count=count)
    return val if hit else _provider().minute_bars(glb, count=count)


def daily_bars(glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
    hit, val = _sim_quotes_dispatch("daily_bars", glb, default=[], count=count, adjust=adjust)
    return val if hit else _provider().daily_bars(glb, count=count, adjust=adjust)


def index_daily_bars(ts_code: str, count: int = 40) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("index_daily_bars", ts_code, default=[], count=count)
    return val if hit else _provider().index_daily_bars(ts_code, count=count)


def stock_aux(glb: str) -> dict[str, Any]:
    hit, val = _sim_quotes_dispatch("stock_aux", glb, default={"avg5": None, "circ": None, "limit_up": None, "limit_down": None})
    return val if hit else _provider().stock_aux(glb)


def minute_bars_history(glb: str, date8: str) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("minute_bars_history", glb, default=[], date8=date8)
    return val if hit else _provider().minute_bars_history(glb, date8)


def minute_bars_days(glb: str, days: int = 5) -> dict[str, list[Any]]:
    hit, val = _sim_quotes_dispatch("minute_bars_days", glb, default={}, days=days)
    return val if hit else _provider().minute_bars_days(glb, days=days)


def xdxr(ts_code: str) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("xdxr", ts_code, default=[])
    return val if hit else _provider().xdxr(ts_code)


def free_float(glb: str) -> float | None:
    hit, val = _sim_quotes_dispatch("free_float", glb, default=None)
    return val if hit else _provider().free_float(glb)


def order_metrics(glb: str) -> dict[str, float | None]:
    hit, val = _sim_quotes_dispatch("order_metrics", glb, default={"atr14": None, "ma5": None})
    return val if hit else _provider().order_metrics(glb)


def order_quote(ts_code: str) -> dict[str, Any]:
    hit, val = _sim_quotes_dispatch("order_quote", ts_code, default={})
    return val if hit else _provider().order_quote(ts_code)


def build_quote5_payload(ts_code: str, rec: Any, ticks: Any = None, aux: dict[str, Any] | None = None, asof: str | None = None) -> dict[str, Any]:
    return _provider().build_quote5_payload(ts_code, rec, ticks=ticks, aux=aux, asof=asof)


def global_ex_ticks(*args: Any, **kwargs: Any) -> dict[str, dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("global_ex_ticks", *args, default={}, **kwargs)
    return val if hit else _provider().global_ex_ticks(*args, **kwargs)


def global_ex_kline(code: str, *, period: str = "d", count: int = 240, start: int = 0, timeout: float = 5.0, client_factory: Any = None) -> dict[str, Any]:
    spec = resolve_global_index(code)
    sealed = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "period": str(period or "d").strip().lower() or "d", "bars": [], "float_shares": None}
    hit, val = _sim_quotes_dispatch("global_ex_kline", code, default=sealed, period=period, count=count, start=start, timeout=timeout, client_factory=client_factory)
    return val if hit else _provider().global_ex_kline(code, period=period, count=count, start=start, timeout=timeout, client_factory=client_factory)


def global_ex_intraday(code: str, *, query_date: Any = None, timeout: float = 5.0, client_factory: Any = None) -> dict[str, Any]:
    spec = resolve_global_index(code)
    sealed = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "date": "", "prev_close": None, "last_price": None, "slots": [], "points": []}
    hit, val = _sim_quotes_dispatch("global_ex_intraday", code, default=sealed, query_date=query_date, timeout=timeout, client_factory=client_factory)
    return val if hit else _provider().global_ex_intraday(code, query_date=query_date, timeout=timeout, client_factory=client_factory)


def global_ex_quote(codes: Any, *, timeout: float = 4.0, client_factory: Any = None) -> dict[str, dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("global_ex_quote", codes, default={}, timeout=timeout, client_factory=client_factory)
    return val if hit else _provider().global_ex_quote(codes, timeout=timeout, client_factory=client_factory)


def warm_global_catalog(*, blocking: bool = False, client_factory: Any = None) -> int:
    hit, val = _sim_quotes_dispatch("warm_global_catalog", default=0, blocking=blocking, client_factory=client_factory)
    return int(val or 0) if hit else _provider().warm_global_catalog(blocking=blocking, client_factory=client_factory)


def search_global_symbols(q: str, *, limit: int = 12, client_factory: Any = None) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("search_global_symbols", q, default=[], limit=limit, client_factory=client_factory)
    return val if hit else _provider().search_global_symbols(q, limit=limit, client_factory=client_factory)


def f10_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    hit, val = _sim_quotes_dispatch("f10_call", fn_name, *args, default=None, **kwargs)
    return val if hit else _provider().f10_call(fn_name, *args, **kwargs)


_f10_call = f10_call


def f10_b1_flow(glb: str) -> dict[str, Any]:
    hit, val = _sim_quotes_dispatch("f10_b1_flow", glb, default={})
    return val if hit else _provider().f10_b1_flow(glb)


def f10_b1_finance(glb: str) -> dict[str, Any]:
    hit, val = _sim_quotes_dispatch("f10_b1_finance", glb, default={})
    return val if hit else _provider().f10_b1_finance(glb)


def money_flow_daily(code: str) -> list[dict[str, Any]]:
    hit, val = _sim_quotes_dispatch("money_flow_daily", code, default=[])
    return val if hit else _provider().money_flow_daily(code)


def ths_index_weekly(code: str, start8: Any, end8: Any = None) -> list[dict[str, Any]] | None:
    hit, val = _sim_quotes_dispatch("ths_index_weekly", code, start8, default=None, end8=end8)
    return val if hit else _provider().ths_index_weekly(code, start8, end8=end8)


def http_get_text(url: str, *, headers: dict[str, str] | None = None, timeout: float = 6.0, use_proxy: bool = True, encoding: str = "utf-8") -> tuple[int, str]:
    hit, val = _sim_quotes_dispatch("http_get_text", url, default=(503, ""), headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)
    if hit:
        return val
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"仅支持 http/https URL: {url!r}")
    return _provider().http_get_text(url, headers=headers, timeout=timeout, use_proxy=use_proxy, encoding=encoding)


from .live_quotes import (  # noqa: E402, F401
    live_indices,
    live_quote,
    live_quotes_map,
    live_reset,
    live_snapshot,
    live_status,
)


def reset() -> None:
    """清缓存并重置提供方连接。"""
    _provider().reset()
    live_reset()
