# -*- coding: utf-8 -*-
"""alert 插件后端 · 预警页（只提醒不下单，读写各一条主通道 + 决策点只读 + 唤醒开关）。"""
from __future__ import annotations

from datetime import datetime
import math
import os
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from fastapi import APIRouter, Body, Query

from app.core import paths as _paths
from app.shared.live_overlay import build_quote_index, lookup_quote
from app.shared.plugin_kit import load_sibling_module
from app.shared.values import is_finite as _is_finite
from app.shared.watchlist_groups import item_in_group as _wl_item_in_group

AS = load_sibling_module(__file__, __package__ or "", "alert", "schema")
AA = load_sibling_module(__file__, __package__ or "", "alert", "builder")
STORE = load_sibling_module(__file__, __package__ or "", "alert", "store")
WAKE_SW = load_sibling_module(__file__, __package__ or "", "alert", "wake_switch")
DU = load_sibling_module(__file__, __package__ or "", "alert", "decisions")
VIEWS = load_sibling_module(__file__, __package__ or "", "alert", "views")

PANEL_DIR = str(_paths.PANEL_DIR)
_DEFAULT_PERSISTENT = PERSISTENT = os.path.join(PANEL_DIR, "alert_plan_persistent.json")
_DEFAULT_QUOTES = QUOTES = os.path.join(PANEL_DIR, "watchlist_quotes.json")
FOCUS = os.path.join(PANEL_DIR, "focus_levels.json")
_DEFAULT_INTRADAY = INTRADAY = os.path.join(PANEL_DIR, "intraday.json")
_DEFAULT_ALERT_TODO = ALERT_TODO = os.path.join(PANEL_DIR, "alert_todo.json")
_DEFAULT_WATCHLIST = WATCHLIST = os.path.join(PANEL_DIR, "watchlist.json")

_FOCUS_CACHE: Dict[str, Any] = {"ts": 0.0, "map": {}}
_LOCK = threading.Lock()
DYNAMIC_REQUIRED, FORM_TYPE_ORDER = VIEWS.DYNAMIC_REQUIRED, VIEWS.FORM_TYPE_ORDER
_level_for, _plan_name, _delivery_view = VIEWS._level_for, VIEWS._plan_name, VIEWS._delivery_view
_review_one, _group_plans, _build_args, _is_replay_ctx = VIEWS._review_one, VIEWS._group_plans, VIEWS._build_args, STORE._is_replay_ctx

def _read_json(path: str) -> dict: return AS.read_json_dict(path) or {}
def _err(msg: str) -> Dict[str, Any]: return {"ok": False, "error": msg}
def _t0_code(p: Dict[str, Any]) -> str:
    terms = (p.get("condition") or {}).get("terms") or []
    return str((terms[0] or {}).get("code") or "").strip() if terms and isinstance(terms[0], dict) else ""

def _allow_live_hub(ctx: Any, *, path_overridden: bool) -> bool:
    try: qf = getattr(ctx, "quotes", None) if ctx is not None else None
    except Exception: return False  # noqa: BLE001
    return bool(qf is not None and (callable(getattr(qf, "live_quotes_map", None)) or callable(getattr(qf, "live_indices", None)))
                and not (path_overridden and getattr(qf, "__name__", "") == "app.core.quotes"))

def _date8_of(value: Any) -> Optional[str]:
    if len(digits := "".join(ch for ch in str(value or "").strip()[:10] if ch.isdigit())) != 8: return None
    try: datetime.strptime(digits, "%Y%m%d"); return digits
    except ValueError: return None

def _expected_date8(ctx: Any) -> str:
    if not callable(exp_fn := getattr(getattr(ctx, "trade_clock", None), "expected_data_date8", None) if ctx is not None else None): return ""
    try: return str(exp_fn() or "")
    except Exception: return ""  # noqa: BLE001

def _panel_date_fresh(ctx: Any, asof_val: Any) -> bool:
    if not asof_val: return True
    tc = getattr(ctx, "trade_clock", None) if ctx is not None else None
    phase_fn, exp_fn = getattr(tc, "market_phase", None), getattr(tc, "expected_data_date8", None)
    if not (callable(phase_fn) and callable(exp_fn)): return True
    if not (asof8 := _date8_of(asof_val)): return False
    try:
        if str(phase_fn()) in ("intraday", "post_close"):
            today8 = str((st_fn() or {}).get("today") or "") if callable(st_fn := getattr(tc, "status", None)) else ""
            return asof8 >= (today8 or datetime.now().strftime("%Y%m%d"))
        return bool(exp8 := str(exp_fn() or "")) and asof8 >= exp8
    except Exception: return True  # noqa: BLE001

def _read_panel(ctx: Any, name: str, path: str, default_path: str) -> Dict[str, Any]:
    if path == default_path:
        if callable(getter := getattr(ctx, "panel_json", None) if ctx is not None else None):
            try:
                if isinstance(doc := getter(name), dict): return doc
            except Exception: pass  # noqa: BLE001
        if _is_replay_ctx(ctx): return {}
    return _read_json(path)

def _read_quotes_panel(ctx: Any = None) -> Dict[str, Any]: return _read_panel(ctx, "watchlist_quotes", QUOTES, _DEFAULT_QUOTES)
def _read_intraday_panel(ctx: Any = None) -> Dict[str, Any]: return _read_panel(ctx, "intraday", INTRADAY, _DEFAULT_INTRADAY)
def _read_watchlist_panel(ctx: Any = None) -> Dict[str, Any]: return _read_panel(ctx, "watchlist", WATCHLIST, _DEFAULT_WATCHLIST)
def _read_todo_panel(ctx: Any = None) -> Dict[str, Any]: return _read_panel(ctx, "alert_todo", ALERT_TODO, _DEFAULT_ALERT_TODO)

def _canon_stock_code(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if not s or "." in s: return s
    if len(s) == 6 and s.isdigit():
        sfx = ".BJ" if (s.startswith("92") or s[0] in ("4", "8")) else (".SH" if s[0] in ("6", "5", "9") else ".SZ")
        return s + sfx
    return s
def _plan_stock_codes(plans: Sequence[Dict[str, Any]]) -> List[str]:
    return list(dict.fromkeys(c for p in (plans or ()) if isinstance(p, dict) and (c := _t0_code(p))))

def _call_live_hub(ctx: Any, fn: Any, *args: Any, **kwargs: Any) -> Dict[str, Any]:
    res: Any = {}
    try: res = fn(*args, wait_s=1.0, **kwargs) or {}
    except TypeError:
        try: res = fn(*args, **kwargs) or {}
        except Exception: res = {}  # noqa: BLE001
    except Exception: res = {}  # noqa: BLE001
    if not res and (exp8 := _expected_date8(ctx)):
        try: res = fn(*args, allow_fetch=False, for_date=exp8, **kwargs) or {}
        except Exception: res = {}  # noqa: BLE001
    return res if isinstance(res, dict) else {}

def _resolve_quotes(ctx: Any = None, codes: Optional[Sequence[str]] = None) -> Tuple[Dict[str, Any], str]:
    req_codes = [str(c).strip() for c in (codes or ()) if c and str(c).strip()]
    out, trade_date8 = {}, ""
    if _allow_live_hub(ctx, path_overridden=(QUOTES != _DEFAULT_QUOTES)):
        fn = getattr(ctx.quotes, "live_quotes_map", None)
        if live_map := (_call_live_hub(ctx, fn, req_codes or None, include_etf=True) if callable(fn) else {}):
            q_idx = build_quote_index(live_map)
            for k in (req_codes or list(live_map.keys())):
                rec = lookup_quote(q_idx, k)
                if not isinstance(rec, dict) or not _is_finite(rec.get("price")) or float(rec["price"]) <= 0: continue
                chg = rec.get("change_pct") if _is_finite(rec.get("change_pct")) else rec.get("pct")
                item = {"price": round(float(rec["price"]), 4), "change_pct": round(float(chg), 4) if _is_finite(chg) else None,
                        **{f: float(rec[f]) if _is_finite(rec.get(f)) else None for f in ("pre_close", "open", "high", "low")},
                        "asof": rec.get("asof"), "source": rec.get("source") or "eltdx:live_hub"}
                out[k] = item
                if (ts_k := str(rec.get("code") or "").strip()) and ts_k not in out: out[ts_k] = item
                trade_date8 = trade_date8 or (_date8_of(rec.get("asof")) or "")
    qdoc = _read_quotes_panel(ctx)
    asof_raw = qdoc.get("asof") or (qdoc.get("meta") or {}).get("generated_at") or ""
    if isinstance(qdoc.get("quotes"), dict) and _panel_date_fresh(ctx, qdoc.get("asof")):
        for k, rec in qdoc["quotes"].items():
            if k not in out and isinstance(rec, dict): out[k] = rec
        trade_date8 = trade_date8 or (_date8_of(asof_raw) or "")
    return out, trade_date8 or _expected_date8(ctx) or (str(asof_raw)[:10].replace("-", "") if asof_raw else "")

def _resolve_index_pct(ctx: Any, code: str, idx_cache: Optional[Dict[str, Any]] = None) -> Any:
    if not (target := str(code or "").strip()): return None
    cache = idx_cache if idx_cache is not None else {}
    if _allow_live_hub(ctx, path_overridden=(INTRADAY != _DEFAULT_INTRADAY)):
        if "hub" not in cache:
            fn = getattr(ctx.quotes, "live_indices", None)
            cache["hub"] = build_quote_index(idx_map) if (idx_map := (_call_live_hub(ctx, fn) if callable(fn) else {})) else {}
        if isinstance(rec := lookup_quote(cache["hub"], target), dict):
            val = rec.get("change_pct") if _is_finite(rec.get("change_pct")) else rec.get("pct")
            if _is_finite(val): return float(val)
    if "intraday" not in cache:
        doc = _read_intraday_panel(ctx)
        meta = doc.get("meta") if isinstance(doc.get("meta"), dict) else {}
        cache["intraday"] = doc if _panel_date_fresh(ctx, meta.get("trade_date") or meta.get("generated_at")) else {}
    return next((q.get("change_pct") for q in (cache["intraday"].get("market_quotes") or []) if isinstance(q, dict) and str(q.get("code")) == target), None)

def _focus_map(ctx: Any = None) -> Dict[Any, Any]:
    if _is_replay_ctx(ctx): return {}
    if (now := time.time()) - float(_FOCUS_CACHE["ts"]) < 30 and _FOCUS_CACHE["map"]: return _FOCUS_CACHE["map"]
    m = {(str(it.get("code") or ""), str(lv.get("level_type") or "")): float(lv["price"])
         for it in (_read_json(FOCUS).get("items") or []) if isinstance(it, dict) for lv in (it.get("key_levels") or [])
         if isinstance(lv, dict) and isinstance(lv.get("price"), (int, float)) and lv["price"] > 0}
    _FOCUS_CACHE.update(ts=now, map=m)
    return m

def _badge(p: Dict[str, Any], t0: Dict[str, Any], quotes: Dict[str, Any], focus: Dict[Any, Any],
           *, ctx: Any = None, idx_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return VIEWS._badge(p, t0, quotes, focus, index_pct_fn=lambda c: _resolve_index_pct(ctx, c, idx_cache=idx_cache))

def _describe(p: Dict[str, Any], quotes: Dict[str, Any], focus: Dict[Any, Any] = None,
              *, ctx: Any = None, idx_cache: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return VIEWS._describe(p, quotes, focus, focus_fn=lambda: _focus_map(ctx),
                           index_pct_fn=lambda c: _resolve_index_pct(ctx, c, idx_cache=idx_cache),
                           today=STORE.effective_date(ctx))

def _quotes(ctx: Any = None, codes: Optional[Sequence[str]] = None) -> Dict[str, Any]: return _resolve_quotes(ctx, codes=codes)[0]

def _watchlist_group_index(ctx: Any = None) -> Tuple[List[Dict[str, Any]], Dict[str, set], Dict[str, str]]:
    wdoc = _read_watchlist_panel(ctx)
    raw_groups = [g for g in (wdoc.get("groups") or []) if isinstance(g, dict) and str(g.get("id") or "").strip()]
    raw_items = [x for x in (wdoc.get("items") or []) if isinstance(x, dict) and str(x.get("kind") or "stock") == "stock"]
    if not raw_groups and raw_items:
        raw_groups = [{"id": "stock_default", "name": "自选", "kind": "stock", "order": 0}]
    stock_groups = sorted(
        [g for g in raw_groups if str(g.get("kind") or "stock") == "stock"],
        key=lambda g: (int(g["order"]) if isinstance(g.get("order"), int) else 999, str(g.get("id") or "")),
    )
    gmap = {str(g["id"]).strip(): g for g in raw_groups}
    group_codes: Dict[str, set] = {}
    name_map: Dict[str, str] = {}
    out_groups: List[Dict[str, Any]] = []
    for it in raw_items:
        if (cc := _canon_stock_code(it.get("code"))) and (nm := str(it.get("name") or "").strip()):
            name_map.setdefault(cc, nm)
    for g in stock_groups:
        gid = str(g["id"]).strip()
        gname = str(g.get("name") or gid).strip() or gid
        codes = {_canon_stock_code(it.get("code")) for it in raw_items if _wl_item_in_group(it, gid, gmap)}
        codes.discard("")
        group_codes[gid] = codes
        out_groups.append({"id": gid, "name": gname, "count": len(codes)})
    return out_groups, group_codes, name_map

def _todo_block(ctx: Any = None, selected_group_ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    if _is_replay_ctx(ctx):
        return {"updated_at": STORE.now_str(ctx), "phase": "replay", "mode": "sim_replay",
                "alerts": [], "todos": [], "groups": [], "selected_group_ids": [],
                "raw_alert_count": 0, "raw_todo_count": 0,
                "source": "sim:replay（回放态已隔离实盘异动）", "sim_sealed": True}
    doc = _read_todo_panel(ctx)
    wl_groups, group_codes, name_map = _watchlist_group_index(ctx)
    gname_by_id = {g["id"]: g["name"] for g in wl_groups}
    req_sel = list(dict.fromkeys(s for x in (selected_group_ids or ()) if (s := str(x or "").strip())))
    active_sel = [gid for gid in req_sel if gid in gname_by_id] if wl_groups else req_sel
    raw_alerts = [a for a in (doc.get("alerts") or []) if isinstance(a, dict)]
    raw_todos = [t for t in (doc.get("todos") or []) if isinstance(t, dict) and str(t.get("status") or "OPEN") == "OPEN"]
    allowed_codes = set().union(*(group_codes.get(gid, set()) for gid in active_sel)) if active_sel else set()

    def _match_groups(cc: str) -> Tuple[List[str], List[str]]:
        gids = [gid for gid in active_sel if cc in group_codes.get(gid, set()) and gid in gname_by_id]
        return gids, [gname_by_id[gid] for gid in gids]

    filtered_alerts: List[Dict[str, Any]] = []
    filtered_todos: List[Dict[str, Any]] = []
    if allowed_codes:
        for a in raw_alerts:
            cc = _canon_stock_code(a.get("ts_code") or a.get("code"))
            if not cc or cc not in allowed_codes:
                continue
            msg = str(a.get("message") or "")
            ev_id = str(a.get("id") or f"todo-al:{cc}:{a.get('source') or ''}:{a.get('ts') or ''}:{msg[:24]}")
            m_ids, m_names = _match_groups(cc)
            filtered_alerts.append({**a, "code": cc, "name": str(a.get("name") or name_map.get(cc) or ""),
                                    "matched_group_ids": m_ids, "matched_groups": m_names, "event_id": ev_id})
            if len(filtered_alerts) >= 30:
                break
        for t in raw_todos:
            cc = _canon_stock_code(t.get("ts_code") or t.get("code"))
            if not cc or cc not in allowed_codes:
                continue
            txt = str(t.get("text") or "")
            ev_id = str(t.get("id") or f"todo-td:{cc}:{t.get('source') or ''}:{t.get('ts') or ''}:{txt[:24]}")
            m_ids, m_names = _match_groups(cc)
            filtered_todos.append({**t, "code": cc, "name": str(t.get("name") or name_map.get(cc) or ""),
                                   "matched_group_ids": m_ids, "matched_groups": m_names, "event_id": ev_id})
            if len(filtered_todos) >= 30:
                break
    return {
        "updated_at": doc.get("updated_at"), "phase": doc.get("phase"), "mode": doc.get("mode"),
        "groups": wl_groups, "selected_group_ids": active_sel,
        "raw_alert_count": len(raw_alerts), "raw_todo_count": len(raw_todos),
        "alerts": filtered_alerts, "todos": filtered_todos,
        "source": "alert_todo.json（按自选分组过滤，只读展示）",
    }

def _load_review_drafts(ctx: Any, raw_plans: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if _is_replay_ctx(ctx) or not callable(reader := getattr(ctx, "output_read", None) if ctx is not None else None):
        return []
    try: doc = reader("review", "alert_drafts_latest", default=None)
    except Exception: return []  # noqa: BLE001
    if not isinstance(doc, dict): return []
    if asof_s := str(doc.get("asof") or "").strip():
        try:
            if (datetime.now().date() - datetime.strptime(asof_s[:10], "%Y-%m-%d").date()).days > 4: return []
        except ValueError: pass
    active_keys = set()
    for p in raw_plans or []:
        if not isinstance(p, dict) or str(p.get("state") or "") == AS.CLOSED or p.get("enabled") is False: continue
        t0 = terms[0] if (terms := (p.get("condition") or {}).get("terms")) and isinstance(terms[0], dict) else {}
        v = t0.get("value")
        active_keys.add((str(t0.get("code") or p.get("code") or "").strip(), str(AS.kind_of(p) or "").upper(),
                         round(float(v), 4) if isinstance(v, (int, float)) else None))
    out: List[Dict[str, Any]] = []
    for item in (doc.get("drafts") or []):
        if not isinstance(item, dict): continue
        atype, code = str(item.get("type") or "").strip().upper(), str(item.get("code") or "").strip()
        if atype not in AA.ALERT_TYPES or code.upper().endswith(".TI"): continue
        val = item.get("value") if item.get("value") is not None else item.get("threshold")
        if (code, atype, round(float(val), 4) if isinstance(val, (int, float)) else None) in active_keys: continue
        out.append({**item, "type": atype, "type_cn": AA.TYPE_CN.get(atype, atype), "value": val, "asof": item.get("asof", asof_s)})
        if len(out) >= 3: break
    return out

def _notify_health(ctx: Any = None) -> Dict[str, Any]:
    if _is_replay_ctx(ctx):
        return {"ok": True, "configured": False, "sim_isolated": True, "detail": "回放态已隔离 QQ 推送"}
    try:
        if not callable(fn := getattr(ctx, "notify_status", None) if ctx is not None else None):
            return {"ok": False, "detail": "notify_status unavailable"}
        st = fn()
        return {"ok": True, "configured": st.get("configured"), "last_ok_ts": st.get("last_ok_ts"),
                "consecutive_fails": st.get("consecutive_fails", 0), "last_error": st.get("last_error")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"{type(e).__name__}: {e}"[:160]}

def _parse_value(atype: str, raw: Any, is_l1: bool) -> Tuple[Optional[str], Any]:
    if atype == "REVERSE_T_DEVIATION":
        if raw is None or str(raw).strip() == "": return None, 5.0
        try: v = float(raw)
        except (TypeError, ValueError): return "反T偏离阈值必须为正数（默认 5.0%）", None
        return (None, v) if (math.isfinite(v) and v > 0) else ("反T偏离阈值必须 > 0", None)
    if atype in ("PRICE_BELOW", "PRICE_ABOVE") or is_l1:
        try: v = float(raw)
        except (TypeError, ValueError): return "该类型必须给数值（右键价 / 阈值）", None
        if not math.isfinite(v): return "value 必须是有限数值", None
        return ("value 必须 > 0", None) if (atype in ("PRICE_BELOW", "PRICE_ABOVE") and v <= 0) else (None, v)
    return None, raw

def _add(payload: Dict[str, Any], *, ctx: Any = None) -> Dict[str, Any]:
    code, atype = str(payload.get("code") or "").strip(), str(payload.get("type") or "").strip().upper()
    name, source = str(payload.get("name") or code).strip(), str(payload.get("source") or AS.SOURCE_SESSION)
    origin = str(payload.get("origin") or AS.ORIGIN_MANUAL).strip().lower()
    if origin not in AS.ALERT_ORIGINS: return _err(f"origin 须为 {'/'.join(AS.ALERT_ORIGINS)}")
    if atype not in AA.ALERT_TYPES: return _err(f"type 须为 {'/'.join(AA.ALERT_TYPES)}")
    is_l1 = atype in AA.L1_TYPES
    if not code and not is_l1: return _err("缺 code")
    ex = AS.EXIT_L1 if is_l1 else AS.EXIT_L2
    if payload.get("exit") and str(payload.get("exit")).upper() != ex:
        return _err("系统级类型只能挂 L1（唤醒夏天+QQ直推），不能只挂 L2" if is_l1 else "个股级类型只能挂 L2（直推主人），不能唤醒夏天")
    if atype in DYNAMIC_REQUIRED:
        if not payload.get("dynamic"): return _err(f"{atype} 必须 dynamic=true（写 line 不写死 value）")
        payload = {**payload, "dynamic": True}
    val_err, value = _parse_value(atype, payload.get("value"), is_l1)
    if val_err: return _err(val_err)
    try: ttl_val, exp_val = AS.coerce_expiry(payload.get("ttl_days"), payload.get("expires_at"), base_date=STORE.effective_date(ctx))
    except ValueError as e: return _err(str(e))
    try: entry = AA.build_entry(atype, code, name, value, _build_args(payload), ctx=ctx)
    except Exception as e: return _err(f"构建条目失败：{e!r}")  # noqa: BLE001
    if errs := AA.structural_check(entry): return _err("结构自检不过：" + "；".join(errs))
    t0 = terms[0] if (terms := (entry.get("condition") or {}).get("terms")) else {}
    if not _is_replay_ctx(ctx) and isinstance(t0.get("value"), (int, float)) and not t0.get("dynamic"):
        if conflicts := AA.protection_conflicts(code, t0.get("value")):
            return _err("与持仓保护价冲突：" + "；".join(conflicts))
    try:
        code_, plan = STORE.add_plan(entry, source=source, exit_=ex, origin=origin, note=str(payload.get("note") or ""), ttl_days=ttl_val, expires_at=exp_val, ctx=ctx)
    except (STORE.AlertStoreLocked, PermissionError) as e:
        return _err(str(e))
    if code_ == "error": return _err(plan.get("error"))
    qmap = _quotes(ctx, codes=[code] if code else None)
    if code_ == "duplicate":
        return {"ok": True, "added": False, "duplicate": True, "dp_id": entry["dp_id"],
                "entry": _describe(plan, qmap, ctx=ctx), "warnings": ["同 dp_id 已存在，未覆盖（改阈值请先删除）"]}
    warnings = ["该票当前不在行情覆盖面（LiveQuoteHub / watchlist_quotes.json），加自选后才会触发"] if (code and code not in qmap and not is_l1) else []
    return {"ok": True, "added": True, "dp_id": entry["dp_id"], "origin": origin, "entry": _describe(plan, qmap, ctx=ctx), "warnings": warnings}

def _safe_store(fn: Callable[[], Dict[str, Any]]) -> Dict[str, Any]:
    try: return fn()
    except (STORE.AlertStoreLocked, PermissionError, ValueError) as e: return _err(str(e))

def register(ctx: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/alert/list")
    def alert_list() -> Dict[str, Any]:
        replay, snap = _is_replay_ctx(ctx), STORE.snapshot(ctx=ctx)
        raw_plans = snap.get("plans") or []
        quotes, _ = _resolve_quotes(ctx, codes=_plan_stock_codes(raw_plans))
        focus, idx_cache = _focus_map(ctx), {}
        plans = sorted([_describe(p, quotes, focus, ctx=ctx, idx_cache=idx_cache) for p in raw_plans],
                       key=lambda x: (0 if x["state"] in (AS.MONITORING, AS.PENDING) else 1, 0 if x["exit"] == AS.EXIT_L1 else 1, x.get("theme") or ""))
        todo_gids = snap.get("todo_group_ids") if isinstance(snap.get("todo_group_ids"), list) else []
        return {
            "ok": True, "trade_date": snap.get("trade_date"), "updated_at": snap.get("updated_at"),
            "channels": {**(snap.get("channels") or {}), **({"qq": False} if replay else {})},
            "card_sort": snap.get("card_sort") or "urgency", "card_sort_saved": bool(snap.get("card_sort_saved")),
            "todo_group_ids": todo_gids,
            "stats": snap.get("stats"), "plans": plans, "groups": _group_plans(plans, snap.get("card_order")), "flow": snap.get("flow") or [],
            "enums": {**snap.get("enums", {}), "type_cn": AA.TYPE_CN, "notify_origins": sorted(AS.NOTIFY_ORIGINS),
                      "types": [{"code": t, "name": AA.TYPE_CN.get(t, t)} for t in FORM_TYPE_ORDER if t in AA.ALERT_TYPES],
                      "origins": [{"code": o, "name": AS.ORIGIN_CN[o]} for o in AS.ALERT_ORIGINS]},
            "todo": _todo_block(ctx, selected_group_ids=todo_gids), "review_drafts": _load_review_drafts(ctx, raw_plans), "notify": _notify_health(ctx),
            "paths": {"store": "sim:sandbox" if replay else (PERSISTENT if PERSISTENT != _DEFAULT_PERSISTENT else STORE.store_path())},
            **({"sim_replay": True} if replay else {}),
        }

    @router.post("/alert/write")
    def alert_write(payload: Optional[dict] = Body(default=None)) -> Dict[str, Any]:
        p = payload or {}
        action, dp_id = str(p.get("action") or "").strip().lower(), str(p.get("dp_id") or "").strip()
        with _LOCK:
            if action == "add": return _add(p, ctx=ctx)
            if action == "remove":
                return _err("缺 dp_id") if not dp_id else _safe_store(
                    lambda: {"ok": True, "removed": dp_id} if STORE.remove_plan(dp_id, ctx=ctx) else _err(f"未找到 dp_id：{dp_id}"))
            if action == "toggle":
                if not dp_id: return _err("缺 dp_id")
                en = bool(p.get("enabled"))
                return _safe_store(lambda: _err(f"未找到 dp_id：{dp_id}") if (pl := STORE.set_enabled(dp_id, en, ctx=ctx)) is None else {"ok": True, "dp_id": dp_id, "enabled": en, "state": pl.get("state")})
            if action == "toggle_group":
                code, want_exit, en = str(p.get("code") or "").strip(), str(p.get("exit") or "").strip().upper(), bool(p.get("enabled"))
                if not code and want_exit != AS.EXIT_L1: return _err("缺 code（或 exit=L1 操作大盘卡）")
                def _mut_grp(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
                    now_s, target = STORE.now_str(ctx), (AS.PENDING if en else AS.CLOSED)
                    for x in doc.get("plans") or []:
                        hit = (str(x.get("exit") or "").upper() == AS.EXIT_L1) if want_exit == AS.EXIT_L1 else (_t0_code(x) == code)
                        if hit and AS.transition_allowed(str(x.get("state") or AS.PENDING), target):
                            x["enabled"], x["updated_at"] = en, now_s
                            if str(x.get("state")) != target: x["state"], x["state_since"] = target, now_s
                    return []
                return _safe_store(lambda: (STORE.bulk_update(_mut_grp, ctx=ctx), {"ok": True, "code": code, "exit": want_exit, "enabled": en})[1])
            if action == "review_close":
                en_plans = [x for x in (STORE.read_doc(ctx=ctx).get("plans") or []) if isinstance(x, dict) and x.get("enabled") is not False]
                quotes, today = _resolve_quotes(ctx, codes=_plan_stock_codes(en_plans))
                focus, stat = _focus_map(ctx), {"全部": 0, "回踩不破": 0, "跌破": 0, "未触及": 0, "无数据": 0}
                def _mut_rev(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
                    now_s = STORE.now_str(ctx)
                    for x in doc.get("plans") or []:
                        if x.get("enabled") is not False and (r := _review_one(x, quotes, focus)) is not None:
                            x["close_review"] = {**r, "date": today, "ts": now_s}
                            stat["全部"] += 1; stat[r["result"]] = stat.get(r["result"], 0) + 1
                    return []
                return _safe_store(lambda: (STORE.bulk_update(_mut_rev, ctx=ctx), {"ok": True, "trade_date": today, "stats": stat})[1])
            if action == "reorder_cards":
                return _err("order 须为数组") if not isinstance(order := p.get("order"), list) else _safe_store(lambda: {"ok": True, "count": len(STORE.set_card_order(order, ctx=ctx))})
            if action == "set_todo_groups":
                return _err("group_ids 须为数组") if not isinstance(gids := p.get("group_ids"), list) else _safe_store(lambda: {"ok": True, "todo_group_ids": STORE.set_todo_groups(gids, ctx=ctx)})
            if action == "set_card_sort":
                raw_sort = str(p.get("sort") or "").strip()
                if raw_sort not in STORE.VALID_CARD_SORTS:
                    return _err(f"sort 须为 {'/'.join(STORE.VALID_CARD_SORTS)}，收到 {raw_sort!r}")
                return _safe_store(lambda: {"ok": True, "card_sort": STORE.set_card_sort(raw_sort, ctx=ctx)})
            if action == "update_expiry":
                if not dp_id: return _err("缺 dp_id")
                def _do_exp():
                    if (plan := STORE.update_expiry(dp_id, ttl_days=p.get("ttl_days"), expires_at=p.get("expires_at"), ctx=ctx)) is None:
                        return _err(f"未找到 dp_id：{dp_id}")
                    c = _t0_code(plan)
                    return {"ok": True, "dp_id": dp_id, "ttl_days": plan.get("ttl_days"), "expires_at": plan.get("expires_at"),
                            "entry": _describe(plan, _quotes(ctx, codes=[c] if c else None), ctx=ctx)}
                return _safe_store(_do_exp)
            if action == "channels":
                if not isinstance(ch := p.get("channels") or {}, dict): return _err("channels 须为对象")
                return _safe_store(lambda: {"ok": True, "channels": STORE.set_channels({**ch, **({"qq": False} if _is_replay_ctx(ctx) else {})}, ctx=ctx)})
            return _err(f"action 须为 add/remove/toggle/update_expiry/channels/set_todo_groups/set_card_sort，收到 {action!r}")

    @router.get("/alert/decision_points")
    def alert_decision_points(date: Optional[str] = Query(default=None, description="YYYYMMDD，缺省=今天（自测/排障用）")) -> Dict[str, Any]:
        day = str(date or "").strip()
        if day and not DU.DAY8_RE.match(day):
            return {"ok": False, "error": "bad_date", "detail": f"date 须 YYYYMMDD，实际: {day!r}"}
        if _is_replay_ctx(ctx):
            d8, now_s = day or STORE.today8(ctx), STORE.now_str(ctx)
            iso = f"{d8[:4]}-{d8[4:6]}-{d8[6:]}" if len(d8) == 8 else ""
            return {"ok": True, "sim_sealed": True, "now": now_s, "date": iso, "date8": d8, "is_today": True,
                    "plan": {"present": False, "reason": "not_generated", "file": "", "trade_date": iso or None, "generated_at": None, "source": "sim:replay", "count": 0, "items": [], "latest_plan_date": None},
                    "hits": {"count": 0, "timeline": [], "bad_lines": 0, "unplanned": []},
                    "evaluator": {"state": "UNKNOWN", "raw_status": "SIM_REPLAY", "pid": None, "last_heartbeat": now_s, "heartbeat_age_s": 0, "stale": False, "plan_path": None, "plan_path_matches_today": None, "note": "回放态由时光机引擎按 1m 实时评估会话预警"},
                    "switch": {"enabled": True, "ok": True, "reason": "sim_replay_isolated", "updated_at": now_s, "by": "sim", "path": None},
                    "caliber": {"readonly": True, "sources": {"plan": "sim:replay", "events": "sim:sandbox"}}}
        return DU.build(date8=day or None)

    @router.post("/alert/wake_switch")
    def alert_wake_switch(payload: Optional[dict] = Body(default=None)) -> Dict[str, Any]:
        if _is_replay_ctx(ctx):
            return {"ok": False, "sim_sealed": True, "error": "回放态已隔离实盘唤醒开关，不会修改实盘配置或触发唤醒"}
        p = payload or {}
        if "enabled" not in p: return _err("缺 enabled（布尔）")
        if not isinstance(enabled := p.get("enabled"), bool): return _err(f"enabled 必须是布尔值，收到 {enabled!r}")
        if ctx is None: return _err("无插件上下文（register(None) 不支持写）")
        prev = WAKE_SW.read_switch()
        try:
            doc = WAKE_SW.build_doc(enabled, by=str(p.get("by") or "panel"))
            ctx.state_write("wake_switch", doc)
        except PermissionError as e: return _err(f"wake_switch 未登记可写（manifest.data.state / WRITABLE_STATE）：{e}")
        except (OSError, ValueError) as e: return _err(f"写开关失败：{e}")
        WAKE_SW.append_audit({"ts": doc["updated_at"], "enabled": enabled, "by": doc["by"], "source": "alert_panel",
                              "prev_enabled": prev["enabled"], "prev_ok": prev["ok"], "prev_reason": prev["reason"]}, ctx=ctx)
        return {"ok": True, "switch": WAKE_SW.read_switch()}

    @router.get("/alert/health")
    def alert_health() -> Dict[str, Any]:
        plans = STORE.read_doc(ctx=ctx).get("plans") or []
        enabled_codes = [_t0_code(p) for p in plans if p.get("enabled") is not False]
        quotes, _ = _resolve_quotes(ctx, codes=[c for c in enabled_codes if c])
        return {"ok": True, "quote_count": len(quotes), "plans": len(plans),
                "uncovered": sorted({c for c in enabled_codes if c and c not in quotes and c != "880008.SH"}), "notify": _notify_health(ctx)}

    return router
