# -*- coding: utf-8 -*-
"""sector 目录树、搜索、榜单与单板块序列查询实现。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")


def _node(m: Dict[str, Any], members: Dict[str, Optional[int]]) -> Dict[str, Any]:
    return {"code": m["code"], "name": m["name"], "level": m["level"], "l1": m.get("l1"),
            "level_num": m.get("level_num"), "exclude": bool(m.get("exclude")),
            "is_unmap": bool(m.get("is_unmap")), "n_members": members.get(m["code"])}


def build_tree(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    members, by_lv = _store._pool_members(ctx, owner=owner), {lv: [] for lv in _store.LEVELS}
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        for m in _store._fetch(conn, "SELECT * FROM sector_meta ORDER BY ord", owner=owner):
            if m.get("level") in by_lv:
                by_lv[m["level"]].append(_node(m, members))
    l1, l2, l3, cc, idx = (by_lv[lv] for lv in _store.LEVELS)
    return {"levels": list(_store.LEVELS), "l1": l1, "l2": l2, "l3": l3, "concept": cc, "index": idx,
            "tree": [{**m1, "children": [x for x in l2 if x["l1"] == m1["name"]]} for m1 in l1],
            "counts": {lv: len(by_lv[lv]) for lv in _store.LEVELS},
            "note": "行业互斥（Σ==大盘）；概念板块/指数非互斥（一股可属多板块/多指数）"}


def build_search(ctx: Any, q: str, limit: int, owner: Any = None) -> Dict[str, Any]:
    kw = (q or "").strip()
    if not kw:
        return {"q": kw, "n": 0, "items": []}
    cat, k, by_name = build_tree(ctx, owner=owner), kw.lower(), {}
    for x in cat["l1"] + cat["l2"] + cat["l3"] + cat["concept"]:
        if k in (x.get("name") or "").lower() or k in (x.get("code") or "").lower():
            name = x.get("name")
            if name not in by_name or (x.get("level_num") or 0) > (by_name[name].get("level_num") or 0):
                by_name[name] = x
    hits = sorted(by_name.values(), key=lambda x: (
        0 if (nm := (x.get("name") or "").lower()) == k else 1 if nm.startswith(k) else 2,
        x.get("level_num") or 9, len(nm)))
    return {"q": kw, "n": len(hits), "items": hits[:limit]}


def build_rank_top(ctx: Any, date: Optional[str], level: str, n: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if not (ds := _store._resolve_date(conn, date, owner=owner)):
            return {"error": "no data"}
        pool, pd = _store._rank_delta_pool(conn, ds, level, n, owner=owner)
        k = _store._top_k(len(pool))
        top_in = pool[:k]
        cur_top = {c for c, _, _ in top_in}
        top_out = [x for x in pool[-k:][::-1] if x[0] not in cur_top]
        prev_top = _store._top_set(conn, pd, level, n, owner=owner) if pd else set()
        total = _store._fetch(conn, "SELECT total FROM daily_total WHERE date=?", (ds,), owner=owner)
        rf = lambda c: _store._build_row(conn, ds, level, c, n_back=n, with_top=(level == "L2"), owner=owner)  # noqa: E731
        return {"date": ds, "level": level, "n": n, "prev_date": pd,
                "total": _store._amv_int(total[0]["total"]) if total else None,
                "top_in": [rf(c) for c, _, _ in top_in], "top_out": [rf(c) for c, _, _ in top_out],
                "new": sorted(cur_top - prev_top), "exit": sorted(prev_top - cur_top)}


def build_trend(ctx: Any, code: str, days: int, owner: Any = None) -> Dict[str, Any]:
    level = "L1" if code.startswith("SW:") else "L2"
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        rows = list(reversed(_store._fetch(conn, "SELECT date, amv, share, rank, name FROM sector_daily "
                                           "WHERE level=? AND code=? ORDER BY date DESC LIMIT ?", (level, code, days), owner=owner)))
        if not rows:
            return {"error": "not found", "code": code}
        amv_y = [r["amv"] / 1e8 for r in rows]
        last = _store._sector_row(conn, rows[-1]["date"], level, code, owner=owner) or {}
    return {"code": code, "level": level, "name": last.get("name") or rows[-1].get("name"),
            "ma_n": _store.MA_N, "dates": [r["date"] for r in rows],
            "amv": [_store._amv_int(v * 1e8) for v in amv_y],
            "ma": [_store._amv_int(v * 1e8) for v in _store._rolling_ma(amv_y, _store.MA_N)],
            "weight": [_store._weight_int(r["share"]) for r in rows], "rank": [r["rank"] for r in rows]}


def build_board_top(ctx: Any, sector: str, date: Optional[str], top_n: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if not (ds := _store._resolve_date(conn, date, owner=owner)):
            return {"error": "no data"}
        cur, pd = _store._top_of_sector(conn, ds, sector, top_n, owner=owner), _store._prev_date(conn, ds, 1, owner=owner)
        prev_r = {r["stock_code"]: r["rank"] for r in _store._fetch(
            conn, "SELECT stock_code, rank FROM stock_top WHERE date=? AND sector_code=?", (pd, sector), owner=owner)} if pd else {}
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level='L2' AND code=?", (sector,), owner=owner)
    items = [{**t, "rank_prev": prev_r.get(t["code"]), "rank_delta": (prev_r[t["code"]] - t["rank"]) if t["code"] in prev_r else None} for t in cur]
    return {"date": ds, "sector": sector, "sector_name": meta[0]["name"] if meta else None, "top": top_n, "prev_date": pd, "items": items}


def build_leaders(ctx: Any, code: str, days: int, top_n: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        if not (ds := _store._resolve_date(conn, None, owner=owner)):
            return {"code": code, "dates": [], "rows": []}
        dates = list(reversed(_store._window_dates(conn, ds, days, owner=owner)))
        by_date: Dict[str, List[Dict[str, Any]]] = {d: [] for d in dates}
        for r in _store._fetch(conn, "SELECT date, stock_code, stock_name, amt, contrib, rank FROM stock_top "
                               "WHERE sector_code=? AND date>=? AND date<=? ORDER BY date, rank", (code, dates[0], dates[-1]), owner=owner):
            if r["date"] in by_date and len(by_date[r["date"]]) < top_n:
                by_date[r["date"]].append(r)
    return {"code": code, "dates": dates, "top_n": top_n, "rows": [{"date": d, "rows": by_date[d]} for d in dates]}


def build_manifest(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, None, owner=owner)
        dates = list(reversed(_store._window_dates(conn, ds, 250, owner=owner))) if ds else []
        raw_c = {r["level"]: r["n"] for r in _store._fetch(conn, "SELECT level, COUNT(*) AS n FROM sector_meta GROUP BY level", owner=owner)}
        total = _store._amv_int(_store._fetch(conn, "SELECT total FROM daily_total WHERE date=?", (ds,), owner=owner)[0]["total"]) if ds else None
    return {"dates": dates, "n_days": len(dates), "latest": ds, "total": total,
            "counts": {lv: raw_c.get(lv, 0) for lv in _store.LEVELS},
            "coverage": {"days": len(dates), "levels": list(_store.LEVELS)}}
