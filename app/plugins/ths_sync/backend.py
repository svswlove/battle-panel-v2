# -*- coding: utf-8 -*-
"""ths_sync 独立插件后端路由：浏览器扫码登录、极简同步配置、三方双向同步与防误删确认。"""
from __future__ import annotations

import contextlib, json, uuid
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query

from app.core.contract import get_hook
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import now_str
from app.shared.watchlist_groups import item_groups as _wl_item_groups, item_in_group as _wl_item_in_group, sync_item_groups as _wl_sync_item_groups

_engine = load_sibling_module(__file__, __package__ or "", "ths_sync", "sync_engine")
_store = load_sibling_module(__file__, __package__ or "", "ths_sync", "state_store")

_SENTINEL = "__OPS_RUNNER_JSON__:"
_HOLDINGS_GID = "stock_holdings"
_DEFAULT_STOCK_GID = "stock_default"


def _parse_runner(res: Dict[str, Any], action: str) -> Dict[str, Any]:
    stdout = str(res.get("stdout") or "")
    for line in reversed(stdout.splitlines()):
        if _SENTINEL in line:
            try:
                env = json.loads(line.split(_SENTINEL, 1)[1].strip())
            except ValueError as exc:
                raise HTTPException(status_code=502, detail=f"{action}返回格式异常：{exc}") from exc
            if not isinstance(env, dict):
                raise HTTPException(status_code=502, detail=f"{action}返回非对象")
            if not env.get("ok"):
                raise HTTPException(status_code=400, detail=str(env.get("detail") or f"{action}失败"))
            result = env.get("result")
            return result if isinstance(result, dict) else {"ok": True, "result": result}
    err = str(res.get("stderr") or "").strip().splitlines()[-1:] or [f"{action}未返回结果"]
    raise HTTPException(status_code=502, detail=err[0])


def _run_ths(ctx: Any, subcmd: str, extra_args: List[str] | None = None, payload: Dict[str, Any] | None = None, *, timeout_s: float = 25.0) -> Dict[str, Any]:
    args: List[str] = ["ths", subcmd, *(extra_args or ())]
    if payload is not None:
        tmp = ctx.data_write_text(f"_req_{uuid.uuid4().hex}.json", json.dumps(payload, ensure_ascii=False))
        args.append(str(tmp))
    try:
        res = ctx.run_subprocess("ops_runner", args, timeout_s=timeout_s)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if res.get("timed_out"):
        raise HTTPException(status_code=504, detail=f"同花顺操作超时（{int(timeout_s)}s），请重试")
    out = _parse_runner(res, f"同花顺 {subcmd}")
    if out.get("ok") is False:
        code = 401 if out.get("auth_expired") else 400
        raise HTTPException(status_code=code, detail=str(out.get("detail") or f"{subcmd}失败"))
    return out


def _stock_name_lookup(ctx: Any) -> Dict[str, str]:
    with contextlib.suppress(Exception):
        raw = ctx.json_read("stock_names")
        if isinstance(raw, dict):
            return {str(k).upper(): str(v) for k, v in raw.items() if v}
    return {}


def _panel_groups_and_items(doc: Dict[str, Any]) -> tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    groups = [g for g in (doc.get("groups") or []) if isinstance(g, dict) and g.get("id")]
    gmap = {str(g["id"]): g for g in groups}
    items = [x for x in (doc.get("items") or []) if isinstance(x, dict)]
    return groups, gmap, items


def _codes_in_group(items: List[Dict[str, Any]], gid: str, gmap: Dict[str, Dict[str, Any]]) -> List[str]:
    rows = [x for x in items if str(x.get("kind") or "stock") != "sector" and _wl_item_in_group(x, gid, gmap)]
    rows.sort(key=lambda x: (x.get("order") if isinstance(x.get("order"), (int, float)) else 0, str(x.get("code") or "")))
    return [str(x.get("code") or "").strip().upper() for x in rows if str(x.get("code") or "").strip()]


def _apply_panel_diff(
    doc: Dict[str, Any], gid: str, gmap: Dict[str, Dict[str, Any]],
    to_add: List[str], to_remove: List[str], names: Dict[str, str],
) -> bool:
    if not to_add and not to_remove:
        return False
    items: List[Dict[str, Any]] = [x for x in (doc.get("items") or []) if isinstance(x, dict)]
    by_code = {str(x.get("code") or "").upper(): x for x in items if str(x.get("kind") or "stock") != "sector"}
    changed = False
    rm_set = {c.upper() for c in to_remove}

    if rm_set:
        kept: List[Dict[str, Any]] = []
        for x in items:
            code = str(x.get("code") or "").upper()
            if str(x.get("kind") or "stock") != "sector" and code in rm_set and _wl_item_in_group(x, gid, gmap):
                rem = [g for g in _wl_item_groups(x) if g != gid]
                changed = True
                if rem:
                    _wl_sync_item_groups(x, rem)
                    kept.append(x)
                continue
            kept.append(x)
        items = kept
        by_code = {str(x.get("code") or "").upper(): x for x in items if str(x.get("kind") or "stock") != "sector"}

    max_ord = max((int(x.get("order") or 0) for x in items if _wl_item_in_group(x, gid, gmap)), default=-1)
    ts = now_str()
    for code in to_add:
        cu = code.upper()
        if cu in by_code:
            it = by_code[cu]
            cur_gs = _wl_item_groups(it)
            if gid not in cur_gs:
                _wl_sync_item_groups(it, [*cur_gs, gid])
                changed = True
        else:
            max_ord += 1
            nm = names.get(cu) or names.get(cu.split(".")[0]) or cu.split(".")[0]
            new_it: Dict[str, Any] = {"kind": "stock", "code": cu, "name": nm, "added_at": ts, "order": max_ord, "group": gid, "groups": [gid]}
            items.append(new_it)
            by_code[cu] = new_it
            changed = True

    if changed:
        doc["items"] = items
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        meta["updated_at"] = ts
        doc["meta"] = meta
    return changed


def build_status(ctx: Any, probe: bool = False) -> Dict[str, Any]:
    st = _store.load_state(ctx)
    raw = _run_ths(ctx, "status", ["--probe"] if probe else [], timeout_s=15.0)
    doc = ctx.panel_json("watchlist")
    groups, gmap, items = _panel_groups_and_items(doc)
    panel_groups = []
    for g in groups:
        if str(g.get("kind") or "") == "sector":
            continue
        gid = str(g["id"])
        gname = str(g.get("name") or gid)
        gcfg = st["groups"].get(gid) or {}
        panel_groups.append({
            "id": gid, "name": gname,
            "is_holdings": gid == _HOLDINGS_GID,
            "is_mmdd": _engine.is_mmdd_name(gname),
            "count": len(_codes_in_group(items, gid, gmap)),
            "enabled": bool(gcfg.get("enabled", False)),
            "mode": str(gcfg.get("mode") or "two_way"),
            "remote_name": str(gcfg.get("remote_name") or ""),
            "has_pending": gid in (st.get("pending_confirm") or {}),
        })
    latest_mm = _engine.select_latest_mmdd(groups)
    latest_mm_info = (
        {"id": str(latest_mm["id"]), "name": str(latest_mm.get("name") or ""), "count": len(_codes_in_group(items, str(latest_mm["id"]), gmap))}
        if latest_mm is not None else None
    )
    return {
        **raw,
        "config": {
            "auto_sync": st["auto_sync"], "debounce_s": st["debounce_s"], "poll_min": st["poll_min"],
            "groups": st["groups"], "daily_selection": st["daily_selection"], "holdings_pull": st["holdings_pull"],
        },
        "panel_groups": panel_groups,
        "latest_mmdd": latest_mm_info,
        "pending_confirm": st["pending_confirm"],
        "history": st["history"][-10:],
        "last_sync_at": st["last_sync_at"],
    }


def build_save_config(ctx: Any, body: Any) -> Dict[str, Any]:
    p = body if isinstance(body, dict) else {}
    st = _store.load_state(ctx)
    if "auto_sync" in p:
        st["auto_sync"] = bool(p["auto_sync"])
    if "debounce_s" in p:
        st["debounce_s"] = p["debounce_s"]
    if "poll_min" in p:
        st["poll_min"] = p["poll_min"]
    if isinstance(p.get("groups"), dict):
        merged = dict(st["groups"])
        for gid, cfg in p["groups"].items():
            if str(gid) == _HOLDINGS_GID:
                continue
            if isinstance(cfg, dict):
                prev = dict(merged.get(str(gid)) or {"enabled": False, "mode": "two_way", "remote_name": ""})
                if "enabled" in cfg:
                    prev["enabled"] = bool(cfg["enabled"])
                if "mode" in cfg:
                    prev["mode"] = str(cfg["mode"])
                if "remote_name" in cfg:
                    prev["remote_name"] = str(cfg["remote_name"] or "").strip()
                merged[str(gid)] = prev
        st["groups"] = merged
    if isinstance(p.get("daily_selection"), dict):
        ds = dict(st["daily_selection"])
        if "enabled" in p["daily_selection"]:
            ds["enabled"] = bool(p["daily_selection"]["enabled"])
        if "keep_count" in p["daily_selection"]:
            ds["keep_count"] = p["daily_selection"]["keep_count"]
        st["daily_selection"] = ds
    if isinstance(p.get("holdings_pull"), dict):
        hp = dict(st["holdings_pull"])
        if "enabled" in p["holdings_pull"]:
            hp["enabled"] = bool(p["holdings_pull"]["enabled"])
        if "remote_name" in p["holdings_pull"]:
            hp["remote_name"] = str(p["holdings_pull"]["remote_name"] or "持仓").strip() or "持仓"
        st["holdings_pull"] = hp
    saved = _store.save_state(ctx, st)
    return {"ok": True, "config": {k: saved[k] for k in ("auto_sync", "debounce_s", "poll_min", "groups", "daily_selection", "holdings_pull")}}


def build_sync(ctx: Any, body: Any) -> Dict[str, Any]:
    if getattr(ctx, "sim", None) and ctx.sim.is_replay():
        raise HTTPException(status_code=403, detail="时光机回放模式下暂停同花顺云端同步")
    p = body if isinstance(body, dict) else {}
    only_gid = str(p.get("group") or "").strip()
    override_dir = str(p.get("direction") or "").strip().lower()  # "" | "push" | "pull"
    force_delete = bool(p.get("force_delete", False))

    st = _store.load_state(ctx)
    remote_res = _run_ths(ctx, "remote_groups", timeout_s=20.0)
    remote_map = {str(g.get("name") or ""): g for g in (remote_res.get("groups") or []) if isinstance(g, dict)}
    names = _stock_name_lookup(ctx)

    targets: List[tuple[str, str, str]] = []  # (gid, mode, remote_name)
    latest_mmdd_name = ""
    cleanup_keep_count = 0
    with ctx.panel_lock("watchlist"):
        doc = ctx.panel_json("watchlist")
        groups, gmap, items = _panel_groups_and_items(doc)

        if only_gid:
            ginfo = gmap.get(only_gid)
            if not ginfo or str(ginfo.get("kind") or "") == "sector":
                raise HTTPException(status_code=400, detail="请先选择一个个股分组")
            gcfg = st["groups"].get(only_gid) or {}
            gname_only = str(ginfo.get("name") or only_gid)
            if _engine.is_mmdd_name(gname_only) and not override_dir:
                mode = "push_only"
            else:
                mode = "pull_only" if (only_gid == _HOLDINGS_GID or override_dir == "pull") else ("push_only" if override_dir == "push" else str(gcfg.get("mode") or "two_way"))
            rname = str(gcfg.get("remote_name") or gname_only)
            targets.append((only_gid, mode, rname))
        else:
            seen_gids: set[str] = set()
            for gid, gcfg in st["groups"].items():
                if not gcfg.get("enabled") or gid == _HOLDINGS_GID or gid not in gmap:
                    continue
                gname_cur = str(gmap[gid].get("name") or gid)
                if _engine.is_mmdd_name(gname_cur):
                    continue
                rname = str(gcfg.get("remote_name") or gname_cur)
                mode = "push_only" if override_dir == "push" else ("pull_only" if override_dir == "pull" else str(gcfg.get("mode") or "two_way"))
                targets.append((gid, mode, rname))
                seen_gids.add(gid)
            ds = st.get("daily_selection") or {}
            if ds.get("enabled") and override_dir != "pull":
                latest_mm = _engine.select_latest_mmdd(groups)
                if latest_mm is not None:
                    mm_gid = str(latest_mm["id"])
                    mm_name = str(latest_mm.get("name") or "")
                    if mm_gid not in seen_gids and _codes_in_group(items, mm_gid, gmap):
                        targets.append((mm_gid, "push_only", mm_name))
                        latest_mmdd_name = mm_name
                        cleanup_keep_count = int(ds.get("keep_count") or 0)
            hp = st.get("holdings_pull") or {}
            if hp.get("enabled") and _HOLDINGS_GID in gmap and override_dir != "push":
                targets.append((_HOLDINGS_GID, "pull_only", str(hp.get("remote_name") or "持仓")))

        if not targets:
            return {"ok": True, "synced": 0, "panel_changed": False, "details": [], "tip": "尚未勾选需要同步的分组，请在设置中勾选后再同步"}

        panel_dirty = False
        remote_updates: List[Dict[str, Any]] = []
        details: List[Dict[str, Any]] = []
        new_bases: Dict[str, List[str]] = {}

        for gid, mode, rname in targets:
            panel_codes = _codes_in_group(items, gid, gmap)
            rg = remote_map.get(rname)
            remote_codes = list(rg.get("codes") or []) if rg is not None else None
            base_codes = st["bases"].get(gid)
            rec = _engine.reconcile_group(base_codes, panel_codes, remote_codes, mode=mode, force_delete=force_delete)

            if rec.needs_confirm:
                st["pending_confirm"][gid] = {
                    "gid": gid, "group_name": str(gmap[gid].get("name") or gid), "remote_name": rname,
                    "mode": mode, "removals": rec.pending_removals,
                    "removal_names": [names.get(c, c.split(".")[0]) for c in rec.pending_removals],
                    "reason": rec.reason, "at": datetime.now().strftime("%H:%M:%S"),
                }
                details.append({"gid": gid, "name": str(gmap[gid].get("name") or gid), "status": "needs_confirm", "pending_removals": rec.pending_removals, "reason": rec.reason})
                continue

            st["pending_confirm"].pop(gid, None)
            if rec.panel_changed:
                if _apply_panel_diff(doc, gid, gmap, rec.panel_add, rec.panel_remove, names):
                    panel_dirty = True
                    items = [x for x in (doc.get("items") or []) if isinstance(x, dict)]
            if rec.remote_changed:
                remote_updates.append({"gid": gid, "name": rname, "codes": rec.final_codes})
            new_bases[gid] = rec.final_codes
            if rec.panel_add or rec.panel_remove or rec.remote_add or rec.remote_remove:
                _store.append_history(st, {
                    "group": str(gmap[gid].get("name") or gid), "mode": mode,
                    "p_add": len(rec.panel_add), "p_del": len(rec.panel_remove),
                    "r_add": len(rec.remote_add), "r_del": len(rec.remote_remove),
                })
            details.append({
                "gid": gid, "name": str(gmap[gid].get("name") or gid), "remote_name": rname, "status": "ok",
                "panel_add": rec.panel_add, "panel_remove": rec.panel_remove,
                "remote_add": rec.remote_add, "remote_remove": rec.remote_remove, "reason": rec.reason,
            })

        if remote_updates:
            _run_ths(ctx, "apply_remote", payload={"updates": [{"name": u["name"], "codes": u["codes"]} for u in remote_updates]}, timeout_s=30.0)
        deleted_mmdd: List[str] = []
        if latest_mmdd_name and cleanup_keep_count > 0:
            remote_custom_names = [str(g.get("name") or "") for g in (remote_res.get("groups") or []) if isinstance(g, dict) and not g.get("is_dynamic")]
            expired = _engine.find_expired_mmdd(remote_custom_names, latest_mmdd_name, cleanup_keep_count)
            if expired:
                del_res = _run_ths(ctx, "delete_mmdd", payload={"names": expired}, timeout_s=25.0)
                deleted_mmdd = list(del_res.get("deleted") or [])
                if deleted_mmdd:
                    _store.append_history(st, {"group": f"清理过期选股({','.join(deleted_mmdd)})", "mode": "cleanup", "p_add": 0, "p_del": 0, "r_add": 0, "r_del": len(deleted_mmdd)})
        if panel_dirty:
            ctx.panel_write("watchlist", doc)
            if callable(inv := get_hook("watchlist.invalidate")):
                with contextlib.suppress(Exception):
                    inv()

    for gid, codes in new_bases.items():
        st["bases"][gid] = codes
    st["last_sync_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _store.save_state(ctx, st)

    return {
        "ok": True,
        "synced": len(details),
        "panel_changed": panel_dirty,
        "remote_updated": len(remote_updates),
        "deleted_mmdd": deleted_mmdd,
        "pending_confirm": st["pending_confirm"],
        "last_sync_at": st["last_sync_at"],
        "details": details,
        "remote_groups": [{"id": g["id"], "name": g["name"], "count": len(g["codes"]), "is_dynamic": g["is_dynamic"]} for g in (remote_res.get("groups") or [])],
    }


def build_confirm(ctx: Any, body: Any) -> Dict[str, Any]:
    p = body if isinstance(body, dict) else {}
    gid = str(p.get("group") or "").strip()
    action = str(p.get("action") or "").strip().lower()
    if not gid or action not in ("accept_delete", "keep_panel"):
        raise HTTPException(status_code=400, detail="参数需要 group 与 action（accept_delete / keep_panel）")
    st = _store.load_state(ctx)
    st["pending_confirm"].pop(gid, None)
    _store.save_state(ctx, st)
    if action == "accept_delete":
        return build_sync(ctx, {"group": gid, "force_delete": True})
    return build_sync(ctx, {"group": gid, "direction": "push"})


def build_local_push(ctx: Any, body: Any) -> Dict[str, Any]:
    p = body if isinstance(body, dict) else {}
    gid = str(p.get("group") or "").strip()
    doc = ctx.panel_json("watchlist")
    _, gmap, items = _panel_groups_and_items(doc)
    ginfo = gmap.get(gid)
    if not ginfo or str(ginfo.get("kind") or "") == "sector":
        raise HTTPException(status_code=400, detail="请先选择一个个股分组")
    codes = _codes_in_group(items, gid, gmap)
    if not codes:
        raise HTTPException(status_code=400, detail="当前分组还没有股票")
    target = str(p.get("target_name") or ginfo.get("name") or gid).strip()
    strategy = "append" if str(p.get("strategy") or "") == "append" else "replace"
    return _run_ths(ctx, "push_local", payload={"target_name": target, "codes": codes, "strategy": strategy}, timeout_s=20.0)


def _post(ctx: Any, fn: Callable[[Any, Any], Dict[str, Any]]):
    def _ep(body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        return fn(ctx, body)
    return _ep


def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/status")
    def status(probe: bool = Query(default=False)) -> Dict[str, Any]:
        return build_status(ctx, probe=bool(probe))

    router.add_api_route("/auth/browser", _post(ctx, lambda c, b: _run_ths(c, "browser_login", [str(int((b or {}).get("timeout_s") or 180))], timeout_s=195.0)), methods=["POST"])
    router.add_api_route("/auth/login", _post(ctx, lambda c, b: _run_ths(c, "login", payload=(b if isinstance(b, dict) else {}), timeout_s=25.0)), methods=["POST"])
    router.add_api_route("/auth/logout", _post(ctx, lambda c, _b: _run_ths(c, "logout", timeout_s=10.0)), methods=["POST"])
    router.add_api_route("/config", _post(ctx, build_save_config), methods=["POST"])
    router.add_api_route("/sync", _post(ctx, build_sync), methods=["POST"])
    router.add_api_route("/confirm", _post(ctx, build_confirm), methods=["POST"])
    router.add_api_route("/local_push", _post(ctx, build_local_push), methods=["POST"])
    return router
