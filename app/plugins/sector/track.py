# -*- coding: utf-8 -*-
"""sector 根路径盘中轨迹、指数补值、健康探活与 ETF 映射实现。"""
from __future__ import annotations

import contextlib
import copy
import datetime as _dt
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float

_store, _cards = (load_sibling_module(__file__, __package__ or "", "sector", n) for n in ("store", "cards"))
TRACK_PANEL, ETF_PANEL, TEMPERATURE_JSON = "amv_live_sector_track", "etf_sector_map", "temperature_latest"
AUCTION, STALE_SECONDS = ((_dt.time(9, 30), _dt.time(11, 30)), (_dt.time(13, 0), _dt.time(15, 0))), 180
IDX_CODES = ("000001.SH", "399006.SZ", "000688.SH", "000300.SH", "000852.SH", "399303.SZ")
IDX_CACHE_TTL, IDX_POSTCLOSE_TTL = 60.0, 12 * 3600.0
_IDX_LOCK, _IDX_CACHE = threading.Lock(), {}
ETF_SKELETON = {"generated_by": None, "note": None, "targets": None, "etfs": None, "mapped": None,
                "unmatched": None, "aliases": None, "aliases_unresolved": [], "map": {}}


def _panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    try:
        data = ctx.panel_json(name)
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _dkey(x: Any) -> str:
    return str(x).replace("-", "")


def _dash(d: Any) -> Optional[str]:
    dk = _dkey(d) if d else ""
    return f"{dk[:4]}-{dk[4:6]}-{dk[6:]}" if (len(dk) == 8 and dk.isdigit()) else (str(d) if d else None)


def _track_stale(last_ts: Any, now: Optional[_dt.datetime] = None) -> tuple:
    now = now or _store._sim_now()
    if now.weekday() >= 5 or not any(a <= now.time() <= b for a, b in AUCTION):
        return False, ""
    if not last_ts:
        return True, "轨迹无数据"
    try:
        age = (now - _dt.datetime.strptime(str(last_ts)[:19], "%Y-%m-%d %H:%M:%S")).total_seconds()
        return (True, f"末点 {last_ts} 距今 {int(age / 60)}min（盘中 >3min 无新点）") if age > STALE_SECONDS else (False, "")
    except Exception:  # noqa: BLE001
        return False, ""


def _load_weights(ctx: Any, dash: Optional[str]) -> tuple:
    if not dash:
        return {}, None
    with _cards._conn_opt(ctx) as conn:
        if conn is None:
            return {}, None
        try:
            rows = _cards._rows(conn, "SELECT MAX(date) FROM sector_daily WHERE level='L2' AND date<?", (dash,))
            if not (wdate := rows[0][0] if rows else None):
                return {}, None
            w = {c: round(float(s) * 100, 4) for c, s in _cards._rows(
                conn, "SELECT code,share FROM sector_daily WHERE level='L2' AND date=? AND code<>'BK9999'", (wdate,)) if s is not None}
            return w, wdate
        except Exception:  # noqa: BLE001
            return {}, None


def _idx_series_one(ctx: Any, code: str, date8: str) -> List[tuple]:
    try:
        q = ctx.quotes
        bars = list(q.minute_bars(glb, 241) or []) if (glb := q.normalize(code)) else []
    except Exception:  # noqa: BLE001
        return []
    if not bars:
        return []
    want, pts, first_open = f"{date8[:4]}-{date8[4:6]}-{date8[6:]}", [], None
    for b in bars:
        if not hasattr((t := getattr(b, "time", None)), "strftime"):
            continue
        if t.strftime("%Y-%m-%d") != want:
            return []
        if first_open is None:
            first_open = as_float(getattr(b, "open", None))
        if (c := as_float(getattr(b, "close", None))) is not None:
            pts.append((t.strftime("%H:%M"), c))
    if not pts:
        return []
    pre = None
    with contextlib.suppress(Exception):
        for d in reversed(list(q.daily_bars(glb, 8) or [])):
            if hasattr((dt := getattr(d, "time", None)), "strftime") and dt.strftime("%Y-%m-%d") < want:
                pre = as_float(getattr(d, "close", None))
                break
    if not pre or pre <= 0:
        return []
    return ([("09:30", round((first_open / pre - 1) * 100, 3))] if first_open else []) + [(hm, round((c / pre - 1) * 100, 3)) for hm, c in pts]


def _is_idx_freeze_window(ctx: Any, date8: str, now_dt: Optional[_dt.datetime] = None) -> bool:
    cur = now_dt or _dt.datetime.now()
    if str(date8) != cur.strftime("%Y%m%d") or (cur.hour, cur.minute) < (15, 1):
        return False
    if callable(fn := getattr(getattr(ctx, "trade_clock", None), "market_phase", None)):
        with contextlib.suppress(Exception):
            return fn(cur) == "post_close"
    return cur.weekday() < 5


def idx_series_map(ctx: Any, date8: str, owner: Any = None, now_dt: Optional[_dt.datetime] = None) -> Dict[str, List[tuple]]:
    codes = _store._owner_attr(owner, "IDX_CODES", IDX_CODES)
    if _store._is_sim_replay(ctx):
        return {c: s for c in codes if (s := _idx_series_one(ctx, c, date8))}
    lock, cache = _store._owner_attr(owner, "_IDX_LOCK", _IDX_LOCK), _store._owner_attr(owner, "_IDX_CACHE", _IDX_CACHE)
    ttl, post_ttl, now = float(_store._owner_attr(owner, "IDX_CACHE_TTL", IDX_CACHE_TTL)), float(_store._owner_attr(owner, "IDX_POSTCLOSE_TTL", IDX_POSTCLOSE_TTL)), time.time()
    with lock:
        if (hit := cache.get(date8)) and now - hit[0] < (post_ttl if (len(hit) >= 3 and hit[2] and hit[1]) else ttl):
            return hit[1]
    out = {c: s for c in codes if (s := _idx_series_one(ctx, c, date8))}
    frozen = bool(out) and _is_idx_freeze_window(ctx, date8, now_dt=now_dt)
    with lock:
        cache.clear()
        cache[date8] = (now, out, frozen)
    return out


def fill_idx_chg(ctx: Any, snaps: Any, date8: str, today8: Optional[str] = None, owner: Any = None) -> List[Dict[str, Any]]:
    if not isinstance(snaps, list):
        return []
    today = today8 or _store._sim_now(ctx).strftime("%Y%m%d")
    need = any(isinstance(s, dict) and not isinstance(s.get("idx_chg"), dict) for s in snaps)
    fn_map = getattr(owner, "idx_series_map", None) if owner is not None else None
    series = ((fn_map(ctx, date8) if callable(fn_map) else idx_series_map(ctx, date8, owner=owner))
              if (need and len(date8) == 8 and date8 == today) else {})
    out: List[Dict[str, Any]] = []
    for s in snaps:
        if not isinstance(s, dict):
            continue
        if (isinstance(s.get("idx_chg"), dict) and s["idx_chg"]) or not series:
            out.append(s)
            continue
        hhmm = str(s.get("ts") or "")[11:16]
        vals = {c: v for c, arr in series.items() if hhmm and (v := next((x for t, x in reversed(arr) if t <= hhmm), None)) is not None}
        out.append({**s, "idx_chg": vals} if vals else s)
    return out


def build_sector_intraday(ctx: Any, codes: Any) -> Dict[str, Any]:
    if not (want := _cards._split_codes(codes)):
        return {"asof": "", "date": None, "source": "none", "codes": {}}
    dates = data.get("dates") if isinstance((data := _panel_opt(ctx, TRACK_PANEL)), dict) else None
    if not isinstance(dates, dict) or not dates:
        empty: Dict[str, Any] = {"asof": "", "date": None, "source": "none",
                                 "codes": {c: {"name": c, "points": [], "count": 0, "ok": False} for c in want}}
        return {**empty, "sim_sealed": True} if _store._is_sim_replay(ctx) else empty
    d = max(dates, key=_dkey)
    snaps = dates.get(d) or []
    out: Dict[str, Any] = {}
    for c in want:
        pts, name = [], c
        for s in snaps:
            if isinstance((b := (s.get("boards") or {}).get(c)), dict):
                name = b.get("name") or name
                if b.get("amv_pct") is not None or b.get("change_pct") is not None:
                    pts.append({"t": str(s.get("ts") or "")[11:16], "amv_pct": b.get("amv_pct"), "change_pct": b.get("change_pct")})
        out[c] = {"name": name, "points": pts, "count": len(pts), "ok": bool(pts)}
    return {"asof": str((snaps[-1] or {}).get("ts") or "") if snaps else "", "date": d, "source": "amv_live_sector_track", "codes": out}


def build_sector_track(ctx: Any, date: Any, owner: Any = None) -> Dict[str, Any]:
    in_replay = _store._is_sim_replay(ctx)
    dates = data.get("dates") if isinstance((data := _panel_opt(ctx, TRACK_PANEL)), dict) else None
    if not isinstance(dates, dict) or not dates:
        d, dash = (str(date or "") or None), _dash(date)
        if in_replay:
            sim_dt = _store._sim_now(ctx)
            sim_iso, sim_d8 = sim_dt.strftime("%Y-%m-%d"), sim_dt.strftime("%Y%m%d")
            dash = sim_iso if (not dash or dash > sim_iso) else dash
            d = sim_d8 if (not d or _dkey(d) > sim_d8) else d
        weights, wdate = _load_weights(ctx, dash)
        sk: Dict[str, Any] = {"date": d, "snapshots": [], "boards": {}, "weights": weights, "weights_date": wdate,
                              "stale": False, "stale_reason": "", "last_ts": None, "meta": {}}
        return {**sk, "sim_sealed": True} if in_replay else sk
    want = _dkey(date) if date else ""
    d = next((k for k in dates if _dkey(k) == want), None) or max(dates, key=_dkey)
    fill_fn = getattr(owner, "fill_idx_chg", None) if owner is not None else None
    snaps = fill_fn(ctx, dates.get(d) or [], _dkey(d)) if callable(fill_fn) else fill_idx_chg(ctx, dates.get(d) or [], _dkey(d), owner=owner)
    boards = next((s["boards"] for s in reversed(snaps) if isinstance(s, dict) and isinstance(s.get("boards"), dict) and s["boards"]), {})
    dash = _dash(d)
    if in_replay and dash and dash > (sim_iso := _store._sim_now(ctx).strftime("%Y-%m-%d")):
        dash = sim_iso
    weights, wdate = _load_weights(ctx, dash)
    last_ts, meta_doc = (snaps[-1].get("ts") if snaps else ""), (data.get("meta") or {})
    if in_replay and (meta_doc.get("synthesized") or meta_doc.get("boards_synthesized")):
        stale, stale_reason = False, ""
    else:
        stale_fn = getattr(owner, "_track_stale", None) if owner is not None else None
        stale, stale_reason = stale_fn(last_ts) if callable(stale_fn) else _track_stale(last_ts, now=_store._sim_now(ctx) if in_replay else None)
    return {"date": d, "snapshots": snaps, "boards": boards, "weights": weights, "weights_date": wdate,
            "stale": stale, "stale_reason": stale_reason, "last_ts": last_ts or None, "meta": meta_doc}


def build_backfill_status(ctx: Any) -> Dict[str, Any]:
    return {"ok": True, "running": False, "status_file": {}}


def build_health(ctx: Any) -> Dict[str, Any]:
    try:
        with _cards._conn_opt(ctx) as conn:
            return {"alive": bool(_cards._rows(conn, "SELECT 1 FROM sector_daily LIMIT 1")) if conn is not None else False, "port": 8002}
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        return {"alive": False, "port": 8002}


def build_etf_sector_map(ctx: Any) -> Dict[str, Any]:
    return copy.deepcopy(ETF_SKELETON) if (data := _panel_opt(ctx, ETF_PANEL)) is None else data
