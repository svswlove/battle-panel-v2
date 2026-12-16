# -*- coding: utf-8 -*-
"""独立扩展行情传输层（eltdx.MacExClient 7727：K线 / 分时 / 报价 / 国际指数，quotes_tdx）。"""
from __future__ import annotations

import logging
import threading
import time
from datetime import date as dt_date
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.plugins.quotes_tdx import ex_catalog as _cat
from app.plugins.quotes_tdx.ex_parse import (
    _attr,
    _clone_intraday_payload,
    _clone_kline_payload,
    _clone_quote_entry,
    _extract_quote_from_record,
    _fmt_date8,
    _fmt_hhmm,
    _iso_from_day8,
    _nonneg_float,
    _normalize_bars,
    _normalize_bars_with_meta,
    _normalize_period,
    _parse_query_date,
    _pos_float,
    _resolve_ex_period,
)
from app.plugins.quotes_tdx.ex_specs import (
    DEFAULT_INTL_CODES,
    DEFAULT_INTL_MARKET,
    HK_STOCK_MARKETS,
)

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.ex_client")

DEFAULT_EX_TIMEOUT_S = 4.0
DEFAULT_EX_KLINE_TIMEOUT_S = 5.0
EX_KLINE_TTL_S = 30.0
EX_INTRADAY_TTL_S = 15.0
EX_QUOTE_TTL_S = 15.0
_EX_KLINE_PAGE_MAX = 700
_EX_CACHE_MAX_ITEMS = 256

_EX_LOCK = threading.Lock()
_EX_CACHE_LOCK = threading.Lock()

_KLINE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_INTRADAY_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_QUOTE_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}
_LATEST_DAY_MEMO: Dict[Tuple[Any, int, str], str] = {}


def _cache_get(store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]], key: Tuple[Any, ...], ttl: float) -> Optional[Dict[str, Any]]:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        hit = store.get(key)
        if hit is not None and (now - hit[0]) < ttl:
            return hit[1]
    return None


def _cache_put(store: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]], key: Tuple[Any, ...], value: Dict[str, Any]) -> None:
    now = time.monotonic()
    with _EX_CACHE_LOCK:
        store[key] = (now, value)
        if len(store) > _EX_CACHE_MAX_ITEMS:
            oldest = min(store, key=lambda k: store[k][0])
            store.pop(oldest, None)


def _remember_latest_day(ns: Any, market: int, ex_code: str, day8: str) -> None:
    if len(day8) == 8 and day8.isdigit():
        with _EX_CACHE_LOCK:
            _LATEST_DAY_MEMO[(ns, int(market), ex_code)] = day8


def _get_latest_day(ns: Any, market: int, ex_code: str) -> str:
    with _EX_CACHE_LOCK:
        return _LATEST_DAY_MEMO.get((ns, int(market), ex_code), "")


def reset_ex_cache() -> None:
    """清空全部扩展行情内存 TTL 缓存与内存目录快照。"""
    with _EX_CACHE_LOCK:
        _KLINE_CACHE.clear()
        _INTRADAY_CACHE.clear()
        _QUOTE_CACHE.clear()
        _LATEST_DAY_MEMO.clear()
    _cat.reset_catalog_cache()


def _fetch_kline_pages(client: Any, market: int, ex_code: str, ex_period: Any, *, start: int, count: int) -> List[Any]:
    if count <= _EX_KLINE_PAGE_MAX:
        return list(client.goods_kline(int(market), ex_code, period=ex_period, start=int(start), count=int(count)) or ())
    pages: List[List[Any]] = []
    offset, remaining = int(start), int(count)
    while remaining > 0:
        take = min(_EX_KLINE_PAGE_MAX, remaining)
        chunk = list(client.goods_kline(int(market), ex_code, period=ex_period, start=offset, count=take) or ())
        if not chunk:
            break
        pages.append(chunk)
        if len(chunk) < take:
            break
        offset += take
        remaining -= take
    out: List[Any] = []
    for chunk in reversed(pages):
        out.extend(chunk)
    return out


def global_ex_kline(
    code: str, *, period: str = "d", count: int = 240, start: int = 0,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    spec = _cat.resolve_global_index(code)
    norm_p = _normalize_period(period)
    if spec is None or norm_p is None:
        return {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "period": norm_p or str(period or "").strip().lower(), "bars": [], "float_shares": None}
    try:
        req_count, req_start = max(1, int(count)), max(0, int(start))
    except (TypeError, ValueError):
        return {"ok": False, "code": spec["code"], "ex_code": spec["ex_code"], "name": spec["name"], "period": norm_p, "bars": [], "float_shares": None}

    ns = _cat._cache_ns(client_factory)
    market = int(spec["market"])
    vol_scale = 100.0 if market in HK_STOCK_MARKETS else 1.0
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], norm_p, req_start, req_count)

    hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
    if hit is not None:
        return _clone_kline_payload(hit, spec, norm_p)

    factory = client_factory or _cat.default_mac_ex_client
    ex_period, intraday = _resolve_ex_period(norm_p), norm_p not in ("d", "w")
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_KLINE_CACHE, cache_key, EX_KLINE_TTL_S)
        if hit is not None:
            return _clone_kline_payload(hit, spec, norm_p)
        used_ex, bars, float_shares = spec["ex_code"], [], None
        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        raw = _fetch_kline_pages(client, market, cand_ex, ex_period, start=req_start, count=req_count)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient goods_kline(%s, %s, %s) failed: %s", market, cand_ex, norm_p, exc)
                        continue
                    parsed, parsed_fsh = _normalize_bars_with_meta(raw, intraday=intraday, vol_scale=vol_scale)
                    if parsed:
                        used_ex, bars, float_shares = cand_ex, parsed, parsed_fsh
                        break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient kline session failed: %s", exc)
            return {"ok": False, "code": spec["code"], "ex_code": spec["ex_code"], "name": spec["name"], "period": norm_p, "bars": [], "float_shares": None}
        payload = {"ok": bool(bars), "ex_code": used_ex, "bars": bars, "float_shares": float_shares}
        if bars:
            _cache_put(_KLINE_CACHE, cache_key, payload)
            if norm_p == "d" and req_start == 0:
                _remember_latest_day(ns, market, used_ex, bars[-1]["t"][:8])
    return _clone_kline_payload(payload, spec, norm_p)


def _call_tick_chart(client: Any, market: int, ex_code: str, dt_q: Optional[dt_date]) -> Any:
    try:
        return client.goods_tick_chart(int(market), ex_code, query_date=dt_q)
    except TypeError:
        if dt_q is None:
            return client.goods_tick_chart(int(market), ex_code)
        raise


def global_ex_intraday(
    code: str, *, query_date: Optional[Any] = None, timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    spec = _cat.resolve_global_index(code)
    valid_dt, dt_q = _parse_query_date(query_date)
    if spec is None or not valid_dt:
        return {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "date": dt_q.strftime("%Y%m%d") if dt_q else "", "prev_close": None, "last_price": None, "slots": [], "points": []}

    ns, market = _cat._cache_ns(client_factory), int(spec["market"])
    qdate_key = dt_q.strftime("%Y%m%d") if dt_q else "latest"
    cache_key = (ns, market, spec["ex_code"], spec["fallbacks"], qdate_key)

    hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
    if hit is not None:
        return _clone_intraday_payload(hit, spec)

    factory = client_factory or _cat.default_mac_ex_client
    candidates = (spec["ex_code"], *spec["fallbacks"])

    with _EX_LOCK:
        hit = _cache_get(_INTRADAY_CACHE, cache_key, EX_INTRADAY_TTL_S)
        if hit is not None:
            return _clone_intraday_payload(hit, spec)
        used_ex, slots, points = spec["ex_code"], [], []
        prev_close, last_price = None, None
        day8 = dt_q.strftime("%Y%m%d") if dt_q else ""
        try:
            with factory(float(timeout)) as client:
                for cand_ex in candidates:
                    try:
                        tc = _call_tick_chart(client, market, cand_ex, dt_q)
                    except Exception as exc:  # noqa: BLE001
                        logger.debug("MacExClient goods_tick_chart(%s, %s, %s) failed: %s", market, cand_ex, qdate_key, exc)
                        continue
                    if tc is None:
                        continue
                    cand_slots, cand_points, slot_idx = [], [], {}
                    for pt in (_attr(tc, "charts") or ()):
                        hm = _fmt_hhmm(_attr(pt, "time"))
                        px = _pos_float(_attr(pt, "price")) or _pos_float(_attr(pt, "close"))
                        if not hm or px is None:
                            continue
                        vol_raw = _attr(pt, "vol")
                        if vol_raw is None:
                            vol_raw = _attr(pt, "volume")
                        rec = {"t": hm, "close": px, "avg": _pos_float(_attr(pt, "avg")), "volume": _nonneg_float(vol_raw), "amount": _nonneg_float(_attr(pt, "amount"))}
                        if hm in slot_idx:
                            cand_points[slot_idx[hm]] = rec
                        else:
                            slot_idx[hm] = len(cand_points)
                            cand_slots.append(hm)
                            cand_points.append(rec)
                    if not cand_points:
                        continue
                    used_ex, slots, points = cand_ex, cand_slots, cand_points
                    prev_close = _pos_float(_attr(tc, "pre_close"))
                    last_price = _pos_float(_attr(tc, "close")) or points[-1]["close"]
                    if not day8:
                        day8 = _fmt_date8(_attr(tc, "date")) or _get_latest_day(ns, market, used_ex) or dt_date.today().strftime("%Y%m%d")
                    break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient intraday session failed: %s", exc)
            return {"ok": False, "code": spec["code"], "ex_code": spec["ex_code"], "name": spec["name"], "date": day8, "prev_close": None, "last_price": None, "slots": [], "points": []}
        payload = {"ok": bool(points), "ex_code": used_ex, "date": day8, "prev_close": prev_close, "last_price": last_price, "slots": slots, "points": points}
        if points:
            _cache_put(_INTRADAY_CACHE, cache_key, payload)
    return _clone_intraday_payload(payload, spec)


def global_ex_quote(
    codes: Sequence[str], *, timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    raw_codes: Sequence[str] = (codes,) if isinstance(codes, str) else (codes or ())
    resolved_specs: List[Dict[str, Any]] = []
    seen_canonical: set[str] = set()
    for raw in raw_codes:
        sp = _cat.resolve_global_index(raw)
        if sp is not None and sp["code"] not in seen_canonical:
            seen_canonical.add(sp["code"])
            resolved_specs.append(sp)
    if not resolved_specs:
        return {}

    ns = _cat._cache_ns(client_factory)
    out: Dict[str, Dict[str, Any]] = {}
    pending: List[Dict[str, Any]] = []
    for sp in resolved_specs:
        hit = _cache_get(_QUOTE_CACHE, (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"]), EX_QUOTE_TTL_S)
        if hit is not None:
            out[sp["code"]] = _clone_quote_entry(hit, sp)
        else:
            pending.append(sp)
    if not pending:
        return out

    factory, daily_period = client_factory or _cat.default_mac_ex_client, _resolve_ex_period("d")
    with _EX_LOCK:
        still_pending: List[Dict[str, Any]] = []
        for sp in pending:
            hit = _cache_get(_QUOTE_CACHE, (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"]), EX_QUOTE_TTL_S)
            if hit is not None:
                out[sp["code"]] = _clone_quote_entry(hit, sp)
            else:
                still_pending.append(sp)
        if not still_pending:
            return out
        try:
            with factory(float(timeout)) as client:
                primary_pairs = list(dict.fromkeys((int(sp["market"]), sp["ex_code"]) for sp in still_pending))
                quote_map: Dict[Tuple[int, str], Any] = {}
                try:
                    for q in (client.goods_quotes(primary_pairs) or ()):
                        qm, qc = _attr(q, "market"), str(_attr(q, "code") or "").strip()
                        if qc:
                            quote_map[(int(qm) if qm is not None else DEFAULT_INTL_MARKET, qc)] = q
                except Exception as exc:  # noqa: BLE001
                    logger.debug("MacExClient goods_quotes batch failed: %s", exc)

                kline_memo: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}

                def _daily2(mkt: int, ex_cd: str) -> List[Dict[str, Any]]:
                    k = (mkt, ex_cd)
                    if k in kline_memo:
                        return kline_memo[k]
                    try:
                        parsed = _normalize_bars(client.goods_kline(mkt, ex_cd, period=daily_period, start=0, count=2) or (), intraday=False)
                    except Exception:  # noqa: BLE001
                        parsed = []
                    kline_memo[k] = parsed
                    if parsed:
                        _remember_latest_day(ns, mkt, ex_cd, parsed[-1]["t"][:8])
                    return parsed

                for sp in still_pending:
                    mkt = int(sp["market"])
                    ckey = (ns, mkt, sp["ex_code"], sp["fallbacks"])
                    cached_now = _cache_get(_QUOTE_CACHE, ckey, EX_QUOTE_TTL_S)
                    if cached_now is not None:
                        out[sp["code"]] = _clone_quote_entry(cached_now, sp)
                        continue
                    entry: Optional[Dict[str, Any]] = None
                    for idx, cand_ex in enumerate((sp["ex_code"], *sp["fallbacks"])):
                        q_rec = quote_map.get((mkt, cand_ex))
                        if q_rec is None and idx > 0:
                            try:
                                for q in (client.goods_quotes([(mkt, cand_ex)]) or ()):
                                    if str(_attr(q, "code") or "").strip() == cand_ex:
                                        q_rec = q
                                        quote_map[(mkt, cand_ex)] = q
                                        break
                            except Exception:  # noqa: BLE001
                                pass
                        close, pre_close, op, hi, lo, asof8 = _extract_quote_from_record(q_rec)
                        if close is None or pre_close is None:
                            bars2 = _daily2(mkt, cand_ex)
                            if bars2:
                                last_b = bars2[-1]
                                close, op, hi, lo = close or last_b["c"], op or last_b["o"], hi or last_b["h"], lo or last_b["l"]
                                asof8 = asof8 or last_b["t"][:8]
                                if pre_close is None and len(bars2) >= 2:
                                    pre_close = bars2[-2]["c"]
                        if close is not None and pre_close is not None:
                            asof8 = asof8 or _get_latest_day(ns, mkt, cand_ex)
                            entry = {
                                "ex_code": cand_ex, "price": close, "prev_close": pre_close,
                                "change_pct": round((close - pre_close) / pre_close * 100.0, 4),
                                "open": op, "high": hi, "low": lo,
                                "asof": _iso_from_day8(asof8) or dt_date.today().strftime("%Y-%m-%d"),
                            }
                            break
                    if entry is not None:
                        _cache_put(_QUOTE_CACHE, ckey, entry)
                        out[sp["code"]] = _clone_quote_entry(entry, sp)
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient quote session failed: %s", exc)
    return out


def global_ex_ticks(
    codes: Sequence[str] = DEFAULT_INTL_CODES, *, market: int = DEFAULT_INTL_MARKET,
    timeout: float = DEFAULT_EX_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    code_list = [str(c).strip() for c in codes if str(c or "").strip()]
    if not code_list:
        return {}
    factory = client_factory or _cat.default_mac_ex_client
    out: Dict[str, Dict[str, Any]] = {}
    with _EX_LOCK:
        try:
            with factory(float(timeout)) as client:
                quote_map: Dict[str, Any] = {}
                try:
                    for q in (client.goods_quotes([(int(market), cd) for cd in code_list]) or []):
                        qcode = str(getattr(q, "code", "") or "").strip()
                        if qcode:
                            quote_map[qcode] = q
                except Exception:  # noqa: BLE001
                    pass
                for cd in code_list:
                    try:
                        tc = client.goods_tick_chart(int(market), cd)
                    except Exception:  # noqa: BLE001
                        continue
                    if tc is None:
                        continue
                    q = quote_map.get(cd)
                    q_fields = getattr(q, "fields", None) if q is not None else None
                    q_fields = q_fields if isinstance(q_fields, dict) else {}
                    pre_close = _pos_float(getattr(tc, "pre_close", None)) or _pos_float(q_fields.get("pre_close"))
                    last_price = _pos_float(getattr(tc, "close", None)) or _pos_float(q_fields.get("close"))
                    name = str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd)
                    points = [
                        {"t": hm, "price": px}
                        for pt in (getattr(tc, "charts", None) or [])
                        if (hm := _fmt_hhmm(getattr(pt, "time", None))) and (px := _pos_float(getattr(pt, "price", None))) is not None
                    ]
                    if last_price is None and points:
                        last_price = points[-1]["price"]
                    out[cd] = {
                        "ok": bool(points and pre_close), "code": cd, "name": name,
                        "pre_close": pre_close, "last_price": last_price, "points": points, "n_pts": len(points),
                    }
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}
    return out
