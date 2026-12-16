# -*- coding: utf-8 -*-
"""selection 个股/ETF 快照、盘中量比、新鲜度与筛选偏好构建器。"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.shared.live_overlay import build_quote_index, get_live_snapshot, lookup_quote, should_overlay
from app.shared.panel_io import db_conn_opt as _conn, db_rows_safe as _rows, read_panel as _panel
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float as _as_float, is_finite as _finite

_pool = load_sibling_module(__file__, __package__ or "", "selection", "pool")
_slots = load_sibling_module(__file__, __package__ or "", "selection", "slots")
_is_replay_ctx, _effective_now, _effective_now_str = _pool._is_replay_ctx, _pool._ctx_now, _pool._ctx_now_str

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")
SELECTION_PRODUCE_BY = "18:00"
ETF_SNAP = "etf_snapshot_latest"
ETF_ROW_FIELDS = ("name", "cat", "sub", "pct", "pct5", "pct20", "above_ma20", "dist_hi60", "ratio", "split_suspect")
_VOL20_CACHE: Dict[str, Any] = {"day": "", "map": {}}
SELECTION_SKELETON: Dict[str, Any] = {
    "meta": {"schema_version": "1.0.0", "document_type": "selection", "generated_at": None, "source": None},
    "date": "", "error": None, "asof": {}, "filters": {}, "filter_options": {},
    "group_sigs": {}, "group_filters": {}, "board_map": {}, "hot_concepts": {},
    "stats": {"hits": 0, "groups": 0, "scored": 0}, "warnings": [], "score_warn": [],
    "freshness": {"state": "unknown", "snapshot_date": "", "expected_date": "", "produce_by": None, "today_pending": False},
    "pool": None, "groups": [],
}


def _vol_avg20(ctx: Any, glbs: List[str]) -> Dict[str, float]:
    day = _effective_now(ctx).strftime("%Y%m%d")
    if _is_replay_ctx(ctx):
        book: Dict[str, Any] = {}
    else:
        if _VOL20_CACHE.get("day") != day:
            _VOL20_CACHE.update({"day": day, "map": {}})
        book = _VOL20_CACHE["map"]
    out: Dict[str, float] = {}
    for g in glbs:
        if g not in book:
            avg: Optional[float] = None
            try:
                rows = list(ctx.quotes.daily_bars(g, count=21) or ())
                if rows and hasattr(getattr(rows[-1], "time", None), "strftime") and rows[-1].time.strftime("%Y%m%d") == day:
                    rows = rows[:-1]
                lots = [f for b in rows[-20:] if (f := _as_float(getattr(b, "volume_lots", None))) is not None and f > 0]
                if len(lots) >= 20:
                    avg = sum(lots) / 20.0
            except Exception:  # noqa: BLE001
                avg = None
            book[g] = avg
        if book[g] is not None:
            out[g] = book[g]
    return out


def _live_vol_ratio(total_hand: Any, avg20_lots: Any, em: Any) -> Optional[float]:
    try:
        total, base, minutes = float(total_hand), float(avg20_lots), int(em)
    except (TypeError, ValueError):
        return None
    return round((total / float(minutes)) / (base / 240.0), 2) if (total > 0 and base > 0 and minutes > 0) else None


def _freshness(snap: Dict[str, Any], now: Any = None) -> Dict[str, Any]:
    meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
    snap_date = str(snap.get("date") or meta.get("signal_date") or "")
    out: Dict[str, Any] = {"state": "unknown", "snapshot_date": snap_date, "expected_date": "", "produce_by": SELECTION_PRODUCE_BY, "today_pending": False}
    now = now or datetime.now()
    if not snap_date or now.weekday() >= 5:
        return out
    today = now.strftime("%Y-%m-%d")
    if now.strftime("%H:%M") < SELECTION_PRODUCE_BY:
        out.update({"state": "fresh", "expected_date": today} if snap_date == today else {"today_pending": True})
    else:
        out.update({"expected_date": today, "state": "stale" if snap_date < today else "fresh"})
    return out


def _norm_date8(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if hasattr(value, "strftime"):
        try:
            return str(value.strftime("%Y%m%d"))
        except Exception:  # noqa: BLE001
            return ""
    if not (m := _DATE8_RE.match(str(value).strip())):
        return ""
    d8 = "".join(m.groups())
    try:
        datetime.strptime(d8, "%Y%m%d")
        return d8
    except ValueError:
        return ""


def _cached_vol_avg20(ctx: Any, code: Any, today8: str) -> Optional[float]:
    book = _VOL20_CACHE.get("map")
    if _is_replay_ctx(ctx) or not today8 or _VOL20_CACHE.get("day") != today8 or not isinstance(book, dict) or not book:
        return None
    raw = str(code or "").strip()
    if raw in book:
        return _as_float(book.get(raw))
    if raw and callable(norm_fn := getattr(getattr(ctx, "quotes", None), "normalize", None)):
        try:
            g = norm_fn(raw)
        except Exception:  # noqa: BLE001
            g = None
        if g and g in book:
            return _as_float(book.get(g))
    return None


def _elapsed_minutes(ctx: Any, now_dt: datetime, asof: Any = None, *, frozen_close: bool = False) -> Optional[int]:
    if frozen_close:
        return 240
    if callable(sec_fn := getattr(getattr(ctx, "trade_clock", None), "session_elapsed_seconds", None)):
        try:
            sec = float(sec_fn(now_dt))
            return max(1, min(240, int(round(sec / 60.0)))) if sec > 0 else 0
        except Exception:  # noqa: BLE001
            pass
    if callable(em_fn := getattr(getattr(ctx, "quotes", None), "elapsed_minutes", None)):
        s = str(asof or "").strip()
        hhmm = s[11:16] if (len(s) >= 16 and s[10] in (" ", "T")) else (s[:5] if (len(s) >= 5 and s[2] == ":") else now_dt.strftime("%H:%M"))
        try:
            return int(em_fn(hhmm))
        except Exception:  # noqa: BLE001
            pass
    hm = now_dt.hour * 60 + now_dt.minute
    return 0 if hm < 570 else (max(1, hm - 570) if hm <= 690 else (120 if hm < 780 else (min(240, 120 + hm - 780) if hm < 900 else 240)))


def _quote_pct(q: Dict[str, Any]) -> Optional[float]:
    for k in ("pct", "change_pct"):
        if (val := _as_float(q.get(k))) is not None:
            return val
    last, pre = _as_float(q.get("price")), _as_float(q.get("pre_close"))
    return (last - pre) / pre * 100.0 if (last and last > 0 and pre and pre > 0) else None


def _collect_group_codes(out: Dict[str, Any], limit: int = 300) -> List[str]:
    codes, seen = [], set()
    for g in (out.get("groups") or ()):
        for r in (g.get("rows") or () if isinstance(g, dict) else ()):
            if isinstance(r, dict) and (c := str(r.get("code") or r.get("ts_code") or r.get("code6") or "").strip()) and c not in seen:
                seen.add(c)
                codes.append(c)
                if len(codes) >= limit:
                    return codes
    return codes


def _map_row_groups(out: Dict[str, Any], fn: Callable[[List[Any]], List[Any]]) -> None:
    if isinstance(out.get("groups"), list):
        out["groups"] = [dict(g, rows=fn(g.get("rows") or [])) if isinstance(g, dict) else g for g in out["groups"]]
    if isinstance(lpw := out.get("leader_pullback_watch"), dict) and isinstance(lpw.get("rows"), list):
        out["leader_pullback_watch"] = dict(lpw, rows=fn(lpw["rows"]))


def _resolve_live_overlay(
    ctx: Any, doc_date: Any, cur_now: datetime, snap_meta: Dict[str, Any],
    *, include_etf: bool, replay_codes_fn: Callable[[], Optional[List[str]]],
) -> Tuple[str, bool, bool, bool, bool, Optional[int], Dict[str, Any], Dict[str, Dict[str, Any]]]:
    doc_date8, today8, replay = _norm_date8(doc_date), cur_now.strftime("%Y%m%d"), _is_replay_ctx(ctx)
    pre_applied = replay and bool(snap_meta.get("live_pct_applied"))
    if replay:
        phase, use_live = ("post_close" if (cur_now.hour * 60 + cur_now.minute) >= 900 else "intraday"), not pre_applied
    else:
        use_live, phase = should_overlay(ctx, doc_date, now=cur_now)
    if pre_applied:
        return phase, False, False, False, bool(snap_meta.get("frozen_close")), None, {}, {}
    if use_live:
        lsnap = get_live_snapshot(ctx, codes=(replay_codes_fn() if replay else None), include_etf=include_etf, allow_fetch=True, wait_s=1.5, now=cur_now)
        q_idx, snap_d8 = build_quote_index(lsnap.get("quotes") or {}), _norm_date8(lsnap.get("trade_date"))
        apply_live = bool(q_idx) and bool(snap_d8) and (snap_d8 == today8 or (doc_date8 and snap_d8 > doc_date8))
        frozen = bool(lsnap.get("frozen_close")) if apply_live else False
        return phase, apply_live, False, False, frozen, (_elapsed_minutes(ctx, cur_now, lsnap.get("asof"), frozen_close=frozen) if apply_live else None), lsnap, q_idx
    lsnap = get_live_snapshot(ctx, include_etf=include_etf, allow_fetch=False, for_date=(doc_date8 or None), now=cur_now)
    q_idx = build_quote_index(lsnap.get("quotes") or {})
    matched = bool(doc_date8 and _norm_date8(lsnap.get("trade_date")) == doc_date8)
    return phase, False, matched and bool(q_idx), matched, (bool(lsnap.get("frozen_close")) if matched else False), None, lsnap, q_idx


def _apply_overlay_meta(
    meta: Dict[str, Any], phase: str, cur_now: datetime,
    pre_applied: bool, apply_live: bool, matched_disk: bool, frozen: bool, lsnap: Dict[str, Any],
) -> Dict[str, Any]:
    meta["live_phase"] = phase
    if pre_applied:
        meta.setdefault("live_asof", cur_now.strftime("%Y-%m-%d %H:%M:%S"))
        meta.setdefault("live_trade_date", cur_now.strftime("%Y%m%d"))
        meta.update({"live_pct_applied": True, "frozen_close": (cur_now.hour * 60 + cur_now.minute) >= 900})
    else:
        has_snap = apply_live or matched_disk
        meta.update({"live_asof": lsnap.get("asof") if has_snap else None, "live_trade_date": lsnap.get("trade_date") if has_snap else None,
                     "live_pct_applied": bool(apply_live), "frozen_close": frozen})
    return meta


def _overlay_stock_rows(ctx: Any, out: Dict[str, Any], *, doc_date: Any, cur_now: datetime) -> Dict[str, Any]:
    meta = dict(out.get("meta") or {})
    pre_applied = _is_replay_ctx(ctx) and bool(meta.get("live_pct_applied"))
    phase, apply_live, attach_p5, matched_disk, frozen, em, lsnap, q_idx = _resolve_live_overlay(
        ctx, doc_date, cur_now, meta, include_etf=False, replay_codes_fn=lambda: _collect_group_codes(out),
    )
    if apply_live or attach_p5:
        vol_day = _norm_date8(lsnap.get("trade_date")) or cur_now.strftime("%Y%m%d")

        def _map_rows(rows: List[Any]) -> List[Any]:
            mapped: List[Any] = []
            for r in rows:
                if not isinstance(r, dict):
                    mapped.append(r)
                    continue
                nr, code = dict(r), r.get("code") or r.get("ts_code") or r.get("code6")
                q = lookup_quote(q_idx, code)
                if apply_live and q is not None:
                    if (q_pct := _quote_pct(q)) is not None:
                        nr["pct"] = round(q_pct, 2)
                    nr["pct_5m"] = round(p5, 2) if (p5 := _as_float(q.get("pct_5m"))) is not None else None
                    if (q_px := _as_float(q.get("price"))) is not None and q_px > 0:
                        for pk in ("price", "close"):
                            if pk in nr:
                                nr[pk] = round(q_px, 4)
                    if (q_vol := _as_float(q.get("volume"))) is not None and em and (avg20 := _as_float(q.get("vol_avg20")) or _cached_vol_avg20(ctx, code, vol_day)) is not None:
                        if (vr := _live_vol_ratio(q_vol, avg20, em)) is not None:
                            nr["vol_ratio"] = vr
                elif apply_live:
                    nr["pct_5m"] = round(p5, 2) if (p5 := _as_float(nr.get("pct_5m"))) is not None else None
                else:
                    nr["pct_5m"] = round(p5, 2) if (q is not None and (p5 := _as_float(q.get("pct_5m"))) is not None) else None
                mapped.append(nr)
            return mapped

        _map_row_groups(out, _map_rows)
    out["meta"] = _apply_overlay_meta(meta, phase, cur_now, pre_applied, apply_live, matched_disk, frozen, lsnap)
    return out


def _live_doc(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Optional[Dict[str, Any]]:
    doc = _panel(ctx, "selection_live")
    if not isinstance(doc, dict) or not doc.get("groups") or str((meta := doc.get("meta") or {}).get("mode") or "") != "intraday":
        return None
    return doc if str(meta.get("trade_date") or doc.get("date") or "") == _effective_now(ctx, now_fn).strftime("%Y-%m-%d") else None


def _live_freshness(doc: Dict[str, Any]) -> Dict[str, Any]:
    meta = doc.get("meta") or {}
    d = str(meta.get("trade_date") or doc.get("date") or "")
    return {"state": "fresh", "snapshot_date": d, "expected_date": d, "produce_by": SELECTION_PRODUCE_BY,
            "today_pending": False, "mode": "intraday", "generated_at": str(meta.get("generated_at") or "")}


def _attach_true_clusters(ctx: Any, out: Dict[str, Any]) -> Dict[str, Any]:
    ml, rb = _panel(ctx, "amv_mainline_latest"), _panel(ctx, "risk_badges_latest")
    ss = ml.get("stock_summary") if isinstance(ml, dict) else None
    rb_map = rb.get("by_code") if isinstance(rb, dict) else None
    if not (isinstance(ss, dict) and ss) and not (isinstance(rb_map, dict) and rb_map):
        return out

    def _fill(rows: List[Any]) -> List[Any]:
        for r in rows:
            if not isinstance(r, dict):
                continue
            c6 = str(r.get("code6") or str(r.get("code") or "").split(".")[0])
            if isinstance(ss, dict) and isinstance((st := ss.get(c6)), dict) and isinstance(st.get("true_cluster"), dict):
                r["true_cluster"] = st["true_cluster"]
            if isinstance(rb_map, dict) and isinstance((rb_it := rb_map.get(c6)), dict):
                r["risk_badge"] = rb_it
        return rows

    _map_row_groups(out, _fill)
    return out


def _error_selection(
    ctx: Any, cur_now: datetime, now_fn: Any, eff_now_fn: Any, source: str, error: str, *,
    meta_extra: Optional[Dict[str, Any]] = None, warnings: Optional[List[str]] = None,
    score_warn: Optional[List[str]] = None, fresh_snap: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    out = copy.deepcopy(SELECTION_SKELETON)
    out["meta"].update({"generated_at": _effective_now_str(ctx, now_fn), "source": source, **(meta_extra or {})})
    out["error"] = error
    if warnings:
        out["warnings"] = warnings
    if score_warn:
        out["score_warn"] = score_warn
    out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=eff_now_fn)
    out["freshness"] = _freshness(fresh_snap or {}, now=cur_now)
    return out


def _finalize_selection(
    ctx: Any, src: Dict[str, Any], *, cur_now: datetime, eff_now_fn: Any, doc_date: Any,
    mode: str, freshness: Dict[str, Any], today_sig: Any, meta_patch: Dict[str, Any], overwrite_meta: bool = False,
) -> Dict[str, Any]:
    out = dict(src)
    meta = dict(out.get("meta") or {})
    if overwrite_meta:
        meta.update(meta_patch)
    else:
        for k, v in meta_patch.items():
            meta.setdefault(k, v)
    out.update({"meta": meta, "pool": _pool.build_selection_pool(ctx, "", today=today_sig, now_fn=eff_now_fn),
                "freshness": freshness, "mode": mode})
    return _attach_true_clusters(ctx, _overlay_stock_rows(ctx, out, doc_date=doc_date, cur_now=cur_now))


def build_selection(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None, slot: str = "") -> Dict[str, Any]:
    replay, cur_now = _is_replay_ctx(ctx), _effective_now(ctx, now_fn)
    eff_now_fn = (lambda: cur_now) if replay else now_fn
    slot_key = str(slot or "").strip()

    if slot_key and slot_key != _slots.BUILTIN_DEFAULT_ID:
        if not _slots.SLOT_ID_RE.fullmatch(slot_key):
            return _error_selection(ctx, cur_now, now_fn, eff_now_fn, "server:selection:invalid_slot", f"非法选股插槽 ID：{slot_key}", meta_extra={"slot_id": slot_key})
        info = _slots.slot_info(ctx, slot_key) or {"id": slot_key, "name": slot_key, "kind": "custom_python"}
        snap_slot = _slots.read_slot_snapshot(ctx, slot_key)
        if not isinstance(snap_slot, dict) or not snap_slot.get("groups"):
            return _error_selection(
                ctx, cur_now, now_fn, eff_now_fn, f"server:selection:slot_missing:{slot_key}",
                f"插槽「{info.get('name') or slot_key}」尚未生成快照。请点击右上角 ⚙ 插槽设置中的「重算」生成，或运行 python tools/selection_engine.py --slot {slot_key}",
                meta_extra={"slot_id": slot_key, "slot_name": str(info.get("name") or slot_key), "slot_kind": str(info.get("kind") or "custom_python")},
                warnings=["slot_snapshot_missing"],
            )
        ms = snap_slot.get("meta") or {}
        return _finalize_selection(
            ctx, snap_slot, cur_now=cur_now, eff_now_fn=eff_now_fn, doc_date=snap_slot.get("date") or ms.get("trade_date") or "",
            mode="postclose", freshness=_freshness(snap_slot, now=cur_now), today_sig=ms.get("signal_date") or snap_slot.get("date") or "",
            meta_patch={"slot_id": slot_key, "slot_name": str(info.get("name") or ms.get("slot_name") or slot_key),
                        "slot_kind": str(info.get("kind") or ms.get("slot_kind") or "custom_python")}, overwrite_meta=True,
        )

    snap, live = _panel(ctx, "selection_latest"), _live_doc(ctx, now_fn=eff_now_fn)
    snap_date0 = _pool._dash_date(str((snap or {}).get("date") or ""), now_fn=eff_now_fn) if isinstance(snap, dict) else ""
    def_meta = {"slot_id": _slots.BUILTIN_DEFAULT_ID, "slot_name": "本机私有"}
    if live is not None and snap_date0 < cur_now.strftime("%Y-%m-%d"):
        sig = str((live.get("meta") or {}).get("signal_date") or (live.get("asof") or {}).get("signal_date") or live.get("date") or "")
        return _finalize_selection(ctx, live, cur_now=cur_now, eff_now_fn=eff_now_fn, doc_date=snap_date0,
                                   mode="intraday", freshness=_live_freshness(live), today_sig=sig, meta_patch=def_meta)
    if not isinstance(snap, dict) or not snap.get("groups"):
        return _error_selection(
            ctx, cur_now, now_fn, eff_now_fn, "server:selection:missing_snapshot",
            "快照未生成：selection_latest.json 不可读（文件缺失/JSON 损坏/groups 为空）。请跑 engine/collectors/selection_snapshot_builder.py（盘后链 selectionsnap 步会自动产）",
            warnings=["snapshot_missing"], score_warn=["snapshot_missing"], fresh_snap=snap if isinstance(snap, dict) else {},
        )
    ms = snap.get("meta") or {}
    return _finalize_selection(
        ctx, snap, cur_now=cur_now, eff_now_fn=eff_now_fn, doc_date=snap.get("date") or ms.get("trade_date") or "",
        mode="intraday" if (replay and str(snap.get("mode") or "") == "intraday") else "postclose",
        freshness=_freshness(snap, now=cur_now), today_sig=ms.get("signal_date") or snap.get("date") or "", meta_patch=def_meta,
    )


def _etf_daily_sigs(ctx: Any) -> Dict[str, List[str]]:
    if _is_replay_ctx(ctx):
        return {}
    out: Dict[str, List[str]] = {}
    with _conn(ctx, "buy_signal.db") as conn:
        if conn is not None:
            try:
                for code, ds in _rows(conn, "SELECT etf, daily_sigs FROM etf_signal WHERE daily_sigs IS NOT NULL AND daily_sigs<>''"):
                    if sigs := [s for s in str(ds).split(",") if s]:
                        out[str(code)] = sigs
            except Exception:  # noqa: BLE001
                return {}
    return out


def _sig_meta(ctx: Any) -> Dict[str, Dict[str, Any]]:
    snap = _panel(ctx, "selection_latest")
    groups = snap.get("group_sigs") if isinstance(snap, dict) else None
    if not isinstance(groups, dict):
        return {}
    return {str(x["code"]): {"label": x.get("label") or str(x["code"]), "cls": x.get("cls") or "", "desc": x.get("desc") or ""}
            for sigs in groups.values() for x in (sigs or []) if isinstance(x, dict) and x.get("code")}


def _etf_code(code: Any) -> Tuple[str, str]:
    raw, ex, body = str(code or "").strip().lower(), "", ""
    if len(raw) >= 8 and raw[:2] in ("sh", "sz"):
        ex, body = raw[:2], raw[2:8]
    elif "." in raw:
        body, _, sfx = raw.partition(".")
        ex = sfx if sfx in ("sh", "sz") else ""
    elif len(raw) == 6:
        body, ex = raw, ("sh" if raw[0] in "56" else ("sz" if raw[0] == "1" else ""))
    return (body, body + (".SH" if ex == "sh" else ".SZ")) if (len(body) == 6 and body.isdigit() and ex) else ("", "")


def build_selection_etf(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    snap = _panel(ctx, ETF_SNAP)
    if not isinstance(snap, dict) or not isinstance(snap.get("rows"), list) or not snap["rows"]:
        return {
            "ok": False, "date": "", "rows": [], "cats": [], "meta": {}, "stats": {"rows": 0, "by_cat": {}},
            "error": "ETF 快照未生成：etf_snapshot_latest.json 不可读（文件缺失/损坏/rows 为空）。盘后链 etf_snapshot 步会自动产（engine/collectors/etf_snapshot.py）",
            "source": "panel:etf_snapshot:missing",
        }
    cur_now, snap_meta = _effective_now(ctx, now_fn), (snap.get("meta") if isinstance(snap.get("meta"), dict) else {})
    pre_applied = _is_replay_ctx(ctx) and bool(snap_meta.get("live_pct_applied"))
    phase, apply_live, attach_p5, matched_disk, frozen, em, lsnap, q_idx = _resolve_live_overlay(
        ctx, snap.get("date") or snap_meta.get("date") or "", cur_now, snap_meta, include_etf=True,
        replay_codes_fn=lambda: [c for _, c in (_etf_code(r.get("code")) for r in snap["rows"] if isinstance(r, dict)) if c][:250],
    )
    out_rows: List[Dict[str, Any]] = []
    by_cat: Dict[str, int] = {}
    sigs_map = _etf_daily_sigs(ctx)
    sig_meta = _sig_meta(ctx) if sigs_map else {}
    for r in snap["rows"]:
        if not isinstance(r, dict) or not (pair := _etf_code(r.get("code")))[0]:
            continue
        code6, ts = pair
        row: Dict[str, Any] = {"code": ts, "code6": code6, **{k: r.get(k) for k in ETF_ROW_FIELDS}}
        if "close" in r:
            row["close"] = r.get("close")
        row["pct_5m"] = round(p5, 2) if (p5 := _as_float(r.get("pct_5m"))) is not None else None
        row["amount_yi"] = round(float(r["amount"]) / 1e8, 2) if _finite(r.get("amount")) else (round(float(r["amount_yi"]), 2) if _finite(r.get("amount_yi")) else None)
        row["tail30"] = round(float(r["tail30_ratio"]) * 100, 1) if _finite(r.get("tail30_ratio")) else (round(float(r["tail30"]), 1) if _finite(r.get("tail30")) else None)
        if (apply_live or attach_p5) and (q := lookup_quote(q_idx, ts)) is not None:
            row["pct_5m"] = round(p5, 2) if (p5 := _as_float(q.get("pct_5m"))) is not None else None
            if apply_live:
                if (q_pct := _quote_pct(q)) is not None:
                    row["pct"] = round(q_pct, 2)
                if (q_px := _as_float(q.get("price"))) is not None and q_px > 0:
                    row["close"] = round(q_px, 4)
                if (q_amt := _as_float(q.get("amount"))) is not None and q_amt > 0:
                    row["amount"], row["amount_yi"] = q_amt, round(q_amt / 1e8, 2)
                    if (avg20 := _as_float(r.get("avg20_amount"))) and avg20 > 0 and em and em > 0 and (ratio := _live_vol_ratio(q_amt, avg20, em)) is not None:
                        row["ratio"] = ratio
        if _sigs := (sigs_map.get(ts) or sigs_map.get(code6) or []):
            row["badges"] = [{**m, "desc": "ETF（同个股公式）：" + (m.get("desc") or m.get("label") or s)}
                             for s in _sigs for m in [dict(sig_meta.get(s) or {"label": s, "cls": "", "desc": ""})]]
        elif isinstance(r.get("badges"), list) and r.get("badges"):
            row["badges"] = r["badges"]
        out_rows.append(row)
        cat = str(r.get("cat") or "未分类")
        by_cat[cat] = by_cat.get(cat, 0) + 1
    out_rows.sort(key=lambda x: (-(x.get("amount_yi") or -1.0), x["code6"]))
    return {
        "ok": True, "date": str(snap.get("date") or ""), "generated_at": str(snap.get("generated_at") or ""),
        "source": "panel:etf_snapshot",
        "meta": _apply_overlay_meta(dict(snap_meta), phase, cur_now, pre_applied, apply_live, matched_disk, frozen, lsnap),
        "cats": [{"key": k, "n": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])],
        "stats": {"rows": len(out_rows), "by_cat": by_cat}, "warnings": list(snap_meta.get("warnings") or []),
        "sig_meta": sig_meta, "sig_n": len(sigs_map), "rows": out_rows,
    }


def build_selection_live(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    cur_now = _effective_now(ctx, now_fn)
    eff_now_fn = (lambda: cur_now) if _is_replay_ctx(ctx) else now_fn
    if (doc := _live_doc(ctx, now_fn=eff_now_fn)) is None:
        out = _error_selection(ctx, cur_now, now_fn, eff_now_fn, "server:selection_live:missing", "尚无当日盘中刷新产物（点选股页「刷新」按钮现算一次）")
        out["freshness"] = {"state": "missing", "snapshot_date": "", "expected_date": "", "produce_by": SELECTION_PRODUCE_BY, "today_pending": False, "mode": "intraday"}
        return out
    sig = str((doc.get("meta") or {}).get("signal_date") or (doc.get("asof") or {}).get("signal_date") or doc.get("date") or "")
    return {**doc, "pool": _pool.build_selection_pool(ctx, "", today=sig, now_fn=eff_now_fn), "freshness": _live_freshness(doc), "mode": "intraday"}


def build_selection_prefs(ctx: Any) -> Dict[str, Any]:
    return doc if isinstance(doc := _panel(ctx, "selection_filter"), dict) else {}


def build_selection_prefs_save(ctx: Any, body: Any) -> Dict[str, Any]:
    doc = {"meta": {"schema_version": "1.0.0", "document_type": "selection_filter", "updated_at": _effective_now_str(ctx), "source": "server"},
           **{k: v for k, v in body.model_dump().items() if v is not None}}
    ctx.panel_write("selection_filter", doc)
    return {"ok": True, "updated_at": doc["meta"]["updated_at"]}


def build_selection_quotes(ctx: Any, codes: str, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    raw = [c.strip() for c in str(codes or "").split(",") if c.strip()][:1200]
    cur_now, asof_fallback, q_facade = _effective_now(ctx, now_fn), _effective_now_str(ctx, now_fn)[:16], getattr(ctx, "quotes", None)
    if callable(getattr(q_facade, "live_snapshot", None)):
        snap = get_live_snapshot(ctx, codes=raw, include_etf=True, allow_fetch=bool(raw), wait_s=(1.0 if raw else 0.0), now=cur_now)
        asof, trade_date, phase, frozen_close = str(snap.get("asof") or asof_fallback), snap.get("trade_date"), str(snap.get("phase") or "unknown"), bool(snap.get("frozen_close"))
        out: Dict[str, Any] = {}
        if raw:
            q_idx, vol_day, em = build_quote_index(snap.get("quotes") or {}), _norm_date8(trade_date) or cur_now.strftime("%Y%m%d"), _elapsed_minutes(ctx, cur_now, asof, frozen_close=frozen_close)
            for c in raw:
                if (q := lookup_quote(q_idx, c)) is None:
                    continue
                last, pre, pct = _as_float(q.get("price")), _as_float(q.get("pre_close")), _quote_pct(q)
                if not (last and last > 0 and pre and pre > 0 and pct is not None):
                    continue
                pct_5m, vol = _as_float(q.get("pct_5m")), _as_float(q.get("volume"))
                avg20 = _as_float(q.get("vol_avg20")) or _cached_vol_avg20(ctx, c, vol_day)
                out[c] = {"last": round(last, 3), "pre": round(pre, 3), "pct": round(pct, 4),
                          "pct_5m": round(pct_5m, 2) if pct_5m is not None else None, "amount": _as_float(q.get("amount")) or 0.0,
                          "vol": vol if (vol and vol > 0) else None, "vr": _live_vol_ratio(vol, avg20, em) if (vol is not None and avg20 is not None and em) else None}
        return {"ok": True, "asof": asof, "trade_date": trade_date, "phase": phase, "frozen_close": frozen_close, "source": str(snap.get("source") or "live_quotes"), "quotes": out}

    empty = {"ok": True, "asof": asof_fallback, "trade_date": None, "phase": "unknown", "frozen_close": False, "source": "eltdx:snapshot", "quotes": {}}
    if not raw or not callable(getattr(q_facade, "call", None)):
        return empty
    pairs: List[Tuple[str, str]] = []
    for c in raw:
        try:
            if g := q_facade.normalize(c):
                pairs.append((g, c))
        except Exception:  # noqa: BLE001
            pass
    if not pairs:
        return empty
    glbs, snaps = [g for g, _ in pairs], []
    for i in range(0, len(glbs), 80):
        snaps.extend(q_facade.call("quotes.get_snapshots", glbs[i:i + 80]) or ())
    by_glb, vol_base, em, out = {str(getattr(s, "full_code", "") or ""): s for s in snaps}, _vol_avg20(ctx, glbs), _elapsed_minutes(ctx, cur_now, asof_fallback, frozen_close=False), {}
    for g, c in pairs:
        if (s := by_glb.get(g)) is None:
            continue
        last, pre = _as_float(getattr(s, "last_price", None)), _as_float(getattr(s, "pre_close_price", None))
        if last and last > 0 and pre and pre > 0:
            total_hand = _as_float(getattr(s, "total_hand", None)) or 0.0
            out[c] = {"last": round(last, 3), "pre": round(pre, 3), "pct": round((last - pre) / pre * 100, 4), "pct_5m": None,
                      "amount": float(getattr(s, "amount", 0) or 0), "vol": total_hand or None, "vr": _live_vol_ratio(total_hand, vol_base.get(g), em)}
    return {**empty, "quotes": out}
