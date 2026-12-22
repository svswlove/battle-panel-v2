# -*- coding: utf-8 -*-
"""sector 插件实时/收盘定格真实涨跌叠加助手（纯只读，零直连 DB/行情源）。"""
from __future__ import annotations

import contextlib
import datetime as _dt
import os
import re
import threading
import time
import weakref
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.shared.live_overlay import (
    aggregate_board_pct, build_quote_index, get_live_snapshot,
    load_l2_track_live_pct, lookup_quote, should_overlay,
)
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float

_store = load_sibling_module(__file__, __package__ or "", "sector", "store")
_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")
_LIVE_LOCK = threading.Lock()
_MEMBERS_CACHE: Dict[str, Any] = {"key": None, "data": {}}
_DAILY_BARS_CACHE: Dict[tuple, Tuple[float, List[Any], bool, Any]] = {}
_DAILY_BARS_TTL_INTRADAY, _DAILY_BARS_TTL_FROZEN = 60.0, 12 * 3600.0

def clear_caches() -> None:
    with _LIVE_LOCK: _MEMBERS_CACHE.update(key=None, data={}); _DAILY_BARS_CACHE.clear()

def norm_date8(value: Any) -> Optional[str]:
    if value is None or isinstance(value, bool): return None
    if isinstance(value, (_dt.datetime, _dt.date)): return value.strftime("%Y%m%d")
    if not (m := _DATE8_RE.match(str(value).strip())): return None
    d8 = "".join(m.groups())
    with contextlib.suppress(ValueError): _dt.datetime.strptime(d8, "%Y%m%d"); return d8
    return None

def fmt_date_dash(d8: Optional[str]) -> Optional[str]:
    return f"{d8[:4]}-{d8[4:6]}-{d8[6:]}" if (d8 and len(d8) == 8 and d8.isdigit()) else None

def quote_pct(rec: Optional[Dict[str, Any]]) -> Optional[float]:
    if not isinstance(rec, dict): return None
    return val if (val := as_float(rec.get("pct"))) is not None else as_float(rec.get("change_pct"))

def live_indices_safe(ctx: Any, *, allow_fetch: bool = True, wait_s: float = 1.0) -> Dict[str, Dict[str, Any]]:
    if not callable(fn := getattr(getattr(ctx, "quotes", None), "live_indices", None)): return {}
    res = None
    with contextlib.suppress(Exception):
        try: res = fn(allow_fetch=allow_fetch, wait_s=wait_s)
        except TypeError: res = fn()
    return res if isinstance(res, dict) else {}

def _iter_sources(snap: Dict[str, Any], idx_quotes: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [snap, *(r for r in (idx_quotes or {}).values() if isinstance(r, dict))]
def _snap_date8(snap: Dict[str, Any], idx_quotes: Dict[str, Dict[str, Any]]) -> Optional[str]:
    return next((d8 for src in _iter_sources(snap, idx_quotes) for k in ("trade_date", "asof") if (d8 := norm_date8(src.get(k)))), None)
def _snap_asof(snap: Dict[str, Any], idx_quotes: Dict[str, Dict[str, Any]]) -> Optional[str]:
    return next((str(s["asof"]) for s in _iter_sources(snap, idx_quotes) if s.get("asof")), None)

def _is_live_date_fresh(snap_d8: Optional[str], eod_d8: Optional[str], ctx: Any) -> bool:
    if not snap_d8 or (eod_d8 and snap_d8 <= eod_d8): return False
    if _store._is_sim_replay(ctx):
        sim_d8 = norm_date8(_store._sim_now(ctx))
        return not (sim_d8 and snap_d8 != sim_d8)
    tc_today = None
    if callable(fn := getattr(getattr(ctx, "trade_clock", None), "status", None)):
        with contextlib.suppress(Exception):
            if isinstance((st := fn()), dict): tc_today = norm_date8(st.get("today"))
    return not (tc_today and snap_d8 != tc_today)


def _load_replay_track_board_metrics(ctx: Any, target_date8: Any) -> Tuple[Dict[str, float], Dict[str, float], Optional[str]]:
    d8 = norm_date8(target_date8)
    if not d8 or not callable(pfn := getattr(ctx, "panel_json", None)): return {}, {}, None
    with contextlib.suppress(Exception):
        doc = pfn("amv_live_sector_track")
        pts = (doc.get("dates") or {}).get(d8) if isinstance(doc, dict) else None
        if isinstance(pts, list) and pts:
            for pt in reversed(pts):
                if isinstance(pt, dict) and isinstance(bds := pt.get("boards"), dict) and bds:
                    real_m: Dict[str, float] = {}
                    amv_m: Dict[str, float] = {}
                    for bc, info in bds.items():
                        if not isinstance(info, dict): continue
                        if (rv := next((c for k in ("chg_w", "change_pct", "chg_e") if (c := as_float(info.get(k))) is not None), None)) is not None:
                            real_m[str(bc)] = round(rv, 2)
                        if (av := as_float(info.get("amv_pct"))) is not None:
                            amv_m[str(bc)] = round(av, 2)
                    return real_m, amv_m, str(pt.get("ts") or "") or None
    return {}, {}, None

def _load_members_by_board(ctx: Any, owner: Any = None) -> Dict[str, List[str]]:
    with contextlib.suppress(Exception), _store._db_conn(ctx, _store.POOL_DB, owner=owner) as conn:
        cache_key: Optional[tuple] = None
        with contextlib.suppress(Exception):
            rows = conn.execute("PRAGMA database_list").fetchall()
            if rows and len(rows[0]) >= 3 and (p := str(rows[0][2])):
                st = os.stat(p); cache_key = (p, st.st_mtime_ns, st.st_size)
        if cache_key is not None:
            with _LIVE_LOCK:
                if _MEMBERS_CACHE["key"] == cache_key: return _MEMBERS_CACHE["data"]
        mapping: Dict[str, List[str]] = {}
        for tbl, col in (("board_member", "board_code"), ("concept_member", "concept_code"), ("broad_index_member", "index_code")):
            with contextlib.suppress(Exception):
                for bc, stk in conn.execute(f"SELECT {col}, stock FROM {tbl}").fetchall():
                    if (bc_s := str(bc or "").strip()) and (stk_s := str(stk or "").strip()): mapping.setdefault(bc_s, []).append(stk_s)
        if cache_key is not None:
            with _LIVE_LOCK: _MEMBERS_CACHE.update(key=cache_key, data=mapping)
        return mapping
    return {}

def _live_base(ctx: Any, eod_date: Any, with_indices: bool = False) -> Tuple[Optional[tuple], str]:
    in_replay = _store._is_sim_replay(ctx)
    eod_d8 = norm_date8(eod_date)
    if in_replay:
        sim_dt = _store._sim_now(ctx)
        sim_d8 = sim_dt.strftime("%Y%m%d")
        hm = (sim_dt.hour, sim_dt.minute)
        if hm < (9, 25): return None, "pre_open"
        if eod_d8 and eod_d8 >= sim_d8: return None, "post_close_solidified"
        phase = "intraday" if hm < (15, 0) else "post_close_transition"
    else:
        use_live, phase = should_overlay(ctx, eod_date)
        if not use_live: return None, phase
        sim_d8 = None
    snap = get_live_snapshot(ctx, include_etf=False, allow_fetch=True, wait_s=3.5)
    idx_q = live_indices_safe(ctx, allow_fetch=True, wait_s=1.5) if with_indices else {}
    quotes = snap.get("quotes") if isinstance(snap.get("quotes"), dict) else {}
    snap_d8 = _snap_date8(snap, idx_q) or sim_d8
    if in_replay and snap_d8 and _is_live_date_fresh(snap_d8, eod_d8, ctx):
        return (snap, quotes, idx_q, snap_d8), phase
    if (not quotes and not idx_q) or not _is_live_date_fresh(snap_d8, eod_d8, ctx): return None, phase
    return (snap, quotes, idx_q, snap_d8), phase

def get_board_live_pct(ctx: Any, eod_date: Any, *, extra_codes: Optional[Iterable[str]] = None,
                       owner: Any = None) -> Tuple[Dict[str, float], str, Optional[Dict[str, Any]]]:
    base, phase = _live_base(ctx, eod_date, with_indices=True)
    if base is None:
        return {}, phase, None
    snap, quotes, idx_q, snap_d8 = base
    in_replay = _store._is_sim_replay(ctx)
    rep_real, rep_amv, rep_ts = _load_replay_track_board_metrics(ctx, snap_d8) if in_replay else ({}, {}, None)
    l2_track = rep_real or load_l2_track_live_pct(ctx, snap_d8)
    query_map: Dict[str, Any] = dict(_load_members_by_board(ctx, owner=owner))
    for k in ("ALL", *l2_track, *idx_q, *(s for c in (extra_codes or ()) if (s := str(c or "").strip()))):
        query_map.setdefault(k, ())
    q_idx = build_quote_index(quotes)
    board_pct = aggregate_board_pct(query_map, q_idx, l2_track_pct=l2_track, index_quotes=idx_q)
    return board_pct, phase, {"trade_date": snap_d8, "date": fmt_date_dash(snap_d8), "asof": _snap_asof(snap, idx_q) or rep_ts,
                              "phase": phase, "snap": snap, "quote_index": q_idx, "index_quotes": idx_q, "board_amv_pct": rep_amv}

def get_stock_live_quotes(ctx: Any, eod_date: Any) -> Tuple[Dict[str, Dict[str, Any]], str, Optional[Dict[str, Any]]]:
    base, phase = _live_base(ctx, eod_date, with_indices=False)
    if base is None:
        return {}, phase, None
    snap, quotes, _, snap_d8 = base
    return build_quote_index(quotes), phase, {"trade_date": snap_d8, "date": fmt_date_dash(snap_d8), "asof": _snap_asof(snap, {}), "phase": phase}

def overlay_board_flow(ctx: Any, base_out: Dict[str, Any], ds: str, *, is_latest: bool, owner: Any = None) -> Tuple[Dict[str, Any], bool]:
    if not is_latest or not isinstance(base_out, dict) or "error" in base_out or base_out.get("period") != 1:
        return base_out, False
    ex_real, ex_amv = base_out.get("real_pct") or {}, base_out.get("amv_pct") or {}
    targets = set(ex_real) | set(ex_amv) | set(base_out.get("bull") or {}) | set(base_out.get("flow_calc") or {})
    board_pct, phase, meta = get_board_live_pct(ctx, ds, extra_codes=targets, owner=owner)
    if not board_pct or not meta:
        return base_out, False
    scope = targets if base_out.get("level") else (targets | set(board_pct))
    new_real, new_div, matched = dict(ex_real), dict(base_out.get("diverge") or {}), False
    for bc in scope:
        if bc in board_pct:
            new_real[bc], matched = board_pct[bc], True
            if (a := ex_amv.get(bc)) is not None:
                new_div[bc] = round(a - board_pct[bc], 2)
    if not matched:
        return base_out, False
    return {**base_out, "real_pct": new_real, "diverge": new_div, "real_pct_date": meta["date"],
            "real_pct_asof": meta["asof"], "live_phase": phase, "real_pct_live": True}, True

def live_all_a_pct(ctx: Any, eod_date: Any) -> Optional[float]:
    if not should_overlay(ctx, eod_date)[0]:
        return None
    if not isinstance((rec := lookup_quote(live_indices_safe(ctx, allow_fetch=True, wait_s=1.0), "880008.SH")), dict):
        return None
    snap_d8 = _snap_date8({}, {"880008.SH": rec}) or _snap_date8(get_live_snapshot(ctx, codes=["880008.SH"], allow_fetch=False), {})
    if not _is_live_date_fresh(snap_d8, norm_date8(eod_date), ctx):
        return None
    return round(pct, 2) if (pct := quote_pct(rec)) is not None else None

def daily_bars_cached(ctx: Any, q: Any, glb: str, count: int) -> List[Any]:
    if _store._is_sim_replay(ctx):
        return list(q.daily_bars(glb, count) or [])
    cur_dt, phase = _dt.datetime.now(), ""
    if callable(fn := getattr(getattr(ctx, "trade_clock", None), "market_phase", None)):
        with contextlib.suppress(Exception):
            phase = fn(cur_dt)
    after_close = (phase == "post_close") or (phase == "" and (cur_dt.hour, cur_dt.minute) >= (15, 5))
    ck, now_mono = (id(q), glb, int(count), cur_dt.strftime("%Y%m%d")), time.monotonic()
    with _LIVE_LOCK:
        if (hit := _DAILY_BARS_CACHE.get(ck)) is not None:
            ts, bars, frozen, q_ref = hit
            if ((q_ref is None) or (q_ref() is q)) and (now_mono - ts) < (_DAILY_BARS_TTL_FROZEN if frozen else _DAILY_BARS_TTL_INTRADAY):
                return bars
    bars = list(q.daily_bars(glb, count) or [])
    if bars:
        q_ref = None
        with contextlib.suppress(TypeError):
            q_ref = weakref.ref(q)
        with _LIVE_LOCK:
            if len(_DAILY_BARS_CACHE) > 32:
                _DAILY_BARS_CACHE.clear()
            _DAILY_BARS_CACHE[ck] = (now_mono, bars, after_close, q_ref)
    return bars
