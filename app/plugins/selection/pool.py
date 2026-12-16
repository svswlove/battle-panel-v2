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
_BOARD_QUERIES = (
    ("SELECT code, name FROM board WHERE sw_level=2", "L2", False),
    ("SELECT code, name FROM board WHERE sw_level=3", "L3", False),
    ("SELECT code, name FROM concept", "CONCEPT", True),
)


def _get_now(now_fn: Optional[Callable[[], datetime]] = None) -> datetime:
    return now_fn() if callable(now_fn) else datetime.now()


def _is_replay_ctx(ctx: Any) -> bool:
    fn = getattr(getattr(ctx, "sim", None), "is_replay", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:  # noqa: BLE001
            return False
    return bool(is_replay())


def _ctx_now(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> datetime:
    if _is_replay_ctx(ctx):
        fn = getattr(getattr(ctx, "sim", None), "effective_now", None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                pass
        try:
            sc = get_sim_context()
            d8, hms = str(getattr(sc, "as_of_date", "") or ""), str(getattr(sc, "as_of_time", "") or "15:00:00")
            if len(d8) == 8 and d8.isdigit():
                return datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except Exception:  # noqa: BLE001
            pass
    return _get_now(now_fn)


def _ctx_now_str(ctx: Any, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    return _ctx_now(ctx, now_fn).strftime("%Y-%m-%d %H:%M:%S") if _is_replay_ctx(ctx) else _now()


def _is_custom_board(code: Any) -> bool:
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
    return True if _CUSTOM_CODE_FN[0] is None else _CUSTOM_CODE_FN[0](code)


def _dash_date(raw: Any, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    digits = "".join(ch for ch in str(raw or "").strip() if ch.isdigit())
    if len(digits) == 4:
        digits = _get_now(now_fn).strftime("%Y") + digits
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}" if len(digits) >= 8 else ""


def _sel_pool_skeleton(date: Any = None) -> Dict[str, Any]:
    return {"date": _dash_date(date), "count": 0, "is_current": False, "names": [], "items": [], "slots": [], "keep": SEL_POOL_KEEP}


def _code_norm(raw: Any) -> str:
    s = str(raw or "").strip()
    if not s or "." in s or len(s) != 6 or not s.isdigit():
        return s.upper()
    if s[:3] == "920" or s[0] in "48":
        return s + ".BJ"
    return s + (".SH" if s[0] in "659" else ".SZ")


def _sel_pool_items_of(node: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for idx, it in enumerate((node or {}).get("items") or []):
        if not isinstance(it, dict) or not (code := str(it.get("code") or "").strip()):
            continue
        try:
            order = int(it.get("order"))
        except (TypeError, ValueError):
            order = idx
        out.append({
            "code": code, "name": str(it.get("name") or ""), "group": str(it.get("group") or ""),
            "sig": str(it.get("sig") or ""), "added_at": str(it.get("added_at") or ""), "order": order,
        })
    return out


def _sel_pools_doc(ctx: Any) -> Tuple[Dict[str, Any], str]:
    doc = _panel(ctx, "selection_pool") or {}
    if isinstance(pools := doc.get("pools"), dict) and pools:
        norm = {_dash_date(k): {"items": _sel_pool_items_of(v), "saved_at": str(v.get("saved_at") or "")}
                for k, v in pools.items() if isinstance(v, dict)}
        return norm, _dash_date(doc.get("current") or "")
    legacy, d = _sel_pool_items_of(doc), _dash_date(doc.get("date") or "")
    if legacy and d:
        return {d: {"items": legacy, "saved_at": str((doc.get("meta") or {}).get("updated_at") or "")}}, d
    return {}, d


def _sel_pools_save(ctx: Any, pools: Dict[str, Any], current: str = "") -> Dict[str, Any]:
    for k in sorted(pools.keys(), reverse=True)[SEL_POOL_KEEP:]:
        pools.pop(k, None)
    for node in pools.values():
        its = sorted(node.get("items") or [], key=lambda x: (x.get("order", 0), x.get("added_at", "")))
        for i, it in enumerate(its):
            it["order"] = i
        node["items"] = its
    doc = {
        "meta": {"schema_version": "2.0.0", "document_type": "selection_pool",
                 "updated_at": _ctx_now_str(ctx), "source": "server", "keep": SEL_POOL_KEEP},
        "current": current if current in pools else "", "pools": pools,
    }
    ctx.panel_write("selection_pool", doc)
    return doc


def _mmdd_year(mo: int, ref: datetime) -> int:
    diff = mo - ref.month
    return ref.year - 1 if diff > 6 else (ref.year + 1 if diff < -6 else ref.year)


def _mmdd_chrono_key(nm: str, ref: datetime) -> tuple:
    return (_mmdd_year(int(nm[:2]) if len(nm) >= 2 and nm[:2].isdigit() else ref.month, ref), nm)


def _mmdd_groups(wl: Dict[str, Any], now_fn: Optional[Callable[[], datetime]] = None) -> List[Dict[str, Any]]:
    now = _get_now(now_fn)
    out = [g for g in (wl.get("groups") or []) if isinstance(g, dict) and str(g.get("kind") or "") == "stock"
           and len(nm := str(g.get("name") or "").strip()) == 4 and nm.isdigit()]
    return sorted(out, key=lambda g: _mmdd_chrono_key(str(g.get("name") or ""), now), reverse=True)


def _mmdd_to_date(nm: str, now_fn: Optional[Callable[[], datetime]] = None) -> str:
    s = str(nm or "").strip()
    return f"{_mmdd_year(int(s[:2]), _get_now(now_fn))}-{s[:2]}-{s[2:4]}" if len(s) == 4 and s.isdigit() else ""


def _pool_resp(
    d: str, items: List[Dict[str, Any]], slots: List[Dict[str, Any]], want: str, today_s: str,
    *, keep: int, group_id: str = "", mmdd: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    return {
        "date": d, "count": len(items), "is_current": bool(d) and d == today_s and (not want or want == d),
        "names": [str(x["name"]) for x in items if isinstance(x, dict) and x.get("name")][:3],
        "items": items, "slots": slots, "keep": keep, "group_id": group_id, "mmdd": mmdd or [],
    }


def _build_selection_pool_legacy(
    ctx: Any, date: Any = "", today: Any = None, now_fn: Optional[Callable[[], datetime]] = None
) -> Dict[str, Any]:
    pools, cur = _sel_pools_doc(ctx)
    want = _dash_date(date) if str(date or "").strip() else ""
    d = want or cur
    if not d or d not in pools:
        return {**_sel_pool_skeleton(date), "group_id": "", "mmdd": []}
    today_s = _dash_date(today) or _get_now(now_fn).strftime("%Y-%m-%d")
    slots = [{"date": k, "count": len(pools[k].get("items") or []), "saved_at": str(pools[k].get("saved_at") or "")}
             for k in sorted(pools.keys(), reverse=True)]
    return _pool_resp(d, pools[d]["items"], slots, want, today_s, keep=SEL_POOL_KEEP)


def build_selection_pool(
    ctx: Any, date: Any = "", today: Any = None, now_fn: Optional[Callable[[], datetime]] = None
) -> Dict[str, Any]:
    eff_now_fn = (lambda: _ctx_now(ctx, now_fn)) if _is_replay_ctx(ctx) else now_fn
    try:
        wl = _panel(ctx, "watchlist")
    except Exception:  # noqa: BLE001
        wl = {}
    wl = wl if isinstance(wl, dict) else {}
    groups = _mmdd_groups(wl, now_fn=eff_now_fn)
    if not groups:
        return _build_selection_pool_legacy(ctx, date, today, now_fn=eff_now_fn)
    all_items = [x for x in (wl.get("items") or []) if isinstance(x, dict)]
    want = _dash_date(date, now_fn=eff_now_fn) if str(date or "").strip() else ""
    cur = next((g for g in groups if want and _mmdd_to_date(g.get("name"), now_fn=eff_now_fn) == want), groups[0])
    gid, d = str(cur.get("id") or ""), _mmdd_to_date(cur.get("name"), now_fn=eff_now_fn) or want
    items = sorted(
        ({"code": it.get("code"), "name": it.get("name") or "", "group": gid, "sig": "",
          "added_at": it.get("added_at") or "", "order": it.get("order") or 0}
         for it in all_items if str(it.get("group") or "") == gid),
        key=lambda x: (x.get("order") or 0, x.get("added_at") or ""),
    )
    today_s = _dash_date(today, now_fn=eff_now_fn) or _get_now(eff_now_fn).strftime("%Y-%m-%d")
    slots = [{"date": _mmdd_to_date(g.get("name"), now_fn=eff_now_fn),
              "count": sum(1 for it in all_items if str(it.get("group")) == str(g.get("id"))), "saved_at": ""} for g in groups]
    return _pool_resp(d, items, slots, want, today_s, keep=3, group_id=gid,
                      mmdd=[{"id": g.get("id"), "name": g.get("name")} for g in groups])


def _pool_mutate_ctx(ctx: Any, raw_code: Any) -> Tuple[str, str, str, Dict[str, Any], List[Dict[str, Any]]]:
    raw = str(raw_code or "").strip()
    if not raw:
        raise HTTPException(status_code=422, detail="code 不能为空")
    now_s, (pools, cur) = _ctx_now_str(ctx), _sel_pools_doc(ctx)
    d = cur or _dash_date(now_s[:10]) or now_s[:10]
    return raw, now_s, d, pools, list(pools.get(d, {}).get("items") or [])


def build_selection_pool_add(ctx: Any, body: Any) -> Dict[str, Any]:
    raw, now_s, d, pools, items = _pool_mutate_ctx(ctx, body.code)
    code = _code_norm(raw)
    if hit := next((x for x in items if x["code"] == code), None):
        hit["group"], hit["sig"] = str(body.group or hit["group"] or ""), str(body.sig or hit["sig"] or "")
        if body.name:
            hit["name"] = str(body.name)
        action = "updated"
    else:
        items.append({"code": code, "name": str(body.name or ""), "group": str(body.group or ""), "sig": str(body.sig or ""),
                      "added_at": now_s, "order": (min(x.get("order", 0) for x in items) - 1) if items else 0})
        action = "added"
    pools[d] = {"items": items, "saved_at": now_s}
    res_items = _sel_pools_save(ctx, pools, d)["pools"][d]["items"]
    return {"ok": True, "action": action, "date": d, "count": len(res_items), "items": res_items}


def build_selection_pool_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    raw, now_s, d, pools, items = _pool_mutate_ctx(ctx, body.code)
    raw_u, c6, has_sfx = raw.upper(), raw.upper().split(".")[0], "." in raw

    def _hit(x: Dict[str, Any]) -> bool:
        xc = str(x.get("code") or "").upper()
        return (xc == raw_u or ("." not in xc and xc == c6)) if has_sfx else (xc == raw_u or xc.split(".")[0] == c6)

    kept = [x for x in items if not _hit(x)]
    pools[d] = {"items": kept, "saved_at": now_s}
    res_items = _sel_pools_save(ctx, pools, d)["pools"][d]["items"]
    return {"ok": True, "removed": len(items) - len(kept), "count": len(res_items), "items": res_items}


def build_selection_board_options(ctx: Any) -> Dict[str, Any]:
    name_of: Dict[str, str] = {}
    level_of: Dict[str, str] = {}
    catalog: List[Dict[str, Any]] = []
    with _conn(ctx, THS_DB) as conn:
        if conn is not None:
            for sql, level, only_custom in _BOARD_QUERIES:
                for code, name in _rows(conn, sql):
                    cs, ns = str(code), str(name)
                    if only_custom and not _is_custom_board(cs):
                        continue
                    cu = cs.upper()
                    name_of[cu], level_of[cu] = ns, level
                    catalog.append({"code": cs, "name": ns, "level": level})
    catalog.sort(key=lambda x: (0 if x["level"] == "L2" else 1, x["name"]))
    favs, seen = [], set()
    for item in ((_panel(ctx, "watchlist") or {}).get("items") or []):
        if not isinstance(item, dict) or item.get("kind") != "sector":
            continue
        code = str(item.get("code") or "").strip().upper()
        if code and code not in seen:
            seen.add(code)
            favs.append({"code": code, "name": str(item.get("name") or "") or name_of.get(code, code), "level": level_of.get(code, "UNKNOWN")})
    return {"favorites": favs, "catalog": catalog, "counts": {"favorites": len(favs), "catalog": len(catalog)}}
