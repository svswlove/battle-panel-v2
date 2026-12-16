# -*- coding: utf-8 -*-
"""kline 多票 spark 序列与四态/多空背景带（/api/kline_sparks & /api/kline_bg）。"""
from __future__ import annotations

import copy, time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C = load_sibling_module(__file__, __package__ or "", "kline", "common")
_GB = load_sibling_module(__file__, __package__ or "", "kline", "global_bars")
_LD = load_sibling_module(__file__, __package__ or "", "kline", "local_daily")
_D = load_sibling_module(__file__, __package__ or "", "kline", "daily")
_glb, _db_conn, _rows = _C._glb, _C._db_conn, _C._rows
_yellow_white, _is_broad_index = _C._yellow_white, _C._is_broad_index
AMV_DB, THS_DB = _C.AMV_DB, _C.THS_DB
KLINE_PERIODS, YELLOW_WARMUP, KLINE_BG_MAX_DAYS = _C.KLINE_PERIODS, _C.YELLOW_WARMUP, _C.KLINE_BG_MAX_DAYS

SPARKS_TTL, SPARKS_CACHE_KEEP, SPARKS_MAX_CODES = 120.0, 16, 120
SPARKS_VERSION, _SPARKS_DISK, _SPARKS_DISK_KEEP = "kline-sparks-v1", "kline_sparks", 8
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
    if len(cache) >= SPARKS_CACHE_KEEP:
        cache.pop(min(cache.items(), key=lambda kv: kv[1][0])[0], None)
    cache[key] = (time.monotonic(), payload)

def _sparks_disk_get(ctx: Any, key: str, expected8: str) -> Optional[Dict[str, Any]]:
    if not expected8:
        return None
    try:
        doc = ctx.cache_read(_SPARKS_DISK)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(doc, dict) or doc.get("version") != SPARKS_VERSION or str(doc.get("date8") or "") != expected8:
        return None
    hit = (doc.get("items") or {}).get(key) if isinstance(doc.get("items"), dict) else None
    return hit if (isinstance(hit, dict) and hit.get("items") and str(hit.get("asof") or "") == expected8) else None

def _sparks_disk_put(ctx: Any, key: str, expected8: str, payload: Dict[str, Any]) -> None:
    if not expected8 or not payload.get("items") or str(payload.get("asof") or "") != expected8:
        return
    try:
        doc = ctx.cache_read(_SPARKS_DISK)
    except Exception:  # noqa: BLE001
        doc = None
    if not isinstance(doc, dict) or doc.get("version") != SPARKS_VERSION or str(doc.get("date8") or "") != expected8 or not isinstance(doc.get("items"), dict):
        items: Dict[str, Any] = {}
    else:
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
    _d = lambda x: f"{x[:4]}-{x[4:6]}-{x[6:8]}" if len(x := str(x)) == 8 else x
    lo, hi = _d(min(dates8)), _d(max(dates8))
    full_codes = sorted({str(c) for c in codes if "." in str(c)})
    code6s = sorted({str(c).split(".")[0] for c in codes})
    out: Dict[str, Dict[str, float]] = {}
    try:
        with _db_conn(ctx, AMV_DB) as conn:
            for col, tbl, cond, grp in (
                ("code", "sector_daily", "level='INDEX' AND code", full_codes),
                ("stock", "stock_amv", "stock", code6s),
            ):
                if grp:
                    marks = ",".join("?" * len(grp))
                    for k, d, amv in _rows(conn, f"SELECT {col}, date, amv FROM {tbl} WHERE {cond} IN ({marks}) AND date>=? AND date<=?", tuple(grp) + (lo, hi)):
                        if amv is not None:
                            out.setdefault(str(k), {})[str(d).replace("-", "")] = float(amv)
    except Exception:  # noqa: BLE001
        return out
    return out

def _sparks_ratio(v: Any, dec: int) -> Optional[float]:
    try:
        return round(float(v), dec)
    except (TypeError, ValueError):
        return None

def build_kline_sparks(ctx: Any, codes: Sequence[str], tail: Any = 45, limit: Any = 160, *, ohlcv: Any = False, owner: Any = None) -> Dict[str, Any]:
    lim = max(8, min(1000, int(limit or 160)))
    tl = max(2, min(lim, int(tail or 45)))
    want_ohlcv = bool(int(ohlcv)) if isinstance(ohlcv, str) and ohlcv.strip().isdigit() else bool(ohlcv)
    want = list(dict.fromkeys(c for raw in codes if (c := str(raw or "").strip())))[:SPARKS_MAX_CODES]
    if not want:
        raise HTTPException(status_code=400, detail="codes 不能为空")

    sim_scope = _C._sim_scope(ctx, "stream")
    key = "|".join(([sim_scope] if sim_scope else []) + [f"{tl}", f"{lim}", "1" if want_ohlcv else "0"] + sorted(want))
    if (cached := _sparks_cache_get(key, owner=owner)) is not None:
        return copy.deepcopy(cached)

    expected8 = ""
    if not sim_scope and not any(_GB.is_global_kline_code(ctx, c) for c in want):
        try:
            if ctx.trade_clock.postclose():
                expected8 = str(ctx.trade_clock.expected_data_date8() or "")
                if (disk := _sparks_disk_get(ctx, key, expected8)) is not None:
                    _sparks_cache_put(key, disk, owner=owner)
                    return copy.deepcopy(disk)
        except Exception:  # noqa: BLE001
            expected8 = ""

    raws: Dict[str, List[Dict[str, Any]]] = {}
    items: Dict[str, Any] = {}
    last_t: Optional[str] = None
    for code in want:
        if _GB.is_global_kline_code(ctx, code):
            if (g := _GB.build_global_sparks_entry(ctx, code, tl, lim, want_ohlcv)) is not None:
                items[code] = g
                if (gt := g.get("t")) and (last_t is None or str(gt) > last_t):
                    last_t = str(gt)
            continue
        try:
            glb = _glb(ctx, code)
        except HTTPException:
            continue
        if sim_scope:
            sim_hit = _LD._local_daily_with_topup(ctx, _C._to_ts(ctx, code) or code, glb, KLINE_PERIODS["d"], lim + YELLOW_WARMUP, "qfq")
            bars = sim_hit[0] if sim_hit is not None else []
        else:
            bars = _LD._latest_bars(ctx, glb, KLINE_PERIODS["d"], lim + YELLOW_WARMUP, "qfq")
        if bars:
            raws[code] = bars

    windows: Dict[str, Dict[str, Any]] = {}
    dates: List[str] = []
    for code, bars in raws.items():
        cut = bars[-lim:] if len(bars) > lim else bars
        yw = _yellow_white(ctx, [float(b["c"]) for b in bars])
        yellow = list(yw[0][-len(cut):]) if yw is not None else [None] * len(cut)
        white = list(yw[1][-len(cut):]) if yw is not None else [None] * len(cut)
        windows[code] = {"bars": cut, "yellow": yellow, "white": white}
        dates.extend((str(cut[0]["t"])[:8], str(cut[-1]["t"])[:8]))

    amv_all = _amv_maps_bulk(ctx, list(windows), dates)
    for code, w in windows.items():
        bars_full, bars = w["bars"], w["bars"][-tl:]
        amv_map = amv_all.get(code) or amv_all.get(code.split(".")[0]) or {}
        amv3 = (_D._amv_series_out(ctx, bars_full, amv_map) if bars_full else [])[-tl:]
        n = len(bars)
        a_s = [amv3[i][0] if (i < len(amv3) and amv3[i]) else None for i in range(n)]
        m_s = [amv3[i][1] if (i < len(amv3) and amv3[i]) else None for i in range(n)]
        aw_s = [amv3[i][2] if (i < len(amv3) and amv3[i]) else None for i in range(n)]
        t_last = str(bars[-1]["t"])[:8] if bars else None
        item: Dict[str, Any] = {
            "t": t_last, "c": [_sparks_ratio(b["c"], 3) for b in bars],
            "y": [None if v is None else round(float(v), 3) for v in w["yellow"][-tl:]],
            "w": [None if v is None else round(float(v), 3) for v in w["white"][-tl:]],
            "a": a_s, "m": m_s, "aw": aw_s,
        }
        if want_ohlcv:
            for k in ("o", "h", "l", "v"):
                item[k] = [_sparks_ratio(b.get(k), 3) for b in bars]
        items[code] = item
        if t_last and (last_t is None or t_last > last_t):
            last_t = t_last

    payload: Dict[str, Any] = {"version": SPARKS_VERSION, "asof": last_t, "n": len(items), "tail": tl, "limit": lim, "items": items}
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
        return {"mode": m, "code": str(spec.get("code") or raw), "name": str(spec.get("name") or raw), "level": None, "items": {}, "reason": "外盘指数无 A 股板块/AMV背景带"}

    code: Optional[str] = None
    name, level, reason, states, dates = "", None, "", [], []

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
            row = []
            if _is_broad_index(ctx, raw):
                reason = "指数无行业板块归属"
            else:
                try:
                    with _db_conn(ctx, THS_DB) as conn:
                        row = _rows(conn, "SELECT b.code,b.name,b.sw_level FROM board_member mb JOIN board b ON b.code=mb.board_code WHERE mb.stock=? AND b.sw_level=?", (raw.split(".")[0], want))
                except Exception:  # noqa: BLE001
                    row = []
            if row:
                code, name, level = row[0][0], row[0][1], int(row[0][2])
            else:
                reason = "该股无此层级板块归属"
        if code:
            try:
                with _db_conn(ctx, AMV_DB) as conn:
                    rs = _rows(conn, "SELECT date,amv FROM sector_daily WHERE level=? AND code=? ORDER BY date", ("L2" if m == "l2" else "L3", code))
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
        stk = code = raw.split(".")[0]
        nm: Any = None
        rs: List[Any] = []
        if not _is_broad_index(ctx, raw):
            if callable(jgetter := getattr(ctx, "json_read", None)):
                try:
                    sn_doc = jgetter("stock_names")
                    if isinstance(sn_doc, dict):
                        sn_map = sn_doc.get("names") if isinstance(sn_doc.get("names"), dict) else sn_doc
                        etf_map = sn_doc.get("etfs") if isinstance(sn_doc.get("etfs"), dict) else {}
                        if found_nm := (sn_map.get(stk) or sn_map.get(raw.upper()) or etf_map.get(stk) or etf_map.get(raw.upper())):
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

    items = {str(d).replace("-", ""): s for d, s in zip(dates, states) if s}
    if len(items) > KLINE_BG_MAX_DAYS:
        items = dict(list(items.items())[-KLINE_BG_MAX_DAYS:])
    return {"mode": m, "code": code, "name": name, "level": level, "items": items, "reason": reason}
