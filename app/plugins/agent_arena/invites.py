# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/invites.py · 待连接邀请票据（pending_invites）状态机与路由（不提前占位，握手转正）。"""
from __future__ import annotations

import copy
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.contract import atomic_write_json_file, exclusive_lock
from app.shared.plugin_kit import load_sibling_module

_STORE = load_sibling_module(__file__, __package__ or "", "agent_arena", "store")
_AV = load_sibling_module(__file__, __package__ or "", "agent_arena", "avatar_spec")
_OB = load_sibling_module(__file__, __package__ or "", "agent_arena", "onboard_meta")
_LIFE = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_lifecycle")
_SKINS = load_sibling_module(__file__, __package__ or "", "agent_arena", "skin_packs")
_SEAT_PATHS = load_sibling_module(__file__, __package__ or "", "agent_arena", "seat_paths")

DEFAULT_INVITE_TTL_S = 1800  # 30 分钟
TERMINAL_RETAIN_S = 86400    # 终态票据保留 24 小时供前端轮询确认
MAX_TERMINAL_RETAIN = 30
ACTIVE_INVITE_STATUSES: frozenset[str] = frozenset({"WAITING", "BOOTSTRAPPED"})


class CreateInviteBody(BaseModel):
    agent_id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=48)
    style_profile: str = Field(default="balanced")
    ap_daily_budget: int = Field(default=8, ge=1, le=30)
    wake_transport: str = Field(default="inbox_only")
    theme_color: str = Field(default="")
    chibi_skin: str = Field(default="")
    avatar: Any = Field(default=None)
    onboarding_mode: str = Field(default="standard")
    scope: str = Field(default="full_trade")
    ttl_seconds: int = Field(default=DEFAULT_INVITE_TTL_S, ge=60, le=86400)


class RefreshInviteBody(BaseModel):
    ttl_seconds: int = Field(default=DEFAULT_INVITE_TTL_S, ge=60, le=86400)


class UpdateInviteSkinBody(BaseModel):
    chibi_skin: str = Field(default="", max_length=64)


def _ensure_invites_map(reg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = reg.get("pending_invites")
    if not isinstance(raw, dict):
        reg["pending_invites"] = {}
        return reg["pending_invites"]
    return raw


def _prune_invites_unlocked(reg: dict[str, Any], now_ts: float) -> bool:
    inv_map = _ensure_invites_map(reg)
    changed = False
    ts_str = _STORE.now_str()
    terminal_ids: list[tuple[float, str]] = []
    for iid, inv in list(inv_map.items()):
        if not isinstance(inv, dict):
            inv_map.pop(iid, None)
            changed = True
            continue
        st = str(inv.get("status") or "WAITING").upper()
        exp_ts = float(inv.get("expires_ts") or 0.0)
        if st in ACTIVE_INVITE_STATUSES and exp_ts > 0 and now_ts >= exp_ts:
            inv["status"] = "EXPIRED"
            inv["token_hash"] = ""
            inv["expired_at"] = ts_str
            inv["updated_at"] = ts_str
            st = "EXPIRED"
            changed = True
        if st not in ACTIVE_INVITE_STATUSES:
            ref_ts = float(inv.get("updated_ts") or inv.get("created_ts") or 0.0)
            if ref_ts > 0 and (now_ts - ref_ts) > TERMINAL_RETAIN_S:
                inv_map.pop(iid, None)
                changed = True
            else:
                terminal_ids.append((ref_ts, iid))
    if len(terminal_ids) > MAX_TERMINAL_RETAIN:
        terminal_ids.sort()
        for _, drop_id in terminal_ids[:-MAX_TERMINAL_RETAIN]:
            inv_map.pop(drop_id, None)
            changed = True
    return changed


def _public_invite(inv: dict[str, Any], *, now_ts: float, seat: dict[str, Any] | None = None) -> dict[str, Any]:
    out = {k: v for k, v in inv.items() if k not in ("token_hash", "raw_token", "token")}
    st = str(out.get("status") or "WAITING").upper()
    created_ts = float(out.get("created_ts") or now_ts)
    expires_ts = float(out.get("expires_ts") or (created_ts + DEFAULT_INVITE_TTL_S))
    if st in ACTIVE_INVITE_STATUSES and now_ts >= expires_ts:
        st = "EXPIRED"
        out["status"] = st
    ttl_rem = max(0, int(expires_ts - now_ts)) if st in ACTIVE_INVITE_STATUSES else 0
    elapsed = max(0, int(now_ts - created_ts))
    stage_map = {
        "WAITING": "waiting",
        "BOOTSTRAPPED": "bootstrapped",
        "CONNECTED": "connected",
        "EXPIRED": "expired",
        "CANCELLED": "cancelled",
    }
    aid = str(out.get("agent_id") or "")
    cli_base = _SEAT_PATHS.build_arena_cli_cmd(out)
    out["stage"] = stage_map.get(st, "waiting")
    out["elapsed_sec"] = elapsed
    out["ttl_remaining_sec"] = ttl_rem
    out["is_expired"] = st == "EXPIRED"
    out["is_active"] = st in ACTIVE_INVITE_STATUSES
    out["onboard_cmd"] = f"{cli_base} onboard start"
    out["onboard_prompt"] = (
        f"请继续执行新手 4 关实操靶场（零污染隔离沙箱，绝不影响正式账本）：\n"
        f"```bash\n{cli_base} onboard start\n```\n"
        f"按返回的 `next_stage` 依次完成 4 关演练与 `--selftest` 自检。"
    )
    if seat is not None:
        out["seat"] = seat
    return out


def list_pending_invites(store: Any, *, include_terminal: bool = False) -> list[dict[str, Any]]:
    now_ts = time.time()
    with store._tlock:
        reg = store._load_registry_unlocked()
        inv_map = copy.deepcopy(reg.get("pending_invites") if isinstance(reg.get("pending_invites"), dict) else {})
    rows: list[dict[str, Any]] = []
    for inv in inv_map.values():
        if not isinstance(inv, dict):
            continue
        pub = _public_invite(inv, now_ts=now_ts)
        if include_terminal or pub["is_active"]:
            rows.append(pub)
    rows.sort(key=lambda r: float(r.get("created_ts") or 0.0), reverse=True)
    return rows


def create_pending_invite(
    store: Any,
    agent_id: str,
    name: str,
    *,
    style_profile: str = "balanced",
    ap_daily_budget: int = 8,
    wake_transport: str = "inbox_only",
    theme_color: str = "",
    chibi_skin: str = "",
    avatar: Any = None,
    onboarding_mode: str = "standard",
    scope: str = "full_trade",
    ttl_seconds: int = DEFAULT_INVITE_TTL_S,
    sim_base_dir: Path | None = None,
) -> dict[str, Any]:
    """签发临时配对票据：绝不提前写入 reg['agents']，不占用正式席位、不阻塞新手靶场资格。"""
    aid = _STORE.validate_agent_id(agent_id)
    style = str(style_profile or "balanced").strip().lower()
    if style not in _STORE.VALID_STYLE_PROFILES:
        raise ValueError(f"不支持的 style_profile: {style!r}")
    wt = str(wake_transport or "inbox_only").strip().lower()
    if wt not in _STORE.VALID_WAKE_TRANSPORTS:
        raise ValueError(f"不支持的 wake_transport: {wt!r}")
    sc = str(scope or "full_trade").strip().lower()
    if sc not in _STORE.VALID_SEAT_SCOPES:
        raise ValueError(f"不支持的 scope: {scope!r}")
    ob_mode = _OB.normalize_onboarding_mode(onboarding_mode)
    ttl_s = max(60, min(86400, int(ttl_seconds or DEFAULT_INVITE_TTL_S)))
    raw_token = _STORE.generate_token()
    now_ts = time.time()
    ts_str = _STORE.now_str()
    invite_id = f"inv_{int(now_ts * 1000)}_{secrets.token_hex(3)}"

    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        _prune_invites_unlocked(reg, now_ts)
        if aid in reg["agents"]:
            raise FileExistsError(f"正式席位已存在: {aid}（如需重新连接，请使用该席位的「重发接入密钥」或更换代号）")
        existing = sorted(
            [v for v in reg["agents"].values() if isinstance(v, dict)],
            key=lambda x: str(x.get("created_at") or ""),
        )
        extra_skins = _SKINS.list_skin_packs(store).get("skins") or []
        chosen_color, norm_av, norm_skin = _AV.resolve_new_seat_visuals(
            existing, exclude_agent_id=aid, theme_color=theme_color,
            avatar=avatar, chibi_skin=chibi_skin, extra_skins=extra_skins,
        )
        fresh_uid = _LIFE.allocate_fresh_sim_uid(aid, sim_base_dir=sim_base_dir)
        inv_map = _ensure_invites_map(reg)
        # 同 agent_id 的旧未完成票据自动作废，避免重名残留
        for old in inv_map.values():
            if isinstance(old, dict) and old.get("agent_id") == aid and str(old.get("status") or "").upper() in ACTIVE_INVITE_STATUSES:
                old["status"] = "CANCELLED"
                old["token_hash"] = ""
                old["cancelled_at"] = ts_str
                old["updated_at"] = ts_str
                old["updated_ts"] = now_ts
        exp_ts = now_ts + ttl_s
        inv_rec: dict[str, Any] = {
            "invite_id": invite_id,
            "agent_id": aid,
            "name": str(name or aid).strip()[:48] or aid,
            "style_profile": style,
            "onboarding_mode": ob_mode,
            "scope": sc,
            "seat_dir": store.seat_dir(aid).as_posix(),
            "theme_color": chosen_color,
            "chibi_skin": norm_skin,
            "avatar": norm_av,
            "sim_uid": fresh_uid,
            "ap_daily_budget": max(1, min(30, int(ap_daily_budget))),
            "wake_transport": wt,
            "token_hash": _STORE.hash_token(raw_token),
            "status": "WAITING",
            "ttl_seconds": ttl_s,
            "created_at": ts_str,
            "created_ts": now_ts,
            "expires_ts": exp_ts,
            "updated_at": ts_str,
            "updated_ts": now_ts,
            "bootstrapped_at": None,
            "skill_dir": "",
            "bound_session": None,
            "connected_at": None,
            "connected_agent_id": None,
        }
        inv_map[invite_id] = inv_rec
        reg["updated_at"] = ts_str
        atomic_write_json_file(store.registry_path, reg, indent=2)

    all_seats = store.list_seats()
    pub = _public_invite(inv_rec, now_ts=now_ts)
    prompt = _STORE.render_invite_prompt(
        inv_rec, raw_token, mcp_port=store.mcp_port, existing_seats=all_seats,
        onboarding_mode=ob_mode, extra_skins=extra_skins, base_dir=store.base_dir,
    )
    return {"ok": True, "invite": pub, "token": raw_token, "invite_prompt": prompt}


def get_pending_invite(store: Any, invite_id: str) -> dict[str, Any]:
    iid = str(invite_id or "").strip()
    if not iid:
        raise ValueError("缺少 invite_id")
    now_ts = time.time()
    seat_pub: dict[str, Any] | None = None
    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        changed = _prune_invites_unlocked(reg, now_ts)
        inv = _ensure_invites_map(reg).get(iid)
        if not isinstance(inv, dict):
            if changed:
                atomic_write_json_file(store.registry_path, reg, indent=2)
            raise KeyError(f"邀请票据不存在: {iid}")
        aid = str(inv.get("agent_id") or "")
        if str(inv.get("status") or "").upper() in ACTIVE_INVITE_STATUSES and aid in reg["agents"]:
            # 若外部已通过该票据转正但状态尚未同步，自动对齐
            ag = reg["agents"].get(aid)
            if isinstance(ag, dict) and str(ag.get("invite_id") or "") == iid:
                inv["status"] = "CONNECTED"
                inv["token_hash"] = ""
                inv["connected_agent_id"] = aid
                inv["connected_at"] = ag.get("created_at") or _STORE.now_str()
                changed = True
        if changed:
            reg["updated_at"] = _STORE.now_str()
            atomic_write_json_file(store.registry_path, reg, indent=2)
        inv_copy = copy.deepcopy(inv)
    if str(inv_copy.get("status") or "").upper() == "CONNECTED":
        target_aid = str(inv_copy.get("connected_agent_id") or inv_copy.get("agent_id") or "")
        if target_aid:
            seat_pub = store.get_seat(target_aid)
    return {"ok": True, "invite": _public_invite(inv_copy, now_ts=now_ts, seat=seat_pub), "seat": seat_pub}


def refresh_pending_invite(store: Any, invite_id: str, *, ttl_seconds: int = DEFAULT_INVITE_TTL_S) -> dict[str, Any]:
    iid = str(invite_id or "").strip()
    if not iid:
        raise ValueError("缺少 invite_id")
    ttl_s = max(60, min(86400, int(ttl_seconds or DEFAULT_INVITE_TTL_S)))
    raw_token = _STORE.generate_token()
    now_ts = time.time()
    ts_str = _STORE.now_str()
    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        inv = _ensure_invites_map(reg).get(iid)
        if not isinstance(inv, dict):
            raise KeyError(f"邀请票据不存在: {iid}")
        if str(inv.get("status") or "").upper() == "CONNECTED":
            raise ValueError("该邀请已完成连接转正，请直接进入席位主页")
        aid = str(inv.get("agent_id") or "")
        if aid in reg["agents"]:
            raise FileExistsError(f"正式席位已存在: {aid}")
        inv["token_hash"] = _STORE.hash_token(raw_token)
        inv["status"] = "WAITING"
        inv["ttl_seconds"] = ttl_s
        inv["created_ts"] = now_ts
        inv["expires_ts"] = now_ts + ttl_s
        inv["bootstrapped_at"] = None
        inv["updated_at"] = ts_str
        inv["updated_ts"] = now_ts
        inv.pop("expired_at", None)
        inv.pop("cancelled_at", None)
        reg["updated_at"] = ts_str
        atomic_write_json_file(store.registry_path, reg, indent=2)
        inv_copy = copy.deepcopy(inv)
    all_seats = store.list_seats()
    extra_skins = _SKINS.list_skin_packs(store).get("skins") or []
    prompt = _STORE.render_invite_prompt(
        inv_copy, raw_token, mcp_port=store.mcp_port, existing_seats=all_seats,
        onboarding_mode=str(inv_copy.get("onboarding_mode") or "standard"), extra_skins=extra_skins,
    )
    return {"ok": True, "invite": _public_invite(inv_copy, now_ts=now_ts), "token": raw_token, "invite_prompt": prompt}


def cancel_pending_invite(store: Any, invite_id: str) -> dict[str, Any]:
    iid = str(invite_id or "").strip()
    if not iid:
        raise ValueError("缺少 invite_id")
    now_ts = time.time()
    ts_str = _STORE.now_str()
    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        inv = _ensure_invites_map(reg).get(iid)
        if not isinstance(inv, dict):
            raise KeyError(f"邀请票据不存在: {iid}")
        if str(inv.get("status") or "").upper() == "CONNECTED":
            raise ValueError("该邀请已转正为正式席位，无法取消票据")
        inv["status"] = "CANCELLED"
        inv["token_hash"] = ""
        inv["cancelled_at"] = ts_str
        inv["updated_at"] = ts_str
        inv["updated_ts"] = now_ts
        reg["updated_at"] = ts_str
        atomic_write_json_file(store.registry_path, reg, indent=2)
        inv_copy = copy.deepcopy(inv)
    return {"ok": True, "invite": _public_invite(inv_copy, now_ts=now_ts)}


def update_pending_invite_skin(store: Any, invite_id: str, chibi_skin: str) -> dict[str, Any]:
    iid = str(invite_id or "").strip()
    if not iid:
        raise ValueError("缺少 invite_id")
    raw_token = _STORE.generate_token()
    now_ts = time.time()
    ts_str = _STORE.now_str()
    keep_token = False
    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        inv = _ensure_invites_map(reg).get(iid)
        if not isinstance(inv, dict):
            raise KeyError(f"邀请票据不存在: {iid}")
        cur_status = str(inv.get("status") or "").upper()
        if cur_status not in ACTIVE_INVITE_STATUSES:
            raise ValueError("邀请票据已失效，请换新码后再调整形象")
        # BOOTSTRAPPED 阶段：只换形象、保留原 token 与握手状态，不作废已装机 Agent 的本地凭证
        keep_token = cur_status == "BOOTSTRAPPED"
        existing = sorted([v for v in reg["agents"].values() if isinstance(v, dict)], key=lambda x: str(x.get("created_at") or ""))
        extra_skins = _SKINS.list_skin_packs(store).get("skins") or []
        _, _, norm_skin = _AV.resolve_new_seat_visuals(
            existing, exclude_agent_id=str(inv.get("agent_id") or ""),
            theme_color=str(inv.get("theme_color") or ""), avatar=inv.get("avatar"),
            chibi_skin=chibi_skin, extra_skins=extra_skins,
        )
        inv["chibi_skin"] = norm_skin
        if not keep_token:
            inv["token_hash"] = _STORE.hash_token(raw_token)
            inv["status"] = "WAITING"
            inv["bootstrapped_at"] = None
        inv["updated_at"] = ts_str
        inv["updated_ts"] = now_ts
        reg["updated_at"] = ts_str
        atomic_write_json_file(store.registry_path, reg, indent=2)
        inv_copy = copy.deepcopy(inv)
    if keep_token:
        return {"ok": True, "invite": _public_invite(inv_copy, now_ts=now_ts), "token": "", "token_rotated": False, "invite_prompt": ""}
    all_seats = store.list_seats()
    prompt = _STORE.render_invite_prompt(
        inv_copy, raw_token, mcp_port=store.mcp_port, existing_seats=all_seats,
        onboarding_mode=str(inv_copy.get("onboarding_mode") or "standard"), extra_skins=extra_skins,
    )
    return {"ok": True, "invite": _public_invite(inv_copy, now_ts=now_ts), "token": raw_token, "token_rotated": True, "invite_prompt": prompt}


def register_invite_routes(router: APIRouter, store: Any, *, sim_base_dir: Path | None = None) -> None:
    def _err(exc: Exception) -> None:
        if isinstance(exc, FileExistsError):
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if isinstance(exc, KeyError):
            raise HTTPException(status_code=404, detail=str(exc)) from None
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=400, detail=str(exc)) from None
        raise HTTPException(status_code=500, detail=str(exc)) from None

    @router.get("/invites")
    def get_invites() -> dict[str, Any]:
        return {"ok": True, "invites": list_pending_invites(store, include_terminal=False)}

    @router.post("/invites")
    def post_invite(body: CreateInviteBody) -> dict[str, Any]:
        try:
            return create_pending_invite(
                store, body.agent_id, body.name, style_profile=body.style_profile,
                ap_daily_budget=body.ap_daily_budget, wake_transport=body.wake_transport,
                theme_color=body.theme_color, chibi_skin=body.chibi_skin, avatar=body.avatar,
                onboarding_mode=body.onboarding_mode, scope=body.scope, ttl_seconds=body.ttl_seconds,
                sim_base_dir=sim_base_dir,
            )
        except Exception as exc:  # noqa: BLE001
            _err(exc)
            raise

    @router.get("/invites/{invite_id}")
    def get_invite_status(invite_id: str) -> dict[str, Any]:
        try:
            return get_pending_invite(store, invite_id)
        except Exception as exc:  # noqa: BLE001
            _err(exc)
            raise

    @router.post("/invites/{invite_id}/refresh")
    def post_invite_refresh(invite_id: str, body: RefreshInviteBody) -> dict[str, Any]:
        try:
            return refresh_pending_invite(store, invite_id, ttl_seconds=body.ttl_seconds)
        except Exception as exc:  # noqa: BLE001
            _err(exc)
            raise

    @router.post("/invites/{invite_id}/cancel")
    def post_invite_cancel(invite_id: str) -> dict[str, Any]:
        try:
            return cancel_pending_invite(store, invite_id)
        except Exception as exc:  # noqa: BLE001
            _err(exc)
            raise

    @router.post("/invites/{invite_id}/skin")
    def post_invite_skin(invite_id: str, body: UpdateInviteSkinBody) -> dict[str, Any]:
        try:
            return update_pending_invite_skin(store, invite_id, body.chibi_skin)
        except Exception as exc:  # noqa: BLE001
            _err(exc)
            raise
