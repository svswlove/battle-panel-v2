# -*- coding: utf-8 -*-
"""watchlist 读写查询：groups / state / add / remove / move / reorder / group*。"""
from __future__ import annotations

import contextlib
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from fastapi import HTTPException

from app.shared.plugin_kit import load_sibling_module
from app.shared.watchlist_groups import (
    DEFAULT_STOCK_GROUP_ID, HOLDINGS_GROUP_ID, add_group_membership,
    group_category, item_groups, item_in_group, move_group_membership,
    remove_group_membership, sync_item_groups,
)

_store = load_sibling_module(__file__, __package__ or "", "watchlist", "store")
WATCH_GROUP_DEFAULT = _store.WATCH_GROUP_DEFAULT
LOCKED_GROUP_IDS = frozenset({*WATCH_GROUP_DEFAULT.values(), _store.WATCH_GROUP_HOLDINGS_ID})
MMDD_KEEP, MMDD_CUTOFF_HOUR = 3, 9

def _req(cond: Any, detail: str, status: int = 422) -> None:
    if not cond:
        raise HTTPException(status_code=status, detail=detail)

def _now_dt(owner: Any = None, ctx: Any = None) -> datetime:
    if _store._is_sim_replay(ctx):
        return _store._sim_now(ctx)
    fn = getattr(owner, "_now_dt", None) if owner is not None else None
    return fn() if callable(fn) else datetime.now()

@contextlib.contextmanager
def _edit_doc(ctx: Any) -> Iterator[Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]]:
    with _store._WATCH_LOCK:
        doc = _store._read_doc_for_write(ctx)
        yield doc, _store._groups_of(doc), _store._items_of(doc)

def _code_matches(item_code: str, raw_code: str) -> bool:
    ic, rc = str(item_code or "").strip().upper(), str(raw_code or "").strip().upper()
    if not ic or not rc:
        return False
    if "." in rc:
        return ic == rc or ("." not in ic and ic == rc.split(".", 1)[0])
    return ic == rc or ic.split(".", 1)[0] == rc

def _find_item(items: Sequence[Dict[str, Any]], raw_code: str) -> Optional[Dict[str, Any]]:
    rc = str(raw_code or "").strip().upper()
    return (next((x for x in items if str(x.get("code") or "").strip().upper() == rc), None)
            or next((x for x in items if _code_matches(str(x.get("code") or ""), rc)), None))

def _is_mmdd(g: Dict[str, Any]) -> bool:
    nm = str(g.get("name") or "").strip()
    return g.get("kind") == "stock" and len(nm) == 4 and nm.isdigit()

def _mmdd_sorted(groups: Sequence[Dict[str, Any]], ref: Optional[datetime] = None, owner: Any = None) -> List[Dict[str, Any]]:
    cur = ref or _now_dt(owner)
    def _key(g: Dict[str, Any]) -> Tuple[int, str]:
        nm = str(g.get("name") or "")
        diff = (int(nm[:2]) if len(nm) >= 2 and nm[:2].isdigit() else cur.month) - cur.month
        return (cur.year - 1 if diff > 6 else (cur.year + 1 if diff < -6 else cur.year), nm)
    return sorted([g for g in groups if _is_mmdd(g)], key=_key, reverse=True)

def _tc_call(tc: Any, name: str, *args: Any) -> Any:
    if callable(fn := getattr(tc, name, None)):
        with contextlib.suppress(Exception):
            return fn(*args)
    return None

def _resolve_selection_mmdd(ctx: Any, now: datetime) -> str:
    tc = getattr(ctx, "trade_clock", None)
    val = str(_tc_call(tc, "selection_mmdd", now) or "").strip()
    if len(val) == 4 and val.isdigit():
        return val
    d = now.date()
    td = _tc_call(tc, "is_trading_day", d)
    is_td = True if td is None else bool(td)
    if is_td and now.hour >= MMDD_CUTOFF_HOUR:
        return now.strftime("%m%d")
    dt = _tc_call(tc, "prev_trading_date" if is_td else "latest_trading_date", d)
    if hasattr(dt, "strftime"):
        return dt.strftime("%m%d")
    cur = d - timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur.strftime("%m%d")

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
        if gs := [g for g in item_groups(it) if g not in drop_ids]:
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
    mmdd_name = _resolve_selection_mmdd(ctx, _now_dt(owner, ctx=ctx))
    mmdd_hit = next((g for g in groups if _is_mmdd(g) and str(g.get("name")) == mmdd_name), None)
    mmdd_gid = str(mmdd_hit["id"]) if mmdd_hit else ("sel_" + mmdd_name)
    watched, matched = False, []
    if norm:
        norm_up = norm.upper()
        for it in _store._items_of(doc):
            if it["kind"] == k and (it["code"] == norm or it["code"].upper() == norm_up):
                watched, matched = True, item_groups(it, valid_gids=list(gmap))
                break
    is_stk = k == "stock"
    return {
        "ok": True, "kind": k, "code": norm, "watched": watched, "groups": matched,
        "in_holdings": is_stk and (HOLDINGS_GROUP_ID in matched),
        "in_watchlist": is_stk and (DEFAULT_STOCK_GROUP_ID in matched
                                    or any(group_category(g, gmap, "stock") == "custom" for g in matched)),
        "in_mmdd": is_stk and (mmdd_gid in matched),
        "mmdd_group": mmdd_gid, "mmdd_name": mmdd_name, "ts": _store._sim_now_str(ctx),
    }

def build_add(ctx: Any, body: Any, owner: Any = None) -> Dict[str, Any]:
    p = _store._body_dict(body)
    kind = p.get("kind") if p.get("kind") in ("stock", "sector") else "stock"
    code = _store._to_ts_code(p.get("code"), ctx=ctx) if kind == "stock" else str(p.get("code") or "").strip().upper()
    _req(code, f"非法 ts_code：{p.get('code')}" if kind == "stock" else "板块代码不能为空")
    name = _store._name_or_lookup(ctx, code, p.get("name"))
    auto = bool(p.get("autoMmdd")) and kind == "stock"
    want_group = "" if auto else str(p.get("group") or "").strip()
    with _edit_doc(ctx) as (doc, groups, items):
        gmap = {g["id"]: g for g in groups}
        if want_group:
            _req(want_group in gmap, f"未知分组：{want_group}")
            _req(gmap[want_group]["kind"] == kind,
                 f"分组类型不匹配：{want_group} 是 {gmap[want_group]['kind']} 组，不能放 {kind}")
        created_group, pruned = "", []
        if auto:
            now = _now_dt(owner, ctx=ctx)
            mmdd = _resolve_selection_mmdd(ctx, now)
            hit_g = next((g for g in _mmdd_sorted(groups, ref=now, owner=owner) if str(g.get("name")) == mmdd), None)
            gid = str(hit_g["id"]) if hit_g else ("sel_" + mmdd)
            if not hit_g and gid not in gmap:
                same = [g.get("order", 0) for g in groups if g.get("kind") == "stock"]
                grp = {"id": gid, "name": mmdd, "kind": "stock", "order": (max(same) + 1) if same else 0}
                groups.append(grp)
                gmap[gid] = grp
                created_group, pruned = mmdd, _prune_mmdd(groups, items, ref=now, owner=owner)
        else:
            gid = want_group or WATCH_GROUP_DEFAULT[kind]
        if hit := next((x for x in items if x["code"] == code), None):
            if name:
                hit["name"] = name
            nxt_gs, _, _ = add_group_membership(item_groups(hit, valid_gids=list(gmap)), gid, gmap, kind=kind)
            sync_item_groups(hit, nxt_gs, primary=gid if gid in nxt_gs else None)
            action = "exists"
        else:
            nxt = min((x.get("order", 0) for x in items), default=0) - 1
            items.append({"kind": kind, "code": code, "name": name or code,
                          "added_at": _store._sim_now_str(ctx), "order": nxt, "group": gid, "groups": [gid]})
            action = "added"
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "action": action, "kind": kind, "code": code, "group": gid, "total": len(items),
                "group_name": str((gmap.get(gid) or {}).get("name") or ""), "created_group": created_group, "pruned": pruned}

def build_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    p = _store._body_dict(body)
    raw_code, target_group = str(p.get("code") or "").strip(), str(p.get("group") or "").strip()
    _req(raw_code, "code 不能为空")
    g = _store._resolve_global_index(raw_code, ctx=ctx)
    g_code = str(g["code"]) if g and g.get("code") else ""
    with _edit_doc(ctx) as (doc, groups, items):
        gmap = {grp["id"]: grp for grp in groups}
        kept, removed = [], 0
        for x in items:
            if not (_code_matches(x["code"], raw_code) or (g_code and _code_matches(x["code"], g_code))):
                kept.append(x)
            elif not target_group:
                removed += 1
            else:
                cur_gs = item_groups(x, valid_gids=list(gmap))
                nxt_gs = remove_group_membership(cur_gs, target_group, gmap, kind=str(x.get("kind") or "stock"))
                removed += int(nxt_gs != cur_gs)
                if nxt_gs:
                    sync_item_groups(x, nxt_gs)
                    kept.append(x)
        _store._save(ctx, doc, kept, groups)
        return {"ok": True, "removed": removed, "total": len(kept)}

def build_move(ctx: Any, body: Any) -> Dict[str, Any]:
    p = _store._body_dict(body)
    raw_code, gid, from_gid = (str(p.get(k) or "").strip() for k in ("code", "group", "from_group"))
    _req(raw_code and gid, "code 与 group 均不能为空")
    with _edit_doc(ctx) as (doc, groups, items):
        gmap = {g["id"]: g for g in groups}
        _req(gid in gmap, f"未知分组：{gid}")
        hit = _find_item(items, raw_code)
        if hit is None and (g := _store._resolve_global_index(raw_code, ctx=ctx)) and g.get("code"):
            hit = _find_item(items, str(g["code"]))
        _req(hit is not None, f"自选池无此条目：{raw_code}", status=404)
        _req(gmap[gid]["kind"] == hit["kind"], f"跨类型不可拖动：{hit['kind']} 条目不能移入 {gmap[gid]['kind']} 组")
        old = from_gid or hit["group"]
        nxt_gs = move_group_membership(item_groups(hit, valid_gids=list(gmap)), gid, gmap, kind=str(hit["kind"]), from_gid=from_gid)
        sync_item_groups(hit, nxt_gs, primary=gid)
        same = [x.get("order", 0) for x in items if item_in_group(x, gid, gmap) and x is not hit]
        hit["order"] = (max(same) + 1) if same else 0
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "code": hit["code"], "from": old, "group": gid}

def build_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    p = _store._body_dict(body)
    seq = [str(c).strip() for c in (p.get("codes") or []) if str(c).strip()]
    want_group, rank, n = str(p.get("group") or "").strip(), {c: i for i, c in enumerate(seq)}, len(seq)
    with _edit_doc(ctx) as (doc, groups, items):
        gmap = {g["id"]: g for g in groups}
        for item in items:
            if not want_group or item_in_group(item, want_group, gmap):
                item["order"] = rank.get(item["code"], n + int(item.get("order") or 0))
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "total": len(items)}

def build_group_add(ctx: Any, body: Any) -> Dict[str, Any]:
    p = _store._body_dict(body)
    kind = p.get("kind") if p.get("kind") in ("stock", "sector") else ""
    name, want_id = str(p.get("name") or "").strip(), str(p.get("id") or "").strip()
    _req(kind, "kind 必须为 stock 或 sector")
    _req(name, "分组名不能为空")
    with _edit_doc(ctx) as (doc, groups, items):
        hit = (next((g for g in groups if g["kind"] == kind and g["name"] == name), None)
               or (next((g for g in groups if str(g.get("id")) == want_id), None) if want_id else None))
        if hit is not None:
            return {"ok": True, "action": "exists", "group": hit}
        same = [g.get("order", 0) for g in groups if g["kind"] == kind]
        grp = {"id": want_id or uuid.uuid4().hex[:8], "name": name, "kind": kind, "order": (max(same) + 1) if same else 0}
        groups.append(grp)
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "action": "added", "group": grp}

def build_group_rename(ctx: Any, body: Any) -> Dict[str, Any]:
    p = _store._body_dict(body)
    gid, name = str(p.get("id") or "").strip(), str(p.get("name") or "").strip()
    _req(name, "分组名不能为空")
    _req(gid not in LOCKED_GROUP_IDS, "内置/默认分组不可改名")
    with _edit_doc(ctx) as (doc, groups, items):
        hit = next((g for g in groups if g["id"] == gid), None)
        _req(hit is not None, f"分组不存在：{gid}", status=404)
        hit["name"] = name
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "group": hit}

def build_group_remove(ctx: Any, body: Any) -> Dict[str, Any]:
    gid = str(_store._body_dict(body).get("id") or "").strip()
    _req(gid not in LOCKED_GROUP_IDS, "内置/默认分组不可删除")
    with _edit_doc(ctx) as (doc, groups, items):
        hit = next((g for g in groups if g["id"] == gid), None)
        _req(hit is not None, f"分组不存在：{gid}", status=404)
        target = WATCH_GROUP_DEFAULT[hit["kind"]]
        groups = [g for g in groups if g["id"] != gid]
        gmap_after, moved = {g["id"]: g for g in groups}, 0
        for item in items:
            if gid in (cur_gs := item_groups(item)):
                rem = [g for g in cur_gs if g != gid]
                if hit["kind"] == "stock":
                    if target not in rem and not any(group_category(g, gmap_after, "stock") == "custom" for g in rem):
                        rem.append(target)
                elif not rem:
                    rem = [target]
                sync_item_groups(item, rem, primary=target if item.get("group") == gid else None)
                moved += 1
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "moved": moved, "target": target}

def build_group_reorder(ctx: Any, body: Any) -> Dict[str, Any]:
    seq = [str(i).strip() for i in (_store._body_dict(body).get("ids") or []) if str(i).strip()]
    rank, n = {gid: i for i, gid in enumerate(seq)}, len(seq)
    with _edit_doc(ctx) as (doc, groups, items):
        for grp in groups:
            grp["order"] = rank.get(grp["id"], n + int(grp.get("order") or 0))
        _store._save(ctx, doc, items, groups)
        return {"ok": True, "groups": groups}
