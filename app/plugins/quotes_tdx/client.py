# -*- coding: utf-8 -*-
"""eltdx A 股行情客户端（7709 单例 + 只读历史连接池 + 盘口/K线/XDXR，quotes_tdx）。"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any

from app.core.paths import WS
from app.plugins.quotes_tdx.client_cache import (  # noqa: F401
    XDXR_CATEGORY, _Cache, _is_index, _tdx_market, _xdxr_event, normalize, to_ts_code,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.client")

ELTDX_DIR = WS / "envs" / "qmt312"
DEFAULT_TTL, TICKS_TTL, BARS_PAGE = 3.0, 20.0, 720
_FF_TTL_S, _FF_FAIL_COOLDOWN_S, _FF_FAIL_UNTIL = 12 * 3600.0, 600.0, 0.0

_CTX: Any = None
_LOCK, _CLIENT = threading.Lock(), None
_HIST_LOCK, _HIST_CLIENT = threading.Lock(), None

_HIST_METHOD_ALIASES: dict[str, str] = {
    "workdays.is_trading_day": "workdays.is_workday",
    "workdays.trading_days": "workdays.range",
    "workdays.prev_trading_day": "workdays.previous_workday",
    "workdays.next_trading_day": "workdays.next_workday",
}

_depth_cache, _ticks_cache, _bars_cache = _Cache(keep=128), _Cache(), _Cache(keep=256)
_aux_cache, _xdxr_cache = _Cache(keep=128), _Cache(keep=64)
_B1_FLOW_CACHE, _B1_FIN_CACHE = _Cache(keep=256), _Cache(keep=256)
_order_metrics_cache, _ff_cache = _Cache(keep=512), _Cache(keep=1024)


def set_context(ctx: Any) -> None:
    global _CTX
    _CTX = ctx


def get_context() -> Any:
    return _CTX


def import_eltdx() -> Any:
    if _CTX is not None:
        return _CTX.import_provider_sdk("eltdx")
    import eltdx  # noqa: PLC0415

    return eltdx


def _close_quiet(cli: Any) -> None:
    if cli is not None:
        try:
            cli.close()
        except Exception:  # noqa: BLE001
            pass


def _client() -> Any:
    global _CLIENT
    if _CLIENT is None:
        try:
            _CLIENT = import_eltdx().TdxClient(timeout=6, probe_hosts=False)
        except Exception:  # noqa: BLE001
            _CLIENT = None
    return _CLIENT


def _drop_client() -> None:
    global _CLIENT
    cli, _CLIENT = _CLIENT, None
    _close_quiet(cli)


def _hist_client() -> Any:
    global _HIST_CLIENT
    with _HIST_LOCK:
        if _HIST_CLIENT is None:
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
        cli, _HIST_CLIENT = _HIST_CLIENT, None
    _close_quiet(cli)


def _resolve_callable(cli: Any, fn_name: str, aliases: dict[str, str] | None = None) -> Any:
    for cand in ((fn_name, aliases.get(fn_name)) if aliases else (fn_name,)):
        if not cand:
            continue
        target = cli
        for part in cand.split("."):
            if not hasattr(target, part):
                target = None
                break
            target = getattr(target, part)
        if callable(target):
            return target
    raise AttributeError(f"eltdx client missing method: {fn_name}")


def hist_call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    clean = str(fn_name or "").strip()
    for attempt in (0, 1):
        if (cli := _hist_client()) is None:
            return None
        try:
            return _resolve_callable(cli, clean, _HIST_METHOD_ALIASES)(*args, **kwargs)
        except Exception:  # noqa: BLE001
            if attempt == 1:
                return None
            _drop_hist_client(expected=cli)
    return None


def call(fn_name: str, *args: Any, **kwargs: Any) -> Any:
    with _LOCK:
        for attempt in (0, 1):
            if (cli := _client()) is None:
                return None
            try:
                return _resolve_callable(cli, fn_name)(*args, **kwargs)
            except Exception:  # noqa: BLE001
                if attempt == 1:
                    return None
                _drop_client()
        return None


def depth(glb: str) -> Any:
    return _depth_cache.get_or_load(
        glb, DEFAULT_TTL,
        lambda: (recs := getattr(call("quotes.get_depth", [glb]), "records", None) or ()) and recs[0] or None,
    )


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
            if chunk := list(getattr(part, "ticks", ()) or ()):
                pages_data.append(chunk)
            if int(getattr(part, "count", 0) or 0) < page_size:
                break
        return [t for chunk in reversed(pages_data) for t in chunk] or None

    return _ticks_cache.get_or_load(glb, TICKS_TTL, _load) or []


def minute_bars(glb: str, count: int = 241) -> list[Any]:
    def _load() -> list[Any] | None:
        rows = list(getattr(call("bars.get", glb, period="1m", count=max(count, 241) * 2), "bars", ()) or ())
        if not rows:
            return None
        last_t = getattr(rows[-1], "time", None)
        if last_day := (last_t.strftime("%Y%m%d") if hasattr(last_t, "strftime") else ""):
            rows = [b for b in rows if hasattr(getattr(b, "time", None), "strftime") and b.time.strftime("%Y%m%d") == last_day]
        rows.sort(key=lambda b: getattr(b, "time", None))
        return rows or None

    return _bars_cache.get_or_load(f"{glb}:{count}", DEFAULT_TTL, _load) or []


def daily_bars(glb: str, count: int = 8, adjust: str | None = None) -> list[Any]:
    kw: dict[str, Any] = {"period": "day", "count": count, **({"adjust": adjust} if adjust else {})}
    return _bars_cache.get_or_load(
        f"{glb}:d:{count}:{adjust or 'raw'}", 60.0,
        lambda: list(getattr(call("bars.get", glb, **kw), "bars", ()) or ()) or None,
    ) or []


def index_daily_bars(ts_code: str, count: int = 40) -> list[dict[str, Any]]:
    if not (glb := normalize(ts_code)) or count <= 0:
        return []
    key = f"{glb}:idxd:{count}"
    if (hit := _bars_cache.get(key, 60.0)) is not None:
        return hit
    out: list[dict[str, Any]] = []
    for b in (getattr(call("bars.get", glb, period="day", count=int(count)), "bars", ()) or ()):
        if not hasattr(t := getattr(b, "time", None), "strftime"):
            continue
        try:
            out.append({
                "date8": t.strftime("%Y%m%d"),
                "o": float(b.open), "h": float(b.high), "l": float(b.low), "c": float(b.close),
                "amount": float(getattr(b, "amount", 0.0) or 0.0) or None,
            })
        except (TypeError, ValueError):
            continue
    out.sort(key=lambda x: x["date8"])
    _bars_cache.put(key, out)
    return out


def stock_aux(glb: str) -> dict[str, Any]:
    def _load() -> dict[str, Any]:
        out: dict[str, Any] = {"avg5": None, "circ": None, "limit_up": None, "limit_down": None}
        today = None
        try:
            rows = daily_bars(glb, 8)
            today = next((b.time.strftime("%Y%m%d") for b in reversed(rows) if hasattr(getattr(b, "time", None), "strftime")), None)
            vols = [float(v) for b in rows if (v := getattr(b, "volume_lots", None)) and today and hasattr(getattr(b, "time", None), "strftime") and b.time.strftime("%Y%m%d") < today]
            if len(vols) >= 5:
                out["avg5"] = sum(vols[-5:]) / 5.0
        except Exception:  # noqa: BLE001
            today = None
        try:
            if rows := (getattr(call("helpers.stock_profile_table", [glb]), "rows", None) or ()):
                out["circ"] = getattr(rows[0], "circulating_shares", None)
        except Exception:  # noqa: BLE001
            pass
        try:
            day = today or (t.strftime("%Y%m%d") if (r := daily_bars(glb, 2)) and hasattr(t := getattr(r[-1], "time", None), "strftime") else None)
            if rows2 := (getattr(call("helpers.daily_price_limits", [glb], trade_date=day) if day else None, "rows", None) or ()):
                out["limit_up"], out["limit_down"] = getattr(rows2[0], "limit_up_price", None), getattr(rows2[0], "limit_down_price", None)
        except Exception:  # noqa: BLE001
            pass
        return out

    return _aux_cache.get_or_load(f"{glb}:aux", 60.0, _load)


def minute_bars_history(glb: str, date8: str) -> list[dict[str, Any]]:
    d8 = "".join(ch for ch in str(date8 or "") if ch.isdigit())[:8]
    if len(d8) != 8:
        return []
    key = f"{glb}:hist:{d8}"
    if (hit := _bars_cache.get(key, 120.0)) is not None:
        return hit
    try:
        res = call("minutes.history", glb, f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}")
    except Exception:  # noqa: BLE001
        return []
    out: list[dict[str, Any]] = []
    for pt in (getattr(res, "points", None) or ()):
        tl = str(getattr(pt, "time_label", "") or "")[:5]
        if len(tl) != 5 or tl[2] != ":":
            continue
        try:
            price, vol_lots = float(getattr(pt, "price", 0) or 0), float(getattr(pt, "volume", 0) or 0)
        except (TypeError, ValueError):
            continue
        if price > 0:
            v_sh = vol_lots * 100.0
            out.append({"t": f"{d8} {tl}", "o": price, "h": price, "l": price, "c": price, "v": round(v_sh, 2), "amount": round(price * v_sh, 2)})
    try:
        pc = float(pc_raw) if (pc_raw := getattr(res, "prev_close", None)) else None
    except (TypeError, ValueError):
        pc = None
    if pc and pc > 0:
        for b in out:
            b["pc"] = pc
    if out:
        _bars_cache.put(key, out)
    return out


def _bars_page(glb: str, period: str, count: int) -> list[Any]:
    out, offset, remaining = [], 0, count
    while remaining > 0:
        take = min(BARS_PAGE, remaining)
        if not (rows := list(getattr(call("bars.get", glb, period=period, start=offset, count=take), "bars", ()) or ())):
            break
        out.extend(rows)
        offset, remaining = offset + take, remaining - take
        if len(rows) < take:
            break
    return out


def minute_bars_days(glb: str, days: int = 5) -> dict[str, list[Any]]:
    days = max(1, min(10, int(days)))

    def _load() -> dict[str, list[Any]] | None:
        out: dict[str, list[Any]] = {}
        for b in _bars_page(glb, "1m", int(days * 241 * 1.2)):
            if hasattr(t := getattr(b, "time", None), "strftime"):
                out.setdefault(t.strftime("%Y%m%d"), []).append(b)
        for rows in out.values():
            rows.sort(key=lambda b: getattr(b, "time", None))
        return {d: out[d] for d in sorted(out)[-days:]} or None

    return _bars_cache.get_or_load(f"{glb}:md:{days}", 60.0, _load) or {}


def xdxr(ts_code: str) -> list[dict[str, Any]]:
    market, raw = _tdx_market(ts_code), str(ts_code or "").split(".")[0]
    if _is_index(ts_code) or market is None or not raw:
        return []
    glb = ("sh" if market == 1 else "sz") + raw
    key = f"{glb}:{time.strftime('%Y%m%d')}"
    if (hit := _xdxr_cache.get(key, 12 * 3600.0)) is not None:
        return list(hit)
    recs = getattr(call("corporate.capital_changes", glb), "records", None) or ()
    out = sorted((ev for rec in recs if (ev := _xdxr_event(rec)) is not None), key=lambda e: e["date"])
    if out:
        _xdxr_cache.put(key, out)
    return out


def free_float(glb: str) -> float | None:
    global _FF_FAIL_UNTIL
    if not (g := normalize(glb)):
        return None
    if (hit := _ff_cache.get(g, _FF_TTL_S)) is not None:
        return float(hit)
    if time.monotonic() < _FF_FAIL_UNTIL:
        return None

    def _load() -> float | None:
        global _FF_FAIL_UNTIL
        with _LOCK:
            if time.monotonic() < _FF_FAIL_UNTIL:
                return None
            for attempt in (0, 1):
                if (cli := _client()) is None:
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
                rows, matched = list(getattr(res, "rows", None) or ()), None
                for row in rows:
                    try:
                        ff = float(getattr(row, "free_float_shares", None) or 0)
                    except (TypeError, ValueError):
                        ff = 0.0
                    if ff > 0:
                        fc_norm = str(getattr(row, "full_code", None) or "").lower()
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
