# -*- coding: utf-8 -*-
"""独立扩展行情传输层（eltdx.MacExClient 7727：K线 / 分时 / 报价 / 国际指数，quotes_tdx）。"""
from __future__ import annotations

import logging
import threading
from datetime import date as dt_date
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.plugins.quotes_tdx import ex_catalog as _cat
from app.plugins.quotes_tdx.client_cache import _Cache
from app.plugins.quotes_tdx.ex_parse import (
    _attr, _clone_intraday_payload, _clone_kline_payload, _clone_quote_entry,
    _extract_quote_from_record, _fmt_date8, _fmt_hhmm, _iso_from_day8, _nonneg_float,
    _normalize_bars, _normalize_bars_with_meta, _normalize_period, _parse_query_date,
    _pos_float, _resolve_ex_period,
)
from app.plugins.quotes_tdx.ex_specs import DEFAULT_INTL_CODES, DEFAULT_INTL_MARKET, HK_STOCK_MARKETS

logger = logging.getLogger("panel_v2.plugin.quotes_tdx.ex_client")

DEFAULT_EX_TIMEOUT_S, DEFAULT_EX_KLINE_TIMEOUT_S = 4.0, 5.0
EX_KLINE_TTL_S, EX_INTRADAY_TTL_S, EX_QUOTE_TTL_S = 30.0, 15.0, 15.0
_EX_KLINE_PAGE_MAX, _EX_CACHE_MAX_ITEMS = 700, 256

_EX_LOCK, _EX_CACHE_LOCK = threading.Lock(), threading.Lock()
_KLINE_CACHE = _Cache(keep=_EX_CACHE_MAX_ITEMS)
_INTRADAY_CACHE = _Cache(keep=_EX_CACHE_MAX_ITEMS)
_QUOTE_CACHE = _Cache(keep=_EX_CACHE_MAX_ITEMS)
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
            qm, qc = _attr(q, "market"), str(_attr(q, "code") or "").strip()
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
        offset += take
        remaining -= take
    return [b for chunk in reversed(pages) for b in chunk]


def global_ex_kline(
    code: str, *, period: str = "d", count: int = 240, start: int = 0,
    timeout: float = DEFAULT_EX_KLINE_TIMEOUT_S, client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Any]:
    spec, norm_p = _cat.resolve_global_index(code), _normalize_period(period)
    empty = {
        "ok": False, "code": spec["code"] if spec else str(code or "").strip(),
        "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "",
        "period": norm_p or str(period or "").strip().lower(), "bars": [], "float_shares": None,
    }
    if spec is None or norm_p is None:
        return dict(empty)
    try:
        req_count, req_start = max(1, int(count)), max(0, int(start))
    except (TypeError, ValueError):
        return dict(empty)

    ns, market = _cat._cache_ns(client_factory), int(spec["market"])
    vol_scale = 100.0 if market in HK_STOCK_MARKETS else 1.0
    ckey: Any = (ns, market, spec["ex_code"], spec["fallbacks"], norm_p, req_start, req_count)
    if (hit := _KLINE_CACHE.get(ckey, EX_KLINE_TTL_S)) is not None:
        return _clone_kline_payload(hit, spec, norm_p)

    factory, ex_period, intraday = client_factory or _cat.default_mac_ex_client, _resolve_ex_period(norm_p), norm_p not in ("d", "w")
    with _EX_LOCK:
        if (hit := _KLINE_CACHE.get(ckey, EX_KLINE_TTL_S)) is not None:
            return _clone_kline_payload(hit, spec, norm_p)
        used_ex, bars, float_shares = spec["ex_code"], [], None
        try:
            with factory(float(timeout)) as client:
                for cand_ex in (spec["ex_code"], *spec["fallbacks"]):
                    try:
                        raw = _fetch_kline_pages(client, market, cand_ex, ex_period, start=req_start, count=req_count)
                    except Exception:  # noqa: BLE001
                        continue
                    parsed, parsed_fsh = _normalize_bars_with_meta(raw, intraday=intraday, vol_scale=vol_scale)
                    if parsed:
                        used_ex, bars, float_shares = cand_ex, parsed, parsed_fsh
                        break
        except Exception:  # noqa: BLE001
            return dict(empty)
        payload = {"ok": bool(bars), "ex_code": used_ex, "bars": bars, "float_shares": float_shares}
        if bars:
            _KLINE_CACHE.put(ckey, payload)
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
    day8 = dt_q.strftime("%Y%m%d") if dt_q else ""
    empty = {
        "ok": False, "code": spec["code"] if spec else str(code or "").strip(),
        "ex_code": spec["ex_code"] if spec else "", "name": spec["name"] if spec else "",
        "date": day8, "prev_close": None, "last_price": None, "slots": [], "points": [],
    }
    if spec is None or not valid_dt:
        return dict(empty)

    ns, market = _cat._cache_ns(client_factory), int(spec["market"])
    ckey: Any = (ns, market, spec["ex_code"], spec["fallbacks"], day8 or "latest")
    if (hit := _INTRADAY_CACHE.get(ckey, EX_INTRADAY_TTL_S)) is not None:
        return _clone_intraday_payload(hit, spec)

    factory = client_factory or _cat.default_mac_ex_client
    with _EX_LOCK:
        if (hit := _INTRADAY_CACHE.get(ckey, EX_INTRADAY_TTL_S)) is not None:
            return _clone_intraday_payload(hit, spec)
        used_ex, slots, points, prev_close, last_price = spec["ex_code"], [], [], None, None
        try:
            with factory(float(timeout)) as client:
                for cand_ex in (spec["ex_code"], *spec["fallbacks"]):
                    try:
                        tc = _call_tick_chart(client, market, cand_ex, dt_q)
                    except Exception:  # noqa: BLE001
                        continue
                    if tc is None:
                        continue
                    cand_slots, cand_points, slot_idx = [], [], {}
                    for pt in (_attr(tc, "charts") or ()):
                        hm = _fmt_hhmm(_attr(pt, "time"))
                        px = _pos_float(_attr(pt, "price")) or _pos_float(_attr(pt, "close"))
                        if not hm or px is None:
                            continue
                        vr = _attr(pt, "vol")
                        rec = {
                            "t": hm, "close": px, "avg": _pos_float(_attr(pt, "avg")),
                            "volume": _nonneg_float(vr if vr is not None else _attr(pt, "volume")),
                            "amount": _nonneg_float(_attr(pt, "amount")),
                        }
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
                    day8 = day8 or _fmt_date8(_attr(tc, "date")) or _get_latest_day(ns, market, used_ex) or dt_date.today().strftime("%Y%m%d")
                    break
        except Exception:  # noqa: BLE001
            return dict(empty)
        payload = {"ok": bool(points), "ex_code": used_ex, "date": day8, "prev_close": prev_close, "last_price": last_price, "slots": slots, "points": points}
        if points:
            _INTRADAY_CACHE.put(ckey, payload)
    return _clone_intraday_payload(payload, spec)


def global_ex_quote(
    codes: Sequence[str], *, timeout: float = DEFAULT_EX_TIMEOUT_S,
    client_factory: Optional[Callable[[float], Any]] = None,
) -> Dict[str, Dict[str, Any]]:
    raw_codes: Sequence[str] = (codes,) if isinstance(codes, str) else (codes or ())
    specs = list({sp["code"]: sp for raw in raw_codes if (sp := _cat.resolve_global_index(raw)) is not None}.values())
    if not specs:
        return {}
    ns, out = _cat._cache_ns(client_factory), {}

    def _split(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        miss: List[Dict[str, Any]] = []
        for sp in items:
            if (hit := _QUOTE_CACHE.get((ns, int(sp["market"]), sp["ex_code"], sp["fallbacks"]), EX_QUOTE_TTL_S)) is not None:  # type: ignore[arg-type]
                out[sp["code"]] = _clone_quote_entry(hit, sp)
            else:
                miss.append(sp)
        return miss

    if not (pending := _split(specs)):
        return out
    factory, daily_period = client_factory or _cat.default_mac_ex_client, _resolve_ex_period("d")
    with _EX_LOCK:
        if not (still_pending := _split(pending)):
            return out
        try:
            with factory(float(timeout)) as client:
                quote_map = _batch_goods_quotes(client, list(dict.fromkeys((int(sp["market"]), sp["ex_code"]) for sp in still_pending)))
                kline_memo: Dict[Tuple[int, str], List[Dict[str, Any]]] = {}

                def _daily2(mkt: int, ex_cd: str) -> List[Dict[str, Any]]:
                    if (k := (mkt, ex_cd)) not in kline_memo:
                        try:
                            parsed = _normalize_bars(client.goods_kline(mkt, ex_cd, period=daily_period, start=0, count=2) or (), intraday=False)
                        except Exception:  # noqa: BLE001
                            parsed = []
                        kline_memo[k] = parsed
                        if parsed:
                            _remember_latest_day(ns, mkt, ex_cd, parsed[-1]["t"][:8])
                    return kline_memo[k]

                for sp in still_pending:
                    mkt = int(sp["market"])
                    ckey: Any = (ns, mkt, sp["ex_code"], sp["fallbacks"])
                    if (cached := _QUOTE_CACHE.get(ckey, EX_QUOTE_TTL_S)) is not None:
                        out[sp["code"]] = _clone_quote_entry(cached, sp)
                        continue
                    for idx, cand_ex in enumerate((sp["ex_code"], *sp["fallbacks"])):
                        q_rec = quote_map.get((mkt, cand_ex))
                        if q_rec is None and idx > 0:
                            quote_map.update(_batch_goods_quotes(client, [(mkt, cand_ex)]))
                            q_rec = quote_map.get((mkt, cand_ex))
                        close, pre_close, op, hi, lo, asof8 = _extract_quote_from_record(q_rec)
                        if (close is None or pre_close is None) and (bars2 := _daily2(mkt, cand_ex)):
                            lb = bars2[-1]
                            close, op, hi, lo = close or lb["c"], op or lb["o"], hi or lb["h"], lo or lb["l"]
                            asof8 = asof8 or lb["t"][:8]
                            if pre_close is None and len(bars2) >= 2:
                                pre_close = bars2[-2]["c"]
                        if close is not None and pre_close is not None:
                            entry = {
                                "ex_code": cand_ex, "price": close, "prev_close": pre_close,
                                "change_pct": round((close - pre_close) / pre_close * 100.0, 4),
                                "open": op, "high": hi, "low": lo,
                                "asof": _iso_from_day8(asof8 or _get_latest_day(ns, mkt, cand_ex)) or dt_date.today().strftime("%Y-%m-%d"),
                            }
                            _QUOTE_CACHE.put(ckey, entry)
                            out[sp["code"]] = _clone_quote_entry(entry, sp)
                            break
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
                    qf = getattr(q, "fields", None) if q is not None else None
                    qf = qf if isinstance(qf, dict) else {}
                    pre_close = _pos_float(getattr(tc, "pre_close", None)) or _pos_float(qf.get("pre_close"))
                    last_price = _pos_float(getattr(tc, "close", None)) or _pos_float(qf.get("close"))
                    points = [
                        {"t": hm, "price": px}
                        for pt in (getattr(tc, "charts", None) or ())
                        if (hm := _fmt_hhmm(getattr(pt, "time", None))) and (px := _pos_float(getattr(pt, "price", None))) is not None
                    ]
                    out[cd] = {
                        "ok": bool(points and pre_close), "code": cd,
                        "name": str(getattr(tc, "name", "") or (getattr(q, "name", "") if q is not None else "") or cd),
                        "pre_close": pre_close, "last_price": last_price if last_price is not None else (points[-1]["price"] if points else None),
                        "points": points, "n_pts": len(points),
                    }
        except Exception as exc:  # noqa: BLE001
            logger.debug("MacExClient session failed: %s", exc)
            return {}
    return out
