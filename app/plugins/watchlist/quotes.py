# -*- coding: utf-8 -*-
"""watchlist 兼容层行情、整包装配与搜索构建器。"""
from __future__ import annotations

import time

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.shared.codes import suffix_of
from app.shared.live_overlay import (
    aggregate_board_pct,
    build_quote_index,
    get_live_snapshot,
    lookup_quote,
    should_overlay,
)
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite, now_str
from app.shared.watchlist_groups import item_groups as _wl_item_groups, item_in_group as _wl_item_in_group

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
    if _store._is_global_code(code, ctx=ctx):
        return None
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
    if _store._is_sim_replay(ctx):
        return _store._cached("eod_batch:" + sig, build, _store.EOD_BATCH_TTL_S, ctx=ctx)
    expected8 = ""
    try:
        if ctx.trade_clock.postclose():
            expected8 = str(ctx.trade_clock.expected_data_date8() or "")
            disk = _eod_disk_get(ctx, sig, expected8)
            if disk is not None:
                return disk
    except Exception:  # noqa: BLE001
        expected8 = ""
    out = _store._cached("eod_batch:" + sig, build, _store.EOD_BATCH_TTL_S, ctx=ctx)
    if expected8:
        _eod_disk_put(ctx, sig, expected8, out)
    return out


def _now_dt(owner: Any = None, ctx: Any = None) -> datetime:
    if _store._is_sim_replay(ctx):
        return _store._sim_now(ctx)
    fn = getattr(owner, "_now_dt", None) if owner is not None else None
    if callable(fn):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            pass
    return datetime.now()


def _date8_from_str(value: Any) -> Optional[str]:
    raw = str(value or "").strip()
    if not raw:
        return None
    digits = "".join(ch for ch in raw[:10] if ch.isdigit())
    if len(digits) != 8:
        return None
    try:
        datetime.strptime(digits, "%Y%m%d")
    except ValueError:
        return None
    return digits


def _live_quotes(ctx: Any, owner: Any = None) -> Tuple[Dict[str, Any], str]:
    """读取 watchlist_quotes.json 兜底快照：仅按交易日匹配校验（移除 300s 墙钟截断，保留 15:05+ 收盘价）。"""
    doc = _store._read_panel_opt(ctx, _store.PANEL_QUOTES)
    if not isinstance(doc, dict) or not isinstance(doc.get("quotes"), dict):
        return {}, ""
    asof = str(doc.get("asof") or "")
    if asof:
        asof8 = _date8_from_str(asof)
        if not asof8:
            return {}, asof
        today8 = _now_dt(owner, ctx=ctx).strftime("%Y%m%d")
        if asof8 != today8:
            return {}, asof
    return doc["quotes"], asof


def _expected_date8(ctx: Any, cur_now: datetime) -> str:
    """取当前期望数据日（YYYYMMDD）；优先 ctx.trade_clock.expected_data_date8，兜底 today8。"""
    tc = getattr(ctx, "trade_clock", None)
    fn = getattr(tc, "expected_data_date8", None) if tc is not None else None
    if callable(fn):
        try:
            d8 = _date8_from_str(fn(cur_now))
            if d8:
                return d8
        except TypeError:
            try:
                d8 = _date8_from_str(fn())
                if d8:
                    return d8
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001
            pass
    return cur_now.strftime("%Y%m%d")


def _hub_quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    """通过统一 LiveQuoteHub 批量取当日个股/ETF 实时或收盘定格行情。"""
    facade = getattr(ctx, "quotes", None)
    fn = getattr(facade, "live_quotes_map", None) if facade is not None else None
    if not callable(fn) or not codes:
        return {}
    try:
        raw = fn(list(codes), include_etf=True, wait_s=1.0) or {}
    except TypeError:
        try:
            raw = fn(list(codes), include_etf=True) or {}
        except Exception:  # noqa: BLE001
            raw = {}
    except Exception:  # noqa: BLE001
        raw = {}
    return build_quote_index(raw) if isinstance(raw, dict) and raw else {}


def _hub_frozen_quotes_for(
    ctx: Any,
    codes: Sequence[Any],
    for_date: str,
) -> Dict[str, Dict[str, Any]]:
    """非叠加时段（盘后已固化 / 盘前 / 休市）只读 LiveQuoteHub 收盘定格缓存（allow_fetch=False，0 RPC）。"""
    facade = getattr(ctx, "quotes", None)
    fn = getattr(facade, "live_quotes_map", None) if facade is not None else None
    if not callable(fn) or not codes:
        return {}
    try:
        raw = fn(list(codes), include_etf=True, allow_fetch=False, for_date=for_date) or {}
    except Exception:  # noqa: BLE001
        raw = {}
    return build_quote_index(raw) if isinstance(raw, dict) and raw else {}


def _format_hub_quote(rec: Dict[str, Any]) -> Dict[str, Any]:
    chg = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
    quote: Dict[str, Any] = {
        "price": round(float(rec["price"]), 3),
        "change_pct": round(float(chg), 4) if is_finite(chg) else None,
        "source": str(rec.get("source") or "eltdx:live_hub"),
        "asof": str(rec.get("asof") or ""),
    }
    pre = rec.get("pre_close")
    if is_finite(pre) and float(pre) > 0:
        quote["pre_close"] = round(float(pre), 3)
    return quote


def _format_global_quote(rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not isinstance(rec, dict):
        return None
    px = rec.get("price")
    if not is_finite(px) or float(px) <= 0:
        return None
    chg = rec.get("change_pct") if is_finite(rec.get("change_pct")) else rec.get("pct")
    pre = rec.get("prev_close") if is_finite(rec.get("prev_close")) else rec.get("pre_close")
    if not is_finite(chg) and is_finite(pre) and float(pre) > 0:
        chg = (float(px) / float(pre) - 1.0) * 100.0
    quote: Dict[str, Any] = {
        "price": round(float(px), 3),
        "change_pct": round(float(chg), 4) if is_finite(chg) else None,
        "source": str(rec.get("source") or "eltdx:ex"),
        "asof": str(rec.get("asof") or ""),
    }
    if is_finite(pre) and float(pre) > 0:
        quote["pre_close"] = round(float(pre), 3)
    return quote


def _global_quotes_for(ctx: Any, codes: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    """批量拉取外盘指数报价（仅非回放态；回放态安全留空防未来泄露）。"""
    if _store._is_sim_replay(ctx):
        return {}
    keys = [str(c or "").strip() for c in (codes or []) if str(c or "").strip()]
    if not keys:
        return {}
    facade = getattr(ctx, "quotes", None)
    fn = getattr(facade, "global_ex_quote", None) if facade is not None else None
    if not callable(fn):
        return {}
    try:
        raw = fn(keys) or {}
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(raw, dict):
        return {}
    out: Dict[str, Dict[str, Any]] = {}
    for k, rec in raw.items():
        fmt = _format_global_quote(rec)
        if fmt is None:
            continue
        for alias in (k, rec.get("code"), rec.get("ex_code")):
            ak = str(alias or "").strip()
            if ak:
                out[ak] = fmt
                out[ak.upper()] = fmt
    return out


def _live_sector_pct_for(
    ctx: Any,
    sector_codes: Sequence[str],
    owner: Any = None,
) -> Tuple[Dict[str, float], str]:
    """用 ths_board.db 成分股 + LiveQuoteHub 聚合自选板块当日真实涨幅（绝不使用 amv_pct）。"""
    facade = getattr(ctx, "quotes", None)
    if facade is None or not sector_codes:
        return {}, ""
    has_snap = callable(getattr(facade, "live_snapshot", None))
    has_map = callable(getattr(facade, "live_quotes_map", None))
    has_idx = callable(getattr(facade, "live_indices", None))
    if not (has_snap or has_map or has_idx):
        return {}, ""

    members_by_board = _enrich._sector_members_map(ctx, list(sector_codes), owner=owner)
    for bc in sector_codes:
        members_by_board.setdefault(bc, [])

    q_map: Dict[str, Dict[str, Any]] = {}
    live_date8: Optional[str] = None
    if has_snap:
        snap = get_live_snapshot(ctx, include_etf=False, allow_fetch=True, wait_s=1.0)
        if isinstance(snap.get("quotes"), dict) and snap["quotes"]:
            q_map = snap["quotes"]
            live_date8 = _date8_from_str(snap.get("trade_date"))
    if not q_map and has_map:
        all_members = sorted({str(m) for mems in members_by_board.values() for m in mems if m})
        if all_members:
            try:
                raw = facade.live_quotes_map(all_members, include_etf=False, wait_s=1.0) or {}
            except TypeError:
                try:
                    raw = facade.live_quotes_map(all_members) or {}
                except Exception:  # noqa: BLE001
                    raw = {}
            except Exception:  # noqa: BLE001
                raw = {}
            if isinstance(raw, dict):
                q_map = raw

    idx_quotes: Dict[str, Dict[str, Any]] = {}
    if has_idx:
        try:
            raw_idx = facade.live_indices(wait_s=1.0) or {}
        except TypeError:
            try:
                raw_idx = facade.live_indices() or {}
            except Exception:  # noqa: BLE001
                raw_idx = {}
        except Exception:  # noqa: BLE001
            raw_idx = {}
        if isinstance(raw_idx, dict):
            idx_quotes = raw_idx

    if not q_map and not idx_quotes:
        return {}, ""

    pct_map = aggregate_board_pct(
        members_by_board,
        build_quote_index(q_map),
        index_quotes=idx_quotes,
    )
    if not pct_map:
        return {}, ""
    if not live_date8:
        for rec in list(q_map.values())[:1] + list(idx_quotes.values())[:1]:
            if isinstance(rec, dict):
                live_date8 = _date8_from_str(rec.get("asof"))
                if live_date8:
                    break
    d8 = live_date8 or _now_dt(owner, ctx=ctx).strftime("%Y%m%d")
    return pct_map, "%s-%s-%s" % (d8[:4], d8[4:6], d8[6:8])


def _build_watchlist(ctx: Any, mode: str = "", owner: Any = None) -> Dict[str, Any]:
    replay = _store._is_sim_replay(ctx)
    _store._disk_ensure(ctx, owner=owner)
    doc = _store._read_doc_lenient(ctx)
    items = _store._items_of(doc)
    groups = _store._groups_of(doc)
    gmap = {g["id"]: g for g in groups}
    counts: Dict[str, int] = {g["id"]: 0 for g in groups}
    for item in items:
        for g in groups:
            if item.get("kind") == g.get("kind") and _wl_item_in_group(item, g["id"], gmap):
                counts[g["id"]] = counts.get(g["id"], 0) + 1
    groups_out = [dict(g, count=counts.get(g["id"], 0)) for g in groups]

    stocks = [it for it in items if it.get("kind") == "stock"]
    sectors = [it for it in items if it.get("kind") == "sector"]
    global_spec_by_code: Dict[str, Dict[str, Any]] = {}
    a_stocks: List[Dict[str, Any]] = []
    global_codes: List[str] = []
    for it in stocks:
        c = it["code"]
        gspec = _store._resolve_global_index(c, ctx=ctx)
        if gspec is not None:
            global_spec_by_code[c] = gspec
            global_codes.append(str(gspec.get("code") or c))
        else:
            a_stocks.append(it)
    _enrich._warm_enrich_batch(ctx, a_stocks, sectors, owner=owner)
    codes = [it["code"] for it in a_stocks]
    global_q = _global_quotes_for(ctx, list(dict.fromkeys(global_codes))) if global_codes else {}

    facade = getattr(ctx, "quotes", None)
    has_live_hub = facade is not None and callable(getattr(facade, "live_quotes_map", None))
    cur_now = _now_dt(owner, ctx=ctx)
    today8 = cur_now.strftime("%Y%m%d")

    use_live_overlay = False
    if replay:
        use_live_overlay = bool(codes)
    elif has_live_hub and codes:
        solidified_date = _enrich._amv_latest_date(ctx)
        sig = "|".join(sorted(str(c or "") for c in codes if str(c or "")))
        if sig and _eod_disk_get(ctx, sig, today8) is not None:
            solidified_date = today8
        use_live_overlay, _ = should_overlay(ctx, solidified_date, now=cur_now)

    want_live_stocks = (mode == "live") or use_live_overlay
    hub_q: Dict[str, Dict[str, Any]] = {}
    frozen_hub_q: Dict[str, Dict[str, Any]] = {}
    live_q: Dict[str, Any] = {}
    live_asof = ""
    if codes and want_live_stocks:
        if has_live_hub:
            hub_q = _hub_quotes_for(ctx, codes)
        miss_hub = [
            ts for ts in codes
            if not (isinstance(lookup_quote(hub_q, ts), dict)
                    and is_finite(lookup_quote(hub_q, ts).get("price"))
                    and float(lookup_quote(hub_q, ts)["price"]) > 0)
        ]
        if miss_hub:
            live_q, live_asof = _live_quotes(ctx, owner=owner)

    eod_need: List[str] = []
    if codes:
        if not want_live_stocks:
            eod_need = list(codes)
        else:
            for ts in codes:
                c6 = ts.split(".")[0]
                hq = lookup_quote(hub_q, ts)
                if isinstance(hq, dict) and is_finite(hq.get("price")) and float(hq["price"]) > 0:
                    continue
                lq = live_q.get(ts) or live_q.get(c6)
                if isinstance(lq, dict) and is_finite(lq.get("price")) and float(lq["price"]) > 0:
                    continue
                eod_need.append(ts)
    if eod_need and has_live_hub:
        expected8 = _expected_date8(ctx, cur_now)
        frozen_hub_q = _hub_frozen_quotes_for(ctx, eod_need, expected8)
        if frozen_hub_q:
            eod_need = [
                ts for ts in eod_need
                if not (isinstance(lookup_quote(frozen_hub_q, ts), dict)
                        and is_finite(lookup_quote(frozen_hub_q, ts).get("price"))
                        and float(lookup_quote(frozen_hub_q, ts)["price"]) > 0)
            ]
    quotes = _eod_quotes_for(ctx, eod_need) if eod_need else {}

    out: List[Dict[str, Any]] = []
    bull_n = 0
    asofs: List[str] = []
    names_tbl, etfs_tbl = _store._search_index(ctx)

    def _nm(code: str, raw: Any) -> str:
        nm = str(raw or "").strip()
        g = _store._resolve_global_index(code, ctx=ctx)
        if nm and not _store._NAME_BAD.match(nm):
            if g is not None and g.get("name") and nm.upper() == str(g.get("code") or code).strip().upper():
                return str(g["name"]).strip()
            return nm
        if g is not None and g.get("name"):
            return str(g["name"]).strip()
        c6 = str(code or "").split(".")[0].strip().upper()
        return str(names_tbl.get(c6) or etfs_tbl.get(c6) or "").strip() or nm or c6

    for it in stocks:
        ts = it["code"]
        gspec = global_spec_by_code.get(ts)
        if gspec is not None:
            canon = str(gspec.get("code") or ts)
            gq = (global_q.get(ts) or global_q.get(ts.upper())
                  or global_q.get(canon) or global_q.get(canon.upper()))
            quote = dict(gq) if isinstance(gq, dict) else None
            qsrc = "live" if (quote is not None and mode == "live") else "eod"
            if quote and quote.get("asof"):
                asofs.append(str(quote["asof"]))
            out.append({
                "kind": "stock", "code": ts, "name": _nm(ts, it["name"]),
                "added_at": it["added_at"], "order": it["order"], "group": it["group"],
                "groups": list(_wl_item_groups(it)),
                "quote": quote, "quote_source": qsrc,
                "regime": None, "sector": {},
                "div": None, "flow": None, "badges": [],
            })
            continue
        code6 = ts.split(".")[0]
        quote: Optional[Dict[str, Any]] = None
        qsrc = "eod"
        hq = lookup_quote(hub_q, ts)
        if isinstance(hq, dict) and is_finite(hq.get("price")) and float(hq["price"]) > 0:
            quote = _format_hub_quote(hq)
            qsrc = "live"
        else:
            lq = live_q.get(ts) or live_q.get(code6)
            if isinstance(lq, dict) and is_finite(lq.get("price")):
                quote = {"price": lq.get("price"), "change_pct": lq.get("change_pct"),
                         "source": "tick_feed", "asof": live_asof}
                pre = lq.get("pre_close")
                if is_finite(pre) and float(pre) > 0:
                    quote["pre_close"] = round(float(pre), 3)
                qsrc = "live"
            else:
                fq = lookup_quote(frozen_hub_q, ts)
                if isinstance(fq, dict) and is_finite(fq.get("price")) and float(fq["price"]) > 0:
                    quote = _format_hub_quote(fq)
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
        _st_rb = None
        if not replay:
            _now_m = time.monotonic()
            _ml_hit = getattr(ctx, "_wl_ml_ss_cache", None)
            if not (_ml_hit and (_now_m - _ml_hit[0]) < 60.0):
                try:
                    _ml_doc = ctx.panel_json("amv_mainline_latest") if callable(getattr(ctx, "panel_json", None)) else {}
                    _ml_ss = (_ml_doc.get("stock_summary") or {}) if isinstance(_ml_doc, dict) else {}
                except Exception:  # noqa: BLE001
                    _ml_ss = {}
                ctx._wl_ml_ss_cache = (_now_m, _ml_ss)
            else:
                _ml_ss = _ml_hit[1]
            _st_ml = _ml_ss.get(code6)
            if isinstance(_st_ml, dict) and isinstance(_st_ml.get("true_cluster"), dict):
                sector["true_cluster"] = _st_ml["true_cluster"]
            _rb_hit = getattr(ctx, "_wl_rb_cache", None)
            if not (_rb_hit and (_now_m - _rb_hit[0]) < 60.0):
                try:
                    _rb_doc = ctx.panel_json("risk_badges_latest") if callable(getattr(ctx, "panel_json", None)) else {}
                    _rb_map = (_rb_doc.get("by_code") or {}) if isinstance(_rb_doc, dict) else {}
                except Exception:  # noqa: BLE001
                    _rb_map = {}
                ctx._wl_rb_cache = (_now_m, _rb_map)
            else:
                _rb_map = _rb_hit[1]
            _st_rb = _rb_map.get(code6) if isinstance(_rb_map, dict) else None
        if regime in ("多", "偏多"):
            bull_n += 1
        _row_item: Dict[str, Any] = {
            "kind": "stock", "code": ts, "name": _nm(ts, it["name"]),
            "added_at": it["added_at"], "order": it["order"], "group": it["group"],
            "groups": list(_wl_item_groups(it)),
            "quote": quote, "quote_source": qsrc,
            "regime": regime, "sector": sector,
            "div": _enrich._stock_div(ctx, code6, owner=owner),
            "flow": _enrich._stock_flow(ctx, code6, owner=owner),
            "badges": _enrich._stock_badges(ctx, ts, code6, owner=owner),
        }
        if isinstance(_st_rb, dict):
            _row_item["risk_badge"] = _st_rb
        out.append(_row_item)

    sec_quotes: Dict[str, Optional[Dict[str, Any]]] = {
        it["code"]: _enrich._sector_quote(ctx, it["code"], owner=owner) for it in sectors
    }
    sec_live_pct: Dict[str, float] = {}
    sec_live_date = ""
    if sectors and (has_live_hub or (facade is not None and callable(getattr(facade, "live_snapshot", None)))):
        sec_overlay_codes: List[str] = []
        for it in sectors:
            c = it["code"]
            need_ov, _ = should_overlay(ctx, (sec_quotes.get(c) or {}).get("date"), now=cur_now)
            if need_ov:
                sec_overlay_codes.append(c)
        if sec_overlay_codes:
            sec_live_pct, sec_live_date = _live_sector_pct_for(ctx, sec_overlay_codes, owner=owner)

    for it in sectors:
        code = it["code"]
        meta = _enrich._sector_meta(ctx, code, owner=owner)
        level = (meta or {}).get("level")
        sq = sec_quotes.get(code)
        pct_val = (sq or {}).get("pct")
        qdate = (sq or {}).get("date")
        if code in sec_live_pct:
            pct_val = sec_live_pct[code]
            qdate = sec_live_date or qdate
        regime = _enrich._sector_regime(ctx, level, code, owner=owner) if level else None
        if regime == "多":
            bull_n += 1
        out.append({"kind": "sector", "code": code,
                    "name": _nm(code, it["name"] or (meta or {}).get("name")),
                    "added_at": it["added_at"], "order": it["order"], "group": it["group"],
                    "level": level, "regime": regime,
                    "pct": pct_val, "quote_date": qdate})
    ts_now = _store._sim_now_str(ctx) if replay else now_str()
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
    return _store._cached(key, lambda: _build_watchlist(ctx, mode, owner=owner), ttl, ctx=ctx)


def _search_global_symbols(ctx: Any, keyword: str, limit: int) -> List[Dict[str, Any]]:
    if _store._is_sim_replay(ctx):
        return []
    try:
        facade = getattr(ctx, "quotes", None)
    except Exception:  # noqa: BLE001
        facade = None
    fn = getattr(facade, "search_global_symbols", None) if facade is not None else None
    if not callable(fn):
        return []
    try:
        rows = fn(keyword, limit=limit)
    except TypeError:
        try:
            rows = fn(keyword)
        except Exception:  # noqa: BLE001
            return []
    except Exception:  # noqa: BLE001
        return []
    return list(rows) if isinstance(rows, (list, tuple)) else []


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
    seen_codes: set[str] = set()
    for code6, name in names.items():
        code6 = str(code6)
        sfx = suffix_of(code6)
        if sfx is None or code6[:2] not in _WATCH_SEARCH_BY_MKT.get(sfx, ()):
            continue
        nm = str(name or "")
        if (kl in code6.lower()) or (kl in nm.lower()):
            full_code = "%s.%s" % (code6, sfx)
            seen_codes.add(full_code.upper())
            stocks.append({"code": full_code, "name": nm, "type": "stock"})
    for code6, name in etfs.items():
        code6 = str(code6)
        sfx = suffix_of(code6)
        if sfx is None or code6[:3] not in _WATCH_SEARCH_ETF_BY_MKT.get(sfx, ()):
            continue
        nm = str(name or "")
        if (kl in code6.lower()) or (kl in nm.lower()):
            full_code = "%s.%s" % (code6, sfx)
            seen_codes.add(full_code.upper())
            stocks.append({"code": full_code, "name": nm, "type": "etf"})

    global_meta: Dict[str, Tuple[int, bool, str]] = {}
    for g_idx, raw in enumerate(_search_global_symbols(ctx, keyword, lim)):
        if not isinstance(raw, dict):
            continue
        g_code = str(raw.get("code") or "").strip()
        if not g_code:
            continue
        g_key = g_code.upper()
        if g_key in seen_codes:
            continue
        seen_codes.add(g_key)
        g_name = str(raw.get("name") or g_code).strip()
        g_kind = str(raw.get("kind") or "外盘").strip() or "外盘"
        global_meta[g_code] = (
            g_idx,
            bool(raw.get("exact")),
            str(raw.get("ex_code") or "").strip().lower(),
        )
        stocks.append({"code": g_code, "name": g_name, "type": "stock", "kind": g_kind})

    def _wl_rank(x: Dict[str, Any]):
        code = x["code"]
        cl = code.lower()
        base = cl.rsplit(".", 1)[0] if cl.endswith((".sh", ".sz", ".bj", ".us", ".hk")) else cl
        nl = str(x.get("name") or "").strip().lower()
        g_info = global_meta.get(code)
        if g_info is not None:
            g_idx, g_exact, g_ex = g_info
            hk_exact = (
                x.get("kind") == "港股"
                and kl.isdigit()
                and 4 <= len(kl) <= 5
                and base.isdigit()
                and base.lstrip("0") == kl.lstrip("0")
            )
            is_exact = (
                g_exact
                or base == kl
                or cl == kl
                or (bool(g_ex) and g_ex == kl)
                or nl == kl
                or hk_exact
            )
            is_pref = (
                base.startswith(kl)
                or cl.startswith(kl)
                or (bool(g_ex) and g_ex.startswith(kl))
                or nl.startswith(kl)
            )
            tier = 0 if is_exact else (1 if is_pref else 2)
            return (tier, 1, g_idx, code)

        is_exact = (base == kl or cl == kl or nl == kl)
        is_pref = (cl.startswith(kl) or nl.startswith(kl))
        tier = 0 if is_exact else (1 if is_pref else 2)
        return (tier, 0, len(x.get("name") or ""), code)

    stocks.sort(key=_wl_rank)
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
