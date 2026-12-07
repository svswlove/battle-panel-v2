# -*- coding: utf-8 -*-
"""selection 个股/ETF 快照、盘中量比、新鲜度与筛选偏好构建器。"""
from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.shared.panel_io import db_conn_opt as _conn, db_rows_safe as _rows, read_panel as _panel
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite as _finite, now_str as _now

_pool = load_sibling_module(__file__, __package__ or "", "selection", "pool")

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


def _vol_avg20(ctx: Any, glbs: List[str]) -> Dict[str, float]:
    day = datetime.now().strftime("%Y%m%d")
    cache = _VOL20_CACHE
    if cache.get("day") != day:
        cache["day"] = day
        cache["map"] = {}
    book: Dict[str, Any] = cache["map"]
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


def _live_doc(ctx: Any) -> Optional[Dict[str, Any]]:
    doc = _panel(ctx, "selection_live")
    if not isinstance(doc, dict) or not doc.get("groups"):
        return None
    meta = doc.get("meta") or {}
    if str(meta.get("mode") or "") != "intraday":
        return None
    today = datetime.now().strftime("%Y-%m-%d")
    trade = str(meta.get("trade_date") or doc.get("date") or "")
    return doc if trade == today else None


def _live_freshness(doc: Dict[str, Any]) -> Dict[str, Any]:
    meta = doc.get("meta") or {}
    d = str(meta.get("trade_date") or doc.get("date") or "")
    return {"state": "fresh", "snapshot_date": d, "expected_date": d,
            "produce_by": SELECTION_PRODUCE_BY, "today_pending": False,
            "mode": "intraday", "generated_at": str(meta.get("generated_at") or "")}


def build_selection(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    snap = _panel(ctx, "selection_latest")
    live = _live_doc(ctx)
    snap_date0 = _pool._dash_date(str((snap or {}).get("date") or "")) if isinstance(snap, dict) else ""
    today0 = datetime.now().strftime("%Y-%m-%d")
    if live is not None and snap_date0 < today0:
        out = dict(live)
        sig = str((live.get("meta") or {}).get("signal_date")
                  or (live.get("asof") or {}).get("signal_date") or live.get("date") or "")
        out["pool"] = _pool.build_selection_pool(ctx, "", today=sig, now_fn=now_fn)
        out["freshness"] = _live_freshness(live)
        out["mode"] = "intraday"
        return out
    if not isinstance(snap, dict) or not snap.get("groups"):
        out = copy.deepcopy(SELECTION_SKELETON)
        out["meta"]["generated_at"] = _now()
        out["meta"]["source"] = "server:selection:missing_snapshot"
        out["error"] = ("快照未生成：selection_latest.json 不可读（文件缺失/JSON 损坏/groups 为空）。"
                        "请跑 engine/collectors/selection_snapshot_builder.py"
                        "（盘后链 selectionsnap 步会自动产）")
        out["warnings"] = ["snapshot_missing"]
        out["score_warn"] = ["snapshot_missing"]
        out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=now_fn)
        out["freshness"] = _freshness(snap if isinstance(snap, dict) else {})
        return out
    out = dict(snap)
    snap_signal = (snap.get("meta") or {}).get("signal_date") or snap.get("date") or ""
    out["pool"] = _pool.build_selection_pool(ctx, "", today=snap_signal, now_fn=now_fn)
    out["freshness"] = _freshness(snap)
    out["mode"] = "postclose"
    return out


def _etf_daily_sigs(ctx: Any) -> Dict[str, List[str]]:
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


def build_selection_etf(ctx: Any) -> Dict[str, Any]:
    snap = _panel(ctx, ETF_SNAP)
    if not isinstance(snap, dict) or not isinstance(snap.get("rows"), list) or not snap["rows"]:
        return {"ok": False, "date": "", "rows": [], "cats": [], "meta": {},
                "stats": {"rows": 0, "by_cat": {}},
                "error": "ETF 快照未生成：etf_snapshot_latest.json 不可读（文件缺失/损坏/rows 为空）。"
                         "盘后链 etf_snapshot 步会自动产（engine/collectors/etf_snapshot.py）",
                "source": "panel:etf_snapshot:missing"}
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
        amt = r.get("amount")
        row["amount_yi"] = round(float(amt) / 1e8, 2) if _finite(amt) else None
        t30 = r.get("tail30_ratio")
        row["tail30"] = round(float(t30) * 100, 1) if _finite(t30) else None
        _sigs = sigs_map.get(ts) or sigs_map.get(code6) or []
        if _sigs:
            _bd = []
            for s in _sigs:
                m = dict(sig_meta.get(s) or {"label": s, "cls": "", "desc": ""})
                m["desc"] = "ETF（同个股公式）：" + (m.get("desc") or m.get("label") or s)
                _bd.append(m)
            row["badges"] = _bd
        out_rows.append(row)
        cat = str(r.get("cat") or "未分类")
        by_cat[cat] = by_cat.get(cat, 0) + 1
    out_rows.sort(key=lambda x: (-(x.get("amount_yi") or -1.0), x["code6"]))
    cats = [{"key": k, "n": v} for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1])]
    return {"ok": True, "date": str(snap.get("date") or ""),
            "generated_at": str(snap.get("generated_at") or ""),
            "source": "panel:etf_snapshot", "meta": snap.get("meta") or {},
            "cats": cats, "stats": {"rows": len(out_rows), "by_cat": by_cat},
            "warnings": list((snap.get("meta") or {}).get("warnings") or []),
            "sig_meta": sig_meta, "sig_n": len(sigs_map), "rows": out_rows}


def build_selection_live(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    doc = _live_doc(ctx)
    if doc is None:
        out = copy.deepcopy(SELECTION_SKELETON)
        out["meta"]["generated_at"] = _now()
        out["meta"]["source"] = "server:selection_live:missing"
        out["error"] = "尚无当日盘中刷新产物（点选股页「刷新」按钮现算一次）"
        out["freshness"] = {"state": "missing", "snapshot_date": "", "expected_date": "",
                            "produce_by": SELECTION_PRODUCE_BY, "today_pending": False,
                            "mode": "intraday"}
        out["pool"] = _pool.build_selection_pool(ctx, "", now_fn=now_fn)
        return out
    out = dict(doc)
    sig = str((doc.get("meta") or {}).get("signal_date")
              or (doc.get("asof") or {}).get("signal_date") or doc.get("date") or "")
    out["pool"] = _pool.build_selection_pool(ctx, "", today=sig, now_fn=now_fn)
    out["freshness"] = _live_freshness(doc)
    out["mode"] = "intraday"
    return out


def build_selection_prefs(ctx: Any) -> Dict[str, Any]:
    doc = _panel(ctx, "selection_filter")
    return doc if isinstance(doc, dict) else {}


def build_selection_prefs_save(ctx: Any, body: Any) -> Dict[str, Any]:
    doc: Dict[str, Any] = {"meta": {"schema_version": "1.0.0",
                                     "document_type": "selection_filter",
                                     "updated_at": _now(), "source": "server"}}
    for k, v in body.model_dump().items():
        if v is not None:
            doc[k] = v
    ctx.panel_write("selection_filter", doc)
    return {"ok": True, "updated_at": doc["meta"]["updated_at"]}


def build_selection_quotes(ctx: Any, codes: str) -> Dict[str, Any]:
    raw = [c.strip() for c in str(codes or "").split(",") if c.strip()][:1200]
    asof = _now()[:16]
    if not raw:
        return {"ok": True, "asof": asof, "source": "eltdx:snapshot", "quotes": {}}
    pairs = []
    for c in raw:
        try:
            g = ctx.quotes.normalize(c)
        except Exception:  # noqa: BLE001
            g = None
        if g:
            pairs.append((g, c))
    if not pairs:
        return {"ok": True, "asof": asof, "source": "eltdx:snapshot", "quotes": {}}
    snaps: list = []
    glbs = [g for g, _ in pairs]
    for i in range(0, len(glbs), 80):
        part = ctx.quotes.call("quotes.get_snapshots", glbs[i:i + 80])
        if part:
            snaps.extend(part)
    by_glb = {str(getattr(s, "full_code", "") or ""): s for s in snaps}
    vol_base = _vol_avg20(ctx, glbs)
    em = ctx.quotes.elapsed_minutes(_now()[11:16])
    out: Dict[str, Any] = {}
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
        out[c] = {"last": round(last, 3), "pre": round(pre, 3),
                  "pct": round((last - pre) / pre * 100, 4),
                  "amount": float(getattr(s, "amount", 0) or 0),
                  "vol": total_hand or None,
                  "vr": _live_vol_ratio(total_hand, vol_base.get(g), em)}
    return {"ok": True, "asof": asof, "source": "eltdx:snapshot", "quotes": out}
