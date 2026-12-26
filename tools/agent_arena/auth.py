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

from tools.agent_arena.avatar_spec import PRESET_ORDER, normalize_avatar, pick_free_theme_color
from tools.agent_arena.storage import (
    ArenaStorage,
    VALID_WAKE_TRANSPORTS,
    now_str,
    redact_tokens,
    today8,
    validate_agent_id,
)

VALID_STYLE_PROFILES: tuple[str, ...] = ("balanced", "short_term", "value")
VALID_SEAT_SCOPES: tuple[str, ...] = ("full_trade", "readonly_companion")
DEFAULT_SEAT_SCOPE = "full_trade"
READONLY_ALWAYS_BLOCKED_TOOLS: frozenset[str] = frozenset({
    "place_order",
    "cancel_order",
    "record_pass",
    "set_wake_rules",
    "dojo_order",
    "arena_save_debrief",
    "reset_cash",
    "reset_account",
    "reset_universe",
})


def normalize_seat_scope(raw: Any) -> str:
    val = str(raw or DEFAULT_SEAT_SCOPE).strip().lower()
    if val not in VALID_SEAT_SCOPES:
        raise ArenaValidationError(f"不支持的 scope: {raw!r}（可选 {VALID_SEAT_SCOPES}）", error_code="invalid_scope")
    return val


def is_write_tool_call(tool_name: str, kwargs: dict[str, Any] | None = None) -> bool:
    tn = str(tool_name or "").strip()
    if tn in READONLY_ALWAYS_BLOCKED_TOOLS or tn.startswith("reset_"):
        return True
    kw = kwargs if isinstance(kwargs, dict) else {}
    if tn == "manage_cond_order":
        return str(kw.get("action") or "").strip().lower() != "list"
    if tn == "manage_playbooks":
        return str(kw.get("action") or "list").strip().lower() != "list"
    if tn == "arena_onboard":
        return str(kw.get("action") or "status").strip().lower() != "status"
    if tn == "update_pet_profile":
        return any(kw.get(k) not in (None, "") for k in ("theme_color", "avatar", "chibi_skin", "name"))
    return False


def assert_write_scope(seat: dict[str, Any], *, action_label: str = "交易或状态写操作") -> None:
    if str(seat.get("scope") or DEFAULT_SEAT_SCOPE).strip().lower() == "readonly_companion":
        aid = str(seat.get("agent_id") or "")
        raise ArenaForbiddenError(
            f"席位 {aid} 当前为只读陪看模式（scope='readonly_companion'），网关已拦截写操作：{action_label}。",
            error_code="READONLY_COMPANION_FORBIDDEN",
            details={
                "scope": "readonly_companion",
                "blocked_action": action_label,
                "fix_hint": "该席位仅允许只读行情/持仓查询；如需交易请由主人在面板切换为 full_trade 权限。",
            },
        )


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
    def __init__(self, message: str, *, error_code: str = "forbidden", details: dict[str, Any] | None = None) -> None:
        super().__init__(message, status_code=403, error_code=error_code, details=details)


class ArenaEpochConflictError(ArenaError):
    def __init__(self, *, provided: int | None, current: int) -> None:
        is_higher = provided is not None and provided > current
        err_code = "epoch_invalid" if is_higher else "session_superseded"
        msg = (
            f"写操作被拒：传入 session_epoch 大于当前有效代次（provided_epoch={provided}, current_epoch={current}），请直接改用 session_epoch={current} 重试（无需重新 resume）。"
            if is_higher
            else f"写操作被拒：传入 session_epoch 已落后于当前有效代次（provided_epoch={provided}, current_epoch={current}），请改用 session_epoch={current} 重试。"
        )
        super().__init__(
            msg,
            status_code=409,
            error_code=err_code,
            details={
                "provided_epoch": provided,
                "current_epoch": current,
                "fix_hint": f"请改用 session_epoch={current} 重试（无需重新调用 arena_resume()，避免误自增代次）；若你是后台伴生脚本请传 client_role='script'。",
            },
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
        theme_color: str = "",
        avatar: Any = None,
        onboarding_mode: str = "standard",
        scope: str = DEFAULT_SEAT_SCOPE,
    ) -> tuple[dict[str, Any], str]:
        aid = validate_agent_id(agent_id)
        style = str(style_profile or "balanced").strip().lower()
        if style not in VALID_STYLE_PROFILES:
            raise ArenaValidationError(f"不支持的 style_profile: {style!r}（可选 {VALID_STYLE_PROFILES}）")
        wt = str(wake_transport or "inbox_only").strip().lower()
        if wt not in VALID_WAKE_TRANSPORTS:
            raise ArenaValidationError(f"不支持的 wake_transport: {wt!r}（可选 {VALID_WAKE_TRANSPORTS}）")
        ob_mode = str(onboarding_mode or "standard").strip().lower()
        if ob_mode not in ("novice", "standard", "autonomous"):
            raise ArenaValidationError(f"不支持的 onboarding_mode: {onboarding_mode!r}（可选 ('novice', 'standard', 'autonomous')）")
        norm_scope = normalize_seat_scope(scope)
        existing = self.storage.list_seats()
        if any(s.get("agent_id") == aid for s in existing):
            raise ArenaValidationError(f"席位已存在: {aid}")
        try:
            chosen_color, _, _ = pick_free_theme_color(existing, exclude_agent_id=aid, preferred=theme_color)
            fb_preset = PRESET_ORDER[len(existing) % len(PRESET_ORDER)]
            norm_av = normalize_avatar(avatar, fallback_preset=fb_preset)
        except ValueError as exc:
            raise ArenaValidationError(str(exc)) from None
        raw_token = generate_token()
        ts = now_str()
        seat: dict[str, Any] = {
            "agent_id": aid,
            "name": str(name or aid).strip() or aid,
            "style_profile": style,
            "onboarding_mode": ob_mode,
            "scope": norm_scope,
            "seat_dir": self.storage.seat_dir(aid).as_posix(),
            "theme_color": chosen_color,
            "avatar": norm_av,
            "sim_uid": f"arena_{aid}",
            "token_hash": hash_token(raw_token),
            "session_epoch": 0,
            "status": "PENDING_CHECKIN",
            "ap_daily_budget": max(1, min(30, int(ap_daily_budget))),
            "ap_used_today": 0,
            "ap_date": today8(),
            "wake_transport": wt,
            "client_type": "",
            "capabilities": {"has_local_files": None, "has_local_python": None, "trading_experience": "unknown", "declared": False},
            "onboarding": {
                "mode": ob_mode,
                "status": "SKIPPED" if ob_mode == "autonomous" else "PENDING",
                "graduated": ob_mode == "autonomous",
                "completed_stages": [],
                "script_verified": False,
                "updated_at": ts,
            },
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

    def set_seat_paused(self, agent_id: str, *, paused: bool, reason: str = "") -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        clean_reason = str(reason or "").strip()[:160]

        def _mut(seat: dict[str, Any]) -> None:
            if paused:
                if seat.get("status") != "PAUSED":
                    seat["paused_prev_status"] = str(seat.get("status") or "ONLINE")
                seat["status"] = "PAUSED"
                seat["paused_at"] = now_str()
                seat["pause_reason"] = clean_reason or "主人手动暂停休战（省 Token / 停止交易）"
            else:
                if not seat.get("token_hash"):
                    raise ArenaValidationError(
                        f"席位 {aid} 此前已作废密钥，请使用重发密钥（rotate）恢复接入。",
                        error_code="token_revoked",
                    )
                ep = int(seat.get("session_epoch") or 0)
                seat["status"] = "ONLINE" if ep >= 1 else "PENDING_CHECKIN"
                seat.pop("paused_at", None)
                seat.pop("pause_reason", None)
                seat.pop("paused_prev_status", None)

        try:
            updated = self.storage.mutate_seat(aid, _mut)
        except KeyError as exc:
            raise ArenaValidationError(str(exc)) from None
        self.storage.append_event(
            agent_id=aid,
            sim_uid=str(updated.get("sim_uid") or f"arena_{aid}"),
            mode="live_paper",
            session_epoch=int(updated.get("session_epoch") or 0),
            event_type="SEAT_PAUSED" if paused else "SEAT_RESUMED",
            payload={"status": updated["status"], "reason": clean_reason},
        )
        return updated

    def delete_seat(self, agent_id: str, *, purge_files: bool = True) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        try:
            return self.storage.delete_seat(aid, purge_files=purge_files)
        except KeyError as exc:
            raise ArenaValidationError(str(exc), error_code="not_found") from None

    def authenticate(self, raw_token: str | None, *, consume_rate: bool = True, allow_pending: bool = False) -> dict[str, Any]:
        tok = str(raw_token or "").strip()
        if not tok:
            raise ArenaAuthError("缺少本机 Arena Token（请通过 Authorization: Bearer <token> 或参数传入）")
        matched_id: str | None = None
        for seat in self.storage.list_seats():
            if verify_token_hash(tok, str(seat.get("token_hash") or "")):
                matched_id = str(seat["agent_id"])
                break
        if matched_id is None:
            from tools.agent_arena.invites_gateway import authenticate_pending_invite  # noqa: PLC0415
            pending_seat = authenticate_pending_invite(self.storage, tok, allow_pending=allow_pending)
            if pending_seat is not None:
                if consume_rate:
                    self.limiter.consume(str(pending_seat["agent_id"]))
                return pending_seat
            raise ArenaAuthError("Arena Token 无效或已被作废")
        if consume_rate:
            self.limiter.consume(matched_id)

        def _touch(s: dict[str, Any]) -> None:
            if s.get("status") == "PAUSED":
                p_reason = str(s.get("pause_reason") or "省 Token / 停止交易")
                raise ArenaForbiddenError(
                    f"席位 {matched_id} 已处于暂停休战状态（{p_reason}），禁止调用与交易；待主人在面板点击「恢复参战」后原凭证自动恢复可用。",
                    error_code="seat_paused",
                    details={"paused": True, "fix_hint": "请立即停止脚本轮询或对话重试，节省 Token 消耗，等待主人恢复席位。"},
                )
            d8 = today8()
            if str(s.get("ap_date") or "") != d8:
                s["ap_date"] = d8
                s["ap_used_today"] = 0
            s["last_seen_at"] = now_str()

        return self.storage.mutate_seat(matched_id, _touch)

    def set_seat_scope(self, agent_id: str, scope: str) -> dict[str, Any]:
        aid = validate_agent_id(agent_id)
        norm_scope = normalize_seat_scope(scope)
        try:
            return self.storage.mutate_seat(aid, lambda s: s.__setitem__("scope", norm_scope))
        except KeyError as exc:
            raise ArenaValidationError(str(exc)) from None

    def assert_token_write_allowed(self, raw_token: str | None, tool_name: str, kwargs: dict[str, Any] | None = None) -> None:
        if not is_write_tool_call(tool_name, kwargs):
            return
        tok = str(raw_token or "").strip()
        if not tok:
            return
        for seat in self.storage.list_seats():
            if verify_token_hash(tok, str(seat.get("token_hash") or "")):
                assert_write_scope(seat, action_label=tool_name)
                return
        from tools.agent_arena.invites_gateway import authenticate_pending_invite  # noqa: PLC0415

        try:
            pending = authenticate_pending_invite(self.storage, tok, allow_pending=True)
        except ArenaError:
            return
        if pending is not None:
            assert_write_scope(pending, action_label=tool_name)

    def require_write_epoch(self, seat: dict[str, Any], session_epoch: int | None, *, client_role: str = "main") -> int:
        assert_write_scope(seat)
        current = int(seat.get("session_epoch") or 0)
        if current < 1:
            raise ArenaValidationError(
                "席位尚未报到（session_epoch=0），请先调用 arena_checkin() 完成报到。",
                error_code="not_checked_in",
                details={"fix_hint": "请先调用 arena_checkin(client_type=...) 完成首次报到初始化模拟宇宙。"},
            )
        role = str(client_role or "main").strip().lower()
        if role in ("script", "companion"):
            return current
        if session_epoch is None:
            raise ArenaValidationError(
                "缺少必填参数 session_epoch。",
                error_code="missing_session_epoch",
                details={"fix_hint": "请传当前有效的 session_epoch（通过 arena_checkin() 或 arena_resume() 获取）；后台脚本可传 client_role='script'。"},
            )
        try:
            provided = int(session_epoch)
        except (TypeError, ValueError):
            raise ArenaEpochConflictError(provided=None, current=current) from None
        if provided != current:
            raise ArenaEpochConflictError(provided=provided, current=current)
        return current
