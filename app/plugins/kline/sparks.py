# -*- coding: utf-8 -*-
"""kline 多票 spark 序列与四态/多空背景带（/api/kline_sparks & /api/kline_bg）。"""
from __future__ import annotations

import copy
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")
_glb = _C._glb
_db_conn = _C._db_conn
_rows = _C._rows
_yellow_white = _C._yellow_white
_is_broad_index = _C._is_broad_index
AMV_DB = _C.AMV_DB
THS_DB = _C.THS_DB
KLINE_PERIODS = _C.KLINE_PERIODS
YELLOW_WARMUP = _C.YELLOW_WARMUP
KLINE_BG_MAX_DAYS = _C.KLINE_BG_MAX_DAYS

SPARKS_TTL = 120.0
SPARKS_CACHE_KEEP = 16
SPARKS_MAX_CODES = 120
SPARKS_VERSION = "kline-sparks-v1"
_SPARKS_DISK = "kline_sparks"
_SPARKS_DISK_KEEP = 8
_LOCAL_SPARKS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def _cache_store(owner: Any) -> Dict[str, Tuple[float, Dict[str, Any]]]:
    store = getattr(owner, "_sparks_cache", None)
    return store if isinstance(store, dict) else _LOCAL_SPARKS_CACHE


def _sparks_cache_get(key: str, *, owner: Any = None) -> Optional[Dict[str, Any]]:
    cache = _cache_store(owner)
    hit = cache.get(key)
    if not hit:
        return None
    if (time.monotonic() - hit[0]) >= SPARKS_TTL:
        cache.pop(key, None)
        return None
    return hit[1]


def _sparks_cache_put(key: str, payload: Dict[str, Any], *, owner: Any = None) -> None:
    cache = _cache_store(owner)
    now = time.monotonic()
    if len(cache) >= SPARKS_CACHE_KEEP:
        oldest = min(cache.items(), key=lambda kv: kv[1][0])[0]
        cache.pop(oldest, None)
    cache[key] = (now, payload)


def _sparks_disk_get(ctx: Any, key: str, expected8: str) -> Optional[Dict[str, Any]]:
    if not expected8:
        return None
    try:
        doc = ctx.cache_read(_SPARKS_DISK)
    except Exception:  # noqa: BLE001
        return None
    if (not isinstance(doc, dict) or doc.get("version") != SPARKS_VERSION
            or str(doc.get("date8") or "") != expected8):
        return None
    items = doc.get("items")
    hit = items.get(key) if isinstance(items, dict) else None
    if not isinstance(hit, dict) or not hit.get("items"):
        return None
    return hit if str(hit.get("asof") or "") == expected8 else None


def _sparks_disk_put(ctx: Any, key: str, expected8: str, payload: Dict[str, Any]) -> None:
    if not expected8 or not payload.get("items") or str(payload.get("asof") or "") != expected8:
        return
    try:
        doc = ctx.cache_read(_SPARKS_DISK)
    except Exception:  # noqa: BLE001
        doc = None
    if (not isinstance(doc, dict) or doc.get("version") != SPARKS_VERSION
            or str(doc.get("date8") or "") != expected8
            or not isinstance(doc.get("items"), dict)):
        doc = {"version": SPARKS_VERSION, "date8": expected8, "items": {}}
    items = dict(doc["items"])
    items[key] = payload
    if len(items) > _SPARKS_DISK_KEEP:
        items = {key: payload}
    try:
        ctx.cache_write(_SPARKS_DISK, {"version": SPARKS_VERSION, "date8": expected8, "items": items})
    except Exception:  # noqa: BLE001
        pass


def _amv_maps_bulk(ctx: Any, codes: Sequence[str], dates8: Sequence[str]) -> Dict[str, Dict[str, float]]:
    if not dates8:
        return {}

    def _d(x: str) -> str:
        s = str(x)
        return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) == 8 else s

    lo, hi = _d(min(dates8)), _d(max(dates8))
    full_codes = sorted({str(c) for c in codes if "." in str(c)})
    code6s = sorted({str(c).split(".")[0] for c in codes})
    out: Dict[str, Dict[str, float]] = {}
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            if full_codes:
                marks = ",".join("?" * len(full_codes))
                for code, d, amv in _rows(
                    conn, f"SELECT code, date, amv FROM sector_daily WHERE level='INDEX' AND code IN ({marks}) AND date>=? AND date<=?",
                    tuple(full_codes) + (lo, hi),
                ):
                    if amv is not None:
                        out.setdefault(str(code), {})[str(d).replace("-", "")] = float(amv)
            if code6s:
                marks = ",".join("?" * len(code6s))
                for stk, d, amv in _rows(
                    conn, f"SELECT stock, date, amv FROM stock_amv WHERE stock IN ({marks}) AND date>=? AND date<=?",
                    tuple(code6s) + (lo, hi),
                ):
                    if amv is not None:
                        out.setdefault(str(stk), {})[str(d).replace("-", "")] = float(amv)
    except Exception:  # noqa: BLE001
        return out
    return out


def _sparks_ratio(v: Any, dec: int) -> Optional[float]:
    try:
        return round(float(v), dec)
    except (TypeError, ValueError):
        return None


def build_kline_sparks(ctx: Any, codes: Sequence[str], tail: Any = 45,
                       limit: Any = 160, *, ohlcv: Any = False, owner: Any = None) -> Dict[str, Any]:
    lim = max(8, min(1000, int(limit or 160)))
    tl = max(2, min(lim, int(tail or 45)))
    want_ohlcv = bool(int(ohlcv)) if isinstance(ohlcv, str) and ohlcv.strip().isdigit() else bool(ohlcv)
    want: List[str] = []
    seen: set = set()
    for raw in codes:
        code = str(raw or "").strip()
        if code and code not in seen:
            seen.add(code)
            want.append(code)
            if len(want) >= SPARKS_MAX_CODES:
                break
    if not want:
        raise HTTPException(status_code=400, detail="codes 不能为空")

    sim_scope = _C._sim_scope(ctx, "stream")
    key_parts = [f"{tl}", f"{lim}", "1" if want_ohlcv else "0"] + sorted(want)
    if sim_scope:
        key_parts.insert(0, sim_scope)
    key = "|".join(key_parts)
    cached = _sparks_cache_get(key, owner=owner)
    if cached is not None:
        return copy.deepcopy(cached)

    has_global = any(_GB.is_global_kline_code(ctx, c) for c in want)
    expected8 = ""
    if not sim_scope and not has_global:
        try:
            if ctx.trade_clock.postclose():
                expected8 = str(ctx.trade_clock.expected_data_date8() or "")
                disk = _sparks_disk_get(ctx, key, expected8)
                if disk is not None:
                    _sparks_cache_put(key, disk, owner=owner)
                    return copy.deepcopy(disk)
        except Exception:  # noqa: BLE001
            expected8 = ""

    raws: Dict[str, List[Dict[str, Any]]] = {}
    global_items: Dict[str, Any] = {}
    in_replay = bool(sim_scope)
    for code in want:
        if _GB.is_global_kline_code(ctx, code):
            g_entry = _GB.build_global_sparks_entry(ctx, code, tl, lim, want_ohlcv)
            if g_entry is not None:
                global_items[code] = g_entry
            continue
        try:
            glb = _glb(ctx, code)
        except HTTPException:
            continue
        if in_replay:
            canon = _C._to_ts(ctx, code) or code
            sim_hit = _LD._local_daily_with_topup(ctx, canon, glb, KLINE_PERIODS["d"], lim + YELLOW_WARMUP, "qfq")
            bars = sim_hit[0] if sim_hit is not None else []
        else:
            bars = _LD._latest_bars(ctx, glb, KLINE_PERIODS["d"], lim + YELLOW_WARMUP, "qfq")
        if bars:
            raws[code] = bars

    windows: Dict[str, Dict[str, Any]] = {}
    for code, bars in raws.items():
        closes = [float(b["c"]) for b in bars]
        cut = bars[-lim:] if len(bars) > lim else bars
        yw = _yellow_white(ctx, closes)
        if yw is not None:
            yellow = list(yw[0][-len(cut):]) if len(bars) > lim else list(yw[0])
            white = list(yw[1][-len(cut):]) if len(bars) > lim else list(yw[1])
        else:
            yellow, white = [None] * len(cut), [None] * len(cut)
        windows[code] = {"bars": cut, "yellow": yellow, "white": white}

    dates: List[str] = []
    for w in windows.values():
        bs = w["bars"]
        dates.extend((str(bs[0]["t"])[:8], str(bs[-1]["t"])[:8]))
    amv_all = _amv_maps_bulk(ctx, list(windows), dates)

    items: Dict[str, Any] = {}
    last_t: Optional[str] = None
    for code, g_item in global_items.items():
        items[code] = g_item
        gt = g_item.get("t")
        if gt and (last_t is None or str(gt) > last_t):
            last_t = str(gt)
    for code, w in windows.items():
        bars_full = w["bars"]
        bars = bars_full[-tl:]
        amv_map = amv_all.get(code) or amv_all.get(code.split(".")[0]) or {}
        amv_full = _D._amv_series_out(ctx, bars_full, amv_map) if bars_full else []
        amv3 = amv_full[-tl:] if amv_full else []
        n = len(bars)
        a_s, m_s, aw_s = [None] * n, [None] * n, [None] * n
        for i, a in enumerate(amv3):
            if i < n and a:
                a_s[i], m_s[i], aw_s[i] = a[0], a[1], a[2]
        t_last = str(bars[-1]["t"])[:8] if bars else None
        item: Dict[str, Any] = {
            "t": t_last,
            "c": [_sparks_ratio(b["c"], 3) for b in bars],
            "y": [None if v is None else round(float(v), 3) for v in w["yellow"][-tl:]],
            "w": [None if v is None else round(float(v), 3) for v in w["white"][-tl:]],
            "a": a_s, "m": m_s, "aw": aw_s,
        }
        if want_ohlcv:
            item["o"] = [_sparks_ratio(b.get("o"), 3) for b in bars]
            item["h"] = [_sparks_ratio(b.get("h"), 3) for b in bars]
            item["l"] = [_sparks_ratio(b.get("l"), 3) for b in bars]
            item["v"] = [_sparks_ratio(b.get("v"), 3) for b in bars]
        items[code] = item
        if t_last and (last_t is None or t_last > last_t):
            last_t = t_last

    payload: Dict[str, Any] = {
        "version": SPARKS_VERSION, "asof": last_t,
        "n": len(items), "tail": tl, "limit": lim, "items": items,
    }
    _sparks_cache_put(key, payload, owner=owner)
    if expected8:
        _sparks_disk_put(ctx, key, expected8, payload)
    return copy.deepcopy(payload)


def build_kline_bg(ctx: Any, ts_code: str, mode: str = "l2") -> Dict[str, Any]:
    m = str(mode or "l2").strip().lower()
    if m not in ("l2", "l3", "stock"):
        raise HTTPException(status_code=400, detail="mode 需为 l2 / l3 / stock")
    raw = str(ts_code or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="ts_code 不能为空")
    if _GB.is_global_kline_code(ctx, raw):
        spec = _GB.resolve_global(ctx, raw) or {}
        return {
            "mode": m,
            "code": str(spec.get("code") or raw),
            "name": str(spec.get("name") or raw),
            "level": None,
            "items": {},
            "reason": "外盘指数无 A 股板块/AMV背景带",
        }

    code: Optional[str] = None
    name = ""
    level: Optional[int] = None
    reason = ""
    states: List[Any] = []
    dates: List[str] = []

    if m in ("l2", "l3"):
        want = 2 if m == "l2" else 3
        if raw.upper().endswith(".TI"):
            try:
                with _db_conn(ctx, THS_DB) as conn:
                    row = _rows(conn, "SELECT name, sw_level FROM board WHERE code=?", (raw.upper(),))
            except Exception:  # noqa: BLE001
                row = []
            if not row:
                reason = "未知板块代码"
            elif row[0][1] is None:
                reason = "该板块无层级标记"
            elif int(row[0][1]) != want:
                reason = "该板块为 %s 级，与所选 %d 级不符" % (row[0][1], want)
            else:
                code, name, level = raw.upper(), row[0][0], int(row[0][1])
        else:
            stk = raw.split(".")[0]
            row = []
            if _is_broad_index(ctx, raw):
                reason = "指数无行业板块归属"
            else:
                try:
                    with _db_conn(ctx, THS_DB) as conn:
                        row = _rows(conn,
                                    "SELECT b.code,b.name,b.sw_level FROM board_member mb "
                                    "JOIN board b ON b.code=mb.board_code "
                                    "WHERE mb.stock=? AND b.sw_level=?", (stk, want))
                except Exception:  # noqa: BLE001
                    row = []
            if row:
                code, name, level = row[0][0], row[0][1], int(row[0][2])
            else:
                reason = "该股无此层级板块归属"
        if code:
            lvl = "L2" if m == "l2" else "L3"
            try:
                with _db_conn(ctx, AMV_DB) as conn:
                    rs = _rows(conn, "SELECT date,amv FROM sector_daily "
                                     "WHERE level=? AND code=? ORDER BY date", (lvl, code))
            except Exception:  # noqa: BLE001
                rs = []
            dates = [str(r[0]) for r in rs]
            vals = [float(r[1]) if r[1] is not None else None for r in rs]
            if vals:
                try:
                    states = list(ctx.lib("amv_regime").compute_regime(dates, vals)["state"])
                except Exception:  # noqa: BLE001
                    states = []
    else:
        stk = raw.split(".")[0]
        code = stk
        nm: Any = None
        if _is_broad_index(ctx, raw):
            rs: List[Any] = []
        else:
            jgetter = getattr(ctx, "json_read", None)
            if callable(jgetter):
                try:
                    sn_doc = jgetter("stock_names")
                    if isinstance(sn_doc, dict):
                        sn_map = sn_doc.get("names") if isinstance(sn_doc.get("names"), dict) else sn_doc
                        etf_map = sn_doc.get("etfs") if isinstance(sn_doc.get("etfs"), dict) else {}
                        found_nm = sn_map.get(stk) or sn_map.get(raw.upper()) or etf_map.get(stk) or etf_map.get(raw.upper())
                        if found_nm:
                            name = str(found_nm)
                except Exception:  # noqa: BLE001
                    pass
            try:
                with _db_conn(ctx, AMV_DB) as conn:
                    rs = _rows(conn, "SELECT date,amv FROM stock_amv WHERE stock=? ORDER BY date", (stk,))
                    if not name:
                        nm = _rows(conn, "SELECT stock_name FROM stock_top WHERE stock_code=? ORDER BY date DESC LIMIT 1", (stk,))
            except Exception:  # noqa: BLE001
                rs = []
        dates = [str(r[0]) for r in rs]
        vals = [float(r[1]) if r[1] is not None else None for r in rs]
        if vals:
            try:
                states = list(ctx.lib("amv_regime").stock_state_series(vals))
            except Exception:  # noqa: BLE001
                states = []
        if nm:
            name = nm[0][0]

    items: Dict[str, Any] = {}
    if states:
        for d, s in zip(dates, states):
            if s:
                items[str(d).replace("-", "")] = s
    if len(items) > KLINE_BG_MAX_DAYS:
        items = dict(list(items.items())[-KLINE_BG_MAX_DAYS:])
    return {"mode": m, "code": code, "name": name, "level": level, "items": items, "reason": reason}
