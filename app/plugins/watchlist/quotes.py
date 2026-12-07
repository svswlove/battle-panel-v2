# -*- coding: utf-8 -*-
"""watchlist 兼容层行情、整包装配与搜索构建器。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.codes import suffix_of
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite, now_str

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
_enrich = load_sibling_module(__file__, __package__ or "", "watchlist", "enrich")

LIVE_QUOTE_MAX_AGE_S = 300
SEARCH_LIMIT_DEFAULT = 20
SEARCH_LIMIT_MAX = 50

_WATCH_SEARCH_BY_MKT: Dict[str, Tuple[str, ...]] = {
    "SH": ("60", "68"),
    "SZ": ("00", "30"),
    "BJ": ("43", "83", "87", "92"),
}
_WATCH_SEARCH_ETF_BY_MKT: Dict[str, Tuple[str, ...]] = {
    "SH": ("510", "511", "512", "513", "515", "516", "517", "518",
           "520", "521", "522", "523", "524", "525", "526", "527", "528", "529",
           "560", "561", "562", "563", "564", "565", "566", "567", "568", "569",
           "588", "589"),
    "SZ": ("158", "159"),
}

_EOD_DISK = "eod_quotes"
_EOD_DISK_KEEP = 8


def _eod_quote_one(ctx: Any, code: str) -> Optional[Dict[str, Any]]:
    facade = getattr(ctx, "quotes", None)
    if facade is None:
        return None
    try:
        glb = facade.normalize(str(code))
    except Exception:  # noqa: BLE001
        return None
    if not glb:
        return None
    try:
        rows = facade.daily_bars(glb, 2, None)
    except Exception:  # noqa: BLE001
        return None
    bars = []
    for it in rows or []:
        t = getattr(it, "time", None)
        c = getattr(it, "close", None)
        if hasattr(t, "strftime") and is_finite(c):
            bars.append((t.strftime("%Y%m%d"), float(c)))
    bars.sort(key=lambda x: x[0])
    if len(bars) < 2:
        return None
    (_, prev), (last_day, last) = bars[-2], bars[-1]
    if not prev:
        return None
    day8 = str(last_day)
    return {
        "price": round(last, 3),
        "change_pct": round((last / prev - 1) * 100, 4),
        "asof": "%s-%s-%s" % (day8[:4], day8[4:6], day8[6:]),
        "source": "eltdx:eod",
    }


def _eod_disk_get(ctx: Any, sig: str, expected8: str) -> Optional[Dict[str, Dict[str, Any]]]:
    if not expected8:
        return None
    try:
        doc = ctx.cache_read(_EOD_DISK)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or str(doc.get("date8") or "") != expected8:
        return None
    items = doc.get("items")
    if not isinstance(items, dict):
        return None
    hit = items.get(sig)
    return hit if isinstance(hit, dict) and hit else None


def _eod_disk_put(ctx: Any, sig: str, expected8: str,
                  out: Dict[str, Dict[str, Any]]) -> None:
    if not expected8 or not out:
        return

    def _n8(v: Any) -> str:
        return "".join(ch for ch in str(v or "") if ch != "-")[:8]

    if not any(isinstance(v, dict) and _n8(v.get("asof")) == expected8 for v in out.values()):
        return
    try:
        doc = ctx.cache_read(_EOD_DISK)
    except Exception:  # noqa: BLE001
        doc = None
    if (not isinstance(doc, dict) or str(doc.get("date8") or "") != expected8
            or not isinstance(doc.get("items"), dict)):
        doc = {"date8": expected8, "items": {}}
    items = dict(doc["items"])
    items[sig] = out
    if len(items) > _EOD_DISK_KEEP:
        items = {sig: out}
    try:
        ctx.cache_write(_EOD_DISK, {"date8": expected8, "items": items})
    except Exception:  # noqa: BLE001
        pass


def _eod_quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    keys = [str(c or "") for c in (codes or []) if str(c or "")]

    def build() -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for key in keys:
            rec = _eod_quote_one(ctx, key)
            if rec is None:
                continue
            out[key] = rec
            out[key.split(".")[0]] = rec
        return out

    if not keys:
        return {}
    sig = "|".join(sorted(keys))
    expected8 = ""
    try:
        if ctx.trade_clock.postclose():
            expected8 = str(ctx.trade_clock.expected_data_date8() or "")
            disk = _eod_disk_get(ctx, sig, expected8)
            if disk is not None:
                return disk
    except Exception:  # noqa: BLE001
        expected8 = ""
    out = _store._cached("eod_batch:" + sig, build, _store.EOD_BATCH_TTL_S)
    if expected8:
        _eod_disk_put(ctx, sig, expected8, out)
    return out


def _live_quotes(ctx: Any) -> Tuple[Dict[str, Any], str]:
    doc = _store._read_panel_opt(ctx, _store.PANEL_QUOTES)
    if not isinstance(doc, dict) or not isinstance(doc.get("quotes"), dict):
        return {}, ""
    asof = str(doc.get("asof") or "")
    if asof:
        try:
            ts = datetime.strptime(asof[:19], "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return {}, asof
        if ts.strftime("%Y%m%d") != datetime.now().strftime("%Y%m%d"):
            return {}, asof
        if (datetime.now() - ts).total_seconds() > LIVE_QUOTE_MAX_AGE_S:
            return {}, asof
    return doc["quotes"], asof


def _build_watchlist(ctx: Any, mode: str = "", owner: Any = None) -> Dict[str, Any]:
    _store._disk_ensure(ctx, owner=owner)
    doc = _store._read_doc_lenient(ctx)
    items = _store._items_of(doc)
    groups = _store._groups_of(doc)
    counts: Dict[str, int] = {}
    for item in items:
        gid = item.get("group")
        counts[gid] = counts.get(gid, 0) + 1
    groups_out = [dict(g, count=counts.get(g["id"], 0)) for g in groups]

    stocks = [it for it in items if it.get("kind") == "stock"]
    sectors = [it for it in items if it.get("kind") == "sector"]
    _enrich._warm_enrich_batch(ctx, stocks, sectors, owner=owner)
    codes = [it["code"] for it in stocks]
    quotes = _eod_quotes_for(ctx, codes) if codes else {}

    live_q: Dict[str, Any] = {}
    live_asof = ""
    if mode == "live":
        live_q, live_asof = _live_quotes(ctx)

    out: List[Dict[str, Any]] = []
    bull_n = 0
    asofs: List[str] = []
    names_tbl, etfs_tbl = _store._search_index(ctx)

    def _nm(code: str, raw: Any) -> str:
        nm = str(raw or "").strip()
        if nm and not _store._NAME_BAD.match(nm):
            return nm
        c6 = str(code or "").split(".")[0].strip().upper()
        return str(names_tbl.get(c6) or etfs_tbl.get(c6) or "").strip() or nm or c6

    for it in stocks:
        ts = it["code"]
        code6 = ts.split(".")[0]
        quote: Optional[Dict[str, Any]] = None
        qsrc = "eod"
        lq = live_q.get(ts) or live_q.get(code6)
        if isinstance(lq, dict) and is_finite(lq.get("price")):
            quote = {"price": lq.get("price"), "change_pct": lq.get("change_pct"),
                     "source": "tick_feed", "asof": live_asof}
            qsrc = "live"
        else:
            q = quotes.get(ts) or quotes.get(code6)
            if isinstance(q, dict) and is_finite(q.get("price")):
                quote = {"price": q.get("price"), "change_pct": q.get("change_pct"),
                         "source": q.get("source") or "", "asof": q.get("asof") or ""}
        if quote and quote.get("asof"):
            asofs.append(str(quote["asof"]))
        regime = _enrich._stock_regime(ctx, code6, owner=owner)
        sec = _enrich._sector_of(ctx, code6, owner=owner)
        sector: Dict[str, Any] = {}
        if sec.get("l2"):
            sector["l2"] = dict(sec["l2"], regime=_enrich._sector_regime(ctx, "L2", sec["l2"]["code"], owner=owner))
        if sec.get("l3"):
            sector["l3"] = dict(sec["l3"], regime=_enrich._sector_regime(ctx, "L3", sec["l3"]["code"], owner=owner))
        if regime in ("多", "偏多"):
            bull_n += 1
        out.append({"kind": "stock", "code": ts, "name": _nm(ts, it["name"]),
                    "added_at": it["added_at"], "order": it["order"], "group": it["group"],
                    "quote": quote, "quote_source": qsrc,
                    "regime": regime, "sector": sector,
                    "div": _enrich._stock_div(ctx, code6, owner=owner),
                    "flow": _enrich._stock_flow(ctx, code6, owner=owner),
                    "badges": _enrich._stock_badges(ctx, ts, code6, owner=owner)})
    for it in sectors:
        code = it["code"]
        meta = _enrich._sector_meta(ctx, code, owner=owner)
        level = (meta or {}).get("level")
        sq = _enrich._sector_quote(ctx, code, owner=owner)
        regime = _enrich._sector_regime(ctx, level, code, owner=owner) if level else None
        if regime == "多":
            bull_n += 1
        out.append({"kind": "sector", "code": code,
                    "name": _nm(code, it["name"] or (meta or {}).get("name")),
                    "added_at": it["added_at"], "order": it["order"], "group": it["group"],
                    "level": level, "regime": regime,
                    "pct": (sq or {}).get("pct"), "quote_date": (sq or {}).get("date")})
    ts_now = now_str()
    payload = {
        "meta": {"schema_version": "1.0.0", "document_type": "watchlist",
                 "generated_at": ts_now, "source": "server:watchlist"},
        "updated_at": ts_now,
        "quote_asof": (max(asofs) if asofs else ""),
        "mode": ("live" if mode == "live" else "eod"),
        "groups": groups_out,
        "stats": {"total": len(out), "stocks": len(stocks), "sectors": len(sectors), "bull": bull_n},
        "items": out,
    }
    _store._disk_flush(ctx, owner=owner)
    return payload


def build_watchlist(ctx: Any, mode: str = "", owner: Any = None) -> Dict[str, Any]:
    ttl = float(_store._opt(owner, "PAYLOAD_TTL_S", _store.PAYLOAD_TTL_S))
    key = "payload:" + ("live" if mode == "live" else "eod")
    return _store._cached(key, lambda: _build_watchlist(ctx, mode, owner=owner), ttl)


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
    stocks: List[Dict[str, Any]] = []
    for code6, name in names.items():
        code6 = str(code6)
        sfx = suffix_of(code6)
        if sfx is None or code6[:2] not in _WATCH_SEARCH_BY_MKT.get(sfx, ()):
            continue
        nm = str(name or "")
        if (kl in code6.lower()) or (kl in nm.lower()):
            stocks.append({"code": "%s.%s" % (code6, sfx), "name": nm, "type": "stock"})
    for code6, name in etfs.items():
        code6 = str(code6)
        sfx = suffix_of(code6)
        if sfx is None or code6[:3] not in _WATCH_SEARCH_ETF_BY_MKT.get(sfx, ()):
            continue
        nm = str(name or "")
        if (kl in code6.lower()) or (kl in nm.lower()):
            stocks.append({"code": "%s.%s" % (code6, sfx), "name": nm, "type": "etf"})
    stocks.sort(key=lambda x: (0 if (x["code"].lower().startswith(kl)
                                     or x["name"].lower().startswith(kl)) else 1,
                               len(x["name"] or ""), x["code"]))
    stocks = stocks[:lim]

    sectors: List[Dict[str, Any]] = []
    with _store._db(ctx, "amv_board.db") as conn:
        if conn is not None:
            try:
                for level, code, name in _store._rows(conn, "SELECT level,code,name FROM sector_meta"):
                    if not name:
                        continue
                    if (kl in str(code).lower()) or (kl in str(name).lower()):
                        sectors.append({"code": code, "name": name, "level": level})
            except Exception:  # noqa: BLE001
                sectors = []
    sectors.sort(key=lambda x: (0 if (str(x["name"]).lower().startswith(kl)
                                      or str(x["code"]).lower().startswith(kl)) else 1,
                                len(str(x["name"]))))
    return {"q": keyword, "stocks": stocks, "sectors": sectors[:lim]}
