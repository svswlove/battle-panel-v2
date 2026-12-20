# -*- coding: utf-8 -*-
"""app/plugins/agent_arena/seat_lifecycle.py · 面板侧席位无损暂停休战/恢复省流与席位删除归档（零 import tools.*，严守 contract 原子写盘）。"""
from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

from app.core import paths as _paths
from app.core.contract import atomic_write_json_file, exclusive_lock


def _resolve_sim_dir(sim_base_dir: Path | None = None) -> Path:
    return Path(sim_base_dir).resolve() if sim_base_dir is not None else _paths.plugin_out_dir("sim").resolve()


def allocate_fresh_sim_uid(agent_id: str, *, sim_base_dir: Path | None = None) -> str:
    base_uid = f"arena_{agent_id}"
    sdir = _resolve_sim_dir(sim_base_dir)
    if not (sdir / "universes" / base_uid / "state.json").is_file():
        return base_uid
    return f"{base_uid}_{secrets.token_hex(2)}"


def set_seat_paused(
    store: Any,
    agent_id: str,
    *,
    paused: bool,
    reason: str = "",
) -> dict[str, Any]:
    """无损暂停休战 / 恢复参战：保留原 token_hash 与模拟持仓，暂停期外置哨兵与交易请求全部静默零 Token 消耗。"""
    aid = store.validate_id(agent_id) if hasattr(store, "validate_id") else str(agent_id or "").strip().lower()
    clean_reason = str(reason or "").strip()[:160]
    need_rotate = False

    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        seat = reg["agents"].get(aid)
        if not isinstance(seat, dict):
            raise KeyError(f"席位不存在: {aid}")
        if paused:
            if seat.get("status") != "PAUSED":
                seat["paused_prev_status"] = str(seat.get("status") or "ONLINE")
            seat["status"] = "PAUSED"
            seat["paused_at"] = store.now_ts()
            seat["pause_reason"] = clean_reason or "主人手动暂停休战（省 Token / 停止交易）"
            reg["updated_at"] = store.now_ts()
            atomic_write_json_file(store.registry_path, reg, indent=2)
        else:
            if not seat.get("token_hash"):
                need_rotate = True
            else:
                ep = int(seat.get("session_epoch") or 0)
                seat["status"] = "ONLINE" if ep >= 1 else "PENDING_CHECKIN"
                seat.pop("paused_at", None)
                seat.pop("pause_reason", None)
                seat.pop("paused_prev_status", None)
                reg["updated_at"] = store.now_ts()
                atomic_write_json_file(store.registry_path, reg, indent=2)

    if need_rotate:
        pub, new_tok, prompt = store.revoke_or_rotate_token(aid, rotate=True)
        store.append_event(pub, "SEAT_RESUMED", {"status": pub["status"], "rotated_token": True})
        return {"ok": True, "seat": pub, "paused": False, "rotated": True, "token": new_tok, "invite_prompt": prompt}

    pub = store.get_seat(aid)
    assert pub is not None
    store.append_event(
        pub,
        "SEAT_PAUSED" if paused else "SEAT_RESUMED",
        {"status": pub["status"], "reason": clean_reason},
    )
    return {"ok": True, "seat": pub, "paused": bool(paused), "rotated": False}


def _archive_sim_universes(uids: list[str], *, sim_base_dir: Path | None, read_json_fn: Any, now_fn: Any) -> list[str]:
    clean_uids = [str(u).strip() for u in dict.fromkeys(uids) if str(u or "").strip()]
    if not clean_uids:
        return []
    sdir = _resolve_sim_dir(sim_base_dir)
    idx_path = sdir / "index.json"
    archived: list[str] = []
    with exclusive_lock(idx_path):
        idx = read_json_fn(idx_path, None)
        idx_valid = isinstance(idx, dict) and isinstance(idx.get("universes"), dict)
        for uid in clean_uids:
            sp = sdir / "universes" / uid / "state.json"
            st = read_json_fn(sp, None)
            if isinstance(st, dict):
                st["archived"] = True
                st["updated_at"] = now_fn()
                atomic_write_json_file(sp, st, indent=2)
                archived.append(uid)
            if idx_valid and uid in idx["universes"]:
                if isinstance(idx["universes"][uid], dict):
                    idx["universes"][uid]["archived"] = True
                    idx["universes"][uid]["updated_at"] = now_fn()
                if idx.get("active_live_id") == uid:
                    idx["active_live_id"] = None
                if idx.get("active_replay_id") == uid:
                    idx["active_replay_id"] = None
        if idx_valid and archived:
            idx["updated_at"] = now_fn()
            atomic_write_json_file(idx_path, idx, indent=2)
    return archived


def delete_seat(
    store: Any,
    agent_id: str,
    *,
    archive_ledger: bool = True,
    sim_base_dir: Path | None = None,
) -> dict[str, Any]:
    """从竞技场注册表安全移除席位（立即作废密钥、重置同 ID 状态文件以支持后续重名重建，并可选归档其模拟宇宙）。"""
    aid = store.validate_id(agent_id) if hasattr(store, "validate_id") else str(agent_id or "").strip().lower()
    camp_doc = store.load_replay_campaigns(aid)
    camp_uids = list((camp_doc.get("campaigns") or {}).keys()) if isinstance(camp_doc, dict) else []

    with store._tlock, exclusive_lock(store.registry_path):
        reg = store._load_registry_unlocked()
        seat = reg["agents"].pop(aid, None)
        if not isinstance(seat, dict):
            raise KeyError(f"席位不存在: {aid}")
        ts = store.now_ts()
        hist = [x for x in (reg.get("deleted_history") or []) if isinstance(x, dict)][-49:]
        hist.append({"agent_id": aid, "name": seat.get("name"), "sim_uid": seat.get("sim_uid"), "deleted_at": ts})
        reg["deleted_history"] = hist
        reg["updated_at"] = ts
        atomic_write_json_file(store.registry_path, reg, indent=2)

    # 使用 contract.atomic_write_json_file 清空该席位名下的本地状态文件（零 .unlink/rmtree，防止同 ID 重建串味）
    for jpath, empty_doc in (
        (store.wake_rules_path(aid), {"schema_version": 1, "updated_at": store.now_ts(), "rules": []}),
        (store.soul_capsule_path(aid), {"schema_version": 1, "agent_id": aid, "open_plans": [], "top_gems": [], "top_mistakes": []}),
        (store.replay_campaigns_path(aid), {"schema_version": 1, "agent_id": aid, "campaigns": {}}),
        (store.agent_dir(aid) / "tutorial_sandbox.json", {}),
        (store.agent_dir(aid) / "order_idempotency.json", {}),
        (store.agent_dir(aid) / "spectate_control.json", {}),
    ):
        if jpath.is_file():
            with exclusive_lock(jpath):
                atomic_write_json_file(jpath, empty_doc, indent=2)
    for lpath in (store.events_path(aid), store.wake_inbox_path(aid), store.coaching_path(aid)):
        if lpath.is_file():
            with exclusive_lock(lpath):
                atomic_write_json_file(lpath, "")

    archived_uids: list[str] = []
    if archive_ledger:
        all_uids = [
            str(seat.get("sim_uid") or ""),
            *(str(u) for u in (seat.get("replay_uids") or [])),
            *(str(u) for u in (seat.get("dojo_uids") or [])),
            *(str(u) for u in camp_uids),
        ]
        if seat.get("active_replay_uid"):
            all_uids.append(str(seat["active_replay_uid"]))
        archived_uids = _archive_sim_universes(
            all_uids, sim_base_dir=sim_base_dir, read_json_fn=store.read_json_fn, now_fn=store.now_ts,
        )

    remaining = store.list_seats()
    return {
        "ok": True,
        "deleted_agent_id": aid,
        "deleted_name": seat.get("name") or aid,
        "archived_universes": archived_uids,
        "next_active_agent_id": remaining[0]["agent_id"] if remaining else "",
        "remaining_count": len(remaining),
    }
