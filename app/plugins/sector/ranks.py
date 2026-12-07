# -*- coding: utf-8 -*-
"""sector 目录树、搜索、榜单与单板块序列查询实现。"""
from __future__ import annotations

from typing import Any, Dict, Optional

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")


def _node(m: Dict[str, Any], members: Dict[str, Optional[int]]) -> Dict[str, Any]:
    return {"code": m["code"], "name": m["name"], "level": m["level"], "l1": m.get("l1"),
            "level_num": m.get("level_num"), "exclude": bool(m.get("exclude")),
            "is_unmap": bool(m.get("is_unmap")), "n_members": members.get(m["code"])}


def build_tree(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    members = _store._pool_members(ctx, owner=owner)
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        l1 = [_node(m, members) for m in _store._fetch(
            conn, "SELECT * FROM sector_meta WHERE level='L1' ORDER BY ord", owner=owner)]
        l2 = [_node(m, members) for m in _store._fetch(
            conn, "SELECT * FROM sector_meta WHERE level='L2' ORDER BY ord", owner=owner)]
        l3 = [_node(m, members) for m in _store._fetch(
            conn, "SELECT * FROM sector_meta WHERE level='L3' ORDER BY ord", owner=owner)]
        cc = [_node(m, members) for m in _store._fetch(
            conn, "SELECT * FROM sector_meta WHERE level='CONCEPT' ORDER BY ord", owner=owner)]
        idx = [_node(m, members) for m in _store._fetch(
            conn, "SELECT * FROM sector_meta WHERE level='INDEX' ORDER BY ord", owner=owner)]
    tree = [dict(m1, children=[x for x in l2 if x["l1"] == m1["name"]]) for m1 in l1]
    return {"levels": list(_store.LEVELS), "l1": l1, "l2": l2, "l3": l3, "concept": cc, "index": idx,
            "tree": tree,
            "counts": {"L1": len(l1), "L2": len(l2), "L3": len(l3),
                       "CONCEPT": len(cc), "INDEX": len(idx)},
            "note": "行业互斥（Σ==大盘）；概念板块/指数非互斥（一股可属多板块/多指数）"}


def build_search(ctx: Any, q: str, limit: int, owner: Any = None) -> Dict[str, Any]:
    kw = (q or "").strip()
    if not kw:
        return {"q": kw, "n": 0, "items": []}
    cat = build_tree(ctx, owner=owner)
    pool = cat["l1"] + cat["l2"] + cat["l3"] + cat["concept"]
    k = kw.lower()
    hits = [x for x in pool if k in (x.get("name") or "").lower() or k in (x.get("code") or "").lower()]
    by_name: Dict[str, Dict[str, Any]] = {}
    for x in hits:
        name = x.get("name")
        if name not in by_name or (x.get("level_num") or 0) > (by_name[name].get("level_num") or 0):
            by_name[name] = x
    hits = list(by_name.values())

    def score(x: Dict[str, Any]) -> tuple:
        name = (x.get("name") or "").lower()
        return (0 if name == k else 1 if name.startswith(k) else 2,
                x.get("level_num") or 9, len(x.get("name") or ""))

    hits.sort(key=score)
    return {"q": kw, "n": len(hits), "items": hits[:limit]}


def build_rank_top(ctx: Any, date: Optional[str], level: str, n: int,
                   owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        rows = _store._fetch(conn, "SELECT code, name, share, rank FROM sector_daily WHERE date=? AND level=?",
                             (ds, level), owner=owner)
        meta = _store._meta_map(conn, level, owner=owner)
        pd = _store._prev_date(conn, ds, n, owner=owner)
        prev_weight = {r["code"]: r["share"] for r in _store._fetch(
            conn, "SELECT code, share FROM sector_daily WHERE date=? AND level=?", (pd, level), owner=owner
        )} if pd else {}
        pool = []
        for r in rows:
            if meta.get(r["code"], {}).get("exclude"):
                continue
            if r["share"] is None or r["code"] not in prev_weight:
                continue
            pool.append((r["code"], r["share"] - prev_weight[r["code"]], r["share"]))
        pool.sort(key=lambda x: -x[1])
        k = _store._top_k(len(pool))
        top_in = pool[:k]
        in_codes = {c for c, _, _ in top_in}
        top_out = [x for x in pool[-k:][::-1] if x[0] not in in_codes]
        prev_top = _store._top_set(conn, pd, level, n, owner=owner) if pd else set()
        cur_top = {c for c, _, _ in top_in}
        total = _store._fetch(conn, "SELECT total FROM daily_total WHERE date=?", (ds,), owner=owner)
        return {
            "date": ds, "level": level, "n": n, "prev_date": pd,
            "total": _store._amv_int(total[0]["total"]) if total else None,
            "top_in": [_store._build_row(conn, ds, level, c, n_back=n, with_top=(level == "L2"), owner=owner)
                       for c, _, _ in top_in],
            "top_out": [_store._build_row(conn, ds, level, c, n_back=n, with_top=(level == "L2"), owner=owner)
                        for c, _, _ in top_out],
            "new": sorted(cur_top - prev_top),
            "exit": sorted(prev_top - cur_top),
        }


def build_trend(ctx: Any, code: str, days: int, owner: Any = None) -> Dict[str, Any]:
    level = "L1" if code.startswith("SW:") else "L2"
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        rows = _store._fetch(conn, "SELECT date, amv, share, rank, name FROM sector_daily "
                                   "WHERE level=? AND code=? ORDER BY date DESC LIMIT ?",
                             (level, code, days), owner=owner)
        rows.reverse()
        if not rows:
            return {"error": "not found", "code": code}
        amv_yuan = [r["amv"] / 1e8 for r in rows]
        ma = []
        for i in range(len(amv_yuan)):
            seg = amv_yuan[max(0, i - _store.MA_N + 1):i + 1]
            ma.append(sum(seg) / len(seg))
        last = _store._sector_row(conn, rows[-1]["date"], level, code, owner=owner) or {}
        return {"code": code, "level": level, "name": last.get("name") or rows[-1].get("name"),
                "ma_n": _store.MA_N, "dates": [r["date"] for r in rows],
                "amv": [_store._amv_int(v * 1e8) for v in amv_yuan],
                "ma": [_store._amv_int(v * 1e8) for v in ma],
                "weight": [_store._weight_int(r["share"]) for r in rows],
                "rank": [r["rank"] for r in rows]}


def build_board_top(ctx: Any, sector: str, date: Optional[str], top_n: int,
                    owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        cur = _store._top_of_sector(conn, ds, sector, top_n, owner=owner)
        pd = _store._prev_date(conn, ds, 1, owner=owner)
        prev_rank = {r["stock_code"]: r["rank"] for r in _store._fetch(
            conn, "SELECT stock_code, rank FROM stock_top WHERE date=? AND sector_code=?",
            (pd, sector), owner=owner)} if pd else {}
        items = []
        for t in cur:
            pr = prev_rank.get(t["code"])
            items.append({"code": t["code"], "name": t["name"], "amt": t["amt"],
                          "contrib": t["contrib"], "rank": t["rank"], "rank_prev": pr,
                          "rank_delta": (pr - t["rank"]) if pr is not None else None})
        meta = _store._fetch(conn, "SELECT name FROM sector_meta WHERE level='L2' AND code=?",
                             (sector,), owner=owner)
        return {"date": ds, "sector": sector,
                "sector_name": meta[0]["name"] if meta else None,
                "top": top_n, "prev_date": pd, "items": items}


def build_leaders(ctx: Any, code: str, days: int, top_n: int, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, None, owner=owner)
        if not ds:
            return {"code": code, "dates": [], "rows": []}
        dates = list(reversed(_store._window_dates(conn, ds, days, owner=owner)))
        rows_by_date = {d: [] for d in dates}
        for r in _store._fetch(
            conn,
            "SELECT date, stock_code, stock_name, amt, contrib, rank FROM stock_top "
            "WHERE sector_code=? AND date>=? AND date<=? ORDER BY date, rank",
            (code, dates[0], dates[-1]), owner=owner,
        ):
            if r["date"] in rows_by_date and len(rows_by_date[r["date"]]) < top_n:
                rows_by_date[r["date"]].append(r)
    return {"code": code, "dates": dates, "top_n": top_n,
            "rows": [{"date": d, "rows": rows_by_date[d]} for d in dates]}


def build_manifest(ctx: Any, owner: Any = None) -> Dict[str, Any]:
    with _store._db_conn(ctx, _store.AMV_DB, owner=owner) as conn:
        ds = _store._resolve_date(conn, None, owner=owner)
        dates = list(reversed(_store._window_dates(conn, ds, 250, owner=owner))) if ds else []
        counts = {}
        for lv in _store.LEVELS:
            r = _store._fetch(conn, "SELECT COUNT(*) AS n FROM sector_meta WHERE level=?", (lv,), owner=owner)
            counts[lv] = r[0]["n"] if r else 0
        total = _store._amv_int(_store._fetch(
            conn, "SELECT total FROM daily_total WHERE date=?", (ds,), owner=owner
        )[0]["total"]) if ds else None
    return {"dates": dates, "n_days": len(dates), "latest": ds, "total": total,
            "counts": counts, "coverage": {"days": len(dates), "levels": list(_store.LEVELS)}}
