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

AMV_DB = "amv_board.db"
POOL_DB = "ths_board.db"
SIG_DB = "buy_signal.db"
MINUTE_DB = "amv_minute.db"
NAMES_JSON = "stock_names"
SCORES_LIB = "panel_scores"
REGIME_LIB = "amv_regime"
CONTRIB_LIB = "amv_contrib"
STRUCT_LIB = "amv_struct_tag"
SCORE_TRAIL_DAYS = 30

_CACHE_LOCK = threading.Lock()
_STAMP: Dict[str, Any] = {"t": 0.0, "v": ""}

DUAL_WIN = 500
STOCK_STATE_WIN = 45

SCALE_S = 1_000_000
SCALE_A = 10
MA_N = 10
DEFAULT_DAYS = 60
MAX_DAYS = 250
LEVELS = ("L1", "L2", "L3", "CONCEPT", "INDEX")
PERIODS = (1, 3, 5, 10, 20)

TOP_PCT = 0.10
TOP_MIN, TOP_MAX = 10, 30
TOP_N = 10
ALL_A_GLB = "sh880008"

_FLOW_DISK_NAME = "board_flow"
_RECENT_DISK_NAME = "rank_recent"


def _owner_attr(owner: Any, name: str, default: Any) -> Any:
    return getattr(owner, name, default) if owner is not None else default


def _cache_lock(owner: Any = None) -> threading.Lock:
    return _owner_attr(owner, "_CACHE_LOCK", _CACHE_LOCK)


def _db_stamp(conn: Any, owner: Any = None) -> str:
    stamp_box = _owner_attr(owner, "_STAMP", _STAMP)
    lock = _cache_lock(owner)
    now = time.monotonic()
    with lock:
        if now - float(stamp_box.get("t") or 0.0) < 1.0:
            return str(stamp_box.get("v") or "")
    v = ""
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
        p = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
        if p:
            st = os.stat(p)
            v = "%d:%d" % (st.st_mtime_ns, st.st_size)
    except Exception:  # noqa: BLE001
        v = ""
    with lock:
        stamp_box.update(t=now, v=v)
    return v


def _fetch_local(conn: Any, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    if cur.description is None:
        return []
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


def _fetch(conn: Any, sql: str, params: Sequence[Any] = (), owner: Any = None) -> List[Dict[str, Any]]:
    fn = getattr(owner, "_fetch", None) if owner is not None else None
    if callable(fn):
        return fn(conn, sql, params)
    return _fetch_local(conn, sql, params)


def _amv_int(v_yuan: Optional[float]) -> Optional[int]:
    if v_yuan is None:
        return None
    return int(round(v_yuan / 1e8 * SCALE_A))


def _weight_int(v: Optional[float]) -> Optional[int]:
    if v is None:
        return None
    return int(round(v * SCALE_S))


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if not a or not b:
        return None
    return round((a / b - 1) * 100, 2)


def _norm_level(level: Optional[str], default: str = "L2") -> str:
    lv = (level or default).strip().upper()
    if lv not in LEVELS:
        raise HTTPException(status_code=400, detail="level 必须是 %s 之一" % "/".join(LEVELS))
    return lv


def _norm_period(period: Any) -> int:
    try:
        p = int(period)
    except (TypeError, ValueError):
        return 1
    return p if p in PERIODS else 1


def _db(ctx: Any, name: str) -> Any:
    getter = getattr(ctx, "db_read", None)
    if not callable(getter):
        raise HTTPException(status_code=500, detail="ctx.db_read 不可用")
    try:
        return getter(name)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="%s 不可读: %s" % (name, exc))


@contextlib.contextmanager
def _db_conn_local(ctx: Any, name: str) -> Iterator[Any]:
    conn = _db(ctx, name)
    try:
        yield conn
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _db_conn(ctx: Any, name: str, owner: Any = None) -> Any:
    fn = getattr(owner, "_db_conn", None) if owner is not None else None
    if callable(fn):
        return fn(ctx, name)
    return _db_conn_local(ctx, name)


def _resolve_date(conn: Any, ds: Optional[str], owner: Any = None) -> Optional[str]:
    if ds:
        return ds
    rows = _fetch(conn, "SELECT MAX(date) AS d FROM daily_total", owner=owner)
    return rows[0]["d"] if rows else None


def _window_dates_local(conn: Any, ds: str, n: int, owner: Any = None) -> List[str]:
    return [r["date"] for r in _fetch(
        conn, "SELECT date FROM daily_total WHERE date<=? ORDER BY date DESC LIMIT ?",
        (ds, n), owner=owner,
    )]


def _window_dates(conn: Any, ds: str, n: int, owner: Any = None) -> List[str]:
    fn = getattr(owner, "_window_dates", None) if owner is not None else None
    if callable(fn):
        return fn(conn, ds, n)
    return _window_dates_local(conn, ds, n, owner=owner)


def _meta_map(conn: Any, level: str, owner: Any = None) -> Dict[str, Dict[str, Any]]:
    return {m["code"]: m for m in _fetch(
        conn, "SELECT * FROM sector_meta WHERE level=? ORDER BY ord", (level,), owner=owner,
    )}


def _resolve_level(conn: Any, code: str, level: Optional[str], owner: Any = None) -> tuple:
    if level:
        lv = level.strip().upper()
        if lv == "L1" and not code.startswith("SW:"):
            code = "SW:" + code
        return _norm_level(lv), code
    if code.startswith("SW:"):
        return "L1", code
    rows = _fetch(conn, "SELECT level FROM sector_meta WHERE code=? LIMIT 2", (code,), owner=owner)
    return (rows[0]["level"] if rows else "L2"), code


def _pool_members(ctx: Any, owner: Any = None) -> Dict[str, Optional[int]]:
    out: Dict[str, Optional[int]] = {}
    try:
        cm = _db_conn(ctx, POOL_DB, owner=owner)
        conn_pool = cm.__enter__()
    except Exception:  # noqa: BLE001
        return out
    try:
        for sql in ("SELECT code, n_members FROM board",
                    "SELECT code, n_members FROM concept",
                    "SELECT code, n_members FROM broad_index"):
            try:
                for r in _fetch(conn_pool, sql, owner=owner):
                    out[r["code"]] = r["n_members"]
            except Exception:  # noqa: BLE001
                continue
    finally:
        with contextlib.suppress(Exception):
            cm.__exit__(None, None, None)
    return out


def _top_k(n: int) -> int:
    k = min(TOP_MAX, max(TOP_MIN, int(round(n * TOP_PCT))))
    return max(1, min(k, n // 2))


def _prev_date(conn: Any, ds: str, n: int = 1, owner: Any = None) -> Optional[str]:
    rows = [r["date"] for r in _fetch(
        conn, "SELECT date FROM daily_total WHERE date<? ORDER BY date DESC LIMIT ?", (ds, n), owner=owner)]
    return rows[-1] if len(rows) == n else None


def _sector_row(conn: Any, ds: str, level: str, code: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    rows = _fetch(conn, "SELECT * FROM sector_daily WHERE date=? AND level=? AND code=?",
                  (ds, level, code), owner=owner)
    return rows[0] if rows else None


def _top_of_sector(conn: Any, ds: str, sector_code: str, top_n: int = TOP_N,
                   owner: Any = None) -> List[Dict[str, Any]]:
    return [{"code": r["stock_code"], "name": r["stock_name"],
             "amt": _amv_int(r["amt"]), "contrib": _weight_int(r["contrib"]),
             "rank": r["rank"]}
            for r in _fetch(
                conn,
                "SELECT stock_code, stock_name, amt, contrib, rank FROM stock_top "
                "WHERE date=? AND sector_code=? ORDER BY rank",
                (ds, sector_code), owner=owner,
            )][:top_n]


def _build_row(conn: Any, ds: str, level: str, code: str, n_back: int = 1,
               with_top: bool = True, top_n: int = TOP_N, owner: Any = None) -> Optional[Dict[str, Any]]:
    if level == "L1" and not code.startswith("SW:"):
        code = "SW:" + code
    s = _sector_row(conn, ds, level, code, owner=owner)
    if not s:
        return None
    meta = _meta_map(conn, level, owner=owner).get(code, {})
    d_weight = None
    if n_back:
        pd = _prev_date(conn, ds, n_back, owner=owner)
        if pd:
            ps = _sector_row(conn, pd, level, code, owner=owner)
            if ps:
                d_weight = s["share"] - ps["share"]
    row = {"date": ds, "level": level, "code": code,
           "name": s["name"] or meta.get("name"),
           "amv": _amv_int(s["amv"]), "weight": _weight_int(s["share"]),
           "rank": s["rank"], "d_weight": _weight_int(d_weight), "top": []}
    if with_top and level == "L2" and code != "BK9999":
        row["top"] = _top_of_sector(conn, ds, code, top_n, owner=owner)
    return row


def _top_set(conn: Any, ds: Optional[str], level: str, n: int, owner: Any = None) -> set:
    if not ds:
        return set()
    rows = _fetch(conn, "SELECT code, share FROM sector_daily WHERE date=? AND level=?",
                  (ds, level), owner=owner)
    meta = _meta_map(conn, level, owner=owner)
    pd = _prev_date(conn, ds, n, owner=owner)
    prev_weight = {r["code"]: r["share"] for r in _fetch(
        conn, "SELECT code, share FROM sector_daily WHERE date=? AND level=?", (pd, level), owner=owner,
    )} if pd else {}
    pool = []
    for r in rows:
        if meta.get(r["code"], {}).get("exclude"):
            continue
        if r["share"] is None or r["code"] not in prev_weight:
            continue
        pool.append((r["code"], r["share"] - prev_weight[r["code"]]))
    pool.sort(key=lambda x: -x[1])
    return {c for c, _ in pool[:_top_k(len(pool))]}


def _is_sim_replay(ctx: Any) -> bool:
    """当前是否处于时光机回放态（实盘与未注入 sim 时返回 False）。"""
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _sim_scope(ctx: Any, granularity: str = "daily") -> str:
    """缓存隔离键：实盘恒 `""`，回放态返回 `ctx.sim.cache_scope(granularity)`。"""
    if not _is_sim_replay(ctx):
        return ""
    sim = getattr(ctx, "sim", None)
    fn = getattr(sim, "cache_scope", None) if sim is not None else None
    if callable(fn):
        try:
            sc = str(fn(granularity) or "")
            return "" if sc == "live" else sc
        except Exception:  # noqa: BLE001
            pass
    c = get_sim_context()
    if granularity == "daily":
        return f"replay:d:{getattr(c, 'daily_watermark', '')}:r{int(bool(getattr(c, 'reveal', False)))}"
    return (
        f"replay:{getattr(c, 'session_id', '')}:{getattr(c, 'as_of_date', '')}:"
        f"{getattr(c, 'as_of_time', '') or '15:00:00'}:w{getattr(c, 'daily_watermark', '')}:"
        f"r{int(bool(getattr(c, 'reveal', False)))}"
    )


def _sim_now(ctx: Any = None) -> _dt.datetime:
    """虚拟时钟当前时刻：实盘态 100% 等价于 `datetime.now()`。"""
    if ctx is not None and _is_sim_replay(ctx):
        sim = getattr(ctx, "sim", None)
        fn = getattr(sim, "effective_now", None) if sim is not None else None
        if callable(fn):
            try:
                dt = fn()
                if isinstance(dt, _dt.datetime):
                    return dt
            except Exception:  # noqa: BLE001
                pass
    if is_replay():
        c = get_sim_context()
        d8 = str(getattr(c, "as_of_date", "") or "")
        hms = str(getattr(c, "as_of_time", "") or "") or "15:00:00"
        if len(d8) == 8 and d8.isdigit():
            try:
                return _dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
            except ValueError:
                pass
    return _dt.datetime.now()


def _is_postclose(ctx: Any) -> bool:
    if _is_sim_replay(ctx):
        return False
    try:
        return bool(ctx.trade_clock.postclose())
    except Exception:  # noqa: BLE001
        return False


def _flow_disk_key(period: int, level: Optional[str]) -> str:
    return "p%s|%s" % (period, (level or "ALL").upper())


def _recent_disk_key(level: str, days: int) -> str:
    return "%s|%s" % (level.upper(), days)


def _flow_has_data(out: Any) -> bool:
    if not isinstance(out, dict) or "error" in out:
        return False
    return any(isinstance(out.get(k), dict) and bool(out[k])
               for k in ("flow_calc", "amv_pct", "real_pct", "bull"))


def _recent_has_data(out: Any) -> bool:
    return (isinstance(out, dict) and "error" not in out
            and bool(out.get("dates")) and bool(out.get("codes")))


def _disk_cache_get(ctx: Any, disk_name: str, dk: str, ds: str, stamp: str) -> Optional[Dict[str, Any]]:
    if not stamp:
        return None
    try:
        doc = ctx.cache_read(disk_name)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("version") != stamp or doc.get("date") != ds:
        return None
    items = doc.get("items")
    if not isinstance(items, dict):
        return None
    hit = items.get(dk)
    return hit if isinstance(hit, dict) else None


def _disk_cache_put(ctx: Any, disk_name: str, dk: str, ds: str, stamp: str,
                    out: Dict[str, Any], has_data_fn: Any) -> None:
    if not stamp or not has_data_fn(out):
        return
    try:
        doc = ctx.cache_read(disk_name)
    except Exception:  # noqa: BLE001
        doc = None
    if (not isinstance(doc, dict) or doc.get("version") != stamp
            or doc.get("date") != ds or not isinstance(doc.get("items"), dict)):
        doc = {"version": stamp, "date": ds, "items": {}}
    doc = dict(doc)
    items = dict(doc["items"])
    items[dk] = out
    doc["items"] = items
    try:
        ctx.cache_write(disk_name, doc)
    except Exception:  # noqa: BLE001
        pass


def _flow_disk_get(ctx: Any, dk: str, ds: str, stamp: str) -> Optional[Dict[str, Any]]:
    return _disk_cache_get(ctx, _FLOW_DISK_NAME, dk, ds, stamp)


def _flow_disk_put(ctx: Any, dk: str, ds: str, stamp: str, out: Dict[str, Any]) -> None:
    _disk_cache_put(ctx, _FLOW_DISK_NAME, dk, ds, stamp, out, _flow_has_data)
