# -*- coding: utf-8 -*-
"""tools/agent_arena/auth.py · 席位管理、Token 哈希鉴权、session_epoch 单活锁、限频与日志脱敏。"""
from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import threading
import time
from typing import Any

from tools.agent_arena.storage import (
    ArenaStorage,
    VALID_WAKE_TRANSPORTS,
    now_str,
    redact_tokens,
    today8,
    validate_agent_id,
)

VALID_STYLE_PROFILES: tuple[str, ...] = ("balanced", "short_term", "value")


class ArenaError(Exception):
    """Agent Arena 网关统一业务异常。"""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        error_code: str = "arena_error",
        details: dict[str, Any] | None = None,
    ) -> None:
        self.status_code = int(status_code)
        self.error_code = str(error_code)
        self.details = dict(details or {})
        super().__init__(redact_tokens(str(message)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": False,
            "error": self.error_code,
            "status_code": self.status_code,
            "message": redact_tokens(str(self)),
            **(self.details or {}),
        }


class ArenaAuthError(ArenaError):
    def __init__(self, message: str = "无效或缺失的本机 Arena Token") -> None:
        super().__init__(message, status_code=401, error_code="unauthorized")


class ArenaForbiddenError(ArenaError):
    def __init__(self, message: str, *, error_code: str = "forbidden") -> None:
        super().__init__(message, status_code=403, error_code=error_code)


class ArenaEpochConflictError(ArenaError):
    def __init__(self, *, provided: int | None, current: int) -> None:
        super().__init__(
            f"写操作被拒：当前席位已由新会话接管（provided_epoch={provided}, current_epoch={current}），"
            "请调用 arena_resume() 接管或仅执行只读查询。",
            status_code=409,
            error_code="session_superseded",
            details={"provided_epoch": provided, "current_epoch": current},
        )


class ArenaRateLimitError(ArenaError):
    def __init__(self, agent_id: str, retry_after_s: float) -> None:
        super().__init__(
            f"席位 {agent_id} 请求过频，请在 {retry_after_s:.1f}s 后重试。",
            status_code=429,
            error_code="rate_limited",
            details={"retry_after_s": round(retry_after_s, 2)},
        )


class ArenaValidationError(ArenaError):
    def __init__(self, message: str, *, error_code: str = "validation_error", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, status_code=400, error_code=error_code, details=details)


def generate_token() -> str:
    return f"arena_tok_{secrets.token_urlsafe(24)}"


def hash_token(raw_token: str, *, salt_hex: str | None = None) -> str:
    if not raw_token or not isinstance(raw_token, str):
        raise ValueError("token 不能为空")
    salt = salt_hex or secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}:{raw_token}".encode("utf-8")).hexdigest()
    return f"sha256${salt}${digest}"


def verify_token_hash(raw_token: str, stored_hash: str) -> bool:
    if not raw_token or not stored_hash:
        return False
    parts = str(stored_hash).split("$")
    if len(parts) != 3 or parts[0] != "sha256" or not parts[1] or not parts[2]:
        return False
    expected = hash_token(raw_token, salt_hex=parts[1])
    return hmac.compare_digest(expected, stored_hash)


class TokenRedactingFilter(logging.Filter):
    """确保任何日志记录中都不会泄露明文 arena_tok_*。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_tokens(record.msg)
        if record.args:
            record.args = redact_tokens(record.args)
        return True


class TokenBucketLimiter:
    """单 Agent 隔离令牌桶限频器（防单一外部 Agent 刷爆网关与行情源）。"""

    def __init__(self, *, capacity: float = 30.0, refill_per_sec: float = 3.0) -> None:
        self.capacity = max(1.0, float(capacity))
        self.refill_per_sec = max(0.05, float(refill_per_sec))
        self._lock = threading.Lock()
        self._buckets: dict[str, tuple[float, float]] = {}

    def consume(self, agent_id: str, cost: float = 1.0) -> None:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(agent_id, (self.capacity, now))
            elapsed = max(0.0, now - last)
            tokens = min(self.capacity, tokens + elapsed * self.refill_per_sec)
            if tokens < cost:
                retry_s = (cost - tokens) / self.refill_per_sec
                self._buckets[agent_id] = (tokens, now)
                raise ArenaRateLimitError(agent_id, retry_s)
            self._buckets[agent_id] = (tokens - cost, now)


class AuthManager:
    """席位注册、Token 签发/作废/校验、AP 日预算与 session_epoch 单活锁管理。"""

    def __init__(self, storage: ArenaStorage, *, limiter: TokenBucketLimiter | None = None) -> None:
        self.storage = storage
        self.limiter = limiter or TokenBucketLimiter()

    def create_seat(
        self,
        agent_id: str,
        name: str,
        *,
        style_profile: str = "balanced",
        ap_daily_budget: int = 8,
        wake_transport: str = "inbox_only",
    ) -> tuple[dict[str, Any], str]:
        aid = validate_agent_id(agent_id)
        style = str(style_profile or "balanced").strip().lower()
        if style not in VALID_STYLE_PROFILES:
            raise ArenaValidationError(f"不支持的 style_profile: {style!r}（可选 {VALID_STYLE_PROFILES}）")
        wt = str(wake_transport or "inbox_only").strip().lower()
        if wt not in VALID_WAKE_TRANSPORTS:
            raise ArenaValidationError(f"不支持的 wake_transport: {wt!r}（可选 {VALID_WAKE_TRANSPORTS}）")
        if self.storage.get_seat(aid) is not None:
            raise ArenaValidationError(f"席位已存在: {aid}")
        raw_token = generate_token()
        ts = now_str()
        seat: dict[str, Any] = {
            "agent_id": aid,
            "name": str(name or aid).strip() or aid,
            "style_profile": style,
            "sim_uid": f"arena_{aid}",
            "token_hash": hash_token(raw_token),
            "session_epoch": 0,
            "status": "PENDING_CHECKIN",
            "ap_daily_budget": max(1, min(30, int(ap_daily_budget))),
            "ap_used_today": 0,
            "ap_date": today8(),
            "wake_transport": wt,
            "client_type": "",
            "dojo_uids": [],
            "active_replay_uid": None,
            "replay_uids": [],
            "created_at": ts,
            "last_seen_at": None,
        }
        self.storage.ensure_agent_layout(aid)
        saved = self.storage.save_seat(seat)
        return saved, raw_token

    def revoke_or_rotate_token(self, agent_id: str, *, rotate: bool = False) -> tuple[dict[str, Any], str | None]:
        aid = validate_agent_id(agent_id)
        new_raw = generate_token() if rotate else None
        new_hash = hash_token(new_raw) if new_raw else ""

        def _mut(seat: dict[str, Any]) -> None:
            seat["token_hash"] = new_hash
            seat["revoked_at"] = now_str()
            seat["status"] = "PENDING_CHECKIN" if rotate else "PAUSED"

        try:
            updated = self.storage.mutate_seat(aid, _mut)
        except KeyError as exc:
            raise ArenaValidationError(str(exc)) from None
        return updated, new_raw

    def authenticate(self, raw_token: str | None, *, consume_rate: bool = True) -> dict[str, Any]:
        tok = str(raw_token or "").strip()
        if not tok:
            raise ArenaAuthError("缺少本机 Arena Token（请通过 Authorization: Bearer <token> 或参数传入）")
        matched_id: str | None = None
        for seat in self.storage.list_seats():
            if verify_token_hash(tok, str(seat.get("token_hash") or "")):
                matched_id = str(seat["agent_id"])
                break
        if matched_id is None:
            raise ArenaAuthError("Arena Token 无效或已被作废")
        if consume_rate:
            self.limiter.consume(matched_id)

        def _touch(s: dict[str, Any]) -> None:
            if s.get("status") == "PAUSED":
                raise ArenaForbiddenError(f"席位 {matched_id} 已暂停/作废，禁止访问", error_code="seat_paused")
            d8 = today8()
            if str(s.get("ap_date") or "") != d8:
                s["ap_date"] = d8
                s["ap_used_today"] = 0
            s["last_seen_at"] = now_str()

        return self.storage.mutate_seat(matched_id, _touch)

    def require_write_epoch(self, seat: dict[str, Any], session_epoch: int | None) -> int:
        current = int(seat.get("session_epoch") or 0)
        if current < 1:
            raise ArenaValidationError(
                "席位尚未报到（session_epoch=0），请先调用 arena_checkin() 完成报到。",
                error_code="not_checked_in",
            )
        if session_epoch is None:
            raise ArenaEpochConflictError(provided=None, current=current)
        try:
            provided = int(session_epoch)
        except (TypeError, ValueError):
            raise ArenaEpochConflictError(provided=None, current=current) from None
        if provided != current:
            raise ArenaEpochConflictError(provided=provided, current=current)
        return current
