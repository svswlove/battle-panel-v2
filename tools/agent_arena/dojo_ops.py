# -*- coding: utf-8 -*-
"""tools/agent_arena/dojo_ops.py · 道场双盲快测 4 工具实现（席位归属隔离 + 白盒记录）。"""
from __future__ import annotations

from typing import Any

from tools.agent_arena.auth import ArenaForbiddenError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient
from tools.agent_arena.sim_context_pack import compact_dojo_session
from tools.agent_arena.storage import ArenaStorage

VALID_DOJO_SCENARIOS: tuple[str, ...] = (
    "mainline_seat",
    "high_fade",
    "mistake_retest",
    "random_blind",
    "ice_rebound",
    "mainline_divergence",
    "trend_hold",
)


def _require_dojo_owner(seat: dict[str, Any], dojo_uid: str) -> str:
    uid = str(dojo_uid or "").strip()
    if not uid:
        raise ArenaValidationError("缺少 dojo_uid")
    owned = list(seat.get("dojo_uids") or [])
    if uid not in owned:
        raise ArenaForbiddenError(
            f"席位 {seat['agent_id']} 无权访问道场会话 {uid}（仅允许操作本人发起的道场局）",
            error_code="dojo_forbidden",
        )
    return uid


def dojo_start_blind(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    scenario: str = "mainline_seat",
    target_days: int | None = None,
    initial_cash: float = 500000.0,
    seed: int | None = None,
    compact: bool = True,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    sc = str(scenario or "mainline_seat").strip()
    if sc not in VALID_DOJO_SCENARIOS:
        raise ArenaValidationError(f"不支持的道场场景: {sc!r}（可选 {VALID_DOJO_SCENARIOS}）")
    payload: dict[str, Any] = {
        "scenario": sc,
        "blind": True,
        "initial_cash": float(initial_cash),
        "meta": {"arena_agent_id": seat["agent_id"]},
    }
    if target_days is not None:
        payload["target_days"] = int(target_days)
    if seed is not None:
        payload["seed"] = int(seed)

    res = panel.dojo_start(payload)
    dojo_uid = str(res.get("uid") or (res.get("session") or {}).get("uid") or "")
    if not dojo_uid:
        raise ArenaValidationError("道场启动失败：未返回 dojo_uid")

    def _bind_dojo(s: dict[str, Any]) -> None:
        uids = list(s.get("dojo_uids") or [])
        if dojo_uid not in uids:
            uids.append(dojo_uid)
        s["dojo_uids"] = uids[-50:]

    storage.mutate_seat(seat["agent_id"], _bind_dojo)
    storage.append_event(
        agent_id=seat["agent_id"],
        sim_uid=dojo_uid,
        mode="dojo_run",
        session_epoch=epoch,
        event_type="TOOL_SCAN",
        payload={"tool": "dojo_start_blind", "scenario": sc, "dojo_uid": dojo_uid},
    )
    out: dict[str, Any] = {
        "ok": True, "dojo_uid": dojo_uid, "scenario": sc,
        "anti_cheat_guard": "考场防作弊锁定：严禁调用联网搜索（WebSearch/WebFetch），严禁读取本地 夏天-activity/每日复盘/ 目录，违者配合 evidence_source 与 HALLUCINATED_REASON 校验判罚。",
        "session": compact_dojo_session(res.get("session"), stage="start", compact=compact),
    }
    if isinstance(seat.get("bound_session"), dict) and seat["bound_session"].get("session_id"):
        out["session_isolation_notice"] = "考场防污染提示：dojo_* 建议在独立练习会话执行，或结束后日切 arena_resume 保持实盘会话轻装。"
    return out


def dojo_step(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    dojo_uid: str,
    step: str = "1d",
    minutes: int | None = None,
    target_time: str | None = None,
    pass_action: bool = False,
    allocations: dict[str, float] | None = None,
    reason: str = "",
    compact: bool = True,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid = _require_dojo_owner(seat, dojo_uid)
    payload: dict[str, Any] = {"step": str(step or "1d"), "pass_action": bool(pass_action)}
    if minutes is not None:
        payload["minutes"] = int(minutes)
    if target_time is not None:
        payload["target_time"] = str(target_time)
    if allocations is not None:
        payload["allocations"] = dict(allocations)

    res = panel.dojo_step(uid, payload)
    if pass_action:
        storage.append_event(
            agent_id=seat["agent_id"],
            sim_uid=uid,
            mode="dojo_run",
            session_epoch=epoch,
            event_type="ORDER_PASS",
            payload={"dojo_uid": uid, "step": payload["step"], "reason": str(reason or "道场空仓观望")},
        )
    return {"ok": True, "dojo_uid": uid, "events": res.get("events") or [], "session": compact_dojo_session(res.get("session"), stage="step", compact=compact)}


def dojo_order(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    dojo_uid: str,
    side: str = "BUY",
    thesis: str = "",
    stop_loss_1r: float | None = None,
    candidate_id: str | None = None,
    qty: int | None = None,
    position_pct: float | None = None,
    weight: float | None = None,
    order_type: str = "market",
    price: float | None = None,
    rejected_candidates: list[dict[str, Any]] | None = None,
    compact: bool = True,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid = _require_dojo_owner(seat, dojo_uid)
    side_u = str(side or "BUY").strip().upper()
    if side_u not in ("BUY", "SELL"):
        raise ArenaValidationError(f"非法道场下单方向: {side!r}")
    thesis_s = str(thesis or "").strip()
    if len(thesis_s) < 6:
        raise ArenaValidationError("道场白盒要求：dojo_order 必须填写 thesis（至少 6 字）")

    payload: dict[str, Any] = {
        "side": side_u,
        "order_type": str(order_type or "market").lower(),
        "logic_tag": thesis_s[:40],
        "note": thesis_s,
        "arena_agent_id": seat["agent_id"],
    }
    if candidate_id is not None:
        payload["candidate_id"] = str(candidate_id)
    if qty is not None:
        payload["qty"] = int(qty)
    if position_pct is not None:
        pct_v = float(position_pct)
        if pct_v <= 0.0 or pct_v > 1.0:
            raise ArenaValidationError(
                f"position_pct={position_pct!r} 越界：必须传入 (0, 1] 小数比例（如 20% 仓位请传 0.2，勿传百分比 20）",
                error_code="invalid_position_pct",
            )
        payload["position_pct"] = pct_v
    if weight is not None:
        payload["weight"] = float(weight)
    if price is not None:
        payload["price"] = float(price)
    if stop_loss_1r is not None:
        payload["stop_loss_1r"] = float(stop_loss_1r)

    res = panel.dojo_order(uid, payload)
    storage.append_event(
        agent_id=seat["agent_id"],
        sim_uid=uid,
        mode="dojo_run",
        session_epoch=epoch,
        event_type="ORDER_SUBMIT",
        payload={
            "dojo_uid": uid,
            "side": side_u,
            "candidate_id": candidate_id,
            "thesis": thesis_s,
            "stop_loss_1r": stop_loss_1r,
            "rejected_candidates": rejected_candidates or [],
            "status": res.get("status"),
        },
    )
    if str(res.get("status") or "").upper() in ("FILLED", "PARTIAL", "ALLOCATED"):
        storage.append_event(
            agent_id=seat["agent_id"],
            sim_uid=uid,
            mode="dojo_run",
            session_epoch=epoch,
            event_type="ORDER_FILL",
            payload={"dojo_uid": uid, "status": res.get("status"), "allocations": res.get("allocations")},
        )
    return {"ok": bool(res.get("ok", True)), "dojo_uid": uid, "status": res.get("status"), "allocations": res.get("allocations"), "session": compact_dojo_session(res.get("session"), stage="order", compact=compact)}


def dojo_reveal(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    dojo_uid: str,
    allocations: dict[str, float] | None = None,
    compact: bool = True,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    uid = _require_dojo_owner(seat, dojo_uid)
    payload = {"allocations": dict(allocations)} if allocations is not None else {}
    res = panel.dojo_reveal(uid, payload)
    reveal = res.get("reveal") or {}
    storage.append_event(
        agent_id=seat["agent_id"],
        sim_uid=uid,
        mode="dojo_run",
        session_epoch=epoch,
        event_type="TOOL_SCAN",
        payload={
            "tool": "dojo_reveal",
            "dojo_uid": uid,
            "grade": reveal.get("grade"),
            "score": reveal.get("score"),
            "quadrant": reveal.get("quadrant"),
        },
    )
    return {"ok": True, "dojo_uid": uid, "reveal": reveal, "session": compact_dojo_session(res.get("session"), stage="reveal", compact=compact)}
