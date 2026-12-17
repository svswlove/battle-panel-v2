# -*- coding: utf-8 -*-
"""tools/agent_arena/trade_ops.py · 白盒交易、PASS、条件单与盘中哨兵写操作编排。"""
from __future__ import annotations

from typing import Any

from tools.agent_arena import blind_mask as _bm, replay_ops as _replay_ops
from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, now_str
from tools.agent_arena.style_profiles import validate_style_order_limits, validate_style_wake_rules
from tools.agent_arena.validators import (
    ToolTraceRecorder,
    check_evidence_fingerprint,
    validate_pass_args,
    validate_place_order,
    validate_wake_rules,
)


def _sync_open_plan(storage: ArenaStorage, agent_id: str, validated: dict[str, Any], sim_res: dict[str, Any]) -> None:
    capsule = storage.load_soul_capsule(agent_id)
    plans = [p for p in (capsule.get("open_plans") or []) if isinstance(p, dict)]
    ts = validated["ts_code"]
    if validated["side"] == "BUY":
        plans = [p for p in plans if p.get("ts_code") != ts]
        plans.append({
            "ts_code": ts,
            "thesis": validated["thesis"][:160],
            "stop_loss_1r": validated["stop_loss_1r"],
            "horizon": validated["horizon"],
            "opened_at": now_str(),
        })
    elif validated["side"] == "SELL":
        uni = sim_res.get("universe") if isinstance(sim_res.get("universe"), dict) else {}
        pos = (uni.get("positions") or {}).get(ts) if isinstance(uni.get("positions"), dict) else None
        if not pos or int(pos.get("qty") or 0) <= 0:
            plans = [p for p in plans if p.get("ts_code") != ts]
    capsule["open_plans"] = plans[-12:]
    storage.save_soul_capsule(agent_id, capsule)


def place_order_op(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    tracer: ToolTraceRecorder,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    ts_code: str,
    side: str,
    thesis: str,
    stop_loss_1r: float,
    horizon: str,
    qty: int | None = None,
    position_pct: float | None = None,
    order_type: str = "limit",
    price: float | None = None,
    rejected_candidates: list[dict[str, Any]] | None = None,
    max_slippage_pct: float | None = None,
    allow_stale_limit: bool = False,
    force_override: bool = False,
    override_reason: str = "",
    replay_uid: str | None = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid)
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""

    raw_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
    ts = normalize_ts_code(raw_ts)
    if not ts:
        raise ArenaValidationError(f"非法证券代码: {ts_code!r}", error_code="invalid_ts_code")

    eff_price = _bm.unscale_price(blind_spec, price) if (blind_spec and price is not None) else price
    eff_sl = _bm.unscale_price(blind_spec, stop_loss_1r) if (blind_spec and stop_loss_1r is not None) else stop_loss_1r
    eff_rej = rejected_candidates
    if blind_spec and isinstance(rejected_candidates, list):
        eff_rej = [
            ({**r, "ts_code": _bm.resolve_input_code(blind_spec, str(r.get("ts_code") or r.get("code") or ""))} if isinstance(r, dict) else r)
            for r in rejected_candidates
        ]

    preview = panel.preview_order(
        target_uid,
        {
            "ts_code": ts,
            "side": str(side or "BUY").upper(),
            "qty": qty,
            "position_pct": position_pct,
            "order_type": str(order_type or "limit").lower(),
            "price": eff_price,
            "stop_loss_1r": eff_sl,
        },
        sim_session=sim_session,
    )
    quote = preview.get("quote") if isinstance(preview, dict) else {}

    validated = validate_place_order(
        ts_code=ts, side=side, thesis=thesis, stop_loss_1r=eff_sl, horizon=horizon,
        qty=qty, position_pct=position_pct, order_type=order_type, price=eff_price,
        rejected_candidates=eff_rej, max_slippage_pct=max_slippage_pct,
        allow_stale_limit=allow_stale_limit, quote=quote,
    )
    acct_detail: dict[str, Any] | None = None
    if validated["side"] == "BUY":
        try:
            acct_detail = panel.get_universe_detail(target_uid, sim_session=sim_session)
        except ArenaError:
            acct_detail = None
    style_check = validate_style_order_limits(
        seat.get("style_profile"),
        ts_code=validated["ts_code"],
        side=validated["side"],
        qty=validated["qty"],
        position_pct=validated["position_pct"],
        order_price=validated["price"],
        quote_last=quote.get("last") if isinstance(quote, dict) else None,
        stop_loss_1r=validated["stop_loss_1r"],
        universe_detail=acct_detail,
        preview=preview if isinstance(preview, dict) else None,
        force_override=bool(force_override),
    )
    if style_check.get("warnings"):
        validated["warnings"] = list(validated["warnings"]) + list(style_check["warnings"])
    audit = check_evidence_fingerprint(
        thesis=validated["thesis"],
        rejected_candidates=validated["rejected_candidates"],
        trace_records=tracer.snapshot(seat["agent_id"], epoch),
        ts_code=validated["ts_code"],
        side=validated["side"],
    )

    for rej in validated["rejected_candidates"]:
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="CANDIDATE_REJECT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"chosen_ts_code": validated["ts_code"], **rej},
        )

    sim_res = panel.place_order(
        target_uid,
        {
            "ts_code": validated["ts_code"],
            "side": validated["side"],
            "qty": validated["qty"],
            "position_pct": validated["position_pct"],
            "order_type": validated["order_type"],
            "price": validated["price"],
            "stop_loss_1r": validated["stop_loss_1r"],
            "logic_tag": validated["horizon"][:32],
            "note": validated["thesis"],
            "in_plan": True,
            "force_override": bool(force_override),
            "override_reason": str(override_reason or ""),
        },
        sim_session=sim_session,
    )
    needs_confirm = bool(sim_res.get("needs_confirm", False))
    status = str(sim_res.get("status") or ("NEEDS_CONFIRM" if needs_confirm else "REJECTED"))
    disc_res = sim_res.get("discipline") if isinstance(sim_res.get("discipline"), dict) else {}
    style_breaches = list(style_check.get("breaches") or [])
    override_flag = bool(force_override) and (bool(disc_res.get("requires_cooldown")) or bool(disc_res.get("flag_codes")) or bool(style_breaches))

    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=epoch, event_type="ORDER_SUBMIT",
        trade_date=ev_td, sim_time=ev_tm,
        payload={
            "ts_code": validated["ts_code"], "side": validated["side"],
            "qty": validated["qty"], "position_pct": validated["position_pct"],
            "order_type": validated["order_type"], "price": validated["price"],
            "stop_loss_1r": validated["stop_loss_1r"], "horizon": validated["horizon"],
            "thesis": validated["thesis"], "rejected_candidates": validated["rejected_candidates"],
            "warnings": validated["warnings"], "evidence_audit": audit,
            "discipline": disc_res, "style_breaches": style_breaches,
            "force_override": bool(force_override), "override_reason": str(override_reason or "")[:200],
            "status": status, "needs_confirm": needs_confirm,
        },
    )
    if override_flag and status in ("FILLED", "PARTIAL", "PENDING"):
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="PLAN_BREACH",
            trade_date=ev_td, sim_time=ev_tm,
            payload={
                "breach_type": "force_override",
                "ts_code": validated["ts_code"],
                "side": validated["side"],
                "flag_codes": list(disc_res.get("flag_codes") or []) + [b["code"] for b in style_breaches],
                "override_reason": str(override_reason or "")[:200],
                "stop_loss_1r": validated["stop_loss_1r"],
                "horizon": validated["horizon"],
            },
        )
    if status in ("FILLED", "PARTIAL"):
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="ORDER_FILL",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"ts_code": validated["ts_code"], "side": validated["side"], "execution": sim_res.get("execution")},
        )
        if mode == "live_paper":
            _sync_open_plan(storage, seat["agent_id"], validated, sim_res)

    match = sim_res.get("match") if isinstance(sim_res.get("match"), dict) else {}
    match_code = str(match.get("code") or "")
    match_reason = str(match.get("reason") or "")
    raw_msg = str(sim_res.get("message") or match_reason or "")
    if needs_confirm:
        hint = "如经复核确认仍要执行，请重新调用 place_order 并显式传入 force_override=True 与 override_reason=\"强行下单理由\"。"
        msg = f"{raw_msg} {hint}".strip() if "force_override" not in raw_msg else raw_msg
    elif blind_spec is not None and match_code == "INSUFFICIENT_CASH":
        msg = "可用资金不足（超出当前可用余额，请缩小委托股数或改选单价更低标的）。"
    elif blind_spec is not None and match_code == "PRICE_OUT_OF_LIMIT":
        msg = "委托价越过当日涨跌停价格笼子，请参照当前盲测报价重设委托价。"
    elif match_code == "INVALID_QTY" and position_pct is not None and qty is None:
        msg = "按当前仓位比例 position_pct 计算不足 1 手（100 股）为 0 股，请调高仓位比例或改选单价更低标的。"
    elif raw_msg:
        msg = raw_msg
    elif status == "REJECTED":
        msg = "委托未通过撮合校验，请检查价格、仓位、可用现金或交易时段。"
    else:
        msg = ""

    match_out = dict(match) if match else None
    if blind_spec is not None and match_out and match_code in ("INSUFFICIENT_CASH", "PRICE_OUT_OF_LIMIT", "INVALID_PRICE"):
        match_out["reason"] = msg

    out: dict[str, Any] = {
        "ok": bool(sim_res.get("ok")),
        "mode": mode,
        "status": status,
        "needs_confirm": needs_confirm,
        "match_code": match_code or None,
        "match": match_out,
        "warnings": validated["warnings"],
        "evidence_audit": audit,
        "discipline": sim_res.get("discipline"),
        "order": sim_res.get("order"),
        "execution": sim_res.get("execution"),
        "message": msg,
    }
    if needs_confirm:
        out["override_hint"] = {
            "force_override": True,
            "override_reason": "请说明经复核后仍需越过纪律红灯的具体理由",
        }
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, out)


def record_pass_op(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    reason: str,
    ts_code: str = "",
    rejected_candidates: list[dict[str, Any]] | None = None,
    mood_tag: str = "冷静",
    replay_uid: str | None = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid)
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""

    eff_ts = _bm.resolve_input_code(blind_spec, ts_code) if (blind_spec and ts_code) else ts_code
    eff_rej = rejected_candidates
    if blind_spec and isinstance(rejected_candidates, list):
        eff_rej = [
            ({**r, "ts_code": _bm.resolve_input_code(blind_spec, str(r.get("ts_code") or r.get("code") or ""))} if isinstance(r, dict) else r)
            for r in rejected_candidates
        ]
    v = validate_pass_args(reason=reason, ts_code=eff_ts, rejected_candidates=eff_rej)
    for rej in v["rejected_candidates"]:
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="CANDIDATE_REJECT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"chosen_ts_code": "PASS", **rej},
        )
    sim_res = panel.record_pass(
        target_uid,
        {"ts_code": v["ts_code"], "logic_tag": "空仓观望", "mood_tag": str(mood_tag or "冷静"), "note": v["reason"]},
        sim_session=sim_session,
    )
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=epoch, event_type="ORDER_PASS",
        trade_date=ev_td, sim_time=ev_tm,
        payload={"ts_code": v["ts_code"], "reason": v["reason"], "rejected_candidates": v["rejected_candidates"]},
    )
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "decision": sim_res.get("decision")})


def manage_cond_order_op(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    action: str,
    session_epoch: int | None = None,
    ts_code: str = "",
    cond_type: str = "stop_loss",
    side: str | None = None,
    qty: int = 0,
    trigger_price: float | None = None,
    trail_pct: float | None = None,
    order_type: str = "market",
    limit_price: float | None = None,
    valid_until: str | None = None,
    cond_id: str = "",
    note: str = "",
    replay_uid: str | None = None,
) -> dict[str, Any]:
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid)
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""

    act = str(action or "").strip().lower()
    if act == "list":
        detail = panel.get_universe_detail(target_uid, sim_session=sim_session)
        conds = ((detail.get("universe") or {}).get("cond_orders") or []) if isinstance(detail, dict) else []
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "cond_orders": conds})
    epoch = auth.require_write_epoch(seat, session_epoch)
    if act == "add":
        raw_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
        ts = normalize_ts_code(raw_ts)
        if not ts:
            raise ArenaValidationError("add 条件单必须提供合法 ts_code")
        eff_trig = _bm.unscale_price(blind_spec, trigger_price) if (blind_spec and trigger_price is not None) else trigger_price
        eff_lim = _bm.unscale_price(blind_spec, limit_price) if (blind_spec and limit_price is not None) else limit_price
        res = panel.add_cond_order(
            target_uid,
            {
                "ts_code": ts, "type": str(cond_type or "stop_loss"), "side": side, "qty": int(qty or 0),
                "trigger_price": eff_trig, "trail_pct": trail_pct, "order_type": str(order_type or "market"),
                "limit_price": eff_lim, "valid_until": valid_until, "note": str(note or ""),
            },
            sim_session=sim_session,
        )
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="ORDER_SUBMIT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"kind": "cond_order_add", "cond_order": res.get("cond_order")},
        )
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "cond_order": res.get("cond_order")})
    if act == "cancel":
        cid = str(cond_id or "").strip()
        if not cid:
            raise ArenaValidationError("cancel 条件单必须提供 cond_id")
        res = panel.cancel_cond_order(target_uid, cid, sim_session=sim_session)
        uni = res.get("universe") if isinstance(res, dict) and isinstance(res.get("universe"), dict) else {}
        conds = uni.get("cond_orders") if isinstance(uni.get("cond_orders"), list) else []
        cancelled_co = next((c for c in conds if isinstance(c, dict) and str(c.get("cond_id") or c.get("id") or "") == cid), {})
        c_ts = str(cancelled_co.get("ts_code") or "")
        c_type = str(cancelled_co.get("type") or "")
        c_trig = cancelled_co.get("trigger_price")
        positions = uni.get("positions") if isinstance(uni.get("positions"), dict) else {}
        held_qty = int((positions.get(c_ts) or {}).get("qty") or 0) if c_ts and isinstance(positions.get(c_ts), dict) else 0
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="ORDER_SUBMIT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"kind": "cond_order_cancel", "cond_id": cid, "ts_code": c_ts, "cond_type": c_type, "trigger_price": c_trig},
        )
        if c_type in ("stop_loss", "trailing_sell", "ma5_break") and held_qty > 0:
            storage.append_event(
                agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
                session_epoch=epoch, event_type="PLAN_BREACH",
                trade_date=ev_td, sim_time=ev_tm,
                payload={
                    "breach_type": "cond_stop_cancelled",
                    "cond_id": cid, "ts_code": c_ts, "cond_type": c_type,
                    "trigger_price": c_trig, "held_qty": held_qty,
                },
            )
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "cond_id": cid, "ts_code": c_ts, "cond_type": c_type, "status": res.get("status", "CANCELLED")})
    raise ArenaValidationError(f"不支持的 manage_cond_order action: {action!r}（可选 list/add/cancel）")


def set_wake_rules_op(
    storage: ArenaStorage,
    auth: AuthManager,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    rules: list[dict[str, Any]],
    mode: str = "replace",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch)
    cleaned = validate_wake_rules(rules)
    cleaned, style_notes = validate_style_wake_rules(seat.get("style_profile"), cleaned)
    if str(mode or "replace").strip().lower() == "append":
        existing = list(storage.load_wake_rules(seat["agent_id"]).get("rules") or [])
        merged = (existing + cleaned)[-20:]
    else:
        merged = cleaned
    saved = storage.save_wake_rules(seat["agent_id"], merged)
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=seat["sim_uid"], mode="live_paper",
        session_epoch=epoch, event_type="TOOL_SCAN",
        payload={"tool": "set_wake_rules", "mode": mode, "rule_count": len(saved["rules"]), "style_notes": style_notes},
    )
    return {"ok": True, "agent_id": seat["agent_id"], "style_profile": seat.get("style_profile"), "style_notes": style_notes, "rule_count": len(saved["rules"]), "rules": saved["rules"]}
