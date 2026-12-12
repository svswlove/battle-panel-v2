# -*- coding: utf-8 -*-
"""sector 成分股与评分轨迹实现：members / score_trail 及个股多空/结构标签。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_live_pct = load_sibling_module(__file__, __package__ or "", "sector", "live_pct")

_SCORES_CACHE: Dict[tuple, Dict[str, Dict[str, Any]]] = {}
_SEC_RANK_CACHE: Dict[tuple, Dict[str, Dict[str, Any]]] = {}


def _member_codes(ctx: Any, level: str, code: str, owner: Any = None) -> List[str]:
    table, col = {
        "L2": ("board_member", "board_code"),
        "L3": ("board_member", "board_code"),
        "CONCEPT": ("concept_member", "concept_code"),
        "INDEX": ("broad_index_member", "index_code"),
    }.get(level, (None, None))
    if not table:
        return []
    try:
        with _store._db_conn(ctx, _store.POOL_DB, owner=owner) as conn:
            return [r["stock"] for r in _store._fetch(
                conn, "SELECT stock FROM %s WHERE %s=?" % (table, col), (code,), owner=owner,
            )]
    except Exception:  # noqa: BLE001
        return []


def _stock_names(ctx: Any, ds: str, owner: Any = None) -> Dict[str, str]:
    out: Dict[str, str] = {}
    getter = getattr(ctx, "json_read", None)
    if callable(getter):
        try:
            payload = getter(_store.NAMES_JSON)
            names = payload.get("names") if isinstance(payload, dict) else None
            if isinstance(names, dict):
                out.update({str(k): str(v) for k, v in names.items() if v})
        except Exception:  # noqa: BLE001
            pass
    try:
        with _store._db_conn(ctx, "track_pool.db", owner=owner) as conn:
            for r in _store._fetch(conn, "SELECT ts_code, name FROM pool", owner=owner):
                out.setdefault(r["ts_code"], r["name"])
                out.setdefault(str(r["ts_code"]).split(".")[0], r["name"])
    except Exception:  # noqa: BLE001
        pass
    try:
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            for r in _store._fetch(
                conn, "SELECT stock_code, stock_name FROM stock_top WHERE date=?", (ds,), owner=owner,
            ):
                out.setdefault(r["stock_code"], r["stock_name"])
    except Exception:  # noqa: BLE001
        pass
    return out


def _signal_map(ctx: Any, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    try:
        with _store._db_conn(ctx, _store.SIG_DB, owner=owner) as conn:
            rows = _store._fetch(
                conn, "SELECT stock, daily_date, daily_sigs, weekly_date, weekly_sigs FROM stock_signal",
                owner=owner,
            )
    except Exception:  # noqa: BLE001
        return out
    for r in rows:
        daily = [s for s in str(r.get("daily_sigs") or "").split(",") if s]
        weekly = [s for s in str(r.get("weekly_sigs") or "").split(",") if s]
        if not daily and not weekly:
            continue
        dates = [str(d) for d in (r.get("daily_date"), r.get("weekly_date")) if d]
        out[str(r["stock"]).split(".")[0]] = {
            "sigs": daily + weekly,
            "date": max(dates) if dates else None,
        }
    return out


def _guess_ts_code(code: str) -> str:
    c = str(code)
    if c[:3] == "920" or c[:1] in ("4", "8"):
        return c + ".BJ"
    if c[:1] in ("6", "5", "9"):
        return c + ".SH"
    return c + ".SZ"


def _kline_closes(ctx: Any, ds: str, base: str, codes: List[str],
                  owner: Any = None) -> Dict[str, Dict[str, float]]:
    try:
        with _store._db_conn(ctx, "track_pool.db", owner=owner) as conn:
            ts_map = {str(r["ts_code"]).split(".")[0]: r["ts_code"]
                      for r in _store._fetch(conn, "SELECT ts_code FROM pool", owner=owner)}
            want = [ts_map.get(c) or _guess_ts_code(c) for c in codes]
            rows = []
            for i in range(0, len(want), 400):
                chunk = want[i:i + 400]
                marks = ",".join("?" for _ in chunk)
                rows.extend(_store._fetch(
                    conn,
                    "SELECT ts_code, trade_date, close FROM kline WHERE ts_code IN (%s) "
                    "AND trade_date IN (?,?)" % marks,
                    tuple(chunk) + (ds.replace("-", ""), base.replace("-", "")),
                    owner=owner,
                ))
    except Exception:  # noqa: BLE001
        return {}
    out: Dict[str, Dict[str, float]] = {}
    for r in rows:
        if r.get("close") is None:
            continue
        key = str(r["ts_code"]).split(".")[0]
        out.setdefault(key, {})[str(r["trade_date"])] = float(r["close"])
    return out


def _stock_bull_map(ctx: Any, ds: str, codes: List[str],
                    owner: Any = None) -> Dict[str, Optional[str]]:
    if not codes:
        return {}
    lib = ctx.lib(_store.REGIME_LIB)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        window = list(reversed(_store._window_dates(conn, ds, _store.STOCK_STATE_WIN, owner=owner)))
        if not window:
            return {}
        series: Dict[str, List[float]] = {}
        for i in range(0, len(codes), 400):
            chunk = codes[i:i + 400]
            marks = ",".join("?" for _ in chunk)
            for r in _store._fetch(
                conn,
                "SELECT date, stock, amv FROM stock_amv WHERE stock IN (%s) "
                "AND date>=? AND date<=? ORDER BY date" % marks,
                tuple(chunk) + (window[0], ds),
                owner=owner,
            ):
                if r["amv"] is None:
                    continue
                series.setdefault(str(r["stock"]), []).append(float(r["amv"]))
    out: Dict[str, Optional[str]] = {}
    for code in codes:
        vals = series.get(code) or []
        if len(vals) < 12:
            out[code] = None
            continue
        try:
            out[code] = lib.stock_state(vals)
        except Exception:  # noqa: BLE001
            out[code] = None
    return out


def _scores_lib(ctx: Any, owner: Any = None) -> Optional[Any]:
    fn = getattr(owner, "_scores_lib", None) if owner is not None else None
    if callable(fn):
        return fn(ctx)
    return None


def _members_key(codes: List[str]) -> tuple:
    return (tuple(sorted(codes))[:3], len(codes))


def _stock_score_map(ctx: Any, conn: Any, ds: str, owner: Any = None) -> Dict[str, Dict[str, float]]:
    lib = _scores_lib(ctx, owner=owner)
    if lib is None:
        return {}
    days = [r["date"] for r in _store._fetch(
        conn, "SELECT date FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT 21",
        (ds,), owner=owner,
    )]
    if not days:
        return {}
    need = [days[0]] + [days[n] for n, _w in lib.SCORE_W if n < len(days)]
    ph_need = ",".join("?" * len(need))
    amv_by_date: Dict[str, Dict[str, Any]] = {d: {} for d in need}
    for r in _store._fetch(conn, "SELECT date, stock, amv FROM stock_amv WHERE date IN (%s)" % ph_need,
                          need, owner=owner):
        amv_by_date.setdefault(r["date"], {})[r["stock"]] = r["amv"]
    totals = {r["date"]: r["total"] for r in _store._fetch(
        conn, "SELECT date, total FROM daily_total WHERE date IN (%s)" % ph_need, need, owner=owner)}
    return lib.score_map(days, amv_by_date, totals)


def _sec_rank_trail(ctx: Any, conn: Any, ds: str, codes: List[str], period: int,
                    owner: Any = None) -> Dict[str, Dict[str, Any]]:
    lib = _scores_lib(ctx, owner=owner)
    if lib is None:
        return {}
    cache = _store._owner_attr(owner, "_SEC_RANK_CACHE", _SEC_RANK_CACHE)
    lock = _store._cache_lock(owner)
    sim_scope = _store._sim_scope(ctx, "daily")
    ck = (_members_key(codes), ds, period)
    if sim_scope:
        ck = (*ck, sim_scope)
    with lock:
        hit = cache.get(ck)
    if hit is not None:
        return hit
    need_days = _store.SCORE_TRAIL_DAYS + period
    dates = [r["date"] for r in _store._fetch(
        conn, "SELECT date FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?",
        (ds, need_days), owner=owner,
    )]
    if len(dates) < period + 1:
        with lock:
            cache[ck] = {}
        return {}
    ph = ",".join("?" * len(dates))
    amv: Dict[str, Dict[str, float]] = {}
    for r in _store._fetch(conn, "SELECT date, stock, amv FROM stock_amv WHERE date IN (%s)" % ph,
                          dates, owner=owner):
        amv.setdefault(r["date"], {})[r["stock"]] = r["amv"] or 0.0
    totals = {r["date"]: r["total"] for r in _store._fetch(
        conn, "SELECT date, total FROM daily_total WHERE date IN (%s)" % ph, dates, owner=owner)}
    out = lib.rank_trail(dates, amv, totals, list(codes), period, _store.SCORE_TRAIL_DAYS)
    with lock:
        if len(cache) > 32:
            cache.clear()
        cache[ck] = out
    return out


def _stock_struct(ctx: Any, conn: Any, codes: List[str], d0: str, d1: str,
                  ds: str, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    if not codes:
        return {}
    lib = ctx.lib(_store.STRUCT_LIB)
    out: Dict[str, Dict[str, Any]] = {}
    try:
        closes = _kline_closes(ctx, ds, d0, list(codes), owner=owner)
        rows = conn.execute(
            "SELECT a.stock AS s, a.amv AS v1, b.amv AS v0 "
            "FROM stock_amv a JOIN stock_amv b ON b.stock=a.stock AND b.date=? "
            "WHERE a.date=? AND a.amv IS NOT NULL AND b.amv IS NOT NULL",
            (d0, ds),
        ).fetchall()
        want = set(codes)
        for s, v1, v0 in rows:
            if s not in want:
                continue
            amv_pct = ((v1 / v0 - 1) * 100) if (v0 and v0 > 0) else None
            cl = closes.get(s) or {}
            c1 = cl.get(ds.replace("-", ""))
            c0 = cl.get(d0.replace("-", ""))
            px_pct = ((c1 / c0 - 1) * 100) if (c0 and c1 and c0 > 0) else None
            if amv_pct is None and px_pct is None:
                continue
            out[s] = lib.compute_row(amv_pct, px_pct)
    except Exception:  # noqa: BLE001
        return {}
    return out


def _build_members_full(ctx: Any, code: str, date: Optional[str], period: int,
                        limit: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            raise HTTPException(status_code=404, detail="no data")
        latest_ds = ds if date is None else _store._resolve_date(conn, None, owner=owner)
        is_latest = (date is None) or (ds == latest_ds)
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level=? AND code=?",
                             (lv, code), owner=owner)
        sector_name = meta[0]["name"] if meta else None
        totals = {r["date"]: r["total"] for r in _store._fetch(
            conn, "SELECT date, total FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?",
            (ds, period + 1), owner=owner,
        )}
        total = totals.get(ds)
        dates = sorted(totals)
        base = dates[0] if dates else ds
        flow_lo = dates[1] if len(dates) > 1 else ds
        base_total = totals.get(base)
        flow: Dict[str, Optional[float]] = {}
        try:
            for r in _store._fetch(
                conn,
                "SELECT stock_code, SUM(main_flow) AS v FROM stock_flow "
                "WHERE date>=? AND date<=? GROUP BY stock_code",
                (flow_lo, ds), owner=owner,
            ):
                flow[r["stock_code"]] = None if r["v"] is None else round(r["v"], 1)
        except Exception:  # noqa: BLE001
            flow = {}
    codes = _member_codes(ctx, lv, code, owner=owner)
    if not codes and not str(code).endswith(".TI"):
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            lv2, code2 = _store._resolve_level(conn, str(code) + ".TI", None, owner=owner)
        if code2 != code:
            retry = _member_codes(ctx, lv2, code2, owner=owner)
            if retry:
                codes, lv = retry, lv2
    if not codes:
        raise HTTPException(status_code=404, detail="no members for %s at %s" % (code, ds))
    names = _stock_names(ctx, ds, owner=owner)
    closes = _kline_closes(ctx, ds, base, codes, owner=owner)
    sigs = _signal_map(ctx, owner=owner)
    series: Dict[str, Dict[str, float]] = {}
    for i in range(0, len(codes), 400):
        chunk = codes[i:i + 400]
        marks = ",".join("?" for _ in chunk)
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            for r in _store._fetch(
                conn,
                "SELECT date, stock, amv FROM stock_amv WHERE stock IN (%s) AND date>=? AND date<=?" % marks,
                tuple(chunk) + (base, ds), owner=owner,
            ):
                if r["amv"] is None:
                    continue
                series.setdefault(r["stock"], {})[r["date"]] = r["amv"]
    rows = []
    for stock in codes:
        per_day = series.get(stock) or {}
        value = per_day.get(ds)
        prev = per_day.get(base)
        cl = closes.get(stock, {})
        real_pct = _store._pct(cl.get(ds.replace("-", "")), cl.get(base.replace("-", "")))
        amv_pct = _store._pct(value, prev)
        window = [per_day[d] for d in dates if per_day.get(d) is not None]
        amv_avg = sum(window) / len(window) if window else None
        cur_share = (value / total) if (value is not None and total) else None
        base_share = (prev / base_total) if (prev is not None and base_total) else None
        contrib = _store._weight_int(cur_share)
        base_contrib = _store._weight_int(base_share)
        sig = sigs.get(stock) or {}
        rows.append({
            "stock_code": stock, "stock_name": names.get(stock) or stock, "amv": value,
            "amt": _store._amv_int(value), "amt_avg": _store._amv_int(amv_avg),
            "contrib": contrib,
            "d_contrib": (contrib - base_contrib) if (contrib is not None and base_contrib is not None) else None,
            "amv_pct": amv_pct, "real_pct": real_pct,
            "diverge": round(amv_pct - real_pct, 2) if amv_pct is not None and real_pct is not None else None,
            "main_flow": flow.get(stock), "sigs": sig.get("sigs") or [], "sigs_date": sig.get("date"),
        })
    rows.sort(key=lambda r: (-(r["amv"] or 0), r["stock_code"]))
    n_total = len(rows)
    for i, row in enumerate(rows, 1):
        row["rank"] = i
    shown = rows[:limit] if (limit and limit > 0) else (rows[:60] if lv == "INDEX" else rows)
    bulls = _stock_bull_map(ctx, ds, [r["stock_code"] for r in shown], owner=owner)
    stk_st: Dict[str, Dict[str, Any]] = {}
    if base and ds:
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            stk_st = _stock_struct(ctx, conn, [r["stock_code"] for r in shown], base, ds, ds, owner=owner)
    for r in shown:
        r["st"] = stk_st.get(r["stock_code"])
    notice = None
    smap: Dict[str, Dict[str, Any]] = {}
    strail: Dict[str, Dict[str, Any]] = {}
    if _scores_lib(ctx, owner=owner) is not None:
        with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
            smap = _stock_score_map(ctx, conn, ds, owner=owner)
            strail = _sec_rank_trail(ctx, conn, ds, [r["stock_code"] for r in rows], period, owner=owner)
    else:
        notice = "panel_scores 口径库不可用，score/mkt_rank/sec_rank/trail 已置空"
    for row in shown:
        row["bull"] = bulls.get(row["stock_code"])
        sc = smap.get(row["stock_code"]) or {}
        st = strail.get(row["stock_code"]) or {}
        row["score"] = sc.get("score")
        row["mkt_rank"] = sc.get("mkt_rank")
        row["sec_rank"] = st.get("sec_rank")
        row["trail"] = st.get("trail") or []
        row["sec_total"] = len(codes)
    ml_mod = getattr(owner, "_mainline", None)
    sec_ml = ml_mod.enrich_members(ctx, code, shown) if ml_mod is not None else None
    out = {"code": code, "level": lv, "date": ds, "base_date": base, "period": period,
           "sector_name": sector_name, "n": len(shown), "n_total": n_total,
           "source": "full", "full": True, "rows": shown}
    if is_latest and period == 1 and shown:
        q_idx, phase, live_meta = _live_pct.get_stock_live_quotes(ctx, ds)
        if q_idx and live_meta:
            overlaid = False
            for row in shown:
                qrec = lookup_quote(q_idx, row.get("stock_code"))
                spct = _live_pct.quote_pct(qrec)
                if spct is not None:
                    rp = round(spct, 2)
                    row["real_pct"] = rp
                    amv_p = row.get("amv_pct")
                    row["diverge"] = round(amv_p - rp, 2) if amv_p is not None else None
                    if "px_pct" in row:
                        row["px_pct"] = rp
                    if "close" in row and isinstance(qrec, dict):
                        px_v = as_float(qrec.get("price"))
                        if px_v is not None and px_v > 0:
                            row["close"] = round(px_v, 2)
                    overlaid = True
            if overlaid:
                out["real_pct_live"] = True
                out["real_pct_date"] = live_meta["date"]
                out["real_pct_asof"] = live_meta["asof"]
                out["live_phase"] = phase
    if sec_ml is not None:
        out["sector_mainline"] = sec_ml
    if notice:
        out["notice"] = notice
    return out


def build_score_trail(ctx: Any, code: str, period: int, days: int, owner: Any = None) -> Dict[str, Any]:
    lib = _scores_lib(ctx, owner=owner)
    if lib is None:
        return {"ok": False, "reason": "panel_scores 口径库不可用", "code": code, "period": period}
    cache = _store._owner_attr(owner, "_SCORES_CACHE", _SCORES_CACHE)
    lock = _store._cache_lock(owner)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        ds = _store._resolve_date(conn, None, owner=owner)
        if not ds:
            return {"ok": False, "reason": "no data", "code": code, "period": period}
        names = _stock_names(ctx, ds, owner=owner)
        dates_desc = [r["date"] for r in _store._fetch(
            conn, "SELECT date FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?",
            (ds, days), owner=owner,
        )]
        score_maps: Dict[str, Dict[str, Dict[str, Any]]] = {}
        sim_scope = _store._sim_scope(ctx, "daily")
        for d in dates_desc:
            ck = (d,) if not sim_scope else (d, sim_scope)
            with lock:
                sm = cache.get(ck)
            if sm is None:
                sm = _stock_score_map(ctx, conn, d, owner=owner)
                with lock:
                    if len(cache) > 40:
                        cache.clear()
                    cache[ck] = sm
            score_maps[d] = sm
    codes = _member_codes(ctx, lv, code, owner=owner)
    if not codes:
        return {"ok": False, "reason": "无成分股", "code": code, "period": period}
    trail = lib.score_trail(list(reversed(dates_desc)), score_maps, codes)
    rows = [{"code": c, "name": names.get(c) or c,
             "score": (score_maps.get(ds) or {}).get(c, {}).get("score"),
             "mkt_rank": (score_maps.get(ds) or {}).get(c, {}).get("mkt_rank"),
             "trail": trail.get(c) or []} for c in codes]
    return {"date": ds, "sector": code, "period": period, "days": days, "rows": rows}


def build_members(ctx: Any, code: str, date: Optional[str], limit: int,
                  full: bool = False, period: int = 1, owner: Any = None) -> Dict[str, Any]:
    if full:
        return _build_members_full(ctx, code, date, period, limit, owner=owner)
    limit = limit if limit and limit > 0 else 200
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            raise HTTPException(status_code=404, detail="no data")
        rows = _store._fetch(
            conn,
            "SELECT date, sector_code, stock_code, stock_name, amt, contrib, rank "
            "FROM stock_top WHERE sector_code=? AND date=? ORDER BY rank LIMIT ?",
            (code, ds, limit), owner=owner,
        )
    if not rows:
        raise HTTPException(status_code=404, detail="no members for %s at %s" % (code, ds))
    return {"code": code, "date": ds, "n": len(rows), "source": "stock_top",
            "full": False, "note": "stock_top TOP-N 子集；full=1 走全量现算", "rows": rows}
