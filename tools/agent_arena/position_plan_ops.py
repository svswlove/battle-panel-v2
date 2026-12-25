# -*- coding: utf-8 -*-
"""tools/agent_arena/position_plan_ops.py · 招式 ID 归因解析、未平仓 1R 止损更新与 T+1 预挂条件单额度校验。"""
from __future__ import annotations

import copy
from pathlib import Path
import time
from typing import Any

from tools.agent_arena import evolution_ops as _evo_ops, playbook_ops as _pb_ops
from tools.agent_arena.auth import ArenaValidationError
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe

_PB_ID_SIMPLE_RE = _pb_ops._PB_ID_RE  # noqa: SLF001


def tag_overrides_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "playbook_tag_overrides.json"


def position_plan_overrides_path(storage: ArenaStorage, agent_id: str) -> Path:
    return storage.agent_dir(agent_id) / "position_plan_overrides.json"


def load_tag_overrides(storage: ArenaStorage, agent_id: str) -> list[dict[str, Any]]:
    doc = read_json_safe(tag_overrides_path(storage, agent_id), None)
    if isinstance(doc, dict) and isinstance(doc.get("overrides"), list):
        return [x for x in doc["overrides"] if isinstance(x, dict)]
    return []


def load_position_plan_overrides(storage: ArenaStorage, agent_id: str) -> dict[str, Any]:
    doc = read_json_safe(position_plan_overrides_path(storage, agent_id), None)
    if isinstance(doc, dict) and isinstance(doc.get("positions"), dict):
        return copy.deepcopy(doc["positions"])
    return {}


def resolve_order_playbook_id(
    storage: ArenaStorage,
    agent_id: str,
    *,
    playbook_id: str = "",
    hypothesis_tag: str = "",
) -> tuple[str, str]:
    """解析并校验下单 playbook_id（显式传入强校验；未传时尝试按已注册 playbook_id/name 精确映射，保留 hypothesis_note）。"""
    doc = _pb_ops.load_playbooks_doc(storage, agent_id)
    pbs = [p for p in (doc.get("playbooks") or []) if isinstance(p, dict)]
    by_id = {str(p.get("playbook_id") or "").strip(): str(p.get("playbook_id") or "").strip() for p in pbs if p.get("playbook_id")}
    by_id_lower = {k.lower(): v for k, v in by_id.items()}
    by_name_lower = {str(p.get("name") or "").strip().lower(): str(p.get("playbook_id") or "").strip() for p in pbs if p.get("name") and p.get("playbook_id")}

    raw_pb = str(playbook_id or "").strip()
    raw_note = str(hypothesis_tag or "").strip()[:40]
    if raw_pb:
        if raw_pb.upper() == "EXPLORE":
            return "EXPLORE", raw_note
        if raw_pb in by_id:
            return by_id[raw_pb], raw_note
        if raw_pb.lower() in by_id_lower:
            return by_id_lower[raw_pb.lower()], raw_note
        raise ArenaValidationError(
            f"未知 playbook_id={raw_pb!r}：请先通过 manage_playbooks(action='create') 注册，或临时试错传 playbook_id='EXPLORE'（可用招式: {sorted(by_id) or ['EXPLORE']}）。",
            error_code="unregistered_playbook_id",
            details={"playbook_id": raw_pb, "registered_playbooks": sorted(by_id) + ["EXPLORE"]},
        )

    if raw_note:
        if raw_note.upper() == "EXPLORE":
            return "EXPLORE", raw_note
        if raw_note.lower() in by_id_lower:
            return by_id_lower[raw_note.lower()], raw_note
        if raw_note.lower() in by_name_lower:
            return by_name_lower[raw_note.lower()], raw_note
    return "", raw_note


def check_sell_cond_quota(det: dict[str, Any] | None, ts: str, req_qty: int) -> tuple[int, int, bool]:
    """校验卖出条件单持仓额度：无持仓报 no_sellable_position；T+1 锁仓按总持仓减已占用额度放行 QUEUED_T1。"""
    uni = (det.get("universe") or {}) if isinstance(det, dict) else {}
    pos_map = uni.get("positions") if isinstance(uni, dict) else None
    if not isinstance(pos_map, dict):
        raise ArenaValidationError(
            "无法读取当前持仓快照，暂拒绝新增卖出条件单。",
            error_code="position_snapshot_unavailable",
            details={"ts_code": ts, "fix_hint": "请先调用 get_account_state() 确认持仓后再重试。"},
        )
    pos = pos_map.get(ts) if isinstance(pos_map.get(ts), dict) else {}
    total_qty = int(pos.get("qty") or 0)
    avail = int(pos["available_qty"]) if pos.get("available_qty") is not None else max(0, total_qty - int(pos.get("t1_locked_qty") or 0))
    if total_qty <= 0:
        raise ArenaValidationError(
            f"当前 {ts} 无持仓（qty=0），无法新增卖出条件单。",
            error_code="no_sellable_position",
            details={"ts_code": ts, "qty": 0, "available_qty": 0, "fix_hint": "请先买入建仓后再挂卖出止损/止盈条件单。"},
        )
    frozen_qty = int(pos.get("frozen_qty") or 0)
    conds = uni.get("cond_orders") if isinstance(uni.get("cond_orders"), list) else []
    occupied_cond = sum(
        (int(c.get("qty") or 0) or total_qty)
        for c in conds
        if isinstance(c, dict)
        and str(c.get("ts_code") or "").upper() == ts
        and str(c.get("side") or "SELL").upper() == "SELL"
        and str(c.get("status") or "").upper() in ("ACTIVE", "QUEUED_T1")
    )
    is_t1_queued = avail <= 0
    quota = max(0, total_qty - frozen_qty - occupied_cond) if is_t1_queued else avail
    if is_t1_queued and quota <= 0:
        raise ArenaValidationError(
            f"当前 {ts} T+1 锁仓可预挂额度已满（总持仓 {total_qty}，已占用 {occupied_cond + frozen_qty}），请勿重复超额预挂。",
            error_code="insufficient_sellable_qty",
            details={"ts_code": ts, "total_qty": total_qty, "occupied_qty": occupied_cond + frozen_qty, "remaining_quota": 0},
        )
    if req_qty > 0 and req_qty > quota:
        raise ArenaValidationError(
            f"卖出条件单股数 {req_qty} 大于当前可用/可预挂持仓额度 {quota}。",
            error_code="insufficient_sellable_qty",
            details={"ts_code": ts, "requested_qty": req_qty, "available_qty": avail, "remaining_quota": quota, "fix_hint": f"请将 qty 调整为不超过 {quota} 或传 qty=0。"},
        )
    return total_qty, avail, is_t1_queued


def update_open_position_stop_1r(
    storage: ArenaStorage,
    panel: Any,
    seat: dict[str, Any],
    *,
    target_uid: str,
    sim_session: str | None,
    ts_code: str,
    new_stop_1r: float,
    reason: str = "",
) -> dict[str, Any]:
    """同步更新未平仓多头的生效 stop_loss_1r（sim 持仓 + soul_capsule.open_plans + position_plan_overrides + changelog）。"""
    if new_stop_1r is None or float(new_stop_1r) <= 0:
        raise ArenaValidationError("更新持仓 stop_loss_1r 必须提供大于 0 的新止损价（通过 trigger_price 传入）。", error_code="invalid_stop_loss_1r")
    new_sl = round(float(new_stop_1r), 4)
    det = panel.get_universe_detail(target_uid, sim_session=sim_session)
    pos_map = ((det.get("universe") or {}).get("positions") or {}) if isinstance(det, dict) else {}
    pos = pos_map.get(ts_code) if isinstance(pos_map, dict) and isinstance(pos_map.get(ts_code), dict) else None
    if not pos or int(pos.get("qty") or 0) <= 0:
        raise ArenaValidationError(f"当前 {ts_code} 无未平仓多头持仓，无法修改持仓 stop_loss_1r。", error_code="no_open_position")
    old_sl = pos.get("stop_loss_1r")
    panel.add_cond_order(
        target_uid,
        {"ts_code": ts_code, "only_sync_stop_1r": True, "sync_position_stop_loss_1r": True, "stop_loss_1r": new_sl},
        sim_session=sim_session,
    )
    aid = str(seat["agent_id"])
    cap = storage.load_soul_capsule(aid)
    plans = [p for p in (cap.get("open_plans") or []) if isinstance(p, dict)]
    matched_plan = False
    for p in plans:
        if str(p.get("ts_code") or "").upper() == ts_code:
            if old_sl is None:
                old_sl = p.get("stop_loss_1r")
            p["stop_loss_1r"] = new_sl
            p["updated_at"] = now_str()
            matched_plan = True
    if not matched_plan:
        plans.append({"ts_code": ts_code, "playbook_id": "EXPLORE", "thesis": reason[:160] or "持仓止损同步", "stop_loss_1r": new_sl, "horizon": "1-3d", "opened_at": now_str()})
    cap["open_plans"] = plans[-12:]
    storage.save_soul_capsule(aid, cap)

    ov_path = position_plan_overrides_path(storage, aid)
    with exclusive_lock(ov_path):
        doc = read_json_safe(ov_path, None)
        positions_ov = dict(doc.get("positions") or {}) if isinstance(doc, dict) else {}
        cur_entry = dict(positions_ov.get(ts_code) or {})
        hist = list(cur_entry.get("history") or [])
        hist.append({"ts": now_str(), "old_stop_loss_1r": old_sl, "new_stop_loss_1r": new_sl, "reason": str(reason or "更新持仓止损位")[:200]})
        cur_entry.update({"ts_code": ts_code, "effective_stop_loss_1r": new_sl, "updated_at": now_str(), "history": hist[-20:]})
        positions_ov[ts_code] = cur_entry
        atomic_write_json(ov_path, {"schema_version": 1, "agent_id": aid, "positions": positions_ov})

    _evo_ops.append_strategy_changelog(
        storage, aid, target=f"position_stop_1r:{ts_code}",
        before={"stop_loss_1r": old_sl}, after={"stop_loss_1r": new_sl},
        reason=reason or "调整持仓生效 1R 止损位", source="manage_cond_order:update_stop_1r",
    )
    return {"ts_code": ts_code, "old_stop_loss_1r": old_sl, "new_stop_loss_1r": new_sl, "updated_at": now_str()}


IDEMPOTENCY_TTL_S = 300.0


def idempotency_lookup(storage: ArenaStorage, agent_id: str, target_uid: str, client_order_id: str) -> dict[str, Any] | None:
    path = storage.agent_dir(agent_id) / "order_idempotency.json"
    now_ts, key = time.time(), f"{target_uid}::{client_order_id}"
    with exclusive_lock(path):
        doc = read_json_safe(path, {})
        entries = doc.get("entries") if isinstance(doc, dict) and isinstance(doc.get("entries"), dict) else {}
        hit = entries.get(key)
        if isinstance(hit, dict) and (now_ts - float(hit.get("saved_at") or 0.0)) <= IDEMPOTENCY_TTL_S:
            if isinstance(resp := hit.get("response"), dict):
                return copy.deepcopy(resp)
    return None


def idempotency_store(storage: ArenaStorage, agent_id: str, target_uid: str, client_order_id: str, response: dict[str, Any]) -> None:
    path = storage.agent_dir(agent_id) / "order_idempotency.json"
    now_ts, key = time.time(), f"{target_uid}::{client_order_id}"
    with exclusive_lock(path):
        doc = read_json_safe(path, {})
        raw_entries = doc.get("entries") if isinstance(doc, dict) and isinstance(doc.get("entries"), dict) else {}
        kept = {k: v for k, v in raw_entries.items() if isinstance(v, dict) and (now_ts - float(v.get("saved_at") or 0.0)) <= IDEMPOTENCY_TTL_S}
        kept[key] = {"saved_at": now_ts, "response": copy.deepcopy(response)}
        atomic_write_json(path, {"schema_version": 1, "entries": kept})
