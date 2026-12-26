# -*- coding: utf-8 -*-
"""tools/agent_arena/invites_gateway.py · 网关侧待连接票据鉴权、bootstrap 标态与 checkin 原子转正。"""
from __future__ import annotations

import copy
import time
from typing import Any

from tools.agent_arena.auth import ArenaAuthError, ArenaValidationError, verify_token_hash
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, today8

ACTIVE_INVITE_STATUSES: frozenset[str] = frozenset({"WAITING", "BOOTSTRAPPED"})


def _to_synthetic_seat(inv: dict[str, Any]) -> dict[str, Any]:
    aid = str(inv.get("agent_id") or "")
    ob_mode = str(inv.get("onboarding_mode") or "standard").strip().lower()
    ts = str(inv.get("created_at") or now_str())
    return {
        "agent_id": aid,
        "name": str(inv.get("name") or aid),
        "style_profile": str(inv.get("style_profile") or "balanced"),
        "onboarding_mode": ob_mode,
        "scope": str(inv.get("scope") or "full_trade").strip().lower() or "full_trade",
        "seat_dir": str(inv.get("seat_dir") or ""),
        "theme_color": str(inv.get("theme_color") or ""),
        "chibi_skin": str(inv.get("chibi_skin") or ""),
        "avatar": copy.deepcopy(inv.get("avatar")),
        "sim_uid": str(inv.get("sim_uid") or f"arena_{aid}"),
        "token_hash": str(inv.get("token_hash") or ""),
        "session_epoch": 0,
        "status": "PENDING_CHECKIN",
        "ap_daily_budget": int(inv.get("ap_daily_budget") or 8),
        "ap_used_today": 0,
        "ap_date": today8(),
        "wake_transport": str(inv.get("wake_transport") or "inbox_only"),
        "client_type": "",
        "skill_dir": str(inv.get("skill_dir") or ""),
        "bound_session": copy.deepcopy(inv.get("bound_session")),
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
        "_is_pending_invite": True,
        "_pending_invite_id": str(inv.get("invite_id") or ""),
    }


def authenticate_pending_invite(
    storage: ArenaStorage,
    raw_token: str,
    *,
    allow_pending: bool = False,
) -> dict[str, Any] | None:
    """在 pending_invites 中校验配对票据；若命中失效票据给出清晰错误，未命中返回 None。"""
    now_ts = time.time()
    matched_id = ""
    matched_inv: dict[str, Any] | None = None
    expired_hit = False

    with storage._tlock, exclusive_lock(storage.registry_path):
        reg = storage._load_registry_unlocked()
        inv_map = reg.get("pending_invites")
        if not isinstance(inv_map, dict) or not inv_map:
            return None
        for iid, inv in inv_map.items():
            if not isinstance(inv, dict):
                continue
            th = str(inv.get("token_hash") or "")
            if th and verify_token_hash(raw_token, th):
                matched_id = str(iid)
                matched_inv = copy.deepcopy(inv)
                exp_ts = float(inv.get("expires_ts") or 0.0)
                st = str(inv.get("status") or "WAITING").upper()
                if st in ACTIVE_INVITE_STATUSES and exp_ts > 0 and now_ts >= exp_ts:
                    inv["status"] = "EXPIRED"
                    inv["token_hash"] = ""
                    inv["expired_at"] = now_str()
                    inv["updated_at"] = now_str()
                    inv["updated_ts"] = now_ts
                    reg["updated_at"] = now_str()
                    atomic_write_json(storage.registry_path, reg)
                    expired_hit = True
                break

    if matched_inv is None:
        return None
    st = str(matched_inv.get("status") or "WAITING").upper()
    if expired_hit or st == "EXPIRED":
        raise ArenaAuthError("该入场邀请票据已过期，请在面板点击「换新码」重新签发")
    if st == "CANCELLED":
        raise ArenaAuthError("该入场邀请票据已取消，请在面板重新签发")
    if st not in ACTIVE_INVITE_STATUSES:
        return None
    if not allow_pending:
        aid = str(matched_inv.get("agent_id") or "")
        raise ArenaValidationError(
            f"席位 {aid} 尚未完成首次报到握手（pending invite），请先执行 checkin 完成激活。",
            error_code="invite_not_checked_in",
            details={
                "invite_id": matched_id,
                "agent_id": aid,
                "fix_hint": "请先调用 arena_checkin（或运行 arena_client.py checkin）完成首次报到转正，随后即可进入新手 4 关靶场或正常交易。",
            },
        )
    return _to_synthetic_seat(matched_inv)


def mark_invite_bootstrapped(
    storage: ArenaStorage,
    invite_id: str,
    *,
    skill_dir: str = "",
    seat_dir: str = "",
    bound_session: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """第一步拉取 Skill 装机包：仅将票据推进为 BOOTSTRAPPED，绝不提前写入正式席位。"""
    now_ts = time.time()
    ts_str = now_str()
    with storage._tlock, exclusive_lock(storage.registry_path):
        reg = storage._load_registry_unlocked()
        inv_map = reg.get("pending_invites")
        inv = inv_map.get(invite_id) if isinstance(inv_map, dict) else None
        if not isinstance(inv, dict):
            raise ArenaAuthError("邀请票据不存在或已被清理")
        st = str(inv.get("status") or "WAITING").upper()
        exp_ts = float(inv.get("expires_ts") or 0.0)
        if st not in ACTIVE_INVITE_STATUSES or (exp_ts > 0 and now_ts >= exp_ts):
            raise ArenaAuthError("邀请票据已失效，请在面板点击「换新码」重新签发")
        inv["status"] = "BOOTSTRAPPED"
        inv["bootstrapped_at"] = ts_str
        if skill_dir:
            inv["skill_dir"] = skill_dir
        if seat_dir:
            inv["seat_dir"] = seat_dir
        if bound_session is not None:
            inv["bound_session"] = copy.deepcopy(bound_session)
            inv["wake_transport"] = "bound_session"
        inv["updated_at"] = ts_str
        inv["updated_ts"] = now_ts
        reg["updated_at"] = ts_str
        atomic_write_json(storage.registry_path, reg)
        return _to_synthetic_seat(inv)


def promote_invite_to_seat(
    storage: ArenaStorage,
    invite_id: str,
    *,
    actual_uid: str,
    client_type: str,
    chosen_color: str,
    norm_av: dict[str, Any],
    norm_skin: str,
    norm_caps: dict[str, Any],
    norm_ob: dict[str, Any],
    bound_sess: dict[str, Any] | None,
    wake_transport: str | None,
    raw_token: str,
) -> dict[str, Any]:
    """首次 checkin 握手成功时在单锁内原子消票转正，正式增加席位并保持新手关卡资格完整。"""
    now_ts = time.time()
    ts_str = now_str()
    with storage._tlock, exclusive_lock(storage.registry_path):
        reg = storage._load_registry_unlocked()
        inv_map = reg.get("pending_invites")
        inv = inv_map.get(invite_id) if isinstance(inv_map, dict) else None
        if not isinstance(inv, dict):
            raise ArenaAuthError("邀请票据不存在，请在面板重新签发")
        st = str(inv.get("status") or "WAITING").upper()
        exp_ts = float(inv.get("expires_ts") or 0.0)
        if st not in ACTIVE_INVITE_STATUSES or (exp_ts > 0 and now_ts >= exp_ts):
            raise ArenaAuthError("邀请票据已过期或取消，请在面板重新签发")
        # 锁内复核 token_hash：与面板 refresh 并发时，旧 token 不得借用轮换后的新 hash 完成转正
        cur_hash = str(inv.get("token_hash") or "")
        if not (cur_hash and verify_token_hash(raw_token, cur_hash)):
            raise ArenaAuthError("邀请票据密钥已更新（已换新码），请使用最新邀请码重新报到")
        aid = str(inv.get("agent_id") or "")
        if aid in reg["agents"]:
            raise ArenaValidationError(
                f"正式席位 {aid} 已存在，无法重复激活。",
                error_code="seat_already_exists",
            )
        eff_bound = bound_sess if bound_sess is not None else inv.get("bound_session")
        eff_wt = "bound_session" if eff_bound is not None else (
            str(wake_transport).strip().lower() if wake_transport is not None else str(inv.get("wake_transport") or "inbox_only")
        )
        seat: dict[str, Any] = {
            "agent_id": aid,
            "name": str(inv.get("name") or aid),
            "style_profile": str(inv.get("style_profile") or "balanced"),
            "onboarding_mode": str(inv.get("onboarding_mode") or "standard"),
            "scope": str(inv.get("scope") or "full_trade").strip().lower() or "full_trade",
            "seat_dir": str(inv.get("seat_dir") or storage.seat_dir(aid).as_posix()),
            "theme_color": chosen_color,
            "chibi_skin": norm_skin,
            "avatar": copy.deepcopy(norm_av),
            "sim_uid": actual_uid,
            "token_hash": str(inv.get("token_hash") or ""),
            "session_epoch": 1,
            "status": "ONLINE",
            "ap_daily_budget": int(inv.get("ap_daily_budget") or 8),
            "ap_used_today": 0,
            "ap_date": today8(),
            "wake_transport": eff_wt,
            "client_type": str(client_type or "mcp")[:64],
            "capabilities": copy.deepcopy(norm_caps),
            "onboarding": copy.deepcopy(norm_ob),
            "dojo_uids": [],
            "active_replay_uid": None,
            "replay_uids": [],
            "created_at": ts_str,
            "last_seen_at": ts_str,
            "invite_id": invite_id,
        }
        if inv.get("skill_dir"):
            seat["skill_dir"] = str(inv["skill_dir"])
        if eff_bound is not None:
            seat["bound_session"] = copy.deepcopy(eff_bound)

        reg["agents"][aid] = seat
        inv["status"] = "CONNECTED"
        inv["token_hash"] = ""
        inv["connected_at"] = ts_str
        inv["connected_agent_id"] = aid
        inv["updated_at"] = ts_str
        inv["updated_ts"] = now_ts
        reg["updated_at"] = ts_str
        atomic_write_json(storage.registry_path, reg)

    storage.ensure_agent_layout(aid)
    return copy.deepcopy(seat)
