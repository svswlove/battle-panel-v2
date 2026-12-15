# -*- coding: utf-8 -*-
"""sector 根路径盘中轨迹、指数补值、健康探活与 ETF 映射实现。"""
from __future__ import annotations

import copy
import datetime as _dt
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_cards = load_sibling_module(__file__, __package__ or "", "sector", "cards")

TRACK_PANEL = "amv_live_sector_track"
ETF_PANEL = "etf_sector_map"
TEMPERATURE_JSON = "temperature_latest"

AUCTION = ((_dt.time(9, 30), _dt.time(11, 30)), (_dt.time(13, 0), _dt.time(15, 0)))
STALE_SECONDS = 180

IDX_CODES = ("000001.SH", "399006.SZ", "000688.SH", "000300.SH", "000852.SH", "399303.SZ")
IDX_CACHE_TTL = 60.0
IDX_POSTCLOSE_TTL = 12 * 3600.0
_IDX_LOCK = threading.Lock()
_IDX_CACHE: Dict[str, Any] = {}

ETF_SKELETON = {
    "generated_by": None,
    "note": None,
    "targets": None,
    "etfs": None,
    "mapped": None,
    "unmatched": None,
    "aliases": None,
    "aliases_unresolved": [],
    "map": {},
}


def _panel_opt(ctx: Any, name: str) -> Optional[Dict[str, Any]]:
    try:
        data = ctx.panel_json(name)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _dkey(x: Any) -> str:
    return str(x).replace("-", "")


def _in_continuous_auction(now: Optional[_dt.datetime] = None) -> bool:
    now = now or _dt.datetime.now()
    if now.weekday() >= 5:
        return False
    t = now.time()
    return any(a <= t <= b for a, b in AUCTION)


def _track_stale(last_ts: Any, now: Optional[_dt.datetime] = None) -> tuple:
    now = now or _store._sim_now()
    if not _in_continuous_auction(now):
        return False, ""
    if not last_ts:
        return True, "轨迹无数据"
    try:
        t = _dt.datetime.strptime(str(last_ts)[:19], "%Y-%m-%d %H:%M:%S")
        age = (now - t).total_seconds()
        if age > STALE_SECONDS:
            return True, f"末点 {last_ts} 距今 {int(age / 60)}min（盘中 >3min 无新点）"
        return False, ""
    except Exception:  # noqa: BLE001
        return False, ""


def _track_weights(conn: Any, dash: Any) -> tuple:
    weights: Dict[str, float] = {}
    try:
        rows = _cards._rows(conn, "SELECT MAX(date) FROM sector_daily WHERE level='L2' AND date<?", (dash,))
        wdate = rows[0][0] if rows else None
        if wdate:
            for code, share in _cards._rows(
                conn,
                "SELECT code,share FROM sector_daily WHERE level='L2' AND date=? AND code<>'BK9999'",
                (wdate,),
            ):
                if share is not None:
                    weights[code] = round(float(share) * 100, 4)
    except Exception:  # noqa: BLE001
        return {}, None
    return weights, wdate


def _idx_series_one(ctx: Any, code: str, date8: str) -> List[tuple]:
    try:
        q = ctx.quotes
    except Exception:  # noqa: BLE001
        return []
    try:
        glb = q.normalize(code)
        if not glb:
            return []
        bars = list(q.minute_bars(glb, 241) or [])
    except Exception:  # noqa: BLE001
        return []
    if not bars:
        return []
    want = "%s-%s-%s" % (date8[:4], date8[4:6], date8[6:])
    pts: List[tuple] = []
    first_open: Optional[float] = None
    for b in bars:
        t = getattr(b, "time", None)
        if not hasattr(t, "strftime"):
            continue
        if t.strftime("%Y-%m-%d") != want:
            return []
        c = getattr(b, "close", None)
        try:
            c = float(c) if c is not None else None
        except (TypeError, ValueError):
            c = None
        if first_open is None:
            try:
                first_open = float(getattr(b, "open", None))
            except (TypeError, ValueError):
                first_open = None
        if c is not None:
            pts.append((t.strftime("%H:%M"), c))
    if not pts:
        return []
    pre = None
    try:
        for d in reversed(list(q.daily_bars(glb, 8) or [])):
            dt = getattr(d, "time", None)
            if hasattr(dt, "strftime") and dt.strftime("%Y-%m-%d") < want:
                pre = float(getattr(d, "close", None))
                break
    except Exception:  # noqa: BLE001
        pre = None
    if pre is None or pre <= 0:
        return []
    out: List[tuple] = []
    if first_open:
        out.append(("09:30", round((first_open / pre - 1) * 100, 3)))
    for hhmm, c in pts:
        out.append((hhmm, round((c / pre - 1) * 100, 3)))
    return out


def _is_idx_freeze_window(ctx: Any, date8: str, now_dt: Optional[_dt.datetime] = None) -> bool:
    """交易日当日 15:01 后分钟线已定格，命中一次即可全晚冻结，避免每分钟重复打 12 次 eltdx。"""
    cur = now_dt or _dt.datetime.now()
    if str(date8) != cur.strftime("%Y%m%d"):
        return False
    if (cur.hour, cur.minute) < (15, 1):
        return False
    tc = getattr(ctx, "trade_clock", None)
    phase_fn = getattr(tc, "market_phase", None) if tc is not None else None
    if callable(phase_fn):
        try:
            return phase_fn(cur) == "post_close"
        except Exception:  # noqa: BLE001
            pass
    return cur.weekday() < 5


def idx_series_map(ctx: Any, date8: str, owner: Any = None,
                   now_dt: Optional[_dt.datetime] = None) -> Dict[str, List[tuple]]:
    if _store._is_sim_replay(ctx):
        codes = getattr(owner, "IDX_CODES", IDX_CODES) if owner is not None else IDX_CODES
        out_sim: Dict[str, List[tuple]] = {}
        for code in codes:
            s = _idx_series_one(ctx, code, date8)
            if s:
                out_sim[code] = s
        return out_sim
    lock = getattr(owner, "_IDX_LOCK", _IDX_LOCK) if owner is not None else _IDX_LOCK
    cache = getattr(owner, "_IDX_CACHE", _IDX_CACHE) if owner is not None else _IDX_CACHE
    ttl = float(getattr(owner, "IDX_CACHE_TTL", IDX_CACHE_TTL) if owner is not None else IDX_CACHE_TTL)
    post_ttl = float(
        getattr(owner, "IDX_POSTCLOSE_TTL", IDX_POSTCLOSE_TTL) if owner is not None else IDX_POSTCLOSE_TTL
    )
    codes = getattr(owner, "IDX_CODES", IDX_CODES) if owner is not None else IDX_CODES
    now = time.time()
    with lock:
        hit = cache.get(date8)
        if hit:
            hit_ts, hit_out = hit[0], hit[1]
            hit_frozen = bool(hit[2]) if len(hit) >= 3 else False
            eff_ttl = post_ttl if (hit_frozen and hit_out) else ttl
            if now - hit_ts < eff_ttl:
                return hit_out
    out: Dict[str, List[tuple]] = {}
    for code in codes:
        s = _idx_series_one(ctx, code, date8)
        if s:
            out[code] = s
    frozen = bool(out) and _is_idx_freeze_window(ctx, date8, now_dt=now_dt)
    with lock:
        cache.clear()
        cache[date8] = (now, out, frozen)
    return out


def _pct_at(series: List[tuple], hhmm: str) -> Optional[float]:
    v = None
    for t, x in series:
        if t > hhmm:
            break
        v = x
    return v


def fill_idx_chg(ctx: Any, snaps: Any, date8: str,
                 today8: Optional[str] = None, owner: Any = None) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(snaps, list):
        return out
    today = today8 or _store._sim_now(ctx).strftime("%Y%m%d")
    need = [s for s in snaps if isinstance(s, dict) and not isinstance(s.get("idx_chg"), dict)]
    fn_map = getattr(owner, "idx_series_map", None) if owner is not None else None
    series: Dict[str, List[tuple]] = (
        (fn_map(ctx, date8) if callable(fn_map) else idx_series_map(ctx, date8, owner=owner))
        if (need and len(date8) == 8 and date8 == today) else {}
    )
    for s in snaps:
        if not isinstance(s, dict):
            continue
        cur = s.get("idx_chg")
        if isinstance(cur, dict) and cur:
            out.append(s)
            continue
        if not series:
            out.append(s)
            continue
        hhmm = str(s.get("ts") or "")[11:16]
        vals: Dict[str, float] = {}
        for code, arr in series.items():
            v = _pct_at(arr, hhmm) if hhmm else None
            if v is not None:
                vals[code] = v
        if not vals:
            out.append(s)
            continue
        s2 = dict(s)
        s2["idx_chg"] = vals
        out.append(s2)
    return out


def build_sector_intraday(ctx: Any, codes: Any) -> Dict[str, Any]:
    want = _cards._split_codes(codes)
    if not want:
        return {"asof": "", "date": None, "source": "none", "codes": {}}
    empty = {"asof": "", "date": None, "source": "none",
             "codes": {c: {"name": c, "points": [], "count": 0, "ok": False} for c in want}}
    data = _panel_opt(ctx, TRACK_PANEL)
    if data is None or not isinstance(data.get("dates"), dict):
        if _store._is_sim_replay(ctx):
            empty["sim_sealed"] = True
        return empty
    keys = list(data["dates"].keys())
    if not keys:
        if _store._is_sim_replay(ctx):
            empty["sim_sealed"] = True
        return empty
    d = max(keys, key=_dkey)
    snaps = data["dates"].get(d) or []
    asof = str((snaps[-1] or {}).get("ts") or "") if snaps else ""
    out: Dict[str, Any] = {}
    for c in want:
        pts: List[Dict[str, Any]] = []
        name = c
        for s in snaps:
            b = (s.get("boards") or {}).get(c)
            if not isinstance(b, dict):
                continue
            name = b.get("name") or name
            ap, cp = b.get("amv_pct"), b.get("change_pct")
            if ap is None and cp is None:
                continue
            pts.append({"t": str(s.get("ts") or "")[11:16], "amv_pct": ap, "change_pct": cp})
        out[c] = {"name": name, "points": pts, "count": len(pts), "ok": bool(pts)}
    return {"asof": asof, "date": d, "source": "amv_live_sector_track", "codes": out}


def _track_skeleton(ctx: Any, date: Any = "") -> Dict[str, Any]:
    weights: Dict[str, float] = {}
    wdate = None
    in_replay = _store._is_sim_replay(ctx)
    d = str(date or "") or None
    dk = _dkey(d) if d else ""
    dash = f"{dk[:4]}-{dk[4:6]}-{dk[6:]}" if (len(dk) == 8 and dk.isdigit()) else d
    if in_replay:
        sim_dt = _store._sim_now(ctx)
        sim_iso = sim_dt.strftime("%Y-%m-%d")
        if not dash or dash > sim_iso:
            dash = sim_iso
        if not d or _dkey(d) > sim_dt.strftime("%Y%m%d"):
            d = sim_dt.strftime("%Y%m%d")
    if dash:
        with _cards._conn_opt(ctx) as conn:
            if conn is not None:
                weights, wdate = _track_weights(conn, dash)
    return {"date": d, "snapshots": [], "boards": {},
            "weights": weights, "weights_date": wdate,
            "stale": False, "stale_reason": "",
            "last_ts": None, "meta": {}}


def _latest_nonempty_boards(snaps: List[Dict[str, Any]]) -> Dict[str, Any]:
    for s in reversed(snaps):
        if isinstance(s, dict):
            b = s.get("boards")
            if isinstance(b, dict) and b:
                return b
    return {}


def build_sector_track(ctx: Any, date: Any, owner: Any = None) -> Dict[str, Any]:
    in_replay = _store._is_sim_replay(ctx)
    data = _panel_opt(ctx, TRACK_PANEL)
    if data is None or not isinstance(data.get("dates"), dict):
        sk = _track_skeleton(ctx, date)
        if in_replay:
            sk["sim_sealed"] = True
        return sk
    keys = list(data["dates"].keys())
    if not keys:
        sk = _track_skeleton(ctx, date)
        if in_replay:
            sk["sim_sealed"] = True
        return sk
    want = _dkey(date) if date else ""
    d = next((k for k in keys if _dkey(k) == want), None) or max(keys, key=_dkey)
    snaps = data["dates"].get(d) or []
    fill_fn = getattr(owner, "fill_idx_chg", None) if owner is not None else None
    snaps = fill_fn(ctx, snaps, _dkey(d)) if callable(fill_fn) else fill_idx_chg(ctx, snaps, _dkey(d), owner=owner)
    boards = _latest_nonempty_boards(snaps) if snaps else {}

    weights: Dict[str, float] = {}
    wdate = None
    dk = _dkey(d)
    dash = f"{dk[:4]}-{dk[4:6]}-{dk[6:]}" if (len(dk) == 8 and dk.isdigit()) else str(d)
    if in_replay:
        sim_iso = _store._sim_now(ctx).strftime("%Y-%m-%d")
        if dash and dash > sim_iso:
            dash = sim_iso
    with _cards._conn_opt(ctx) as conn:
        if conn is not None:
            weights, wdate = _track_weights(conn, dash)

    last_ts = (snaps[-1].get("ts") if snaps else "")
    meta_doc = data.get("meta") or {}
    if in_replay and (meta_doc.get("synthesized") or meta_doc.get("boards_synthesized")):
        stale, stale_reason = False, ""
    else:
        stale_fn = getattr(owner, "_track_stale", None) if owner is not None else None
        if callable(stale_fn):
            stale, stale_reason = stale_fn(last_ts)
        else:
            stale, stale_reason = _track_stale(last_ts, now=_store._sim_now(ctx) if in_replay else None)
    return {"date": d, "snapshots": snaps, "boards": boards,
            "weights": weights, "weights_date": wdate,
            "stale": stale, "stale_reason": stale_reason,
            "last_ts": last_ts or None,
            "meta": meta_doc}


def build_backfill_status(ctx: Any) -> Dict[str, Any]:
    return {"ok": True, "running": False, "status_file": {}}


def build_health(ctx: Any) -> Dict[str, Any]:
    alive = False
    try:
        with _cards._conn_opt(ctx) as conn:
            if conn is not None:
                alive = bool(_cards._rows(conn, "SELECT 1 FROM sector_daily LIMIT 1"))
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001
        alive = False
    return {"alive": alive, "port": 8002}


def build_etf_sector_map(ctx: Any) -> Dict[str, Any]:
    data = _panel_opt(ctx, ETF_PANEL)
    if data is None:
        return copy.deepcopy(ETF_SKELETON)
    return data
