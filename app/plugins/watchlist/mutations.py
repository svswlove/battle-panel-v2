# -*- coding: utf-8 -*-
"""watchlist 兼容层读写查询：groups / state / add / remove / move / reorder / group*。"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module
from app.shared.values import now_str

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")

WATCH_GROUP_DEFAULT = _store.WATCH_GROUP_DEFAULT
MMDD_KEEP = 3
MMDD_CUTOFF_HOUR = 10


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


def _mmdd_target(ctx: Any, groups: Sequence[Dict[str, Any]],
                 now: Optional[datetime] = None, owner: Any = None) -> Tuple[str, bool]:
    now = now or _now_dt(owner, ctx=ctx)
    mmdd = now.strftime("%m%d")
    is_td = True
    try:
        is_td = bool(ctx.trade_clock.is_trading_day(now.date()))
    except Exception:  # noqa: BLE001
        is_td = True
    existing = _mmdd_sorted(groups, ref=now, owner=owner)
    if is_td and now.hour >= MMDD_CUTOFF_HOUR:
        hit = next((g for g in existing if str(g.get("name")) == mmdd), None)
        return (str(hit["id"]), False) if hit else ("sel_" + mmdd, True)
    if existing:
        return str(existing[0]["id"]), False
    return "sel_" + mmdd, True


def _prune_mmdd(groups: List[Dict[str, Any]], items: List[Dict[str, Any]],
                ref: Optional[datetime] = None, owner: Any = None) -> List[str]:
    drop = _mmdd_sorted(groups, ref=ref, owner=owner)[MMDD_KEEP:]
    if not drop:
        return []
    drop_ids = {str(g.get("id")) for g in drop}
    for g in drop:
        groups.remove(g)
    items[:] = [it for it in items if str(it.get("group")) not in drop_ids]
    return [str(g.get("name")) for g in drop]


def build_groups(ctx: Any) -> Dict[str, Any]:
    return {"ok": True, "groups": _store._groups_of(_store._read_doc_lenient(ctx))}


def build_state(ctx: Any, kind: str = "stock", code: str = "") -> Dict[str, Any]:
    k = "sector" if str(kind or "").strip().lower() == "sector" else "stock"
    raw = str(code or "").strip()
    norm = raw.upper() if k == "sector" else (_store._to_ts_code(raw, ctx=ctx) or raw)
    watched = False
    if norm:
        doc = _store._read_doc_lenient(ctx)
        norm_up = norm.upper()
        for item in _store._items_of(doc):
            if item["kind"] == k and (item["code"] == norm or item["code"].upper() == norm_up):
                watched = True
                break
    return {"ok": True, "kind": k, "code": norm, "watched": watched,
            "ts": _store._sim_now_str(ctx) if _store._is_sim_replay(ctx) else now_str()}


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
            hit["group"] = gid
            action = "exists"
        else:
            nxt = min([x.get("order", 0) for x in items], default=0) - 1
            items.append({"kind": kind, "code": code, "name": name or code,
                          "added_at": _store._sim_now_str(ctx) if _store._is_sim_replay(ctx) else now_str(),
                          "order": nxt, "group": gid})
            action = "added"
        _store._save(ctx, doc, items, groups)
        total = len(items)
    return {"ok": True, "action": action, "kind": kind, "code": code,
            "group": gid, "total": total,
            "group_name": str((gmap.get(gid) or {}).get("name") or ""),
            "created_group": created_group, "pruned": pruned}


def build_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    raw_code = str(_store._body_dict(body).get("code") or "").strip()
    if not raw_code:
        raise HTTPException(status_code=422, detail="code 不能为空")
    g = _store._resolve_global_index(raw_code, ctx=ctx)
    g_code = str(g["code"]) if g is not None and g.get("code") else ""
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        items = _store._items_of(doc)
        kept = [
            x for x in items
            if not (_code_matches(x["code"], raw_code)
                    or (g_code and _code_matches(x["code"], g_code)))
        ]
        removed = len(items) - len(kept)
        _store._save(ctx, doc, kept, _store._groups_of(doc))
        total = len(kept)
    return {"ok": True, "removed": removed, "total": total}


def build_move(ctx: Any, body: Any) -> Dict[str, Any]:
    payload = _store._body_dict(body)
    raw_code = str(payload.get("code") or "").strip()
    gid = str(payload.get("group") or "").strip()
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
        old = hit["group"]
        hit["group"] = gid
        same = [x.get("order", 0) for x in items if x.get("group") == gid and x is not hit]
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
        items = _store._items_of(doc)
        rank = {c: i for i, c in enumerate(seq)}
        n = len(seq)
        for item in items:
            if want_group and item.get("group") != want_group:
                continue
            item["order"] = rank.get(item["code"], n + int(item.get("order") or 0))
        _store._save(ctx, doc, items, _store._groups_of(doc))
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
    if gid in WATCH_GROUP_DEFAULT.values():
        raise HTTPException(status_code=422, detail="默认分组不可改名")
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
    if gid in WATCH_GROUP_DEFAULT.values():
        raise HTTPException(status_code=422, detail="默认分组不可删除")
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        groups = _store._groups_of(doc)
        hit = next((g for g in groups if g["id"] == gid), None)
        if hit is None:
            raise HTTPException(status_code=404, detail="分组不存在：%s" % (gid,))
        target = WATCH_GROUP_DEFAULT[hit["kind"]]
        groups = [g for g in groups if g["id"] != gid]
        items = _store._items_of(doc)
        moved = 0
        for item in items:
            if item.get("group") == gid:
                item["group"] = target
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
