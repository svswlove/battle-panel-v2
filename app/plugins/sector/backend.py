# -*- coding: utf-8 -*-
"""sector 插件后端：板块树 / 某日板块榜 / 单板块 AMV 序列（只读）。

契约：docs/CONTRACT.md；字段映射：docs/sector_contract.md。
数据只经 ctx.db_read(...) 取得只读连接，本文件不出现任何直连数据库调用。
实现拆分为 `store.py` / `members.py` / `flow.py` / `ranks.py` / `minute.py` / `cards.py` / `track.py`。
"""
from __future__ import annotations

import sys
from typing import Any, Dict, Iterable, List, Optional, Sequence

from fastapi import APIRouter, Query

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_members = load_sibling_module(__file__, __package__ or "", "sector", "members")
_flow = load_sibling_module(__file__, __package__ or "", "sector", "flow")
_ranks = load_sibling_module(__file__, __package__ or "", "sector", "ranks")
_minute = load_sibling_module(__file__, __package__ or "", "sector", "minute")
_cards = load_sibling_module(__file__, __package__ or "", "sector", "cards")
_track = load_sibling_module(__file__, __package__ or "", "sector", "track")
_root_routes = load_sibling_module(__file__, __package__ or "", "sector", "root_routes")
_mainline = load_sibling_module(__file__, __package__ or "", "sector", "mainline")
_live_pct = load_sibling_module(__file__, __package__ or "", "sector", "live_pct")

IDX_CODES = _track.IDX_CODES
IDX_CACHE_TTL = _track.IDX_CACHE_TTL
IDX_POSTCLOSE_TTL = _track.IDX_POSTCLOSE_TTL
_IDX_LOCK = _track._IDX_LOCK
_IDX_CACHE = _track._IDX_CACHE
build_sector_card = _cards.build_sector_card
build_sector_spark = _cards.build_sector_spark
build_sector_intraday = _track.build_sector_intraday
build_backfill_status = _track.build_backfill_status

AMV_DB = _store.AMV_DB
POOL_DB = _store.POOL_DB
SIG_DB = _store.SIG_DB
MINUTE_DB = _store.MINUTE_DB
NAMES_JSON = _store.NAMES_JSON
SCORES_LIB = _store.SCORES_LIB
REGIME_LIB = _store.REGIME_LIB
CONTRIB_LIB = _store.CONTRIB_LIB
STRUCT_LIB = _store.STRUCT_LIB
SCORE_TRAIL_DAYS = _store.SCORE_TRAIL_DAYS
DUAL_WIN = _store.DUAL_WIN
STOCK_STATE_WIN = _store.STOCK_STATE_WIN
SCALE_S = _store.SCALE_S
SCALE_A = _store.SCALE_A
MA_N = _store.MA_N
DEFAULT_DAYS = _store.DEFAULT_DAYS
MAX_DAYS = _store.MAX_DAYS
LEVELS = _store.LEVELS
PERIODS = _store.PERIODS
TOP_PCT = _store.TOP_PCT
TOP_MIN, TOP_MAX = _store.TOP_MIN, _store.TOP_MAX
TOP_N = _store.TOP_N
ALL_A_GLB = "sh880008"
MINUTE_DISABLED_NOTICE = _minute.MINUTE_DISABLED_NOTICE

_CACHE_LOCK = _store._CACHE_LOCK
_SCORES_CACHE = _members._SCORES_CACHE
_SEC_RANK_CACHE = _members._SEC_RANK_CACHE
_RECENT_CACHE: Dict[tuple, Dict[str, Any]] = {}
_FLOW_CACHE: Dict[tuple, Dict[str, Any]] = {}
_STRUCT_CACHE = _flow._STRUCT_CACHE
_BULL_MEM = _flow._BULL_MEM
_CACHE_MAX = 64
_STAMP = _store._STAMP
_FLOW_DISK_NAME = _store._FLOW_DISK_NAME
_RECENT_DISK_NAME = _store._RECENT_DISK_NAME


def _owner() -> Any:
    return sys.modules[__name__]


def _db_stamp(conn: Any) -> str:
    return _store._db_stamp(conn, owner=_owner())


def _fetch(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    return _store._fetch_local(conn, sql, params)


def _db_conn(ctx: Any, name: str) -> Any:
    return _store._db_conn_local(ctx, name)


def _window_dates(conn: Any, ds: str, n: int) -> List[str]:
    return _store._window_dates_local(conn, ds, n, owner=_owner())


def _scores_lib(ctx: Any) -> Optional[Any]:
    box = getattr(ctx, "_panel_scores_lib", None)
    if box is not None:
        return box[0]
    try:
        lib = ctx.lib(SCORES_LIB)
    except Exception:  # noqa: BLE001
        lib = None
    try:
        ctx._panel_scores_lib = (lib,)
    except Exception:  # noqa: BLE001
        pass
    return lib


def _board_flow(conn: Any, ds: str, period: int, level: Optional[str],
                allowed: Optional[Iterable[str]]) -> Dict[str, Any]:
    return _flow._board_flow(conn, ds, period, level, allowed, owner=_owner())


def _struct_tags(ctx: Any, ds: str, level: Optional[str], codes: Iterable[str],
                 period: int = 1) -> Dict[str, Dict[str, Any]]:
    return _flow._struct_tags(ctx, ds, level, codes, period=period, owner=_owner())


def _dual_bull(ctx: Any, ds: str, level: Optional[str], cur: Iterable[str]) -> Dict[str, bool]:
    return _flow._dual_bull(ctx, ds, level, cur, owner=_owner())


def _flow_disk_key(period: int, level: Optional[str]) -> str:
    return _store._flow_disk_key(period, level)


def _apply_all_real_pct(ctx: Any, conn: Any, fl: Dict[str, Any], ds: str, period: int,
                        allow_live: bool = True) -> None:
    """把 `fl['real_pct']['ALL']`（沪深全A）覆写为通达信 880008（全A等权）区间涨跌；取不到保留原值。"""
    if "ALL" not in (fl.get("real_pct") or {}):
        return
    q = getattr(ctx, "quotes", None)
    if q is None:
        return
    dates = _window_dates(conn, ds, max(2, period + 1))
    if len(dates) < 2:
        return
    d_s, d_lo = str(ds).replace("-", ""), str(dates[-1]).replace("-", "")
    latest_ds = _store._resolve_date(conn, None, owner=_owner())
    v = _live_pct.live_all_a_pct(ctx, ds) if (allow_live and latest_ds == ds and period == 1) else None
    if v is None:
        try:
            bars = _live_pct.daily_bars_cached(ctx, q, ALL_A_GLB, 500)
        except Exception:  # noqa: BLE001
            return
        closes: Dict[str, float] = {}
        for b in bars or []:
            t, c = getattr(b, "time", None), getattr(b, "close", None)
            if t is not None and c is not None:
                closes[t.strftime("%Y%m%d")] = float(c)
        v = _store._pct(closes.get(d_s), closes.get(d_lo))
    if v is None:
        return
    fl["real_pct"]["ALL"] = v
    a = (fl.get("amv_pct") or {}).get("ALL")
    if a is not None:
        fl["diverge"]["ALL"] = round(a - v, 2)


def build_tree(ctx: Any) -> Dict[str, Any]:
    return _ranks.build_tree(ctx, owner=_owner())


def build_search(ctx: Any, q: str, limit: int) -> Dict[str, Any]:
    return _ranks.build_search(ctx, q, limit, owner=_owner())


def build_members(ctx: Any, code: str, date: Optional[str], limit: int,
                  full: bool = False, period: int = 1) -> Dict[str, Any]:
    return _members.build_members(ctx, code, date, limit, full=full, period=period, owner=_owner())


def build_score_trail(ctx: Any, code: str, period: int, days: int) -> Dict[str, Any]:
    return _members.build_score_trail(ctx, code, period, days, owner=_owner())


def build_rank(ctx: Any, date: Optional[str], level: str, period: int) -> Dict[str, Any]:
    """GET /rank ← 旧 8002 GET /api/sector_level（某层当日全表读数）。"""
    owner = _owner()
    with _db_conn(ctx, AMV_DB) as conn:
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        latest_ds = ds if date is None else _store._resolve_date(conn, None, owner=owner)
        is_latest = (date is None) or (ds == latest_ds)
        rows = _fetch(conn,
                      "SELECT code, name, amv, share, rank FROM sector_daily "
                      "WHERE date=? AND level=? ORDER BY code", (ds, level))
        if not rows:
            return {"date": ds, "level": level, "period": period, "n": 0, "rows": []}
        meta = _store._meta_map(conn, level, owner=owner)
        fl = _board_flow(conn, ds, period, level, {r["code"] for r in rows})
        _apply_all_real_pct(ctx, conn, fl, ds, period)
    out = []
    for r in rows:
        m = meta.get(r["code"], {})
        if m.get("exclude") or m.get("is_unmap"):
            continue
        out.append({"code": r["code"], "name": r["name"], "l1": m.get("l1"),
                    "amv": _store._amv_int(r["amv"]), "weight": _store._weight_int(r["share"]),
                    "rank": r["rank"],
                    "amv_pct": fl["amv_pct"].get(r["code"]),
                    "real_pct": fl["real_pct"].get(r["code"]),
                    "diverge": fl["diverge"].get(r["code"])})
    resp: Dict[str, Any] = {"date": ds, "level": level, "period": period, "n": len(out), "rows": out}
    if is_latest and period == 1 and out:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(
            ctx, ds, extra_codes=[r["code"] for r in out], owner=owner,
        )
        if board_pct and live_meta:
            applied = False
            for row in out:
                if row["code"] in board_pct:
                    row["real_pct"] = board_pct[row["code"]]
                    amv_p = row.get("amv_pct")
                    row["diverge"] = round(amv_p - row["real_pct"], 2) if amv_p is not None else None
                    applied = True
            if applied:
                resp["real_pct_live"] = True
                resp["real_pct_date"] = live_meta["date"]
                resp["live_phase"] = phase
    return resp


def build_rank_top(ctx: Any, date: Optional[str], level: str, n: int) -> Dict[str, Any]:
    return _ranks.build_rank_top(ctx, date, level, n, owner=_owner())


def build_trend(ctx: Any, code: str, days: int) -> Dict[str, Any]:
    return _ranks.build_trend(ctx, code, days, owner=_owner())


def build_board_top(ctx: Any, sector: str, date: Optional[str], top_n: int) -> Dict[str, Any]:
    return _ranks.build_board_top(ctx, sector, date, top_n, owner=_owner())


def build_leaders(ctx: Any, code: str, days: int, top_n: int) -> Dict[str, Any]:
    return _ranks.build_leaders(ctx, code, days, top_n, owner=_owner())


def build_manifest(ctx: Any) -> Dict[str, Any]:
    return _ranks.build_manifest(ctx, owner=_owner())


def build_series(ctx: Any, code: str, level: Optional[str], days: int, period: int) -> Dict[str, Any]:
    """GET /series ← 旧 8002 GET /api/series（api_series2）。"""
    owner = _owner()
    with _db_conn(ctx, AMV_DB) as conn:
        lv, code = _store._resolve_level(conn, code, level, owner=owner)
        rows = _fetch(conn,
                      "SELECT date, name, amv, share, rank FROM sector_daily "
                      "WHERE level=? AND code=? ORDER BY date DESC LIMIT ?", (lv, code, days))
        rows.reverse()
        if not rows:
            return {"error": "not found", "code": code, "level": lv}
        amv = [r["amv"] / 1e8 for r in rows]
        ma = [sum(amv[max(0, i - MA_N + 1):i + 1]) / len(amv[max(0, i - MA_N + 1):i + 1])
              for i in range(len(amv))]
        meta = _store._meta_map(conn, lv, owner=owner).get(code, {})
        ds = rows[-1]["date"]
        fl = _board_flow(conn, ds, period, lv, {code})
        if code == "ALL":
            _apply_all_real_pct(ctx, conn, fl, ds, period)
    members = _store._pool_members(ctx, owner=owner)
    real_pct = fl["real_pct"].get(code)
    amv_pct = fl["amv_pct"].get(code)
    diverge = fl["diverge"].get(code)
    live_applied = False
    live_meta = None
    phase = ""
    if period == 1:
        board_pct, phase, live_meta = _live_pct.get_board_live_pct(
            ctx, ds, extra_codes=[code], owner=owner,
        )
        if board_pct and live_meta and code in board_pct:
            real_pct = board_pct[code]
            diverge = round(amv_pct - real_pct, 2) if amv_pct is not None else None
            live_applied = True
    out = {"code": code, "level": lv, "name": rows[-1]["name"] or meta.get("name"),
           "l1": meta.get("l1"), "ma_n": MA_N, "n_members": members.get(code),
           "dates": [r["date"] for r in rows],
           "amv": [_store._amv_int(v * 1e8) for v in amv],
           "ma": [_store._amv_int(v * 1e8) for v in ma],
           "weight": [_store._weight_int(r["share"]) for r in rows],
           "rank": [r["rank"] for r in rows],
           "real_pct": real_pct,
           "amv_pct": amv_pct,
           "diverge": diverge,
           "flow_calc": fl["flow_calc"].get(code),
           "flow_main": fl["flow_main"].get(code),
           "period": period,
           "unit": "flow_calc=亿元（涨跌成交额差·自算）｜flow_main=万元（主力动向·eltdx）"}
    if live_applied and live_meta:
        out["real_pct_live"] = True
        out["real_pct_date"] = live_meta["date"]
        out["real_pct_asof"] = live_meta["asof"]
        out["live_phase"] = phase
    return out


def build_contrib(ctx: Any, code: str, date: Optional[str], period: int) -> Dict[str, Any]:
    return _flow.build_contrib(ctx, code, date, period, owner=_owner())


def build_minute_rank(ctx: Any, date: Optional[str], level: str, n: int) -> Dict[str, Any]:
    return _minute.build_minute_rank(ctx, date, level, n, owner=_owner())


def build_minute_series(ctx: Any, code: str, level: str, date: Optional[str], period: int) -> Dict[str, Any]:
    return _minute.build_minute_series(ctx, code, level, date, period, owner=_owner())


def build_minute_multi(ctx: Any, codes: List[str], level: str, date: Optional[str], period: int) -> Dict[str, Any]:
    return _minute.build_minute_multi(ctx, codes, level, date, period, owner=_owner())


def build_minute_dates(ctx: Any) -> Dict[str, Any]:
    return _minute.build_minute_dates(ctx, owner=_owner())


def build_board_flow(ctx: Any, date: Optional[str], period: int,
                     level: Optional[str]) -> Dict[str, Any]:
    """GET /board_flow：全层批量资金/真实涨跌/背离/多空，带进程内与盘后落盘缓存。"""
    owner = _owner()
    postclose = _store._is_postclose(ctx)
    with _db_conn(ctx, AMV_DB) as conn:
        ds = _store._resolve_date(conn, date, owner=owner)
        if not ds:
            return {"error": "no data"}
        latest_ds = ds if date is None else _store._resolve_date(conn, None, owner=owner)
        is_latest = (date is None) or (ds == latest_ds)
        stamp = _db_stamp(conn)
        sim_scope = _store._sim_scope(ctx, "daily")
        ck = ("bf", ds, period, level, stamp)
        if sim_scope:
            ck = (*ck, sim_scope)
        with _CACHE_LOCK:
            hit = _FLOW_CACHE.get(ck)
        if hit is not None:
            res, _ = _live_pct.overlay_board_flow(ctx, hit, ds, is_latest=is_latest, owner=owner)
            return res
        dk = _flow_disk_key(period, level)
        if postclose:
            stored = _store._flow_disk_get(ctx, dk, ds, stamp)
            if stored is not None:
                with _CACHE_LOCK:
                    if len(_FLOW_CACHE) >= _CACHE_MAX:
                        _FLOW_CACHE.clear()
                    _FLOW_CACHE[ck] = stored
                res, _ = _live_pct.overlay_board_flow(ctx, stored, ds, is_latest=is_latest, owner=owner)
                return res
        fl = _board_flow(conn, ds, period, level, None)
        _apply_all_real_pct(ctx, conn, fl, ds, period, allow_live=False)
        allowed = None
        if level:
            allowed = {m["code"] for m in _fetch(conn, "SELECT code FROM sector_meta WHERE level=?", (level,))}
        main_days: Dict[str, int] = {}
        dates = _window_dates(conn, ds, period + 1)
        flow_lo = dates[-2] if len(dates) > 1 else ds
        for r in _fetch(conn, "SELECT board_code, COUNT(flow_main) AS n FROM board_flow "
                              "WHERE date>=? AND date<=? GROUP BY board_code", (flow_lo, ds)):
            main_days[r["board_code"]] = r["n"]
        cur_codes = {m["code"] for m in _fetch(
            conn, "SELECT code FROM sector_daily WHERE date=?" + (" AND level=?" if level else ""),
            (ds, level) if level else (ds,))}
    bull = _dual_bull(ctx, ds, level, cur_codes)
    stg = _struct_tags(ctx, ds, level, cur_codes, period)
    out = {"date": ds, "from_date": fl["from_date"], "period": period, "level": level,
           "n_days": len(dates),
           "unit": "flow_calc=亿元（涨跌成交额差·自算）｜flow_main=万元（主力动向·eltdx）",
           "source": "全部本地自算；板块分类=同花顺 THS（行业+概念，2026-09-30 换源；东财已退役）",
           "flow_calc": fl["flow_calc"], "flow_main": fl["flow_main"],
           "main_days": main_days, "amv_pct": fl["amv_pct"],
           "real_pct": fl["real_pct"], "diverge": fl["diverge"], "bull": bull,
           "st": stg, "st_period": period, "st_days": 31}
    if allowed is not None:
        for key in ("flow_calc", "flow_main", "main_days", "amv_pct", "real_pct",
                    "diverge", "bull", "st"):
            out[key] = {k: v for k, v in out[key].items() if k in allowed}
    with _CACHE_LOCK:
        if len(_FLOW_CACHE) >= _CACHE_MAX:
            _FLOW_CACHE.clear()
        _FLOW_CACHE[ck] = out
    res, live_applied = _live_pct.overlay_board_flow(ctx, out, ds, is_latest=is_latest, owner=owner)
    if postclose and not live_applied:
        _store._flow_disk_put(ctx, dk, ds, stamp, out)
    return res


def build_rank_recent(ctx: Any, level: str, days: int) -> Dict[str, Any]:
    """GET /rank_recent：最近 N 日该层 share 矩阵，带进程内与盘后落盘缓存。"""
    owner = _owner()
    postclose = _store._is_postclose(ctx)
    with _db_conn(ctx, AMV_DB) as conn:
        ds = _store._resolve_date(conn, None, owner=owner)
        if not ds:
            return {"dates": [], "total": [], "level": level, "codes": [], "weight": []}
        stamp = _db_stamp(conn)
        sim_scope = _store._sim_scope(ctx, "daily")
        ck = ("rr", ds, level, days, stamp)
        if sim_scope:
            ck = (*ck, sim_scope)
        with _CACHE_LOCK:
            hit = _RECENT_CACHE.get(ck)
        if hit is not None:
            return hit
        dk = _store._recent_disk_key(level, days)
        if postclose:
            stored = _store._disk_cache_get(ctx, _RECENT_DISK_NAME, dk, ds, stamp)
            if stored is not None:
                with _CACHE_LOCK:
                    if len(_RECENT_CACHE) >= _CACHE_MAX:
                        _RECENT_CACHE.clear()
                    _RECENT_CACHE[ck] = stored
                return stored
        dates = list(reversed(_window_dates(conn, ds, days)))
        if not dates:
            return {"dates": [], "total": [], "level": level, "codes": [], "weight": []}
        meta = _fetch(conn, "SELECT code, name FROM sector_meta WHERE level=? ORDER BY ord", (level,))
        by_day: Dict[str, Dict[str, Any]] = {d: {} for d in dates}
        for r in _fetch(conn, "SELECT date, code, share FROM sector_daily WHERE +level=? AND date>=? AND date<=?",
                        (level, dates[0], dates[-1])):
            by_day.setdefault(r["date"], {})[r["code"]] = r["share"]
        weight = [[_store._weight_int(by_day[d].get(m["code"])) for m in meta] for d in dates]
        total = [_store._amv_int(r["total"]) for r in _fetch(
            conn, "SELECT date, total FROM daily_total WHERE date>=? AND date<=? ORDER BY date", (dates[0], dates[-1]))]
    out = {"dates": dates, "total": total, "level": level,
           "codes": [m["code"] for m in meta], "names": [m["name"] for m in meta],
           "weight": weight}
    with _CACHE_LOCK:
        if len(_RECENT_CACHE) >= _CACHE_MAX:
            _RECENT_CACHE.clear()
        _RECENT_CACHE[ck] = out
    if postclose:
        _store._disk_cache_put(ctx, _RECENT_DISK_NAME, dk, ds, stamp, out, _store._recent_has_data)
    return out


def _track_stale(last_ts: Any, now: Optional[Any] = None) -> tuple:
    return _track._track_stale(last_ts, now=now)


def idx_series_map(ctx: Any, date8: str, now_dt: Optional[Any] = None) -> Dict[str, List[tuple]]:
    return _track.idx_series_map(ctx, date8, owner=_owner(), now_dt=now_dt)


def fill_idx_chg(ctx: Any, snaps: Any, date8: str,
                 today8: Optional[str] = None) -> List[Dict[str, Any]]:
    return _track.fill_idx_chg(ctx, snaps, date8, today8=today8, owner=_owner())


def build_sector_track(ctx: Any, date: Any) -> Dict[str, Any]:
    return _track.build_sector_track(ctx, date, owner=_owner())


def register(ctx: Any) -> APIRouter:
    """插件入口：返回挂到 /api/p/sector 的 APIRouter（核心负责前缀）。"""
    router = APIRouter()

    @router.get("/tree")
    def tree() -> Dict[str, Any]:
        return build_tree(ctx)

    @router.get("/catalog")
    def catalog() -> Dict[str, Any]:
        return build_tree(ctx)

    @router.get("/search")
    def search(q: str = Query(default=""), limit: int = Query(default=20)) -> Dict[str, Any]:
        return build_search(ctx, q, max(1, min(100, int(limit or 20))))

    @router.get("/members/{code}")
    def members(code: str, date: Optional[str] = Query(default=None),
                limit: int = Query(default=0), full: bool = Query(default=False),
                period: int = Query(default=1)) -> Dict[str, Any]:
        return build_members(ctx, code, date, max(0, min(1000, int(limit or 0))),
                             full=bool(full), period=_store._norm_period(period))

    @router.get("/rank_recent")
    def rank_recent(level: str = Query(default="L2"), days: int = Query(default=80)) -> Dict[str, Any]:
        return build_rank_recent(ctx, _store._norm_level(level), max(1, min(500, int(days or 80))))

    @router.get("/manifest")
    def manifest() -> Dict[str, Any]:
        return build_manifest(ctx)

    @router.get("/leaders/{code}")
    def leaders(code: str, days: int = Query(default=20), top_n: int = Query(default=10)) -> Dict[str, Any]:
        return build_leaders(ctx, code, max(1, min(250, int(days or 20))), max(1, min(50, int(top_n or 10))))

    @router.get("/rank")
    def rank(date: Optional[str] = Query(default=None), level: str = Query(default="L2"),
             period: int = Query(default=1)) -> Dict[str, Any]:
        return build_rank(ctx, date, _store._norm_level(level), _store._norm_period(period))

    @router.get("/series")
    def series(code: str = Query(...), level: Optional[str] = Query(default=None),
               days: int = Query(default=DEFAULT_DAYS), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_series(ctx, code, level, max(1, min(MAX_DAYS, int(days or DEFAULT_DAYS))),
                            _store._norm_period(period))

    @router.get("/minute_rank")
    def minute_rank(date: Optional[str] = Query(default=None), level: str = Query(default="L2"),
                    n: int = Query(default=20)) -> Dict[str, Any]:
        return build_minute_rank(ctx, date, _store._norm_level(level), max(1, min(500, int(n or 20))))

    @router.get("/minute_series")
    def minute_series(code: str = Query(...), level: str = Query(default="L2"),
                      date: Optional[str] = Query(default=None), period: int = Query(default=1)) -> Dict[str, Any]:
        return build_minute_series(ctx, code, _store._norm_level(level), date, _store._norm_period(period))

    @router.get("/minute_multi")
    def minute_multi(codes: str = Query(default=""), level: str = Query(default="L2"),
                     date: Optional[str] = Query(default=None), period: int = Query(default=1)) -> Dict[str, Any]:
        want = [c.strip() for c in str(codes or "").split(",") if c.strip()]
        return build_minute_multi(ctx, want[:30], _store._norm_level(level), date, _store._norm_period(period))

    @router.get("/minute_dates")
    def minute_dates() -> Dict[str, Any]:
        return build_minute_dates(ctx)

    @router.get("/rank_top")
    def rank_top(date: Optional[str] = Query(default=None), level: str = Query(default="L2"),
                 n: int = Query(default=1)) -> Dict[str, Any]:
        return build_rank_top(ctx, date, _store._norm_level(level), max(1, min(20, int(n or 1))))

    @router.get("/trend")
    def trend(code: str = Query(...), days: int = Query(default=120)) -> Dict[str, Any]:
        return build_trend(ctx, code, max(1, min(MAX_DAYS, int(days or 120))))

    @router.get("/board_top")
    def board_top(sector: str = Query(...), date: Optional[str] = Query(default=None),
                  top: int = Query(default=8)) -> Dict[str, Any]:
        return build_board_top(ctx, sector, date, max(1, min(50, int(top or 8))))

    @router.get("/board_flow")
    def board_flow(date: Optional[str] = Query(default=None), period: int = Query(default=1),
                   level: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return build_board_flow(ctx, date, _store._norm_period(period),
                                _store._norm_level(level) if level else None)

    @router.get("/contrib")
    def contrib(code: str = Query(...), date: Optional[str] = Query(default=None),
                period: int = Query(default=1)) -> Dict[str, Any]:
        return build_contrib(ctx, code, date, _store._norm_period(period))

    @router.get("/score_trail")
    def score_trail(code: str = Query(...), period: int = Query(default=1),
                    days: int = Query(default=SCORE_TRAIL_DAYS)) -> Dict[str, Any]:
        return build_score_trail(ctx, code, _store._norm_period(period),
                                 max(1, min(60, int(days or SCORE_TRAIL_DAYS))))

    @router.get("/card")
    def card(codes: str = Query(default=""), level: str = Query(default="L2"),
             days: str = Query(default="60"), win: str = Query(default="5")) -> Dict[str, Any]:
        return build_sector_card(ctx, codes, level, days, win)

    @router.get("/spark")
    def spark(codes: str = Query(default=""), days: str = Query(default="60"),
              level: str = Query(default="L2")) -> Dict[str, Any]:
        return build_sector_spark(ctx, codes, days, level)

    @router.get("/intraday")
    def intraday(codes: str = Query(default="")) -> Dict[str, Any]:
        return build_sector_intraday(ctx, codes)

    @router.get("/track")
    def track(date: str = Query(default="")) -> Dict[str, Any]:
        return _track.build_sector_track(ctx, date, owner=_owner())

    @router.get("/track_backfill_status")
    def track_backfill_status() -> Dict[str, Any]:
        return build_backfill_status(ctx)

    @router.get("/mainline")
    def mainline(
        level: Optional[str] = Query(default=None),
        ver: Optional[str] = Query(default=None),
    ) -> Dict[str, Any]:
        return _mainline.build_mainline(ctx, level=level, ver=ver)

    @router.get("/mainline_v3")
    def mainline_v3(level: Optional[str] = Query(default=None)) -> Dict[str, Any]:
        return _mainline.build_mainline(ctx, level=level, ver="v3")

    return router


def register_root(ctx: Any) -> APIRouter:
    """根路径兼容入口（manifest backend.root_entry='register_root' ⇒ 挂到 /api）。"""
    return _root_routes.register_root(ctx)
