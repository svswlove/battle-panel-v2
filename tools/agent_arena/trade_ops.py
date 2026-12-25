# -*- coding: utf-8 -*-
"""tools/agent_arena/trade_ops.py · 白盒交易、PASS、条件单与盘中哨兵写操作编排。"""
from __future__ import annotations

import copy
import time
from typing import Any

from tools.agent_arena import blind_mask as _bm, evolution_ops as _evo_ops, playbook_ops as _pb_ops, position_plan_ops as _pp_ops, replay_ops as _replay_ops, spectate_pacing as _pacing
from tools.agent_arena.auth import ArenaError, ArenaValidationError, AuthManager
from tools.agent_arena.panel_client import PanelClient, normalize_ts_code
from tools.agent_arena.storage import ArenaStorage, atomic_write_json, exclusive_lock, now_str, read_json_safe, today8
from tools.agent_arena.style_profiles import (
    normalize_risk_contract, persist_novice_graduation_if_eligible,
    resolve_novice_qualified_fills, validate_style_order_limits, validate_style_wake_rules,
)
from tools.agent_arena.validators import (
    ToolTraceRecorder, check_evidence_fingerprint, validate_pass_args, validate_place_order, validate_wake_rules,
)
from tools.agent_arena.wake_context_pack import load_inline_pushed_today


def _rejection_fix_hint(match_code: str, side: str) -> str:
    mc = str(match_code or "").upper()
    if mc in ("T1_LOCKED", "INSUFFICIENT_POSITION", "NO_AVAILABLE_QTY") or ("T+1" in mc):
        return "A股实行 T+1 交收，当日新买股数锁定在 t1_locked_qty 不可当日卖出；请调用 get_account_state() 核对 available_qty。"
    if mc == "PRICE_OUT_OF_LIMIT":
        return "委托价超出当日涨跌停笼子（主板±10%/双创±20%/北交±30%），请调 get_stock_brief 核对 quote.limit_up 与 limit_down。"
    if mc == "INSUFFICIENT_CASH":
        return "可用现金不足（可能被未成交挂单冻结或仓位比例过高），请调小 qty / position_pct 或检查挂单状态。"
    if mc == "INVALID_PRICE":
        return "限价单（order_type='limit'）必须传入大于 0 的委托价 price；若需按现价即时撮合请传 order_type='market' 或省略 order_type。"
    if mc == "INVALID_QTY":
        return "A股买入股数须为 100 股（1 手）的正整数倍且至少 100 股，请调整 qty 或调高 position_pct。" if side == "BUY" else "请核对可卖持仓股数 available_qty。"
    return ""


def _sync_open_plan(storage: ArenaStorage, agent_id: str, validated: dict[str, Any], sim_res: dict[str, Any], *, playbook_id: str = "") -> None:
    capsule = storage.load_soul_capsule(agent_id)
    plans = [p for p in (capsule.get("open_plans") or []) if isinstance(p, dict)]
    ts = validated["ts_code"]
    if validated["side"] == "BUY":
        prev_pb = next((str(p.get("playbook_id") or "") for p in plans if p.get("ts_code") == ts and p.get("playbook_id")), "")
        plans = [p for p in plans if p.get("ts_code") != ts]
        plans.append({
            "ts_code": ts, "playbook_id": prev_pb or playbook_id or "未标注",
            "thesis": validated["thesis"][:160], "stop_loss_1r": validated["stop_loss_1r"],
            "horizon": validated["horizon"], "opened_at": now_str(),
        })
    elif validated["side"] == "SELL":
        uni = sim_res.get("universe") if isinstance(sim_res.get("universe"), dict) else {}
        pos = (uni.get("positions") or {}).get(ts) if isinstance(uni.get("positions"), dict) else None
        if not pos or int(pos.get("qty") or 0) <= 0:
            plans = [p for p in plans if p.get("ts_code") != ts]
    capsule["open_plans"] = plans[-12:]
    storage.save_soul_capsule(agent_id, capsule)


def place_order_op(
    storage: ArenaStorage, auth: AuthManager, panel: PanelClient, tracer: ToolTraceRecorder, seat: dict[str, Any], *,
    session_epoch: int | None = None, ts_code: str, side: str, thesis: str, stop_loss_1r: float | None = None, horizon: str,
    playbook_id: str = "", hypothesis_tag: str = "", qty: int | None = None, position_pct: float | None = None, order_type: str | None = None,
    price: float | None = None, rejected_candidates: list[dict[str, Any]] | None = None, max_slippage_pct: float | None = None,
    allow_stale_limit: bool = False, force_override: bool = False, override_reason: str = "",
    replay_uid: str | None = None, thought: str = "", client_role: str = "main", client_order_id: str = "", evidence_source: str = "",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid, require_active=True)
    cid = str(client_order_id or "").strip()[:80]
    if cid:
        if cached := _pp_ops.idempotency_lookup(storage, seat["agent_id"], target_uid, cid):
            return {**cached, "deduplicated": True, "client_order_id": cid}
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""

    raw_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
    ts = normalize_ts_code(raw_ts)
    if not ts:
        raise ArenaValidationError(f"非法证券代码: {ts_code!r}", error_code="invalid_ts_code")
    if position_pct is not None and (float(position_pct) <= 0.0 or float(position_pct) > 1.0):
        raise ArenaValidationError(
            f"position_pct={position_pct!r} 越界：必须传入 (0, 1] 小数比例（如 20% 仓位请传 0.2，勿传百分比 20）",
            error_code="invalid_position_pct",
            details={"fix_hint": "请传 (0, 1] 小数比例，如 0.25 表示 25% 仓位。"},
        )

    eff_price = _bm.unscale_price(blind_spec, price) if (blind_spec and price is not None) else price
    eff_sl = _bm.unscale_price(blind_spec, stop_loss_1r) if (blind_spec and stop_loss_1r is not None) else stop_loss_1r
    eff_rej = rejected_candidates
    if blind_spec and isinstance(rejected_candidates, list):
        eff_rej = [
            ({**r, "ts_code": _bm.resolve_input_code(blind_spec, str(r.get("ts_code") or r.get("code") or ""))} if isinstance(r, dict) else r)
            for r in rejected_candidates
        ]

    raw_otype = str(order_type or "").strip().lower()
    has_pos_eff_px = False
    if price is not None or eff_price is not None:
        raw_px_chk = eff_price if eff_price is not None else price
        try:
            if isinstance(raw_px_chk, bool) or float(raw_px_chk) <= 0:
                raise ValueError("non-positive")
            has_pos_eff_px = True
        except (TypeError, ValueError):
            raise ArenaValidationError(
                f"INVALID_PRICE: 委托价 price={price!r} 必须为大于 0 的数字",
                error_code="INVALID_PRICE",
                details={"fix_hint": "限价单请传入大于 0 的 price；市价单请省略 price 或传 order_type='market'。"},
            ) from None
    prev_otype = raw_otype or ("limit" if has_pos_eff_px else "market")
    preview = panel.preview_order(
        target_uid,
        {"ts_code": ts, "side": str(side or "BUY").upper(), "qty": qty, "position_pct": position_pct, "order_type": prev_otype, "price": eff_price, "stop_loss_1r": eff_sl},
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
    soul_cap = storage.load_soul_capsule(seat["agent_id"])
    self_contract = soul_cap.get("risk_contract") if isinstance(soul_cap.get("risk_contract"), dict) else None
    extra_ex = {target_uid: acct_detail["executions"]} if (isinstance(acct_detail, dict) and isinstance(acct_detail.get("executions"), list) and mode != "dojo") else None
    novice_fills = resolve_novice_qualified_fills(storage, seat, panel=panel, extra_executions=extra_ex)
    act_pbs = _pb_ops.count_active_live_playbooks(storage, seat["agent_id"])
    seat = persist_novice_graduation_if_eligible(storage, seat, self_contract=self_contract, fill_count=novice_fills, active_playbook_count=act_pbs)
    style_check = validate_style_order_limits(
        seat.get("style_profile"),
        ts_code=validated["ts_code"], side=validated["side"], qty=validated["qty"], position_pct=validated["position_pct"],
        order_price=validated["price"], quote_last=quote.get("last") if isinstance(quote, dict) else None,
        stop_loss_1r=validated["stop_loss_1r"], universe_detail=acct_detail,
        preview=preview if isinstance(preview, dict) else None, force_override=bool(force_override),
        risk_contract=self_contract, seat=seat, novice_fill_count=novice_fills, active_playbook_count=act_pbs,
    )
    if nb := style_check.get("novice_block"):
        raise ArenaValidationError(nb["message"], error_code="novice_survival_cap_exceeded", details=nb.get("details"))
    evo_guard = _pb_ops.run_buy_evolution_guards(storage, seat, validated=validated, hypothesis_tag=str(hypothesis_tag or "").strip()[:40], quote=quote, acct_detail=acct_detail, preview=preview)
    if style_check.get("warnings") or evo_guard.get("warnings"):
        validated["warnings"] = list(validated["warnings"]) + list(style_check.get("warnings") or []) + list(evo_guard.get("warnings") or [])
    eff_ev_src = str(evidence_source or ("script" if str(client_role or "").strip().lower() in ("script", "companion") else "")).strip()
    inline_pushed = load_inline_pushed_today(storage, seat["agent_id"], today8()) if blind_spec is None else None
    audit = check_evidence_fingerprint(
        thesis=validated["thesis"],
        rejected_candidates=validated["rejected_candidates"],
        trace_records=tracer.snapshot(seat["agent_id"], epoch),
        ts_code=validated["ts_code"],
        side=validated["side"],
        allow_external_evidence=(blind_spec is None),
        evidence_source=eff_ev_src,
        inline_pushed=inline_pushed,
    )

    for rej in validated["rejected_candidates"]:
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="CANDIDATE_REJECT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"chosen_ts_code": validated["ts_code"], **rej},
        )

    resolved_pb, hyp_note = _pp_ops.resolve_order_playbook_id(
        storage, seat["agent_id"], playbook_id=playbook_id, hypothesis_tag=hypothesis_tag,
    )
    eff_tag = (resolved_pb or hyp_note or validated["horizon"] or "未标注")[:40]
    if validated["side"] == "BUY":
        open_pos = (((acct_detail or {}).get("universe") or {}).get("positions") or {}).get(validated["ts_code"]) if isinstance(acct_detail, dict) else None
        if isinstance(open_pos, dict) and int(open_pos.get("qty") or 0) > 0:
            open_plan = next((p for p in (soul_cap.get("open_plans") or []) if isinstance(p, dict) and p.get("ts_code") == validated["ts_code"] and p.get("playbook_id")), None)
            if open_plan and str(open_plan["playbook_id"]) not in ("", "未标注") and eff_tag != str(open_plan["playbook_id"]):
                eff_tag = str(open_plan["playbook_id"])[:40]
                resolved_pb = eff_tag
                validated["warnings"] = list(validated["warnings"]) + [f"EPISODE_TAG_INHERITED:加仓沿用未清仓回合招式 {eff_tag}"]

    sim_res = panel.place_order(
        target_uid,
        {
            "ts_code": validated["ts_code"], "side": validated["side"], "qty": validated["qty"], "position_pct": validated["position_pct"],
            "order_type": validated["order_type"], "price": validated["price"], "stop_loss_1r": validated["stop_loss_1r"],
            "playbook_id": resolved_pb, "hypothesis_note": hyp_note,
            "logic_tag": eff_tag[:32], "note": validated["thesis"], "in_plan": True,
            "force_override": bool(force_override), "override_reason": str(override_reason or ""),
        },
        sim_session=sim_session,
    )
    needs_confirm = bool(sim_res.get("needs_confirm", False))
    status = str(sim_res.get("status") or ("NEEDS_CONFIRM" if needs_confirm else "REJECTED"))
    disc_res = sim_res.get("discipline") if isinstance(sim_res.get("discipline"), dict) else {}
    style_breaches = list(style_check.get("breaches") or [])
    override_flag = bool(style_breaches) or (bool(force_override) and bool(disc_res.get("requires_cooldown")))

    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=epoch, event_type="ORDER_SUBMIT",
        trade_date=ev_td, sim_time=ev_tm,
        payload={
            "ts_code": validated["ts_code"], "side": validated["side"],
            "qty": validated["qty"], "position_pct": validated["position_pct"],
            "order_type": validated["order_type"], "price": validated["price"],
            "stop_loss_1r": validated["stop_loss_1r"], "horizon": validated["horizon"], "hypothesis_tag": eff_tag,
            "thesis": validated["thesis"], "rejected_candidates": validated["rejected_candidates"],
            "warnings": validated["warnings"], "evidence_audit": audit,
            "discipline": disc_res, "style_breaches": style_breaches,
            "force_override": bool(force_override), "override_reason": str(override_reason or "")[:200],
            "status": status, "needs_confirm": needs_confirm,
            "thought": _pacing.clean_thought(thought),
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
            _sync_open_plan(storage, seat["agent_id"], validated, sim_res, playbook_id=eff_tag)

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
        "deduplicated": False,
        "client_order_id": cid or None,
        "match_code": match_code or None,
        "match": match_out,
        "warnings": validated["warnings"],
        "evidence_audit": audit,
        "discipline": sim_res.get("discipline"),
        "order": sim_res.get("order"),
        "execution": sim_res.get("execution"),
        "playbook_id": resolved_pb or None,
        "hypothesis_note": hyp_note or None,
        "min_lot_rounded": bool(evo_guard.get("min_lot_rounded")),
        "message": msg,
    }
    if status == "REJECTED":
        if r_hint := _rejection_fix_hint(match_code or msg, validated["side"]):
            out["fix_hint"] = r_hint
    if isinstance(disc_res, dict) and disc_res.get("gate_details"):
        out["env_telemetry"] = disc_res["gate_details"]
        if needs_confirm or "RED_GATE" in (disc_res.get("flag_codes") or []):
            out["gate_details"] = disc_res["gate_details"]
    if validated["side"] == "BUY" and status in ("FILLED", "PARTIAL"):
        out["t1_overnight_unprotected"] = True
        out["t1_stop_notice"] = "A股实行 T+1 交收：今日新成交买仓首日锁仓（available_qty=0），当日盘中无法触发止损卖出（t1_overnight_unprotected=true）；但你现在即可调 manage_cond_order(action='add', side='SELL', ...) 预挂 QUEUED_T1 止损单，次日解锁将自动转 ACTIVE 毫秒级护航。"
    elif validated["side"] == "BUY" and status == "PENDING":
        out["t1_stop_notice"] = "A股实行 T+1 交收：该买单成交后当日将进入首日锁仓（available_qty=0），stop_loss_1r 需待成交后的次一交易日起方可触发卖出；解锁后建议优先挂 manage_cond_order 0-Token 托管。"
    if needs_confirm:
        out["override_hint"] = {"force_override": True, "override_reason": "请说明经复核后仍需强制执行的具体理由"}
    masked_out = _replay_ops.mask_tool_output_if_blind(storage, seat, camp, out)
    if cid and not needs_confirm:
        _pp_ops.idempotency_store(storage, seat["agent_id"], target_uid, cid, masked_out)
    return masked_out


def record_pass_op(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    reason: str,
    ts_code: str = "",
    hypothesis_tag: str = "",
    pass_kind: str = "",
    rejected_candidates: list[dict[str, Any]] | None = None,
    mood_tag: str = "冷静",
    replay_uid: str | None = None,
    thought: str = "",
    client_role: str = "main",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid, require_active=True)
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
    eff_ptag = str(hypothesis_tag or "").strip()[:32] or "空仓观望"
    eff_pkind = str(pass_kind or "").strip()[:32]
    sim_res = panel.record_pass(
        target_uid,
        {"ts_code": v["ts_code"], "logic_tag": eff_ptag, "mood_tag": str(mood_tag or "冷静"), "note": v["reason"]},
        sim_session=sim_session,
    )
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=epoch, event_type="ORDER_PASS",
        trade_date=ev_td, sim_time=ev_tm,
        payload={"ts_code": v["ts_code"], "reason": v["reason"], "hypothesis_tag": eff_ptag, "pass_kind": eff_pkind, "rejected_candidates": v["rejected_candidates"], "thought": _pacing.clean_thought(thought)},
    )
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "decision": sim_res.get("decision")})


def cancel_order_op(
    storage: ArenaStorage,
    auth: AuthManager,
    panel: PanelClient,
    seat: dict[str, Any],
    *,
    session_epoch: int,
    order_id: str,
    reason: str = "",
    replay_uid: str | None = None,
    thought: str = "",
    client_role: str = "main",
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    oid = str(order_id or "").strip()
    if not oid:
        raise ArenaValidationError("cancel_order 必须提供未成交挂单的 order_id（可从 get_account_state().account.pending_orders 查看）", error_code="missing_order_id")
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid, require_active=True)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""
    try:
        res = panel.cancel_order(target_uid, oid, sim_session=sim_session)
    except ArenaError as exc:
        if exc.status_code == 409 and "cancel_locked" in str(exc):
            raise ArenaError(
                f"当前处于集合竞价禁撤时段（09:20–09:25 或 14:57–15:00），暂不可撤单: {oid}",
                status_code=409, error_code="cancel_locked",
                details={"order_id": oid, "fix_hint": "请等待 09:25 或 15:00 竞价窗口结束后再查询或撤单。"},
            ) from None
        if exc.status_code == 404:
            raise ArenaError(
                f"未找到活跃挂单 {oid}（可能已成交、已撤销或收盘自动过期）",
                status_code=404, error_code="order_not_pending",
                details={"order_id": oid, "fix_hint": "请先调用 get_account_state() 核对 account.pending_orders 与 positions。"},
            ) from None
        raise
    uni = res.get("universe") if isinstance(res, dict) and isinstance(res.get("universe"), dict) else {}
    ord_obj = res.get("order") if isinstance(res, dict) and isinstance(res.get("order"), dict) else {}
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
        session_epoch=epoch, event_type="ORDER_SUBMIT",
        trade_date=ev_td, sim_time=ev_tm,
        payload={
            "kind": "order_cancel", "order_id": oid,
            "ts_code": str(ord_obj.get("ts_code") or "").upper(),
            "side": str(ord_obj.get("side") or "").upper(),
            "qty": int(ord_obj.get("qty") or 0), "price": ord_obj.get("price"),
            "reason": str(reason or "")[:160], "status": "CANCELLED",
            "thought": _pacing.clean_thought(thought or reason),
        },
    )
    out = {
        "ok": True, "mode": mode, "order_id": oid, "status": str(res.get("status") or "CANCELLED"),
        "cash": uni.get("cash"), "frozen_cash": uni.get("frozen_cash"),
        "pending_orders_count": len(uni.get("pending_orders") or []),
    }
    return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, out)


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
    sync_position_stop_loss_1r: bool = False,
    replay_uid: str | None = None,
    thought: str = "",
    client_role: str = "main",
) -> dict[str, Any]:
    act = str(action or "").strip().lower()
    target_uid, mode, sim_session, camp = _replay_ops.resolve_replay_context(storage, seat, replay_uid, require_active=(act != "list"))
    blind_spec = (camp.get("blind_spec") if isinstance(camp, dict) and camp.get("blind_mode") else None)
    ev_td = str(camp.get("trade_date") or "") if isinstance(camp, dict) else ""
    ev_tm = str(camp.get("sim_time") or "") if isinstance(camp, dict) else ""

    if act == "list":
        detail = panel.get_universe_detail(target_uid, sim_session=sim_session)
        conds = ((detail.get("universe") or {}).get("cond_orders") or []) if isinstance(detail, dict) else []
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "cond_orders": conds})
    epoch = auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    if act == "update_stop_1r":
        ts = normalize_ts_code(_bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code)
        if not ts:
            raise ArenaValidationError("update_stop_1r 必须提供合法 ts_code", error_code="invalid_ts_code")
        eff_trig = _bm.unscale_price(blind_spec, trigger_price) if (blind_spec and trigger_price is not None) else trigger_price
        upd_res = _pp_ops.update_open_position_stop_1r(storage, panel, seat, target_uid=target_uid, sim_session=sim_session, ts_code=ts, new_stop_1r=eff_trig, reason=note or thought)
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, {"ok": True, "mode": mode, "action": "update_stop_1r", **upd_res})
    if act == "add":
        raw_ts = _bm.resolve_input_code(blind_spec, ts_code) if blind_spec else ts_code
        ts = normalize_ts_code(raw_ts)
        if not ts:
            raise ArenaValidationError("add 条件单必须提供合法 ts_code", error_code="invalid_ts_code")
        ctype, eff_side, req_qty, eff_trail = _pp_ops.validate_cond_order_add(
            cond_type=cond_type, side=side, qty=qty, trail_pct=trail_pct,
        )
        if eff_side == "SELL":
            det = panel.get_universe_detail(target_uid, sim_session=sim_session)
            _pp_ops.check_sell_cond_quota(det, ts, req_qty)
        eff_trig = _bm.unscale_price(blind_spec, trigger_price) if (blind_spec and trigger_price is not None) else trigger_price
        eff_lim = _bm.unscale_price(blind_spec, limit_price) if (blind_spec and limit_price is not None) else limit_price
        res = panel.add_cond_order(
            target_uid,
            {
                "ts_code": ts, "type": ctype, "side": eff_side, "qty": req_qty,
                "trigger_price": eff_trig, "trail_pct": eff_trail, "order_type": str(order_type or "market"),
                "limit_price": eff_lim, "valid_until": valid_until, "note": str(note or ""),
                "sync_position_stop_loss_1r": bool(sync_position_stop_loss_1r),
                "sync_stop_loss_1r": bool(sync_position_stop_loss_1r),
            },
            sim_session=sim_session,
        )
        sync_info = None
        if sync_position_stop_loss_1r and eff_side == "SELL" and eff_trig is not None:
            sync_info = _pp_ops.update_open_position_stop_1r(storage, panel, seat, target_uid=target_uid, sim_session=sim_session, ts_code=ts, new_stop_1r=eff_trig, reason=note or "条件单同步持仓1R")
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="ORDER_SUBMIT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={"kind": "cond_order_add", "cond_order": res.get("cond_order"), "stop_1r_synced": sync_info, "thought": _pacing.clean_thought(thought or note)},
        )
        out_add: dict[str, Any] = {"ok": True, "mode": mode, "cond_order": res.get("cond_order")}
        if sync_info:
            out_add["stop_loss_1r_synced"] = sync_info
        return _replay_ops.mask_tool_output_if_blind(storage, seat, camp, out_add)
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
        has_replacement = any(
            isinstance(c, dict)
            and str(c.get("cond_id") or c.get("id") or "") != cid
            and str(c.get("ts_code") or "") == c_ts
            and str(c.get("type") or "") in ("stop_loss", "trailing_sell", "ma5_break")
            and str(c.get("status") or "").upper() == "ACTIVE"
            for c in conds
        )
        storage.append_event(
            agent_id=seat["agent_id"], sim_uid=target_uid, mode=mode,
            session_epoch=epoch, event_type="ORDER_SUBMIT",
            trade_date=ev_td, sim_time=ev_tm,
            payload={
                "kind": "cond_order_cancel",
                "cond_id": cid,
                "ts_code": c_ts,
                "cond_type": c_type,
                "trigger_price": c_trig,
                "replaced_by_active_protection": has_replacement,
                "thought": _pacing.clean_thought(thought),
            },
        )
        if c_type in ("stop_loss", "trailing_sell", "ma5_break") and held_qty > 0 and not has_replacement:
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
    raise ArenaValidationError(f"不支持的 manage_cond_order action: {action!r}（可选 list/add/cancel/update_stop_1r）")


def set_wake_rules_op(
    storage: ArenaStorage, auth: AuthManager, seat: dict[str, Any], *,
    session_epoch: int, rules: list[dict[str, Any]], mode: str = "replace",
    risk_contract: dict[str, Any] | None = None, thought: str = "", client_role: str = "main",
    panel: PanelClient | None = None,
) -> dict[str, Any]:
    epoch = auth.require_write_epoch(seat, session_epoch, client_role=client_role)
    cleaned = validate_wake_rules(rules)
    cleaned, style_notes = validate_style_wake_rules(seat.get("style_profile"), cleaned)
    if panel is not None and any(str(r.get("type") or "").lower() == "price_below" and r.get("ts_code") for r in cleaned):
        try:
            det = panel.get_universe_detail(seat["sim_uid"])
            pos_map = {str(p.get("ts_code") or "").upper(): p for p in (det.get("positions_list") or []) if isinstance(p, dict)}
            prot_codes = {str(c.get("ts_code") or "").upper() for c in ((det.get("universe") or {}).get("cond_orders") or []) if isinstance(c, dict) and str(c.get("status") or "").upper() == "ACTIVE" and str(c.get("type") or "") in ("stop_loss", "trailing_sell", "ma5_break")}
            for r in cleaned:
                tc = str(r.get("ts_code") or "").upper()
                if str(r.get("type") or "").lower() == "price_below" and int((pos_map.get(tc) or {}).get("available_qty") or 0) > 0 and tc not in prot_codes:
                    style_notes.append(f"{tc}: 纯到价止损建议改用 manage_cond_order 0-Token 毫秒级托管，把 8 点机动 AP 留给需要看盘口承接的买点/分歧决策")
        except ArenaError:
            pass
    saved_contract = None
    if risk_contract is not None:
        try:
            saved_contract = normalize_risk_contract(risk_contract)
        except (TypeError, ValueError) as exc:
            raise ArenaValidationError(f"risk_contract 格式错误: {exc}", error_code="invalid_risk_contract") from None
        cap_doc = storage.load_soul_capsule(seat["agent_id"])
        old_contract = cap_doc.get("risk_contract")
        cap_doc["risk_contract"] = saved_contract
        storage.save_soul_capsule(seat["agent_id"], cap_doc)
        _evo_ops.append_strategy_changelog(storage, seat["agent_id"], target="risk_contract", before=old_contract, after=saved_contract, reason=thought, source="set_wake_rules")
    old_rules = list(storage.load_wake_rules(seat["agent_id"]).get("rules") or [])
    merged = (old_rules + cleaned)[-20:] if str(mode or "replace").strip().lower() == "append" else cleaned
    saved = storage.save_wake_rules(seat["agent_id"], merged)
    _evo_ops.append_strategy_changelog(storage, seat["agent_id"], target="wake_rules", before=old_rules, after=saved["rules"], reason=thought, source="set_wake_rules")
    storage.append_event(
        agent_id=seat["agent_id"], sim_uid=seat["sim_uid"], mode="live_paper",
        session_epoch=epoch, event_type="TOOL_SCAN",
        payload={"tool": "set_wake_rules", "mode": mode, "rule_count": len(saved["rules"]), "risk_contract": saved_contract, "style_notes": style_notes, "thought": _pacing.clean_thought(thought)},
    )
    out = {"ok": True, "agent_id": seat["agent_id"], "style_profile": seat.get("style_profile"), "style_notes": style_notes, "rule_count": len(saved["rules"]), "rules": saved["rules"]}
    if saved_contract is not None:
        out["self_risk_contract"] = saved_contract
    return out
