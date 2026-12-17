# -*- coding: utf-8 -*-
"""tools/agent_arena/tests/test_storage_and_auth.py · 存储布局、Token 哈希脱敏、Epoch 单活锁与限频单测。"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest

from tools.agent_arena.auth import (
    ArenaAuthError,
    ArenaEpochConflictError,
    ArenaForbiddenError,
    ArenaRateLimitError,
    AuthManager,
    TokenBucketLimiter,
    TokenRedactingFilter,
)
from tools.agent_arena.prompts import render_invite_prompt, render_resume_prompt
from tools.agent_arena.storage import ArenaStorage, estimate_tokens, redact_tokens


def test_storage_layout_and_token_never_persisted_in_plaintext(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)

    seat, raw_token = auth.create_seat("cat_alpha", "游资橘猫", style_profile="short_term", ap_daily_budget=6)
    assert seat["agent_id"] == "cat_alpha"
    assert seat["sim_uid"] == "arena_cat_alpha"
    assert seat["session_epoch"] == 0
    assert seat["status"] == "PENDING_CHECKIN"
    assert raw_token.startswith("arena_tok_")

    # 校验全部 6 个文件落盘存在
    assert storage.registry_path.is_file()
    for p in (
        storage.wake_rules_path("cat_alpha"),
        storage.wake_inbox_path("cat_alpha"),
        storage.events_path("cat_alpha"),
        storage.soul_capsule_path("cat_alpha"),
        storage.coaching_path("cat_alpha"),
    ):
        assert p.is_file()

    # 严禁明文 Token 出现在磁盘上任何文件
    reg_text = storage.registry_path.read_text(encoding="utf-8")
    assert raw_token not in reg_text
    assert "sha256$" in reg_text

    # 即使写入含明文 Token 的事件，落盘前也会自动脱敏
    storage.append_event(
        agent_id="cat_alpha",
        sim_uid="arena_cat_alpha",
        mode="live_paper",
        session_epoch=1,
        event_type="CHECKIN",
        payload={"leak_test": f"Bearer {raw_token}"},
    )
    ev_text = storage.events_path("cat_alpha").read_text(encoding="utf-8")
    assert raw_token not in ev_text
    assert "arena_tok_<REDACTED>" in ev_text


def test_log_redaction_and_token_revoke_rotate(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    auth = AuthManager(storage)
    seat, tok1 = auth.create_seat("turtle_v", "价值龟", style_profile="value")

    # 脱敏过滤器验证
    filt = TokenRedactingFilter()
    rec = logging.LogRecord("arena", logging.INFO, __file__, 1, "auth=%s", (tok1,), None)
    assert filt.filter(rec) is True
    assert tok1 not in rec.getMessage()
    assert "arena_tok_<REDACTED>" in rec.getMessage()
    assert tok1 not in redact_tokens({"msg": f"token is {tok1}"})["msg"]

    # 正确 Token 认证通过，错误 Token 401
    authed = auth.authenticate(tok1)
    assert authed["agent_id"] == "turtle_v"
    with pytest.raises(ArenaAuthError):
        auth.authenticate("arena_tok_wrong_value")

    # 重发（rotate）后旧 Token 立即失效，新 Token 可用
    seat2, tok2 = auth.revoke_or_rotate_token("turtle_v", rotate=True)
    assert tok2 and tok2 != tok1
    assert seat2["status"] == "PENDING_CHECKIN"
    with pytest.raises(ArenaAuthError):
        auth.authenticate(tok1)
    assert auth.authenticate(tok2)["agent_id"] == "turtle_v"

    # 纯作废（revoke）后 Token 失效且状态为 PAUSED
    seat3, tok3 = auth.revoke_or_rotate_token("turtle_v", rotate=False)
    assert tok3 is None
    assert seat3["status"] == "PAUSED"
    with pytest.raises(ArenaAuthError):
        auth.authenticate(tok2)

    # 邀请函与续命提示词生成
    inv = render_invite_prompt(seat, tok1)
    assert "arena_checkin" in inv and tok1 in inv and "HALLUCINATED_REASON" in inv
    res_p = render_resume_prompt(seat)
    assert "arena_resume" in res_p and tok1 not in res_p


def test_session_epoch_single_active_write_lock_and_rate_limiter(tmp_path: Path) -> None:
    storage = ArenaStorage(base_dir=tmp_path / "arena")
    limiter = TokenBucketLimiter(capacity=3.0, refill_per_sec=0.05)
    auth = AuthManager(storage, limiter=limiter)

    _, tok_a = auth.create_seat("agent_a", "甲")
    _, tok_b = auth.create_seat("agent_b", "乙")

    # 模拟 agent_a 升级到 epoch=2
    storage.mutate_seat("agent_a", lambda s: s.update({"session_epoch": 2, "status": "ONLINE"}))
    seat_a = auth.authenticate(tok_a)

    # 当前 epoch=2 放行，旧 epoch=1 返回 409 session_superseded
    assert auth.require_write_epoch(seat_a, 2) == 2
    with pytest.raises(ArenaEpochConflictError) as exc_info:
        auth.require_write_epoch(seat_a, 1)
    assert exc_info.value.status_code == 409
    assert exc_info.value.error_code == "session_superseded"
    assert exc_info.value.details["current_epoch"] == 2

    # 令牌桶限频：agent_a 再消费 2 次耗尽后第 4 次触发 429，且不影响 agent_b
    auth.authenticate(tok_a)
    auth.authenticate(tok_a)
    with pytest.raises(ArenaRateLimitError) as rl_err:
        auth.authenticate(tok_a)
    assert rl_err.value.status_code == 429
    assert auth.authenticate(tok_b)["agent_id"] == "agent_b"

    # Paused 席位返回 403
    storage.mutate_seat("agent_b", lambda s: s.update({"status": "PAUSED"}))
    with pytest.raises(ArenaForbiddenError) as fb:
        auth.authenticate(tok_b)
    assert fb.value.status_code == 403

    # token 估算函数基础 sanity
    assert estimate_tokens({"hello": "world", "zh": "测试文本"}) > 10
