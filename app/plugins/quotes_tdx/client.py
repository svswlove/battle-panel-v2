# -*- coding: utf-8 -*-
"""eltdx A 股行情客户端（7709 单例 + 只读历史连接池 + 盘口/K线/XDXR，quotes_tdx）。"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.core.paths import WS
from app.plugins.quotes_tdx.client_cache import (  # noqa: F401
    XDXR_CATEGORY,
    _Cache,
    _is_index,
    _tdx_market,
    _xdxr_event,
    normalize,
    to_ts_code,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.client")

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_TTL = 3.0
TICKS_TTL = 20.0
BARS_PAGE = 720

_CTX: Any = None
_LOCK = threading.Lock()
_CLIENT: Any = None
_HIST_LOCK = threading.Lock()
_HIST_CLIENT: Any = None

_HIST_METHOD_ALIASES: dict[str, str] = {
    "workdays.is_trading_day": "workdays.is_workday",
    "workdays.trading_days": "workdays.range",
    "workdays.prev_trading_day": "workdays.previous_workday",
    "workdays.next_trading_day": "workdays.next_workday",
}

_depth_cache = _Cache(keep=128)
_ticks_cache = _Cache()
_bars_cache = _Cache(keep=256)
_aux_cache = _Cache(keep=128)
_xdxr_cache = _Cache(keep=64)
_B1_FLOW_CACHE = _Cache(keep=256)
_B1_FIN_CACHE = _Cache(keep=256)
_order_metrics_cache = _Cache(keep=512)
_ff_cache = _Cache(keep=1024)
_FF_TTL_S = 12 * 3600.0
_FF_FAIL_COOLDOWN_S = 600.0
_FF_FAIL_UNTIL = 0.0


def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx


def get_context() -> Any:
    return _CTX


def import_eltdx() -> Any:
    """通过 ctx.import_provider_sdk('eltdx') 受控导入 eltdx（零 sys.path 改动）。"""
    if _CTX is not None:
        return _CTX.import_provider_sdk("eltdx")
    import eltdx  # noqa: PLC0415

    return eltdx


def _client() -> Any:
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    try:
        _CLIENT = import_eltdx().TdxClient(timeout=6, probe_hosts=False)
    except Exception:  # noqa: BLE001
        _CLIENT = None
    return _CLIENT


def _drop_client() -> None:
    global _CLIENT
    try:
        if _CLIENT is not None:
            _CLIENT.close()
    except Exception:  # noqa: BLE001
        pass
    _CLIENT = None


def _hist_client() -> Any:
    global _HIST_CLIENT
    with _HIST_LOCK:
        if _HIST_CLIENT is not None:
            return _HIST_CLIENT
        try:
            _HIST_CLIENT = import_eltdx().TdxClient(timeout=8, probe_hosts=False, pool_size=4)
        except Exception:  # noqa: BLE001
            _HIST_CLIENT = None
        return _HIST_CLIENT


def _drop_hist_client(expected: Any = None) -> None:
    global _HIST_CLIENT
    with _HIST_LOCK:
        if expected is not None and _HIST_CLIENT is not expected:
            return
        cli = _HIST_CLIENT
        _HIST_CLIENT = None
    try:
        if cli is not None:
            cli.close()
    except Exception:  # noqa: BLE001
        pass


def _resolve_hist_callable(cli: Any, fn_name: str) -> Any:
    for cand in (fn_name, _HIST_METHOD_ALIASES.get(fn_name)):
        if not cand:
            continue
        target = cli
        ok = True
        for part in cand.split("."):
            if not hasattr(target, part):
                ok = False
                break
            target = getattr(target, part)
        if ok and callable(target):
            return target
    raise AttributeError(f"eltdx client missing method: {fn_name}")


def hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    clean_name = str(fn_name or "").strip()
    for attempt in (0, 1):
        cli = _hist_client()
        if cli is None:
            return None
        try:
            return _resolve_hist_callable(cli, clean_name)(*args, **kwargs)
        except Exception:  # noqa: BLE001
            if attempt == 1:
                return None
            _drop_hist_client(expected=cli)
    return None


def call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    with _LOCK:
        for attempt in (0, 1):
            cli = _client()
            if cli is None:
                return None
            try:
                target = cli
                for part in fn_name.split("."):
                    target = getattr(target, part)
                return target(*args, **kwargs)
            except Exception:  # noqa: BLE001
                if attempt == 1:
                    return None
                _drop_client()
        return None


def depth(glb: str) -> Any:
    def _load() -> Any:
        res = call("quotes.get_depth", [glb])
        recs = getattr(res, "records", None) or ()
        return recs[0] if recs else None

    return _depth_cache.get_or_load(glb, DEFAULT_TTL, _load)


def today_ticks(glb: str, pages: int = 6, page_size: int = 1800) -> list[Any]:
    def _load() -> list[Any] | None:
        pages_data: list[list[Any]] = []
        for page in range(pages):
            try:
                part = call("trades.today", glb, start=page * page_size, count=page_size)
            except Exception:  # noqa: BLE001
                break
            if part is None:
                break
            chunk = list(getattr(part, "ticks", ()) or ())
            n = int(getattr(part, "count", 0) or 0)
            if chunk:
                pages_data.append(chunk)
            if n < page_size:
                break
        out: list[Any] = []
        for chunk in reversed(pages_data):
            out.extend(chunk)
        return out or None

    return _ticks_cache.get_or_load(glb, TICKS_TTL, _load) or []


def minute_bars(glb: str, count: int = 241) -> list[Any]:
    key = f"{glb}:{count}"

    def _load() -> list[Any] | None:
        res = call("bars.get", glb, period="1m", count=max(count, 241) * 2)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        if not rows:
            return None
        last_t = getattr(rows[-1], "time", None)
        last_day = last_t.strftime("%Y%m%d") if hasattr(last_t, "strftime") else ""
        if last_day:
            rows = [
                b for b in rows
                if hasattr(getattr(b, "time", None), "strftime")
                and getattr(b, "time").strftime("%Y%m%d") == last_day
            ]
        rows.sort(key=lambda b: getattr(b, "time", None))
        return rows or None

    return _bars_cache.get_or_load(key, DEFAULT_TTL, _load) or []


def daily_bars(glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
    key = f"{glb}:d:{count}:{adjust or 'raw'}"

    def _load() -> list[Any] | None:
        kwargs: dict[str, Any] = {"period": "day", "count": count}
        if adjust:
            kwargs["adjust"] = adjust
        res = call("bars.get", glb, **kwargs)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        return rows or None

    return _bars_cache.get_or_load(key, 60.0, _load) or []


def index_daily_bars(ts_code: str, count: int = 40) -> list[dict[str, Any]]:
    glb = normalize(ts_code)
    if not glb or count <= 0:
        return []
    key = f"{glb}:idxd:{count}"
    hit = _bars_cache.get(key, 60.0)
    if hit is not None:
        return hit
    res = call("bars.get", glb, period="day", count=int(count))
    rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
    out: list[dict[str, Any]] = []
    for b in rows:
        t = getattr(b, "time", None)
        if not hasattr(t, "strftime"):
            continue
        try:
            out.append({
                "date8": t.strftime("%Y%m%d"),
                "o": float(b.open), "h": float(b.high),
                "l": float(b.low), "c": float(b.close),
                "amount": float(getattr(b, "amount", 0.0) or 0.0) or None,
            })
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda x: x["date8"])
    _bars_cache.put(key, out)
    return out


def stock_aux(glb: str) -> dict[str, Any]:
    key = f"{glb}:aux"

    def _load() -> dict[str, Any]:
        out: dict[str, Any] = {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
        today = None
        try:
            rows = daily_bars(glb, 8)
            for b in reversed(rows):
                t = getattr(b, "time", None)
                if hasattr(t, "strftime"):
                    today = t.strftime("%Y%m%d")
                    break
            vols = [
                float(v) for b in rows
                if (v := getattr(b, "volume_lots", None))
                and today
                and hasattr(getattr(b, "time", None), "strftime")
                and getattr(b, "time").strftime("%Y%m%d") < today
            ]
            if len(vols) >= 5:
                out["avg5"] = sum(vols[-5:]) / 5.0
        except Exception:  # noqa: BLE001
            today = None
        try:
            prof = call("helpers.stock_profile_table", [glb])
            rows = getattr(prof, "rows", None) or ()
            if rows:
                out["circ"] = getattr(rows[0], "circulating_shares", None)
        except Exception:  # noqa: BLE001
            pass
        try:
            day = today
            if not day:
                rows = daily_bars(glb, 2)
                if rows:
                    t = getattr(rows[-1], "time", None)
                    day = t.strftime("%Y%m%d") if hasattr(t, "strftime") else None
            lim = call("helpers.daily_price_limits", [glb], trade_date=day) if day else None
            rows2 = getattr(lim, "rows", None) or ()
            if rows2:
                out["limit_up"] = getattr(rows2[0], "limit_up_price", None)
                out["limit_down"] = getattr(rows2[0], "limit_down_price", None)
        except Exception:  # noqa: BLE001
            pass
        return out

    return _aux_cache.get_or_load(key, 60.0, _load)


def minute_bars_history(glb: str, date8: str) -> list[dict[str, Any]]:
    d8 = "".join(ch for ch in str(date8 or "") if ch.isdigit())[:8]
    if len(d8) != 8:
        return []
    key = f"{glb}:hist:{d8}"
    hit = _bars_cache.get(key, 120.0)
    if hit is not None:
        return hit
    try:
        res = call("minutes.history", glb, f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}")
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for pt in (getattr(res, "points", None) or []):
        tl = str(getattr(pt, "time_label", "") or "")[:5]
        if len(tl) != 5 or tl[2] != ":":
            continue
        try:
            price = float(getattr(pt, "price", 0) or 0)
            vol_lots = float(getattr(pt, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue
        v_shares = vol_lots * 100.0
        out.append({
            "t": f"{d8} {tl}", "o": price, "h": price, "l": price, "c": price,
            "v": round(v_shares, 2), "amount": round(price * v_shares, 2),
        })
    try:
        pc = getattr(res, "prev_close", None)
        pc = float(pc) if pc else None
    except (TypeError, ValueError):
        pc = None
    if pc is not None and pc > 0:
        for b in out:
            b["pc"] = pc
    if out:
        _bars_cache.put(key, out)
    return out


def _bars_page(glb: str, period: str, count: int) -> list[Any]:
    out: list[Any] = []
    offset, remaining = 0, count
    while remaining > 0:
        take = min(BARS_PAGE, remaining)
        res = call("bars.get", glb, period=period, start=offset, count=take)
        rows = list(getattr(res, "bars", ()) or ()) if res is not None else []
        if not rows:
            break
        out.extend(rows)
        offset += take
        remaining -= take
        if len(rows) < take:
            break
    return out


def minute_bars_days(glb: str, days: int = 5) -> dict[str, list[Any]]:
    days = max(1, min(10, int(days)))
    key = f"{glb}:md:{days}"

    def _load() -> dict[str, list[Any]] | None:
        rows = _bars_page(glb, "1m", int(days * 241 * 1.2))
        out: dict[str, list[Any]] = {}
        for b in rows:
            t = getattr(b, "time", None)
            if hasattr(t, "strftime"):
                out.setdefault(t.strftime("%Y%m%d"), []).append(b)
        for d in out:
            out[d].sort(key=lambda b: getattr(b, "time", None))
        keep = sorted(out)[-days:]
        out = {d: out[d] for d in keep}
        return out or None

    return _bars_cache.get_or_load(key, 60.0, _load) or {}


def xdxr(ts_code: str) -> list[dict[str, Any]]:
    if _is_index(ts_code):
        return []
    market = _tdx_market(ts_code)
    raw = str(ts_code or "").split(".")[0]
    if market is None or not raw:
        return []
    glb = ("sh" if market == 1 else "sz") + raw
    key = "%s:%s" % (glb, time.strftime("%Y%m%d"))
    hit = _xdxr_cache.get(key, 12 * 3600.0)
    if hit is not None:
        return list(hit)
    block = call("corporate.capital_changes", glb)
    recs = list(getattr(block, "records", None) or ()) if block is not None else []
    out = [ev for rec in recs if (ev := _xdxr_event(rec)) is not None]
    out.sort(key=lambda e: e["date"])
    if out:
        _xdxr_cache.put(key, out)
    return out


def free_float(glb: str) -> float | None:
    global _FF_FAIL_UNTIL
    g = normalize(glb)
    if not g:
        return None
    hit = _ff_cache.get(g, _FF_TTL_S)
    if hit is not None:
        return float(hit)
    if time.monotonic() < _FF_FAIL_UNTIL:
        return None

    def _load() -> float | None:
        global _FF_FAIL_UNTIL
        with _LOCK:
            if time.monotonic() < _FF_FAIL_UNTIL:
                return None
            for attempt in (0, 1):
                cli = _client()
                if cli is None:
                    return None
                try:
                    res = cli.helpers.daily_share_capital([g])
                except Exception as exc:  # noqa: BLE001
                    if type(exc).__name__ == "ResourceFormatError":
                        _FF_FAIL_UNTIL = time.monotonic() + _FF_FAIL_COOLDOWN_S
                        logger.warning("quotes_tdx.free_float circuit-broken %ds: %s", int(_FF_FAIL_COOLDOWN_S), exc)
                        return None
                    if attempt == 1:
                        return None
                    _drop_client()
                    continue
                rows = list(getattr(res, "rows", None) or ()) if res is not None else []
                matched: float | None = None
                for row in rows:
                    fc, ff_raw = getattr(row, "full_code", None), getattr(row, "free_float_shares", None)
                    try:
                        ff = float(ff_raw) if ff_raw else 0.0
                    except (TypeError, ValueError):
                        ff = 0.0
                    if ff > 0:
                        fc_norm = str(fc).lower() if fc else ""
                        if fc_norm:
                            _ff_cache.put(fc_norm, ff)
                        if fc_norm == g or (len(rows) == 1 and matched is None):
                            matched = ff
                return matched
            return None

    return _ff_cache.get_or_load(g, _FF_TTL_S, _load)


def reset_client_caches() -> None:
    global _FF_FAIL_UNTIL
    for cache in (_depth_cache, _ticks_cache, _bars_cache, _aux_cache, _order_metrics_cache, _xdxr_cache, _ff_cache, _B1_FLOW_CACHE, _B1_FIN_CACHE):
        cache.clear()
    _FF_FAIL_UNTIL = 0.0
    with _LOCK:
        _drop_client()
    _drop_hist_client()
