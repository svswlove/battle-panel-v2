# -*- coding: utf-8 -*-
"""sector 资金流向、双轨多空、结构标签与贡献分解实现。"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_members = load_sibling_module(__file__, __package__ or "", "sector", "members")
_live_pct = load_sibling_module(__file__, __package__ or "", "sector", "live_pct")

_STRUCT_CACHE: Dict[tuple, Dict[str, Any]] = {}
_BULL_MEM: Dict[tuple, Dict[str, bool]] = {}


def _board_flow(conn: Any, ds: str, period: int, level: Optional[str],
                allowed: Optional[Iterable[str]], owner: Any = None) -> Dict[str, Any]:
    dates = _store._window_dates(conn, ds, period + 1, owner=owner)
    if not dates:
        return {"flow_calc": {}, "flow_main": {}, "real_pct": {}, "amv_pct": {},
                "diverge": {}, "from_date": None}
    lo = min(dates)
    flow_lo = dates[-2] if len(dates) > 1 else ds
    allow = None if allowed is None else set(allowed)

    flow_calc: Dict[str, Optional[float]] = {}
    flow_main: Dict[str, Optional[float]] = {}
    for r in _store._fetch(
        conn,
        "SELECT board_code, SUM(flow_calc) AS fc, SUM(flow_main) AS fm FROM board_flow "
        "WHERE date>=? AND date<=? GROUP BY board_code",
        (flow_lo, ds), owner=owner,
    ):
        code = r["board_code"]
        if allow is not None and code not in allow:
            continue
        fc, fm = r["fc"], r["fm"]
        flow_calc[code] = None if fc is None else round(fc / 1e8, 2)
        flow_main[code] = None if fm is None else round(fm, 1)

    close_lo = {r["board_code"]: r["close"] for r in _store._fetch(
        conn, "SELECT board_code, close FROM board_flow WHERE date=?", (lo,), owner=owner)}
    close_ds = {r["board_code"]: r["close"] for r in _store._fetch(
        conn, "SELECT board_code, close FROM board_flow WHERE date=?", (ds,), owner=owner)}
    amv_ds = {r["code"]: r["amv"] for r in _store._fetch(
        conn, "SELECT code, amv FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""),
        (ds, level) if level else (ds,), owner=owner)}
    amv_lo = {r["code"]: r["amv"] for r in _store._fetch(
        conn, "SELECT code, amv FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""),
        (lo, level) if level else (lo,), owner=owner)}

    if allow is None:
        real_pct = {c: _store._pct(close_ds.get(c), close_lo.get(c)) for c in close_ds}
        amv_pct = {c: _store._pct(a, amv_lo.get(c)) for c, a in amv_ds.items()}
    else:
        real_pct = {c: _store._pct(close_ds.get(c), close_lo.get(c)) for c in allow if c in close_ds}
        amv_pct = {c: _store._pct(amv_ds[c], amv_lo.get(c)) for c in allow if c in amv_ds}
    real_pct = {k: v for k, v in real_pct.items() if v is not None}
    amv_pct = {k: v for k, v in amv_pct.items() if v is not None}

    diverge: Dict[str, float] = {}
    for c in set(amv_pct) | set(real_pct):
        a, r = amv_pct.get(c), real_pct.get(c)
        if a is not None and r is not None:
            diverge[c] = round(a - r, 2)

    return {"flow_calc": flow_calc, "flow_main": flow_main,
            "real_pct": real_pct, "amv_pct": amv_pct, "diverge": diverge,
            "from_date": lo}


def _struct_tags(ctx: Any, ds: str, level: Optional[str], codes: Iterable[str],
                 period: int = 1, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    codes = set(codes)
    if not codes:
        return {}
    lib = ctx.lib(_store.STRUCT_LIB)
    cache = _store._owner_attr(owner, "_STRUCT_CACHE", _STRUCT_CACHE)
    lock = _store._cache_lock(owner)
    cmax = int(_store._owner_attr(owner, "_CACHE_MAX", 64))
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        sim_scope = _store._sim_scope(ctx, "daily")
        ck = ("struct", ds, level, period, len(codes), _store._db_stamp(conn, owner=owner))
        if sim_scope:
            ck = (*ck, sim_scope)
        with lock:
            hit = cache.get(ck)
        if hit is not None:
            return hit
        dates = _store._window_dates(conn, ds, period + 1, owner=owner)
        if not dates or len(dates) < 2:
            with lock:
                cache[ck] = {}
            return {}
        d1, d0 = dates[0], dates[-1]
        if d1 != ds:
            with lock:
                cache[ck] = {}
            return {}
        amv0 = {r["code"]: r["amv"] for r in _store._fetch(
            conn, "SELECT code, amv FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""),
            (d0, level) if level else (d0,), owner=owner)}
        amv1 = {r["code"]: r["amv"] for r in _store._fetch(
            conn, "SELECT code, amv FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""),
            (d1, level) if level else (d1,), owner=owner)}
        close0 = {r["board_code"]: r["close"] for r in _store._fetch(
            conn, "SELECT board_code, close FROM board_flow WHERE date=?", (d0,), owner=owner)}
        close1 = {r["board_code"]: r["close"] for r in _store._fetch(
            conn, "SELECT board_code, close FROM board_flow WHERE date=?", (d1,), owner=owner)}

    out: Dict[str, Dict[str, Any]] = {}
    for code in codes:
        a0, a1 = amv0.get(code), amv1.get(code)
        c0, c1 = close0.get(code), close1.get(code)
        amv_pct = ((a1 / a0 - 1) * 100) if (a0 and a1 and a0 > 0) else None
        px_pct = ((c1 / c0 - 1) * 100) if (c0 and c1 and c0 > 0) else None
        if amv_pct is None and px_pct is None:
            continue
        try:
            out[code] = lib.compute_row(amv_pct, px_pct)
        except Exception:  # noqa: BLE001
            continue
    with lock:
        if len(cache) >= cmax:
            cache.clear()
        cache[ck] = out
    return out


def _dual_bull(ctx: Any, ds: str, level: Optional[str], cur: Iterable[str],
               owner: Any = None) -> Dict[str, bool]:
    lib = ctx.lib(_store.REGIME_LIB)
    codes = set(cur)
    if not codes:
        return {}
    cache = _store._owner_attr(owner, "_BULL_MEM", _BULL_MEM)
    lock = _store._cache_lock(owner)
    cmax = int(_store._owner_attr(owner, "_CACHE_MAX", 64))
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        stamp = _store._db_stamp(conn, owner=owner)
        sim_scope = _store._sim_scope(ctx, "daily")
        bck = ("bull", ds, level or "", stamp)
        if sim_scope:
            bck = (*bck, sim_scope)
        with lock:
            cached = cache.get(bck)
        if cached is not None:
            return {c: cached[c] for c in codes if c in cached}
        dts = _store._window_dates(conn, ds, _store.DUAL_WIN, owner=owner)
        if not dts:
            return {}
        lo = min(dts)
        sql = "SELECT code, date, amv FROM sector_daily WHERE date>=? AND date<=?"
        params: tuple = (lo, ds)
        if level:
            sql += " AND +level=?"
            params = (lo, ds, level)
        rows = _store._fetch(conn, sql + " ORDER BY date", params, owner=owner)
    by_code: Dict[str, tuple] = {}
    for r in rows:
        if r["amv"] is None:
            continue
        entry = by_code.setdefault(r["code"], ([], []))
        entry[0].append(r["date"])
        entry[1].append(float(r["amv"]))
    full_out: Dict[str, bool] = {}
    for code, (dates, values) in by_code.items():
        if not values:
            continue
        try:
            st = lib.compute_regime(dates, values)["state"][-1]
        except Exception:  # noqa: BLE001
            st = None
        if st is None:
            k = min(len(values), _store.MA_N)
            full_out[code] = bool(values[-1] >= sum(values[-k:]) / k)
        else:
            full_out[code] = (st == "多")
    with lock:
        if len(cache) >= cmax:
            cache.clear()
        cache[bck] = full_out
    return {c: full_out[c] for c in codes if c in full_out}


def _contrib_struct(conn: Any, codes: List[str], d0: str, d1: str) -> Dict[str, Any]:
    if not codes:
        return {}
    try:
        m0, m1 = {}, {}
        for d, s, v in conn.execute(
            "SELECT date, stock, amv FROM stock_amv WHERE date IN (?,?) AND stock IN (%s)"
            % ",".join("?" * len(codes)), tuple([d0, d1] + list(codes))
        ):
            (m0 if d == d0 else m1)[s] = v
        common = [s for s in codes if s in m0 and s in m1]
        if not common:
            return {}
        deltas = [(m1[s] - m0[s]) for s in common]
        pos = sum(1 for x in deltas if x > 0)
        absum = sum(abs(x) for x in deltas)
        out: Dict[str, Any] = {"n_calc": len(common), "breadth": round(pos / len(common) * 100, 1)}
        if absum > 0:
            ws = [abs(x) / absum for x in deltas]
            hhi = sum(w * w for w in ws)
            out["eff_n"] = round(1 / hhi, 1) if hhi else None
            out["top1"] = round(max(abs(x) for x in deltas) / absum * 100, 1)
        return out
    except Exception:  # noqa: BLE001
        return {}


def _contrib_top(ctx: Any, conn: Any, code: str, ds: str, d0: str,
                 top_n: int = 5, owner: Any = None) -> List[Dict[str, Any]]:
    try:
        t1_row = conn.execute("SELECT total FROM daily_total WHERE date=?", (ds,)).fetchone()
        if not t1_row or not t1_row[0]:
            return []
        t1 = float(t1_row[0])
        rows = conn.execute(
            "SELECT a.stock, a.amv AS v1, b.amv AS v0 FROM stock_amv a "
            "JOIN stock_amv b ON b.stock=a.stock AND b.date=? "
            "WHERE a.date=? AND a.amv IS NOT NULL AND b.amv IS NOT NULL", (d0, ds)
        ).fetchall()
        mem = set(_members._member_codes(ctx, "L3", code, owner=owner)) or set(
            _members._member_codes(ctx, "L2", code, owner=owner)
        )
        cand = [(r[0], r[1] - r[2], r[1], r[2]) for r in rows if r[0] in mem and (r[1] - r[2]) != 0]
        cand.sort(key=lambda x: -x[1])
        cand = cand[:top_n]
        if not cand:
            return []
        names = _members._stock_names(ctx, ds, owner=owner)
        closes = _members._kline_closes(ctx, ds, d0, [c[0] for c in cand], owner=owner)
        st_tags = _members._stock_struct(ctx, conn, [c[0] for c in cand], d0, ds, ds, owner=owner)
        out = []
        for sc, dv, v1, v0 in cand:
            cl = closes.get(sc) or {}
            c1, c0 = cl.get(ds.replace("-", "")), cl.get(d0.replace("-", ""))
            px_pct = round((c1 / c0 - 1) * 100, 2) if (c1 and c0 and c0 > 0) else None
            amv_pct = round((v1 / v0 - 1) * 100, 2) if v0 else None
            st = st_tags.get(sc) or {}
            out.append({"code": sc, "name": names.get(sc) or sc,
                        "delta_pp": round(dv / t1 * 1000.0, 4),
                        "px_pct": px_pct, "amv_pct": amv_pct,
                        "driver": st.get("tag"), "dir": st.get("dir")})
        return out
    except Exception:  # noqa: BLE001
        return []


def build_contrib(ctx: Any, code: str, date: Optional[str], period: int,
                  owner: Any = None) -> Dict[str, Any]:
    lib = ctx.lib(_store.CONTRIB_LIB)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            return {"ok": False, "reason": "no data"}
        latest_ds = ds if date is None else _store._resolve_date(conn, None, owner=owner)
        is_latest = (date is None) or (ds == latest_ds)
        dates = _store._window_dates(conn, ds, period + 1, owner=owner)
        if len(dates) < 2:
            return {"ok": False, "reason": "交易日不足"}
        d1, d0 = dates[0], dates[-1]
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level=? AND code=?",
                             (lv, code), owner=owner)
        name = meta[0]["name"] if meta else None
    codes = _members._member_codes(ctx, lv, code, owner=owner)
    if not codes:
        return {"ok": False, "reason": "无成分股"}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        try:
            r = lib.board_parts(conn, codes, d0, d1)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": "%s: %s" % (type(exc).__name__, exc)}
    if not r:
        return {"ok": False, "reason": "缺基准（daily_total 缺日）"}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        struct = _contrib_struct(conn, codes, d0, d1)
        top = _contrib_top(ctx, conn, code, d1, d0, owner=owner)
        bf_map = {x["date"]: x["close"] for x in _store._fetch(
            conn, "SELECT date, close FROM board_flow WHERE board_code=? AND date IN (?,?)",
            (code, d0, d1), owner=owner)}
        amv_pct = ((r["amv1"] / r["amv0"] - 1) * 100) if (r.get("amv0") and r["amv1"]) else None
        c0, c1 = bf_map.get(d0), bf_map.get(d1)
        px_pct = ((c1 / c0 - 1) * 100) if (c0 and c1) else None
        try:
            cmp_tag = ctx.lib(_store.STRUCT_LIB).compute_row(amv_pct, px_pct)
        except Exception:  # noqa: BLE001
            cmp_tag = None
    px_live_meta: Optional[Dict[str, Any]] = None
    px_live_phase: Optional[str] = None
    if is_latest and period == 1:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(
            ctx, d1, extra_codes=[code], owner=owner,
        )
        if live_meta:
            q_idx = live_meta.get("quote_index") or {}
            any_live = False
            if code in board_pct:
                px_pct = board_pct[code]
                try:
                    cmp_tag = ctx.lib(_store.STRUCT_LIB).compute_row(amv_pct, px_pct)
                except Exception:  # noqa: BLE001
                    pass
                any_live = True
            for item in top:
                spct = _live_pct.quote_pct(lookup_quote(q_idx, item.get("code")))
                if spct is not None:
                    item["px_pct"] = round(spct, 2)
                    any_live = True
            if any_live:
                px_live_meta = live_meta
                px_live_phase = phase
    res: Dict[str, Any] = {
        "ok": True, "code": code, "level": lv, "d0": d0, "d1": d1, "period": period,
        "name": name, "n": r["n"], "n_bj": r["n_bj"],
        "amv0": r["amv0"], "amv1": r["amv1"], "all_pct": r["all_pct"],
        "amv_pct": round(amv_pct, 2) if amv_pct is not None else None,
        "px_pct": round(px_pct, 2) if px_pct is not None else None,
        "cmp": cmp_tag, "struct": struct, "top": top,
        "parts": {k: round(r[k], 4) for k in
                  ("px", "sh", "act", "new", "susp", "den", "total", "cover")},
    }
    if px_live_meta is not None:
        res["px_pct_live"] = True
        res["px_pct_date"] = px_live_meta["date"]
        res["live_phase"] = px_live_phase
    return res
