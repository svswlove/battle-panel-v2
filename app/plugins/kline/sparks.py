# -*- coding: utf-8 -*-
"""kline 多票 spark 序列与四态/多空背景带（/api/kline_sparks & /api/kline_bg）。"""
from __future__ import annotations

import copy, threading, time
from typing import Any, Dict, List, Optional, Sequence, Tuple
from fastapi import HTTPException
from app.shared.plugin_kit import load_sibling_module

_C, _GB, _LD, _D = (load_sibling_module(__file__, __package__ or "", "kline", n) for n in ("common", "global_bars", "local_daily", "daily"))
SPARKS_TTL, SPARKS_CACHE_KEEP, SPARKS_MAX_CODES = 120.0, 16, 120
SPARKS_VERSION, _SPARKS_DISK, _SPARKS_DISK_KEEP = "kline-sparks-v1", "kline_sparks", 8
_LOCAL_SPARKS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_SPARKS_CACHE_LOCK = threading.Lock()
_BG_MEMO: Dict[Tuple[Any, ...], Tuple[float, float, Any, Any, Dict[str, Any]]] = {}
_BG_MEMO_LOCK, _BG_MEMO_MAX, _BG_TTL_INTRADAY_S, _BG_TTL_POSTCLOSE_S = threading.Lock(), 256, 300.0, 1800.0

def _cache_store(owner: Any) -> Dict[str, Tuple[float, Dict[str, Any]]]:
    return store if isinstance(store := getattr(owner, "_sparks_cache", None), dict) else _LOCAL_SPARKS_CACHE
def _sparks_cache_get(key: str, *, owner: Any = None) -> Optional[Dict[str, Any]]:
    cache = _cache_store(owner)
    with _SPARKS_CACHE_LOCK:
        if (hit := cache.get(key)) and (time.monotonic() - hit[0]) < SPARKS_TTL:
            return hit[1]
        cache.pop(key, None)
    return None
def _sparks_cache_put(key: str, payload: Dict[str, Any], *, owner: Any = None) -> None:
    cache = _cache_store(owner)
    with _SPARKS_CACHE_LOCK:
        if key not in cache and len(cache) >= SPARKS_CACHE_KEEP:
            cache.pop(min(cache.items(), key=lambda kv: kv[1][0])[0], None)
        cache[key] = (time.monotonic(), payload)
def _sparks_disk_get(ctx: Any, key: str, expected8: str) -> Optional[Dict[str, Any]]:
    doc = _C._safe_call(ctx, "cache_read", _SPARKS_DISK) if expected8 else None
    if not isinstance(doc, dict) or doc.get("version") != SPARKS_VERSION or str(doc.get("date8") or "") != expected8:
        return None
    hit = (doc.get("items") or {}).get(key) if isinstance(doc.get("items"), dict) else None
    return hit if (isinstance(hit, dict) and hit.get("items") and str(hit.get("asof") or "") == expected8) else None
def _sparks_disk_put(ctx: Any, key: str, expected8: str, payload: Dict[str, Any]) -> None:
    if not expected8 or not payload.get("items") or str(payload.get("asof") or "") != expected8:
        return
    doc = _C._safe_call(ctx, "cache_read", _SPARKS_DISK)
    ok_doc = isinstance(doc, dict) and doc.get("version") == SPARKS_VERSION and str(doc.get("date8") or "") == expected8 and isinstance(doc.get("items"), dict)
    items = dict(doc["items"]) if ok_doc else {}
    items.pop(key, None)
    items[key] = payload
    while len(items) > _SPARKS_DISK_KEEP:
        items.pop(next(iter(items)))
    _C._safe_call(ctx, "cache_write", _SPARKS_DISK, {"version": SPARKS_VERSION, "date8": expected8, "items": items})

def _amv_maps_bulk(ctx: Any, codes: Sequence[str], dates8: Sequence[str]) -> Dict[str, Dict[str, float]]:
    if not dates8:
        return {}
    lo, hi = _C._d8_dash(min(dates8)), _C._d8_dash(max(dates8))
    out: Dict[str, Dict[str, float]] = {}
    for col, tbl, cond, grp in (("code", "sector_daily", "level='INDEX' AND code", sorted({str(c) for c in codes if "." in str(c)})), ("stock", "stock_amv", "stock", sorted({str(c).split(".")[0] for c in codes}))):
        if grp:
            for k, d, amv in _C._db_rows(ctx, _C.AMV_DB, f"SELECT {col}, date, amv FROM {tbl} WHERE {cond} IN ({','.join('?' * len(grp))}) AND date>=? AND date<=?", tuple(grp) + (lo, hi)):
                if amv is not None:
                    out.setdefault(str(k), {})[str(d).replace("-", "")] = float(amv)
    return out

def build_kline_sparks(ctx: Any, codes: Sequence[str], tail: Any = 45, limit: Any = 160, *, ohlcv: Any = False, owner: Any = None) -> Dict[str, Any]:
    lim, want_ohlcv = max(8, min(1000, int(limit or 160))), (bool(int(ohlcv)) if isinstance(ohlcv, str) and ohlcv.strip().isdigit() else bool(ohlcv))
    tl, want = max(2, min(lim, int(tail or 45))), list(dict.fromkeys(c for raw in codes if (c := str(raw or "").strip())))[:SPARKS_MAX_CODES]
    if not want:
        raise HTTPException(status_code=400, detail="codes 不能为空")
    sim_scope = _C._sim_scope(ctx, "stream")
    is_post = bool(_C._safe_call(getattr(ctx, "trade_clock", None), "postclose")) if not sim_scope else False
    day_tag = str(_C._safe_call(getattr(ctx, "trade_clock", None), "expected_data_date8") or "") if not sim_scope else ""
    key = "|".join(([sim_scope] if sim_scope else [f"live:{1 if is_post else 0}:{day_tag}"]) + [f"{tl}", f"{lim}", "1" if want_ohlcv else "0"] + sorted(want))
    if (cached := _sparks_cache_get(key, owner=owner)) is not None:
        return copy.deepcopy(cached)
    expected8 = day_tag if (is_post and not any(_GB.is_global_kline_code(ctx, c) for c in want)) else ""
    if expected8 and (disk := _sparks_disk_get(ctx, key, expected8)) is not None:
        _sparks_cache_put(key, disk, owner=owner)
        return copy.deepcopy(disk)

    windows, dates, items, last_t = {}, [], {}, None
    for code in want:
        if _GB.is_global_kline_code(ctx, code):
            if (g := _GB.build_global_sparks_entry(ctx, code, tl, lim, want_ohlcv)) is not None:
                items[code] = g
                if (gt := g.get("t")) and (last_t is None or str(gt) > last_t):
                    last_t = str(gt)
            continue
        try:
            glb = _C._glb(ctx, code)
        except HTTPException:
            continue
        if sim_scope:
            sim_hit = _LD._local_daily_with_topup(ctx, _C._to_ts(ctx, code) or code, glb, _C.KLINE_PERIODS["d"], lim + _C.YELLOW_WARMUP, "qfq")
            bars = sim_hit[0] if sim_hit is not None else []
        else:
            bars = _LD._latest_bars(ctx, glb, _C.KLINE_PERIODS["d"], lim + _C.YELLOW_WARMUP, "qfq")
        if bars:
            cut, yw = _C._trim_yw(ctx, bars, lim, True)
            if yw is None:
                yw = _C._yellow_white(ctx, [float(b["c"]) for b in cut])
            yellow, white = (list(yw[0]), list(yw[1])) if yw is not None else ([None] * len(cut), [None] * len(cut))
            windows[code] = {"bars": cut, "yellow": yellow, "white": white}
            dates.extend((str(cut[0]["t"])[:8], str(cut[-1]["t"])[:8]))

    amv_all = _amv_maps_bulk(ctx, list(windows), dates)
    for code, w in windows.items():
        bars_full, bars = w["bars"], w["bars"][-tl:]
        amv3 = (_D._amv_series_out(ctx, bars_full, amv_all.get(code) or amv_all.get(code.split(".")[0]) or {}) if bars_full else [])[-tl:]
        n, t_last = len(bars), (str(bars[-1]["t"])[:8] if bars else None)
        item: Dict[str, Any] = {"t": t_last, "c": [_C._r(b["c"], 3) for b in bars], "y": [_C._r(v, 3) for v in w["yellow"][-tl:]], "w": [_C._r(v, 3) for v in w["white"][-tl:]], "a": [amv3[i][0] if (i < len(amv3) and amv3[i]) else None for i in range(n)], "m": [amv3[i][1] if (i < len(amv3) and amv3[i]) else None for i in range(n)], "aw": [amv3[i][2] if (i < len(amv3) and amv3[i]) else None for i in range(n)]}
        if want_ohlcv:
            item.update({k: [_C._r(b.get(k), 3) for b in bars] for k in ("o", "h", "l", "v")})
        items[code] = item
        if t_last and (last_t is None or t_last > last_t):
            last_t = t_last

    payload: Dict[str, Any] = {"version": SPARKS_VERSION, "asof": last_t, "n": len(items), "tail": tl, "limit": lim, "items": items}
    if items:
        _sparks_cache_put(key, payload, owner=owner)
        if expected8:
            _sparks_disk_put(ctx, key, expected8, payload)
    return copy.deepcopy(payload)

def build_kline_bg(ctx: Any, ts_code: str, mode: str = "l2") -> Dict[str, Any]:
    if (m := str(mode or "l2").strip().lower()) not in ("l2", "l3", "stock"):
        raise HTTPException(status_code=400, detail="mode 需为 l2 / l3 / stock")
    if not (raw := str(ts_code or "").strip()):
        raise HTTPException(status_code=400, detail="ts_code 不能为空")
    if _GB.is_global_kline_code(ctx, raw):
        spec = _GB.resolve_global(ctx, raw) or {}
        return {"mode": m, "code": str(spec.get("code") or raw), "name": str(spec.get("name") or raw), "level": None, "items": {}, "reason": "外盘指数无 A 股板块/AMV背景带"}

    postclose = _C._is_postclose(ctx) and (not _C._is_sim_replay(ctx))
    cache_d8 = _C._cache_date8(ctx) if postclose else ""
    bg_key = (id(ctx), m, raw.upper(), cache_d8, _C._sim_scope(ctx, "daily"))
    if (hit := _C._ttl_get(_BG_MEMO, _BG_MEMO_LOCK, bg_key, ctx)) is not None:
        return hit

    code, name, level, reason, rs = None, "", None, "", []
    if m in ("l2", "l3"):
        want = 2 if m == "l2" else 3
        if raw.upper().endswith(".TI"):
            row = _C._db_rows(ctx, _C.THS_DB, "SELECT name, sw_level FROM board WHERE code=?", (raw.upper(),))
            if not row:
                reason = "未知板块代码"
            elif row[0][1] is None:
                reason = "该板块无层级标记"
            elif int(row[0][1]) != want:
                reason = "该板块为 %s 级，与所选 %d 级不符" % (row[0][1], want)
            else:
                code, name, level = raw.upper(), row[0][0], int(row[0][1])
        elif _C._is_broad_index(ctx, raw):
            reason = "指数无行业板块归属"
        elif row := _C._db_rows(ctx, _C.THS_DB, "SELECT b.code,b.name,b.sw_level FROM board_member mb JOIN board b ON b.code=mb.board_code WHERE mb.stock=? AND b.sw_level=?", (raw.split(".")[0], want)):
            code, name, level = row[0][0], row[0][1], int(row[0][2])
        else:
            reason = "该股无此层级板块归属"
        if code:
            rs = _C._db_rows(ctx, _C.AMV_DB, "SELECT date,amv FROM sector_daily WHERE level=? AND code=? ORDER BY date", ("L2" if m == "l2" else "L3", code))
    else:
        stk = code = raw.split(".")[0]
        if not _C._is_broad_index(ctx, raw):
            if isinstance(sn_doc := _C._safe_call(ctx, "json_read", "stock_names"), dict):
                sn_map, etf_map = (sn_doc.get("names") if isinstance(sn_doc.get("names"), dict) else sn_doc), (sn_doc.get("etfs") if isinstance(sn_doc.get("etfs"), dict) else {})
                if found_nm := (sn_map.get(stk) or sn_map.get(raw.upper()) or etf_map.get(stk) or etf_map.get(raw.upper())):
                    name = str(found_nm)
            rs = _C._db_rows(ctx, _C.AMV_DB, "SELECT date,amv FROM stock_amv WHERE stock=? ORDER BY date", (stk,))
            if not name and (nm := _C._db_rows(ctx, _C.AMV_DB, "SELECT stock_name FROM stock_top WHERE stock_code=? ORDER BY date DESC LIMIT 1", (stk,))):
                name = nm[0][0]

    dates, vals = [str(r[0]) for r in rs], [float(r[1]) if r[1] is not None else None for r in rs]
    states: List[Any] = []
    if vals:
        try:
            lib = ctx.lib("amv_regime")
            states = list(lib.compute_regime(dates, vals)["state"] if m in ("l2", "l3") else lib.stock_state_series(vals))
        except Exception:  # noqa: BLE001
            states = []
    items = {str(d).replace("-", ""): s for d, s in zip(dates, states) if s}
    if len(items) > _C.KLINE_BG_MAX_DAYS:
        items = dict(list(items.items())[-_C.KLINE_BG_MAX_DAYS:])
    payload = {"mode": m, "code": code, "name": name, "level": level, "items": items, "reason": reason}
    if items:
        _C._ttl_put(_BG_MEMO, _BG_MEMO_LOCK, _BG_MEMO_MAX, bg_key, ctx, None, payload, _BG_TTL_POSTCLOSE_S if postclose else _BG_TTL_INTRADAY_S)
    return payload
