# -*- coding: utf-8 -*-
"""amv 研究页缓存、落盘与基础序列辅助。"""
from __future__ import annotations

import contextlib
import os
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import paths as core_paths

RS_TTL = 120.0
RS_TTL_LIVE = 20.0
RS_MEMBER_CAP = 100
RS_ALL_CAP = 300
RS_DAYS_MIN, RS_DAYS_MAX = 12, 60
RS_DAYS_DEFAULT = 30
RS_PREHEAT = 11
RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD = 100.0, 26.0, 2.0
RS_LEVELS = ("L2", "L3", "CONCEPT")
RS_LEVEL_LABEL = {"L2": "同花顺二级", "L3": "同花顺三级", "CONCEPT": "自建"}
RS_BJ_PREFIXES = ("92", "43", "83", "87", "88")

_RS_CACHE: Dict[tuple, Tuple[float, Any]] = {}
_RS_CACHE_LOCK = threading.Lock()
_RS_CACHE_MAX = 24
_CUSTOM_CODE_FN: List[Any] = []
_RS_DISK_NAME = "amv_research"
_RS_DISK_DBS = ("amv_board.db", "ths_board.db")


def _cache_box(owner: Any = None) -> Tuple[Dict[tuple, Tuple[float, Any]], threading.Lock, int]:
    if owner is None:
        return _RS_CACHE, _RS_CACHE_LOCK, _RS_CACHE_MAX
    return (
        getattr(owner, "_RS_CACHE", _RS_CACHE),
        getattr(owner, "_RS_CACHE_LOCK", _RS_CACHE_LOCK),
        int(getattr(owner, "_RS_CACHE_MAX", _RS_CACHE_MAX)),
    )


def _rs_is_bj(code: Any) -> bool:
    return str(code)[:2] in RS_BJ_PREFIXES


def _is_custom_board(code: Any) -> bool:
    with _RS_CACHE_LOCK:
        cached_fn = _CUSTOM_CODE_FN[0] if _CUSTOM_CODE_FN else ...
    if cached_fn is ...:
        import importlib.util  # noqa: PLC0415
        p = str(core_paths.SUMMER_TOOLS_DIR / "ths_board_pool.py")
        fn = None
        if os.path.exists(p):
            spec = importlib.util.spec_from_file_location("_pv_ths_board_pool", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            fn = m.is_custom_code
        with _RS_CACHE_LOCK:
            if not _CUSTOM_CODE_FN:
                _CUSTOM_CODE_FN.append(fn)
            cached_fn = _CUSTOM_CODE_FN[0]
    return True if cached_fn is None else cached_fn(code)


def _rs_cache_get(key: tuple, ttl: float, owner: Any = None) -> Optional[Any]:
    cache, lock, _ = _cache_box(owner)
    with lock:
        hit = cache.get(key)
    if hit and (time.time() - hit[0]) < ttl:
        return hit[1]
    return None


def _rs_cache_put(key: tuple, value: Any, owner: Any = None) -> None:
    cache, lock, cmax = _cache_box(owner)
    with lock:
        cache[key] = (time.time(), value)
        if len(cache) > cmax:
            for k in list(cache)[:-cmax]:
                cache.pop(k, None)


def _rs_disk_version(ctx: Any) -> str:
    parts: List[str] = []
    for name in _RS_DISK_DBS:
        try:
            conn = ctx.db_read(name)
        except Exception:  # noqa: BLE001
            return ""
        try:
            rows = conn.execute("PRAGMA database_list").fetchall()
        except Exception:  # noqa: BLE001
            return ""
        finally:
            with contextlib.suppress(Exception):
                conn.close()
        p = str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""
        if not p:
            return ""
        try:
            st = os.stat(p)
        except OSError:
            return ""
        parts.append("%s:%d:%d" % (name, st.st_mtime_ns, st.st_size))
    return "|".join(parts)


def _rs_disk_key(key: tuple) -> str:
    return "|".join(str(x) for x in key)


def _rs_db_latest(ctx: Any) -> str:
    try:
        conn = ctx.db_read("amv_board.db")
    except Exception:  # noqa: BLE001
        return ""
    try:
        row = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()
        return str(row[0]) if row and row[0] else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        with contextlib.suppress(Exception):
            conn.close()


def _rs_disk_get(ctx: Any, key: tuple, version: str) -> Optional[Dict[str, Any]]:
    if not version:
        return None
    try:
        doc = ctx.cache_read(_RS_DISK_NAME)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("version") != version:
        return None
    items = doc.get("items")
    if not isinstance(items, dict):
        return None
    hit = items.get(_rs_disk_key(key))
    if not isinstance(hit, dict):
        return None
    if str(hit.get("asof") or "") != _rs_db_latest(ctx):
        return None
    return hit


def _rs_disk_put(ctx: Any, key: tuple, version: str, payload: Dict[str, Any]) -> None:
    if not version:
        return
    try:
        doc = ctx.cache_read(_RS_DISK_NAME)
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict) or doc.get("version") != version or not isinstance(doc.get("items"), dict):
        doc = {"version": version, "items": {}}
    doc["items"][_rs_disk_key(key)] = payload
    try:
        ctx.cache_write(_RS_DISK_NAME, doc)
    except Exception:  # noqa: BLE001
        pass


def _rs_pool(ctx: Any, level: str) -> Tuple[Dict[str, str], Dict[str, List[str]], str]:
    names: Dict[str, str] = {}
    members: Dict[str, List[str]] = {}
    conn = ctx.db_read("ths_board.db")
    try:
        if level == "CONCEPT":
            names = {str(c): n for c, n in conn.execute("SELECT code,name FROM concept")
                     if _is_custom_board(str(c))}
            for c, s in conn.execute("SELECT concept_code, stock FROM concept_member"):
                if str(c) in names:
                    members.setdefault(str(c), []).append(str(s))
            return names, members, RS_LEVEL_LABEL["CONCEPT"]
        sw = 3 if level == "L3" else 2
        names = {str(c): n for c, n in conn.execute(
            "SELECT code,name FROM board WHERE sw_level=?", (sw,))}
        for c, s in conn.execute(
            "SELECT m.board_code, m.stock FROM board_member m "
            "JOIN board b ON b.code=m.board_code WHERE b.sw_level=?", (sw,),
        ):
            if str(c) in names:
                members.setdefault(str(c), []).append(str(s))
    finally:
        with contextlib.suppress(Exception):
            conn.close()
    return names, members, RS_LEVEL_LABEL.get(level, RS_LEVEL_LABEL["L2"])


def _rs_ffill(vals: Sequence[Optional[float]]) -> List[float]:
    out: List[float] = []
    last = 0.0
    for v in vals:
        if v is None:
            out.append(last)
        else:
            last = float(v)
            out.append(last)
    return out


def _rs_spark(series: Sequence[Optional[float]],
              ma: Sequence[Optional[float]]) -> Optional[Dict[str, Any]]:
    n = len(series)
    pts = [v for v in series if v is not None] + [v for v in ma if v is not None]
    if len(pts) < 4:
        return None
    lo, hi = min(pts), max(pts)
    if hi <= lo:
        hi = lo + 1.0
    w, h, pad = RS_SPARK_W, RS_SPARK_H, RS_SPARK_PAD
    span = h - 2 * pad

    def X(i: int) -> int:
        return int(round(i / (n - 1) * w)) if n > 1 else 0

    def Y(v: float) -> int:
        return int(round(h - pad - (v - lo) / (hi - lo) * span))

    runs: List[Tuple[bool, List[Tuple[int, int]]]] = []
    brk = True
    for i, v in enumerate(series):
        if v is None:
            brk = True
            continue
        m = ma[i] if i < len(ma) else None
        if m is None:
            brk = True
            continue
        up = v >= m
        if not runs or runs[-1][0] != up:
            runs.append((up, [runs[-1][1][-1]] if (runs and not brk) else []))
        elif brk:
            runs.append((up, []))
        runs[-1][1].append((X(i), Y(v)))
        brk = False
    out = {"up": "", "dn": "", "ma": ""}
    for up, p in runs:
        if len(p) < 2:
            continue
        out["up" if up else "dn"] += "M" + "L".join("%d,%d" % xy for xy in p) + " "
    mpts = [(X(i), Y(v)) for i, v in enumerate(ma) if v is not None]
    if len(mpts) >= 2:
        out["ma"] = "M" + "L".join("%d,%d" % xy for xy in mpts)
    last = None
    for i in range(n - 1, -1, -1):
        if series[i] is not None and i < len(ma) and ma[i] is not None:
            last = (series[i], ma[i])
            break
    out["bias"] = round((last[0] / last[1] - 1.0) * 100, 2) if (last and last[1]) else None
    out["up_last"] = (last[0] >= last[1]) if last else None
    return out


def _rs_stale_for(level: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    cache, lock, _ = _cache_box(owner)
    best: Optional[Tuple[float, Dict[str, Any]]] = None
    with lock:
        items = list(cache.items())
    for k, v in items:
        if not (isinstance(k, tuple) and len(k) >= 5 and k[0] == level):
            continue
        if isinstance(v, tuple) and len(v) > 1 and isinstance(v[1], dict) and v[1].get("ok"):
            if best is None or v[0] > best[0]:
                best = (v[0], v[1])
    return best[1] if best else None
