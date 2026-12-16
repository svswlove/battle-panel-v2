# -*- coding: utf-8 -*-
"""sector 成分股与评分轨迹实现：members / score_trail 及个股多空/结构标签。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float

_store, _live_pct = (load_sibling_module(__file__, __package__ or "", "sector", n) for n in ("store", "live_pct"))
_SCORES_CACHE: Dict[tuple, Dict[str, Dict[str, Any]]] = {}
_SEC_RANK_CACHE: Dict[tuple, Dict[str, Dict[str, Any]]] = {}
_MEMBER_TBL = {"L2": ("board_member", "board_code"), "L3": ("board_member", "board_code"),
               "CONCEPT": ("concept_member", "concept_code"), "INDEX": ("broad_index_member", "index_code")}


def _member_codes(ctx: Any, level: str, code: str, owner: Any = None) -> List[str]:
    if not (tbl := _MEMBER_TBL.get(level)):
        return []
    try:
        with _store._db_conn(ctx, _store.POOL_DB, owner=owner) as conn:
            return [r["stock"] for r in _store._fetch(conn, f"SELECT stock FROM {tbl[0]} WHERE {tbl[1]}=?", (code,), owner=owner)]
    except Exception:  # noqa: BLE001
        return []


def _stock_names(ctx: Any, ds: str, owner: Any = None) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if callable(getter := getattr(ctx, "json_read", None)):
        with contextlib.suppress(Exception):
            if isinstance((payload := getter(_store.NAMES_JSON)), dict) and isinstance(payload.get("names"), dict):
                out.update({str(k): str(v) for k, v in payload["names"].items() if v})
    with contextlib.suppress(Exception):
        with _store._db_conn(ctx, "track_pool.db", owner=owner) as conn:
            for r in _store._fetch(conn, "SELECT ts_code, name FROM pool", owner=owner):
                out.setdefault(r["ts_code"], r["name"])
                out.setdefault(str(r["ts_code"]).split(".")[0], r["name"])
    with contextlib.suppress(Exception):
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            for r in _store._fetch(conn, "SELECT stock_code, stock_name FROM stock_top WHERE date=?", (ds,), owner=owner):
                out.setdefault(r["stock_code"], r["stock_name"])
    return out


def _signal_map(ctx: Any, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    with contextlib.suppress(Exception):
        with _store._db_conn(ctx, _store.SIG_DB, owner=owner) as conn:
            for r in _store._fetch(conn, "SELECT stock, daily_date, daily_sigs, weekly_date, weekly_sigs FROM stock_signal", owner=owner):
                if (sigs := [s for k in ("daily_sigs", "weekly_sigs") for s in str(r.get(k) or "").split(",") if s]):
                    dates = [str(d) for d in (r.get("daily_date"), r.get("weekly_date")) if d]
                    out[str(r["stock"]).split(".")[0]] = {"sigs": sigs, "date": max(dates) if dates else None}
    return out


def _guess_ts_code(code: str) -> str:
    c = str(code)
    return c + (".BJ" if (c[:3] == "920" or c[:1] in ("4", "8")) else ".SH" if c[:1] in ("6", "5", "9") else ".SZ")


def _kline_closes(ctx: Any, ds: str, base: str, codes: List[str], owner: Any = None) -> Dict[str, Dict[str, float]]:
    out: Dict[str, Dict[str, float]] = {}
    with contextlib.suppress(Exception):
        with _store._db_conn(ctx, "track_pool.db", owner=owner) as conn:
            ts_map = {str(r["ts_code"]).split(".")[0]: r["ts_code"] for r in _store._fetch(conn, "SELECT ts_code FROM pool", owner=owner)}
            rows = _store._chunked_fetch(conn, "SELECT ts_code, trade_date, close FROM kline WHERE ts_code IN (%s) AND trade_date IN (?,?)",
                                         [ts_map.get(c) or _guess_ts_code(c) for c in codes], (ds.replace("-", ""), base.replace("-", "")), owner=owner)
        for r in rows:
            if r.get("close") is not None:
                out.setdefault(str(r["ts_code"]).split(".")[0], {})[str(r["trade_date"])] = float(r["close"])
    return out


def _stock_bull_map(ctx: Any, ds: str, codes: List[str], owner: Any = None) -> Dict[str, Optional[str]]:
    if not codes:
        return {}
    lib = ctx.lib(_store.REGIME_LIB)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if not (window := list(reversed(_store._window_dates(conn, ds, _store.STOCK_STATE_WIN, owner=owner)))):
            return {}
        series: Dict[str, List[float]] = {}
        for r in _store._chunked_fetch(conn, "SELECT date, stock, amv FROM stock_amv WHERE stock IN (%s) AND date>=? AND date<=? ORDER BY date",
                                       codes, (window[0], ds), owner=owner):
            if r["amv"] is not None:
                series.setdefault(str(r["stock"]), []).append(float(r["amv"]))
    out: Dict[str, Optional[str]] = {}
    for code in codes:
        vals = series.get(code) or []
        try:
            out[code] = lib.stock_state(vals) if len(vals) >= 12 else None
        except Exception:  # noqa: BLE001
            out[code] = None
    return out


def _scores_lib(ctx: Any, owner: Any = None) -> Optional[Any]:
    fn = getattr(owner, "_scores_lib", None) if owner is not None else None
    return fn(ctx) if callable(fn) else None


def _members_key(codes: List[str]) -> tuple:
    return (tuple(sorted(codes))[:3], len(codes))


def _load_amv_totals(conn: Any, dates: List[str], owner: Any = None, zero_fill: bool = False) -> tuple:
    ph = ",".join("?" * len(dates))
    amv: Dict[str, Dict[str, Any]] = {} if zero_fill else {d: {} for d in dates}
    for r in _store._fetch(conn, f"SELECT date, stock, amv FROM stock_amv WHERE date IN ({ph})", dates, owner=owner):
        amv.setdefault(r["date"], {})[r["stock"]] = (r["amv"] or 0.0) if zero_fill else r["amv"]
    totals = {r["date"]: r["total"] for r in _store._fetch(conn, f"SELECT date, total FROM daily_total WHERE date IN ({ph})", dates, owner=owner)}
    return amv, totals


def _stock_score_map(ctx: Any, conn: Any, ds: str, owner: Any = None) -> Dict[str, Dict[str, float]]:
    if (lib := _scores_lib(ctx, owner=owner)) is None or not (days := _store._window_dates(conn, ds, 21, owner=owner)):
        return {}
    need = [days[0]] + [days[n] for n, _w in lib.SCORE_W if n < len(days)]
    amv_by_date, totals = _load_amv_totals(conn, need, owner=owner)
    return lib.score_map(days, amv_by_date, totals)


def _sec_rank_trail(ctx: Any, conn: Any, ds: str, codes: List[str], period: int, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    if (lib := _scores_lib(ctx, owner=owner)) is None:
        return {}
    cache, lock = _store._owner_attr(owner, "_SEC_RANK_CACHE", _SEC_RANK_CACHE), _store._cache_lock(owner)
    ck = _store._cache_key(ctx, (_members_key(codes), ds, period))
    if (hit := _store._cache_get(cache, ck, lock)) is not None:
        return hit
    dates = _store._window_dates(conn, ds, _store.SCORE_TRAIL_DAYS + period, owner=owner)
    if len(dates) < period + 1:
        _store._cache_put(cache, ck, {}, lock, 33)
        return {}
    amv, totals = _load_amv_totals(conn, dates, owner=owner, zero_fill=True)
    out = lib.rank_trail(dates, amv, totals, list(codes), period, _store.SCORE_TRAIL_DAYS)
    _store._cache_put(cache, ck, out, lock, 33)
    return out


def _stock_struct(ctx: Any, conn: Any, codes: List[str], d0: str, d1: str, ds: str, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    if not codes:
        return {}
    lib, out = ctx.lib(_store.STRUCT_LIB), {}
    with contextlib.suppress(Exception):
        closes, want, d1_k, d0_k = _kline_closes(ctx, ds, d0, list(codes), owner=owner), set(codes), ds.replace("-", ""), d0.replace("-", "")
        for s, v1, v0 in conn.execute("SELECT a.stock, a.amv, b.amv FROM stock_amv a JOIN stock_amv b ON b.stock=a.stock AND b.date=? "
                                      "WHERE a.date=? AND a.amv IS NOT NULL AND b.amv IS NOT NULL", (d0, ds)).fetchall():
            if s not in want:
                continue
            ap = ((v1 / v0 - 1) * 100) if (v0 and v0 > 0) else None
            c1, c0 = (closes.get(s) or {}).get(d1_k), (closes.get(s) or {}).get(d0_k)
            pp = ((c1 / c0 - 1) * 100) if (c0 and c1 and c0 > 0) else None
            if ap is not None or pp is not None:
                out[s] = lib.compute_row(ap, pp)
    return out


def _build_members_full(ctx: Any, code: str, date: Optional[str], period: int, limit: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        ds, is_latest = _store._resolve_date_latest(conn, date, owner=owner)
        if not ds:
            raise HTTPException(status_code=404, detail="no data")
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level=? AND code=?", (lv, code), owner=owner)
        sector_name = meta[0]["name"] if meta else None
        totals = {r["date"]: r["total"] for r in _store._fetch(conn, "SELECT date, total FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?", (ds, period + 1), owner=owner)}
        dates = sorted(totals)
        total, base, flow_lo = totals.get(ds), (dates[0] if dates else ds), (dates[1] if len(dates) > 1 else ds)
        base_total, flow = totals.get(base), {}
        with contextlib.suppress(Exception):
            for r in _store._fetch(conn, "SELECT stock_code, SUM(main_flow) AS v FROM stock_flow WHERE date>=? AND date<=? GROUP BY stock_code", (flow_lo, ds), owner=owner):
                flow[r["stock_code"]] = None if r["v"] is None else round(r["v"], 1)
    codes = _member_codes(ctx, lv, code, owner=owner)
    if not codes and not str(code).endswith(".TI"):
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            lv2, code2 = _store._resolve_level(conn, str(code) + ".TI", None, owner=owner)
        if code2 != code and (retry := _member_codes(ctx, lv2, code2, owner=owner)):
            codes, lv = retry, lv2
    if not codes:
        raise HTTPException(status_code=404, detail=f"no members for {code} at {ds}")
    names, closes, sigs = _stock_names(ctx, ds, owner=owner), _kline_closes(ctx, ds, base, codes, owner=owner), _signal_map(ctx, owner=owner)
    series: Dict[str, Dict[str, float]] = {}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        for r in _store._chunked_fetch(conn, "SELECT date, stock, amv FROM stock_amv WHERE stock IN (%s) AND date>=? AND date<=?", codes, (base, ds), owner=owner):
            if r["amv"] is not None:
                series.setdefault(r["stock"], {})[r["date"]] = r["amv"]
    d1_k, d0_k, rows = ds.replace("-", ""), base.replace("-", ""), []
    for stock in codes:
        pd, cl, sig = series.get(stock) or {}, closes.get(stock, {}), sigs.get(stock) or {}
        val, prev = pd.get(ds), pd.get(base)
        rp, ap = _store._pct(cl.get(d1_k), cl.get(d0_k)), _store._pct(val, prev)
        win = [pd[d] for d in dates if pd.get(d) is not None]
        contrib = _store._weight_int(val / total) if (val is not None and total) else None
        b_contrib = _store._weight_int(prev / base_total) if (prev is not None and base_total) else None
        rows.append({
            "stock_code": stock, "stock_name": names.get(stock) or stock, "amv": val,
            "amt": _store._amv_int(val), "amt_avg": _store._amv_int(sum(win) / len(win) if win else None),
            "contrib": contrib, "d_contrib": (contrib - b_contrib) if (contrib is not None and b_contrib is not None) else None,
            "amv_pct": ap, "real_pct": rp, "diverge": round(ap - rp, 2) if (ap is not None and rp is not None) else None,
            "main_flow": flow.get(stock), "sigs": sig.get("sigs") or [], "sigs_date": sig.get("date"),
        })
    rows.sort(key=lambda r: (-(r["amv"] or 0), r["stock_code"]))
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    shown = rows[:limit] if (limit and limit > 0) else (rows[:60] if lv == "INDEX" else rows)
    shown_codes = [r["stock_code"] for r in shown]
    bulls, has_scores = _stock_bull_map(ctx, ds, shown_codes, owner=owner), (_scores_lib(ctx, owner=owner) is not None)
    stk_st, smap, strail = {}, {}, {}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if base and ds:
            stk_st = _stock_struct(ctx, conn, shown_codes, base, ds, ds, owner=owner)
        if has_scores:
            smap, strail = _stock_score_map(ctx, conn, ds, owner=owner), _sec_rank_trail(ctx, conn, ds, [r["stock_code"] for r in rows], period, owner=owner)
    for row in shown:
        sc, st = smap.get(row["stock_code"]) or {}, strail.get(row["stock_code"]) or {}
        row.update(st=stk_st.get(row["stock_code"]), bull=bulls.get(row["stock_code"]),
                   score=sc.get("score"), mkt_rank=sc.get("mkt_rank"), sec_rank=st.get("sec_rank"), trail=st.get("trail") or [], sec_total=len(codes))
    ml_mod = getattr(owner, "_mainline", None)
    sec_ml = ml_mod.enrich_members(ctx, code, shown) if ml_mod is not None else None
    out: Dict[str, Any] = {"code": code, "level": lv, "date": ds, "base_date": base, "period": period,
                           "sector_name": sector_name, "n": len(shown), "n_total": len(rows), "source": "full", "full": True, "rows": shown}
    if is_latest and period == 1 and shown:
        q_idx, phase, live_meta = _live_pct.get_stock_live_quotes(ctx, ds)
        if q_idx and live_meta:
            overlaid = False
            for row in shown:
                qrec = lookup_quote(q_idx, row.get("stock_code"))
                if (spct := _live_pct.quote_pct(qrec)) is None:
                    continue
                rp = round(spct, 2)
                row["real_pct"], overlaid = rp, True
                row["diverge"] = round(row["amv_pct"] - rp, 2) if row.get("amv_pct") is not None else None
                if "px_pct" in row:
                    row["px_pct"] = rp
                if "close" in row and isinstance(qrec, dict) and (px_v := as_float(qrec.get("price"))) is not None and px_v > 0:
                    row["close"] = round(px_v, 2)
            if overlaid:
                out.update(real_pct_live=True, real_pct_date=live_meta["date"], real_pct_asof=live_meta["asof"], live_phase=phase)
    if sec_ml is not None:
        out["sector_mainline"] = sec_ml
    if not has_scores:
        out["notice"] = "panel_scores 口径库不可用，score/mkt_rank/sec_rank/trail 已置空"
    return out


def build_score_trail(ctx: Any, code: str, period: int, days: int, owner: Any = None) -> Dict[str, Any]:
    if (lib := _scores_lib(ctx, owner=owner)) is None:
        return {"ok": False, "reason": "panel_scores 口径库不可用", "code": code, "period": period}
    cache, lock = _store._owner_attr(owner, "_SCORES_CACHE", _SCORES_CACHE), _store._cache_lock(owner)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        if not (ds := _store._resolve_date(conn, None, owner=owner)):
            return {"ok": False, "reason": "no data", "code": code, "period": period}
        names, dates_desc, score_maps = _stock_names(ctx, ds, owner=owner), _store._window_dates(conn, ds, days, owner=owner), {}
        for d in dates_desc:
            ck = _store._cache_key(ctx, (d,))
            if (sm := _store._cache_get(cache, ck, lock)) is None:
                sm = _stock_score_map(ctx, conn, d, owner=owner)
                _store._cache_put(cache, ck, sm, lock, 41)
            score_maps[d] = sm
    if not (codes := _member_codes(ctx, lv, code, owner=owner)):
        return {"ok": False, "reason": "无成分股", "code": code, "period": period}
    trail, cur_sm = lib.score_trail(list(reversed(dates_desc)), score_maps, codes), score_maps.get(ds) or {}
    return {"date": ds, "sector": code, "period": period, "days": days,
            "rows": [{"code": c, "name": names.get(c) or c, "score": cur_sm.get(c, {}).get("score"),
                      "mkt_rank": cur_sm.get(c, {}).get("mkt_rank"), "trail": trail.get(c) or []} for c in codes]}


def build_members(ctx: Any, code: str, date: Optional[str], limit: int, full: bool = False, period: int = 1, owner: Any = None) -> Dict[str, Any]:
    if full:
        return _build_members_full(ctx, code, date, period, limit, owner=owner)
    limit = limit if limit and limit > 0 else 200
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if not (ds := _store._resolve_date(conn, date, owner=owner)):
            raise HTTPException(status_code=404, detail="no data")
        rows = _store._fetch(conn, "SELECT date, sector_code, stock_code, stock_name, amt, contrib, rank "
                             "FROM stock_top WHERE sector_code=? AND date=? ORDER BY rank LIMIT ?", (code, ds, limit), owner=owner)
    if not rows:
        raise HTTPException(status_code=404, detail=f"no members for {code} at {ds}")
    return {"code": code, "date": ds, "n": len(rows), "source": "stock_top",
            "full": False, "note": "stock_top TOP-N 子集；full=1 走全量现算", "rows": rows}
