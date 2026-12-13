# -*- coding: utf-8 -*-
"""selection 选股池、MMDD 日期分组与板块筛选候选构建器。"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import HTTPException

from app.core.contract import get_sim_context, is_replay
from app.shared.panel_io import db_conn_opt as _conn, db_rows_safe as _rows, read_panel as _panel
from app.shared.values import now_str as _now

AMV_DB = "amv_board.db"
THS_DB = "ths_board.db"
SEL_POOL_KEEP = 5
_CUSTOM_CODE_FN: List[Any] = []


def _is_replay_ctx(ctx: Any) -> bool:
    sim = getattr(ctx, "sim", None)
    if sim is not None and callable(getattr(sim, "is_replay", None)):
        try:
            return bool(sim.is_replay())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _ctx_now(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> datetime:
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
    return _get_now(now_fn)


def _ctx_now_str(ctx: Any) -> str:
    if _is_replay_ctx(ctx):
        return _ctx_now(ctx).strftime("%Y-%m-%d %H:%M:%S")
    return _now()


def _get_now(now_fn: Optional[Callable[[], datetime]] = None) -> datetime:
    return now_fn() if callable(now_fn) else datetime.now()


def _is_custom_board(code: Any) -> bool:
    """是否自建板块码（999 段）。"""
    if not _CUSTOM_CODE_FN:
        import importlib.util  # noqa: PLC0415
        from pathlib import Path as _Path  # noqa: PLC0415
        from app.core import paths as _core_paths  # noqa: PLC0415

        p = str(_core_paths.SUMMER_TOOLS_DIR / "ths_board_pool.py")
        fn = None
        if _Path(p).is_file():
            spec = importlib.util.spec_from_file_location("_cm_ths_board_pool", p)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            fn = m.is_custom_code
        _CUSTOM_CODE_FN.append(fn)
    fn = _CUSTOM_CODE_FN[0]
    return True if fn is None else fn(code)


def _dash_date(raw: Any, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    s = str(raw or "").strip()
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) == 4:
        digits = _get_now(now_fn).strftime("%Y") + digits
    if len(digits) < 8:
        return ""
    d8 = digits[:8]
    return "%s-%s-%s" % (d8[:4], d8[4:6], d8[6:])


def _sel_pool_skeleton(date: Any = None) -> Dict[str, Any]:
    return {"date": _dash_date(date), "count": 0, "is_current": False,
            "names": [], "items": [], "slots": [], "keep": SEL_POOL_KEEP}


def _code_norm(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s:
        return ""
    if "." in s or len(s) != 6 or not s.isdigit():
        return s.upper()
    if s[:3] == "920" or s[0] in "48":
        return s + ".BJ"
    if s[0] in "659":
        return s + ".SH"
    return s + ".SZ"


def _sel_pool_items_of(node: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, it in enumerate((node or {}).get("items") or []):
        if not isinstance(it, dict):
            continue
        code = str(it.get("code") or "").strip()
        if not code:
            continue
        try:
            order = int(it.get("order"))
        except (TypeError, ValueError):
            order = idx
        out.append({"code": code, "name": str(it.get("name") or ""),
                    "group": str(it.get("group") or ""), "sig": str(it.get("sig") or ""),
                    "added_at": str(it.get("added_at") or ""), "order": order})
    return out


def _sel_pools_doc(ctx: Any) -> Tuple[Dict[str, Any], str]:
    doc = _panel(ctx, "selection_pool") or {}
    pools = doc.get("pools")
    if isinstance(pools, dict) and pools:
        norm = {}
        for k, v in pools.items():
            if isinstance(v, dict):
                norm[_dash_date(k)] = {"items": _sel_pool_items_of(v),
                                       "saved_at": str(v.get("saved_at") or "")}
        return norm, _dash_date(doc.get("current") or "")
    legacy = _sel_pool_items_of(doc)
    d = _dash_date(doc.get("date") or "")
    if legacy and d:
        return {d: {"items": legacy,
                    "saved_at": str((doc.get("meta") or {}).get("updated_at") or "")}}, d
    return {}, d


def _sel_pools_save(ctx: Any, pools: Dict[str, Any], current: str = "") -> Dict[str, Any]:
    for k in sorted(pools.keys(), reverse=True)[SEL_POOL_KEEP:]:
        pools.pop(k, None)
    for node in pools.values():
        its = sorted(node.get("items") or [],
                     key=lambda x: (x.get("order", 0), x.get("added_at", "")))
        for i, it in enumerate(its):
            it["order"] = i
        node["items"] = its
    if current and current not in pools:
        current = ""
    doc = {"meta": {"schema_version": "2.0.0", "document_type": "selection_pool",
                    "updated_at": _ctx_now_str(ctx), "source": "server", "keep": SEL_POOL_KEEP},
           "current": current, "pools": pools}
    ctx.panel_write("selection_pool", doc)
    return doc


def _mmdd_chrono_key(nm: str, ref: datetime) -> tuple:
    mo = int(nm[:2]) if len(nm) >= 2 and nm[:2].isdigit() else ref.month
    diff = mo - ref.month
    y = ref.year - 1 if diff > 6 else (ref.year + 1 if diff < -6 else ref.year)
    return (y, nm)


def _mmdd_groups(wl: Dict[str, Any],
                 now_fn: Optional[Callable[[], datetime]] = None) -> List[Dict[str, Any]]:
    out = []
    for g in (wl.get("groups") or []):
        if not isinstance(g, dict) or str(g.get("kind") or "") != "stock":
            continue
        nm = str(g.get("name") or "").strip()
        if len(nm) == 4 and nm.isdigit():
            out.append(g)
    now = _get_now(now_fn)
    return sorted(out, key=lambda g: _mmdd_chrono_key(str(g.get("name") or ""), now), reverse=True)


def _mmdd_to_date(nm: str, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    s = str(nm or "").strip()
    if len(s) != 4 or not s.isdigit():
        return ""
    now = _get_now(now_fn)
    try:
        mo = int(s[:2])
    except (TypeError, ValueError):
        return ""
    diff = mo - now.month
    y = now.year - 1 if diff > 6 else (now.year + 1 if diff < -6 else now.year)
    return "%d-%s-%s" % (y, s[:2], s[2:4])


def _build_selection_pool_legacy(ctx: Any, date: Any = "", today: Any = None,
                                 now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    pools, cur = _sel_pools_doc(ctx)
    want = _dash_date(date) if str(date or "").strip() else ""
    d = want or cur
    if not d or d not in pools:
        out = _sel_pool_skeleton(date)
        out["group_id"] = ""
        out["mmdd"] = []
        return out
    items = pools[d]["items"]
    today_s = _dash_date(today) or _get_now(now_fn).strftime("%Y-%m-%d")
    slots = [{"date": k, "count": len((pools[k].get("items") or [])),
              "saved_at": str(pools[k].get("saved_at") or "")}
             for k in sorted(pools.keys(), reverse=True)]
    return {"date": d,
            "count": len(items),
            "is_current": bool(d) and d == today_s and (not want or want == d),
            "names": [str(x.get("name")) for x in items
                      if isinstance(x, dict) and x.get("name")][:3],
            "items": items, "slots": slots, "keep": SEL_POOL_KEEP,
            "group_id": "", "mmdd": []}


def build_selection_pool(ctx: Any, date: Any = "", today: Any = None,
                         now_fn: Optional[Callable[[], datetime]] = None) -> Dict[str, Any]:
    eff_now_fn = (lambda: _ctx_now(ctx, now_fn)) if _is_replay_ctx(ctx) else now_fn
    try:
        wl = _panel(ctx, "watchlist")
    except Exception:  # noqa: BLE001
        wl = {}
    wl = wl if isinstance(wl, dict) else {}
    groups = _mmdd_groups(wl, now_fn=eff_now_fn)
    all_items = [x for x in (wl.get("items") or []) if isinstance(x, dict)]
    want = _dash_date(date, now_fn=eff_now_fn) if str(date or "").strip() else ""
    if not groups:
        return _build_selection_pool_legacy(ctx, date, today, now_fn=eff_now_fn)
    cur = groups[0]
    if want:
        for g in groups:
            if _mmdd_to_date(g.get("name"), now_fn=eff_now_fn) == want:
                cur = g
                break
    gid = str(cur.get("id") or "")
    d = _mmdd_to_date(cur.get("name"), now_fn=eff_now_fn) or (want or "")
    items = [
        {"code": it.get("code"), "name": it.get("name") or "",
         "group": gid, "sig": "",
         "added_at": it.get("added_at") or "", "order": it.get("order") or 0}
        for it in all_items if str(it.get("group") or "") == gid
    ]
    items.sort(key=lambda x: (x.get("order") or 0, x.get("added_at") or ""))
    today_s = _dash_date(today, now_fn=eff_now_fn) or _get_now(eff_now_fn).strftime("%Y-%m-%d")
    return {
        "date": d,
        "count": len(items),
        "is_current": bool(d) and d == today_s and (not want or want == d),
        "names": [str(x.get("name")) for x in items if x.get("name")][:3],
        "items": items,
        "slots": [{"date": _mmdd_to_date(g.get("name"), now_fn=eff_now_fn),
                   "count": sum(1 for it in all_items if str(it.get("group")) == str(g.get("id"))),
                   "saved_at": ""} for g in groups],
        "keep": 3, "group_id": gid,
        "mmdd": [{"id": g.get("id"), "name": g.get("name")} for g in groups],
    }


def build_selection_pool_add(ctx: Any, body: Any) -> Dict[str, Any]:
    raw = str(body.code or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="code 不能为空")
    code = _code_norm(raw)
    now_s = _ctx_now_str(ctx)
    date = _dash_date(now_s[:10]) or now_s[:10]
    pools, cur = _sel_pools_doc(ctx)
    d = cur or date
    items = list(pools.get(d, {}).get("items") or [])
    hit = next((x for x in items if x["code"] == code), None)
    if hit:
        hit["group"] = str(body.group or hit["group"] or "")
        hit["sig"] = str(body.sig or hit["sig"] or "")
        if body.name:
            hit["name"] = str(body.name)
        action = "updated"
    else:
        items.append({"code": code, "name": str(body.name or ""),
                      "group": str(body.group or ""), "sig": str(body.sig or ""),
                      "added_at": now_s,
                      "order": (min(x.get("order", 0) for x in items) - 1) if items else 0})
        action = "added"
    pools[d] = {"items": items, "saved_at": now_s}
    doc = _sel_pools_save(ctx, pools, d)
    n = len(doc["pools"][d]["items"])
    return {"ok": True, "action": action, "date": d, "count": n, "items": doc["pools"][d]["items"]}


def build_selection_pool_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    raw = str(body.code or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="code 不能为空")
    raw_u = raw.upper()
    c6 = raw_u.split(".")[0]
    has_sfx = "." in raw_u
    now_s = _ctx_now_str(ctx)
    pools, cur = _sel_pools_doc(ctx)
    d = cur or _dash_date(now_s[:10]) or now_s[:10]
    items = list(pools.get(d, {}).get("items") or [])
    kept = []
    for x in items:
        xc = str(x.get("code") or "").upper()
        match = (xc == raw_u or ("." not in xc and xc == c6)) if has_sfx else (xc == raw_u or xc.split(".")[0] == c6)
        if not match:
            kept.append(x)
    removed = len(items) - len(kept)
    pools[d] = {"items": kept, "saved_at": now_s}
    doc = _sel_pools_save(ctx, pools, d)
    n = len(doc["pools"][d]["items"])
    return {"ok": True, "removed": removed, "count": n, "items": doc["pools"][d]["items"]}


def build_selection_board_options(ctx: Any) -> Dict[str, Any]:
    name_of: Dict[str, str] = {}
    level_of: Dict[str, str] = {}
    catalog: List[Dict[str, Any]] = []
    with _conn(ctx, THS_DB) as conn:
        if conn is not None:
            for code, name in _rows(conn, "SELECT code, name FROM board WHERE sw_level=2"):
                name_of[str(code).upper()] = str(name)
                level_of[str(code).upper()] = "L2"
                catalog.append({"code": str(code), "name": str(name), "level": "L2"})
            for code, name in _rows(conn, "SELECT code, name FROM board WHERE sw_level=3"):
                name_of[str(code).upper()] = str(name)
                level_of[str(code).upper()] = "L3"
                catalog.append({"code": str(code), "name": str(name), "level": "L3"})
            for code, name in _rows(conn, "SELECT code, name FROM concept"):
                if not _is_custom_board(str(code)):
                    continue
                name_of[str(code).upper()] = str(name)
                level_of[str(code).upper()] = "CONCEPT"
                catalog.append({"code": str(code), "name": str(name), "level": "CONCEPT"})
    catalog.sort(key=lambda x: (0 if x["level"] == "L2" else 1, x["name"]))

    favs: List[Dict[str, Any]] = []
    seen: set = set()
    for item in ((_panel(ctx, "watchlist") or {}).get("items") or []):
        if not isinstance(item, dict) or item.get("kind") != "sector":
            continue
        code = str(item.get("code") or "").strip().upper()
        if not code or code in seen:
            continue
        seen.add(code)
        favs.append({"code": code,
                     "name": str(item.get("name") or "") or name_of.get(code, code),
                     "level": level_of.get(code, "UNKNOWN")})
    return {"favorites": favs, "catalog": catalog,
            "counts": {"favorites": len(favs), "catalog": len(catalog)}}
