# -*- coding: utf-8 -*-
"""selection 个股/ETF 快照、盘中量比、新鲜度与筛选偏好构建器。"""
from __future__ import annotations

import copy
import re
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core.contract import get_sim_context, is_replay
from app.shared.live_overlay import (
    build_quote_index,
    get_live_snapshot,
    lookup_quote,
    should_overlay,
)
from app.shared.panel_io import db_conn_opt as _conn, db_rows_safe as _rows, read_panel as _panel
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import as_float as _as_float, is_finite as _finite, now_str as _now

_pool = load_sibling_module(__file__, __package__ or "", "selection", "pool")
_slots = load_sibling_module(__file__, __package__ or "", "selection", "slots")

_DATE8_RE = re.compile(r"^(\d{4})[-/]?(\d{2})[-/]?(\d{2})(?:\b|T|\s|$)")
SELECTION_PRODUCE_BY = "18:00"
ETF_SNAP = "etf_snapshot_latest"
ETF_ROW_FIELDS = ("name", "cat", "sub", "pct", "pct5", "pct20", "above_ma20",
                  "dist_hi60", "ratio", "split_suspect")

_VOL20_CACHE: Dict[str, Any] = {"day": "", "map": {}}

SELECTION_SKELETON: Dict[str, Any] = {
    "meta": {"schema_version": "1.0.0", "document_type": "selection",
             "generated_at": None, "source": None},
    "date": "", "error": None, "asof": {}, "filters": {}, "filter_options": {},
    "group_sigs": {}, "group_filters": {}, "board_map": {}, "hot_concepts": {},
    "stats": {"hits": 0, "groups": 0, "scored": 0}, "warnings": [], "score_warn": [],
    "freshness": {"state": "unknown", "snapshot_date": "", "expected_date": "",
                  "produce_by": None, "today_pending": False},
    "pool": None, "groups": [],
}


def _is_replay_ctx(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _effective_now(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> datetime:
    if _is_replay_ctx(ctx):
        sim = getattr(ctx, "sim", None)
        fn = getattr(sim, "effective_now", None) if sim is not None else None
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                pass
        try:
            sc = get_sim_context()
            d8 = str(getattr(sc, "as_of_date", "") or "")
            hms = str(getattr(sc, "as_of_time", "") or "15:00:00")
            if len(d8) == 8 and d8.isdigit():
                return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except Exception:  # noqa: BLE001
            pass
    return now_fn() if callable(now_fn) else datetime.now()


def _effective_now_str(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    if _is_replay_ctx(ctx):
        return _effective_now(ctx, now_fn).strftime("%Y-%m-%d %H:%M:%S")
    return _now()


def _vol_avg20(ctx: Any, glbs: List[str]) -> Dict[str, float]:
    replay = _is_replay_ctx(ctx)
    day = _effective_now(ctx).strftime("%Y%m%d")
    if replay:
        book: Dict[str, Any] = {}
    else:
        cache = _VOL20_CACHE
        if cache.get("day") != day:
            cache["day"] = day
            cache["map"] = {}
        book = cache["map"]
    out: Dict[str, float] = {}
    for g in glbs:
        if g in book:
            if book[g] is not None:
                out[g] = book[g]
            continue
        avg: Optional[float] = None
        try:
            rows = list(ctx.quotes.daily_bars(g, count=21) or ())
            hist = rows
            if rows:
                t = getattr(rows[-1], "time", None)
                if hasattr(t, "strftime") and t.strftime("%Y%m%d") == day:
                    hist = rows[:-1]
            lots: List[float] = []
            for b in hist[-20:]:
                try:
                    f = float(getattr(b, "volume_lots", None))
                except (TypeError, ValueError):
                    continue
                if f > 0:
                    lots.append(f)
            if len(lots) >= 20:
                avg = sum(lots) / 20.0
        except Exception:  # noqa: BLE001
            avg = None
        book[g] = avg
        if avg is not None:
            out[g] = avg
    return out


def _live_vol_ratio(total_hand: Any, avg20_lots: Any, em: Any) -> Optional[float]:
    try:
        total = float(total_hand)
        base = float(avg20_lots)
        minutes = int(em)
    except (TypeError, ValueError):
        return None
    if total <= 0 or base <= 0 or minutes <= 0:
        return None
    return round((total / float(minutes)) / (base / 240.0), 2)


def _freshness(snap: Dict[str, Any], now: Any = None) -> Dict[str, Any]:
    meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
    snap_date = str(snap.get("date") or (meta or {}).get("signal_date") or "")
    out: Dict[str, Any] = {"state": "unknown", "snapshot_date": snap_date,
                           "expected_date": "", "produce_by": SELECTION_PRODUCE_BY,
                           "today_pending": False}
    if not snap_date:
        return out
    now = now or datetime.now()
    if now.weekday() >= 5:
        return out
    today = now.strftime("%Y-%m-%d")
    if now.strftime("%H:%M") < SELECTION_PRODUCE_BY:
        if snap_date == today:
            out["state"] = "fresh"
            out["expected_date"] = today
        else:
            out["today_pending"] = True
    else:
        out["expected_date"] = today
        out["state"] = "stale" if snap_date < today else "fresh"
    return out


def _norm_date8(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if hasattr(value, "strftime"):
        try:
            return str(value.strftime("%Y%m%d"))
        except Exception:  # noqa: BLE001
            return ""
    m = _DATE8_RE.match(str(value).strip())
    if not m:
        return ""
    d8 = "".join(m.groups())
    try:
        datetime.strptime(d8, "%Y%m%d")
    except ValueError:
        return ""
    return d8


def _cached_vol_avg20(ctx: Any, code: Any, today8: str) -> Optional[float]:
    """仅查当日内存 `_VOL20_CACHE`，绝不触发串行 `daily_bars` RPC；回放态旁路全局缓存防串台。"""
    if _is_replay_ctx(ctx):
        return None
    if not today8 or _VOL20_CACHE.get("day") != today8:
        return None
    book = _VOL20_CACHE.get("map")
    if not isinstance(book, dict) or not book:
        return None
    raw = str(code or "").strip()
    if raw and raw in book:
        return _as_float(book.get(raw))
    q_facade = getattr(ctx, "quotes", None)
    norm_fn = getattr(q_facade, "normalize", None) if q_facade is not None else None
    if callable(norm_fn) and raw:
        try:
            g = norm_fn(raw)
        except Exception:  # noqa: BLE001
            g = None
        if g and g in book:
            return _as_float(book.get(g))
    return None


def _elapsed_minutes(
    ctx: Any,
    now_dt: datetime,
    asof: Any = None,
    *,
    frozen_close: bool = False,
) -> Optional[int]:
    if frozen_close:
        return 240
    tc = getattr(ctx, "trade_clock", None)
    sec_fn = getattr(tc, "session_elapsed_seconds", None) if tc is not None else None
    if callable(sec_fn):
        try:
            sec = float(sec_fn(now_dt))
            return max(1, min(240, int(round(sec / 60.0)))) if sec > 0 else 0
        except Exception:  # noqa: BLE001
            pass
    q_facade = getattr(ctx, "quotes", None)
    em_fn = getattr(q_facade, "elapsed_minutes", None) if q_facade is not None else None
    if callable(em_fn):
        s = str(asof or "").strip()
        if len(s) >= 16 and s[10] in (" ", "T"):
            hhmm = s[11:16]
        elif len(s) >= 5 and s[2] == ":":
            hhmm = s[:5]
        else:
            hhmm = now_dt.strftime("%H:%M")
        try:
            return int(em_fn(hhmm))
        except Exception:  # noqa: BLE001
            pass
    hm = now_dt.hour * 60 + now_dt.minute
    if hm < 9 * 60 + 30:
        return 0
    if hm <= 11 * 60 + 30:
        return max(1, hm - (9 * 60 + 30))
    if hm < 13 * 60:
        return 120
    if hm < 15 * 60:
        return min(240, 120 + (hm - 13 * 60))
    return 240


def _quote_pct(q: Dict[str, Any]) -> Optional[float]:
    val = _as_float(q.get("pct"))
    if val is not None:
        return val
    val = _as_float(q.get("change_pct"))
    if val is not None:
        return val
    last = _as_float(q.get("price"))
    pre = _as_float(q.get("pre_close"))
    if last is not None and last > 0 and pre is not None and pre > 0:
        return (last - pre) / pre * 100.0
    return None


def _collect_group_codes(out: Dict[str, Any], limit: int = 300) -> List[str]:
    codes: List[str] = []
    seen: set[str] = set()
    for g in (out.get("groups") or ()):
        if not isinstance(g, dict):
            continue
        for r in (g.get("rows") or ()):
            if not isinstance(r, dict):
                continue
            c = str(r.get("code") or r.get("ts_code") or r.get("code6") or "").strip()
            if c and c not in seen:
                seen.add(c)
                codes.append(c)
                if len(codes) >= limit:
                    return codes
    return codes


def _overlay_stock_rows(
    ctx: Any,
    out: Dict[str, Any],
    *,
    doc_date: Any,
    cur_now: datetime,
) -> Dict[str, Any]:
    """统一双阶段叠加：盘中/盘后过渡全量覆盖 pct + pct_5m；固化/休市保留固化 pct 并附尾盘 pct_5m。"""
    doc_date8 = _norm_date8(doc_date)
    today8 = cur_now.strftime("%Y%m%d")
    replay = _is_replay_ctx(ctx)
    meta = dict(out.get("meta") or {})
    if replay:
        is_post = (cur_now.hour * 60 + cur_now.minute) >= 15 * 60
        phase = "post_close" if is_post else "intraday"
        if meta.get("live_pct_applied"):
            meta["live_phase"] = phase
            meta.setdefault("live_asof", cur_now.strftime("%Y-%m-%d %H:%M:%S"))
            meta.setdefault("live_trade_date", today8)
            meta["frozen_close"] = is_post
            out["meta"] = meta
            return out
        use_live = True
    else:
        use_live, phase = should_overlay(ctx, doc_date, now=cur_now)

    if use_live:
        snap_codes = _collect_group_codes(out) if replay else None
        lsnap = get_live_snapshot(
            ctx, codes=snap_codes, include_etf=False, allow_fetch=True, wait_s=1.5, now=cur_now,
        )
        q_idx = build_quote_index(lsnap.get("quotes") or {})
        snap_d8 = _norm_date8(lsnap.get("trade_date"))
        valid_live = bool(q_idx) and bool(snap_d8) and (
            snap_d8 == today8 or (doc_date8 and snap_d8 > doc_date8)
        )
        if valid_live:
            frozen = bool(lsnap.get("frozen_close"))
            em = _elapsed_minutes(ctx, cur_now, lsnap.get("asof"), frozen_close=frozen)
            vol_day = snap_d8 or today8

            def _map_live(rows: List[Any]) -> List[Any]:
                mapped: List[Any] = []
                for r in rows:
                    if not isinstance(r, dict):
                        mapped.append(r)
                        continue
                    nr = dict(r)
                    code = nr.get("code") or nr.get("ts_code") or nr.get("code6")
                    q = lookup_quote(q_idx, code)
                    if q is not None:
                        q_pct = _quote_pct(q)
                        if q_pct is not None:
                            nr["pct"] = round(q_pct, 2)
                        q_p5 = _as_float(q.get("pct_5m"))
                        nr["pct_5m"] = round(q_p5, 2) if q_p5 is not None else None
                        q_px = _as_float(q.get("price"))
                        if q_px is not None and q_px > 0:
                            if "price" in nr:
                                nr["price"] = round(q_px, 4)
                            if "close" in nr:
                                nr["close"] = round(q_px, 4)
                        q_vol = _as_float(q.get("volume"))
                        avg20 = _as_float(q.get("vol_avg20")) or _cached_vol_avg20(ctx, code, vol_day)
                        if q_vol is not None and avg20 is not None and em:
                            vr = _live_vol_ratio(q_vol, avg20, em)
                            if vr is not None:
                                nr["vol_ratio"] = vr
                    else:
                        q_p5_old = _as_float(nr.get("pct_5m"))
                        nr["pct_5m"] = round(q_p5_old, 2) if q_p5_old is not None else None
                    mapped.append(nr)
                return mapped

            if isinstance(out.get("groups"), list):
                out["groups"] = [
                    dict(g, rows=_map_live(g.get("rows") or [])) if isinstance(g, dict) else g
                    for g in out["groups"]
                ]
            lpw = out.get("leader_pullback_watch")
            if isinstance(lpw, dict) and isinstance(lpw.get("rows"), list):
                out["leader_pullback_watch"] = dict(lpw, rows=_map_live(lpw["rows"]))

            meta["live_phase"] = phase
            meta["live_asof"] = lsnap.get("asof")
            meta["live_trade_date"] = lsnap.get("trade_date")
            meta["live_pct_applied"] = True
            meta["frozen_close"] = frozen
        else:
            meta["live_phase"] = phase
            meta["live_asof"] = None
            meta["live_trade_date"] = None
            meta["live_pct_applied"] = False
            meta["frozen_close"] = False
    else:
        lsnap = get_live_snapshot(
            ctx,
            include_etf=False,
            allow_fetch=False,
            for_date=(doc_date8 or None),
            now=cur_now,
        )
        snap_d8 = _norm_date8(lsnap.get("trade_date"))
        q_idx = build_quote_index(lsnap.get("quotes") or {})
        matched_disk = bool(doc_date8 and snap_d8 == doc_date8)
        if matched_disk and q_idx:
            def _map_p5(rows: List[Any]) -> List[Any]:
                mapped: List[Any] = []
                for r in rows:
                    if not isinstance(r, dict):
                        mapped.append(r)
                        continue
                    nr = dict(r)
                    code = nr.get("code") or nr.get("ts_code") or nr.get("code6")
                    q = lookup_quote(q_idx, code)
                    q_p5 = _as_float(q.get("pct_5m")) if q is not None else None
                    nr["pct_5m"] = round(q_p5, 2) if q_p5 is not None else None
                    mapped.append(nr)
                return mapped

            if isinstance(out.get("groups"), list):
                out["groups"] = [
                    dict(g, rows=_map_p5(g.get("rows") or [])) if isinstance(g, dict) else g
                    for g in out["groups"]
                ]
            lpw = out.get("leader_pullback_watch")
            if isinstance(lpw, dict) and isinstance(lpw.get("rows"), list):
                out["leader_pullback_watch"] = dict(lpw, rows=_map_p5(lpw["rows"]))

        meta["live_phase"] = phase
        meta["live_asof"] = lsnap.get("asof") if matched_disk else None
        meta["live_trade_date"] = lsnap.get("trade_date") if matched_disk else None
        meta["live_pct_applied"] = False
        meta["frozen_close"] = bool(lsnap.get("frozen_close")) if matched_disk else False

    out["meta"] = meta
    return out


def _live_doc(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Optional[Dict[str, Any]]:
    doc = _panel(ctx, "selection_live")
    if not isinstance(doc, dict) or not doc.get("groups"):
        return None
    meta = doc.get("meta") or {}
    if str(meta.get("mode") or "") != "intraday":
        return None
    cur_now = _effective_now(ctx, now_fn)
    today = cur_now.strftime("%Y-%m-%d")
    trade = str(meta.get("trade_date") or doc.get("date") or "")
    return doc if trade == today else None


def _live_freshness(doc: Dict[str, Any]) -> Dict[str, Any]:
    meta = doc.get("meta") or {}
    d = str(meta.get("trade_date") or doc.get("date") or "")
    return {"state": "fresh", "snapshot_date": d, "expected_date": d,
            "produce_by": SELECTION_PRODUCE_BY, "today_pending": False,
            "mode": "intraday", "generated_at": str(meta.get("generated_at") or "")}


def _attach_true_clusters(ctx: Any, out: Dict[str, Any]) -> Dict[str, Any]:
    """只读附着 amv_mainline_latest.true_cluster 与 risk_badges_latest.by_code（无则静默跳过）。"""
    ml = _panel(ctx, "amv_mainline_latest")
    ss = ml.get("stock_summary") if isinstance(ml, dict) else None
    rb = _panel(ctx, "risk_badges_latest")
    rb_map = rb.get("by_code") if isinstance(rb, dict) else None
    if not (isinstance(ss, dict) and ss) and not (isinstance(rb_map, dict) and rb_map):
        return out

    def _fill(rows: Any) -> None:
        if not isinstance(rows, list):
            return
        for r in rows:
            if not isinstance(r, dict):
                continue
            c6 = str(r.get("code6") or str(r.get("code") or "").split(".")[0])
            if isinstance(ss, dict):
                st = ss.get(c6)
                if isinstance(st, dict) and isinstance(st.get("true_cluster"), dict):
                    r["true_cluster"] = st["true_cluster"]
            if isinstance(rb_map, dict):
                rb_it = rb_map.get(c6)
                if isinstance(rb_it, dict):
                    r["risk_badge"] = rb_it

    for g in (out.get("groups") or ()):
        if isinstance(g, dict):
            _fill(g.get("rows"))
    lpw = out.get("leader_pullback_watch")
    if isinstance(lpw, dict):
        _fill(lpw.get("rows"))
    return out


def build_selection(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None, slot: str = "") -> Dict[str, Any]:
    replay = _is_replay_ctx(ctx)
    cur_now = _effective_now(ctx, now_fn)
    eff_now_fn = (lambda: cur_now) if replay else now_fn
    slot_key = str(slot or "").strip()
    if slot_key and slot_key != _slots.BUILTIN_DEFAULT_ID:
        if not _slots.SLOT_ID_RE.fullmatch(slot_key):
            out = copy.deepcopy(SELECTION_SKELETON)
            out["meta"]["generated_at"] = _effective_now_str(ctx, now_fn)
            out["meta"]["source"] = "server:selection:invalid_slot"
            out["meta"]["slot_id"] = slot_key
            out["error"] = f"非法选股插槽 ID：{slot_key}"
            out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=eff_now_fn)
            out["freshness"] = _freshness({}, now=cur_now)
            return out
        info = _slots.slot_info(ctx, slot_key) or {"id": slot_key, "name": slot_key, "kind": "custom_python"}
        snap_slot = _slots.read_slot_snapshot(ctx, slot_key)
        if not isinstance(snap_slot, dict) or not snap_slot.get("groups"):
            out = copy.deepcopy(SELECTION_SKELETON)
            out["meta"]["generated_at"] = _effective_now_str(ctx, now_fn)
            out["meta"]["source"] = f"server:selection:slot_missing:{slot_key}"
            out["meta"]["slot_id"] = slot_key
            out["meta"]["slot_name"] = str(info.get("name") or slot_key)
            out["meta"]["slot_kind"] = str(info.get("kind") or "custom_python")
            out["error"] = (
                f"插槽「{info.get('name') or slot_key}」尚未生成快照。"
                "请点击右上角 ⚙ 插槽设置中的「重算」生成，或运行 python tools/selection_engine.py --slot "
                + slot_key
            )
            out["warnings"] = ["slot_snapshot_missing"]
            out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=eff_now_fn)
            out["freshness"] = _freshness({}, now=cur_now)
            return out
        out = dict(snap_slot)
        meta_s = dict(out.get("meta") or {})
        meta_s["slot_id"] = slot_key
        meta_s["slot_name"] = str(info.get("name") or meta_s.get("slot_name") or slot_key)
        meta_s["slot_kind"] = str(info.get("kind") or meta_s.get("slot_kind") or "custom_python")
        out["meta"] = meta_s
        snap_signal = meta_s.get("signal_date") or snap_slot.get("date") or ""
        out["pool"] = _pool.build_selection_pool(ctx, "", today=snap_signal, now_fn=eff_now_fn)
        out["freshness"] = _freshness(snap_slot, now=cur_now)
        out["mode"] = "postclose"
        doc_date = snap_slot.get("date") or meta_s.get("trade_date") or ""
        return _attach_true_clusters(ctx, _overlay_stock_rows(ctx, out, doc_date=doc_date, cur_now=cur_now))

    snap = _panel(ctx, "selection_latest")
    live = _live_doc(ctx, now_fn=eff_now_fn)
    snap_date0 = _pool._dash_date(str((snap or {}).get("date") or ""), now_fn=eff_now_fn) if isinstance(snap, dict) else ""
    today0 = cur_now.strftime("%Y-%m-%d")
    if live is not None and snap_date0 < today0:
        out = dict(live)
        meta_l = dict(out.get("meta") or {})
        meta_l.setdefault("slot_id", _slots.BUILTIN_DEFAULT_ID)
        meta_l.setdefault("slot_name", "本机私有")
        out["meta"] = meta_l
        sig = str((live.get("meta") or {}).get("signal_date")
                  or (live.get("asof") or {}).get("signal_date") or live.get("date") or "")
        out["pool"] = _pool.build_selection_pool(ctx, "", today=sig, now_fn=eff_now_fn)
        out["freshness"] = _live_freshness(live)
        out["mode"] = "intraday"
        return _attach_true_clusters(ctx, _overlay_stock_rows(ctx, out, doc_date=snap_date0, cur_now=cur_now))
    if not isinstance(snap, dict) or not snap.get("groups"):
        out = copy.deepcopy(SELECTION_SKELETON)
        out["meta"]["generated_at"] = _effective_now_str(ctx, now_fn)
        out["meta"]["source"] = "server:selection:missing_snapshot"
        out["error"] = ("快照未生成：selection_latest.json 不可读（文件缺失/JSON 损坏/groups 为空）。"
                        "请跑 engine/collectors/selection_snapshot_builder.py"
                        "（盘后链 selectionsnap 步会自动产）")
        out["warnings"] = ["snapshot_missing"]
        out["score_warn"] = ["snapshot_missing"]
        out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=eff_now_fn)
        out["freshness"] = _freshness(snap if isinstance(snap, dict) else {}, now=cur_now)
        return out
    out = dict(snap)
    meta_d = dict(out.get("meta") or {})
    meta_d.setdefault("slot_id", _slots.BUILTIN_DEFAULT_ID)
    meta_d.setdefault("slot_name", "本机私有")
    out["meta"] = meta_d
    snap_signal = (snap.get("meta") or {}).get("signal_date") or snap.get("date") or ""
    out["pool"] = _pool.build_selection_pool(ctx, "", today=snap_signal, now_fn=eff_now_fn)
    out["freshness"] = _freshness(snap, now=cur_now)
    out["mode"] = "intraday" if (replay and str(snap.get("mode") or "") == "intraday") else "postclose"
    doc_date = snap.get("date") or (snap.get("meta") or {}).get("trade_date") or ""
    return _attach_true_clusters(ctx, _overlay_stock_rows(ctx, out, doc_date=doc_date, cur_now=cur_now))


def _etf_daily_sigs(ctx: Any) -> Dict[str, List[str]]:
    if _is_replay_ctx(ctx):
        return {}
    out: Dict[str, List[str]] = {}
    with _conn(ctx, "buy_signal.db") as conn:
        if conn is None:
            return out
        try:
            for code, ds in _rows(conn, "SELECT etf, daily_sigs FROM etf_signal "
                                        "WHERE daily_sigs IS NOT NULL AND daily_sigs<>''"):
                sigs = [s for s in str(ds).split(",") if s]
                if sigs:
                    out[str(code)] = sigs
        except Exception:  # noqa: BLE001
            return {}
    return out


def _sig_meta(ctx: Any) -> Dict[str, Dict[str, Any]]:
    snap = _panel(ctx, "selection_latest")
    out: Dict[str, Dict[str, Any]] = {}
    if not isinstance(snap, dict):
        return out
    groups = snap.get("group_sigs")
    if not isinstance(groups, dict):
        return out
    for sigs in groups.values():
        for x in (sigs or []):
            if isinstance(x, dict) and x.get("code"):
                code = str(x["code"])
                out[code] = {"label": x.get("label") or code,
                             "cls": x.get("cls") or "",
                             "desc": x.get("desc") or ""}
    return out


def _etf_code(code: Any) -> Tuple[str, str]:
    raw = str(code or "").strip().lower()
    ex, body = "", ""
    if len(raw) >= 8 and raw[:2] in ("sh", "sz"):
        ex, body = raw[:2], raw[2:8]
    elif "." in raw:
        body, _, sfx = raw.partition(".")
        ex = "sh" if sfx.upper() == "SH" else ("sz" if sfx.upper() == "SZ" else "")
    elif len(raw) == 6:
        body = raw
        ex = "sh" if raw[0] in "56" else ("sz" if raw[0] == "1" else "")
    if len(body) != 6 or not body.isdigit() or not ex:
        return "", ""
    return body, body + (".SH" if ex == "sh" else ".SZ")


def build_selection_etf(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    snap = _panel(ctx, ETF_SNAP)
    if not isinstance(snap, dict) or not isinstance(snap.get("rows"), list) or not snap["rows"]:
        return {"ok": False, "date": "", "rows": [], "cats": [], "meta": {},
                "stats": {"rows": 0, "by_cat": {}},
                "error": "ETF 快照未生成：etf_snapshot_latest.json 不可读（文件缺失/损坏/rows 为空）。"
                         "盘后链 etf_snapshot 步会自动产（engine/collectors/etf_snapshot.py）",
                "source": "panel:etf_snapshot:missing"}
    replay = _is_replay_ctx(ctx)
    cur_now = _effective_now(ctx, now_fn)
    doc_date = snap.get("date") or (snap.get("meta") or {}).get("date") or ""
    doc_date8 = _norm_date8(doc_date)
    today8 = cur_now.strftime("%Y%m%d")
    snap_meta = snap.get("meta") if isinstance(snap.get("meta"), dict) else {}
    replay_pre_applied = replay and bool(snap_meta.get("live_pct_applied"))
    if replay:
        is_post = (cur_now.hour * 60 + cur_now.minute) >= 15 * 60
        phase = "post_close" if is_post else "intraday"
        use_live = not replay_pre_applied
    else:
        use_live, phase = should_overlay(ctx, doc_date, now=cur_now)

    apply_live = False
    attach_p5_only = False
    matched_disk = False
    frozen = bool(snap_meta.get("frozen_close")) if replay_pre_applied else False
    em: Optional[int] = None
    lsnap: Dict[str, Any] = {}
    q_idx: Dict[str, Dict[str, Any]] = {}

    if replay_pre_applied:
        apply_live = False
    elif use_live:
        etf_codes = [c for _, c in (_etf_code(r.get("code")) for r in snap["rows"] if isinstance(r, dict)) if c][:250] if replay else None
        lsnap = get_live_snapshot(
            ctx, codes=etf_codes, include_etf=True, allow_fetch=True, wait_s=1.5, now=cur_now,
        )
        q_idx = build_quote_index(lsnap.get("quotes") or {})
        snap_d8 = _norm_date8(lsnap.get("trade_date"))
        apply_live = bool(q_idx) and bool(snap_d8) and (
            snap_d8 == today8 or (doc_date8 and snap_d8 > doc_date8)
        )
        if apply_live:
            frozen = bool(lsnap.get("frozen_close"))
            em = _elapsed_minutes(ctx, cur_now, lsnap.get("asof"), frozen_close=frozen)
    else:
        lsnap = get_live_snapshot(
            ctx,
            include_etf=True,
            allow_fetch=False,
            for_date=(doc_date8 or None),
            now=cur_now,
        )
        q_idx = build_quote_index(lsnap.get("quotes") or {})
        snap_d8 = _norm_date8(lsnap.get("trade_date"))
        matched_disk = bool(doc_date8 and snap_d8 == doc_date8)
        attach_p5_only = matched_disk and bool(q_idx)
        frozen = bool(lsnap.get("frozen_close")) if matched_disk else False

    out_rows: List[Dict[str, Any]] = []
    by_cat: Dict[str, int] = {}
    sigs_map = _etf_daily_sigs(ctx)
    sig_meta = _sig_meta(ctx) if sigs_map else {}
    for r in snap["rows"]:
        if not isinstance(r, dict):
            continue
        code6, ts = _etf_code(r.get("code"))
        if not code6:
            continue
        row: Dict[str, Any] = {"code": ts, "code6": code6}
        for k in ETF_ROW_FIELDS:
            row[k] = r.get(k)
        if "close" in r:
            row["close"] = r.get("close")
        p5_init = _as_float(r.get("pct_5m"))
        row["pct_5m"] = round(p5_init, 2) if p5_init is not None else None
        amt = r.get("amount")
        if _finite(amt):
            row["amount_yi"] = round(float(amt) / 1e8, 2)
        elif _finite(r.get("amount_yi")):
            row["amount_yi"] = round(float(r["amount_yi"]), 2)
        else:
            row["amount_yi"] = None
        t30 = r.get("tail30_ratio")
        if _finite(t30):
            row["tail30"] = round(float(t30) * 100, 1)
        elif _finite(r.get("tail30")):
            row["tail30"] = round(float(r["tail30"]), 1)
        else:
            row["tail30"] = None

        if apply_live or attach_p5_only:
            q = lookup_quote(q_idx, ts)
            if apply_live and q is not None:
                q_pct = _quote_pct(q)
                if q_pct is not None:
                    row["pct"] = round(q_pct, 2)
                q_p5 = _as_float(q.get("pct_5m"))
                row["pct_5m"] = round(q_p5, 2) if q_p5 is not None else None
                q_px = _as_float(q.get("price"))
                if q_px is not None and q_px > 0:
                    row["close"] = round(q_px, 4)
                q_amt = _as_float(q.get("amount"))
                if q_amt is not None and q_amt > 0:
                    row["amount"] = q_amt
                    row["amount_yi"] = round(q_amt / 1e8, 2)
                    avg20_amt = _as_float(r.get("avg20_amount"))
                    if avg20_amt is not None and avg20_amt > 0 and em and em > 0:
                        ratio = _live_vol_ratio(q_amt, avg20_amt, em)
                        if ratio is not None:
                            row["ratio"] = ratio
            elif attach_p5_only and q is not None:
                q_p5 = _as_float(q.get("pct_5m"))
                row["pct_5m"] = round(q_p5, 2) if q_p5 is not None else None

        _sigs = sigs_map.get(ts) or sigs_map.get(code6) or []
        if _sigs:
            _bd = []
            for s in _sigs:
                m = dict(sig_meta.get(s) or {"label": s, "cls": "", "desc": ""})
                m["desc"] = "ETF（同个股公式）：" + (m.get("desc") or m.get("label") or s)
                _bd.append(m)
            row["badges"] = _bd
        elif isinstance(r.get("badges"), list) and r.get("badges"):
            row["badges"] = r["badges"]
        out_rows.append(row)
        cat = str(r.get("cat") or "未分类")
        by_cat[cat] = by_cat.get(cat, 0) + 1
    out_rows.sort(key=lambda x: (-(x.get("amount_yi") or -1.0), x["code6"]))
    cats = [{"key": k, "n": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]
    meta = dict(snap_meta)
    meta["live_phase"] = phase
    if replay_pre_applied:
        meta.setdefault("live_asof", cur_now.strftime("%Y-%m-%d %H:%M:%S"))
        meta.setdefault("live_trade_date", today8)
        meta["live_pct_applied"] = True
        meta["frozen_close"] = (cur_now.hour * 60 + cur_now.minute) >= 15 * 60
    else:
        meta["live_asof"] = lsnap.get("asof") if (apply_live or matched_disk) else None
        meta["live_trade_date"] = lsnap.get("trade_date") if (apply_live or matched_disk) else None
        meta["live_pct_applied"] = bool(apply_live)
        meta["frozen_close"] = frozen
    return {"ok": True, "date": str(snap.get("date") or ""),
            "generated_at": str(snap.get("generated_at") or ""),
            "source": "panel:etf_snapshot", "meta": meta,
            "cats": cats, "stats": {"rows": len(out_rows), "by_cat": by_cat},
            "warnings": list((snap.get("meta") or {}).get("warnings") or []),
            "sig_meta": sig_meta, "sig_n": len(sigs_map), "rows": out_rows}


def build_selection_live(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    replay = _is_replay_ctx(ctx)
    cur_now = _effective_now(ctx, now_fn)
    eff_now_fn = (lambda: cur_now) if replay else now_fn
    doc = _live_doc(ctx, now_fn=eff_now_fn)
    if doc is None:
        out = copy.deepcopy(SELECTION_SKELETON)
        out["meta"]["generated_at"] = _effective_now_str(ctx, now_fn)
        out["meta"]["source"] = "server:selection_live:missing"
        out["error"] = "尚无当日盘中刷新产物（点选股页「刷新」按钮现算一次）"
        out["freshness"] = {"state": "missing", "snapshot_date": "", "expected_date": "",
                            "produce_by": SELECTION_PRODUCE_BY, "today_pending": False,
                            "mode": "intraday"}
        out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=eff_now_fn)
        return out
    out = dict(doc)
    sig = str((doc.get("meta") or {}).get("signal_date")
              or (doc.get("asof") or {}).get("signal_date") or doc.get("date") or "")
    out["pool"] = _pool.build_selection_pool(ctx, "", today=sig, now_fn=eff_now_fn)
    out["freshness"] = _live_freshness(doc)
    out["mode"] = "intraday"
    return out


def build_selection_prefs(ctx: Any) -> Dict[str, Any]:
    doc = _panel(ctx, "selection_filter")
    return doc if isinstance(doc, dict) else {}


def build_selection_prefs_save(ctx: Any, body: Any) -> Dict[str, Any]:
    doc: Dict[str, Any] = {"meta": {"schema_version": "1.0.0",
                                     "document_type": "selection_filter",
                                     "updated_at": _effective_now_str(ctx), "source": "server"}}
    for k, v in body.model_dump().items():
        if v is not None:
            doc[k] = v
    ctx.panel_write("selection_filter", doc)
    return {"ok": True, "updated_at": doc["meta"]["updated_at"]}


def build_selection_quotes(
    ctx: Any,
    codes: str,
    now_fn: Optional[Callable[[], datetime]] = None,
) -> Dict[str, Any]:
    raw = [c.strip() for c in str(codes or "").split(",") if c.strip()][:1200]
    cur_now = _effective_now(ctx, now_fn)
    asof_fallback = _effective_now_str(ctx, now_fn)[:16]
    q_facade = getattr(ctx, "quotes", None)
    has_hub = callable(getattr(q_facade, "live_snapshot", None))

    if has_hub:
        if not raw:
            snap = get_live_snapshot(
                ctx, codes=[], include_etf=True, allow_fetch=False, wait_s=0.0, now=cur_now,
            )
            return {
                "ok": True,
                "asof": str(snap.get("asof") or asof_fallback),
                "trade_date": snap.get("trade_date"),
                "phase": str(snap.get("phase") or "unknown"),
                "frozen_close": bool(snap.get("frozen_close")),
                "source": str(snap.get("source") or "live_quotes"),
                "quotes": {},
            }
        snap = get_live_snapshot(
            ctx, codes=raw, include_etf=True, allow_fetch=True, wait_s=1.0, now=cur_now,
        )
        q_idx = build_quote_index(snap.get("quotes") or {})
        asof = str(snap.get("asof") or asof_fallback)
        trade_date = snap.get("trade_date")
        phase = str(snap.get("phase") or "unknown")
        frozen_close = bool(snap.get("frozen_close"))
        vol_day = _norm_date8(trade_date) or cur_now.strftime("%Y%m%d")
        em = _elapsed_minutes(ctx, cur_now, asof, frozen_close=frozen_close)

        out: Dict[str, Any] = {}
        for c in raw:
            q = lookup_quote(q_idx, c)
            if q is None:
                continue
            last = _as_float(q.get("price"))
            pre = _as_float(q.get("pre_close"))
            if last is None or last <= 0 or pre is None or pre <= 0:
                continue
            pct = _quote_pct(q)
            if pct is None:
                continue
            pct_5m = _as_float(q.get("pct_5m"))
            amt = _as_float(q.get("amount")) or 0.0
            vol = _as_float(q.get("volume"))
            avg20 = _as_float(q.get("vol_avg20")) or _cached_vol_avg20(ctx, c, vol_day)
            vr = _live_vol_ratio(vol, avg20, em) if (vol is not None and avg20 is not None and em) else None
            out[c] = {
                "last": round(last, 3),
                "pre": round(pre, 3),
                "pct": round(pct, 4),
                "pct_5m": round(pct_5m, 2) if pct_5m is not None else None,
                "amount": amt,
                "vol": (vol if vol and vol > 0 else None),
                "vr": vr,
            }
        return {
            "ok": True,
            "asof": asof,
            "trade_date": trade_date,
            "phase": phase,
            "frozen_close": frozen_close,
            "source": str(snap.get("source") or "live_quotes"),
            "quotes": out,
        }

    # Legacy fallback（仅用于旧 mock ctx.quotes 缺 live_snapshot 的兼容路径）
    if not raw or q_facade is None or not callable(getattr(q_facade, "call", None)):
        return {
            "ok": True, "asof": asof_fallback, "trade_date": None,
            "phase": "unknown", "frozen_close": False,
            "source": "eltdx:snapshot", "quotes": {},
        }
    pairs = []
    for c in raw:
        try:
            g = q_facade.normalize(c)
        except Exception:  # noqa: BLE001
            g = None
        if g:
            pairs.append((g, c))
    if not pairs:
        return {
            "ok": True, "asof": asof_fallback, "trade_date": None,
            "phase": "unknown", "frozen_close": False,
            "source": "eltdx:snapshot", "quotes": {},
        }
    snaps: list = []
    glbs = [g for g, _ in pairs]
    for i in range(0, len(glbs), 80):
        part = q_facade.call("quotes.get_snapshots", glbs[i:i + 80])
        if part:
            snaps.extend(part)
    by_glb = {str(getattr(s, "full_code", "") or ""): s for s in snaps}
    vol_base = _vol_avg20(ctx, glbs)
    em = _elapsed_minutes(ctx, cur_now, asof_fallback, frozen_close=False)
    out = {}
    for g, c in pairs:
        s = by_glb.get(g)
        if s is None:
            continue
        try:
            last = float(getattr(s, "last_price", 0) or 0)
            pre = float(getattr(s, "pre_close_price", 0) or 0)
        except (TypeError, ValueError):
            continue
        if last <= 0 or pre <= 0:
            continue
        try:
            total_hand = float(getattr(s, "total_hand", 0) or 0)
        except (TypeError, ValueError):
            total_hand = 0.0
        out[c] = {
            "last": round(last, 3), "pre": round(pre, 3),
            "pct": round((last - pre) / pre * 100, 4),
            "pct_5m": None,
            "amount": float(getattr(s, "amount", 0) or 0),
            "vol": total_hand or None,
            "vr": _live_vol_ratio(total_hand, vol_base.get(g), em),
        }
    return {
        "ok": True, "asof": asof_fallback, "trade_date": None,
        "phase": "unknown", "frozen_close": False,
        "source": "eltdx:snapshot", "quotes": out,
    }
