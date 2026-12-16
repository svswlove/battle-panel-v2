# -*- coding: utf-8 -*-
"""alert/schema.py · 预警域枚举、状态机与条目规范化（插件内自包含）。"""
from __future__ import annotations

import datetime
import json
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 2

PENDING, MONITORING, HIT, PUSHED, WOKEN, EXPIRED, CLOSED = (
    "PENDING", "MONITORING", "HIT", "PUSHED", "WOKEN", "EXPIRED", "CLOSED",
)
ALERT_STATES: Tuple[str, ...] = (PENDING, MONITORING, HIT, PUSHED, WOKEN, EXPIRED, CLOSED)
STATE_CN: Dict[str, str] = {
    PENDING: "待激活", MONITORING: "监控中", HIT: "命中", PUSHED: "已交付",
    WOKEN: "已唤醒", EXPIRED: "失效", CLOSED: "手工关闭",
}
STATE_ORDER: Tuple[str, ...] = (PENDING, MONITORING, HIT, PUSHED, WOKEN, EXPIRED)
DAY_TERMINAL = frozenset((EXPIRED,))
HARD_TERMINAL = frozenset((CLOSED,))
_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    PENDING: (MONITORING, EXPIRED, CLOSED), MONITORING: (HIT, EXPIRED, CLOSED, PENDING),
    HIT: (PUSHED, WOKEN, MONITORING, CLOSED), PUSHED: (MONITORING, EXPIRED, CLOSED),
    WOKEN: (MONITORING, EXPIRED, CLOSED), EXPIRED: (PENDING, MONITORING, CLOSED), CLOSED: (PENDING,),
}

EXIT_L1, EXIT_L2 = "L1", "L2"
ALERT_EXITS: Tuple[str, ...] = (EXIT_L1, EXIT_L2)
EXIT_CN: Dict[str, str] = {EXIT_L1: "唤醒夏天", EXIT_L2: "直推主人"}
EXIT_STATE: Dict[str, str] = {EXIT_L1: WOKEN, EXIT_L2: PUSHED}

DELIVERY_QUEUED, DELIVERY_SENT, DELIVERY_CONFIRMED, DELIVERY_FAILED, DELIVERY_SILENT = (
    "queued", "sent", "confirmed", "failed", "silent",
)
DELIVERY_STATES: Tuple[str, ...] = (
    DELIVERY_QUEUED, DELIVERY_SENT, DELIVERY_CONFIRMED, DELIVERY_FAILED, DELIVERY_SILENT,
)
DELIVERY_CN: Dict[str, str] = {
    DELIVERY_QUEUED: "已入队", DELIVERY_SENT: "已发出", DELIVERY_CONFIRMED: "已确认",
    DELIVERY_FAILED: "未送达", DELIVERY_SILENT: "静默",
}
DELIVERY_RANK: Dict[str, int] = {
    DELIVERY_CONFIRMED: 3, DELIVERY_SENT: 2, DELIVERY_QUEUED: 1, DELIVERY_FAILED: 0, DELIVERY_SILENT: -1,
}

SOURCE_SESSION, SOURCE_KLINE, SOURCE_BOOTSTRAP, SOURCE_MORNING, SOURCE_LEGACY = (
    "session", "kline", "bootstrap", "morning", "legacy",
)
ALERT_SOURCES: Tuple[str, ...] = (
    SOURCE_SESSION, SOURCE_KLINE, SOURCE_BOOTSTRAP, SOURCE_MORNING, SOURCE_LEGACY,
)
SOURCE_CN: Dict[str, str] = {
    SOURCE_SESSION: "会话设置", SOURCE_KLINE: "K线右键", SOURCE_BOOTSTRAP: "关注池灌表",
    SOURCE_MORNING: "早盘晨检", SOURCE_LEGACY: "历史存量",
}

ORIGIN_MANUAL, ORIGIN_REVIEW, ORIGIN_AUTO = "manual", "review", "auto"
ALERT_ORIGINS: Tuple[str, ...] = (ORIGIN_MANUAL, ORIGIN_REVIEW, ORIGIN_AUTO)
ORIGIN_CN: Dict[str, str] = {ORIGIN_MANUAL: "手动", ORIGIN_REVIEW: "复盘", ORIGIN_AUTO: "自选池"}
NOTIFY_ORIGINS: frozenset = frozenset((ORIGIN_MANUAL, ORIGIN_REVIEW))

DEFAULT_CHANNELS: Dict[str, bool] = {"page": True, "sound": True, "qq": True}
CHANNEL_CN: Dict[str, str] = {"page": "页内", "sound": "声音", "qq": "QQ"}
TTL_DAYS_MIN, TTL_DAYS_MAX = 1, 365


def read_json_dict(path: str) -> Optional[dict]:
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else None
    except (OSError, ValueError):
        return None


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today8() -> str:
    return datetime.datetime.now().strftime("%Y%m%d")


def parse_date10(value: Any) -> Optional[datetime.date]:
    s = str(value or "").strip()[:10]
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def normalize_delivery(delivery: Dict[str, Any], exit_: Optional[str] = None) -> Dict[str, Any]:
    out = dict(delivery or {})
    if out.get("silent"):
        return {**out, "status": DELIVERY_SILENT, "status_cn": DELIVERY_CN[DELIVERY_SILENT]}
    key = "wake" if str(exit_ or out.get("exit") or EXIT_L2).upper() == EXIT_L1 else "qq"
    ch = out.get(key)
    if not isinstance(ch, dict):
        return out
    status = str(ch.get("status") or "").lower()
    if status not in DELIVERY_STATES:
        status = DELIVERY_CONFIRMED if ch.get("msg_id") else (DELIVERY_QUEUED if ch.get("ok") else DELIVERY_FAILED)
    return {
        **out, key: {**ch, "status": status},
        "status": status, "status_cn": DELIVERY_CN.get(status, status),
        "msg_id": ch.get("msg_id"), "msg_ts": ch.get("msg_ts"),
    }


def delivery_status(delivery: Dict[str, Any], exit_: Optional[str] = None) -> str:
    return str(normalize_delivery(delivery, exit_).get("status") or DELIVERY_QUEUED)


def origin_from_source(source: Any) -> str:
    return ORIGIN_MANUAL if str(source or "") in (SOURCE_SESSION, SOURCE_KLINE) else ORIGIN_AUTO


def origin_of(plan: Dict[str, Any]) -> str:
    o = str((plan or {}).get("origin") or "").strip().lower()
    return o if o in ALERT_ORIGINS else origin_from_source((plan or {}).get("source"))


def notify_allowed(plan: Dict[str, Any]) -> bool:
    return origin_of(plan) in NOTIFY_ORIGINS


def coerce_expiry(
    ttl_days: Any = None, expires_at: Any = None, *, base_date: Optional[datetime.date] = None,
) -> Tuple[Optional[int], Optional[str]]:
    anchor = base_date or datetime.date.today()
    ttl_val: Optional[int] = None
    if ttl_days is not None and str(ttl_days).strip() != "":
        if isinstance(ttl_days, bool) or (isinstance(ttl_days, float) and not ttl_days.is_integer()):
            raise ValueError(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 的整数")
        try:
            ttl_val = int(ttl_days)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 的整数") from exc
        if not (TTL_DAYS_MIN <= ttl_val <= TTL_DAYS_MAX):
            raise ValueError(f"ttl_days 须在 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 范围内，收到 {ttl_val}")

    exp_val: Optional[str] = None
    if expires_at is not None and str(expires_at).strip() != "":
        raw = str(expires_at).strip()
        d = parse_date10(raw) if len(raw) == 10 else None
        if len(raw) != 10:
            raise ValueError("expires_at 须为 YYYY-MM-DD 格式")
        if d is None:
            raise ValueError("expires_at 须为合法的 YYYY-MM-DD 日期")
        exp_val = d.strftime("%Y-%m-%d")
        if ttl_val is None and TTL_DAYS_MIN <= (d - anchor).days <= TTL_DAYS_MAX:
            ttl_val = (d - anchor).days

    if ttl_val is not None and exp_val is None:
        exp_val = (anchor + datetime.timedelta(days=ttl_val)).strftime("%Y-%m-%d")
    return ttl_val, exp_val


def transition_allowed(src: str, dst: str) -> bool:
    return src == dst or dst in _TRANSITIONS.get(str(src), ())


def normalize_plan(p: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(p, dict):
        return {}
    out = dict(p)
    src = str(out.get("source") or SOURCE_LEGACY)
    state = str(out.get("state") or PENDING).upper()
    out.update(
        exit=coerce_exit(out.get("exit"), EXIT_L2),
        source=src if src in ALERT_SOURCES else SOURCE_LEGACY,
        state=state if state in ALERT_STATES else PENDING,
        enabled=out.get("enabled") is not False,
        origin=origin_of(out),
    )
    out.setdefault("state_since", out.get("updated_at") or out.get("created_at") or now_str())
    for k, dv in (("last_hit", None), ("note", ""), ("ttl_days", None), ("expires_at", None)):
        out.setdefault(k, dv)
    return out


def plan_errors(p: Dict[str, Any]) -> List[str]:
    errs = [] if str(p.get("dp_id") or "").strip() else ["缺 dp_id"]
    for k, allowed, up in (("exit", ALERT_EXITS, True), ("source", ALERT_SOURCES, False),
                           ("state", ALERT_STATES, True), ("origin", ALERT_ORIGINS, False)):
        v = str(p.get(k) or "")
        if (v.upper() if up else v) not in allowed:
            errs.append(f"{k} 须为 {'/'.join(allowed)}")
    ttl, exp = p.get("ttl_days"), p.get("expires_at")
    if ttl is not None and (isinstance(ttl, bool) or not isinstance(ttl, int) or not (TTL_DAYS_MIN <= ttl <= TTL_DAYS_MAX)):
        errs.append(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 整数或 None")
    if exp is not None and (not isinstance(exp, str) or len(exp) != 10 or parse_date10(exp) is None):
        errs.append("expires_at 须为 YYYY-MM-DD 或 None")
    return errs


def kind_of(plan: Dict[str, Any]) -> str:
    k = str(plan.get("kind") or "").strip()
    if k:
        return k
    parts = str(plan.get("dp_id") or "").split("-")
    return parts[1] if len(parts) > 2 else ""


def assert_types_consistent(alert_types) -> List[str]:
    return [f"类型名须大写：{t!r}" for t in alert_types if not isinstance(t, str) or not t.isupper()]


def public_state_table() -> List[Dict[str, Any]]:
    return [{"code": s, "name": STATE_CN[s]} for s in STATE_ORDER] + [
        {"code": s, "name": STATE_CN[s], "terminal": True} for s in ALERT_STATES if s in HARD_TERMINAL
    ]


def coerce_exit(value: Optional[str], default: str = EXIT_L2) -> str:
    v = str(value or "").strip().upper()
    return v if v in ALERT_EXITS else default
