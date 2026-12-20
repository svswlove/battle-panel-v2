# -*- coding: utf-8 -*-
"""alert/store.py · 预警条件与生命周期存储（走 core 写闸：panel_lock + panel_write + jsonl_append）。"""
from __future__ import annotations

from contextlib import contextmanager
import datetime as _dt
import json
from typing import Any, Dict, List, Optional, Tuple

from app.core import paths as _paths
from app.core.contract import LockTimeoutError, get_hook, get_sim_context, is_replay
from app.shared.plugin_kit import load_sibling_module

S = load_sibling_module(__file__, __package__ or "", "alert", "schema")
STORE_FILE: Optional[str] = None
FLOW_FILE: Optional[str] = None
FLOW_KEEP_LINES, FLOW_TRUNCATE_AT, LOCK_TIMEOUT_S = 2000, 2400, 15.0

class AlertStoreLocked(RuntimeError):
    """拿不到文件锁（另一个进程长时间占用）。"""

def store_path() -> str:
    return str(STORE_FILE if STORE_FILE is not None else (_paths.panel_writable("alert_plan") or (_paths.PANEL_DIR / "alert_plan_persistent.json")))

def flow_path() -> str:
    return str(FLOW_FILE if FLOW_FILE is not None else (_paths.jsonl_writable("alert_flow") or (_paths.PANEL_DIR / "alert_flow.jsonl")))

def _require_ctx(ctx: Any) -> Any:
    if ctx is None or not callable(getattr(ctx, "panel_write", None)) or not callable(getattr(ctx, "panel_lock", None)):
        raise PermissionError("无插件上下文（register(None) 不支持写 alert_plan）")
    return ctx

@contextmanager
def store_lock(ctx: Any = None, timeout: float = LOCK_TIMEOUT_S):
    try:
        with _require_ctx(ctx).panel_lock("alert_plan", timeout_s=timeout):
            yield
    except LockTimeoutError as exc:
        raise AlertStoreLocked(f"预警存储被占用（{LOCK_TIMEOUT_S:.0f}s 超时）") from exc

def _sim_call(ctx: Any, attr: str, fallback: Any) -> Any:
    if callable(fn := getattr(getattr(ctx, "sim", None), attr, None) if ctx is not None else None):
        try:
            return fn()
        except Exception:  # noqa: BLE001
            pass
    return fallback() if callable(fallback) else fallback

def _is_replay_ctx(ctx: Any = None) -> bool: return bool(_sim_call(ctx, "is_replay", is_replay))
def _sim_ctx_of(ctx: Any = None) -> Any: return _sim_call(ctx, "get_sim_context", get_sim_context)

def _effective_dt(ctx: Any = None) -> Optional[_dt.datetime]:
    if not _is_replay_ctx(ctx):
        return None
    if isinstance(dt := _sim_call(ctx, "effective_now", None), _dt.datetime):
        return dt
    sc = _sim_ctx_of(ctx)
    d8, hms = str(getattr(sc, "as_of_date", "") or ""), str(getattr(sc, "as_of_time", "") or "15:00:00")
    if len(d8) == 8 and d8.isdigit():
        try:
            return _dt.datetime.strptime(f"{d8} {hms}", "%Y%m%d %H:%M:%S")
        except ValueError:
            pass
    return None

def now_str(ctx: Any = None) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S") if (dt := _effective_dt(ctx)) is not None else S.now_str()

def today8(ctx: Any = None) -> str:
    return dt.strftime("%Y%m%d") if (dt := _effective_dt(ctx)) is not None else S.today8()

def effective_date(ctx: Any = None) -> Optional[_dt.date]:
    return dt.date() if (dt := _effective_dt(ctx)) is not None else None

def _normalize_channels(raw: Any, ctx: Any = None) -> Dict[str, bool]:
    src = raw if isinstance(raw, dict) else {}
    out = {k: bool(src.get(k, v)) for k, v in S.DEFAULT_CHANNELS.items()}
    if _is_replay_ctx(ctx):
        out.update(qq=False, auto_pause=bool(src.get("auto_pause", True)))
    return out

def _empty_doc(ctx: Any = None) -> Dict[str, Any]:
    now = now_str(ctx)
    return {"meta": {"schema_version": S.SCHEMA_VERSION, "persistent": True, "trade_date": today8(ctx),
                     "channels": _normalize_channels({}, ctx=ctx), "created_at": now, "updated_at": now,
                     "generated_at": now, "source": "alert_store.py"}, "plans": []}

def read_doc(ctx: Any = None) -> Dict[str, Any]:
    doc: Any = None
    if _is_replay_ctx(ctx) and STORE_FILE is None:
        try:
            getter = getattr(ctx, "panel_json", None) if ctx is not None else None
            doc = getter("alert_plan_persistent") if callable(getter) else (
                hook("alert_plan_persistent", _sim_ctx_of(ctx)) if callable(hook := get_hook("sim.panel_json")) else None)
        except (FileNotFoundError, PermissionError, OSError, ValueError):
            return _empty_doc(ctx)
    else:
        doc = S.read_json_dict(store_path())
    if not isinstance(doc, dict) or not isinstance(doc.get("plans"), list):
        return _empty_doc(ctx)
    meta = {**(doc.get("meta") or {})}
    meta.setdefault("schema_version", 1); meta.setdefault("persistent", True); meta.setdefault("trade_date", today8(ctx))
    meta["channels"] = _normalize_channels(meta.get("channels"), ctx=ctx)
    return {**doc, "meta": meta, "plans": [S.normalize_plan(p) for p in doc["plans"] if isinstance(p, dict)]}

def write_doc(doc: Dict[str, Any], *, ctx: Any = None) -> None:
    c, now = _require_ctx(ctx), now_str(ctx)
    meta = doc.setdefault("meta", {})
    meta.update(schema_version=S.SCHEMA_VERSION, persistent=True, updated_at=now, generated_at=now,
                source="alert_store.py", channels=_normalize_channels(meta.get("channels"), ctx=ctx))
    c.panel_write("alert_plan", doc)

def find_plan(doc: Dict[str, Any], dp_id: str) -> Optional[Dict[str, Any]]:
    key = str(dp_id)
    return next((p for p in (doc.get("plans") or []) if str(p.get("dp_id")) == key), None)

def append_flow(rec: Dict[str, Any], *, ctx: Any = None) -> None:
    if callable(appender := getattr(ctx, "jsonl_append", None)):
        try:
            appender("alert_flow", rec, truncate_at=FLOW_TRUNCATE_AT, keep_lines=FLOW_KEEP_LINES)
        except (OSError, PermissionError, ValueError):
            pass

def _flow_rec(ctx: Any, dp_id: str, theme: Any, frm: Any, to: str, reason: str,
              *, exit_: Any = None, by: str = "user", ts: Optional[str] = None) -> Dict[str, Any]:
    return {"ts": ts or now_str(ctx), "trade_date": today8(ctx), "dp_id": dp_id, "theme": theme or "",
            "from": frm, "to": to, "reason": reason, "exit": exit_, "by": by, "trigger_values": [], "delivery": {}}

def _read_sim_flow(n: int, trade_date: Optional[str], ctx: Any = None) -> List[Dict[str, Any]]:
    if not callable(hook := get_hook("sim.alert_flow_read")):
        return []
    sc, raw = _sim_ctx_of(ctx), None
    for call in (lambda: hook(sc, n=n, trade_date=trade_date), lambda: hook(sc), lambda: hook(n=n, trade_date=trade_date)):
        try:
            raw = call(); break
        except TypeError:
            continue
        except Exception:  # noqa: BLE001
            return []
    if not isinstance(raw, list):
        return []
    td = str(trade_date) if trade_date else ""
    return [r for r in raw if isinstance(r, dict) and (not td or str(r.get("trade_date") or "") == td)][:max(1, int(n))]

def read_flow(n: int = 200, trade_date: Optional[str] = None, *, ctx: Any = None) -> List[Dict[str, Any]]:
    if _is_replay_ctx(ctx) and FLOW_FILE is None:
        return _read_sim_flow(n, trade_date, ctx=ctx)
    try:
        with open(flow_path(), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    limit, td = max(1, int(n)), (str(trade_date) if trade_date else "")
    for line in reversed(lines):
        if not (s := line.strip()): continue
        try:
            rec = json.loads(s)
        except ValueError:
            continue
        if not td or str(rec.get("trade_date") or "") == td:
            out.append(rec)
            if len(out) >= limit: break
    return out

def bulk_update(fn, *, trade_date: Optional[str] = None, ctx: Any = None) -> List[Dict[str, Any]]:
    with store_lock(ctx):
        doc = read_doc(ctx=ctx)
        recs = fn(doc, trade_date) or []
        write_doc(doc, ctx=ctx)
        for rec in recs:
            append_flow(rec, ctx=ctx)
        return recs

def add_plan(
    entry: Dict[str, Any], *, source: Optional[str] = None, exit_: Optional[str] = None,
    note: Optional[str] = None, origin: Optional[str] = None,
    ttl_days: Any = None, expires_at: Any = None, ctx: Any = None,
) -> Tuple[str, Dict[str, Any]]:
    src = str(source or entry.get("source") or S.SOURCE_SESSION)
    if src not in S.ALERT_SOURCES:
        return "error", {"error": f"source 非法：{src}"}
    origin_raw = str(origin or entry.get("origin") or "").strip().lower()
    if origin_raw and origin_raw not in S.ALERT_ORIGINS:
        return "error", {"error": f"origin 非法：{origin_raw}"}
    try:
        ttl_val, exp_val = S.coerce_expiry(
            ttl_days if ttl_days is not None else entry.get("ttl_days"),
            expires_at if expires_at is not None else entry.get("expires_at"), base_date=effective_date(ctx))
    except ValueError as exc:
        return "error", {"error": str(exc)}
    with store_lock(ctx):
        doc, dp = read_doc(ctx=ctx), str(entry.get("dp_id") or "")
        if not dp: return "error", {"error": "缺 dp_id"}
        if (existing := find_plan(doc, dp)) is not None: return "duplicate", existing
        now = now_str(ctx)
        plan = S.normalize_plan({
            **entry, "exit": S.coerce_exit(exit_ or entry.get("exit"), S.EXIT_L2), "source": src,
            "origin": origin_raw or S.origin_from_source(src), "state": S.PENDING, "enabled": True,
            "ttl_days": ttl_val, "expires_at": exp_val, "created_at": now, "updated_at": now,
            **({"note": note} if note is not None else {}),
        })
        if errs := S.plan_errors(plan): return "error", {"error": "；".join(errs)}
        doc.setdefault("plans", []).append(plan)
        write_doc(doc, ctx=ctx)
        append_flow(_flow_rec(ctx, dp, plan.get("theme"), None, S.PENDING, "新增条件", exit_=plan.get("exit"), ts=now), ctx=ctx)
        return "added", plan

def remove_plan(dp_id: str, *, ctx: Any = None) -> bool:
    found = [False]
    def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
        plans = doc.get("plans") or []
        if (target := find_plan({"plans": plans}, dp_id)) is None: return []
        doc["plans"] = [p for p in plans if str(p.get("dp_id")) != str(dp_id)]
        found[0] = True
        return [_flow_rec(ctx, dp_id, target.get("theme"), target.get("state"), "REMOVED", "删除条件")]
    bulk_update(_mut, ctx=ctx)
    return found[0]

def set_enabled(dp_id: str, enabled: bool, *, by: str = "user", ctx: Any = None) -> Optional[Dict[str, Any]]:
    hit: List[Optional[Dict[str, Any]]] = [None]
    def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
        if (p := find_plan(doc, dp_id)) is None: return []
        now, target, src = now_str(ctx), (S.PENDING if enabled else S.CLOSED), str(p.get("state") or S.PENDING)
        p["enabled"], p["updated_at"], hit[0] = bool(enabled), now, p
        if S.transition_allowed(src, target) and src != target:
            p["state"], p["state_since"] = target, now
            return [_flow_rec(ctx, dp_id, p.get("theme"), src, target, "手工开启" if enabled else "手工关闭", exit_=p.get("exit"), by=by, ts=now)]
        return []
    bulk_update(_mut, ctx=ctx)
    return hit[0]

def update_expiry(dp_id: str, *, ttl_days: Any = None, expires_at: Any = None, by: str = "user", ctx: Any = None) -> Optional[Dict[str, Any]]:
    hit: List[Optional[Dict[str, Any]]] = [None]
    def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
        if (p := find_plan(doc, dp_id)) is None: return []
        ttl_val, exp_val = S.coerce_expiry(ttl_days, expires_at, base_date=S.parse_date10(p.get("created_at")) or effective_date(ctx))
        now, st = now_str(ctx), str(p.get("state") or S.PENDING)
        p.update(ttl_days=ttl_val, expires_at=exp_val, updated_at=now); hit[0] = p
        desc = f"{ttl_val}天（到期 {exp_val}）" if (ttl_val is not None and exp_val) else (f"到期 {exp_val}" if exp_val else "长期有效")
        return [_flow_rec(ctx, dp_id, p.get("theme"), st, st, f"调整有效期：{desc}", exit_=p.get("exit"), by=by, ts=now)]
    bulk_update(_mut, ctx=ctx)
    return hit[0]

def set_card_order(order: List[str], *, ctx: Any = None) -> List[str]:
    keys = [str(k) for k in (order or []) if isinstance(k, str) and k]
    bulk_update(lambda doc, _td: doc.setdefault("meta", {}).__setitem__("card_order", keys) or [], ctx=ctx)
    return keys

VALID_CARD_SORTS = ("urgency", "created_asc", "created_desc")

def set_todo_groups(group_ids: List[Any], *, ctx: Any = None) -> List[str]:
    keys = list(dict.fromkeys(s for k in (group_ids or []) if (s := str(k or "").strip())))
    bulk_update(lambda doc, _td: doc.setdefault("meta", {}).__setitem__("todo_group_ids", keys) or [], ctx=ctx)
    return keys

def set_card_sort(sort_mode: Any, *, ctx: Any = None) -> str:
    mode = str(sort_mode or "").strip()
    mode = mode if mode in VALID_CARD_SORTS else "urgency"
    bulk_update(lambda doc, _td: doc.setdefault("meta", {}).__setitem__("card_sort", mode) or [], ctx=ctx)
    return mode

def set_channels(channels: Dict[str, Any], *, ctx: Any = None) -> Dict[str, bool]:
    replay, out_box = _is_replay_ctx(ctx), {}
    def _mut(doc: Dict[str, Any], _td: Any) -> List[Dict[str, Any]]:
        meta = doc.setdefault("meta", {})
        cur = _normalize_channels(meta.get("channels"), ctx=ctx)
        for k in S.DEFAULT_CHANNELS:
            if k in (channels or {}): cur[k] = bool(channels[k])
        if replay:
            cur["qq"] = False
            if "auto_pause" in (channels or {}): cur["auto_pause"] = bool(channels["auto_pause"])
        meta["channels"] = cur; out_box.update(cur)
        return []
    bulk_update(_mut, ctx=ctx)
    return out_box

def snapshot(trade_date: Optional[str] = None, *, ctx: Any = None) -> Dict[str, Any]:
    doc = read_doc(ctx=ctx)
    today, plans, meta = str(trade_date or today8(ctx)), (doc.get("plans") or []), (doc.get("meta") or {})
    by_exit, by_origin = {S.EXIT_L1: 0, S.EXIT_L2: 0}, {o: 0 for o in S.ALERT_ORIGINS}
    for p in plans:
        ex, og = str(p.get("exit") or S.EXIT_L2), S.origin_of(p)
        by_exit[ex], by_origin[og] = by_exit.get(ex, 0) + 1, by_origin.get(og, 0) + 1
    return {
        "ok": True, "schema_version": S.SCHEMA_VERSION, "trade_date": today, "updated_at": meta.get("updated_at"),
        "channels": meta.get("channels") or dict(S.DEFAULT_CHANNELS), "card_order": meta.get("card_order") or [],
        "todo_group_ids": [str(x).strip() for x in (meta.get("todo_group_ids") or []) if str(x or "").strip()] if isinstance(meta.get("todo_group_ids"), list) else [],
        "todo_groups_saved": "todo_group_ids" in meta,
        "card_sort": str(meta.get("card_sort")) if str(meta.get("card_sort") or "") in VALID_CARD_SORTS else "urgency",
        "card_sort_saved": "card_sort" in meta,
        "stats": {
            "total": len(plans), "enabled": sum(1 for p in plans if p.get("enabled") is not False),
            "monitoring": sum(1 for p in plans if p.get("state") == S.MONITORING),
            "hit_today": sum(1 for p in plans if p.get("state") in (S.HIT, S.PUSHED, S.WOKEN)),
            "closed": sum(1 for p in plans if p.get("state") == S.CLOSED), "by_exit": by_exit, "by_origin": by_origin,
        },
        "plans": plans, "flow": read_flow(200, trade_date=today, ctx=ctx),
        "enums": {
            "states": S.public_state_table(),
            "exits": [{"code": k, "name": v} for k, v in S.EXIT_CN.items()],
            "sources": [{"code": k, "name": v} for k, v in S.SOURCE_CN.items()],
            "origins": [{"code": k, "name": v} for k, v in S.ORIGIN_CN.items()],
            "channels": [{"code": k, "name": v} for k, v in S.CHANNEL_CN.items()],
        },
    }
