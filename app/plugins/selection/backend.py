# -*- coding: utf-8 -*-
"""selection 插件后端：选股页根路径端点、多期历史快照切换与入选至今累计涨幅追踪。"""
from __future__ import annotations

import contextlib
from datetime import datetime
import threading
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.shared.live_overlay import build_quote_index, get_live_snapshot, lookup_quote, should_overlay
from app.shared.panel_io import read_panel as _panel
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float as _as_float

_pool = load_sibling_module(__file__, __package__ or "", "selection", "pool")
_etf = load_sibling_module(__file__, __package__ or "", "selection", "etf")
_slots = load_sibling_module(__file__, __package__ or "", "selection", "slots")

AMV_DB, THS_DB, SEL_POOL_KEEP = _pool.AMV_DB, _pool.THS_DB, _pool.SEL_POOL_KEEP
SELECTION_PRODUCE_BY, SELECTION_SKELETON = _etf.SELECTION_PRODUCE_BY, _etf.SELECTION_SKELETON
ETF_SNAP, ETF_ROW_FIELDS, _VOL20_CACHE = _etf.ETF_SNAP, _etf.ETF_ROW_FIELDS, _etf._VOL20_CACHE
_vol_avg20, _live_vol_ratio, _freshness, _etf_code = _etf._vol_avg20, _etf._live_vol_ratio, _etf._freshness, _etf._etf_code
_is_custom_board, _dash_date, _code_norm = _pool._is_custom_board, _pool._dash_date, _pool._code_norm
build_selection_prefs, build_selection_prefs_save = _etf.build_selection_prefs, _etf.build_selection_prefs_save
build_selection_pool_add, build_selection_pool_remove = _pool.build_selection_pool_add, _pool.build_selection_pool_remove
build_selection_board_options = _pool.build_selection_board_options

HIST_KEEP = 30
_HIST_LOCK = threading.Lock()
_HIST_BAR_CACHE: Dict[str, Any] = {"day": "", "bars": {}}
DATA_CONTRACT: dict[str, str] = {
    "selection": "GET /api/selection —— 盘后/多期选股快照与入选涨幅追踪（selection 域 root 挂载）",
    "selection_prefs": "GET|POST /api/selection_prefs —— 筛选偏好（selection 域受控写）",
    "selection_pool": "GET /api/selection_pool?date= ／ POST /api/selection_pool/add|remove —— 选股池（selection 域）",
    "selection_board_options": "GET /api/selection_board_options —— 板块筛选候选（selection 域）",
}


class SelectionPrefsBody(BaseModel):
    pools: Optional[List[str]] = None; ma: Optional[Dict[str, Any]] = None; pin: Optional[Dict[str, Any]] = None
    inds: Optional[List[str]] = None; cons: Optional[List[str]] = None; boards: Optional[List[Dict[str, Any]]] = None
    sigs: Optional[Dict[str, Any]] = None; boardOn: Optional[bool] = None; hot: Optional[Dict[str, Any]] = None
    maBy: Optional[Dict[str, Any]] = None; ntype: Optional[Dict[str, Any]] = None; mcap: Optional[Dict[str, Any]] = None
    liveGroups: Optional[List[str]] = None; mainline: Optional[str] = None; zgClean: Optional[bool] = None
    top30Strats: Optional[List[str]] = None; byGroup: Optional[Dict[str, Any]] = None


class SelectionPoolAddBody(BaseModel):
    code: str; name: str = ""; group: str = ""; sig: str = ""


class SelectionPoolRemoveBody(BaseModel):
    code: str


class SelectionSlotSaveBody(BaseModel):
    id: str; name: str = ""; desc: str = ""; code: str


class SelectionSlotDeleteBody(BaseModel):
    id: str


def _now_dt() -> datetime:
    return datetime.now()


def _ctx_now(ctx: Any) -> datetime:
    return _pool._ctx_now(ctx, now_fn=_now_dt)


def _mmdd_groups(wl: Dict[str, Any]) -> List[Dict[str, Any]]:
    return _pool._mmdd_groups(wl, now_fn=_now_dt)


def _mmdd_to_date(nm: str) -> str:
    return _pool._mmdd_to_date(nm, now_fn=_now_dt)


def _snap_date10(doc: Any, eff_now_fn: Any = None) -> str:
    if not isinstance(doc, dict):
        return ""
    meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
    asof = doc.get("asof") if isinstance(doc.get("asof"), dict) else {}
    raw = doc.get("date") or meta.get("signal_date") or meta.get("trade_date") or asof.get("signal_date") or ""
    return _dash_date(raw, now_fn=eff_now_fn)


def _snap_hits(doc: Any) -> int:
    if not isinstance(doc, dict):
        return 0
    st = doc.get("stats") if isinstance(doc.get("stats"), dict) else {}
    if (h := st.get("hits")) is not None:
        with contextlib.suppress(TypeError, ValueError):
            return int(h)
    seen = {
        str(r.get("code") or r.get("ts_code") or r.get("code6") or "").strip()
        for g in (doc.get("groups") or ()) if isinstance(g, dict)
        for r in (g.get("rows") or ()) if isinstance(r, dict)
    }
    seen.discard("")
    return len(seen)


def _row_raw_close(r: Dict[str, Any]) -> Optional[float]:
    if r.get("suspended") is True:
        return None
    for k in ("entry_price", "close", "price"):
        if (v := _as_float(r.get(k))) is not None and v > 0:
            return round(v, 4)
    sp = r.get("spark")
    if isinstance(sp, dict) and isinstance(cs := sp.get("close"), list):
        for raw in reversed(cs):
            if (v := _as_float(raw)) is not None and v > 0:
                return round(v, 4)
    return None


def _row_code(r: Dict[str, Any]) -> str:
    raw = str(r.get("code") or r.get("ts_code") or r.get("code6") or "").strip()
    return _code_norm(raw) if raw else ""


def _index_raw_prices(doc: Any) -> Dict[str, float]:
    out: Dict[str, float] = {}
    if not isinstance(doc, dict):
        return out
    groups = list(doc.get("groups") or ())
    if isinstance(lpw := doc.get("leader_pullback_watch"), dict):
        groups.append(lpw)
    for g in groups:
        if isinstance(g, dict):
            for r in (g.get("rows") or ()):
                if isinstance(r, dict) and (c := _row_code(r)) and c not in out and (px := _row_raw_close(r)) is not None:
                    out[c] = px
    return out


def _history_root(ctx: Any) -> Any:
    from pathlib import Path  # noqa: PLC0415
    if (explicit := getattr(ctx, "panel_history_dir", None)) is not None:
        return Path(explicit) if Path(explicit).is_dir() else None
    for attr in ("panel_dir", "data_dir"):
        if (base := getattr(ctx, attr, None)) is not None and (cand := Path(base).parent / "panel_history").is_dir():
            return cand
    return None


def _read_panel_history_snap(ctx: Any, d8: str) -> Optional[Dict[str, Any]]:
    import gzip  # noqa: PLC0415
    import json  # noqa: PLC0415
    if len(d8) != 8 or not d8.isdigit() or (hroot := _history_root(ctx)) is None or not (day_dir := hroot / d8).is_dir():
        return None
    for fname, is_gz in (("selection_latest.json", False), ("selection_latest.json.gz", True)):
        fpath = day_dir / fname
        if fpath.is_file():
            with contextlib.suppress(Exception):
                text = gzip.decompress(fpath.read_bytes()).decode("utf-8") if is_gz else fpath.read_text(encoding="utf-8")
                if isinstance(doc := json.loads(text), dict) and doc.get("groups"):
                    return doc
    return None


def _maybe_archive_latest(ctx: Any, snap: Any, eff_now_fn: Any) -> None:
    if _pool._is_replay_ctx(ctx) or not isinstance(snap, dict) or not snap.get("groups"):
        return
    if str((snap.get("meta") or {}).get("mode") or snap.get("mode") or "") == "intraday":
        return
    rd, wr = getattr(ctx, "output_read", None), getattr(ctx, "output_write", None)
    d10 = _snap_date10(snap, eff_now_fn) if (callable(rd) and callable(wr)) else ""
    if len(d8 := d10.replace("-", "")) != 8 or not d8.isdigit():
        return
    with _HIST_LOCK, contextlib.suppress(Exception):
        if not isinstance(rd("selection", f"hist_{d8}", default=None), dict):
            wr(f"hist_{d8}", snap)
        idx_doc = rd("selection", "hist_index", default=None)
        entries = list((idx_doc.get("periods") if isinstance(idx_doc, dict) else None) or ())
        by_d = {str(it.get("date")): dict(it) for it in entries if isinstance(it, dict) and it.get("date")}
        by_d[d10] = {"date": d10, "hits": _snap_hits(snap), "kind": "snapshot"}
        kept = [by_d[k] for k in sorted(by_d.keys(), reverse=True)[:HIST_KEEP]]
        if not isinstance(idx_doc, dict) or idx_doc.get("periods") != kept:
            wr("hist_index", {"periods": kept})


def _pool_archive_map(ctx: Any, eff_now_fn: Any) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    with contextlib.suppress(Exception):
        if isinstance(wl := _panel(ctx, "watchlist"), dict):
            all_items = [x for x in (wl.get("items") or ()) if isinstance(x, dict) and str(x.get("kind") or "stock") == "stock"]
            for g in _pool._mmdd_groups(wl, now_fn=eff_now_fn):
                d10, gid = _pool._mmdd_to_date(g.get("name"), now_fn=eff_now_fn), str(g.get("id") or "")
                if d10 and gid:
                    rows = [
                        {"code": _code_norm(it.get("code")), "name": str(it.get("name") or ""), "group": "选股池",
                         "sig": "", "added_at": str(it.get("added_at") or ""), "order": int(it.get("order") or idx)}
                        for idx, it in enumerate(all_items)
                        if (str(it.get("group") or "") == gid or gid in (it.get("groups") or ())) and str(it.get("code") or "").strip()
                    ]
                    if rows:
                        out[d10] = sorted(rows, key=lambda x: (x["order"], x["added_at"]))
    with contextlib.suppress(Exception):
        pools, _ = _pool._sel_pools_doc(ctx)
        for d10, node in (pools or {}).items():
            if d10 and d10 not in out and isinstance(node, dict) and (its := node.get("items")):
                rows = [
                    {"code": _code_norm(it.get("code")), "name": str(it.get("name") or ""),
                     "group": str(it.get("group") or "选股池") or "选股池", "sig": str(it.get("sig") or ""),
                     "added_at": str(it.get("added_at") or ""), "order": int(it.get("order") or idx)}
                    for idx, it in enumerate(its) if isinstance(it, dict) and str(it.get("code") or "").strip()
                ]
                if rows:
                    out[d10] = rows
    return out


def _build_pool_period_snap(d10: str, items: List[Dict[str, Any]], board_map_ref: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    bm = board_map_ref if isinstance(board_map_ref, dict) else {}
    by_grp: Dict[str, List[Dict[str, Any]]] = {"当日选股": []}
    for it in items:
        if not (code := _code_norm(it.get("code"))):
            continue
        c6 = code.split(".")[0]
        b_info = bm.get(c6) if isinstance(bm.get(c6), dict) else {}
        ind_name, ind_code = ((b_info.get("ind") or [None])[0]) or "", ((b_info.get("ind_codes") or [""])[0]) or ""
        con_name, sig_code = ((b_info.get("con") or [None])[0]) or "", str(it.get("sig") or "").strip()
        grp_raw = str(it.get("group") or "").strip()
        grp_name = "选股池" if (not grp_raw or grp_raw.startswith("sel_")) else grp_raw
        row: Dict[str, Any] = {
            "code": code, "code6": c6, "name": str(it.get("name") or code), "group": grp_name, "sig": sig_code,
            "badge": {"label": sig_code or grp_name[:2], "cls": "q", "desc": f"{d10} 入选记录"},
            "zg_clean": True, "entry_date": d10,
            "sector": {"code": ind_code, "name": ind_name} if ind_name else None,
            "concept": {"n": con_name, "src": "hot"} if con_name else None,
        }
        by_grp["当日选股"].append(row)
        if grp_name != "当日选股":
            by_grp.setdefault(grp_name, []).append(dict(row))
    groups = [{"key": k, "name": k, "count": len(rs), "clean_count": len(rs), "rows": rs} for k, rs in by_grp.items() if rs]
    return {
        "meta": {"schema_version": "1.0.0", "document_type": "selection", "generated_at": f"{d10} 18:00:00",
                 "source": "archive:selection_pool", "producer": "selection_history_pool",
                 "trade_date": d10, "signal_date": d10, "period_kind": "pool"},
        "date": d10, "asof": {"signal_date": d10, "quote": [d10]}, "filters": {}, "filter_options": {},
        "group_sigs": {}, "group_filters": {}, "board_map": bm, "hot_concepts": {},
        "stats": {"hits": len(by_grp["当日选股"]), "groups": len(groups), "scored": 0},
        "warnings": [], "score_warn": [], "groups": groups,
    }


def _discover_periods(ctx: Any, *, cur_now: datetime, eff_now_fn: Any, slot_key: str, active_snap: Any) -> List[Dict[str, Any]]:
    from pathlib import Path  # noqa: PLC0415
    replay, cutoff_d8, found = _pool._is_replay_ctx(ctx), cur_now.strftime("%Y%m%d"), {}

    def _put(d10: str, kind: str, hits: int) -> None:
        d8 = d10.replace("-", "")
        if len(d8) != 8 or not d8.isdigit() or (replay and d8 > cutoff_d8):
            return
        prev = found.get(d10)
        if prev is None or (prev.get("kind") != "snapshot" and kind == "snapshot"):
            found[d10] = {"date": d10, "mmdd": d10[5:], "kind": kind, "hits": max(0, int(hits or 0))}
        elif hits and not prev.get("hits"):
            prev["hits"] = int(hits)

    if isinstance(active_snap, dict) and active_snap.get("groups") and (d0 := _snap_date10(active_snap, eff_now_fn)):
        _put(d0, str((active_snap.get("meta") or {}).get("period_kind") or "snapshot"), _snap_hits(active_snap))
    if slot_key and slot_key != _slots.BUILTIN_DEFAULT_ID:
        return [{**found[k], "is_latest": (i == 0)} for i, k in enumerate(sorted(found.keys(), reverse=True))]

    if isinstance(snap_lat := _panel(ctx, "selection_latest"), dict) and snap_lat.get("groups") and (dl := _snap_date10(snap_lat, eff_now_fn)):
        _put(dl, "snapshot", _snap_hits(snap_lat))
    if callable(rd := getattr(ctx, "output_read", None)):
        with contextlib.suppress(Exception):
            idx_doc = rd("selection", "hist_index", default=None)
            for it in ((idx_doc.get("periods") if isinstance(idx_doc, dict) else None) or ()):
                if isinstance(it, dict) and (d10 := _dash_date(it.get("date"), now_fn=eff_now_fn)):
                    _put(d10, str(it.get("kind") or "snapshot"), int(it.get("hits") or 0))
    if (ddir := getattr(ctx, "data_dir", None)) is not None:
        with contextlib.suppress(Exception):
            for p in Path(ddir).glob("hist_*.json"):
                if len(stem8 := p.stem[5:]) == 8 and stem8.isdigit():
                    _put(f"{stem8[:4]}-{stem8[4:6]}-{stem8[6:8]}", "snapshot", 0)
    if (hroot := _history_root(ctx)) is not None:
        with contextlib.suppress(Exception):
            for sub in hroot.iterdir():
                if sub.is_dir() and len(sub.name) == 8 and sub.name.isdigit():
                    if (sub / "selection_latest.json").is_file() or (sub / "selection_latest.json.gz").is_file():
                        _put(f"{sub.name[:4]}-{sub.name[4:6]}-{sub.name[6:8]}", "snapshot", 0)
    for d10, rows in _pool_archive_map(ctx, eff_now_fn).items():
        _put(d10, "pool", len(rows))
    return [{**found[k], "is_latest": (i == 0)} for i, k in enumerate(sorted(found.keys(), reverse=True)[:HIST_KEEP])]


def _load_historical_doc(ctx: Any, want_d10: str, *, cur_now: datetime, eff_now_fn: Any, latest_snap: Any) -> Tuple[Optional[Dict[str, Any]], str]:
    replay, cutoff_d8, d8 = _pool._is_replay_ctx(ctx), cur_now.strftime("%Y%m%d"), want_d10.replace("-", "")
    if len(d8) != 8 or not d8.isdigit() or (replay and d8 > cutoff_d8):
        return None, ""
    if isinstance(latest_snap, dict) and latest_snap.get("groups") and _snap_date10(latest_snap, eff_now_fn) == want_d10:
        return latest_snap, "snapshot"
    if callable(rd := getattr(ctx, "output_read", None)):
        with contextlib.suppress(Exception):
            if isinstance(doc := rd("selection", f"hist_{d8}", default=None), dict) and doc.get("groups"):
                return doc, "snapshot"
    if (pdoc := _read_panel_history_snap(ctx, d8)) is not None:
        return pdoc, "snapshot"
    pool_map = _pool_archive_map(ctx, eff_now_fn)
    if want_d10 in pool_map:
        lat_d10 = _snap_date10(latest_snap, eff_now_fn) if isinstance(latest_snap, dict) else ""
        safe_bm = latest_snap.get("board_map") if (isinstance(latest_snap, dict) and (not replay or (lat_d10 and lat_d10.replace("-", "") <= cutoff_d8))) else None
        return _build_pool_period_snap(want_d10, pool_map[want_d10], safe_bm), "pool"
    return None, ""


def _quote_valid_price(q: Optional[Dict[str, Any]]) -> Tuple[Optional[float], bool]:
    if not isinstance(q, dict):
        return None, False
    if q.get("suspended") is True or ("volume" in q and (_as_float(q.get("volume")) or 0.0) <= 0.0 and (_as_float(q.get("amount")) or 0.0) <= 0.0):
        return None, True
    px = _as_float(q.get("price"))
    return (round(px, 4), False) if (px is not None and px > 0) else (None, False)


def _lookup_bars_cutoff(ctx: Any, codes: List[str], entry_d8: str, cutoff_d8: str) -> Tuple[Dict[str, float], Dict[str, Optional[float]]]:
    q_facade = getattr(ctx, "quotes", None)
    if not codes or q_facade is None or hasattr(q_facade, "live_calls") or not callable(getattr(q_facade, "daily_bars", None)):
        return {}, {}
    replay, norm_fn = _pool._is_replay_ctx(ctx), getattr(q_facade, "normalize", None)
    if not replay and _HIST_BAR_CACHE.get("day") != cutoff_d8:
        _HIST_BAR_CACHE.update({"day": cutoff_d8, "bars": {}})
    cache_book: Dict[str, List[Tuple[str, float, float]]] = {} if replay else _HIST_BAR_CACHE["bars"]
    parsed_by_code: Dict[str, List[Tuple[str, float, float]]] = {}
    mkt_last_d8 = ""
    for code in codes[:120]:
        glb = ""
        if callable(norm_fn):
            with contextlib.suppress(Exception):
                glb = str(norm_fn(code) or "")
        if not glb:
            c6 = code.split(".")[0]
            sfx = code.split(".")[1].lower() if "." in code else ("sh" if c6[:1] in "659" else ("bj" if (c6.startswith("920") or c6[:1] in "48") else "sz"))
            glb = f"{sfx}{c6}" if len(c6) == 6 and c6.isdigit() else ""
        if not glb:
            continue
        series = cache_book.get(glb)
        if series is None:
            series = []
            with contextlib.suppress(Exception):
                for b in (q_facade.daily_bars(glb, count=60) or ()):
                    t = getattr(b, "time", None)
                    d_s = t.strftime("%Y%m%d") if hasattr(t, "strftime") else str(getattr(b, "date", "") or "").replace("-", "")[:8]
                    cl, vol = _as_float(getattr(b, "close", None)), _as_float(getattr(b, "volume_lots", None))
                    vol = _as_float(getattr(b, "volume", 1.0)) if vol is None else vol
                    if len(d_s) == 8 and d_s.isdigit() and cl is not None and cl > 0:
                        series.append((d_s, round(cl, 4), float(vol if vol is not None else 1.0)))
            series.sort(key=lambda x: x[0])
            cache_book[glb] = series
        if cut := [x for x in series if x[0] <= cutoff_d8]:
            parsed_by_code[code] = cut
            if cut[-1][0] > mkt_last_d8:
                mkt_last_d8 = cut[-1][0]
    entry_out, curr_out = {}, {}
    for code, cut in parsed_by_code.items():
        if entry_d8 and (hit_e := next((x for x in reversed(cut) if x[0] == entry_d8), None)) is not None and hit_e[2] > 0:
            entry_out[code] = hit_e[1]
        last_b = cut[-1]
        curr_out[code] = None if ((mkt_last_d8 and last_b[0] < mkt_last_d8) or last_b[2] <= 0) else last_b[1]
    return entry_out, curr_out


def _attach_tracking(
    ctx: Any, out: Dict[str, Any], *, raw_src: Dict[str, Any], latest_snap: Any,
    cur_now: datetime, eff_now_fn: Any, periods: List[Dict[str, Any]],
    is_hist_period: bool, period_kind: str, inject_rows: bool,
) -> Dict[str, Any]:
    replay, cutoff_d8 = _pool._is_replay_ctx(ctx), cur_now.strftime("%Y%m%d")
    snap_d10 = _snap_date10(raw_src, eff_now_fn) or _snap_date10(out, eff_now_fn)
    snap_d8, raw_entry_px = snap_d10.replace("-", ""), _index_raw_prices(raw_src)
    all_codes, seen_c = [], set()
    groups = list(out.get("groups") or ()) + ([lpw] if isinstance(lpw := out.get("leader_pullback_watch"), dict) else [])
    for g in groups:
        if isinstance(g, dict):
            for r in (g.get("rows") or ()):
                if isinstance(r, dict) and (c := _row_code(r)) and c not in seen_c:
                    seen_c.add(c); all_codes.append(c)

    q_idx: Dict[str, Dict[str, Any]] = {}
    live_applied = bool((out.get("meta") or {}).get("live_pct_applied"))
    if all_codes and (is_hist_period or live_applied) and callable(getattr(getattr(ctx, "quotes", None), "live_snapshot", None)):
        use_live = True if (replay or live_applied) else should_overlay(ctx, snap_d10, now=cur_now)[0]
        lsnap = (
            get_live_snapshot(ctx, codes=(all_codes[:300] if (replay or is_hist_period) else None), include_etf=False, allow_fetch=True, wait_s=1.0, now=cur_now)
            if use_live else
            get_live_snapshot(ctx, include_etf=False, allow_fetch=False, for_date=(cutoff_d8 or None), now=cur_now)
        )
        snap_td8 = _etf._norm_date8(lsnap.get("trade_date"))
        if not replay or (bool(snap_td8) and snap_td8 <= cutoff_d8):
            q_idx = build_quote_index(lsnap.get("quotes") or {})

    latest_px_map: Dict[str, float] = {}
    if is_hist_period and isinstance(latest_snap, dict):
        lat_d8 = _snap_date10(latest_snap, eff_now_fn).replace("-", "")
        if lat_d8 and lat_d8 >= snap_d8 and (not replay or lat_d8 <= cutoff_d8):
            latest_px_map = _index_raw_prices(latest_snap)

    need_bar_codes = [
        c for c in all_codes
        if (period_kind == "pool" and c not in raw_entry_px)
        or (is_hist_period and lookup_quote(q_idx, c) is None and c not in latest_px_map)
    ]
    bar_entry_map, bar_curr_map = _lookup_bars_cutoff(ctx, need_bar_codes, snap_d8, cutoff_d8) if need_bar_codes else ({}, {})

    tracking: Dict[str, Dict[str, Any]] = {}
    for c in all_codes:
        ep = raw_entry_px.get(c) if c in raw_entry_px else bar_entry_map.get(c)
        q_px, q_susp = _quote_valid_price(lookup_quote(q_idx, c))
        cp = None if q_susp else (q_px if q_px is not None else ((latest_px_map.get(c) if c in latest_px_map else bar_curr_map.get(c)) if is_hist_period else ep))
        spct = round((cp / ep - 1.0) * 100.0, 2) if (ep is not None and ep > 0 and cp is not None and cp > 0) else None
        tracking[c] = {"entry_date": snap_d10, "entry_price": ep, "curr_price": cp, "since_pct": spct, **({"suspended": True} if q_susp else {})}

    out["meta"] = {
        **dict(out.get("meta") or {}),
        "periods": periods, "active_date": snap_d10, "is_latest_period": not is_hist_period,
        "period_kind": period_kind, "price_cutoff": cur_now.strftime("%Y-%m-%d"), "tracking": tracking,
    }
    if inject_rows:
        def _enrich_rows(rows: List[Any]) -> List[Any]:
            enriched: List[Any] = []
            for r in rows:
                if not isinstance(r, dict):
                    enriched.append(r); continue
                nr, tk = dict(r), tracking.get(_row_code(r)) or {}
                ed = _dash_date(nr.get("entry_date"), now_fn=eff_now_fn) or tk.get("entry_date") or snap_d10
                ep_raw = _as_float(nr.get("entry_price"))
                ep = round(ep_raw, 4) if (ep_raw is not None and ep_raw > 0) else tk.get("entry_price")
                cp = None if nr.get("suspended") is True else tk.get("curr_price")
                sp = round((cp / ep - 1.0) * 100.0, 2) if (ep is not None and ep > 0 and cp is not None and cp > 0) else None
                nr.update({"entry_date": ed, "entry_price": ep, "curr_price": cp, "since_pct": sp})
                if is_hist_period and cp is not None:
                    nr["price"] = cp
                enriched.append(nr)
            return enriched
        _etf._map_row_groups(out, _enrich_rows)
    return out


def build_selection_pool(ctx: Any, date: Any = "", today: Any = None) -> Dict[str, Any]:
    return _pool.build_selection_pool(ctx, date=date, today=today, now_fn=lambda: _ctx_now(ctx))


def build_selection(ctx: Any, slot: str = "", date: str = "", track: int = 0) -> Dict[str, Any]:
    replay, cur_now = _pool._is_replay_ctx(ctx), _ctx_now(ctx)
    eff_now_fn = (lambda: cur_now) if replay else _now_dt
    cutoff_d8, slot_key, want_raw = cur_now.strftime("%Y%m%d"), str(slot or "").strip(), str(date or "").strip()
    want_d10 = _dash_date(want_raw, now_fn=eff_now_fn) if want_raw else ""
    inject_rows = bool(track) or bool(want_raw)

    if slot_key and slot_key != _slots.BUILTIN_DEFAULT_ID:
        base = _etf.build_selection(ctx, now_fn=lambda: _ctx_now(ctx), slot=slot_key)
        if base.get("error") or not base.get("groups"):
            return base
        raw_slot = _slots.read_slot_snapshot(ctx, slot_key) or base
        if replay and (sd10 := _snap_date10(raw_slot, eff_now_fn)) and sd10.replace("-", "") > cutoff_d8:
            return _etf._error_selection(
                ctx, cur_now, _now_dt, eff_now_fn, f"server:selection:replay_sealed:{slot_key}",
                f"回放防剧透：插槽「{slot_key}」快照日 {sd10} 晚于当前回放日 {cur_now.strftime('%Y-%m-%d')}，已拦截未来数据。",
                meta_extra={"slot_id": slot_key, "periods": [], "price_cutoff": cur_now.strftime("%Y-%m-%d")},
                warnings=["replay_future_blocked"],
            )
        periods = _discover_periods(ctx, cur_now=cur_now, eff_now_fn=eff_now_fn, slot_key=slot_key, active_snap=raw_slot)
        return _attach_tracking(
            ctx, base, raw_src=raw_slot, latest_snap=raw_slot, cur_now=cur_now, eff_now_fn=eff_now_fn,
            periods=periods, is_hist_period=False, period_kind="snapshot", inject_rows=inject_rows,
        )

    raw_latest = _panel(ctx, "selection_latest")
    _maybe_archive_latest(ctx, raw_latest, eff_now_fn)
    latest_d10 = _snap_date10(raw_latest, eff_now_fn) if (isinstance(raw_latest, dict) and raw_latest.get("groups")) else ""
    latest_sealed = bool(replay and latest_d10 and latest_d10.replace("-", "") > cutoff_d8)
    periods = _discover_periods(ctx, cur_now=cur_now, eff_now_fn=eff_now_fn, slot_key="", active_snap=(None if latest_sealed else raw_latest))
    top_period_d10 = periods[0]["date"] if periods else ""

    clamped_from = ""
    if replay and want_d10 and want_d10.replace("-", "") > cutoff_d8:
        clamped_from, want_d10 = want_d10, top_period_d10

    target_d10 = want_d10 or (top_period_d10 if latest_sealed else "")
    if target_d10 and (latest_sealed or target_d10 != latest_d10):
        hist_doc, p_kind = _load_historical_doc(ctx, target_d10, cur_now=cur_now, eff_now_fn=eff_now_fn, latest_snap=raw_latest)
        if hist_doc is None:
            return _etf._error_selection(
                ctx, cur_now, _now_dt, eff_now_fn, "server:selection:period_missing",
                f"未找到期次 {target_d10} 的历史选股快照。",
                meta_extra={"slot_id": _slots.BUILTIN_DEFAULT_ID, "slot_name": "本机私有", "periods": periods,
                            "active_date": target_d10, "is_latest_period": False},
                warnings=["period_snapshot_missing"],
            )
        is_latest_p = bool(top_period_d10 and target_d10 == top_period_d10)
        out, meta = dict(hist_doc), {**dict(hist_doc.get("meta") or {}), "slot_id": _slots.BUILTIN_DEFAULT_ID, "slot_name": "本机私有"}
        if clamped_from:
            meta["replay_clamped_from"] = clamped_from
        ms_sig = meta.get("signal_date") or hist_doc.get("date") or target_d10
        out.update({
            "meta": meta,
            "pool": _pool.build_selection_pool(ctx, target_d10 if not is_latest_p else "", today=ms_sig, now_fn=eff_now_fn),
            "freshness": _freshness(hist_doc, now=cur_now),
            "mode": "intraday" if (replay and is_latest_p and str(hist_doc.get("mode") or "") == "intraday") else "postclose",
        })
        if is_latest_p:
            out = _etf._overlay_stock_rows(ctx, out, doc_date=target_d10, cur_now=cur_now)
            if not replay:
                out = _etf._attach_true_clusters(ctx, out)
        return _attach_tracking(
            ctx, out, raw_src=hist_doc, latest_snap=(None if latest_sealed else raw_latest),
            cur_now=cur_now, eff_now_fn=eff_now_fn, periods=periods,
            is_hist_period=(not is_latest_p), period_kind=p_kind, inject_rows=inject_rows,
        )

    if latest_sealed:
        return _etf._error_selection(
            ctx, cur_now, _now_dt, eff_now_fn, "server:selection:replay_missing",
            f"回放日 {cur_now.strftime('%Y-%m-%d')} 及之前暂无可用历史选股快照（已拦截未来快照防剧透）。",
            meta_extra={"slot_id": _slots.BUILTIN_DEFAULT_ID, "slot_name": "本机私有", "periods": [],
                        "price_cutoff": cur_now.strftime("%Y-%m-%d"),
                        **({"replay_clamped_from": clamped_from} if clamped_from else {})},
            warnings=["snapshot_missing"], score_warn=["snapshot_missing"],
        )

    base = _etf.build_selection(ctx, now_fn=lambda: _ctx_now(ctx), slot="")
    if base.get("error") or not base.get("groups"):
        if periods:
            base["meta"] = {**dict(base.get("meta") or {}), "periods": periods}
        return base
    live_doc = _etf._live_doc(ctx, now_fn=eff_now_fn)
    active_raw = live_doc if (base.get("mode") == "intraday" and isinstance(live_doc, dict)) else (raw_latest if isinstance(raw_latest, dict) else base)
    if clamped_from:
        base["meta"] = {**dict(base.get("meta") or {}), "replay_clamped_from": clamped_from}
    periods = _discover_periods(ctx, cur_now=cur_now, eff_now_fn=eff_now_fn, slot_key="", active_snap=active_raw)
    return _attach_tracking(
        ctx, base, raw_src=active_raw, latest_snap=raw_latest, cur_now=cur_now, eff_now_fn=eff_now_fn,
        periods=periods, is_hist_period=False, period_kind="snapshot", inject_rows=inject_rows,
    )


def build_selection_etf(ctx: Any) -> Dict[str, Any]:
    return _etf.build_selection_etf(ctx, now_fn=lambda: _ctx_now(ctx))


def build_selection_live(ctx: Any) -> Dict[str, Any]:
    return _etf.build_selection_live(ctx, now_fn=lambda: _ctx_now(ctx))


def build_selection_quotes(ctx: Any, codes: str) -> Dict[str, Any]:
    return _etf.build_selection_quotes(ctx, codes, now_fn=lambda: _ctx_now(ctx))


def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/selection")
    def selection(slot: str = Query(default=""), date: str = Query(default=""), track: int = Query(default=0)) -> Dict[str, Any]:
        return build_selection(ctx, slot=slot, date=date, track=track)

    @router.post("/selection_slots")
    def _slots_save(body: SelectionSlotSaveBody) -> Dict[str, Any]:
        return _slots.save_slot(ctx, slot_id=body.id, name=body.name, desc=body.desc, code=body.code)

    def _slots_del(body: SelectionSlotDeleteBody) -> Dict[str, Any]: return _slots.delete_slot(ctx, body.id)
    def _prefs_save(body: SelectionPrefsBody) -> Dict[str, Any]: return build_selection_prefs_save(ctx, body)
    def _pool_add(body: SelectionPoolAddBody) -> Dict[str, Any]: return build_selection_pool_add(ctx, body)
    def _pool_rem(body: SelectionPoolRemoveBody) -> Dict[str, Any]: return build_selection_pool_remove(ctx, body)

    for path, fn, methods in (
        ("/selection_slots", lambda: _slots.list_slots(ctx), ["GET"]),
        ("/selection_slots/delete", _slots_del, ["POST"]),
        ("/selection_live", lambda: build_selection_live(ctx), ["GET"]),
        ("/selection_quotes", lambda codes=Query(default=""): build_selection_quotes(ctx, codes), ["GET"]),
        ("/selection_board_options", lambda: build_selection_board_options(ctx), ["GET"]),
        ("/selection_etf", lambda: build_selection_etf(ctx), ["GET"]),
        ("/selection_pool", lambda date=Query(default=""): build_selection_pool(ctx, date), ["GET"]),
        ("/selection_prefs", lambda: build_selection_prefs(ctx), ["GET"]),
        ("/selection_prefs", _prefs_save, ["POST"]),
        ("/selection_pool/add", _pool_add, ["POST"]),
        ("/selection_pool/remove", _pool_rem, ["POST"]),
    ):
        router.add_api_route(path, fn, methods=methods)
    return router
