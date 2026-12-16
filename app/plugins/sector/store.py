# -*- coding: utf-8 -*-
"""sector 插件共用常量、只读 DB 访问、基础口径格式化与盘后磁盘缓存。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import os
import threading
import time
from typing import Any, Dict, Iterator, List, Optional, Sequence

from fastapi import HTTPException

from app.core.contract import get_sim_context, is_replay

AMV_DB, POOL_DB, SIG_DB, MINUTE_DB = "amv_board.db", "ths_board.db", "buy_signal.db", "amv_minute.db"
NAMES_JSON, SCORES_LIB, REGIME_LIB = "stock_names", "panel_scores", "amv_regime"
CONTRIB_LIB, STRUCT_LIB = "amv_contrib", "amv_struct_tag"
SCORE_TRAIL_DAYS, DUAL_WIN, STOCK_STATE_WIN = 30, 500, 45
SCALE_S, SCALE_A, MA_N, DEFAULT_DAYS, MAX_DAYS = 1_000_000, 10, 10, 60, 250
LEVELS, PERIODS = ("L1", "L2", "L3", "CONCEPT", "INDEX"), (1, 3, 5, 10, 20)
TOP_PCT, TOP_MIN, TOP_MAX, TOP_N, ALL_A_GLB = 0.10, 10, 30, 10, "sh880008"
_FLOW_DISK_NAME, _RECENT_DISK_NAME = "board_flow", "rank_recent"
_CACHE_LOCK, _STAMP = threading.Lock(), {"t": 0.0, "v": ""}


def _owner_attr(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default


def _cache_lock(owner: Any = None) -> threading.Lock:
    return _owner_attr(owner, "_CACHE_LOCK", _CACHE_LOCK)


def _cache_key(ctx: Any, base: tuple, gran: str = "daily") -> tuple:
    return (*base, sc) if (sc := _sim_scope(ctx, gran)) else base


def _cache_get(cache: Dict[tuple, Any], key: tuple, lock: threading.Lock) -> Any:
    with lock:
        return cache.get(key)


def _cache_put(cache: Dict[tuple, Any], key: tuple, val: Any, lock: threading.Lock, limit: int = 64) -> None:
    with lock:
        if len(cache) >= limit:
            cache.clear()
        cache[key] = val


def _db_stamp(conn: Any, owner: Any = None) -> str:
    box, lock, now = _owner_attr(owner, "_STAMP", _STAMP), _cache_lock(owner), time.monotonic()
    with lock:
        if now - float(box.get("t") or 0.0) < 1.0:
            return str(box.get("v") or "")
    v = ""
    with contextlib.suppress(Exception):
        rows = conn.execute("PRAGMA database_list").fetchall()
        if rows and len(rows[0]) >= 3 and (p := str(rows[0][2])):
            st = os.stat(p)
            v = f"{st.st_mtime_ns}:{st.st_size}"
    with lock:
        box.update(t=now, v=v)
    return v


def _fetch_local(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    if cur.description is None:
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _fetch(conn: Any, sql: str, params: Sequence[Any] = (), owner: Any = None) -> List[Dict[str, Any]]:
    fn = getattr(owner, "_fetch", None) if owner is not None else None
    return fn(conn, sql, params) if callable(fn) else _fetch_local(conn, sql, params)


def _chunked_fetch(conn: Any, sql_tpl: str, items: Sequence[Any], tail: Sequence[Any] = (),
                   owner: Any = None, size: int = 400) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i in range(0, len(items), size):
        ch = items[i:i + size]
        out.extend(_fetch(conn, sql_tpl % ",".join("?" for _ in ch), (*ch, *tail), owner=owner))
    return out


def _amv_int(v: Optional[float]) -> Optional[int]:
    return None if v is None else int(round(v / 1e8 * SCALE_A))


def _weight_int(v: Optional[float]) -> Optional[int]:
    return None if v is None else int(round(v * SCALE_S))


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    return round((a / b - 1) * 100, 2) if (a and b) else None


def _clamp(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _rolling_ma(vals: Sequence[float], n: int = MA_N) -> List[float]:
    return [sum(vals[max(0, i - n + 1):i + 1]) / (i + 1 - max(0, i - n + 1)) for i in range(len(vals))]


def _norm_level(level: Optional[str], default: str = "L2", strict: bool = True) -> str:
    lv = str(level or default).strip().upper()
    if lv in LEVELS:
        return lv
    if not strict:
        return default
    raise HTTPException(status_code=400, detail=f"level 必须是 {'/'.join(LEVELS)} 之一")


def _norm_period(period: Any) -> int:
    try:
        p = int(period)
        return p if p in PERIODS else 1
    except (TypeError, ValueError):
        return 1


@contextlib.contextmanager
def _db_conn_local(ctx: Any, name: str) -> Iterator[Any]:
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        conn = getter(name)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"{name} 不可读: {exc}")
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _db_conn(ctx: Any, name: str, owner: Any = None) -> Any:
    fn = getattr(owner, "_db_conn", None) if owner is not None else None
    return fn(ctx, name) if callable(fn) else _db_conn_local(ctx, name)


def _resolve_date(conn: Any, ds: Optional[str], owner: Any = None) -> Optional[str]:
    if ds:
        return ds
    rows = _fetch(conn, "SELECT MAX(date) AS d FROM daily_total", owner=owner)
    return rows[0]["d"] if rows else None


def _resolve_date_latest(conn: Any, date: Optional[str], owner: Any = None) -> tuple:
    ds = _resolve_date(conn, date, owner=owner)
    if not ds:
        return None, False
    return ds, (date is None or ds == _resolve_date(conn, None, owner=owner))


def _window_dates_local(conn: Any, ds: str, n: int, owner: Any = None) -> List[str]:
    return [r["date"] for r in _fetch(conn, "SELECT date FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?", (ds, n), owner=owner)]


def _window_dates(conn: Any, ds: str, n: int, owner: Any = None) -> List[str]:
    fn = getattr(owner, "_window_dates", None) if owner is not None else None
    return fn(conn, ds, n) if callable(fn) else _window_dates_local(conn, ds, n, owner=owner)


def _meta_map(conn: Any, level: str, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    return {m["code"]: m for m in _fetch(conn, "SELECT * FROM sector_meta WHERE level=? ORDER BY ord", (level,), owner=owner)}


def _resolve_level(conn: Any, code: str, level: Optional[str], owner: Any = None) -> tuple:
    if level:
        lv = level.strip().upper()
        return _norm_level(lv), (("SW:" + code) if lv == "L1" and not code.startswith("SW:") else code)
    if code.startswith("SW:"):
        return "L1", code
    rows = _fetch(conn, "SELECT level FROM sector_meta WHERE code=? LIMIT 2", (code,), owner=owner)
    return (rows[0]["level"] if rows else "L2"), code


def _pool_members(ctx: Any, owner: Any = None) -> Dict[str, Optional[int]]:
    out: Dict[str, Optional[int]] = {}
    with contextlib.suppress(Exception):
        with _db_conn(ctx, POOL_DB, owner=owner) as conn:
            for tbl in ("board", "concept", "broad_index"):
                with contextlib.suppress(Exception):
                    for r in _fetch(conn, f"SELECT code, n_members FROM {tbl}", owner=owner):
                        out[r["code"]] = r["n_members"]
    return out


def _top_k(n: int) -> int:
    return max(1, min(min(TOP_MAX, max(TOP_MIN, int(round(n * TOP_PCT)))), n // 2))


def _prev_date(conn: Any, ds: str, n: int = 1, owner: Any = None) -> Optional[str]:
    rows = [r["date"] for r in _fetch(conn, "SELECT date FROM daily_total WHERE date<? ORDER BY date DESC LIMIT ?", (ds, n), owner=owner)]
    return rows[-1] if len(rows) == n else None


def _sector_row(conn: Any, ds: str, level: str, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    rows = _fetch(conn, "SELECT * FROM sector_daily WHERE date=? AND level=? AND code=?", (ds, level, code), owner=owner)
    return rows[0] if rows else None


def _top_of_sector(conn: Any, ds: str, sector_code: str, top_n: int = TOP_N, owner: Any = None) -> List[Dict[str, Any]]:
    rows = _fetch(conn, "SELECT stock_code, stock_name, amt, contrib, rank FROM stock_top "
                  "WHERE date=? AND sector_code=? ORDER BY rank", (ds, sector_code), owner=owner)
    return [{"code": r["stock_code"], "name": r["stock_name"], "amt": _amv_int(r["amt"]),
             "contrib": _weight_int(r["contrib"]), "rank": r["rank"]} for r in rows[:top_n]]


def _build_row(conn: Any, ds: str, level: str, code: str, n_back: int = 1,
               with_top: bool = True, top_n: int = TOP_N, owner: Any = None) -> Optional[Dict[str, Any]]:
    code = ("SW:" + code) if (level == "L1" and not code.startswith("SW:")) else code
    s = _sector_row(conn, ds, level, code, owner=owner)
    if not s:
        return None
    meta = _meta_map(conn, level, owner=owner).get(code, {})
    pd = _prev_date(conn, ds, n_back, owner=owner) if n_back else None
    ps = _sector_row(conn, pd, level, code, owner=owner) if pd else None
    top = _top_of_sector(conn, ds, code, top_n, owner=owner) if (with_top and level == "L2" and code != "BK9999") else []
    return {"date": ds, "level": level, "code": code, "name": s["name"] or meta.get("name"),
            "amv": _amv_int(s["amv"]), "weight": _weight_int(s["share"]), "rank": s["rank"],
            "d_weight": _weight_int(s["share"] - ps["share"]) if ps else None, "top": top}


def _rank_delta_pool(conn: Any, ds: str, level: str, n: int, owner: Any = None) -> tuple:
    rows = _fetch(conn, "SELECT code, share FROM sector_daily WHERE date=? AND level=?", (ds, level), owner=owner)
    meta, pd = _meta_map(conn, level, owner=owner), _prev_date(conn, ds, n, owner=owner)
    prev_w = {r["code"]: r["share"] for r in _fetch(
        conn, "SELECT code, share FROM sector_daily WHERE date=? AND level=?", (pd, level), owner=owner)} if pd else {}
    pool = sorted(((r["code"], r["share"] - prev_w[r["code"]], r["share"]) for r in rows
                   if not meta.get(r["code"], {}).get("exclude") and r["share"] is not None and r["code"] in prev_w),
                  key=lambda x: -x[1])
    return pool, pd


def _top_set(conn: Any, ds: Optional[str], level: str, n: int, owner: Any = None) -> set:
    if not ds:
        return set()
    pool, _ = _rank_delta_pool(conn, ds, level, n, owner=owner)
    return {c for c, _, _ in pool[:_top_k(len(pool))]}


def _sim_call(ctx: Any, attr: str, *args: Any) -> Any:
    fn = getattr(getattr(ctx, "sim", None), attr, None)
    if callable(fn):
        with contextlib.suppress(Exception):
            return fn(*args)
    return None


def _is_sim_replay(ctx: Any) -> bool:
    if getattr(getattr(ctx, "sim", None), "is_replay", None) is not None:
        return bool(_sim_call(ctx, "is_replay"))
    return bool(is_replay())


def _sim_scope(ctx: Any, granularity: str = "daily") -> str:
    if not _is_sim_replay(ctx):
        return ""
    if (sc := _sim_call(ctx, "cache_scope", granularity)) is not None:
        return "" if str(sc) == "live" else str(sc)
    c = get_sim_context()
    rev, dw = int(bool(getattr(c, "reveal", False))), getattr(c, "daily_watermark", "")
    if granularity == "daily":
        return f"replay:d:{dw}:r{rev}"
    return f"replay:{getattr(c, 'session_id', '')}:{getattr(c, 'as_of_date', '')}:{getattr(c, 'as_of_time', '') or '15:00:00'}:w{dw}:r{rev}"


def _sim_now(ctx: Any = None) -> _dt.datetime:
    if ctx is not None and _is_sim_replay(ctx) and isinstance((dt := _sim_call(ctx, "effective_now")), _dt.datetime):
        return dt
    if is_replay():
        c = get_sim_context()
        d8, hms = str(getattr(c, "as_of_date", "") or ""), str(getattr(c, "as_of_time", "") or "") or "15:00:00"
        if len(d8) == 8 and d8.isdigit():
            with contextlib.suppress(ValueError):
                return _dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
    return _dt.datetime.now()


def _is_postclose(ctx: Any) -> bool:
    if _is_sim_replay(ctx):
        return False
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001
        return False


def _flow_disk_key(period: int, level: Optional[str]) -> str:
    return f"p{period}|{(level or 'ALL').upper()}"


def _recent_disk_key(level: str, days: int) -> str:
    return f"{level.upper()}|{days}"


def _flow_has_data(out: Any) -> bool:
    return isinstance(out, dict) and "error" not in out and any(
        isinstance(out.get(k), dict) and out[k] for k in ("flow_calc", "amv_pct", "real_pct", "bull"))


def _recent_has_data(out: Any) -> bool:
    return isinstance(out, dict) and "error" not in out and bool(out.get("dates")) and bool(out.get("codes"))


def _disk_cache_get(ctx: Any, disk_name: str, dk: str, ds: str, stamp: str) -> Optional[Dict[str, Any]]:
    if not stamp:
        return None
    try:
        doc = ctx.cache_read(disk_name)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("version") != stamp or doc.get("date") != ds or not isinstance(doc.get("items"), dict):
        return None
    hit = doc["items"].get(dk)
    return hit if isinstance(hit, dict) else None


def _disk_cache_put(ctx: Any, disk_name: str, dk: str, ds: str, stamp: str, out: Dict[str, Any], has_data_fn: Any) -> None:
    if not stamp or not has_data_fn(out):
        return
    try:
        doc = ctx.cache_read(disk_name)
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict) or doc.get("version") != stamp or doc.get("date") != ds or not isinstance(doc.get("items"), dict):
        doc = {"version": stamp, "date": ds, "items": {}}
    with contextlib.suppress(Exception):
        ctx.cache_write(disk_name, {**doc, "items": {**doc["items"], dk: out}})
