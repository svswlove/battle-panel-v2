# -*- coding: utf-8 -*-
"""watchlist 行情（经 ctx.quotes / ctx.panel_json / ctx.db_read）、整包装配与搜索构建器。"""
from __future__ import annotations

import contextlib
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.codes import suffix_of
from app.shared.live_overlay import (
    aggregate_board_pct, build_quote_index, get_live_snapshot, lookup_quote, should_overlay,
)
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite
from app.shared.watchlist_groups import item_groups as _wl_item_groups, item_in_group as _wl_item_in_group

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
_enrich = load_sibling_module(__file__, __package__ or "", "watchlist", "enrich")

LIVE_QUOTE_MAX_AGE_S, SEARCH_LIMIT_DEFAULT, SEARCH_LIMIT_MAX = 300, 20, 50
_EOD_DISK, _EOD_DISK_KEEP = "eod_quotes", 8
_WATCH_SEARCH_BY_MKT = {"SH": ("60", "68"), "SZ": ("00", "30"), "BJ": ("43", "83", "87", "92")}
_WATCH_SEARCH_ETF_BY_MKT = {
    "SH": ("510", "511", "512", "513", "515", "516", "517", "518",
           *(f"52{i}" for i in range(10)), *(f"56{i}" for i in range(10)), "588", "589"),
    "SZ": ("158", "159"),
}

def _has_px(q: Any) -> bool:
    return isinstance(q, dict) and is_finite(q.get("price")) and float(q["price"]) > 0

def _safe_call(obj: Any, attr: str, *args: Any, fallback_args: Optional[tuple] = None,
               default: Any = None, **kw: Any) -> Any:
    if not callable(fn := getattr(obj, attr, None) if obj is not None else None):
        return default
    try:
        return fn(*args, **kw)
    except TypeError:
        if fallback_args is not None or kw:
            with contextlib.suppress(Exception):
                return fn(*(fallback_args if fallback_args is not None else args))
    except Exception:  # noqa: BLE001
        pass
    return default

def _format_quote(rec: Any, default_src: str, infer_chg: bool = False) -> Optional[Dict[str, Any]]:
    if not _has_px(rec):
        return None
    px = float(rec["price"])
    chg = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
    pre = rec.get("prev_close") if is_finite(rec.get("prev_close")) else rec.get("pre_close")
    if infer_chg and not is_finite(chg) and is_finite(pre) and float(pre) > 0:
        chg = (px / float(pre) - 1.0) * 100.0
    out: Dict[str, Any] = {
        "price": round(px, 3), "change_pct": round(float(chg), 4) if is_finite(chg) else None,
        "source": str(rec.get("source") or default_src), "asof": str(rec.get("asof") or ""),
    }
    if is_finite(pre) and float(pre) > 0:
        out["pre_close"] = round(float(pre), 3)
    return out

def _eod_quote_one(ctx: Any, code: str) -> Optional[Dict[str, Any]]:
    if _store._is_global_code(code, ctx=ctx):
        return None
    facade = getattr(ctx, "quotes", None)
    if not (glb := _safe_call(facade, "normalize", str(code))):
        return None
    bars = sorted(
        (t.strftime("%Y%m%d"), float(c)) for it in (_safe_call(facade, "daily_bars", glb, 2, None) or [])
        if hasattr(t := getattr(it, "time", None), "strftime") and is_finite(c := getattr(it, "close", None))
    )
    if len(bars) < 2 or not bars[-2][1]:
        return None
    (_, prev), (d8, last) = bars[-2], bars[-1]
    return {"price": round(last, 3), "change_pct": round((last / prev - 1) * 100, 4),
            "asof": f"{d8[:4]}-{d8[4:6]}-{d8[6:]}", "source": "eltdx:eod"}

def _eod_disk_get(ctx: Any, sig: str, expected8: str) -> Optional[Dict[str, Dict[str, Any]]]:
    if not expected8:
        return None
    doc = _safe_call(ctx, "cache_read", _EOD_DISK)
    if isinstance(doc, dict) and str(doc.get("date8") or "") == expected8 and isinstance(doc.get("items"), dict):
        hit = doc["items"].get(sig)
        return hit if isinstance(hit, dict) and hit else None
    return None

def _eod_disk_put(ctx: Any, sig: str, expected8: str, out: Dict[str, Dict[str, Any]]) -> None:
    if not expected8 or not out or not any(isinstance(v, dict) and str(v.get("asof") or "").replace("-", "")[:8] == expected8 for v in out.values()):
        return
    doc = _safe_call(ctx, "cache_read", _EOD_DISK)
    items = dict(doc["items"]) if (isinstance(doc, dict) and str(doc.get("date8") or "") == expected8 and isinstance(doc.get("items"), dict)) else {}
    items[sig] = out
    _safe_call(ctx, "cache_write", _EOD_DISK, {"date8": expected8, "items": {sig: out} if len(items) > _EOD_DISK_KEEP else items})

def _eod_quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    keys = [str(c or "") for c in (codes or []) if str(c or "")]
    if not keys:
        return {}
    def build() -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for k in keys:
            if (rec := _eod_quote_one(ctx, k)) is not None:
                out[k] = out[k.split(".")[0]] = rec
        return out
    sig = "|".join(sorted(keys))
    if _store._is_sim_replay(ctx):
        return _store._cached("eod_batch:" + sig, build, _store.EOD_BATCH_TTL_S, ctx=ctx)
    expected8 = ""
    with contextlib.suppress(Exception):
        if ctx.trade_clock.postclose():
            expected8 = str(ctx.trade_clock.expected_data_date8() or "")
            if (disk := _eod_disk_get(ctx, sig, expected8)) is not None:
                return disk
    out = _store._cached("eod_batch:" + sig, build, _store.EOD_BATCH_TTL_S, ctx=ctx)
    if expected8:
        _eod_disk_put(ctx, sig, expected8, out)
    return out

def _now_dt(owner: Any = None, ctx: Any = None) -> datetime:
    return _store._sim_now(ctx) if _store._is_sim_replay(ctx) else (_safe_call(owner, "_now_dt") or datetime.now())

def _date8_from_str(value: Any) -> Optional[str]:
    digits = "".join(ch for ch in str(value or "").strip()[:10] if ch.isdigit())
    if len(digits) == 8:
        with contextlib.suppress(ValueError):
            datetime.strptime(digits, "%Y%m%d")
            return digits
    return None

def _live_quotes(ctx: Any, owner: Any = None) -> Tuple[Dict[str, Any], str]:
    doc = _store._read_panel_opt(ctx, _store.PANEL_QUOTES)
    if not isinstance(doc, dict) or not isinstance(doc.get("quotes"), dict):
        return {}, ""
    asof = str(doc.get("asof") or "")
    if asof and _date8_from_str(asof) != _now_dt(owner, ctx=ctx).strftime("%Y%m%d"):
        return {}, asof
    return doc["quotes"], asof

def _expected_date8(ctx: Any, cur_now: datetime) -> str:
    return _date8_from_str(_safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8", cur_now, fallback_args=())) or cur_now.strftime("%Y%m%d")

def _hub_quotes_for(ctx: Any, codes: Sequence[Any], for_date: str = "") -> Dict[str, Dict[str, Any]]:
    if not codes:
        return {}
    facade = getattr(ctx, "quotes", None)
    kw = {"include_etf": True, "allow_fetch": False, "for_date": for_date} if for_date else {"include_etf": True, "wait_s": 1.0}
    raw = _safe_call(facade, "live_quotes_map", list(codes), fallback_args=None if for_date else (list(codes),), default={}, **kw)
    return build_quote_index(raw) if isinstance(raw, dict) and raw else {}

def _global_quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    keys = [] if _store._is_sim_replay(ctx) else [str(c or "").strip() for c in (codes or []) if str(c or "").strip()]
    raw = _safe_call(getattr(ctx, "quotes", None), "global_ex_quote", keys) if keys else None
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, rec in raw.items():
        if (fmt := _format_quote(rec, "eltdx:ex", infer_chg=True)) is not None:
            for alias in (k, rec.get("code"), rec.get("ex_code")):
                if ak := str(alias or "").strip():
                    out[ak] = out[ak.upper()] = fmt
    return out

def _live_sector_pct_for(ctx: Any, sector_codes: Sequence[str], owner: Any = None) -> Tuple[Dict[str, float], str]:
    facade = getattr(ctx, "quotes", None)
    has_snap, has_map, has_idx = (callable(getattr(facade, a, None)) for a in ("live_snapshot", "live_quotes_map", "live_indices"))
    if facade is None or not sector_codes or not (has_snap or has_map or has_idx):
        return {}, ""
    members_by_board = _enrich._sector_members_map(ctx, list(sector_codes), owner=owner)
    for bc in sector_codes:
        members_by_board.setdefault(bc, [])
    q_map, live_date8 = {}, None
    if has_snap:
        snap = get_live_snapshot(ctx, include_etf=False, allow_fetch=True, wait_s=1.0)
        if isinstance(snap.get("quotes"), dict) and snap["quotes"]:
            q_map, live_date8 = snap["quotes"], _date8_from_str(snap.get("trade_date"))
    if not q_map and has_map:
        all_m = sorted({str(m) for mems in members_by_board.values() for m in mems if m})
        if isinstance(raw := (_safe_call(facade, "live_quotes_map", all_m, fallback_args=(all_m,), include_etf=False, wait_s=1.0) if all_m else None), dict):
            q_map = raw
    idx_quotes = raw_idx if (has_idx and isinstance(raw_idx := _safe_call(facade, "live_indices", fallback_args=(), wait_s=1.0), dict)) else {}
    if not q_map and not idx_quotes:
        return {}, ""
    pct_map = aggregate_board_pct(members_by_board, build_quote_index(q_map), index_quotes=idx_quotes)
    if not pct_map:
        return {}, ""
    if not live_date8:
        for rec in list(q_map.values())[:1] + list(idx_quotes.values())[:1]:
            if isinstance(rec, dict) and (live_date8 := _date8_from_str(rec.get("asof"))):
                break
    d8 = live_date8 or _now_dt(owner, ctx=ctx).strftime("%Y%m%d")
    return pct_map, f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"

def _ctx_panel_cache(ctx: Any, attr: str, panel: str, field: str, now_m: float) -> Dict[str, Any]:
    if (hit := getattr(ctx, attr, None)) and (now_m - hit[0]) < 60.0:
        return hit[1]
    doc = _safe_call(ctx, "panel_json", panel)
    val = (doc.get(field) or {}) if isinstance(doc, dict) else {}
    setattr(ctx, attr, (now_m, val))
    return val

def _pick_stock_quote(ts: str, code6: str, hub_q: Dict[str, Any], live_q: Dict[str, Any],
                      live_asof: str, frozen_hub_q: Dict[str, Any], quotes: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], str]:
    if _has_px(hq := lookup_quote(hub_q, ts)):
        return _format_quote(hq, "eltdx:live_hub"), "live"
    if isinstance(lq := (live_q.get(ts) or live_q.get(code6)), dict) and is_finite(lq.get("price")):
        q = {"price": lq.get("price"), "change_pct": lq.get("change_pct"), "source": "tick_feed", "asof": live_asof}
        if is_finite(pre := lq.get("pre_close")) and float(pre) > 0:
            q["pre_close"] = round(float(pre), 3)
        return q, "live"
    if _has_px(fq := lookup_quote(frozen_hub_q, ts)):
        return _format_quote(fq, "eltdx:live_hub"), "eod"
    if isinstance(q := (quotes.get(ts) or quotes.get(code6)), dict) and is_finite(q.get("price")):
        return {"price": q.get("price"), "change_pct": q.get("change_pct"), "source": q.get("source") or "", "asof": q.get("asof") or ""}, "eod"
    return None, "eod"

def _build_watchlist(ctx: Any, mode: str = "", owner: Any = None) -> Dict[str, Any]:
    replay = _store._is_sim_replay(ctx)
    _store._disk_ensure(ctx, owner=owner)
    doc = _store._read_doc_lenient(ctx)
    items, groups = _store._items_of(doc), _store._groups_of(doc)
    gmap = {g["id"]: g for g in groups}
    groups_out = [{**g, "count": sum(1 for it in items if it.get("kind") == g.get("kind") and _wl_item_in_group(it, g["id"], gmap))} for g in groups]

    stocks, sectors = [it for it in items if it.get("kind") == "stock"], [it for it in items if it.get("kind") == "sector"]
    global_spec, a_stocks, global_codes = {}, [], []
    for it in stocks:
        c = it["code"]
        if (gspec := _store._resolve_global_index(c, ctx=ctx)) is not None:
            global_spec[c] = gspec
            global_codes.append(str(gspec.get("code") or c))
        else:
            a_stocks.append(it)
    _enrich._warm_enrich_batch(ctx, a_stocks, sectors, owner=owner)
    codes = [it["code"] for it in a_stocks]
    global_q = _global_quotes_for(ctx, list(dict.fromkeys(global_codes))) if global_codes else {}

    facade = getattr(ctx, "quotes", None)
    has_live_hub = callable(getattr(facade, "live_quotes_map", None))
    cur_now = _now_dt(owner, ctx=ctx)
    today8 = cur_now.strftime("%Y%m%d")

    use_live_overlay = bool(codes) if replay else False
    if not replay and has_live_hub and codes:
        sol = _enrich._amv_latest_date(ctx)
        sig = "|".join(sorted(str(c or "") for c in codes if str(c or "")))
        if sig and _eod_disk_get(ctx, sig, today8) is not None:
            sol = today8
        use_live_overlay, _ = should_overlay(ctx, sol, now=cur_now)

    want_live = (mode == "live") or use_live_overlay
    hub_q, frozen_hub_q, live_q, live_asof = {}, {}, {}, ""
    if codes and want_live:
        if has_live_hub:
            hub_q = _hub_quotes_for(ctx, codes)
        if any(not _has_px(lookup_quote(hub_q, ts)) for ts in codes):
            live_q, live_asof = _live_quotes(ctx, owner=owner)

    eod_need = (list(codes) if not want_live else [
        ts for ts in codes if not _has_px(lookup_quote(hub_q, ts)) and not _has_px(live_q.get(ts) or live_q.get(ts.split(".")[0]))
    ]) if codes else []
    if eod_need and has_live_hub:
        frozen_hub_q = _hub_quotes_for(ctx, eod_need, for_date=_expected_date8(ctx, cur_now))
        if frozen_hub_q:
            eod_need = [ts for ts in eod_need if not _has_px(lookup_quote(frozen_hub_q, ts))]
    quotes = _eod_quotes_for(ctx, eod_need) if eod_need else {}

    out, bull_n, asofs, tables, now_m = [], 0, [], _store._search_index(ctx), time.monotonic()
    ml_ss = {} if replay else _ctx_panel_cache(ctx, "_wl_ml_ss_cache", "amv_mainline_latest", "stock_summary", now_m)
    rb_map = {} if replay else _ctx_panel_cache(ctx, "_wl_rb_cache", "risk_badges_latest", "by_code", now_m)

    for it in stocks:
        ts = it["code"]
        base_row = {"kind": "stock", "code": ts, "name": _store._resolve_name(ctx, ts, it["name"], tables),
                    "added_at": it["added_at"], "order": it["order"], "group": it["group"], "groups": list(_wl_item_groups(it))}
        if (gspec := global_spec.get(ts)) is not None:
            canon = str(gspec.get("code") or ts)
            gq = global_q.get(ts) or global_q.get(ts.upper()) or global_q.get(canon) or global_q.get(canon.upper())
            quote = dict(gq) if isinstance(gq, dict) else None
            if quote and quote.get("asof"):
                asofs.append(str(quote["asof"]))
            out.append({**base_row, "quote": quote, "quote_source": "live" if (quote is not None and mode == "live") else "eod",
                        "regime": None, "sector": {}, "div": None, "flow": None, "badges": []})
            continue
        code6 = ts.split(".")[0]
        quote, qsrc = _pick_stock_quote(ts, code6, hub_q, live_q, live_asof, frozen_hub_q, quotes)
        if quote and quote.get("asof"):
            asofs.append(str(quote["asof"]))
        regime, sec = _enrich._stock_regime(ctx, code6, owner=owner), _enrich._sector_of(ctx, code6, owner=owner)
        sector = {k: {**sec[k], "regime": _enrich._sector_regime(ctx, lv, sec[k]["code"], owner=owner)} for k, lv in (("l2", "L2"), ("l3", "L3")) if sec.get(k)}
        if isinstance(st_ml := ml_ss.get(code6), dict) and isinstance(st_ml.get("true_cluster"), dict):
            sector["true_cluster"] = st_ml["true_cluster"]
        bull_n += int(regime in ("多", "偏多"))
        row_item = {**base_row, "quote": quote, "quote_source": qsrc, "regime": regime, "sector": sector,
                    "div": _enrich._stock_div(ctx, code6, owner=owner), "flow": _enrich._stock_flow(ctx, code6, owner=owner),
                    "badges": _enrich._stock_badges(ctx, ts, code6, owner=owner)}
        if isinstance(st_rb := (rb_map.get(code6) if isinstance(rb_map, dict) else None), dict):
            row_item["risk_badge"] = st_rb
        out.append(row_item)

    sec_quotes = {it["code"]: _enrich._sector_quote(ctx, it["code"], owner=owner) for it in sectors}
    sec_live_pct, sec_live_date = {}, ""
    if sectors and (has_live_hub or callable(getattr(facade, "live_snapshot", None))):
        if ov := [it["code"] for it in sectors if should_overlay(ctx, (sec_quotes.get(it["code"]) or {}).get("date"), now=cur_now)[0]]:
            sec_live_pct, sec_live_date = _live_sector_pct_for(ctx, ov, owner=owner)

    for it in sectors:
        code, meta, sq = it["code"], _enrich._sector_meta(ctx, it["code"], owner=owner) or {}, sec_quotes.get(it["code"]) or {}
        level = meta.get("level")
        regime = _enrich._sector_regime(ctx, level, code, owner=owner) if level else None
        bull_n += int(regime == "多")
        out.append({
            "kind": "sector", "code": code, "name": _store._resolve_name(ctx, code, it["name"] or meta.get("name"), tables),
            "added_at": it["added_at"], "order": it["order"], "group": it["group"], "level": level, "regime": regime,
            "pct": sec_live_pct[code] if code in sec_live_pct else sq.get("pct"),
            "quote_date": (sec_live_date or sq.get("date")) if code in sec_live_pct else sq.get("date"),
        })
    ts_now = _store._sim_now_str(ctx)
    payload = {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist", "generated_at": ts_now, "source": "server:watchlist"},
        "updated_at": ts_now, "quote_asof": (max(asofs) if asofs else ""), "mode": ("live" if mode == "live" else "eod"),
        "groups": groups_out, "stats": {"total": len(out), "stocks": len(stocks), "sectors": len(sectors), "bull": bull_n}, "items": out,
    }
    _store._disk_flush(ctx, owner=owner)
    return payload

def build_watchlist(ctx: Any, mode: str = "", owner: Any = None) -> Dict[str, Any]:
    ttl = float(_store._opt(owner, "PAYLOAD_TTL_S", _store.PAYLOAD_TTL_S))
    return _store._cached("payload:" + ("live" if mode == "live" else "eod"), lambda: _build_watchlist(ctx, mode, owner=owner), ttl, ctx=ctx)

def build_search(ctx: Any, q: Any = "", limit: Any = None) -> Dict[str, Any]:
    keyword = str(q or "").strip()
    if not keyword:
        return {"q": keyword, "stocks": [], "sectors": []}
    kl = keyword.lower()
    try:
        lim = max(1, min(int(limit or SEARCH_LIMIT_DEFAULT), SEARCH_LIMIT_MAX))
    except (TypeError, ValueError):
        lim = SEARCH_LIMIT_DEFAULT

    names, etfs = _store._search_index(ctx)
    stocks, seen_codes = [], set()
    for src_map, pref_map, plen, typ in ((names, _WATCH_SEARCH_BY_MKT, 2, "stock"), (etfs, _WATCH_SEARCH_ETF_BY_MKT, 3, "etf")):
        for code6, name in src_map.items():
            c6, nm = str(code6), str(name or "")
            if (sfx := suffix_of(c6)) and c6[:plen] in pref_map.get(sfx, ()) and (kl in c6.lower() or kl in nm.lower()):
                fc = f"{c6}.{sfx}"
                seen_codes.add(fc.upper())
                stocks.append({"code": fc, "name": nm, "type": typ})

    global_meta: Dict[str, Tuple[int, bool, str]] = {}
    g_rows = [] if _store._is_sim_replay(ctx) else (_safe_call(getattr(ctx, "quotes", None), "search_global_symbols", keyword, fallback_args=(keyword,), limit=lim) or [])
    for g_idx, raw in enumerate(g_rows if isinstance(g_rows, (list, tuple)) else []):
        if isinstance(raw, dict) and (g_code := str(raw.get("code") or "").strip()) and g_code.upper() not in seen_codes:
            seen_codes.add(g_code.upper())
            global_meta[g_code] = (g_idx, bool(raw.get("exact")), str(raw.get("ex_code") or "").strip().lower())
            stocks.append({"code": g_code, "name": str(raw.get("name") or g_code).strip(),
                           "type": "stock", "kind": str(raw.get("kind") or "外盘").strip() or "外盘"})

    def _wl_rank(x: Dict[str, Any]):
        code, cl = x["code"], x["code"].lower()
        base = cl.rsplit(".", 1)[0] if cl.endswith((".sh", ".sz", ".bj", ".us", ".hk")) else cl
        nl = str(x.get("name") or "").strip().lower()
        if (g_info := global_meta.get(code)) is not None:
            g_idx, g_exact, g_ex = g_info
            hk_exact = x.get("kind") == "港股" and kl.isdigit() and 4 <= len(kl) <= 5 and base.isdigit() and base.lstrip("0") == kl.lstrip("0")
            is_exact = g_exact or base == kl or cl == kl or (bool(g_ex) and g_ex == kl) or nl == kl or hk_exact
            is_pref = base.startswith(kl) or cl.startswith(kl) or (bool(g_ex) and g_ex.startswith(kl)) or nl.startswith(kl)
            return (0 if is_exact else (1 if is_pref else 2), 1, g_idx, code)
        return (0 if (base == kl or cl == kl or nl == kl) else (1 if (cl.startswith(kl) or nl.startswith(kl)) else 2), 0, len(x.get("name") or ""), code)

    stocks.sort(key=_wl_rank)
    sectors: List[Dict[str, Any]] = []
    with _store._db(ctx, "amv_board.db") as conn, contextlib.suppress(Exception):
        if conn is not None:
            sectors = [{"code": code, "name": name, "level": level}
                       for level, code, name in _store._rows(conn, "SELECT level,code,name FROM sector_meta")
                       if name and (kl in str(code).lower() or kl in str(name).lower())]
    sectors.sort(key=lambda x: (0 if str(x["name"]).lower().startswith(kl) or str(x["code"]).lower().startswith(kl) else 1, len(str(x["name"]))))
    return {"q": keyword, "stocks": stocks[:lim], "sectors": sectors[:lim]}
