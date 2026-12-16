# -*- coding: utf-8 -*-
"""独立扩展行情传输层（eltdx.MacExClient 7727：K线 / 分时 / 报价 / 国际指数，quotes_tdx）。"""
from __future__ import annotations

import logging, threading
from datetime import date as dt_date
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.plugins.quotes_tdx import ex_catalog as _cat, ex_parse as EP
from app.plugins.quotes_tdx.client_cache import _Cache
from app.plugins.quotes_tdx.ex_specs import DEFAULT_INTL_CODES, DEFAULT_INTL_MARKET, HK_STOCK_MARKETS

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.ex_client")
DEFAULT_EX_TIMEOUT_S, DEFAULT_EX_KLINE_TIMEOUT_S = 4.0, 5.0
EX_KLINE_TTL_S, EX_INTRADAY_TTL_S, EX_QUOTE_TTL_S = 30.0, 15.0, 15.0
_EX_KLINE_PAGE_MAX, _EX_CACHE_MAX_ITEMS = 700, 256
_EX_LOCK, _EX_CACHE_LOCK = threading.Lock(), threading.Lock()
_KLINE_CACHE, _INTRADAY_CACHE, _QUOTE_CACHE = _Cache(keep=_EX_CACHE_MAX_ITEMS), _Cache(keep=_EX_CACHE_MAX_ITEMS), _Cache(keep=_EX_CACHE_MAX_ITEMS)
_LATEST_DAY_MEMO: Dict[Tuple[Any, int, str], str] = {}

def _remember_latest_day(ns: Any, market: int, ex_code: str, day8: str) -> None:
    if len(day8) == 8 and day8.isdigit():
        with _EX_CACHE_LOCK:
            _LATEST_DAY_MEMO[(ns, int(market), ex_code)] = day8

def _get_latest_day(ns: Any, market: int, ex_code: str) -> str:
    with _EX_CACHE_LOCK:
        return _LATEST_DAY_MEMO.get((ns, int(market), ex_code), "")

def reset_ex_cache() -> None:
    for c in (_KLINE_CACHE, _INTRADAY_CACHE, _QUOTE_CACHE):
        c.clear()
    with _EX_CACHE_LOCK:
        _LATEST_DAY_MEMO.clear()
    _cat.reset_catalog_cache()

def _batch_goods_quotes(client: Any, pairs: Sequence[Tuple[int, str]]) -> Dict[Tuple[int, str], Any]:
    out: Dict[Tuple[int, str], Any] = {}
    try:
        for q in (client.goods_quotes(list(pairs)) or ()):
            qm, qc = EP._attr(q, "market"), str(EP._attr(q, "code") or "").strip()
            if qc:
                out[(int(qm) if qm is not None else DEFAULT_INTL_MARKET, qc)] = q
    except Exception as exc:  # noqa: BLE001
        logger.debug("MacExClient goods_quotes batch failed: %s", exc)
    return out

def _fetch_kline_pages(client: Any, market: int, ex_code: str, ex_period: Any, *, start: int, count: int) -> List[Any]:
    if count <= _EX_KLINE_PAGE_MAX:
        return list(client.goods_kline(int(market), ex_code, period=ex_period, start=int(start), count=int(count)) or ())
    pages, offset, remaining = [], int(start), int(count)
    while remaining > 0:
        take = min(_EX_KLINE_PAGE_MAX, remaining)
        if not (chunk := list(client.goods_kline(int(market), ex_code, period=ex_period, start=offset, count=take) or ())):
            break
        pages.append(chunk)
        if len(chunk) < take:
            break
        offset, remaining = offset + take, remaining - take
    return [b for chunk in reversed(pages) for b in chunk]

def _load_or_fetch(cache: _Cache, ttl: float, key: Any, factory: Callable[[float], Any], timeout: float, loader: Callable[[Any], Any], clone: Callable[[Any], Any], empty: Dict[str, Any]) -> Dict[str, Any]:
    if (hit := cache.get(key, ttl)) is not None:
        return clone(hit)
    with _EX_LOCK:
        if (hit := cache.get(key, ttl)) is not None:
            return clone(hit)
        try:
            with factory(float(timeout)) as client:
                payload = loader(client)
        except Exception:  # noqa: BLE001
            return dict(empty)
        if payload.get("ok"):
            cache.put(key, payload)
    return clone(payload)

def global_ex_kline(code: str, *, period: str = "d", count: int = 240, start: int = 0, timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None) -> Dict[str, Any]:
    spec, norm_p = _cat.resolve_global_index(code), EP._normalize_period(period)
    empty = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "period": norm_p or str(period or "").strip().lower(), "bars": [], "float_shares": None}
    if spec is None or norm_p is None:
        return dict(empty)
    try:
        req_count, req_start = max(1, int(count)), max(0, int(start))
    except (TypeError, ValueError):
        return dict(empty)
    ns, market = _cat._cache_ns(client_factory), int(spec["market"])
    vol_scale, ex_period, intraday = (100.0 if market in HK_STOCK_MARKETS else 1.0), EP._resolve_ex_period(norm_p), norm_p not in ("d", "w")
    ckey: Any = (ns, market, spec["ex_code"], spec["fallbacks"], norm_p, req_start, req_count)

    def _load(client: Any) -> Dict[str, Any]:
        for cand_ex in (spec["ex_code"], *spec["fallbacks"]):
            try:
                raw = _fetch_kline_pages(client, market, cand_ex, ex_period, start=req_start, count=req_count)
            except Exception:  # noqa: BLE001
                continue
            parsed, parsed_fsh = EP._normalize_bars_with_meta(raw, intraday=intraday, vol_scale=vol_scale)
            if parsed:
                if norm_p == "d" and req_start == 0:
                    _remember_latest_day(ns, market, cand_ex, parsed[-1]["t"][:8])
                return {"ok": True, "ex_code": cand_ex, "bars": parsed, "float_shares": parsed_fsh}
        return {"ok": False, "ex_code": spec["ex_code"], "bars": [], "float_shares": None}

    return _load_or_fetch(_KLINE_CACHE, EX_KLINE_TTL_S, ckey, client_factory or _cat.default_mac_ex_client, timeout, _load, lambda p: EP._clone_kline_payload(p, spec, norm_p), empty)

def _call_tick_chart(client: Any, market: int, ex_code: str, dt_q: Optional[dt_date]) -> Any:
    try:
        return client.goods_tick_chart(int(market), ex_code, query_date=dt_q)
    except TypeError:
        if dt_q is None:
            return client.goods_tick_chart(int(market), ex_code)
        raise

def global_ex_intraday(code: str, *, query_date: Optional[Any] = None, timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None) -> Dict[str, Any]:
    spec, (valid_dt, dt_q) = _cat.resolve_global_index(code), EP._parse_query_date(query_date)
    day8 = dt_q.strftime("%Y%m%d") if dt_q else ""
    empty = {"ok": False, "code": spec["code"] if spec else str(code or "").strip(), "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "", "date": day8, "prev_close": None, "last_price": None, "slots": [], "points": []}
    if spec is None or not valid_dt:
        return dict(empty)
    ns, market = _cat._cache_ns(client_factory), int(spec["market"])
    ckey: Any = (ns, market, spec["ex_code"], spec["fallbacks"], day8 or "latest")

    def _load(client: Any) -> Dict[str, Any]:
        for cand_ex in (spec["ex_code"], *spec["fallbacks"]):
            try:
                tc = _call_tick_chart(client, market, cand_ex, dt_q)
            except Exception:  # noqa: BLE001
                continue
            if tc is None:
                continue
            slots, points, slot_idx = [], [], {}
            for pt in (EP._attr(tc, "charts") or ()):
                hm, px = EP._fmt_hhmm(EP._attr(pt, "time")), EP._pos_float(EP._attr(pt, "price")) or EP._pos_float(EP._attr(pt, "close"))
                if not hm or px is None:
                    continue
                vr = EP._attr(pt, "vol")
                rec = {"t": hm, "close": px, "avg": EP._pos_float(EP._attr(pt, "avg")), "volume": EP._nonneg_float(vr if vr is not None else EP._attr(pt, "volume")), "amount": EP._nonneg_float(EP._attr(pt, "amount"))}
                if hm in slot_idx:
                    points[slot_idx[hm]] = rec
                else:
                    slot_idx[hm] = len(points)
                    slots.append(hm)
                    points.append(rec)
            if points:
                d8 = day8 or EP._fmt_date8(EP._attr(tc, "date")) or _get_latest_day(ns, market, cand_ex) or dt_date.today().strftime("%Y%m%d")
                return {"ok": True, "ex_code": cand_ex, "date": d8, "prev_close": EP._pos_float(EP._attr(tc, "pre_close")), "last_price": EP._pos_float(EP._attr(tc, "close")) or points[-1]["close"], "slots": slots, "points": points}
        return {"ok": False, "ex_code": spec["ex_code"], "date": day8, "prev_close": None, "last_price": None, "slots": [], "points": []}

    return _load_or_fetch(_INTRADAY_CACHE, EX_INTRADAY_TTL_S, ckey, client_factory or _cat.default_mac_ex_client, timeout, _load, lambda p: EP._clone_intraday_payload(p, spec), empty)

def global_ex_quote(codes: Sequence[str], *, timeout: float = DEFAULT_EX_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None) -> Dict[str, Dict[str, Any]]:
    raw_codes: Sequence[str] = (codes,) if isinstance(codes, str) else (codes or ())
    specs = list({sp["code"]: sp for raw in raw_codes if (sp := _cat.resolve_global_index(raw)) is not None}.values())
    if not specs:
        return {}
    ns, out = _cat._cache_ns(client_factory), {}
    def _split(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        miss: List[Dict[str, Any]] = []
        for sp in items:
            if (hit := _QUOTE_CACHE.get((ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"]), EX_QUOTE_TTL_S)) is not None:  # type: ignore[arg-type]
                out[sp["code"]] = EP._clone_quote_entry(hit, sp)
            else:
                miss.append(sp)
        return miss
    if not (pending := _split(specs)):
        return out
    factory, daily_period = client_factory or _cat.default_mac_ex_client, EP._resolve_ex_period("d")
    with _EX_LOCK:
        if not (still_pending := _split(pending)):
            return out
        try:
            with factory(float(timeout)) as client:
                quote_map = _batch_goods_quotes(client, list(dict.fromkeys((int(sp["market"]), sp["ex_code"]) for sp in still_pending)))
                kline_memo: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}
                def _daily2(mkt: int, ex_cd: str) -> List[Dict[str, Any]]:
                    if (k := (mkt, ex_cd)) not in kline_memo:
                        parsed: List[Dict[str, Any]] = []
                        try:
                            parsed = EP._normalize_bars(client.goods_kline(mkt, ex_cd, period=daily_period, start=0, count=2) or (), intraday=False)
                        except Exception:  # noqa: BLE001
                            pass
                        kline_memo[k] = parsed
                        if parsed:
                            _remember_latest_day(ns, mkt, ex_cd, parsed[-1]["t"][:8])
                    return kline_memo[k]
                for sp in still_pending:
                    mkt, ckey = int(sp["market"]), (ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"])
                    if (cached := _QUOTE_CACHE.get(ckey, EX_QUOTE_TTL_S)) is not None:  # type: ignore[arg-type]
                        out[sp["code"]] = EP._clone_quote_entry(cached, sp)
                        continue
                    for idx, cand_ex in enumerate((sp["ex_code"], *sp["fallbacks"])):
                        if (q_rec := quote_map.get((mkt, cand_ex))) is None and idx > 0:
                            quote_map.update(_batch_goods_quotes(client, [(mkt, cand_ex)]))
                            q_rec = quote_map.get((mkt, cand_ex))
                        close, pre_close, op, hi, lo, asof8 = EP._extract_quote_from_record(q_rec)
                        if (close is None or pre_close is None) and (bars2 := _daily2(mkt, cand_ex)):
                            lb = bars2[-1]
                            close, op, hi, lo, asof8 = close or lb["c"], op or lb["o"], hi or lb["h"], lo or lb["l"], asof8 or lb["t"][:8]
                            pre_close = pre_close if pre_close is not None else (bars2[-2]["c"] if len(bars2) >= 2 else None)
                        if close is not None and pre_close is not None:
                            entry = {"ex_code": cand_ex, "price": close, "prev_close": pre_close, "change_pct": round((close - pre_close) / pre_close * 100.0, 4), "open": op, "high": hi, "low": lo, "asof": EP._iso_from_day8(asof8 or _get_latest_day(ns, mkt, cand_ex)) or dt_date.today().strftime("%Y-%m-%d")}
                            _QUOTE_CACHE.put(ckey, entry)  # type: ignore[arg-type]
                            out[sp["code"]] = EP._clone_quote_entry(entry, sp)
                            break
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient quote session failed: %s", exc)
    return out

def global_ex_ticks(codes: Sequence[str] = DEFAULT_INTL_CODES, *, market: int = DEFAULT_INTL_MARKET, timeout: float = DEFAULT_EX_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None) -> Dict[str, Dict[str, Any]]:
    if not (code_list := [str(c).strip() for c in codes if str(c or "").strip()]):
        return {}
    factory, out = client_factory or _cat.default_mac_ex_client, {}
    with _EX_LOCK:
        try:
            with factory(float(timeout)) as client:
                qmap = _batch_goods_quotes(client, [(int(market), cd) for cd in code_list])
                for cd in code_list:
                    try:
                        tc = client.goods_tick_chart(int(market), cd)
                    except Exception:  # noqa: BLE001
                        continue
                    if tc is None:
                        continue
                    q = qmap.get((int(market), cd))
                    qf = raw_qf if isinstance(raw_qf := (getattr(q, "fields", None) if q is not None else None), dict) else {}
                    pre_close = EP._pos_float(getattr(tc, "pre_close", None)) or EP._pos_float(qf.get("pre_close"))
                    last_price = EP._pos_float(getattr(tc, "close", None)) or EP._pos_float(qf.get("close"))
                    points = [{"t": hm, "price": px} for pt in (getattr(tc, "charts", None) or ()) if (hm := EP._fmt_hhmm(getattr(pt, "time", None))) and (px := EP._pos_float(getattr(pt, "price", None))) is not None]
                    out[cd] = {"ok": bool(points and pre_close), "code": cd, "name": str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd), "pre_close": pre_close, "last_price": last_price if last_price is not None else (points[-1]["price"] if points else None), "points": points, "n_pts": len(points)}
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}
    return out
