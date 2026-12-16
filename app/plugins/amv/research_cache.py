# -*- coding: utf-8 -*-
"""amv 研究页缓存、落盘、回放水线与基础序列辅助。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.core import paths as core_paths
from app.core.contract import get_sim_context as _core_get_sim_context, is_replay as _core_is_replay

RS_TTL, RS_TTL_LIVE = 120.0, 20.0
RS_MEMBER_CAP, RS_ALL_CAP = 100, 300
RS_DAYS_MIN, RS_DAYS_MAX, RS_DAYS_DEFAULT, RS_PREHEAT = 12, 60, 30, 11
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
_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")


def _norm_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (_dt.datetime, _dt.date)):
        return value.strftime("%Y%m%d")
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return None
    d8 = "".join(m.groups())
    try:
        _dt.datetime.strptime(d8, "%Y%m%d")
        return d8
    except ValueError:
        return None


def _replay_info(ctx: Any) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    sim = getattr(ctx, "sim", None) if ctx is not None else None
    sim_ctx = None
    if sim is not None and callable(fn := getattr(sim, "current", None) or getattr(sim, "get_sim_context", None)):
        with contextlib.suppress(Exception):
            sim_ctx = fn()
    if sim_ctx is None:
        with contextlib.suppress(Exception):
            sim_ctx = _core_get_sim_context()
    in_rep = bool(sim_ctx and getattr(sim_ctx, "mode", None) == "replay")
    if not in_rep:
        with contextlib.suppress(Exception):
            in_rep = bool(_core_is_replay())
    if not in_rep or sim_ctx is None:
        return False, None, None, None
    d8 = _norm_date8(getattr(sim_ctx, "as_of_date", None))
    w8 = _norm_date8(getattr(sim_ctx, "daily_watermark", None)) or d8
    fmt = lambda s: f"{s[:4]}-{s[4:6]}-{s[6:8]}" if s else None
    return True, fmt(w8), fmt(d8) or fmt(w8), str(getattr(sim_ctx, "as_of_time", None) or "15:00:00").strip()[:5]


def _cache_box(owner: Any = None) -> Tuple[Dict[tuple, Tuple[float, Any]], threading.Lock, int]:
    if owner is None:
        return _RS_CACHE, _RS_CACHE_LOCK, _RS_CACHE_MAX
    return (getattr(owner, "_RS_CACHE", _RS_CACHE), getattr(owner, "_RS_CACHE_LOCK", _RS_CACHE_LOCK), int(getattr(owner, "_RS_CACHE_MAX", _RS_CACHE_MAX)))


def _rs_is_bj(code: Any) -> bool:
    return str(code)[:2] in RS_BJ_PREFIXES


def _is_custom_board(code: Any) -> bool:
    with _RS_CACHE_LOCK:
        cached_fn = _CUSTOM_CODE_FN[0] if _CUSTOM_CODE_FN else ...
    if cached_fn is ...:
        import importlib.util  # noqa: PLC0415
        p, fn = str(core_paths.SUMMER_TOOLS_DIR / "ths_board_pool.py"), None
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
    return hit[1] if (hit and (time.time() - hit[0]) < ttl) else None


def _rs_cache_put(key: tuple, value: Any, owner: Any = None) -> None:
    cache, lock, cmax = _cache_box(owner)
    with lock:
        cache[key] = (time.time(), value)
        for k in list(cache)[:-cmax]:
            cache.pop(k, None)


def _rs_disk_version(ctx: Any) -> str:
    parts: List[str] = []
    for name in _RS_DISK_DBS:
        try:
            with contextlib.closing(ctx.db_read(name)) as conn:
                rows = conn.execute("PRAGMA database_list").fetchall()
            if not (p := str(rows[0][2]) if rows and len(rows[0]) >= 3 else ""):
                return ""
            st = os.stat(p)
            parts.append(f"{name}:{st.st_mtime_ns}:{st.st_size}")
        except Exception:  # noqa: BLE001
            return ""
    return "|".join(parts)


def _rs_disk_key(key: tuple) -> str:
    return "|".join(str(x) for x in key)


def _rs_db_latest(ctx: Any) -> str:
    try:
        with contextlib.closing(ctx.db_read("amv_board.db")) as conn:
            row = conn.execute("SELECT MAX(date) FROM stock_amv").fetchone()
            return str(row[0]) if row and row[0] else ""
    except Exception:  # noqa: BLE001
        return ""


def _rs_disk_get(ctx: Any, key: tuple, version: str) -> Optional[Dict[str, Any]]:
    if not version:
        return None
    try:
        doc = ctx.cache_read(_RS_DISK_NAME)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("version") != version or not isinstance(doc.get("items"), dict):
        return None
    hit = doc["items"].get(_rs_disk_key(key))
    return hit if (isinstance(hit, dict) and str(hit.get("asof") or "") == _rs_db_latest(ctx)) else None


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
    with contextlib.suppress(Exception):
        ctx.cache_write(_RS_DISK_NAME, doc)


def _rs_pool(ctx: Any, level: str) -> Tuple[Dict[str, str], Dict[str, List[str]], str]:
    members: Dict[str, List[str]] = {}
    with contextlib.closing(ctx.db_read("ths_board.db")) as conn:
        if level == "CONCEPT":
            names = {str(c): n for c, n in conn.execute("SELECT code,name FROM concept") if _is_custom_board(str(c))}
            rows = conn.execute("SELECT concept_code, stock FROM concept_member")
        else:
            sw = 3 if level == "L3" else 2
            names = {str(c): n for c, n in conn.execute("SELECT code,name FROM board WHERE sw_level=?", (sw,))}
            rows = conn.execute("SELECT m.board_code, m.stock FROM board_member m JOIN board b ON b.code=m.board_code WHERE b.sw_level=?", (sw,))
        for c, s in rows:
            if (cs := str(c)) in names:
                members.setdefault(cs, []).append(str(s))
    return names, members, RS_LEVEL_LABEL.get(level, RS_LEVEL_LABEL["L2"])


def _rs_ffill(vals: Sequence[Optional[float]]) -> List[float]:
    out, last = [], 0.0
    for v in vals:
        if v is not None:
            last = float(v)
        out.append(last)
    return out


def _rs_spark(series: Sequence[Optional[float]], ma: Sequence[Optional[float]]) -> Optional[Dict[str, Any]]:
    n = len(series)
    pts = [v for v in series if v is not None] + [v for v in ma if v is not None]
    if len(pts) < 4:
        return None
    lo, hi = min(pts), max(pts)
    hi = hi if hi > lo else lo + 1.0
    span = RS_SPARK_H - 2 * RS_SPARK_PAD
    X = lambda i: int(round(i / (n - 1) * RS_SPARK_W)) if n > 1 else 0
    Y = lambda v: int(round(RS_SPARK_H - RS_SPARK_PAD - (v - lo) / (hi - lo) * span))
    runs: List[Tuple[bool, List[Tuple[int, int]]]] = []
    brk = True
    for i, v in enumerate(series):
        m = ma[i] if (v is not None and i < len(ma)) else None
        if v is None or m is None:
            brk = True
            continue
        up = v >= m
        if not runs or runs[-1][0] != up:
            runs.append((up, [runs[-1][1][-1]] if (runs and not brk) else []))
        elif brk:
            runs.append((up, []))
        runs[-1][1].append((X(i), Y(v)))
        brk = False
    out: Dict[str, Any] = {"up": "", "dn": "", "ma": ""}
    for up, p in runs:
        if len(p) >= 2:
            out["up" if up else "dn"] += "M" + "L".join(f"{x},{y}" for x, y in p) + " "
    if len(mpts := [(X(i), Y(v)) for i, v in enumerate(ma) if v is not None]) >= 2:
        out["ma"] = "M" + "L".join(f"{x},{y}" for x, y in mpts)
    last = next(((series[i], ma[i]) for i in range(n - 1, -1, -1) if series[i] is not None and i < len(ma) and ma[i] is not None), None)
    out["bias"] = round((last[0] / last[1] - 1.0) * 100, 2) if (last and last[1]) else None
    out["up_last"] = (last[0] >= last[1]) if last else None
    return out


def _rs_stale_for(level: str, owner: Any = None) -> Optional[Dict[str, Any]]:
    cache, lock, _ = _cache_box(owner)
    with lock:
        items = list(cache.items())
    valid = [(v[0], v[1]) for k, v in items if isinstance(k, tuple) and len(k) >= 5 and k[0] == level and isinstance(v, tuple) and len(v) > 1 and isinstance(v[1], dict) and v[1].get("ok")]
    return max(valid, key=lambda t: t[0])[1] if valid else None
