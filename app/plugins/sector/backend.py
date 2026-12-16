# -*- coding: utf-8 -*-
"""sector 插件后端：板块树 / 某日板块榜 / 单板块 AMV 序列（只读，经 ctx.db_read 读库）。"""
from __future__ import annotations

import contextlib
import sys
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Query

from app.shared.plugin_kit import load_sibling_module

_store, _members, _flow, _ranks, _minute, _cards, _track, _root_routes, _mainline, _live_pct = (
    load_sibling_module(__file__, __package__ or "", "sector", n)
    for n in ("store", "members", "flow", "ranks", "minute", "cards", "track", "root_routes", "mainline", "live_pct")
)

IDX_CODES, IDX_CACHE_TTL, IDX_POSTCLOSE_TTL = _track.IDX_CODES, _track.IDX_CACHE_TTL, _track.IDX_POSTCLOSE_TTL
_IDX_LOCK, _IDX_CACHE = _track._IDX_LOCK, _track._IDX_CACHE
build_sector_card, build_sector_spark = _cards.build_sector_card, _cards.build_sector_spark
build_sector_intraday, build_backfill_status = _track.build_sector_intraday, _track.build_backfill_status

AMV_DB, POOL_DB, SIG_DB, MINUTE_DB = _store.AMV_DB, _store.POOL_DB, _store.SIG_DB, _store.MINUTE_DB
NAMES_JSON, SCORES_LIB, REGIME_LIB = _store.NAMES_JSON, _store.SCORES_LIB, _store.REGIME_LIB
CONTRIB_LIB, STRUCT_LIB = _store.CONTRIB_LIB, _store.STRUCT_LIB
SCORE_TRAIL_DAYS, DUAL_WIN, STOCK_STATE_WIN = _store.SCORE_TRAIL_DAYS, _store.DUAL_WIN, _store.STOCK_STATE_WIN
SCALE_S, SCALE_A, MA_N, DEFAULT_DAYS, MAX_DAYS = _store.SCALE_S, _store.SCALE_A, _store.MA_N, _store.DEFAULT_DAYS, _store.MAX_DAYS
LEVELS, PERIODS, TOP_PCT, TOP_MIN, TOP_MAX, TOP_N = _store.LEVELS, _store.PERIODS, _store.TOP_PCT, _store.TOP_MIN, _store.TOP_MAX, _store.TOP_N
ALL_A_GLB = "sh880008"
MINUTE_DISABLED_NOTICE = _minute.MINUTE_DISABLED_NOTICE

_CACHE_LOCK, _STAMP = _store._CACHE_LOCK, _store._STAMP
_SCORES_CACHE, _SEC_RANK_CACHE = _members._SCORES_CACHE, _members._SEC_RANK_CACHE
_RECENT_CACHE: Dict[tuple, Dict[str, Any]] = {}
_FLOW_CACHE: Dict[tuple, Dict[str, Any]] = {}
_STRUCT_CACHE, _BULL_MEM, _CACHE_MAX = _flow._STRUCT_CACHE, _flow._BULL_MEM, 64
_FLOW_DISK_NAME, _RECENT_DISK_NAME = _store._FLOW_DISK_NAME, _store._RECENT_DISK_NAME
_fetch, _db_conn, _flow_disk_key, _track_stale = _store._fetch_local, _store._db_conn_local, _store._flow_disk_key, _track._track_stale


def _owner() -> Any:
    return sys.modules[__name__]


def _bind(fn: Callable[..., Any]) -> Callable[..., Any]:
    return lambda *a, **k: fn(*a, owner=_owner(), **k)


_db_stamp, _window_dates = _bind(_store._db_stamp), _bind(_store._window_dates_local)
_board_flow, _struct_tags, _dual_bull = _bind(_flow._board_flow), _bind(_flow._struct_tags), _bind(_flow._dual_bull)
build_tree, build_search = _bind(_ranks.build_tree), _bind(_ranks.build_search)
build_members, build_score_trail = _bind(_members.build_members), _bind(_members.build_score_trail)
build_rank_top, build_trend = _bind(_ranks.build_rank_top), _bind(_ranks.build_trend)
build_board_top, build_leaders, build_manifest = _bind(_ranks.build_board_top), _bind(_ranks.build_leaders), _bind(_ranks.build_manifest)
build_contrib = _bind(_flow.build_contrib)
build_minute_rank, build_minute_series = _bind(_minute.build_minute_rank), _bind(_minute.build_minute_series)
build_minute_multi, build_minute_dates = _bind(_minute.build_minute_multi), _bind(_minute.build_minute_dates)
idx_series_map, fill_idx_chg, build_sector_track = _bind(_track.idx_series_map), _bind(_track.fill_idx_chg), _bind(_track.build_sector_track)


def _scores_lib(ctx: Any) -> Optional[Any]:
    if (box := getattr(ctx, "_panel_scores_lib", None)) is not None:
        return box[0]
    try:
        lib = ctx.lib(SCORES_LIB)
    except Exception:  # noqa: BLE001
        lib = None
    with contextlib.suppress(Exception):
        ctx._panel_scores_lib = (lib,)
    return lib


def _apply_all_real_pct(ctx: Any, conn: Any, fl: Dict[str, Any], ds: str, period: int, allow_live: bool = True) -> None:
    if "ALL" not in (fl.get("real_pct") or {}) or (q := getattr(ctx, "quotes", None)) is None:
        return
    dates = _window_dates(conn, ds, max(2, period + 1))
    if len(dates) < 2:
        return
    latest_ds = _store._resolve_date(conn, None, owner=_owner())
    v = _live_pct.live_all_a_pct(ctx, ds) if (allow_live and latest_ds == ds and period == 1) else None
    if v is None:
        try:
            bars = _live_pct.daily_bars_cached(ctx, q, ALL_A_GLB, 500)
        except Exception:  # noqa: BLE001
            return
        closes = {b.time.strftime("%Y%m%d"): float(b.close) for b in (bars or [])
                  if getattr(b, "time", None) is not None and getattr(b, "close", None) is not None}
        v = _store._pct(closes.get(str(ds).replace("-", "")), closes.get(str(dates[-1]).replace("-", "")))
    if v is None:
        return
    fl["real_pct"]["ALL"] = v
    if (a := (fl.get("amv_pct") or {}).get("ALL")) is not None:
        fl["diverge"]["ALL"] = round(a - v, 2)


def build_rank(ctx: Any, date: Optional[str], level: str, period: int) -> Dict[str, Any]:
    owner = _owner()
    with _db_conn(ctx, AMV_DB) as conn:
        ds, is_latest = _store._resolve_date_latest(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        rows = _fetch(conn, "SELECT code, name, amv, share, rank FROM sector_daily WHERE date=? AND level=? ORDER BY code", (ds, level))
        if not rows:
            return {"date": ds, "level": level, "period": period, "n": 0, "rows": []}
        meta = _store._meta_map(conn, level, owner=owner)
        fl = _board_flow(conn, ds, period, level, {r["code"] for r in rows})
        _apply_all_real_pct(ctx, conn, fl, ds, period)
    out = [{"code": r["code"], "name": r["name"], "l1": m.get("l1"),
            "amv": _store._amv_int(r["amv"]), "weight": _store._weight_int(r["share"]), "rank": r["rank"],
            "amv_pct": fl["amv_pct"].get(r["code"]), "real_pct": fl["real_pct"].get(r["code"]),
            "diverge": fl["diverge"].get(r["code"])}
           for r in rows if not (m := meta.get(r["code"], {})).get("exclude") and not m.get("is_unmap")]
    resp: Dict[str, Any] = {"date": ds, "level": level, "period": period, "n": len(out), "rows": out}
    if is_latest and period == 1 and out:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(ctx, ds, extra_codes=[r["code"] for r in out], owner=owner)
        if board_pct and live_meta:
            applied = False
            for row in out:
                if row["code"] in board_pct:
                    row["real_pct"], applied = board_pct[row["code"]], True
                    row["diverge"] = round(row["amv_pct"] - row["real_pct"], 2) if row.get("amv_pct") is not None else None
            if applied:
                resp.update(real_pct_live=True, real_pct_date=live_meta["date"], live_phase=phase)
    return resp


def build_series(ctx: Any, code: str, level: Optional[str], days: int, period: int) -> Dict[str, Any]:
    owner = _owner()
    with _db_conn(ctx, AMV_DB) as conn:
        lv, code = _store._resolve_level(conn, code, level, owner=owner)
        rows = list(reversed(_fetch(conn, "SELECT date, name, amv, share, rank FROM sector_daily "
                                    "WHERE level=? AND code=? ORDER BY date DESC LIMIT ?", (lv, code, days))))
        if not rows:
            return {"error": "not found", "code": code, "level": lv}
        amv = [r["amv"] / 1e8 for r in rows]
        ma, meta, ds = _store._rolling_ma(amv, MA_N), _store._meta_map(conn, lv, owner=owner).get(code, {}), rows[-1]["date"]
        fl = _board_flow(conn, ds, period, lv, {code})
        if code == "ALL":
            _apply_all_real_pct(ctx, conn, fl, ds, period)
    real_pct, amv_pct, diverge = fl["real_pct"].get(code), fl["amv_pct"].get(code), fl["diverge"].get(code)
    live_meta, phase, live_applied = None, "", False
    if period == 1:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(ctx, ds, extra_codes=[code], owner=owner)
        if board_pct and live_meta and code in board_pct:
            real_pct, live_applied = board_pct[code], True
            diverge = round(amv_pct - real_pct, 2) if amv_pct is not None else None
    out: Dict[str, Any] = {
        "code": code, "level": lv, "name": rows[-1]["name"] or meta.get("name"),
        "l1": meta.get("l1"), "ma_n": MA_N, "n_members": _store._pool_members(ctx, owner=owner).get(code),
        "dates": [r["date"] for r in rows], "amv": [_store._amv_int(v * 1e8) for v in amv],
        "ma": [_store._amv_int(v * 1e8) for v in ma], "weight": [_store._weight_int(r["share"]) for r in rows],
        "rank": [r["rank"] for r in rows], "real_pct": real_pct, "amv_pct": amv_pct, "diverge": diverge,
        "flow_calc": fl["flow_calc"].get(code), "flow_main": fl["flow_main"].get(code), "period": period,
        "unit": "flow_calc=亿元（涨跌成交额差·自算）｜flow_main=万元（主力动向·eltdx）",
    }
    if live_applied and live_meta:
        out.update(real_pct_live=True, real_pct_date=live_meta["date"], real_pct_asof=live_meta["asof"], live_phase=phase)
    return out


def build_board_flow(ctx: Any, date: Optional[str], period: int, level: Optional[str]) -> Dict[str, Any]:
    owner, postclose = _owner(), _store._is_postclose(ctx)
    with _db_conn(ctx, AMV_DB) as conn:
        ds, is_latest = _store._resolve_date_latest(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        stamp = _db_stamp(conn)
        ck = ("bf", ds, period, level, stamp)
        if (sc := _store._sim_scope(ctx, "daily")):
            ck = (*ck, sc)
        with _CACHE_LOCK:
            hit = _FLOW_CACHE.get(ck)
        if hit is not None:
            return _live_pct.overlay_board_flow(ctx, hit, ds, is_latest=is_latest, owner=owner)[0]
        dk = _flow_disk_key(period, level)
        if postclose and (stored := _store._disk_cache_get(ctx, _FLOW_DISK_NAME, dk, ds, stamp)) is not None:
            _store._cache_put(_FLOW_CACHE, ck, stored, _CACHE_LOCK, _CACHE_MAX)
            return _live_pct.overlay_board_flow(ctx, stored, ds, is_latest=is_latest, owner=owner)[0]
        fl = _board_flow(conn, ds, period, level, None)
        _apply_all_real_pct(ctx, conn, fl, ds, period, allow_live=False)
        allowed = {m["code"] for m in _fetch(conn, "SELECT code FROM sector_meta WHERE level=?", (level,))} if level else None
        dates = _window_dates(conn, ds, period + 1)
        flow_lo = dates[-2] if len(dates) > 1 else ds
        main_days = {r["board_code"]: r["n"] for r in _fetch(
            conn, "SELECT board_code, COUNT(flow_main) AS n FROM board_flow WHERE date>=? AND date<=? GROUP BY board_code", (flow_lo, ds))}
        cur_codes = {m["code"] for m in _fetch(
            conn, "SELECT code FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""), (ds, level) if level else (ds,))}
    out: Dict[str, Any] = {
        "date": ds, "from_date": fl["from_date"], "period": period, "level": level, "n_days": len(dates),
        "unit": "flow_calc=亿元（涨跌成交额差·自算）｜flow_main=万元（主力动向·eltdx）",
        "source": "全部本地自算；板块分类=同花顺 THS（行业+概念，2026-09-30 换源；东财已退役）",
        "flow_calc": fl["flow_calc"], "flow_main": fl["flow_main"], "main_days": main_days,
        "amv_pct": fl["amv_pct"], "real_pct": fl["real_pct"], "diverge": fl["diverge"],
        "bull": _dual_bull(ctx, ds, level, cur_codes), "st": _struct_tags(ctx, ds, level, cur_codes, period),
        "st_period": period, "st_days": 31,
    }
    if allowed is not None:
        for k in ("flow_calc", "flow_main", "main_days", "amv_pct", "real_pct", "diverge", "bull", "st"):
            out[k] = {c: v for c, v in out[k].items() if c in allowed}
    with _CACHE_LOCK:
        if len(_FLOW_CACHE) >= _CACHE_MAX:
            _FLOW_CACHE.clear()
        _FLOW_CACHE[ck] = out
    res, live_applied = _live_pct.overlay_board_flow(ctx, out, ds, is_latest=is_latest, owner=owner)
    if postclose and not live_applied:
        _store._disk_cache_put(ctx, _FLOW_DISK_NAME, dk, ds, stamp, out, _store._flow_has_data)
    return res


def build_rank_recent(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    owner, postclose = _owner(), _store._is_postclose(ctx)
    with _db_conn(ctx, AMV_DB) as conn:
        ds = _store._resolve_date(conn, None, owner=owner)
        if not ds:
            return {"dates": [], "total": [], "level": level, "codes": [], "weight": []}
        stamp = _db_stamp(conn)
        ck = ("rr", ds, level, days, stamp)
        if (sc := _store._sim_scope(ctx, "daily")):
            ck = (*ck, sc)
        if (hit := _store._cache_get(_RECENT_CACHE, ck, _CACHE_LOCK)) is not None:
            return hit
        dk = _store._recent_disk_key(level, days)
        if postclose and (stored := _store._disk_cache_get(ctx, _RECENT_DISK_NAME, dk, ds, stamp)) is not None:
            _store._cache_put(_RECENT_CACHE, ck, stored, _CACHE_LOCK, _CACHE_MAX)
            return stored
        dates = list(reversed(_window_dates(conn, ds, days)))
        if not dates:
            return {"dates": [], "total": [], "level": level, "codes": [], "weight": []}
        meta = _fetch(conn, "SELECT code, name FROM sector_meta WHERE level=? ORDER BY ord", (level,))
        by_day: Dict[str, Dict[str, Any]] = {d: {} for d in dates}
        for r in _fetch(conn, "SELECT date, code, share FROM sector_daily WHERE +level=? AND date>=? AND date<=?", (level, dates[0], dates[-1])):
            by_day.setdefault(r["date"], {})[r["code"]] = r["share"]
        weight = [[_store._weight_int(by_day[d].get(m["code"])) for m in meta] for d in dates]
        total = [_store._amv_int(r["total"]) for r in _fetch(
            conn, "SELECT date, total FROM daily_total WHERE date>=? AND date<=? ORDER BY date", (dates[0], dates[-1]))]
    out = {"dates": dates, "total": total, "level": level,
           "codes": [m["code"] for m in meta], "names": [m["name"] for m in meta], "weight": weight}
    with _CACHE_LOCK:
        if len(_RECENT_CACHE) >= _CACHE_MAX:
            _RECENT_CACHE.clear()
        _RECENT_CACHE[ck] = out
    if postclose:
        _store._disk_cache_put(ctx, _RECENT_DISK_NAME, dk, ds, stamp, out, _store._recent_has_data)
    return out


def register(ctx: Any) -> APIRouter:
    router = APIRouter()
    nl, np, cl = _store._norm_level, _store._norm_period, _store._clamp
    for p, fn in (("/tree", build_tree), ("/catalog", build_tree), ("/manifest", build_manifest),
                  ("/minute_dates", build_minute_dates), ("/track_backfill_status", build_backfill_status)):
        router.add_api_route(p, lambda f=fn: f(ctx), methods=["GET"])
    @router.get("/search")
    def search(q: str = Query(default=""), limit: int = Query(default=20)) -> Dict[str, Any]:
        return build_search(ctx, q, cl(limit, 20, 1, 100))
    @router.get("/members/{code}")
    def members(code: str, date: Optional[str] = Query(default=None), limit: int = Query(default=0),
                full: bool = Query(default=False), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_members(ctx, code, date, cl(limit, 0, 0, 1000), full=bool(full), period=np(period))
    @router.get("/rank_recent")
    def rank_recent(level: str = Query(default="L2"), days: int = Query(default=80)) -> Dict[str, Any]:
        return build_rank_recent(ctx, nl(level), cl(days, 80, 1, 500))
    @router.get("/leaders/{code}")
    def leaders(code: str, days: int = Query(default=20), top_n: int = Query(default=10)) -> Dict[str, Any]:
        return build_leaders(ctx, code, cl(days, 20, 1, 250), cl(top_n, 10, 1, 50))
    @router.get("/rank")
    def rank(date: Optional[str] = Query(default=None), level: str = Query(default="L2"), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_rank(ctx, date, nl(level), np(period))
    @router.get("/series")
    def series(code: str = Query(...), level: Optional[str] = Query(default=None),
               days: int = Query(default=DEFAULT_DAYS), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_series(ctx, code, level, cl(days, DEFAULT_DAYS, 1, MAX_DAYS), np(period))
    @router.get("/minute_rank")
    def minute_rank(date: Optional[str] = Query(default=None), level: str = Query(default="L2"), n: int = Query(default=20)) -> Dict[str, Any]:
        return build_minute_rank(ctx, date, nl(level), cl(n, 20, 1, 500))
    @router.get("/minute_series")
    def minute_series(code: str = Query(...), level: str = Query(default="L2"),
                      date: Optional[str] = Query(default=None), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_minute_series(ctx, code, nl(level), date, np(period))
    @router.get("/minute_multi")
    def minute_multi(codes: str = Query(default=""), level: str = Query(default="L2"),
                     date: Optional[str] = Query(default=None), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_minute_multi(ctx, [c.strip() for c in str(codes or "").split(",") if c.strip()][:30], nl(level), date, np(period))
    @router.get("/rank_top")
    def rank_top(date: Optional[str] = Query(default=None), level: str = Query(default="L2"), n: int = Query(default=1)) -> Dict[str, Any]:
        return build_rank_top(ctx, date, nl(level), cl(n, 1, 1, 20))
    @router.get("/trend")
    def trend(code: str = Query(...), days: int = Query(default=120)) -> Dict[str, Any]:
        return build_trend(ctx, code, cl(days, 120, 1, MAX_DAYS))
    @router.get("/board_top")
    def board_top(sector: str = Query(...), date: Optional[str] = Query(default=None), top: int = Query(default=8)) -> Dict[str, Any]:
        return build_board_top(ctx, sector, date, cl(top, 8, 1, 50))
    @router.get("/board_flow")
    def board_flow(date: Optional[str] = Query(default=None), period: int = Query(default=1), level: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return build_board_flow(ctx, date, np(period), nl(level) if level else None)
    @router.get("/contrib")
    def contrib(code: str = Query(...), date: Optional[str] = Query(default=None), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_contrib(ctx, code, date, np(period))
    @router.get("/score_trail")
    def score_trail(code: str = Query(...), period: int = Query(default=1), days: int = Query(default=SCORE_TRAIL_DAYS)) -> Dict[str, Any]:
        return build_score_trail(ctx, code, np(period), cl(days, SCORE_TRAIL_DAYS, 1, 60))
    @router.get("/card")
    def card(codes: str = Query(default=""), level: str = Query(default="L2"), days: str = Query(default="60"), win: str = Query(default="5")) -> Dict[str, Any]:
        return build_sector_card(ctx, codes, level, days, win)
    @router.get("/spark")
    def spark(codes: str = Query(default=""), days: str = Query(default="60"), level: str = Query(default="L2")) -> Dict[str, Any]:
        return build_sector_spark(ctx, codes, days, level)
    @router.get("/intraday")
    def intraday(codes: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_intraday(ctx, codes)
    @router.get("/track")
    def track(date: str = Query(default="")) -> Dict[str, Any]:
        return _track.build_sector_track(ctx, date, owner=_owner())
    @router.get("/mainline")
    def mainline(level: Optional[str] = Query(default=None), ver: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return _mainline.build_mainline(ctx, level=level, ver=ver)
    @router.get("/mainline_v3")
    def mainline_v3(level: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return _mainline.build_mainline(ctx, level=level, ver="v3")
    return router


def register_root(ctx: Any) -> APIRouter:
    return _root_routes.register_root(ctx)
