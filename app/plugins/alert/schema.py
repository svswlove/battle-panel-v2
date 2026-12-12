# -*- coding: utf-8 -*-
"""alert/schema.py · 预警域枚举、状态机与条目规范化（插件内自包含）。"""
from __future__ import annotations

import datetime
from typing import Any, Dict, List, Optional, Tuple

SCHEMA_VERSION = 2

# ---------------------------------------------------------------- 生命周期状态

PENDING = "PENDING"
MONITORING = "MONITORING"
HIT = "HIT"
PUSHED = "PUSHED"
WOKEN = "WOKEN"
EXPIRED = "EXPIRED"
CLOSED = "CLOSED"

ALERT_STATES: Tuple[str, ...] = (PENDING, MONITORING, HIT, PUSHED, WOKEN, EXPIRED, CLOSED)

STATE_CN: Dict[str, str] = {
    PENDING: "待激活",
    MONITORING: "监控中",
    HIT: "命中",
    PUSHED: "已交付",
    WOKEN: "已唤醒",
    EXPIRED: "失效",
    CLOSED: "手工关闭",
}

STATE_ORDER: Tuple[str, ...] = (PENDING, MONITORING, HIT, PUSHED, WOKEN, EXPIRED)

DAY_TERMINAL = frozenset((EXPIRED,))
HARD_TERMINAL = frozenset((CLOSED,))

_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    PENDING: (MONITORING, EXPIRED, CLOSED),
    MONITORING: (HIT, EXPIRED, CLOSED, PENDING),
    HIT: (PUSHED, WOKEN, MONITORING, CLOSED),
    PUSHED: (MONITORING, EXPIRED, CLOSED),
    WOKEN: (MONITORING, EXPIRED, CLOSED),
    EXPIRED: (PENDING, MONITORING, CLOSED),
    CLOSED: (PENDING,),
}

# ---------------------------------------------------------------- 出口

EXIT_L1 = "L1"
EXIT_L2 = "L2"
ALERT_EXITS: Tuple[str, ...] = (EXIT_L1, EXIT_L2)
EXIT_CN: Dict[str, str] = {EXIT_L1: "唤醒夏天", EXIT_L2: "直推主人"}
EXIT_STATE: Dict[str, str] = {EXIT_L1: WOKEN, EXIT_L2: PUSHED}

# ---------------------------------------------------------------- 送达程度（delivery）

DELIVERY_QUEUED = "queued"
DELIVERY_SENT = "sent"
DELIVERY_CONFIRMED = "confirmed"
DELIVERY_FAILED = "failed"
DELIVERY_SILENT = "silent"

DELIVERY_STATES: Tuple[str, ...] = (
    DELIVERY_QUEUED, DELIVERY_SENT, DELIVERY_CONFIRMED, DELIVERY_FAILED, DELIVERY_SILENT)
DELIVERY_CN: Dict[str, str] = {
    DELIVERY_QUEUED: "已入队",
    DELIVERY_SENT: "已发出",
    DELIVERY_CONFIRMED: "已确认",
    DELIVERY_FAILED: "未送达",
    DELIVERY_SILENT: "静默",
}
DELIVERY_RANK: Dict[str, int] = {
    DELIVERY_CONFIRMED: 3, DELIVERY_SENT: 2, DELIVERY_QUEUED: 1, DELIVERY_FAILED: 0,
    DELIVERY_SILENT: -1}


def normalize_delivery(delivery: Dict[str, Any], exit_: Optional[str] = None) -> Dict[str, Any]:
    """出口回执 → 补齐 `status`。"""
    out = dict(delivery or {})
    if out.get("silent"):
        out["status"] = DELIVERY_SILENT
        out["status_cn"] = DELIVERY_CN[DELIVERY_SILENT]
        return out
    ex = str(exit_ or out.get("exit") or EXIT_L2).upper()
    ch = out.get("wake" if ex == EXIT_L1 else "qq")
    if not isinstance(ch, dict):
        return out
    status = str(ch.get("status") or "").lower()
    if status not in DELIVERY_STATES:
        status = DELIVERY_QUEUED if ch.get("ok") else DELIVERY_FAILED
        if ch.get("msg_id"):
            status = DELIVERY_CONFIRMED
    ch = dict(ch)
    ch["status"] = status
    out["wake" if ex == EXIT_L1 else "qq"] = ch
    out["status"] = status
    out["status_cn"] = DELIVERY_CN.get(status, status)
    out["msg_id"] = ch.get("msg_id")
    out["msg_ts"] = ch.get("msg_ts")
    return out


def delivery_status(delivery: Dict[str, Any], exit_: Optional[str] = None) -> str:
    """从回执里取送达程度（旧数据没有 status 时退回 ok/msg_id 推断）。"""
    return str(normalize_delivery(delivery, exit_).get("status") or DELIVERY_QUEUED)


# ---------------------------------------------------------------- 来源（入口，非触达）

SOURCE_SESSION = "session"
SOURCE_KLINE = "kline"
SOURCE_BOOTSTRAP = "bootstrap"
SOURCE_MORNING = "morning"
SOURCE_LEGACY = "legacy"

ALERT_SOURCES: Tuple[str, ...] = (
    SOURCE_SESSION, SOURCE_KLINE, SOURCE_BOOTSTRAP, SOURCE_MORNING, SOURCE_LEGACY)
SOURCE_CN: Dict[str, str] = {
    SOURCE_SESSION: "会话设置",
    SOURCE_KLINE: "K线右键",
    SOURCE_BOOTSTRAP: "关注池灌表",
    SOURCE_MORNING: "早盘晨检",
    SOURCE_LEGACY: "历史存量",
}

# ---------------------------------------------------------------- 触达来源（origin）

ORIGIN_MANUAL = "manual"
ORIGIN_REVIEW = "review"
ORIGIN_AUTO = "auto"

ALERT_ORIGINS: Tuple[str, ...] = (ORIGIN_MANUAL, ORIGIN_REVIEW, ORIGIN_AUTO)
ORIGIN_CN: Dict[str, str] = {ORIGIN_MANUAL: "手动", ORIGIN_REVIEW: "复盘", ORIGIN_AUTO: "自选池"}
NOTIFY_ORIGINS: frozenset = frozenset((ORIGIN_MANUAL, ORIGIN_REVIEW))


def origin_from_source(source: Any) -> str:
    """条目没写 origin 时按 source 兜底：人现场加的 → manual，其余 → auto。"""
    return ORIGIN_MANUAL if str(source or "") in (SOURCE_SESSION, SOURCE_KLINE) else ORIGIN_AUTO


def origin_of(plan: Dict[str, Any]) -> str:
    """条目 → origin 三值（存储里有合法值就用它，否则按 source 兜底）。"""
    o = str((plan or {}).get("origin") or "").strip().lower()
    if o in ALERT_ORIGINS:
        return o
    return origin_from_source((plan or {}).get("source"))


def notify_allowed(plan: Dict[str, Any]) -> bool:
    """这条命中后要不要触达（auto 一律 False）。"""
    return origin_of(plan) in NOTIFY_ORIGINS


# ---------------------------------------------------------------- 提醒方式（三个独立开关）

DEFAULT_CHANNELS: Dict[str, bool] = {"page": True, "sound": True, "qq": True}
CHANNEL_CN: Dict[str, str] = {"page": "页内", "sound": "声音", "qq": "QQ"}

TTL_DAYS_MIN = 1
TTL_DAYS_MAX = 365


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today8() -> str:
    return datetime.datetime.now().strftime("%Y%m%d")


def parse_date10(value: Any) -> Optional[datetime.date]:
    """解析 YYYY-MM-DD（允许后接时间后缀）；无效返回 None。"""
    s = str(value or "").strip()
    if len(s) < 10:
        return None
    head = s[:10]
    if len(head) != 10 or head[4] != "-" or head[7] != "-":
        return None
    try:
        return datetime.datetime.strptime(head, "%Y-%m-%d").date()
    except ValueError:
        return None


def coerce_expiry(
    ttl_days: Any = None,
    expires_at: Any = None,
    *,
    base_date: Optional[datetime.date] = None,
) -> Tuple[Optional[int], Optional[str]]:
    """校验并规整有效期 (ttl_days, expires_at)。

    - 两者皆空 → (None, None)（长期有效）
    - 给 ttl_days（1..365 整数）→ 未显式给 expires_at 时按 base_date + ttl_days 推导 YYYY-MM-DD
    - 仅给 expires_at（严格 YYYY-MM-DD）→ 若与 base_date 差值在 1..365 内同时回填 ttl_days
    """
    anchor = base_date or datetime.date.today()

    ttl_val: Optional[int] = None
    if ttl_days is not None and str(ttl_days).strip() != "":
        if isinstance(ttl_days, bool):
            raise ValueError(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 的整数")
        if isinstance(ttl_days, float) and not ttl_days.is_integer():
            raise ValueError(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 的整数")
        try:
            ttl_val = int(ttl_days)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 的整数") from exc
        if ttl_val < TTL_DAYS_MIN or ttl_val > TTL_DAYS_MAX:
            raise ValueError(f"ttl_days 须在 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 范围内，收到 {ttl_val}")

    exp_val: Optional[str] = None
    if expires_at is not None and str(expires_at).strip() != "":
        raw = str(expires_at).strip()
        if len(raw) != 10:
            raise ValueError("expires_at 须为 YYYY-MM-DD 格式")
        d = parse_date10(raw)
        if d is None:
            raise ValueError("expires_at 须为合法的 YYYY-MM-DD 日期")
        exp_val = d.strftime("%Y-%m-%d")
        if ttl_val is None:
            diff = (d - anchor).days
            if TTL_DAYS_MIN <= diff <= TTL_DAYS_MAX:
                ttl_val = diff

    if ttl_val is not None and exp_val is None:
        exp_val = (anchor + datetime.timedelta(days=ttl_val)).strftime("%Y-%m-%d")

    return ttl_val, exp_val


# ---------------------------------------------------------------- 校验 / 规范化

def transition_allowed(src: str, dst: str) -> bool:
    """状态跃迁白名单。同态视为幂等允许。"""
    if src == dst:
        return True
    return dst in _TRANSITIONS.get(str(src), ())


def normalize_plan(p: Dict[str, Any]) -> Dict[str, Any]:
    """v1/v2 条目 → 补齐 v2 字段（就地返回新 dict，不写盘）。"""
    if not isinstance(p, dict):
        return {}
    out = dict(p)
    out["exit"] = str(out.get("exit") or EXIT_L2).upper()
    if out["exit"] not in ALERT_EXITS:
        out["exit"] = EXIT_L2
    src = str(out.get("source") or SOURCE_LEGACY)
    out["source"] = src if src in ALERT_SOURCES else SOURCE_LEGACY
    state = str(out.get("state") or PENDING).upper()
    out["state"] = state if state in ALERT_STATES else PENDING
    out["enabled"] = out.get("enabled") is not False
    out["origin"] = origin_of(out)
    out.setdefault("state_since", out.get("updated_at") or out.get("created_at") or now_str())
    out.setdefault("last_hit", None)
    out.setdefault("note", "")
    out.setdefault("ttl_days", None)
    out.setdefault("expires_at", None)
    return out


def plan_errors(p: Dict[str, Any]) -> List[str]:
    """v2 条目域字段自检。"""
    errs: List[str] = []
    if not str(p.get("dp_id") or "").strip():
        errs.append("缺 dp_id")
    if str(p.get("exit") or "").upper() not in ALERT_EXITS:
        errs.append("exit 须为 %s" % "/".join(ALERT_EXITS))
    if str(p.get("source") or "") not in ALERT_SOURCES:
        errs.append("source 须为 %s" % "/".join(ALERT_SOURCES))
    if str(p.get("state") or "").upper() not in ALERT_STATES:
        errs.append("state 须为 %s" % "/".join(ALERT_STATES))
    if str(p.get("origin") or "") not in ALERT_ORIGINS:
        errs.append("origin 须为 %s" % "/".join(ALERT_ORIGINS))
    ttl = p.get("ttl_days")
    if ttl is not None:
        if isinstance(ttl, bool) or not isinstance(ttl, int) or not (TTL_DAYS_MIN <= ttl <= TTL_DAYS_MAX):
            errs.append(f"ttl_days 须为 {TTL_DAYS_MIN}..{TTL_DAYS_MAX} 整数或 None")
    exp = p.get("expires_at")
    if exp is not None:
        if not isinstance(exp, str) or len(exp) != 10 or parse_date10(exp) is None:
            errs.append("expires_at 须为 YYYY-MM-DD 或 None")
    return errs


def kind_of(plan: Dict[str, Any]) -> str:
    """条件类型（展示用）。"""
    k = str(plan.get("kind") or "").strip()
    if k:
        return k
    parts = str(plan.get("dp_id") or "").split("-")
    return parts[1] if len(parts) > 2 else ""


def assert_types_consistent(alert_types) -> List[str]:
    """类型表交叉自检。"""
    errs: List[str] = []
    for t in alert_types:
        if not isinstance(t, str) or not t.isupper():
            errs.append("类型名须大写：%r" % (t,))
    return errs


def public_state_table() -> List[Dict[str, Any]]:
    """下发给前端的状态表（顺序 + 中文名）。"""
    return [{"code": s, "name": STATE_CN[s]} for s in STATE_ORDER] + \
           [{"code": s, "name": STATE_CN[s], "terminal": True} for s in ALERT_STATES
            if s in HARD_TERMINAL]


def coerce_exit(value: Optional[str], default: str = EXIT_L2) -> str:
    v = str(value or "").strip().upper()
    return v if v in ALERT_EXITS else default
