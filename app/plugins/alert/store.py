# -*- coding: utf-8 -*-
"""alert/store.py · 预警条件与生命周期存储（走 core 写闸：panel_lock + panel_write + jsonl_append）。"""
from __future__ import annotations

import importlib.util
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from app.core import paths as _paths
from app.core.contract import LockTimeoutError

try:
    from . import schema as S  # type: ignore
except ImportError:  # pragma: no cover - core 按文件加载时走这里
    try:
        from app.plugins.alert import schema as S  # type: ignore
    except ImportError:
        _spec = importlib.util.spec_from_file_location(
            "_panel_v2_alert_schema",
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.py"),
        )
        if _spec is None or _spec.loader is None:
            raise ImportError("无法加载 alert 插件的 schema 模块")
        S = importlib.util.module_from_spec(_spec)
        _spec.loader.exec_module(S)

# 测试可用 monkeypatch 覆盖；None 时动态读取 paths.WRITABLE_*，跟随 PANEL_V2_WS / monkeypatch。
STORE_FILE: Optional[str] = None
FLOW_FILE: Optional[str] = None
FLOW_KEEP_LINES = 2000
FLOW_TRUNCATE_AT = 2400
LOCK_TIMEOUT_S = 15.0


class AlertStoreLocked(RuntimeError):
    """拿不到文件锁（另一个进程长时间占用）。"""


def store_path() -> str:
    if STORE_FILE is not None:
        return str(STORE_FILE)
    p = _paths.panel_writable("alert_plan")
    return str(p) if p is not None else str(_paths.PANEL_DIR / "alert_plan_persistent.json")


def flow_path() -> str:
    if FLOW_FILE is not None:
        return str(FLOW_FILE)
    p = _paths.jsonl_writable("alert_flow")
    return str(p) if p is not None else str(_paths.PANEL_DIR / "alert_flow.jsonl")


def _require_ctx(ctx: Any) -> Any:
    if ctx is None or not callable(getattr(ctx, "panel_write", None)) or not callable(getattr(ctx, "panel_lock", None)):
        raise PermissionError("无插件上下文（register(None) 不支持写 alert_plan）")
    return ctx


class _StoreLockGuard:
    """把 core.LockTimeoutError 转成 AlertStoreLocked，保持异常语义一致。"""

    def __init__(self, ctx: Any, timeout_s: float = LOCK_TIMEOUT_S):
        self._cm = _require_ctx(ctx).panel_lock("alert_plan", timeout_s=timeout_s)

    def __enter__(self):
        try:
            return self._cm.__enter__()
        except LockTimeoutError as exc:
            raise AlertStoreLocked(f"预警存储被占用（{LOCK_TIMEOUT_S:.0f}s 超时）") from exc

    def __exit__(self, exc_type, exc_val, exc_tb):
        return self._cm.__exit__(exc_type, exc_val, exc_tb)


def store_lock(ctx: Any = None, timeout: float = LOCK_TIMEOUT_S):
    return _StoreLockGuard(ctx, timeout_s=timeout)


def _empty_doc() -> Dict[str, Any]:
    now = S.now_str()
    return {
        "meta": {
            "schema_version": S.SCHEMA_VERSION,
            "persistent": True,
            "trade_date": S.today8(),
            "channels": dict(S.DEFAULT_CHANNELS),
            "created_at": now,
            "updated_at": now,
            "generated_at": now,
            "source": "alert_store.py",
        },
        "plans": [],
    }


def read_doc() -> Dict[str, Any]:
    """读存储（不加锁，供只读方用）。"""
    try:
        with open(store_path(), encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return _empty_doc()
    if not isinstance(doc, dict) or not isinstance(doc.get("plans"), list):
        return _empty_doc()
    doc.setdefault("meta", {})
    meta = doc["meta"]
    meta.setdefault("schema_version", 1)
    meta.setdefault("persistent", True)
    meta["channels"] = {
        k: bool((meta.get("channels") or {}).get(k, v))
        for k, v in S.DEFAULT_CHANNELS.items()
    }
    meta.setdefault("trade_date", S.today8())
    doc["plans"] = [S.normalize_plan(p) for p in doc["plans"] if isinstance(p, dict)]
    return doc


def write_doc(doc: Dict[str, Any], *, ctx: Any = None) -> None:
    """原子写（调用方已持锁；通过 core `ctx.panel_write` 落盘）。"""
    c = _require_ctx(ctx)
    meta = doc.setdefault("meta", {})
    meta["schema_version"] = S.SCHEMA_VERSION
    meta["persistent"] = True
    meta["updated_at"] = S.now_str()
    meta["generated_at"] = meta["updated_at"]
    meta["source"] = "alert_store.py"
    meta.setdefault("channels", dict(S.DEFAULT_CHANNELS))
    c.panel_write("alert_plan", doc)


def find_plan(doc: Dict[str, Any], dp_id: str) -> Optional[Dict[str, Any]]:
    for p in doc.get("plans") or []:
        if str(p.get("dp_id")) == str(dp_id):
            return p
    return None


def append_flow(rec: Dict[str, Any], *, ctx: Any = None) -> None:
    """追加一条流水（通过 core `ctx.jsonl_append` 落盘；写失败静默降级）。"""
    appender = getattr(ctx, "jsonl_append", None)
    if not callable(appender):
        return
    try:
        appender(
            "alert_flow",
            rec,
            truncate_at=FLOW_TRUNCATE_AT,
            keep_lines=FLOW_KEEP_LINES,
        )
    except (OSError, PermissionError, ValueError):
        pass


def read_flow(n: int = 200, trade_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """最近 n 条流水（新→旧）。"""
    try:
        with open(flow_path(), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return []
    out: List[Dict[str, Any]] = []
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if trade_date and str(rec.get("trade_date") or "") != str(trade_date):
            continue
        out.append(rec)
        if len(out) >= max(1, int(n)):
            break
    return out


def bulk_update(fn, *, trade_date: Optional[str] = None, ctx: Any = None) -> List[Dict[str, Any]]:
    """一次锁内完成 读 → 批量改 → 写 → 写流水。"""
    with store_lock(ctx):
        doc = read_doc()
        recs = fn(doc, trade_date) or []
        write_doc(doc, ctx=ctx)
        for rec in recs:
            append_flow(rec, ctx=ctx)
        return recs


def add_plan(
    entry: Dict[str, Any],
    *,
    source: Optional[str] = None,
    exit_: Optional[str] = None,
    note: Optional[str] = None,
    origin: Optional[str] = None,
    ttl_days: Any = None,
    expires_at: Any = None,
    ctx: Any = None,
) -> Tuple[str, Dict[str, Any]]:
    """加一条条件。返回 (结果码, 计划 dict)。"""
    src = str(source or entry.get("source") or S.SOURCE_SESSION)
    if src not in S.ALERT_SOURCES:
        return "error", {"error": "source 非法：%s" % src}
    origin_raw = str(origin or entry.get("origin") or "").strip().lower()
    if origin_raw and origin_raw not in S.ALERT_ORIGINS:
        return "error", {"error": "origin 非法：%s" % origin_raw}
    orig = origin_raw or S.origin_from_source(src)
    ex = S.coerce_exit(exit_ or entry.get("exit"), S.EXIT_L2)
    raw_ttl = ttl_days if ttl_days is not None else entry.get("ttl_days")
    raw_exp = expires_at if expires_at is not None else entry.get("expires_at")
    try:
        ttl_val, exp_val = S.coerce_expiry(raw_ttl, raw_exp)
    except ValueError as exc:
        return "error", {"error": str(exc)}
    with store_lock(ctx):
        doc = read_doc()
        dp = str(entry.get("dp_id") or "")
        if not dp:
            return "error", {"error": "缺 dp_id"}
        if find_plan(doc, dp) is not None:
            return "duplicate", find_plan(doc, dp) or {}
        now = S.now_str()
        plan = S.normalize_plan({
            **entry,
            "exit": ex,
            "source": src,
            "origin": orig,
            "state": S.PENDING,
            "enabled": True,
            "ttl_days": ttl_val,
            "expires_at": exp_val,
            "created_at": now,
            "updated_at": now,
        })
        if note is not None:
            plan["note"] = note
        errs = S.plan_errors(plan)
        if errs:
            return "error", {"error": "；".join(errs)}
        doc.setdefault("plans", []).append(plan)
        write_doc(doc, ctx=ctx)
        append_flow({
            "ts": now,
            "trade_date": S.today8(),
            "dp_id": dp,
            "theme": plan.get("theme") or "",
            "from": None,
            "to": S.PENDING,
            "reason": "新增条件",
            "exit": plan.get("exit"),
            "by": "user",
            "trigger_values": [],
            "delivery": {},
        }, ctx=ctx)
        return "added", plan


def remove_plan(dp_id: str, *, ctx: Any = None) -> bool:
    with store_lock(ctx):
        doc = read_doc()
        plans = doc.get("plans") or []
        target = find_plan({"plans": plans}, dp_id)
        if target is None:
            return False
        doc["plans"] = [p for p in plans if str(p.get("dp_id")) != str(dp_id)]
        write_doc(doc, ctx=ctx)
        append_flow({
            "ts": S.now_str(),
            "trade_date": S.today8(),
            "dp_id": dp_id,
            "theme": target.get("theme") or "",
            "from": target.get("state"),
            "to": "REMOVED",
            "reason": "删除条件",
            "exit": None,
            "by": "user",
            "trigger_values": [],
            "delivery": {},
        }, ctx=ctx)
        return True


def set_enabled(
    dp_id: str,
    enabled: bool,
    *,
    by: str = "user",
    ctx: Any = None,
) -> Optional[Dict[str, Any]]:
    """手工开/关：只改 enabled 通道，不删记录。"""
    with store_lock(ctx):
        doc = read_doc()
        p = find_plan(doc, dp_id)
        if p is None:
            return None
        p["enabled"] = bool(enabled)
        p["updated_at"] = S.now_str()
        target = S.PENDING if enabled else S.CLOSED
        rec = None
        src = str(p.get("state") or S.PENDING)
        if S.transition_allowed(src, target) and src != target:
            p["state"] = target
            p["state_since"] = p["updated_at"]
            rec = {
                "ts": p["updated_at"],
                "trade_date": S.today8(),
                "dp_id": dp_id,
                "theme": p.get("theme") or "",
                "from": src,
                "to": target,
                "reason": "手工开启" if enabled else "手工关闭",
                "exit": p.get("exit"),
                "by": by,
                "trigger_values": [],
                "delivery": {},
            }
        write_doc(doc, ctx=ctx)
        if rec:
            append_flow(rec, ctx=ctx)
        return p


def update_expiry(
    dp_id: str,
    *,
    ttl_days: Any = None,
    expires_at: Any = None,
    by: str = "user",
    ctx: Any = None,
) -> Optional[Dict[str, Any]]:
    """更新单条预警的有效期（ttl_days / expires_at，双 None 表示长期有效），写盘并记流水。"""
    with store_lock(ctx):
        doc = read_doc()
        p = find_plan(doc, dp_id)
        if p is None:
            return None
        base_date = S.parse_date10(p.get("created_at"))
        ttl_val, exp_val = S.coerce_expiry(ttl_days, expires_at, base_date=base_date)
        now = S.now_str()
        p["ttl_days"] = ttl_val
        p["expires_at"] = exp_val
        p["updated_at"] = now
        write_doc(doc, ctx=ctx)
        if ttl_val is not None and exp_val:
            desc = f"{ttl_val}天（到期 {exp_val}）"
        elif exp_val:
            desc = f"到期 {exp_val}"
        else:
            desc = "长期有效"
        st = str(p.get("state") or S.PENDING)
        append_flow({
            "ts": now,
            "trade_date": S.today8(),
            "dp_id": dp_id,
            "theme": p.get("theme") or "",
            "from": st,
            "to": st,
            "reason": f"调整有效期：{desc}",
            "exit": p.get("exit"),
            "by": by,
            "trigger_values": [],
            "delivery": {},
        }, ctx=ctx)
        return p


def set_card_order(order: List[str], *, ctx: Any = None) -> List[str]:
    """记下主人拖过的卡片顺序（meta.card_order）。"""
    keys = [str(k) for k in (order or []) if isinstance(k, str) and k]
    with store_lock(ctx):
        doc = read_doc()
        doc.setdefault("meta", {})["card_order"] = keys
        write_doc(doc, ctx=ctx)
    return keys


def set_channels(channels: Dict[str, Any], *, ctx: Any = None) -> Dict[str, bool]:
    """三个提醒开关（页内/声音/QQ），存 meta.channels。"""
    with store_lock(ctx):
        doc = read_doc()
        meta = doc.setdefault("meta", {})
        cur = {
            k: bool((meta.get("channels") or {}).get(k, v))
            for k, v in S.DEFAULT_CHANNELS.items()
        }
        for k in S.DEFAULT_CHANNELS:
            if k in (channels or {}):
                cur[k] = bool(channels[k])
        meta["channels"] = cur
        write_doc(doc, ctx=ctx)
        return cur


def snapshot(trade_date: Optional[str] = None) -> Dict[str, Any]:
    """页面用的完整只读快照：条件 + 流水 + 统计 + 枚举表。"""
    doc = read_doc()
    today = str(trade_date or S.today8())
    plans = doc.get("plans") or []
    flow = read_flow(200, trade_date=today)
    stats = {
        "total": len(plans),
        "enabled": 0,
        "monitoring": 0,
        "hit_today": 0,
        "closed": 0,
        "by_exit": {S.EXIT_L1: 0, S.EXIT_L2: 0},
        "by_origin": {o: 0 for o in S.ALERT_ORIGINS},
    }
    for p in plans:
        if p.get("enabled") is not False:
            stats["enabled"] += 1
        if p.get("state") == S.MONITORING:
            stats["monitoring"] += 1
        if p.get("state") in (S.HIT, S.PUSHED, S.WOKEN):
            stats["hit_today"] += 1
        if p.get("state") == S.CLOSED:
            stats["closed"] += 1
        stats["by_exit"][str(p.get("exit") or S.EXIT_L2)] = \
            stats["by_exit"].get(str(p.get("exit") or S.EXIT_L2), 0) + 1
        og = S.origin_of(p)
        stats["by_origin"][og] = stats["by_origin"].get(og, 0) + 1
    return {
        "ok": True,
        "schema_version": S.SCHEMA_VERSION,
        "trade_date": today,
        "updated_at": (doc.get("meta") or {}).get("updated_at"),
        "channels": (doc.get("meta") or {}).get("channels") or dict(S.DEFAULT_CHANNELS),
        "card_order": (doc.get("meta") or {}).get("card_order") or [],
        "stats": stats,
        "plans": plans,
        "flow": flow,
        "enums": {
            "states": S.public_state_table(),
            "exits": [{"code": k, "name": v} for k, v in S.EXIT_CN.items()],
            "sources": [{"code": k, "name": v} for k, v in S.SOURCE_CN.items()],
            "origins": [{"code": k, "name": v} for k, v in S.ORIGIN_CN.items()],
            "channels": [{"code": k, "name": v} for k, v in S.CHANNEL_CN.items()],
        },
    }
