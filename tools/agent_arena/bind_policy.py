# -*- coding: utf-8 -*-
"""tools/agent_arena/bind_policy.py · 默认拒绝、按会话 ARENA-BIND 握手授权与 1:1 防撞锁策略。"""
from __future__ import annotations

from typing import Any

from tools.agent_arena.storage import ArenaStorage

# 可选应急熔断黑名单（默认为空；日常保护依赖精确 ARENA-BIND:<tag> 握手，而非写死宠物名）
EMERGENCY_BLOCKED_HANA_AGENTS: frozenset[str] = frozenset()
VERIFIED_BIND_SOURCES: frozenset[str] = frozenset({"bind_tag", "manual"})


def is_binding_eligible(seat: dict[str, Any], bound: dict[str, Any] | None = None) -> tuple[bool, str]:
    bs = bound if isinstance(bound, dict) else (seat.get("bound_session") if isinstance(seat.get("bound_session"), dict) else {})
    if not isinstance(bs, dict) or not str(bs.get("session_id") or "").strip():
        return False, "no_bound_session"
    src = str(bs.get("binding_source") or "legacy_unverified").strip().lower()
    raw_enabled = bs.get("auto_wake_enabled")
    enabled = raw_enabled if isinstance(raw_enabled, bool) else (src in VERIFIED_BIND_SOURCES)
    if src not in VERIFIED_BIND_SOURCES:
        return False, "binding_unverified"
    if not enabled:
        return False, "wake_disabled"
    haid = str(bs.get("agent_id") or "").strip().lower()
    if haid and haid in EMERGENCY_BLOCKED_HANA_AGENTS:
        return False, f"blocked_hana_agent:{haid}"
    return True, "ok"


def check_session_collision(storage: ArenaStorage, agent_id: str, session_id: str) -> str | None:
    aid = str(agent_id or "").strip().lower()
    sid = str(session_id or "").strip()
    if not sid:
        return None
    for s in storage.list_seats() or []:
        if not isinstance(s, dict):
            continue
        other = str(s.get("agent_id") or "").strip().lower()
        if not other or other == aid or str(s.get("status") or "") == "PAUSED":
            continue
        obs = s.get("bound_session") if isinstance(s.get("bound_session"), dict) else {}
        if str(obs.get("state") or "BOUND").upper() == "LOST":
            continue
        if str(obs.get("session_id") or "").strip() == sid:
            return other
    return None


def record_wake_result(storage: ArenaStorage, agent_id: str, status: str, reason_code: str, now_s: str) -> None:
    def _mut(s: dict[str, Any]) -> None:
        bs = s.get("bound_session")
        if isinstance(bs, dict):
            bs["last_wake_result"] = {"status": status, "reason_code": reason_code, "at": now_s}
    storage.mutate_seat(agent_id, _mut)
