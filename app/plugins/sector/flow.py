# -*- coding: utf-8 -*-
"""sector 资金流向、双轨多空、结构标签与贡献分解实现。"""
from __future__ import annotations

import contextlib
from typing import Any, Dict, Iterable, List, Optional

from app.shared.live_overlay import lookup_quote
from app.shared.plugin_kit import load_sibling_module

_store, _members, _live_pct = (load_sibling_module(__file__, __package__ or "", "sector", n) for n in ("store", "members", "live_pct"))
_STRUCT_CACHE: Dict[tuple, Dict[str, Any]] = {}
_BULL_MEM: Dict[tuple, Dict[str, bool]] = {}


def _pair_maps(conn: Any, d0: str, d1: str, level: Optional[str], owner: Any = None) -> tuple:
    q = "SELECT code, amv FROM sector_daily WHERE date=?" + (" AND level=?" if level else "")
    p = lambda d: (d, level) if level else (d,)  # noqa: E731
    return (
        {r["code"]: r["amv"] for r in _store._fetch(conn, q, p(d0), owner=owner)},
        {r["code"]: r["amv"] for r in _store._fetch(conn, q, p(d1), owner=owner)},
        {r["board_code"]: r["close"] for r in _store._fetch(conn, "SELECT board_code, close FROM board_flow WHERE date=?", (d0,), owner=owner)},
        {r["board_code"]: r["close"] for r in _store._fetch(conn, "SELECT board_code, close FROM board_flow WHERE date=?", (d1,), owner=owner)},
    )


def _board_flow(conn: Any, ds: str, period: int, level: Optional[str],
                allowed: Optional[Iterable[str]], owner: Any = None) -> Dict[str, Any]:
    dates = _store._window_dates(conn, ds, period + 1, owner=owner)
    if not dates:
        return {"flow_calc": {}, "flow_main": {}, "real_pct": {}, "amv_pct": {}, "diverge": {}, "from_date": None}
    lo, flow_lo, allow = min(dates), (dates[-2] if len(dates) > 1 else ds), (None if allowed is None else set(allowed))
    flow_calc: Dict[str, Optional[float]] = {}
    flow_main: Dict[str, Optional[float]] = {}
    for r in _store._fetch(conn, "SELECT board_code, SUM(flow_calc) AS fc, SUM(flow_main) AS fm "
                           "FROM board_flow WHERE date>=? AND date<=? GROUP BY board_code", (flow_lo, ds), owner=owner):
        if allow is None or r["board_code"] in allow:
            flow_calc[r["board_code"]] = None if r["fc"] is None else round(r["fc"] / 1e8, 2)
            flow_main[r["board_code"]] = None if r["fm"] is None else round(r["fm"], 1)
    amv_lo, amv_ds, close_lo, close_ds = _pair_maps(conn, lo, ds, level, owner=owner)
    real_pct = {c: v for c in (close_ds if allow is None else allow & close_ds.keys())
                if (v := _store._pct(close_ds.get(c), close_lo.get(c))) is not None}
    amv_pct = {c: v for c in (amv_ds if allow is None else allow & amv_ds.keys())
               if (v := _store._pct(amv_ds.get(c), amv_lo.get(c))) is not None}
    diverge = {c: round(amv_pct[c] - real_pct[c], 2) for c in amv_pct.keys() & real_pct.keys()}
    return {"flow_calc": flow_calc, "flow_main": flow_main, "real_pct": real_pct, "amv_pct": amv_pct, "diverge": diverge, "from_date": lo}


def _struct_tags(ctx: Any, ds: str, level: Optional[str], codes: Iterable[str], period: int = 1, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    codes = set(codes)
    if not codes:
        return {}
    lib, cache = ctx.lib(_store.STRUCT_LIB), _store._owner_attr(owner, "_STRUCT_CACHE", _STRUCT_CACHE)
    lock, cmax = _store._cache_lock(owner), int(_store._owner_attr(owner, "_CACHE_MAX", 64))
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ck = _store._cache_key(ctx, ("struct", ds, level, period, len(codes), _store._db_stamp(conn, owner=owner)))
        if (hit := _store._cache_get(cache, ck, lock)) is not None:
            return hit
        dates = _store._window_dates(conn, ds, period + 1, owner=owner)
        if len(dates) < 2 or dates[0] != ds:
            _store._cache_put(cache, ck, {}, lock, cmax)
            return {}
        amv0, amv1, close0, close1 = _pair_maps(conn, dates[-1], dates[0], level, owner=owner)
    out: Dict[str, Dict[str, Any]] = {}
    for c in codes:
        a0, a1, c0, c1 = amv0.get(c), amv1.get(c), close0.get(c), close1.get(c)
        ap = ((a1 / a0 - 1) * 100) if (a0 and a1 and a0 > 0) else None
        pp = ((c1 / c0 - 1) * 100) if (c0 and c1 and c0 > 0) else None
        if ap is not None or pp is not None:
            with contextlib.suppress(Exception):
                out[c] = lib.compute_row(ap, pp)
    _store._cache_put(cache, ck, out, lock, cmax)
    return out


def _dual_bull(ctx: Any, ds: str, level: Optional[str], cur: Iterable[str], owner: Any = None) -> Dict[str, bool]:
    lib, codes = ctx.lib(_store.REGIME_LIB), set(cur)
    if not codes:
        return {}
    cache, lock, cmax = _store._owner_attr(owner, "_BULL_MEM", _BULL_MEM), _store._cache_lock(owner), int(_store._owner_attr(owner, "_CACHE_MAX", 64))
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        bck = _store._cache_key(ctx, ("bull", ds, level or "", _store._db_stamp(conn, owner=owner)))
        if (cached := _store._cache_get(cache, bck, lock)) is not None:
            return {c: cached[c] for c in codes if c in cached}
        if not (dts := _store._window_dates(conn, ds, _store.DUAL_WIN, owner=owner)):
            return {}
        sql = "SELECT code, date, amv FROM sector_daily WHERE date>=? AND date<=?" + (" AND +level=?" if level else "") + " ORDER BY date"
        rows = _store._fetch(conn, sql, (min(dts), ds, level) if level else (min(dts), ds), owner=owner)
    by_code: Dict[str, tuple] = {}
    for r in rows:
        if r["amv"] is not None:
            ent = by_code.setdefault(r["code"], ([], []))
            ent[0].append(r["date"])
            ent[1].append(float(r["amv"]))
    full_out: Dict[str, bool] = {}
    for code, (dates, values) in by_code.items():
        if not values:
            continue
        st = None
        with contextlib.suppress(Exception):
            st = lib.compute_regime(dates, values)["state"][-1]
        k = min(len(values), _store.MA_N)
        full_out[code] = (st == "多") if st is not None else bool(values[-1] >= sum(values[-k:]) / k)
    _store._cache_put(cache, bck, full_out, lock, cmax)
    return {c: full_out[c] for c in codes if c in full_out}


def _contrib_struct(conn: Any, codes: List[str], d0: str, d1: str) -> Dict[str, Any]:
    if not codes:
        return {}
    try:
        m0, m1 = {}, {}
        for d, s, v in conn.execute(f"SELECT date, stock, amv FROM stock_amv WHERE date IN (?,?) AND stock IN ({','.join('?' * len(codes))})", (d0, d1, *codes)):
            (m0 if d == d0 else m1)[s] = v
        deltas = [m1[s] - m0[s] for s in codes if s in m0 and s in m1]
        if not deltas:
            return {}
        absum = sum(abs(x) for x in deltas)
        out: Dict[str, Any] = {"n_calc": len(deltas), "breadth": round(sum(x > 0 for x in deltas) / len(deltas) * 100, 1)}
        if absum > 0:
            hhi = sum((abs(x) / absum) ** 2 for x in deltas)
            out.update(eff_n=round(1 / hhi, 1) if hhi else None, top1=round(max(abs(x) for x in deltas) / absum * 100, 1))
        return out
    except Exception:  # noqa: BLE001
        return {}


def _contrib_top(ctx: Any, conn: Any, code: str, ds: str, d0: str, top_n: int = 5, owner: Any = None) -> List[Dict[str, Any]]:
    try:
        t1_row = conn.execute("SELECT total FROM daily_total WHERE date=?", (ds,)).fetchone()
        if not t1_row or not t1_row[0]:
            return []
        t1 = float(t1_row[0])
        rows = conn.execute("SELECT a.stock, a.amv, b.amv FROM stock_amv a JOIN stock_amv b ON b.stock=a.stock AND b.date=? "
                            "WHERE a.date=? AND a.amv IS NOT NULL AND b.amv IS NOT NULL", (d0, ds)).fetchall()
        mem = set(_members._member_codes(ctx, "L3", code, owner=owner)) or set(_members._member_codes(ctx, "L2", code, owner=owner))
        cand = sorted([(r[0], r[1] - r[2], r[1], r[2]) for r in rows if r[0] in mem and r[1] != r[2]], key=lambda x: -x[1])[:top_n]
        if not cand:
            return []
        c_codes, d1_k, d0_k = [c[0] for c in cand], ds.replace("-", ""), d0.replace("-", "")
        names, closes = _members._stock_names(ctx, ds, owner=owner), _members._kline_closes(ctx, ds, d0, c_codes, owner=owner)
        st_tags = _members._stock_struct(ctx, conn, c_codes, d0, ds, ds, owner=owner)
        return [{"code": sc, "name": names.get(sc) or sc, "delta_pp": round(dv / t1 * 1000.0, 4),
                 "px_pct": _store._pct((closes.get(sc) or {}).get(d1_k), (closes.get(sc) or {}).get(d0_k)),
                 "amv_pct": _store._pct(v1, v0),
                 "driver": (st_tags.get(sc) or {}).get("tag"), "dir": (st_tags.get(sc) or {}).get("dir")} for sc, dv, v1, v0 in cand]
    except Exception:  # noqa: BLE001
        return []


def build_contrib(ctx: Any, code: str, date: Optional[str], period: int, owner: Any = None) -> Dict[str, Any]:
    lib = ctx.lib(_store.CONTRIB_LIB)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        lv, code = _store._resolve_level(conn, code, None, owner=owner)
        ds, is_latest = _store._resolve_date_latest(conn, date, owner=owner)
        if not ds:
            return {"ok": False, "reason": "no data"}
        dates = _store._window_dates(conn, ds, period + 1, owner=owner)
        if len(dates) < 2:
            return {"ok": False, "reason": "交易日不足"}
        d1, d0 = dates[0], dates[-1]
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level=? AND code=?", (lv, code), owner=owner)
        name = meta[0]["name"] if meta else None
    if not (codes := _members._member_codes(ctx, lv, code, owner=owner)):
        return {"ok": False, "reason": "无成分股"}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        try:
            r = lib.board_parts(conn, codes, d0, d1)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "reason": f"{type(exc).__name__}: {exc}"}
        if not r:
            return {"ok": False, "reason": "缺基准（daily_total 缺日）"}
        struct, top = _contrib_struct(conn, codes, d0, d1), _contrib_top(ctx, conn, code, d1, d0, owner=owner)
        bf_map = {x["date"]: x["close"] for x in _store._fetch(conn, "SELECT date, close FROM board_flow WHERE board_code=? AND date IN (?,?)", (code, d0, d1), owner=owner)}
    amv_pct = ((r["amv1"] / r["amv0"] - 1) * 100) if (r.get("amv0") and r["amv1"]) else None
    c0, c1 = bf_map.get(d0), bf_map.get(d1)
    px_pct = ((c1 / c0 - 1) * 100) if (c0 and c1) else None
    cmp_tag = None
    with contextlib.suppress(Exception):
        cmp_tag = ctx.lib(_store.STRUCT_LIB).compute_row(amv_pct, px_pct)
    px_live_meta, px_live_phase = None, None
    if is_latest and period == 1:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(ctx, d1, extra_codes=[code], owner=owner)
        if live_meta:
            q_idx, any_live = live_meta.get("quote_index") or {}, False
            if code in board_pct:
                px_pct, any_live = board_pct[code], True
                with contextlib.suppress(Exception):
                    cmp_tag = ctx.lib(_store.STRUCT_LIB).compute_row(amv_pct, px_pct)
            for item in top:
                if (spct := _live_pct.quote_pct(lookup_quote(q_idx, item.get("code")))) is not None:
                    item["px_pct"], any_live = round(spct, 2), True
            if any_live:
                px_live_meta, px_live_phase = live_meta, phase
    res: Dict[str, Any] = {
        "ok": True, "code": code, "level": lv, "d0": d0, "d1": d1, "period": period, "name": name,
        "n": r["n"], "n_bj": r["n_bj"], "amv0": r["amv0"], "amv1": r["amv1"], "all_pct": r["all_pct"],
        "amv_pct": round(amv_pct, 2) if amv_pct is not None else None,
        "px_pct": round(px_pct, 2) if px_pct is not None else None, "cmp": cmp_tag, "struct": struct, "top": top,
        "parts": {k: round(r[k], 4) for k in ("px", "sh", "act", "new", "susp", "den", "total", "cover")},
    }
    return {**res, "px_pct_live": True, "px_pct_date": px_live_meta["date"], "live_phase": px_live_phase} if px_live_meta else res
