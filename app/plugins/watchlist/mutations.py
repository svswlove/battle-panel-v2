# -*- coding: utf-8 -*-
"""watchlist 兼容层读写查询：groups / state / add / remove / move / reorder / group*。"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module
from app.shared.values import now_str
from app.shared.watchlist_groups import (
    DEFAULT_STOCK_GROUP_ID,
    HOLDINGS_GROUP_ID,
    add_group_membership,
    group_category,
    item_groups,
    item_in_group,
    move_group_membership,
    remove_group_membership,
    sync_item_groups,
)

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")

WATCH_GROUP_DEFAULT = _store.WATCH_GROUP_DEFAULT
LOCKED_GROUP_IDS = frozenset({*WATCH_GROUP_DEFAULT.values(), _store.WATCH_GROUP_HOLDINGS_ID})
MMDD_KEEP = 3
MMDD_CUTOFF_HOUR = 9


def _now_dt(owner: Any = None, ctx: Any = None) -> datetime:
    if _store._is_sim_replay(ctx):
        return _store._sim_now(ctx)
    fn = getattr(owner, "_now_dt", None) if owner is not None else None
    return fn() if callable(fn) else datetime.now()


def _code_matches(item_code: str, raw_code: str) -> bool:
    ic = str(item_code or "").strip().upper()
    rc = str(raw_code or "").strip().upper()
    if not ic or not rc:
        return False
    if "." in rc:
        return ic == rc or ("." not in ic and ic == rc.split(".", 1)[0])
    return ic == rc or ic.split(".", 1)[0] == rc


def _find_item(items: Sequence[Dict[str, Any]], raw_code: str) -> Optional[Dict[str, Any]]:
    rc = str(raw_code or "").strip().upper()
    for item in items:
        if str(item.get("code") or "").strip().upper() == rc:
            return item
    for item in items:
        if _code_matches(str(item.get("code") or ""), rc):
            return item
    return None


def _is_mmdd(g: Dict[str, Any]) -> bool:
    nm = str(g.get("name") or "").strip()
    return g.get("kind") == "stock" and len(nm) == 4 and nm.isdigit()


def _mmdd_chrono_key(name: str, ref: datetime) -> Tuple[int, str]:
    mm = int(name[:2]) if len(name) >= 2 and name[:2].isdigit() else ref.month
    diff = mm - ref.month
    year = ref.year - 1 if diff > 6 else (ref.year + 1 if diff < -6 else ref.year)
    return (year, name)


def _mmdd_sorted(groups: Sequence[Dict[str, Any]], ref: Optional[datetime] = None,
                 owner: Any = None) -> List[Dict[str, Any]]:
    cur = ref or _now_dt(owner)
    return sorted([g for g in groups if _is_mmdd(g)],
                  key=lambda g: _mmdd_chrono_key(str(g.get("name") or ""), cur), reverse=True)


def _prev_weekday_mmdd(d: Any) -> str:
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur.strftime("%m%d")


def _resolve_selection_mmdd(ctx: Any, now: datetime) -> str:
    """统一 09:00 交易日选股口径：优先 ctx.trade_clock.selection_mmdd，兼容精简测试桩。"""
    tc = getattr(ctx, "trade_clock", None)
    fn_mmdd = getattr(tc, "selection_mmdd", None) if tc is not None else None
    if callable(fn_mmdd):
        try:
            val = str(fn_mmdd(now) or "").strip()
            if len(val) == 4 and val.isdigit():
                return val
        except Exception:  # noqa: BLE001
            pass

    d = now.date()
    is_td = True
    fn_td = getattr(tc, "is_trading_day", None) if tc is not None else None
    if callable(fn_td):
        try:
            is_td = bool(fn_td(d))
        except Exception:  # noqa: BLE001
            is_td = True

    if is_td and now.hour >= MMDD_CUTOFF_HOUR:
        return now.strftime("%m%d")

    if is_td:
        fn_prev = getattr(tc, "prev_trading_date", None) if tc is not None else None
        if callable(fn_prev):
            try:
                return fn_prev(d).strftime("%m%d")
            except Exception:  # noqa: BLE001
                pass
        return _prev_weekday_mmdd(d)

    fn_latest = getattr(tc, "latest_trading_date", None) if tc is not None else None
    if callable(fn_latest):
        try:
            return fn_latest(d).strftime("%m%d")
        except Exception:  # noqa: BLE001
            pass
    return _prev_weekday_mmdd(d)


def _mmdd_target(ctx: Any, groups: Sequence[Dict[str, Any]],
                 now: Optional[datetime] = None, owner: Any = None) -> Tuple[str, bool]:
    now = now or _now_dt(owner, ctx=ctx)
    mmdd = _resolve_selection_mmdd(ctx, now)
    existing = _mmdd_sorted(groups, ref=now, owner=owner)
    hit = next((g for g in existing if str(g.get("name")) == mmdd), None)
    return (str(hit["id"]), False) if hit else ("sel_" + mmdd, True)


def _prune_mmdd(groups: List[Dict[str, Any]], items: List[Dict[str, Any]],
                ref: Optional[datetime] = None, owner: Any = None) -> List[str]:
    drop = _mmdd_sorted(groups, ref=ref, owner=owner)[MMDD_KEEP:]
    if not drop:
        return []
    drop_ids = {str(g.get("id")) for g in drop}
    for g in drop:
        groups.remove(g)
    kept: List[Dict[str, Any]] = []
    for it in items:
        gs = [g for g in item_groups(it) if g not in drop_ids]
        if not gs:
            continue
        sync_item_groups(it, gs)
        kept.append(it)
    items[:] = kept
    return [str(g.get("name")) for g in drop]


def build_groups(ctx: Any) -> Dict[str, Any]:
    return {"ok": True, "groups": _store._groups_of(_store._read_doc_lenient(ctx))}


def build_state(ctx: Any, kind: str = "stock", code: str = "", owner: Any = None) -> Dict[str, Any]:
    k = "sector" if str(kind or "").strip().lower() == "sector" else "stock"
    raw = str(code or "").strip()
    norm = raw.upper() if k == "sector" else (_store._to_ts_code(raw, ctx=ctx) or raw)
    doc = _store._read_doc_lenient(ctx)
    groups = _store._groups_of(doc)
    gmap = {g["id"]: g for g in groups}
    now = _now_dt(owner, ctx=ctx)
    mmdd_name = _resolve_selection_mmdd(ctx, now)
    mmdd_hit = next((g for g in groups if _is_mmdd(g) and str(g.get("name")) == mmdd_name), None)
    mmdd_gid = str(mmdd_hit["id"]) if mmdd_hit else ("sel_" + mmdd_name)

    watched = False
    matched_groups: List[str] = []
    if norm:
        norm_up = norm.upper()
        for item in _store._items_of(doc):
            if item["kind"] == k and (item["code"] == norm or item["code"].upper() == norm_up):
                watched = True
                matched_groups = item_groups(item, valid_gids=list(gmap.keys()))
                break

    in_holdings = (k == "stock") and (HOLDINGS_GROUP_ID in matched_groups)
    in_watchlist = (k == "stock") and (
        DEFAULT_STOCK_GROUP_ID in matched_groups
        or any(group_category(g, gmap, "stock") == "custom" for g in matched_groups)
    )
    in_mmdd = (k == "stock") and (mmdd_gid in matched_groups)
    return {
        "ok": True,
        "kind": k,
        "code": norm,
        "watched": watched,
        "groups": matched_groups,
        "in_holdings": in_holdings,
        "in_watchlist": in_watchlist,
        "in_mmdd": in_mmdd,
        "mmdd_group": mmdd_gid,
        "mmdd_name": mmdd_name,
        "ts": _store._sim_now_str(ctx) if _store._is_sim_replay(ctx) else now_str(),
    }


def build_add(ctx: Any, body: Any, owner: Any = None) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    kind = payload.get("kind") if payload.get("kind") in ("stock", "sector") else "stock"
    if kind == "stock":
        code = _store._to_ts_code(payload.get("code"), ctx=ctx)
        if not code:
            raise HTTPException(status_code=422, detail="非法 ts_code：%s" % (payload.get("code"),))
    else:
        code = str(payload.get("code") or "").strip().upper()
        if not code:
            raise HTTPException(status_code=422, detail="板块代码不能为空")
    name = _store._name_or_lookup(ctx, code, payload.get("name"))
    want_group = str(payload.get("group") or "").strip()
    auto = bool(payload.get("autoMmdd")) and kind == "stock"

    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        gmap = {g["id"]: g for g in groups}
        if auto:
            want_group = ""
        if want_group and want_group not in gmap:
            raise HTTPException(status_code=422, detail="未知分组：%s" % (want_group,))
        if want_group and gmap[want_group]["kind"] != kind:
            raise HTTPException(
                status_code=422,
                detail="分组类型不匹配：%s 是 %s 组，不能放 %s"
                       % (want_group, gmap[want_group]["kind"], kind),
            )
        items = _store._items_of(doc)
        created_group = ""
        pruned: List[str] = []
        if auto:
            gid, need_new = _mmdd_target(ctx, groups, owner=owner)
            if need_new and gid not in gmap:
                nm = gid[4:] if gid.startswith("sel_") else gid
                same = [g.get("order", 0) for g in groups if g.get("kind") == "stock"]
                grp = {"id": gid, "name": nm, "kind": "stock",
                       "order": (max(same) + 1) if same else 0}
                groups.append(grp)
                gmap[gid] = grp
                created_group = nm
                pruned = _prune_mmdd(groups, items, ref=_now_dt(owner, ctx=ctx), owner=owner)
        else:
            gid = want_group or WATCH_GROUP_DEFAULT[kind]
        hit = next((x for x in items if x["code"] == code), None)
        if hit:
            if name:
                hit["name"] = name
            cur_gs = item_groups(hit, valid_gids=list(gmap.keys()))
            nxt_gs, _, _ = add_group_membership(cur_gs, gid, gmap, kind=kind)
            sync_item_groups(hit, nxt_gs, primary=gid if gid in nxt_gs else None)
            action = "exists"
        else:
            nxt = min([x.get("order", 0) for x in items], default=0) - 1
            items.append({"kind": kind, "code": code, "name": name or code,
                          "added_at": _store._sim_now_str(ctx) if _store._is_sim_replay(ctx) else now_str(),
                          "order": nxt, "group": gid, "groups": [gid]})
            action = "added"
        _store._save(ctx, doc, items, groups)
        total = len(items)
    return {"ok": True, "action": action, "kind": kind, "code": code,
            "group": gid, "total": total,
            "group_name": str((gmap.get(gid) or {}).get("name") or ""),
            "created_group": created_group, "pruned": pruned}


def build_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    raw_code = str(payload.get("code") or "").strip()
    target_group = str(payload.get("group") or "").strip()
    if not raw_code:
        raise HTTPException(status_code=422, detail="code 不能为空")
    g = _store._resolve_global_index(raw_code, ctx=ctx)
    g_code = str(g["code"]) if g is not None and g.get("code") else ""
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        gmap = {grp["id"]: grp for grp in groups}
        items = _store._items_of(doc)
        kept: List[Dict[str, Any]] = []
        removed = 0
        for x in items:
            matched = _code_matches(x["code"], raw_code) or (g_code and _code_matches(x["code"], g_code))
            if not matched:
                kept.append(x)
                continue
            if not target_group:
                removed += 1
                continue
            cur_gs = item_groups(x, valid_gids=list(gmap.keys()))
            nxt_gs = remove_group_membership(cur_gs, target_group, gmap, kind=str(x.get("kind") or "stock"))
            if nxt_gs != cur_gs:
                removed += 1
            if nxt_gs:
                sync_item_groups(x, nxt_gs)
                kept.append(x)
        _store._save(ctx, doc, kept, groups)
        total = len(kept)
    return {"ok": True, "removed": removed, "total": total}


def build_move(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    raw_code = str(payload.get("code") or "").strip()
    gid = str(payload.get("group") or "").strip()
    from_gid = str(payload.get("from_group") or "").strip()
    if not raw_code or not gid:
        raise HTTPException(status_code=422, detail="code 与 group 均不能为空")
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        gmap = {g["id"]: g for g in groups}
        if gid not in gmap:
            raise HTTPException(status_code=422, detail="未知分组：%s" % (gid,))
        items = _store._items_of(doc)
        hit = _find_item(items, raw_code)
        if hit is None:
            g = _store._resolve_global_index(raw_code, ctx=ctx)
            if g is not None and g.get("code"):
                hit = _find_item(items, str(g["code"]))
        if hit is None:
            raise HTTPException(status_code=404, detail="自选池无此条目：%s" % (raw_code,))
        if gmap[gid]["kind"] != hit["kind"]:
            raise HTTPException(
                status_code=422,
                detail="跨类型不可拖动：%s 条目不能移入 %s 组" % (hit["kind"], gmap[gid]["kind"]),
            )
        old = from_gid or hit["group"]
        cur_gs = item_groups(hit, valid_gids=list(gmap.keys()))
        nxt_gs = move_group_membership(cur_gs, gid, gmap, kind=str(hit["kind"]), from_gid=from_gid)
        sync_item_groups(hit, nxt_gs, primary=gid)
        same = [x.get("order", 0) for x in items if item_in_group(x, gid, gmap) and x is not hit]
        hit["order"] = (max(same) + 1) if same else 0
        _store._save(ctx, doc, items, groups)
        moved_code = hit["code"]
    return {"ok": True, "code": moved_code, "from": old, "group": gid}


def build_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    seq = [str(c).strip() for c in (payload.get("codes") or []) if str(c).strip()]
    want_group = str(payload.get("group") or "").strip()
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        gmap = {g["id"]: g for g in groups}
        items = _store._items_of(doc)
        rank = {c: i for i, c in enumerate(seq)}
        n = len(seq)
        for item in items:
            if want_group and not item_in_group(item, want_group, gmap):
                continue
            item["order"] = rank.get(item["code"], n + int(item.get("order") or 0))
        _store._save(ctx, doc, items, groups)
        total = len(items)
    return {"ok": True, "total": total}


def build_group_add(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    kind = payload.get("kind") if payload.get("kind") in ("stock", "sector") else ""
    if not kind:
        raise HTTPException(status_code=422, detail="kind 必须为 stock 或 sector")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="分组名不能为空")
    want_id = str(payload.get("id") or "").strip()
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        hit = next((g for g in groups if g["kind"] == kind and g["name"] == name), None)
        if hit is not None:
            return {"ok": True, "action": "exists", "group": hit}
        if want_id:
            hit = next((g for g in groups if str(g.get("id")) == want_id), None)
            if hit is not None:
                return {"ok": True, "action": "exists", "group": hit}
        gid = want_id or uuid.uuid4().hex[:8]
        same = [g.get("order", 0) for g in groups if g["kind"] == kind]
        grp = {"id": gid, "name": name, "kind": kind, "order": (max(same) + 1) if same else 0}
        groups.append(grp)
        _store._save(ctx, doc, _store._items_of(doc), groups)
    return {"ok": True, "action": "added", "group": grp}


def build_group_rename(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    gid = str(payload.get("id") or "").strip()
    name = str(payload.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="分组名不能为空")
    if gid in LOCKED_GROUP_IDS:
        raise HTTPException(status_code=422, detail="内置/默认分组不可改名")
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        hit = next((g for g in groups if g["id"] == gid), None)
        if hit is None:
            raise HTTPException(status_code=404, detail="分组不存在：%s" % (gid,))
        hit["name"] = name
        _store._save(ctx, doc, _store._items_of(doc), groups)
    return {"ok": True, "group": hit}


def build_group_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    gid = str(_store._body_dict(body).get("id") or "").strip()
    if gid in LOCKED_GROUP_IDS:
        raise HTTPException(status_code=422, detail="内置/默认分组不可删除")
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        hit = next((g for g in groups if g["id"] == gid), None)
        if hit is None:
            raise HTTPException(status_code=404, detail="分组不存在：%s" % (gid,))
        target = WATCH_GROUP_DEFAULT[hit["kind"]]
        groups = [g for g in groups if g["id"] != gid]
        gmap_after = {g["id"]: g for g in groups}
        items = _store._items_of(doc)
        moved = 0
        for item in items:
            cur_gs = item_groups(item)
            if gid in cur_gs:
                rem = [g for g in cur_gs if g != gid]
                if hit["kind"] == "stock":
                    has_wl = (target in rem) or any(group_category(g, gmap_after, "stock") == "custom" for g in rem)
                    if not has_wl:
                        rem.append(target)
                elif not rem:
                    rem = [target]
                sync_item_groups(item, rem, primary=target if item.get("group") == gid else None)
                moved += 1
        _store._save(ctx, doc, items, groups)
    return {"ok": True, "moved": moved, "target": target}


def build_group_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    seq = [str(i).strip() for i in (_store._body_dict(body).get("ids") or []) if str(i).strip()]
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        rank = {gid: i for i, gid in enumerate(seq)}
        n = len(seq)
        for grp in groups:
            grp["order"] = rank.get(grp["id"], n + int(grp.get("order") or 0))
        _store._save(ctx, doc, _store._items_of(doc), groups)
    return {"ok": True, "groups": groups}
